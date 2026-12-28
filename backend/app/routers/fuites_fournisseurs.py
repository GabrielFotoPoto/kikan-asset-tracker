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
"""Routes navigateur de la veille fuites fournisseurs (lot FB.2 Partie A).

Reservees au role informatique : tout autre role recoit un 404 uniforme avant toute lecture
(require_roles_or_404). Aucun equivalent /v1 dans ce lot.
"""
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from sqlmodel import Session

from .. import fuites_fournisseurs_service as service
from .. import fuites_fournisseurs_tickets as ticket_service
from .. import tickets as tickets_svc
from ..auth import client_ip, require_roles_or_404
from ..db import get_session
from ..models import Account, HorodatageUTC
from ..scope import Scope, scope_dep

router = APIRouter(prefix="/fuites-fournisseurs", tags=["fuites-fournisseurs"])
INFORMATIQUE = require_roles_or_404("informatique")

IdPositif = Annotated[int, Field(ge=1, le=2_147_483_647)]
IdChemin = Annotated[int, Path(ge=1, le=2_147_483_647)]


class VeilleFuitesOut(BaseModel):
    active: bool
    source_url: str
    derniere_lecture: HorodatageUTC | None
    derniere_tentative: HorodatageUTC | None
    erreur: str | None
    derniere_erreur_le: HorodatageUTC | None
    alerte_panne: bool
    ignores: int
    ignorees: int
    trou_possible: bool
    entrees_manquees: bool
    entrees_manquees_detecte_le: HorodatageUTC | None
    entrees_manquees_depuis: HorodatageUTC | None
    intervalle_heures: int
    alerte_heures: int
    conservation_decision_jours: int
    conservation_sans_decision_jours: int
    bandeau_manquees_jours: int


class CompteursPropositionsOut(BaseModel):
    a_valider: int
    ecarte: int
    ticket_cree: int


class PropositionFuiteOut(BaseModel):
    id: int
    titre: str
    niveau: Literal["confirmed", "confirmed_provider", "credible", "potential_provider", "non_confirme"]
    confirme: bool
    mention_niveau: str
    publie_le: HorodatageUTC
    lu_le: HorodatageUTC
    fournisseur_touche: str
    fournisseur_id: int | None
    lien: str | None
    statut: Literal["a_valider", "ecarte", "ticket_cree"]
    traite_le: HorodatageUTC | None
    ticket_id: int | None


class PropositionsFuitesOut(BaseModel):
    veille: VeilleFuitesOut
    compteurs: CompteursPropositionsOut
    total: int
    lignes: list[PropositionFuiteOut]


class IdsPropositionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[IdPositif] = Field(min_length=1, max_length=service.IDS_PAR_APPEL_MAX)


class FournisseurIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=service.NOM_MIN, max_length=service.NOM_MAX)
    alias: list[str] = Field(default_factory=list, max_length=service.ALIAS_MAX)


class FournisseurMajIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: Optional[str] = Field(default=None, min_length=service.NOM_MIN, max_length=service.NOM_MAX)
    alias: Optional[list[str]] = Field(default=None, max_length=service.ALIAS_MAX)


class FournisseurOut(BaseModel):
    id: int
    nom: str
    alias: list[str]
    cree_le: HorodatageUTC
    maj_le: HorodatageUTC


class FournisseursListeOut(BaseModel):
    total: int
    fournisseurs: list[FournisseurOut]


class SuggestionFournisseurOut(BaseModel):
    nom: str
    source: Literal["application", "materiel", "edr"]


class SuggestionsListeOut(BaseModel):
    total: int
    suggestions: list[SuggestionFournisseurOut]


class ReglagesFuitesOut(BaseModel):
    active: bool
    intervalle_heures: int
    alerte_heures: int
    conservation_decision_jours: int
    conservation_sans_decision_jours: int
    bandeau_manquees_jours: int


class ReglagesFuitesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: Optional[StrictBool] = None
    intervalle_heures: Optional[StrictInt] = Field(default=None, ge=1, le=168)
    alerte_heures: Optional[StrictInt] = Field(default=None, ge=6, le=336)
    conservation_decision_jours: Optional[StrictInt] = Field(default=None, ge=7, le=730)
    conservation_sans_decision_jours: Optional[StrictInt] = Field(default=None, ge=7, le=730)
    bandeau_manquees_jours: Optional[StrictInt] = Field(default=None, ge=1, le=30)


class TicketPropositionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    titre: str = Field(min_length=1, max_length=200)
    entite_id: Optional[IdPositif] = None
    criticite: Literal["faible", "moyenne", "haute", "critique"]

    @field_validator("titre")
    @classmethod
    def _normaliser_titre(cls, v: str) -> str:
        propre = " ".join(v.split())
        if not propre:
            raise ValueError("Le titre ne peut pas être vide")
        return propre


class TicketPropositionOut(BaseModel):
    ticket_id: int
    deja_cree: bool


class ActionTicketOut(BaseModel):
    id: int
    code: str
    fait: bool
    fait_le: HorodatageUTC | None
    fait_par: str | None


class ActionsTicketListeOut(BaseModel):
    actions: list[ActionTicketOut]


class ActionTicketMajIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fait: StrictBool


@router.get("/propositions", response_model=PropositionsFuitesOut)
def lister_propositions(
    statut: Literal["a_valider", "ecarte", "ticket_cree"] = "a_valider",
    niveau: Literal["confirmed", "confirmed_provider", "credible", "potential_provider", "non_confirme"] | None = Query(None),
    tri: Literal["date_desc", "date_asc", "niveau"] = "date_desc",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=1_000_000),
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    return service.lister_propositions(session, statut=statut, niveau=niveau, tri=tri, limit=limit, offset=offset)


@router.post("/propositions/ecarter")
def ecarter_propositions(
    request: Request,
    data: IdsPropositionsIn,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    try:
        nombre = service.ecarter_propositions(
            session, data.ids, account.id, acteur=account.username, ip=client_ip(request)
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {"ecartes": nombre}


@router.post("/propositions/retablir")
def retablir_propositions(
    request: Request,
    data: IdsPropositionsIn,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    try:
        nombre = service.retablir_propositions(
            session, data.ids, acteur=account.username, ip=client_ip(request)
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {"retablis": nombre}


@router.get("/fournisseurs", response_model=FournisseursListeOut)
def lister_fournisseurs(
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    return service.lister_fournisseurs(session)


@router.post("/fournisseurs", status_code=201, response_model=FournisseurOut)
def creer_fournisseur(
    request: Request,
    data: FournisseurIn,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    try:
        res = service.creer_fournisseur(
            session, nom=data.nom, alias=data.alias, acteur=account.username, ip=client_ip(request)
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return res


@router.put("/fournisseurs/{fournisseur_id}", response_model=FournisseurOut)
def modifier_fournisseur(
    request: Request,
    fournisseur_id: IdChemin,
    data: FournisseurMajIn,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    try:
        res = service.modifier_fournisseur(
            session,
            fournisseur_id,
            nom=data.nom,
            alias=data.alias,
            acteur=account.username,
            ip=client_ip(request),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return res


@router.delete("/fournisseurs/{fournisseur_id}", status_code=204)
def supprimer_fournisseur(
    request: Request,
    fournisseur_id: IdChemin,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    try:
        service.supprimer_fournisseur(
            session, fournisseur_id, acteur=account.username, ip=client_ip(request)
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@router.get("/suggestions", response_model=SuggestionsListeOut)
def lister_suggestions(
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    return service.lister_suggestions(session, scope)


@router.get("/reglages", response_model=ReglagesFuitesOut)
def lire_reglages(
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    return service.lire_reglages(session)


@router.put("/reglages", response_model=ReglagesFuitesOut)
def modifier_reglages(
    request: Request,
    data: ReglagesFuitesIn,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    valeurs = data.model_dump(exclude_unset=True)
    try:
        res = service.enregistrer_reglages(session, valeurs, acteur=account.username, ip=client_ip(request))
        session.commit()
    except Exception:
        session.rollback()
        raise
    return res


@router.post(
    "/propositions/{id}/ticket",
    status_code=201,
    response_model=TicketPropositionOut,
    responses={200: {"model": TicketPropositionOut, "description": "Un ticket existe deja pour cette proposition"}},
)
def creer_ticket_proposition(
    id: IdChemin,
    data: TicketPropositionIn,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    try:
        ticket, deja_cree = ticket_service.creer_ticket_depuis_proposition(
            session,
            id,
            account,
            titre=data.titre,
            entite_id=data.entite_id,
            criticite=data.criticite,
            ip=client_ip(request),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    if deja_cree:
        response.status_code = 200
    else:
        dests = tickets_svc.destinataires_alerte_securite(session)
        if dests:
            background.add_task(
                tickets_svc.alerter_securite_en_fond,
                ticket.id,
                ticket.reference,
                ticket.criticite,
                tickets_svc.EVT_SIGNALE,
                dests,
            )
    return {"ticket_id": ticket.id, "deja_cree": deja_cree}


@router.get("/tickets/{ticket_id}/actions", response_model=ActionsTicketListeOut)
def lister_actions_ticket(
    ticket_id: IdChemin,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    return {"actions": ticket_service.lister_actions_ticket(session, ticket_id)}


@router.put("/tickets/{ticket_id}/actions/{id}", response_model=ActionTicketOut)
def modifier_action_ticket(
    ticket_id: IdChemin,
    id: IdChemin,
    request: Request,
    data: ActionTicketMajIn,
    account: Account = Depends(INFORMATIQUE),
    session: Session = Depends(get_session),
):
    try:
        res = ticket_service.mettre_a_jour_action(
            session, ticket_id, id, data.fait, account, ip=client_ip(request)
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return res
