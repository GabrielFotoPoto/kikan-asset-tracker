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
"""Import d'un avis CERT-FR a l'ecran : apercu, creation du ticket, essai d'une adresse (informatique seule, 404 sinon).

La reference voyage dans le corps, jamais dans l'adresse. Les corps sont partages avec les routes /v1.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from .. import correctifs_import as service, tickets as svc
from ..auth import require_roles_or_404
from ..db import get_session
from ..models import Account

router = APIRouter(prefix="/correctifs", tags=["correctifs"])


class ApercuCorrectifIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference: str = Field(max_length=512, description="CERTFR-AAAA-AVI-NNNN, CERTFR-AAAA-ALE-NNN ou lien https de l'avis")


class CorrectifImportIn(ApercuCorrectifIn):
    titre: str | None = Field(default=None, max_length=service.TITRE_TICKET_MAX,
                              description="Titre du ticket ; par defaut celui de l'avis")


class ActualisationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appliquer: bool = Field(default=False, description="Faux : montrer les differences sans rien ecrire")
    empreinte: str | None = Field(default=None, max_length=64, description="Empreinte rendue avec les differences montrees")


class TesterCertFrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hote: str = Field(max_length=253, description="Nom d'hote du CERT-FR, sans http, port ni chemin")


def cle_compte(account: Account) -> str:
    return f"compte:{account.id}"


@router.post("/apercu")
def apercu_certfr(data: ApercuCorrectifIn, account: Account = Depends(require_roles_or_404("informatique")),
                  session: Session = Depends(get_session)):
    return service.apercu(session, data.reference, cle=cle_compte(account))


@router.post("", status_code=201)
def creer_correctif(data: CorrectifImportIn, account: Account = Depends(require_roles_or_404("informatique")),
                    session: Session = Depends(get_session)):
    acteur = svc.audit_actor(account)
    preparation = service.preparer(session, data.reference, cle=cle_compte(account))
    ticket = service.creer_ticket_certfr(session, account, preparation, titre=data.titre)
    session.commit()
    session.refresh(ticket)
    service.tracer_creation(acteur, ticket, preparation)
    return {"ticket_id": ticket.id, "reference": ticket.reference, "reference_certfr": preparation.reference,
            "avis_importe": preparation.copie is not None, "erreur": preparation.erreur}


@router.post("/certfr/tester")
def tester_certfr(data: TesterCertFrIn, account: Account = Depends(require_roles_or_404("informatique")),
                  session: Session = Depends(get_session)):
    return service.tester_hote(session, data.hote, cle=cle_compte(account))
