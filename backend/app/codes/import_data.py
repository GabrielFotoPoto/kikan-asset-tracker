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

"""Codes d'erreur de l'import de donnees (issue #539, lot L17)."""

CODES: dict[str, str] = {
    "Cet import est déjà annulé": "import_deja_annule",
    "Classeur Excel illisible ou corrompu.": "import_excel_illisible",
    "Import introuvable": "import_introuvable",
    "Le fichier a changé depuis la simulation : relancez la simulation.": "import_fichier_modifie",
    "Le fichier ne contient aucune ligne de données": "import_fichier_sans_donnees",
}
