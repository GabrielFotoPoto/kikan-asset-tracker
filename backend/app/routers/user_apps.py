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

"""Acces applicatifs d'un salarie (relation plusieurs-a-plusieurs).

Attribuables par RH ou informatique (A.5.18). Regles communes avec l'API /v1 (acces_service, lot 0d-5).
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session

from .. import acces_service, integration
from ..acces_regles import NOTE_MAX, detail_journal
from ..arrivees import Refus
from ..audit import ecrire_dans_session
from ..auth import client_ip, get_current_account, writer_guard
from ..scope import Scope, scope_dep, visible_user, visible_user_verrouille
from ..db import get_session
from ..models import Account
from ..resultats import SUPPRIME

router = APIRouter(
    tags=["acces-applicatifs"],
    dependencies=[Depends(writer_guard("rh", "informatique"))],
)


class AccesInput(BaseModel):
    application_id: int
    acces: bool = True
    note: str | None = Field(default=None, max_length=NOTE_MAX)

    @field_validator("note")
    @classmethod
    def _note(cls, v: str | None) -> str | None:
        """Comme /v1 : espaces et caracteres de controle reduits, une note vide devient null."""
        return integration.clean(v, NOTE_MAX)


def _role(account: Account) -> str:
    return getattr(account.role, "value", account.role)


def _tracer(session: Session, request: Request, account: Account, action: str, acces_id: int, detail: str) -> None:
    """Dans la transaction de l'ecriture : ni acces change sans sa trace, ni trace d'une operation refusee."""
    ecrire_dans_session(session, account.username, action, target=f"acces_applicatifs/{acces_id}", ip=client_ip(request), detail=detail)


@router.get("/users/{user_id}/applications")
def list_acces(user_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    visible_user(session, scope, user_id)
    return [
        {
            "id": r.id,
            "application_id": r.application_id,
            "application_nom": app.nom if app else "?",
            "acces": r.acces,
            "note": r.note,
            "attribue_par": r.attribue_par,
            "date_maj": r.date_maj.isoformat() if r.date_maj else None,
        }
        for r, app in acces_service.acces_du_salarie(session, user_id)
    ]


@router.post("/users/{user_id}/applications", status_code=201)
def set_acces(
    request: Request,
    user_id: int,
    data: AccesInput,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    user = visible_user_verrouille(session, scope, user_id)
    try:
        ecrit = acces_service.attribuer(session, scope, user, data.application_id, data.acces, data.note,
                                        profil=_role(account), par=account.username)
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    _tracer(session, request, account, "acces_applicatif", ecrit.ligne.id,
            detail_journal(ecrit.resultat, user_id=user_id, application_id=data.application_id, avant=ecrit.precedent,
                           apres=(data.acces, data.note)))
    session.commit()
    session.refresh(ecrit.ligne)
    return ecrit.ligne


@router.delete("/user-applications/{ua_id}", status_code=204)
def delete_acces(request: Request, ua_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                 account: Account = Depends(get_current_account)):
    try:
        retire = acces_service.retirer(session, scope, ua_id, profil=_role(account))
    except Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    _tracer(session, request, account, "acces_applicatif_retrait", ua_id,
            detail_journal(SUPPRIME, user_id=retire["user"].id, application_id=retire["application_id"],
                           avant=(retire["acces"], retire["note"]), apres=None))
    session.commit()
