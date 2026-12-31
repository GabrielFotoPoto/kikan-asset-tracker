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

"""Service partage du module de tickets natif (lot G1).

Toute la logique metier vit ici (numerotation atomique, validations, transitions sous verrou
PostgreSQL, calcul MTTA/MTTR, notifications e-mail sans texte libre, cloture automatique et
anonymisation RGPD). Les routeurs de session et la future API /v1 ne sont que des couches fines.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from functools import partial, wraps

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, select

from . import anti_flood, appsettings, certfr, mailer, webhooks
from .audit import audit, audit_scelle, ecrire_dans_session, sceller, trace
from .auth import audit_actor
from .charte import assainir_texte
from .db import engine_annexe
from .detentions import detenteur_actuel_actif
from .docname import heure_locale, jour_local
from .i18n import tr, trn
from .langue import LANGUE_DEFAUT, langue_instance
from .models import (
    Account, Asset, Assignment, Role, Ticket, TicketComment, TicketCompteur, TicketCorrectif, TicketMailRegroupe, TicketNature, TicketPropositionIA, TicketSecurityDetail, User, utcnow,
)
from .scope import Scope

log = logging.getLogger("kikan.tickets")

VERROU_PARAMETRES_TICKETS = 4100731

STATUTS = ("nouveau", "en_cours", "en_attente", "resolu", "ferme", "annule")
STATUTS_FINAUX = ("ferme", "annule")
CRITICITES = ("faible", "moyenne", "haute", "critique")
CANAUX = ("portail", "it", "api", "email")
NIVEAUX_SECURITE = ("aucun", "signale", "incident", "sans_suite")
# Suspicion posee par l'analyse d'un mail : un indicateur, jamais un niveau (ni alerte, ni masquage, ni dossier de securite).
SUSPICIONS_SECURITE = ("aucune", "phishing", "vol")
# Etat pose par la seule informatique, en effacant une suspicion : elle a verifie et ecarte. Hors de SUSPICIONS_SECURITE (l'entree des
# jetons outil) : un mail ne la pose ni ne la leve, et le regroupement de campagne ne la remplace jamais. Ne compte pas.
SUSPICION_ECARTEE = "ecartee"
# Valeurs du filtre « Suspicion » de la liste (informatique) : « active » regroupe les deux suspicions posees et n'est jamais stockee.
SUSPICION_FILTRE_ACTIVE = "active"
SUSPICIONS_ACTIVES = ("phishing", "vol")
FILTRES_SUSPICION = (SUSPICION_FILTRE_ACTIVE, *SUSPICIONS_ACTIVES, SUSPICION_ECARTEE)
SOUS_CATEGORIES_SECURITE = ("phishing", "perte_vol_materiel", "malware", "acces_non_autorise", "fuite_donnees", "autre")
CNIL_STATUTS = ("a_evaluer", "oui", "non")

TRANSITIONS_SECURITE: dict[str, set[str]] = {
    "aucun": {"signale"},
    "signale": {"incident", "sans_suite"},
    "incident": {"sans_suite", "signale"},
    "sans_suite": {"signale", "incident"},
}

RETENTION_VIOLATIONS_KEY = "retention_violations_mois"
RETENTION_VIOLATIONS_DEFAUT = 60
RETENTION_VIOLATIONS_MIN = 12
RETENTION_VIOLATIONS_MAX = 120

CLOTURE_AUTO_KEY = "tickets_cloture_auto_jours"
CLOTURE_AUTO_DEFAUT = 7
CLOTURE_AUTO_MAX = 90

RETENTION_TICKETS_CLOS_KEY = "retention_tickets_clos_mois"
RETENTION_TICKETS_CLOS_DEFAUT = 24
RETENTION_TICKETS_CLOS_MAX = 120

RETENTION_STATS_TICKETS_KEY = "retention_stats_tickets_mois"
RETENTION_STATS_TICKETS_DEFAUT = 60
RETENTION_STATS_TICKETS_MIN = 12
RETENTION_STATS_TICKETS_MAX = 120

DELAI_PAR_DEFAUT_H = 72  # criticite hors liste : delai cible par defaut, en heures (compteurs SQL et drapeau hors_delai)
DELAIS_CIBLES_DEFAUT = {
    "critique": 4,
    "haute": 24,
    "moyenne": 72,
    "faible": 120,
}

CORRECTIF_DELAI_COURT_KEY = "correctif_delai_court_jours"
CORRECTIF_DELAI_COURT_DEFAUT = 14
CORRECTIF_DELAI_COURT_MIN = 1
CORRECTIF_DELAI_COURT_MAX = 90

CORRECTIF_DELAI_LONG_KEY = "correctif_delai_long_jours"
CORRECTIF_DELAI_LONG_DEFAUT = 30
CORRECTIF_DELAI_LONG_MAX = 180

CORRECTIF_ALERTE_AVANT_KEY = "correctif_alerte_avant_jours"
CORRECTIF_ALERTE_AVANT_DEFAUT = 4

CODE_NATURE_CORRECTIF_SECURITE = "correctif_securite"

CORRECTIF_IMPORT_KEY = "correctif_import_certfr"
CORRECTIF_HOTE_KEY = "correctif_certfr_hote"
CORRECTIF_VEILLE_KEY = "correctif_veille_certfr"
CORRECTIF_VEILLE_MOTS_KEY = "correctif_veille_mots"
# Durees de la veille : la cle du reglage est aussi le nom du champ des API.
VEILLE_INTERVALLE_KEY = "correctif_veille_intervalle_heures"
VEILLE_INTERVALLE_DEFAUT, VEILLE_INTERVALLE_MIN, VEILLE_INTERVALLE_MAX = 6, 1, 24
# Plancher d'un jour : l'accueil compte la veille sans lecture en jours entiers.
VEILLE_ALERTE_KEY = "correctif_veille_alerte_heures"
VEILLE_ALERTE_DEFAUT, VEILLE_ALERTE_MIN, VEILLE_ALERTE_MAX = 48, 24, 168
VEILLE_CONSERVATION_KEY = "correctif_veille_conservation_jours"
VEILLE_CONSERVATION_DEFAUT, VEILLE_CONSERVATION_MIN, VEILLE_CONSERVATION_MAX = 90, 30, 365
VEILLE_FICHES_MAX_KEY = "correctif_veille_fiches_max"
VEILLE_FICHES_MAX_DEFAUT, VEILLE_FICHES_MAX_MIN, VEILLE_FICHES_MAX_MAX = 20, 0, 50
CLES_DUREES_VEILLE = (VEILLE_INTERVALLE_KEY, VEILLE_ALERTE_KEY, VEILLE_CONSERVATION_KEY)
FICHES_VEILLE_REFUSEES = "Plafond de fiches CERT-FR refusé : entre 0 (désactivé) et 50 par cycle."
DUREES_VEILLE_REFUSEES = ("Durées de la veille CERT-FR refusées : lecture de 1 à 24 heures, signalement de 24 à 168 heures "
                          "et supérieur à l'intervalle de lecture, conservation de 30 à 365 jours")
BAISSE_VEILLE_A_L_ECRAN = "Une baisse de la conservation des avis CERT-FR traités se fait à l'écran (Paramétrage > Support)"
MOTS_VEILLE_REFUSES = "Produits suivis : 50 mots au plus, de 2 à 60 caractères chacun, sans virgule"
HOTE_CERTFR_REFUSE = "Adresse du CERT-FR invalide : nom de domaine public seul, sans http, port, chemin ni identifiant"
IMPORT_DESACTIVE = "L'import des avis CERT-FR est désactivé"
CANAUX_CRITICITE_NON_IT = frozenset({"portail", "email"})
IMPORTANCES_DELAI_LONG = frozenset({"moyenne", "faible"})
_LIBELLES_IMPORTANCE = {
    None: "Non renseignée",
    "faible": "Faible",
    "moyenne": "Moyenne",
    "haute": "Haute",
    "critique": "Critique",
}

# Transitions autorisees par role.
TRANSITIONS_IT: dict[str, set[str]] = {
    "nouveau": {"en_cours", "annule"},
    "en_cours": {"en_attente", "resolu"},
    "en_attente": {"en_cours"},
    "resolu": {"en_cours", "ferme"},
    "ferme": set(),
    "annule": set(),
}
TRANSITIONS_DEMANDEUR: dict[str, set[str]] = {
    "nouveau": {"annule"},
    "resolu": {"en_cours", "ferme"},
}

_CODE_NATURE_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

# Anti-rafale e-mail : voir anti_flood.py (un e-mail par ticket et destinataire toutes les 10 min, un accuse par salarie et par
# fenetre, un seau horaire par categorie de notification, persiste en base).
EVT_INCIDENT = "Incident de sécurité confirmé"
EVT_SIGNALE = "Événement de sécurité signalé"


def reset_mail_limits() -> None:
    """Reinitialise les compteurs anti-rafale (utile pour les tests)."""
    anti_flood.reinitialiser()


def nettoyer_texte(val: str | None, max_len: int, *, requis: bool = False, champ: str = "champ") -> str | None:
    if val is None:
        if requis:
            raise HTTPException(422, f"{champ} obligatoire")
        return None
    clean = assainir_texte(val, invisibles=True)
    if requis and not clean:
        raise HTTPException(422, f"{champ} obligatoire")
    if len(clean) > max_len:
        raise HTTPException(422, f"{champ} trop long (max {max_len} caractères)")
    return clean


def valider_code_nature(code: str) -> str:
    c = (code or "").strip().lower()
    if not _CODE_NATURE_RE.match(c):
        raise HTTPException(422, "Code nature invalide (snake_case, 2 à 40 caractères)")
    return c


def cloture_auto_jours(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, CLOTURE_AUTO_KEY), CLOTURE_AUTO_DEFAUT, 0,
                                   CLOTURE_AUTO_MAX)


def retention_tickets_clos_mois(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, RETENTION_TICKETS_CLOS_KEY), RETENTION_TICKETS_CLOS_DEFAUT,
                                   0, RETENTION_TICKETS_CLOS_MAX, illisible=RETENTION_TICKETS_CLOS_MAX)


def retention_violations_mois(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, RETENTION_VIOLATIONS_KEY), RETENTION_VIOLATIONS_DEFAUT,
                                   RETENTION_VIOLATIONS_MIN, RETENTION_VIOLATIONS_MAX,
                                   illisible=RETENTION_VIOLATIONS_MAX)


def retention_stats_tickets_mois(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, RETENTION_STATS_TICKETS_KEY),
                                   RETENTION_STATS_TICKETS_DEFAUT, RETENTION_STATS_TICKETS_MIN,
                                   RETENTION_STATS_TICKETS_MAX, illisible=RETENTION_STATS_TICKETS_MAX)


def delais_cibles(session: Session) -> dict[str, int]:
    return {
        crit: appsettings.lire_entier(appsettings.get(session, f"tickets_delai_{crit}_h"), default, 1, 720)
        for crit, default in DELAIS_CIBLES_DEFAUT.items()
    }


def correctif_delai_court_jours(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, CORRECTIF_DELAI_COURT_KEY), CORRECTIF_DELAI_COURT_DEFAUT,
                                   CORRECTIF_DELAI_COURT_MIN, CORRECTIF_DELAI_COURT_MAX)


def correctif_delai_long_jours(session: Session) -> int:
    court = correctif_delai_court_jours(session)
    return appsettings.lire_entier(appsettings.get(session, CORRECTIF_DELAI_LONG_KEY),
                                   max(court, CORRECTIF_DELAI_LONG_DEFAUT), court, CORRECTIF_DELAI_LONG_MAX)


def correctif_alerte_avant_jours(session: Session) -> int:
    court = correctif_delai_court_jours(session)
    return appsettings.lire_entier(appsettings.get(session, CORRECTIF_ALERTE_AVANT_KEY),
                                   min(CORRECTIF_ALERTE_AVANT_DEFAUT, max(0, court - 1)),
                                   0, max(0, court - 1))


def correctif_import_certfr(session: Session) -> bool:
    return appsettings.get(session, CORRECTIF_IMPORT_KEY) == "1"


def correctif_veille_certfr(session: Session) -> bool:
    """La veille ne vaut qu'avec l'import : un reglage ecrit sans lui reste sans effet."""
    return appsettings.get(session, CORRECTIF_VEILLE_KEY) == "1" and correctif_import_certfr(session)


def valider_hote_certfr(hote: str) -> str:
    try:
        return certfr.valider_hote_certfr(hote)
    except certfr.HoteCertFrInvalideError:
        raise HTTPException(422, HOTE_CERTFR_REFUSE) from None


def correctif_certfr_hote(session: Session) -> str:
    """Hote regle, revalide a chaque lecture ; une valeur absente ou abimee rend l'hote officiel."""
    try:
        return certfr.valider_hote_certfr(appsettings.get(session, CORRECTIF_HOTE_KEY) or certfr.HOTE_CERTFR)
    except certfr.HoteCertFrInvalideError:
        return certfr.HOTE_CERTFR


def valider_parametres_correctifs(
    session: Session,
    *,
    court: int | None = None,
    long: int | None = None,
    alerte: int | None = None,
) -> tuple[int, int, int]:
    """Valide les 3 reglages de correctif (bornes et coherence croisee) contre les valeurs fournies ou en base."""
    for nom, val in (
        ("correctif_delai_court_jours", court),
        ("correctif_delai_long_jours", long),
        ("correctif_alerte_avant_jours", alerte),
    ):
        if val is not None and (isinstance(val, bool) or not isinstance(val, int)):
            raise HTTPException(422, f"{nom} doit être un entier")
    eff_court = court if court is not None else correctif_delai_court_jours(session)
    eff_long = long if long is not None else correctif_delai_long_jours(session)
    eff_alerte = alerte if alerte is not None else correctif_alerte_avant_jours(session)
    if not (CORRECTIF_DELAI_COURT_MIN <= eff_court <= CORRECTIF_DELAI_COURT_MAX):
        raise HTTPException(
            422,
            f"Délai court de correctif hors bornes ({CORRECTIF_DELAI_COURT_MIN} à {CORRECTIF_DELAI_COURT_MAX} jours)",
        )
    if not (eff_court <= eff_long <= CORRECTIF_DELAI_LONG_MAX):
        raise HTTPException(
            422,
            f"Délai long de correctif hors bornes (du délai court {eff_court} à {CORRECTIF_DELAI_LONG_MAX} jours)",
        )
    if not (0 <= eff_alerte < eff_court):
        raise HTTPException(
            422,
            f"Marge d'alerte hors bornes (0 à {eff_court - 1} jours, strictement inférieure au délai court)",
        )
    return eff_court, eff_long, eff_alerte


def est_nature_masquee_portail(
    nature: TicketNature | None,
    nature_code: str | None = None,
    *,
    a_correctif: bool = False,
) -> bool:
    """True si la nature doit rester invisible sur le portail salarie (suivi_correctif, code correctif_securite, ou ticket suivi)."""
    if a_correctif:
        return True
    code = nature.code if nature is not None else (nature_code or "")
    return code == CODE_NATURE_CORRECTIF_SECURITE or bool(nature is not None and nature.suivi_correctif)


def calculer_echeance_correctif(
    cree_le: datetime,
    importance_choisie: str | None,
    delai_court: int,
    delai_long: int,
) -> date:
    """Echeance en jours calendaires depuis l'ouverture : delai long si moyenne/faible choisie, sinon delai court."""
    delai = delai_long if importance_choisie in IMPORTANCES_DELAI_LONG else delai_court
    return jour_local(cree_le) + timedelta(days=delai)


def serialiser_correctif(
    cor: TicketCorrectif | None,
    now: datetime | None = None,
    *,
    ticket: Ticket | None = None,
) -> dict | None:
    """Representation API du suivi de correctif ; None si absent ou inactif (sorti du suivi).
    Sur un ticket resolu, ferme ou annule, l'etat se fige a la date de resolution/cloture."""
    if cor is None or not cor.actif:
        return None
    if ticket is not None and ticket.statut in ("resolu", "ferme", "annule"):
        ref_dt = ticket.resolu_le or ticket.ferme_le or ticket.maj_le or now
    else:
        ref_dt = now
    aujourd_hui = jour_local(ref_dt)
    jours_restants = (cor.echeance_le - aujourd_hui).days
    alerte_le = (
        (cor.echeance_le - timedelta(days=cor.alerte_avant_jours)).isoformat()
        if cor.alerte_avant_jours > 0 else None
    )
    return {
        "actif": True,
        "importance_choisie": cor.importance_choisie,
        "delai_court_jours": cor.delai_court_jours,
        "delai_long_jours": cor.delai_long_jours,
        "alerte_avant_jours": cor.alerte_avant_jours,
        "echeance_le": cor.echeance_le.isoformat(),
        "alerte_le": alerte_le,
        "jours_restants": jours_restants,
        "depasse": jours_restants < 0,
    }


def clause_ticket_correctif(type_ticket: str):
    """Predicat SQL pour filtrer les tickets de correctif ou les demandes/incidents."""
    est_correctif = or_(
        exists(select(1).where(TicketCorrectif.ticket_id == Ticket.id, TicketCorrectif.actif == True)),  # noqa: E712
        Ticket.nature_code.in_(select(TicketNature.code).where(TicketNature.suivi_correctif == True)),  # noqa: E712
    )
    return est_correctif if type_ticket == "correctif" else ~est_correctif


def correctif_veille_mots(session: Session) -> list[str]:
    return json.loads(appsettings.get(session, CORRECTIF_VEILLE_MOTS_KEY) or "[]")


def mots_veille_a_ecrire(mots: list[str] | None) -> str | None:
    """Valeur du reglage, ou None s'il n'est pas demande ; ValueError hors bornes."""
    from . import certfr_veille
    if mots is None:
        return None
    return json.dumps(certfr_veille.valider_mots(mots), ensure_ascii=False)


def veille_intervalle_heures(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, VEILLE_INTERVALLE_KEY), VEILLE_INTERVALLE_DEFAUT,
                                   VEILLE_INTERVALLE_MIN, VEILLE_INTERVALLE_MAX)


def veille_alerte_heures(session: Session) -> int:
    plancher = max(VEILLE_ALERTE_MIN, veille_intervalle_heures(session) + 1)
    return appsettings.lire_entier(appsettings.get(session, VEILLE_ALERTE_KEY), VEILLE_ALERTE_DEFAUT, plancher,
                                   VEILLE_ALERTE_MAX)


def veille_conservation_jours(session: Session) -> int:
    """La purge est definitive : une valeur enregistree illisible ou hors bornes vaut la plus longue conservation."""
    return appsettings.lire_entier(appsettings.get(session, VEILLE_CONSERVATION_KEY), VEILLE_CONSERVATION_DEFAUT,
                                   VEILLE_CONSERVATION_MIN, VEILLE_CONSERVATION_MAX,
                                   illisible=VEILLE_CONSERVATION_MAX)


def veille_fiches_max(session: Session) -> int:
    """Plafond de fiches JSON CERT-FR lues par cycle de veille (0 = desactive, 20 par defaut, 50 au plus)."""
    return appsettings.lire_entier(appsettings.get(session, VEILLE_FICHES_MAX_KEY), VEILLE_FICHES_MAX_DEFAUT,
                                   VEILLE_FICHES_MAX_MIN, VEILLE_FICHES_MAX_MAX)


def durees_veille_a_ecrire(session: Session, intervalle: int | None, alerte: int | None,
                           conservation: int | None) -> dict[str, int]:
    """Durees demandees, par cle de reglage ; ValueError hors bornes ou si le signalement ne depasse pas l'intervalle.
    A appeler sous le verrou des reglages : la coherence se juge contre les valeurs en base."""
    saisies = dict(zip(CLES_DUREES_VEILLE, (intervalle, alerte, conservation)))
    a_ecrire = {cle: valeur for cle, valeur in saisies.items() if valeur is not None}
    if not a_ecrire:
        return {}
    if any(isinstance(v, bool) or not isinstance(v, int) for v in a_ecrire.values()):
        raise ValueError(DUREES_VEILLE_REFUSEES)
    eff_intervalle = veille_intervalle_heures(session) if intervalle is None else intervalle
    eff_alerte = veille_alerte_heures(session) if alerte is None else alerte
    eff_conservation = veille_conservation_jours(session) if conservation is None else conservation
    if not (VEILLE_INTERVALLE_MIN <= eff_intervalle <= VEILLE_INTERVALLE_MAX
            and VEILLE_ALERTE_MIN <= eff_alerte <= VEILLE_ALERTE_MAX
            and eff_intervalle < eff_alerte
            and VEILLE_CONSERVATION_MIN <= eff_conservation <= VEILLE_CONSERVATION_MAX):
        raise ValueError(DUREES_VEILLE_REFUSEES)
    return a_ecrire


def trace_mots_veille(avant: dict, apres: dict) -> list[str]:
    """Ligne d'audit : le nombre de mots seul, les mots nomment des produits du parc."""
    anciens, nouveaux = avant["correctif_veille_mots"], apres["correctif_veille_mots"]
    if anciens == nouveaux:
        return []
    return [f"correctif_veille_mots={len(anciens)}->{len(nouveaux)} mots"]


def charger_parametres(session: Session) -> dict:
    from . import attachments as att_svc, campagnes
    return {
        "cloture_auto_jours": cloture_auto_jours(session),
        "delais_cibles_heures": delais_cibles(session),
        "pj_taille_max_mio": att_svc.taille_max_mio(session),
        "pj_plafond_global_mio": att_svc.plafond_global_mio(session),
        "pj_max_par_ticket": att_svc.max_fichiers_par_ticket(session),
        "campagne_fenetre_heures": campagnes.fenetre_heures(session),
        "campagne_seuil": campagnes.seuil_mails(session),
        "correctif_delai_court_jours": correctif_delai_court_jours(session),
        "correctif_delai_long_jours": correctif_delai_long_jours(session),
        "correctif_alerte_avant_jours": correctif_alerte_avant_jours(session),
        "correctif_import_certfr": correctif_import_certfr(session),
        "correctif_certfr_hote": correctif_certfr_hote(session),
        "correctif_veille_certfr": correctif_veille_certfr(session),
        "correctif_veille_mots": correctif_veille_mots(session),
        VEILLE_INTERVALLE_KEY: veille_intervalle_heures(session),
        VEILLE_ALERTE_KEY: veille_alerte_heures(session),
        VEILLE_CONSERVATION_KEY: veille_conservation_jours(session),
        VEILLE_FICHES_MAX_KEY: veille_fiches_max(session),
    }


def sauver_parametres(
    session: Session,
    actor: str,
    cloture_jours: int | None = None,
    delais: dict[str, int] | None = None,
    *,
    pj_taille_max_mio: int | None = None,
    pj_plafond_global_mio: int | None = None,
    pj_max_par_ticket: int | None = None,
    campagne_fenetre_heures: int | None = None,
    campagne_seuil: int | None = None,
    correctif_delai_court_jours: int | None = None,
    correctif_delai_long_jours: int | None = None,
    correctif_alerte_avant_jours: int | None = None,
    correctif_import_certfr: bool | None = None,
    correctif_certfr_hote: str | None = None,
    correctif_veille_certfr: bool | None = None,
    correctif_veille_mots: list[str] | None = None,
    correctif_veille_intervalle_heures: int | None = None,
    correctif_veille_alerte_heures: int | None = None,
    correctif_veille_conservation_jours: int | None = None,
    correctif_veille_conservation_jours_actuelle: int | None = None,
    correctif_veille_fiches_max: int | None = None,
) -> dict:
    from . import attachments as att_svc, campagnes, certfr_veille_service
    hote = None if correctif_certfr_hote is None else valider_hote_certfr(correctif_certfr_hote)
    try:
        mots = mots_veille_a_ecrire(correctif_veille_mots)
    except ValueError as exc:
        raise HTTPException(422, MOTS_VEILLE_REFUSES) from exc
    if campagne_fenetre_heures is not None and campagne_fenetre_heures != campagnes.FENETRE_DESACTIVE and not (
            campagnes.FENETRE_MIN <= campagne_fenetre_heures <= campagnes.FENETRE_MAX):
        raise HTTPException(422, f"Fenêtre de regroupement de campagne hors bornes (0 pour désactiver, ou {campagnes.FENETRE_MIN} à {campagnes.FENETRE_MAX} h)")
    if campagne_seuil is not None and not campagnes.SEUIL_MIN <= campagne_seuil <= campagnes.SEUIL_MAX:
        raise HTTPException(422, f"Seuil de regroupement de campagne hors bornes ({campagnes.SEUIL_MIN} à {campagnes.SEUIL_MAX} mails)")
    if cloture_jours is not None and not (0 <= cloture_jours <= CLOTURE_AUTO_MAX):
        raise HTTPException(422, f"Délai de clôture auto hors bornes (0 à {CLOTURE_AUTO_MAX} jours)")
    valides: dict[str, int] = {}
    if delais is not None:
        for crit in CRITICITES:
            if crit in delais:
                h = int(delais[crit])
                if not (1 <= h <= 720):
                    raise HTTPException(422, f"Délai cible '{crit}' hors bornes (1 à 720 h)")
                valides[crit] = h
    if pj_taille_max_mio is not None and not (att_svc.TAILLE_MAX_MIN_MIO <= pj_taille_max_mio <= att_svc.TAILLE_MAX_MAX_MIO):
        raise HTTPException(422, f"Taille max PJ hors bornes ({att_svc.TAILLE_MAX_MIN_MIO} à {att_svc.TAILLE_MAX_MAX_MIO} Mio)")
    if pj_plafond_global_mio is not None and not (att_svc.PLAFOND_GLOBAL_MIN_MIO <= pj_plafond_global_mio <= att_svc.PLAFOND_GLOBAL_MAX_MIO):
        raise HTTPException(422, f"Plafond global PJ hors bornes ({att_svc.PLAFOND_GLOBAL_MIN_MIO} à {att_svc.PLAFOND_GLOBAL_MAX_MIO} Mio)")
    if pj_max_par_ticket is not None and (
            isinstance(pj_max_par_ticket, bool) or not isinstance(pj_max_par_ticket, int)
            or not (att_svc.MAX_FICHIERS_MIN <= pj_max_par_ticket <= att_svc.MAX_FICHIERS_MAX)):
        raise HTTPException(422, f"Nombre max de pièces jointes par ticket hors bornes ({att_svc.MAX_FICHIERS_MIN} à {att_svc.MAX_FICHIERS_MAX})")

    if session.get_bind().dialect.name == "postgresql":
        cles = sorted([
            CLOTURE_AUTO_KEY,
            *(f"tickets_delai_{c}_h" for c in CRITICITES),
            att_svc.TAILLE_MAX_KEY,
            att_svc.PLAFOND_GLOBAL_KEY,
            att_svc.MAX_FICHIERS_KEY,
            campagnes.FENETRE_KEY,
            campagnes.SEUIL_KEY,
            CORRECTIF_DELAI_COURT_KEY,
            CORRECTIF_DELAI_LONG_KEY,
            CORRECTIF_ALERTE_AVANT_KEY,
            CORRECTIF_IMPORT_KEY,
            CORRECTIF_HOTE_KEY,
            CORRECTIF_VEILLE_KEY,
            CORRECTIF_VEILLE_MOTS_KEY,
            *CLES_DUREES_VEILLE,
            VEILLE_FICHES_MAX_KEY,
            certfr_veille_service.CLE_ETAT,
        ])
        session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU_PARAMETRES_TICKETS})
        appsettings.verrouiller(session, cles)

    maj_correctifs = any(v is not None for v in (correctif_delai_court_jours, correctif_delai_long_jours, correctif_alerte_avant_jours))
    if maj_correctifs:
        eff_court, eff_long, eff_alerte = valider_parametres_correctifs(
            session,
            court=correctif_delai_court_jours,
            long=correctif_delai_long_jours,
            alerte=correctif_alerte_avant_jours,
        )

    try:
        durees = durees_veille_a_ecrire(session, correctif_veille_intervalle_heures, correctif_veille_alerte_heures,
                                        correctif_veille_conservation_jours)
    except ValueError as exc:
        raise HTTPException(422, DUREES_VEILLE_REFUSEES) from exc
    if correctif_veille_fiches_max is not None:
        if (
            isinstance(correctif_veille_fiches_max, bool)
            or not isinstance(correctif_veille_fiches_max, int)
            or not (VEILLE_FICHES_MAX_MIN <= correctif_veille_fiches_max <= VEILLE_FICHES_MAX_MAX)
        ):
            raise HTTPException(422, FICHES_VEILLE_REFUSEES)

    avant = charger_parametres(session)
    if (
        correctif_veille_conservation_jours is not None
        and correctif_veille_conservation_jours < avant["correctif_veille_conservation_jours"]
        and correctif_veille_conservation_jours_actuelle != avant["correctif_veille_conservation_jours"]
    ):
        raise HTTPException(409, appsettings.BAISSE_CONSERVATION_CONFIRMATION)
    import_apres = avant["correctif_import_certfr"] if correctif_import_certfr is None else correctif_import_certfr
    if correctif_veille_certfr and not import_apres:
        raise HTTPException(422, IMPORT_DESACTIVE)
    certfr_veille_service.regler_veille(session, correctif_veille_certfr, import_apres=import_apres)
    if cloture_jours is not None:
        appsettings.put(session, CLOTURE_AUTO_KEY, str(cloture_jours))
    for crit, h in valides.items():
        appsettings.put(session, f"tickets_delai_{crit}_h", str(h))
    if pj_taille_max_mio is not None:
        appsettings.put(session, att_svc.TAILLE_MAX_KEY, str(pj_taille_max_mio))
    if pj_plafond_global_mio is not None:
        appsettings.put(session, att_svc.PLAFOND_GLOBAL_KEY, str(pj_plafond_global_mio))
    if pj_max_par_ticket is not None:
        appsettings.put(session, att_svc.MAX_FICHIERS_KEY, str(pj_max_par_ticket))
    if campagne_fenetre_heures is not None:
        appsettings.put(session, campagnes.FENETRE_KEY, str(campagne_fenetre_heures))
    if campagne_seuil is not None:
        appsettings.put(session, campagnes.SEUIL_KEY, str(campagne_seuil))
    if maj_correctifs:
        if correctif_delai_court_jours is not None:
            appsettings.put(session, CORRECTIF_DELAI_COURT_KEY, str(eff_court))
        if correctif_delai_long_jours is not None:
            appsettings.put(session, CORRECTIF_DELAI_LONG_KEY, str(eff_long))
        if correctif_alerte_avant_jours is not None:
            appsettings.put(session, CORRECTIF_ALERTE_AVANT_KEY, str(eff_alerte))
    if correctif_import_certfr is not None:
        appsettings.put(session, CORRECTIF_IMPORT_KEY, "1" if correctif_import_certfr else "0")
    if hote is not None:
        appsettings.put(session, CORRECTIF_HOTE_KEY, hote)
    if mots is not None:
        appsettings.put(session, CORRECTIF_VEILLE_MOTS_KEY, mots)
    for cle, valeur in durees.items():
        appsettings.put(session, cle, str(valeur))
    if correctif_veille_fiches_max is not None:
        appsettings.put(session, VEILLE_FICHES_MAX_KEY, str(correctif_veille_fiches_max))
    apres = charger_parametres(session)
    diffs: list[str] = []
    for cle in (
        "cloture_auto_jours", "pj_taille_max_mio", "pj_plafond_global_mio", "pj_max_par_ticket",
        "campagne_fenetre_heures", "campagne_seuil",
        "correctif_delai_court_jours", "correctif_delai_long_jours", "correctif_alerte_avant_jours",
        "correctif_import_certfr", "correctif_certfr_hote", "correctif_veille_certfr",
        *CLES_DUREES_VEILLE, VEILLE_FICHES_MAX_KEY,
    ):
        if avant.get(cle) != apres.get(cle):
            diffs.append(f"{cle}={avant.get(cle)}->{apres.get(cle)}")
    for crit in CRITICITES:
        if avant["delais_cibles_heures"].get(crit) != apres["delais_cibles_heures"].get(crit):
            diffs.append(f"delai_{crit}_h={avant['delais_cibles_heures'].get(crit)}->{apres['delais_cibles_heures'].get(crit)}")
    diffs += trace_mots_veille(avant, apres)
    audit_scelle(session, actor, "tickets_parametres_maj", target="parametres/tickets", detail=" ".join(diffs) or None)
    session.commit()
    return apres


def est_hors_delai(
    ticket: Ticket,
    delais: dict[str, int],
    now: datetime | None = None,
    *,
    est_correctif_actif: bool = False,
) -> bool:
    if est_correctif_actif:
        return False
    if ticket.statut not in ("nouveau", "en_cours"):
        return False
    now = now or utcnow()
    heures = delais.get(ticket.criticite, DELAI_PAR_DEFAUT_H)
    ecoule = (now - ticket.cree_le).total_seconds() - (ticket.duree_attente_sec or 0)
    return ecoule > heures * 3600


def creer_nature(
    session: Session, actor: str, *, code: str, libelle: str,
    signale_securite: bool = False, suivi_correctif: bool = False, actif: bool = True, ordre: int = 100,
) -> TicketNature:
    c = valider_code_nature(code)
    if signale_securite and suivi_correctif:
        raise HTTPException(422, "Une nature ne peut pas cumuler signalement de sécurité et suivi de correctif")
    if session.exec(select(TicketNature).where(TicketNature.code == c)).first():
        raise HTTPException(409, "Ce code nature existe déjà")
    lib = nettoyer_texte(libelle, 100, requis=True, champ="libelle")
    nature = TicketNature(
        code=c, libelle=lib, signale_securite=signale_securite,
        suivi_correctif=suivi_correctif, actif=actif, ordre=ordre,
    )
    session.add(nature)
    detail = f"suivi_correctif={nature.suivi_correctif}" if nature.suivi_correctif else None
    audit_scelle(session, actor, "ticket_nature_creation", target=nature.code, detail=detail)
    session.commit()
    session.refresh(nature)
    return nature


def modifier_nature(
    session: Session, actor: str, nature_id: int, *,
    libelle: str | None = None, signale_securite: bool | None = None,
    suivi_correctif: bool | None = None, actif: bool | None = None, ordre: int | None = None,
) -> TicketNature:
    nature = session.exec(
        select(TicketNature).where(TicketNature.id == nature_id).with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not nature:
        raise HTTPException(404, "Nature introuvable")
    nouv_sec = nature.signale_securite if signale_securite is None else bool(signale_securite)
    nouv_cor = nature.suivi_correctif if suivi_correctif is None else bool(suivi_correctif)
    if nouv_sec and nouv_cor:
        raise HTTPException(422, "Une nature ne peut pas cumuler signalement de sécurité et suivi de correctif")
    ancien_cor = nature.suivi_correctif
    if libelle is not None:
        nature.libelle = nettoyer_texte(libelle, 100, requis=True, champ="libelle")
    if signale_securite is not None:
        nature.signale_securite = bool(signale_securite)
    if suivi_correctif is not None:
        nature.suivi_correctif = bool(suivi_correctif)
    if actif is not None:
        nature.actif = actif
    if ordre is not None:
        nature.ordre = ordre
    session.add(nature)
    detail = f"suivi_correctif={ancien_cor}->{nature.suivi_correctif}" if ancien_cor != nature.suivi_correctif else None
    audit_scelle(session, actor, "ticket_nature_maj", target=nature.code, detail=detail)
    session.commit()
    session.refresh(nature)
    return nature


def prochaine_reference(session: Session, annee: int) -> str:
    """Genere TKT-AAAA-NNNN de facon atomique via verrou de ligne sur ticket_compteurs."""
    stmt_ins = (
        pg_insert(TicketCompteur)
        .values(annee=annee, dernier_numero=0)
        .on_conflict_do_nothing(index_elements=["annee"])
    )
    session.exec(stmt_ins)
    cpt = session.exec(
        select(TicketCompteur).where(TicketCompteur.annee == annee).with_for_update()
    ).one()
    cpt.dernier_numero += 1
    session.add(cpt)
    session.flush()
    return f"TKT-{annee}-{cpt.dernier_numero:04d}"


def _copier_materiel(ticket: Ticket, asset: Asset | None) -> None:
    if asset:
        ticket.materiel_type = (asset.type or "")[:100] or None
        ticket.materiel_marque = (asset.marque or "")[:100] or None
        ticket.materiel_modele = (asset.modele or "")[:100] or None
    else:
        ticket.materiel_type = None
        ticket.materiel_marque = None
        ticket.materiel_modele = None


def _valider_assigne(session: Session, account_id: int | None) -> Account | None:
    if account_id is None:
        return None
    acc = session.get(Account, account_id)
    if not acc or not acc.actif or acc.role != Role.informatique:
        raise HTTPException(422, "Le compte assigné doit être un compte informatique actif")
    return acc


def _actor_label(actor_account: Account | None, actor_name: str | None = None) -> str:
    if actor_name:
        return actor_name
    if actor_account is not None:
        return audit_actor(actor_account)
    return "systeme"


def verifier_materiel_salarie(
    session: Session,
    user_id: int | None,
    asset_id: int | None,
    *,
    materiel_hors_affectation: bool = False,
) -> bool:
    """Verifie la coherence salarie/materiel : refuse (409) si le materiel appartient a un autre salarie sans opt-in explicite.

    Retourne True si materiel_hors_affectation a ete effectivement utilise pour passer outre (a tracer en audit).
    """
    if user_id is None or asset_id is None:
        return False
    detenteur = detenteur_actuel_actif(session, asset_id)
    if detenteur is not None and detenteur != user_id:
        if not materiel_hors_affectation:
            raise HTTPException(
                409,
                "Ce matériel est actuellement affecté à un autre salarié. Cochez 'Autre matériel (hors affectation)' pour confirmer.",
            )
        return True
    return False


def auditer_materiel_hors_affectation(actor: str, reference: str, asset_id: int, user_id: int) -> None:
    """Trace l'utilisation explicite de materiel_hors_affectation avec uniquement des identifiants techniques."""
    audit(actor, "ticket_materiel_hors_affectation", target=reference, detail=f"asset_id={asset_id} user_id={user_id}")


class MaterielDisparu(HTTPException):
    """Materiel supprime avant d'avoir pu etre retenu ; /v1 le refuse comme un materiel inconnu."""

    def __init__(self):
        super().__init__(404, "Matériel introuvable")


def retenir_comptes(session: Session, *comptes_ids: int | None) -> None:
    """Comptes que le ticket va citer (auteur, assigne), en FOR KEY SHARE avant le materiel et le ticket (rang 4) : un clic de
    confirmation tient le compte de la personne puis demande ces lignes."""
    ids = sorted({i for i in comptes_ids if i is not None})
    if ids:
        session.exec(select(Account.id).where(Account.id.in_(ids)).order_by(Account.id)
                     .with_for_update(read=True, key_share=True)).all()


def retenir_materiel(session: Session, asset_id: int) -> Asset | None:
    """Materiel choisi pour un ticket, en FOR KEY SHARE AVANT la ligne du ticket (app/ordre_verrous.py) : une suppression le prend
    en premier. None s'il a ete supprime pendant l'attente."""
    return session.exec(select(Asset).where(Asset.id == asset_id).with_for_update(read=True, key_share=True)
                        .execution_options(populate_existing=True)).first()


def creer_ticket(
    session: Session,
    actor_account: Account | None,
    *,
    nature_code: str,
    titre: str,
    description: str | None = None,
    criticite: str = "moyenne",
    user_id: int | None = None,
    asset_id: int | None = None,
    assignment_id: int | None = None,
    assigne_a_account_id: int | None = None,
    canal: str = "it",
    demandeur_verifie: bool = True,
    signaler_securite: bool = False,
    materiel_hors_affectation: bool = False,
    entite_id_override: int | None = None,
    empreinte_campagne: str | None = None,
    suspicion_securite: str = "aucune",
    actor_name: str | None = None,
    commit: bool = True,
) -> Ticket:
    nature = session.exec(select(TicketNature).where(TicketNature.code == nature_code)).first()
    if not nature or not nature.actif or (canal == "portail" and est_nature_masquee_portail(nature)):
        raise HTTPException(422, "Nature de ticket inconnue ou inactive")
    if criticite not in CRITICITES:
        raise HTTPException(422, "Criticité invalide")
    if canal not in CANAUX:
        raise HTTPException(422, "Canal invalide")
    if suspicion_securite not in SUSPICIONS_SECURITE:
        raise HTTPException(422, "Suspicion de sécurité invalide")
    if suspicion_securite != "aucune" and canal != "email":
        raise HTTPException(422, "Une suspicion de sécurité n'est posée que par l'analyse d'un mail (canal email)")

    clean_titre = nettoyer_texte(titre, 200, requis=True, champ="titre")
    clean_desc = nettoyer_texte(description, 5000, requis=False, champ="description")

    # Salarie, comptes puis materiel (rangs 3, 4, 7) : l'INSERT prend ces lignes par ses cles etrangeres, trop tard apres le materiel.
    user = session.exec(select(User).where(User.id == user_id).with_for_update(read=True, key_share=True)
                        .execution_options(populate_existing=True)).first() if user_id is not None else None
    if user_id is not None and not user:
        raise HTTPException(404, "Salarié introuvable")
    retenir_comptes(session, actor_account.id if actor_account is not None else None, assigne_a_account_id)

    asset = retenir_materiel(session, asset_id) if asset_id is not None else None
    if asset_id is not None and not asset:
        raise MaterielDisparu()

    hors_affectation_utilise = verifier_materiel_salarie(
        session,
        user.id if user else None,
        asset.id if asset else None,
        materiel_hors_affectation=materiel_hors_affectation,
    )

    if assignment_id is not None and not session.get(Assignment, assignment_id):
        raise HTTPException(404, "Remise introuvable")

    _valider_assigne(session, assigne_a_account_id)

    # Entite figee a la creation : salarie, sinon materiel, sinon override explicite (API), sinon None (interne IT)
    entite_id = (user.entite_id if user and user.entite_id is not None else None)
    if entite_id is None and asset is not None:
        entite_id = asset.entite_id
    if entite_id is None and entite_id_override is not None:
        entite_id = entite_id_override

    now = utcnow()
    ref = prochaine_reference(session, now.year)
    niveau = "signale" if (signaler_securite or nature.signale_securite) else "aucun"

    ticket = Ticket(
        reference=ref,
        entite_id=entite_id,
        user_id=user.id if user else None,
        cree_par_account_id=actor_account.id if actor_account is not None else None,
        assigne_a_account_id=assigne_a_account_id,
        asset_id=asset.id if asset else None,
        assignment_id=assignment_id,
        nature_code=nature.code,
        criticite_demandeur=criticite,
        criticite=criticite,
        statut="nouveau",
        titre=clean_titre,
        description=clean_desc,
        canal=canal,
        demandeur_verifie=demandeur_verifie,
        niveau_securite=niveau,
        suspicion_securite="aucune" if niveau != "aucun" else suspicion_securite,  # deja qualifie : rien a verifier de plus
        empreinte_campagne=empreinte_campagne,
        cree_le=now,
        maj_le=now,
        maj_publique_le=now,
    )
    _copier_materiel(ticket, asset)
    session.add(ticket)
    session.flush()
    if niveau == "signale":
        est_dem = (actor_account is not None and actor_account.role == Role.demandeur) or canal == "email"
        session.add(TicketSecurityDetail(
            ticket_id=ticket.id,
            signale_le=now,
            signale_par="demandeur" if est_dem else "informatique",
        ))
    if nature.suivi_correctif:
        court = correctif_delai_court_jours(session)
        long_j = correctif_delai_long_jours(session)
        alerte = correctif_alerte_avant_jours(session)
        imp_init = "faible" if (criticite == "faible" and canal not in CANAUX_CRITICITE_NON_IT) else None
        session.add(TicketCorrectif(
            ticket_id=ticket.id,
            actif=True,
            importance_choisie=imp_init,
            delai_court_jours=court,
            delai_long_jours=long_j,
            alerte_avant_jours=alerte,
            echeance_le=calculer_echeance_correctif(ticket.cree_le, imp_init, court, long_j),
        ))
    webhooks.declarer(session, "ticket.cree", ticket.reference)
    if commit:
        session.commit()
        session.refresh(ticket)
        actor = _actor_label(actor_account, actor_name)
        audit(actor, "ticket_creation", target=ticket.reference, detail=f"nature={ticket.nature_code} criticite={ticket.criticite}")
        if hors_affectation_utilise and asset is not None and user is not None:
            auditer_materiel_hors_affectation(actor, ticket.reference, asset.id, user.id)
    else:
        session.flush()
    return ticket


def _sans_flush_anticipe(ecriture):
    """Une seule ecriture du ticket, a la fin : au second UPDATE d'une transaction, PostgreSQL reverrouille toutes ses cles
    etrangeres (salarie, materiel) apres le ticket, a l'inverse de l'ordre des verrous."""
    @wraps(ecriture)
    def enveloppe(session: Session, *args, **kwargs):
        with session.no_autoflush:
            return ecriture(session, *args, **kwargs)
    return enveloppe


@_sans_flush_anticipe
def modifier_ticket(
    session: Session,
    actor_account: Account | None,
    ticket_id: int,
    *,
    nature_code: str | None = None,
    criticite: str | None = None,
    importance_choisie_effacer: bool = False,
    assigne_a_account_id: int | None = None,
    assigne_fourni: bool = False,
    asset_id: int | None = None,
    asset_fourni: bool = False,
    assignment_id: int | None = None,
    assignment_fourni: bool = False,
    demandeur_verifie: bool | None = None,
    materiel_hors_affectation: bool = False,
    titre: str | None = None,
    titre_fourni: bool = False,
    actor_name: str | None = None,
    commit: bool = True,
    audit_out: dict[str, str] | None = None,
    flush: bool = True,
) -> Ticket:
    retenir_comptes(session, actor_account.id if actor_account is not None else None,
                    assigne_a_account_id if assigne_fourni else None)
    materiel = retenir_materiel(session, asset_id) if asset_fourni and asset_id is not None else None
    # Relu sous verrou : l'appelant l'a deja lu, il a pu etre clos ou anonymise pendant l'attente.
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()
                          .execution_options(populate_existing=True)).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    if ticket.statut in STATUTS_FINAUX:
        raise HTTPException(409, "Un ticket fermé ou annulé ne peut plus être modifié")
    suspicion_remplacee: str | None = None
    audit_importance: str | None = None
    now = utcnow()

    cor = session.get(TicketCorrectif, ticket.id)

    def _maj_importance_correctif(nouvelle_imp: str | None) -> str | None:
        if nouvelle_imp == cor.importance_choisie:
            return None
        ancienne_imp = cor.importance_choisie
        ancienne_ech = cor.echeance_le
        cor.importance_choisie = nouvelle_imp
        cor.echeance_le = calculer_echeance_correctif(
            ticket.cree_le, nouvelle_imp, cor.delai_court_jours, cor.delai_long_jours,
        )
        session.add(cor)
        lib_avant = _LIBELLES_IMPORTANCE.get(ancienne_imp, str(ancienne_imp))
        lib_apres = _LIBELLES_IMPORTANCE.get(nouvelle_imp, str(nouvelle_imp))
        prefixe_auteur = f" par {actor_name}" if (actor_account is None and actor_name) else ""
        session.add(TicketComment(
            ticket_id=ticket.id,
            auteur_account_id=actor_account.id if actor_account is not None else None,
            interne=True,
            contenu=(
                f"Importance modifiée{prefixe_auteur} ({lib_avant} -> {lib_apres}) : "
                f"échéance recalculée du {ancienne_ech.strftime('%d/%m/%Y')} "
                f"au {cor.echeance_le.strftime('%d/%m/%Y')}."
            ),
            cree_le=now,
        ))
        return (
            f"{ancienne_imp or 'non_renseignee'}->{nouvelle_imp or 'non_renseignee'} "
            f"echeance={ancienne_ech.isoformat()}->{cor.echeance_le.isoformat()}"
        )

    if nature_code is not None:
        nature = session.exec(select(TicketNature).where(TicketNature.code == nature_code)).first()
        if not nature or (not nature.actif and nature.code != ticket.nature_code):
            raise HTTPException(422, "Nature de ticket inconnue ou inactive")
        nature_change = nature.code != ticket.nature_code
        ticket.nature_code = nature.code
        if nature.signale_securite and ticket.niveau_securite == "aucun":
            ticket.niveau_securite = "signale"
            suspicion_remplacee = _remplacer_suspicion(ticket)
            if not session.get(TicketSecurityDetail, ticket.id):
                session.add(TicketSecurityDetail(
                    ticket_id=ticket.id, signale_le=now, signale_par="informatique",
                ))
        if nature_change:
            if nature.suivi_correctif:
                if cor is None:
                    court = correctif_delai_court_jours(session)
                    long_j = correctif_delai_long_jours(session)
                    alerte = correctif_alerte_avant_jours(session)
                    # L'importance choisie hors informatique (portail, email) ne compte pas : delai court tant qu'un technicien n'a pas choisi.
                    imp_init = "faible" if (ticket.criticite == "faible" and ticket.canal not in CANAUX_CRITICITE_NON_IT) else None
                    cor = TicketCorrectif(
                        ticket_id=ticket.id,
                        actif=True,
                        importance_choisie=imp_init,
                        delai_court_jours=court,
                        delai_long_jours=long_j,
                        alerte_avant_jours=alerte,
                        echeance_le=calculer_echeance_correctif(ticket.cree_le, imp_init, court, long_j),
                    )
                    session.add(cor)
                elif not cor.actif:
                    cor.actif = True
                    if ticket.statut == "resolu":
                        from . import correctifs_appareils
                        correctifs_appareils.refuser_restants(session, ticket.id, None)
                    if criticite is None and not importance_choisie_effacer:
                        if cor.importance_choisie is not None and cor.importance_choisie != ticket.criticite:
                            audit_importance = _maj_importance_correctif(ticket.criticite)
                    session.add(cor)
            elif cor is not None and cor.actif:
                cor.actif = False
                session.add(cor)

    if criticite is not None:
        if criticite not in CRITICITES:
            raise HTTPException(422, "Criticité invalide")
        ticket.criticite = criticite

    if (criticite is not None or importance_choisie_effacer) and cor is not None and cor.actif:
        nouvelle_imp = None if importance_choisie_effacer else criticite
        res_audit = _maj_importance_correctif(nouvelle_imp)
        if res_audit:
            audit_importance = res_audit

    if assigne_fourni:
        _valider_assigne(session, assigne_a_account_id)
        ticket.assigne_a_account_id = assigne_a_account_id

    hors_affectation_utilise = False
    if asset_fourni:
        if asset_id is None:
            ticket.asset_id = None
            _copier_materiel(ticket, None)
        else:
            if materiel is None:
                raise MaterielDisparu()
            hors_affectation_utilise = verifier_materiel_salarie(
                session,
                ticket.user_id,
                materiel.id,
                materiel_hors_affectation=materiel_hors_affectation,
            )
            ticket.asset_id = materiel.id
            _copier_materiel(ticket, materiel)

    if assignment_fourni:
        if assignment_id is not None and not session.get(Assignment, assignment_id):
            raise HTTPException(404, "Remise introuvable")
        ticket.assignment_id = assignment_id

    if demandeur_verifie is not None:
        ticket.demandeur_verifie = demandeur_verifie

    if titre_fourni:   # hors de TicketUpdate : seule l'application d'une proposition (et son retour) change un titre
        ticket.titre = titre

    ticket.maj_le = now
    ticket.maj_publique_le = now
    session.add(ticket)
    if commit:
        actor = _actor_label(actor_account, actor_name)
        if suspicion_remplacee:
            sceller(session, [trace_suspicion_effacee(actor, ticket.reference, suspicion_remplacee, ticket.suspicion_securite)])
        session.commit()
        session.refresh(ticket)
        audit(actor, "ticket_maj", target=ticket.reference)
        if audit_importance:
            audit(actor, "ticket_correctif_importance", target=ticket.reference, detail=audit_importance)
        if hors_affectation_utilise and ticket.asset_id is not None and ticket.user_id is not None:
            auditer_materiel_hors_affectation(actor, ticket.reference, ticket.asset_id, ticket.user_id)
    else:
        if flush:
            session.flush()
        if audit_out is not None and audit_importance:
            audit_out["ticket_correctif_importance"] = audit_importance
    return ticket


def _effets_transition(ticket: Ticket, actor_account: Account | None, ancien: str, nouveau: str, now) -> None:
    if ancien == "nouveau" and nouveau == "en_cours":
        if ticket.premiere_reponse_le is None:
            ticket.premiere_reponse_le = now
        if ticket.assigne_a_account_id is None and actor_account is not None and actor_account.role == Role.informatique:
            ticket.assigne_a_account_id = actor_account.id
    elif ancien == "nouveau" and nouveau == "annule":
        ticket.ferme_le = now
    elif ancien == "en_cours" and nouveau == "en_attente":
        ticket.en_attente_depuis = now
    elif ancien == "en_attente" and nouveau == "en_cours":
        if ticket.en_attente_depuis is not None:
            delta = max(0, int((now - ticket.en_attente_depuis).total_seconds()))
            ticket.duree_attente_sec += delta
            ticket.en_attente_depuis = None
    elif ancien == "en_cours" and nouveau == "resolu":
        ticket.resolu_le = now
    elif ancien == "resolu" and nouveau == "en_cours":
        ticket.nb_reouvertures += 1
        ticket.resolu_le = None
    elif ancien == "resolu" and nouveau == "ferme":
        ticket.ferme_le = now


def changer_statut(
    session: Session,
    actor_account: Account | None,
    ticket_id: int,
    nouveau_statut: str,
    *,
    demandeur_user_id: int | None = None,
    actor_name: str | None = None,
    scope_appareils: Scope | None = None,
    directement: bool = False,
    commit: bool = True,
) -> Ticket:
    """scope_appareils : portee de qui peut lire la liste des appareils, pour dire combien restent a traiter.
    directement : enchaine la prise en charge quand le nouveau statut l'exige, en une seule ecriture.
    commit=False : ni validation, ni ecriture, ni trace ; l'appelant s'en charge."""
    if nouveau_statut not in STATUTS:
        raise HTTPException(422, "Statut invalide")
    retenir_comptes(session, actor_account.id if actor_account is not None else None)
    stmt = select(Ticket).where(Ticket.id == ticket_id)
    if demandeur_user_id is not None:
        stmt = stmt.where(Ticket.user_id == demandeur_user_id)
    ticket = session.exec(stmt.with_for_update()).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")

    ancien = ticket.statut
    table = TRANSITIONS_DEMANDEUR if demandeur_user_id is not None else TRANSITIONS_IT
    chemin = [ancien, nouveau_statut]
    if directement and nouveau_statut not in table.get(ancien, set()) and "en_cours" in table.get(ancien, set()):
        chemin.insert(1, "en_cours")
    if chemin[-1] not in table.get(chemin[-2], set()):
        raise HTTPException(409, f"Transition interdite : {ancien} -> {nouveau_statut}")

    if nouveau_statut in ("ferme", "annule") and ticket.niveau_securite == "signale":
        raise HTTPException(409, "Clôture ou annulation refusée : le signalement de sécurité doit être qualifié avant")
    if nouveau_statut in ("ferme", "annule") and ticket.niveau_securite == "incident":
        sec = session.get(TicketSecurityDetail, ticket.id)
        if sec and sec.violation_donnees_potentielle and sec.notification_cnil_requise in (None, "a_evaluer"):
            raise HTTPException(409, "Clôture refusée : évaluez d'abord l'obligation de notification CNIL (oui ou non)")
    if nouveau_statut == "resolu":
        from . import correctifs_appareils   # importe ce module : import differe
        correctifs_appareils.refuser_resolution(session, ticket.id, scope_appareils)

    now = utcnow()
    for avant, apres in zip(chemin, chemin[1:]):
        _effets_transition(ticket, actor_account, avant, apres, now)

    ticket.statut = nouveau_statut
    if nouveau_statut in ("resolu", "ferme", "annule"):
        ticket.empreinte_campagne = None  # un parent resolu n'accueille plus de mail : l'empreinte ne sert plus
    ticket.maj_le = now
    ticket.maj_publique_le = now
    session.add(ticket)
    webhooks.declarer(session, "ticket.clos" if nouveau_statut in STATUTS_FINAUX else "ticket.statut_modifie", ticket.reference)
    if not commit:
        return ticket
    session.commit()
    session.refresh(ticket)
    audit(_actor_label(actor_account, actor_name), "ticket_statut", target=ticket.reference, detail=f"{ancien}->{nouveau_statut}")
    return ticket


def ajouter_commentaire(
    session: Session,
    actor_account: Account | None,
    ticket_id: int,
    *,
    contenu: str,
    interne: bool = False,
    demandeur_user_id: int | None = None,
    actor_name: str | None = None,
    compter_premiere_reponse: bool = False,
    reprendre_si_en_attente: bool = False,
    commit: bool = True,
) -> tuple[Ticket, TicketComment]:
    """commit=False : ni validation, ni trace ; l'appelant s'en charge."""
    if demandeur_user_id is not None and interne:
        raise HTTPException(403, "Notes internes réservées à l'informatique")
    retenir_comptes(session, actor_account.id if actor_account is not None else None)
    stmt = select(Ticket).where(Ticket.id == ticket_id)
    if demandeur_user_id is not None:
        stmt = stmt.where(Ticket.user_id == demandeur_user_id)
    ticket = session.exec(stmt.with_for_update()).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    if ticket.statut in STATUTS_FINAUX:
        raise HTTPException(409, "Impossible de commenter un ticket fermé ou annulé")

    clean = nettoyer_texte(contenu, 4000, requis=True, champ="contenu")
    now = utcnow()
    comment = TicketComment(
        ticket_id=ticket.id,
        auteur_account_id=actor_account.id if actor_account is not None else None,
        interne=bool(interne),
        contenu=clean,
        cree_le=now,
    )
    ticket.maj_le = now
    if not interne:
        ticket.maj_publique_le = now
        est_it = (actor_account is not None and actor_account.role == Role.informatique) or compter_premiere_reponse
        if ticket.premiere_reponse_le is None and est_it:
            ticket.premiere_reponse_le = now
        # Reprise automatique lorsqu'un demandeur repond a un ticket en_attente
        if (demandeur_user_id is not None or reprendre_si_en_attente) and ticket.statut == "en_attente":
            if ticket.en_attente_depuis is not None:
                ticket.duree_attente_sec += max(0, int((now - ticket.en_attente_depuis).total_seconds()))
                ticket.en_attente_depuis = None
            ticket.statut = "en_cours"
            webhooks.declarer(session, "ticket.statut_modifie", ticket.reference)

    session.add(comment)
    session.add(ticket)
    if not commit:
        return ticket, comment
    session.commit()
    session.refresh(comment)
    session.refresh(ticket)
    audit(_actor_label(actor_account, actor_name), "ticket_commentaire", target=ticket.reference, detail="interne" if interne else "public")
    return ticket, comment


# --- Dossier d'investigation securite (lot G2, IT uniquement) ---

def _remplacer_suspicion(ticket: Ticket) -> str | None:
    """Une decision humaine de securite (qualification, ou passage en « signale » par une modification) remplace la suspicion
    automatique par « aucune ». Rend la suspicion remplacee, ou None s'il n'y en avait pas, pour que l'appelant la trace."""
    ancienne = ticket.suspicion_securite
    ticket.suspicion_securite = "aucune"
    return ancienne if ancienne != "aucune" else None


def detail_creation(canal: str, nature_code: str, suspicion_stockee: str, suspicion_annoncee: str) -> str:
    """Detail de l'entree d'audit ticket_creation (voie /v1) : codes et categorie, jamais d'adresse ni d'objet.
    Un ticket deja qualifie ne stocke pas la suspicion du mail : elle est notee ici (suspicion_annoncee) pour ne pas disparaitre."""
    detail = f"canal={canal} nature={nature_code}"
    if suspicion_stockee != "aucune":
        return f"{detail} suspicion={suspicion_stockee}"
    if suspicion_annoncee != "aucune":
        return f"{detail} suspicion_annoncee={suspicion_annoncee}"
    return detail


def detail_suspicion_effacee(ancienne: str, nouvelle: str) -> str:
    """Detail de l'entree d'audit d'une suspicion effacee : deux categories, jamais d'adresse ni d'objet (aussi utilise par la migration 0044)."""
    return f"suspicion={ancienne}->{nouvelle}"


def trace_suspicion_effacee(actor: str, reference: str, ancienne: str, nouvelle: str) -> dict:
    return trace(actor, "ticket_suspicion_effacee", target=reference, detail=detail_suspicion_effacee(ancienne, nouvelle))


def changer_niveau_securite(
    session: Session,
    actor_account: Account | None,
    ticket_id: int,
    nouveau_niveau: str,
    *,
    sous_categorie: str | None = None,
    actor_name: str | None = None,
    commit: bool = True,
    ecrire_audit: bool = True,
    verifier_auteur: Callable[[], object] | None = None,
) -> tuple[Ticket, TicketSecurityDetail]:
    if nouveau_niveau not in NIVEAUX_SECURITE:
        raise HTTPException(422, "Niveau de sécurité invalide")
    if sous_categorie is not None and sous_categorie not in SOUS_CATEGORIES_SECURITE:
        raise HTTPException(422, "Sous-catégorie sécurité invalide")

    retenir_comptes(session, actor_account.id if actor_account is not None else None)
    if verifier_auteur is not None:   # le compte a pu etre desactive ou retrograde pendant l'attente
        session.expire_all()
        verifier_auteur()
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    if ticket.statut in STATUTS_FINAUX:
        raise HTTPException(409, "Impossible de modifier la sécurité d'un ticket fermé ou annulé")

    ancien = ticket.niveau_securite
    if nouveau_niveau == "aucun":
        raise HTTPException(409, "Un signalement de sécurité ne peut pas revenir à 'aucun' : classez-le 'sans_suite'")
    if nouveau_niveau not in TRANSITIONS_SECURITE.get(ancien, set()):
        raise HTTPException(409, f"Transition sécurité interdite : {ancien} -> {nouveau_niveau}")

    sec = session.get(TicketSecurityDetail, ticket.id)
    now = utcnow()
    if ancien == "incident" and nouveau_niveau in ("sans_suite", "signale"):
        if sec and sec.violation_donnees_potentielle:
            raise HTTPException(
                409,
                "Rétrogradation refusée tant que la violation potentielle de données est cochée : décochez-la d'abord",
            )

    if not sec:
        sec = TicketSecurityDetail(
            ticket_id=ticket.id,
            signale_le=now,
            signale_par="informatique",
        )
    if ancien == "incident" and nouveau_niveau in ("sans_suite", "signale"):
        sec.nb_retrogradations = (sec.nb_retrogradations or 0) + 1

    actor_id = actor_account.id if actor_account is not None else None
    if nouveau_niveau in ("incident", "sans_suite"):
        sec.qualifie_le = now
        sec.qualifie_par_account_id = actor_id
        if sec.qualification_sec is None and sec.signale_le:
            sec.qualification_sec = max(0, int((now - sec.signale_le).total_seconds()))
    if nouveau_niveau == "incident":
        sec.escalade_le = now
        sec.escalade_par_account_id = actor_id
    if sous_categorie is not None:
        sec.sous_categorie = sous_categorie

    ticket.niveau_securite = nouveau_niveau
    suspicion_remplacee = _remplacer_suspicion(ticket)  # la qualification (meme sans suite) remplace la suspicion
    ticket.maj_le = now
    if ancien == "aucun":
        ticket.maj_publique_le = now
    session.add(sec)
    session.add(ticket)
    if nouveau_niveau in ("signale", "incident"):
        from . import confirmations   # importe ce module : import differe
        confirmations.annuler_suivi_pour_ticket(session, ticket.reference)
    if ecrire_audit:
        acteur = _actor_label(actor_account, actor_name)
        entrees = [trace(acteur, "ticket_securite_niveau", target=ticket.reference, detail=f"{ancien}->{nouveau_niveau}")]
        if suspicion_remplacee:
            entrees.append(trace_suspicion_effacee(acteur, ticket.reference, suspicion_remplacee, ticket.suspicion_securite))
        if commit:
            sceller(session, entrees)
        else:
            for entree in entrees:
                ecrire_dans_session(session, **entree)
    if commit:
        session.commit()
        session.refresh(ticket)
        session.refresh(sec)
    else:
        session.flush()
    return ticket, sec


def effacer_suspicion_securite(
    session: Session, actor_account: Account, ticket_id: int, *, ecrire_audit: bool = True, commit: bool = True,
) -> tuple[Ticket, str]:
    """Ecarte la suspicion de securite d'un ticket (informatique seulement : l'appelant porte la garde de role) : elle passe a
    « ecartee », que les mails suivants de la meme campagne ne remplacent pas. Sans effet, sans erreur, s'il n'y a pas de suspicion
    active (aucune ou deja ecartee). Ne change ni le niveau de securite, ni le statut, ni la date de mise a jour publique.
    commit=False : l'appelant (carte d'un assistant) valide lui-meme la transaction et ecrit la trace.
    Renvoie (ticket, suspicion effacee ; l'etat courant s'il n'y avait rien a effacer)."""
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    ancienne = ticket.suspicion_securite
    if ancienne == "aucune" or ancienne not in SUSPICIONS_SECURITE:  # rien d'actif : aucune ou deja ecartee
        return ticket, ancienne
    ticket.suspicion_securite = SUSPICION_ECARTEE
    ticket.maj_le = utcnow()
    session.add(ticket)
    if ecrire_audit:
        sceller(session, [trace_suspicion_effacee(_actor_label(actor_account, None), ticket.reference, ancienne, SUSPICION_ECARTEE)])
    if commit:
        session.commit()
        session.refresh(ticket)
    else:
        session.flush()
    return ticket, ancienne


def _to_utc_naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def modifier_dossier_securite(
    session: Session,
    actor_account: Account | None,
    ticket_id: int,
    *,
    fields_set: set[str],
    sous_categorie: str | None = None,
    violation_donnees_potentielle: bool | None = None,
    date_decouverte_violation: datetime | None = None,
    notification_dpo_le: datetime | None = None,
    notification_cnil_requise: str | None = None,
    confine_le: datetime | None = None,
    cause_racine: str | None = None,
    actions_correctives: str | None = None,
    actor_name: str | None = None,
    commit: bool = True,
    ecrire_audit: bool = True,
) -> TicketSecurityDetail:
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    if ticket.statut in STATUTS_FINAUX:
        raise HTTPException(409, "Impossible de modifier le dossier sécurité d'un ticket fermé ou annulé")
    sec = session.get(TicketSecurityDetail, ticket.id)
    if not sec:
        raise HTTPException(404, "Aucun dossier de sécurité sur ce ticket")

    if "sous_categorie" in fields_set:
        if sous_categorie is not None and sous_categorie not in SOUS_CATEGORIES_SECURITE:
            raise HTTPException(422, "Sous-catégorie sécurité invalide")
        sec.sous_categorie = sous_categorie

    if "notification_cnil_requise" in fields_set:
        if notification_cnil_requise is not None and notification_cnil_requise not in CNIL_STATUTS:
            raise HTTPException(422, "Statut notification CNIL invalide (a_evaluer, oui ou non)")
        sec.notification_cnil_requise = notification_cnil_requise

    if "date_decouverte_violation" in fields_set:
        sec.date_decouverte_violation = _to_utc_naive(date_decouverte_violation)
    if "notification_dpo_le" in fields_set:
        sec.notification_dpo_le = _to_utc_naive(notification_dpo_le)
    if "confine_le" in fields_set:
        sec.confine_le = _to_utc_naive(confine_le)

    if "violation_donnees_potentielle" in fields_set and violation_donnees_potentielle is not None:
        if violation_donnees_potentielle and ticket.niveau_securite != "incident":
            raise HTTPException(409, "Une violation potentielle de données ne peut être déclarée que sur un incident confirmé")
        sec.violation_donnees_potentielle = violation_donnees_potentielle
        if violation_donnees_potentielle and sec.notification_cnil_requise is None:
            sec.notification_cnil_requise = "a_evaluer"

    if sec.violation_donnees_potentielle and sec.date_decouverte_violation is None:
        raise HTTPException(422, "date_decouverte_violation est obligatoire quand une violation potentielle est cochée")

    if "cause_racine" in fields_set:
        sec.cause_racine = nettoyer_texte(cause_racine, 3000, requis=False, champ="cause_racine")
    if "actions_correctives" in fields_set:
        sec.actions_correctives = nettoyer_texte(actions_correctives, 3000, requis=False, champ="actions_correctives")

    ticket.maj_le = utcnow()
    session.add(sec)
    session.add(ticket)
    if ecrire_audit:
        entree = trace(_actor_label(actor_account, actor_name), "ticket_securite_maj", target=ticket.reference,
                       detail=f"violation={sec.violation_donnees_potentielle}")
        if commit:
            sceller(session, [entree])
        else:
            ecrire_dans_session(session, **entree)
    if commit:
        session.commit()
        session.refresh(sec)
    else:
        session.flush()
    return sec


def comptes_it_actifs(session: Session) -> list[str]:
    """Adresses e-mail des comptes informatiques actifs (hors donnees sensibles)."""
    rows = session.exec(
        select(Account).where(Account.role == Role.informatique, Account.actif == True)  # noqa: E712
    ).all()
    return sorted({a.email.strip() for a in rows if a.email and "@" in a.email})


def evenement_montee_securite(niveau_avant: str | None, niveau_apres: str) -> str | None:
    """Libelle de l'alerte securite a la montee du niveau (aucun -> signale ou incident, signale ou sans_suite -> incident) ;
    None pour une retrogradation ou un niveau inchange : l'ecran et l'API /v1 alertent sur les memes transitions."""
    if niveau_apres == "incident" and niveau_avant != "incident":
        return EVT_INCIDENT
    if niveau_apres == "signale" and niveau_avant == "aucun":
        return EVT_SIGNALE
    return None


def destinataires_alerte_securite(session: Session) -> list[str]:
    """Destinataires des alertes securite (dedie, pour pouvoir evoluer vers une liste specifique)."""
    return comptes_it_actifs(session)


def destinataires_reponse_salarie(session: Session, ticket: Ticket) -> list[str]:
    """Destinataires IT a notifier lors d'une reponse salarie.

    Si le ticket est assigne a un compte informatique actif muni d'une adresse e-mail, seul ce compte est notifie.
    Sinon (ticket non assigne, ou assigne inactif / sans e-mail / non informatique), tous les comptes informatique actifs sont notifies.
    """
    if ticket.assigne_a_account_id:
        ass = session.get(Account, ticket.assigne_a_account_id)
        if ass and ass.actif and ass.role == Role.informatique and ass.email and "@" in ass.email:
            return [ass.email.strip()]
    return comptes_it_actifs(session)


def notifier_it_en_fond(
    ticket_id: int, reference: str, criticite: str, evenement: str, destinataires: list[str],
    *, categorie: str = anti_flood.BRUIT_IT, regroupement: str | None = None,
) -> None:
    for dest in destinataires:
        envoyer_notification_ticket(
            ticket_id, reference, criticite, evenement, dest, est_it=True, categorie=categorie, regroupement=regroupement,
        )


def categorie_alerte_securite(evenement: str) -> str:
    """Quota d'une alerte securite : incident confirme d'un cote, signalements (tout le reste) de l'autre."""
    return anti_flood.INCIDENT if evenement == EVT_INCIDENT else anti_flood.SIGNALE


def alerter_securite_en_fond(
    ticket_id: int, reference: str, criticite: str, evenement: str, destinataires: list[str],
    *, regroupement: str | None = None,
) -> None:
    """Alerte securite vers l'informatique, sur un quota reserve (jamais le seau du bruit courant).

    `regroupement` : identifiant opaque de la campagne qualifiee a laquelle appartient le ticket (lot de regroupement de
    campagne) ; absent, une alerte part par ticket, dans la limite du quota de sa categorie."""
    notifier_it_en_fond(
        ticket_id, reference, criticite, evenement, destinataires,
        categorie=categorie_alerte_securite(evenement), regroupement=regroupement,
    )


def calculer_mtta_sec(ticket: Ticket) -> int | None:
    if ticket.mtta_sec is not None:
        return ticket.mtta_sec
    if ticket.premiere_reponse_le and ticket.cree_le:
        return max(0, int((ticket.premiere_reponse_le - ticket.cree_le).total_seconds()))
    return None


def calculer_mttr_sec(ticket: Ticket) -> int | None:
    if ticket.mttr_sec is not None:
        return ticket.mttr_sec
    if ticket.resolu_le and ticket.cree_le:
        brut = int((ticket.resolu_le - ticket.cree_le).total_seconds())
        return max(0, brut - (ticket.duree_attente_sec or 0))
    return None


def cloturer_tickets_resolus_echus(session: Session, now: datetime | None = None) -> int:
    """Cloture automatiquement les tickets resolus depuis plus longtemps que le delai configure.

    Exception securite : aucun ticket de niveau 'signale' ou 'incident' n'est clos automatiquement.
    """
    delai = cloture_auto_jours(session)
    if delai <= 0:
        return 0
    now = now or utcnow()
    limite = now - timedelta(days=delai)
    rows = session.exec(
        select(Ticket).where(
            Ticket.statut == "resolu",
            Ticket.anonymise_le == None,  # noqa: E711
            Ticket.resolu_le != None,  # noqa: E711
            Ticket.resolu_le <= limite,
            Ticket.niveau_securite.notin_(("signale", "incident")),
        ).order_by(Ticket.id).with_for_update()
    ).all()
    count = 0
    for ticket in rows:
        ticket.statut = "ferme"
        ticket.empreinte_campagne = None  # defense en profondeur : deja effacee a la resolution
        ticket.ferme_le = now
        ticket.maj_le = now
        ticket.maj_publique_le = now
        session.add(ticket)
        webhooks.declarer(session, "ticket.clos", ticket.reference)
        count += 1
    if count:
        session.commit()
        audit("systeme", "tickets_cloture_auto", detail=f"{count} ticket(s)")
    return count


# --- Notifications e-mail immediates (sans texte libre, anti-rafale) ---

def _base_url() -> str:
    return (mailer.public_url() or "").strip().rstrip("/")


_CLES_CRITICITE = {
    "faible": "mails_exploitation.ticket.criticite.faible",
    "moyenne": "mails_exploitation.ticket.criticite.moyenne",
    "haute": "mails_exploitation.ticket.criticite.haute",
    "critique": "mails_exploitation.ticket.criticite.critique",
}
_CLES_EVENEMENT = {
    "Ticket créé": "mails_exploitation.ticket.evt.cree",
    "Ticket résolu": "mails_exploitation.ticket.evt.resolu",
    "Nouvelle réponse de l'informatique": "mails_exploitation.ticket.evt.reponse_it",
    "Nouvelle réponse du salarié": "mails_exploitation.ticket.evt.reponse_salarie",
    "Ticket ouvert par l'informatique": "mails_exploitation.ticket.evt.ouvert_it",
    EVT_SIGNALE: "mails_exploitation.ticket.evt.securite_signale",
    EVT_INCIDENT: "mails_exploitation.ticket.evt.incident_confirme",
    "Signalement sécurité": "mails_exploitation.ticket.evt.signalement_securite",
    "Signalement sécurité (API)": "mails_exploitation.ticket.evt.signalement_securite_api",
}


def avis_resolution(session: Session, ticket: Ticket):
    """Envoi a programmer quand le ticket vient d'etre resolu, ou None. Lu avant tout commit si l'appelant en fait un."""
    if ticket.statut != "resolu" or not ticket.user_id:
        return None
    user = session.get(User, ticket.user_id)
    if not user or not user.email:
        return None
    sensible = ticket.niveau_securite in ("signale", "incident")
    return partial(
        envoyer_notification_ticket, ticket.id, ticket.reference, ticket.criticite, "Ticket résolu", user.email,
        cloture_jours=None if sensible else cloture_auto_jours(session),
    )


def envoyer_notification_ticket(
    ticket_id: int,
    reference: str,
    criticite: str,
    evenement: str,
    destinataire: str,
    *,
    est_it: bool = False,
    cloture_jours: int | None = None,
    categorie: str | None = None,
    regroupement: str | None = None,
) -> bool:
    """Envoie un e-mail sobre (reference, evenement, criticite, lien) sans aucun texte libre.

    `categorie` (anti_flood) choisit le quota : par defaut bruit informatique (est_it) ou e-mail salarie. `regroupement` est
    l'identifiant opaque d'une campagne qualifiee : une seule alerte par campagne, destinataire et categorie."""
    dest = (destinataire or "").strip()
    if not dest or "@" not in dest:
        return False

    try:
        # Tache de fond : la requete tient encore sa connexion. Lecture courte sur le pool annexe, envoi SMTP sans connexion.
        with Session(engine_annexe) as session:
            cfg = mailer.load_config(session)
            langue = langue_instance(session) if hasattr(session, "get") else LANGUE_DEFAUT
        if not cfg.actif or not cfg.pret:
            return False
        categorie = categorie or (anti_flood.BRUIT_IT if est_it else anti_flood.SALARIE)
        if not anti_flood.autoriser_notification(ticket_id, dest, categorie, regroupement=regroupement):
            return False

        base = _base_url()
        lien = f"{base}/tickets/{ticket_id}" if base else f"/tickets/{ticket_id}"
        cle_evt = _CLES_EVENEMENT.get(evenement)
        evt_tr = tr(cle_evt, langue) if cle_evt else evenement
        cle_crit = _CLES_CRITICITE.get(criticite)
        crit_tr = tr(cle_crit, langue) if cle_crit else criticite
        subject = tr("mails_exploitation.ticket.sujet", langue, reference=reference, evenement=evt_tr)
        lignes = [
            tr("mails_exploitation.ticket.reference", langue, reference=reference),
            tr("mails_exploitation.ticket.evenement", langue, evenement=evt_tr),
            tr("mails_exploitation.ticket.criticite", langue, criticite=crit_tr),
            tr("mails_exploitation.ticket.consulter", langue, lien=lien),
        ]
        if cloture_jours and cloture_jours > 0:
            lignes.append(trn("mails_exploitation.ticket.cloture", cloture_jours, langue))
        lignes.append("")
        lignes.append(tr("mails_exploitation.ticket.pied", langue))
        body = "\n".join(lignes)
        mailer.send(cfg, [dest], subject, body)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("Notification ticket %s non envoyee : %s", reference, type(exc).__name__)
        audit("systeme", "ticket_mail_echec", target=reference, detail=type(exc).__name__)
        return False


# --- Purge RGPD (livree des G1) ---

def _debut_mois(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def anonymiser_ticket(session: Session, ticket: Ticket, now: datetime | None = None) -> bool:
    """Anonymise un ticket, supprime ses commentaires et planifie la quarantaine de ses pieces jointes.

    Idempotent : renvoie False si le ticket est deja anonymise.
    """
    if ticket.anonymise_le is not None:
        return False
    from . import (
        attachments as att_svc,
        confirmations,
        correctifs_appareils,
        fuites_fournisseurs_tickets,
        integration as integ_svc,
        purge as purge_svc,
    )

    echeance = jour_local(now) + timedelta(days=purge_svc.delai_grace(session))
    now = now or utcnow()
    confirmations.annuler_pour_ticket(session, ticket.reference)
    att_svc.planifier_purge_attachments(session, "ticket", ticket.id, echeance)
    integ_svc.retirer_liens(session, "ticket", ticket.id)
    fuites_fournisseurs_tickets.anonymiser_actions_ticket(session, ticket.id, _debut_mois)

    for comment in session.exec(select(TicketComment).where(TicketComment.ticket_id == ticket.id)).all():
        session.delete(comment)
    for mail in session.exec(select(TicketMailRegroupe).where(TicketMailRegroupe.ticket_id == ticket.id)).all():
        session.delete(mail)
    proposition = session.get(TicketPropositionIA, ticket.id)   # titre propose et ancien titre viennent d'un mail
    if proposition:
        session.delete(proposition)
    ticket.empreinte_campagne = None
    ticket.suspicion_securite = "aucune"

    sec = session.get(TicketSecurityDetail, ticket.id)
    if sec:
        if sec.qualification_sec is None and sec.qualifie_le and sec.signale_le:
            sec.qualification_sec = max(0, int((sec.qualifie_le - sec.signale_le).total_seconds()))
        sec.qualifie_par_account_id = None
        sec.escalade_par_account_id = None
        if not sec.violation_donnees_potentielle:
            sec.cause_racine = None
            sec.actions_correctives = None
            sec.signale_le = _debut_mois(sec.signale_le)
            sec.qualifie_le = _debut_mois(sec.qualifie_le)
            sec.escalade_le = _debut_mois(sec.escalade_le)
            sec.confine_le = _debut_mois(sec.confine_le)
            sec.date_decouverte_violation = _debut_mois(sec.date_decouverte_violation)
            sec.notification_dpo_le = _debut_mois(sec.notification_dpo_le)
        session.add(sec)

    cor = session.get(TicketCorrectif, ticket.id)
    if cor:   # fiche effacee meme sortie du suivi ; echeance au mois : au jour pres elle redonnerait la date d'ouverture
        cor.lien = cor.titre = cor.analyse = cor.contournement = cor.correctif_disponible = None
        cor.applicabilite = "a_analyser"
        cor.reference_certfr = cor.avis_copie = cor.avis_copie_le = cor.exploitation = None
        correctifs_appareils.anonymiser(session, cor)   # avant l'arrondi : « a temps » se juge sur l'echeance exacte
        cor.echeance_le = cor.echeance_le.replace(day=1)
        session.add(cor)

    if ticket.statut not in STATUTS_FINAUX:
        if ticket.en_attente_depuis is not None:
            ticket.duree_attente_sec += max(0, int((now - ticket.en_attente_depuis).total_seconds()))
            ticket.en_attente_depuis = None
        ticket.statut = "ferme"
        ticket.ferme_le = now

    ticket.mtta_sec = calculer_mtta_sec(ticket)
    ticket.mttr_sec = calculer_mttr_sec(ticket)

    ticket.user_id = None
    ticket.cree_par_account_id = None
    ticket.assigne_a_account_id = None
    ticket.asset_id = None
    ticket.assignment_id = None
    ticket.titre = None
    ticket.description = None
    ticket.reference = f"ANON-{ticket.id}"

    ticket.cree_le = _debut_mois(ticket.cree_le)
    ticket.premiere_reponse_le = _debut_mois(ticket.premiere_reponse_le)
    ticket.en_attente_depuis = None
    ticket.resolu_le = _debut_mois(ticket.resolu_le)
    ticket.ferme_le = _debut_mois(ticket.ferme_le)
    ticket.maj_le = _debut_mois(now)
    ticket.maj_publique_le = _debut_mois(now)
    ticket.anonymise_le = now
    session.add(ticket)
    return True


def purger_tickets_salarie(session: Session, user_id: int, now: datetime | None = None) -> int:
    """Anonymise tous les tickets (ouverts ou clos) d'un salarie avant sa suppression."""
    now = now or utcnow()
    rows = session.exec(
        select(Ticket).where(
            Ticket.user_id == user_id,
            Ticket.anonymise_le == None,  # noqa: E711
        ).order_by(Ticket.id).with_for_update()
    ).all()
    count = 0
    for ticket in rows:
        if anonymiser_ticket(session, ticket, now):
            count += 1
    return count


def candidats_tickets_clos(session: Session, today: date | None = None) -> list[Ticket]:
    """Tickets clos/annules non anonymises dont ferme_le + retention_tickets_clos_mois <= today."""
    from .purge import add_months

    today = today or jour_local()
    retention = retention_tickets_clos_mois(session)
    rows = session.exec(
        select(Ticket).where(
            Ticket.statut.in_(STATUTS_FINAUX),
            Ticket.anonymise_le == None,  # noqa: E711
            Ticket.ferme_le != None,  # noqa: E711
        ).order_by(Ticket.ferme_le, Ticket.id)
    ).all()
    return [t for t in rows if t.ferme_le and add_months(heure_locale(t.ferme_le).date(), retention) <= today]


def purger_violations_echues(
    session: Session,
    actor: str,
    today: date | None = None,
    *,
    commit: bool = True,
    verrouilles: set[int] | None = None,
) -> int:
    """Efface cause_racine/actions_correctives et ramene les dates au mois sur les dossiers violation echus."""
    from .purge import add_months

    today = today or jour_local()
    retention = retention_violations_mois(session)
    if verrouilles is None:
        dossiers = select(TicketSecurityDetail.ticket_id).where(
            TicketSecurityDetail.violation_donnees_potentielle == True,  # noqa: E712
        )
        ids = set(session.exec(
            select(Ticket.id)
            .where(Ticket.anonymise_le != None, Ticket.id.in_(dossiers))  # noqa: E711
            .order_by(Ticket.id)
            .with_for_update()
        ).all())
    else:
        ids = verrouilles
    if not ids:
        return 0
    rows = session.exec(
        select(TicketSecurityDetail)
        .join(Ticket, Ticket.id == TicketSecurityDetail.ticket_id)
        .where(
            Ticket.anonymise_le != None,  # noqa: E711
            TicketSecurityDetail.ticket_id.in_(ids),
            TicketSecurityDetail.violation_donnees_potentielle == True,  # noqa: E712
        )
        .order_by(TicketSecurityDetail.ticket_id)
        .execution_options(populate_existing=True)
    ).all()
    count = 0
    for sec in rows:
        dates_sec = (
            sec.signale_le, sec.qualifie_le, sec.escalade_le,
            sec.confine_le, sec.date_decouverte_violation, sec.notification_dpo_le,
        )
        deja_arrondies = all(dt is None or dt == _debut_mois(dt) for dt in dates_sec)
        if sec.cause_racine is None and sec.actions_correctives is None and deja_arrondies:
            continue
        ref_dt = sec.date_decouverte_violation or sec.signale_le
        if ref_dt and add_months(heure_locale(ref_dt).date(), retention) <= today:
            sec.cause_racine = None
            sec.actions_correctives = None
            sec.signale_le = _debut_mois(sec.signale_le)
            sec.qualifie_le = _debut_mois(sec.qualifie_le)
            sec.escalade_le = _debut_mois(sec.escalade_le)
            sec.confine_le = _debut_mois(sec.confine_le)
            sec.date_decouverte_violation = _debut_mois(sec.date_decouverte_violation)
            sec.notification_dpo_le = _debut_mois(sec.notification_dpo_le)
            session.add(sec)
            count += 1
    if count and commit:
        audit_scelle(session, actor, "rgpd_purge_violations", detail=f"{count} dossier(s) violation purges")
        session.commit()
    return count


def purger_tickets_clos(
    session: Session,
    actor: str,
    ids: list[int] | None = None,
    today: date | None = None,
) -> int:
    """Anonymise les tickets clos eligibles (ids=None : tous les eligibles ; ids=[] : aucun) et purge les violations echues."""
    selection = candidats_tickets_clos(session, today)
    if ids is not None:
        wanted = set(ids)
        selection = [t for t in selection if t.id in wanted]
    locked_ids = [t.id for t in selection]
    dossiers = select(TicketSecurityDetail.ticket_id).where(
        TicketSecurityDetail.violation_donnees_potentielle == True,  # noqa: E712
    )
    critere_verrou = and_(Ticket.anonymise_le != None, Ticket.id.in_(dossiers))  # noqa: E711
    if locked_ids:
        critere_verrou = or_(Ticket.id.in_(locked_ids), critere_verrou)
    locked = session.exec(
        select(Ticket)
        .where(critere_verrou)
        .order_by(Ticket.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    count = 0
    if locked_ids:
        now = utcnow()
        locked_set = set(locked_ids)
        for ticket in locked:
            if ticket.id in locked_set and anonymiser_ticket(session, ticket, now):
                count += 1
        session.flush()
    nb_violations = purger_violations_echues(
        session, actor, today, commit=False, verrouilles={t.id for t in locked if t.id is not None},
    )
    traces = []
    if count:
        traces.append(trace(actor, "rgpd_purge_tickets", detail=f"{count} ticket(s) anonymise(s)"))
    if nb_violations:
        traces.append(trace(actor, "rgpd_purge_violations", detail=f"{nb_violations} dossier(s) violation purges"))
    if traces:
        sceller(session, traces)
        session.commit()
    if count:
        from . import purge as purge_svc
        purge_svc.deplacer_en_attente(session, actor)
    return count


def candidats_stats_tickets(session: Session, today: date | None = None) -> list[tuple[Ticket, date]]:
    """Tickets anonymises dont la conservation statistique est echue (et la conservation violation si applicable)."""
    from .purge import add_months

    today = today or jour_local()
    ret_stats = retention_stats_tickets_mois(session)
    ret_viol = retention_violations_mois(session)
    rows = session.exec(
        select(Ticket).where(
            Ticket.anonymise_le != None,  # noqa: E711
        ).order_by(Ticket.cree_le, Ticket.id)
    ).all()
    if not rows:
        return []
    ids = [t.id for t in rows if t.id is not None]
    secs = {
        s.ticket_id: s
        for s in session.exec(
            select(TicketSecurityDetail).where(TicketSecurityDetail.ticket_id.in_(ids))
        ).all()
    }
    eligibles: list[tuple[Ticket, date]] = []
    for t in rows:
        if not t.cree_le:
            continue
        echeance = add_months(heure_locale(t.cree_le).date(), ret_stats)
        sec = secs.get(t.id)
        if sec and sec.violation_donnees_potentielle:
            ref_dt = sec.date_decouverte_violation or sec.signale_le or t.cree_le
            echeance_viol = add_months(heure_locale(ref_dt).date(), ret_viol)
            if echeance_viol > echeance:
                echeance = echeance_viol
        if echeance <= today:
            eligibles.append((t, echeance))
    return eligibles


def purger_stats_tickets(
    session: Session,
    actor: str,
    ids: list[int] | None = None,
    today: date | None = None,
) -> int:
    """Supprime definitivement les tickets anonymises eligibles (et leur dossier securite associe)."""
    selection = candidats_stats_tickets(session, today)
    if ids is not None:
        wanted = set(ids)
        selection = [(t, e) for t, e in selection if t.id in wanted]
    if not selection:
        return 0
    locked_ids = [t.id for t, _ in selection]
    locked = session.exec(
        select(Ticket).where(Ticket.id.in_(locked_ids)).order_by(Ticket.id).with_for_update()
    ).all()
    from . import integration as integ_svc

    count = 0
    for ticket in locked:
        if ticket.anonymise_le is None:
            continue
        integ_svc.retirer_liens(session, "ticket", ticket.id)
        sec = session.get(TicketSecurityDetail, ticket.id)
        if sec:
            session.delete(sec)
        session.delete(ticket)
        count += 1
    if count:
        audit_scelle(session, actor, "rgpd_purge_stats_tickets", detail=f"{count} ticket(s) anonymise(s) supprime(s)")
        session.commit()
    return count
