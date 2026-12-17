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

"""Purge du journal d'audit : garde du curseur syslog (L1) et purge par lots (L2)."""
import asyncio
import json
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import appsettings, audit_chaine, purge, siem
from app.auth import get_current_account
from app.db import get_session
from app.models import AuditLog, Setting
from app.routers import rgpd as rgpd_router


def _moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(moteur)
    from app.models import AuditAncre
    AuditAncre.__table__.create(moteur)
    Setting.__table__.create(moteur)
    return moteur


def _regler_siem(monkeypatch, actif):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true" if actif else "false")
    monkeypatch.setenv("KIKAN_SIEM_HOTE", "siem.exemple.test")
    monkeypatch.setenv("KIKAN_SIEM_PROTOCOLE", "udp")


def _ajouter_entrees(session, nombre, ts_base):
    for i in range(nombre):
        audit_chaine.ecrire_entree(session, "admin", f"evt_{i + 1}", ts=ts_base + timedelta(seconds=i))
    session.commit()


def _appeler_asgi(app, path, method="POST", json_body=None):
    body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
    headers = []
    if json_body is not None:
        headers.append((b"content-type", b"application/json"))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode("ascii"),
        "query_string": b"", "headers": headers, "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    morceaux = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, b"".join(morceaux)


def test_purge_limitee_par_le_curseur_syslog_et_chaine_ok(monkeypatch):
    _regler_siem(monkeypatch, True)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, siem.CLE_CURSEUR, "120")
        s.commit()
        _ajouter_entrees(s, 300, vieux)
        res = purge.purger_audit(s, "admin", now_utc=maintenant)

        assert res["supprimees"] == 120
        assert res["limitee_par_siem"] is True
        assert res["raison_limite_siem"] == "curseur_syslog"
        assert res["entrees_conservees_siem"] == 180
        lignes = s.exec(select(AuditLog).order_by(AuditLog.id)).all()
        rangs = [int(l.chaine_seq) for l in lignes if l.chaine_seq is not None]
        assert rangs == list(range(121, 302))
        assert lignes[-1].action == "audit_purge"
        assert "limitee par l'export syslog" in (lignes[-1].detail or "")
        rapport = audit_chaine.verifier_chaine(s)
        assert rapport["statut"] == "ok"
        assert rapport["dernier_seq"] == 301
        assert rapport["ancres_purge"] == 1


def test_purge_sans_siem_actif_garde_la_limite_de_date_seule(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, siem.CLE_CURSEUR, "1")
        s.commit()
        _ajouter_entrees(s, 3, vieux)
        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 3
        assert res["limitee_par_siem"] is False
        assert res["raison_limite_siem"] is None
        assert res["entrees_conservees_siem"] == 0
        rangs = [int(l.chaine_seq) for l in s.exec(select(AuditLog)).all() if l.chaine_seq is not None]
        assert rangs == [4]
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"


def test_purge_avec_siem_actif_sans_curseur_refuse_sans_rien_supprimer(monkeypatch):
    _regler_siem(monkeypatch, True)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        _ajouter_entrees(s, 3, vieux)
        with pytest.raises(HTTPException) as exc:
            purge.purger_audit(s, "admin", now_utc=maintenant)
        assert exc.value.status_code == 409
        assert "curseur" in exc.value.detail.lower()
        assert "syslog" in exc.value.detail.lower()
        assert len(s.exec(select(AuditLog)).all()) == 3
        assert not any(l.action == "audit_purge" for l in s.exec(select(AuditLog)).all())


def test_purge_avec_siem_curseur_illisible_refuse_sans_rien_supprimer(monkeypatch):
    _regler_siem(monkeypatch, True)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, siem.CLE_CURSEUR, "pas_un_entier")
        s.commit()
        _ajouter_entrees(s, 3, vieux)
        with pytest.raises(HTTPException) as exc:
            purge.purger_audit(s, "admin", now_utc=maintenant)
        assert exc.value.status_code == 409
        assert "curseur" in exc.value.detail.lower()
        assert "illisible" in exc.value.detail.lower()
        assert len(s.exec(select(AuditLog)).all()) == 3
        assert not any(l.action == "audit_purge" for l in s.exec(select(AuditLog)).all())


def test_purge_avec_siem_curseur_au_dela_de_la_tete_refuse_sans_rien_supprimer(monkeypatch):
    _regler_siem(monkeypatch, True)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, siem.CLE_CURSEUR, "10")
        s.commit()
        _ajouter_entrees(s, 3, vieux)
        with pytest.raises(HTTPException) as exc:
            purge.purger_audit(s, "admin", now_utc=maintenant)
        assert exc.value.status_code == 409
        assert "curseur" in exc.value.detail.lower()
        assert "incoh" in exc.value.detail.lower()
        assert len(s.exec(select(AuditLog)).all()) == 3
        assert not any(l.action == "audit_purge" for l in s.exec(select(AuditLog)).all())
        assert appsettings.get(s, siem.CLE_CURSEUR) == "10"


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_route_purge_audit_refuse_les_autres_roles_en_403(role):
    app = FastAPI()
    app.include_router(rgpd_router.router)
    app.dependency_overrides[get_session] = lambda: None
    app.dependency_overrides[get_current_account] = lambda: SimpleNamespace(role=role, username="zz_test")
    try:
        statut, _ = _appeler_asgi(app, "/rgpd/purge-audit", json_body={})
        assert statut == 403
    finally:
        app.dependency_overrides.clear()


def test_route_purge_audit_sans_jeton_renvoie_401():
    app = FastAPI()
    app.include_router(rgpd_router.router)
    app.dependency_overrides[get_session] = lambda: None
    try:
        statut, _ = _appeler_asgi(app, "/rgpd/purge-audit", json_body={})
        assert statut == 401
    finally:
        app.dependency_overrides.clear()
