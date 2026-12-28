# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Service de la veille fuites fournisseurs (lot FB.2 Parties A et B).

Gere les reglages bornes (source desactivee par defaut), le CRUD des fournisseurs suivis,
la lecture planifiee asynchrone (fuites_flux.telecharger_flux_async), le dedoublonnage,
la consultation et les decisions ecarter/retablir sur les propositions, les suggestions
d'inventaire bornees par portee et la purge (90 j apres decision, 180 j sans decision).
Aucune donnee personnelle de salarie dans les tables ni dans les traces d'audit.
Aucun titre d'article ni nom de fournisseur dans les journaux.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import re

from fastapi import HTTPException
from sqlalchemy import and_, case, delete, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from . import accents, appsettings, certfr, fuites_flux, journal_securise
from .audit import audit_scelle
from .db import engine
from .depot_verrou import verrou_unique
from .models import (
    Application,
    Asset,
    AssetStatus,
    EdrMachine,
    EdrMachineLogiciel,
    FuiteFournisseurSuivi,
    FuiteProposition,
    utcnow,
)
from .scope import Scope

log = logging.getLogger("kikan.fuites_fournisseurs")

URL_SOURCE_FIXE = fuites_flux.URL_FLUX
VERROU_VEILLE = 4_100_901   # cle libre dediee (4_100_881 deja prise par edr_import.py ; voir ordre_verrous.py)
INTERVALLE_APRES_ECHEC = timedelta(hours=1)   # fixe : pause 1 h apres echec reseau ou format

A_VALIDER = "a_valider"
ECARTE = "ecarte"
TICKET_CREE = "ticket_cree"
STATUTS_AUTORISES = frozenset({A_VALIDER, ECARTE, TICKET_CREE})

NIVEAUX_CONFIRMES = frozenset({"confirmed", "confirmed_provider"})
MENTIONS_NIVEAU: dict[str, str] = {
    "confirmed": "Confirmée",
    "confirmed_provider": "Prestataire confirmé",
    "credible": "Revendication, non confirmée (crédible)",
    "potential_provider": "Revendication, non confirmée (prestataire potentiel)",
    "non_confirme": "Revendication, non confirmée",
}
ORDRE_NIVEAU = {
    "confirmed": 0,
    "confirmed_provider": 1,
    "credible": 2,
    "potential_provider": 3,
    "non_confirme": 4,
}

CLE_ACTIVE = "fuites_fournisseurs_active"
CLE_INTERVALLE_HEURES = "fuites_fournisseurs_intervalle_heures"
CLE_ALERTE_HEURES = "fuites_fournisseurs_alerte_heures"
CLE_CONSERVATION_DECISION_JOURS = "fuites_fournisseurs_conservation_decision_jours"
CLE_CONSERVATION_SANS_DECISION_JOURS = "fuites_fournisseurs_conservation_sans_decision_jours"
CLE_BANDEAU_MANQUEES_JOURS = "fuites_fournisseurs_bandeau_manquees_jours"
CLE_ETAT = "fuites_fournisseurs_etat"

# champ -> (cle_setting, defaut, minimum, maximum)
REGLAGES_ENTIERS: dict[str, tuple[str, int, int, int]] = {
    "intervalle_heures": (CLE_INTERVALLE_HEURES, 6, 1, 168),
    "alerte_heures": (CLE_ALERTE_HEURES, 48, 6, 336),
    "conservation_decision_jours": (CLE_CONSERVATION_DECISION_JOURS, 90, 7, 730),
    "conservation_sans_decision_jours": (CLE_CONSERVATION_SANS_DECISION_JOURS, 180, 7, 730),
    "bandeau_manquees_jours": (CLE_BANDEAU_MANQUEES_JOURS, 7, 1, 30),
}

CHAMPS_REGLAGES = frozenset({"active", *REGLAGES_ENTIERS.keys()})
CLES_REGLAGES: tuple[str, ...] = tuple(sorted((CLE_ACTIVE, *(spec[0] for spec in REGLAGES_ENTIERS.values()))))
CLES_TOUTES: tuple[str, ...] = tuple(sorted((*CLES_REGLAGES, CLE_ETAT)))

IDS_PAR_APPEL_MAX = 100
PURGE_LOT_MAX = 1000
SUGGESTIONS_MAX = 200
NOM_MIN = 2
NOM_MAX = 80
NOM_CLE_MAX = 160
ALIAS_MAX = 20

FOURNISSEUR_INTROUVABLE = "Fournisseur suivi introuvable"
FOURNISSEUR_DEJA_SUIVI = "Ce fournisseur est déjà dans la liste suivie"
PROPOSITION_INTROUVABLE = "Proposition introuvable"
PROPOSITION_DEJA_TRAITEE = "Cette proposition a déjà été traitée"


# --- Normalisation et utilitaires ---

def _nettoyer_libelle(valeur: str | None) -> str:
    propre = certfr._nettoyer_texte(valeur or "", NOM_MAX + 50)
    return re.sub(r"\s+", " ", propre).strip()


def cle_normalisee(valeur: str | None) -> str:
    """Cle de comparaison insensible a la casse, aux accents et aux espaces multiples."""
    propre = _nettoyer_libelle(valeur)
    return re.sub(r"\s+", " ", accents.translitterer(propre).lower()).strip()


def _valider_nom(nom: str) -> tuple[str, str]:
    propre = _nettoyer_libelle(nom)
    if len(propre) < NOM_MIN or len(propre) > NOM_MAX:
        raise HTTPException(422, f"Le nom du fournisseur doit contenir entre {NOM_MIN} et {NOM_MAX} caractères")
    cle = cle_normalisee(propre)
    if len(cle) < NOM_MIN or len(cle) > NOM_CLE_MAX or not any(ch.isalnum() for ch in cle):
        raise HTTPException(422, "Le nom du fournisseur est invalide")
    return propre, cle


def _valider_alias(alias: list[str] | None, nom_cle: str) -> list[str]:
    if alias is None:
        return []
    if not isinstance(alias, list):
        raise HTTPException(422, "Les alias doivent être fournis sous forme de liste")
    if len(alias) > ALIAS_MAX:
        raise HTTPException(422, f"{ALIAS_MAX} alias maximum par fournisseur")
    vus = {nom_cle}
    propres: list[str] = []
    for brut in alias:
        if not isinstance(brut, str):
            raise HTTPException(422, "Chaque alias doit être une chaîne de caractères")
        item = _nettoyer_libelle(brut)
        if not item:
            continue
        if len(item) < NOM_MIN or len(item) > NOM_MAX:
            raise HTTPException(422, f"Chaque alias doit contenir entre {NOM_MIN} et {NOM_MAX} caractères")
        cle = cle_normalisee(item)
        if len(cle) < NOM_MIN or len(cle) > NOM_CLE_MAX or not any(ch.isalnum() for ch in cle):
            raise HTTPException(422, "Le nom du fournisseur est invalide")
        if cle in vus:
            continue
        vus.add(cle)
        propres.append(item)
    return propres


def _lire_alias_json(brut: str | None) -> list[str]:
    if not brut:
        return []
    try:
        donnees = json.loads(brut)
    except (TypeError, ValueError):
        return []
    if not isinstance(donnees, list):
        return []
    return [str(x) for x in donnees if isinstance(x, str) and x.strip()]


def _lire_etat(session: Session) -> dict:
    brut = appsettings.get(session, CLE_ETAT)
    if not brut:
        return {}
    try:
        donnees = json.loads(brut)
    except (TypeError, ValueError):
        return {}
    return donnees if isinstance(donnees, dict) else {}


def _instant(etat: dict, cle: str) -> datetime | None:
    brut = etat.get(cle)
    if not isinstance(brut, str) or not brut:
        return None
    try:
        dt = datetime.fromisoformat(brut.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=None)


# --- Reglages ---

def source_active(session: Session) -> bool:
    """Source FrenchBreaches activee ? Desactivee par defaut (absente ou valeur non reconnue)."""
    brut = (appsettings.get(session, CLE_ACTIVE) or "0").strip().lower()
    return brut in ("1", "true", "oui", "on")


def _lire_entier(session: Session, champ: str) -> int:
    cle, defaut, minimum, maximum = REGLAGES_ENTIERS[champ]
    return appsettings.lire_entier(appsettings.get(session, cle), defaut, minimum, maximum, illisible=defaut)


def lire_reglages(session: Session) -> dict:
    """Renvoie tous les reglages de la veille fuites fournisseurs (valeurs illisibles -> defaut sans 500)."""
    resultat: dict = {"active": source_active(session)}
    for champ in REGLAGES_ENTIERS:
        resultat[champ] = _lire_entier(session, champ)
    return resultat


def enregistrer_reglages(
    session: Session,
    valeurs: dict,
    *,
    acteur: str,
    ip: str | None = None,
) -> dict:
    """Valide toutes les bornes (422 si invalide, rien n'est modifie), verrouille les reglages
    via appsettings.verrouiller, ecrit et scelle la trace d'audit dans la meme transaction."""
    if not isinstance(valeurs, dict):
        raise HTTPException(422, "Format de réglages invalide")
    inconnus = set(valeurs.keys()) - CHAMPS_REGLAGES
    if inconnus:
        raise HTTPException(422, f"Réglage non pris en charge : {', '.join(sorted(inconnus))}")

    ecritures: list[tuple[str, str]] = []
    if "active" in valeurs:
        if not isinstance(valeurs["active"], bool):
            raise HTTPException(422, "active doit être un booléen")
        ecritures.append((CLE_ACTIVE, "1" if valeurs["active"] else "0"))

    for champ, (cle, _defaut, minimum, maximum) in REGLAGES_ENTIERS.items():
        if champ not in valeurs:
            continue
        val = valeurs[champ]
        if isinstance(val, bool) or not isinstance(val, int) or not (minimum <= val <= maximum):
            raise HTTPException(422, f"{champ} doit être un entier entre {minimum} et {maximum}")
        ecritures.append((cle, str(val)))

    appsettings.verrouiller(session, CLES_TOUTES)
    avant = lire_reglages(session)
    if not ecritures:
        return avant

    for cle, texte in ecritures:
        appsettings.put(session, cle, texte)
    if not avant["active"] and valeurs.get("active") is True:
        etat = _lire_etat(session)
        etat["activee_le"] = utcnow().isoformat()
        etat["erreur"] = None
        appsettings.put(session, CLE_ETAT, json.dumps(etat, separators=(",", ":")))
    session.flush()
    apres = lire_reglages(session)

    changements = [f"{k}={avant[k]}->{apres[k]}" for k in sorted(CHAMPS_REGLAGES) if avant[k] != apres[k]]
    if changements:
        audit_scelle(
            session,
            acteur,
            "fuites_fournisseurs_reglages",
            target="fuites-fournisseurs/reglages",
            ip=ip,
            detail=" ; ".join(changements),
        )
    return apres


# --- Fournisseurs suivis ---

def _fournisseur_out(row: FuiteFournisseurSuivi) -> dict:
    return {
        "id": row.id,
        "nom": row.nom,
        "alias": _lire_alias_json(row.alias_json),
        "cree_le": row.cree_le,
        "maj_le": row.maj_le,
    }


def lister_fournisseurs(session: Session) -> dict:
    lignes = session.exec(select(FuiteFournisseurSuivi).order_by(func.lower(FuiteFournisseurSuivi.nom), FuiteFournisseurSuivi.id)).all()
    return {
        "total": len(lignes),
        "fournisseurs": [_fournisseur_out(r) for r in lignes],
    }


def creer_fournisseur(
    session: Session,
    *,
    nom: str,
    alias: list[str] | None,
    acteur: str,
    ip: str | None = None,
) -> dict:
    propre, cle = _valider_nom(nom)
    alias_propres = _valider_alias(alias, cle)

    existant = session.exec(select(FuiteFournisseurSuivi).where(FuiteFournisseurSuivi.nom_cle == cle)).first()
    if existant is not None:
        raise HTTPException(409, FOURNISSEUR_DEJA_SUIVI)

    maintenant = utcnow()
    row = FuiteFournisseurSuivi(
        nom=propre,
        nom_cle=cle,
        alias_json=json.dumps(alias_propres, ensure_ascii=False, separators=(",", ":")),
        cree_le=maintenant,
        maj_le=maintenant,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, FOURNISSEUR_DEJA_SUIVI)

    audit_scelle(
        session,
        acteur,
        "fuites_fournisseur_ajout",
        target=f"fuites-fournisseurs/fournisseurs/{row.id}",
        ip=ip,
        detail=f"alias={len(alias_propres)}",
    )
    return _fournisseur_out(row)


def modifier_fournisseur(
    session: Session,
    fournisseur_id: int,
    *,
    nom: str | None = None,
    alias: list[str] | None = None,
    acteur: str,
    ip: str | None = None,
) -> dict:
    row = session.exec(
        select(FuiteFournisseurSuivi)
        .where(FuiteFournisseurSuivi.id == fournisseur_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if row is None:
        raise HTTPException(404, FOURNISSEUR_INTROUVABLE)

    if nom is not None:
        propre, cle = _valider_nom(nom)
        doublon = session.exec(
            select(FuiteFournisseurSuivi).where(
                FuiteFournisseurSuivi.nom_cle == cle,
                FuiteFournisseurSuivi.id != row.id,
            )
        ).first()
        if doublon is not None:
            raise HTTPException(409, FOURNISSEUR_DEJA_SUIVI)
        row.nom = propre
        row.nom_cle = cle

    if alias is not None:
        alias_propres = _valider_alias(alias, row.nom_cle)
        row.alias_json = json.dumps(alias_propres, ensure_ascii=False, separators=(",", ":"))
    else:
        alias_propres = _valider_alias(_lire_alias_json(row.alias_json), row.nom_cle)
        row.alias_json = json.dumps(alias_propres, ensure_ascii=False, separators=(",", ":"))

    row.maj_le = utcnow()
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, FOURNISSEUR_DEJA_SUIVI)

    audit_scelle(
        session,
        acteur,
        "fuites_fournisseur_modification",
        target=f"fuites-fournisseurs/fournisseurs/{row.id}",
        ip=ip,
        detail=f"alias={len(alias_propres)}",
    )
    return _fournisseur_out(row)


def supprimer_fournisseur(
    session: Session,
    fournisseur_id: int,
    *,
    acteur: str,
    ip: str | None = None,
) -> None:
    row = session.exec(
        select(FuiteFournisseurSuivi)
        .where(FuiteFournisseurSuivi.id == fournisseur_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if row is None:
        raise HTTPException(404, FOURNISSEUR_INTROUVABLE)

    session.delete(row)
    session.flush()
    audit_scelle(
        session,
        acteur,
        "fuites_fournisseur_suppression",
        target=f"fuites-fournisseurs/fournisseurs/{fournisseur_id}",
        ip=ip,
    )


# --- Propositions et decisions ---

def _mention_niveau(niveau: str, confirme: bool) -> str:
    if niveau in MENTIONS_NIVEAU:
        return MENTIONS_NIVEAU[niveau]
    return MENTIONS_NIVEAU["confirmed"] if confirme else MENTIONS_NIVEAU["non_confirme"]


def _proposition_out(prop: FuiteProposition) -> dict:
    niveau_propre = prop.niveau if prop.niveau in MENTIONS_NIVEAU else "non_confirme"
    est_confirme = bool(prop.confirme and niveau_propre in NIVEAUX_CONFIRMES)
    return {
        "id": prop.id,
        "titre": prop.titre,
        "niveau": niveau_propre,
        "confirme": est_confirme,
        "mention_niveau": _mention_niveau(niveau_propre, est_confirme),
        "publie_le": prop.publie_le,
        "lu_le": prop.lu_le,
        "fournisseur_touche": prop.fournisseur_touche,
        "fournisseur_id": prop.fournisseur_id,
        "lien": prop.lien,
        "statut": prop.statut,
        "traite_le": prop.traite_le,
        "ticket_id": prop.ticket_id,
    }


def _entrees_manquees_actives(etat: dict, maintenant: datetime, bandeau_jours: int) -> tuple[bool, datetime | None, datetime | None]:
    detecte_le = _instant(etat, "trou_detecte_le")
    if detecte_le is None:
        return False, None, None
    if maintenant - detecte_le > timedelta(days=bandeau_jours):
        return False, None, None
    return True, detecte_le, _instant(etat, "trou_depuis")


def _alerte_panne(active: bool, etat: dict, maintenant: datetime, alerte_heures: int) -> bool:
    if not active:
        return False
    succes = _instant(etat, "dernier_succes")
    activee = _instant(etat, "activee_le")
    if succes is not None and activee is not None:
        depuis = max(succes, activee)
    else:
        depuis = succes or activee
    if depuis is None:
        return False
    return (maintenant - depuis) >= timedelta(hours=alerte_heures)


def compter_a_valider(session: Session) -> int:
    """Nombre de propositions en attente de decision humaine."""
    return int(
        session.exec(
            select(func.count()).select_from(FuiteProposition).where(FuiteProposition.statut == A_VALIDER)
        ).one()
    )


def lister_propositions(
    session: Session,
    *,
    statut: str = A_VALIDER,
    niveau: str | None = None,
    tri: str = "date_desc",
    limit: int = 50,
    offset: int = 0,
    maintenant: datetime | None = None,
) -> dict:
    maintenant = maintenant or utcnow()
    reg = lire_reglages(session)
    etat = _lire_etat(session)

    # Compteurs par statut
    comptes_bruts = session.exec(
        select(FuiteProposition.statut, func.count()).group_by(FuiteProposition.statut)
    ).all()
    compteurs = {A_VALIDER: 0, ECARTE: 0, TICKET_CREE: 0}
    for st, nb in comptes_bruts:
        if st in compteurs:
            compteurs[st] = int(nb)

    filtre = [FuiteProposition.statut == statut]
    if niveau is not None:
        filtre.append(FuiteProposition.niveau == niveau)

    total = int(session.exec(select(func.count()).select_from(FuiteProposition).where(*filtre)).one())

    if tri == "date_asc":
        ordre = (FuiteProposition.publie_le.asc(), FuiteProposition.id.asc())
    elif tri == "niveau":
        rang_niveau = case(
            (FuiteProposition.niveau == "confirmed", 0),
            (FuiteProposition.niveau == "confirmed_provider", 1),
            (FuiteProposition.niveau == "credible", 2),
            (FuiteProposition.niveau == "potential_provider", 3),
            else_=4,
        )
        ordre = (rang_niveau.asc(), FuiteProposition.publie_le.desc(), FuiteProposition.id.desc())
    else:
        ordre = (FuiteProposition.publie_le.desc(), FuiteProposition.id.desc())

    lignes = session.exec(
        select(FuiteProposition).where(*filtre).order_by(*ordre).limit(limit).offset(offset)
    ).all()

    manquees, manquees_le, manquees_depuis = _entrees_manquees_actives(
        etat, maintenant, reg["bandeau_manquees_jours"]
    )
    ignorees = etat.get("ignorees", 0)
    if isinstance(ignorees, bool) or not isinstance(ignorees, int) or ignorees < 0:
        ignorees = 0

    return {
        "veille": {
            "active": reg["active"],
            "source_url": URL_SOURCE_FIXE,
            "derniere_lecture": _instant(etat, "dernier_succes"),
            "derniere_tentative": _instant(etat, "derniere_tentative"),
            "erreur": etat.get("erreur") if isinstance(etat.get("erreur"), str) else None,
            "derniere_erreur_le": _instant(etat, "derniere_erreur_le"),
            "alerte_panne": _alerte_panne(reg["active"], etat, maintenant, reg["alerte_heures"]),
            "ignorees": ignorees,
            "entrees_manquees": manquees,
            "entrees_manquees_detecte_le": manquees_le,
            "entrees_manquees_depuis": manquees_depuis,
            "intervalle_heures": reg["intervalle_heures"],
            "alerte_heures": reg["alerte_heures"],
            "conservation_decision_jours": reg["conservation_decision_jours"],
            "conservation_sans_decision_jours": reg["conservation_sans_decision_jours"],
            "bandeau_manquees_jours": reg["bandeau_manquees_jours"],
        },
        "compteurs": compteurs,
        "total": total,
        "lignes": [_proposition_out(p) for p in lignes],
    }


def _changer_statut(
    session: Session,
    ids: list[int],
    *,
    depuis: str,
    vers: str,
    account_id: int | None,
    traite_le: datetime | None,
    acteur: str,
    action_audit: str,
    ip: str | None = None,
) -> int:
    """Tout ou rien : verrouille les lignes FuiteProposition par identifiant croissant (rang 7),
    controle existence (404) et statut attendu (409), applique la transition et scelle l'audit
    dans la meme transaction (rang 8)."""
    voulus = sorted(set(ids))
    lignes = session.exec(
        select(FuiteProposition)
        .where(col(FuiteProposition.id).in_(voulus))
        .order_by(FuiteProposition.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if len(lignes) != len(voulus):
        raise HTTPException(404, PROPOSITION_INTROUVABLE)
    if any(p.statut != depuis for p in lignes):
        raise HTTPException(409, PROPOSITION_DEJA_TRAITEE)

    for p in lignes:
        p.statut = vers
        p.traite_par_account_id = account_id
        p.traite_le = traite_le
        session.add(p)
    session.flush()

    audit_scelle(
        session,
        acteur,
        action_audit,
        target="fuites-fournisseurs/propositions",
        ip=ip,
        detail=f"ids={','.join(str(i) for i in voulus)}",
    )
    return len(lignes)


def ecarter_propositions(
    session: Session,
    ids: list[int],
    account_id: int,
    *,
    acteur: str,
    ip: str | None = None,
    maintenant: datetime | None = None,
) -> int:
    return _changer_statut(
        session,
        ids,
        depuis=A_VALIDER,
        vers=ECARTE,
        account_id=account_id,
        traite_le=maintenant or utcnow(),
        acteur=acteur,
        action_audit="fuites_proposition_ecartee",
        ip=ip,
    )


def retablir_propositions(
    session: Session,
    ids: list[int],
    *,
    acteur: str,
    ip: str | None = None,
) -> int:
    return _changer_statut(
        session,
        ids,
        depuis=ECARTE,
        vers=A_VALIDER,
        account_id=None,
        traite_le=None,
        acteur=acteur,
        action_audit="fuites_proposition_retablie",
        ip=ip,
    )


# --- Purge (critere 5) ---

def purger_propositions(session: Session, maintenant: datetime | None = None) -> int:
    """Supprime les propositions au-dela de la conservation reglee (90 j apres decision,
    180 j sans decision par defaut), meme si la source est desactivee.

    Verrouille par identifiant croissant (rang 7, FOR UPDATE SKIP LOCKED) et scelle la trace
    d'audit dans la meme transaction (rang 8)."""
    maintenant = maintenant or utcnow()
    limite_dec = maintenant - timedelta(days=_lire_entier(session, "conservation_decision_jours"))
    limite_sans = maintenant - timedelta(days=_lire_entier(session, "conservation_sans_decision_jours"))

    condition = or_(
        and_(
            FuiteProposition.statut != A_VALIDER,
            col(FuiteProposition.traite_le).is_not(None),
            col(FuiteProposition.traite_le) < limite_dec,
        ),
        and_(
            FuiteProposition.statut == A_VALIDER,
            col(FuiteProposition.lu_le) < limite_sans,
        ),
    )
    ids = list(
        session.exec(
            select(FuiteProposition.id)
            .where(condition)
            .order_by(FuiteProposition.id)
            .limit(PURGE_LOT_MAX)
            .with_for_update(skip_locked=True)
        ).all()
    )
    if not ids:
        session.rollback()
        return 0

    effacees = int(
        session.exec(delete(FuiteProposition).where(col(FuiteProposition.id).in_(ids))).rowcount or 0
    )
    audit_scelle(
        session,
        "systeme",
        "fuites_propositions_purge",
        target="fuites-fournisseurs/propositions",
        detail=f"propositions supprimees : {effacees}",
    )
    session.commit()
    return effacees


# --- Suggestions d'inventaire bornees par portee (critere 6) ---

def _cles_deja_suivies(session: Session) -> set[str]:
    cles: set[str] = set()
    for row in session.exec(select(FuiteFournisseurSuivi)).all():
        cles.add(row.nom_cle)
        for alias in _lire_alias_json(row.alias_json):
            cle_a = cle_normalisee(alias)
            if cle_a:
                cles.add(cle_a)
    return cles


def lister_suggestions(session: Session, scope: Scope) -> dict:
    """Suggestions depuis l'inventaire Kikan (lecture seule, rien ajoute automatiquement) :
    - Asset.marque (actifs non reformes) filtres par portee d'entite ;
    - Application.nom (actives) filtrees par portee d'entite ;
    - EdrMachineLogiciel.editeur (machines non disparues) uniquement a portee globale."""
    deja = _cles_deja_suivies(session)
    trouves: dict[str, dict] = {}

    def _ajouter(brut: str | None, source: str) -> None:
        propre = _nettoyer_libelle(brut)
        if len(propre) < NOM_MIN or len(propre) > NOM_MAX:
            return
        cle = cle_normalisee(propre)
        if len(cle) < NOM_MIN or cle in deja or cle in trouves:
            return
        trouves[cle] = {"nom": propre, "source": source}

    stmt_apps = scope.where(
        select(Application.nom).where(Application.actif.is_(True), col(Application.nom).is_not(None)).distinct(),
        Application.entite_id,
    )
    for nom_app in session.exec(stmt_apps).all():
        _ajouter(nom_app, "application")

    stmt_assets = scope.where(
        select(Asset.marque)
        .where(col(Asset.statut) != AssetStatus.reforme, col(Asset.marque).is_not(None))
        .distinct(),
        Asset.entite_id,
    )
    for marque in session.exec(stmt_assets).all():
        _ajouter(marque, "materiel")

    if scope.globale:
        stmt_edr = (
            select(EdrMachineLogiciel.editeur)
            .join(EdrMachine, EdrMachine.id == EdrMachineLogiciel.machine_id)
            .where(col(EdrMachine.disparue_le).is_(None), col(EdrMachineLogiciel.editeur).is_not(None))
            .distinct()
        )
        for editeur in session.exec(stmt_edr).all():
            _ajouter(editeur, "edr")

    toutes = sorted(trouves.values(), key=lambda x: cle_normalisee(x["nom"]))
    return {
        "total": len(toutes),
        "suggestions": toutes[:SUGGESTIONS_MAX],
    }


# --- Lecture planifiee asynchrone (lot FB.2 Partie B) ---

def _ouvrir_session() -> Session:
    return Session(engine)


def _fermer_session(session: Session) -> None:
    session.close()


def _utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _ecrire_etat(session: Session, etat: dict) -> None:
    appsettings.put(session, CLE_ETAT, json.dumps(etat, separators=(",", ":")))


def _lecture_due(etat: dict, maintenant: datetime, intervalle: timedelta) -> bool:
    tentative = _instant(etat, "derniere_tentative")
    if tentative is None:
        return True
    reussie = tentative == _instant(etat, "dernier_succes")
    return maintenant - tentative >= (intervalle if reussie else INTERVALLE_APRES_ECHEC)


def _empreinte_lien(lien: str) -> str:
    """Empreinte SHA-256 d'une URL tierce : aucune URL en clair n'est persistee dans l'etat."""
    return hashlib.sha256(lien.encode("utf-8")).hexdigest()


def _empreinte_entree(entree: fuites_flux.EntreeFlux, fournisseur_id: int) -> str:
    """Cle stable de dedoublonnage par couple (article, fournisseur) : lien si present, sinon (titre normalise, date UTC)."""
    if entree.lien is not None:
        cle = f"f:{fournisseur_id}|lien:{entree.lien}"
    else:
        cle = f"f:{fournisseur_id}|titre_date:{cle_normalisee(entree.titre)}|{_utc_naive(entree.publie_le).isoformat()}"
    return hashlib.sha256(cle.encode("utf-8")).hexdigest()


def _trou_lecture_empreintes(
    lecture: fuites_flux.LectureFlux,
    *,
    dernier_succes: datetime | None,
    empreintes_precedentes: set[str],
) -> bool:
    """Detecte un trou de lecture a partir des empreintes SHA-256 des liens precedents
    (sans jamais stocker d'URL tierce en clair), aligne sur fuites_flux.trou_possible."""
    if dernier_succes is None or not lecture.entrees:
        return False
    if fuites_flux.trou_possible(lecture, dernier_succes=dernier_succes):
        return True
    if lecture.flux_plein or len(lecture.entrees) >= fuites_flux.MAX_ENTREES_FLUX:
        empreintes_courantes = {_empreinte_lien(e.lien) for e in lecture.entrees if e.lien}
        if not empreintes_courantes:
            return True
        if empreintes_precedentes and empreintes_courantes.isdisjoint(empreintes_precedentes):
            return True
    return False


def _calculer_correspondances_lecture(
    lecture: fuites_flux.LectureFlux,
    suivis: list[fuites_flux.FournisseurSuivi],
) -> tuple[list[tuple[fuites_flux.EntreeFlux, list[fuites_flux.Correspondance]]], int]:
    """Compare tous les titres du flux aux fournisseurs suivis (destine a asyncio.to_thread)."""
    paires: list[tuple[fuites_flux.EntreeFlux, list[fuites_flux.Correspondance]]] = []
    sans_correspondance = 0
    for entree in lecture.entrees:
        corrs = fuites_flux.correspondances(entree.titre, suivis)
        if not corrs:
            sans_correspondance += 1
        else:
            paires.append((entree, corrs))
    return paires, sans_correspondance


def _formater_fournisseur_touche(corr: fuites_flux.Correspondance) -> str:
    if cle_normalisee(corr.terme_trouve) == cle_normalisee(corr.nom_fournisseur):
        return corr.nom_fournisseur[:120]
    return f"{corr.nom_fournisseur} (alias : {corr.terme_trouve})"[:120]


def _reserver_la_lecture(maintenant: datetime) -> tuple[str, list[fuites_flux.FournisseurSuivi]] | None:
    """Transaction courte 1 : verifie activation et echeance, note derniere_tentative, charge les fournisseurs
    suivis puis ferme la session. Aucune session ne reste ouverte pendant l'appel reseau ni le calcul CPU."""
    session = _ouvrir_session()
    try:
        appsettings.verrouiller(session, CLES_TOUTES)
        if not source_active(session):
            session.rollback()
            return None
        etat = _lire_etat(session)
        intervalle = timedelta(hours=_lire_entier(session, "intervalle_heures"))
        if not _lecture_due(etat, maintenant, intervalle):
            session.rollback()
            return None
        activee_le = etat.get("activee_le")
        if not isinstance(activee_le, str) or not activee_le:
            activee_le = maintenant.isoformat()
            etat["activee_le"] = activee_le
        etat["derniere_tentative"] = maintenant.isoformat()
        _ecrire_etat(session, etat)
        suivis_lignes = session.exec(
            select(FuiteFournisseurSuivi).order_by(FuiteFournisseurSuivi.id)
        ).all()
        suivis = [
            fuites_flux.FournisseurSuivi(
                id=r.id,
                nom=r.nom,
                alias=tuple(_lire_alias_json(r.alias_json)),
            )
            for r in suivis_lignes
            if r.id is not None
        ]
        session.commit()
        return activee_le, suivis
    except Exception:
        session.rollback()
        raise
    finally:
        _fermer_session(session)


def _enregistrer_resultat(
    maintenant: datetime,
    activee_le: str,
    lecture: fuites_flux.LectureFlux | None,
    paires_correspondances: list[tuple[fuites_flux.EntreeFlux, list[fuites_flux.Correspondance]]],
    sans_correspondance: int,
    code_erreur: str | None,
) -> bool:
    """Transaction courte 2 : enregistre l'etat (succes ou echec) et les propositions correspondantes.
    Ne reecrit rien si la source a ete desactivee ou reactivee entre-temps."""
    session = _ouvrir_session()
    try:
        appsettings.verrouiller(session, CLES_TOUTES)
        if not source_active(session):
            session.rollback()
            return False
        etat = _lire_etat(session)
        if etat.get("activee_le") != activee_le:
            session.rollback()
            return False

        if code_erreur is not None or lecture is None:
            etat["erreur"] = code_erreur or "erreur_inattendue"
            etat["derniere_erreur_le"] = maintenant.isoformat()
            _ecrire_etat(session, etat)
            session.commit()
            return True

        dernier_succes_precedent = _instant(etat, "dernier_succes")
        empreintes_precedentes = {
            x for x in (etat.get("liens_empreintes_precedents") or ()) if isinstance(x, str) and x
        }
        trou = _trou_lecture_empreintes(
            lecture,
            dernier_succes=dernier_succes_precedent,
            empreintes_precedentes=empreintes_precedentes,
        )
        if trou:
            etat["trou_detecte_le"] = maintenant.isoformat()
            etat["trou_depuis"] = (
                dernier_succes_precedent.isoformat() if dernier_succes_precedent is not None else None
            )

        limite_creation = maintenant - timedelta(
            days=min(
                _lire_entier(session, "conservation_decision_jours"),
                _lire_entier(session, "conservation_sans_decision_jours"),
            )
        )

        # Ordre des verrous (rang 7) : fournisseurs concernes par id croissant (FOR KEY SHARE) AVANT les propositions
        fids_concernes = sorted(
            {int(corr.fournisseur_id) for _entree, corrs in paires_correspondances for corr in corrs}
        )
        if fids_concernes:
            existants_ids = {
                int(fid)
                for fid in session.exec(
                    select(FuiteFournisseurSuivi.id)
                    .where(col(FuiteFournisseurSuivi.id).in_(fids_concernes))
                    .order_by(FuiteFournisseurSuivi.id)
                    .with_for_update(read=True, key_share=True)
                ).all()
                if fid is not None
            }
        else:
            existants_ids = set()

        empreintes_candidates: list[str] = []
        vus_emp: set[str] = set()
        for entree, corrs in paires_correspondances:
            for corr in corrs:
                emp = _empreinte_entree(entree, int(corr.fournisseur_id))
                if emp not in vus_emp:
                    vus_emp.add(emp)
                    empreintes_candidates.append(emp)

        existantes_par_empreinte: dict[str, FuiteProposition] = {}
        if empreintes_candidates:
            lignes_existantes = session.exec(
                select(FuiteProposition)
                .where(col(FuiteProposition.empreinte).in_(empreintes_candidates))
                .order_by(FuiteProposition.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
            existantes_par_empreinte = {p.empreinte: p for p in lignes_existantes}

        creees = 0
        mises_a_jour = 0
        reouvertes_ids: list[int] = []
        nouvelles_empreintes: set[str] = set()
        for entree, corrs in paires_correspondances:
            niveau = entree.niveau if entree.niveau in MENTIONS_NIVEAU else "non_confirme"
            confirme = niveau in NIVEAUX_CONFIRMES
            publie_le_utc = _utc_naive(entree.publie_le)
            titre_propre = entree.titre[:300]
            for corr in corrs:
                fid = int(corr.fournisseur_id)
                empreinte = _empreinte_entree(entree, fid)
                existante = existantes_par_empreinte.get(empreinte)
                if existante is None:
                    if empreinte in nouvelles_empreintes:
                        continue
                    if fid not in existants_ids:
                        continue
                    if publie_le_utc < limite_creation:
                        continue
                    session.add(
                        FuiteProposition(
                            empreinte=empreinte,
                            titre=titre_propre,
                            niveau=niveau,
                            confirme=confirme,
                            publie_le=publie_le_utc,
                            lien=entree.lien,
                            fournisseur_touche=_formater_fournisseur_touche(corr),
                            fournisseur_id=fid,
                            lu_le=maintenant,
                            statut=A_VALIDER,
                        )
                    )
                    nouvelles_empreintes.add(empreinte)
                    creees += 1
                elif existante.statut == A_VALIDER:
                    if existante.niveau != niveau or existante.confirme != confirme or existante.titre != titre_propre:
                        existante.niveau = niveau
                        existante.confirme = confirme
                        existante.titre = titre_propre
                        session.add(existante)
                        mises_a_jour += 1
                elif existante.statut == ECARTE and not existante.confirme and confirme:
                    existante.statut = A_VALIDER
                    existante.niveau = niveau
                    existante.confirme = True
                    existante.titre = titre_propre
                    existante.traite_le = None
                    existante.traite_par_account_id = None
                    session.add(existante)
                    if existante.id is not None:
                        reouvertes_ids.append(existante.id)
                    mises_a_jour += 1

        ignorees_analyse = getattr(lecture, "ignorees", 0)
        if isinstance(ignorees_analyse, bool) or not isinstance(ignorees_analyse, int) or ignorees_analyse < 0:
            ignorees_analyse = 0

        etat["erreur"] = None
        etat["dernier_succes"] = maintenant.isoformat()
        etat["ignorees"] = ignorees_analyse
        etat.pop("ignores", None)
        etat.pop("liens_precedents", None)
        etat["liens_empreintes_precedents"] = sorted(
            {_empreinte_lien(e.lien) for e in lecture.entrees if e.lien}
        )[:fuites_flux.MAX_ENTREES_FLUX]
        _ecrire_etat(session, etat)
        session.flush()
        if reouvertes_ids:
            audit_scelle(
                session,
                "systeme",
                "fuites_proposition_reouverte",
                target="fuites-fournisseurs/propositions",
                detail=f"ids={','.join(str(i) for i in sorted(reouvertes_ids))}",
            )
        session.commit()
        log.info(
            "Veille fuites fournisseurs : lecture ok (entrees=%d, creees=%d, maj=%d, ignorees=%d, trou=%s)",
            len(lecture.entrees),
            creees,
            mises_a_jour,
            ignorees_analyse,
            trou,
        )
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        _fermer_session(session)


async def lire_si_due_async(maintenant: datetime | None = None) -> bool:
    """Lit le flux FrenchBreaches si la source est active et la lecture due (une seule instance via verrou_unique).
    Utilise exclusivement fuites_flux.telecharger_flux_async (jamais asyncio.run), et deporte analyser_flux et
    correspondances dans asyncio.to_thread. Aucune session DB ouverte pendant l'appel reseau ni le calcul."""
    maintenant = _utc_naive(maintenant or utcnow())
    with verrou_unique(VERROU_VEILLE) as seule:
        if not seule:
            return False
        reservation = _reserver_la_lecture(maintenant)
        if reservation is None:
            return False
        activee_le, suivis = reservation

        lecture: fuites_flux.LectureFlux | None = None
        paires: list[tuple[fuites_flux.EntreeFlux, list[fuites_flux.Correspondance]]] = []
        sans_correspondance = 0
        code_erreur: str | None = None
        try:
            octets = await fuites_flux.telecharger_flux_async()
            lecture = await asyncio.to_thread(fuites_flux.analyser_flux, octets)
            paires, sans_correspondance = await asyncio.to_thread(
                _calculer_correspondances_lecture, lecture, suivis
            )
        except certfr.ErreurCertFr as exc:
            code_erreur = exc.code
            log.warning("Veille fuites fournisseurs : echec lecture (%s)", code_erreur)
        except Exception as exc:  # noqa: BLE001  (aucun crash du planificateur)
            code_erreur = "erreur_inattendue"
            journal_securise.erreur(
                log, "Veille fuites fournisseurs : erreur inattendue (%s)", type(exc).__name__, exc=exc
            )

        return _enregistrer_resultat(maintenant, activee_le, lecture, paires, sans_correspondance, code_erreur)


def _executer_sans_asyncio_run(coro):
    """Execute une coroutine dans une boucle dediee (jamais asyncio.run, sur meme si une boucle tourne deja)."""
    def _runner():
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(coro)
        finally:
            loop.close()

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _runner()
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result()


def lire_si_due(maintenant: datetime | None = None) -> bool:
    """Point d'entree synchrone pour le planificateur (delegue a lire_si_due_async)."""
    return _executer_sans_asyncio_run(lire_si_due_async(maintenant=maintenant))


def passage_planifie(maintenant: datetime | None = None) -> None:
    """Un tour du planificateur : purge (meme source desactivee) puis lecture asynchrone,
    sans jamais bloquer le reste de Kikan."""
    maintenant = _utc_naive(maintenant or utcnow())
    session = _ouvrir_session()
    try:
        purger_propositions(session, maintenant=maintenant)
    except Exception as exc:  # noqa: BLE001  (la purge suivante reprendra)
        session.rollback()
        journal_securise.erreur(
            log, "Echec de la purge des propositions fuites fournisseurs (%s)", type(exc).__name__, exc=exc
        )
    finally:
        _fermer_session(session)

    try:
        lire_si_due(maintenant=maintenant)
    except Exception as exc:  # noqa: BLE001  (le cycle suivant reprendra)
        journal_securise.erreur(
            log, "Echec de la lecture veille fuites fournisseurs (%s)", type(exc).__name__, exc=exc
        )
