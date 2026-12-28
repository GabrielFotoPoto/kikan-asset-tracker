# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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

"""Codes d'erreur du lot FB.3 (fuites_fournisseurs_tickets.py)."""

CODES: dict[str, str] = {
    "Aucune nature de ticket active disponible": "fuites_ticket_nature_indisponible",
    "Le ticket associé à cette proposition n'existe plus": "fuites_proposition_ticket_disparu",
    "Impossible de créer un ticket pour une proposition écartée": "fuites_proposition_ecartee",
    "Action introuvable": "fuites_ticket_action_introuvable",
}
