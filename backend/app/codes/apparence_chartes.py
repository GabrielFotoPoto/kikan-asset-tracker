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

"""Codes d'erreur de l'apparence, du modele PDF et des chartes (apparence_chartes_api.py, issue #539, lot L16f)."""
import re

CODES: dict[str, str] = {
    "Fichier illisible (base64 invalide)": "fichier_base64_invalide",
    "Langue inconnue : fr ou en": "langue_inconnue",
    "Le fichier d'origine est réservé à un assistant informatique (utilisez /fichier pour le PDF normalisé)": "charte_source_reservee_informatique",
    "Nom de fichier requis": "nom_fichier_requis",
    "situation_modifiee": "confirmation_situation_modifiee",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Champ [^\s\n]+ trop long \(maximum \d+ caractères\)$"), "modele_pdf_champ_trop_long"),
    (re.compile(r"^Charte inaccessible sur le stockage : .+$", re.DOTALL), "charte_stockage_inaccessible"),
    (re.compile(r"^Fichier inaccessible sur le stockage : .+$", re.DOTALL), "fichier_stockage_inaccessible"),
    (re.compile(r"^Fichier trop volumineux \(maximum \d+ Mo\)$"), "charte_fichier_trop_volumineux"),
    (re.compile(r"^Dépôt de la charte impossible : .+$", re.DOTALL), "charte_depot_impossible"),
)
