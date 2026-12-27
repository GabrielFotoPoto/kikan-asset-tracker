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

"""Lot 4 des durees (A11, A12, A22) : conservation des demandes de poste, plafond en attente, heure de purge audit.

SQLite memoire, sans reseau ; concurrence PostgreSQL reelle dans tests/durees_postes_purge_check.py. ASCII strict.
"""
import asyncio
import json
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, create_engine, select  # noqa: E402

from app import appsettings, audit_chaine, postes_demandes, purge, revues_rgpd_actions_regles as rgpd_regles  # noqa: E402
from app.audit import JournalOccupe  # noqa: E402
from app.auth import get_current_account  # noqa: E402
from app.db import get_session  # noqa: E402
from app.models import (  # noqa: E402
    Account, ApiToken, AuditAncre, AuditAttente, AuditLog, Poste, PosteDemande, Setting,
)
from app.routers import api_v1, postes as postes_router, rgpd as rgpd_router  # noqa: E402

pytestmark = pytest.mark.usefixtures("origine_implicite")


def _moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for table in (Account, ApiToken, AuditLog, AuditAncre, AuditAttente, Poste, PosteDemande, Setting):
        table.__table__.create(moteur)
    return moteur


@contextmanager
def _verrou_ok(cle):
    yield True


def _utc_de_paris(annee, mois, jour, heure, minute=0, *, fold=0):
    local = datetime(annee, mois, jour, heure, minute, 0, tzinfo=ZoneInfo("Europe/Paris"), fold=fold)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _appeler_asgi(app, path, method="GET", json_body=None, query_string=""):
    body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
    headers = [(b"content-type", b"application/json")] if json_body is not None else []
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("ascii"), "headers": headers,
        "server": ("testserver", 80), "client": ("127.0.0.1", 12345),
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


def _creer_compte(session, username="zz_test_user", role="rh"):
    compte = Account(username=username, password_hash="x", role=role, actif=True)
    session.add(compte)
    session.commit()
    session.refresh(compte)
    return compte


def _ajouter_entrees_audit(session, nombre, ts_base):
    for i in range(nombre):
        audit_chaine.ecrire_entree(session, "zz_admin", f"evt_{i + 1}", ts=ts_base + timedelta(seconds=i))
    session.commit()


# --- Critere 1 : installation existante (valeurs par defaut) ---

def test_defauts_installation_existante():
    moteur = _moteur()
    with Session(moteur) as s:
        assert postes_demandes.retention_mois(s) == 12
        assert postes_demandes.max_en_attente(s) == 10
        assert purge.heure_purge_audit(s) == 3
        reg = rgpd_router.reglages(s)
        assert reg["retention_demandes_poste_mois"] == 12
        assert reg["purge_audit_heure"] == 3
        etat = purge.etat_purge_audit(s)
        assert etat["purge_audit_heure"] == 3


def test_appsettings_verrouiller_disponible():
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, "b_cle", "2")
        appsettings.put(s, "a_cle", "1")
        s.commit()
        lignes = appsettings.verrouiller(s, ("b_cle", "a_cle"))
        assert [r.key for r in lignes] == ["a_cle", "b_cle"]


# --- Critere 2 : A11 conservation des demandes de poste ---

def test_a11_purge_respecte_reglage_en_mois():
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    with Session(moteur) as s:
        d_vieille = PosteDemande(libelle_propose="Poste Ancien", statut="refusee",
                                 cree_le=maintenant - timedelta(days=200),
                                 traite_le=maintenant - timedelta(days=190))
        d_recente = PosteDemande(libelle_propose="Poste Recent", statut="acceptee",
                                 cree_le=maintenant - timedelta(days=60),
                                 traite_le=maintenant - timedelta(days=50))
        s.add(d_vieille)
        s.add(d_recente)
        appsettings.put(s, postes_demandes.RETENTION_KEY, "3")
        s.commit()

        assert postes_demandes.compter_a_purger(s, 3, now=maintenant) == 1
        assert postes_demandes.compter_a_purger(s, 12, now=maintenant) == 0
        assert postes_demandes.purger(s, now=maintenant) == 1
        restantes = s.exec(select(PosteDemande)).all()
        assert [d.libelle_propose for d in restantes] == ["Poste Recent"]


def test_a11_en_attente_n12_13m_effacee_11m_gardee():
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    with Session(moteur) as s:
        s.add(PosteDemande(libelle_propose="Poste Attente 13m", statut="en_attente",
                           cree_le=datetime(2025, 11, 15, 10, 0, 0)))
        s.add(PosteDemande(libelle_propose="Poste Attente 11m", statut="en_attente",
                           cree_le=datetime(2026, 1, 15, 10, 0, 0)))
        appsettings.put(s, postes_demandes.RETENTION_KEY, "12")
        s.commit()

        assert postes_demandes.compter_a_purger(s, 12, now=maintenant) == 1
        detail = postes_demandes.compter_a_purger_detail(s, 12, now=maintenant)
        assert detail == {"total": 1, "traitees": 0, "en_attente": 1}
        assert postes_demandes.purger(s, now=maintenant) == 1
        restantes = s.exec(select(PosteDemande)).all()
        assert [d.libelle_propose for d in restantes] == ["Poste Attente 11m"]


def test_a11_en_attente_n1_6m_gardee_traitee_2m_effacee():
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    with Session(moteur) as s:
        s.add(PosteDemande(libelle_propose="Poste Attente 6m", statut="en_attente",
                           cree_le=datetime(2026, 6, 15, 10, 0, 0)))
        s.add(PosteDemande(libelle_propose="Poste Traitee 2m", statut="refusee",
                           cree_le=datetime(2026, 10, 1, 10, 0, 0),
                           traite_le=datetime(2026, 10, 15, 10, 0, 0)))
        appsettings.put(s, postes_demandes.RETENTION_KEY, "1")
        s.commit()

        assert postes_demandes.compter_a_purger(s, 1, now=maintenant) == 1
        detail = postes_demandes.compter_a_purger_detail(s, 1, now=maintenant)
        assert detail == {"total": 1, "traitees": 1, "en_attente": 0}
        assert postes_demandes.purger(s, now=maintenant) == 1
        restantes = s.exec(select(PosteDemande)).all()
        assert [d.libelle_propose for d in restantes] == ["Poste Attente 6m"]


def test_a11_en_attente_n24_13m_gardee_25m_effacee():
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    with Session(moteur) as s:
        s.add(PosteDemande(libelle_propose="Poste Attente 13m", statut="en_attente",
                           cree_le=datetime(2025, 11, 15, 10, 0, 0)))
        s.add(PosteDemande(libelle_propose="Poste Attente 25m", statut="en_attente",
                           cree_le=datetime(2024, 11, 15, 10, 0, 0)))
        appsettings.put(s, postes_demandes.RETENTION_KEY, "24")
        s.commit()

        assert postes_demandes.compter_a_purger(s, 24, now=maintenant) == 1
        detail = postes_demandes.compter_a_purger_detail(s, 24, now=maintenant)
        assert detail == {"total": 1, "traitees": 0, "en_attente": 1}
        assert postes_demandes.purger(s, now=maintenant) == 1
        restantes = s.exec(select(PosteDemande)).all()
        assert [d.libelle_propose for d in restantes] == ["Poste Attente 13m"]


def test_a11_traitee_hier_creee_5_ans_reste():
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    with Session(moteur) as s:
        d = PosteDemande(libelle_propose="Poste Traite Hier", statut="refusee",
                         cree_le=maintenant - timedelta(days=5 * 365),
                         traite_le=maintenant - timedelta(days=1))
        s.add(d)
        appsettings.put(s, postes_demandes.RETENTION_KEY, "1")
        s.commit()

        assert postes_demandes.compter_a_purger(s, 1, now=maintenant) == 0
        assert postes_demandes.purger(s, now=maintenant) == 0
        assert len(s.exec(select(PosteDemande)).all()) == 1


def test_a11_borne_exacte_avant_et_apres_n_mois():
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    limite = datetime(2026, 6, 15, 10, 0, 0)  # 6 mois avant
    with Session(moteur) as s:
        s.add(PosteDemande(libelle_propose="Poste Echue", statut="acceptee",
                           cree_le=limite - timedelta(days=10),
                           traite_le=limite - timedelta(seconds=1)))
        s.add(PosteDemande(libelle_propose="Poste Juste Avant", statut="acceptee",
                           cree_le=limite - timedelta(days=10),
                           traite_le=limite + timedelta(seconds=1)))
        appsettings.put(s, postes_demandes.RETENTION_KEY, "6")
        s.commit()

        assert postes_demandes.compter_a_purger(s, 6, now=maintenant) == 1
        assert postes_demandes.purger(s, now=maintenant) == 1
        restantes = s.exec(select(PosteDemande)).all()
        assert [d.libelle_propose for d in restantes] == ["Poste Juste Avant"]


def test_a11_traitee_avec_traite_le_vide_repli_cree_le():
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    limite = datetime(2026, 6, 15, 10, 0, 0)  # 6 mois avant
    with Session(moteur) as s:
        s.add(PosteDemande(libelle_propose="Poste Sans Date Vieille", statut="refusee",
                           cree_le=limite - timedelta(days=1), traite_le=None))
        s.add(PosteDemande(libelle_propose="Poste Sans Date Recente", statut="refusee",
                           cree_le=limite + timedelta(days=1), traite_le=None))
        appsettings.put(s, postes_demandes.RETENTION_KEY, "6")
        s.commit()

        assert postes_demandes.compter_a_purger(s, 6, now=maintenant) == 1
        assert postes_demandes.purger(s, now=maintenant) == 1
        restantes = s.exec(select(PosteDemande)).all()
        assert [d.libelle_propose for d in restantes] == ["Poste Sans Date Recente"]


def test_a11_v1_allongement_accepte_baisse_refusee():
    actuelles = {
        "mois": 12, "delai_grace_jours": 30, "retention_tickets_clos_mois": 24,
        "retention_violations_mois": 60, "retention_stats_tickets_mois": 60,
        "retention_audit_mois": 12, "retention_reprise_audit_mois": 60,
        "retention_vm_disparues_mois": 12, "retention_demandes_poste_mois": 12,
    }
    nouvelles, champs = rgpd_regles.conservation_demandee(actuelles, {"retention_demandes_poste_mois": 24})
    assert champs == ["retention_demandes_poste_mois"]
    assert nouvelles["retention_demandes_poste_mois"] == 24
    with pytest.raises(ValueError, match="baisse"):
        rgpd_regles.conservation_demandee(actuelles, {"retention_demandes_poste_mois": 6})


def test_a11_apercu_baisse_route_ecran(monkeypatch):
    moteur = _moteur()
    maintenant = datetime(2026, 12, 15, 10, 0, 0)
    with Session(moteur) as s:
        s.add(PosteDemande(libelle_propose="Poste A", statut="refusee",
                           cree_le=maintenant - timedelta(days=200),
                           traite_le=maintenant - timedelta(days=190)))
        s.add(PosteDemande(libelle_propose="Poste Attente 14m", statut="en_attente",
                           cree_le=datetime(2025, 10, 15, 10, 0, 0)))
        s.add(PosteDemande(libelle_propose="Poste Attente 6m", statut="en_attente",
                           cree_le=datetime(2026, 6, 15, 10, 0, 0)))
        s.commit()
        monkeypatch.setattr(postes_demandes, "utcnow", lambda: maintenant)
        app = FastAPI()
        app.include_router(rgpd_router.router)
        app.dependency_overrides[get_session] = lambda: s
        app.dependency_overrides[get_current_account] = lambda: SimpleNamespace(role="informatique", username="zz_it")
        statut, corps = _appeler_asgi(app, "/rgpd/retention", "GET", query_string="apercu_demandes_poste_mois=3")
        assert statut == 200
        donnees = json.loads(corps)
        assert donnees["demandes_poste_a_purger"] == 2
        assert donnees["demandes_poste_en_attente_a_purger"] == 1


# --- Critere 3 : A22 heure de purge planifiee + DST ---

def test_a22_heure_reglable_et_changement_apres_execution_meme_jour(monkeypatch):
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "false")
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", _verrou_ok)
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, purge.HEURE_PURGE_KEY, "5")
        purge.regler_planification(s, True)
        s.commit()

        t_avant = _utc_de_paris(2026, 12, 10, 4, 55)
        _ajouter_entrees_audit(s, 3, t_avant - timedelta(days=300))
        assert purge.purger_audit_planifie(s, now=t_avant) is None

        t_heure = _utc_de_paris(2026, 12, 10, 5, 0)
        res = purge.purger_audit_planifie(s, now=t_heure)
        assert res is not None and res["executee"] is True

        # Changement d'heure le meme jour (vers plus tard ou plus tot) : ne repart pas deux fois
        appsettings.put(s, purge.HEURE_PURGE_KEY, "7")
        s.commit()
        assert purge.purger_audit_planifie(s, now=_utc_de_paris(2026, 12, 10, 7, 5)) is None

        appsettings.put(s, purge.HEURE_PURGE_KEY, "2")
        s.commit()
        assert purge.purger_audit_planifie(s, now=_utc_de_paris(2026, 12, 10, 8, 0)) is None

        # Le lendemain a la nouvelle heure (02:00) : aucun jour saute
        t_lendemain = _utc_de_paris(2026, 12, 11, 2, 0)
        res2 = purge.purger_audit_planifie(s, now=t_lendemain)
        assert res2 is not None and res2["executee"] is True


def test_a22_changement_heure_avant_execution_ne_saute_pas_le_jour(monkeypatch):
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "false")
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", _verrou_ok)
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, purge.HEURE_PURGE_KEY, "10")
        purge.regler_planification(s, True)
        s.commit()

        assert purge.purger_audit_planifie(s, now=_utc_de_paris(2026, 12, 10, 8, 0)) is None
        # Baisse de l'heure a 2h alors qu'il est 8h : doit s'executer aujourd'hui
        appsettings.put(s, purge.HEURE_PURGE_KEY, "2")
        s.commit()
        res = purge.purger_audit_planifie(s, now=_utc_de_paris(2026, 12, 10, 8, 5))
        assert res is not None and res["executee"] is True


def test_a22_dst_passage_heure_ete_paris(monkeypatch):
    """2026-03-29 : 02:00 n'existe pas a Paris (saut 01:59 CET -> 03:00 CEST). Aucun jour saute."""
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "false")
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", _verrou_ok)
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, purge.HEURE_PURGE_KEY, "2")
        purge.regler_planification(s, True)
        s.commit()

        t_avant = _utc_de_paris(2026, 3, 29, 1, 55)
        assert purge.purger_audit_planifie(s, now=t_avant) is None
        assert purge.prochaine_purge_audit(s, now=t_avant) == "2026-03-29T01:00:00"

        t_saut = _utc_de_paris(2026, 3, 29, 3, 0)  # 01:00 UTC
        res = purge.purger_audit_planifie(s, now=t_saut)
        assert res is not None and res["executee"] is True
        assert purge.prochaine_purge_audit(s, now=t_saut) == "2026-03-30T00:00:00"


def test_a22_dst_passage_heure_hiver_paris(monkeypatch):
    """2026-10-25 : 02:00 arrive deux fois a Paris (CEST puis CET). Une seule execution."""
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "false")
    monkeypatch.setattr(purge.depot_verrou, "verrou_unique", _verrou_ok)
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        appsettings.put(s, purge.HEURE_PURGE_KEY, "2")
        purge.regler_planification(s, True)
        s.commit()

        t_avant = _utc_de_paris(2026, 10, 25, 1, 55, fold=0)
        assert purge.purger_audit_planifie(s, now=t_avant) is None
        assert purge.prochaine_purge_audit(s, now=t_avant) == "2026-10-25T00:00:00"

        t_premier_2h = _utc_de_paris(2026, 10, 25, 2, 0, fold=0)  # 00:00 UTC (CEST)
        res = purge.purger_audit_planifie(s, now=t_premier_2h)
        assert res is not None and res["executee"] is True

        t_second_2h = _utc_de_paris(2026, 10, 25, 2, 0, fold=1)  # 01:00 UTC (CET)
        assert purge.purger_audit_planifie(s, now=t_second_2h) is None
        assert purge.prochaine_purge_audit(s, now=t_second_2h) == "2026-10-26T01:00:00"


# --- Critere 4 : A12 plafond demandes en attente ---

def test_a12_plafond_reglable_et_baisse_sans_suppression():
    moteur = _moteur()
    with Session(moteur) as s:
        compte = _creer_compte(s)
        appsettings.put(s, postes_demandes.MAX_EN_ATTENTE_KEY, "3")
        s.commit()
        for i in range(3):
            postes_demandes.creer(s, f"Poste Numero {i + 1}", None, account_id=compte.id)
        s.commit()
        with pytest.raises(postes_demandes.TropDeDemandes):
            postes_demandes.creer(s, "Poste En Trop", None, account_id=compte.id)

        # Baisse sous le nombre en cours : rien n'est efface, seul un nouvel ajout est refuse
        appsettings.put(s, postes_demandes.MAX_EN_ATTENTE_KEY, "1")
        s.commit()
        en_cours = s.exec(select(PosteDemande).where(PosteDemande.statut == "en_attente")).all()
        assert len(en_cours) == 3
        with pytest.raises(postes_demandes.TropDeDemandes):
            postes_demandes.creer(s, "Poste Encore En Trop", None, account_id=compte.id)


# --- Critere 5 : validation stricte, illisible en base, champ absent ---

@pytest.mark.parametrize("valeur", ["", "abc", "-1", "0", "61", "99999999999", "\u00b2", "\u0662"])
def test_a11_illisible_en_base_rend_defaut_12(valeur):
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, postes_demandes.RETENTION_KEY, valeur)
        s.commit()
        assert postes_demandes.retention_mois(s) == 12


@pytest.mark.parametrize("valeur", ["", "abc", "-1", "0", "51", "99999999999", "\u00b2", "\u0662"])
def test_a12_illisible_en_base_rend_defaut_10(valeur):
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, postes_demandes.MAX_EN_ATTENTE_KEY, valeur)
        s.commit()
        assert postes_demandes.max_en_attente(s) == 10


@pytest.mark.parametrize("valeur", ["", "abc", "-1", "24", "99999999999", "\u00b2", "\u0662"])
def test_a22_illisible_en_base_rend_defaut_3(valeur):
    moteur = _moteur()
    with Session(moteur) as s:
        appsettings.put(s, purge.HEURE_PURGE_KEY, valeur)
        s.commit()
        assert purge.heure_purge_audit(s) == 3


@pytest.mark.parametrize("payload", [
    {"retention_demandes_poste_mois": 0},
    {"retention_demandes_poste_mois": 61},
    {"retention_demandes_poste_mois": True},
    {"retention_demandes_poste_mois": False},
    {"retention_demandes_poste_mois": "\u00b2"},
    {"retention_demandes_poste_mois": "\u0662"},
    {"purge_audit_heure": -1},
    {"purge_audit_heure": 24},
    {"purge_audit_heure": True},
    {"purge_audit_heure": False},
    {"purge_audit_heure": "\u00b2"},
    {"purge_audit_heure": "\u0662"},
    {"champ_en_trop": 1},
])
def test_validation_stricte_rgpd_retention(payload):
    with pytest.raises(ValidationError):
        rgpd_router.RetentionSetting(**payload)


@pytest.mark.parametrize("payload", [
    {"retention_demandes_poste_mois": 0},
    {"retention_demandes_poste_mois": 61},
    {"retention_demandes_poste_mois": True},
    {"retention_demandes_poste_mois": "\u00b2"},
    {"purge_audit_heure": -1},
    {"purge_audit_heure": 24},
    {"purge_audit_heure": False},
    {"purge_audit_heure": "\u00b2"},
    {"champ_en_trop": 1},
])
def test_validation_stricte_v1_conservation(payload):
    with pytest.raises(ValidationError):
        api_v1.ConservationIn(**payload)


@pytest.mark.parametrize("payload", [
    {"max_demandes_en_attente": 0},
    {"max_demandes_en_attente": 51},
    {"max_demandes_en_attente": True},
    {"max_demandes_en_attente": False},
    {"max_demandes_en_attente": "\u00b2"},
    {"max_demandes_en_attente": "\u0662"},
    {"champ_en_trop": 1},
])
def test_validation_stricte_postes_reglages(payload):
    with pytest.raises(ValidationError):
        postes_router.PostesReglagesIn(**payload)


def test_champ_absent_inchange_rgpd_et_postes(monkeypatch):
    moteur = _moteur()
    with Session(moteur) as s:
        monkeypatch.setattr(rgpd_router, "audit_scelle", lambda *a, **kw: None)
        monkeypatch.setattr(postes_router, "audit_scelle", lambda *a, **kw: None)
        app = FastAPI()
        app.include_router(rgpd_router.router)
        app.include_router(postes_router.router)
        app.dependency_overrides[get_session] = lambda: s
        app.dependency_overrides[get_current_account] = lambda: SimpleNamespace(role="informatique", username="zz_it")

        st, corps = _appeler_asgi(app, "/rgpd/retention", "PUT", {"retention_demandes_poste_mois": 24})
        assert st == 200
        d = json.loads(corps)
        assert d["retention_demandes_poste_mois"] == 24
        assert d["mois"] == 12
        assert d["purge_audit_heure"] == 3

        st, corps = _appeler_asgi(app, "/rgpd/retention", "PUT", {"purge_audit_heure": 5})
        assert st == 200
        d = json.loads(corps)
        assert d["retention_demandes_poste_mois"] == 24
        assert d["purge_audit_heure"] == 5

        st, corps = _appeler_asgi(app, "/parametres/postes/reglages", "PUT", {"max_demandes_en_attente": 20})
        assert st == 200 and json.loads(corps) == {"max_demandes_en_attente": 20}

        st, corps = _appeler_asgi(app, "/parametres/postes/reglages", "PUT", {})
        assert st == 200 and json.loads(corps) == {"max_demandes_en_attente": 20}


# --- Critere 6 : droits, audit meme transaction, 503 si journal bloque ---

def test_droits_et_audit_postes_reglages_et_503(monkeypatch):
    moteur = _moteur()
    with Session(moteur) as s:
        app = FastAPI()
        app.include_router(postes_router.router)
        app.dependency_overrides[get_session] = lambda: s

        # Anonyme -> 401
        st, _ = _appeler_asgi(app, "/parametres/postes/reglages", "GET")
        assert st == 401
        st, _ = _appeler_asgi(app, "/parametres/postes/reglages", "PUT", {"max_demandes_en_attente": 5})
        assert st == 401

        # Autres roles -> 403, rien d'ecrit
        for role in ("rh", "lecture", "demandeur"):
            app.dependency_overrides[get_current_account] = lambda r=role: SimpleNamespace(role=r, username="zz_user")
            st_g, _ = _appeler_asgi(app, "/parametres/postes/reglages", "GET")
            st_p, _ = _appeler_asgi(app, "/parametres/postes/reglages", "PUT", {"max_demandes_en_attente": 5})
            assert st_g == 403 and st_p == 403
        assert postes_demandes.max_en_attente(s) == 10

        # Journal bloque -> 503, rien d'ecrit
        app.dependency_overrides[get_current_account] = lambda: SimpleNamespace(role="informatique", username="zz_it")
        def _bloquer(*a, **kw):
            raise JournalOccupe()
        monkeypatch.setattr(postes_router, "audit_scelle", _bloquer)
        st, _ = _appeler_asgi(app, "/parametres/postes/reglages", "PUT", {"max_demandes_en_attente": 5})
        assert st == 503
        assert postes_demandes.max_en_attente(s) == 10

        # Trace ancienne -> nouvelle valeur
        traces = []
        monkeypatch.setattr(postes_router, "audit_scelle", lambda sess, actor, action, **kw: traces.append((actor, action, kw)))
        st, _ = _appeler_asgi(app, "/parametres/postes/reglages", "PUT", {"max_demandes_en_attente": 15})
        assert st == 200
        assert len(traces) == 1
        assert traces[0][1] == "postes_reglages"
        assert "10 -> 15" in traces[0][2]["detail"]
