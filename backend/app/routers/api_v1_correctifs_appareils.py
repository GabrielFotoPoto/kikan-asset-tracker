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
"""Appareils d'un ticket de correctif sur /v1, droits dedies correctifs_lecture et correctifs_ecriture.

Importe en fin de api_v1.py : ses routes rejoignent le meme routeur, donc le contrat OpenAPI et la garde des jetons. Seuls l'ajout
et la mise a jour d'une ligne sont « confirmables » : un jeton assistant les propose sous carte (#756) ; il est refuse sur les autres
ecritures (apitoken._refuser_ecriture_directe).
"""
from datetime import date
from typing import Literal

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from .. import arrivees, correctifs, correctifs_appareils as appareils, correctifs_appareils_api, lectures_regles, resultats, tickets_securite_api
from ..apitoken import ApiAuth, api_auth
from ..audit import audit
from ..db import get_session
from ..auth import client_ip
from .api_v1 import (DROIT_INSUFFISANT, ECRITURE_REFUSEE, INTROUVABLE, LECTURE_503, TROP_EN_ATTENTE, ConfirmationProposeeOut,
                     ReferenceSansNul, _appliquer, _auditer_lecture, _droit, _droits_cumules, _erreurs, _normaliser_assistant, _pour, _proposer,
                     _refuser_assistant_hors_simulation, _refuser_si_securite, _ticket_by_ref, router)
from .correctifs_appareils import AjoutAppareils, Deploiement, IdLigne, LigneAppareil

_BASE = "/tickets/{reference}/correctif"
_REFUS = _erreurs({403: ECRITURE_REFUSEE + " ; ou ticket de securite", 404: INTROUVABLE,
                   409: "Ticket ferme ou annule, resultat non modifiable ou nombre annonce depasse", 422: "Demande refusee"})


REFUS_ASSISTANT = (ECRITURE_REFUSEE + " ; ou ticket de securite ; jeton outil : sans correctifs_ecriture ; jeton assistant : "
                   "sans correctifs_appareils_ecriture, sans "
               "simulation, ou technicien_id d'une autre personne")
REFUS_DEPLOIEMENT = (ECRITURE_REFUSEE + " ; ou ticket de securite ; jeton outil : sans correctifs_ecriture ou "
                     "correctifs_lecture ; jeton assistant : sans correctifs_deploiement_ecriture, sans "
                     "correctifs_lecture, ou sans simulation")


class AppareilsSimuleOut(BaseModel):
    simulation: Literal[True]
    resultat: Literal["modifie", "inchange"]
    reference: str
    confirmation: ConfirmationProposeeOut | None = Field(description="Null si rien ne changerait : aucune carte")


# Code a part (202) : un second schema sous le 200 des jetons outil romprait le contrat /v1.
SIMULE = {202: {"model": AppareilsSimuleOut,
                "description": "Jeton assistant : carte proposee, rien n'est ecrit avant le clic de la personne"}}


def _refus_confirmable(refus_403: str) -> dict:
    return {**SIMULE, **_erreurs({403: refus_403, 404: INTROUVABLE,
            409: "Ticket ferme ou annule, resultat non modifiable ou nombre annonce depasse", 422: "Demande refusee",
            429: TROP_EN_ATTENTE})}


_REFUS_CONFIRMABLE = _refus_confirmable(REFUS_ASSISTANT)
_REFUS_DEPLOIEMENT = _refus_confirmable(REFUS_DEPLOIEMENT)


def _proposer_appareils(request: Request, session: Session, auth: ApiAuth, genre: str, reference: str, saisie: dict,
                        dry_run: bool) -> JSONResponse:
    """Simulation et carte : la reponse ne rend ni titre, ni materiel, ni nombre ; la carte les relit pour la personne."""
    if genre == correctifs_appareils_api.DEPLOIEMENT:
        auth.need("correctifs_deploiement_ecriture")
    else:
        auth.need("correctifs_appareils_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    reference = ticket.reference
    item = _normaliser_assistant(session, auth, genre, {**saisie, "reference": reference})

    def simuler():
        if genre == correctifs_appareils_api.AJOUT:
            return correctifs_appareils_api.simuler_ajout(session, ticket.id, item, auth.scope)
        if genre == correctifs_appareils_api.DEPLOIEMENT:
            return correctifs_appareils_api.simuler_deploiement(session, ticket.id, item, auth.scope, auth.account)
        return correctifs_appareils_api.simuler_ligne(session, ticket.id, item, auth.scope, auth.account)

    contenu, etat, change = _appliquer(session, simuler, dry_run=True)
    audit(auth.actor, f"api_{genre}_simulation", target=reference, ip=client_ip(request),
          detail="simulation" + _pour(auth))
    resultat = resultats.MODIFIE if change else resultats.INCHANGE
    confirmation = (_proposer(session, auth, genre, contenu, resultat, ticket.id, etat) if change else None)
    reponse = AppareilsSimuleOut(simulation=True, resultat=resultat, reference=reference, confirmation=confirmation)
    return JSONResponse(reponse.model_dump(mode="json"), status_code=202)


class AppareilMaterielOut(BaseModel):
    identifiant_interne: str | None
    type: str | None
    marque: str | None
    modele: str | None
    numero_serie: str | None


class AppareilOut(BaseModel):
    id: int = Field(description="Numero de ligne")
    asset_id: int | None
    libelle: str | None = Field(description="Ligne libre")
    materiel: AppareilMaterielOut | None = Field(description="Null pour une ligne libre ou un materiel supprime")
    pilote: bool
    etat: str = Field(description="a_faire, en_echec, regression, relance, a_la_main, corrige, non_concerne ou exception")
    resultat_le: date | None
    cause: str | None
    action: str | None
    motif: str | None
    date_revue: date | None
    relance_le: date | None
    antecedent: str | None = Field(description="en_echec ou regression : garde apres une remise a faire")


class AppareilsOut(BaseModel):
    reference: str
    texte_masque: bool = Field(description="Vrai pour un ticket de securite : lignes et outil masques, nombres seuls")
    appareils: list[AppareilOut]
    total: int
    a_faire: int
    en_echec: int
    corriges: int
    corriges_a_temps: int = Field(description="Corriges au plus tard a l'echeance")
    a_traiter: int = Field(description="File : en echec, regression, relance, a la main")
    restants: int = Field(description="Appareils non soldes : le ticket ne se resout pas tant qu'il en reste")
    exceptions: int
    non_concernes: int
    pilotes: int
    outil: str | None


class LaissesDeCoteOut(BaseModel):
    pris_en_charge: int = Field(description="Coches en echec, mais pris en charge")
    relance: int = Field(description="Coches en echec, mais relances")
    regression: int = Field(description="Coches en echec, mais en regression")
    deja_echoue: int = Field(description="A faire, non coches, mais deja en echec une fois : pas notes corriges")


class AppareilsEcritsOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie"]
    reference: str
    ajoutes: int | None = Field(default=None, description="Ajout : rendu au seul jeton qui a aussi correctifs_lecture")
    deja_presents: int | None = None
    lignes: list[int] | None = Field(default=None, description="Numeros des lignes ajoutees, avec correctifs_lecture (hors simulation)")
    corriges: int | None = Field(default=None, description="Deploiement : appareils notes corriges")
    en_echec: int | None = None
    laisses: LaissesDeCoteOut | None = Field(default=None, description="Deploiement : appareils laisses de cote")


def _ecrire_v1(request: Request, session: Session, auth: ApiAuth, reference: str, dry_run: bool, trace: str, ecriture,
               **demande) -> tuple[dict, dict]:
    """L'appelant a deja exige correctifs_ecriture."""
    _refuser_assistant_hors_simulation(auth, dry_run)
    acteur, pour = auth.actor, _pour(auth)   # lus avant le commit : le jeton peut disparaitre aussitot apres

    def appliquer() -> dict:
        ticket = tickets_securite_api._trouver_ticket(session, auth.scope, reference)
        if ticket.niveau_securite in lectures_regles.TICKET_SENSIBLE:
            raise arrivees.Refus(403, correctifs.TICKET_SECURITE_RESERVE)
        try:
            resultat, nouvelles = ecriture(session, auth.account, ticket.id, scope=auth.scope, **demande)
        except HTTPException as exc:
            raise arrivees.Refus(exc.status_code, str(exc.detail)) from exc
        correctifs.tracer(session, acteur, nouvelles)   # une simulation les annule avec le reste
        return {**resultat, "reference": ticket.reference}

    resultat = _appliquer(session, appliquer, dry_run)
    audit(acteur, trace + ("_simulation" if dry_run else ""), target=resultat["reference"], ip=client_ip(request),
          detail=pour.removeprefix(", ") or None)
    return resultat, {"simulation": dry_run, "resultat": resultats.MODIFIE, "reference": resultat["reference"]}


@router.get(_BASE + "/appareils", response_model=AppareilsOut,
            summary="Lister les appareils d'un ticket de correctif (lecture tracee)",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("correctifs_lecture"))
def get_appareils_v1(reference: str = ReferenceSansNul, auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("correctifs_lecture")
    ticket = _ticket_by_ref(session, auth, reference)
    liste = appareils.lister(session, ticket.id, auth.scope)
    masque = ticket.niveau_securite in lectures_regles.TICKET_SENSIBLE
    if masque:
        liste.update(appareils=[], outil=None)
    reponse = {**liste, "reference": ticket.reference, "texte_masque": masque}
    _auditer_lecture(auth, "api_ticket_correctif_appareils_lecture", ticket.reference)
    return reponse


@router.post(_BASE + "/appareils", response_model=AppareilsEcritsOut, response_model_exclude_unset=True,
             summary="Ajouter des appareils a un ticket de correctif (jeton assistant : sous confirmation, 202 AppareilsSimuleOut)",
             responses=_REFUS_CONFIRMABLE, openapi_extra=_droit("correctifs_ecriture", "correctifs_appareils_ecriture"))
def post_appareils_v1(request: Request, data: AjoutAppareils, reference: str = ReferenceSansNul, dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need_un("correctifs_ecriture", "correctifs_appareils_ecriture")
    if auth.assistant:
        return _proposer_appareils(request, session, auth, correctifs_appareils_api.AJOUT, reference,
                                   data.model_dump(), dry_run)
    auth.need("correctifs_ecriture")
    resultat, reponse = _ecrire_v1(request, session, auth, reference, dry_run, "api_ticket_correctif_appareils_ajout",
                                   appareils.ajouter, **data.model_dump())
    if auth.has("correctifs_lecture"):   # sinon les nombres ou les numeros apprendraient le contenu de la liste
        reponse.update(ajoutes=resultat["ajoutes"], deja_presents=resultat["deja_presents"])
        if not dry_run:
            reponse["lignes"] = resultat["lignes"]
    return reponse


@router.put(_BASE + "/appareils/{ligne_id}", response_model=AppareilsEcritsOut, response_model_exclude_unset=True,
            summary=("Marquer une ligne du groupe pilote, la prendre en charge, la relancer ou noter son resultat (jeton assistant : "
                     "sous confirmation, 202 AppareilsSimuleOut)"),
            responses=_REFUS_CONFIRMABLE, openapi_extra=_droit("correctifs_ecriture", "correctifs_appareils_ecriture"))
def put_appareil_v1(request: Request, data: LigneAppareil, ligne_id: IdLigne, reference: str = ReferenceSansNul,
                    dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need_un("correctifs_ecriture", "correctifs_appareils_ecriture")
    if auth.assistant:
        auth.need("correctifs_appareils_ecriture")
        if data.technicien_id not in (None, auth.account.id):
            raise HTTPException(403, "Un assistant ne désigne pas le technicien : c'est la personne qui valide")
        saisie = data.model_dump(mode="json", exclude={"technicien_id"})
        return _proposer_appareils(request, session, auth, correctifs_appareils_api.MAJ, reference,
                                   {**saisie, "ligne_id": ligne_id}, dry_run)
    auth.need("correctifs_ecriture")
    return _ecrire_v1(request, session, auth, reference, dry_run, "api_ticket_correctif_appareil_maj",
                      appareils.modifier_ligne, ligne_id=ligne_id, **data.model_dump())[1]


@router.delete(_BASE + "/appareils/{ligne_id}", response_model=AppareilsEcritsOut, response_model_exclude_unset=True,
               summary="Retirer une ligne d'appareil saisie par erreur", responses=_REFUS,
               openapi_extra=_droit("correctifs_ecriture"))
def delete_appareil_v1(request: Request, ligne_id: IdLigne, reference: str = ReferenceSansNul, dry_run: bool = False,
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("correctifs_ecriture")
    return _ecrire_v1(request, session, auth, reference, dry_run, "api_ticket_correctif_appareil_retrait",
                      appareils.retirer_ligne, ligne_id=ligne_id)[1]


@router.post(_BASE + "/deploiement", response_model=AppareilsEcritsOut, response_model_exclude_unset=True,
             summary=("Valider le deploiement general : les echecs sont saisis, les autres appareils a faire sont corriges "
                      "(jeton assistant : sous confirmation, 202 AppareilsSimuleOut)"),
             description="Exige aussi correctifs_lecture : le nombre annonce vient de la liste.", responses=_REFUS_DEPLOIEMENT,
             openapi_extra=_droit("correctifs_ecriture", "correctifs_deploiement_ecriture"))
def post_deploiement_v1(request: Request, data: Deploiement, reference: str = ReferenceSansNul, dry_run: bool = False,
                        auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need_un("correctifs_ecriture", "correctifs_deploiement_ecriture")
    auth.need("correctifs_lecture")   # le nombre annonce vient de la liste
    if auth.assistant:
        return _proposer_appareils(request, session, auth, correctifs_appareils_api.DEPLOIEMENT, reference,
                                   data.model_dump(mode="json"), dry_run)
    auth.need("correctifs_ecriture")
    resultat, reponse = _ecrire_v1(request, session, auth, reference, dry_run, "api_ticket_correctif_deploiement",
                                   appareils.deployer, **data.model_dump())
    return {**reponse, "corriges": resultat["corriges"], "en_echec": resultat["en_echec"], "laisses": resultat["laisses"]}
