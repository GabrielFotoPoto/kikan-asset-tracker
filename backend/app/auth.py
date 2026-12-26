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

"""Authentification (JWT), politique de mots de passe, limitation des tentatives."""
import datetime
import enum
import hashlib
import hmac
import ipaddress
import logging
import os
import re
import secrets
import threading
import time

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, select

from . import jeton_session, proxies_confiance
from .db import engine, engine_annexe, entier_env, get_session
from .models import Account, LoginAttempt, RevokedToken, Role, Setting

log = logging.getLogger("kikan.security")

ENV = (os.environ.get("KIKAN_ENV") or "production").strip().lower()  # defaut sur : sans reglage, mode production
IS_PROD = ENV == "production"

ALGO = jeton_session.ALGO
TOKEN_TTL_MIN = int(os.environ.get("KIKAN_TOKEN_TTL_MIN", "240"))
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# Session du navigateur : jeton dans un cookie HttpOnly (illisible par le JavaScript, donc non volable par XSS).
# Le cookie est envoye automatiquement, d'ou deux protections contre le CSRF : SameSite=Strict et un en-tete
# personnalise obligatoire sur toute requete qui modifie (un site tiers ne peut pas l'ajouter sans autorisation CORS).
# Un jeton passe en "Authorization: Bearer" (scripts, tests) reste accepte et n'exige pas cet en-tete.
SESSION_COOKIE = "kikan_session"
SESSION_COOKIE_PATH = "/api"  # le front joint l'API par /api (Nginx) ; le cookie ne part pas vers les fichiers statiques
CSRF_HEADER = "x-kikan-request"
MIN_PASSWORD_LEN = 12
MAX_PASSWORD_BYTES = 72  # limite de bcrypt

_WEAK_SECRETS = {"", "dev-secret-change-me", "change-me", "secret"}


def _load_secret() -> str:
    value = os.environ.get("KIKAN_SECRET_KEY", "")
    if value in _WEAK_SECRETS or len(value) < 32:
        if IS_PROD:
            raise RuntimeError(
                "KIKAN_SECRET_KEY doit etre defini avec au moins 32 caracteres "
                "(ex. : python -c \"import secrets; print(secrets.token_urlsafe(48))\")"
            )
        log.warning(
            "KIKAN_SECRET_KEY absent ou faible : une cle aleatoire est generee "
            "(les sessions seront perdues au redemarrage). Definissez-la dans .env."
        )
        return secrets.token_urlsafe(48)
    return value


SECRET = _load_secret()


def decoder_jeton(token: str) -> dict:
    """Charge utile d'un jeton de session de Kikan (tolerance d'horloge : app/jeton_session.py) ; leve jwt.PyJWTError."""
    return jeton_session.decoder(token, SECRET)


# --- Mots de passe ---

def check_password_policy(password: str) -> None:
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise HTTPException(400, f"Mot de passe trop long ({MAX_PASSWORD_BYTES} octets maximum)")
    if len(password) < MIN_PASSWORD_LEN:
        raise HTTPException(400, f"Mot de passe trop court ({MIN_PASSWORD_LEN} caractères minimum)")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except Exception:  # noqa: BLE001
        return False


# --- Limitation des tentatives de connexion ---

def _dt_utc_naive(ts: float) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).replace(tzinfo=None)


def purger_tentatives_connexion(now: datetime.datetime | None = None, *, db_engine=None) -> int:
    """Supprime les lignes expirees de login_attempts. Appele par le planificateur (reminders.tick)."""
    instant = now or datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    eng = db_engine or engine_annexe
    with Session(eng) as ses:
        res = ses.exec(delete(LoginAttempt).where(LoginAttempt.expire_le <= instant))
        ses.commit()
        return int(res.rowcount or 0)


class LoginLimiter:
    """Verrouille temporairement apres trop d'echecs (en base si partage=True, sinon en memoire).

    Trois plafonds complementaires (fenetre glissante) :
    - compte + IP (`max_per_account`, 5 par defaut) : freine un attaquant sur une adresse sans verrouiller l'administrateur
      depuis une autre adresse ;
    - IP globale (`max_per_ip`, 30 par defaut) : freine l'enumeration ;
    - compte global (`max_global_account`, 20 par defaut sur `global_window` = 300 s) : freine une attaque distribuee sur
      plusieurs IP sans permettre un blocage permanent (un seul attaquant est coupe a 5 par compte+IP, les 429 ne prolongent
      jamais le verrouillage, et la fenetre globale reste courte et temporaire).
    Aucune donnee personnelle en clair en base : les cles sont des condensats HMAC-SHA256.
    """

    def __init__(
        self,
        max_per_account: int = 5,
        max_per_ip: int = 30,
        window: int = 900,
        *,
        max_global_account: int | None = None,
        global_window: int | None = None,
        partage: bool = False,
        portee: str = "login",
        db_engine=None,
    ):
        self.max_per_account = max_per_account
        self.max_per_ip = max_per_ip
        self.window = window
        self.max_global_account = max_global_account
        self.global_window = window if global_window is None else global_window
        self.partage = partage
        self.portee = portee
        self._engine = db_engine
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _cle_hmac(self, kind: str, valeur: str) -> str:
        return hmac.new(SECRET.encode(), f"{self.portee}|{kind}|{valeur}".encode(), hashlib.sha256).hexdigest()

    def _spec_cles(self, ip: str, username: str, compter_global: bool) -> list[tuple[str, int, int]]:
        user_norm = (username or "").strip().lower()
        specs = [
            (f"a|{ip}|{user_norm}", self.max_per_account, self.window),
            (f"i|{ip}", self.max_per_ip, self.window),
        ]
        if compter_global and self.max_global_account and user_norm:
            specs.append((f"g|{user_norm}", self.max_global_account, self.global_window))
        return specs

    def _recent(self, key: str, now: float, win: int) -> list[float]:
        recent = [t for t in self._fails.get(key, []) if now - t < win]
        if recent:
            self._fails[key] = recent
        else:
            self._fails.pop(key, None)
        return recent

    def _retry_after_mem(self, specs: list[tuple[str, int, int]], now: float) -> int:
        with self._lock:
            waits = []
            for key, limit, win in specs:
                recent = self._recent(key, now, win)
                if len(recent) >= limit:
                    waits.append(int(win - (now - recent[-limit])) + 1)
            return max(waits) if waits else 0

    def retry_after(self, ip: str, username: str, *, now: float | None = None, compter_global: bool = True) -> int:
        """Secondes a attendre (0 = autorise)."""
        instant = time.time() if now is None else now
        specs = self._spec_cles(ip, username, compter_global)
        if not self.partage:
            return self._retry_after_mem(specs, instant)
        hashed = [(self._cle_hmac(k.split("|", 1)[0], k.split("|", 1)[1]), limit, win) for k, limit, win in specs]
        max_win = max(win for _, _, win in hashed)
        seuil_global = _dt_utc_naive(instant - max_win)
        try:
            eng = self._engine or engine_annexe
            with Session(eng) as ses:
                lignes = ses.exec(
                    select(LoginAttempt.cle, LoginAttempt.horodatage)
                    .where(LoginAttempt.cle.in_([c for c, _, _ in hashed]), LoginAttempt.horodatage > seuil_global)
                    .order_by(LoginAttempt.horodatage)
                ).all()
        except Exception as exc:  # noqa: BLE001  (repli memoire si base momentanement indisponible)
            log.warning("Limiteur de connexion : lecture base impossible (%s), repli memoire", type(exc).__name__)
            return self._retry_after_mem(specs, instant)
        par_cle: dict[str, list[float]] = {}
        for cle, horodatage in lignes:
            ts = horodatage.replace(tzinfo=datetime.timezone.utc).timestamp()
            par_cle.setdefault(cle, []).append(ts)
        waits = []
        for cle, limit, win in hashed:
            recent = [t for t in par_cle.get(cle, ()) if instant - t < win]
            if len(recent) >= limit:
                waits.append(int(win - (instant - recent[-limit])) + 1)
        return max(waits) if waits else 0

    def fail(self, ip: str, username: str, *, now: float | None = None, compter_global: bool = True) -> None:
        instant = time.time() if now is None else now
        specs = self._spec_cles(ip, username, compter_global)
        if not self.partage:
            with self._lock:
                for key, _, _ in specs:
                    self._fails.setdefault(key, []).append(instant)
            return
        horo = _dt_utc_naive(instant)
        try:
            eng = self._engine or engine_annexe
            with Session(eng) as ses:
                for key, _, win in specs:
                    kind, val = key.split("|", 1)
                    ses.add(LoginAttempt(
                        cle=self._cle_hmac(kind, val),
                        horodatage=horo,
                        expire_le=_dt_utc_naive(instant + win),
                    ))
                ses.commit()
        except Exception as exc:  # noqa: BLE001
            log.warning("Limiteur de connexion : ecriture base impossible (%s), repli memoire", type(exc).__name__)
            with self._lock:
                for key, _, _ in specs:
                    self._fails.setdefault(key, []).append(instant)

    def success(self, ip: str, username: str, *, compter_global: bool = True) -> None:
        user_norm = (username or "").strip().lower()
        cles_mem = [f"a|{ip}|{user_norm}"]
        cles_db = [self._cle_hmac("a", f"{ip}|{user_norm}")]
        if compter_global and self.max_global_account and user_norm:
            cles_mem.append(f"g|{user_norm}")
            cles_db.append(self._cle_hmac("g", user_norm))
        with self._lock:
            for k in cles_mem:
                self._fails.pop(k, None)
        if not self.partage:
            return
        try:
            eng = self._engine or engine_annexe
            with Session(eng) as ses:
                ses.exec(delete(LoginAttempt).where(LoginAttempt.cle.in_(cles_db)))
                ses.commit()
        except Exception as exc:  # noqa: BLE001
            log.warning("Limiteur de connexion : reinitialisation base impossible (%s)", type(exc).__name__)


login_limiter = LoginLimiter(
    max_per_account=entier_env("KIKAN_LOGIN_MAX_FAILS", 5, 1, 100),
    max_per_ip=entier_env("KIKAN_LOGIN_MAX_FAILS_IP", 30, 5, 1000),
    max_global_account=entier_env("KIKAN_LOGIN_MAX_FAILS_COMPTE", 20, 5, 1000),
    window=entier_env("KIKAN_LOGIN_WINDOW_SEC", 900, 30, 86400),
    global_window=entier_env("KIKAN_LOGIN_COMPTE_WINDOW_SEC", 300, 30, 86400),
    partage=True,
    portee="login",
)


# Proxys de confiance pour X-Real-IP (KIKAN_TRUSTED_PROXIES) : par defaut le seul conteneur web (proxies_confiance).
_TRUSTED_PROXIES = proxies_confiance.analyser(os.environ.get("KIKAN_TRUSTED_PROXIES"))


def _is_trusted_proxy(peer: str) -> bool:
    return _TRUSTED_PROXIES.contient(peer)


def client_ip(request: Request) -> str:
    # X-Real-IP n'est accepte que depuis un reverse proxy de confiance et s'il s'agit d'une IP valide.
    peer = request.client.host if request.client else "?"
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    if real_ip and _is_trusted_proxy(peer):
        try:
            return str(ipaddress.ip_address(real_ip))
        except ValueError:
            pass
    return peer


# --- Jetons ---

def _ttl_minutes() -> int:
    """Duree de session reglable dans le parametrage (30 min a 12 h) ; sinon la valeur de l'environnement."""
    try:   # pool annexe : appelee pendant la connexion, quand la requete tient deja une connexion du pool principal
        with Session(engine_annexe) as session:
            row = session.get(Setting, "session_ttl_min")
        if row and row.value:
            return max(30, min(720, int(row.value)))
    except Exception:  # noqa: BLE001  (base indisponible ou valeur invalide : on retombe sur la valeur par defaut)
        pass
    return TOKEN_TTL_MIN


def duree_session_s() -> int:
    """Duree reglee d'un jeton de session, en secondes."""
    return _ttl_minutes() * 60


def audit_actor(account: "Account") -> str:
    """Libelle d'audit d'un compte : pseudonyme 'dem-<id>' pour un demandeur (RGPD), username sinon."""
    if account.role == Role.demandeur:
        return f"dem-{account.id}"
    return account.username


def acteur_saisi(account: "Account | None", saisi: str) -> str:
    """Libelle d'audit d'un identifiant saisi a la connexion.

    Compte connu : son libelle d'audit (dem-<id> pour un demandeur). Inconnu : une empreinte HMAC, jamais la saisie
    (ce peut etre un mot de passe tape dans le mauvais champ ou l'adresse d'un tiers).
    """
    if account:
        return audit_actor(account)
    digest = hmac.new(SECRET.encode(), saisi.strip().lower().encode(), hashlib.sha256).hexdigest()
    return f"inconnu:{digest[:10]}"


def create_access_token(username: str, role: str, epoch: int = 0, act: str | None = None, *, origine: int | None = None) -> str:
    """Jeton de session. `origine` (secondes) n'est passe que par la prolongation : elle reporte l'authentification d'origine,
    dont le plafond de 12 h court. Toute connexion l'omet, donc le compteur repart de zero (jeton_session.py)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    debut = int(now.timestamp())
    origine = debut if origine is None else origine
    payload = {
        "sub": username,
        "act": act or username,  # libelle d'audit (dem-<id> pour un demandeur)
        "role": role,
        "te": epoch,  # version de session du compte : change a chaque revocation
        "jti": secrets.token_urlsafe(16),  # identifiant du jeton : permet de le revoquer a la deconnexion
        "iat": now,
        "oiat": origine,  # authentification d'origine : plafond de 12 h au total, reporte par chaque prolongation
        "exp": jeton_session.echeance(origine, debut, duree_session_s()),
    }
    return jwt.encode(payload, SECRET, algorithm=ALGO)


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    secure = IS_PROD or request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    # Duree lue dans le jeton qui vient d'etre emis : evite de relire le parametrage en base une seconde fois.
    try:
        max_age = int(decoder_jeton(token)["exp"] - time.time())
    except Exception:  # noqa: BLE001
        max_age = _ttl_minutes() * 60
    response.set_cookie(SESSION_COOKIE, token, max_age=max(max_age, 1), httponly=True, secure=secure,
                        samesite="strict", path=SESSION_COOKIE_PATH)


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path=SESSION_COOKIE_PATH, httponly=True, samesite="strict")


USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._@-]{2,63}$")
DEMANDEUR_PSEUDO_RE = re.compile(r"^dem-\d+$")
RESERVED_USERNAMES = frozenset({"anonyme", "api", "systeme", "jeton-invalide"})


def est_nom_compte_reserve(username: str | None) -> bool:
    """Vrai si `username` correspond a un acteur technique ou pseudonyme `dem-<id>` du journal (insensible a la casse)."""
    v = (username or "").strip().lower()
    return v in RESERVED_USERNAMES or bool(DEMANDEUR_PSEUDO_RE.match(v))


def valider_nom_compte(username: str | None) -> str:
    """Normalise (strip + minuscules) et valide un identifiant de compte (USERNAME_RE + non reserve)."""
    v = (username or "").strip().lower()
    if not USERNAME_RE.match(v):
        raise ValueError("Identifiant invalide : 3 à 64 caractères, minuscules, chiffres et . _ - @")
    if est_nom_compte_reserve(v):
        raise ValueError("Identifiant réservé : ce nom est utilisé par le système")
    return v


def actor_from_request(request: Request) -> str:
    """Identifiant de l'appelant (sans acces base) pour le journal d'audit."""
    header = request.headers.get("authorization", "")
    if not header and request.cookies.get(SESSION_COOKIE):
        header = "bearer " + request.cookies[SESSION_COOKIE]
    if header.lower().startswith("bearer kik_"):
        return "api"  # jeton d'integration : le nom du jeton est ajoute au journal par l'API elle-meme
    if header.lower().startswith("bearer "):
        try:
            payload = decoder_jeton(header[7:])
            return str(payload.get("act") or payload.get("sub", "?"))
        except jwt.PyJWTError:
            return "jeton-invalide"
    return "anonyme"


_bearer = HTTPBearer(auto_error=False)


# Tant que le mot de passe est provisoire, seules ces routes sont accessibles.
ALLOWED_WHEN_PASSWORD_MUST_CHANGE = {"/auth/me", "/auth/change-password"}
# Cle de la portee de la requete posee quand le portail refuse une route a un salarie : le middleware d'audit journalise
# alors ce refus bien que la reponse soit un 404 (il ne trace sinon que les 401 et 403).
SCOPE_REFUS_PORTAIL = "kikan_refus_portail"
SCOPE_TRACE_EN_FILE = "kikan_trace_en_file"   # la trace generale de la requete n'attend pas le journal
# Refus par defaut pour le role demandeur : seules ces routes (gabarits FastAPI) lui sont accessibles.
ALLOWED_FOR_DEMANDEUR = {
    "/auth/me",
    "/auth/change-password",
    "/auth/logout",
    "/auth/session",
    "/auth/session/prolonger",
    "/apropos",
    "/branding",
    "/mon-espace/materiel",
    "/tickets",
    "/tickets/natures",
    "/tickets/{ticket_id}",
    "/tickets/{ticket_id}/statut",
    "/tickets/{ticket_id}/commentaires",
    "/tickets/{ticket_id}/pieces-jointes",
    "/tickets/{ticket_id}/pieces-jointes/{pj_id}",
}
_PASSWORD_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"  # sans caracteres ambigus


def generate_temp_password() -> str:
    """Mot de passe provisoire (16 caracteres, ~90 bits) : XXXX-XXXX-XXXX-XXXX."""
    chars = [secrets.choice(_PASSWORD_ALPHABET) for _ in range(16)]
    return "-".join("".join(chars[i:i + 4]) for i in range(0, 16, 4))


PURGE_REVOKED_LOT = 500


def _insert_revoked_token(session: Session):
    bind = getattr(session, "bind", None)
    if bind is None and hasattr(session, "get_bind"):
        try:
            bind = session.get_bind()
        except Exception:  # noqa: BLE001
            bind = None
    if bind is not None and bind.dialect.name == "sqlite":
        return sqlite_insert(RevokedToken)
    return pg_insert(RevokedToken)


def _supprimer_lot_jetons_revoques_expires(
    session: Session,
    now: datetime.datetime,
    lot_purge: int = PURGE_REVOKED_LOT,
) -> int:
    """Supprime un lot borne de lignes expirees de revoked_tokens (FOR UPDATE SKIP LOCKED) sans commit.

    Requete unique partagee entre revoquer_jeton() (deconnexion) et purger_jetons_revoques() (planificateur) :
    table feuille, aucun verrou de rang inferieur, SKIP LOCKED evite de bloquer sur une purge concurrente.
    """
    if lot_purge <= 0:
        return 0
    a_purger = (
        select(RevokedToken.jti)
        .where(RevokedToken.expire_le < now)
        .order_by(RevokedToken.expire_le, RevokedToken.jti)
        .limit(lot_purge)
        .with_for_update(skip_locked=True)
    )
    res = session.exec(
        delete(RevokedToken)
        .where(RevokedToken.jti.in_(a_purger))
        .execution_options(synchronize_session=False)
    )
    return int(getattr(res, "rowcount", 0) or 0)


def purger_jetons_revoques(
    session: Session,
    now: datetime.datetime | None = None,
    *,
    lot_purge: int = PURGE_REVOKED_LOT,
) -> int:
    """Purge periodique d'un lot borne de lignes expirees de revoked_tokens (appelee par reminders.tick).

    Transaction courte et isolee sur la seule table feuille revoked_tokens (aucun verrou de rang inferieur,
    FOR UPDATE SKIP LOCKED) : idempotente, non bloquante et sure en multi-instances comme face aux deconnexions.
    """
    instant = now or datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    if instant.tzinfo is not None:
        instant = instant.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    supprimes = _supprimer_lot_jetons_revoques_expires(session, instant, lot_purge)
    session.commit()
    return supprimes


class ResultatRevocation(enum.Enum):
    """Ce que revoquer_jeton a reellement fait : seul REVOQUE prouve que CET appel a ferme le jeton."""
    REVOQUE = "revoque"
    DEJA_REVOQUE = "deja_revoque"
    EXPIRE = "expire"
    INVALIDE = "invalide"   # absent, mal signe ou sans jti/exp


def revoquer_jeton(session: Session, token: str | None, *, lot_purge: int = PURGE_REVOKED_LOT) -> ResultatRevocation:
    """Ferme un jeton de session (deconnexion, prolongation) : il est refuse jusqu'a son expiration, puis la ligne est purgee.

    Sans effet, et sans erreur ni acces a la base, si le jeton est absent, invalide, deja expire ou emis avant
    l'introduction du jti (il expire alors de lui-meme, 12 h au plus) : la route est publique, un appelant anonyme ne
    declenche donc ni purge ni ecriture. Pour un jeton signe, un lot borne de lignes expirees est supprime au passage en
    une seule requete SQL (FOR UPDATE SKIP LOCKED) et l'insertion du jti est idempotente (ON CONFLICT DO NOTHING).
    Le resultat distingue les cas : la deconnexion repond 204 dans tous les cas et ne trace que REVOQUE, la prolongation
    n'emet un successeur que pour REVOQUE.
    Appelants : POST /auth/logout (sans verrou tenu en amont) et POST /auth/session/prolonger (verrou du compte, rang 4) ;
    les autres revocations passent par le crochet before_flush de confirmations.py ; la purge periodique passe par
    purger_jetons_revoques via reminders.tick.
    """
    from . import confirmations

    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    try:
        payload = decoder_jeton(token or "")
        jti, exp = payload.get("jti"), payload.get("exp")
    except jwt.ExpiredSignatureError:
        return ResultatRevocation.EXPIRE
    except jwt.PyJWTError:
        return ResultatRevocation.INVALIDE
    if not (jti and exp):
        return ResultatRevocation.INVALIDE
    # Ferme d'abord d'eventuelles delegations liees au jti (verrous rangs 4 puis 6) pour que revoked_tokens reste feuille.
    confirmations.fermer_delegations_pour_jti(session, str(jti))
    # Purge bornee en une requete SQL : SKIP LOCKED evite de bloquer sur des lignes deja en cours de purge ailleurs.
    _supprimer_lot_jetons_revoques_expires(session, now, lot_purge)
    # Le jeton reste accepte jusqu'a exp + la tolerance d'horloge : la ligne doit vivre au moins aussi longtemps.
    fin = int(exp) + jeton_session.TOLERANCE_HORLOGE_S
    expire_le = datetime.datetime.fromtimestamp(fin, datetime.timezone.utc).replace(tzinfo=None)
    insertion = session.exec(
        _insert_revoked_token(session)
        .values(jti=str(jti), expire_le=expire_le)
        .on_conflict_do_nothing(index_elements=["jti"])
    )
    session.commit()
    return ResultatRevocation.REVOQUE if insertion.rowcount == 1 else ResultatRevocation.DEJA_REVOQUE


def acteur_du_jeton_revoque(token: str) -> str:
    """Acteur du jeton que revoquer_jeton vient de fermer (REVOQUE), et non de l'en-tete Authorization : le jeton ferme peut
    venir du cookie. Signature reverifiee, pas l'echeance : il a pu expirer depuis la revocation."""
    charge = jwt.decode(token, SECRET, algorithms=[jeton_session.ALGO], leeway=jeton_session.TOLERANCE_HORLOGE_S,
                        options={"verify_exp": False})
    return str(charge.get("act") or charge.get("sub", "?"))


def token_de_la_requete(request: Request, cred: HTTPAuthorizationCredentials | None) -> str | None:
    """Jeton presente dans la requete : en-tete Bearer, sinon cookie de session."""
    return cred.credentials if cred is not None else request.cookies.get(SESSION_COOKIE)


def get_current_account(
    request: Request,
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
) -> Account:
    token = cred.credentials if cred is not None else None
    from_cookie = False
    if token is None:
        token = request.cookies.get(SESSION_COOKIE)
        from_cookie = token is not None
    if token is None:
        raise HTTPException(401, "Authentification requise", headers={"WWW-Authenticate": "Bearer"})
    if from_cookie and request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(403, "En-tête anti-CSRF manquant")
    try:
        payload = decoder_jeton(token)
    except jwt.PyJWTError:
        raise HTTPException(401, "Token invalide ou expiré", headers={"WWW-Authenticate": "Bearer"})
    jti = payload.get("jti")
    if jti and session.get(RevokedToken, str(jti)):
        raise HTTPException(401, "Session fermée, reconnectez-vous", headers={"WWW-Authenticate": "Bearer"})
    account = session.exec(
        select(Account).where(func.lower(Account.username) == str(payload.get("sub", "")).lower())
    ).first()
    if not account or not account.actif:
        raise HTTPException(401, "Compte inconnu ou désactivé", headers={"WWW-Authenticate": "Bearer"})
    if int(payload.get("te", 0)) != account.token_epoch:
        raise HTTPException(401, "Session révoquée, reconnectez-vous", headers={"WWW-Authenticate": "Bearer"})
    if account.must_change_password and request.url.path not in ALLOWED_WHEN_PASSWORD_MUST_CHANGE:
        raise HTTPException(403, "Changement de mot de passe requis")
    if account.role == Role.demandeur:
        route = request.scope.get("route")
        route_path = getattr(route, "path", None)
        if route_path not in ALLOWED_FOR_DEMANDEUR:
            # 404 identique a celui d'une route inconnue : la route ne revele pas son existence, mais la tentative est tracee.
            request.scope[SCOPE_REFUS_PORTAIL] = True
            raise HTTPException(404, "Not Found")
    return account


def demandeur_dep(
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
):
    """Dependance unique d'isolation pour le portail salarie (regle 1 du §2 de docs/TICKETS.md).

    Pour un demandeur, verifie a CHAQUE requete que user_id n'est pas nul et que la fiche User
    liee existe et a le statut actif. Retourne (account, user) pour un demandeur, (account, None) sinon.
    """
    from .models import EmployeeStatus, User

    if account.role != Role.demandeur:
        return account, None
    if account.user_id is None:
        raise HTTPException(403, "Compte demandeur non rattaché à une fiche salarié active")
    user = session.get(User, account.user_id)
    if not user or user.statut != EmployeeStatus.actif:
        raise HTTPException(403, "Accès portail suspendu (salarié inactif)")
    return account, user


def desactiver_compte_salarie(session: Session, user_id: int) -> bool:
    """Coupe immediatement l'acces portail d'un salarie passe sorti (revoque ses sessions et jetons reset). Vrai si le compte
    etait encore actif."""
    from .models import PasswordResetToken

    acc = session.exec(select(Account).where(Account.user_id == user_id).with_for_update()).first()
    if not acc:
        return False
    etait_actif = acc.actif
    acc.actif = False
    acc.token_epoch += 1
    session.add(acc)
    for tok in session.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == acc.id)).all():
        session.delete(tok)
    return etait_actif


def supprimer_compte_salarie(session: Session, user_id: int) -> bool:
    """Supprime le compte portail d'un salarie (et ses jetons/portees) dans la transaction de purge/suppression."""
    from .models import AccountScope, PasswordResetToken

    acc = session.exec(select(Account).where(Account.user_id == user_id).with_for_update()).first()
    if not acc:
        return False
    for tok in session.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == acc.id)).all():
        session.delete(tok)
    for sc in session.exec(select(AccountScope).where(AccountScope.account_id == acc.id)).all():
        session.delete(sc)
    session.flush()
    session.delete(acc)
    session.flush()
    return True


def writer_guard(*write_roles: str):
    """Authentifie toute requete ; limite les ecritures aux roles indiques."""
    allowed = set(write_roles)

    def dep(request: Request, account: Account = Depends(get_current_account)) -> Account:
        if request.method in MUTATING and account.role not in allowed:
            raise HTTPException(403, "Droits insuffisants pour cette action")
        return account

    return dep


def require_roles(*roles: str):
    allowed = set(roles)

    def dep(account: Account = Depends(get_current_account)) -> Account:
        if account.role not in allowed:
            raise HTTPException(403, "Droits insuffisants")
        return account

    return dep


def revalidation(garde):
    """Dependance : rend une fonction qui rejoue `garde` (require_roles...) et toute l'authentification de la requete, avec les memes
    refus. Pour une route qui ecrit longtemps apres son entree : l'appeler une fois le compte verrouille et relu (rang 4)."""
    def dep(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer), session: Session = Depends(get_session)):
        return lambda: garde(get_current_account(request, cred, session))

    return dep


def require_roles_or_404(*roles: str):
    """Comme require_roles, mais un compte hors droits recoit 404 : la route ne revele pas son existence."""
    allowed = set(roles)

    def dep(account: Account = Depends(get_current_account)) -> Account:
        if account.role not in allowed:
            raise HTTPException(404, "Not Found")
        return account

    return dep


def ensure_bootstrap_account() -> None:
    """Cree le premier compte informatique si aucun compte n'existe.

    Sans KIKAN_ADMIN_PASSWORD, un mot de passe aleatoire est genere et affiche
    UNE SEULE FOIS dans les journaux du conteneur (docker compose logs api).
    """
    with Session(engine) as session:
        if session.exec(select(Account)).first():
            return
        raw_username = os.environ.get("KIKAN_ADMIN_USER", "admin")
        try:
            username = valider_nom_compte(raw_username)
        except ValueError as exc:
            raise RuntimeError(f"KIKAN_ADMIN_USER invalide : {exc}") from exc
        password = os.environ.get("KIKAN_ADMIN_PASSWORD", "")
        generated = False
        if not password:
            password = secrets.token_urlsafe(16)
            generated = True
        elif len(password) < MIN_PASSWORD_LEN:
            log.warning("KIKAN_ADMIN_PASSWORD est trop court (%d caracteres minimum) : "
                        "changez-le des la premiere connexion.", MIN_PASSWORD_LEN)
        session.add(Account(
            username=username,
            role=Role.informatique,
            actif=True,
            hashed_password=hash_password(password),
            must_change_password=generated,  # mot de passe affiche dans les journaux : inutilisable apres la 1re connexion
        ))
        session.commit()
        if generated:
            log.warning("COMPTE INITIAL CREE - identifiant : %s - mot de passe : %s "
                        "(affiche une seule fois, changez-le)", username, password)
