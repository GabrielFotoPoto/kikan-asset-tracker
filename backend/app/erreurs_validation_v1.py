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

Le filtre suit le chemin de `loc` dans le schema de la route, element par element. Un element n'est garde
que s'il est un indice, une origine (body, query...) ou un champ (ou alias) declare A CE NIVEAU du schema.
Sous un champ de type dict ou Any, toute cle devient la valeur neutre fixe CLE_INCONNUE, meme si elle porte
le nom d'un champ declare ailleurs.
"""
import collections.abc
import types
import typing

from pydantic import BaseModel

CLE_INCONNUE = "(champ inconnu)"
ORIGINES = frozenset({"body", "query", "path", "header", "cookie"})
LONGUEUR_MAX = 64
_TYPES_PARAMS = {"query": "query_params", "path": "path_params", "header": "header_params", "cookie": "cookie_params"}


def _aplatit(annotations) -> list:
    """Retire Annotated, Optional et unions : ne reste que des types concrets."""
    sortie = []
    for annotation in annotations:
        origine = typing.get_origin(annotation)
        if origine is typing.Annotated:
            sortie += _aplatit(typing.get_args(annotation)[:1])
        elif origine is typing.Union or origine is types.UnionType:
            sortie += _aplatit(typing.get_args(annotation))
        elif annotation is not type(None):
            sortie.append(annotation)
    return sortie


def _est(annotation, famille) -> bool:
    origine = typing.get_origin(annotation) or annotation
    return isinstance(origine, type) and issubclass(origine, famille) and not issubclass(origine, (str, bytes))


def _noms_champ(nom, champ) -> set:
    noms = {nom}
    for alias in (champ.alias, champ.validation_alias):
        if isinstance(alias, str):
            noms.add(alias)
    return noms


def _avance(annotations, element) -> tuple[bool, list]:
    """(element garde ?, annotations du niveau suivant) pour un element de loc."""
    garde = isinstance(element, int)
    suivantes: list = []
    for annotation in _aplatit(annotations):
        args = typing.get_args(annotation)
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            if isinstance(element, str):
                for nom, champ in annotation.model_fields.items():
                    if element in _noms_champ(nom, champ):
                        garde = True
                        suivantes.append(champ.annotation)
        elif _est(annotation, collections.abc.Mapping):
            suivantes += args[1:2]
        elif isinstance(element, int) and _est(annotation, collections.abc.Collection):
            suivantes += args if _est(annotation, tuple) else args[:1]
    return garde, suivantes


def _parametres(dependant, categorie: str) -> dict:
    """Nom (et alias) -> annotation des parametres de la route et de ses dependances."""
    trouves: dict = {}
    for param in getattr(dependant, categorie, []):
        for nom in {param.name, getattr(param, "alias", None)} - {None}:
            trouves[nom] = param.field_info.annotation
    for sous in getattr(dependant, "dependencies", []):
        trouves.update(_parametres(sous, categorie))
    return trouves


def racines(route) -> dict:
    """Origine -> annotation du corps, ou {nom: annotation} des parametres declares."""
    corps = getattr(route, "body_field", None)
    dependant = getattr(route, "dependant", None)
    resultat: dict = {origine: _parametres(dependant, categorie) for origine, categorie in _TYPES_PARAMS.items()}
    if corps is not None:
        resultat["body"] = corps.field_info.annotation
    return resultat


def _loc_element(element, position, courant, racines_route):
    """(element sur, annotations suivantes) ; `courant` est None tant que l'origine n'est pas lue."""
    if position == 0:
        if element in ORIGINES:
            return element, racines_route.get(element)
        return CLE_INCONNUE, None
    if isinstance(courant, dict):   # parametres d'une origine (query, path...) : nom -> annotation
        if isinstance(element, str) and element in courant:
            return element, [courant[element]]
        return (element, []) if isinstance(element, int) else (CLE_INCONNUE, [])
    garde, suivantes = _avance(courant or [], element)
    if garde and not (isinstance(element, str) and len(element) > LONGUEUR_MAX):
        return element, suivantes
    return CLE_INCONNUE, suivantes


def loc_sur(loc, racines_route: dict) -> list:
    sur: list = []
    courant = None
    for position, element in enumerate(loc):
        valeur, suite = _loc_element(element, position, courant, racines_route)
        sur.append(valeur)
        if isinstance(suite, dict):
            courant = suite
        elif position == 0:
            courant = [] if suite is None else [suite]
        else:
            courant = suite
    return sur


def assainir_loc(route, erreurs: list) -> list:
    """Copie des erreurs dont `loc` ne contient que des noms de champs declares au bon niveau."""
    racines_route = racines(route)
    return [{**err, "loc": loc_sur(err.get("loc", ()), racines_route)} if isinstance(err, dict) else err for err in erreurs]
