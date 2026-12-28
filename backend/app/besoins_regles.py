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
RH_ANNULE_SEULEMENT = "Droits insuffisants pour ce statut : les RH ne peuvent qu'annuler un besoin"
CLOS = "Ce besoin est clos"
DEJA_CE_STATUT = "Le besoin a déjà ce statut"
SATISFAIT_PAR_REMISE = "Le statut satisfait ne résulte que d'une remise"
PROFIL_REFUSE = "Droits insuffisants pour changer le statut d'un besoin"
PROFIL_CORRECTION_REFUSE = "Droits insuffisants pour corriger un besoin"
BESOIN_NON_MODIFIABLE = "Ce besoin n'est plus modifiable"
PROFILS_STATUT = ("rh", "informatique")


def refus_correction(statut: str, profil: str) -> tuple[int, str] | None:
    """Correction ou annulation d'un besoin : (code HTTP, message) du refus, ou None si permis."""
    if profil not in PROFILS_STATUT:
        return 403, PROFIL_CORRECTION_REFUSE
    if statut not in OUVERTS:
        return 409, BESOIN_NON_MODIFIABLE
    if profil == "rh" and statut != "demande":
        return 409, PRIS_EN_CHARGE
    return None


def controler_correction(statut: str, role: str) -> None:
    """Correction ou annulation d'un besoin : refusee (409) s'il est clos, ou pris en charge quand le compte est RH."""
    refus = refus_correction(statut, role)
    if refus is not None:
        raise HTTPException(*refus)


def refus_statut(actuel: str, demande: str, profil: str) -> tuple[int, str] | None:
    """Changement de statut d'un besoin : (code HTTP, message) du refus, ou None s'il est permis. profil = role du compte
    (interface), ou du compte qui delegue un jeton assistant ; un jeton outil agit avec le profil informatique.

    "satisfait" ne resulte que d'une remise ; un besoin clos ne change plus ; les RH ne font qu'annuler un besoin encore en
    demande. Codes communs a l'interface et a /v1 : 403 pour un refus lie au role ou au profil, 409 pour un refus lie a
    l'etat du besoin."""
    if profil not in PROFILS_STATUT:   # refus par defaut : aucun autre role ne change un statut
        return 403, PROFIL_REFUSE
    if demande == "satisfait":
        return 409, SATISFAIT_PAR_REMISE
    if profil == "rh" and demande != "annule":
        return 403, RH_ANNULE_SEULEMENT
    if actuel not in OUVERTS:
        return 409, CLOS
    if profil == "rh" and actuel != "demande":
        return 409, PRIS_EN_CHARGE
    if demande == actuel:
        return 409, DEJA_CE_STATUT
    return None


def pour_role(role: str, item: dict) -> dict:
    """Reponse adaptee au role : les RH ne recoivent pas les champs du traitement par l'informatique."""
    if role == "rh":
        for champ in CHAMPS_INFORMATIQUE:
            item.pop(champ, None)
    return item
