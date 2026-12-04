# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

Resilience : l'envoi passe par une file memoire bornee et un fil dedie. Une panne ou une
lenteur du SIEM ne bloque ni ne fait echouer l'ecriture du journal ni les requetes HTTP ;
si la file est pleine, les evenements excedentaires sont abandonnes et signales (de facon
plafonnee) dans les journaux applicatifs.
"""
from dataclasses import dataclass
from datetime import datetime
import logging
import os
import queue
import socket
import ssl
import threading
import time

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
})
_INTERVALLE_LOG_SEC = 60.0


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
class ConfigSiem:
    actif: bool = False
    hote: str = ""
    port: int = 6514
    protocole: str = "tls"
    ca_bundle: str = ""
    timeout_sec: float = 3.0
    queue_max: int = 1000
    app_name: str = "kikan"
    hostname: str = "-"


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
        log.warning("%s invalide (%r) : valeur par defaut %d retenue", nom, brut, defaut)
        return defaut
    return max(mini, min(maxi, val))


def charger_config() -> ConfigSiem:
    """Lit la configuration SIEM depuis l'environnement (desactivee par defaut)."""
    actif_brut = (os.environ.get("KIKAN_SIEM_ACTIF") or "").strip().lower()
    actif = actif_brut in ("1", "true", "oui", "yes")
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
    app_name = _nettoyer_printusascii(os.environ.get("KIKAN_SIEM_APP_NAME"), 48, "kikan")
    hote_local = (os.environ.get("KIKAN_SIEM_HOSTNAME") or "").strip() or socket.gethostname()
    hostname = _nettoyer_printusascii(hote_local, 255, "-")
    if actif and not hote:
        log.warning("KIKAN_SIEM_ACTIF=true mais KIKAN_SIEM_HOTE est vide : export SIEM desactive")
        actif = False
    return ConfigSiem(
        actif=actif,
        hote=hote,
        port=port,
        protocole=proto,
        ca_bundle=ca_bundle,
        timeout_sec=timeout_sec,
        queue_max=queue_max,
        app_name=app_name,
        hostname=hostname,
    )


def formater_rfc5424(entree: EntreeSiem, cfg: ConfigSiem) -> bytes:
    """Formate une entree d'audit minimisee en trame syslog RFC 5424 UTF-8 (jamais de champ `detail`)."""
    alerte = (entree.status is not None and entree.status >= 400) or entree.action in ACTIONS_ALERTE
    severite = SEVERITE_AVERTISSEMENT if alerte else SEVERITE_INFO
    pri = FACILITE_AUTHPRIV * 8 + severite
    ts_utc = entree.ts.replace(tzinfo=None).isoformat(timespec="microseconds") + "Z"
    procid = str(os.getpid())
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

    trame = f"<{pri}>1 {ts_utc} {cfg.hostname} {cfg.app_name} {procid} {msgid} {sd} {msg}"
    return trame.encode("utf-8")


def envoyer_trame(trame: bytes, cfg: ConfigSiem) -> None:
    """Envoie une trame RFC 5424 via netguard (epinglage DNS + politique reseau prive).

    - UDP : RFC 5426 (un datagramme par message)
    - TCP : RFC 6587 (comptage d'octets : "<longueur> <trame>")
    - TLS : RFC 5425 (TLS avec verification certificat + nom d'hote SNI + comptage d'octets)
    """
    if cfg.protocole == "udp":
        cibles = netguard.resoudre_cible(cfg.hote, cfg.port, socktype=socket.SOCK_DGRAM)
        netguard.envoyer_udp_epingle(cibles, trame, timeout=cfg.timeout_sec)
        return

    charge = f"{len(trame)} ".encode("ascii") + trame
    cibles = netguard.resoudre_cible(cfg.hote, cfg.port, socktype=socket.SOCK_STREAM)
    sock = netguard.connecter_epingle(cibles, timeout=cfg.timeout_sec)
    try:
        if cfg.protocole == "tls":
            ctx = ssl.create_default_context(cafile=cfg.ca_bundle or None)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            tls_sock = ctx.wrap_socket(sock, server_hostname=cfg.hote)
            try:
                tls_sock.settimeout(cfg.timeout_sec)
                tls_sock.sendall(charge)
            finally:
                tls_sock.close()
        else:
            sock.sendall(charge)
    finally:
        sock.close()


class ExpediteurSiem:
    """File bornee non bloquante et fil d'envoi dedie pour l'export SIEM."""

    def __init__(self, cfg: ConfigSiem | None = None):
        self._lock = threading.Lock()
        self._cfg = cfg if cfg is not None else charger_config()
        self._queue: queue.Queue[EntreeSiem | None] = queue.Queue(maxsize=self._cfg.queue_max)
        self._worker: threading.Thread | None = None
        self._arret = threading.Event()
        self._envoyes = 0
        self._abandonnes = 0
        self._echecs = 0
        self._dernier_log_plein = 0.0
        self._dernier_log_echec = 0.0

    @property
    def config(self) -> ConfigSiem:
        return self._cfg

    def _assurer_fil(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._arret.clear()
        self._worker = threading.Thread(target=self._boucle, name="kikan-siem", daemon=True)
        self._worker.start()

    def demarrer(self) -> None:
        """Controle la destination au demarrage (jamais bloquant) et lance le fil si actif."""
        if not self._cfg.actif:
            return
        motif = netguard.probleme_hote(self._cfg.hote)
        if motif:
            log.warning("Export SIEM : cible refusee par la politique reseau (%s)", motif)
        with self._lock:
            self._assurer_fil()
        log.info("Export SIEM actif (protocole=%s, file_max=%d)", self._cfg.protocole, self._cfg.queue_max)

    def arreter(self, delai_sec: float = 2.0) -> None:
        self._arret.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=delai_sec)

    def enfiler(self, entree: EntreeSiem) -> bool:
        """Depose une entree dans la file bornee sans jamais bloquer ni lever d'exception."""
        if not self._cfg.actif:
            return False
        with self._lock:
            self._assurer_fil()
        try:
            self._queue.put_nowait(entree)
            return True
        except queue.Full:
            maintenant = time.monotonic()
            with self._lock:
                self._abandonnes += 1
                total = self._abandonnes
                signaler = (maintenant - self._dernier_log_plein) >= _INTERVALLE_LOG_SEC
                if signaler:
                    self._dernier_log_plein = maintenant
            if signaler:
                log.warning("Export SIEM : file pleine (%d), %d evenement(s) abandonne(s)",
                            self._cfg.queue_max, total)
            return False

    def _boucle(self) -> None:
        while not self._arret.is_set() or not self._queue.empty():
            try:
                entree = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if entree is None:
                    return
                trame = formater_rfc5424(entree, self._cfg)
                envoyer_trame(trame, self._cfg)
                with self._lock:
                    self._envoyes += 1
            except Exception as exc:  # noqa: BLE001 (une panne SIEM ne doit jamais arreter le fil)
                maintenant = time.monotonic()
                with self._lock:
                    self._echecs += 1
                    total = self._echecs
                    signaler = (maintenant - self._dernier_log_echec) >= _INTERVALLE_LOG_SEC
                    if signaler:
                        self._dernier_log_echec = maintenant
                if signaler:
                    log.warning("Export SIEM : echec d'envoi (%s, protocole=%s, echecs=%d)",
                                type(exc).__name__, self._cfg.protocole, total)
            finally:
                self._queue.task_done()

    def vider(self, timeout_sec: float = 3.0) -> bool:
        """Attend que la file en cours soit traitee (utile pour les tests)."""
        limite = time.monotonic() + timeout_sec
        while self._queue.unfinished_tasks > 0 and time.monotonic() < limite:
            time.sleep(0.02)
        return self._queue.unfinished_tasks == 0

    def etat(self) -> dict:
        """Compteurs en lecture seule (jamais d'hote, de port ni de secret)."""
        with self._lock:
            return {
                "actif": self._cfg.actif,
                "protocole": self._cfg.protocole if self._cfg.actif else None,
                "envoyes": self._envoyes,
                "abandonnes": self._abandonnes,
                "echecs": self._echecs,
            }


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


def etat() -> dict:
    return obtenir_expediteur().etat()
