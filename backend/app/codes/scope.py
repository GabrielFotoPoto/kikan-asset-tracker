# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Codes d'erreur du cloisonnement par entite (issue #539, lot L15).

Les 404 hors perimetre utilisent les memes codes neutres que les ressources inexistantes
afin de ne jamais reveler l'existence d'une entite, d'un salarie ou d'une affectation.
"""

CODES: dict[str, str] = {
    "Entité introuvable": "entite_introuvable",
    "Utilisateur introuvable": "utilisateur_introuvable",
    "Affectation introuvable": "affectation_introuvable",
    "Entité hors de votre périmètre": "entite_hors_perimetre",
    "Une entité de votre périmètre est requise": "entite_perimetre_requise",
}
