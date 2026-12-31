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

"""Routes internes des avis CERT-FR proposes par la veille (session navigateur, informatique seule).

Tout autre role recoit le meme 404 avant toute lecture, que la reference existe ou non. Ecarter et retablir sont des gestes
humains : aucun equivalent /v1.
"""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlmodel import Session

from .. import certfr_veille_service as service, correctifs_import, edr_propositions, tickets as svc
from ..audit import audit
from ..auth import client_ip, require_roles_or_404
from ..db import get_session
from ..models import Account, HorodatageUTC, TicketCorrectif
from ..scope import Scope, scope_dep
from .correctifs import cle_compte

router = APIRouter(prefix="/correctifs/avis", tags=["veille-certfr"])

MOTIF_REFERENCE = r"^CERTFR-[0-9]{4}-(AVI|ALE)-[0-9]{3,6}$"
ReferenceAvis = Annotated[str, StringConstraints(pattern=MOTIF_REFERENCE)]


class ReferencesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    references: list[ReferenceAvis] = Field(min_length=1, max_length=service.REFERENCES_PAR_APPEL_MAX)


class NonLusOut(BaseModel):
    nombre: int
    au_moins: bool
    references: list[str]
    url_liste: str | None


class VeilleOut(BaseModel):
    active: bool
    derniere_lecture: HorodatageUTC | None
    erreur: str | None
    ignores: int = Field(description="Avis non retenus par les produits suivis a la derniere lecture ; jamais enregistres")
    non_lus: NonLusOut
    intervalle_heures: int = Field(description="Heures entre deux lectures des flux")
    conservation_jours: int = Field(description="Jours de conservation d'un avis traite")


class AvisProposeOut(BaseModel):
    reference: str
    type: Literal["avis", "alerte"]
    titre: str
    resume: str
    publie_le: date
    lu_le: HorodatageUTC
    statut: str
    traite_le: HorodatageUTC | None
    lien: str


class AvisProposesOut(BaseModel):
    veille: VeilleOut
    total: int
    lignes: list[AvisProposeOut]


class TicketAvisOut(BaseModel):
    ticket_id: int
    reference: str
    echeance: date
    avis_importe: bool
    statut: str
    suivi_actif: bool


@router.get("", response_model=AvisProposesOut)
def lister_avis(
    statut: Literal["a_valider", "ecarte"] = "a_valider",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=1_000_000),
    account: Account = Depends(require_roles_or_404("informatique")),
    session: Session = Depends(get_session),
):
    return service.lister(session, statut, limit=limit, offset=offset)


def _tracer(acteur: str, action: str, references: list[str]) -> None:
    for reference in sorted(set(references)):
        audit(acteur, action, target=reference)


@router.post("/compteurs-edr", response_model=edr_propositions.CompteursAvisEdrOut)
def compteurs_edr_avis(
    request: Request,
    data: ReferencesIn,
    account: Account = Depends(require_roles_or_404("informatique")),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    return edr_propositions.compter_avis_edr(
        session,
        account,
        data.references,
        scope=scope,
        ip=client_ip(request),
    )


@router.post("/ecarter")
def ecarter_avis(
    data: ReferencesIn,
    account: Account = Depends(require_roles_or_404("informatique")),
    session: Session = Depends(get_session),
):
    nombre = service.ecarter(session, data.references, account.id)
    acteur = account.username
    session.commit()
    _tracer(acteur, "certfr_avis_ecarte", data.references)
    return {"ecartes": nombre}


@router.post("/retablir")
def retablir_avis(
    data: ReferencesIn,
    account: Account = Depends(require_roles_or_404("informatique")),
    session: Session = Depends(get_session),
):
    nombre = service.retablir(session, data.references)
    acteur = account.username
    session.commit()
    _tracer(acteur, "certfr_avis_retabli", data.references)
    return {"retablis": nombre}


@router.post("/{reference}/ticket", status_code=201, response_model=TicketAvisOut,
             responses={200: {"model": TicketAvisOut, "description": "Un ticket non annule portait deja la reference : rien de cree"}})
def creer_ticket_avis(
    response: Response,
    reference: str = Path(pattern=MOTIF_REFERENCE),
    account: Account = Depends(require_roles_or_404("informatique")),
    session: Session = Depends(get_session),
):
    acteur = svc.audit_actor(account)
    ticket, preparation = service.creer_ticket(session, account, reference, cle=cle_compte(account))
    session.commit()
    session.refresh(ticket)
    correctif = session.get(TicketCorrectif, ticket.id)
    if preparation is None:
        response.status_code = 200
        audit(acteur, "certfr_avis_ticket_existant", target=reference, detail=ticket.reference)
    else:
        correctifs_import.tracer_creation(acteur, ticket, preparation)
    return {"ticket_id": ticket.id, "reference": ticket.reference, "echeance": correctif.echeance_le,
            "avis_importe": correctif.avis_copie is not None, "statut": ticket.statut, "suivi_actif": correctif.actif}
