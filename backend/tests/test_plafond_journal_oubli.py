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

"""Plafond des entrees de journal pour les demandes Mot de passe oublie refusees (POST /auth/forgot)."""
import asyncio
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import auth as auth_mod, echecs_connexion as ec, main as main_mod  # noqa: E402
from app.db import get_session  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    AuditLog,
    EmployeeStatus,
    PasswordResetToken,
    Role,
    User,
)
from app.routers import auth as auth_router  # noqa: E402

TEST_USER = "zz-test-oubli"
TEST_EMAIL = "zz-test-oubli@exemple.test"
TEST_PASS = "ZZ-Test-Passw0rd-2026!"
_HASH_TEST_PASS = auth_mod.hash_password(TEST_PASS)


def _appeler_asgi(
    app,
    path: str,
    brut: bytes,
    *,
    client_ip: str = "192.0.2.10",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, str]:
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

        req_headers = [(b"content-type", b"application/json")]
        if headers:
            req_headers.extend(headers)
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": req_headers,
            "client": (client_ip, 12345),
            "server": ("testserver", 80),
        }
        await app(scope, receive, send)
        statut = next(m["status"] for m in envoyes if m["type"] == "http.response.start")
        corps = b"".join(m.get("body", b"") for m in envoyes if m["type"] == "http.response.body")
        return statut, corps.decode("utf-8", errors="replace")

    return asyncio.run(run())


@pytest.fixture
def env_oubli(monkeypatch):
    moteur = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(moteur)
    session = Session(moteur)
    user = User(
        matricule="ZZ-TEST-OUBLI-1",
        nom="Test",
        prenom="Oubli",
        email=TEST_EMAIL,
        statut=EmployeeStatus.actif,
    )
    session.add(user)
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
    session.add(acc)
    session.commit()

    horloge = [2000.0]
    monkeypatch.setattr(ec.time, "monotonic", lambda: horloge[0])
    monkeypatch.setattr(ec, "engine_annexe", moteur)

    plafond_connexion = ec.PlafondEchecs()
    plafond_oubli = ec.PlafondEchecs(
        action_total="mdp_oublie_refus_total",
        plafond_par_ip=10,
        plafond_total=60,
        fenetre_sec=300,
    )
    monkeypatch.setattr(ec, "plafond", plafond_connexion)
    monkeypatch.setattr(ec, "plafond_oubli", plafond_oubli)
    monkeypatch.setattr(auth_router, "plafond_echecs", plafond_connexion)

    def _audit_test(actor, action, target=None, status=None, ip=None, detail=None, sans_attendre=False):
        with Session(moteur) as s:
            s.add(AuditLog(actor=actor, action=action, target=target, status=status, ip=ip, detail=detail))
            s.commit()

    def _audit_en_file_test(ses, actor, action, target=None, status=None, ip=None, detail=None):
        ses.add(AuditLog(actor=actor, action=action, target=target, status=status, ip=ip, detail=detail))

    monkeypatch.setattr(main_mod, "audit", _audit_test)
    monkeypatch.setattr(auth_router, "audit", _audit_test)
    monkeypatch.setattr(auth_router, "audit_en_file", _audit_en_file_test)
    monkeypatch.setattr(auth_router.ldap_auth, "is_active", lambda s: False)
    monkeypatch.setattr(auth_router.sso_policy, "local_login_allowed", lambda s, a: True)
    monkeypatch.setattr(auth_router, "_reset_disponible", lambda s: True)
    monkeypatch.setattr(auth_router.mailer, "public_url", lambda: "https://kikan.exemple.test")
    monkeypatch.setattr(auth_router, "_send_reset_mail", lambda *a, **kw: None)
    monkeypatch.setattr(auth_router, "FORGOT_DUREE_MIN_SEC", 0.0)
    monkeypatch.setattr(auth_router, "login_limiter", auth_mod.LoginLimiter(max_per_account=5, max_per_ip=30, window=900))
    monkeypatch.setattr(auth_router, "reset_limiter", auth_mod.LoginLimiter(max_per_account=100, max_per_ip=1000, window=900))

    main_mod.app.dependency_overrides[get_session] = lambda: session
    try:
        yield main_mod.app, session, moteur, horloge, plafond_oubli, plafond_connexion
    finally:
        main_mod.app.dependency_overrides.pop(get_session, None)
        session.close()


def _lire_audit(moteur):
    with Session(moteur) as s:
        return list(s.exec(select(AuditLog).order_by(AuditLog.id)).all())


def test_c1_meme_source_422_borne_et_total_ecrit(env_oubli):
    app, _, moteur, horloge, plafond_oubli, _ = env_oubli
    brut_invalide = b'{"identifiant":"zz-test@exemple.test\\u0000"}'

    for _ in range(25):
        st, _ = _appeler_asgi(app, "/auth/forgot", brut_invalide, client_ip="192.0.2.1")
        assert st == 422

    # Chemin avec slash final aussi pris en compte par le meme plafond
    st, _ = _appeler_asgi(app, "/auth/forgot/", brut_invalide, client_ip="192.0.2.1")
    assert st in (307, 422)

    entrees_avant = _lire_audit(moteur)
    assert len(entrees_avant) == 10

    horloge[0] += 300
    assert plafond_oubli.ecrire_en_attente()
    entrees = _lire_audit(moteur)
    totaux = [e for e in entrees if e.action == "mdp_oublie_refus_total"]
    assert len(totaux) == 1
    assert totaux[0].actor == "systeme"
    assert totaux[0].ip is None
    assert "nombre=16 " in (totaux[0].target or "")
    assert "refus_422=15" in (totaux[0].detail or "")


def test_c1_meme_source_429_borne_et_total_ecrit(env_oubli, monkeypatch):
    app, _, moteur, horloge, plafond_oubli, _ = env_oubli
    monkeypatch.setattr(auth_router.reset_limiter, "retry_after", lambda *a, **kw: 60)
    brut_valide = json.dumps({"identifiant": "zz-inconnu@exemple.test"}).encode("utf-8")

    for _ in range(18):
        st, _ = _appeler_asgi(app, "/auth/forgot", brut_valide, client_ip="192.0.2.2")
        assert st == 429

    assert len(_lire_audit(moteur)) == 10
    horloge[0] += 300
    assert plafond_oubli.ecrire_en_attente()
    totaux = [e for e in _lire_audit(moteur) if e.action == "mdp_oublie_refus_total"]
    assert len(totaux) == 1
    assert totaux[0].ip is None
    assert totaux[0].target == "nombre=8 fenetre_s=300"
    assert totaux[0].detail == "refus_429=8"


def test_c2_sources_variees_total_borne(env_oubli):
    app, _, moteur, horloge, plafond_oubli, _ = env_oubli
    brut_invalide = b'{"identifiant":"zz-test@exemple.test\\u0000"}'

    for i in range(100):
        # En-tete Authorization libre sur route publique : ne doit pas contourner le plafond
        st, _ = _appeler_asgi(
            app,
            "/auth/forgot",
            brut_invalide,
            client_ip=f"2001:db8::{i:x}",
            headers=[(b"authorization", f"Bearer faux-jeton-{i}".encode("ascii"))],
        )
        assert st == 422

    assert len(_lire_audit(moteur)) == 60
    horloge[0] += 300
    assert plafond_oubli.ecrire_en_attente()
    totaux = [e for e in _lire_audit(moteur) if e.action == "mdp_oublie_refus_total"]
    assert len(totaux) == 1
    assert totaux[0].ip is None
    assert "nombre=40 " in (totaux[0].target or "")


def test_c3_salarie_legitime_202_pendant_afflux(env_oubli):
    app, session, moteur, _, _, _ = env_oubli
    brut_invalide = b'{"identifiant":"zz-test@exemple.test\\u0000"}'
    for i in range(70):
        st, _ = _appeler_asgi(app, "/auth/forgot", brut_invalide, client_ip=f"2001:db8:1::{i:x}")
        assert st == 422

    brut_legitime = json.dumps({"identifiant": TEST_EMAIL}).encode("utf-8")
    st, _ = _appeler_asgi(app, "/auth/forgot", brut_legitime, client_ip="2001:db8:1::1")
    assert st == 202
    assert len(session.exec(select(PasswordResetToken)).all()) == 1

    actions = [e.action for e in _lire_audit(moteur)]
    assert "reset_demande" in actions
    assert "POST /auth/forgot" in actions
    entrees_202 = [e for e in _lire_audit(moteur) if e.action == "POST /auth/forgot" and e.status == 202]
    assert len(entrees_202) == 1


def test_c4_identifiant_connu_ou_inconnu_meme_statut_et_corps(env_oubli, monkeypatch):
    app, _, _, _, _, _ = env_oubli

    # 202
    s1, b1 = _appeler_asgi(app, "/auth/forgot", json.dumps({"identifiant": TEST_EMAIL}).encode("utf-8"), client_ip="192.0.2.20")
    s2, b2 = _appeler_asgi(app, "/auth/forgot", json.dumps({"identifiant": "zz-inconnu@exemple.test"}).encode("utf-8"), client_ip="192.0.2.21")
    assert (s1, b1) == (202, b2) and s2 == 202

    # 422
    s1, b1 = _appeler_asgi(app, "/auth/forgot", f'{{"identifiant":"{TEST_EMAIL}\\u0000"}}'.encode("utf-8"), client_ip="192.0.2.22")
    s2, b2 = _appeler_asgi(app, "/auth/forgot", b'{"identifiant":"zz-inconnu@exemple.test\\u0000"}', client_ip="192.0.2.23")
    assert (s1, b1) == (422, b2) and s2 == 422

    # 429
    monkeypatch.setattr(auth_router.reset_limiter, "retry_after", lambda *a, **kw: 60)
    s1, b1 = _appeler_asgi(app, "/auth/forgot", json.dumps({"identifiant": TEST_EMAIL}).encode("utf-8"), client_ip="192.0.2.24")
    s2, b2 = _appeler_asgi(app, "/auth/forgot", json.dumps({"identifiant": "zz-inconnu@exemple.test"}).encode("utf-8"), client_ip="192.0.2.25")
    assert (s1, b1) == (429, b2) and s2 == 429


def test_c5_budgets_separes_oubli_ne_consomme_pas_connexion(env_oubli):
    app, _, moteur, _, plafond_oubli, plafond_connexion = env_oubli
    brut_invalide = b'{"identifiant":"zz-test@exemple.test\\u0000"}'
    for i in range(80):
        st, _ = _appeler_asgi(app, "/auth/forgot", brut_invalide, client_ip=f"2001:db8:2::{i:x}")
        assert st == 422

    assert not plafond_oubli.a_detailler("anonyme", "refus_422", ip="192.0.2.99", status=422)
    assert plafond_connexion.a_detailler("zz-test-login", "login_echec", ip="192.0.2.99", status=401)
    assert len(_lire_audit(moteur)) == 60


def test_c6_reglages_env_valides_et_bornes(monkeypatch):
    for cle in ("KIKAN_OUBLI_REFUS_MAX_IP", "KIKAN_OUBLI_REFUS_MAX_TOTAL", "KIKAN_OUBLI_REFUS_WINDOW_SEC"):
        monkeypatch.delenv(cle, raising=False)
    p = ec.creer_plafond_oubli()
    assert p._action_total == "mdp_oublie_refus_total"
    assert (p._plafond_par_ip, p._plafond_total, p._fenetre_sec) == (10, 60, 300)

    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_IP", "25")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_TOTAL", "200")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_WINDOW_SEC", "600")
    p = ec.creer_plafond_oubli()
    assert (p._plafond_par_ip, p._plafond_total, p._fenetre_sec) == (25, 200, 600)

    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_IP", "0")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_TOTAL", "-5")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_WINDOW_SEC", "10")
    p = ec.creer_plafond_oubli()
    assert (p._plafond_par_ip, p._plafond_total, p._fenetre_sec) == (1, 1, 30)

    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_IP", "99999")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_TOTAL", "99999")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_WINDOW_SEC", "999999")
    p = ec.creer_plafond_oubli()
    assert (p._plafond_par_ip, p._plafond_total, p._fenetre_sec) == (1000, 10000, 86400)

    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_IP", "abc")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_MAX_TOTAL", "xyz")
    monkeypatch.setenv("KIKAN_OUBLI_REFUS_WINDOW_SEC", "nope")
    p = ec.creer_plafond_oubli()
    assert (p._plafond_par_ip, p._plafond_total, p._fenetre_sec) == (10, 60, 300)
