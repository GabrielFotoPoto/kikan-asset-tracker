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

"""Regles de la remise de materiel (hors signature) et du constat de non-restitution, sans base de donnees (lot 0d-4) :
communes a l'interface (routers/assignments.py, routers/lifecycle.py, par remise_service) et a l'API /v1 (remise_api.py),
testees par backend/tests/test_remise_regles.py.

profil = role du compte (interface), ou du compte qui delegue un jeton assistant ; un jeton outil agit avec le profil "outil".
Codes communs : 403 pour un refus lie au role ou au profil, 409 pour un refus lie a l'etat du salarie.
"""
PROFIL_OUTIL = "outil"
# Une remise sort le materiel du stock et solde les besoins (satisfait) : seule une restitution signee par le salarie la
# defait. Un constat de non-restitution est definitif et peut cloturer le depart (salarie sorti, compte coupe). Les deux
# restent des gestes de l'informatique, comme a l'ecran : dans l'interface, ou par un assistant dont la personne valide la
# carte. Un jeton outil ne fait ni l'un ni l'autre.
PROFILS_REMISE = ("informatique",)
PROFILS_NON_RESTITUTION = ("informatique",)

REMISE_HUMAINE = ("La création d'une remise est réservée à l'informatique : dans l'interface, ou par un assistant dont la "
                  "personne valide la demande")
NON_RESTITUTION_HUMAINE = ("Le constat de non-restitution est réservé à l'informatique : dans l'interface, ou par un assistant "
                           "dont la personne valide la demande")
SALARIE_SORTI = "Ce salarié est sorti : aucun matériel ne peut lui être remis"
PAS_EN_DEPART = "Le salarié doit être en cours de départ"
TYPES_DOCUMENT = ("remise", "restitution", "echange")


def refus_remise(statut: str | None, profil: str | None) -> tuple[int, str] | None:
    """Creation d'une remise : (code HTTP, message) du refus, ou None si elle est permise. statut None : salarie pas encore
    lu (seul le profil est controle). Un salarie sorti ne recoit plus rien ; prevu, actif ou en depart, comme a l'ecran."""
    if profil not in PROFILS_REMISE:   # refus par defaut, jeton outil compris
        return 403, REMISE_HUMAINE
    if statut == "sorti":
        return 409, SALARIE_SORTI
    return None


def refus_non_restitution(statut: str | None, profil: str | None) -> tuple[int, str] | None:
    """Constat de non-restitution : par l'informatique seulement, pour un salarie en cours de depart."""
    if profil not in PROFILS_NON_RESTITUTION:   # refus par defaut, jeton outil compris
        return 403, NON_RESTITUTION_HUMAINE
    if statut is not None and statut != "en_depart":
        return 409, PAS_EN_DEPART
    return None


def etat_ligne(*, non_restitue: bool, rendu: bool, remise_en_cours: bool, materiel_affecte: bool) -> str:
    """Etat d'un materiel au titre d'une remise : non_restitue (constat), detenu (encore affecte par cette remise ouverte),
    sinon rendu (restitue, echange, ou plus porte par cette remise)."""
    if non_restitue:
        return "non_restitue"
    if not rendu and remise_en_cours and materiel_affecte:
        return "detenu"
    return "rendu"


def type_document(type_connu: str | None, nom_fichier: str | None) -> str:
    """Type d'un document scelle : celui du faisceau de preuves ; l'ancien nom de fichier (restitution_...) ne sert que de
    repli pour les signatures anciennes."""
    if type_connu in TYPES_DOCUMENT:
        return type_connu
    return "restitution" if (nom_fichier or "").rsplit("/", 1)[-1].startswith("restitution_") else "remise"
