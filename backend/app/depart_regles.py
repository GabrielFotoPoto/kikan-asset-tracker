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

"""Regles du depart d'un salarie, sans base de donnees (lot 0d-3) : communes a l'interface (routers/lifecycle.py) et a l'API
/v1 (depart_api.py), testees par backend/tests/test_depart_regles.py.

profil = role du compte (interface), ou du compte qui delegue un jeton assistant ; un jeton outil agit avec le profil "outil".
Codes communs : 403 pour un refus lie au role ou au profil, 409 pour un refus lie a l'etat du salarie.
"""
PROFIL_OUTIL = "outil"
# La cloture fait passer le salarie au statut sorti, sans retour possible, et coupe son compte Kikan : elle reste un geste
# humain (interface, ou assistant dont la personne valide la carte). Un jeton outil declare un depart, il ne le cloture pas.
PROFILS_DECLARATION = ("rh", "informatique", PROFIL_OUTIL)
PROFILS_CLOTURE = ("rh", "informatique")

DEJA_SORTI = "Ce salarié est déjà sorti : son départ ne peut pas être redéclaré"
PAS_EN_DEPART = "Le salarié doit être en cours de départ pour être clôturé"
DECLARATION_REFUSEE = "Droits insuffisants pour déclarer un départ"
CLOTURE_HUMAINE = ("La clôture d'un départ est réservée à une personne : dans l'interface, ou par un assistant dont la "
                   "personne valide la demande")


def materiel_restant(nombre: int) -> str:
    return f"Impossible de clôturer : il reste {nombre} matériel(s) affecté(s)"


def refus_declaration(statut: str, profil: str | None) -> tuple[int, str] | None:
    """Declaration (ou correction de la date) d'un depart : (code HTTP, message) du refus, ou None si elle est permise. Un
    salarie deja sorti ne repart pas ; un depart en cours peut etre redeclare (correction de la date de sortie)."""
    if profil not in PROFILS_DECLARATION:   # refus par defaut
        return 403, DECLARATION_REFUSEE
    if statut == "sorti":
        return 409, DEJA_SORTI
    return None


def refus_cloture(statut: str, nb_detenus: int, profil: str | None) -> tuple[int, str] | None:
    """Cloture d'un depart : seulement par une personne (PROFILS_CLOTURE), pour un salarie en depart qui ne detient plus
    aucun materiel."""
    if profil not in PROFILS_CLOTURE:   # refus par defaut, jeton outil compris
        return 403, CLOTURE_HUMAINE
    if statut != "en_depart":
        return 409, PAS_EN_DEPART
    if nb_detenus:
        return 409, materiel_restant(nb_detenus)
    return None
