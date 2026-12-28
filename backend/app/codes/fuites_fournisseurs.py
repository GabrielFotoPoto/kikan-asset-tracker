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

"""Codes d'erreur de la veille fuites fournisseurs (fuites_fournisseurs_service.py)."""

import re

CODES: dict[str, str] = {
    "Le nom du fournisseur est invalide": "fuites_fournisseur_nom_invalide",
    "Les alias doivent être fournis sous forme de liste": "fuites_fournisseur_alias_liste",
    "Chaque alias doit être une chaîne de caractères": "fuites_fournisseur_alias_chaine",
    "active doit être un booléen": "fuites_reglage_active_booleen",
    "Fournisseur suivi introuvable": "fuites_fournisseur_introuvable",
    "Ce fournisseur est déjà dans la liste suivie": "fuites_fournisseur_deja_suivi",
    "Proposition introuvable": "fuites_proposition_introuvable",
    "Cette proposition a déjà été traitée": "fuites_proposition_deja_traitee",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"^Le nom du fournisseur doit contenir entre [0-9]+ et [0-9]+ caractères$"),
        "fuites_fournisseur_nom_longueur",
    ),
    (
        re.compile(r"^[0-9]+ alias maximum par fournisseur$"),
        "fuites_fournisseur_alias_max",
    ),
    (
        re.compile(r"^Chaque alias doit contenir entre [0-9]+ et [0-9]+ caractères$"),
        "fuites_fournisseur_alias_longueur",
    ),
)
