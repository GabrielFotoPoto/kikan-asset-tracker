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

"""Codes d'erreur des revues d'acces et periodes de revue (issue #539, lots L17 et L16g)."""
import re

CODES: dict[str, str] = {
    "Application introuvable": "application_introuvable",
    "Aucun accès actif à revoir pour ce périmètre.": "revue_aucun_acces_actif",
    "Cette revue est clôturée : les décisions ne se modifient plus.": "revue_cloturee_decisions_verrouillees",
    "Cette revue est déjà clôturée.": "revue_deja_cloturee",
    "Décision inconnue": "revue_decision_inconnue",
    "Entité introuvable": "entite_introuvable",
    "La revue ou un accès à retirer a changé pendant la clôture : vérifiez les décisions, puis relancez la clôture.":
        "revue_modifiee_pendant_cloture",
    "La période a été modifiée entre-temps : rechargez la page.": "revue_periode_conflit_modification",
    "La période ou les délais de revue ont été modifiés entre-temps : rechargez la page.": "revue_parametres_conflit_modification",
    "Les délais de revue ont été modifiés entre-temps : rechargez la page.": "revue_delais_conflit_modification",
    "Le préavis doit être strictement inférieur au délai de date limite proposé": "revue_preavis_superieur_date_limite",
    "Le rapport n'existe qu'une fois la revue clôturée": "revue_rapport_avant_cloture",
    "Le rapport stocké ne correspond plus à son empreinte : document altéré": "revue_rapport_integrite_compromise",
    "Ligne de revue introuvable": "revue_ligne_introuvable",
    "Revue introuvable": "revue_introuvable",
    "Un lancement de revue est déjà en cours : réessayez dans quelques instants": "revue_lancement_en_cours",
    "Une revue est déjà en cours : clôturez-la avant d'en lancer une autre.": "revue_deja_en_cours",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"^La période de cette application a été modifiée entre-temps "
            r"\(valeur actuelle : (?:période globale|\d+ mois)\) : rechargez la page\.$"
        ),
        "revue_periode_application_conflit_modification",
    ),
    (
        re.compile(r"^La période a été modifiée entre-temps \(valeur actuelle : \d+ mois\) : rechargez la page\.$"),
        "revue_periode_conflit_modification",
    ),
    (re.compile(r"^Rapport momentanément indisponible : .+$", re.DOTALL), "revue_rapport_indisponible"),
)
