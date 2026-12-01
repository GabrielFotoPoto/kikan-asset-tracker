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

"""Droits, genres de confirmation et regles des ecritures /v1 des revues d'acces et du RGPD (lot 1f, partie 3).

Fonctions pures, testees sans base (backend/tests/test_revues_rgpd_actions_regles.py). Seules les ecritures reversibles
sont ici, toutes sous confirmation prouvee (0c) : lancer une revue, regler sa periode, ALLONGER une duree de conservation.
Restent a l'ecran : purges, destruction et restauration de la quarantaine, confirmation GED, cloture scellee d'une revue,
confirmation des retraits, decisions de revue, et toute baisse d'une duree de conservation.
"""
from datetime import date

DROIT_REVUES = "revues_action"
DROIT_RGPD = "rgpd_action"
DROITS = frozenset({DROIT_REVUES, DROIT_RGPD})

REVUE_CREATION = "revue_creation"
REVUE_PERIODE = "revue_periode"
REVUE_PERIODE_APPLICATION = "revue_periode_application"
RGPD_CONSERVATION = "rgpd_conservation"
GENRES = (REVUE_CREATION, REVUE_PERIODE, REVUE_PERIODE_APPLICATION, RGPD_CONSERVATION)
DROIT_DU_GENRE = {REVUE_CREATION: DROIT_REVUES, REVUE_PERIODE: DROIT_REVUES, REVUE_PERIODE_APPLICATION: DROIT_REVUES,
                  RGPD_CONSERVATION: DROIT_RGPD}

OPERATIONS = {
    f"{REVUE_CREATION}.lancer": "Lancement d'une revue des droits d'accès",
    f"{REVUE_PERIODE}.modifier": "Modification de la période de la revue des accès",
    f"{REVUE_PERIODE_APPLICATION}.modifier": "Modification de la période de revue d'une application",
    f"{RGPD_CONSERVATION}.allonger": "Allongement de durées de conservation RGPD",
}
OPERATION_DU_GENRE = {op.split(".", 1)[0]: op for op in OPERATIONS}
CHAMPS = {
    REVUE_CREATION: (("titre", "Titre"), ("echeance", "Date limite"), ("entites", "Entités"), ("applications", "Applications"),
                     ("acces", "Accès à revoir"), ("anomalies", "Anomalies signalées")),
    REVUE_PERIODE: (("periode_actuelle", "Période actuelle (mois)"), ("periode_mois", "Nouvelle période (mois)"),
                    ("allongement", "Allongement (la prochaine revue sera plus tardive)")),
    REVUE_PERIODE_APPLICATION: (("application_id", "Application (numéro)"), ("application", "Application"),
                                ("periode_actuelle", "Période propre actuelle (mois, vide = globale)"),
                                ("periode_mois", "Nouvelle période propre (mois, vide = globale)"),
                                ("allongement", "Allongement (la prochaine revue sera plus tardive)")),
    RGPD_CONSERVATION: (("champs_modifies", "Durées allongées"), ("mois", "Salariés sortis (mois)"),
                        ("delai_grace_jours", "Délai de grâce des PDF (jours)"),
                        ("retention_tickets_clos_mois", "Tickets clos (mois)"),
                        ("retention_violations_mois", "Violations de données (mois)"),
                        ("retention_stats_tickets_mois", "Statistiques des tickets (mois)"),
                        ("retention_audit_mois", "Journal d'audit (mois, 0 = illimitée)")),
}
ACTION_CLIC = {g: f"api_{g}" for g in GENRES}
CHAMPS_CONSERVATION = ("mois", "delai_grace_jours", "retention_tickets_clos_mois", "retention_violations_mois",
                       "retention_stats_tickets_mois", "retention_audit_mois")
# Lignes de reglage ecrites par rgpd.appliquer_retention (ecran et /v1) : purge.RETENTION_KEY, purge.GRACE_KEY, les trois
# durees des tickets et purge.AUDIT_RETENTION_KEY, verrouillees au clic dans cet ordre (test_revues_rgpd_actions_taches).
CLES_CONSERVATION = tuple(sorted(("retention_apres_sortie_mois", "purge_delai_grace_jours", "retention_tickets_clos_mois",
                                  "retention_violations_mois", "retention_stats_tickets_mois", "retention_audit_mois")))
BAISSE_A_L_ECRAN = ("Une baisse de durée de conservation se fait à l'écran RGPD (elle rend des données purgeables plus tôt) : "
                    "l'API ne fait qu'allonger")


def titre_revue(jour: date) -> str:
    """Titre fixe, jamais un texte fourni par l'assistant."""
    return f"Revue des accès du {jour:%d/%m/%Y}"


def _duree(champ: str, valeur: int) -> float:
    """Duree comparable : pour le journal d'audit, 0 veut dire illimitee (la plus longue)."""
    return float("inf") if champ == "retention_audit_mois" and valeur == 0 else valeur


def conservation_demandee(actuelles: dict, demandees: dict) -> tuple[dict, list[str]]:
    """Durees apres la demande et champs qui changent ; ValueError si une duree baisserait (a l'ecran seulement)."""
    inconnus = set(demandees) - set(CHAMPS_CONSERVATION)
    if inconnus:
        raise ValueError("Champ inconnu : " + ", ".join(sorted(inconnus)))
    nouvelles = {**actuelles, **demandees}
    if any(_duree(c, nouvelles[c]) < _duree(c, actuelles[c]) for c in CHAMPS_CONSERVATION):
        raise ValueError(BAISSE_A_L_ECRAN)
    return nouvelles, [c for c in CHAMPS_CONSERVATION if nouvelles[c] != actuelles[c]]


def allongement(avant: int | None, apres: int | None, globale: int) -> bool:
    """La prochaine revue sera plus tardive (None = periode globale)."""
    return (apres or globale) > (avant or globale)
