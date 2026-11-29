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

"""Droits des RH sur un besoin, sans base de donnees (utilises par app/routers/besoins.py, testes par backend/tests).

Les RH corrigent ou annulent un besoin de leur perimetre tant qu'il est en demande ; une fois pris en charge par l'informatique
(en preparation), il ne l'est plus pour eux (409). Les reponses aux RH ne portent pas les champs du traitement informatique.
"""
from fastapi import HTTPException

OUVERTS = ("demande", "en_preparation")
STATUTS = ("demande", "en_preparation", "satisfait", "annule")
CHAMPS_INFORMATIQUE = ("traite_par", "assignment_id")
PRIS_EN_CHARGE = "Ce besoin est pris en charge par l'informatique : il n'est plus modifiable par les RH"


def controler_correction(statut: str, role: str) -> None:
    """Correction ou annulation d'un besoin : refusee (409) s'il est clos, ou pris en charge quand le compte est RH."""
    if statut not in OUVERTS:
        raise HTTPException(409, "Ce besoin n'est plus modifiable")
    if role == "rh" and statut != "demande":
        raise HTTPException(409, PRIS_EN_CHARGE)


def pour_role(role: str, item: dict) -> dict:
    """Reponse adaptee au role : les RH ne recoivent pas les champs du traitement par l'informatique."""
    if role == "rh":
        for champ in CHAMPS_INFORMATIQUE:
            item.pop(champ, None)
    return item
