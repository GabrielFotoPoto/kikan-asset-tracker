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

"""Codes d'erreur du report d'echeance de renouvellement (routers/renouvellements.py, echeance_regles.py,
issue #539, lot L16b)."""

CODES: dict[str, str] = {
    "Matériel introuvable": "materiel_introuvable",
    "Le report d'une échéance de renouvellement est réservé à l'informatique : dans l'interface, ou par un "
    "assistant dont la personne valide la demande": "droits_insuffisants",
    "Ce matériel n'est plus à renouveler (rendu ou réformé)": "materiel_plus_a_renouveler",
    "La nouvelle échéance ne peut pas être dans le passé": "echeance_dans_le_passe",
    "La nouvelle échéance ne peut pas dépasser 5 ans": "echeance_trop_loin",
    "Cette échéance est déjà celle du matériel": "echeance_deja_celle_du_materiel",
}
