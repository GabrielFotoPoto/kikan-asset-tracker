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
RETRAIT_ANOMALIES = "retrait_anomalies"
GENRES = (REVUE_CREATION, REVUE_PERIODE, REVUE_PERIODE_APPLICATION, RGPD_CONSERVATION, RETRAIT_ANOMALIES)
DROIT_DU_GENRE = {REVUE_CREATION: DROIT_REVUES, REVUE_PERIODE: DROIT_REVUES, REVUE_PERIODE_APPLICATION: DROIT_REVUES,
                  RGPD_CONSERVATION: DROIT_RGPD, RETRAIT_ANOMALIES: DROIT_REVUES}

MAX_LOT_RETRAIT = 500

OPERATIONS = {
    f"{REVUE_CREATION}.lancer": "Lancement d'une revue des droits d'accès",
    f"{REVUE_PERIODE}.modifier": "Modification de la période de la revue des accès",
    f"{REVUE_PERIODE_APPLICATION}.modifier": "Modification de la période de revue d'une application",
    f"{RGPD_CONSERVATION}.allonger": "Allongement de durées de conservation RGPD",
    f"{RETRAIT_ANOMALIES}.retirer": "Retrait direct d'accès en anomalie",
}
OPERATION_DU_GENRE = {op.split(".", 1)[0]: op for op in OPERATIONS}
CHAMPS = {
    REVUE_CREATION: (("titre", "Titre"), ("echeance", "Date limite"), ("entites", "Entités"), ("applications", "Applications"),
                     ("acces", "Accès à revoir"), ("anomalies", "Anomalies signalées")),
    RETRAIT_ANOMALIES: (("nb_retires", "Accès à retirer"),
                        ("nb_refuses", "Accès non retirés (déjà retirés ou actifs sans anomalie, ignorés)")),
    REVUE_PERIODE: (("periode_actuelle", "Période actuelle (mois)"), ("periode_mois", "Nouvelle période (mois)"),
                    ("allongement", "Allongement (la prochaine revue sera plus tardive)"),
                    ("preavis_jours", "Préavis avant échéance (jours)"),
                    ("retrait_delai_jours", "Délai de rappel des retraits (jours)"),
                    ("delai_date_limite_jours", "Délai de date limite proposé (jours)"),
                    ("allongement_signale_jours", "Durée de signalement d'un allongement (jours)"),
                    ("rapport_alerte_heures", "Anti-rafale alerte de rapport altéré (heures)")),
    REVUE_PERIODE_APPLICATION: (("application_id", "Application (numéro)"), ("application", "Application"),
                                ("periode_actuelle", "Période propre actuelle (mois, vide = globale)"),
                                ("periode_mois", "Nouvelle période propre (mois, vide = globale)"),
                                ("allongement", "Allongement (la prochaine revue sera plus tardive)")),
    RGPD_CONSERVATION: (("champs_modifies", "Durées allongées"), ("mois", "Salariés sortis (mois)"),
                        ("delai_grace_jours", "Délai de grâce des PDF (jours)"),
                        ("retention_tickets_clos_mois", "Tickets clos (mois)"),
                        ("retention_violations_mois", "Violations de données (mois)"),
                        ("retention_stats_tickets_mois", "Statistiques des tickets (mois)"),
                        ("retention_audit_mois", "Journal d'audit (mois)"),
                        ("retention_reprise_audit_mois", "Trace d'une reprise du journal d'audit (mois)"),
                        ("retention_vm_disparues_mois", "Machines virtuelles disparues (mois)"),
                        ("retention_demandes_poste_mois", "Demandes de poste (mois)"),
                        ("purge_audit_heure", "Heure de la purge planifiée du journal (0 à 23 h)")),
}
ACTION_CLIC = {g: f"api_{g}" for g in GENRES}
CHAMPS_CONSERVATION = ("mois", "delai_grace_jours", "retention_tickets_clos_mois", "retention_violations_mois",
                       "retention_stats_tickets_mois", "retention_audit_mois", "retention_reprise_audit_mois",
                       "retention_vm_disparues_mois", "retention_demandes_poste_mois")
CHAMPS_REGLAGES_RGPD = CHAMPS_CONSERVATION + ("purge_audit_heure",)
# Lignes de reglage ecrites par rgpd.appliquer_retention (ecran et /v1) : verrouillees au clic dans cet ordre (test_revues_rgpd_actions_taches).
CLES_CONSERVATION = tuple(sorted(("retention_apres_sortie_mois", "purge_delai_grace_jours", "retention_tickets_clos_mois",
                                  "retention_violations_mois", "retention_stats_tickets_mois", "retention_audit_mois",
                                  "retention_reprise_audit_mois", "retention_vm_disparues_mois",
                                  "retention_demandes_poste_mois", "purge_audit_heure")))
CLES_REVUE_REGLAGES = tuple(sorted((
    "revue_acces_periode_mois",
    "revue_acces_preavis_jours",
    "revue_acces_retrait_delai_jours",
    "revue_acces_delai_date_limite_jours",
    "revue_acces_allongement_signale_jours",
    "revue_acces_rapport_alerte_heures",
)))
AUDIT_RETENTION_BORNES = (6, 120)
REPRISE_RETENTION_BORNES = (12, 120)  # comme les violations et les statistiques des tickets
AUDIT_RETENTION_MIN, AUDIT_RETENTION_MAX = AUDIT_RETENTION_BORNES
ACTION_REFUS_CONSERVATION = "api_rgpd_conservation_refusee"
BAISSE_A_L_ECRAN = ("Une baisse de durée de conservation se fait à l'écran RGPD (elle rend des données purgeables plus tôt) : "
                    "l'API ne fait qu'allonger")
AUDIT_ILLIMITE_A_L_ECRAN = (
    "L'API ne peut jamais régler la rétention du journal d'audit sur illimitée (0) : "
    f"indiquez une durée bornée entre {AUDIT_RETENTION_MIN} et {AUDIT_RETENTION_MAX} mois, ou utilisez l'écran RGPD"
)
AUDIT_BORNES_API = (
    f"La rétention du journal d'audit par l'API doit être comprise entre {AUDIT_RETENTION_MIN} "
    f"et {AUDIT_RETENTION_MAX} mois (jamais illimitée)"
)


def motif_refus_conservation(message: str) -> str:
    """Code technique fixe pour tracer un refus 422 sur PUT /v1/rgpd/retention sans jamais refleter d'entree ni de PII."""
    if message == AUDIT_ILLIMITE_A_L_ECRAN:
        return "audit_illimite"
    if message == AUDIT_BORNES_API:
        return "audit_hors_bornes"
    if message == BAISSE_A_L_ECRAN:
        return "baisse_interdite"
    return "duree_invalide"


def titre_revue(jour: date) -> str:
    """Titre fixe, jamais un texte fourni par l'assistant."""
    return f"Revue des accès du {jour:%d/%m/%Y}"


def _duree(champ: str, valeur: int) -> float:
    """Duree comparable : pour le journal d'audit deja regle a 0 a l'ecran, 0 vaut illimitee (ne redescend pas par /v1)."""
    return float("inf") if champ == "retention_audit_mois" and valeur == 0 else valeur


def conservation_demandee(actuelles: dict, demandees: dict) -> tuple[dict, list[str]]:
    """Durees apres la demande et champs qui changent ; ValueError si audit=0/hors bornes ou si une duree baisserait."""
    inconnus = set(demandees) - set(CHAMPS_REGLAGES_RGPD)
    if inconnus:
        raise ValueError("Champ inconnu : " + ", ".join(sorted(inconnus)))
    if "retention_audit_mois" in demandees:
        val_audit = demandees["retention_audit_mois"]
        if val_audit == 0:
            raise ValueError(AUDIT_ILLIMITE_A_L_ECRAN)
        if val_audit < AUDIT_RETENTION_MIN or val_audit > AUDIT_RETENTION_MAX:
            raise ValueError(AUDIT_BORNES_API)
    if "purge_audit_heure" in demandees:
        val_heure = demandees["purge_audit_heure"]
        if isinstance(val_heure, bool) or not isinstance(val_heure, int) or val_heure < 0 or val_heure > 23:
            raise ValueError("Heure de purge invalide (0 à 23)")
    nouvelles = {**actuelles, **demandees}
    if any(_duree(c, nouvelles[c]) < _duree(c, actuelles[c]) for c in CHAMPS_CONSERVATION if c in actuelles):
        raise ValueError(BAISSE_A_L_ECRAN)
    return nouvelles, [c for c in CHAMPS_REGLAGES_RGPD if c in nouvelles and c in actuelles and nouvelles[c] != actuelles[c]]


def allongement(avant: int | None, apres: int | None, globale: int) -> bool:
    """La prochaine revue sera plus tardive (None = periode globale)."""
    return (apres or globale) > (avant or globale)
