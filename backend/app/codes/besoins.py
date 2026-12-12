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

"""Codes d'erreur des besoins materiels (routers/besoins.py, besoins_regles.py, issue #539, lot L16)."""
import re

CODES: dict[str, str] = {
    # 404 / 403 neutres
    "Besoin introuvable": "besoin_introuvable",
    "Droits insuffisants pour changer le statut d'un besoin": "droits_insuffisants",
    "Droits insuffisants pour ce statut : les RH ne peuvent qu'annuler un besoin": "droits_insuffisants",
    # Saisie et cycle des besoins
    "Statut inconnu": "besoin_statut_inconnu",
    "Besoin inconnu ou d'un autre salarié": "besoin_inconnu_ou_autre_salarie",
    "Ce besoin n'est plus modifiable": "besoin_non_modifiable",
    "Ce besoin est pris en charge par l'informatique : il n'est plus modifiable par les RH": "besoin_pris_en_charge",
    "Ce besoin est clos": "besoin_clos",
    "Le besoin a déjà ce statut": "besoin_deja_ce_statut",
    "Le statut satisfait ne résulte que d'une remise": "besoin_satisfait_par_remise",
    "Catégorie de besoin inconnue : choisissez une catégorie de la liste": "besoin_categorie_inconnue",
    "Gamme inconnue pour cette catégorie : choisissez une gamme de la liste": "besoin_gamme_inconnue",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Le besoin -?\d+ est déjà clos$"), "besoin_deja_clos"),
)
