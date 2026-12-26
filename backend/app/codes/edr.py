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

"""Codes d'erreur de la source d'inventaire et de vulnerabilites (edr_socle.py, edr_import.py)."""

import re

CODES: dict[str, str] = {
    "Format de reglages invalide": "edr_reglages_format_invalide",
    "actif doit etre un booleen": "edr_reglage_actif_booleen",
    "mode doit valoir 'csv' ou 'api'": "edr_reglage_mode_invalide",
    "Le fichier CSV EDR est vide.": "edr_import_fichier_vide",
    "Fichier CSV EDR trop volumineux.": "edr_import_fichier_trop_volumineux",
    "Le fichier CSV EDR contient un caractere nul interdit.": "edr_import_caractere_nul",
    "Encodage du fichier CSV EDR invalide (UTF-8 ou Windows-1252 attendu).": "edr_import_encodage_invalide",
    "Fichier CSV EDR illisible ou mal forme.": "edr_import_csv_mal_forme",
    "Trop de colonnes dans le fichier CSV EDR.": "edr_import_trop_de_colonnes",
    "Trop de lignes dans le fichier CSV EDR.": "edr_import_trop_de_lignes",
    "Une cellule du fichier CSV EDR depasse la taille maximale autorisee.": "edr_import_cellule_trop_longue",
    "Colonnes obligatoires manquantes dans le fichier CSV EDR (id_edr et nom_hote requises).": "edr_import_colonnes_obligatoires",
    "Cellule commencant par une formule interdite (=, +, - ou @) dans le fichier CSV EDR.": "edr_import_formule_interdite",
    "Identifiant id_edr ou nom_hote manquant sur une ligne du fichier CSV EDR.": "edr_import_id_manquant",
    "Identifiant id_edr repete dans le fichier CSV EDR.": "edr_import_id_double",
    "Trop de CVE dans le fichier CSV EDR.": "edr_import_trop_de_cves",
    "Trop de logiciels dans le fichier CSV EDR.": "edr_import_trop_de_logiciels",
    "Le fichier ou les machines EDR ont change depuis l'apercu : refaites l'apercu.": "edr_import_apercu_perime",
    "Le fichier reduit fortement le cliche EDR : confirmez explicitement les disparitions.": "edr_import_confirmation_requise",
    "Choisissez une source EDR existante ou donnez un nom de source.": "edr_import_source_requise",
    "Source EDR introuvable.": "edr_source_introuvable",
    "Ce nom de source EDR est deja utilise.": "edr_source_nom_pris",
    "Fichier EDR : encodage base64 invalide.": "edr_import_base64_invalide",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Reglage non pris en charge : .+$"), "edr_reglage_inconnu"),
    (re.compile(r"^[a-z_]+ doit etre un entier entre [0-9]+ et [0-9]+$"), "edr_reglage_hors_bornes"),
)
