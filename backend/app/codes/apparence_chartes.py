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

"""Codes d'erreur de l'apparence, du modele PDF et des chartes (apparence_chartes_api.py, issue #539, lots L16f et L16h3)."""
import re

CODES: dict[str, str] = {
    "Ce document Word n'a pas pu être converti : vérifiez qu'il s'ouvre dans Word, ou exportez-le en PDF.": "charte_docx_conversion_echouee",
    "Ce fichier n'est pas un document Word (.docx).": "charte_docx_invalide",
    "Conversion du document Word invalide.": "charte_docx_conversion_invalide",
    "Document Word illisible ou corrompu.": "charte_docx_illisible",
    "Document Word refusé (archive anormalement volumineuse).": "charte_docx_archive_trop_volumineuse",
    "Fichier illisible (base64 invalide)": "fichier_base64_invalide",
    "Format non pris en charge : déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md).": "charte_format_non_pris_en_charge",
    "Format non reconnu : déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md).": "charte_format_non_reconnu",
    "La conversion des documents Word est indisponible : exportez la charte en PDF depuis Word (Fichier, Enregistrer sous, PDF) ou demandez à l'administrateur de démarrer le service de conversion.": "charte_docx_conversion_indisponible",
    "La conversion du document Word a pris trop de temps : exportez-le en PDF.": "charte_docx_conversion_delai_depasse",
    "Langue inconnue : fr ou en": "langue_inconnue",
    "Le PDF est protégé par mot de passe : déposez une version non chiffrée.": "charte_pdf_protege_mot_de_passe",
    "Le PDF ne contient aucune page.": "charte_pdf_sans_page",
    "Le fichier Markdown doit être encodé en UTF-8.": "charte_markdown_utf8_requis",
    "Le fichier Markdown est trop volumineux.": "charte_markdown_trop_volumineux",
    "Le fichier d'origine est réservé à un assistant informatique (utilisez /fichier pour le PDF normalisé)": "charte_source_reservee_informatique",
    "Le fichier est vide.": "charte_fichier_vide",
    "Les documents contenant des macros sont refusés : enregistrez-les en .docx sans macro.": "charte_docx_macros_refusees",
    "Nom de fichier requis": "nom_fichier_requis",
    "PDF illisible ou corrompu.": "charte_pdf_illisible",
    "PDF incohérent (nombre de pages).": "charte_pdf_incoherent",
    "Texte de la charte indisponible.": "charte_texte_indisponible",
    "situation_modifiee": "confirmation_situation_modifiee",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Champ [^\s\n]+ trop long \(maximum \d+ caractères\)$"), "modele_pdf_champ_trop_long"),
    (re.compile(r"^Charte inaccessible sur le stockage : .+$", re.DOTALL), "charte_stockage_inaccessible"),
    (re.compile(r"^Fichier inaccessible sur le stockage : .+$", re.DOTALL), "fichier_stockage_inaccessible"),
    (re.compile(r"^Fichier trop volumineux \(maximum \d+ Mo\)\.?$"), "charte_fichier_trop_volumineux"),
    (re.compile(r"^Le PDF compte trop de pages \(maximum \d+\)\.$"), "charte_pdf_trop_de_pages"),
    (re.compile(r"^Dépôt de la charte impossible : .+$", re.DOTALL), "charte_depot_impossible"),
)
