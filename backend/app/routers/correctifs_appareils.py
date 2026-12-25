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
"""Appareils d'un ticket de correctif : routes de l'interface, role informatique seul (404 neutre pour tout autre compte)."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from .. import correctifs, correctifs_appareils as appareils, correctifs_traitement as traitement, tickets as svc
from ..auth import require_roles_or_404
from ..db import get_session
from ..models import Account
from ..scope import Scope, scope_dep
from .tickets import _exiger_ticket

router = APIRouter(tags=["tickets"])

_informatique = require_roles_or_404("informatique")
IdLigne = Annotated[int, Path(ge=1, le=2_147_483_647)]
_Id = Annotated[int, Field(ge=1, le=2_147_483_647)]


class AjoutAppareils(BaseModel):
    """Partage avec POST /v1/tickets/{reference}/correctif/appareils. Les appareils partent dans le corps, jamais dans l'adresse."""
    model_config = ConfigDict(extra="forbid")

    asset_ids: list[_Id] = Field(default_factory=list, max_length=appareils.AJOUT_MAX, description="Materiels du parc")
    identifiants: str | None = Field(default=None, max_length=appareils.IDENTIFIANTS_MAX,
                                     description="Identifiants internes ou numeros de serie colles (lignes, virgules, ; )")
    libelle: str | None = Field(default=None, max_length=appareils.LIBELLE_MAX,
                                description="Ligne libre : serveur ou application absent du parc. Aucun nom de personne.")
    pilote: bool = Field(default=False, description="Groupe pilote")


class LigneAppareil(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pilote: bool | None = None
    etat: Literal["a_faire", "en_echec", "regression", "relance", "a_la_main", "corrige", "non_concerne",
                  "exception"] | None = Field(default=None, description="relance : une seule fois ; a_la_main : je m'en occupe")
    cause: Literal["agent_hors_ligne", "poste_eteint", "erreur_installation", "non_pris_en_charge", "autre"] | None = None
    action: str | None = Field(default=None, max_length=traitement.TEXTE_MAX,
                               description="Action faite. Aucun nom de personne.")
    motif: str | None = Field(default=None, max_length=traitement.TEXTE_MAX,
                              description="Motif d'une exception ou d'un appareil non concerne. Aucun nom de personne.")
    date_revue: date | None = Field(default=None, description="Exception : date a laquelle la revoir")
    date_resultat: date | None = Field(default=None, description="Jour du resultat ; aujourd'hui par defaut")
    technicien_id: _Id | None = Field(default=None, description="Compte informatique actif ; l'auteur par defaut")


class Deploiement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    echecs: list[_Id] = Field(default_factory=list, max_length=appareils.TICKET_MAX, description="Numeros des lignes en echec")
    echecs_identifiants: str | None = Field(default=None, max_length=appareils.IDENTIFIANTS_MAX,
                                            description="Echecs colles : identifiants, numeros de serie ou lignes libres du ticket")
    date_deploiement: date
    outil: str = Field(min_length=1, max_length=appareils.OUTIL_MAX)
    corriges_attendus: int = Field(ge=0, le=appareils.TICKET_MAX,
                                   description="Nombre d'appareils annonce comme corriges ; 409 s'il a change")


def _ecrire(session: Session, account: Account, ticket_id: int, ecriture, **demande) -> dict:
    _exiger_ticket(ticket_id, session)
    acteur = svc.audit_actor(account)
    resultat, traces = ecriture(session, account, ticket_id, **demande)
    correctifs.tracer(session, acteur, traces)
    session.commit()
    return resultat


@router.get("/tickets/{ticket_id}/correctif/appareils")
def get_appareils(ticket_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                  admin: Account = Depends(_informatique)):
    ticket = _exiger_ticket(ticket_id, session)
    # Bornes du champ date de l'ecran, hors de la reponse /v1.
    return {**appareils.lister(session, ticket_id, scope, admin), **appareils.bornes_deploiement(ticket)}


@router.post("/tickets/{ticket_id}/correctif/appareils")
def post_appareils(ticket_id: int, data: AjoutAppareils, session: Session = Depends(get_session),
                   admin: Account = Depends(_informatique), scope: Scope = Depends(scope_dep)):
    return _ecrire(session, admin, ticket_id, appareils.ajouter, scope=scope, **data.model_dump())


@router.put("/tickets/{ticket_id}/correctif/appareils/{ligne_id}")
def put_appareil(ticket_id: int, ligne_id: IdLigne, data: LigneAppareil, session: Session = Depends(get_session),
                 admin: Account = Depends(_informatique), scope: Scope = Depends(scope_dep)):
    return _ecrire(session, admin, ticket_id, appareils.modifier_ligne, ligne_id=ligne_id, scope=scope, **data.model_dump())


@router.delete("/tickets/{ticket_id}/correctif/appareils/{ligne_id}")
def delete_appareil(ticket_id: int, ligne_id: IdLigne, session: Session = Depends(get_session),
                    admin: Account = Depends(_informatique), scope: Scope = Depends(scope_dep)):
    return _ecrire(session, admin, ticket_id, appareils.retirer_ligne, ligne_id=ligne_id, scope=scope)


@router.post("/tickets/{ticket_id}/correctif/deploiement")
def post_deploiement(ticket_id: int, data: Deploiement, session: Session = Depends(get_session),
                     admin: Account = Depends(_informatique), scope: Scope = Depends(scope_dep)):
    return _ecrire(session, admin, ticket_id, appareils.deployer, scope=scope, **data.model_dump())
