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

"""API d'integration /v1 : un outil externe pousse du materiel et des salaries vers Kikan avec un jeton.

Authentification par jeton d'API uniquement (pas de session). Idempotent (cle : id_externe), jamais de suppression, lots de
100 elements au plus, simulation avec ?dry_run=1. Voir docs/API.md.
"""
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Path, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlmodel import Session, select

from .. import (attachments as att_svc, confirmation_regles as regles, confirmations, integration, postes, postes_demandes,
               referentiels, tickets as tickets_svc)
from ..apitoken import CONFIRMATION_REQUISE, MAX_BATCH, ApiAuth, api_auth
from ..audit import audit
from ..db import get_session
from ..models import Asset, AssetStatus, EmployeeStatus, Entite, ExternalLink, PosteDemande, Ticket, TicketComment, TicketNature, User

router = APIRouter(prefix="/v1", tags=["api-v1"])

# Version du contrat /v1 (docs/api/openapi-v1.json), distincte de la version de l'application. Majeure : rupture
# (champ retire, type change, route retiree) ; mineure : ajout compatible ; correctif : documentation seule.
# La CI (tache "Contrat API v1") refuse une rupture sans montee majeure et un ajout sans montee mineure.
API_V1_VERSION = "1.6.0"


# --- Modeles de sortie : ils decrivent les reponses existantes, sans en changer les champs ---

class Erreur(BaseModel):
    detail: str = Field(description="Message d'erreur en francais, sans donnee personnelle")


RETRY_AFTER = {"Retry-After": {"description": "Secondes a attendre avant de reessayer", "schema": {"type": "integer"}}}


def _erreurs(codes: dict[int, str] | None = None) -> dict:
    """Reponses d'erreur documentees : 401, 429 et 503 pour toute route /v1, plus les codes propres a la route."""
    descriptions = {401: "Jeton d'API absent, invalide, revoque ou expire ; jeton assistant : delegation X-Kikan-Delegation "
                         "absente, invalide ou terminee",
                    429: "Trop de requetes pour ce jeton : reessayez apres le delai Retry-After (une minute)",
                    503: "Service momentanement surcharge (connexions a la base occupees) : reessayez apres le delai Retry-After",
                    **(codes or {})}
    reponses = {code: {"model": Erreur, "description": texte} for code, texte in sorted(descriptions.items())}
    for code in (429, 503):
        reponses[code]["headers"] = RETRY_AFTER
    return reponses


DROIT_INSUFFISANT = "Droit insuffisant pour ce jeton"
ECRITURE_REFUSEE = ("Droit insuffisant pour ce jeton ; jeton assistant : confirmation_requise (ecriture sans simulation, "
                    "par lot ou non confirmable)")
TROP_EN_ATTENTE = (f"Trop de requetes pour ce jeton ; jeton assistant : deja {regles.MAX_EN_ATTENTE} confirmations en attente "
                   "pour la personne (une correction de la meme cible reste possible)")
INTROUVABLE = "Introuvable ou hors perimetre du jeton (l'existence n'est jamais revelee)"
TICKET_SECURITE = ("Droit insuffisant pour ce jeton, ou ticket de securite (niveau signale ou incident) : "
                   "ecriture reservee a l'interface informatique")


def _droit(droit: str) -> dict:
    """Droit du jeton exige par la route, lisible par machine dans le contrat (x-kikan-droit)."""
    return {"x-kikan-droit": droit}


class MeOut(BaseModel):
    nom: str
    source: str = Field(description="Systeme d'origine du jeton : cle des identifiants externes")
    droits: list[str]
    expire_le: date
    perimetre: Literal["global"] | list[str] = Field(description="\"global\" ou liste des codes d'entite autorises")
    api_version: str = Field(description="Version du contrat /v1 (semver)")
    usage: Literal["outil", "assistant"] = Field(description=(
        "outil : ecrit directement ; assistant : toute ecriture est simulee puis validee par la personne dans Kikan. "
        "Pour un assistant, droits et perimetre sont deja limites a ceux de la personne qui a delegue la conversation"))


class AssetOut(BaseModel):
    id: int
    id_externe: str | None = Field(description="Identifiant externe pour la source du jeton, null si non lie ; jeton "
                                   "assistant : identifiant propre a la personne qui a delegue la conversation (celui d'un "
                                   "collegue ou d'un autre systeme n'apparait pas)")
    type: str | None
    marque: str | None
    modele: str | None
    numero_serie: str | None
    identifiant_interne: str | None
    statut: str = Field(description="Valeurs : " + ", ".join(s.value for s in AssetStatus))
    entite_code: str | None


class UserOut(BaseModel):
    id: int
    id_externe: str | None = Field(description="Identifiant externe pour la source du jeton, null si non lie ; jeton "
                                   "assistant : identifiant propre a la personne qui a delegue la conversation (celui d'un "
                                   "collegue ou d'un autre systeme n'apparait pas)")
    matricule: str | None
    nom: str
    prenom: str
    email: str | None
    service: str | None
    statut: str = Field(description="Valeurs : " + ", ".join(s.value for s in EmployeeStatus))
    entite_code: str | None
    code_poste: str | None = Field(description="Code du poste (GET /v1/referentiels/postes), null si aucun")


class ChampRecapitulatif(BaseModel):
    champ: str
    libelle: str
    valeur: str | None = Field(description="Valeur normalisee, null si non renseignee")


class ConfirmationProposeeOut(BaseModel):
    id: str = Field(description="Identifiant de la confirmation : relire GET /v1/confirmations/{id} pour connaitre la decision")
    statut: Literal["en_attente"]
    operation: str = Field(description="Valeurs : " + ", ".join(regles.OPERATIONS))
    empreinte: str = Field(description="SHA-256 de l'operation et du contenu normalise : la personne valide exactement ce contenu")
    expire_le: datetime = Field(description="UTC ; sans clic avant cette heure, la confirmation expire et rien n'est ecrit")
    recapitulatif: list[ChampRecapitulatif] = Field(description="Tous les champs de l'operation tels que Kikan les montrera")


class ConfirmationStatutOut(BaseModel):
    id: str
    operation: str = Field(description="Valeurs : " + ", ".join(regles.OPERATIONS))
    statut: Literal["en_attente", "validee", "refusee", "expiree", "annulee"] = Field(description=(
        "validee : ecrit par Kikan au clic ; refusee : decision de la personne ; expiree : pas de clic a temps ; annulee : "
        "remplacee, conversation terminee, droit retire, contenu ou situation change (voir motif). Rien n'est ecrit sauf validee"))
    motif: str | None = Field(description="Annulee seulement. Valeurs : " + ", ".join(regles.MOTIFS_ANNULATION))
    expire_le: datetime
    resultat: Literal["cree", "modifie", "lie"] | None = Field(description="Validee seulement : resultat de l'ecriture")
    reference: str | None = Field(description="Validee seulement : identifiant Kikan de l'element ecrit (meme valeur a chaque relecture)")


class ResultatElement(BaseModel):
    id_externe: str | None
    resultat: Literal["cree", "modifie", "inchange", "lie", "conflit", "refuse"]
    id: int | None = Field(description="Identifiant Kikan, null en simulation ou si refuse")
    message: str | None = Field(default=None, description="Present seulement si utile (motif de refus ou de conflit)")
    champs_ignores: list[str] | None = Field(default=None, description="Present seulement si des champs ont ete ignores")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'un resultat cree, modifie ou lie : confirmation a faire valider par la personne"))


class LotOut(BaseModel):
    simulation: bool
    resume: dict[str, int] = Field(description="Nombre d'elements par resultat")
    resultats: list[ResultatElement]


class NatureOut(BaseModel):
    code: str
    libelle: str
    signale_securite: bool


class ElementReferentiel(BaseModel):
    code: str = Field(description="Valeur a envoyer telle quelle dans les ecritures (service, type, nature, entite_code, code_poste)")
    libelle: str
    alias: list[str] = Field(description="Postes : autres noms du poste et anciens codes ; vide pour les autres types")


class ReferentielOut(BaseModel):
    type: str = Field(description="Valeurs : " + ", ".join(referentiels.TYPES))
    version: str = Field(description="Empreinte de la liste : change a chaque modification ; reprise dans l'en-tete ETag")
    elements: list[ElementReferentiel] = Field(description="Valeurs actives ; entites : celles du perimetre du jeton seulement")


class DemandePosteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(min_length=1, max_length=100, description="Libelle propose ; refuse (409) si un poste actif ou une demande en attente le porte deja")
    motif: str | None = Field(default=None, max_length=200, description="Besoin, jamais le nom d'un salarie (aucune donnee personnelle)")


class DemandePosteOut(BaseModel):
    id: int
    statut: Literal["en_attente"]


class DemandePosteDetailOut(BaseModel):
    id: int
    libelle_propose: str
    statut: Literal["en_attente", "acceptee", "refusee"]
    cree_le: datetime
    traite_le: datetime | None
    code_poste: str | None = Field(description="Code du poste cree si la demande est acceptee (a envoyer dans code_poste)")
    commentaire: str | None = Field(description="Commentaire de l'informatique (refus ou acceptation), sans donnee personnelle")


class CommentaireOut(BaseModel):
    id: int
    interne: bool
    contenu: str
    cree_le: datetime


class TicketOut(BaseModel):
    id: int
    reference: str
    id_externe: str | None
    entite_code: str | None
    nature_code: str
    criticite: str = Field(description="Valeurs : " + ", ".join(tickets_svc.CRITICITES))
    statut: str = Field(description="Valeurs : " + ", ".join(tickets_svc.STATUTS))
    canal: str = Field(description="Valeurs : " + ", ".join(tickets_svc.CANAUX))
    demandeur_verifie: bool
    niveau_securite: str = Field(description="Valeurs : " + ", ".join(tickets_svc.NIVEAUX_SECURITE))
    texte_masque: bool = Field(description="Vrai pour un ticket de securite : titre, description et commentaires masques")
    titre: str | None
    description: str | None
    cree_le: datetime
    resolu_le: datetime | None
    ferme_le: datetime | None
    maj_le: datetime
    maj_publique_le: datetime | None


class TicketDetailOut(TicketOut):
    commentaires: list[CommentaireOut] = Field(description="Vide pour un ticket de securite ; internes seulement avec tickets_interne")


class TicketEcritureOut(BaseModel):
    simulation: bool
    resultat: Literal["cree", "modifie", "inchange"]
    id: int | None
    reference: str | None = Field(description="Null pour une creation simulee")
    id_externe: str
    canal: str
    demandeur_verifie: bool


class CommentaireCreeOut(BaseModel):
    id: int
    interne: bool
    cree_le: datetime


class PieceJointeOut(BaseModel):
    id: int
    nom: str
    mime_type: str
    taille: int = Field(description="Taille en octets")
    cree_le: datetime


class AssetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100)
    type: str = Field(min_length=1, max_length=100)
    marque: str | None = Field(default=None, max_length=100)
    modele: str | None = Field(default=None, max_length=100)
    numero_serie: str | None = Field(default=None, max_length=100)
    identifiant_interne: str | None = Field(default=None, max_length=100)
    date_achat: date | None = None
    fin_garantie: date | None = None
    echeance_renouvellement: date | None = None
    entite_code: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)


class UserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100)
    matricule: str | None = Field(default=None, max_length=50)
    nom: str | None = Field(default=None, max_length=200)
    prenom: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=200)
    service: str | None = Field(default=None, max_length=100)
    date_arrivee: date | None = None
    entite_code: str | None = Field(default=None, max_length=100)
    code_poste: str | None = Field(default=None, max_length=100, description=(
        "Code d'un poste actif (GET /v1/referentiels/postes) ; un ancien code ou un alias est accepte et enregistre sous le code. "
        "Inconnu ou desactive : resultat refuse avec un jeton strict, champ ignore (champs_ignores) avec un jeton souple"))
    homonyme: str | None = Field(default=None, pattern="^(lier|creer)$")  # decision si un salarie porte deja ce nom


class AssetPut(AssetIn):
    id_externe: str | None = Field(default=None, max_length=100)   # l'identifiant est dans l'adresse


class UserPut(UserIn):
    id_externe: str | None = Field(default=None, max_length=100)


class AssetBatch(BaseModel):
    items: list[AssetIn] = Field(min_length=1, max_length=MAX_BATCH)


class UserBatch(BaseModel):
    items: list[UserIn] = Field(min_length=1, max_length=MAX_BATCH)


def _refuser_assistant_hors_simulation(auth: ApiAuth, dry_run: bool) -> None:
    """Defense en profondeur : apitoken refuse deja toute ecriture d'un assistant qui n'est pas une simulation ; ce second
    controle tient meme si une route l'appelle autrement."""
    if auth.assistant and not dry_run:
        raise HTTPException(403, CONFIRMATION_REQUISE)


def _run(session: Session, auth: ApiAuth, kind: str, items: list[dict], dry_run: bool) -> dict:
    _refuser_assistant_hors_simulation(auth, dry_run)
    fn = integration.upsert_asset if kind == "asset" else integration.upsert_user
    results = []
    for item in items:
        try:
            with session.begin_nested():
                results.append(fn(session, auth.systeme, auth.scope, item, strict=auth.token.mode_strict or auth.assistant))
        except Exception:  # noqa: BLE001  (un element en erreur n'arrete pas le lot)
            results.append({"id_externe": item.get("id_externe"), "resultat": "refuse", "message": "Donnees non traitables"})
    ids_simules = [r.get("id") for r in results]
    if dry_run:
        session.rollback()
        for r in results:
            r["id"] = None
    else:
        session.commit()
    summary: dict[str, int] = {}
    for r in results:
        summary[r["resultat"]] = summary.get(r["resultat"], 0) + 1
    audit(auth.actor, f"api_{kind}s_{'simulation' if dry_run else 'import'}", detail=", ".join(f"{k}={v}" for k, v in sorted(summary.items())))
    lot = {"simulation": dry_run, "resume": summary, "resultats": results}
    if dry_run:
        lot["ids_simules"] = ids_simules   # usage interne (confirmation) ; absent de la reponse (modele de sortie)
    return lot


def _ecrire_unitaire(session: Session, auth: ApiAuth, genre: str, item: dict, dry_run: bool) -> dict:
    """Ecriture unitaire. Jeton assistant (forcement en simulation, voir apitoken) : la simulation enregistre une
    confirmation que seule la personne qui a delegue la conversation peut valider dans Kikan. Le contenu est normalise
    avant la simulation : la personne valide exactement ce que Kikan ecrira."""
    _refuser_assistant_hors_simulation(auth, dry_run)
    if auth.assistant:
        if integration.clean(item.get("id_externe"), 100) != item.get("id_externe"):
            return {"id_externe": integration.clean(item.get("id_externe"), 100), "resultat": "refuse", "id": None,
                    "message": "id_externe invalide : 100 caracteres au plus, sans espace en bordure ni caractere de controle"}
        item, refus = confirmations.normaliser(session, genre, item)
        if refus:
            return {"id_externe": None if "id_externe" in refus else item.get("id_externe"), "resultat": "refuse", "id": None,
                    "message": refus}
    lot = _run(session, auth, genre[:-1], [item], dry_run)
    resultat = lot["resultats"][0]
    if not auth.assistant or resultat["resultat"] not in ("cree", "modifie", "lie"):
        return resultat
    contenu = (UserIn if genre == "users" else AssetIn).model_validate(item).model_dump(mode="json")
    conf = confirmations.proposer(session, token=auth.token, delegation=auth.delegation, account=auth.account, genre=genre,
                                  contenu=contenu, resultat_simule=resultat["resultat"], objet_id=lot["ids_simules"][0],
                                  version_contrat=API_V1_VERSION)
    resultat["confirmation"] = {"id": conf.id, "statut": conf.statut, "operation": conf.operation, "empreinte": conf.empreinte,
                                "expire_le": conf.expire_le, "recapitulatif": regles.recapitulatif(conf.operation, contenu)}
    return resultat


@router.get("/me", response_model=MeOut, summary="Identite, droits et perimetre du jeton", responses=_erreurs())
def me(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    codes = sorted(e.code for e in session.exec(select(Entite)).all() if auth.scope.allows(e.id))
    return {"nom": auth.token.nom, "source": auth.token.source, "droits": sorted(auth.droits),
            "expire_le": auth.token.expire_le, "perimetre": "global" if auth.scope.globale else codes,
            "api_version": API_V1_VERSION, "usage": "assistant" if auth.assistant else "outil"}


@router.get("/referentiels/{type}", response_model=ReferentielOut,
            summary="Valeurs autorisees d'un referentiel (actives seulement), a lire avant d'ecrire",
            description="Envoyer l'ETag recu dans If-None-Match : 304 sans corps tant que la liste n'a pas change.",
            responses={**_erreurs({403: DROIT_INSUFFISANT, 404: "Referentiel inconnu"}),
                       304: {"description": "Liste inchangee depuis l'ETag envoye dans If-None-Match (sans corps)"}},
            openapi_extra=_droit("referentiels_lecture"))
def lire_referentiel(request: Request, response: Response,
                     type: str = Path(description="Valeurs : " + ", ".join(referentiels.TYPES)),
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("referentiels_lecture")
    elements = referentiels.lister(session, type, auth.scope)
    if elements is None:
        raise HTTPException(404, "Referentiel inconnu")
    version = referentiels.version_liste(type, elements)
    etag = referentiels.etag(version)
    if referentiels.etag_correspond(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return {"type": type, "version": version, "elements": elements}


@router.post("/referentiels/postes/demandes", status_code=202, response_model=DemandePosteOut,
             summary="Demander l'ajout d'un poste absent du referentiel (la liste ne change qu'apres validation par l'informatique)",
             responses=_erreurs({403: DROIT_INSUFFISANT, 409: "Poste deja present ou demande deja en attente pour ce libelle",
                                 429: "Trop de requetes pour ce jeton, ou trop de demandes en attente pour ce demandeur "
                                      "(jeton outil, ou personne qui a delegue la conversation a un assistant)"}),
             openapi_extra=_droit("postes_demande"))
def demander_poste(data: DemandePosteIn, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_demande")
    # Jeton assistant : le compte qui a delegue la conversation est le demandeur (il ne pourra pas valider sa propre demande).
    delegant = auth.account if auth.assistant else None
    try:
        demande = postes_demandes.creer(session, data.libelle, data.motif, token_id=auth.token.id,
                                        account_id=delegant.id if delegant else None)
    except postes_demandes.TropDeDemandes as exc:
        raise HTTPException(429, str(exc)) from exc
    except postes.PosteConflit as exc:
        raise HTTPException(409, str(exc)) from exc
    except postes.PosteInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    session.commit()
    pour = f", pour {delegant.username}, delegation {auth.delegation.id}" if delegant else ""
    audit(auth.actor, "poste_demande", target=f"poste_demandes/{demande.id}", detail="demande d'ajout de poste" + pour)
    return {"id": demande.id, "statut": demande.statut}


@router.get("/referentiels/postes/demandes/{demande_id}", response_model=DemandePosteDetailOut,
            summary="Statut d'une demande d'ajout de poste faite par ce jeton (un jeton n'est pas prevenu : il relit)",
            description="Jeton assistant : seulement les demandes faites pour la personne qui a delegue la conversation.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: "Demande introuvable ou faite par un autre demandeur"}),
            openapi_extra=_droit("postes_demande"))
def lire_demande_poste(demande_id: int, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_demande")
    demande = session.get(PosteDemande, demande_id)
    if demande is None or demande.demande_par_token_id != auth.token.id or (
            auth.assistant and demande.demande_par_account_id != auth.account.id):
        raise HTTPException(404, "Demande introuvable")
    return postes_demandes.vue_demandeur(demande)


@router.get("/confirmations/{confirmation_id}", response_model=ConfirmationStatutOut,
            summary="Statut d'une confirmation proposee par ce jeton assistant dans cette conversation (relire apres le clic)",
            description=("Jeton assistant et meme delegation que la simulation. Ne revele jamais qui a clique ni le contenu ; "
                         "une reprise apres coupure relit ce statut (meme reference), jamais de seconde ecriture."),
            responses=_erreurs({404: "Confirmation introuvable, d'un autre jeton ou d'une autre conversation"}))
def lire_confirmation(confirmation_id: str = Path(max_length=32), auth: ApiAuth = Depends(api_auth),
                      session: Session = Depends(get_session)):
    return confirmations.vue_assistant(session, confirmation_id, auth.token, auth.delegation)


@router.get("/assets", response_model=list[AssetOut], summary="Lister le materiel du perimetre (pagine)",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("assets_lecture"))
def list_assets(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("assets_lecture")
    stmt = auth.scope.where(select(Asset), Asset.entite_id).order_by(Asset.id).offset(offset).limit(limit)
    assets = session.exec(stmt).all()
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    links = {l.kikan_id: l.externe_id for l in session.exec(select(ExternalLink).where(
        ExternalLink.systeme == auth.systeme, ExternalLink.objet == "asset")).all()}
    return [{"id": a.id, "id_externe": links.get(a.id), "type": a.type, "marque": a.marque, "modele": a.modele,
             "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne, "statut": a.statut.value,
             "entite_code": ents.get(a.entite_id)} for a in assets]


@router.get("/users", response_model=list[UserOut], summary="Lister les salaries du perimetre (pagine)",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("users_lecture"))
def list_users(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
               auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("users_lecture")
    stmt = auth.scope.users(select(User)).order_by(User.id).offset(offset).limit(limit)
    users = session.exec(stmt).all()
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    links = {l.kikan_id: l.externe_id for l in session.exec(select(ExternalLink).where(
        ExternalLink.systeme == auth.systeme, ExternalLink.objet == "user")).all()}
    return [{"id": u.id, "id_externe": links.get(u.id), "matricule": u.matricule, "nom": u.nom, "prenom": u.prenom,
             "email": u.email, "service": u.service, "statut": u.statut.value, "entite_code": ents.get(u.entite_id),
             "code_poste": u.code_poste} for u in users]


@router.post("/assets/_batch", response_model=LotOut, response_model_exclude_unset=True,
             summary="Creer ou mettre a jour du materiel par lot (100 au plus, idempotent par id_externe)",
             responses=_erreurs({403: ECRITURE_REFUSEE}), openapi_extra=_droit("assets_ecriture"))
def put_assets(data: AssetBatch, dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("assets_ecriture")
    return _run(session, auth, "asset", [i.model_dump() for i in data.items], dry_run)


@router.put("/assets/{id_externe}", response_model=ResultatElement, response_model_exclude_unset=True,
            summary="Creer ou mettre a jour un materiel (idempotent par id_externe)",
            responses=_erreurs({403: ECRITURE_REFUSEE, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("assets_ecriture"))
def put_asset(id_externe: str, data: AssetPut, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
              session: Session = Depends(get_session)):
    auth.need("assets_ecriture")
    item = data.model_dump()
    item["id_externe"] = id_externe
    return _ecrire_unitaire(session, auth, "assets", item, dry_run)


@router.post("/users/_batch", response_model=LotOut, response_model_exclude_unset=True,
             summary="Creer ou mettre a jour des salaries par lot (100 au plus, idempotent par id_externe)",
             responses=_erreurs({403: ECRITURE_REFUSEE}), openapi_extra=_droit("users_ecriture"))
def put_users(data: UserBatch, dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("users_ecriture")
    return _run(session, auth, "user", [i.model_dump() for i in data.items], dry_run)


@router.put("/users/{id_externe}", response_model=ResultatElement, response_model_exclude_unset=True,
            summary="Creer ou mettre a jour un salarie (idempotent par id_externe)",
            responses=_erreurs({403: ECRITURE_REFUSEE, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("users_ecriture"))
def put_user(id_externe: str, data: UserPut, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
             session: Session = Depends(get_session)):
    auth.need("users_ecriture")
    item = data.model_dump()
    item["id_externe"] = id_externe
    return _ecrire_unitaire(session, auth, "users", item, dry_run)


# --- Tickets (/v1/tickets*, lot G7) ---

class TicketPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nature_code: str = Field(min_length=1, max_length=40)
    titre: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    criticite: str = Field(default="moyenne", max_length=20)
    canal: str = Field(default="api", pattern="^(api|email)$")
    signaler_securite: bool = False
    demandeur_email: str | None = Field(default=None, max_length=200)
    demandeur_matricule: str | None = Field(default=None, max_length=50)
    demandeur_id_externe: str | None = Field(default=None, max_length=100)
    asset_id_externe: str | None = Field(default=None, max_length=100)
    asset_identifiant: str | None = Field(default=None, max_length=100)
    materiel_hors_affectation: bool = False
    entite_code: str | None = Field(default=None, max_length=100)


class TicketStatutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statut: str = Field(min_length=1, max_length=20)


class TicketCommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contenu: str = Field(min_length=1, max_length=4000)
    interne: bool = False
    auteur_type: Literal["demandeur", "it"] = "demandeur"


def _ticket_by_ref(session: Session, auth: ApiAuth, reference: str) -> Ticket:
    ref = (reference or "").strip().upper()
    ticket = session.exec(
        select(Ticket).where(func.upper(Ticket.reference) == ref, Ticket.anonymise_le.is_(None))
    ).first()
    if not ticket or not auth.scope.allows(ticket.entite_id):
        raise HTTPException(404, "Ticket introuvable")
    return ticket


def _ticket_v1_dict(
    ticket: Ticket,
    *,
    ents: dict[int, str],
    id_externe: str | None = None,
    comments: list[TicketComment] | None = None,
) -> dict:
    sensible = ticket.niveau_securite in ("signale", "incident")
    out = {
        "id": ticket.id,
        "reference": ticket.reference,
        "id_externe": id_externe,
        "entite_code": ents.get(ticket.entite_id) if ticket.entite_id is not None else None,
        "nature_code": ticket.nature_code,
        "criticite": ticket.criticite,
        "statut": ticket.statut,
        "canal": ticket.canal,
        "demandeur_verifie": ticket.demandeur_verifie,
        "niveau_securite": ticket.niveau_securite,
        "texte_masque": sensible,
        "titre": None if sensible else ticket.titre,
        "description": None if sensible else ticket.description,
        "cree_le": ticket.cree_le,
        "resolu_le": ticket.resolu_le,
        "ferme_le": ticket.ferme_le,
        "maj_le": ticket.maj_le,
        "maj_publique_le": ticket.maj_publique_le,
    }
    if comments is not None:
        out["commentaires"] = (
            []
            if sensible
            else [
                {"id": c.id, "interne": c.interne, "contenu": c.contenu, "cree_le": c.cree_le}
                for c in comments
            ]
        )
    return out


def _resolve_v1_demandeur(session: Session, auth: ApiAuth, data: TicketPut) -> User | None:
    provided = sum(1 for v in (data.demandeur_email, data.demandeur_matricule, data.demandeur_id_externe) if v)
    if provided == 0:
        return None
    if provided > 1:
        raise HTTPException(422, "Indiquez un seul identifiant de demandeur (email, matricule ou id_externe)")
    if data.demandeur_email:
        email = data.demandeur_email.strip().lower()
        matches = session.exec(
            auth.scope.users(
                select(User).where(func.lower(User.email) == email, User.statut == EmployeeStatus.actif)
            )
        ).all()
        if len(matches) != 1:
            raise HTTPException(422, "Salarie actif introuvable ou ambigu pour cette adresse e-mail")
        return matches[0]
    if data.demandeur_matricule:
        mat = data.demandeur_matricule.strip().lower()
        user = session.exec(
            auth.scope.users(
                select(User).where(func.lower(User.matricule) == mat, User.statut == EmployeeStatus.actif)
            )
        ).first()
        if not user:
            raise HTTPException(422, "Salarie actif introuvable dans le perimetre")
        return user
    link = integration.get_link(session, auth.systeme, "user", data.demandeur_id_externe.strip())
    user = session.get(User, link.kikan_id) if link else None
    if not user or user.statut != EmployeeStatus.actif or not auth.scope.allows(user.entite_id):
        raise HTTPException(422, "Salarie actif introuvable dans le perimetre")
    return user


def _resolve_v1_asset(session: Session, auth: ApiAuth, data: TicketPut) -> Asset | None:
    if data.asset_id_externe and data.asset_identifiant:
        raise HTTPException(422, "Indiquez un seul identifiant de materiel")
    if data.asset_id_externe:
        link = integration.get_link(session, auth.systeme, "asset", data.asset_id_externe.strip())
        asset = session.get(Asset, link.kikan_id) if link else None
        if not asset or not auth.scope.allows(asset.entite_id):
            raise HTTPException(422, "Materiel introuvable dans le perimetre")
        return asset
    if data.asset_identifiant:
        ident = data.asset_identifiant.strip().lower()
        asset = session.exec(
            auth.scope.where(select(Asset), Asset.entite_id).where(func.lower(Asset.identifiant_interne) == ident)
        ).first()
        if not asset:
            raise HTTPException(422, "Materiel introuvable dans le perimetre")
        return asset
    return None


@router.get("/tickets/natures", response_model=list[NatureOut], summary="Natures de ticket actives",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("tickets_lecture"))
def list_ticket_natures(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_lecture")
    rows = session.exec(
        select(TicketNature).where(TicketNature.actif == True).order_by(TicketNature.ordre, TicketNature.id)  # noqa: E712
    ).all()
    return [{"code": n.code, "libelle": n.libelle, "signale_securite": n.signale_securite} for n in rows]


@router.get("/tickets", response_model=list[TicketOut], summary="Lister les tickets du perimetre (pagine, filtres)",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("tickets_lecture"))
def list_tickets(
    statut: str | None = None,
    nature: str | None = None,
    criticite: str | None = None,
    modifie_depuis: datetime | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_lecture")
    stmt = auth.scope.where(select(Ticket), Ticket.entite_id).where(Ticket.anonymise_le.is_(None))
    if statut:
        if statut not in tickets_svc.STATUTS:
            raise HTTPException(422, "Statut invalide")
        stmt = stmt.where(Ticket.statut == statut)
    if nature:
        stmt = stmt.where(Ticket.nature_code == nature.strip().lower())
    if criticite:
        if criticite not in tickets_svc.CRITICITES:
            raise HTTPException(422, "Criticite invalide")
        stmt = stmt.where(Ticket.criticite == criticite)
    if modifie_depuis is not None:
        stmt = stmt.where(Ticket.maj_le >= tickets_svc._to_utc_naive(modifie_depuis))
    rows = session.exec(stmt.order_by(Ticket.id).offset(offset).limit(limit)).all()
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    links = {
        l.kikan_id: l.externe_id
        for l in session.exec(
            select(ExternalLink).where(ExternalLink.systeme == auth.systeme, ExternalLink.objet == "ticket")
        ).all()
    }
    return [_ticket_v1_dict(t, ents=ents, id_externe=links.get(t.id)) for t in rows]


@router.get("/tickets/{reference}", response_model=TicketDetailOut, summary="Lire un ticket et ses commentaires",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}), openapi_extra=_droit("tickets_lecture"))
def get_ticket_v1(reference: str, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_lecture")
    ticket = _ticket_by_ref(session, auth, reference)
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    link = integration.link_of(session, auth.systeme, "ticket", ticket.id)
    include_internal = auth.has("tickets_interne")
    c_stmt = select(TicketComment).where(TicketComment.ticket_id == ticket.id)
    if not include_internal:
        c_stmt = c_stmt.where(TicketComment.interne == False)  # noqa: E712
    comments = session.exec(c_stmt.order_by(TicketComment.cree_le, TicketComment.id)).all()
    return _ticket_v1_dict(ticket, ents=ents, id_externe=link.externe_id if link else None, comments=comments)


@router.put("/tickets/{id_externe}", response_model=TicketEcritureOut,
            summary="Creer un ticket ou modifier sa nature, sa criticite ou son materiel (idempotent par id_externe)",
            description="Un ticket existant ferme, annule ou de securite (signale, incident) n'est pas modifie : "
                        "resultat inchange.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE,
                                409: "Materiel affecte a un autre salarie : envoyer materiel_hors_affectation pour confirmer"}),
            openapi_extra=_droit("tickets_ecriture"))
def put_ticket_v1(
    id_externe: str,
    data: TicketPut,
    background: BackgroundTasks,
    dry_run: bool = False,
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_ecriture")
    ext_id = (id_externe or "").strip()
    if not ext_id or len(ext_id) > 100:
        raise HTTPException(422, "id_externe invalide (1 a 100 caracteres)")

    existing_link = integration.get_link(session, auth.systeme, "ticket", ext_id)
    if existing_link is not None:
        ticket = session.get(Ticket, existing_link.kikan_id)
        if not ticket or ticket.anonymise_le is not None or not auth.scope.allows(ticket.entite_id):
            raise HTTPException(404, "Ticket introuvable")
        if ticket.statut in tickets_svc.STATUTS_FINAUX or ticket.niveau_securite in ("signale", "incident"):
            return {
                "simulation": dry_run, "resultat": "inchange", "id": None if dry_run else ticket.id,
                "reference": ticket.reference, "id_externe": ext_id,
                "canal": ticket.canal, "demandeur_verifie": ticket.demandeur_verifie,
            }
        asset_upd = _resolve_v1_asset(session, auth, data)
        asset_fourni = bool(data.asset_id_externe or data.asset_identifiant)
        asset_changed = asset_fourni and ((asset_upd.id if asset_upd else None) != ticket.asset_id)
        changed = (data.nature_code != ticket.nature_code) or (data.criticite != ticket.criticite) or asset_changed
        if not changed:
            return {
                "simulation": dry_run, "resultat": "inchange", "id": None if dry_run else ticket.id,
                "reference": ticket.reference, "id_externe": ext_id,
                "canal": ticket.canal, "demandeur_verifie": ticket.demandeur_verifie,
            }
        niveau_avant = ticket.niveau_securite
        hors_aff_upd = False
        if asset_changed and asset_upd is not None and ticket.user_id is not None:
            from ..detentions import detenteur_actuel_actif
            det = detenteur_actuel_actif(session, asset_upd.id)
            hors_aff_upd = bool(det is not None and det != ticket.user_id and data.materiel_hors_affectation)
        with session.begin_nested():
            tickets_svc.modifier_ticket(
                session, None, ticket.id,
                nature_code=data.nature_code, criticite=data.criticite,
                asset_id=asset_upd.id if asset_upd else None,
                asset_fourni=asset_changed,
                materiel_hors_affectation=data.materiel_hors_affectation,
                actor_name=auth.actor, commit=False,
            )
        if dry_run:
            session.rollback()
        else:
            session.commit()
            session.refresh(ticket)
            audit(auth.actor, "ticket_maj", target=ticket.reference, detail=f"id_externe={ext_id}")
            if hors_aff_upd and ticket.asset_id is not None and ticket.user_id is not None:
                tickets_svc.auditer_materiel_hors_affectation(auth.actor, ticket.reference, ticket.asset_id, ticket.user_id)
            if niveau_avant == "aucun" and ticket.niveau_securite == "signale":
                dests = tickets_svc.destinataires_alerte_securite(session)
                if dests:
                    background.add_task(
                        tickets_svc.alerter_securite_en_fond,
                        ticket.id, ticket.reference, ticket.criticite, "Signalement securite (API)", dests,
                    )
        return {
            "simulation": dry_run, "resultat": "modifie", "id": None if dry_run else ticket.id,
            "reference": ticket.reference, "id_externe": ext_id,
            "canal": ticket.canal, "demandeur_verifie": ticket.demandeur_verifie,
        }

    user = _resolve_v1_demandeur(session, auth, data)
    asset = _resolve_v1_asset(session, auth, data)
    ent_override: int | None = None
    if data.entite_code:
        ent = session.exec(select(Entite).where(func.lower(Entite.code) == data.entite_code.strip().lower())).first()
        if not ent or not auth.scope.allows(ent.id):
            raise HTTPException(404, "Entite introuvable")
        ent_override = ent.id

    effective_ent = (
        (user.entite_id if user and user.entite_id is not None else None)
        or (asset.entite_id if asset and asset.entite_id is not None else None)
        or ent_override
    )
    if not auth.scope.allows(effective_ent):
        raise HTTPException(404, "Entite hors perimetre du jeton")

    demandeur_verifie = data.canal == "api"
    hors_aff_crea = False
    if user is not None and asset is not None and data.materiel_hors_affectation:
        from ..detentions import detenteur_actuel_actif
        det = detenteur_actuel_actif(session, asset.id)
        hors_aff_crea = bool(det is not None and det != user.id)
    with session.begin_nested():
        ticket = tickets_svc.creer_ticket(
            session, None,
            nature_code=data.nature_code,
            titre=data.titre,
            description=data.description,
            criticite=data.criticite,
            user_id=user.id if user else None,
            asset_id=asset.id if asset else None,
            canal=data.canal,
            demandeur_verifie=demandeur_verifie,
            signaler_securite=data.signaler_securite,
            materiel_hors_affectation=data.materiel_hors_affectation,
            entite_id_override=ent_override,
            actor_name=auth.actor,
            commit=False,
        )
        session.add(ExternalLink(systeme=auth.systeme, objet="ticket", externe_id=ext_id, kikan_id=ticket.id))
        session.flush()
    if dry_run:
        session.rollback()
        return {
            "simulation": True, "resultat": "cree", "id": None, "reference": None,
            "id_externe": ext_id, "canal": data.canal, "demandeur_verifie": demandeur_verifie,
        }
    session.commit()
    session.refresh(ticket)
    audit(auth.actor, "ticket_creation", target=ticket.reference, detail=f"canal={ticket.canal} nature={ticket.nature_code}")
    if hors_aff_crea and asset is not None and user is not None:
        tickets_svc.auditer_materiel_hors_affectation(auth.actor, ticket.reference, asset.id, user.id)
    if user and user.email:
        background.add_task(
            tickets_svc.envoyer_notification_ticket,
            ticket.id, ticket.reference, ticket.criticite, "Ticket cree", user.email,
        )
    if ticket.niveau_securite == "signale":
        dests = tickets_svc.destinataires_alerte_securite(session)
        if dests:
            background.add_task(
                tickets_svc.alerter_securite_en_fond,
                ticket.id, ticket.reference, ticket.criticite, "Signalement securite (API)", dests,
            )
    return {
        "simulation": False, "resultat": "cree", "id": ticket.id, "reference": ticket.reference,
        "id_externe": ext_id, "canal": ticket.canal, "demandeur_verifie": ticket.demandeur_verifie,
    }


def _refuser_si_securite(ticket: Ticket) -> None:
    if ticket.niveau_securite in ("signale", "incident"):
        raise HTTPException(403, "Ticket securite reserve a l'interface informatique")


@router.post("/tickets/{reference}/statut", response_model=TicketOut, summary="Changer le statut d'un ticket",
             responses=_erreurs({403: TICKET_SECURITE, 404: INTROUVABLE, 409: "Transition de statut interdite"}), openapi_extra=_droit("tickets_ecriture"))
def change_ticket_statut_v1(
    reference: str,
    data: TicketStatutIn,
    background: BackgroundTasks,
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_ecriture")
    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    updated = tickets_svc.changer_statut(session, None, ticket.id, data.statut, actor_name=auth.actor)
    if updated.statut == "resolu" and updated.user_id:
        user = session.get(User, updated.user_id)
        if user and user.email:
            cloture_j = tickets_svc.cloture_auto_jours(session)
            background.add_task(
                tickets_svc.envoyer_notification_ticket,
                updated.id, updated.reference, updated.criticite, "Ticket resolu", user.email,
                cloture_jours=cloture_j if updated.niveau_securite not in ("signale", "incident") else None,
            )
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    link = integration.link_of(session, auth.systeme, "ticket", updated.id)
    return _ticket_v1_dict(updated, ents=ents, id_externe=link.externe_id if link else None)


@router.post("/tickets/{reference}/commentaires", status_code=201, response_model=CommentaireCreeOut,
             summary="Ajouter un commentaire (interne : droit tickets_interne en plus)",
             responses=_erreurs({403: TICKET_SECURITE, 404: INTROUVABLE, 409: "Ticket ferme ou annule"}), openapi_extra=_droit("tickets_ecriture"))
def add_ticket_comment_v1(
    reference: str,
    data: TicketCommentIn,
    background: BackgroundTasks,
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_ecriture")
    if data.interne:
        auth.need("tickets_interne")
    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    est_reponse_it = (not data.interne) and (data.auteur_type == "it")
    est_reponse_demandeur = (not data.interne) and (data.auteur_type == "demandeur")
    updated, comment = tickets_svc.ajouter_commentaire(
        session, None, ticket.id, contenu=data.contenu, interne=data.interne,
        actor_name=auth.actor, compter_premiere_reponse=est_reponse_it,
        reprendre_si_en_attente=est_reponse_demandeur,
    )
    if not comment.interne:
        if data.auteur_type == "it" and updated.user_id:
            user = session.get(User, updated.user_id)
            if user and user.email:
                background.add_task(
                    tickets_svc.envoyer_notification_ticket,
                    updated.id, updated.reference, updated.criticite, "Nouvelle reponse de l'informatique", user.email,
                )
        elif data.auteur_type == "demandeur":
            dests = tickets_svc.destinataires_reponse_salarie(session, updated)
            if dests:
                background.add_task(
                    tickets_svc.notifier_it_en_fond,
                    updated.id, updated.reference, updated.criticite, "Nouvelle reponse du salarie", dests,
                )
    return {"id": comment.id, "interne": comment.interne, "cree_le": comment.cree_le}


@router.get("/tickets/{reference}/pieces-jointes", response_model=list[PieceJointeOut],
            summary="Lister les pieces jointes d'un ticket (liste vide pour un ticket de securite)",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}), openapi_extra=_droit("tickets_lecture"))
def list_ticket_attachments_v1(reference: str, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_lecture")
    ticket = _ticket_by_ref(session, auth, reference)
    if ticket.niveau_securite in ("signale", "incident"):
        return []
    rows = att_svc.lister_pieces_jointes(session, "ticket", ticket.id)
    return [
        {"id": a.id, "nom": a.display_name, "mime_type": a.mime_type, "taille": a.size_bytes, "cree_le": a.cree_le}
        for a in rows
    ]


@router.post("/tickets/{reference}/pieces-jointes", status_code=201, response_model=PieceJointeOut,
             summary="Joindre un fichier a un ticket",
             responses=_erreurs({403: TICKET_SECURITE, 404: INTROUVABLE, 409: "Ticket ferme ou annule",
                                 413: "Fichier trop volumineux"}),
             openapi_extra=_droit("tickets_ecriture"))
def upload_ticket_attachment_v1(
    reference: str,
    file: UploadFile = File(...),
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_ecriture")
    ticket = _ticket_by_ref(session, auth, reference)
    locked = session.exec(select(Ticket).where(Ticket.id == ticket.id).with_for_update()).first()
    if not locked or locked.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    _refuser_si_securite(locked)
    if locked.statut in tickets_svc.STATUTS_FINAUX:
        raise HTTPException(409, "Impossible d'ajouter une piece jointe a un ticket ferme ou annule")
    max_bytes = att_svc.taille_max_mio(session) * 1024 * 1024
    raw = file.file.read(max_bytes + 1)
    att = att_svc.ajouter_piece_jointe(
        session, None, entity_type="ticket", entity_id=locked.id,
        filename=file.filename, data=raw, target_audit=locked.reference, actor_name=auth.actor,
    )
    locked.maj_le = att.cree_le
    locked.maj_publique_le = att.cree_le
    session.add(locked)
    session.commit()
    return {"id": att.id, "nom": att.display_name, "mime_type": att.mime_type, "taille": att.size_bytes, "cree_le": att.cree_le}
