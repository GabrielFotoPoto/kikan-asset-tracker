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

"""Refus des noms de compte reserves aux acteurs techniques du journal (local, portail, bootstrap, LDAP, SSO)."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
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

NOMS_RESERVES = ("anonyme", "api", "systeme", "jeton-invalide")
VARIANTES_INVALIDE_OU_RESERVE = (
    "anonyme",
    "api",
    "systeme",
    "jeton-invalide",
    "Anonyme",
    " SYSTEME ",
    "api:assistant",
    "inconnu:abcd1234",
    "anonyme\u200b",
    "syst\xe8me",
)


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
def client_it(session_memoire, monkeypatch):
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
    return TestClient(app), session


@pytest.mark.parametrize("nom", VARIANTES_INVALIDE_OU_RESERVE)
def test_creation_locale_refuse_nom_reserve_ou_espace_noms(nom):
    with pytest.raises(ValidationError):
        auth_router.AccountCreate(username=nom, role=Role.informatique)


@pytest.mark.parametrize("nom", VARIANTES_INVALIDE_OU_RESERVE)
def test_route_creation_locale_retourne_422(client_it, nom):
    client, _ = client_it
    resp = client.post("/auth/accounts", json={"username": nom, "role": "informatique"})
    assert resp.status_code == 422


def test_creation_locale_accepte_nom_normal_et_dem_id_mais_refuse_collision_409(client_it):
    client, _ = client_it
    r1 = client.post("/auth/accounts", json={"username": "dem-123456", "role": "informatique", "password": "Sec-Test-Passw0rd-2026!"})
    assert r1.status_code == 201
    r2 = client.post("/auth/accounts", json={"username": "dem-123456", "role": "informatique", "password": "Sec-Test-Passw0rd-2026!"})
    assert r2.status_code == 409


@pytest.mark.parametrize("ident", ["anonyme", "Anonyme", "api:jeton", "inconnu:1234", "syst\xe8me"])
def test_portail_creation_compte_demandeur_retourne_422(client_it, ident):
    client, session = client_it
    u = User(matricule="ZZ-TEST-P", nom="Martin", prenom="Luc", email=ident, statut="actif")
    session.add(u)
    session.commit()
    session.refresh(u)

    resp = client.post(f"/users/{u.id}/compte-demandeur", json={"mode": "mot_de_passe"})
    assert resp.status_code == 422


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
    resp = TestClient(app).post("/auth/login", json={"username": nom, "password": "Sec-Test-Passw0rd-2026!"})
    assert resp.status_code == 401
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
    client = TestClient(app)
    client.cookies.set(sso.COOKIE, "state-fictif")
    resp = client.get("/auth/sso/callback?code=c&state=state-fictif", follow_redirects=False)
    assert resp.status_code == 303
    assert "sso_erreur=compte" in resp.headers["location"]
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
