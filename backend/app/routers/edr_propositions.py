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
"""Routes des propositions EDR sur un ticket de correctif (lot E3a).

Reservees au role informatique (404 neutre pour tout autre compte).
"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlmodel import Session

from .. import edr_propositions as propositions
from ..auth import client_ip, require_roles_or_404
from ..db import get_session
from ..models import Account
from ..scope import Scope, scope_dep

router = APIRouter(tags=["tickets", "edr"])

_informatique = require_roles_or_404("informatique")
IdTicket = Annotated[int, Path(ge=1, le=2_147_483_647)]


@router.get("/tickets/{ticket_id}/correctif/propositions-edr", response_model=propositions.PropositionsEdrOut)
def get_propositions_edr(
    request: Request,
    ticket_id: IdTicket,
    page: int = Query(1, ge=1, le=10_000),
    par_page: int = Query(propositions.PAR_PAGE_DEFAUT, ge=1, le=propositions.PAR_PAGE_MAX),
    niveau: Literal["concerne_cve", "a_verifier_produit"] | None = Query(None),
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
    admin: Account = Depends(_informatique),
):
    return propositions.lister_propositions(
        session,
        admin,
        ticket_id,
        scope=scope,
        page=page,
        par_page=par_page,
        niveau_filtre=niveau,
        ip=client_ip(request),
    )


@router.post("/tickets/{ticket_id}/correctif/propositions-edr/ajouter", response_model=propositions.AjoutPropositionsEdrOut)
def post_propositions_edr_ajouter(
    request: Request,
    ticket_id: IdTicket,
    data: propositions.AjoutPropositionsEdrIn,
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
    admin: Account = Depends(_informatique),
):
    return propositions.ajouter_propositions(
        session,
        admin,
        ticket_id,
        scope=scope,
        machine_edr_ids=data.machine_edr_ids,
        pilote=data.pilote,
        ip=client_ip(request),
    )
