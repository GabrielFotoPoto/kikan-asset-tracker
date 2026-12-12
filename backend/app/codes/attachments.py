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

"""Codes d'erreur des pieces jointes (issue #539, lots L17 et L16e)."""
import re

CODES: dict[str, str] = {
    "Contenu HTML/SVG interdit": "piece_jointe_html_svg_interdit",
    "Espace disque insuffisant sur le volume de stockage": "stockage_espace_disque_insuffisant",
    "Fichier texte invalide (caractères de contrôle interdits)": "piece_jointe_texte_caracteres_controle",
    "Fichier texte invalide (encodage UTF-8 requis)": "piece_jointe_texte_utf8_requis",
    "Fichier texte invalide (octet nul détecté)": "piece_jointe_texte_octet_nul",
    "Fichier vide": "fichier_vide",
    "Format d'image incohérent": "piece_jointe_image_format_incoherent",
    "Image trop grande (max 25 megapixels)": "piece_jointe_image_trop_grande",
    "Plafond global de stockage des pièces jointes atteint": "piece_jointe_plafond_stockage_atteint",
    "Type de fichier non autorisé (PNG, JPEG, WEBP, PDF, TXT ou LOG uniquement)": "piece_jointe_type_non_autorise",
}

# Messages dynamiques d'attachments.py (lot L16e) : la valeur (Mio, extension, nombre, nom d'exception) n'entre jamais
# dans le code. Regex lineaires (classes de caracteres bornees, aucun quantificateur imbrique).
MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Image invalide ou refusée : \w+$"), "piece_jointe_image_invalide"),
    (re.compile(r"^Fichier trop volumineux \(max \d+ Mio\)$"), "piece_jointe_trop_volumineuse"),
    (re.compile(r"^Format de fichier interdit \([^()\n]*\)$"), "piece_jointe_format_interdit"),
    (
        re.compile(r"^Fichier trop volumineux après traitement \(max \d+ Mio\)$"),
        "piece_jointe_trop_volumineuse_apres_traitement",
    ),
    (re.compile(r"^Quota atteint \(\d+ pièces jointes maximum\)$"), "piece_jointe_quota_atteint"),
)
