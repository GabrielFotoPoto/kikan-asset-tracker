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

"""Codes d'erreur du socle source d'inventaire et de vulnerabilites (edr_socle.py)."""

import re

CODES: dict[str, str] = {
    "Format de reglages invalide": "edr_reglages_format_invalide",
    "actif doit etre un booleen": "edr_reglage_actif_booleen",
    "mode doit valoir 'csv' ou 'api'": "edr_reglage_mode_invalide",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Reglage non pris en charge : .+$"), "edr_reglage_inconnu"),
    (re.compile(r"^[a-z_]+ doit etre un entier entre [0-9]+ et [0-9]+$"), "edr_reglage_hors_bornes"),
)
