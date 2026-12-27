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

"""Periode de la revue des droits d'acces (ISO 27001, A.5.18) : calculs purs, sans base de donnees.

- Periode : 1, 3, 6 ou 12 mois (liste fermee), 12 par defaut.
- Periode propre a une application (etape 2) : "globale" (vide) ou 1, 3, 6, 12 mois, plus courte ou plus longue que la periode
  globale ; elle remplace la periode globale pour cette application, qui sort alors du cycle global.
- Revue complete (cycle global) : toutes les entites, et toutes les applications qui suivent la periode globale (aucune
  application cochee, ou au moins toutes celles-la). Revue couvrant une application : toutes les entites, et cette application
  (aucune application cochee, ou elle parmi les cochees). Seule une revue complete, ou couvrante pour une application a periode
  propre, repousse l'echeance ; l'echeance part de sa date de cloture, en mois calendaires (31/08 + 6 mois = 28/02).
- Rappel a partir de 7 jours avant l'echeance par defaut (preavis reglable de 1 a 90 jours, plafonne a periode_mois * 14).
- La reference de la decision SMSI (facultative, 100 caracteres) n'est conservee que dans le journal d'audit.
"""
import calendar
import re
from datetime import date, datetime, timedelta

from . import appsettings

PERIODES_MOIS = (1, 3, 6, 12)
PERIODE_DEFAUT = 12
PREAVIS_JOURS = 7
PREAVIS_BORNES = (1, 90)
RETRAIT_DELAI_JOURS = 7
RETRAIT_DELAI_BORNES = (1, 30)
DELAI_DATE_LIMITE_JOURS = 30
DELAI_DATE_LIMITE_BORNES = (7, 90)
ALLONGEMENT_SIGNALE_JOURS = 30
ALLONGEMENT_SIGNALE_BORNES = (30, 180)
RAPPORT_ALERTE_HEURES = 24
RAPPORT_ALERTE_BORNES = (1, 24)
REFERENCE_MAX = 100
CLE_REGLAGE = "revue_acces_periode_mois"
CLE_PREAVIS = "revue_acces_preavis_jours"
CLE_RETRAIT_DELAI = "revue_acces_retrait_delai_jours"
CLE_DELAI_DATE_LIMITE = "revue_acces_delai_date_limite_jours"
CLE_ALLONGEMENT_SIGNALE = "revue_acces_allongement_signale_jours"
CLE_RAPPORT_ALERTE = "revue_acces_rapport_alerte_heures"
CLES_DELAIS = {
    "preavis_jours": CLE_PREAVIS,
    "retrait_delai_jours": CLE_RETRAIT_DELAI,
    "delai_date_limite_jours": CLE_DELAI_DATE_LIMITE,
    "allongement_signale_jours": CLE_ALLONGEMENT_SIGNALE,
    "rapport_alerte_heures": CLE_RAPPORT_ALERTE,
}
CLE_ALLONGEMENT = "revue_acces_allongement"   # dernier allongement, a signaler aux autres comptes informatique
ACTION_AUDIT = "revue_periode_modifiee"
ACTION_AUDIT_DELAIS = "revue_delais_modifies"
CIBLE_AUDIT = "reglage/revue_acces"
CLE_ALLONGEMENT_APPLICATION = "revue_acces_allongement_application"
ACTION_AUDIT_APPLICATION = "revue_periode_application_modifiee"
GLOBALE = "globale"

_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")
_DETAIL = re.compile(r"^(\d+) mois -> (\d+) mois(?: ; reference : (.*))?$")


class ReferenceInvalide(ValueError):
    pass


def lire_periode(valeur: str | None) -> int:
    """Valeur stockee -> periode valide (toute valeur inattendue retombe sur le defaut, le comportement historique)."""
    try:
        periode = int(valeur) if valeur is not None else PERIODE_DEFAUT
    except (TypeError, ValueError):
        return PERIODE_DEFAUT
    return periode if periode in PERIODES_MOIS else PERIODE_DEFAUT


def ajouter_mois(depart: date, mois: int) -> date:
    """Mois calendaires ; un jour absent du mois d'arrivee est ramene au dernier jour (31/08 + 6 mois = 28/02)."""
    total = depart.month - 1 + mois
    annee, mois_arrivee = depart.year + total // 12, total % 12 + 1
    return date(annee, mois_arrivee, min(depart.day, calendar.monthrange(annee, mois_arrivee)[1]))


def lire_periode_application(valeur: int | None) -> int | None:
    """Periode propre stockee -> periode valide, ou None (periode globale) pour toute valeur vide ou inattendue."""
    return valeur if valeur in PERIODES_MOIS else None


def periode_effective(propre: int | None, globale: int) -> int:
    return lire_periode_application(propre) or globale


def couvre_application(perimetre: dict | None, application_id: int) -> bool:
    """Revue couvrant une application : toutes les entites, et cette application (aucune cochee = toutes)."""
    perimetre = perimetre or {}
    applications = perimetre.get("applications") or []
    return not perimetre.get("entites") and (not applications or application_id in applications)


def est_complete(perimetre: dict | None, applications_globales: set[int] | None = None) -> bool:
    """Revue complete du cycle global : toutes les entites, et toutes les applications qui suivent la periode globale (aucune
    application cochee, ou au moins toutes celles-la). Sans la liste de ces applications, seule une revue sans rien de coche
    l'est."""
    perimetre = perimetre or {}
    applications = perimetre.get("applications") or []
    if perimetre.get("entites"):
        return False
    return not applications or (applications_globales is not None and set(applications_globales) <= set(applications))


def echeance(derniere_complete: date | None, periode: int) -> date | None:
    """Prochaine echeance ; None si aucune revue complete n'a jamais ete cloturee (revue a lancer des maintenant)."""
    return ajouter_mois(derniere_complete, periode) if derniere_complete else None


def lire_preavis_jours(valeur: str | None) -> int:
    return appsettings.lire_entier(valeur, PREAVIS_JOURS, *PREAVIS_BORNES, illisible=PREAVIS_JOURS)


def lire_retrait_delai_jours(valeur: str | None) -> int:
    return appsettings.lire_entier(valeur, RETRAIT_DELAI_JOURS, *RETRAIT_DELAI_BORNES, illisible=RETRAIT_DELAI_JOURS)


def lire_delai_date_limite_jours(valeur: str | None) -> int:
    return appsettings.lire_entier(valeur, DELAI_DATE_LIMITE_JOURS, *DELAI_DATE_LIMITE_BORNES,
                                   illisible=DELAI_DATE_LIMITE_JOURS)


def lire_allongement_signale_jours(valeur: str | None) -> int:
    return appsettings.lire_entier(valeur, ALLONGEMENT_SIGNALE_JOURS, *ALLONGEMENT_SIGNALE_BORNES,
                                   illisible=ALLONGEMENT_SIGNALE_JOURS)


def lire_rapport_alerte_heures(valeur: str | None) -> int:
    return appsettings.lire_entier(valeur, RAPPORT_ALERTE_HEURES, *RAPPORT_ALERTE_BORNES,
                                   illisible=RAPPORT_ALERTE_HEURES)


def preavis_applique(preavis_regle: int, periode_mois: int) -> int:
    """Plafonne le preavis applique a la moitie de la periode (periode_mois * 14 jours)."""
    return min(preavis_regle, periode_mois * 14)


ERREUR_PREAVIS_LIMITE = "Le préavis doit être strictement inférieur au délai de date limite proposé"


def valider_coherence_delais(
    *,
    preavis_jours: int,
    delai_date_limite_jours: int,
    preavis_actuel: int | None = None,
    delai_date_limite_actuel: int | None = None,
) -> None:
    """Controle la coherence entre preavis et delai de date limite proposee.

    Quand les valeurs actuelles sont fournies, le controle ne s'applique que si le preavis ou le delai de date limite
    change effectivement : une base deja incoherente reste modifiable sur les autres champs (periode, autres delais).
    """
    if (
        preavis_actuel is not None
        and delai_date_limite_actuel is not None
        and preavis_jours == preavis_actuel
        and delai_date_limite_jours == delai_date_limite_actuel
    ):
        return
    if preavis_jours >= delai_date_limite_jours:
        raise ValueError(ERREUR_PREAVIS_LIMITE)


def etat(prochaine: date | None, today: date, en_cours: bool, preavis_jours: int = PREAVIS_JOURS) -> dict:
    """Etat de la revue periodique : a_jour, bientot_due, en_retard, aucune (jamais de revue complete), en_cours."""
    jours = (prochaine - today).days if prochaine else None
    if en_cours:
        code = "en_cours"
    elif prochaine is None:
        code = "aucune"
    elif jours < 0:
        code = "en_retard"
    elif jours <= preavis_jours:
        code = "bientot_due"
    else:
        code = "a_jour"
    return {"etat": code, "jours_restants": jours}


def rappel_du(prochaine: date | None, today: date, preavis_jours: int = PREAVIS_JOURS) -> bool:
    """Le rappel part a partir du preavis avant l'echeance (ou tout de suite s'il n'y a jamais eu de revue complete)."""
    return prochaine is None or today >= prochaine - timedelta(days=preavis_jours)


def date_limite_proposee(prochaine: date | None, today: date, delai_jours: int = DELAI_DATE_LIMITE_JOURS) -> date:
    """Date limite proposee au lancement : l'echeance si elle est a venir, sinon aujourd'hui + delai regle."""
    return prochaine if prochaine and prochaine > today else today + timedelta(days=delai_jours)


def nettoyer_reference(valeur: str | None) -> str | None:
    """Reference SMSI facultative : espaces aux bords retires, 100 caracteres au plus, aucun caractere de controle."""
    if valeur is None:
        return None
    if _CONTROLE.search(valeur):
        raise ReferenceInvalide("La référence ne doit contenir aucun caractère de contrôle")
    valeur = valeur.strip()
    if len(valeur) > REFERENCE_MAX:
        raise ReferenceInvalide(f"La référence fait {REFERENCE_MAX} caractères au plus")
    return valeur or None


def detail_audit(ancienne: int, nouvelle: int, reference: str | None) -> str:
    return f"{ancienne} mois -> {nouvelle} mois" + (f" ; reference : {reference}" if reference else "")


def detail_audit_delais(changements: list[tuple[str, int, int]]) -> str:
    def _unite(champ: str) -> str:
        return "h" if champ.endswith("_heures") else "j"
    return " ; ".join(f"{champ} : {avant} {_unite(champ)} -> {apres} {_unite(champ)}" for champ, avant, apres in changements)


def _libelle_audit(periode: int | None) -> str:
    return f"{periode} mois" if periode else GLOBALE


def detail_audit_application(ancienne: int | None, nouvelle: int | None, reference: str | None) -> str:
    """Periode propre d'une application, ancienne et nouvelle valeur ("globale" = pas de periode propre)."""
    return f"{_libelle_audit(ancienne)} -> {_libelle_audit(nouvelle)}" + (f" ; reference : {reference}" if reference else "")


def lire_detail_audit(detail: str | None) -> dict | None:
    """Relit le detail ecrit par detail_audit (historique de l'ecran de reglage) ; None si le format est inconnu."""
    m = _DETAIL.match(detail or "")
    if not m:
        return None
    return {"ancienne": int(m.group(1)), "nouvelle": int(m.group(2)), "reference": m.group(3)}


def valeur_allongement(le: datetime, auteur: str, ancienne: int, nouvelle: int) -> str:
    return f"{le.isoformat(timespec='seconds')}|{auteur}|{ancienne}|{nouvelle}"


def lire_allongement(valeur: str | None) -> dict | None:
    """Relit valeur_allongement ; None si le reglage est vide ou illisible."""
    parts = (valeur or "").split("|")
    if len(parts) < 4:
        return None
    try:
        return {"le": datetime.fromisoformat(parts[0]), "auteur": "|".join(parts[1:-2]),
                "ancienne": int(parts[-2]), "nouvelle": int(parts[-1])}
    except ValueError:
        return None


def valeur_allongement_application(le: datetime, auteur: str, application_id: int, ancienne: int, nouvelle: int) -> str:
    """Dernier allongement de la periode effective d'une application (mois), a signaler aux autres comptes informatique."""
    return f"{le.isoformat(timespec='seconds')}|{application_id}|{ancienne}|{nouvelle}|{auteur}"


def lire_allongement_application(valeur: str | None) -> dict | None:
    parts = (valeur or "").split("|")
    if len(parts) < 5:
        return None
    try:
        return {"le": datetime.fromisoformat(parts[0]), "application_id": int(parts[1]), "ancienne": int(parts[2]),
                "nouvelle": int(parts[3]), "auteur": "|".join(parts[4:])}
    except ValueError:
        return None
