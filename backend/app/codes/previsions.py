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

"""Codes d'erreur des previsions de renouvellement (routers/previsions.py, issue #539, lot L16)."""
import re

CODES: dict[str, str] = {
    "La date de début est postérieure à la date de fin": "date_debut_apres_fin",
    "La période ne peut pas dépasser 60 mois": "previsions_periode_trop_longue",
    "Période maximale des prévisions hors bornes (12 à 120 mois)": "previsions_max_hors_bornes",
    "Fenêtre par défaut des prévisions et statistiques hors bornes (1 à 60 mois)": "previsions_fenetre_defaut_hors_bornes",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^La période ne peut pas dépasser \d+ mois$"), "previsions_periode_trop_longue"),
    (re.compile(r"^La fenêtre par défaut \(\d+ mois\) ne peut pas dépasser le maximum des prévisions "
                r"\(\d+ mois\)$"), "previsions_fenetre_defaut_superieure_max"),
)
