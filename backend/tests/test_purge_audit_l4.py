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

"""Etat de la purge du journal d'audit (L4) : derniere execution, prochaine execution, API et 404."""
import asyncio
import json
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
from app.audit_revues_api import EtatPurgeAuditOut
from app.db import get_session
from app.models import AuditAncre, AuditAttente, AuditLog, Setting
from app.routers import api_v1, rgpd as rgpd_router

pytestmark = pytest.mark.usefixtures("origine_implicite")


def _moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    AuditAttente.__table__.create(moteur)
    Setting.__table__.create(moteur)
    return moteur


@contextmanager
def _verrou(pris=True):
    yield pris


def _regler_siem(monkeypatch, actif):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true" if actif else "false")
    monkeypatch.setenv("KIKAN_SIEM_HOTE", "siem.exemple.test")
    monkeypatch.setenv("KIKAN_SIEM_PROTOCOLE", "udp")


def _entrees(session, nombre, ts_base, acteur="admin"):
    for i in range(nombre):
        audit_chaine.ecrire_entree(session, acteur, f"evt_{i + 1}", ts=ts_base + timedelta(seconds=i))
    session.commit()


def _heure_locale_utc(heure, jour=2):
    ancien = os.environ.pop("KIKAN_TIMEZONE", None)
    try:
        local = datetime(2026, 12, jour, heure, 0, 0, tzinfo=ZoneInfo("Europe/Paris"))
        return local.astimezone(timezone.utc).replace(tzinfo=None)
    finally:
        if ancien is not None:
            os.environ["KIKAN_TIMEZONE"] = ancien


def _appeler_asgi(app, path, method="GET"):
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode("ascii"),
        "query_string": b"", "headers": [], "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    morceaux = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, b"".join(morceaux)


def test_etat_initial_et_prochaine_execution(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    avant = _heure_locale_utc(2)
    apres = _heure_locale_utc(4)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        etat = purge.etat_purge_audit(s, now=avant)
        assert etat == {"planification_active": False, "retention_audit_mois": 6, "purge_audit_heure": 3,
                        "derniere_execution": None, "prochaine_execution": None}
        purge.regler_planification(s, True)
        s.commit()
        etat = purge.etat_purge_audit(s, now=avant)
        attendu_jour = datetime(2026, 12, 2, 3, 0, 0, tzinfo=ZoneInfo("Europe/Paris")).astimezone(timezone.utc).replace(tzinfo=None)
        assert etat["prochaine_execution"] == attendu_jour.isoformat(timespec="seconds")
        # A 04:00 sans marqueur du jour, la purge du jour n'a pas encore tourne : la prochaine execution reste aujourd'hui.
        etat = purge.etat_purge_audit(s, now=apres)
        assert etat["prochaine_execution"] == attendu_jour.isoformat(timespec="seconds")
        attendu_lendemain = datetime(2026, 12, 3, 3, 0, 0, tzinfo=ZoneInfo("Europe/Paris")).astimezone(timezone.utc).replace(tzinfo=None)
        appsettings.put(s, purge.CLE_DERNIER_JOUR, "2026-12-02")
        s.commit()
        etat = purge.etat_purge_audit(s, now=apres)
        assert etat["prochaine_execution"] == attendu_lendemain.isoformat(timespec="seconds")
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "0")
        s.commit()
        assert purge.etat_purge_audit(s, now=apres)["prochaine_execution"] is None


def test_purge_manuelle_met_a_jour_etat_sans_donnee_personnelle(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale_utc(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        _entrees(s, 3, vieux)
        res = purge.lancer_purge_audit(s, "admin_pii_zz", now_utc=maintenant)
        assert res["supprimees"] == 3
        etat = purge.etat_purge_audit(s, now=maintenant)
        assert etat["derniere_execution"] == {
            "date": maintenant.isoformat(timespec="seconds"), "mode": "manuelle",
            "lignes_purgees": 3, "issue": "ok", "motif": None,
        }
        assert "admin_pii_zz" not in json.dumps(etat)
        assert set(etat["derniere_execution"]) == {"date", "mode", "lignes_purgees", "issue", "motif"}


def test_purge_planifiee_met_a_jour_etat_et_prochaine_execution(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale_utc(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _entrees(s, 4, vieux)
        res = purge.purger_audit_planifie(s, now=maintenant)
        assert res["executee"] is True
        etat = purge.etat_purge_audit(s, now=maintenant)
        assert etat["derniere_execution"] == {
            "date": maintenant.isoformat(timespec="seconds"), "mode": "planifiee",
            "lignes_purgees": 4, "issue": "ok", "motif": None,
        }
        attendu = datetime(2026, 12, 3, 3, 0, 0, tzinfo=ZoneInfo("Europe/Paris")).astimezone(timezone.utc).replace(tzinfo=None)
        assert etat["prochaine_execution"] == attendu.isoformat(timespec="seconds")
        assert etat["planification_active"] is True


def test_etat_garde_siem_limitee_et_refusee(monkeypatch):
    _regler_siem(monkeypatch, True)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale_utc(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, siem.CLE_CURSEUR, "2")
        purge.regler_planification(s, True)
        s.commit()
        _entrees(s, 4, vieux)
        res = purge.purger_audit_planifie(s, now=maintenant)
        assert res["executee"] is True
        etat = purge.etat_purge_audit(s, now=maintenant)
        assert etat["derniere_execution"]["issue"] == "limitee"
        assert etat["derniere_execution"]["motif"] == "garde_syslog"
        assert etat["derniere_execution"]["lignes_purgees"] == 2

    # Refus par la garde : curseur absent -> etat refusee/garde_syslog sans exception.
    moteur2 = _moteur()
    with Session(moteur2) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _entrees(s, 2, vieux)
        res = purge.purger_audit_planifie(s, now=maintenant)
        assert res == {"executee": False, "motif": "garde_syslog"}
        etat = purge.etat_purge_audit(s, now=maintenant)
        assert etat["derniere_execution"] == {
            "date": maintenant.isoformat(timespec="seconds"), "mode": "planifiee",
            "lignes_purgees": 0, "issue": "refusee", "motif": "garde_syslog",
        }


def test_etat_refus_manuel_retention_illimitee_et_suspension(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale_utc(4)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "0")
        s.commit()
        with pytest.raises(HTTPException) as exc:
            purge.lancer_purge_audit(s, "admin_zz", now_utc=maintenant)
        assert exc.value.status_code == 409
        etat = purge.etat_purge_audit(s, now=maintenant)
        assert etat["derniere_execution"]["mode"] == "manuelle"
        assert etat["derniere_execution"]["issue"] == "refusee"
        assert etat["derniere_execution"]["motif"] == "retention_illimitee"
        assert etat["derniere_execution"]["lignes_purgees"] == 0

    moteur2 = _moteur()
    with Session(moteur2) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.add(AuditLog(ts=vieux, actor="zz_actor", action="ancienne_sans_rang"))
        s.add(AuditLog(ts=maintenant - timedelta(days=1), actor="zz_actor", action="recente_sans_rang"))
        s.commit()
        audit_chaine.ecrire_entree(s, "admin", "origine")
        res = purge.lancer_purge_audit(s, "admin_zz", now_utc=maintenant)
        assert res["purge_chaine_suspendue"] is True
        etat = purge.etat_purge_audit(s, now=maintenant)
        assert etat["derniere_execution"]["issue"] == "suspendue"
        assert etat["derniere_execution"]["motif"] == "ligne_sans_rang"
        assert etat["derniere_execution"]["lignes_purgees"] == 1


def test_etat_planifie_refus_retention_0_entre_deux_lectures_motif_explicite(monkeypatch):
    _regler_siem(monkeypatch, False)
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", lambda cle: _verrou(True))
    moteur = _moteur()
    maintenant = _heure_locale_utc(4)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        _entrees(s, 1, maintenant - timedelta(days=300))
        appels = {"n": 0}

        def retention_qui_bascule(session):
            appels["n"] += 1
            return 6 if appels["n"] == 1 else 0

        monkeypatch.setattr(purge, "retention_audit_mois", retention_qui_bascule)
        res = purge.purger_audit_planifie(s, now=maintenant)
        assert res == {"executee": False, "motif": "retention_illimitee"}
        etat = purge.etat_purge_audit(s, now=maintenant)
        assert etat["derniere_execution"] == {
            "date": maintenant.isoformat(timespec="seconds"), "mode": "planifiee",
            "lignes_purgees": 0, "issue": "refusee", "motif": "retention_illimitee",
        }


def test_etat_corrompu_ignore_et_champs_inconnus_filtres(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, "{pas du json")
        s.commit()
        assert purge.etat_purge_audit(s)["derniere_execution"] is None
        appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, json.dumps({
            "date": "2026-12-02T03:00:00", "mode": "planifiee", "lignes_purgees": 4,
            "issue": "ok", "motif": None, "actor": "admin_pii_zz",
        }))
        s.commit()
        etat = purge.etat_purge_audit(s)
        assert etat["derniere_execution"] == {
            "date": "2026-12-02T03:00:00", "mode": "planifiee", "lignes_purgees": 4,
            "issue": "ok", "motif": None,
        }
        assert "admin_pii_zz" not in json.dumps(etat)


def test_etat_lecture_valide_types_et_date_et_neutralise_le_texte_libre(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    base = {"date": "2026-12-02T03:00:00", "mode": "planifiee", "lignes_purgees": 4,
            "issue": "ok", "motif": None}
    with Session(moteur) as s:
        appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, json.dumps({**base, "date": "2026-12-02T03:00:00 texte libre"}))
        s.commit()
        etat = purge.etat_purge_audit(s)
        assert etat["derniere_execution"] is None
        assert "texte libre" not in json.dumps(etat)
        appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, json.dumps({**base, "date": "2026-02-30T03:00:00"}))
        s.commit()
        assert purge.etat_purge_audit(s)["derniere_execution"] is None
        appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, json.dumps({**base, "motif": ["garde_syslog"]}))
        s.commit()
        etat = purge.etat_purge_audit(s)
        assert etat["derniere_execution"] is not None
        assert etat["derniere_execution"]["motif"] is None
        for champ, valeur in (("mode", ["manuelle"]), ("issue", ["ok"]), ("lignes_purgees", "4"),
                              ("lignes_purgees", True)):
            appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, json.dumps({**base, champ: valeur}))
            s.commit()
            assert purge.etat_purge_audit(s)["derniere_execution"] is None


def test_route_interne_etat_purge_audit_404_hors_droits(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    with Session(moteur) as s:
        app = FastAPI()
        app.include_router(rgpd_router.router_etat)
        app.dependency_overrides[get_session] = lambda: s
        try:
            statut, _ = _appeler_asgi(app, "/rgpd/purge-audit/etat")
            assert statut == 401
            for role in ("rh", "lecture", "demandeur"):
                app.dependency_overrides[get_current_account] = lambda role=role: SimpleNamespace(role=role, username="zz_test")
                statut, _ = _appeler_asgi(app, "/rgpd/purge-audit/etat")
                assert statut == 404
            app.dependency_overrides[get_current_account] = lambda: SimpleNamespace(role="informatique", username="zz_admin")
            statut, corps = _appeler_asgi(app, "/rgpd/purge-audit/etat")
            assert statut == 200
            assert json.loads(corps)["derniere_execution"] is None
        finally:
            app.dependency_overrides.clear()


def test_v1_etat_purge_audit_droits_404_et_lecture_tracee(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    traces = []
    monkeypatch.setattr(api_v1, "_auditer_lecture", lambda auth, action: traces.append((auth.actor, action)))
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()

        class _Auth:
            def __init__(self, droits, globale):
                self.droits = set(droits)
                self.scope = SimpleNamespace(globale=globale)
                self.actor = "api:zz"

            def has(self, droit):
                return droit in self.droits

        with pytest.raises(HTTPException) as exc:
            api_v1.rgpd_purge_audit_etat_v1(auth=_Auth(set(), True), session=s)
        assert exc.value.status_code == 404
        with pytest.raises(HTTPException) as exc:
            api_v1.rgpd_purge_audit_etat_v1(auth=_Auth({"rgpd_lecture"}, False), session=s)
        assert exc.value.status_code == 404
        resultat = api_v1.rgpd_purge_audit_etat_v1(auth=_Auth({"rgpd_lecture"}, True), session=s)
        modele = EtatPurgeAuditOut.model_validate(resultat)
        assert modele.planification_active is True
        assert modele.retention_audit_mois == 6
        assert modele.derniere_execution is None
        assert traces == [("api:zz", "api_rgpd_purge_audit_etat_lu")]
