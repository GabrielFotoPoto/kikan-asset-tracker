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

"""Textes communs aux mails et aux PDF : cles "commun.*". Pas de nouvelle cle ici pendant les lots en parallele : chaque lot
garde ses cles dans son domaine, quitte a repeter un mot."""
TEXTES = {
    "commun.bonjour": "Bonjour {nom},",
    "commun.cordialement": "Cordialement,",
    "commun.elements.one": "{n} élément",
    "commun.elements.other": "{n} éléments",
}
