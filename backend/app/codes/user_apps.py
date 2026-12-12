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

"""Codes d'erreur des acces applicatifs d'un salarie (routers/user_apps.py, acces_regles.py,
issue #539, lot L16b)."""

CODES: dict[str, str] = {
    "Application introuvable": "application_introuvable",
    "Accès introuvable": "acces_introuvable",
    "L'attribution et le retrait d'un accès applicatif sont réservés au RH et à l'informatique : dans l'interface, "
    "ou par un assistant dont la personne valide la demande": "droits_insuffisants",
    "Ce salarié est sorti : aucun accès ne peut lui être accordé": "acces_salarie_sorti",
}
