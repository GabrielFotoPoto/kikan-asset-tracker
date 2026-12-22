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

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlmodel import Session

from .. import certfr_veille_service as service
from ..audit import audit
from ..auth import require_roles_or_404
from ..db import get_session
from ..models import Account, HorodatageUTC

router = APIRouter(prefix="/correctifs/avis", tags=["veille-certfr"])

ReferenceAvis = Annotated[str, StringConstraints(pattern=r"^CERTFR-[0-9]{4}-(AVI|ALE)-[0-9]{3,6}$")]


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
    non_lus: NonLusOut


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
