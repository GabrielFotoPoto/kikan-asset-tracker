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

"""Administration des integrations : jetons d'API (informatique uniquement)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlmodel import Session, func, select

from .. import durees_jetons_assistant, jetons_duree, jetons_reseau
from ..docname import jour_local
from ..apitoken import DROITS, digest, new_token
from ..confirmation_regles import DROITS_RESERVES_ASSISTANT, DROITS_RESERVES_OUTIL, ROLE_DROITS, ROLES_DELEGANTS, roles_de
from ..audit import audit, audit_en_file, audit_scelle
from ..auth import require_roles
from ..db import get_session
from ..models import Account, ApiToken, ApiTokenScope, Entite, utcnow

router = APIRouter(prefix="/integrations", tags=["integrations"], dependencies=[Depends(require_roles("informatique"))])


class TokenIn(BaseModel):
    nom: str = Field(min_length=3, max_length=60)
    source: str = Field(default="api", pattern="^[a-z][a-z0-9_-]{1,29}$")
    droits: list[str] = Field(min_length=1)
    portee_globale: bool = False
    mode_strict: bool = True   # defaut protecteur : une valeur hors referentiel est refusee (souple = ancien comportement)
    entites: list[int] = Field(default_factory=list, max_length=200)
    # Bornes verifiees dans create_token (jetons_duree + A5/A6) : 422 avec le maximum regle, sans renvoyer la valeur recue.
    jours: int = jetons_duree.DUREE_PAR_DEFAUT_JOURS
    # Usage (lot 0c) : "outil" ecrit directement ; "assistant" agit pour une personne connectee et toute ecriture attend son clic.
    usage: Literal["outil", "assistant"] = "outil"
    roles_delegants: list[Literal["rh", "informatique", "lecture"]] = Field(default_factory=list, max_length=len(ROLES_DELEGANTS))
    # Hebergement : "externe" par defaut (le plus protecteur) ; "local" exige au moins une adresse (serveur d'IA).
    hebergement: Literal["local", "externe"] = "externe"
    ips_autorisees: list[str] = Field(default_factory=list, max_length=jetons_reseau.MAX_RESEAUX)

    @field_validator("nom")
    @classmethod
    def _nom(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("nom trop court")
        return v


class UsageIn(BaseModel):
    """Passage outil -> assistant (sens unique) : roles autorises a confier une conversation a ce jeton."""
    model_config = ConfigDict(extra="forbid")
    usage: Literal["assistant"]
    roles_delegants: list[Literal["rh", "informatique", "lecture"]] = Field(min_length=1, max_length=len(ROLES_DELEGANTS))


class HebergementIn(BaseModel):
    """Restreindre l'acces reseau d'un jeton existant (sens unique) : externe -> local, ou liste d'adresses resserree. Tout
    elargissement (repasser en externe, ajouter ou elargir une adresse, vider la liste) exige un nouveau jeton (422)."""
    model_config = ConfigDict(extra="forbid")
    hebergement: Literal["local", "externe"]
    ips_autorisees: list[str] = Field(default_factory=list, max_length=jetons_reseau.MAX_RESEAUX)


def _reseaux(hebergement: str, entrees: list[str]) -> tuple[str, ...]:
    """Adresses normalisees, ou 422 au message fixe (sans renvoyer la valeur recue)."""
    try:
        reseaux = jetons_reseau.analyser_reseaux(entrees)
        jetons_reseau.verifier_creation(hebergement, reseaux)
    except ValueError as exc:
        msg = str(exc)
        if msg == "Réseau trop large : au plus un /16 en IPv4 et un /48 en IPv6":
            raise HTTPException(422, "Réseau trop large : au plus un /16 en IPv4 et un /48 en IPv6") from None
        if msg == "Au plus 20 adresses ou réseaux":
            raise HTTPException(422, "Au plus 20 adresses ou réseaux") from None
        if msg == "Hébergement inconnu":
            raise HTTPException(422, "Hébergement inconnu") from None
        if msg == "Un jeton local exige au moins une adresse IP ou un réseau (serveur d'IA de l'organisation)":
            raise HTTPException(
                422,
                "Un jeton local exige au moins une adresse IP ou un réseau (serveur d'IA de l'organisation)",
            ) from None
        raise HTTPException(
            422,
            "Adresse IP ou réseau invalide (exemples : 10.0.0.12, 10.0.0.0/28, fd00::12)",
        ) from None
    return reseaux


SOUPLE_INTERDIT = "Mode souple impossible pour un assistant : une IA ne crée jamais de valeur de liste"
DROITS_ASSISTANT_SEULEMENT = "Ces droits exigent un jeton assistant avec validation humaine"
DROITS_OUTIL_SEULEMENT = "Ces droits exigent un jeton outil (jamais un assistant)"


def _verifier_usage(usage: str, roles: list[str], mode_strict: bool, droits: list[str]) -> str | None:
    """Roles delegants normalises (texte), ou 422 si l'usage et les roles, les droits ou le mode ne vont pas ensemble."""
    if usage == "outil":
        if roles:
            raise HTTPException(422, "Un jeton outil n'a pas de rôles délégants")
        interdits = sorted(DROITS_RESERVES_ASSISTANT.intersection(droits))
        if interdits:
            raise HTTPException(422, f"Ces droits exigent un jeton assistant avec validation humaine : {', '.join(interdits)}")
        return None
    interdits_outil = sorted(DROITS_RESERVES_OUTIL.intersection(droits))
    if interdits_outil:
        raise HTTPException(422, f"Ces droits exigent un jeton outil (jamais un assistant) : {', '.join(interdits_outil)}")
    if not roles:
        raise HTTPException(422, "Un assistant exige au moins un rôle autorisé à lui confier une conversation")
    if not mode_strict:
        raise HTTPException(422, SOUPLE_INTERDIT)
    if "lecture" in roles and not ROLE_DROITS["lecture"].intersection(droits):
        raise HTTPException(422, "Le rôle lecture exige un droit de lecture complémentaire")
    return ",".join(sorted(set(roles)))


def libelle_usage(t: ApiToken) -> str:
    return f"assistant ({t.roles_delegants})" if t.confirmation_requise else "outil"


class ModeIn(BaseModel):
    """Seul le mode change par cette route : tout autre champ (droits, perimetre, expiration) est refuse (422)."""
    model_config = ConfigDict(extra="forbid")
    mode_strict: StrictBool


def libelle_mode(strict: bool) -> str:
    return "strict" if strict else "souple"


def _view(session: Session, t: ApiToken, entite_ids: list[int] | None = None) -> dict:
    """Vue d'un jeton pour l'ecran ; entite_ids evite de relire la portee quand la liste l'a deja chargee."""
    if entite_ids is None:
        entite_ids = sorted(r.entite_id for r in session.exec(
            select(ApiTokenScope).where(ApiTokenScope.token_id == t.id)).all())
    return {"id": t.id, "nom": t.nom, "prefixe": t.prefixe, "source": t.source, "droits": t.droits.split(","),
            "portee_globale": t.portee_globale, "mode_strict": t.mode_strict, "entites": entite_ids, "expire_le": t.expire_le, "actif": t.actif,
            "usage": "assistant" if t.confirmation_requise else "outil", "roles_delegants": sorted(roles_de(t.roles_delegants)),
            "expire": t.expire_le < jour_local(), "cree_par": t.cree_par, "cree_par_account_id": t.cree_par_account_id,
            "cree_le": t.cree_le,
            "derniere_utilisation": t.derniere_utilisation, "utilisations": t.utilisations,
            "hebergement": t.hebergement, "ips_autorisees": (t.ips_autorisees or "").split(",") if t.ips_autorisees else []}


@router.get("/tokens")
def list_tokens(session: Session = Depends(get_session)):
    return lister_jetons(session)


def lister_jetons(session: Session) -> list[dict]:
    """Liste de l'ecran Integrations (ordre id decroissant)."""
    return _vues(session, session.exec(select(ApiToken).order_by(ApiToken.id.desc())).all(), tous=True)


def lister_jetons_pagine(session: Session, *, limit: int | None = None, offset: int = 0) -> tuple[int, list[dict]]:
    """Liste paginee en SQL des jetons, triee par id decroissant (deterministe, sans N+1 sur les scopes, pour /v1)."""
    if offset < 0:
        raise ValueError("offset doit etre positif ou nul")
    if limit is not None and limit < 1:
        raise ValueError("limit doit etre au moins 1")
    total = int(session.exec(select(func.count(ApiToken.id))).one())
    stmt = select(ApiToken).order_by(ApiToken.id.desc())
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    tokens = session.exec(stmt).all()
    return total, (_vues(session, tokens) if tokens else [])


def _vues(session: Session, tokens, *, tous: bool = False) -> list[dict]:
    """Vues des jetons dans l'ordre de tokens, portees chargees en une seule requete : toutes (ecran) ou celles des
    jetons de tokens (page /v1)."""
    stmt = select(ApiTokenScope)
    if not tous:
        stmt = stmt.where(ApiTokenScope.token_id.in_([t.id for t in tokens]))
    scopes: dict[int, list[int]] = {}
    for r in session.exec(stmt).all():
        scopes.setdefault(r.token_id, []).append(r.entite_id)
    return [_view(session, t, sorted(scopes.get(t.id, []))) for t in tokens]


@router.post("/tokens", status_code=201)
def create_token(data: TokenIn, session: Session = Depends(get_session),
                 admin: Account = Depends(require_roles("informatique"))):
    maintenant = utcnow()
    max_jours = durees_jetons_assistant.jeton_duree_max_jours(session)
    jours = data.jours if "jours" in data.model_fields_set else durees_jetons_assistant.jeton_duree_defaut_jours(session)
    try:
        expire_le = jetons_duree.echeance(maintenant, jours, max_jours=max_jours)
    except jetons_duree.EcheanceInterdite:
        raise HTTPException(422, jetons_duree.message_hors_bornes(max_jours)) from None
    bad = [d for d in data.droits if d not in DROITS]
    if bad:
        inconnus = ", ".join(bad)
        raise HTTPException(422, f"Droit inconnu : {inconnus}")
    if data.portee_globale and data.entites:
        raise HTTPException(400, "Un jeton global n'a pas de liste d'entités")
    if not data.portee_globale:
        if not data.entites:
            raise HTTPException(400, "Choisissez au moins une entité, ou un périmètre global")
        found = {e.id for e in session.exec(select(Entite).where(Entite.id.in_(data.entites))).all()}
        if found != set(data.entites):
            raise HTTPException(400, "Entité inconnue")
    roles = _verifier_usage(data.usage, data.roles_delegants, data.mode_strict, data.droits)
    reseaux = _reseaux(data.hebergement, data.ips_autorisees)
    raw = new_token()
    token = ApiToken(nom=data.nom, token_hash=digest(raw), prefixe=raw[:8], source=data.source,
                     droits=",".join(sorted(set(data.droits))), portee_globale=data.portee_globale, mode_strict=data.mode_strict,
                     expire_le=expire_le, cree_le=maintenant, cree_par=admin.username,
                     cree_par_account_id=admin.id,
                     confirmation_requise=data.usage == "assistant", roles_delegants=roles,
                     hebergement=data.hebergement, ips_autorisees=jetons_reseau.stocker(reseaux))
    session.add(token)
    session.flush()
    for eid in sorted(set(data.entites)):
        session.add(ApiTokenScope(token_id=token.id, entite_id=eid))
    audit_scelle(session, admin.username, "jeton_api_cree", target=str(token.id),
                 detail=f"{token.nom} ({token.droits}) {libelle_mode(token.mode_strict)}, {libelle_usage(token)}, "
                        f"{jetons_reseau.libelle(token.hebergement, token.ips_autorisees)}")
    session.commit()
    session.refresh(token)
    return {**_view(session, token), "jeton": raw}   # le jeton n'est montre qu'ici, une seule fois


@router.post("/tokens/{token_id}/revoquer")
def revoke_token(token_id: int, session: Session = Depends(get_session),
                 admin: Account = Depends(require_roles("informatique"))):
    token = session.exec(select(ApiToken).where(ApiToken.id == token_id).with_for_update()
                         .execution_options(populate_existing=True)).first()
    if not token:
        raise HTTPException(404, "Jeton introuvable")
    revoquer_jeton(session, token)
    audit_en_file(session, admin.username, "jeton_api_revoque", target=str(token.id), detail=token.nom)  # aboutit toujours
    session.commit()
    return _view(session, token)


def revoquer_jeton(session: Session, token: ApiToken) -> None:
    """Revocation (ecran et /v1), sans validation : definitive, aucune route ne reactive un jeton. Les delegations du jeton
    sont terminees et ses confirmations en attente annulees a l'ecriture (confirmations._fin_automatique_des_delegations)."""
    token.actif = False
    session.add(token)


@router.put("/tokens/{token_id}/mode")
def change_token_mode(token_id: int, data: ModeIn, session: Session = Depends(get_session),
                      admin: Account = Depends(require_roles("informatique"))):
    """Change le mode d'un jeton sans le recreer. Passer en souple autorise l'outil a ajouter des valeurs aux listes :
    l'interface demande une confirmation, le journal garde l'ancien et le nouveau mode (jamais le jeton)."""
    token = session.get(ApiToken, token_id)
    if not token:
        raise HTTPException(404, "Jeton introuvable")
    if not token.actif:
        raise HTTPException(409, "Jeton révoqué : son mode ne se modifie plus")
    if token.mode_strict == data.mode_strict:
        return _view(session, token)
    if token.confirmation_requise and not data.mode_strict:
        raise HTTPException(422, SOUPLE_INTERDIT)
    ancien = token.mode_strict
    token.mode_strict = data.mode_strict
    session.add(token)
    audit_scelle(session, admin.username, "jeton_api_mode_modifie", target=str(token.id),
                 detail=f"{token.nom} : {libelle_mode(ancien)} -> {libelle_mode(token.mode_strict)}")
    session.commit()
    session.refresh(token)
    return _view(session, token)


@router.put("/tokens/{token_id}/hebergement")
def restreindre_reseau(token_id: int, data: HebergementIn, session: Session = Depends(get_session),
                       admin: Account = Depends(require_roles("informatique"))):
    """Restreindre l'acces reseau d'un jeton (sens unique, voir HebergementIn). Confirme a l'ecran et trace."""
    token = session.exec(select(ApiToken).where(ApiToken.id == token_id).with_for_update()).first()
    if not token:
        raise HTTPException(404, "Jeton introuvable")
    if not token.actif:
        raise HTTPException(409, "Jeton révoqué : son hébergement ne se modifie plus")
    reseaux = _reseaux(data.hebergement, data.ips_autorisees)
    nouvelles = jetons_reseau.stocker(reseaux)
    if (data.hebergement, nouvelles) == (token.hebergement, token.ips_autorisees):
        return _view(session, token)
    if not jetons_reseau.est_restriction((token.hebergement, token.ips_autorisees), (data.hebergement, reseaux)):
        raise HTTPException(422, jetons_reseau.ELARGISSEMENT)
    avant = jetons_reseau.libelle(token.hebergement, token.ips_autorisees)
    token.hebergement, token.ips_autorisees = data.hebergement, nouvelles
    session.add(token)
    audit_scelle(session, admin.username, "jeton_api_reseau_restreint", target=str(token.id),
                 detail=f"{token.nom} : {avant} -> {jetons_reseau.libelle(token.hebergement, token.ips_autorisees)}")
    session.commit()
    session.refresh(token)
    return _view(session, token)


@router.put("/tokens/{token_id}/usage")
def change_token_usage(token_id: int, data: UsageIn, session: Session = Depends(get_session),
                       admin: Account = Depends(require_roles("informatique"))):
    """Exiger la validation humaine : un jeton outil devient assistant (toute ecriture attend le clic de la personne qui
    delegue). Sens unique : un assistant ne redevient jamais outil (creer un nouveau jeton). Le mode strict est impose."""
    token = session.get(ApiToken, token_id)
    if not token:
        raise HTTPException(404, "Jeton introuvable")
    if not token.actif:
        raise HTTPException(409, "Jeton révoqué : son usage ne se modifie plus")
    roles = _verifier_usage(data.usage, data.roles_delegants, True, token.droits.split(","))
    if token.confirmation_requise:
        if token.roles_delegants == roles:
            return _view(session, token)
        raise HTTPException(409, "Ce jeton est déjà un assistant : pour changer ses rôles, créer un nouveau jeton")
    etait_souple = not token.mode_strict
    token.confirmation_requise, token.roles_delegants, token.mode_strict = True, roles, True
    session.add(token)
    audit_scelle(session, admin.username, "jeton_api_usage_modifie", target=str(token.id),
                 detail=f"{token.nom} : outil -> {libelle_usage(token)}" + (", mode strict impose" if etait_souple else ""))
    session.commit()
    session.refresh(token)
    return _view(session, token)
