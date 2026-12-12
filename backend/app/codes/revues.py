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

"""Codes d'erreur des revues d'acces et periodes de revue (issue #539, lot L17)."""

CODES: dict[str, str] = {
    "Application introuvable": "application_introuvable",
    "Aucun accès actif à revoir pour ce périmètre.": "revue_aucun_acces_actif",
    "Cette revue est clôturée : les décisions ne se modifient plus.": "revue_cloturee_decisions_verrouillees",
    "Cette revue est déjà clôturée.": "revue_deja_cloturee",
    "Décision inconnue": "revue_decision_inconnue",
    "Entité introuvable": "entite_introuvable",
    "La période a été modifiée entre-temps : rechargez la page.": "revue_periode_conflit_modification",
    "Le rapport n'existe qu'une fois la revue clôturée": "revue_rapport_avant_cloture",
    "Le rapport stocké ne correspond plus à son empreinte : document altéré": "revue_rapport_integrite_compromise",
    "Ligne de revue introuvable": "revue_ligne_introuvable",
    "Revue introuvable": "revue_introuvable",
    "Une revue est déjà en cours : clôturez-la avant d'en lancer une autre.": "revue_deja_en_cours",
}
