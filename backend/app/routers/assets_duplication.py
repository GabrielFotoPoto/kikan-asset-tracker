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

"""Duplication d'un materiel depuis l'ecran (issue #554). Regles et textes : duplication_materiel.py.

Routeur a part de assets.py : l'ecriture du parc est reservee a l'informatique, et tout autre role recoit 404 (la route
ne revele pas son existence), alors que writer_guard d'assets.py repond 403.
"""
from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from ..audit import audit
from ..auth import get_current_account, require_roles_or_404
from ..db import get_session
from ..duplication_materiel import DuplicationIn, DuplicationOut, LignesInvalides, dupliquer, refus_lignes, trace
from ..models import Account
from ..scope import Scope, scope_dep
from .assets import visible_asset

router = APIRouter(prefix="/assets", tags=["assets"], dependencies=[Depends(require_roles_or_404("informatique"))])

VALEUR_PRISE = "Une valeur vient d'être utilisée par une autre saisie : relancez la duplication."


@router.post("/{asset_id}/duplication", response_model=DuplicationOut, status_code=201)
def dupliquer_materiel(data: DuplicationIn, asset_id: int = Path(ge=1, le=2_147_483_647), session: Session = Depends(get_session),
                       scope: Scope = Depends(scope_dep), account: Account = Depends(get_current_account)):
    modele = visible_asset(session, scope, asset_id)
    try:
        crees = dupliquer(session, modele, data, permet=scope.allows, source="manuel")
        session.commit()
    except LignesInvalides as exc:
        session.rollback()
        return refus_lignes(exc)
    except IntegrityError as exc:   # valeur prise au meme instant par une autre requete : tout est annule
        session.rollback()
        raise HTTPException(409, VALEUR_PRISE) from exc
    audit(account.username, "duplication_materiel", target=f"assets/{modele.id}", detail=trace(modele, crees, data.copier_notes))
    return {"crees": [{"id": a.id, "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne} for a in crees]}
