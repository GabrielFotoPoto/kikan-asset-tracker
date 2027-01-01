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

import hashlib
import logging
import re
import secrets
import time
from datetime import datetime, timedelta

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, select

from .. import durees_connexion
from ..audit import audit, audit_en_file, audit_scelle
from ..i18n import tr
from ..langue import langue_instance
from ..auth import (
    acteur_du_jeton_revoque,
    acteur_saisi,
    audit_actor,
    check_password_policy,
    clear_session_cookie,
    client_ip,
    create_access_token,
    decoder_jeton,
    duree_session_s,
    valider_nom_compte,
    generate_temp_password,
    get_current_account,
    hash_password,
    LoginLimiter,
    login_limiter,
    _bearer,
    require_roles,
    ResultatRevocation,
    revoquer_jeton,
    SCOPE_TRACE_EN_FILE,
    token_de_la_requete,
    set_session_cookie,
    verify_password,
)
from ..db import engine_annexe, get_session
from ..echecs_connexion import plafond as plafond_echecs
from ..expediteur_inconnu import est_cherchable
from ..adresse_portail import adresse_fiche, meme_adresse
from ..models import Account, AccountScope, EmployeeStatus, Entite, PasswordResetToken, RevokedToken, Role, User
from ..scope import compute_scope
from .. import jeton_session, ldap_auth, mailer, premiere_liaison, sso_policy

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger("kikan.security")

# Hash factice : verifie un mot de passe meme si le compte n'existe pas, pour que le
# temps de reponse ne revele pas quels identifiants existent.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


class LoginRequest(BaseModel):
    username: str
    password: str

    @field_validator("username")
    @classmethod
    def _username_valide(cls, v: str) -> str:
        if not est_cherchable(v):
            raise ValueError("Caractère invalide dans l'identifiant")
        return v

    @field_validator("password")
    @classmethod
    def _password_valide(cls, v: str) -> str:
        if any("\ud800" <= c <= "\udfff" for c in v):
            raise ValueError("Caractère invalide dans le mot de passe")
        return v


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str
    must_change_password: bool = False


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_email(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if len(value) > 200 or not EMAIL_RE.match(value):
        raise ValueError("Adresse e-mail invalide")
    return value


def _clean_name(value: str | None) -> str | None:
    value = re.sub(r"\s+", " ", (value or "")).strip()
    return value[:120] or None


class AccountCreate(BaseModel):
    username: str
    role: Role = Role.informatique
    nom_affiche: str | None = None
    email: str | None = None
    # Facultatif : sans mot de passe, un mot de passe provisoire est genere (affiche une seule fois).
    password: str | None = None
    # Portee des comptes RH et lecture (l'informatique voit toujours tout). Absente : aucune portee, a definir.
    portee_globale: bool | None = None
    entites: list[int] = Field(default_factory=list, max_length=200)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        return valider_nom_compte(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        return _clean_email(v)

    @field_validator("nom_affiche")
    @classmethod
    def _nom(cls, v):
        return _clean_name(v)


class AccountUpdate(BaseModel):
    actif: bool | None = None
    role: Role | None = None
    password: str | None = None
    nom_affiche: str | None = None
    email: str | None = None
    adresse_confirmee: str | None = Field(default=None, max_length=320)   # compte du portail : l'adresse vue a l'ecran
    secours: bool | None = None
    portee_globale: bool | None = None
    entites: list[int] | None = Field(default=None, max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        return _clean_email(v) if v is not None else None

    @field_validator("nom_affiche")
    @classmethod
    def _nom(cls, v):
        return _clean_name(v) if v is not None else None


class PasswordChange(BaseModel):
    old_password: str
    new_password: str


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: Role
    actif: bool
    nom_affiche: str | None = None
    email: str | None = None
    must_change_password: bool = False
    derniere_connexion: datetime | None = None
    source_auth: str = "local"
    sso_upn: str | None = None
    sso_lie: bool = False
    adresse_a_confirmer: bool = False   # compte local du portail : la fiche a une autre adresse
    secours: bool = False
    portee_globale: bool = True
    user_id: int | None = None
    entites: list[int] = []          # entites choisies (les sous-entites sont incluses automatiquement)
    portee: dict | None = None       # portee effective du compte connecte (/auth/me)

    @classmethod
    def from_account(cls, a: "Account") -> "AccountOut":
        out = cls.model_validate(a)
        out.sso_lie = bool(a.sso_oid)
        return out


class AccountCreated(AccountOut):
    mot_de_passe_provisoire: str | None = None  # renvoye UNE fois, jamais journalise


class ResetResult(BaseModel):
    mot_de_passe_provisoire: str


def _compte_au_journal(session: Session, account: Account | None, saisi: str, ldap_actif: bool) -> tuple[int | None, str]:
    """Id et libelle d'audit du compte vise, pour le journal seulement. La recherche par identifiant d'annuaire est faite meme si
    `account` est trouve : la duree ne doit pas dire si la saisie est un nom de compte."""
    id_ldap = ldap_auth.compte_vise(session, saisi) if ldap_actif else None
    acteur = acteur_saisi(account, saisi)
    if account is None and id_ldap is not None:
        return id_ldap, f"dem-{id_ldap}"   # meme libelle qu'audit_actor
    return (account.id if account else None), acteur


def _tracer_echec(compte_id: int | None, acteur: str, action: str, *, ip: str, status: int, detail: str | None = None) -> None:
    """Echec de connexion au journal, sous plafond : au-dela, il est compte dans le total (echecs_connexion.py)."""
    if plafond_echecs.a_detailler(acteur, action, ip=ip, status=status, detail=detail, compte_id=compte_id):
        audit(acteur, action, ip=ip, status=status, detail=detail)


def _salarie_actif(session: Session, account: Account) -> bool:
    user = session.get(User, account.user_id) if account.user_id is not None else None
    return bool(user and user.statut == EmployeeStatus.actif)


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, request: Request, response: Response, session: Session = Depends(get_session)):
    ip = client_ip(request)
    # Identifiant normalise une seule fois : meme cle pour le limiteur, le journal et la recherche du compte.
    username = data.username.strip().lower()
    account = session.exec(
        select(Account).where(func.lower(Account.username) == username)
    ).first()
    t0 = time.monotonic()   # le plancher de duree des 401 couvre aussi cette recherche
    ldap_actif = ldap_auth.is_active(session)
    # Un compte local du portail ferme (desactive, ou salarie parti) compte comme absent : l'annuaire verifie la saisie.
    # Un compte informatique, rh ou lecture n'est jamais ecarte.
    # De meme pour un compte du portail lie a Microsoft 365 seul : il n'a pas de mot de passe ici, l'annuaire decide.
    if ldap_actif and account is not None and account.role == Role.demandeur and (
            (account.source_auth == "local" and not (account.actif and _salarie_actif(session, account)))
            or (account.source_auth == "sso" and account.external_uid is None)):
        account = None
    vise_id, vise = _compte_au_journal(session, account, username, ldap_actif)
    wait = login_limiter.retry_after(ip, username)
    if wait:
        _tracer_echec(vise_id, vise, "login_bloque", ip=ip, status=429)
        raise HTTPException(429, "Trop de tentatives, réessayez plus tard",
                            headers={"Retry-After": str(wait)})

    # Aiguillage strict selon source_auth : un mot de passe local n'est JAMAIS envoye a l'annuaire AD/LDAP.
    def _uniform_401() -> None:
        if ldap_actif:
            rem = ldap_auth.login_fail_floor_sec() - (time.monotonic() - t0)
            if rem > 0:
                time.sleep(rem)
        raise HTTPException(401, "Identifiants invalides")

    if (account is not None and account.source_auth == "ldap") or (account is None and ldap_actif):
        if not ldap_actif:
            verify_password(data.password, _DUMMY_HASH)
            login_limiter.fail(ip, username)
            _tracer_echec(vise_id, vise, "login_echec", ip=ip, status=401)
            _uniform_401()
        if sso_policy.is_active(session) and sso_policy.read(session)["mode_local"] != "autorise" and not (account is not None and account.secours):
            verify_password(data.password, _DUMMY_HASH)
            login_limiter.fail(ip, username)
            _tracer_echec(vise_id, vise, "login_local_refuse", ip=ip, status=401, detail="reserve a Microsoft 365 ou aux comptes de secours")
            _uniform_401()
        cfg_ldap = ldap_auth.read_settings(session)
        ident = ldap_auth.authenticate(
            username, data.password,
            attribut=cfg_ldap["attribut"], groupe_dn=cfg_ldap["groupe_dn"],
        )
        if ident is None:
            verify_password(data.password, _DUMMY_HASH)
            login_limiter.fail(ip, username)
            _tracer_echec(vise_id, vise, "login_echec", ip=ip, status=401)
            _uniform_401()
        a_valider = None
        try:
            resolved = ldap_auth.resolve_ldap_account(session, ident)
        except premiere_liaison.LiaisonAValider as exc:
            resolved, a_valider = None, exc
        if resolved is None:
            session.rollback()   # rend la fiche et le compte avant l'attente du refus uniforme
            verify_password(data.password, _DUMMY_HASH)
            login_limiter.fail(ip, username)
            if a_valider:
                a_valider.tracer(ip=ip, status=401)
            else:
                # L'annuaire a prouve l'identite : seul le compte qui lui est lie est nomme, pas celui que la saisie designait.
                lie = session.exec(select(Account).where(Account.external_uid == ident.external_uid)).first()
                _tracer_echec(lie.id if lie else None, audit_actor(lie) if lie else "anonyme", "ldap_refuse", ip=ip, status=401, detail="demandeur non provisionne")
            _uniform_401()
        if not sso_policy.local_login_allowed(session, resolved):
            login_limiter.success(ip, username)
            audit(audit_actor(resolved), "login_local_refuse", ip=ip, status=403, detail="reserve a Microsoft 365 ou aux comptes de secours")
            raise HTTPException(403, "Connexion par mot de passe réservée aux comptes de secours : utilisez Microsoft 365")
        login_limiter.success(ip, username)
        audit(audit_actor(resolved), "login_ok", ip=ip, status=200, detail="ldap", verrou_sans_attente=True)
        token = create_access_token(resolved.username, resolved.role.value, resolved.token_epoch, act=audit_actor(resolved))
        set_session_cookie(request, response, token)
        return TokenResponse(access_token=token, username=resolved.username, role=resolved.role.value,
                             must_change_password=False)

    hashed = account.hashed_password if account else _DUMMY_HASH
    valid = verify_password(data.password, hashed)
    demandeur_ok = not account or account.role != Role.demandeur or _salarie_actif(session, account)
    if not account or not account.actif or not valid or not demandeur_ok:
        login_limiter.fail(ip, username)
        _tracer_echec(vise_id, vise, "login_echec", ip=ip, status=401)
        _uniform_401()

    if not sso_policy.local_login_allowed(session, account):
        login_limiter.success(ip, username)
        audit(audit_actor(account), "login_local_refuse", ip=ip, status=403, detail="reserve a Microsoft 365 ou aux comptes de secours")
        raise HTTPException(403, "Connexion par mot de passe réservée aux comptes de secours : utilisez Microsoft 365")
    login_limiter.success(ip, username)
    account.derniere_connexion = datetime.utcnow()
    session.add(account)
    session.commit()
    audit(audit_actor(account), "login_ok", ip=ip, status=200, verrou_sans_attente=True)
    token = create_access_token(account.username, account.role.value, account.token_epoch, act=audit_actor(account))
    set_session_cookie(request, response, token)
    return TokenResponse(access_token=token, username=account.username, role=account.role.value,
                         must_change_password=account.must_change_password)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
           session: Session = Depends(get_session)):
    """Ferme la session : efface le cookie et revoque le jeton (un jeton copie avant ne sert plus). 204 dans tous les cas
    (jeton valide, deja revoque, inconnu ou absent) ; le cookie est efface meme si la base echoue. Une erreur de base
    (interblocage detecte, delai de verrou) est rejouee une fois ; si elle persiste, reponse 503 neutre avec le cookie
    efface : la revocation n'est alors pas enregistree et l'appelant doit le savoir."""
    token = token_de_la_requete(request, cred)
    for essai in (1, 2):
        try:
            resultat = revoquer_jeton(session, token)
            break
        except DBAPIError as erreur:
            session.rollback()
            log.warning("Deconnexion : erreur de base au passage %d (%s)", essai, type(erreur.orig).__name__)
    else:
        indisponible = JSONResponse(status_code=503, content={"detail": "Déconnexion non confirmée, réessayez."})
        clear_session_cookie(indisponible)
        return indisponible
    clear_session_cookie(response)
    # Route publique : seul un jeton que CET appel a ferme laisse une trace, jamais un appel anonyme ou rejoue.
    if resultat is ResultatRevocation.REVOQUE:
        audit(acteur_du_jeton_revoque(token), "logout", status=204, ip=client_ip(request), sans_attendre=True)


# --- Fin de session : lecture du temps restant et prolongation sur clic (lot P5-e) ---
# Aucune lecture ne prolonge la session (pas de session glissante) ; seule POST /auth/session/prolonger emet un jeton neuf,
# a la demande de la personne. Les regles de temps (plafond de 12 h depuis la connexion) sont dans app/jeton_session.py.

SESSION_TERMINEE = "Session arrivée à son terme (durée maximale atteinte), reconnectez-vous."
# Chaque demande compte, aboutie ou non : une personne prolonge une fois par session ; le plafond de 12 h borne de toute facon.
prolongation_limiter = LoginLimiter(max_per_account=6, max_per_ip=10**9, window=300)


class SessionOut(BaseModel):
    restant_s: int
    plafond_restant_s: int
    duree_s: int
    avertir_avant_s: int
    peut_prolonger: bool


def _charge_de_la_session(request: Request, cred: HTTPAuthorizationCredentials | None) -> dict:
    """Charge du jeton de la requete ; s'il a expire depuis la garde (get_current_account), 401 uniforme et non une erreur 500."""
    try:
        return decoder_jeton(token_de_la_requete(request, cred) or "")
    except jwt.PyJWTError:
        raise HTTPException(401, "Session fermée, reconnectez-vous", headers={"WWW-Authenticate": "Bearer"}) from None


@router.get("/session", response_model=SessionOut)
def lire_session(request: Request, response: Response, cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
                 account: Account = Depends(get_current_account)):
    """Temps restant de la session courante, calcule par le serveur (le navigateur ne lit pas le cookie HttpOnly)."""
    response.headers["Cache-Control"] = "no-store"
    charge = _charge_de_la_session(request, cred)
    return SessionOut(**jeton_session.etat(charge, int(time.time()), duree_session_s()))


@router.post("/session/prolonger", response_model=SessionOut)
def prolonger_session(request: Request, response: Response, cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
                      account: Account = Depends(get_current_account), session: Session = Depends(get_session)):
    """Remplace le jeton de session par un jeton neuf (duree reglee, jamais au-dela de 12 h depuis la connexion) et revoque
    l'ancien. Meme garde que toute route de session : cookie valide, en-tete anti-CSRF, jeton non revoque, compte actif, version
    de session a jour. Refus uniformes : 401 (session invalide), 409 (plafond atteint, aucun jeton emis), 429 (trop de demandes).
    Le jeton remplace est ferme comme a la deconnexion : les delegations de l'assistant qui en dependent sont terminees."""
    response.headers["Cache-Control"] = "no-store"
    ip = client_ip(request)
    attente = prolongation_limiter.retry_after(ip, account.username)
    if attente:
        raise HTTPException(429, "Trop de demandes, réessayez dans un instant", headers={"Retry-After": str(attente)})
    prolongation_limiter.fail(ip, account.username)
    ancien = token_de_la_requete(request, cred)
    charge = _charge_de_la_session(request, cred)
    for essai in (1, 2):
        try:
            # Verrou de ligne du compte (rang 4) pour les controles ci-dessous. Deux prolongations simultanees du meme jeton
            # n'emettent qu'un successeur grace a la cle primaire de revoked_tokens.jti (voir revoquer_jeton), pas au verrou.
            compte = session.get(Account, account.id, with_for_update=True, populate_existing=True)
            if (not compte or not compte.actif or int(charge.get("te", 0)) != compte.token_epoch
                    or session.get(RevokedToken, str(charge.get("jti")))):
                session.rollback()
                raise HTTPException(401, "Session fermée, reconnectez-vous", headers={"WWW-Authenticate": "Bearer"})
            # Plafond verifie sous le verrou, avec l'heure de ce moment : l'attente du verrou peut avoir duree.
            if jeton_session.echeance_prolongee(charge, int(time.time()), duree_session_s()) is None:
                session.rollback()
                audit(audit_actor(account), "session_prolongation_refusee", status=409, detail="plafond de 12 h atteint")
                raise HTTPException(409, SESSION_TERMINEE)
            # Un successeur n'est emis que si CETTE requete a ferme l'ancien jeton : expire, sans jti ou deja revoque
            # (autre requete concurrente) = 401, aucun jeton neuf.
            if revoquer_jeton(session, ancien) is not ResultatRevocation.REVOQUE:
                session.rollback()
                raise HTTPException(401, "Session fermée, reconnectez-vous", headers={"WWW-Authenticate": "Bearer"})
            # Identite et version de session (token_epoch) reprises du jeton remplace, deja controlees plus haut sous le
            # verrou du compte : revoquer_jeton commite, donc ce verrou est relache. Ne pas relire le compte ici : une
            # revocation globale (token_epoch + 1) validee entre-temps rendrait le successeur valide malgre elle.
            identite = (compte.username, compte.role.value, audit_actor(compte), int(charge.get("te", 0)))
            break
        except DBAPIError as erreur:
            session.rollback()
            log.warning("Prolongation de session : erreur de base au passage %d (%s)", essai, type(erreur.orig).__name__)
    else:
        return JSONResponse(status_code=503, content={"detail": "Prolongation non confirmée, réessayez."},
                            headers={"Cache-Control": "no-store"})
    nom, role, acteur, epoch = identite
    neuf = create_access_token(nom, role, epoch, act=acteur, origine=jeton_session.origine(charge))
    set_session_cookie(request, response, neuf)
    etat = jeton_session.etat(decoder_jeton(neuf), int(time.time()), duree_session_s())
    audit(acteur, "session_prolongee", status=200,
          detail=f"fin dans {etat['restant_s']} s, plafond dans {etat['plafond_restant_s']} s")
    return SessionOut(**etat)


# --- Mot de passe oublie (libre-service) ---
# Lien a usage unique envoye a l'adresse du compte ; reponse identique que le compte existe ou non (pas d'enumeration) ;
# envoi en tache de fond (le temps de reponse ne trahit rien) ; tentatives limitees par adresse IP et par identifiant.

RESET_TTL_MIN = durees_connexion.BORNES["reset_mdp_min"][0]
reset_limiter = LoginLimiter(max_per_account=3, max_per_ip=15, window=900, partage=True, portee="reset")
# Toute demande acceptee repond apres cette duree au moins : sa rapidite ne dit pas si un compte existe.
FORGOT_DUREE_MIN_SEC = 0.25


def _reset_reponse(duree: int) -> dict[str, str]:
    return {"detail": "Si un compte correspond et que l'envoi d'e-mails est configuré, un lien de réinitialisation "
                      f"vient d'être envoyé à son adresse (valable {duree} minutes)."}


def _empreinte(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ForgotRequest(BaseModel):
    identifiant: str = Field(min_length=1, max_length=200)

    @field_validator("identifiant")
    @classmethod
    def _identifiant_valide(cls, v: str) -> str:
        if not est_cherchable(v):
            raise ValueError("Caractère invalide dans l'identifiant")
        return v


class ResetRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str


def _reset_disponible(session: Session) -> bool:
    cfg = mailer.load_config(session)
    return cfg.actif and cfg.pret and bool(mailer.public_url())


@router.get("/reset/config")
def reset_config(session: Session = Depends(get_session)):
    """Le lien « Mot de passe oublie ? » n'est propose que si l'envoi d'e-mails et l'adresse publique sont configures."""
    return {"disponible": _reset_disponible(session)}


def _send_reset_mail(to: str, link: str, duree: int | None = None) -> None:
    try:   # tache de fond : la requete tient encore sa connexion, lecture courte sur le pool annexe
        with Session(engine_annexe) as session:
            cfg = mailer.load_config(session)
            langue = langue_instance(session)
        ttl = duree if duree is not None else RESET_TTL_MIN
        subject = tr("mails_securite.reinitialisation.sujet", langue)
        body = tr("mails_securite.reinitialisation.corps", langue, echappement=mailer.echapper_parametre,
                  duree=ttl, lien=link)
        mailer.send(cfg, [to], subject, body)
    except Exception as exc:  # noqa: BLE001  (jamais d'echec visible : la reponse est deja partie)
        audit("systeme", "reset_mail_echec", detail=type(exc).__name__)


ESPACES = " \t\r\n\f\v"   # autour d'une adresse de fiche : les memes que str.strip()


def _compte_saisi(session: Session, saisi: str) -> Account | None:
    """Compte vise par une demande de lien : d'abord l'adresse actuelle d'une fiche, puis le nom du compte."""
    fiches = session.exec(select(Account).join(User, Account.user_id == User.id).where(
        Account.role == Role.demandeur, func.lower(func.trim(User.email, ESPACES)) == saisi)).all()
    if len(fiches) == 1:
        return fiches[0]
    account = session.exec(select(Account).where(func.lower(Account.username) == saisi)).first()
    if account:
        return account
    autres = session.exec(select(Account).where(Account.role != Role.demandeur,   # trace seulement : jamais de lien
                                                func.lower(Account.email) == saisi)).all()
    return autres[0] if len(autres) == 1 else None


@router.post("/forgot", status_code=202)
def forgot_password(data: ForgotRequest, request: Request, background: BackgroundTasks,
                    session: Session = Depends(get_session)):
    request.scope[SCOPE_TRACE_EN_FILE] = True   # compte existant ou non : meme delai, journal bloque ou non
    ip = client_ip(request)
    ident = data.identifiant.strip().lower()
    wait = reset_limiter.retry_after(ip, ident)
    if wait:
        raise HTTPException(429, "Trop de demandes, réessayez plus tard", headers={"Retry-After": str(wait)})
    reset_limiter.fail(ip, ident)  # chaque demande compte, qu'elle aboutisse ou non
    debut = time.monotonic()
    now = datetime.utcnow()
    account = _compte_saisi(session, ident)

    def adresse_du_lien(compte: Account | None) -> str:
        """Adresse de la fiche, confirmee par l'informatique, si ce compte peut recevoir un lien ; sinon vide."""
        # Portail salarie seulement, verifie en premier : un autre compte ne coute aucune lecture de reglage de plus.
        if not (compte and compte.role == Role.demandeur and compte.actif and compte.source_auth == "local"):
            return ""
        adresse = adresse_fiche(session, compte)
        if (mailer.valid_address(adresse) and meme_adresse(compte.email, adresse) and sso_policy.local_login_allowed(session, compte)
                and _reset_disponible(session)):
            return adresse
        return ""

    if account and adresse_du_lien(account):
        # Ordre de verrous unique (app/ordre_verrous.py) : le compte AVANT ses liens, comme sa desactivation, sa suppression et
        # la reinitialisation par lien. Sans lui, cette demande (suppression puis recreation des liens) et une desactivation
        # simultanee du compte pouvaient s'attendre l'une l'autre. L'etat est relu sous le verrou.
        account = session.exec(select(Account).where(Account.id == account.id).with_for_update()
                               .execution_options(populate_existing=True)).first()
    address = adresse_du_lien(account)
    for old in session.exec(select(PasswordResetToken).where(PasswordResetToken.expire_le < now)).all():
        session.delete(old)  # menage des liens expires (apres le verrou du compte : jamais un lien avant son compte)
    duree_reset = durees_connexion.reset_mdp_min(session)
    if address:
        for old in session.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == account.id)
                                .order_by(PasswordResetToken.id)).all():
            session.delete(old)  # un seul lien valide a la fois
        token = secrets.token_urlsafe(32)
        session.add(PasswordResetToken(account_id=account.id, token_hash=_empreinte(token),
                                       expire_le=now + timedelta(minutes=duree_reset)))
        audit_en_file(session, audit_actor(account), "reset_demande", ip=ip, status=202)
        session.commit()
        background.add_task(_send_reset_mail, address, f"{mailer.public_url()}/reinitialisation?token={token}", duree_reset)
    else:
        audit_en_file(session, acteur_saisi(account, ident), "reset_demande_ignoree", ip=ip, status=202)
        session.commit()
    session.close()   # aucune connexion a la base tenue pendant l'attente
    time.sleep(max(0.0, FORGOT_DUREE_MIN_SEC - (time.monotonic() - debut)))
    return _reset_reponse(duree_reset)


@router.post("/reset")
def reset_password_with_token(data: ResetRequest, request: Request, session: Session = Depends(get_session)):
    ip = client_ip(request)
    wait = reset_limiter.retry_after(ip, "lien")
    if wait:
        raise HTTPException(429, "Trop de tentatives, réessayez plus tard", headers={"Retry-After": str(wait)})
    now = datetime.utcnow()
    empreinte = _empreinte(data.token)
    # Ordre de verrous unique dans tout Kikan : le compte, PUIS ses jetons (comme le depart d'un salarie, la suppression d'un compte
    # et la connexion SSO ou LDAP). Verrouiller d'abord le jeton ferait s'interbloquer cette route avec un depart simultane.
    # Le jeton est donc lu sans verrou pour connaitre le compte, puis relu sous verrou une fois le compte verrouille : l'etat
    # (jeton, compte actif) est celui d'apres tout depart ou reinitialisation concurrent.
    compte_vise = session.exec(
        select(PasswordResetToken.account_id).where(PasswordResetToken.token_hash == empreinte)).first()
    account = (session.get(Account, compte_vise, with_for_update=True, populate_existing=True)
               if compte_vise is not None else None)
    row = session.exec(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == empreinte).with_for_update()
    ).first() if account else None
    portail_actif = False   # seul un compte du portail salarie se reinitialise par lien
    if account and account.role == Role.demandeur:
        u = session.get(User, account.user_id) if account.user_id is not None else None
        # Le lien ne vaut que si l'adresse de la fiche est toujours celle que l'informatique a confirmee (accounts.email).
        portail_actif = bool(u and u.statut == EmployeeStatus.actif and (u.email or "").strip()
                             and meme_adresse(account.email, u.email))
    if (not row or row.utilise_le or row.expire_le < now or not account or not account.actif or not portail_actif
            or not sso_policy.local_login_allowed(session, account)):
        reset_limiter.fail(ip, "lien")
        audit("anonyme", "reset_lien_refuse", ip=ip, status=400)
        raise HTTPException(400, "Lien invalide ou expiré : refaites une demande de réinitialisation")
    check_password_policy(data.new_password)  # un mot de passe refuse laisse le lien utilisable
    account.hashed_password = hash_password(data.new_password)
    account.must_change_password = False
    account.token_epoch += 1  # toutes les sessions ouvertes de ce compte sont revoquees
    session.add(account)
    for other in session.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == account.id)).all():
        session.delete(other)  # le lien utilise, comme les autres, disparait
    audit_scelle(session, audit_actor(account), "mot_de_passe_reinitialise_par_lien", ip=ip, status=200)
    session.commit()
    return {"detail": "Mot de passe modifié : vous pouvez vous connecter."}


def _adresse_du_portail(out: AccountOut, compte: Account, fiche: str | None) -> None:
    """Affiche l'adresse de la fiche, et dit si elle attend la confirmation de l'informatique."""
    out.email = (fiche or "").strip() or None
    out.adresse_a_confirmer = bool(out.email) and compte.source_auth == "local" and not meme_adresse(compte.email, out.email)


def account_out(session: Session, account: Account) -> AccountOut:
    out = AccountOut.from_account(account)
    if account.role == Role.demandeur:
        _adresse_du_portail(out, account, adresse_fiche(session, account))
    out.entites = sorted(r.entite_id for r in session.exec(select(AccountScope).where(AccountScope.account_id == account.id)).all())
    return out


def _set_scope(session: Session, account: Account, globale: bool, entites: list[int]) -> None:
    ids = sorted(set(entites))
    if ids and {e.id for e in session.exec(select(Entite).where(Entite.id.in_(ids))).all()} != set(ids):
        raise HTTPException(400, "Entité inconnue dans la portée")
    if globale and ids:
        raise HTTPException(400, "Une portée globale n'a pas de liste d'entités")
    account.portee_globale = globale
    for row in session.exec(select(AccountScope).where(AccountScope.account_id == account.id)).all():
        session.delete(row)
    session.flush()
    for eid in ids:
        session.add(AccountScope(account_id=account.id, entite_id=eid))


@router.get("/me", response_model=AccountOut)
def me(account: Account = Depends(get_current_account), session: Session = Depends(get_session)):
    out = account_out(session, account)
    scope = compute_scope(session, account)
    out.portee = {"globale": scope.globale, "vide": scope.vide, "entites": sorted(scope.ids)}
    return out


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    data: PasswordChange,
    request: Request,
    response: Response,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
):
    request.scope[SCOPE_TRACE_EN_FILE] = True   # un compte de secours a mot de passe provisoire doit travailler, journal bloque
    ip = client_ip(request)
    wait = login_limiter.retry_after(ip, account.username)
    if wait:
        raise HTTPException(429, "Trop de tentatives, réessayez plus tard",
                            headers={"Retry-After": str(wait)})
    # Verrou de ligne PostgreSQL : serialise deux changements simultanes et garantit l'increment atomique de token_epoch
    # tout en declenchant le hook ORM before_flush (revocation des delegations actives).
    locked = session.get(Account, account.id, with_for_update=True, populate_existing=True)
    if not locked or not locked.actif:
        raise HTTPException(401, "Compte inactif")
    if not verify_password(data.old_password, locked.hashed_password):
        login_limiter.fail(ip, locked.username)
        raise HTTPException(400, "Ancien mot de passe incorrect")
    check_password_policy(data.new_password)
    if verify_password(data.new_password, locked.hashed_password):
        raise HTTPException(400, "Le nouveau mot de passe doit être différent de l'ancien")
    locked.hashed_password = hash_password(data.new_password)
    locked.must_change_password = False
    locked.token_epoch += 1  # les autres sessions de ce compte sont revoquees
    session.add(locked)
    audit_en_file(session, audit_actor(locked), "mot_de_passe_change", ip=ip, status=200)
    session.commit()
    token = create_access_token(locked.username, locked.role.value, locked.token_epoch, act=audit_actor(locked))
    set_session_cookie(request, response, token)
    return TokenResponse(access_token=token, username=locked.username, role=locked.role.value)


AUTO_DESACTIVATION = "Vous ne pouvez pas désactiver votre propre compte"
DERNIER_INFORMATIQUE = "Impossible : ce serait le dernier compte informatique actif"
DERNIER_SECOURS = "Impossible : ce serait le dernier compte de secours actif"


def refus_desactivation(session: Session, target: Account, acteur_id: int | None) -> tuple[int, str] | None:
    """Controles de la desactivation d'un compte (ecran et /v1) : jamais le sien, jamais le dernier compte informatique
    actif (toujours de portee globale), jamais le dernier compte de secours quand le SSO est actif."""
    if target.id == acteur_id:
        return 409, AUTO_DESACTIVATION
    if target.role == Role.informatique and target.actif and not _other_admin_exists(session, target.id):
        return 409, DERNIER_INFORMATIQUE
    if (target.role == Role.informatique and target.secours and target.source_auth == "local"
            and sso_policy.is_active(session) and sso_policy.breakglass_count(session, exclude_id=target.id) < 1):
        return 409, DERNIER_SECOURS
    return None


def compte_verrouille(session: Session, account_id: int, *, acteur_id: int | None = None) -> Account | None:
    """Relit un compte apres avoir verrouille en une seule requete, par identifiants croissants, les comptes informatique
    actifs, le compte vise et (s'il est fourni) le compte de l'operateur. L'ecran et /v1 passent par ici : aucun croisement
    d'ordre entre deux comptes, et les deux derniers comptes informatique ne peuvent jamais etre retires ensemble."""
    ids_cibles = {account_id} | ({acteur_id} if acteur_id is not None else set())
    session.exec(
        select(Account)
        .where(or_(and_(Account.role == Role.informatique, Account.actif == True),  # noqa: E712
                   Account.id.in_(ids_cibles)))
        .order_by(Account.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return session.get(Account, account_id, populate_existing=True)


def desactiver_compte(target: Account) -> None:
    """Desactivation (ecran et /v1), sans validation : les sessions du compte sont revoquees, ses delegations terminees et
    leurs confirmations annulees a l'ecriture (confirmations._fin_automatique_des_delegations)."""
    target.actif = False
    target.token_epoch += 1


def _other_admin_exists(session: Session, exclude_id: int) -> bool:
    return session.exec(
        select(Account).where(Account.role == Role.informatique,
                              Account.actif == True,  # noqa: E712
                              Account.id != exclude_id)
    ).first() is not None


@router.get("/accounts", response_model=list[AccountOut],
            dependencies=[Depends(require_roles("informatique"))])
def list_accounts(session: Session = Depends(get_session)):
    return lister_comptes(session)


def lister_comptes(session: Session) -> list[AccountOut]:
    """Liste des comptes de l'ecran Comptes (triee par username)."""
    rows = session.exec(select(Account)).all()
    return _comptes_avec_entites(session, sorted(rows, key=lambda a: a.username), tous=True)


def lister_comptes_pagine(session: Session, *, limit: int | None = None,
                          offset: int = 0) -> tuple[int, list[AccountOut]]:
    """Liste paginee en SQL des comptes hors portail demandeur, triee par id croissant (deterministe, pour /v1)."""
    if offset < 0:
        raise ValueError("offset doit etre positif ou nul")
    if limit is not None and limit < 1:
        raise ValueError("limit doit etre au moins 1")
    filtre = Account.role != Role.demandeur
    total = int(session.exec(select(func.count(Account.id)).where(filtre)).one())
    stmt = select(Account).where(filtre).order_by(Account.id.asc())
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = session.exec(stmt).all()
    return total, (_comptes_avec_entites(session, rows) if rows else [])


def _comptes_avec_entites(session: Session, rows, *, tous: bool = False) -> list[AccountOut]:
    """Comptes dans l'ordre de rows, avec leurs entites chargees en une seule requete : toutes (ecran) ou celles des
    comptes de rows (page /v1)."""
    stmt = select(AccountScope)
    if not tous:
        stmt = stmt.where(AccountScope.account_id.in_([a.id for a in rows]))
    scopes: dict[int, list[int]] = {}
    for r in session.exec(stmt).all():
        scopes.setdefault(r.account_id, []).append(r.entite_id)
    fiches = [a.user_id for a in rows if a.role == Role.demandeur and a.user_id is not None]
    adresses = dict(session.exec(select(User.id, User.email).where(User.id.in_(fiches))).all()) if fiches else {}
    out = []
    for a in rows:
        item = AccountOut.from_account(a)
        if a.role == Role.demandeur:
            _adresse_du_portail(item, a, adresses.get(a.user_id))
        item.entites = sorted(scopes.get(a.id, []))
        out.append(item)
    return out


@router.post("/accounts", response_model=AccountCreated, status_code=201)
def create_account(data: AccountCreate, session: Session = Depends(get_session),
                   admin: Account = Depends(require_roles("informatique"))):
    if data.role == Role.demandeur:
        raise HTTPException(422, "Un compte demandeur se crée depuis la fiche salarié (/users/{id}/compte-demandeur)")
    provisional = None
    password = data.password
    if password is None:
        provisional = password = generate_temp_password()
    check_password_policy(password)
    if session.exec(select(Account).where(func.lower(Account.username) == data.username)).first():
        raise HTTPException(409, "Nom d'utilisateur déjà pris")
    account = Account(
        username=data.username,
        role=data.role,
        actif=True,
        hashed_password=hash_password(password),
        nom_affiche=data.nom_affiche,
        email=data.email,
        must_change_password=provisional is not None,  # mot de passe choisi par l'appelant : pas de changement force
        portee_globale=(data.role == Role.informatique),  # RH et lecture : aucune portee tant qu'elle n'est pas definie
    )
    if data.role == Role.informatique and (data.portee_globale is False or data.entites):
        raise HTTPException(400, "Les comptes informatique sont administrateurs : accès à toute l'organisation")
    session.add(account)
    session.flush()
    if data.role != Role.informatique and (data.portee_globale is not None or data.entites):
        _set_scope(session, account, bool(data.portee_globale), data.entites)
    audit_scelle(session, admin.username, "compte_cree", target=account.username, detail=f"role : {account.role.value}")
    session.commit()
    session.refresh(account)
    return AccountCreated(**account_out(session, account).model_dump(), mot_de_passe_provisoire=provisional)


@router.put("/accounts/{account_id}", response_model=AccountOut)
def update_account(
    account_id: int,
    data: AccountUpdate,
    session: Session = Depends(get_session),
    admin: Account = Depends(require_roles("informatique")),
):
    epoch_admin = admin.token_epoch
    target = compte_verrouille(session, account_id, acteur_id=admin.id)
    if not target:
        raise HTTPException(404, "Compte introuvable")
    if data.role is not None and (data.role == Role.demandeur or target.role == Role.demandeur) and data.role != target.role:
        raise HTTPException(422, "Le rôle demandeur ne peut pas être modifié depuis cette route")

    if data.actif is False:
        refus = refus_desactivation(session, target, admin.id)
        if refus:
            raise HTTPException(*refus)
    confirmee = None
    if data.adresse_confirmee is not None:
        if target.role != Role.demandeur:
            raise HTTPException(422, "Seule l'adresse d'un compte du portail se confirme")
        confirmee = adresse_fiche(session, target)
        if not confirmee or not meme_adresse(data.adresse_confirmee, confirmee):
            raise HTTPException(422, "L'adresse de la fiche a changé : rechargez la page avant de confirmer")
    adresse_saisie = "email" in data.model_fields_set
    if target.role == Role.demandeur and adresse_saisie:
        if not meme_adresse(data.email, adresse_fiche(session, target)):
            raise HTTPException(422, "L'adresse d'un compte du portail est reprise de la fiche du salarié")
        adresse_saisie = False
    removes_admin = (target.role == Role.informatique and target.actif
                     and data.role is not None and data.role != Role.informatique)
    if removes_admin and not _other_admin_exists(session, target.id):
        raise HTTPException(409, DERNIER_INFORMATIQUE)
    if not admin.actif or admin.role != Role.informatique or admin.token_epoch != epoch_admin:
        raise HTTPException(409, "Cette demande ne peut plus aboutir : votre session a changé")

    if data.role is not None and data.role != target.role and (target.sso_oid or target.source_auth == "ldap"):
        if target.secours:   # Microsoft ne change pas le role d'un compte de secours : le delier rend la main a l'ecran
            raise HTTPException(409, "Compte de secours lié à Microsoft 365 : déliez-le avant de changer son rôle")
        raise HTTPException(409, "Le rôle de ce compte est géré par Microsoft 365 ou Active Directory")
    if data.secours is not None and data.secours != target.secours:
        if data.secours and target.source_auth in ("sso", "ldap"):
            raise HTTPException(409, "Ce compte est géré par Microsoft 365 ou Active Directory : il n'a pas de mot de passe local")
        if not data.secours and target.role == Role.informatique and target.actif and sso_policy.is_active(session) \
                and sso_policy.breakglass_count(session, exclude_id=target.id) < 1:
            raise HTTPException(409, "Impossible : ce serait le dernier compte de secours actif")
    changed = []
    old_role = target.role
    revoke = False
    if data.actif is not None and data.actif != target.actif:
        target.actif = data.actif
        changed.append("actif")
        revoke = revoke or not data.actif
    if data.role is not None and data.role != target.role:
        target.role = data.role
        changed.append("role")
        revoke = True
    # Champ absent = inchange ; champ vide = efface (distinction par les champs effectivement envoyes).
    if "nom_affiche" in data.model_fields_set and data.nom_affiche != target.nom_affiche:
        target.nom_affiche = data.nom_affiche
        changed.append("nom")
    if adresse_saisie and data.email != target.email:
        target.email = data.email
        changed.append("email")
    if confirmee:   # seule confirmation : les liens deja emis disparaissent (compte verrouille plus haut)
        target.email = confirmee
        for jeton in session.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == target.id)).all():
            session.delete(jeton)
        changed.append("adresse_confirmee")
    if data.secours is not None and data.secours != target.secours:
        target.secours = data.secours
        changed.append("secours")
    if data.password is not None:
        if target.source_auth in ("sso", "ldap"):
            raise HTTPException(409, "Ce compte est géré par Microsoft 365 ou Active Directory : pas de mot de passe local")
        check_password_policy(data.password)
        target.hashed_password = hash_password(data.password)
        changed.append("password")
        revoke = True
    if revoke:
        target.token_epoch += 1  # les sessions ouvertes de ce compte sont revoquees
    # Portee : l'informatique est toujours globale ; un compte qui quitte l'informatique repart sans portee.
    scope_before = (target.portee_globale, sorted(r.entite_id for r in session.exec(select(AccountScope).where(AccountScope.account_id == target.id)).all()))
    if target.role == Role.informatique:
        if data.portee_globale is False or data.entites:
            raise HTTPException(400, "Les comptes informatique sont administrateurs : accès à toute l'organisation")
        _set_scope(session, target, True, [])
    else:
        if old_role == Role.informatique:  # un administrateur retrograde repart sans portee
            _set_scope(session, target, False, [])
        if data.portee_globale is not None or data.entites is not None:
            _set_scope(session, target, bool(data.portee_globale), data.entites or [])
    scope_after = (target.portee_globale, sorted(r.entite_id for r in session.exec(select(AccountScope).where(AccountScope.account_id == target.id)).all()))
    if scope_after != scope_before:
        changed.append("portee")
    session.add(target)
    # Seule une desactivation, sans rien d'autre, aboutit meme journal occupe : elle retire un acces.
    tracer = audit_en_file if changed == ["actif"] and not target.actif else audit_scelle
    tracer(session, admin.username, "compte_modifie", target=audit_actor(target),
           detail=",".join(changed) if changed else "aucun changement")
    session.commit()
    session.refresh(target)
    return account_out(session, target)


@router.post("/accounts/{account_id}/reset-password", response_model=ResetResult)
def reset_password(account_id: int, session: Session = Depends(get_session),
                   admin: Account = Depends(require_roles("informatique"))):
    """Nouveau mot de passe provisoire (affiche une seule fois), changement impose a la prochaine connexion."""
    target = session.get(Account, account_id, with_for_update=True, populate_existing=True)
    if not target:
        raise HTTPException(404, "Compte introuvable")
    if target.source_auth in ("sso", "ldap"):
        raise HTTPException(409, "Ce compte est géré par Microsoft 365 ou Active Directory : pas de mot de passe local")
    provisional = generate_temp_password()
    target.hashed_password = hash_password(provisional)
    target.must_change_password = True
    target.token_epoch += 1
    session.add(target)
    audit_scelle(session, admin.username, "mot_de_passe_reinitialise", target=audit_actor(target))
    session.commit()
    return ResetResult(mot_de_passe_provisoire=provisional)


class LierSso(BaseModel):
    upn: str = Field(max_length=200)

    @field_validator("upn")
    @classmethod
    def _upn(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Nom d'utilisateur Microsoft invalide (adresse du type prénom.nom@domaine)")
        return v


@router.post("/accounts/{account_id}/lier-sso", response_model=AccountOut)
def link_sso(account_id: int, data: LierSso, session: Session = Depends(get_session),
             admin: Account = Depends(require_roles("informatique"))):
    """Prepare la liaison d'un compte local a Microsoft 365 : la premiere connexion SSO de ce nom d'utilisateur
    Microsoft est rattachee a ce compte (jamais de rapprochement automatique par e-mail)."""
    target = session.get(Account, account_id)
    if not target:
        raise HTTPException(404, "Compte introuvable")
    if target.source_auth == "ldap":
        raise HTTPException(409, "Ce compte est géré par Active Directory (LDAP)")
    if target.sso_oid:
        raise HTTPException(409, "Ce compte est déjà lié à un compte Microsoft 365")
    if session.exec(select(Account).where(func.lower(Account.sso_upn) == data.upn, Account.id != target.id)).first():
        raise HTTPException(409, "Ce nom d'utilisateur Microsoft est déjà associé à un autre compte")
    target.sso_upn = data.upn
    session.add(target)
    detail = "liaison demandeur" if target.role == Role.demandeur else f"upn : {data.upn}"
    audit_scelle(session, admin.username, "compte_lie_sso", target=audit_actor(target), detail=detail)
    session.commit()
    session.refresh(target)
    return account_out(session, target)


@router.post("/accounts/{account_id}/delier-sso", response_model=AccountOut)
def unlink_sso(account_id: int, session: Session = Depends(get_session),
               admin: Account = Depends(require_roles("informatique"))):
    target = session.get(Account, account_id, with_for_update=True, populate_existing=True)
    if not target:
        raise HTTPException(404, "Compte introuvable")
    if target.source_auth == "sso":
        raise HTTPException(409, "Ce compte a été créé par Microsoft 365 : désactivez-le plutôt que de le délier")
    if not (target.sso_oid or target.sso_upn):
        raise HTTPException(409, "Ce compte n'est pas lié à Microsoft 365")
    target.sso_oid, target.sso_upn = None, None
    target.token_epoch += 1
    session.add(target)
    audit_scelle(session, admin.username, "compte_delie_sso", target=audit_actor(target))
    session.commit()
    session.refresh(target)
    return account_out(session, target)
