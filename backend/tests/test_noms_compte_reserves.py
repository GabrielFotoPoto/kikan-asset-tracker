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

"""Refus des noms de compte reserves aux acteurs techniques et pseudonymes dem-<id> (local, portail, bootstrap, LDAP, SSO)."""
import asyncio
import json
from urllib.parse import quote

from fastapi import FastAPI
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, select

from app import auth as auth_mod
from app import ldap_auth, sso
from app.db import get_session
from app.models import Account, Role, User
from app.routers import auth as auth_router
from app.routers import portail as portail_router
from app.routers import sso as sso_router

NOMS_RESERVES = ("anonyme", "api", "systeme", "jeton-invalide", "dem-1", "dem-123456")
VARIANTES_INVALIDE_OU_RESERVE = (
    "anonyme",
    "api",
    "systeme",
    "jeton-invalide",
    "dem-1",
    "dem-123456",
    "DEM-42",
    "Anonyme",
    " SYSTEME ",
    "api:assistant",
    "inconnu:abcd1234",
    "anonyme\u200b",
    "syst\xe8me",
)


def _appeler_asgi(
    app: FastAPI,
    path: str,
    method: str = "GET",
    *,
    json_body: dict | None = None,
    query: str = "",
    cookies: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Appelle une application ASGI directement sans dependre de httpx/TestClient."""
    body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
    headers = []
    if json_body is not None:
        headers.append((b"content-type", b"application/json"))
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", cookie_str.encode("latin-1")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query.encode("ascii"),
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    entetes: dict[str, str] = {}
    morceaux: list[bytes] = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
            entetes.update({k.decode("latin-1").lower(): v.decode("latin-1") for k, v in message.get("headers", [])})
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, entetes, b"".join(morceaux)


@pytest.fixture
def session_memoire():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session, engine


@pytest.fixture
def app_it(session_memoire, monkeypatch):
    session, _ = session_memoire
    admin = Account(
        username="admin-test",
        role=Role.informatique,
        actif=True,
        hashed_password="x",
        portee_globale=True,
    )
    session.add(admin)
    session.commit()
    session.refresh(admin)

    app = FastAPI()
    app.include_router(auth_router.router)
    app.include_router(portail_router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[auth_mod.get_current_account] = lambda: admin
    monkeypatch.setattr(auth_router, "audit", lambda *a, **kw: None)
    monkeypatch.setattr(portail_router, "audit", lambda *a, **kw: None)
    return app, session


@pytest.mark.parametrize("nom", VARIANTES_INVALIDE_OU_RESERVE)
def test_creation_locale_refuse_nom_reserve_ou_espace_noms(nom):
    with pytest.raises(ValidationError):
        auth_router.AccountCreate(username=nom, role=Role.informatique)


@pytest.mark.parametrize("nom", VARIANTES_INVALIDE_OU_RESERVE)
def test_route_creation_locale_retourne_422(app_it, nom):
    app, _ = app_it
    status, _, _ = _appeler_asgi(app, "/auth/accounts", "POST", json_body={"username": nom, "role": "informatique"})
    assert status == 422


def test_creation_locale_accepte_nom_normal_et_refuse_collision_409(app_it):
    app, _ = app_it
    s1, _, _ = _appeler_asgi(
        app, "/auth/accounts", "POST",
        json_body={"username": "jean.dupont", "role": "informatique", "password": "Sec-Test-Passw0rd-2026!"},
    )
    assert s1 == 201
    s2, _, _ = _appeler_asgi(
        app, "/auth/accounts", "POST",
        json_body={"username": "jean.dupont", "role": "informatique", "password": "Sec-Test-Passw0rd-2026!"},
    )
    assert s2 == 409


@pytest.mark.parametrize("ident", ["anonyme", "Anonyme", "dem-1", "dem-123456", "api:jeton", "inconnu:1234", "syst\xe8me"])
def test_portail_creation_compte_demandeur_retourne_422(app_it, ident):
    app, session = app_it
    u = User(matricule="ZZ-TEST-P", nom="Martin", prenom="Luc", email=ident, statut="actif")
    session.add(u)
    session.commit()
    session.refresh(u)

    status, _, _ = _appeler_asgi(app, f"/users/{u.id}/compte-demandeur", "POST", json_body={"mode": "mot_de_passe"})
    assert status == 422


@pytest.mark.parametrize("nom", VARIANTES_INVALIDE_OU_RESERVE)
def test_bootstrap_refuse_nom_reserve_ou_invalide(session_memoire, monkeypatch, nom):
    session, engine = session_memoire
    monkeypatch.setattr(auth_mod, "engine", engine)
    monkeypatch.setenv("KIKAN_ADMIN_USER", nom)
    monkeypatch.setenv("KIKAN_ADMIN_PASSWORD", "Sec-Test-Passw0rd-2026!")
    with pytest.raises(RuntimeError):
        auth_mod.ensure_bootstrap_account()
    assert session.exec(select(Account)).all() == []


def test_bootstrap_normalise_casse_et_espaces_valides(session_memoire, monkeypatch):
    session, engine = session_memoire
    monkeypatch.setattr(auth_mod, "engine", engine)
    monkeypatch.setenv("KIKAN_ADMIN_USER", " Admin-Boot ")
    monkeypatch.setenv("KIKAN_ADMIN_PASSWORD", "Sec-Test-Passw0rd-2026!")
    auth_mod.ensure_bootstrap_account()
    acc = session.exec(select(Account)).first()
    assert acc is not None and acc.username == "admin-boot"


@pytest.mark.parametrize("nom", NOMS_RESERVES)
def test_ldap_refuse_provisionnement_nom_reserve_et_login_trace_ldap_refuse(session_memoire, monkeypatch, nom):
    session, _ = session_memoire
    user = User(matricule="ZZ-TEST-1", nom="Dupont", prenom="Jean", email=nom, statut="actif")
    session.add(user)
    session.commit()

    ident = ldap_auth.LdapIdentity(
        external_uid="uid-test-1",
        sam=nom,
        upn=nom,
        email=nom,
        display_name="Jean Dupont",
        attribut="mail",
    )
    assert ldap_auth.resolve_ldap_account(session, ident) is None
    assert session.exec(select(Account)).all() == []

    traces = []
    monkeypatch.setattr(auth_router, "audit", lambda actor, action, **kw: traces.append((actor, action, kw)))
    monkeypatch.setattr(auth_router.ldap_auth, "is_active", lambda s: True)
    monkeypatch.setattr(auth_router.ldap_auth, "login_fail_floor_sec", lambda: 0.0)
    monkeypatch.setattr(auth_router.ldap_auth, "read_settings", lambda s: {"attribut": "mail", "groupe_dn": ""})
    monkeypatch.setattr(auth_router.ldap_auth, "authenticate", lambda u, p, **kw: ident)
    monkeypatch.setattr(auth_router.sso_policy, "local_login_allowed", lambda s, a: True)
    monkeypatch.setattr(auth_router.login_limiter, "retry_after", lambda *a, **kw: 0)
    monkeypatch.setattr(auth_router.login_limiter, "fail", lambda *a, **kw: None)

    app = FastAPI()
    app.include_router(auth_router.router)
    app.dependency_overrides[get_session] = lambda: session
    status, _, _ = _appeler_asgi(app, "/auth/login", "POST", json_body={"username": nom, "password": "Sec-Test-Passw0rd-2026!"})
    assert status == 401
    assert any(a == "anonyme" and act == "ldap_refuse" for a, act, _ in traces)


@pytest.mark.parametrize("nom", NOMS_RESERVES)
def test_sso_refuse_provisionnement_nom_reserve_et_callback_trace_sso_refuse(session_memoire, monkeypatch, nom):
    session, _ = session_memoire
    cfg = {"creation_auto": True}
    claims = {"oid": "oid-test-1", "preferred_username": nom, "name": "Test"}
    with pytest.raises(sso.SsoError):
        sso_router._resolve_account(session, claims, Role.informatique, cfg)
    assert session.exec(select(Account)).all() == []

    traces = []
    monkeypatch.setattr(sso_router, "audit", lambda actor, action, **kw: traces.append((actor, action, kw)))
    monkeypatch.setattr(sso_router.sso, "public_url", lambda: "https://kikan.exemple.test")
    monkeypatch.setattr(sso_router.sso_policy, "is_active", lambda s: True)
    monkeypatch.setattr(sso_router.sso_policy, "read", lambda s: {
        "creation_auto": True, "role_it": "it", "role_rh": "rh", "role_demandeur": "dem",
        "demandeur_membres_tenant": False, "exiger_mfa": False,
    })
    monkeypatch.setattr(sso_router.sso, "pop_flow", lambda st: {"mode": "login", "nonce": "n", "verifier": "v"})
    monkeypatch.setattr(sso_router.sso, "exchange_code", lambda *a, **kw: {"id_token": "tok"})
    monkeypatch.setattr(sso_router.sso, "validate_id_token", lambda *a, **kw: claims)
    monkeypatch.setattr(sso_router.sso, "role_from_claims", lambda *a, **kw: Role.informatique)

    app = FastAPI()
    app.include_router(sso_router.router)
    app.dependency_overrides[get_session] = lambda: session
    status, headers, _ = _appeler_asgi(
        app, "/auth/sso/callback", "GET",
        query="code=c&state=" + quote("state-fictif"),
        cookies={sso.COOKIE: "state-fictif"},
    )
    assert status == 303
    assert "sso_erreur=compte" in headers["location"]
    assert any(a == "anonyme" and act == "sso_refuse" for a, act, _ in traces)


@pytest.mark.parametrize("nom", NOMS_RESERVES)
def test_sso_demandeur_refuse_provisionnement_nom_reserve(session_memoire, nom):
    session, _ = session_memoire
    user = User(matricule="ZZ-TEST-2", nom="Martin", prenom="Paul", email=nom, statut="actif")
    session.add(user)
    session.commit()
    claims = {"oid": "oid-test-2", "preferred_username": nom, "email": nom}
    with pytest.raises(sso.SsoError):
        sso_router._resolve_demandeur_account(session, claims)
    assert session.exec(select(Account)).all() == []


def test_sso_demandeur_repli_interne_evite_dem_numerique(session_memoire, monkeypatch):
    session, _ = session_memoire
    user = User(matricule="ZZ-TEST-3", nom="Bernard", prenom="Lea", email="lea.bernard@exemple.test", statut="actif")
    session.add(user)
    session.commit()
    monkeypatch.setattr(sso_router, "audit", lambda *a, **kw: None)
    claims = {"oid": "123456789012", "preferred_username": "inconnu:123", "email": "lea.bernard@exemple.test"}
    # Email valide -> utilise ; test du repli quand email invalide mais user trouve par email claim
    u2 = User(matricule="ZZ-TEST-4", nom="Durand", prenom="Marc", email="Marc Durand", statut="actif")
    session.add(u2)
    session.commit()
    claims2 = {"oid": "123456789012", "preferred_username": "Marc Durand", "email": "Marc Durand"}
    acc = sso_router._resolve_demandeur_account(session, claims2)
    assert acc.username == "sso-dem-123456789012"
