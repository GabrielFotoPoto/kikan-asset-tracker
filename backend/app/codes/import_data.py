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

"""Codes d'erreur de l'import de donnees (issue #539, lots L17 et L16g)."""
import re

CODES: dict[str, str] = {
    "Cet import est déjà annulé": "import_deja_annule",
    "Classeur Excel illisible ou corrompu.": "import_excel_illisible",
    "Import introuvable": "import_introuvable",
    "Le fichier a changé depuis la simulation : relancez la simulation.": "import_fichier_modifie",
    "Le fichier ne contient aucune ligne de données": "import_fichier_sans_donnees",
    "Format Excel ancien (.xls) ou classeur protégé par mot de passe : enregistrez-le en .xlsx sans mot de passe, ou en CSV.": (
        "import_xlsx_format_ancien_ou_protege"
    ),
    "Classeur refusé (archive anormalement volumineuse).": "import_xlsx_archive_trop_volumineuse",
    "Ce fichier n'est pas un classeur Excel (.xlsx).": "import_xlsx_format_invalide",
    "Les classeurs avec macros sont refusés : enregistrez-les en .xlsx sans macro, ou en CSV.": (
        "import_xlsx_macros_refusees"
    ),
    "Le classeur contient des liens vers d'autres fichiers : collez les valeurs puis enregistrez-le.": (
        "import_xlsx_liens_externes_refuses"
    ),
    "Le classeur ne contient aucune feuille visible.": "import_xlsx_aucune_feuille_visible",
    "La feuille est vide.": "import_xlsx_feuille_vide",
    "La première ligne de la feuille doit contenir les en-têtes de colonnes.": "import_xlsx_entetes_absents",
    "Annulation impossible : cet import contient des éléments hors de votre périmètre. Seul un compte dont le périmètre couvre tout l'import peut l'annuler.": (
        "import_annulation_hors_perimetre"
    ),
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Type inconnu\. Attendu: [^\n]+$"), "import_type_inconnu"),
    (re.compile(r"^CSV illisible: .+$", re.DOTALL), "import_csv_illisible"),
    (re.compile(r"^Trop de lignes \(maximum \d+\)$"), "import_trop_de_lignes"),
    (
        re.compile(r"^Import refusé : \d+ ligne\(s\) en erreur\. Corrigez le fichier puis relancez la simulation\.$"),
        "import_refuse_lignes_en_erreur",
    ),
    (
        re.compile(r"^Colonnes obligatoires absentes : [^\n]+\. Colonnes trouvées : .+$", re.DOTALL),
        "import_colonnes_obligatoires_absentes",
    ),
    (
        re.compile(
            r"^Annulation impossible : [^\n]+\. Ces éléments sont déjà utilisés : annulez d'abord ce qui en dépend, ou conservez-les\.$"
        ),
        "import_annulation_elements_utilises",
    ),
)
