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

"""/v1 : depot d'une proposition de l'IA locale sur un ticket (lot 16a).

Seule la reception est exposee : une machine propose, une personne applique a l'ecran. Le jeton ne vise que les tickets de son
perimetre qu'il a lui-meme crees ; tout autre ticket repond le meme 404.
"""
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlmodel import Session

from .. import integration, propositions_ia
from ..apitoken import ApiAuth, api_auth
from ..db import get_session
from .api_v1 import DROIT_INSUFFISANT, INTROUVABLE, ReferenceSansNul, _droit, _erreurs, _ticket_by_ref, router


class PropositionIn(BaseModel):
    """Bornes larges ici (format) ; une valeur hors liste ou un titre trop long est ignore par le service."""
    model_config = ConfigDict(extra="forbid")
    nature_code: str | None = Field(default=None, max_length=40)
    criticite: str | None = Field(default=None, max_length=16)
    titre: str | None = Field(default=None, max_length=2000, description="Une ligne de 200 caracteres au plus apres nettoyage")
    modele: str | None = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9._:/-]+$")
    indisponible: StrictBool = Field(default=False, description="L'IA n'a pas repondu : aucun autre champ")


class PropositionOut(BaseModel):
    reference: str
    resultat: Literal["enregistree", "inchange"] = Field(
        description="inchange : ticket clos, de securite, proposition deja traitee, ou indisponible alors qu'une proposition attend")
    version: int | None
    champs_retenus: list[str]
    champs_ignores: list[str]


@router.put("/tickets/{reference}/proposition", response_model=PropositionOut,
            summary="Proposer une nature, une criticite et un titre a un ticket",
            description=("La proposition ne modifie jamais le ticket : une personne l'applique ou l'ecarte a l'ecran. Une "
                         "nouvelle reception avant traitement remplace la precedente. Reserve aux jetons outil, sur les "
                         "tickets crees par le meme systeme."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE,
                                422: "Aucun champ valable ou format incorrect"}),
            openapi_extra=_droit("tickets_proposition"))
def put_ticket_proposition_v1(data: PropositionIn, reference: str = ReferenceSansNul, auth: ApiAuth = Depends(api_auth),
                              session: Session = Depends(get_session)):
    auth.need("tickets_proposition")
    ticket = _ticket_by_ref(session, auth, reference)
    if integration.link_of(session, auth.systeme, "ticket", ticket.id) is None:
        raise HTTPException(404, "Ticket introuvable")
    ticket_id, reference_exacte = ticket.id, ticket.reference
    resultat = propositions_ia.recevoir(session, ticket_id, acteur=auth.actor, **data.model_dump())
    return {"reference": reference_exacte, **resultat}
