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

"""422 de validation sur /v1 : `loc` ne reprend jamais une cle choisie par le client.

Un element de `loc` n'est conserve que s'il est un indice, une origine (body, query...) ou un nom
de champ declare dans les modeles de la route. Toute autre cle (champ inconnu, cle de dictionnaire)
devient la valeur neutre fixe CLE_INCONNUE.
"""
import types
import typing

from pydantic import BaseModel

CLE_INCONNUE = "(champ inconnu)"
ORIGINES = frozenset({"body", "query", "path", "header", "cookie"})
LONGUEUR_MAX = 64


def _modeles_dans(annotation, vus: set) -> None:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation in vus:
            return
        vus.add(annotation)
        for champ in annotation.model_fields.values():
            _modeles_dans(champ.annotation, vus)
        return
    for arg in typing.get_args(annotation):
        if isinstance(arg, (type, types.GenericAlias)) or typing.get_origin(arg) is not None:
            _modeles_dans(arg, vus)


def noms_connus(route) -> frozenset[str]:
    """Noms de champs declares (et alias) des modeles de corps et des parametres de la route."""
    modeles: set = set()
    corps = getattr(route, "body_field", None)
    if corps is not None:
        _modeles_dans(corps.field_info.annotation, modeles)
    noms = {nom for m in modeles for nom in m.model_fields}
    noms |= {champ.alias for m in modeles for champ in m.model_fields.values() if champ.alias}
    dependant = getattr(route, "dependant", None)
    for param in getattr(dependant, "query_params", []) + getattr(dependant, "path_params", []):
        noms.add(param.name)
    return frozenset(noms)


def loc_sur(loc, connus: frozenset[str]) -> list:
    sur = []
    for i, element in enumerate(loc):
        if isinstance(element, int):
            sur.append(element)
        elif i == 0 and element in ORIGINES:
            sur.append(element)
        elif isinstance(element, str) and element in connus and len(element) <= LONGUEUR_MAX:
            sur.append(element)
        else:
            sur.append(CLE_INCONNUE)
    return sur


def assainir_loc(route, erreurs: list) -> list:
    """Copie des erreurs dont `loc` ne contient que des noms de champs declares."""
    connus = noms_connus(route)
    return [{**err, "loc": loc_sur(err.get("loc", ()), connus)} if isinstance(err, dict) else err for err in erreurs]
