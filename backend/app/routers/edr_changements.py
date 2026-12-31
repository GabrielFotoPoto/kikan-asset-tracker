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
"""Routes des changements EDR (lot Changements EDR, PR 1 et PR 2).

Reservees au role informatique : tout autre role recoit un 404 neutre (require_roles_or_404).
Aucune route d'ecriture dans /v1.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session

from .. import anti_flood, edr_changements as svc
from ..auth import client_ip, require_roles_or_404
from ..db import get_session
from ..models import Account
from ..scope import Scope, scope_dep

router = APIRouter(prefix="/edr", tags=["edr"])
INFORMATIQUE = require_roles_or_404("informatique")
IdMateriel = Annotated[int, Path(ge=1, le=2_147_483_647)]


@router.get("/changements", response_model=svc.ChangementsEdrOut)
def lister_changements_edr(
    genre: svc.GenreChangement | None = Query(None),
    categorie: svc.CategorieMachine | None = Query(None),
    inclure_masquees: bool = Query(False),
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    return svc.calculer_changements(
        session,
        scope,
        genre_filtre=genre,
        categorie_filtre=categorie,
        inclure_masquees=inclure_masquees,
    )


@router.get("/materiel/{asset_id}/vu-par-edr", response_model=svc.VuParEdrOut)
def lire_vu_par_edr(
    asset_id: IdMateriel,
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    return svc.vu_par_edr(session, asset_id, scope)


@router.post(
    "/changements/accepter",
    response_model=svc.BilanAcceptationEdrOut,
    responses={409: {"model": svc.BilanAcceptationEdrOut}},
)
def accepter_changements_edr(
    request: Request,
    data: svc.AccepterChangementsEdrIn,
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    if not scope.globale:
        raise HTTPException(404, "Not Found")
    if not anti_flood.consommer(f"edr_changements_accepter:{account.id}", svc.ACCEPTATIONS_PAR_HEURE):
        raise HTTPException(429, "Trop d'acceptations de changements EDR dans l'heure : réessayez plus tard.")
    code, bilan = svc.accepter_changements(
        session,
        data,
        scope,
        acteur=account.username,
        account_id=int(account.id),
        ip=client_ip(request),
    )
    return JSONResponse(status_code=code, content=bilan.model_dump())


@router.post("/changements/ignorer", response_model=list[svc.DecisionEdrOut])
def ignorer_changements_edr(
    request: Request,
    data: svc.DecisionChangementsEdrIn,
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    if not anti_flood.consommer(f"edr_changements_decisions:{account.id}", svc.DECISIONS_PAR_HEURE):
        raise HTTPException(429, "Trop de décisions sur les changements EDR dans l'heure : réessayez plus tard.")
    return svc.enregistrer_decisions(
        session,
        data,
        "ignore",
        scope,
        acteur=account.username,
        account_id=int(account.id),
        ip=client_ip(request),
    )


@router.post("/changements/plus-tard", response_model=list[svc.DecisionEdrOut])
def reporter_changements_edr(
    request: Request,
    data: svc.DecisionChangementsEdrIn,
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    if not anti_flood.consommer(f"edr_changements_decisions:{account.id}", svc.DECISIONS_PAR_HEURE):
        raise HTTPException(429, "Trop de décisions sur les changements EDR dans l'heure : réessayez plus tard.")
    return svc.enregistrer_decisions(
        session,
        data,
        "plus_tard",
        scope,
        acteur=account.username,
        account_id=int(account.id),
        ip=client_ip(request),
    )


@router.get("/changements/decisions", response_model=list[svc.DecisionEdrOut])
def lister_decisions_edr(
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    return svc.lister_decisions(session, scope)


@router.post("/changements/decisions/retablir", response_model=svc.RetablirDecisionsEdrOut)
def retablir_decisions_edr(
    request: Request,
    data: svc.RetablirDecisionsEdrIn,
    account: Account = Depends(INFORMATIQUE),
    scope: Scope = Depends(scope_dep),
    session: Session = Depends(get_session),
):
    if not anti_flood.consommer(f"edr_changements_decisions:{account.id}", svc.DECISIONS_PAR_HEURE):
        raise HTTPException(429, "Trop de décisions sur les changements EDR dans l'heure : réessayez plus tard.")
    nb = svc.retablir_decisions(
        session,
        data.ids,
        scope,
        acteur=account.username,
        ip=client_ip(request),
    )
    return svc.RetablirDecisionsEdrOut(nb_retablies=nb)
