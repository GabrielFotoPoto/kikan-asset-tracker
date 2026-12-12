# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Codes d'erreur des suppressions et actions RGPD / revues d'acces
(suppressions_api.py, revues_rgpd_actions.py, revue_acces.py, issue #539, lot L16d).

Les 404 hors perimetre ou introuvables utilisent des codes neutres sans fuite d'existence.
Aucune valeur saisie ni identifiant n'entre dans un code.
"""
import re

CODES: dict[str, str] = {
    "situation modifiee": "confirmation_situation_modifiee",
    "hors perimetre": "confirmation_hors_perimetre",
    "Entité ou application introuvable": "entite_ou_application_introuvable",
    "Aucun accès à retirer": "revue_aucun_acces_a_retirer",
    "Durée refusée": "rgpd_conservation_duree_refusee",
    (
        "Une baisse de durée de conservation se fait à l'écran RGPD "
        "(elle rend des données purgeables plus tôt) : l'API ne fait qu'allonger"
    ): "rgpd_conservation_baisse_interdite",
    "Non restitué : conservé dans l'inventaire": "suppression_materiel_non_restitue_conserve",
    "Déjà remis : passez-le au statut réformé": "suppression_materiel_deja_remis_reformer",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Au plus \d+ accès par lot$"), "revue_lot_retrait_trop_grand"),
    (
        re.compile(r"^\d+ accès restent à traiter : toutes les lignes doivent être décidées avant la clôture\.$"),
        "revue_acces_restants_a_traiter",
    ),
    (
        re.compile(
            r"^L'API ne peut jamais régler la rétention du journal d'audit sur illimitée \(0\) : "
            r"indiquez une durée bornée entre \d+ et \d+ mois, ou utilisez l'écran RGPD$"
        ),
        "rgpd_audit_illimite_api_interdit",
    ),
    (
        re.compile(
            r"^La rétention du journal d'audit par l'API doit être comprise entre \d+ et \d+ mois \(jamais illimitée\)$"
        ),
        "rgpd_audit_retention_hors_bornes",
    ),
    (re.compile(r"^Champ inconnu : .+$", re.DOTALL), "rgpd_conservation_champ_inconnu"),
)
