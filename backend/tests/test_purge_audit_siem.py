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
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import event
from sqlalchemy.orm import Session as SASession
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import appsettings, audit_chaine, purge, siem
from app.auth import get_current_account
from app.db import get_session
from app.models import AuditAncre, AuditLog, Setting
from app.routers import rgpd as rgpd_router


def _moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    Setting.__table__.create(moteur)
    return moteur


def _moteur_fichier(tmp_path):
    url = f"sqlite:///{Path(tmp_path).as_posix()}/purge.db"
    moteur = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(moteur, "connect")
    def _pragmas(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=OFF")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()

    AuditLog.__table__.create(moteur)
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


def test_purge_par_lots_5000_ancres_par_lot_et_audit_purge_final(monkeypatch, caplog):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        _ajouter_entrees(s, 5000, vieux)
        caplog.set_level(logging.INFO, logger="kikan.purge")
        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 5000
        assert res["limitee_par_siem"] is False
        ancres = s.exec(select(AuditAncre).order_by(AuditAncre.id)).all()
        assert len(ancres) == 5
        assert all(a.nb_supprimees <= 1000 for a in ancres)
        assert sum(a.nb_supprimees for a in ancres) == 5000
        assert [a.dernier_seq_purge for a in ancres] == [1000, 2000, 3000, 4000, 5000]
        lignes = s.exec(select(AuditLog)).all()
        assert len(lignes) == 1
        assert lignes[0].action == "audit_purge" and lignes[0].chaine_seq == 5001
        detail = lignes[0].detail or ""
        assert "5000" in detail and "2026-06-02" in detail and "ancres #" in detail
        for ancre in ancres:
            assert str(ancre.id) in detail
        rapport = audit_chaine.verifier_chaine(s)
        assert rapport["statut"] == "ok"
        assert rapport["ancres_purge"] == 5
        assert rapport["dernier_seq"] == 5001
    sortie = "\n".join(r.getMessage() for r in caplog.records)
    mesure = re.search(r"duree max verrou par lot ([0-9.]+) ms", sortie)
    assert mesure, sortie
    print(f"L2 mesure duree max verrou par lot: {mesure.group(1)} ms")


def test_interruption_entre_lots_laisse_chaine_ok(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 3)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        _ajouter_entrees(s, 10, vieux)
        original = audit_chaine.enregistrer_ancre_purge
        appels = {"n": 0}

        def ancre_qui_echoue(*args, **kwargs):
            appels["n"] += 1
            if appels["n"] == 2:
                raise RuntimeError("interruption test")
            return original(*args, **kwargs)

        monkeypatch.setattr(audit_chaine, "enregistrer_ancre_purge", ancre_qui_echoue)
        with pytest.raises(RuntimeError):
            purge.purger_audit(s, "admin", now_utc=maintenant)
        s.rollback()
    with Session(moteur) as s2:
        rapport = audit_chaine.verifier_chaine(s2)
        assert rapport["statut"] == "ok"
        assert len(s2.exec(select(AuditAncre)).all()) == 1
        actions = [l.action for l in s2.exec(select(AuditLog).order_by(AuditLog.id)).all()]
        assert len(actions) == 7
        assert "audit_purge" not in actions
        monkeypatch.setattr(audit_chaine, "enregistrer_ancre_purge", original)
        res = purge.purger_audit(s2, "admin", now_utc=maintenant)
        assert res["supprimees"] == 7
        assert audit_chaine.verifier_chaine(s2)["statut"] == "ok"
        assert len(s2.exec(select(AuditAncre)).all()) == 4
        assert len(s2.exec(select(AuditLog)).all()) == 1


def test_garde_l1_respectee_avec_purge_par_lots(monkeypatch):
    _regler_siem(monkeypatch, True)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 50)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, siem.CLE_CURSEUR, "120")
        s.commit()
        _ajouter_entrees(s, 300, vieux)
        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 120
        assert res["limitee_par_siem"] is True
        assert res["entrees_conservees_siem"] == 180
        ancres = s.exec(select(AuditAncre).order_by(AuditAncre.id)).all()
        assert len(ancres) == 3
        assert [a.dernier_seq_purge for a in ancres] == [50, 100, 120]
        lignes = s.exec(select(AuditLog).order_by(AuditLog.id)).all()
        rangs = [int(l.chaine_seq) for l in lignes if l.chaine_seq is not None]
        assert rangs == list(range(121, 302))
        detail = next(l.detail for l in lignes if l.action == "audit_purge") or ""
        assert "limitee par l'export syslog" in detail and "ancres #" in detail
        rapport = audit_chaine.verifier_chaine(s)
        assert rapport["statut"] == "ok"
        assert rapport["ancres_purge"] == 3


def test_ecritures_concurrentes_pendant_purge_et_mesure_verrou(monkeypatch, tmp_path, caplog):
    _regler_siem(monkeypatch, False)
    moteur = _moteur_fichier(tmp_path)
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 100)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        _ajouter_entrees(s, 1000, vieux)
    debut = threading.Event()
    verrou_sql = threading.Lock()
    proprietaire = {"thread": None}
    original = audit_chaine.verrouiller_chaine

    def prendre_verrou():
        if proprietaire["thread"] == threading.get_ident():
            return
        verrou_sql.acquire()
        proprietaire["thread"] = threading.get_ident()

    def verrou_signal(session):
        prendre_verrou()
        debut.set()
        return original(session)

    def avant_sql(_conn, _curseur, statement, *_args):
        if statement.lstrip().upper().startswith("DELETE FROM AUDIT_LOG"):
            prendre_verrou()

    def relacher(session, transaction):
        if transaction.parent is None and proprietaire["thread"] == threading.get_ident():
            proprietaire["thread"] = None
            verrou_sql.release()

    monkeypatch.setattr(audit_chaine, "verrouiller_chaine", verrou_signal)
    event.listen(moteur, "before_cursor_execute", avant_sql)
    event.listen(SASession, "after_transaction_end", relacher)
    erreurs = []
    pendant = {"n": 0}
    purge_active = {"oui": True}

    def ecrire_concurrent():
        try:
            assert debut.wait(5.0)
            with Session(moteur) as ws:
                for i in range(20):
                    audit_chaine.ecrire_entree(ws, "writer", f"concurrent_{i}", ts=datetime(2026, 12, 3, 0, 0, i))
                    ws.commit()
                    if purge_active["oui"]:
                        pendant["n"] += 1
                    time.sleep(0.005)
        except Exception as exc:  # noqa: BLE001
            erreurs.append(exc)

    try:
        fil = threading.Thread(target=ecrire_concurrent)
        fil.start()
        with Session(moteur) as s:
            caplog.set_level(logging.INFO, logger="kikan.purge")
            res = purge.purger_audit(s, "admin", now_utc=maintenant)
            assert res["supprimees"] == 1000
            assert audit_chaine.verifier_chaine(s)["statut"] == "ok"
        purge_active["oui"] = False
        fil.join(timeout=15)
        assert not fil.is_alive()
        assert not erreurs, erreurs
        assert pendant["n"] > 0
        with Session(moteur) as s:
            actions = [l.action for l in s.exec(select(AuditLog)).all()]
            assert sum(1 for a in actions if a.startswith("concurrent_")) == 20
            assert audit_chaine.verifier_chaine(s)["statut"] == "ok"
        sortie = "\n".join(r.getMessage() for r in caplog.records)
        mesure = re.search(r"duree max verrou par lot ([0-9.]+) ms", sortie)
        assert mesure, sortie
        duree = float(mesure.group(1))
        assert duree >= 0
        print(f"L2 mesure duree max verrou par lot (concurrence): {duree} ms")
    finally:
        event.remove(moteur, "before_cursor_execute", avant_sql)
        event.remove(SASession, "after_transaction_end", relacher)
