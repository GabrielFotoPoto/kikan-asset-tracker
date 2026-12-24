# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google ; Claude, Anthropic).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Export syslog RFC 5424 du journal d'audit vers un SIEM (UDP, TCP ou TLS).

Desactive par defaut (KIKAN_SIEM_ACTIF=false). Configure exclusivement par variables
d'environnement (administrateur systeme), jamais par l'interface web, et controle par
netguard (anti-SSRF + epinglage DNS, soumis a KIKAN_CONNECTEURS_RESEAU_PRIVE).

Minimisation RGPD : seuls les champs techniques necessaires a la correlation SIEM et a
l'integrite (id, seq, hash, actor, action, target, status, ip, confirme_par) sont emis.
Le champ libre `detail` n'est JAMAIS exporte (comme sur GET /v1/audit), ni aucun secret,
mot de passe ou jeton.

Resilience : la base audit_log est la source de verite. Un fil dedie lit les rangs
superieurs au curseur persistant (settings) par lots, les envoie dans l'ordre et
n'avance le curseur qu'apres un envoi reussi (au moins une fois). Par defaut, le mode
TLS historique ouvre une connexion par trame (sans attendre close_notify) et avance le
curseur toutes les PERSISTANCE_TRAMES trames. Si KIKAN_SIEM_TLS_PAR_LOT=true est active
pour un collecteur valide, un lot passe par une seule connexion TLS, close en ordre
(RFC 5425), et le curseur n'avance qu'apres reception du close_notify cote collecteur
(garantie sur les coupures detectees, sans prouver la reception complete cote collecteur) :
une coupure renvoie tout le lot (doublons bornes a LOT_MAX, a dedoublonner par seq), en
lots plus petits jusqu'au rattrapage. En UDP et TCP, le curseur avance toutes les
PERSISTANCE_TRAMES trames. Une panne ou une lenteur du SIEM ne bloque ni ne fait echouer
l'ecriture du journal ni les requetes HTTP. UDP ne garantit pas la livraison.

Chaque ligne n'est envoyee que si sa signature est juste et si elle suit la derniere ligne exportee, dont l'empreinte est
gardee dans un point signe (`siem_point_exporte`). Sinon l'export s'arrete jusqu'a une reprise signee du journal
(audit_reprise.py). Tout rang non envoye (reprise, purge, trou persistant, curseur perdu) est annonce au SIEM par une trame
"trou-export" avant que le curseur ne le depasse.

Sans evenement a envoyer, une trame "signal-vie" sans donnee personnelle part tous les
KIKAN_SIEM_SIGNAL_VIE_SEC (0 = desactive) pour que le SIEM detecte un silence anormal.
"""
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import logging
import os
import socket
import ssl
import threading
import time
import uuid

from . import netguard

log = logging.getLogger("kikan.siem")

PROTOCOLES_VALIDES = frozenset({"udp", "tcp", "tls"})
# Identifiant d'entreprise prive reserve a la documentation/exemples (RFC 5424 / RFC 5612, IANA PEN 32473).
SD_ID = "kikan@32473"
FACILITE_AUTHPRIV = 10  # security/authorization (RFC 5424 section 6.2.1)
SEVERITE_AVERTISSEMENT = 4
SEVERITE_INFO = 6
ACTIONS_ALERTE = frozenset({
    "confirmation_signalee",
    "rapport_revue_altere",
    "login_fail",
    "login_locked",
    "jeton_api_adresse_refusee",
    "audit_chaine_reprise",
    "audit_perte",
    "audit_attente_alteree",
})
_INTERVALLE_LOG_SEC = 60.0
# Export rejouable : la table audit_log est la file persistante (le rang chaine_seq sert de cle).
CLE_CURSEUR = "siem_derniere_seq"
CLE_POINT = "siem_point_exporte"  # position signee (audit_chaine.PointExport), qui fait foi sur le curseur
CLE_INITIALISE = "siem_curseur_initialise"
CLE_VERROU = "siem_exportateur"
LOT_MAX = 100
SUCCES_AVANT_AGRANDIR = 10  # lots reduits reussis de suite avant de doubler leur taille
SUCCES_REQUIS_MAX = 640  # plafond de cet espacement : la pleine taille revient apres la levee d'un quota
PERSISTANCE_TRAMES = 10
PERSISTANCE_SEC = 1.0
ATTENTE_SEC = 0.5
BACKOFF_MIN_SEC = 30.0
BACKOFF_MAX_SEC = 60.0
CONTROLE_ESPACEMENT_SEC = 900.0  # controle complet d'un journal rompu, sauf nouvelle reprise
TROU_DELAI_SEC = 60.0
DELAI_ALERTE_EN_ATTENTE_SEC = 0.1
VERROU_DUREE_SEC = 90.0  # > BACKOFF_MAX_SEC (60 s) : le bail ne peut expirer pendant l'attente de reprise
VERROU_RENOUVELLE_SEC = 10.0
TROU_ATTENTE_SEC = 0.2
FENETRE_DEBIT_SEC = 0.1


@dataclass(frozen=True)
class EntreeSiem:
    """Instantane minimal d'une entree d'audit validee en base (sans champ libre `detail`)."""
    id: int | None
    ts: datetime
    actor: str
    action: str
    target: str | None = None
    status: int | None = None
    ip: str | None = None
    confirme_par: str | None = None
    chaine_seq: int | None = None
    chaine_empreinte: str | None = None


@dataclass(frozen=True)
class Trou:
    """Rangs que le SIEM ne recevra pas (None : inconnu)."""
    cause: str  # reprise, purge, trou ou curseur_absent
    du: int | None
    au: int | None
    lignes: int | None  # lignes encore en base mais non envoyees
    rang_suivant: int


@dataclass(frozen=True)
class ConfigSiem:
    actif: bool = False
    hote: str = ""
    port: int = 6514
    protocole: str = "tls"
    ca_bundle: str = ""
    timeout_sec: float = 3.0
    queue_max: int = 1000  # nom historique (KIKAN_SIEM_QUEUE_MAX) : plafond de debit, trames par seconde
    app_name: str = "kikan"
    hostname: str = "-"
    cert_client: str = field(default="", repr=False)
    cle_client: str = field(default="", repr=False)
    mtls_obligatoire: bool = False
    nom_serveur: str = ""
    fenetre_alerte_ms: int = 50
    seuil_alerte_retard_sec: int = 900
    signal_vie_sec: int = 300
    tls_par_lot: bool = False
    categorie_erreur: str | None = None
    contexte_tls: ssl.SSLContext | None = field(default=None, repr=False, compare=False)


def _nettoyer_printusascii(valeur: str | None, max_len: int, defaut: str = "-") -> str:
    """RFC 5424 PRINTUSASCII (0x21..0x7E), sans espace ni caractere de controle."""
    brut = (valeur or "").strip()
    if not brut:
        return defaut
    propre = "".join(c if 33 <= ord(c) <= 126 else "_" for c in brut)
    propre = propre[:max_len]
    return propre or defaut


def _echapper_sd_param(valeur: str) -> str:
    """RFC 5424 section 6.3.3 : echappe \\, \" et ] et retire les caracteres de controle (anti-injection syslog)."""
    propre = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in valeur)
    return propre.replace("\\", "\\\\").replace('"', '\\"').replace("]", "\\]")


def _nettoyer_msg(valeur: str) -> str:
    """Retire CR, LF, NUL et caracteres de controle du texte libre MSG (anti-injection de lignes syslog)."""
    return "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in valeur)


def entier_borne_env(nom: str, defaut: int, mini: int, maxi: int) -> int:
    brut = (os.environ.get(nom) or "").strip()
    if not brut:
        return defaut
    try:
        val = int(brut)
    except ValueError:
        log.warning("%s invalide : valeur par defaut %d retenue", nom, defaut)
        return defaut
    if val < mini or val > maxi:
        log.warning("%s hors bornes [%d, %d] : valeur ramenee a la borne la plus proche", nom, mini, maxi)
    return max(mini, min(maxi, val))


def _bool_env(nom: str) -> bool:
    return (os.environ.get(nom) or "").strip().lower() in ("1", "true", "oui", "yes")


def demande_actif() -> bool:
    """L'export est demande actif, independamment de la validite de sa configuration."""
    return _bool_env("KIKAN_SIEM_ACTIF")


class _FermeturePrematuree(Exception):
    """Connexion TLS fermee avant la fin de la fenetre d'alerte, sans alerte."""


class _FinNonConfirmee(_FermeturePrematuree):
    """Le collecteur n'a pas ferme la connexion a son tour apres le close_notify."""


def _certificat_client_valide(cfg: ConfigSiem) -> bool | None:
    """Validite du certificat client local, pour distinguer un refus pour expiration d'un autre refus."""
    if not cfg.cert_client:
        return None
    try:
        from cryptography import x509
        with open(cfg.cert_client, "rb") as fichier:
            cert = x509.load_pem_x509_certificate(fichier.read())
        maintenant = datetime.now(timezone.utc)
        debut = getattr(cert, "not_valid_before_utc", None) or cert.not_valid_before.replace(tzinfo=timezone.utc)
        fin = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after.replace(tzinfo=timezone.utc)
        return debut <= maintenant <= fin
    except Exception:  # noqa: BLE001 (classification seulement, aucun secret journalise)
        return None


def classer_erreur(exc: BaseException, cfg: ConfigSiem | None = None) -> str:
    """Categorie non sensible d'une erreur SIEM (jamais de contenu de cle ni de chemin)."""
    if isinstance(exc, _ChaineRompue):
        return "chaine_rompue"
    if isinstance(exc, _FinNonConfirmee):
        return "fermeture_non_confirmee"
    if isinstance(exc, _FermeturePrematuree):
        if cfg is not None and _certificat_client_valide(cfg) is False:
            return "certificat_client_expire"
        return "fermeture_prematuree"
    if isinstance(exc, ssl.SSLCertVerificationError):
        code = getattr(exc, "verify_code", None)
        message = f"{getattr(exc, 'verify_message', '') or ''} {exc}".lower()
        if code in (9, 10) or "expired" in message or "not yet valid" in message:
            return "certificat_serveur_expire"
        if code in (62, 64) or "hostname mismatch" in message or "ip address mismatch" in message:
            return "nom_serveur_invalide"
        return "ac_inconnue"
    if isinstance(exc, ssl.SSLError):
        raison = str(getattr(exc, "reason", "") or "").upper()
        if isinstance(exc, ssl.SSLEOFError) or "UNEXPECTED_EOF" in raison:
            if cfg is not None and _certificat_client_valide(cfg) is False:
                return "certificat_client_expire"
            return "fermeture_prematuree"
        if "KEY_VALUES_MISMATCH" in raison:
            return "cle_non_appariee"
        if "CERTIFICATE_EXPIRED" in raison or "CERTIFICATE_NOT_YET_VALID" in raison:
            return "certificat_client_expire"
        if any(
            marque in raison
            for marque in (
                "BAD_CERTIFICATE", "CERTIFICATE_REQUIRED", "CERTIFICATE_UNKNOWN",
                "UNKNOWN_CA", "UNSUPPORTED_CERTIFICATE",
            )
        ):
            if cfg is not None and _certificat_client_valide(cfg) is False:
                return "certificat_client_expire"
            return "certificat_refuse"
        if "CERTIFICATE_VERIFY_FAILED" in raison:
            return "ac_inconnue"
        if cfg is not None and _certificat_client_valide(cfg) is False:
            return "certificat_client_expire"
        return "autre"
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return "certificat_absent"
    if isinstance(exc, (ConnectionError, TimeoutError, socket.timeout, OSError)):
        return "reseau"
    return "autre"


def _construire_contexte_tls(cfg: ConfigSiem) -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=cfg.ca_bundle or None)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    if cfg.cert_client or cfg.cle_client:
        ctx.load_cert_chain(certfile=cfg.cert_client, keyfile=cfg.cle_client)
    return ctx


def charger_config() -> ConfigSiem:
    """Lit la configuration SIEM depuis l'environnement (desactivee par defaut)."""
    actif = demande_actif()
    hote = (os.environ.get("KIKAN_SIEM_HOTE") or "").strip()
    proto = (os.environ.get("KIKAN_SIEM_PROTOCOLE") or "tls").strip().lower()
    if proto not in PROTOCOLES_VALIDES:
        log.warning("KIKAN_SIEM_PROTOCOLE invalide (%r) : export SIEM desactive", proto)
        return ConfigSiem(actif=False)
    port_defaut = 6514 if proto == "tls" else 514
    port = entier_borne_env("KIKAN_SIEM_PORT", port_defaut, 1, 65535)
    timeout_sec = float(entier_borne_env("KIKAN_SIEM_TIMEOUT_SEC", 3, 1, 15))
    queue_max = entier_borne_env("KIKAN_SIEM_QUEUE_MAX", 1000, 10, 10000)
    ca_bundle = (os.environ.get("KIKAN_SIEM_CA_BUNDLE") or "").strip()
    cert_client = (os.environ.get("KIKAN_SIEM_CERT_CLIENT") or "").strip()
    cle_client = (os.environ.get("KIKAN_SIEM_CLE_CLIENT") or "").strip()
    mtls_obligatoire = _bool_env("KIKAN_SIEM_MTLS_OBLIGATOIRE")
    tls_par_lot = _bool_env("KIKAN_SIEM_TLS_PAR_LOT")
    nom_serveur = (os.environ.get("KIKAN_SIEM_NOM_SERVEUR") or "").strip()
    fenetre_alerte_ms = entier_borne_env("KIKAN_SIEM_FENETRE_ALERTE_MS", 50, 10, 1000)
    seuil_alerte_retard_sec = entier_borne_env("KIKAN_SIEM_ALERTE_RETARD_SEC", 900, 0, 86400)
    signal_vie_sec = entier_borne_env("KIKAN_SIEM_SIGNAL_VIE_SEC", 300, 0, 86400)
    app_name = _nettoyer_printusascii(os.environ.get("KIKAN_SIEM_APP_NAME"), 48, "kikan")
    hote_local = (os.environ.get("KIKAN_SIEM_HOSTNAME") or "").strip() or socket.gethostname()
    hostname = _nettoyer_printusascii(hote_local, 255, "-")
    if actif and not hote:
        log.warning("KIKAN_SIEM_ACTIF=true mais KIKAN_SIEM_HOTE est vide : export SIEM desactive")
        actif = False
    if actif and mtls_obligatoire and proto != "tls":
        log.warning(
            "Export SIEM : KIKAN_SIEM_MTLS_OBLIGATOIRE exige le protocole tls (protocole=%s) : export desactive",
            proto,
        )
        actif = False
    if actif and proto == "tls":
        if bool(cert_client) != bool(cle_client):
            log.warning(
                "Export SIEM : KIKAN_SIEM_CERT_CLIENT et KIKAN_SIEM_CLE_CLIENT doivent etre renseignes ensemble : "
                "export desactive"
            )
            actif = False
        elif mtls_obligatoire and not cert_client:
            log.warning(
                "Export SIEM : certificat client absent (KIKAN_SIEM_CERT_CLIENT/KIKAN_SIEM_CLE_CLIENT) alors que "
                "KIKAN_SIEM_MTLS_OBLIGATOIRE=true : export desactive"
            )
            actif = False
    cfg = ConfigSiem(
        actif=actif,
        hote=hote,
        port=port,
        protocole=proto,
        ca_bundle=ca_bundle,
        timeout_sec=timeout_sec,
        queue_max=queue_max,
        app_name=app_name,
        hostname=hostname,
        cert_client=cert_client,
        cle_client=cle_client,
        mtls_obligatoire=mtls_obligatoire,
        nom_serveur=nom_serveur,
        fenetre_alerte_ms=fenetre_alerte_ms,
        seuil_alerte_retard_sec=seuil_alerte_retard_sec,
        signal_vie_sec=signal_vie_sec,
        tls_par_lot=tls_par_lot,
    )
    if actif and proto == "tls":
        try:
            contexte = _construire_contexte_tls(cfg)
        except Exception as exc:  # noqa: BLE001 (refus par defaut, sans secret ni chemin dans le journal)
            categorie = classer_erreur(exc, cfg)
            log.warning("Export SIEM : configuration TLS refusee (%s) : export desactive", categorie)
            return replace(cfg, actif=False, categorie_erreur=categorie)
        return replace(cfg, contexte_tls=contexte)
    return cfg


def _moteur_db():
    """Moteur SQLAlchemy de l'application (import differe pour eviter un cycle au chargement)."""
    from .db import engine
    return engine


def _lire_position_siem(session) -> tuple[int | None, int | None]:
    """Curseur et retard (tete - curseur) en lecture seule, sans jamais lever ni bloquer le rapport."""
    from sqlalchemy import func
    from sqlmodel import select
    from .models import AuditLog, Setting
    try:
        tete = int(session.exec(select(func.max(AuditLog.chaine_seq))).one() or 0)
        row = session.get(Setting, CLE_CURSEUR)
        if row is None:
            return None, None
        curseur = int((row.value or "").strip())
        if curseur < 0 or curseur > tete:
            return None, None
        return curseur, tete - curseur
    except Exception:  # noqa: BLE001 (etat de sante : jamais d'erreur sur le rapport d'integrite)
        return None, None


def _position_siem(session=None) -> tuple[int | None, int | None]:
    if session is not None:
        return _lire_position_siem(session)
    try:
        from sqlmodel import Session
        with Session(_moteur_db()) as s:
            return _lire_position_siem(s)
    except Exception:  # noqa: BLE001 (base indisponible : signal de vie inconnu, pas de rupture)
        return None, None


def _horodatage_utc(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _trames_par_fenetre(cfg: ConfigSiem) -> int:
    """Trames autorisees par fenetre de 0,1 s pour KIKAN_SIEM_QUEUE_MAX trames par seconde."""
    return max(1, int(max(1, int(cfg.queue_max)) * FENETRE_DEBIT_SEC))


def _format_verrou(proprietaire: str, expire: float) -> str:
    return f"{expire:.6f}|{proprietaire}"


def _lire_verrou(valeur: str | None) -> tuple[str, float] | None:
    if not valeur:
        return None
    try:
        expire, proprietaire = valeur.split("|", 1)
        return proprietaire, float(expire)
    except (TypeError, ValueError):
        return None


def rang_exporte(session, plafond: int) -> int:
    """Plus grand rang deja envoye. Le curseur n'est pas signe : une valeur demesuree est ignoree."""
    from . import audit_chaine
    from .models import Setting
    point = audit_chaine.lire_point_export(session)
    row = session.get(Setting, CLE_CURSEUR)
    try:
        curseur = int((row.value if row is not None else None) or 0)
    except ValueError:
        curseur = 0
    return max(point.seq if point is not None else 0, curseur if curseur < plafond else 0)


def reprise_annoncee(session, segment) -> bool:
    """Vrai si l'export a depasse la derniere reprise du journal, ou vient d'annoncer les lignes qu'elle laisse derriere elle."""
    from . import audit_chaine
    point = audit_chaine.lire_point_export(session)
    return point is not None and (point.seq >= segment.reprise.chaine_seq or point == _point_avant_reprise(segment))


def _point_avant_reprise(segment):
    from . import audit_chaine
    return audit_chaine.PointExport(segment.reprise.chaine_seq - 1, segment.id_max, audit_chaine.REPRISE)


def _point_apres(entree: EntreeSiem):
    from . import audit_chaine
    return audit_chaine.PointExport(int(entree.chaine_seq), int(entree.id), entree.chaine_empreinte)


def _tete_journal() -> int:
    from sqlalchemy import func
    from sqlmodel import Session, select
    from .models import AuditLog
    with Session(_moteur_db()) as session:
        return int(session.exec(select(func.max(AuditLog.chaine_seq))).one() or 0)


def _initialiser_curseur(apres_annonce: int | None = None) -> bool:
    """Premiere activation : curseur = tete courante. Curseur supprime ensuite : repris du point signe ; sans ce point, rend False
    tant que la perte n'est pas annoncee au SIEM (`apres_annonce` = rang alors annonce)."""
    from sqlalchemy import func
    from sqlalchemy.exc import IntegrityError
    from sqlmodel import Session, select
    from . import audit_chaine
    from .models import AuditLog, Setting

    with Session(_moteur_db()) as session:
        row = session.get(Setting, CLE_CURSEUR)
        marqueur = session.get(Setting, CLE_INITIALISE)
        if row is not None:
            if marqueur is None:
                session.add(Setting(key=CLE_INITIALISE, value="1"))
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()
            return True
        tete = session.exec(select(func.max(AuditLog.chaine_seq))).one()
        tete = int(tete or 0)
        point = audit_chaine.lire_point_export(session)
        if point is not None:
            tete = point.seq
        elif marqueur is not None:
            if apres_annonce is None:
                return False
            tete = apres_annonce
        if marqueur is not None:
            log.warning("Export SIEM : curseur %s absent alors que l'export avait deja ete initialise : reprise au rang %d (%s)",
                        CLE_CURSEUR, tete, "point signe, sans perte" if point else "des evenements ont pu etre perdus")
        session.add(Setting(key=CLE_CURSEUR, value=str(int(tete or 0))))
        if marqueur is None:
            session.add(Setting(key=CLE_INITIALISE, value="1"))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        return True


def formater_rfc5424(entree: EntreeSiem, cfg: ConfigSiem) -> bytes:
    """Formate une entree d'audit minimisee en trame syslog RFC 5424 UTF-8 (jamais de champ `detail`)."""
    alerte = (entree.status is not None and entree.status >= 400) or entree.action in ACTIONS_ALERTE
    severite = SEVERITE_AVERTISSEMENT if alerte else SEVERITE_INFO
    msgid = _nettoyer_printusascii(entree.action, 32, "-")

    params: list[tuple[str, str]] = []
    if entree.id is not None:
        params.append(("id", str(entree.id)))
    if entree.chaine_seq is not None:
        params.append(("seq", str(entree.chaine_seq)))
    if entree.chaine_empreinte:
        params.append(("hash", entree.chaine_empreinte))
    params.append(("actor", entree.actor))
    params.append(("action", entree.action))
    if entree.target:
        params.append(("target", entree.target))
    if entree.status is not None:
        params.append(("status", str(entree.status)))
    if entree.ip:
        params.append(("ip", entree.ip))
    if entree.confirme_par:
        params.append(("confirme_par", entree.confirme_par))

    sd_body = " ".join(f'{k}="{_echapper_sd_param(v)}"' for k, v in params)
    sd = f"[{SD_ID} {sd_body}]" if sd_body else "-"

    msg_parts = [f"action={entree.action}", f"actor={entree.actor}"]
    if entree.status is not None:
        msg_parts.append(f"status={entree.status}")
    if entree.chaine_seq is not None:
        msg_parts.append(f"seq={entree.chaine_seq}")
    msg = _nettoyer_msg(" ".join(msg_parts))

    return _trame_rfc5424(cfg, severite, entree.ts, msgid, sd, msg)


def _trame_rfc5424(cfg: ConfigSiem, severite: int, ts: datetime, msgid: str, sd: str, msg: str) -> bytes:
    pri = FACILITE_AUTHPRIV * 8 + severite
    ts_utc = ts.replace(tzinfo=None).isoformat(timespec="microseconds") + "Z"
    trame = f"<{pri}>1 {ts_utc} {cfg.hostname} {cfg.app_name} {os.getpid()} {msgid} {sd} {msg}"
    return trame.encode("utf-8")


def formater_signal_vie(cfg: ConfigSiem, curseur: int) -> bytes:
    """Trame de battement de coeur : intervalle annonce et curseur seulement, aucune donnee personnelle.

    Le MSGID porte un trait d'union pour ne pas se confondre avec une action d'audit ; le parametre
    s'appelle `curseur` et non `seq` pour ne pas perturber le dedoublonnage cote SIEM.
    """
    sd = f'[{SD_ID} intervalle="{cfg.signal_vie_sec}" curseur="{curseur}"]'
    return _trame_rfc5424(cfg, SEVERITE_INFO, datetime.now(timezone.utc), "signal-vie", sd, "signal de vie")


def formater_trou(cfg: ConfigSiem, trou: Trou) -> bytes:
    """Annonce des rangs non envoyes : compteurs seulement, aucun contenu ni donnee personnelle."""
    valeurs = {"cause": trou.cause, "du": trou.du, "au": trou.au, "lignes_non_envoyees": trou.lignes, "rang_suivant": trou.rang_suivant}
    sd = " ".join(f'{cle}="{"inconnu" if valeur is None else valeur}"' for cle, valeur in valeurs.items())
    return _trame_rfc5424(cfg, SEVERITE_AVERTISSEMENT, datetime.now(timezone.utc), "trou-export", f"[{SD_ID} {sd}]",
                          "rangs du journal d'audit non envoyes")


def _comptage_octets(trame: bytes) -> bytes:
    return f"{len(trame)} ".encode("ascii") + trame


def envoyer_trame(trame: bytes, cfg: ConfigSiem) -> None:
    """Envoie une trame RFC 5424 via netguard (epinglage DNS + politique reseau prive).

    - UDP : RFC 5426 (un datagramme par message)
    - TCP : RFC 6587 (comptage d'octets : "<longueur> <trame>")
    - TLS : RFC 5425 (mode historique par defaut, ou connexion par lot si tls_par_lot)
    """
    if cfg.protocole == "udp":
        cibles = netguard.resoudre_cible(cfg.hote, cfg.port, socktype=socket.SOCK_DGRAM)
        netguard.envoyer_udp_epingle(cibles, trame, timeout=cfg.timeout_sec)
        return
    if cfg.protocole == "tls" and cfg.tls_par_lot:
        envoyer_lot_tls([trame], cfg)
        return

    charge = _comptage_octets(trame)
    cibles = netguard.resoudre_cible(cfg.hote, cfg.port, socktype=socket.SOCK_STREAM)
    sock = netguard.connecter_epingle(cibles, timeout=cfg.timeout_sec)
    try:
        if cfg.protocole == "tls":
            ctx = cfg.contexte_tls if cfg.contexte_tls is not None else _construire_contexte_tls(cfg)
            tls_sock = ctx.wrap_socket(sock, server_hostname=cfg.nom_serveur or cfg.hote)
            try:
                tls_sock.settimeout(cfg.timeout_sec)
                _envoyer_tls(tls_sock, charge)
                _lire_alerte_bornee(tls_sock, cfg.fenetre_alerte_ms / 1000.0)
            finally:
                tls_sock.close()
        else:
            sock.sendall(charge)
    finally:
        sock.close()


def envoyer_lot_tls(trames: Iterable[bytes], cfg: ConfigSiem) -> None:
    """RFC 5425 : une seule connexion TLS (certificat et nom d'hote verifies) pour toutes les trames.

    Ne rend la main qu'une fois la connexion fermee aussi cote collecteur : l'appelant ne doit rien
    tenir pour envoye quand une exception remonte, meme pour les premieres trames.
    """
    cibles = netguard.resoudre_cible(cfg.hote, cfg.port, socktype=socket.SOCK_STREAM)
    sock = netguard.connecter_epingle(cibles, timeout=cfg.timeout_sec)
    try:
        ctx = cfg.contexte_tls if cfg.contexte_tls is not None else _construire_contexte_tls(cfg)
        tls_sock = ctx.wrap_socket(sock, server_hostname=cfg.nom_serveur or cfg.hote)
        try:
            fenetre_sec = cfg.fenetre_alerte_ms / 1000.0
            # Refus du certificat client (TLS 1.3) lu avant toute trame : des donnees non lues par le
            # serveur provoqueraient un RST qui ecrase l'alerte ; un refus vu ici ne laisse partir aucune trame.
            _lire_alerte_bornee(tls_sock, fenetre_sec)
            for trame in trames:
                tls_sock.settimeout(cfg.timeout_sec)
                _envoyer_tls(tls_sock, _comptage_octets(trame))
            _lire_alerte_bornee(tls_sock, fenetre_sec)
            _fermer_en_ordre(tls_sock, cfg.timeout_sec)
        finally:
            tls_sock.close()
    finally:
        sock.close()


def _lever_alerte_en_attente(tls_sock: ssl.SSLSocket) -> None:
    """Apres un envoi coupe : leve l'alerte TLS du collecteur si elle attend d'etre lue, sinon ne conclut rien.

    En TLS 1.3, un collecteur qui refuse le certificat client envoie son alerte puis coupe : l'envoi peut echouer sur la
    coupure avant que l'alerte, deja recue, ait ete lue. Seule une alerte compte ; une coupure seche garde son erreur."""
    try:
        tls_sock.settimeout(DELAI_ALERTE_EN_ATTENTE_SEC)
        tls_sock.recv(1)
    except ssl.SSLError as exc:
        if "ALERT" in str(exc.reason or ""):
            raise
    except OSError:
        pass


def _envoyer_tls(tls_sock: ssl.SSLSocket, charge: bytes) -> None:
    try:
        tls_sock.sendall(charge)
    except OSError:
        _lever_alerte_en_attente(tls_sock)
        raise


def _fermer_en_ordre(tls_sock: ssl.SSLSocket, delai_sec: float) -> None:
    """RFC 5425 section 4.4 : close_notify, puis attente du close_notify cote collecteur.

    Un collecteur qui ferme en EOF sans close_notify, coupe en RST ou ne repond pas dans le delai
    imparti echoue. Ce n'est pas un accuse de reception : meme un close_notify recu ne prouve pas
    la reception complete cote collecteur ; la garantie porte sur les coupures detectees.
    """
    tls_sock.settimeout(delai_sec)
    try:
        tls_sock.unwrap()
    except ssl.SSLEOFError as exc:
        raise _FermeturePrematuree() from exc
    except ssl.SSLError:
        raise
    except TimeoutError as exc:
        raise _FinNonConfirmee() from exc
    except OSError as exc:
        _lever_alerte_en_attente(tls_sock)
        raise _FermeturePrematuree() from exc


def _lire_alerte_bornee(tls_sock: ssl.SSLSocket, fenetre_sec: float) -> None:
    """Lit la fenetre d'alerte post-handshake : alerte levee, fermeture prematuree rejetee, silence = envoi."""
    if fenetre_sec <= 0:
        return
    echeance = time.monotonic() + fenetre_sec
    while True:
        reste = echeance - time.monotonic()
        if reste <= 0:
            return
        tls_sock.settimeout(reste)
        try:
            donnees = tls_sock.recv(1)
        except TimeoutError:
            return
        except ssl.SSLEOFError as exc:
            raise _FermeturePrematuree() from exc
        except ssl.SSLError:
            raise
        except OSError as exc:
            raise _FermeturePrematuree() from exc
        if not donnees:
            raise _FermeturePrematuree()


class _ErreurCurseur(Exception):
    """Curseur SIEM illisible, incoherent ou modifie concurremment : alerte, pas de remise a zero."""


class _ChaineRompue(_ErreurCurseur):
    """La suite du journal ne prolonge pas de facon prouvee ce qui a ete exporte : arret jusqu'a une reprise signee."""


class _Interrompu(Exception):
    """Arret demande pendant un envoi : le curseur n'avance pas au-dela des trames validees."""


class _VerrouPerdu(Exception):
    """Cet exportateur n'est plus le proprietaire du verrou en base."""


class ExpediteurSiem:
    """Export SIEM rejouable depuis audit_log : lots lus hors transaction, envoi hors verrou, curseur CAS."""

    def __init__(self, cfg: ConfigSiem | None = None):
        self._lock = threading.Lock()
        self._cfg = cfg if cfg is not None else charger_config()
        self._dernier_envoi_reussi: float | None = None
        self._categorie_erreur: str | None = self._cfg.categorie_erreur
        self._depuis = time.time()
        self._dernier_log_retard = 0.0
        self._derniere_emission = time.monotonic()
        self._taille_lot = LOT_MAX
        self._lot_entame = False
        self._succes_reduits = 0
        self._succes_requis = SUCCES_AVANT_AGRANDIR
        self._essai_agrandi = False
        if self._cfg.actif and self._cfg.protocole == "tls" and self._cfg.contexte_tls is None:
            try:
                self._cfg = replace(self._cfg, contexte_tls=_construire_contexte_tls(self._cfg))
            except Exception as exc:  # noqa: BLE001 (refus par defaut, sans secret ni chemin dans le journal)
                categorie = classer_erreur(exc, self._cfg)
                self._categorie_erreur = categorie
                log.warning("Export SIEM : configuration TLS refusee (%s) : export desactive", categorie)
                self._cfg = replace(self._cfg, actif=False, categorie_erreur=categorie)
        self._worker: threading.Thread | None = None
        self._arret = threading.Event()
        self._reveil = threading.Event()
        self._envoyes = 0
        self._abandonnes = 0
        self._echecs = 0
        self._dernier_log_echec = 0.0
        self._backoff = 0.0
        self._proprietaire = uuid.uuid4().hex
        self._possede_verrou = False
        self._dernier_etat_verrou = "absent"
        self._dernier_renouvellement = 0.0
        self._curseur_pret = False
        self._trou: tuple[int, int, float] | None = None
        self._controle_refuse: tuple[int, float] | None = None  # reprises connues, heure du prochain controle complet
        self._debit_fenetre_debut = 0.0
        self._debit_envoyes = 0

    @property
    def config(self) -> ConfigSiem:
        return self._cfg

    def _assurer_fil(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._arret.clear()
        self._worker = threading.Thread(target=self._boucle, name="kikan-siem", daemon=True)
        self._worker.start()

    def _tenter_verrou(self) -> tuple[bool, str]:
        """Verrou non bloquant (FOR UPDATE SKIP LOCKED) ; distingue ligne absente et verrou deja pris."""
        from sqlalchemy.exc import IntegrityError
        from sqlmodel import Session, select
        from .models import Setting

        maintenant = time.time()
        nouveau = _format_verrou(self._proprietaire, maintenant + VERROU_DUREE_SEC)
        with Session(_moteur_db()) as session:
            # Bail Setting (rang 7, ordre_verrous.py) : verrou de ligne tenu seulement le temps de cette transaction courte.
            row = session.exec(
                select(Setting).where(Setting.key == CLE_VERROU).with_for_update(skip_locked=True)
            ).first()
            if row is None:
                visible = session.get(Setting, CLE_VERROU)
                if visible is not None:
                    return False, "deja_pris"
                session.add(Setting(key=CLE_VERROU, value=nouveau))
                try:
                    session.commit()
                    return True, "absent"
                except IntegrityError:
                    session.rollback()
                    return False, "deja_pris"
            infos = _lire_verrou(row.value)
            if infos is not None and infos[0] != self._proprietaire and infos[1] > maintenant:
                return False, "deja_pris"
            row.value = nouveau
            session.add(row)
            session.commit()
            return True, "libre"

    def _renouveler_verrou(self) -> bool:
        from sqlalchemy import update
        from sqlmodel import Session
        from .models import Setting

        maintenant = time.time()
        with Session(_moteur_db()) as session:
            row = session.get(Setting, CLE_VERROU)
            infos = _lire_verrou(row.value if row is not None else None)
            if row is None or infos is None or infos[0] != self._proprietaire:
                return False
            res = session.execute(
                update(Setting).where(Setting.key == CLE_VERROU, Setting.value == row.value)
                .values(value=_format_verrou(self._proprietaire, maintenant + VERROU_DUREE_SEC))
            )
            if res.rowcount != 1:
                session.rollback()
                return False
            session.commit()
            self._dernier_renouvellement = maintenant
            return True

    def _liberer_verrou(self) -> None:
        from sqlmodel import Session
        from .models import Setting

        with Session(_moteur_db()) as session:
            row = session.get(Setting, CLE_VERROU)
            infos = _lire_verrou(row.value if row is not None else None)
            if row is not None and infos is not None and infos[0] == self._proprietaire:
                session.delete(row)
                session.commit()

    def demarrer(self) -> None:
        """Controle la destination, tente le verrou sans attente, initialise le curseur si premiere activation."""
        if not self._cfg.actif:
            return
        motif = netguard.probleme_hote(self._cfg.hote)
        if motif:
            log.warning("Export SIEM : cible refusee par la politique reseau (%s)", motif)
        try:
            obtenu, etat = self._tenter_verrou()
            self._dernier_etat_verrou = etat
            if obtenu:
                self._possede_verrou = True
                self._dernier_renouvellement = time.time()
                self._curseur_pret = _initialiser_curseur()
            else:
                log.info("Export SIEM : verrou d'exportateur deja pris (%s), ce processus reste en attente", etat)
        except Exception as exc:  # noqa: BLE001 (le fil retentera ; ne bloque pas le demarrage)
            log.warning("Export SIEM : initialisation verrou/curseur impossible (%s)", type(exc).__name__)
        with self._lock:
            self._assurer_fil()
        log.info("Export SIEM actif (protocole=%s, debit_max=%d trames/s)", self._cfg.protocole, int(self._cfg.queue_max))

    def arreter(self, delai_sec: float = 2.0) -> None:
        self._arret.set()
        self._reveil.set()
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=delai_sec)
        if self._possede_verrou and (worker is None or not worker.is_alive()):
            try:
                self._liberer_verrou()
            except Exception:  # noqa: BLE001 (expiration du verrou en secours)
                pass
            self._possede_verrou = False

    def enfiler(self, entree: EntreeSiem) -> bool:
        """Reveille le fil d'export sans jamais bloquer ni lever d'exception (la base fait foi)."""
        if not self._cfg.actif:
            return False
        with self._lock:
            self._assurer_fil()
        self._reveil.set()
        return True

    def _respecter_debit(self) -> None:
        par_fenetre = _trames_par_fenetre(self._cfg)
        maintenant = time.monotonic()
        if self._debit_fenetre_debut == 0.0 or maintenant - self._debit_fenetre_debut >= FENETRE_DEBIT_SEC:
            self._debit_fenetre_debut = maintenant
            self._debit_envoyes = 0
        if self._debit_envoyes >= par_fenetre:
            attente = self._debit_fenetre_debut + FENETRE_DEBIT_SEC - maintenant
            if attente > 0 and self._arret.wait(attente):
                raise _Interrompu()
            self._debit_fenetre_debut = time.monotonic()
            self._debit_envoyes = 0
        self._debit_envoyes += 1

    def _lire_lot(self, limite: int):
        """Lit curseur et lot en transaction courte ; aucune connexion ni verrou n'est garde pendant l'envoi."""
        from sqlmodel import Session, col, select
        from . import audit_chaine
        from .models import AuditLog, Setting

        with Session(_moteur_db()) as session:
            row_curseur = session.get(Setting, CLE_CURSEUR)
            if row_curseur is None:
                return "absent", 0, []
            brut = row_curseur.value or ""
            point = audit_chaine.lire_point_export(session)
            if point is not None and brut != str(point.seq):
                return "position", brut, point
            try:
                curseur = int(brut)
            except ValueError as exc:
                raise _ErreurCurseur("curseur non entier") from exc
            if not 0 <= curseur < audit_chaine.RANG_MAX_REPRISE:
                raise _ErreurCurseur("curseur incoherent")
            if point is None:
                return "position", brut, self._point_de_depart(session, curseur)
            lignes = session.exec(
                select(AuditLog).where(col(AuditLog.chaine_seq) > curseur)
                .order_by(col(AuditLog.chaine_seq).asc()).limit(limite)
            ).all()
            if not lignes:
                if not audit_chaine.export_en_place(session, point):
                    raise _ChaineRompue("derniere ligne exportee absente")
                return "vide", curseur, []
            continues = []
            lien = point.empreinte
            for attendu, ligne in enumerate(lignes, curseur + 1):
                if int(ligne.chaine_seq) != attendu or not audit_chaine.ligne_suit(ligne, lien):
                    break
                continues.append(ligne)
                lien = ligne.chaine_empreinte
            if not continues:
                return self._examiner_discontinuite(session, point, lignes[0])
            entrees = [
                EntreeSiem(
                    id=ligne.id, ts=ligne.ts, actor=ligne.actor, action=ligne.action, target=ligne.target,
                    status=ligne.status, ip=ligne.ip, confirme_par=ligne.confirme_par,
                    chaine_seq=ligne.chaine_seq, chaine_empreinte=ligne.chaine_empreinte,
                )
                for ligne in continues
            ]
            return "lot", curseur, entrees

    def _point_de_depart(self, session, curseur: int):
        """Premier point signe (activation ou mise a jour) : seul un journal controle en entier sert de depart."""
        from sqlmodel import select
        from . import audit_chaine
        from .models import AuditLog

        ancres = audit_chaine.lire_ancres(session)
        segment = audit_chaine.segment_repris(session, ancres)
        reprises = segment.reprises if segment is not None else 0
        if self._controle_refuse is not None:
            reprises_refusees, echeance = self._controle_refuse
            if reprises == reprises_refusees and time.monotonic() < echeance:
                raise _ChaineRompue("journal rompu, prochain controle complet differe")
        if audit_chaine.verifier_chaine(session)["motif_rupture"] not in (None, audit_chaine.RUPTURE_RECONNUE):
            self._controle_refuse = (reprises, time.monotonic() + CONTROLE_ESPACEMENT_SEC)
            raise _ChaineRompue("journal rompu avant le premier point d'export")
        ligne = session.exec(select(AuditLog).where(AuditLog.chaine_seq == curseur)).first()
        if segment is not None and segment.reprise is not None and segment.reprise.chaine_seq > curseur:
            return audit_chaine.PointExport(curseur, 0, "")
        if ligne is not None:
            return audit_chaine.PointExport(curseur, ligne.id, ligne.chaine_empreinte)
        if curseur == 0:
            return audit_chaine.PointExport(0, 0, audit_chaine.GENESIS_HASH)
        return audit_chaine.PointExport(curseur, 0, next(reversed(audit_chaine.empreintes_purgees(ancres, curseur)), ""))

    def _examiner_discontinuite(self, session, point, premiere):
        """La premiere ligne a envoyer ne suit pas la derniere exportee : reprise signee, trou a annoncer, ou arret."""
        from sqlmodel import col, func, select
        from . import audit_chaine
        from .models import AuditLog

        def trou(cause: str, suivant) -> Trou:
            lignes = None
            if point.id:
                lignes = session.exec(select(func.count()).select_from(AuditLog)
                                      .where(col(AuditLog.id) > point.id, col(AuditLog.id) <= suivant.id)).one()
            # Rangs inconnus : position de depart non prouvee, ou lignes perdues dont les rangs avaient deja servi.
            connus = suivant.seq > point.seq and (point.id or cause != "reprise")
            du, au = (point.seq + 1, suivant.seq) if connus else (None, None)
            return Trou(cause, du, au, lignes, suivant.seq + 1)

        ancres = audit_chaine.lire_ancres(session)
        segment = audit_chaine.segment_repris(session, ancres)
        if segment is not None and segment.reprise is not None and segment.reprise.chaine_seq > point.seq:
            suivant = _point_avant_reprise(segment)
            if point != suivant:
                return "reprise", point.seq, (trou("reprise", suivant), suivant)
        rang = int(premiere.chaine_seq)
        if rang == point.seq + 1 or not audit_chaine.ligne_suit(premiere, premiere.chaine_precedent) or \
                premiere.chaine_precedent in audit_chaine.DEBUTS_DE_CHAINE:
            raise _ChaineRompue("la suite du journal ne prolonge pas la derniere ligne exportee")
        purge_connue = premiere.chaine_precedent in audit_chaine.empreintes_purgees(ancres, rang - 1)
        if not purge_connue and not audit_chaine.export_en_place(session, point):
            raise _ChaineRompue("derniere ligne exportee absente")
        suivant = audit_chaine.PointExport(rang - 1, premiere.id - 1, premiere.chaine_precedent)
        return "trou", point.seq, (trou("purge" if purge_connue else "trou", suivant), suivant)

    def _avancer_curseur(self, ancien: int | str, nouveau: int, nb_envoyes: int, point=None) -> None:
        """Transaction courte : CAS du curseur, point signe et renouvellement du verrou, apres envoi hors transaction."""
        from sqlalchemy import update
        from sqlmodel import Session
        from . import audit_chaine
        from .models import Setting

        with Session(_moteur_db()) as session:
            loyer = session.get(Setting, CLE_VERROU)
            infos = _lire_verrou(loyer.value if loyer is not None else None)
            if loyer is None or infos is None or infos[0] != self._proprietaire:
                session.rollback()
                raise _VerrouPerdu()
            res = session.execute(
                update(Setting).where(Setting.key == CLE_CURSEUR, Setting.value == str(ancien))
                .values(value=str(nouveau))
            )
            if res.rowcount != 1:
                session.rollback()
                raise _ErreurCurseur(f"curseur modifie concurremment (attendu {ancien})")
            if point is not None:
                session.merge(Setting(key=CLE_POINT, value=audit_chaine.encoder_point_export(point)))
            maintenant = time.time()
            res_bail = session.execute(
                update(Setting).where(Setting.key == CLE_VERROU, Setting.value == loyer.value)
                .values(value=_format_verrou(self._proprietaire, maintenant + VERROU_DUREE_SEC))
            )
            if res_bail.rowcount != 1:
                session.rollback()
                raise _VerrouPerdu()
            session.commit()
            self._dernier_renouvellement = maintenant
            if nb_envoyes:
                with self._lock:
                    self._envoyes += nb_envoyes

    def _preparer_envoi(self) -> None:
        """Avant chaque trame : arret demande, bail a renouveler, plafond de debit."""
        if self._arret.is_set():
            raise _Interrompu()
        if time.time() - self._dernier_renouvellement >= VERROU_RENOUVELLE_SEC:
            if not self._renouveler_verrou():
                raise _VerrouPerdu()
        self._respecter_debit()

    def _noter_envoi(self) -> None:
        with self._lock:
            self._dernier_envoi_reussi = time.time()
            if self._categorie_erreur == "chaine_rompue":
                self._categorie_erreur = None
            self._derniere_emission = time.monotonic()

    def _trames_du_lot(self, entrees: list[EntreeSiem]):
        for entree in entrees:
            self._preparer_envoi()
            self._lot_entame = True
            yield formater_rfc5424(entree, self._cfg)

    def _envoyer_lot_en_une_connexion(self, entrees: list[EntreeSiem]) -> None:
        self._lot_entame = False
        try:
            envoyer_lot_tls(self._trames_du_lot(entrees), self._cfg)
        except (OSError, _FermeturePrematuree):
            # Un collecteur qui coupe avant la fin (quota par connexion) bloquerait l'export pour
            # toujours : les lots suivants sont reduits de moitie jusqu'au rattrapage. Lot non
            # entame (injoignable, certificat refuse) : la taille ne change pas.
            if self._lot_entame:
                self._taille_lot = max(1, len(entrees) // 2)
                self._succes_reduits = 0
                # Agrandissement rate (quota durable) : les essais suivants s'espacent. Des coupures
                # sans agrandissement entre elles (panne) ne les espacent pas.
                if self._essai_agrandi:
                    self._succes_requis = min(self._succes_requis * 2, SUCCES_REQUIS_MAX)
                    self._essai_agrandi = False
            raise
        self._agrandir_apres_succes()

    def _agrandir_apres_succes(self) -> None:
        """Remonte par paliers sans attendre une file vide, qui peut ne pas venir sous une activite continue."""
        self._essai_agrandi = False
        if self._taille_lot >= LOT_MAX:
            return
        self._succes_reduits += 1
        if self._succes_reduits >= self._succes_requis:
            self._taille_lot = min(LOT_MAX, self._taille_lot * 2)
            self._succes_reduits = 0
            self._essai_agrandi = True

    def _envoyer_lot(self, curseur: int, entrees: list[EntreeSiem]) -> None:
        if self._cfg.protocole == "tls" and self._cfg.tls_par_lot:
            self._envoyer_lot_en_une_connexion(entrees)
            if self._arret.is_set():
                raise _Interrompu()
            self._avancer_curseur(curseur, int(entrees[-1].chaine_seq), len(entrees), _point_apres(entrees[-1]))
            self._noter_envoi()
            return
        dernier_envoi = curseur
        nb_depuis = 0
        dernier_persist = time.monotonic()
        for entree in entrees:
            self._preparer_envoi()
            envoyer_trame(formater_rfc5424(entree, self._cfg), self._cfg)
            self._noter_envoi()
            dernier_envoi = int(entree.chaine_seq)
            point = _point_apres(entree)
            nb_depuis += 1
            if nb_depuis >= PERSISTANCE_TRAMES or (time.monotonic() - dernier_persist) >= PERSISTANCE_SEC:
                self._avancer_curseur(curseur, dernier_envoi, nb_depuis, point)
                curseur = dernier_envoi
                nb_depuis = 0
                dernier_persist = time.monotonic()
        if nb_depuis > 0:
            self._avancer_curseur(curseur, dernier_envoi, nb_depuis, point)

    def _reprendre_pleine_taille(self) -> None:
        self._taille_lot = LOT_MAX
        self._succes_requis = SUCCES_AVANT_AGRANDIR
        self._essai_agrandi = False

    def _annoncer_trou(self, trou: Trou) -> None:
        self._preparer_envoi()
        envoyer_trame(formater_trou(self._cfg, trou), self._cfg)
        self._noter_envoi()
        log.warning("Export SIEM : rangs non envoyes annonces au SIEM (cause=%s, du=%s, au=%s, lignes=%s)",
                    trou.cause, trou.du, trou.au, trou.lignes)

    def _signaler_vie(self, curseur: int) -> None:
        """Signal de vie cote SIEM : ne compte ni comme evenement envoye ni comme dernier envoi reussi."""
        intervalle = self._cfg.signal_vie_sec
        if intervalle <= 0 or time.monotonic() - self._derniere_emission < intervalle:
            return
        self._derniere_emission = time.monotonic()
        try:
            envoyer_trame(formater_signal_vie(self._cfg, curseur), self._cfg)
        except Exception as exc:  # noqa: BLE001 (compte sans attente de reprise : les evenements ne patientent pas)
            self._noter_echec(exc)

    def _cycle(self) -> str:
        if time.time() - self._dernier_renouvellement >= VERROU_RENOUVELLE_SEC:
            if not self._renouveler_verrou():
                raise _VerrouPerdu()
        etat, curseur, donnees = self._lire_lot(self._taille_lot)
        if etat == "absent":
            if not _initialiser_curseur():
                tete = _tete_journal()
                self._annoncer_trou(Trou("curseur_absent", None, tete, None, tete + 1))
                _initialiser_curseur(tete)
            self._curseur_pret = True
            return "vide"
        if etat in ("vide", "lot"):
            self._trou = None
        if etat == "position":
            self._avancer_curseur(curseur, donnees.seq, 0, donnees)
            return "position"
        if etat == "reprise":
            trou, suivant = donnees
            self._annoncer_trou(trou)
            self._avancer_curseur(curseur, suivant.seq, 0, suivant)
            return "trou_franchi"
        if etat == "vide":
            self._reprendre_pleine_taille()
            self._signaler_vie(curseur)
            return "vide"
        if etat == "trou":
            trou, suivant = donnees
            premier, purge_connue = trou.rang_suivant, trou.cause == "purge"
            maintenant = time.monotonic()
            if self._trou is None or self._trou[0] != curseur or self._trou[1] != premier:
                self._trou = (curseur, premier, maintenant)
                log.warning("Export SIEM : rang %d manquant (rang %d deja present) : attente avant de poursuivre",
                            curseur + 1, premier)
            _, _, depuis = self._trou
            ecoule = maintenant - depuis
            # Un rang est attribue sous pg_advisory_xact_lock(4_100_841) tenu jusqu'au commit
            # (audit_chaine.ecrire_entree, audit_chaine.py:268-271, tete lue sous verrou :184-200) ;
            # un rollback libere le verrou sans laisser de rang, reattribue au prochain commit.
            # Un trou visible plus de TROU_DELAI_SEC n'est donc pas une transaction lente mais une
            # anomalie (purge, restauration, ecriture directe) : le franchir avec alerte est legitime
            # (un export bloque pour toujours apres une restauration serait pire).
            if purge_connue or ecoule >= TROU_DELAI_SEC:
                raison = "connu par purge/ancrage" if purge_connue else f"persistant depuis {ecoule:.0f} s"
                log.warning("Export SIEM : trou de sequence %d..%d (%s) : franchi avec alerte, curseur avance a %d",
                            curseur + 1, premier - 1, raison, premier - 1)
                self._annoncer_trou(trou)
                self._trou = None
                self._avancer_curseur(curseur, premier - 1, 0, suivant)
                return "trou_franchi"
            return "trou_attente"
        self._envoyer_lot(curseur, donnees)
        return "envoye"

    def _noter_echec(self, exc: BaseException) -> None:
        maintenant = time.monotonic()
        categorie = classer_erreur(exc, self._cfg)
        with self._lock:
            self._echecs += 1
            self._categorie_erreur = categorie
            total = self._echecs
            signaler = (maintenant - self._dernier_log_echec) >= _INTERVALLE_LOG_SEC
            if signaler:
                self._dernier_log_echec = maintenant
        if signaler:
            log.warning(
                "Export SIEM : echec d'envoi ou de curseur (%s, categorie=%s, protocole=%s, echecs=%d)",
                type(exc).__name__, categorie, self._cfg.protocole, total,
            )

    def _boucle(self) -> None:
        while not self._arret.is_set():
            try:
                if not self._possede_verrou:
                    obtenu, etat = self._tenter_verrou()
                    self._dernier_etat_verrou = etat
                    if not obtenu:
                        self._reveil.wait(ATTENTE_SEC)
                        self._reveil.clear()
                        continue
                    self._possede_verrou = True
                    self._dernier_renouvellement = time.time()
                if not self._curseur_pret:
                    _initialiser_curseur()  # False : le cycle annonce la perte du curseur
                    self._curseur_pret = True
                etat_cycle = self._cycle()
                self._backoff = 0.0
                if etat_cycle in ("vide", "trou_attente"):
                    if time.time() - self._dernier_renouvellement >= VERROU_RENOUVELLE_SEC:
                        if not self._renouveler_verrou():
                            raise _VerrouPerdu()
                    duree = TROU_ATTENTE_SEC if etat_cycle == "trou_attente" else ATTENTE_SEC
                    self._reveil.wait(duree)
                    self._reveil.clear()
            except _Interrompu:
                break
            except _VerrouPerdu:
                self._possede_verrou = False
                log.warning("Export SIEM : verrou d'exportateur perdu, reprise en attente")
                self._arret.wait(ATTENTE_SEC)
            except Exception as exc:  # noqa: BLE001 (une panne SIEM ne doit jamais arreter le fil)
                self._noter_echec(exc)
                self._backoff = min(BACKOFF_MAX_SEC, self._backoff * 2 if self._backoff > 0 else BACKOFF_MIN_SEC)
                self._arret.wait(self._backoff)

    def _a_jour(self) -> bool:
        from sqlalchemy import func
        from sqlmodel import Session, select
        from .models import AuditLog, Setting

        try:
            with Session(_moteur_db()) as session:
                row = session.get(Setting, CLE_CURSEUR)
                tete = int(session.exec(select(func.max(AuditLog.chaine_seq))).one() or 0)
                if row is None:
                    return False
                return int((row.value or "").strip()) >= tete
        except Exception:  # noqa: BLE001 (base indisponible : pas encore a jour)
            return False

    def vider(self, timeout_sec: float = 3.0) -> bool:
        """Attend que les rangs en attente soient envoyes (ou qu'une tentative en echec ait eu lieu)."""
        if not self._cfg.actif:
            return True
        limite = time.monotonic() + timeout_sec
        echecs0 = self._echecs
        while time.monotonic() < limite:
            if self._a_jour() or self._echecs > echecs0:
                return True
            time.sleep(0.02)
        return False

    def etat(self, session=None) -> dict:
        """Compteurs et signal de vie en lecture seule (jamais d'hote, de port, de chemin ni de secret)."""
        curseur, retard = _position_siem(session) if (self._cfg.actif or session is not None) else (None, None)
        with self._lock:
            maintenant = time.time()
            dernier = self._dernier_envoi_reussi
            reference = dernier if dernier is not None else self._depuis
            seuil = self._cfg.seuil_alerte_retard_sec
            alerte = bool(
                self._cfg.actif and retard is not None and retard > 0
                and max(0.0, maintenant - reference) >= seuil
            )
            log_alerte = False
            if alerte:
                mono = time.monotonic()
                if mono - self._dernier_log_retard >= _INTERVALLE_LOG_SEC:
                    self._dernier_log_retard = mono
                    log_alerte = True
            etat = {
                "actif": self._cfg.actif,
                "protocole": self._cfg.protocole if self._cfg.actif else None,
                "envoyes": self._envoyes,
                "abandonnes": self._abandonnes,
                "echecs": self._echecs,
                "dernier_envoi_reussi": _horodatage_utc(dernier),
                "curseur": curseur,
                "retard": retard,
                "categorie_erreur": self._categorie_erreur,
                "alerte_retard": alerte,
                "seuil_retard_sec": seuil,
            }
        if log_alerte:
            log.warning(
                "Export SIEM : retard de %s entree(s) (curseur=%s, dernier_envoi_reussi=%s, "
                "categorie=%s, seuil=%d s)",
                etat["retard"], etat["curseur"], etat["dernier_envoi_reussi"],
                etat["categorie_erreur"] or "aucune", etat["seuil_retard_sec"],
            )
        return etat


_expediteur: ExpediteurSiem | None = None
_init_lock = threading.Lock()


def obtenir_expediteur() -> ExpediteurSiem:
    global _expediteur
    if _expediteur is None:
        with _init_lock:
            if _expediteur is None:
                _expediteur = ExpediteurSiem()
    return _expediteur


def recharger(cfg: ConfigSiem | None = None) -> ExpediteurSiem:
    """Recharge l'expediteur global (principalement pour les tests)."""
    global _expediteur
    with _init_lock:
        if _expediteur is not None:
            _expediteur.arreter(delai_sec=1.0)
        _expediteur = ExpediteurSiem(cfg)
        return _expediteur


def demarrer() -> None:
    obtenir_expediteur().demarrer()


def arreter() -> None:
    if _expediteur is not None:
        _expediteur.arreter()


def enfiler(entree: EntreeSiem) -> bool:
    return obtenir_expediteur().enfiler(entree)


def etat(session=None) -> dict:
    return obtenir_expediteur().etat(session)
