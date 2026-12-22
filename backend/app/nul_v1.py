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

"""Caractere NUL sur /v1 : PostgreSQL ne le stocke pas, toute requete qui en porte un finissait en 500.

Application dans api_auth, apres l'authentification (401 et 403 inchanges) et avant la lecture des parametres par
la route :
- chemin : la valeur est remplacee par un caractere qu'aucun objet ne porte ; la route rend son propre 404, comme pour un
  objet inexistant ;
- PUT /v1/.../{id_externe} : 422, ce chemin cree l'objet, il ne faut rien creer sous le caractere de remplacement ;
- parametres de requete : 422 ;
- corps JSON des routes d'un ticket existant (/v1/tickets/{reference}/...) : 422, avant toute lecture ou ecriture.
Ailleurs, les corps restent traites par les routes, dont certaines retirent deja le caractere (fiches, lots d'import, mails
entrants). Si un NUL atteint quand meme la base, le pilote le refuse : est_refus_nul permet a main.py de rendre 422, pas 500."""
import json
import secrets

from fastapi import HTTPException, Request

REFUS = "Caract\u00e8re NUL refus\u00e9"
# Tire au demarrage : personne ne peut avoir cree a l'avance un objet portant cet identifiant.
_REMPLACANT = "\ufffd" + secrets.token_hex(12)


def _contient_nul(valeur) -> bool:
    pile = [valeur]
    while pile:  # sans recursion : la profondeur du JSON est choisie par l'appelant
        v = pile.pop()
        if isinstance(v, str):
            if "\x00" in v:
                return True
        elif isinstance(v, dict):
            pile.extend(v.keys())
            pile.extend(v.values())
        elif isinstance(v, list):
            pile.extend(v)
    return False


async def corps_contient_nul(request: Request) -> bool:
    """Le corps JSON d'une action sur un ticket porte-t-il un NUL ? Rend un drapeau : le refus attend l'authentification.

    Aucun autre corps n'est lu ici (avant authentification) : seules ces routes en ont besoin, et elles le lisent deja."""
    if request.method not in ("POST", "PUT", "PATCH") or "reference" not in request.path_params:
        return False
    media = request.headers.get("content-type", "application/json").split(";")[0].strip().lower()
    if not (media.startswith("application/") and media.endswith("json")):
        return False
    try:
        return _contient_nul(await request.json())
    except (ValueError, RecursionError):
        return False  # corps illisible : FastAPI le refuse lui-meme


def est_refus_nul(exc: ValueError) -> bool:
    """Refus du pilote PostgreSQL (psycopg2), leve avant tout envoi a la base."""
    return "NUL (0x00)" in str(exc)


def refuser_nul(request: Request, corps_nul: bool) -> None:
    if (corps_nul and "reference" in request.path_params) or any("\x00" in k or "\x00" in v for k, v in request.query_params.multi_items()):
        raise HTTPException(422, REFUS)
    for nom, valeur in request.path_params.items():
        if isinstance(valeur, str) and "\x00" in valeur:
            if request.method == "PUT" and nom == "id_externe":
                raise HTTPException(422, REFUS)
            request.path_params[nom] = _REMPLACANT
