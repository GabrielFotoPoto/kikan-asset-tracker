# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Validation de saisie sur POST /auth/login et POST /auth/forgot (NUL et demi-caracteres UTF-16 isoles)."""
import asyncio
import json
import logging
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlmodel import Session, SQLModel, create_engine, select
from sqlalchemy.pool import StaticPool

from app import auth as auth_mod
from app.db import get_session
from app.main import validation_handler
from app.models import Account, EmployeeStatus, PasswordResetToken, Role, User
from app.routers import auth as auth_router

TEST_USER = "zz-test-login"
TEST_PASS = "ZZ-Test-Passw0rd-2026!"
TEST_EMAIL = "zz-test@exemple.test"
TEST_PASS_UNICODE = "ZZ-Test-cl\u00e9-\U0001f511-2026!"
_HASH_TEST_PASS = auth_mod.hash_password(TEST_PASS)
_HASH_TEST_PASS_UNICODE = auth_mod.hash_password(TEST_PASS_UNICODE)


def _appeler_asgi(app: FastAPI, path: str, brut: bytes) -> tuple[int, str, dict[str, str]]:
    async def run():
        envoyes = []
        fini = False

        async def receive():
            nonlocal fini
            if fini:
                return {"type": "http.request", "body": b"", "more_body": False}
            fini = True
            return {"type": "http.request", "body": brut, "more_body": False}

        async def send(message):
            envoyes.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await app(scope, receive, send)
        statut = next(m["status"] for m in envoyes if m["type"] == "http.response.start")
        entetes = {
            k.decode("latin1").lower(): v.decode("latin1")
            for k, v in next(m["headers"] for m in envoyes if m["type"] == "http.response.start")
        }
        corps = b"".join(m.get("body", b"") for m in envoyes if m["type"] == "http.response.body")
        return statut, corps.decode("utf-8", errors="replace"), entetes

    return asyncio.run(run())


@pytest.fixture
def env_auth(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    user = User(matricule="ZZ-TEST-1", nom="Test", prenom="Demo", email=TEST_EMAIL, statut=EmployeeStatus.actif)
    user_u = User(matricule="ZZ-TEST-2", nom="Test", prenom="Unicode", email="zz-test-u@exemple.test", statut=EmployeeStatus.actif)
    user_p1 = User(matricule="ZZ-TEST-3", nom="Test", prenom="PlanUn", email="zz-test-p1@exemple.test", statut=EmployeeStatus.actif)
    session.add(user)
    session.add(user_u)
    session.add(user_p1)
    session.flush()
    acc = Account(
        username=TEST_USER,
        role=Role.demandeur,
        actif=True,
        hashed_password=_HASH_TEST_PASS,
        user_id=user.id,
        email=TEST_EMAIL,
        source_auth="local",
    )
    acc_unicode = Account(
        username="zz-test-\u00e9t\u00e9",
        role=Role.demandeur,
        actif=True,
        hashed_password=_HASH_TEST_PASS_UNICODE,
        user_id=user_u.id,
        email="zz-test-u@exemple.test",
        source_auth="local",
    )
    acc_plan1 = Account(
        username="zz-test-\U0001f511",
        role=Role.demandeur,
        actif=True,
        hashed_password=_HASH_TEST_PASS_UNICODE,
        user_id=user_p1.id,
        email="zz-test-p1@exemple.test",
        source_auth="local",
    )
    session.add(acc)
    session.add(acc_unicode)
    session.add(acc_plan1)
    session.commit()

    traces = []
    mails = []
    monkeypatch.setattr(auth_router, "audit", lambda *a, **kw: traces.append((a, kw)))
    monkeypatch.setattr(auth_router, "audit_en_file", lambda *a, **kw: traces.append((a, kw)))
    monkeypatch.setattr(auth_router.ldap_auth, "is_active", lambda s: False)
    monkeypatch.setattr(auth_router.sso_policy, "local_login_allowed", lambda s, a: True)
    monkeypatch.setattr(auth_router.login_limiter, "retry_after", lambda *a, **kw: 0)
    monkeypatch.setattr(auth_router.login_limiter, "fail", lambda *a, **kw: None)
    monkeypatch.setattr(auth_router.login_limiter, "success", lambda *a, **kw: None)
    monkeypatch.setattr(auth_router.reset_limiter, "retry_after", lambda *a, **kw: 0)
    monkeypatch.setattr(auth_router.reset_limiter, "fail", lambda *a, **kw: None)
    monkeypatch.setattr(auth_router, "_reset_disponible", lambda s: True)
    monkeypatch.setattr(auth_router.mailer, "public_url", lambda: "https://kikan.exemple.test")
    monkeypatch.setattr(auth_router, "_send_reset_mail", lambda *a, **kw: mails.append((a, kw)))
    monkeypatch.setattr(auth_router, "FORGOT_DUREE_MIN_SEC", 0.0)

    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_handler)
    app.include_router(auth_router.router)
    app.dependency_overrides[get_session] = lambda: session
    try:
        yield app, session, traces, mails
    finally:
        session.close()


@pytest.mark.parametrize("echappe", [r"\u0000", r"\ud800", r"\udfff"])
def test_c1_login_identifiant_invalide_4xx_uniforme_sans_fuite(env_auth, caplog, echappe):
    app, _, traces, _ = env_auth
    caplog.set_level(logging.DEBUG)
    brut_existant = (
        f'{{"username":"{TEST_USER}{echappe}","password":"{TEST_PASS}"}}'
    ).encode("utf-8")
    brut_inconnu = (
        f'{{"username":"zz-inconnu{echappe}","password":"{TEST_PASS}"}}'
    ).encode("utf-8")

    st1, body1, h1 = _appeler_asgi(app, "/auth/login", brut_existant)
    st2, body2, h2 = _appeler_asgi(app, "/auth/login", brut_inconnu)

    assert st1 == 422
    assert st1 == st2
    assert body1 == body2
    assert "set-cookie" not in h1 and "set-cookie" not in h2
    assert TEST_USER not in body1 and "zz-inconnu" not in body2 and TEST_PASS not in body1
    assert traces == []
    assert TEST_PASS not in caplog.text and TEST_USER not in caplog.text


@pytest.mark.parametrize("echappe", [r"\ud800", r"\udfff"])
def test_c2_login_mot_de_passe_demi_caractere_4xx_sans_connexion(env_auth, caplog, echappe):
    app, _, traces, _ = env_auth
    caplog.set_level(logging.DEBUG)
    brut = (
        f'{{"username":"{TEST_USER}","password":"{TEST_PASS}{echappe}"}}'
    ).encode("utf-8")

    statut, body, headers = _appeler_asgi(app, "/auth/login", brut)

    assert statut == 422
    assert "access_token" not in body and "set-cookie" not in headers
    assert TEST_PASS not in body
    assert traces == []
    assert TEST_PASS not in caplog.text


def test_c2_login_mot_de_passe_nul_sans_500_ni_connexion(env_auth, caplog):
    app, _, _, _ = env_auth
    caplog.set_level(logging.DEBUG)
    brut = (
        f'{{"username":"{TEST_USER}","password":"{TEST_PASS}\\u0000"}}'
    ).encode("utf-8")

    statut, body, headers = _appeler_asgi(app, "/auth/login", brut)

    assert statut == 401
    assert "access_token" not in body and "set-cookie" not in headers
    assert TEST_PASS not in body
    assert TEST_PASS not in caplog.text


@pytest.mark.parametrize("echappe", [r"\u0000", r"\ud800", r"\udfff"])
def test_c3_forgot_identifiant_invalide_4xx_sans_lien_ni_mail(env_auth, caplog, echappe):
    app, session, traces, mails = env_auth
    caplog.set_level(logging.DEBUG)
    brut = f'{{"identifiant":"{TEST_EMAIL}{echappe}"}}'.encode("utf-8")

    statut, body, _ = _appeler_asgi(app, "/auth/forgot", brut)

    assert statut == 422
    assert TEST_EMAIL not in body
    assert session.exec(select(PasswordResetToken)).all() == []
    assert mails == []
    assert traces == []
    assert TEST_EMAIL not in caplog.text


def test_c4_login_et_forgot_unicode_valide_inchanges(env_auth):
    app, _, _, _ = env_auth
    brut_login = json.dumps(
        {"username": "zz-test-\u00e9t\u00e9", "password": TEST_PASS_UNICODE},
        ensure_ascii=True,
    ).encode("ascii")
    statut, body, _ = _appeler_asgi(app, "/auth/login", brut_login)
    assert statut == 200 and "access_token" in body

    brut_forgot = json.dumps(
        {"identifiant": "zz-test-\u00e9t\u00e9"},
        ensure_ascii=True,
    ).encode("ascii")
    st_f, _, _ = _appeler_asgi(app, "/auth/forgot", brut_forgot)
    assert st_f == 202


def test_c4_login_et_forgot_hors_bmp_valide_acceptes(env_auth):
    app, _, _, _ = env_auth
    brut_login = json.dumps(
        {"username": "zz-test-\U0001f511", "password": TEST_PASS_UNICODE},
        ensure_ascii=True,
    ).encode("ascii")
    statut, body, _ = _appeler_asgi(app, "/auth/login", brut_login)
    assert statut == 200 and "access_token" in body

    brut_forgot = json.dumps(
        {"identifiant": "zz-test-\U0001f511"},
        ensure_ascii=True,
    ).encode("ascii")
    st_f, _, _ = _appeler_asgi(app, "/auth/forgot", brut_forgot)
    assert st_f == 202
