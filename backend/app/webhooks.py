# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Mistral AI).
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

"""Envoi signé des événements sortants (webhooks) vers un seul destinataire.

Désactivé par défaut (KIKAN_WEBHOOK_ACTIF=false). Configuré exclusivement par variables
d'environnement (jamais par l'interface), destination unique dans une liste blanche
d'hôtes, contrôlée par netguard (anti-SSRF, épinglage DNS, politique réseau privé).

Minimisation RGPD : la charge utile ne contient que cinq champs fixes (version, id, type,
reference, survenu_le), jamais de donnée nominative. La référence est pseudonyme : le
destinataire retrouve le détail par l'API /v1 avec son propre jeton.

Sécurité : signature HMAC-SHA256 avec horodatage recalculé à chaque tentative ; l'URL
(dont le chemin peut être secret), le secret et la charge ne sont JAMAIS journalisés (ni même
exposés par le repr de la configuration) ; aucune redirection suivie, aucun proxy
d'environnement (http.client sur socket épinglée par netguard, jamais urllib), TLS 1.2 minimum
avec vérification du certificat et du nom d'hôte (aucune option pour couper la vérification),
échéance globale par tentative répartie entre les adresses du nom, réponse entière bornée à
16 Kio (en-têtes compris, corps lu au plus 4 Kio) puis jetée.

Résilience : file mémoire bornée et fil dédié, nouvelles tentatives plafonnées (5 s, 30 s,
120 s avec variation de plus ou moins 20 %, durée totale d'un événement plafonnée à
5 minutes). Une panne du destinataire ne bloque jamais Kikan. Livraison au mieux, jamais
garantie : les événements perdus (arrêt, file pleine, tentatives épuisées) ne sont pas
réémis ; les ruptures sont signalées par compteurs et journal d'audit (plafonné à une
entrée par minute et par action), jamais par la charge, l'URL ni le secret.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import http.client
import io
import json
import logging
import os
import queue
import random
import re
import socket
import ssl
import threading
import time
import traceback
import urllib.parse
import uuid

from sqlalchemy import event, exists, select
from sqlalchemy.orm import Session as SASession

from . import netguard
from .audit import audit

log = logging.getLogger("kikan.webhook")

TYPES_PAR_DEFAUT = frozenset({"remise.signee", "restitution.signee", "depart.declare", "depart.cloture"})
# Jamais compris dans une liste vide : ils ne partent que cites dans KIKAN_WEBHOOK_EVENEMENTS.
TYPES_TICKETS = frozenset({"ticket.cree", "ticket.statut_modifie", "ticket.clos"})
TYPES_EVENEMENTS = TYPES_PAR_DEFAUT | TYPES_TICKETS
TYPE_TEST = "test.ping"  # émis seulement par l'action manuelle de P16, jamais par le métier
_EXPRESSION_REFERENCE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_TAILLE_CORPS_MAX = 1024            # charge utile toujours inférieure à 1 Kio
_LECTURE_REPONSE_MAX = 4096         # corps de réponse lu au plus 4 Kio puis jeté
_LECTURE_TOTALE_MAX = 16384         # réponse entière (en-têtes compris) bornée à 16 Kio
_BLOC_LECTURE = 512                 # granularité de lecture : permet de réévaluer l'échéance à chaque bloc
_DELAIS_REPRISE_SEC = (5.0, 30.0, 120.0)
_PLAFOND_RETRY_AFTER_SEC = 60.0
_DUREE_MAX_EVENEMENT_SEC = 300.0    # plafond total d'un événement, nouvelles tentatives comprises
_INTERVALLE_LOG_SEC = 60.0
_ECHECS_CONSECUTIFS_ETAT_ECHEC = 3
_PLAFOND_EVENEMENTS_PAR_ACTION = 50  # une action massive (restitution générale) émet au plus 50 événements
ETATS = frozenset({"desactive", "normal", "en_echec", "configuration_refusee"})


class ReponseTropGrandeError(http.client.HTTPException):
    """Réponse (ligne de statut, en-têtes et corps compris) dépassant le plafond de lecture.

    http.client accepterait jusqu'à 100 en-têtes de 64 Kio (plus de 6 Mo) : la socket enveloppée
    compte les octets reçus et lève cette erreur dès que la réponse entière dépasse 16 Kio.
    """


def _maintenant() -> float:
    """Horloge monotone (remplacée par une horloge simulée dans les tests)."""
    return time.monotonic()


def _dormir(secondes: float) -> None:
    time.sleep(secondes)


def _variation() -> float:
    """Variation de plus ou moins 20 % des délais de reprise."""
    return random.uniform(0.8, 1.2)


def _horodatage_unix() -> int:
    return int(time.time())


def _entier_borne(nom: str, defaut: int, mini: int, maxi: int) -> int:
    brut = (os.environ.get(nom) or "").strip()
    if not brut:
        return defaut
    try:
        val = int(brut)
    except ValueError:
        log.warning("%s invalide (%r) : valeur par defaut %d retenue", nom, brut, defaut)
        return defaut
    return max(mini, min(maxi, val))


@dataclass(frozen=True)
class EvenementWebhook:
    """Événement minimaliste : cinq champs fixes, aucun champ nominatif."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    type: str = ""
    reference: str = ""
    survenu_le: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    version: int = 1


@dataclass(frozen=True)
class ConfigWebhook:
    actif: bool = False
    refus: str = ""          # motif de refus au chargement (jamais l'URL ni le secret)
    hote: str = ""           # nom d'hôte seul : c'est le seul élément d'adresse qui peut s'afficher
    port: int = 443
    chemin: str = field(default="/", repr=False)   # secret : jamais journalisé ni affiché, ni dans repr()
    https: bool = True
    secret: str = field(default="", repr=False)    # jamais journalisé ni affiché, ni dans repr()
    evenements: frozenset = frozenset()
    ca_bundle: str = ""
    timeout_sec: float = 5.0
    queue_max: int = 500
    tentatives: int = 4


def _evenements_config() -> frozenset:
    brut = (os.environ.get("KIKAN_WEBHOOK_EVENEMENTS") or "").strip()
    if not brut:
        return TYPES_PAR_DEFAUT
    retenus: set = set()
    for type_evt in (t.strip() for t in brut.split(",")):
        if not type_evt:
            continue
        if type_evt in TYPES_EVENEMENTS:
            retenus.add(type_evt)
        else:
            log.warning("KIKAN_WEBHOOK_EVENEMENTS : type inconnu ignore (%r)", type_evt)
    return frozenset(retenus)


def _controler_destination(url: str, secret: str, hotes_autorises: set) -> str | None:
    """Motif de refus de la configuration active (None si acceptable) ; ne cite jamais l'URL ni le secret."""
    if not url:
        return "url_absente"
    decoupe = urllib.parse.urlsplit(url)
    try:
        port = decoupe.port
    except ValueError:
        port = None
        probleme_port = True
    else:
        probleme_port = port == 0  # le port 0 n'est pas un port assignable : refus explicite
    scheme = decoupe.scheme.lower()
    if (
        probleme_port
        or scheme not in ("http", "https")
        or not decoupe.hostname
        or decoupe.username or decoupe.password
        or decoupe.query or decoupe.fragment
        or not decoupe.path.isascii()
        or any(ord(c) <= 32 or ord(c) == 127 for c in decoupe.path)
    ):
        return "url_invalide"
    if scheme == "http" and os.environ.get("KIKAN_WEBHOOK_ALLOW_HTTP") != "1":
        return "http_refuse"  # http n'est accepté nulle part (même hors production) sans réglage explicite
    if not secret:
        return "secret_absent"
    if len(secret) < 32:
        return "secret_trop_court"
    if not hotes_autorises:
        return "liste_blanche_vide"
    hote = (decoupe.hostname or "").lower()
    cle = f"{hote}:{port}" if port is not None else hote
    if hote not in hotes_autorises and cle not in hotes_autorises:
        return "hote_hors_liste_blanche"
    return None


def charger_config() -> ConfigWebhook:
    """Lit la configuration des webhooks depuis l'environnement (désactivée par défaut)."""
    actif_brut = (os.environ.get("KIKAN_WEBHOOK_ACTIF") or "").strip().lower()
    actif = actif_brut in ("1", "true", "oui", "yes")
    timeout_sec = float(_entier_borne("KIKAN_WEBHOOK_TIMEOUT_SEC", 5, 1, 15))
    queue_max = _entier_borne("KIKAN_WEBHOOK_QUEUE_MAX", 500, 10, 5000)
    tentatives = _entier_borne("KIKAN_WEBHOOK_TENTATIVES", 4, 1, 6)
    ca_bundle = (os.environ.get("KIKAN_WEBHOOK_CA_BUNDLE") or "").strip()
    evenements = _evenements_config()
    if not actif:
        return ConfigWebhook(
            evenements=evenements, ca_bundle=ca_bundle, timeout_sec=timeout_sec,
            queue_max=queue_max, tentatives=tentatives,
        )
    url = (os.environ.get("KIKAN_WEBHOOK_URL") or "").strip()
    secret = os.environ.get("KIKAN_WEBHOOK_SECRET") or ""
    hotes = {h.strip().lower() for h in (os.environ.get("KIKAN_WEBHOOK_HOTES_AUTORISES") or "").split(",") if h.strip()}
    refus = _controler_destination(url, secret, hotes)
    if refus:
        log.warning("KIKAN_WEBHOOK_ACTIF=true mais la configuration est refusee (%s) : envoi des evenements desactive", refus)
        return ConfigWebhook(
            refus=refus, evenements=evenements, ca_bundle=ca_bundle, timeout_sec=timeout_sec,
            queue_max=queue_max, tentatives=tentatives,
        )
    decoupe = urllib.parse.urlsplit(url)
    return ConfigWebhook(
        actif=True,
        hote=(decoupe.hostname or "").lower(),
        port=decoupe.port or (443 if decoupe.scheme == "https" else 80),
        chemin=decoupe.path or "/",
        https=decoupe.scheme == "https",
        secret=secret,
        evenements=evenements,
        ca_bundle=ca_bundle,
        timeout_sec=timeout_sec,
        queue_max=queue_max,
        tentatives=tentatives,
    )


def serialiser(evenement: EvenementWebhook) -> bytes:
    """Corps JSON compact UTF-8 à cinq champs fixes, toujours inférieur à 1 Kio.

    Un horodatage sans fuseau horaire serait signé en prétendant "Z" (UTC) : il est refusé.
    """
    survenu = evenement.survenu_le
    if survenu.tzinfo is None:
        raise ValueError("survenu_le sans fuseau horaire")
    survenu = survenu.astimezone(timezone.utc)
    corps = json.dumps(
        {
            "version": evenement.version,
            "id": evenement.id,
            "type": evenement.type,
            "reference": evenement.reference,
            "survenu_le": survenu.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    if len(corps) >= _TAILLE_CORPS_MAX:
        raise ValueError("corps trop volumineux")
    return corps


def signer(secret: str, timestamp: int, corps: bytes) -> str:
    """HMAC-SHA256 du corps brut, préfixé de l'horodatage décimal ASCII (comparaison en temps constant côté récepteur)."""
    message = str(timestamp).encode("ascii") + b"." + corps
    return "v1=" + hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


class _SocketEcheance:
    """Enveloppe de socket qui réévalue l'échéance globale avant chaque envoi et chaque lecture.

    http.client lit la ligne de statut, les en-têtes et le corps par la socket : un récepteur
    qui les distille lentement (un octet par intervalle plus court que le timeout) dépasserait
    l'échéance si le délai n'était posé qu'une fois avant la lecture. Chaque recv/send repose
    le timeout au temps restant et lève socket.timeout une fois l'échéance dépassée.

    Les octets reçus sont comptés : une réponse entière (en-têtes compris) qui dépasse 16 Kio
    lève ReponseTropGrandeError, sinon http.client accepterait jusqu'à 6 Mo d'en-têtes.

    Le compteur de références de socket.makefile (fermeture différée tant qu'un fichier de
    lecture est ouvert, à l'identique de socket.socket) est reproduit : http.client ferme la
    connexion pendant getresponse() quand la réponse l'annonce, puis lit quand même le corps.
    """

    def __init__(self, sock: socket.socket, delai_restant, max_octets: int = _LECTURE_TOTALE_MAX):
        self._sock = sock
        self._delai_restant = delai_restant
        self._max_octets = max_octets
        self._io_refs = 0
        self._fermee = False
        self._recus = 0

    def _regler(self) -> None:
        self._sock.settimeout(self._delai_restant())

    def _compter(self, octets: int) -> None:
        if octets:
            self._recus += octets
            if self._recus > self._max_octets:
                raise ReponseTropGrandeError("reponse plus grande que le plafond de lecture")

    def sendall(self, donnees):
        self._regler()
        return self._sock.sendall(donnees)

    def send(self, donnees, *args, **kwargs):
        self._regler()
        return self._sock.send(donnees, *args, **kwargs)

    def recv(self, taille, *args, **kwargs):
        self._regler()
        morceau = self._sock.recv(taille, *args, **kwargs)
        self._compter(len(morceau))
        return morceau

    def recv_into(self, tampon, *args, **kwargs):
        self._regler()
        lus = self._sock.recv_into(tampon, *args, **kwargs)
        self._compter(lus)
        return lus

    def makefile(self, mode="rb", *args, **kwargs):
        # SocketIO lit par recv_into sur l'enveloppe : chaque lecture réévalue l'échéance
        if "b" in mode:
            self._io_refs += 1
            return io.BufferedReader(socket.SocketIO(self, mode))
        return self._sock.makefile(mode, *args, **kwargs)

    def _decref_socketios(self) -> None:
        if self._io_refs > 0:
            self._io_refs -= 1
        if self._fermee:
            self._fermer()

    def settimeout(self, valeur):
        return self._sock.settimeout(valeur)

    def close(self):
        if not self._fermee:
            self._fermee = True
            if self._io_refs <= 0:
                self._fermer()

    def _fermer(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass

    def __getattr__(self, nom):
        return getattr(self._sock, nom)


class ExpediteurWebhook:
    """File mémoire bornée non bloquante et fil d'envoi dédié pour les webhooks."""

    def __init__(self, cfg: ConfigWebhook | None = None):
        self._lock = threading.Lock()
        self._cfg = cfg if cfg is not None else charger_config()
        self._queue: queue.Queue[EvenementWebhook | None] = queue.Queue(maxsize=self._cfg.queue_max)
        self._worker: threading.Thread | None = None
        self._arret = threading.Event()
        if self._cfg.refus:
            self._etat = "configuration_refusee"
        else:
            self._etat = "normal" if self._cfg.actif else "desactive"
        self._envoyes = 0
        self._echecs_definitifs = 0
        self._echecs_consecutifs = 0
        self._abandonnes = 0
        self._refuses = 0
        self._dernier_succes: int | None = None
        self._dernier_echec: int | None = None
        self._derniere_erreur = ""
        self._dernier_log_plein = 0.0
        self._dernier_log_echec = 0.0
        self._derniere_audit: dict[str, list] = {}  # action -> [monotonic, supprimées]
        self._audit_en_attente: tuple[str, str | None, str] | None = None  # écrit par le fil d'envoi, jamais la requête
        self._motif_refus = self._cfg.refus  # motif de refus au démarrage (jamais l'URL ni le secret)
        self._depuis = datetime.now(timezone.utc)  # création de l'expéditeur : les compteurs partent de là
        self._observateurs: dict[str, object] = {}  # id d'événement -> rappel de la première tentative (envoi de test)

    @property
    def config(self) -> ConfigWebhook:
        return self._cfg

    # ------------------------------------------------------------------ cycle de vie

    def _assurer_fil(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._arret.clear()
        self._worker = threading.Thread(target=self._boucle, name="kikan-webhook", daemon=True)
        self._worker.start()

    def _avertir_si_http(self) -> None:
        """Signale à chaque démarrage qu'une destination en clair (http) est autorisée ; ne cite ni URL ni secret."""
        if self._cfg.actif and not self._cfg.https:
            log.warning("Webhook : KIKAN_WEBHOOK_ALLOW_HTTP=1, destination en http (non chiffree) autorisee. "
                        "Reserve aux essais locaux, a ne jamais utiliser en exploitation")

    def demarrer(self) -> None:
        """Contrôle la destination au démarrage (jamais bloquant) et lance le fil si actif."""
        if self._cfg.refus:
            log.warning("Webhook : configuration refusee (%s), envoi desactive", self._cfg.refus)
            audit("systeme", "webhook_config_refusee", detail=f"motif={self._cfg.refus}")
            return
        if not self._cfg.actif:
            return
        self._avertir_si_http()
        motif = netguard.probleme_hote(self._cfg.hote)
        if motif:
            with self._lock:
                self._etat = "configuration_refusee"
                self._motif_refus = "refus_netguard"
            log.warning("Webhook : destination refusee par la politique reseau (%s)", motif)
            audit("systeme", "webhook_config_refusee", detail=f"motif=refus_netguard")
            return
        with self._lock:
            self._assurer_fil()
        log.info("Webhook actif (file_max=%d, tentatives=%d, timeout_sec=%s)",
                 self._cfg.queue_max, self._cfg.tentatives, self._cfg.timeout_sec)

    def arreter(self, delai_sec: float = 2.0) -> None:
        self._arret.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=delai_sec)

    def vider(self, timeout_sec: float = 5.0) -> bool:
        """Attend que la file en cours soit traitée (utile pour les tests)."""
        limite = time.monotonic() + timeout_sec
        while self._queue.unfinished_tasks > 0 and time.monotonic() < limite:
            time.sleep(0.02)
        return self._queue.unfinished_tasks == 0

    # ------------------------------------------------------------------ dépôt

    def enfiler(self, evenement: EvenementWebhook) -> bool:
        """Dépose un événement dans la file bornée sans jamais bloquer ni lever d'exception."""
        if not self._cfg.actif:
            return False
        with self._lock:
            if self._etat == "configuration_refusee":
                return False
        if evenement.type != TYPE_TEST and evenement.type not in self._cfg.evenements:
            with self._lock:
                self._refuses += 1
            return False
        if not _EXPRESSION_REFERENCE.fullmatch(evenement.reference):
            with self._lock:
                self._refuses += 1
            log.warning("Webhook : reference d'evenement invalide, evenement non envoye (type=%s)", evenement.type)
            return False
        if evenement.survenu_le is None or evenement.survenu_le.tzinfo is None:
            # Refuse au depot (et pas seulement a l'envoi) : un horodatage sans fuseau horaire
            # serait signe en pretendant "Z" (UTC), il ne doit jamais atteindre la file.
            with self._lock:
                self._refuses += 1
            log.warning("Webhook : evenement refuse, survenu_le sans fuseau horaire (type=%s)", evenement.type)
            return False
        with self._lock:
            self._assurer_fil()
        try:
            self._queue.put_nowait(evenement)
            return True
        except queue.Full:
            maintenant = _maintenant()
            with self._lock:
                self._abandonnes += 1
                total = self._abandonnes
                signaler = (maintenant - self._dernier_log_plein) >= _INTERVALLE_LOG_SEC
                if signaler:
                    self._dernier_log_plein = maintenant
            if signaler:
                log.warning("Webhook : file pleine (%d), %d evenement(s) abandonne(s)",
                            self._cfg.queue_max, total)
                # l'entrée d'audit part dans le fil d'envoi : jamais d'écriture en base dans le fil de la requête
                self._audit_differe("webhook_abandon", detail=f"abandonnes={total}")
            return False

    def etat(self) -> dict:
        """Compteurs en lecture seule : jamais l'URL, le chemin ni le secret (le nom d'hôte seul est permis)."""
        with self._lock:
            return {
                "actif": self._cfg.actif,
                "etat": self._etat,
                "envoyes": self._envoyes,
                "echecs_definitifs": self._echecs_definitifs,
                "abandonnes": self._abandonnes,
                "refuses": self._refuses,
                "dernier_succes": self._dernier_succes,
                "dernier_echec": self._dernier_echec,
                "derniere_erreur": self._derniere_erreur,
                "file": self._queue.qsize(),
                "file_max": self._cfg.queue_max,
                "hote": self._cfg.hote if self._cfg.actif else None,
                "motif_refus": self._motif_refus or None,
                "depuis": self._depuis.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }

    def observer(self, evenement_id: str, rappel) -> None:
        """Inscrit un rappel appelé à l'issue de la PREMIÈRE tentative de cet événement (envoi de test, P16)."""
        with self._lock:
            self._observateurs[evenement_id] = rappel

    def oublier_observateur(self, evenement_id: str) -> None:
        with self._lock:
            self._observateurs.pop(evenement_id, None)

    def _signaler(self, evenement: EvenementWebhook, statut: int | None, motif: str | None, duree_ms: float) -> None:
        """Retire le rappel inscrit pour cet événement (une seule tentative est observée) et l'appelle."""
        with self._lock:
            rappel = self._observateurs.pop(evenement.id, None)
        if rappel is not None:
            try:
                rappel(statut, motif, duree_ms)
            except Exception:  # noqa: BLE001 (un rappel en panne ne doit jamais arrêter l'envoi)
                log.warning("Webhook : rappel d'observation en incident")

    # ------------------------------------------------------------------ envoi

    def _en_tetes(self, evenement: EvenementWebhook, corps: bytes) -> dict:
        horodatage = _horodatage_unix()  # recalculé à chaque tentative
        return {
            "Content-Type": "application/json",
            "User-Agent": "Kikan-Webhook/1",
            "X-Kikan-Event": evenement.type,
            "X-Kikan-Delivery": evenement.id,
            "X-Kikan-Timestamp": str(horodatage),
            "X-Kikan-Signature": signer(self._cfg.secret, horodatage, corps),
        }

    def _envoyer(self, corps: bytes, en_tetes: dict) -> tuple[int, str | None]:
        """Une tentative : POST épinglé, échéance globale (connexion + envoi + lecture), réponse bornée.

        http.client sur une socket déjà connectée par netguard : aucune re-résolution DNS,
        aucune redirection suivie, aucun proxy d'environnement, TLS 1.2 minimum avec
        vérification du certificat et du nom d'hôte (aucune option pour couper la vérification).
        L'échéance est réévaluée avant chaque envoi et chaque lecture, en-têtes compris, par
        une socket enveloppée ; la résolution DNS, non interrompable, est suivie d'une
        vérification du temps restant avant toute connexion, et le temps restant est réparti
        entre les adresses du nom (chaque adresse tentée reçoit le temps restant, pas le délai
        initial). La réponse entière (en-têtes compris) est bornée à 16 Kio, le corps lu au
        plus 4 Kio, puis tout est jeté.
        """
        cfg = self._cfg
        echeance = _maintenant() + cfg.timeout_sec

        def _delai_restant() -> float:
            """Temps restant avant l'échéance ; lève socket.timeout si elle est dépassée (jamais négatif)."""
            restant = echeance - _maintenant()
            if restant <= 0:
                raise socket.timeout("echeance globale depassee")
            return restant

        cibles = netguard.resoudre_cible(cfg.hote, cfg.port)  # DNS non interrompable
        brut = netguard.connecter_epingle(cibles, echeance=_delai_restant)
        try:
            sock = brut
            if cfg.https:
                ctx = ssl.create_default_context(cafile=cfg.ca_bundle or None)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                sock.settimeout(_delai_restant())
                sock = ctx.wrap_socket(sock, server_hostname=cfg.hote)
            conn = (http.client.HTTPSConnection(cfg.hote, cfg.port) if cfg.https
                    else http.client.HTTPConnection(cfg.hote, cfg.port))
            try:
                conn.sock = _SocketEcheance(sock, _delai_restant)
                conn.request("POST", cfg.chemin, body=corps, headers=en_tetes)
                reponse = conn.getresponse()
                statut = reponse.status
                retry_after = reponse.getheader("Retry-After")
                try:
                    lus = 0
                    while lus < _LECTURE_REPONSE_MAX:
                        morceau = reponse.read1(min(_BLOC_LECTURE, _LECTURE_REPONSE_MAX - lus))
                        if not morceau:
                            break
                        lus += len(morceau)
                except ReponseTropGrandeError:
                    # Le statut est deja recu : une reponse trop grande pendant la lecture du corps
                    # n'annule pas une livraison reussie (le corps est de toute facon jete).
                    pass
                return statut, retry_after
            finally:
                conn.close()
        finally:
            brut.close()  # sans effet si la socket TLS en a pris le descripteur ; double fermeture inoffensive

    def _delai_reprise(self, tentative: int, statut: int | None, retry_after: str | None) -> float:
        if statut == 429 and retry_after:
            try:
                valeur = float(retry_after.strip())
            except ValueError:
                pass
            else:
                if valeur >= 0:
                    return min(valeur, _PLAFOND_RETRY_AFTER_SEC)
        base = _DELAIS_REPRISE_SEC[min(tentative, len(_DELAIS_REPRISE_SEC) - 1)]
        return base * _variation()

    def _traiter(self, evenement: EvenementWebhook) -> None:
        try:
            corps = serialiser(evenement)
        except ValueError:
            # défensif : jamais atteint avec des champs valides (référence contrôlée, fuseau
            # horaire exigé, taille bornée) ; réessayer un événement invalide ne sert à rien
            self._echec_definitif(evenement, "evenement_invalide", 0)
            return
        debut = _maintenant()
        motif = "reseau"
        faits = 0
        for tentative in range(self._cfg.tentatives):
            if _maintenant() - debut >= _DUREE_MAX_EVENEMENT_SEC:
                motif = "timeout"
                break
            faits += 1
            en_tetes = self._en_tetes(evenement, corps)
            statut = None
            retry_after = None
            reprise = False
            succes = False
            debut_tentative = _maintenant()
            try:
                statut, retry_after = self._envoyer(corps, en_tetes)
            except netguard.AdresseInterditeError:
                motif = "refus_reseau"
                break
            except ReponseTropGrandeError:
                motif = "reponse_trop_grande"  # définitif : réessayer ne changerait pas la réponse
                break
            except ssl.SSLCertVerificationError:
                motif = "certificat_refuse"  # définitif : une vérification TLS qui échoue ne se répare pas
                break
            except socket.timeout:
                motif = "timeout"
                reprise = True
            except (http.client.HTTPException, OSError):
                motif = "reseau"
                reprise = True
            else:
                if 200 <= statut < 300:
                    succes = True
                    self._succes(evenement)
                    return
                reprise = statut in (408, 429) or 500 <= statut < 600
                if reprise:
                    motif = "http_%d" % statut
                else:
                    motif = "redirection" if 300 <= statut < 400 else "http_4xx"
                    break
            finally:
                self._signaler(evenement, statut, None if succes else motif, (_maintenant() - debut_tentative) * 1000.0)
            if tentative == self._cfg.tentatives - 1:
                break
            delai = self._delai_reprise(tentative, statut if reprise else None, retry_after if reprise else None)
            if (_maintenant() - debut) + delai >= _DUREE_MAX_EVENEMENT_SEC:
                motif = "timeout"
                break
            _dormir(delai)
        self._echec_definitif(evenement, motif, faits)

    def _boucle(self) -> None:
        while not self._arret.is_set() or not self._queue.empty():
            try:
                evenement = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if evenement is None:
                    return
                self._traiter(evenement)
            except Exception as exc:  # noqa: BLE001 (une panne du fil ne doit jamais arrêter Kikan)
                log.warning("Webhook : incident du fil d'envoi (%s)", type(exc).__name__)
                if evenement is not None:
                    try:
                        self._echec_definitif(evenement, type(exc).__name__, 0)
                    except Exception:  # noqa: BLE001 (le filet lui-même ne doit jamais tuer le fil)
                        log.warning("Webhook : incident du fil d'envoi non comptabilise")
            finally:
                # l'audit différé (file pleine) part avant task_done : vider() couvre aussi son écriture
                self._vider_audit_en_attente()
                self._queue.task_done()
        # sortie du fil : dernière chance pour un audit différé survenu après le dernier envoi
        self._vider_audit_en_attente()

    # ------------------------------------------------------------------ résultats

    def _succes(self, evenement: EvenementWebhook) -> None:
        horodatage = _horodatage_unix()
        with self._lock:
            self._envoyes += 1
            self._dernier_succes = horodatage
            consecutifs = self._echecs_consecutifs
            self._echecs_consecutifs = 0
            en_echec = self._etat == "en_echec"
            if en_echec:
                self._etat = "normal"
        if en_echec:
            self._audit_plafonne("webhook_reprise", detail=f"apres={consecutifs} echecs")

    def _echec_definitif(self, evenement: EvenementWebhook, motif: str, tentatives_faites: int) -> None:
        horodatage = _horodatage_unix()
        with self._lock:
            self._echecs_definitifs += 1
            self._echecs_consecutifs += 1
            self._dernier_echec = horodatage
            self._derniere_erreur = motif
            if (self._echecs_consecutifs >= _ECHECS_CONSECUTIFS_ETAT_ECHEC
                    and self._etat in ("normal", "en_echec")):
                self._etat = "en_echec"
            maintenant = _maintenant()
            signaler = (maintenant - self._dernier_log_echec) >= _INTERVALLE_LOG_SEC
            if signaler:
                self._dernier_log_echec = maintenant
            total = self._echecs_definitifs
        if signaler:
            log.warning("Webhook : echec definitif d'envoi (%s, echecs_definitifs=%d)", motif, total)
        self._audit_plafonne(
            "webhook_echec_definitif",
            target=f"evt:{evenement.id}",
            detail=f"type={evenement.type} tentatives={tentatives_faites} motif={motif}",
        )

    def _audit_plafonne(self, action: str, *, target: str | None = None, detail: str = "") -> None:
        """Écrit une entrée d'audit au plus une par minute et par action (les suivantes sont comptées en +N)."""
        maintenant = _maintenant()
        with self._lock:
            precedent = self._derniere_audit.get(action)
            if precedent is not None and maintenant - precedent[0] < _INTERVALLE_LOG_SEC:
                precedent[1] += 1
                return
            supprimees = precedent[1] if precedent is not None else 0
            self._derniere_audit[action] = [maintenant, 0]
        if supprimees:
            detail = f"{detail} +{supprimees}"
        audit("systeme", action, target=target, detail=detail)

    def _audit_differe(self, action: str, *, target: str | None = None, detail: str = "") -> None:
        """Programme une écriture d'audit depuis le fil d'envoi : jamais d'écriture en base dans le fil
        de la requête métier, même quand la file est pleine (le fil est alors garanti actif et vide la
        demande à son prochain passage ; toutes ses sorties passent par un vidage final). Seule la
        dernière demande est gardée : le détail porte le total cumulé, le plafonnement agrège le reste."""
        with self._lock:
            self._audit_en_attente = (action, target, detail)

    def _vider_audit_en_attente(self) -> None:
        """Écrit l'audit différé (toujours appelé depuis le fil d'envoi) ; le filet ne doit jamais tuer le fil."""
        with self._lock:
            en_attente = self._audit_en_attente
            self._audit_en_attente = None
        if en_attente is not None:
            try:
                self._audit_plafonne(en_attente[0], target=en_attente[1], detail=en_attente[2])
            except Exception:  # noqa: BLE001 (le filet ne doit jamais tuer le fil d'envoi)
                log.warning("Webhook : entree d'audit differee non ecrite")


_expediteur: ExpediteurWebhook | None = None
_init_lock = threading.Lock()


def obtenir_expediteur() -> ExpediteurWebhook:
    global _expediteur
    if _expediteur is None:
        with _init_lock:
            if _expediteur is None:
                _expediteur = ExpediteurWebhook()
    return _expediteur


def recharger(cfg: ConfigWebhook | None = None) -> ExpediteurWebhook:
    """Recharge l'expéditeur global (principalement pour les tests)."""
    global _expediteur
    with _init_lock:
        if _expediteur is not None:
            _expediteur.arreter(delai_sec=1.0)
        _expediteur = ExpediteurWebhook(cfg)
        return _expediteur


def demarrer() -> None:
    obtenir_expediteur().demarrer()


def arreter() -> None:
    if _expediteur is not None:
        _expediteur.arreter()


def enfiler(evenement: EvenementWebhook) -> bool:
    return obtenir_expediteur().enfiler(evenement)


def etat() -> dict:
    etat_expediteur = obtenir_expediteur().etat()
    etat_expediteur["incidents_depot"] = incidents_depot()
    return etat_expediteur


# ------------------------------------------------------------------ déclaration après commit (métier)

def _actif() -> bool:
    """Porte d'entrée : la configuration chargée fait foi ; sans expéditeur encore créé (scripts sans
    démarrage applicatif), l'environnement seul décide, sans jamais allouer de file."""
    if _expediteur is not None:
        return _expediteur.config.actif and not _expediteur.config.refus
    return (os.environ.get("KIKAN_WEBHOOK_ACTIF") or "").strip().lower() in ("1", "true", "oui", "yes")


def alias_depart(user_id: int) -> str:
    """Alias HMAC non résoluble de l'identifiant interne d'un salarié (décision D8 du cadrage des webhooks).

    La clé est KIKAN_SECRET_KEY (celle de l'authentification), pas le secret des webhooks : l'alias
    reste stable pour un même salarié même si le secret du destinataire tourne, et le destinataire
    (qui connaît son propre secret de signature) ne peut pas retrouver l'identifiant interne par
    force brute. Rien à retrouver sans accès à Kikan : l'alias ne désigne personne seul.
    """
    from .auth import SECRET  # import tardif : le socle (P15a) reste testable sans charger l'auth
    return hmac.new(SECRET.encode("utf-8"), f"webhook.alias.depart:{user_id}".encode("utf-8"), hashlib.sha256).hexdigest()


def declarer(session, type_evenement: str, reference) -> None:
    """Déclare un événement sortant pour dépôt seulement APRÈS le commit de la transaction en cours.

    Aucun appel réseau, aucune attente, aucun verrou : la déclaration est une mise en attente dans
    `session.info` ; le dépôt réel (`enfiler`, non bloquant) a lieu dans l'écouteur `after_commit`.
    Une transaction annulée n'envoie jamais rien ; un point de sauvegarde annulé n'annule que les
    événements déclarés DANS ce point (chaque événement porte le point courant comme marqueur),
    les faits déclarés avant lui restent commités et partent. Une simulation (dry_run) se termine
    par un rollback, donc n'envoie rien.
    Au-delà du plafond par action, les événements sont comptés au journal, pas envoyés.
    Un événement de ticket n'est retenu que si son type est activé, et ne part que si le ticket
    n'est pas exclu dans l'état final de la transaction (`_verifier_tickets_webhooks`).
    """
    if type_evenement not in TYPES_EVENEMENTS:
        return
    if type_evenement in TYPES_TICKETS and not (_actif() and type_evenement in obtenir_expediteur().config.evenements):
        return
    if not session.in_transaction():
        session.begin()  # l'annulation doit toujours déclencher ses écouteurs, sinon l'événement survit
    en_attente = session.info.setdefault("_webhooks_en_attente", [])
    en_attente.append((type_evenement, str(reference), session.get_nested_transaction()))


_incidents_depot = 0
_incidents_depot_verrou = threading.Lock()


def incidents_depot() -> int:
    """Nombre de dépôts après commit tombés en incident (filet de l'écouteur, jamais une erreur métier)."""
    with _incidents_depot_verrou:
        return _incidents_depot


def _references_tickets_diffusables(session, references: set) -> set:
    """Liste blanche : seul un ticket dont l'état prouve qu'il n'est ni de sécurité, ni suspect, ni un correctif
    de sécurité, ni anonymisé est retenu. Colonnes relues en base, jamais les objets déjà chargés."""
    from .models import Ticket, TicketCorrectif, TicketNature  # import tardif, comme pour l'alias de départ

    requete = (
        select(Ticket.reference)
        .join(TicketNature, TicketNature.code == Ticket.nature_code)
        .where(
            Ticket.reference.in_(references),
            Ticket.niveau_securite == "aucun",
            Ticket.suspicion_securite.in_(("aucune", "ecartee")),
            Ticket.anonymise_le.is_(None),
            TicketNature.signale_securite.is_(False),
            TicketNature.suivi_correctif.is_(False),
            ~exists().where(TicketCorrectif.ticket_id == Ticket.id),
        )
    )
    # Point de sauvegarde sur la connexion : sous PostgreSQL une requete en erreur bloque sinon la transaction metier.
    # Celui de la session rejouerait cette ecoute.
    connexion = session.connection()
    with connexion.begin_nested():
        return set(connexion.execute(requete).scalars())


@event.listens_for(SASession, "before_commit")
def _verifier_tickets_webhooks(session) -> None:
    # Rejouee a chaque validation, points de sauvegarde compris : la derniere lecture porte sur l'etat final.
    references = {r for t, r, _p in session.info.get("_webhooks_en_attente", []) if t in TYPES_TICKETS}
    if references:
        session.flush()  # hors protection : un echec d'ecriture metier doit faire echouer l'operation
        try:
            diffusables = _references_tickets_diffusables(session, references)
        except Exception:  # noqa: BLE001 (un envoi facultatif ne fait jamais echouer l'operation du ticket)
            diffusables = None
        session.info["_webhooks_tickets_diffusables"] = diffusables


def _a_envoyer(en_attente: list, tickets_diffusables: set) -> list:
    """Retire les tickets exclus ou non vérifiés, les doublons, et le changement de statut remplacé par la clôture."""
    clos = {r for t, r in en_attente if t == "ticket.clos"}
    retenus: list = []
    vus: set = set()
    for type_evenement, reference in en_attente:
        if type_evenement in TYPES_TICKETS:
            if reference not in tickets_diffusables or (type_evenement, reference) in vus:
                continue
            if type_evenement == "ticket.statut_modifie" and reference in clos:
                continue
            vus.add((type_evenement, reference))
        retenus.append((type_evenement, reference))
    return retenus


@event.listens_for(SASession, "after_commit")
def _apres_commit_webhooks(session) -> None:
    global _incidents_depot
    point = session.get_nested_transaction()
    if point is not None:
        # Point de sauvegarde libéré : ses événements remontent au point englobant (None : transaction racine).
        englobant = point.parent
        while englobant is not None and not englobant.nested:
            englobant = englobant.parent
        session.info["_webhooks_en_attente"] = [
            (t, r, englobant if p is point else p) for t, r, p in session.info.get("_webhooks_en_attente", [])
        ]
        return
    # Seuls partent les événements remontés jusqu'à la racine : un point annulé, fermé ou en erreur n'est jamais libéré.
    en_attente = [(t, r) for t, r, p in session.info.pop("_webhooks_en_attente", []) if p is None]
    diffusables = session.info.pop("_webhooks_tickets_diffusables", set())
    if diffusables is None:  # ici et non a la lecture : une seule ligne par operation
        log.warning("Webhook : lecture d'exclusion des tickets impossible, aucun evenement de ticket envoye")
        diffusables = set()
    en_attente = _a_envoyer(en_attente, diffusables)
    if not en_attente or not _actif():
        return
    non_envoyes = len(en_attente) - _PLAFOND_EVENEMENTS_PAR_ACTION
    if non_envoyes > 0:
        del en_attente[_PLAFOND_EVENEMENTS_PAR_ACTION:]
        log.warning(
            "Webhook : plafond de %d evenements par action atteint, %d evenement(s) non envoye(s)",
            _PLAFOND_EVENEMENTS_PAR_ACTION, non_envoyes,
        )
    expediteur = None
    for type_evenement, reference in en_attente:
        try:
            if expediteur is None:  # y compris la construction de l'expéditeur : tout est sous le filet
                expediteur = obtenir_expediteur()
            expediteur.enfiler(EvenementWebhook(type=type_evenement, reference=reference))
        except Exception as exc:  # noqa: BLE001 (le dépôt ne doit jamais transformer un commit réussi en erreur)
            with _incidents_depot_verrou:
                _incidents_depot += 1
                total = _incidents_depot
            # type d'exception et origine (fichier:ligne du code, jamais la charge) pour diagnostiquer
            cadre = traceback.extract_tb(exc.__traceback__)[-1]
            log.warning(
                "Webhook : incident au depot apres commit (%s, %s:%d, total=%d)",
                type(exc).__name__, os.path.basename(cadre.filename), cadre.lineno, total,
            )


@event.listens_for(SASession, "after_transaction_end")
def _fin_transaction_webhooks(session, transaction) -> None:
    # Fin de la transaction racine (commit déjà déposé, rollback ou close) : rien ne passe à la suivante.
    if transaction.parent is None:
        session.info.pop("_webhooks_en_attente", None)
        session.info.pop("_webhooks_tickets_diffusables", None)


def _dans_point_annule(marqueur, annule) -> bool:
    while marqueur is not None:
        if marqueur is annule:
            return True
        marqueur = marqueur.parent
    return False


@event.listens_for(SASession, "after_soft_rollback")
def _apres_soft_rollback_webhooks(session, ancien_point) -> None:
    if ancien_point.nested is False:
        # Annulation interne d'un flush en erreur : la transaction racine continue, rien à retirer ici
        # (le point englobant, jamais libéré, est écarté au commit ; la racine annulée l'est en fin de transaction).
        return
    # Un point de sauvegarde annulé ne retire que les événements déclarés dans ce point
    # (ou dans ses sous-points) : ceux déclarés avant lui partent au commit (revue #437).
    en_attente = session.info.get("_webhooks_en_attente")
    if en_attente:
        session.info["_webhooks_en_attente"] = [
            (t, r, p) for t, r, p in en_attente if not _dans_point_annule(p, ancien_point)
        ]
