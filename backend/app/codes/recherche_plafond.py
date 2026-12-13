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

"""Plafond de recherches par compte (lot 3a) : le message est constant, sans echo du terme cherche.

Le routeur concerne n'a pas de dictionnaire propre : la dependance vit dans app/plafond_recherche.py.
"""

CODES: dict[str, str] = {
    "Trop de recherches : réessayez dans quelques instants": "recherches_trop_nombreuses",
}
