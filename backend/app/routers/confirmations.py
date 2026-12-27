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

"""Confirmation prouvee, cote personne connectee (lot 0c-1) : carte, liste "A valider", clic, refus, delegations.

Routes de session seulement : aucun jeton d'API n'y est accepte (401), un jeton ne valide jamais. Une confirmation n'existe
que pour son delegant : 404 identique pour un autre compte, quel que soit son role, et pour un identifiant inconnu. Toutes ces
routes, lectures comprises, exigent la session du navigateur (cookie HttpOnly, sans en-tete Authorization) ; les ecritures
exigent en plus l'en-tete anti-CSRF X-Kikan-Request.
L'interface (carte, liste, badge) viendra avec le lot 0c-2.
"""
import datetime
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlmodel import Session

from .. import confirmations, durees_jetons_assistant
from ..auth import SESSION_COOKIE, client_ip, decoder_jeton, get_current_account
from ..db import get_session
from ..models import Account

router = APIRouter(tags=["confirmations"])

IdConfirmation = Annotated[str, Path(min_length=32, max_length=32, pattern="^[0-9a-f]{32}$")]


@dataclass(frozen=True)
class SessionNavigateur:
    account: Account
    jti: str
    fin: datetime.datetime


def session_navigateur(request: Request, account: Account = Depends(get_current_account)) -> SessionNavigateur:
    """Session du navigateur (cookie HttpOnly, en-tete anti-CSRF deja verifie) : son jti lie la delegation et le clic a
    cette session. Un jeton presente en en-tete Authorization est refuse, meme valide."""
    jeton = request.cookies.get(SESSION_COOKIE)
    if request.headers.get("authorization") or not jeton:
        raise HTTPException(401, "Action réservée à la session du navigateur")
    try:
        payload = decoder_jeton(jeton)
    except jwt.PyJWTError:
        raise HTTPException(401, "Session invalide ou expirée")
    if not payload.get("jti"):
        raise HTTPException(401, "Session trop ancienne : reconnectez-vous")
    fin = datetime.datetime.fromtimestamp(int(payload["exp"]), datetime.timezone.utc).replace(tzinfo=None)
    return SessionNavigateur(account, str(payload["jti"]), fin)


class ValidationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    empreinte: str = Field(min_length=64, max_length=64, pattern="^[0-9a-f]{64}$",
                           description="Empreinte affichee sur la carte : si le contenu stocke a change, rien n'est ecrit")


class RefusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signaler: StrictBool = False   # "Je n'ai pas demande cette action" : alerte a l'informatique


class DelegationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token_id: int = Field(ge=1)


@router.get("/confirmations")
def lister_a_valider(nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    """Liste personnelle "A valider" (ses propres confirmations en attente) : aucune donnee de salarie."""
    return confirmations.a_valider(session, nav.account)


@router.get("/confirmations/compteur")
def compter(nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    """Badge "A valider" : confirmations en attente et delegations actives du compte."""
    return confirmations.compteur(session, nav.account)


@router.get("/confirmations/durees")
def lire_durees_actives(nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    """Durees actives de confirmation et de delegation pour l'ecran "A valider" (session navigateur)."""
    return {
        "confirmation_validite_min": durees_jetons_assistant.confirmation_validite_min(session),
        "delegation_duree_max_min": durees_jetons_assistant.delegation_duree_max_min(session),
    }


@router.get("/confirmations/{confirmation_id}")
def lire_carte(confirmation_id: IdConfirmation, nav: SessionNavigateur = Depends(session_navigateur),
               session: Session = Depends(get_session)):
    return confirmations.vue_carte(session, confirmation_id, nav.account)


@router.post("/confirmations/{confirmation_id}/valider")
def valider(data: ValidationIn, request: Request, taches: BackgroundTasks, confirmation_id: IdConfirmation,
            nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    """Le clic : Kikan relit tout et ecrit lui-meme l'operation stockee ; renvoie le recu (reference Kikan)."""
    return confirmations.valider(session, confirmation_id, confirmations.Clic(nav.account, nav.jti, data.empreinte, client_ip(request)),
                                 taches=taches)


@router.post("/confirmations/{confirmation_id}/refuser")
def refuser(data: RefusIn, request: Request, taches: BackgroundTasks, confirmation_id: IdConfirmation,
            nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    carte = confirmations.refuser(session, confirmation_id, nav.account, signaler=data.signaler, ip=client_ip(request))
    if data.signaler:
        taches.add_task(confirmations.alerter_signalement, carte["id"], nav.account.username, carte["propose_par"] or "?",
                        carte["operation"])
    return carte


@router.get("/delegations/assistants")
def lister_assistants(nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    """Ses assistants disponibles (id et nom seulement) : de quoi choisir a qui confier la conversation, sans lire la liste des jetons."""
    return confirmations.assistants_disponibles(session, nav.account)


@router.get("/delegations")
def lister_delegations(nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    """Ses delegations en cours (assistant et heure de fin) : jamais le secret, montre une seule fois a l'ouverture."""
    return confirmations.delegations_en_cours(session, nav.account)


@router.get("/delegations/terminees")
def lister_delegations_terminees(nav: SessionNavigateur = Depends(session_navigateur), session: Session = Depends(get_session)):
    """Ses delegations finies depuis quelques minutes (assistant, motif, heure de fin) : de quoi redire apres un rechargement
    qu'elle a pris fin. Jamais le secret."""
    return confirmations.fins_recentes(session, nav.account)


@router.post("/delegations", status_code=201)
def ouvrir_delegation(data: DelegationIn, nav: SessionNavigateur = Depends(session_navigateur),
                      session: Session = Depends(get_session)):
    """Confie la conversation a un jeton assistant autorise pour son role. Le secret (en-tete X-Kikan-Delegation) n'est
    montre qu'ici ; 30 minutes au plus par defaut (reglable de 5 a 240 min), jamais au-dela de la session."""
    delegation, secret = confirmations.creer_delegation(session, nav.account, nav.jti, nav.fin, data.token_id)
    return {"id": delegation.id, "delegation": secret, "expire_le": delegation.expire_le}


@router.post("/delegations/{delegation_id}/terminer", status_code=204)
def terminer_delegation(delegation_id: int, nav: SessionNavigateur = Depends(session_navigateur),
                        session: Session = Depends(get_session)):
    """"Mettre fin" : la delegation cesse et ses confirmations en attente sont annulees."""
    confirmations.terminer_delegation(session, nav.account, delegation_id)
