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

"""Minimum d'informations d'un materiel saisi dans l'interface (routes internes POST et PUT /assets).

REGLE VALIDEE par l'utilisateur (gain rapide GR3 de l'audit d'ergonomie, #166, validee lors de la relecture de #268) : un type, et de quoi
retrouver l'objet physique (numero de serie ou identifiant interne ; un identifiant externe pose par un import ou par
l'API compte aussi, pour qu'un materiel importe reste modifiable). L'entite n'est pas exigee : elle reste facultative
dans le modele et dans les imports. Pour changer la regle, ne toucher qu'a ce module et a ses tests.

Hors champ : l'import CSV/XLSX, l'import GLPI et l'API /v1 (contrat AssetIn, type deja obligatoire) ont leurs propres
controles et ne passent pas par ici.
"""
from typing import Protocol

ACTIONNABLES = ("numero_serie", "identifiant_interne", "id_externe")


class Saisie(Protocol):
    type: str | None
    numero_serie: str | None
    identifiant_interne: str | None
    id_externe: str | None


def _rempli(valeur: str | None) -> bool:
    return bool(valeur and valeur.strip())


def champs_manquants(data: Saisie) -> list[str]:
    """Libelles des informations obligatoires absentes (liste vide : la saisie est complete)."""
    manquants = []
    if not _rempli(data.type):
        manquants.append("type")
    if not any(_rempli(getattr(data, champ)) for champ in ACTIONNABLES):
        manquants.append("numéro de série ou identifiant interne")
    return manquants


def message_refus(data: Saisie) -> str | None:
    manque_type = not _rempli(data.type)
    manque_id = not any(_rempli(getattr(data, champ)) for champ in ACTIONNABLES)
    if manque_type and manque_id:
        return "Champs obligatoires manquants : type ; numéro de série ou identifiant interne"
    if manque_type:
        return "Champs obligatoires manquants : type"
    if manque_id:
        return "Champs obligatoires manquants : numéro de série ou identifiant interne"
    return None
