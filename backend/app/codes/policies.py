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

"""Codes d'erreur des chartes informatiques (issue #539, lots L17 et L16g)."""
import re

CODES: dict[str, str] = {
    "Cette charte est déjà archivée": "charte_deja_archivee",
    "Charte introuvable": "charte_introuvable",
    "Entité introuvable": "entite_introuvable",
    "Intégrité de la charte compromise (empreinte différente)": "charte_integrite_compromise",
    "Intégrité du fichier compromise (empreinte différente)": "fichier_integrite_compromise",
    "Page introuvable": "page_introuvable",
    "Texte de la charte indisponible": "charte_texte_indisponible",
    "Une portée globale est requise pour archiver une charte globale": "charte_globale_archivage_portee_requise",
    "Une portée globale est requise pour déposer une charte globale": "charte_globale_depot_portee_requise",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Charte inaccessible sur le stockage : .+$", re.DOTALL), "charte_stockage_inaccessible"),
    (re.compile(r"^Dépôt de la charte impossible : .+$", re.DOTALL), "charte_depot_impossible"),
    (re.compile(r"^Fichier inaccessible sur le stockage : .+$", re.DOTALL), "fichier_stockage_inaccessible"),
)
