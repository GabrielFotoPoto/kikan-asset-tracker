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

"""Codes d'erreur du report d'echeance de renouvellement (routers/renouvellements.py, echeance_regles.py,
issue #539, lot L16b)."""
import re

CODES: dict[str, str] = {
    "Matériel introuvable": "materiel_introuvable",
    "Le report d'une échéance de renouvellement est réservé à l'informatique : dans l'interface, ou par un "
    "assistant dont la personne valide la demande": "droits_insuffisants",
    "Ce matériel n'est plus à renouveler (rendu ou réformé)": "materiel_plus_a_renouveler",
    "La nouvelle échéance ne peut pas être dans le passé": "echeance_dans_le_passe",
    "La nouvelle échéance ne peut pas dépasser 5 ans": "echeance_trop_loin",
    "Cette échéance est déjà celle du matériel": "echeance_deja_celle_du_materiel",
    "Échéance maximale de renouvellement hors bornes (12 à 120 mois)": "renouvellement_echeance_max_hors_bornes",
    "Horizon par défaut des renouvellements hors bornes (1 à 12 mois)": "renouvellement_horizon_defaut_hors_bornes",
    "Horizon maximal des renouvellements hors bornes (12 à 60 mois)": "renouvellement_horizon_max_hors_bornes",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^La nouvelle échéance ne peut pas dépasser \d+ mois$"), "echeance_trop_loin"),
    (re.compile(r"^L'horizon par défaut \(\d+ mois\) ne peut pas dépasser le maximum des renouvellements "
                r"\(\d+ mois\)$"), "renouvellement_horizon_defaut_superieure_max"),
    (re.compile(r"^Horizon de renouvellement hors bornes \(0 à \d+ mois\)$"),
     "renouvellement_horizon_hors_bornes"),
)
