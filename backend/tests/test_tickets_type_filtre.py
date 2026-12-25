# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Filtre serveur type_ticket (demande / correctif) sur POST /tickets/recherche et GET /v1/tickets. Fichier ASCII."""
import asyncio
import json
import os
import secrets
from datetime import date, timedelta

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402


@pytest.fixture
def env_tickets(monkeypatch):
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, SQLModel, create_engine
    from app import db as db_mod
    from app.routers import api_v1 as api_v1_mod
    from app.apitoken import ApiAuth, api_auth
    from app.auth import get_current_account
    from app.db import get_session
    from app.main import app
    from app.models import Account, ApiToken, Ticket, TicketCorrectif, TicketNature
    from app.scope import Scope

    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    monkeypatch.setattr(db_mod, "engine", moteur)
    monkeypatch.setattr(api_v1_mod, "_tracer_salaries", lambda *a, **kw: None)

    with Session(moteur) as ses:
        ses.add(TicketNature(code="incident", libelle="Incident", actif=True, suivi_correctif=False))
        ses.add(TicketNature(code="correctif_securite", libelle="Correctif de securite", actif=True, suivi_correctif=True))
        ses.add(TicketNature(code="correctif_os", libelle="Correctif systeme", actif=True, suivi_correctif=True))
        for i in range(25):
            ses.add(Ticket(
                reference=f"ZZ-TEST-DEM-{i:04d}",
                titre=f"Demande {i}",
                nature_code="incident",
                criticite="moyenne",
                statut="nouveau",
                canal="manuel",
            ))
        for i in range(25):
            nat = "correctif_securite" if i < 15 else "correctif_os"
            tk = Ticket(
                reference=f"ZZ-TEST-COR-{i:04d}",
                titre=f"Correctif {i}",
                nature_code=nat,
                criticite="haute",
                statut="en_cours",
                canal="manuel",
            )
            ses.add(tk)
            ses.flush()
            ses.add(TicketCorrectif(
                ticket_id=tk.id,
                actif=True,
                delai_court_jours=14,
                delai_long_jours=30,
                alerte_avant_jours=4,
                echeance_le=date.today() + timedelta(days=14),
            ))
        ses.commit()

    etat = {"role": "informatique", "id": 1}

    def session():
        with Session(moteur) as ses:
            yield ses

    def compte_courant():
        return Account(id=etat["id"], username=f"zz-test-{etat['role']}", role=etat["role"], actif=True)

    def auth_v1():
        return ApiAuth(
            token=ApiToken(id=1, name="zz-test-v1", prefix="kik_test", token_hash="h", systeme="test", droits='["tickets_lecture"]'),
            scope=Scope(globale=True),
            droits=frozenset({"tickets_lecture"}),
        )

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_account] = compte_courant
    app.dependency_overrides[api_auth] = auth_v1

    def appeler(role, methode, chemin, corps=None):
        etat["role"] = role
        brut = json.dumps(corps).encode() if corps is not None else b""
        chemin_seul, _, requete = chemin.partition("?")
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": methode, "scheme": "http",
            "path": chemin_seul, "raw_path": chemin_seul.encode(), "query_string": requete.encode(),
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(brut)).encode())],
            "server": ("testserver", 80), "client": ("127.0.0.1", 12345),
        }
        rep = {"statut": 0, "corps": []}

        async def receive():
            return {"type": "http.request", "body": brut, "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                rep["statut"] = msg["status"]
            elif msg["type"] == "http.response.body":
                rep["corps"].append(msg.get("body", b""))

        asyncio.run(app(scope, receive, send))
        corps_txt = b"".join(rep["corps"]).decode()
        return rep["statut"], (json.loads(corps_txt) if corps_txt else None)

    yield appeler
    app.dependency_overrides.pop(get_session, None)
    app.dependency_overrides.pop(get_current_account, None)
    app.dependency_overrides.pop(api_auth, None)


def test_filtre_correctif_et_demande_pagines_avec_deux_natures(env_tickets):
    st, d1 = env_tickets("informatique", "POST", "/tickets/recherche", {"type_ticket": "correctif", "limit": 20, "offset": 0})
    assert st == 200
    assert d1["total"] == 25
    assert len(d1["items"]) == 20
    assert all(x["nature_code"] in ("correctif_securite", "correctif_os") for x in d1["items"])

    st, d2 = env_tickets("informatique", "POST", "/tickets/recherche", {"type_ticket": "correctif", "limit": 20, "offset": 20})
    assert st == 200
    assert d2["total"] == 25
    assert len(d2["items"]) == 5
    assert all(x["nature_code"] in ("correctif_securite", "correctif_os") for x in d2["items"])

    st, dem1 = env_tickets("informatique", "POST", "/tickets/recherche", {"type_ticket": "demande", "limit": 20, "offset": 0})
    assert st == 200
    assert dem1["total"] == 25
    assert len(dem1["items"]) == 20
    assert all(x["nature_code"] == "incident" for x in dem1["items"])

    st, dem2 = env_tickets("informatique", "POST", "/tickets/recherche", {"type_ticket": "demande", "limit": 20, "offset": 20})
    assert st == 200
    assert dem2["total"] == 25
    assert len(dem2["items"]) == 5


def test_filtre_invalide_refuse_422(env_tickets):
    st, _ = env_tickets("informatique", "POST", "/tickets/recherche", {"type_ticket": "invalide"})
    assert st == 422


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_role_sans_droit_refuse_comme_avant(env_tickets, role):
    st, _ = env_tickets(role, "POST", "/tickets/recherche", {"type_ticket": "correctif"})
    assert st == 403


def test_v1_tickets_filtre_type_ticket_et_refus_422(env_tickets):
    st, p1 = env_tickets("informatique", "GET", "/v1/tickets?type_ticket=correctif&limit=20&offset=0")
    assert st == 200
    assert len(p1) == 20
    assert all(x["nature_code"] in ("correctif_securite", "correctif_os") for x in p1)

    st, p2 = env_tickets("informatique", "GET", "/v1/tickets?type_ticket=correctif&limit=20&offset=20")
    assert st == 200
    assert len(p2) == 5

    st, _ = env_tickets("informatique", "GET", "/v1/tickets?type_ticket=invalide")
    assert st == 422
