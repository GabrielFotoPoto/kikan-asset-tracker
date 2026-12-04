# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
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

"""Controle de derive de l'horloge du serveur par SNTP (RFC 4330), en lecture seule.

Kikan compare periodiquement l'heure de son serveur a celle de serveurs de reference que l'organisme indique. Il ne regle
JAMAIS l'horloge systeme et ne bloque rien (ni remise, ni scellement) : il signale un ecart, rien de plus.

CE CONTROLE NE REMPLACE PAS UNE PREUVE DE DATE OPPOSABLE (horodatage RFC 3161 par une autorite tierce, KIKAN_TSA_URL) :
il detecte une horloge fausse, il n'atteste rien a un tiers.

Desactive par defaut : aucun paquet n'est envoye tant que l'organisme n'a pas active le controle (KIKAN_HORLOGE_ACTIVER ou, pour
compatibilite, KIKAN_HORLOGE_SERVEURS renseigne). Configuration par variables d'environnement (administrateur systeme), jamais
par l'interface :
- KIKAN_HORLOGE_ACTIVER : vrai pour activer ; faux par defaut. Avec KIKAN_HORLOGE_SERVEURS vide, le controle interroge alors le
  POOL PUBLIC PAR DEFAUT (POOL_PAR_DEFAUT, pool de France) : l'adresse IP du serveur Kikan lui est visible (aucune donnee de Kikan) ;
- KIKAN_HORLOGE_SERVEURS : liste `hote[:port]` separee par des virgules (5 au plus ; IPv6 entre crochets : [2001:db8::1]:123).
  Renseignee, elle active le controle sans KIKAN_HORLOGE_ACTIVER (installations existantes) sauf KIKAN_HORLOGE_ACTIVER=faux ;
- KIKAN_HORLOGE_SEUIL_MS : ecart au-dela duquel l'etat devient « derive » (defaut 1000) ;
- KIKAN_HORLOGE_INTERVALLE_SEC : intervalle entre deux mesures (defaut 3600, 60 au plus bas) ;
- KIKAN_HORLOGE_TIMEOUT_SEC : delai maximal d'attente d'un serveur (defaut 3).

Chaque mesure envoie, par serveur, un datagramme de 48 octets a sa premiere adresse resolue, puis un autre a l'adresse suivante
seulement si la precedente n'a pas repondu (3 adresses au plus : au plus 3 datagrammes par serveur et par intervalle). Les
echanges passent par netguard (anti-SSRF, epinglage DNS, politique KIKAN_CONNECTEURS_RESEAU_PRIVE) et la reponse n'est lue que
depuis l'adresse interrogee. Le datagramme ne contient aucune donnee de Kikan.
La derniere mesure reste en memoire (aucune table) et se perd au redemarrage.
"""
import logging
import os
import re
import secrets
import socket
import statistics
import struct
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from . import netguard
from .siem import entier_borne_env

log = logging.getLogger("kikan.horloge")

PORT_NTP = 123
SERVEURS_MAX = 5
POOL_PAR_DEFAUT = (("0.fr.pool.ntp.org", 123), ("1.fr.pool.ntp.org", 123))  # pool public de France, si active sans serveur
DELAI_ALLER_RETOUR_MAX_SEC = 2.0  # au-dela, l'incertitude de la mesure (delai / 2) rend l'ecart peu fiable
_TOLERANCE_DELAI_SEC = 0.05  # gigue d'horloge admise avant de juger un delai negatif impossible
_TAILLE_PAQUET = 48
_ADRESSES_MAX_PAR_SERVEUR = 3  # un nom peut en resoudre davantage (pool, IPv4 et IPv6) : borne le trafic sortant
_SECONDES_1900_A_1970 = 2_208_988_800
_ECHELLE = 1 << 32  # un horodatage NTP vaut des secondes (32 bits) et une fraction (32 bits)
_MODULO_64 = 1 << 64
_HOTE_VALIDE = re.compile(r"^[A-Za-z0-9.:_-]{1,253}$")
_VRAI = {"1", "true", "vrai", "oui", "yes", "on"}
_FAUX = {"0", "false", "faux", "non", "no", "off"}
_CODES_REFUS = {b"RATE", b"DENY", b"RSTR"}  # « kiss-o'-death » : le serveur demande de se taire


class ReponseInvalideError(ValueError):
    """Reponse NTP rejetee (usurpee, malformee, serveur non synchronise ou refus du serveur)."""


@dataclass(frozen=True)
class ConfigHorloge:
    serveurs: tuple[tuple[str, int], ...] = ()
    seuil_ms: int = 1000
    intervalle_sec: int = 3600
    timeout_sec: float = 3.0
    pool_par_defaut: bool = False  # vrai : les serveurs sont ceux du pool public par defaut (non choisis par l'organisme)

    @property
    def actif(self) -> bool:
        return bool(self.serveurs)


def _lire_serveur(brut: str) -> tuple[str, int] | None:
    """Decoupe `hote[:port]` ; None si l'entree est vide ou contient un caractere hors du jeu admis."""
    texte = brut.strip()
    if not texte:
        return None
    port_txt = None  # None : port par defaut
    if texte.startswith("["):
        hote, fermeture, reste = texte[1:].partition("]")
        if not fermeture or (reste and not reste.startswith(":")):
            return None  # crochet non ferme, ou suffixe inattendu apres le crochet
        port_txt = reste[1:] if reste else None
    elif texte.count(":") == 1:
        hote, _, port_txt = texte.partition(":")
    else:
        hote = texte  # nom ou IPv6 sans crochets (port par defaut)
    if not _HOTE_VALIDE.match(hote):
        return None
    if port_txt is None:
        return hote, PORT_NTP
    if not (port_txt.isascii() and port_txt.isdigit()) or not 1 <= int(port_txt) <= 65535:
        return None
    return hote, int(port_txt)


def _activation_explicite() -> bool | None:
    """KIKAN_HORLOGE_ACTIVER : True, False, ou None si absente. Une valeur inconnue desactive (le plus protecteur)."""
    brut = (os.environ.get("KIKAN_HORLOGE_ACTIVER") or "").strip().lower()
    if not brut:
        return None
    if brut in _VRAI:
        return True
    if brut not in _FAUX:
        log.warning("KIKAN_HORLOGE_ACTIVER invalide : controle de l'horloge desactive")
    return False


def _lire_serveurs() -> tuple[list[tuple[str, int]], bool]:
    """(serveurs valides, vrai si la variable contenait au moins une entree)."""
    serveurs: list[tuple[str, int]] = []
    renseigne = False
    for brut in (os.environ.get("KIKAN_HORLOGE_SERVEURS") or "").split(","):
        if not brut.strip():
            continue
        renseigne = True
        serveur = _lire_serveur(brut)
        if serveur is None:
            log.warning("KIKAN_HORLOGE_SERVEURS : entree ignoree (format hote[:port] invalide)")
        elif serveur not in serveurs:
            serveurs.append(serveur)
    if len(serveurs) > SERVEURS_MAX:
        log.warning("KIKAN_HORLOGE_SERVEURS : %d serveurs au plus, les suivants sont ignores", SERVEURS_MAX)
        serveurs = serveurs[:SERVEURS_MAX]
    return serveurs, renseigne


def charger_config() -> ConfigHorloge:
    """Lit la configuration depuis l'environnement. Desactivee par defaut : rien ne part sans activation explicite.

    - KIKAN_HORLOGE_ACTIVER=faux : desactive, meme avec des serveurs ;
    - serveurs renseignes : actif (compatibilite), avec ces serveurs ;
    - KIKAN_HORLOGE_ACTIVER=vrai et serveurs absents : actif sur le pool public par defaut ;
    - serveurs renseignes mais tous invalides : desactive (jamais de repli silencieux vers un pool public).
    """
    serveurs, renseigne = _lire_serveurs()
    activation = _activation_explicite()
    pool = False
    if activation is False or (renseigne and not serveurs):
        serveurs = []
    elif not renseigne and activation:
        serveurs, pool = list(POOL_PAR_DEFAUT), True
    return ConfigHorloge(
        serveurs=tuple(serveurs),
        pool_par_defaut=pool,
        seuil_ms=entier_borne_env("KIKAN_HORLOGE_SEUIL_MS", 1000, 10, 3_600_000),
        intervalle_sec=entier_borne_env("KIKAN_HORLOGE_INTERVALLE_SEC", 3600, 60, 86_400),
        timeout_sec=float(entier_borne_env("KIKAN_HORLOGE_TIMEOUT_SEC", 3, 1, 10)),
    )


# --- Protocole SNTP (RFC 4330) ---

def _vers_ntp(secondes_unix: float) -> int:
    """Instant Unix -> horodatage NTP 64 bits (les secondes sont prises modulo 2^32 : le debordement de 2036 est neutre)."""
    return int((secondes_unix + _SECONDES_1900_A_1970) * _ECHELLE) % _MODULO_64


def _ecart_ntp(a: int, b: int) -> float:
    """Difference a - b en secondes, calculee modulo 2^64 et signee : exacte meme a cheval sur deux eres NTP."""
    delta = (a - b) % _MODULO_64
    if delta >= _MODULO_64 // 2:
        delta -= _MODULO_64
    return delta / _ECHELLE


def construire_requete(instant_unix: float) -> tuple[bytes, int]:
    """Paquet client (version 4, mode 3) et horodatage d'emission, dont la fraction basse est aleatoire (anti-usurpation)."""
    emission = (_vers_ntp(instant_unix) & ~0xFFFF) | secrets.randbits(16)
    return struct.pack("!B3x36xQ", (4 << 3) | 3, emission), emission


def analyser_reponse(reponse: bytes, emission: int, recu_unix: float) -> float:
    """Valide la reponse et rend l'ecart (secondes) horloge du serveur - horloge locale : ((t1-t0)+(t2-t3))/2.

    Leve ReponseInvalideError si la reponse n'est pas celle du serveur interroge pour CETTE requete ou si le serveur
    n'est pas fiable (non synchronise, alarme, refus, delai aller-retour hors borne).
    """
    if len(reponse) < _TAILLE_PAQUET:
        raise ReponseInvalideError("reponse trop courte")
    octet0, strate, _, _, _, _, ref_id, _, originate, recu_serveur, emis_serveur = struct.unpack(
        "!BBbbII4sQQQQ", reponse[:_TAILLE_PAQUET])
    mode, version, indicateur = octet0 & 0x7, (octet0 >> 3) & 0x7, octet0 >> 6
    if mode != 4 or version not in (3, 4):
        raise ReponseInvalideError("reponse qui n'est pas celle d'un serveur")
    if originate != emission:
        raise ReponseInvalideError("reponse non liee a la requete")
    if strate == 0:
        motif = "refus du serveur" if ref_id in _CODES_REFUS else "serveur indisponible"
        raise ReponseInvalideError(motif)
    if indicateur == 3 or strate > 15:
        raise ReponseInvalideError("serveur non synchronise")
    if recu_serveur == 0 or emis_serveur == 0:
        raise ReponseInvalideError("horodatages du serveur absents")
    retour = _vers_ntp(recu_unix)
    delai = _ecart_ntp(retour, emission) - _ecart_ntp(emis_serveur, recu_serveur)
    if not -_TOLERANCE_DELAI_SEC <= delai <= DELAI_ALLER_RETOUR_MAX_SEC:
        raise ReponseInvalideError("delai aller-retour hors borne")
    return (_ecart_ntp(recu_serveur, emission) + _ecart_ntp(emis_serveur, retour)) / 2


def mesurer_serveur(hote: str, port: int, timeout_sec: float) -> float:
    """Un echange SNTP via netguard ; rend l'ecart en secondes ou leve (OSError, AdresseInterditeError, ReponseInvalideError)."""
    cibles = netguard.resoudre_cible(hote, port, socktype=socket.SOCK_DGRAM)[:_ADRESSES_MAX_PAR_SERVEUR]
    derniere_erreur: OSError | None = None
    for cible in cibles:
        # Requete neuve (donc nouvelle origine t0) par adresse : apres l'attente d'une adresse muette, un t0 perime
        # ferait rejeter a tort la reponse de la suivante (delai aller-retour hors borne).
        requete, emission = construire_requete(time.time())
        try:
            reponse = netguard.echanger_udp_epingle([cible], requete, timeout_sec)
        except OSError as exc:
            derniere_erreur = exc
            continue
        return analyser_reponse(reponse, emission, time.time())
    raise derniere_erreur or OSError("Aucune adresse cible disponible")


def _erreur_lisible(exc: Exception) -> str:
    """Motif court et sans detail reseau pour l'ecran (jamais l'exception brute)."""
    if isinstance(exc, ReponseInvalideError):
        return str(exc)
    if isinstance(exc, netguard.AdresseInterditeError):
        return "adresse refusee par la politique reseau"
    if isinstance(exc, TimeoutError):
        return "pas de reponse"
    if isinstance(exc, socket.gaierror):
        return "nom non resolu"
    return "injoignable"


def mesurer(cfg: ConfigHorloge) -> dict:
    """Interroge chaque serveur (jamais sous verrou) et en tire l'etat : mediane des mesures valides."""
    resultats = []
    for hote, port in cfg.serveurs:
        try:
            resultats.append({"hote": hote, "ecart_ms": round(mesurer_serveur(hote, port, cfg.timeout_sec) * 1000), "erreur": None})
        except (OSError, ValueError) as exc:
            resultats.append({"hote": hote, "ecart_ms": None, "erreur": _erreur_lisible(exc)})
    valides = [r["ecart_ms"] for r in resultats if r["ecart_ms"] is not None]
    ecart = round(statistics.median(valides)) if valides else None
    if ecart is None:
        statut = "injoignable"
    else:
        statut = "derive" if abs(ecart) > cfg.seuil_ms else "ok"
    return {"statut": statut, "ecart_ms": ecart, "seuil_ms": cfg.seuil_ms, "serveurs": resultats,
            "mesure_le": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}


class SurveillanceHorloge:
    """Fil dedie : une mesure au demarrage puis une par intervalle ; la derniere mesure reste en memoire seulement."""

    def __init__(self, cfg: ConfigHorloge | None = None):
        self._cfg = cfg if cfg is not None else charger_config()
        self._lock = threading.Lock()
        self._derniere: dict | None = None
        self._arret = threading.Event()
        self._fil: threading.Thread | None = None

    def demarrer(self) -> None:
        if not self._cfg.actif:
            return
        self._arret.clear()
        self._fil = threading.Thread(target=self._boucle, name="kikan-horloge", daemon=True)
        self._fil.start()
        log.info("Controle de derive de l'horloge actif (%d serveur(s)%s, toutes les %d s)", len(self._cfg.serveurs),
                 ", pool public par defaut : l'adresse IP du serveur lui est visible" if self._cfg.pool_par_defaut else "",
                 self._cfg.intervalle_sec)

    def arreter(self, delai_sec: float = 2.0) -> None:
        self._arret.set()
        fil = self._fil
        if fil is not None and fil.is_alive():
            fil.join(timeout=delai_sec)

    def mesurer_maintenant(self) -> None:
        resultat = mesurer(self._cfg)
        with self._lock:
            self._derniere = resultat
        if resultat["statut"] != "ok":
            log.warning("Horloge du serveur : etat %s (ecart %s ms, seuil %d ms)", resultat["statut"],
                        resultat["ecart_ms"], self._cfg.seuil_ms)

    def _boucle(self) -> None:
        while not self._arret.is_set():
            try:
                self.mesurer_maintenant()
            except Exception as exc:  # noqa: BLE001 - la surveillance ne doit jamais s'arreter ni gener l'application
                log.warning("Horloge du serveur : mesure impossible (%s)", type(exc).__name__)
            self._arret.wait(self._cfg.intervalle_sec)

    def etat(self) -> dict:
        base = {"statut": "desactive", "ecart_ms": None, "seuil_ms": self._cfg.seuil_ms, "serveurs": [], "mesure_le": None,
                "pool_public": self._cfg.pool_par_defaut}
        if not self._cfg.actif:
            return base
        with self._lock:
            derniere = self._derniere
        return {**derniere, "pool_public": self._cfg.pool_par_defaut} if derniere else {**base, "statut": "en_attente"}


_surveillance: SurveillanceHorloge | None = None
_init_lock = threading.Lock()


def obtenir_surveillance() -> SurveillanceHorloge:
    global _surveillance
    if _surveillance is None:
        with _init_lock:
            if _surveillance is None:
                _surveillance = SurveillanceHorloge()
    return _surveillance


def demarrer() -> None:
    obtenir_surveillance().demarrer()


def arreter() -> None:
    if _surveillance is not None:
        _surveillance.arreter()


def etat() -> dict:
    return obtenir_surveillance().etat()
