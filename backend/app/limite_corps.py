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

"""Plafond de taille des corps HTTP cote backend (independant de nginx).

Rejette en HTTP 413 neutre toute requete dont le Content-Length ou le flux recu depasse
le plafond de sa route, avant que Starlette n'ecrive un fichier temporaire sur disque.
Les plafonds reprennent les limites metier existantes (KIKAN_MAX_IMPORT_MB, KIKAN_MAX_CHARTE_MB,
pieces jointes 10 Mo, logos/icones, imports /v1 en base64) et KIKAN_MAX_BODY_MB par defaut.
"""
import asyncio
import json
import re
import time

from .db import entier_env

_METHODES_AVEC_CORPS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MARGE_MULTIPART = 512 * 1024
_MARGE_JSON = 1024 * 1024
# Vidange bornee en flux (sans stockage memoire ni disque) avant de repondre 413 sur un depassement modere :
# evite un TCP RST (ECONNRESET / 502) pendant que le client HTTP/1.1 termine son ecriture reseau, tout en
# coupant immediatement sans rien lire un corps manifestement abusif ou lent (slowloris).
_MARGE_VIDANGE = 4 * 1024 * 1024
_DELAI_VIDANGE_S = 2.0
_RE_IMPORT = re.compile(r"^/import/[^/]+$")
_RE_V1_IMPORT = re.compile(r"^/v1/import/[^/]+$")
_RE_VM_IMPORT = re.compile(r"^/vm/import(/apercu)?$")
_RE_V1_VM_IMPORT = re.compile(r"^/v1/vm/import(/apercu)?$")
_RE_PJ = re.compile(r"^(?:/v1)?/tickets/[^/]+/pieces-jointes$")
_RE_SIGN = re.compile(r"^/assignments/\d+/sign$")
_ROUTES_LOGO = frozenset({
    "/parametres/pdf/logo",
    "/parametres/icone",
    "/v1/parametres/pdf/logo",
    "/v1/parametres/icone",
    "/parametres/postes/import",
    "/v1/parametres/postes/import",
})
_ROUTES_SIGNATURE = frozenset({"/assignments/echange", "/lifecycle/restituer"})
_CORPS_413 = json.dumps({"detail": "Fichier trop volumineux"}).encode("utf-8")
_ENTETES_413 = [
    (b"content-type", b"application/json"),
    (b"content-length", str(len(_CORPS_413)).encode("ascii")),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
]


class _CorpsTropVolumineux(BaseException):
    """Signal interne quand le flux recu depasse le plafond de la route (BaseException pour ne pas etre converti en 400 par FastAPI)."""


def plafond_corps_octets(path: str) -> int:
    """Plafond maximal du corps HTTP (en octets) pour un chemin donne."""
    chemin = "/" + path.lstrip("/")
    if _RE_IMPORT.match(chemin) or _RE_VM_IMPORT.match(chemin):
        return entier_env("KIKAN_MAX_IMPORT_MB", 5, 1, 50) * 1024 * 1024 + _MARGE_MULTIPART
    if _RE_V1_IMPORT.match(chemin) or _RE_V1_VM_IMPORT.match(chemin):
        # Import /v1 en base64 : 2 Mo bruts (~2,7 Mo base64) + enveloppe JSON.
        return 4 * 1024 * 1024
    if chemin == "/policies":
        return entier_env("KIKAN_MAX_CHARTE_MB", 10, 1, 50) * 1024 * 1024 + _MARGE_MULTIPART
    if chemin == "/v1/chartes":
        charte_octets = entier_env("KIKAN_MAX_CHARTE_MB", 10, 1, 50) * 1024 * 1024
        return int(charte_octets * 4 / 3) + _MARGE_JSON
    if _RE_PJ.match(chemin):
        # Plafond max configurable en base pour une piece jointe : 10 Mio + enveloppe multipart.
        return 10 * 1024 * 1024 + _MARGE_MULTIPART
    if chemin in _ROUTES_LOGO:
        return 1 * 1024 * 1024
    if chemin in _ROUTES_SIGNATURE or _RE_SIGN.match(chemin):
        return 2 * 1024 * 1024
    return entier_env("KIKAN_MAX_BODY_MB", 12, 1, 100) * 1024 * 1024


async def _vidanger_flux(receive, octets_max: int) -> None:
    """Lit et jette au fil de l'eau au plus `octets_max` octets dans un delai borne, sans rien garder en memoire."""
    lus = 0
    echeance = time.monotonic() + _DELAI_VIDANGE_S
    while lus <= octets_max:
        restant = echeance - time.monotonic()
        if restant <= 0:
            return
        try:
            msg = await asyncio.wait_for(receive(), timeout=restant)
        except (asyncio.TimeoutError, OSError):
            return
        if msg.get("type") != "http.request":
            return
        lus += len(msg.get("body") or b"")
        if not msg.get("more_body", False):
            return


async def _repondre_413(send) -> None:
    await send({"type": "http.response.start", "status": 413, "headers": list(_ENTETES_413)})
    await send({"type": "http.response.body", "body": _CORPS_413})


class LimiteCorpsMiddleware:
    """Middleware ASGI pur qui refuse en 413 tout corps au-dela du plafond de la route."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") not in _METHODES_AVEC_CORPS:
            await self.app(scope, receive, send)
            return

        plafond = plafond_corps_octets(scope.get("path", ""))
        for cle, val in scope.get("headers") or ():
            if cle.lower() == b"content-length":
                try:
                    declare = int(val.decode("ascii").strip())
                except (ValueError, UnicodeDecodeError):
                    break
                if declare > plafond:
                    if declare <= plafond + _MARGE_VIDANGE:
                        await _vidanger_flux(receive, declare)
                    await _repondre_413(send)
                    return
                break

        recu = 0
        depasse = False
        fin_flux = False
        reponse_demarree = False

        async def receive_borne():
            nonlocal recu, depasse, fin_flux
            msg = await receive()
            if msg.get("type") == "http.request":
                if not msg.get("more_body", False):
                    fin_flux = True
                recu += len(msg.get("body") or b"")
                if recu > plafond:
                    depasse = True
                    raise _CorpsTropVolumineux()
            return msg

        async def send_suivi(msg):
            nonlocal reponse_demarree
            if depasse and not reponse_demarree:
                return
            if msg.get("type") == "http.response.start":
                reponse_demarree = True
            await send(msg)

        try:
            await self.app(scope, receive_borne, send_suivi)
        except BaseException:
            if depasse:
                if not fin_flux:
                    await _vidanger_flux(receive, _MARGE_VIDANGE)
                if not reponse_demarree:
                    await _repondre_413(send)
                return
            raise
        if depasse and not reponse_demarree:
            if not fin_flux:
                await _vidanger_flux(receive, _MARGE_VIDANGE)
            await _repondre_413(send)
