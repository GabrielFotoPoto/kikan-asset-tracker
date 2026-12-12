# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Codes d'erreur du service postes_api.py (issue #539, lot L16c)."""
import re

CODES: dict[str, str] = {
    "Poste introuvable": "poste_introuvable",
    "Demande introuvable": "demande_introuvable",
    "Compte informatique requis": "droits_insuffisants",
    # L16h1 : refus_admin (parametrage_regles) - 403 neutres
    (
        "Le paramétrage est réservé à l'informatique : dans l'interface, ou par un assistant dont la personne "
        "valide la demande"
    ): "droits_insuffisants",
    "Le paramétrage global exige un jeton de portée globale": "droits_insuffisants",
    "Fournissez un fichier ou un texte CSV (pas les deux)": "postes_import_source_requise",
    "Le fichier a changé depuis la simulation": "postes_import_fichier_modifie",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"^Caractères invisibles ou de contrôle refusés dans le CSV : ligne \d+, caractère U\+[0-9A-F]+$"
        ),
        "postes_import_caracteres_invisibles",
    ),
)
