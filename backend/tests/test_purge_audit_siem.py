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
from datetime import datetime, timedelta
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import text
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


def test_c13_garde_purge_quand_export_demande_actif_mais_configuration_invalide(monkeypatch, caplog):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true")
    monkeypatch.setenv("KIKAN_SIEM_HOTE", "siem.exemple.test")
    monkeypatch.setenv("KIKAN_SIEM_PROTOCOLE", "tls")
    monkeypatch.setenv("KIKAN_SIEM_MTLS_OBLIGATOIRE", "true")
    monkeypatch.delenv("KIKAN_SIEM_CA_BUNDLE", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_CERT_CLIENT", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_CLE_CLIENT", raising=False)
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        assert siem.charger_config().actif is False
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
        assert "syslog" in exc.value.detail.lower()
        assert len(s.exec(select(AuditLog)).all()) == 3
    with Session(moteur) as s:
        appsettings.put(s, siem.CLE_CURSEUR, "1")
        s.commit()
        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 1
        assert res["limitee_par_siem"] is True
        assert res["raison_limite_siem"] == "curseur_syslog"
        assert res["entrees_conservees_siem"] == 2
        rangs = [int(l.chaine_seq) for l in s.exec(select(AuditLog).order_by(AuditLog.id)).all()
                 if l.chaine_seq is not None]
        assert rangs == [2, 3, 4]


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
    assert re.search(r"attente max verrou par lot ([0-9.]+) ms", sortie), sortie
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


def test_purge_selectionne_par_chaine_seq_quand_id_et_seq_divergent(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 3)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        _ajouter_entrees(s, 6, vieux)
        # Inverse les id par rapport aux chaine_seq : seq 1 -> id 6, ..., seq 6 -> id 1.
        s.connection().execute(text("UPDATE audit_log SET id = id + 1000"))
        s.connection().execute(text("UPDATE audit_log SET id = 1007 - id"))
        s.commit()
        avant = s.exec(select(AuditLog).order_by(AuditLog.chaine_seq)).all()
        assert [int(l.chaine_seq) for l in avant] == [1, 2, 3, 4, 5, 6]
        assert [int(l.id) for l in avant] == [6, 5, 4, 3, 2, 1]
        # Un ordre inverse est une rupture : le controle prealable suspendrait la purge. Seule la selection est testee ici.
        with monkeypatch.context() as controle_sain:
            controle_sain.setattr(audit_chaine, "verifier_chaine", lambda session: {"motif_rupture": None})
            res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 6
        ancres = s.exec(select(AuditAncre).order_by(AuditAncre.id)).all()
        assert [a.dernier_seq_purge for a in ancres] == [3, 6]
        assert [a.nb_supprimees for a in ancres] == [3, 3]
        lignes = s.exec(select(AuditLog)).all()
        assert len(lignes) == 1
        assert lignes[0].action == "audit_purge" and lignes[0].chaine_seq == 7
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"


def test_purge_delete_zero_echoue_avec_erreur_explicite(monkeypatch):
    from sqlalchemy.sql.dml import Delete

    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        _ajouter_entrees(s, 2, vieux)
        original_exec = Session.exec
        appels = {"n": 0}

        def exec_simule(self, statement, *args, **kwargs):
            resultat = original_exec(self, statement, *args, **kwargs)
            if isinstance(statement, Delete) and appels["n"] == 0:
                appels["n"] += 1
                return SimpleNamespace(rowcount=0)
            return resultat

        monkeypatch.setattr(Session, "exec", exec_simule)
        with pytest.raises(RuntimeError, match="0 supprimee"):
            purge.purger_audit(s, "admin", now_utc=maintenant)
        s.rollback()
        assert len(s.exec(select(AuditLog)).all()) == 2


def test_purge_ligne_sans_rang_ancienne_supprimee_sans_typeerror(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.add(AuditLog(ts=vieux, actor="zz_actor", action="ancienne_sans_rang", detail="ZZ-TEST-OLD"))
        s.add(AuditLog(ts=maintenant - timedelta(days=1), actor="zz_actor", action="recente_sans_rang"))
        s.commit()
        audit_chaine.ecrire_entree(s, "admin", "origine")
        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 1
        actions = [l.action for l in s.exec(select(AuditLog).order_by(AuditLog.id)).all()]
        assert "ancienne_sans_rang" not in actions
        assert "recente_sans_rang" in actions
        assert "audit_purge" in actions
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"


def test_interruption_apres_premier_lot_chaine_avec_ligne_sans_rang(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 3)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.add(AuditLog(ts=vieux, actor="zz_actor", action="sans_rang_1"))
        s.add(AuditLog(ts=vieux + timedelta(seconds=1), actor="zz_actor", action="sans_rang_2"))
        s.flush()
        for i in range(10):
            audit_chaine.ecrire_entree(s, "admin", f"evt_{i + 1}", ts=vieux + timedelta(seconds=10 + i))
        s.commit()
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"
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
        rapport = audit_chaine.verifier_chaine(s)
        assert rapport["statut"] == "ok"
        actions = [l.action for l in s.exec(select(AuditLog).order_by(AuditLog.id)).all()]
        assert "sans_rang_1" not in actions and "sans_rang_2" not in actions
        assert len(actions) == 7
        assert len(s.exec(select(AuditAncre)).all()) == 1


def test_purge_s_arrete_avant_date_non_purgeable_sans_trou(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    recent = maintenant - timedelta(days=1)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.commit()
        audit_chaine.ecrire_entree(s, "admin", "seq1", ts=vieux)
        audit_chaine.ecrire_entree(s, "admin", "seq2", ts=recent)
        audit_chaine.ecrire_entree(s, "admin", "seq3", ts=vieux + timedelta(seconds=1))
        audit_chaine.ecrire_entree(s, "admin", "seq4", ts=vieux + timedelta(seconds=2))
        s.commit()
        res = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res["supprimees"] == 1
        ancres = s.exec(select(AuditAncre).order_by(AuditAncre.id)).all()
        assert [a.dernier_seq_purge for a in ancres] == [1]
        lignes = s.exec(select(AuditLog).order_by(AuditLog.chaine_seq)).all()
        assert [int(l.chaine_seq) for l in lignes] == [2, 3, 4, 5]
        assert [l.action for l in lignes] == ["seq2", "seq3", "seq4", "audit_purge"]
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"


def test_purge_chaine_suspendue_par_ligne_sans_rang_puis_reprise(monkeypatch):
    _regler_siem(monkeypatch, False)
    moteur = _moteur()
    maintenant = datetime(2026, 12, 2, 12, 0, 0)
    vieux = maintenant - timedelta(days=300)
    recent = maintenant - timedelta(days=1)
    futur_ts = maintenant + timedelta(days=100)
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 3)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.add(AuditLog(ts=vieux, actor="zz_actor", action="ancienne_sans_rang"))
        s.add(AuditLog(ts=recent, actor="zz_actor", action="recente_sans_rang"))
        s.flush()
        for i in range(6):
            audit_chaine.ecrire_entree(s, "admin", f"evt_{i + 1}", ts=vieux + timedelta(seconds=10 + i))
        s.commit()
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"
        monkeypatch.setattr(audit_chaine, "utcnow", lambda: futur_ts)
        res1 = purge.purger_audit(s, "admin", now_utc=maintenant)
        assert res1["supprimees"] == 1
        assert res1["purge_chaine_suspendue"] is True
        assert res1["raison_suspension_chaine"] == "ligne_sans_rang"
        lignes1 = s.exec(select(AuditLog)).all()
        actions1 = [l.action for l in lignes1]
        assert "ancienne_sans_rang" not in actions1
        assert "recente_sans_rang" in actions1
        assert sorted(int(l.chaine_seq) for l in lignes1 if l.chaine_seq is not None) == list(range(1, 8))
        assert audit_chaine.verifier_chaine(s)["statut"] == "ok"

        res2 = purge.purger_audit(s, "admin", now_utc=maintenant + timedelta(days=185))
        assert res2["supprimees"] == 7
        assert res2["purge_chaine_suspendue"] is False
        assert res2["raison_suspension_chaine"] is None
        ancres = s.exec(select(AuditAncre).order_by(AuditAncre.id)).all()
        assert [a.dernier_seq_purge for a in ancres] == [3, 6]
        lignes2 = s.exec(select(AuditLog).order_by(AuditLog.chaine_seq)).all()
        assert [int(l.chaine_seq) for l in lignes2] == [7, 8]
        assert [l.action for l in lignes2] == ["audit_purge", "audit_purge"]
        rapport = audit_chaine.verifier_chaine(s)
        assert rapport["statut"] == "ok"
        assert rapport["dernier_seq"] == 8
