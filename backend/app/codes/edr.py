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
    "Une baisse de la conservation des machines EDR disparues se fait a l'ecran.": "edr_conservation_baisse_ecran",
    "Le fichier CSV EDR est vide.": "edr_import_fichier_vide",
    "Fichier CSV EDR trop volumineux.": "edr_import_fichier_trop_volumineux",
    "Le fichier CSV EDR contient un caractere nul interdit.": "edr_import_caractere_nul",
    "Encodage du fichier CSV EDR invalide (UTF-8 ou Windows-1252 attendu).": "edr_import_encodage_invalide",
    "Fichier CSV EDR illisible ou mal forme.": "edr_import_csv_mal_forme",
    "Trop de colonnes dans le fichier CSV EDR.": "edr_import_trop_de_colonnes",
    "Colonnes obligatoires manquantes dans le fichier CSV EDR (id_edr et nom_hote requises).": "edr_import_colonnes_obligatoires",
    "Le fichier ou les machines EDR ont change depuis l'apercu : refaites l'apercu.": "edr_import_apercu_perime",
    "Le fichier reduit fortement le cliche EDR : confirmez explicitement les disparitions.": "edr_import_confirmation_requise",
    "Choisissez une source EDR existante ou donnez un nom de source.": "edr_import_source_requise",
    "Source EDR introuvable.": "edr_source_introuvable",
    "Ce nom de source EDR est deja utilise.": "edr_source_nom_pris",
    "Cette source EDR n'est pas en mode CSV.": "edr_source_mode_non_csv",
    "Fichier EDR : encodage base64 invalide.": "edr_import_base64_invalide",
    "Trop d'imports CSV EDR dans l'heure : reessayez plus tard.": "edr_import_trop_d_appels",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Reglage non pris en charge : .+$"), "edr_reglage_inconnu"),
    (re.compile(r"^[a-z_]+ doit etre un entier entre [0-9]+ et [0-9]+$"), "edr_reglage_hors_bornes"),
    (re.compile(r"^Trop de colonnes dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_colonnes"),
    (re.compile(r"^Trop de lignes dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_lignes"),
    (re.compile(r"^Trop de machines dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_machines"),
    (
        re.compile(r"^Une cellule du fichier CSV EDR depasse la taille maximale autorisee \(ligne [0-9]+\)\.$"),
        "edr_import_cellule_trop_longue",
    ),
    (
        re.compile(r"^Cellule commencant par une formule interdite \(=, \+, - ou @\) dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_formule_interdite",
    ),
    (
        re.compile(r"^Identifiant id_edr ou nom_hote manquant dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_id_manquant",
    ),
    (
        re.compile(r"^Identifiant id_edr trop long dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_id_trop_long",
    ),
    (
        re.compile(r"^Nom d'hote trop long dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_nom_hote_trop_long",
    ),
    (
        re.compile(r"^Date derniere_vue_le illisible dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_date_invalide",
    ),
    (
        re.compile(r"^Date derniere_vue_le dans le futur dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_date_futur",
    ),
    (
        re.compile(r"^Champs machine incoherents pour un meme id_edr dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_machine_conflit",
    ),
    (re.compile(r"^Trop de CVE dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_cves"),
    (re.compile(r"^Trop de logiciels dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_logiciels"),
)
