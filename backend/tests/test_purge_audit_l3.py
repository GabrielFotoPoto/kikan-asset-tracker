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

"""Purge planifiee du journal d'audit (L3) : activation, planificateur, garde SIEM, verrou."""
import asyncio
import json
import logging
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import appsettings, audit_chaine, purge, siem
from app.auth import get_current_account
from app.db import get_session
from app.models import AuditAncre, AuditAttente, AuditLog, Setting
from app.routers import rgpd as rgpd_router

pytestmark = pytest.mark.usefixtures("origine_implicite")


def _moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    AuditAttente.__table__.create(moteur)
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


@contextmanager
def _verrou(pris=True):
    yield pris


def _heure_locale(heure, jour=2):
    monkeypatch_fuseau = os.environ.pop("KIKAN_TIMEZONE", None)
    try:
        local = datetime(2026, 12, jour, heure, 0, 0, tzinfo=ZoneInfo("Europe/Paris"))
        return local.astimezone(timezone.utc).replace(tzinfo=None)
    finally:
        if monkeypatch_fuseau is not None:
            os.environ["KIKAN_TIMEZONE"] = monkeypatch_fuseau


def _appeler_asgi(app, path, method="PUT", json_body=None):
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


def test_planification_desactivee_par_defaut_ne_purge_rien(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = _heure_locale(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        assert purge.planification_active(s) is False
        _ajouter_entrees(s, 3, vieux)
        assert purge.purger_audit_planifie(s, now=maintenant) is None
        assert len(s.exec(select(AuditLog)).all()) == 3
        assert not any(l.action == "audit_purge" for l in s.exec(select(AuditLog)).all())
        assert appsettings.get(s, purge.CLE_DERNIER_JOUR) is None


def test_activation_admin_et_droits(monkeypatch):
    moteur = _moteur()
    with Session(moteur) as s:
        app = FastAPI()
        app.include_router(rgpd_router.router)
        app.dependency_overrides[get_session] = lambda: s
        body = {"mois": 12, "purge_audit_planifiee": True}
        try:
            statut, _ = _appeler_asgi(app, "/rgpd/retention", json_body=body)
            assert statut == 401
            for role in ("rh", "lecture", "demandeur"):
                app.dependency_overrides[get_current_account] = lambda role=role: SimpleNamespace(role=role, username="zz_test")
                statut, _ = _appeler_asgi(app, "/rgpd/retention", json_body=body)
                assert statut == 403
            app.dependency_overrides[get_current_account] = lambda: SimpleNamespace(role="informatique", username="zz_admin")
            monkeypatch.setattr(rgpd_router, "audit_scelle", lambda *a, **kw: None)
            statut, corps = _appeler_asgi(app, "/rgpd/retention", json_body=body)
            assert statut == 200
            assert json.loads(corps)["purge_audit_planifiee"] is True
            assert purge.planification_active(s) is True
        finally:
            app.dependency_overrides.clear()


def test_planification_active_purge_acteur_systeme_une_fois_par_jour(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 5, vieux)
        res1 = purge.purger_audit_planifie(s, now=maintenant)
        assert res1["executee"] is True
        assert res1["purge"]["supprimees"] == 5
        lignes = s.exec(select(AuditLog)).all()
        traces = [l for l in lignes if l.action == "audit_purge"]
        assert len(traces) == 1 and traces[0].actor == "systeme"
        assert appsettings.get(s, purge.CLE_DERNIER_JOUR) == "2026-12-02"
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"
        assert purge.purger_audit_planifie(s, now=maintenant) is None
        assert len(s.exec(select(AuditLog).where(AuditLog.action == "audit_purge")).all()) == 1


def test_planification_avant_heure_ne_purge_rien(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = _heure_locale(2)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 3, vieux)
        assert purge.purger_audit_planifie(s, now=maintenant) is None
        assert len(s.exec(select(AuditLog)).all()) == 3


def test_planification_retention_illimitee_ne_purge_rien(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "0")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 3, vieux)
        res = purge.purger_audit_planifie(s, now=maintenant)
        assert res == {"executee": False, "motif": "retention_illimitee"}
        assert len(s.exec(select(AuditLog)).all()) == 3
        assert not any(l.action == "audit_purge" for l in s.exec(select(AuditLog)).all())
        assert appsettings.get(s, purge.CLE_DERNIER_JOUR) == "2026-12-02"


def test_planification_reutilise_garde_siem(monkeypatch):
    _regler_siem(monkeypatch, True)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, siem.CLE_CURSEUR, "2")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 4, vieux)
        res = purge.purger_audit_planifie(s, now=maintenant)
        assert res["executee"] is True
        assert res["purge"]["supprimees"] == 2
        assert res["purge"]["limitee_par_siem"] is True
        lignes = s.exec(select(AuditLog)).all()
        trace = next(l for l in lignes if l.action == "audit_purge")
        assert trace.actor == "systeme"
        assert "limitee par l'export syslog" in (trace.detail or "")
        assert sorted(int(l.chaine_seq) for l in lignes if l.chaine_seq is not None) == [3, 4, 5]
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"


def test_planification_garde_siem_refusee_sans_crash(monkeypatch, caplog):
    _regler_siem(monkeypatch, True)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 2, vieux)
        with caplog.at_level(logging.WARNING, logger="kikan.purge"):
            res = purge.purger_audit_planifie(s, now=maintenant)
        assert res == {"executee": False, "motif": "garde_syslog"}
        lignes = s.exec(select(AuditLog).order_by(AuditLog.id)).all()
        assert len(lignes) == 3
        refus = lignes[-1]
        assert refus.action == "audit_purge_refusee" and refus.actor == "systeme"
        assert refus.detail == "garde_syslog"
        assert "garde_syslog" in caplog.text
        assert not any(l.action == "audit_purge" for l in lignes)
        assert appsettings.get(s, purge.CLE_DERNIER_JOUR) == "2026-12-02"
        assert purge.purger_audit_planifie(s, now=maintenant) is None
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"


def test_planification_trace_audit_purge_et_marqueur_meme_transaction(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 2, vieux)
        original_put = appsettings.put

        def put_qui_echoue(session, key, value):
            if key == purge.CLE_DERNIER_JOUR:
                raise RuntimeError("interruption entre trace et marqueur")
            return original_put(session, key, value)

        monkeypatch.setattr(purge.appsettings, "put", put_qui_echoue)
        with pytest.raises(RuntimeError):
            purge.purger_audit_planifie(s, now=maintenant)
        s.rollback()
        assert not any(l.action == "audit_purge" for l in s.exec(select(AuditLog)).all())
        assert appsettings.get(s, purge.CLE_DERNIER_JOUR) is None
        monkeypatch.setattr(purge.appsettings, "put", original_put)
        res = purge.purger_audit_planifie(s, now=maintenant)
        assert res["executee"] is True
        assert len(s.exec(select(AuditLog).where(AuditLog.action == "audit_purge")).all()) == 1
        assert appsettings.get(s, purge.CLE_DERNIER_JOUR) == "2026-12-02"


def test_planification_refus_retention_0_entre_deux_lectures_motif_explicite(monkeypatch, caplog):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale(4)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 2, maintenant - timedelta(days=300))
        appels = {"n": 0}

        def retention_qui_bascule(session):
            appels["n"] += 1
            return 6 if appels["n"] == 1 else 0

        monkeypatch.setattr(purge, "retention_audit_mois", retention_qui_bascule)
        with caplog.at_level(logging.WARNING, logger="kikan.purge"):
            res = purge.purger_audit_planifie(s, now=maintenant)
        assert res == {"executee": False, "motif": "retention_illimitee"}
        lignes = s.exec(select(AuditLog).order_by(AuditLog.id)).all()
        refus = [l for l in lignes if l.action == "audit_purge_refusee"]
        assert len(refus) == 1 and refus[0].detail == "retention_illimitee"
        assert not any(l.action == "audit_purge" for l in lignes)
        assert appsettings.get(s, purge.CLE_DERNIER_JOUR) == "2026-12-02"
        assert "retention_illimitee" in caplog.text
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"


def test_purge_manuelle_acteur_admin_et_chevauchement(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _ajouter_entrees(s, 2, vieux)
        res = purge.lancer_purge_audit(s, "admin_zz", now_utc=maintenant)
        assert res["supprimees"] == 2
        trace = s.exec(select(AuditLog).where(AuditLog.action == "audit_purge")).one()
        assert trace.actor == "admin_zz"

    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(False))
    with Session(moteur) as s:
        with pytest.raises(HTTPException) as exc:
            purge.lancer_purge_audit(s, "admin_zz", now_utc=maintenant)
        assert exc.value.status_code == 409
        assert "en cours" in exc.value.detail
        assert purge.purger_audit_planifie(s, now=maintenant) is None


def test_reminders_tick_appelle_la_purge_planifiee_sauf_en_mode_manuel(monkeypatch):
    from app import reminders

    moteur = _moteur()
    appels = []
    monkeypatch.setattr(reminders, "engine", moteur)
    monkeypatch.setattr(reminders, "single_runner", lambda: _verrou(True))
    from app import anti_flood, auth as auth_svc, confirmations, postes_demandes, tickets
    for module, nom in ((auth_svc, "purger_tentatives_connexion"), (auth_svc, "purger_jetons_revoques"),
                        (anti_flood, "purger_compteurs_notification"), (confirmations, "purger"),
                        (tickets, "cloturer_tickets_resolus_echus"), (postes_demandes, "purger"),
                        (purge, "purger_chartes_orphelines")):
        monkeypatch.setattr(module, nom, lambda *a, **kw: None)
    monkeypatch.setattr(reminders, "journal_securise", SimpleNamespace(erreur=lambda *a, **kw: None))
    monkeypatch.setattr(reminders.mailer, "load_config", lambda session: SimpleNamespace(actif=False, pret=False))
    monkeypatch.setattr(purge, "purger_audit_planifie", lambda session, now=None: appels.append(now) or None)
    reminders.tick(now=datetime(2026, 12, 2, 3, 0, 0))
    assert len(appels) == 1
    reminders.tick(now=datetime(2026, 12, 2, 3, 5, 0), manual=True)
    assert len(appels) == 1
