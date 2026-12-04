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

"""Horodatage RFC 3161 facultatif du scellement : garde reseau, repli propre et etat (lot P12).

Desactive par defaut : sans KIKAN_TSA_URL, rien ne part. Active, chaque PDF scelle envoie a l'autorite d'horodatage
l'EMPREINTE SHA-256 du document (jamais le document) ; l'autorite voit aussi l'adresse IP du serveur Kikan.

- Garde reseau : la connexion passe par netguard (anti-SSRF, epinglage DNS : l'adresse validee est celle utilisee, TLS verifie
  sur le nom), sans proxy ni redirection suivie, reponse bornee en taille et en temps.
- Repli propre : si l'autorite est injoignable ou repond mal, le PDF est scelle SANS horodatage (jamais de remise bloquee) ; le
  repli est signale (etat) et une pause de PAUSE_APRES_ECHEC_SEC evite d'attendre le delai a chaque scellement.
- Etat en memoire seulement (aucune table) : derniere tentative, motif court, nombre de PDF scelles sans horodatage.
- Ne remplace pas le controle de derive de l'horloge (horloge.py) : le controle detecte une horloge fausse, l'horodatage
  tiers atteste une date a un tiers. Kikan ne valide pas le certificat de l'autorite au scellement : c'est le lecteur du PDF.
"""
import asyncio
import hashlib
import logging
import os
import socket
import threading
import time
import urllib.parse
from datetime import datetime, timezone

import aiohttp
from aiohttp.abc import AbstractResolver
from pyhanko.sign.timestamps import HTTPTimeStamper, TimestampRequestError

from . import netguard

log = logging.getLogger("kikan.horodatage")

TIMEOUT_SEC = 5
PAUSE_APRES_ECHEC_SEC = 60
REPONSE_MAX_OCTETS = 262_144  # un jeton RFC 3161 avec ses certificats tient en quelques Ko
_URL_MAX = 2048

MOTIF_ADRESSE_REFUSEE = "adresse refusee par la politique reseau"
MOTIF_ADRESSE_INVALIDE = "adresse de l'autorite invalide"
MOTIF_INJOIGNABLE = "autorite injoignable"
MOTIF_DELAI = "delai depasse"
MOTIF_ERREUR_AUTORITE = "erreur de l'autorite"
MOTIF_REPONSE_INVALIDE = "reponse invalide"


class _AdresseRefusee(OSError):
    """Resolution refusee par netguard (distinguee d'une panne reseau pour le motif affiche)."""


def probleme_url(url: str) -> str | None:
    """Motif de refus syntaxique de l'adresse de l'autorite (None si acceptable). Aucun acces reseau."""
    texte = (url or "").strip()
    if not texte or len(texte) > _URL_MAX or any(ord(c) < 33 or ord(c) == 127 for c in texte):
        return MOTIF_ADRESSE_INVALIDE
    try:
        analyse = urllib.parse.urlparse(texte)
        port = analyse.port
    except ValueError:
        return MOTIF_ADRESSE_INVALIDE
    if analyse.scheme not in ("http", "https") or not analyse.hostname or analyse.username or analyse.password:
        return MOTIF_ADRESSE_INVALIDE
    if port is not None and not 1 <= port <= 65535:
        return MOTIF_ADRESSE_INVALIDE
    return None


class _ResolveurEpingle(AbstractResolver):
    """Resolveur aiohttp qui passe par netguard : toutes les adresses sont controlees, la connexion utilise celles-la."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        try:
            cibles = await asyncio.get_running_loop().run_in_executor(None, lambda: netguard.resoudre_cible(host, port))
        except netguard.AdresseInterditeError as exc:
            raise _AdresseRefusee("adresse refusee") from exc
        return [{"hostname": host, "host": sockaddr[0], "port": port, "family": fam, "proto": 0,
                 "flags": socket.AI_NUMERICHOST | socket.AI_NUMERICSERV}
                for fam, _, _, sockaddr in cibles]

    async def close(self):
        return None


class AutoriteTemps(HTTPTimeStamper):
    """Client RFC 3161 de pyHanko, avec la garde reseau de Kikan (netguard, sans redirection ni proxy, reponse bornee)."""

    def __init__(self, url: str):
        super().__init__(url, timeout=TIMEOUT_SEC)
        self.motif_echec: str | None = None

    async def async_request_tsa_response(self, req):
        self.motif_echec = None
        await self._controler_adresse()
        connecteur = aiohttp.TCPConnector(resolver=_ResolveurEpingle(), use_dns_cache=False, force_close=True)
        try:
            async with aiohttp.ClientSession(connector=connecteur, trust_env=False) as session, session.post(
                    self.url, headers=await self.async_request_headers(), data=req.dump(), allow_redirects=False,
                    timeout=aiohttp.ClientTimeout(total=self.timeout)) as reponse:
                if reponse.status != 200:
                    self._echec(MOTIF_ERREUR_AUTORITE)
                if reponse.headers.get("Content-Type") != "application/timestamp-reply":
                    self._echec(MOTIF_REPONSE_INVALIDE)
                donnees = await reponse.content.read(REPONSE_MAX_OCTETS + 1)
                if len(donnees) > REPONSE_MAX_OCTETS:
                    self._echec(MOTIF_REPONSE_INVALIDE)
        except TimestampRequestError:
            raise
        except TimeoutError:
            self._echec(MOTIF_DELAI)
        except (aiohttp.ClientError, OSError) as exc:
            self._echec(MOTIF_ADRESSE_REFUSEE if _refusee_par_netguard(exc) else MOTIF_INJOIGNABLE, exc)
        try:
            from asn1crypto import tsp
            return tsp.TimeStampResp.load(donnees)
        except ValueError:
            self._echec(MOTIF_REPONSE_INVALIDE)

    async def _controler_adresse(self) -> None:
        """aiohttp ne passe pas par le resolveur pour une adresse IP litterale : elle est controlee ici (sans DNS)."""
        hote = urllib.parse.urlparse(self.url).hostname or ""
        refus = await asyncio.get_running_loop().run_in_executor(None, netguard.probleme_hote, hote)
        if refus:
            self._echec(MOTIF_ADRESSE_REFUSEE)

    def _echec(self, motif: str, cause: BaseException | None = None):
        self.motif_echec = motif
        raise TimestampRequestError("Echec de l'horodatage : " + motif) from cause


def _refusee_par_netguard(exc: BaseException) -> bool:
    while exc is not None:
        if isinstance(exc, _AdresseRefusee):
            return True
        exc = exc.__cause__ or getattr(exc, "os_error", None) or exc.__context__
    return False


# --- Etat en memoire et repli ---

_verrou = threading.Lock()
_derniere_tentative: datetime | None = None
_derniere_reussie: bool | None = None
_dernier_motif: str | None = None
_sans_horodatage = 0
_pause_jusqua = 0.0
_autorite: AutoriteTemps | None = None


def reinitialiser() -> None:
    """Remet l'etat a zero (tests, ou changement d'adresse)."""
    global _derniere_tentative, _derniere_reussie, _dernier_motif, _sans_horodatage, _pause_jusqua, _autorite
    with _verrou:
        _derniere_tentative = _derniere_reussie = _dernier_motif = _autorite = None
        _sans_horodatage, _pause_jusqua = 0, 0.0


def _maintenant() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _noter(reussie: bool, motif: str | None) -> None:
    global _derniere_tentative, _derniere_reussie, _dernier_motif, _pause_jusqua
    with _verrou:
        _derniere_tentative, _derniere_reussie, _dernier_motif = _maintenant(), reussie, motif
        _pause_jusqua = 0.0 if reussie else time.monotonic() + PAUSE_APRES_ECHEC_SEC
    if not reussie:
        log.warning("Horodatage RFC 3161 : %s (PDF scelles sans horodatage pendant %d s)", motif, PAUSE_APRES_ECHEC_SEC)


def _compter_sans_horodatage() -> None:
    global _sans_horodatage
    with _verrou:
        _sans_horodatage += 1


def etat(url: str | None) -> dict:
    """Etat pour l'ecran et /v1 : desactive, invalide (adresse), non_verifie, ok ou repli. Jamais l'adresse de l'autorite."""
    sortie = {"statut": "desactive", "derniere_tentative": None, "motif": None, "scelles_sans_horodatage": 0}
    with _verrou:
        sortie["scelles_sans_horodatage"] = _sans_horodatage
        if not (url or "").strip():
            return sortie
        invalide = probleme_url(url)
        if invalide:
            return {**sortie, "statut": "invalide", "motif": invalide}
        if _derniere_reussie is None:
            return {**sortie, "statut": "non_verifie"}
        tentative = _derniere_tentative.isoformat() if _derniere_tentative else None
        if _derniere_reussie:
            return {**sortie, "statut": "ok", "derniere_tentative": tentative}
        return {**sortie, "statut": "repli", "derniere_tentative": tentative, "motif": _dernier_motif}


def pour_scellement(url: str | None) -> AutoriteTemps | None:
    """Client a utiliser pour ce scellement, ou None : desactive, adresse invalide ou pause apres un echec (repli compte)."""
    global _autorite
    if not (url or "").strip():
        return None
    if probleme_url(url) or time.monotonic() < _pause_jusqua:
        _compter_sans_horodatage()
        return None
    with _verrou:
        if _autorite is None or _autorite.url != url:
            _autorite = AutoriteTemps(url)
        return _autorite


def noter_succes() -> None:
    _noter(True, None)


def noter_echec(autorite: AutoriteTemps) -> None:
    """Un horodatage a echoue : le PDF est scelle sans (repli), signale dans l'etat."""
    _noter(False, autorite.motif_echec or MOTIF_REPONSE_INVALIDE)
    _compter_sans_horodatage()


def essayer(url: str) -> dict:
    """Essai a la demande de l'informatique : une empreinte ALEATOIRE (aucun document) est horodatee ; l'etat est mis a jour."""
    motif = probleme_url(url)
    if motif:
        _noter(False, motif)
        return etat(url)
    autorite = AutoriteTemps(url)
    try:
        asyncio.run(autorite.async_timestamp(hashlib.sha256(os.urandom(32)).digest(), "sha256"))
    except Exception:  # noqa: BLE001  (toute cause est ramenee a un motif court ; l'exception brute n'est jamais exposee)
        _noter(False, autorite.motif_echec or MOTIF_REPONSE_INVALIDE)
    else:
        _noter(True, None)
    return etat(url)
