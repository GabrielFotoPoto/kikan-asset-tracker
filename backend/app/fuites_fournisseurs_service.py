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
"""Service de la veille fuites fournisseurs (lot FB.2 Partie A).

Gere les reglages bornes (source desactivee par defaut), le CRUD des fournisseurs suivis,
la consultation et les decisions ecarter/retablir sur les propositions, les suggestions
d'inventaire bornees par portee et la purge (90 j apres decision, 180 j sans decision).
Aucune donnee personnelle de salarie dans les tables ni dans les traces d'audit.
"""
from datetime import datetime, timedelta
import json
import re

from fastapi import HTTPException
from sqlalchemy import and_, case, delete, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from . import accents, appsettings, certfr
from .audit import audit_scelle
from .models import (
    Account,
    AccountScope,
    Application,
    Asset,
    AssetStatus,
    EdrMachine,
    EdrMachineLogiciel,
    FuiteFournisseurSuivi,
    FuiteProposition,
    utcnow,
)
from .scope import GLOBAL, Scope, expand_scope

URL_SOURCE_FIXE = "https://frenchbreaches.com/feed.xml"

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
    if len(cle) < NOM_MIN:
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
        if len(cle) < NOM_MIN or cle in vus:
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

    appsettings.verrouiller(session, CLES_REGLAGES)
    avant = lire_reglages(session)
    if not ecritures:
        return avant

    for cle, texte in ecritures:
        appsettings.put(session, cle, texte)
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
    depuis = _instant(etat, "dernier_succes") or _instant(etat, "activee_le")
    if depuis is None:
        return False
    return (maintenant - depuis) >= timedelta(hours=alerte_heures)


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
    ignores = etat.get("ignores", 0)
    if isinstance(ignores, bool) or not isinstance(ignores, int) or ignores < 0:
        ignores = 0

    return {
        "veille": {
            "active": reg["active"],
            "source_url": URL_SOURCE_FIXE,
            "derniere_lecture": _instant(etat, "dernier_succes"),
            "derniere_tentative": _instant(etat, "derniere_tentative"),
            "erreur": etat.get("erreur") if isinstance(etat.get("erreur"), str) else None,
            "alerte_panne": _alerte_panne(reg["active"], etat, maintenant, reg["alerte_heures"]),
            "ignores": ignores,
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

def portee_compte_suggestions(session: Session, account: Account) -> Scope:
    """Calcule la portee effective du compte pour les suggestions d'inventaire :
    un compte informatique limite a certaines entites (portee_globale=False) reste borne
    a ses entites et leurs sous-entites (aucune fuite hors entite ni EDR)."""
    if account.portee_globale:
        return GLOBAL
    chosen = {
        r.entite_id
        for r in session.exec(select(AccountScope).where(AccountScope.account_id == account.id)).all()
    }
    return expand_scope(session, chosen)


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

    suggestions = sorted(trouves.values(), key=lambda x: cle_normalisee(x["nom"]))[:SUGGESTIONS_MAX]
    return {
        "total": len(suggestions),
        "suggestions": suggestions,
    }
