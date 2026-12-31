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
"""Routes en lecture seule des changements EDR (lot Changements EDR, PR 1/10).

Reservees au role informatique : tout autre role recoit un 404 neutre (require_roles_or_404).
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlmodel import Session

from .. import edr_changements as svc
from ..auth import require_roles_or_404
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
