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

"""Routes API du module de tickets natif (lot G1 : reserve au role informatique).

Les roles rh et lecture recoivent 403 sur l'ensemble des routes /tickets*, sauf /tickets/{id}/correctif (404 neutre).
Toute la logique metier est deleguee a app/tickets.py.
"""
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy import and_, exists, false, func, or_
from sqlalchemy.orm import defer
from sqlmodel import Session, select

from .. import attachments as att_svc, campagnes, correctifs, filestore, propositions_ia, tickets as svc
from ..asset_catalog import fold
from ..audit import audit, audit_lecture
from ..auth import audit_actor, demandeur_dep, require_roles, require_roles_or_404, revalidation
from ..db import get_session
from ..detentions import actifs_detenus_salarie
from ..lectures_regles import TICKET_SENSIBLE
from ..models import Account, Asset, Attachment, Entite, Role, Ticket, TicketComment, TicketCorrectif, TicketNature, TicketSecurityDetail, User, utcnow
from ..noms_fichiers import content_disposition
from ..plafond_recherche import plafond_recherche
from ..scope import GLOBAL, Scope, scope_dep, visible_user
from .correctifs import ActualisationIn, cle_compte

router = APIRouter(tags=["tickets"])


class TicketCreate(BaseModel):
    nature_code: str
    titre: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    criticite: str = "moyenne"
    user_id: int | None = None
    asset_id: int | None = None
    assignment_id: int | None = None
    assigne_a_account_id: int | None = None
    signaler_securite: bool = False
    materiel_hors_affectation: bool = False


class TicketUpdate(BaseModel):
    nature_code: str | None = None
    criticite: str | None = None
    importance_choisie_effacer: bool = False
    assigne_a_account_id: int | None = None
    asset_id: int | None = None
    assignment_id: int | None = None
    demandeur_verifie: bool | None = None
    materiel_hors_affectation: bool = False


class DecisionPropositionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=2_147_483_647)


class ChampsVusIn(BaseModel):
    """Champs a appliquer, chacun avec la valeur actuelle vue a l'ecran."""
    model_config = ConfigDict(extra="forbid")
    nature_code: str | None = Field(default=None, max_length=40)
    criticite: str | None = Field(default=None, max_length=16)
    titre: str | None = Field(default=None, max_length=200)


class AppliquerPropositionIn(DecisionPropositionIn):
    champs: ChampsVusIn


class StatutUpdate(BaseModel):
    statut: str


class CommentCreate(BaseModel):
    contenu: str = Field(min_length=1, max_length=4000)
    interne: bool = False


class NatureCreate(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    libelle: str = Field(min_length=1, max_length=100)
    signale_securite: bool = False
    suivi_correctif: bool = False
    actif: bool = True
    ordre: int = 100


class NatureUpdate(BaseModel):
    libelle: str | None = Field(default=None, min_length=1, max_length=100)
    signale_securite: bool | None = None
    suivi_correctif: bool | None = None
    actif: bool | None = None
    ordre: int | None = None


class TicketsParametresUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cloture_auto_jours: int | None = Field(default=None, ge=0, le=svc.CLOTURE_AUTO_MAX)
    delais_cibles_heures: dict[str, int] | None = None
    pj_taille_max_mio: int | None = Field(default=None, ge=att_svc.TAILLE_MAX_MIN_MIO, le=att_svc.TAILLE_MAX_MAX_MIO)
    pj_plafond_global_mio: int | None = Field(default=None, ge=att_svc.PLAFOND_GLOBAL_MIN_MIO, le=att_svc.PLAFOND_GLOBAL_MAX_MIO)
    pj_max_par_ticket: int | None = Field(default=None, ge=att_svc.MAX_FICHIERS_MIN, le=att_svc.MAX_FICHIERS_MAX)
    campagne_fenetre_heures: int | None = Field(default=None, ge=0, le=campagnes.FENETRE_MAX)
    campagne_seuil: int | None = Field(default=None, ge=campagnes.SEUIL_MIN, le=campagnes.SEUIL_MAX)
    correctif_delai_court_jours: int | None = Field(default=None, ge=svc.CORRECTIF_DELAI_COURT_MIN, le=svc.CORRECTIF_DELAI_COURT_MAX)
    correctif_delai_long_jours: int | None = Field(default=None, ge=svc.CORRECTIF_DELAI_COURT_MIN, le=svc.CORRECTIF_DELAI_LONG_MAX)
    correctif_alerte_avant_jours: int | None = Field(default=None, ge=0, le=svc.CORRECTIF_DELAI_COURT_MAX - 1)
    correctif_import_certfr: StrictBool | None = None
    correctif_certfr_hote: str | None = Field(default=None, max_length=253)
    correctif_veille_certfr: StrictBool | None = None
    correctif_veille_mots: list[str] | None = None
    correctif_veille_intervalle_heures: int | None = Field(default=None, ge=svc.VEILLE_INTERVALLE_MIN,
                                                           le=svc.VEILLE_INTERVALLE_MAX)
    correctif_veille_alerte_heures: int | None = Field(default=None, ge=svc.VEILLE_ALERTE_MIN, le=svc.VEILLE_ALERTE_MAX)
    correctif_veille_conservation_jours: int | None = Field(default=None, ge=svc.VEILLE_CONSERVATION_MIN,
                                                            le=svc.VEILLE_CONSERVATION_MAX)
    correctif_veille_conservation_jours_actuelle: int | None = Field(default=None, ge=svc.VEILLE_CONSERVATION_MIN,
                                                                     le=svc.VEILLE_CONSERVATION_MAX)
    correctif_veille_fiches_max: int | None = Field(default=None, ge=svc.VEILLE_FICHES_MAX_MIN,
                                                    le=svc.VEILLE_FICHES_MAX_MAX)

    @field_validator("pj_max_par_ticket", "correctif_delai_court_jours", "correctif_delai_long_jours", "correctif_alerte_avant_jours",
                     *svc.CLES_DUREES_VEILLE, "correctif_veille_conservation_jours_actuelle", svc.VEILLE_FICHES_MAX_KEY, mode="before")
    @classmethod
    def _refuser_booleen(cls, v):
        if isinstance(v, bool):
            raise ValueError("entier attendu, pas un booléen")
        return v


class CorrectifFicheUpdate(BaseModel):
    """Modification partielle : un champ absent garde sa valeur, null l'efface. Partage avec PUT /v1/tickets/{reference}/correctif."""
    model_config = ConfigDict(extra="forbid")
    lien: str | None = Field(default=None, max_length=correctifs.LIEN_MAX, description="Adresse https de l'avis, sans identifiants")
    titre: str | None = Field(default=None, max_length=correctifs.TEXTES_MAX["titre"])
    applicabilite: Literal["concerne", "non_concerne", "a_analyser"] = Field(
        default="a_analyser", description="non_concerne exige un motif dans analyse (422 sinon)")
    importance_choisie: Literal["faible", "moyenne", "haute", "critique"] | None = Field(
        default=None, description="Recalcule l'echeance depuis l'ouverture du ticket ; null = non renseignee (delai court)")
    analyse: str | None = Field(default=None, max_length=correctifs.TEXTES_MAX["analyse"], description="Analyse d'applicabilite ou motif")
    contournement: str | None = Field(default=None, max_length=correctifs.TEXTES_MAX["contournement"])
    correctif_disponible: bool | None = Field(default=None, description="Correctif publie par l'editeur ; null = non renseigne")
    exploitation: Literal["aucune", "preuve_concept", "active"] | None = Field(
        default=None, description="Exploitation de la faille ; active propose l'importance critique, sans la choisir")


class SecuriteNiveauUpdate(BaseModel):
    niveau_securite: str
    sous_categorie: str | None = None


class SecuriteDetailUpdate(BaseModel):
    sous_categorie: str | None = None
    violation_donnees_potentielle: bool | None = None
    date_decouverte_violation: datetime | None = None
    notification_dpo_le: datetime | None = None
    notification_cnil_requise: str | None = None
    confine_le: datetime | None = None
    cause_racine: str | None = Field(default=None, max_length=3000)
    actions_correctives: str | None = Field(default=None, max_length=3000)


def _hors_delai(ticket: Ticket, delais: dict[str, int], now, *, est_correctif_actif: bool = False) -> bool:
    return svc.est_hors_delai(ticket, delais, now, est_correctif_actif=est_correctif_actif)


def _serialize_ticket(
    ticket: Ticket,
    *,
    users_map: dict[int, User],
    accounts_map: dict[int, Account],
    assets_map: dict[int, Asset],
    entites_map: dict[int, Entite],
    natures_map: dict[str, TicketNature],
    correctifs_map: dict[int, TicketCorrectif] | None = None,
    delais: dict[str, int],
    now,
    pj_max: int = att_svc.MAX_FICHIERS_DEFAUT,
) -> dict:
    u = users_map.get(ticket.user_id) if ticket.user_id else None
    ass = accounts_map.get(ticket.assigne_a_account_id) if ticket.assigne_a_account_id else None
    cre = accounts_map.get(ticket.cree_par_account_id) if ticket.cree_par_account_id else None
    ast = assets_map.get(ticket.asset_id) if ticket.asset_id else None
    ent = entites_map.get(ticket.entite_id) if ticket.entite_id else None
    nat = natures_map.get(ticket.nature_code)
    cor = (correctifs_map or {}).get(ticket.id) if ticket.id is not None else None
    est_cor = bool(cor and cor.actif)
    return {
        "id": ticket.id,
        "reference": ticket.reference,
        "entite_id": ticket.entite_id,
        "entite_nom": ent.nom if ent else None,
        "user_id": ticket.user_id,
        "user_nom": f"{u.prenom} {u.nom}".strip() if u else None,
        "cree_par_account_id": ticket.cree_par_account_id,
        "cree_par": (cre.nom_affiche or cre.username) if cre else None,
        "assigne_a_account_id": ticket.assigne_a_account_id,
        "assigne_a": (ass.nom_affiche or ass.username) if ass else None,
        "asset_id": ticket.asset_id,
        "asset_identifiant": ast.identifiant_interne if ast else None,
        "materiel_type": ticket.materiel_type,
        "materiel_marque": ticket.materiel_marque,
        "materiel_modele": ticket.materiel_modele,
        "assignment_id": ticket.assignment_id,
        "nature_code": ticket.nature_code,
        "nature_libelle": nat.libelle if nat else ticket.nature_code,
        "criticite_demandeur": ticket.criticite_demandeur,
        "criticite": ticket.criticite,
        "statut": ticket.statut,
        "titre": ticket.titre,
        "description": ticket.description,
        "canal": ticket.canal,
        "pj_max_par_ticket": pj_max,
        "demandeur_verifie": ticket.demandeur_verifie,
        "niveau_securite": ticket.niveau_securite,
        "suspicion_securite": ticket.suspicion_securite,
        "nb_mails": ticket.nb_mails,
        "cree_le": ticket.cree_le.isoformat() if ticket.cree_le else None,
        "premiere_reponse_le": ticket.premiere_reponse_le.isoformat() if ticket.premiere_reponse_le else None,
        "en_attente_depuis": ticket.en_attente_depuis.isoformat() if ticket.en_attente_depuis else None,
        "duree_attente_sec": ticket.duree_attente_sec,
        "resolu_le": ticket.resolu_le.isoformat() if ticket.resolu_le else None,
        "ferme_le": ticket.ferme_le.isoformat() if ticket.ferme_le else None,
        "nb_reouvertures": ticket.nb_reouvertures,
        "mtta_sec": svc.calculer_mtta_sec(ticket),
        "mttr_sec": svc.calculer_mttr_sec(ticket),
        "hors_delai": _hors_delai(ticket, delais, now, est_correctif_actif=est_cor),
        "correctif": svc.serialiser_correctif(cor, now, ticket=ticket),
        "maj_le": ticket.maj_le.isoformat() if ticket.maj_le else None,
        "maj_publique_le": ticket.maj_publique_le.isoformat() if ticket.maj_publique_le else None,
    }


def _charger_maps(session: Session, rows: list[Ticket]):
    user_ids = {t.user_id for t in rows if t.user_id}
    acc_ids = {i for t in rows for i in (t.cree_par_account_id, t.assigne_a_account_id) if i}
    asset_ids = {t.asset_id for t in rows if t.asset_id}
    entite_ids = {t.entite_id for t in rows if t.entite_id}
    ticket_ids = {t.id for t in rows if t.id is not None}
    users_map = {u.id: u for u in session.exec(select(User).where(User.id.in_(user_ids))).all()} if user_ids else {}
    accounts_map = {a.id: a for a in session.exec(select(Account).where(Account.id.in_(acc_ids))).all()} if acc_ids else {}
    assets_map = {a.id: a for a in session.exec(select(Asset).where(Asset.id.in_(asset_ids))).all()} if asset_ids else {}
    entites_map = {e.id: e for e in session.exec(select(Entite).where(Entite.id.in_(entite_ids))).all()} if entite_ids else {}
    natures_map = {n.code: n for n in session.exec(select(TicketNature)).all()}
    correctifs_map = {
        c.ticket_id: c
        for c in session.exec(
            select(TicketCorrectif).options(defer(TicketCorrectif.avis_copie)).where(TicketCorrectif.ticket_id.in_(ticket_ids))
        ).all()
    } if ticket_ids else {}
    return users_map, accounts_map, assets_map, entites_map, natures_map, correctifs_map


def _serialize_ticket_portail(
    ticket: Ticket,
    *,
    natures_map: dict[str, TicketNature],
    a_correctif: bool = False,
    pj_max: int = att_svc.MAX_FICHIERS_DEFAUT,
) -> dict:
    """Vue salarie : jamais de maj_le interne, jamais de niveau_securite detaille (seul booleen signalement_securite),
    et toute nature en suivi_correctif ou tout ticket ayant une ligne ticket_correctifs est masque comme 'autre'."""
    nat = natures_map.get(ticket.nature_code)
    if svc.est_nature_masquee_portail(nat, ticket.nature_code, a_correctif=a_correctif):
        autre = natures_map.get("autre")
        nature_code_out = "autre"
        nature_libelle_out = autre.libelle if autre else "Autre"
    else:
        nature_code_out = ticket.nature_code
        nature_libelle_out = nat.libelle if nat else ticket.nature_code
    return {
        "id": ticket.id,
        "reference": ticket.reference,
        "asset_id": ticket.asset_id,
        "materiel_type": ticket.materiel_type,
        "materiel_marque": ticket.materiel_marque,
        "materiel_modele": ticket.materiel_modele,
        "nature_code": nature_code_out,
        "nature_libelle": nature_libelle_out,
        "criticite": ticket.criticite,
        "statut": ticket.statut,
        "pj_max_par_ticket": pj_max,
        "titre": ticket.titre,
        "description": ticket.description,
        "signalement_securite": ticket.niveau_securite != "aucun",
        "cree_le": ticket.cree_le.isoformat() if ticket.cree_le else None,
        "resolu_le": ticket.resolu_le.isoformat() if ticket.resolu_le else None,
        "ferme_le": ticket.ferme_le.isoformat() if ticket.ferme_le else None,
        "maj_publique_le": ticket.maj_publique_le.isoformat() if ticket.maj_publique_le else None,
    }


@router.get("/tickets/natures", dependencies=[Depends(require_roles("informatique", "demandeur"))])
def list_natures(
    inclure_inactives: bool = False,
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
):
    account, _ = ctx
    stmt = select(TicketNature)
    if not inclure_inactives or account.role == Role.demandeur:
        stmt = stmt.where(TicketNature.actif == True)  # noqa: E712
    if account.role == Role.demandeur:
        stmt = stmt.where(
            TicketNature.suivi_correctif == False,  # noqa: E712
            TicketNature.code != svc.CODE_NATURE_CORRECTIF_SECURITE,
        )
    rows = session.exec(stmt.order_by(TicketNature.ordre, TicketNature.id)).all()
    if account.role == Role.demandeur:
        return [
            {"id": n.id, "code": n.code, "libelle": n.libelle, "signale_securite": n.signale_securite,
             "actif": n.actif, "ordre": n.ordre}
            for n in rows
        ]
    return [
        {"id": n.id, "code": n.code, "libelle": n.libelle, "signale_securite": n.signale_securite,
         "suivi_correctif": n.suivi_correctif, "actif": n.actif, "ordre": n.ordre}
        for n in rows
    ]


@router.post("/tickets/natures", status_code=201, dependencies=[Depends(require_roles("informatique"))])
def create_nature(
    data: NatureCreate,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    return svc.creer_nature(
        session, admin.username, code=data.code, libelle=data.libelle,
        signale_securite=data.signale_securite, suivi_correctif=data.suivi_correctif,
        actif=data.actif, ordre=data.ordre,
    )


@router.put("/tickets/natures/{nature_id}", dependencies=[Depends(require_roles("informatique"))])
def update_nature(
    nature_id: int,
    data: NatureUpdate,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    return svc.modifier_nature(
        session, admin.username, nature_id,
        libelle=data.libelle, signale_securite=data.signale_securite,
        suivi_correctif=data.suivi_correctif, actif=data.actif, ordre=data.ordre,
    )


@router.get("/tickets/compteurs", dependencies=[Depends(require_roles("informatique"))])
def ticket_compteurs(session: Session = Depends(get_session)):
    return compter_tickets(session, GLOBAL)


def _conditions_hors_delai(delais: dict[str, int], now: datetime):
    """Equivalent SQL de svc.est_hors_delai : cree_le + attente cumulee < now - delai cible, par criticite (delai par defaut svc.DELAI_PAR_DEFAUT_H).
    Exclut les tickets de correctif actifs (suivis par echeance en jours, pas par delai en heures)."""
    attente = func.make_interval(0, 0, 0, 0, 0, 0, Ticket.duree_attente_sec)
    par_criticite = [
        and_(Ticket.criticite == crit, Ticket.cree_le + attente < now - timedelta(hours=heures))
        for crit, heures in delais.items()
    ]
    autres = and_(Ticket.criticite.notin_(list(delais)), Ticket.cree_le + attente < now - timedelta(hours=svc.DELAI_PAR_DEFAUT_H))
    correctif_actif = exists(
        select(1).where(
            TicketCorrectif.ticket_id == Ticket.id,
            TicketCorrectif.actif == True,  # noqa: E712
        )
    )
    return and_(Ticket.statut.in_(("nouveau", "en_cours")), ~correctif_actif, or_(*par_criticite, autres))


def _securite_a_qualifier():
    """Condition SQL de « Securite a qualifier » : signale par un salarie ou par l'informatique, ou suspecte par l'analyse d'un mail et
    ni qualifiee ni ecartee par l'informatique (« ecartee » ne compte pas ; « != aucune » reste en tete pour l'index partiel). Un ticket compte une fois, quelle que soit la raison (le parent d'une campagne, jamais ses mails regroupes)."""
    return or_(Ticket.niveau_securite == "signale",
               and_(Ticket.niveau_securite == "aucun", Ticket.suspicion_securite != "aucune",
                    Ticket.suspicion_securite != svc.SUSPICION_ECARTEE))


def compter_tickets(session: Session, scope: Scope) -> dict:
    """Compteurs des tickets ouverts calcules par la base (une requete agregee) : aucun ticket n'est charge en memoire."""
    now = utcnow()
    delais = svc.delais_cibles(session)
    ligne = session.exec(
        scope.where(
            select(
                func.count().filter(Ticket.statut == "nouveau"),
                func.count().filter(Ticket.statut == "en_cours"),
                func.count().filter(Ticket.statut == "en_attente"),
                func.count().filter(Ticket.statut == "resolu"),
                func.count().filter(_securite_a_qualifier()),
                func.count().filter(_securite_a_qualifier(), Ticket.nb_mails > 1),
                func.coalesce(func.sum(Ticket.nb_mails).filter(_securite_a_qualifier(), Ticket.nb_mails > 1), 0),
                func.count().filter(_conditions_hors_delai(delais, now)),
            ),
            Ticket.entite_id,
        ).where(
            Ticket.anonymise_le == None,  # noqa: E711
            Ticket.statut.notin_(svc.STATUTS_FINAUX),
        )
    ).one()
    nouveaux, en_cours, en_attente, resolus, securite_a_qualifier, campagnes_a_qualifier, mails_campagnes, hors_delai = ligne
    return {
        "nouveaux": nouveaux,
        "en_cours": en_cours,
        "en_attente": en_attente,
        "resolus": resolus,
        "ouverts": nouveaux + en_cours + en_attente,
        "securite_a_qualifier": securite_a_qualifier,
        "securite_campagnes": campagnes_a_qualifier,
        "securite_campagnes_mails": int(mails_campagnes),
        "hors_delai": hors_delai,
    }


class RechercheTicketsIn(BaseModel):
    """Filtres de la liste des tickets envoyes dans le corps : le terme (souvent un nom de salarie) reste hors de l'adresse."""
    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=80)
    statut: str | None = Field(default=None, max_length=40)
    nature: str | None = Field(default=None, max_length=40)
    criticite: str | None = Field(default=None, max_length=40)
    canal: str | None = Field(default=None, max_length=40)
    niveau_securite: str | None = Field(default=None, max_length=40)
    suspicion_securite: str | None = Field(default=None, max_length=40)
    type_ticket: Literal["demande", "correctif"] | None = None
    user_id: int | None = None
    asset_id: int | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=2_147_483_647)


# Lectures envoyees en POST pour garder le terme de recherche hors de l'adresse : main.py ne les inscrit pas au journal
# d'audit, comme un GET.
LECTURES_PAR_POST = {"/tickets/recherche"}


@router.get("/tickets", dependencies=[Depends(require_roles("informatique", "demandeur"))])
def list_tickets(
    request: Request,
    statut: str | None = None,
    nature: str | None = None,
    criticite: str | None = None,
    canal: str | None = None,
    niveau_securite: str | None = None,
    suspicion_securite: str | None = None,
    type_ticket: Literal["demande", "correctif"] | None = None,
    user_id: int | None = None,
    asset_id: int | None = None,
    q: str | None = Query(default=None, include_in_schema=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=2_147_483_647),
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
):
    """Tickets visibles du compte, filtres sans terme de recherche. Un ?q= est refuse plutot qu'ignore : un ancien client
    recevrait sinon la liste entiere en la croyant filtree. La recherche passe par POST /tickets/recherche."""
    if q is not None:
        raise HTTPException(400, "La recherche de tickets se fait par POST /tickets/recherche : le terme ne doit pas figurer dans l'adresse")
    # Parametre repete : FastAPI garde la derniere valeur, qui passerait la liste fermee. Refuse pour l'informatique ; le salarie
    # l'ignore comme tout le reste (reponse identique, rien ne revele que le filtre existe).
    if ctx[0].role != Role.demandeur and len(request.query_params.getlist("suspicion_securite")) > 1:
        raise HTTPException(422, "Suspicion de sécurité invalide")
    # model_construct : les parametres sont deja valides par Query, et une valeur longue ne doit pas finir en 500.
    filtres = RechercheTicketsIn.model_construct(statut=statut, nature=nature, criticite=criticite, canal=canal, niveau_securite=niveau_securite,
                                                 suspicion_securite=suspicion_securite, type_ticket=type_ticket, user_id=user_id, asset_id=asset_id, limit=limit, offset=offset)
    return _lister_tickets(filtres, ctx, session)


@router.post("/tickets/recherche", dependencies=[Depends(require_roles("informatique")), Depends(plafond_recherche)])
def rechercher_tickets(
    data: RechercheTicketsIn,
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
):
    """Meme liste que GET /tickets, filtree par un terme (reference, titre, nom ou prenom du salarie, marque ou modele).
    POST pour que le terme reste dans le corps : il ne passe ni dans les journaux d'acces (Nginx, uvicorn) ni dans
    l'historique du navigateur. Une lecture, reservee a l'informatique : le portail salarie n'a pas de recherche, la route
    reste hors de la liste blanche du demandeur (refus par defaut)."""
    return _lister_tickets(data, ctx, session)


def _lister_tickets(f: RechercheTicketsIn, ctx, session: Session) -> dict:
    account, dem_user = ctx
    filtres = [Ticket.anonymise_le == None]  # noqa: E711
    if account.role == Role.demandeur:
        # Regle 1 §2 : filtre SQL strict sur user_id, jamais apres chargement
        filtres.append(Ticket.user_id == dem_user.id)
    else:
        if f.canal:
            filtres.append(Ticket.canal == f.canal)
        if f.niveau_securite:
            filtres.append(Ticket.niveau_securite == f.niveau_securite)
        if f.suspicion_securite:
            if f.suspicion_securite not in svc.FILTRES_SUSPICION:
                raise HTTPException(422, "Suspicion de sécurité invalide")
            if f.suspicion_securite == svc.SUSPICION_FILTRE_ACTIVE:
                filtres.append(Ticket.suspicion_securite.in_(svc.SUSPICIONS_ACTIVES))
            else:
                filtres.append(Ticket.suspicion_securite == f.suspicion_securite)
        if f.type_ticket:
            filtres.append(svc.clause_ticket_correctif(f.type_ticket))
        if f.user_id is not None:
            filtres.append(Ticket.user_id == f.user_id)
        if f.asset_id is not None:
            filtres.append(Ticket.asset_id == f.asset_id)
    if f.statut:
        filtres.append(Ticket.statut == f.statut)
    if f.nature:
        if account.role == Role.demandeur:
            nat_filtre = session.exec(select(TicketNature).where(TicketNature.code == f.nature)).first()
            a_ligne_correctif = exists(select(1).where(TicketCorrectif.ticket_id == Ticket.id))
            if svc.est_nature_masquee_portail(nat_filtre, f.nature):
                filtres.append(false())  # meme comportement qu'un code inconnu : 0 resultat
            elif f.nature == "autre":
                codes_masques = set(session.exec(
                    select(TicketNature.code).where(TicketNature.suivi_correctif == True)  # noqa: E712
                ).all())
                codes_masques.add(svc.CODE_NATURE_CORRECTIF_SECURITE)
                filtres.append(or_(Ticket.nature_code.in_(["autre", *codes_masques]), a_ligne_correctif))
            else:
                filtres.append(and_(Ticket.nature_code == f.nature, ~a_ligne_correctif))
        else:
            filtres.append(Ticket.nature_code == f.nature)
    if f.criticite:
        filtres.append(Ticket.criticite == f.criticite)
    ordre = (Ticket.cree_le.desc(), Ticket.id.desc())

    termes = [] if account.role == Role.demandeur else fold(f.q).split()
    if termes:
        # Recherche sans accent ni casse : la cle de comparaison reste calculee en Python (fold), mais sur quelques colonnes
        # seulement (jamais le ticket entier), lues en flux ; la page est ensuite relue par identifiants, filtres reappliques.
        cles = session.exec(
            select(Ticket.id, Ticket.reference, Ticket.titre, Ticket.materiel_marque, Ticket.materiel_modele, User.nom, User.prenom)
            .join(User, User.id == Ticket.user_id, isouter=True)
            .where(*filtres).order_by(*ordre).execution_options(yield_per=500)
        )
        ids = [
            c[0] for c in cles
            if all(terme in fold(" ".join(filter(None, [c[1], c[2], c[5] or "", c[6] or "", c[3], c[4]]))) for terme in termes)
        ]
        total = len(ids)
        ids_page = ids[f.offset:f.offset + f.limit]
        page = []
        if ids_page:
            par_id = {t.id: t for t in session.exec(select(Ticket).where(Ticket.id.in_(ids_page), *filtres)).all()}
            page = [par_id[i] for i in ids_page if i in par_id]
    else:
        # Le total vient de la meme requete que la page (fonction de fenetre) : un seul instantane de la base.
        lignes = session.exec(
            select(Ticket, func.count().over()).where(*filtres).order_by(*ordre).offset(f.offset).limit(f.limit)
        ).all()
        page = [ligne[0] for ligne in lignes]
        if lignes:
            total = lignes[0][1]
        elif f.offset == 0:
            total = 0
        else:  # decalage au-dela de la fin : aucune ligne pour porter le total
            total = session.exec(select(func.count()).select_from(Ticket).where(*filtres)).one()

    if account.role == Role.demandeur:
        pj_max = att_svc.max_fichiers_par_ticket(session)
        natures_map = {n.code: n for n in session.exec(select(TicketNature)).all()}
        ticket_ids = {t.id for t in page if t.id is not None}
        correctif_ids = set(session.exec(
            select(TicketCorrectif.ticket_id).where(TicketCorrectif.ticket_id.in_(ticket_ids))
        ).all()) if ticket_ids else set()
        return {
            "items": [
                _serialize_ticket_portail(t, natures_map=natures_map, a_correctif=(t.id in correctif_ids), pj_max=pj_max)
                for t in page
            ],
            "total": total,
        }

    users_map, accounts_map, assets_map, entites_map, natures_map, correctifs_map = _charger_maps(session, page)
    now = utcnow()
    delais = svc.delais_cibles(session)
    pj_max = att_svc.max_fichiers_par_ticket(session)
    return {
        "items": [
            _serialize_ticket(
                t, users_map=users_map, accounts_map=accounts_map, assets_map=assets_map,
                entites_map=entites_map, natures_map=natures_map, correctifs_map=correctifs_map,
                delais=delais, now=now, pj_max=pj_max,
            )
            for t in page
        ],
        "total": total,
    }


@router.post("/tickets", status_code=201, dependencies=[Depends(require_roles("informatique", "demandeur"))])
def create_ticket(
    data: TicketCreate,
    background: BackgroundTasks,
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
):
    account, dem_user = ctx
    if account.role == Role.demandeur:
        asset_id = data.asset_id
        if asset_id is not None:
            mes_actifs = {a.id for a, _ in actifs_detenus_salarie(session, dem_user.id)}
            if asset_id not in mes_actifs:
                raise HTTPException(404, "Matériel introuvable")
        ticket = svc.creer_ticket(
            session,
            account,
            nature_code=data.nature_code,
            titre=data.titre,
            description=data.description,
            criticite=data.criticite,
            user_id=dem_user.id,
            asset_id=asset_id,
            assignment_id=None,
            assigne_a_account_id=None,
            canal="portail",
            demandeur_verifie=True,
            signaler_securite=data.signaler_securite,
        )
        if ticket.niveau_securite == "signale":
            dests = svc.destinataires_alerte_securite(session)
            if dests:
                background.add_task(
                    svc.alerter_securite_en_fond, ticket.id, ticket.reference, ticket.criticite,
                    "Événement de sécurité signalé", dests,
                )
        natures_map = {n.code: n for n in session.exec(select(TicketNature)).all()}
        a_cor = ticket.id is not None and session.get(TicketCorrectif, ticket.id) is not None
        return _serialize_ticket_portail(ticket, natures_map=natures_map, a_correctif=a_cor,
                                         pj_max=att_svc.max_fichiers_par_ticket(session))

    ticket = svc.creer_ticket(
        session,
        account,
        nature_code=data.nature_code,
        titre=data.titre,
        description=data.description,
        criticite=data.criticite,
        user_id=data.user_id,
        asset_id=data.asset_id,
        assignment_id=data.assignment_id,
        assigne_a_account_id=data.assigne_a_account_id,
        canal="it",
        demandeur_verifie=True,
        signaler_securite=data.signaler_securite,
        materiel_hors_affectation=data.materiel_hors_affectation,
    )
    if ticket.user_id:
        user = session.get(User, ticket.user_id)
        if user and user.email:
            background.add_task(
                svc.envoyer_notification_ticket,
                ticket.id, ticket.reference, ticket.criticite, "Ticket ouvert par l'informatique", user.email,
            )
    if ticket.niveau_securite == "signale":
        dests = svc.destinataires_alerte_securite(session)
        if dests:
            background.add_task(
                svc.alerter_securite_en_fond, ticket.id, ticket.reference, ticket.criticite,
                "Événement de sécurité signalé", dests,
            )
    users_map, accounts_map, assets_map, entites_map, natures_map, correctifs_map = _charger_maps(session, [ticket])
    return _serialize_ticket(
        ticket, users_map=users_map, accounts_map=accounts_map, assets_map=assets_map,
        entites_map=entites_map, natures_map=natures_map, correctifs_map=correctifs_map,
        delais=svc.delais_cibles(session), now=utcnow(), pj_max=att_svc.max_fichiers_par_ticket(session),
    )


@router.get("/tickets/materiel-salarie/{user_id}", dependencies=[Depends(require_roles("informatique"))])
def get_materiel_salarie_it(user_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Materiel actuellement affecte a un salarie (reserve IT, sans PII superflue). Salarie hors perimetre : 404 comme un
    inexistant ; seul le materiel d'une entite du perimetre est montre."""
    user = visible_user(session, scope, user_id)
    return [
        {
            "id": asset.id,
            "identifiant_interne": asset.identifiant_interne,
            "type": asset.type,
            "marque": asset.marque,
            "modele": asset.modele,
            "numero_serie": asset.numero_serie,
        }
        for asset, _ in actifs_detenus_salarie(session, user.id)
        if scope.allows(asset.entite_id)
    ]


@router.get("/tickets/{ticket_id}", dependencies=[Depends(require_roles("informatique", "demandeur"))])
def get_ticket(
    ticket_id: int,
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
):
    account, dem_user = ctx
    stmt = select(Ticket).where(Ticket.id == ticket_id, Ticket.anonymise_le == None)  # noqa: E711
    if account.role == Role.demandeur:
        stmt = stmt.where(Ticket.user_id == dem_user.id)
    ticket = session.exec(stmt).first()
    if not ticket:
        raise HTTPException(404, "Ticket introuvable")

    c_stmt = select(TicketComment).where(TicketComment.ticket_id == ticket.id)
    if account.role == Role.demandeur:
        c_stmt = c_stmt.where(TicketComment.interne == False)  # noqa: E712
    comments = session.exec(c_stmt.order_by(TicketComment.cree_le, TicketComment.id)).all()

    pjs = [
        {
            "id": a.id,
            "display_name": a.display_name,
            "mime_type": a.mime_type,
            "size_bytes": a.size_bytes,
            "sha256": a.sha256,
            "cree_le": a.cree_le.isoformat() if a.cree_le else None,
        }
        for a in att_svc.lister_pieces_jointes(session, "ticket", ticket.id)
    ]

    if account.role == Role.demandeur:
        natures_map = {n.code: n for n in session.exec(select(TicketNature)).all()}
        a_cor = ticket.id is not None and session.get(TicketCorrectif, ticket.id) is not None
        out = _serialize_ticket_portail(ticket, natures_map=natures_map, a_correctif=a_cor,
                                        pj_max=att_svc.max_fichiers_par_ticket(session))
        out["commentaires"] = [
            {
                "id": c.id,
                "auteur": "Vous" if c.auteur_account_id == account.id else "Support informatique",
                "contenu": c.contenu,
                "cree_le": c.cree_le.isoformat() if c.cree_le else None,
            }
            for c in comments
        ]
        out["pieces_jointes"] = pjs
        return out

    users_map, accounts_map, assets_map, entites_map, natures_map, correctifs_map = _charger_maps(session, [ticket])
    c_acc_ids = {c.auteur_account_id for c in comments if c.auteur_account_id and c.auteur_account_id not in accounts_map}
    if c_acc_ids:
        for a in session.exec(select(Account).where(Account.id.in_(c_acc_ids))).all():
            accounts_map[a.id] = a

    out = _serialize_ticket(
        ticket, users_map=users_map, accounts_map=accounts_map, assets_map=assets_map,
        entites_map=entites_map, natures_map=natures_map, correctifs_map=correctifs_map,
        delais=svc.delais_cibles(session), now=utcnow(), pj_max=att_svc.max_fichiers_par_ticket(session),
    )
    out["proposition_ia"] = propositions_ia.lire(session, ticket.id)
    out["commentaires"] = [
        {
            "id": c.id,
            "auteur_account_id": c.auteur_account_id,
            "auteur": (accounts_map[c.auteur_account_id].nom_affiche or accounts_map[c.auteur_account_id].username)
            if c.auteur_account_id in accounts_map else None,
            "interne": c.interne,
            "contenu": c.contenu,
            "cree_le": c.cree_le.isoformat() if c.cree_le else None,
        }
        for c in comments
    ]
    out["pieces_jointes"] = pjs
    return out


@router.put("/tickets/{ticket_id}", dependencies=[Depends(require_roles("informatique"))])
def update_ticket(
    ticket_id: int,
    data: TicketUpdate,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    fields = data.model_fields_set
    avant = session.get(Ticket, ticket_id)
    niveau_avant = avant.niveau_securite if avant else None
    ticket = svc.modifier_ticket(
        session,
        admin,
        ticket_id,
        nature_code=data.nature_code if "nature_code" in fields else None,
        criticite=data.criticite if "criticite" in fields else None,
        importance_choisie_effacer=bool(data.importance_choisie_effacer),
        assigne_a_account_id=data.assigne_a_account_id,
        assigne_fourni="assigne_a_account_id" in fields,
        asset_id=data.asset_id,
        asset_fourni="asset_id" in fields,
        assignment_id=data.assignment_id,
        assignment_fourni="assignment_id" in fields,
        demandeur_verifie=data.demandeur_verifie if "demandeur_verifie" in fields else None,
        materiel_hors_affectation=data.materiel_hors_affectation,
    )
    if niveau_avant == "aucun" and ticket.niveau_securite == "signale":
        dests = svc.destinataires_alerte_securite(session)
        if dests:
            background.add_task(
                svc.alerter_securite_en_fond,
                ticket.id, ticket.reference, ticket.criticite, "Signalement sécurité", dests,
            )
    users_map, accounts_map, assets_map, entites_map, natures_map, correctifs_map = _charger_maps(session, [ticket])
    return _serialize_ticket(
        ticket, users_map=users_map, accounts_map=accounts_map, assets_map=assets_map,
        entites_map=entites_map, natures_map=natures_map, correctifs_map=correctifs_map,
        delais=svc.delais_cibles(session), now=utcnow(), pj_max=att_svc.max_fichiers_par_ticket(session),
    )


def _auteur_apres_attente(session: Session, ctx, verifier_auteur):
    """Le compte qui signe est verrouille puis l'authentification et les droits sont rejoues : une desactivation, un changement
    de role ou un depart passe pendant l'attente est refuse comme a l'entree, avant toute ecriture."""
    svc.retenir_comptes(session, ctx[0].id)
    session.expire_all()
    return demandeur_dep(verifier_auteur(), session)


@router.post("/tickets/{ticket_id}/statut", dependencies=[Depends(require_roles("informatique", "demandeur"))])
def update_ticket_status(
    ticket_id: int,
    data: StatutUpdate,
    background: BackgroundTasks,
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
    verifier_auteur=Depends(revalidation(require_roles("informatique", "demandeur"))),
):
    account, dem_user = _auteur_apres_attente(session, ctx, verifier_auteur)
    ticket = svc.changer_statut(
        session, account, ticket_id, data.statut,
        demandeur_user_id=dem_user.id if dem_user else None,
        scope_appareils=scope if account.role == Role.informatique else None,
    )
    if account.role == Role.demandeur:
        natures_map = {n.code: n for n in session.exec(select(TicketNature)).all()}
        a_cor = ticket.id is not None and session.get(TicketCorrectif, ticket.id) is not None
        return _serialize_ticket_portail(ticket, natures_map=natures_map, a_correctif=a_cor,
                                         pj_max=att_svc.max_fichiers_par_ticket(session))
    if avis := svc.avis_resolution(session, ticket):
        background.add_task(avis)
    users_map, accounts_map, assets_map, entites_map, natures_map, correctifs_map = _charger_maps(session, [ticket])
    return _serialize_ticket(
        ticket, users_map=users_map, accounts_map=accounts_map, assets_map=assets_map,
        entites_map=entites_map, natures_map=natures_map, correctifs_map=correctifs_map,
        delais=svc.delais_cibles(session), now=utcnow(), pj_max=att_svc.max_fichiers_par_ticket(session),
    )


@router.post("/tickets/{ticket_id}/commentaires", status_code=201, dependencies=[Depends(require_roles("informatique", "demandeur"))])
def add_ticket_comment(
    ticket_id: int,
    data: CommentCreate,
    background: BackgroundTasks,
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
    verifier_auteur=Depends(revalidation(require_roles("informatique", "demandeur"))),
):
    account, dem_user = _auteur_apres_attente(session, ctx, verifier_auteur)
    ticket, comment = svc.ajouter_commentaire(
        session, account, ticket_id, contenu=data.contenu, interne=data.interne,
        demandeur_user_id=dem_user.id if dem_user else None,
    )
    if account.role == Role.demandeur:
        dests = svc.destinataires_reponse_salarie(session, ticket)
        if dests:
            background.add_task(
                svc.notifier_it_en_fond,
                ticket.id, ticket.reference, ticket.criticite, "Nouvelle réponse du salarié", dests,
            )
        return {
            "id": comment.id,
            "ticket_id": comment.ticket_id,
            "auteur": "Vous",
            "contenu": comment.contenu,
            "cree_le": comment.cree_le.isoformat() if comment.cree_le else None,
        }
    # Une note interne ne declenche jamais d'e-mail vers le salarie.
    if not comment.interne and ticket.user_id:
        user = session.get(User, ticket.user_id)
        if user and user.email:
            background.add_task(
                svc.envoyer_notification_ticket,
                ticket.id, ticket.reference, ticket.criticite, "Nouvelle réponse de l'informatique", user.email,
            )
    return {
        "id": comment.id,
        "ticket_id": comment.ticket_id,
        "auteur_account_id": comment.auteur_account_id,
        "auteur": account.nom_affiche or account.username,
        "interne": comment.interne,
        "contenu": comment.contenu,
        "cree_le": comment.cree_le.isoformat() if comment.cree_le else None,
    }


@router.post("/tickets/{ticket_id}/pieces-jointes", status_code=201, dependencies=[Depends(require_roles("informatique", "demandeur"))])
def upload_ticket_attachment(
    ticket_id: int,
    file: UploadFile = File(...),
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
    verifier_auteur=Depends(revalidation(require_roles("informatique", "demandeur"))),
):
    account, dem_user = _auteur_apres_attente(session, ctx, verifier_auteur)   # avant tout depot
    stmt = select(Ticket).where(Ticket.id == ticket_id)
    if dem_user is not None:
        stmt = stmt.where(Ticket.user_id == dem_user.id)
    ticket = session.exec(stmt.with_for_update()).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, "Impossible d'ajouter une pièce jointe sur un ticket fermé ou annulé")
    max_read = (att_svc.taille_max_mio(session) * 1024 * 1024) + 1
    data = file.file.read(max_read)
    ticket.maj_le = ticket.maj_publique_le = utcnow()   # valide avec la piece : le ticket est encore tenu
    session.add(ticket)
    att = att_svc.ajouter_piece_jointe(
        session,
        account,
        entity_type="ticket",
        entity_id=ticket.id,
        filename=file.filename,
        data=data,
        target_audit=ticket.reference,
    )
    return {
        "id": att.id,
        "display_name": att.display_name,
        "mime_type": att.mime_type,
        "size_bytes": att.size_bytes,
        "sha256": att.sha256,
        "cree_le": att.cree_le.isoformat() if att.cree_le else None,
    }


@router.get("/tickets/{ticket_id}/pieces-jointes/{pj_id}", dependencies=[Depends(require_roles("informatique", "demandeur"))])
def download_ticket_attachment(
    ticket_id: int,
    pj_id: int,
    ctx=Depends(demandeur_dep),
    session: Session = Depends(get_session),
):
    _, dem_user = ctx
    stmt = select(Ticket).where(Ticket.id == ticket_id, Ticket.anonymise_le == None)  # noqa: E711
    if dem_user is not None:
        stmt = stmt.where(Ticket.user_id == dem_user.id)
    ticket = session.exec(stmt).first()
    if not ticket:
        raise HTTPException(404, "Ticket introuvable")
    return lire_piece_jointe(ticket, pj_id, session)


def lire_piece_jointe(ticket: Ticket, pj_id: int, session: Session, *, neutre: bool = False) -> Response:
    if neutre and ticket.niveau_securite in TICKET_SENSIBLE:
        raise HTTPException(404, "Pièce jointe introuvable")
    att = session.get(Attachment, pj_id)
    if not att or att.entity_type != "ticket" or att.entity_id != ticket.id:
        raise HTTPException(404, "Pièce jointe introuvable")
    data = filestore.read_attachment(att.storage_ref)
    return Response(
        content=data,
        media_type="application/octet-stream" if neutre else att.mime_type,
        headers={
            "Content-Disposition": content_disposition("piece-jointe" if neutre else att.display_name),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.delete("/tickets/{ticket_id}/pieces-jointes/{pj_id}", status_code=204, dependencies=[Depends(require_roles("informatique"))])
def delete_ticket_attachment(
    ticket_id: int,
    pj_id: int,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    ticket = session.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()).first()
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    if ticket.statut in svc.STATUTS_FINAUX:
        raise HTTPException(409, "Impossible de supprimer une pièce jointe sur un ticket fermé ou annulé")
    att = session.get(Attachment, pj_id, with_for_update=True)   # une reprise du stockage ne change plus sa reference
    if not att or att.entity_type != "ticket" or att.entity_id != ticket.id:
        raise HTTPException(404, "Pièce jointe introuvable")
    att_svc.supprimer_piece_jointe(session, admin, att, ticket.reference)


def _serialize_securite(sec: TicketSecurityDetail, niveau_securite: str) -> dict:
    return {
        "ticket_id": sec.ticket_id,
        "niveau_securite": niveau_securite,
        "signale_le": sec.signale_le.isoformat() if sec.signale_le else None,
        "signale_par": sec.signale_par,
        "qualifie_le": sec.qualifie_le.isoformat() if sec.qualifie_le else None,
        "qualification_sec": sec.qualification_sec,
        "qualifie_par_account_id": sec.qualifie_par_account_id,
        "sous_categorie": sec.sous_categorie,
        "escalade_le": sec.escalade_le.isoformat() if sec.escalade_le else None,
        "escalade_par_account_id": sec.escalade_par_account_id,
        "violation_donnees_potentielle": sec.violation_donnees_potentielle,
        "date_decouverte_violation": sec.date_decouverte_violation.isoformat() if sec.date_decouverte_violation else None,
        "notification_dpo_le": sec.notification_dpo_le.isoformat() if sec.notification_dpo_le else None,
        "notification_cnil_requise": sec.notification_cnil_requise,
        "confine_le": sec.confine_le.isoformat() if sec.confine_le else None,
        "cause_racine": sec.cause_racine,
        "actions_correctives": sec.actions_correctives,
    }


@router.get("/tickets/{ticket_id}/securite", dependencies=[Depends(require_roles("informatique"))])
def get_ticket_securite(
    ticket_id: int,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    ticket = session.get(Ticket, ticket_id)
    if not ticket or ticket.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    sec = session.get(TicketSecurityDetail, ticket.id)
    if not sec:
        return {"ticket_id": ticket.id, "niveau_securite": ticket.niveau_securite, "dossier": None}
    resultat = _serialize_securite(sec, ticket.niveau_securite)
    audit_lecture(audit_actor(admin), "ticket_securite_lecture", target=ticket.reference)
    return resultat


@router.put("/tickets/{ticket_id}/securite", dependencies=[Depends(require_roles("informatique"))])
def put_ticket_securite(
    ticket_id: int,
    data: SecuriteDetailUpdate,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    sec = svc.modifier_dossier_securite(
        session,
        admin,
        ticket_id,
        fields_set=data.model_fields_set,
        sous_categorie=data.sous_categorie,
        violation_donnees_potentielle=data.violation_donnees_potentielle,
        date_decouverte_violation=data.date_decouverte_violation,
        notification_dpo_le=data.notification_dpo_le,
        notification_cnil_requise=data.notification_cnil_requise,
        confine_le=data.confine_le,
        cause_racine=data.cause_racine,
        actions_correctives=data.actions_correctives,
    )
    ticket = session.get(Ticket, ticket_id)
    return _serialize_securite(sec, ticket.niveau_securite)


@router.post("/tickets/{ticket_id}/securite/niveau", dependencies=[Depends(require_roles("informatique"))])
def post_ticket_securite_niveau(
    ticket_id: int,
    data: SecuriteNiveauUpdate,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
    verifier_auteur=Depends(revalidation(require_roles("informatique"))),
):
    avant = session.get(Ticket, ticket_id)
    niveau_avant = avant.niveau_securite if avant else None
    ticket, sec = svc.changer_niveau_securite(
        session, admin, ticket_id, data.niveau_securite, sous_categorie=data.sous_categorie, verifier_auteur=verifier_auteur,
    )
    evt = svc.evenement_montee_securite(niveau_avant, ticket.niveau_securite)
    if evt:
        dests = svc.destinataires_alerte_securite(session)
        if dests:
            background.add_task(
                svc.alerter_securite_en_fond, ticket.id, ticket.reference, ticket.criticite, evt, dests,
            )
    return _serialize_securite(sec, ticket.niveau_securite)


@router.delete("/tickets/{ticket_id}/securite/suspicion", dependencies=[Depends(require_roles("informatique"))])
def delete_ticket_suspicion(
    ticket_id: int,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    """Ecarte la suspicion posee par l'analyse d'un mail (elle passe a « ecartee », tenue pour toute la campagne) : l'informatique a
    verifie, il n'y a rien a qualifier. Pour confirmer une
    alerte reelle, l'informatique qualifie le ticket (POST /tickets/{id}/securite/niveau), ce qui remplace aussi la suspicion."""
    ticket, ancienne = svc.effacer_suspicion_securite(session, admin, ticket_id)
    return {"ticket_id": ticket.id, "suspicion_securite": ticket.suspicion_securite, "suspicion_precedente": ancienne}


def _exiger_ticket(ticket_id: int, session: Session) -> Ticket:
    """404 au corps identique a celui d'un compte sans droit (require_roles_or_404)."""
    ticket = session.get(Ticket, ticket_id)
    if ticket is None or ticket.anonymise_le is not None:
        raise HTTPException(404, "Not Found")
    return ticket


@router.get("/tickets/{ticket_id}/correctif", dependencies=[Depends(require_roles_or_404("informatique"))])
def get_ticket_correctif(ticket_id: int, session: Session = Depends(get_session)):
    return correctifs.lire_fiche(session, _exiger_ticket(ticket_id, session))


@router.put("/tickets/{ticket_id}/correctif")
def put_ticket_correctif(
    ticket_id: int,
    data: CorrectifFicheUpdate,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles_or_404("informatique")),
    scope: Scope = Depends(scope_dep),
):
    _exiger_ticket(ticket_id, session)
    return correctifs.modifier_fiche(session, admin, ticket_id, data.model_dump(exclude_unset=True),
                                     scope_appareils=scope, taches=background)


@router.post("/tickets/{ticket_id}/correctif/actualisation")
def actualiser_ticket_correctif(
    ticket_id: int,
    data: ActualisationIn,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles_or_404("informatique")),
):
    _exiger_ticket(ticket_id, session)
    return correctifs.actualiser(session, ticket_id, appliquer=data.appliquer, empreinte=data.empreinte,
                                 acteur=audit_actor(admin), cle=cle_compte(admin))


def _ticket_et_proposition(session: Session, ticket: Ticket) -> dict:
    users_map, accounts_map, assets_map, entites_map, natures_map, correctifs_map = _charger_maps(session, [ticket])
    out = _serialize_ticket(
        ticket, users_map=users_map, accounts_map=accounts_map, assets_map=assets_map,
        entites_map=entites_map, natures_map=natures_map, correctifs_map=correctifs_map,
        delais=svc.delais_cibles(session), now=utcnow(), pj_max=att_svc.max_fichiers_par_ticket(session),
    )
    out["proposition_ia"] = propositions_ia.lire(session, ticket.id)
    return out


@router.post("/tickets/{ticket_id}/proposition/appliquer")
def appliquer_proposition(
    ticket_id: int,
    data: AppliquerPropositionIn,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles_or_404("informatique")),
):
    champs = data.champs.model_dump(exclude_unset=True)
    return _ticket_et_proposition(session, propositions_ia.appliquer(session, admin, ticket_id, data.version, champs))


@router.post("/tickets/{ticket_id}/proposition/ecarter")
def ecarter_proposition(
    ticket_id: int,
    data: DecisionPropositionIn,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles_or_404("informatique")),
):
    return _ticket_et_proposition(session, propositions_ia.ecarter(session, admin, ticket_id, data.version))


@router.post("/tickets/{ticket_id}/proposition/retablir-titre")
def retablir_titre_proposition(
    ticket_id: int,
    data: DecisionPropositionIn,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles_or_404("informatique")),
):
    return _ticket_et_proposition(session, propositions_ia.retablir_titre(session, admin, ticket_id, data.version))


@router.get("/parametres/tickets", dependencies=[Depends(require_roles("informatique"))])
def get_tickets_parametres(session: Session = Depends(get_session)):
    return svc.charger_parametres(session)


@router.put("/parametres/tickets", dependencies=[Depends(require_roles("informatique"))])
def put_tickets_parametres(
    data: TicketsParametresUpdate,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    return svc.sauver_parametres(
        session,
        admin.username,
        data.cloture_auto_jours,
        data.delais_cibles_heures,
        pj_taille_max_mio=data.pj_taille_max_mio,
        pj_plafond_global_mio=data.pj_plafond_global_mio,
        pj_max_par_ticket=data.pj_max_par_ticket,
        campagne_fenetre_heures=data.campagne_fenetre_heures,
        campagne_seuil=data.campagne_seuil,
        correctif_delai_court_jours=data.correctif_delai_court_jours,
        correctif_delai_long_jours=data.correctif_delai_long_jours,
        correctif_alerte_avant_jours=data.correctif_alerte_avant_jours,
        correctif_import_certfr=data.correctif_import_certfr,
        correctif_certfr_hote=data.correctif_certfr_hote,
        correctif_veille_certfr=data.correctif_veille_certfr,
        correctif_veille_mots=data.correctif_veille_mots,
        correctif_veille_intervalle_heures=data.correctif_veille_intervalle_heures,
        correctif_veille_alerte_heures=data.correctif_veille_alerte_heures,
        correctif_veille_conservation_jours=data.correctif_veille_conservation_jours,
        correctif_veille_conservation_jours_actuelle=data.correctif_veille_conservation_jours_actuelle,
        correctif_veille_fiches_max=data.correctif_veille_fiches_max,
    )
