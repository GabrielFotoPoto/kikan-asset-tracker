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

"""Codes d'erreur des chartes informatiques (issue #539, lots L17 et L16h2)."""
import re

CODES: dict[str, str] = {
    "Ce document Word n'a pas pu être converti : vérifiez qu'il s'ouvre dans Word, ou exportez-le en PDF.": "charte_word_conversion_impossible",
    "Ce fichier n'est pas un document Word (.docx).": "charte_word_format_invalide",
    "Cette charte est déjà archivée": "charte_deja_archivee",
    "Charte introuvable": "charte_introuvable",
    "Conversion du document Word invalide.": "charte_word_conversion_invalide",
    "Document Word illisible ou corrompu.": "charte_word_illisible",
    "Document Word refusé (archive anormalement volumineuse).": "charte_word_archive_trop_volumineuse",
    "Entité introuvable": "entite_introuvable",
    "Format non pris en charge : déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md).": "charte_format_non_pris_en_charge",
    "Format non reconnu : déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md).": "charte_format_non_reconnu",
    "Intégrité de la charte compromise (empreinte différente)": "charte_integrite_compromise",
    "Intégrité du fichier compromise (empreinte différente)": "fichier_integrite_compromise",
    "La conversion des documents Word est indisponible : exportez la charte en PDF depuis Word (Fichier, Enregistrer sous, PDF) ou demandez à l'administrateur de démarrer le service de conversion.": "charte_word_conversion_indisponible",
    "La conversion du document Word a pris trop de temps : exportez-le en PDF.": "charte_word_conversion_delai_depasse",
    "Le PDF est protégé par mot de passe : déposez une version non chiffrée.": "charte_pdf_protege_mot_de_passe",
    "Le PDF ne contient aucune page.": "charte_pdf_sans_page",
    "Le fichier Markdown doit être encodé en UTF-8.": "charte_markdown_utf8_requis",
    "Le fichier Markdown est trop volumineux.": "charte_markdown_trop_volumineux",
    "Le fichier est vide.": "charte_fichier_vide",
    "Les documents contenant des macros sont refusés : enregistrez-les en .docx sans macro.": "charte_word_macros_refusees",
    "PDF illisible ou corrompu.": "charte_pdf_illisible",
    "PDF incohérent (nombre de pages).": "charte_pdf_incoherent",
    "Page introuvable": "page_introuvable",
    "Texte de la charte indisponible": "charte_texte_indisponible",
    "Texte de la charte indisponible.": "charte_texte_indisponible",
    "Une portée globale est requise pour archiver une charte globale": "charte_globale_archivage_portee_requise",
    "Une portée globale est requise pour déposer une charte globale": "charte_globale_depot_portee_requise",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Fichier trop volumineux \(maximum \d+ Mo\)\.$"), "charte_fichier_trop_volumineux"),
    (re.compile(r"^Le PDF compte trop de pages \(maximum \d+\)\.$"), "charte_pdf_trop_de_pages"),
)
