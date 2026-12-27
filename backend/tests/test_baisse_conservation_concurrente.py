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

"""Baisse concurrente de conservation (RGPD et veille CERT-FR) : 5 criteres TDD.

SQLite memoire, sans reseau ; essai PostgreSQL a deux sessions dans
tests/baisse_conservation_concurrente_check.py. ASCII strict.
"""
import asyncio
import json
import os
import secrets
from contextlib import contextmanager

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, create_engine, select  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402

from app import appsettings, audit_chaine, edr_import, edr_socle, main as main_mod, tickets as tickets_svc  # noqa: E402
from app.auth import get_current_account  # noqa: E402
from app.db import get_session  # noqa: E402
from app.models import Account, AssetType, AuditAncre, AuditAttente, AuditLog, Role, Setting  # noqa: E402
from app.routers import edr as edr_router, rgpd as rgpd_router, tickets as tickets_router  # noqa: E402

pytestmark = pytest.mark.usefixtures("origine_implicite")


def _moteur():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for table in (Account, AssetType, AuditLog, AuditAncre, AuditAttente, Setting):
        table.__table__.create(moteur)
    return moteur


@contextmanager
def _verrou_ok(_cle):
    yield True


def _compte(role: str) -> Account:
    return Account(id=1, username=f"zz_test_{role}", password_hash="x", role=Role(role), actif=True)


def _app(moteur, role: str = "informatique") -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(StarletteHTTPException, main_mod.http_exception_handler)
    app.include_router(rgpd_router.router)
    app.include_router(tickets_router.router)
    app.include_router(edr_router.router)

    def _session_dep():
        with Session(moteur) as s:
            yield s

    app.dependency_overrides[get_session] = _session_dep
    app.dependency_overrides[get_current_account] = lambda: _compte(role)
    return app


def _put(app: FastAPI, chemin: str, corps: dict) -> tuple[int, dict]:
    brut = json.dumps(corps).encode("utf-8")
    envoye = False

    async def receive():
        nonlocal envoye
        if not envoye:
            envoye = True
            return {"type": "http.request", "body": brut, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}

    statut = 0
    morceaux: list[bytes] = []

    async def send(msg):
        nonlocal statut
        if msg["type"] == "http.response.start":
            statut = msg["status"]
        elif msg["type"] == "http.response.body":
            morceaux.append(msg.get("body", b""))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "PUT",
        "scheme": "http",
        "path": chemin,
        "raw_path": chemin.encode("ascii"),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    asyncio.run(app(scope, receive, send))
    data = json.loads(b"".join(morceaux).decode("utf-8")) if morceaux else {}
    return statut, data


@pytest.fixture
def env(monkeypatch):
    moteur = _moteur()
    monkeypatch.setattr(tickets_svc, "audit_scelle", lambda _s, *a, **k: None)
    return moteur


# ---- Critere 1 : baisse concurrente refusee sans confirmation, puis acceptee avec la valeur actuelle ----

@pytest.mark.parametrize("champ,champ_actuel,cle_audit", [
    ("retention_vm_disparues_mois", "retention_vm_disparues_mois_actuelle", "VM disparues 24 -> 18 mois"),
    ("retention_demandes_poste_mois", "retention_demandes_poste_mois_actuelle", "demandes poste 24 -> 18 mois"),
])
def test_c1_rgpd_baisse_concurrente_refusee_puis_confirmee(env, champ, champ_actuel, cle_audit):
    app = _app(env)
    # A monte la duree de 12 a 24 mois apres ouverture de l'ecran par B
    st_a, _ = _put(app, "/rgpd/retention", {champ: 24})
    assert st_a == 200

    # B enregistre 18 (croit monter 12 -> 18, sans champ *_actuelle) : refus 409 sous verrou
    st_b, corps_b = _put(app, "/rgpd/retention", {champ: 18})
    assert st_b == 409
    assert corps_b.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert rgpd_router.reglages(s)[champ] == 24

    # B confirme avec la vraie valeur actuelle (24) : 200 et trace d'audit 24 -> 18
    st_ok, corps_ok = _put(app, "/rgpd/retention", {champ: 18, champ_actuel: 24})
    assert st_ok == 200
    assert corps_ok[champ] == 18
    with Session(env) as s:
        logs = s.exec(select(AuditLog).where(AuditLog.action == "rgpd_retention").order_by(AuditLog.id.desc())).all()
        assert any(cle_audit in (l.detail or "") for l in logs)


def test_c1_veille_certfr_baisse_concurrente_refusee_puis_confirmee(env, monkeypatch):
    traces: list[str | None] = []
    monkeypatch.setattr(tickets_svc, "audit_scelle", lambda _s, _a, _act, **k: traces.append(k.get("detail")))
    app = _app(env)
    # A monte de 90 a 180 jours
    st_a, _ = _put(app, "/parametres/tickets", {"correctif_veille_conservation_jours": 180})
    assert st_a == 200

    # B enregistre 120 sans confirmation : 409, rien ecrit
    st_b, corps_b = _put(app, "/parametres/tickets", {"correctif_veille_conservation_jours": 120})
    assert st_b == 409
    assert corps_b.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert tickets_svc.veille_conservation_jours(s) == 180

    # B confirme avec la vraie valeur actuelle (180) : 200 et trace 180->120
    st_ok, corps_ok = _put(
        app,
        "/parametres/tickets",
        {"correctif_veille_conservation_jours": 120, "correctif_veille_conservation_jours_actuelle": 180},
    )
    assert st_ok == 200
    assert corps_ok["correctif_veille_conservation_jours"] == 120
    assert any("correctif_veille_conservation_jours=180->120" in (d or "") for d in traces)


# ---- Critere 2 : un autre reglage change par A n'est pas ecrase par B ----

def test_c2_rgpd_autre_reglage_non_ecrase(env):
    app = _app(env)
    assert _put(app, "/rgpd/retention", {"mois": 36})[0] == 200
    # B n'envoie que son champ modifie
    st, corps = _put(app, "/rgpd/retention", {"delai_grace_jours": 45})
    assert st == 200
    assert corps["mois"] == 36
    assert corps["delai_grace_jours"] == 45


def test_c2_veille_autre_reglage_non_ecrase(env):
    app = _app(env)
    assert _put(app, "/parametres/tickets", {"correctif_delai_court_jours": 10})[0] == 200
    st, corps = _put(app, "/parametres/tickets", {"correctif_veille_intervalle_heures": 12})
    assert st == 200
    assert corps["correctif_delai_court_jours"] == 10
    assert corps["correctif_veille_intervalle_heures"] == 12


# ---- Critere 3 : valeur changee encore avant le clic de confirmation (24 -> 36) ----

@pytest.mark.parametrize("champ,champ_actuel", [
    ("retention_vm_disparues_mois", "retention_vm_disparues_mois_actuelle"),
    ("retention_demandes_poste_mois", "retention_demandes_poste_mois_actuelle"),
])
def test_c3_rgpd_valeur_changee_avant_clic_refusee(env, champ, champ_actuel):
    app = _app(env)
    assert _put(app, "/rgpd/retention", {champ: 24})[0] == 200
    # Pendant que la confirmation 24 -> 18 est affichee, A passe la valeur a 36
    assert _put(app, "/rgpd/retention", {champ: 36})[0] == 200
    # B clique confirmer avec l'ancienne valeur 24 : refus 409, rien ecrit
    st, corps = _put(app, "/rgpd/retention", {champ: 18, champ_actuel: 24})
    assert st == 409
    assert corps.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert rgpd_router.reglages(s)[champ] == 36


def test_c3_veille_valeur_changee_avant_clic_refusee(env):
    app = _app(env)
    assert _put(app, "/parametres/tickets", {"correctif_veille_conservation_jours": 180})[0] == 200
    assert _put(app, "/parametres/tickets", {"correctif_veille_conservation_jours": 240})[0] == 200
    st, corps = _put(
        app,
        "/parametres/tickets",
        {"correctif_veille_conservation_jours": 120, "correctif_veille_conservation_jours_actuelle": 180},
    )
    assert st == 409
    assert corps.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert tickets_svc.veille_conservation_jours(s) == 240


# ---- Critere 4 : compte sans droit -> meme refus (403) sans reveler la valeur actuelle ----

@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_c4_sans_droit_refus_sans_fuite_valeur(env, role):
    app_it = _app(env, "informatique")
    assert _put(app_it, "/rgpd/retention", {"retention_vm_disparues_mois": 47, "retention_demandes_poste_mois": 43})[0] == 200
    assert _put(app_it, "/parametres/tickets", {"correctif_veille_conservation_jours": 273})[0] == 200

    app_role = _app(env, role)
    for chemin, corps, secret in (
        ("/rgpd/retention", {"retention_vm_disparues_mois": 12}, "47"),
        ("/rgpd/retention", {"retention_demandes_poste_mois": 12}, "43"),
        ("/parametres/tickets", {"correctif_veille_conservation_jours": 90}, "273"),
    ):
        st, rep = _put(app_role, chemin, corps)
        assert st == 403
        assert secret not in json.dumps(rep)


# ---- Critere 5 : hausse ou valeur inchangee -> 200 sans confirmation ----

def test_c5_hausse_ou_inchange_sans_confirmation(env):
    app = _app(env)
    # Hausse directe sans *_actuelle
    assert _put(app, "/rgpd/retention", {"retention_vm_disparues_mois": 24})[0] == 200
    assert _put(app, "/rgpd/retention", {"retention_demandes_poste_mois": 24})[0] == 200
    assert _put(app, "/parametres/tickets", {"correctif_veille_conservation_jours": 180})[0] == 200
    # Valeur inchangee directe sans *_actuelle
    assert _put(app, "/rgpd/retention", {"retention_vm_disparues_mois": 24})[0] == 200
    assert _put(app, "/rgpd/retention", {"retention_demandes_poste_mois": 24})[0] == 200
    assert _put(app, "/parametres/tickets", {"correctif_veille_conservation_jours": 180})[0] == 200


# ---- Source EDR (PUT /edr/reglages) : C1, C3, C4, C5 et /v1 strictement inchange ----

def test_edr_c1_c3_c5_baisse_concurrente_et_audit(env):
    app = _app(env)
    # C5 : hausse directe 30 -> 90 sans confirmation
    assert _put(app, "/edr/reglages", {"conservation_jours": 90})[0] == 200
    # C5 : valeur inchangee directe 90 -> 90 sans confirmation
    assert _put(app, "/edr/reglages", {"conservation_jours": 90})[0] == 200

    # C1 : baisse 90 -> 45 sans conservation_jours_actuelle -> 409, rien ecrit
    st_b, corps_b = _put(app, "/edr/reglages", {"conservation_jours": 45})
    assert st_b == 409
    assert corps_b.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert edr_socle.conservation_jours(s) == 90

    # C3 : avant le clic de B, A monte encore 90 -> 120 ; B confirme avec 90 -> 409, valeur reste 120
    assert _put(app, "/edr/reglages", {"conservation_jours": 120})[0] == 200
    st_c3, corps_c3 = _put(
        app, "/edr/reglages", {"conservation_jours": 45, "conservation_jours_actuelle": 90},
    )
    assert st_c3 == 409
    assert corps_c3.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert edr_socle.conservation_jours(s) == 120

    # B confirme avec la vraie valeur actuelle (120) -> 200 et trace 120 -> 45
    st_ok, corps_ok = _put(
        app, "/edr/reglages", {"conservation_jours": 45, "conservation_jours_actuelle": 120},
    )
    assert st_ok == 200
    assert corps_ok["conservation_jours"] == 45
    with Session(env) as s:
        logs = s.exec(select(AuditLog).where(AuditLog.action == "edr_reglages").order_by(AuditLog.id.desc())).all()
        assert any("conservation_jours : 120 -> 45" in (l.detail or "") for l in logs)


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_edr_c4_sans_droit_404_neutre_sans_fuite(env, role):
    app_it = _app(env, "informatique")
    assert _put(app_it, "/edr/reglages", {"conservation_jours": 173})[0] == 200
    app_role = _app(env, role)
    st, rep = _put(app_role, "/edr/reglages", {"conservation_jours": 30})
    assert st == 404
    assert "173" not in json.dumps(rep)


def test_edr_v1_schema_n_expose_pas_conservation_jours_actuelle():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        edr_import.ReglagesEdrIn(conservation_jours=30, conservation_jours_actuelle=90)
    assert "conservation_jours_actuelle" not in edr_import.ReglagesEdrIn.model_fields


# ---- Journal d'audit et trace de reprise (purge planifiee + semantique 0 = illimite) ----

def test_audit_purge_planifiee_inactive_baisse_sans_confirmation(env):
    app = _app(env)
    # Purge planifiee inactive par defaut : 0 -> 12 et 24 -> 12 et reprise 60 -> 24 passent en 200 sans confirmation
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 12})[0] == 200
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 24})[0] == 200
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 12, "retention_reprise_audit_mois": 24})[0] == 200


def test_audit_purge_planifiee_active_zero_illimite_et_baisse_concurrente(env):
    app = _app(env)
    # Active la purge planifiee (audit reste 0 = illimite) -> 200
    assert _put(app, "/rgpd/retention", {"purge_audit_planifiee": True})[0] == 200

    # 0 -> 12 EST une baisse : 409 sans retention_audit_mois_actuelle, rien ecrit
    st_refus, corps_refus = _put(app, "/rgpd/retention", {"retention_audit_mois": 12})
    assert st_refus == 409
    assert corps_refus.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert rgpd_router.reglages(s)["retention_audit_mois"] == 0

    # Confirmation avec retention_audit_mois_actuelle=0 et retention_reprise_audit_mois_actuelle=60 -> 200
    st_ok, corps_ok = _put(
        app,
        "/rgpd/retention",
        {
            "retention_audit_mois": 12,
            "retention_audit_mois_actuelle": 0,
            "retention_reprise_audit_mois_actuelle": 60,
        },
    )
    assert st_ok == 200
    assert corps_ok["retention_audit_mois"] == 12

    # 12 -> 0 (passage a illimite) n'est PAS une baisse -> 200 sans confirmation
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 0})[0] == 200

    # 0 -> 24 confirme puis 24 -> 12 sans confirmation -> 409, obsolete 18 -> 409, exact 24 -> 200
    assert _put(
        app,
        "/rgpd/retention",
        {
            "retention_audit_mois": 24,
            "retention_audit_mois_actuelle": 0,
            "retention_reprise_audit_mois_actuelle": 60,
        },
    )[0] == 200
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 12})[0] == 409
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 12, "retention_audit_mois_actuelle": 18})[0] == 409
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 12, "retention_audit_mois_actuelle": 24})[0] == 200

    # Hausse 12 -> 36 -> 200 sans confirmation
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 36})[0] == 200


def test_audit_activation_purge_meme_clic_ou_concurrente_et_reprise(env):
    app = _app(env)
    # Activation purge planifiee + baisse 0 -> 12 dans le meme clic -> 409, rien ecrit (meme pas purge_audit_planifiee)
    st_meme_clic, corps = _put(app, "/rgpd/retention", {"purge_audit_planifiee": True, "retention_audit_mois": 12})
    assert st_meme_clic == 409
    assert corps.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        reg = rgpd_router.reglages(s)
        assert reg["purge_audit_planifiee"] is False
        assert reg["retention_audit_mois"] == 0

    # Meme clic avec confirmation (journal + reprise appliquee passent de None a 12 / 60) -> 200
    st_ok, corps_ok = _put(
        app, "/rgpd/retention",
        {
            "purge_audit_planifiee": True,
            "retention_audit_mois": 12,
            "retention_audit_mois_actuelle": 0,
            "retention_reprise_audit_mois_actuelle": 60,
        },
    )
    assert st_ok == 200
    assert corps_ok["purge_audit_planifiee"] is True
    assert corps_ok["retention_audit_mois"] == 12

    # Trace de reprise (60 -> 24) avec purge planifiee active -> 409 sans actuelle, 200 avec audit=12 et reprise=60
    assert _put(app, "/rgpd/retention", {"retention_reprise_audit_mois": 24})[0] == 409
    st_rep, corps_rep = _put(
        app, "/rgpd/retention",
        {
            "retention_reprise_audit_mois": 24,
            "retention_audit_mois_actuelle": 12,
            "retention_reprise_audit_mois_actuelle": 60,
        },
    )
    assert st_rep == 200
    assert corps_rep["retention_reprise_audit_mois"] == 24

    # Desactivation de la purge planifiee dans le meme clic que la baisse (24 -> 12) -> 200 sans confirmation
    st_desact, corps_desact = _put(
        app, "/rgpd/retention", {"purge_audit_planifiee": False, "retention_reprise_audit_mois": 12},
    )
    assert st_desact == 200
    assert corps_desact["purge_audit_planifiee"] is False
    assert corps_desact["retention_reprise_audit_mois"] == 12


def test_rgpd_baisse_multi_champs_atomique_vm_audit_reprise(env):
    app = _app(env)
    assert _put(app, "/rgpd/retention", {
        "purge_audit_planifiee": True,
        "retention_vm_disparues_mois": 24,
        "retention_audit_mois": 24,
        "retention_audit_mois_actuelle": 0,
        "retention_reprise_audit_mois": 72,
        "retention_reprise_audit_mois_actuelle": 60,
    })[0] == 200

    # VM confirmee mais audit non confirme -> 409 et rien ecrit
    st_partiel, _ = _put(app, "/rgpd/retention", {
        "retention_vm_disparues_mois": 12,
        "retention_vm_disparues_mois_actuelle": 24,
        "retention_audit_mois": 12,
        "retention_reprise_audit_mois": 36,
    })
    assert st_partiel == 409
    with Session(env) as s:
        reg = rgpd_router.reglages(s)
        assert reg["retention_vm_disparues_mois"] == 24
        assert reg["retention_audit_mois"] == 24
        assert reg["retention_reprise_audit_mois"] == 72

    # Les 3 confirmes -> 200
    st_tous, corps = _put(app, "/rgpd/retention", {
        "retention_vm_disparues_mois": 12,
        "retention_vm_disparues_mois_actuelle": 24,
        "retention_audit_mois": 12,
        "retention_audit_mois_actuelle": 24,
        "retention_reprise_audit_mois": 36,
        "retention_reprise_audit_mois_actuelle": 72,
    })
    assert st_tous == 200
    assert corps["retention_vm_disparues_mois"] == 12
    assert corps["retention_audit_mois"] == 12
    assert corps["retention_reprise_audit_mois"] == 36


def test_reprise_audit_journal_illimite_sans_409_et_baisse_simultanee(env):
    app = _app(env)
    # Purge planifiee active, journal illimite (0) : la trace de reprise n'est jamais purgee
    assert _put(app, "/rgpd/retention", {"purge_audit_planifiee": True})[0] == 200

    # Journal 0 (inchange) + baisse reprise 60 -> 12 : pas de 409
    st_illimite, corps_illimite = _put(app, "/rgpd/retention", {"retention_reprise_audit_mois": 12})
    assert st_illimite == 200
    assert corps_illimite["retention_audit_mois"] == 0
    assert corps_illimite["retention_reprise_audit_mois"] == 12

    # Remonte reprise a 60 (hausse -> 200 sans confirmation)
    assert _put(app, "/rgpd/retention", {"retention_reprise_audit_mois": 60})[0] == 200

    # Journal 0 -> 12 + reprise 60 -> 12 au meme clic (purge active) : les deux exigent confirmation
    # 1) Aucune *_actuelle -> 409, rien ecrit
    st_rien, corps_rien = _put(app, "/rgpd/retention", {
        "retention_audit_mois": 12,
        "retention_reprise_audit_mois": 12,
    })
    assert st_rien == 409
    assert corps_rien.get("code") == "baisse_conservation_confirmation_requise"
    # 2) Seul audit confirme (reprise non confirmee) -> 409, rien ecrit
    st_audit_seul, corps_audit_seul = _put(app, "/rgpd/retention", {
        "retention_audit_mois": 12,
        "retention_audit_mois_actuelle": 0,
        "retention_reprise_audit_mois": 12,
    })
    assert st_audit_seul == 409
    assert corps_audit_seul.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        reg = rgpd_router.reglages(s)
        assert reg["retention_audit_mois"] == 0
        assert reg["retention_reprise_audit_mois"] == 60
    # 3) Les deux confirmes -> 200
    st_ok, corps_ok = _put(app, "/rgpd/retention", {
        "retention_audit_mois": 12,
        "retention_audit_mois_actuelle": 0,
        "retention_reprise_audit_mois": 12,
        "retention_reprise_audit_mois_actuelle": 60,
    })
    assert st_ok == 200
    assert corps_ok["retention_audit_mois"] == 12
    assert corps_ok["retention_reprise_audit_mois"] == 12


# ---- Regle unique : duree reellement appliquee par la purge planifiee ----

def test_regle_unique_activation_seule_et_scenarios_concurrents(env):
    app = _app(env)
    # Activation seule avec journal 0 (illimite) -> 200 direct sans confirmation
    st_zero, corps_zero = _put(app, "/rgpd/retention", {"purge_audit_planifiee": True})
    assert st_zero == 200
    assert corps_zero["purge_audit_planifiee"] is True

    # Desactivation de la purge -> 200 direct sans confirmation
    assert _put(app, "/rgpd/retention", {"purge_audit_planifiee": False})[0] == 200

    # Bloquant : A voit journal 0, purge inactive ; B passe journal a 6 (200 sans avertir) ;
    # A active la purge -> 409, rien ecrit ; confirmation avec valeurs actuelles (6, 60) -> 200.
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 6})[0] == 200
    st_act_409, corps_act_409 = _put(app, "/rgpd/retention", {"purge_audit_planifiee": True})
    assert st_act_409 == 409
    assert corps_act_409.get("code") == "baisse_conservation_confirmation_requise"
    with Session(env) as s:
        assert rgpd_router.reglages(s)["purge_audit_planifiee"] is False

    # Activation seule avec valeur changee entre-temps (audit_actuelle obsolete=0) -> 409
    st_obsolete, _ = _put(app, "/rgpd/retention", {
        "purge_audit_planifiee": True,
        "retention_audit_mois_actuelle": 0,
        "retention_reprise_audit_mois_actuelle": 60,
    })
    assert st_obsolete == 409

    # Activation seule avec seul audit_actuelle=6 (reprise appliquee passe aussi de None a 60) -> 409
    st_sans_reprise, _ = _put(app, "/rgpd/retention", {
        "purge_audit_planifiee": True,
        "retention_audit_mois_actuelle": 6,
    })
    assert st_sans_reprise == 409

    # Confirmation avec audit_actuelle=6 et reprise_actuelle=60 -> 200
    st_ok, corps_ok = _put(app, "/rgpd/retention", {
        "purge_audit_planifiee": True,
        "retention_audit_mois_actuelle": 6,
        "retention_reprise_audit_mois_actuelle": 60,
    })
    assert st_ok == 200
    assert corps_ok["purge_audit_planifiee"] is True

    # Allongement 6 -> 24 : 200 sans confirmation
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 24})[0] == 200

    # Journal 24 -> 12 avec reprise 60 : reprise appliquee reste max(12, 60) = 60,
    # donc seul retention_audit_mois_actuelle=24 est exige (pas reprise_actuelle)
    st_j_seul, corps_j_seul = _put(app, "/rgpd/retention", {
        "retention_audit_mois": 12,
        "retention_audit_mois_actuelle": 24,
    })
    assert st_j_seul == 200
    assert corps_j_seul["retention_audit_mois"] == 12

    # Passage a 0 : 200 sans confirmation
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 0})[0] == 200

    # Majeur : journal 0 -> 12 avec purge active fait passer reprise appliquee de None a 60 -> exige aussi reprise_actuelle
    assert _put(app, "/rgpd/retention", {
        "retention_audit_mois": 12,
        "retention_audit_mois_actuelle": 0,
    })[0] == 409
    assert _put(app, "/rgpd/retention", {
        "retention_audit_mois": 12,
        "retention_audit_mois_actuelle": 0,
        "retention_reprise_audit_mois_actuelle": 60,
    })[0] == 200

    # Reprise 60 -> 12 avec journal 24 : exige audit_actuelle=24 ET reprise_actuelle=60
    assert _put(app, "/rgpd/retention", {"retention_audit_mois": 24})[0] == 200
    assert _put(app, "/rgpd/retention", {
        "retention_reprise_audit_mois": 12,
        "retention_reprise_audit_mois_actuelle": 60,
    })[0] == 409
    assert _put(app, "/rgpd/retention", {
        "retention_reprise_audit_mois": 12,
        "retention_audit_mois_actuelle": 24,
        "retention_reprise_audit_mois_actuelle": 60,
    })[0] == 200


def test_regle_unique_combinatoire_256_serveur(env):
    from app import purge

    app = _app(env)
    combinaisons = 0
    for p_av in (False, True):
        for p_ap in (False, True):
            for j_av in (0, 6, 12, 24):
                for j_ap in (0, 6, 12, 24):
                    for r_av in (12, 60):
                        for r_ap in (12, 60):
                            combinaisons += 1
                            with Session(env) as s:
                                appsettings.put(s, purge.AUDIT_RETENTION_KEY, str(j_av))
                                appsettings.put(s, purge.REPRISE_RETENTION_KEY, str(r_av))
                                purge.regler_planification(s, p_av)
                                s.commit()

                            eff_av = purge.durees_purge_audit_appliquees(p_av, j_av, r_av)
                            eff_ap = purge.durees_purge_audit_appliquees(p_ap, j_ap, r_ap)
                            b_j = purge.est_baisse_duree_appliquee(eff_av[0], eff_ap[0])
                            b_r = purge.est_baisse_duree_appliquee(eff_av[1], eff_ap[1])

                            corps = {
                                "purge_audit_planifiee": p_ap,
                                "retention_audit_mois": j_ap,
                                "retention_reprise_audit_mois": r_ap,
                            }
                            st_brut, _ = _put(app, "/rgpd/retention", corps)
                            if not b_j and not b_r:
                                assert st_brut == 200, (p_av, p_ap, j_av, j_ap, r_av, r_ap)
                            else:
                                assert st_brut == 409, (p_av, p_ap, j_av, j_ap, r_av, r_ap)
                                if b_r:
                                    # Sans reprise_actuelle -> toujours 409
                                    st_partiel, _ = _put(app, "/rgpd/retention", {
                                        **corps,
                                        "retention_audit_mois_actuelle": j_av,
                                    })
                                    assert st_partiel == 409, (p_av, p_ap, j_av, j_ap, r_av, r_ap)
                                    # Sans audit_actuelle -> toujours 409
                                    st_partiel2, _ = _put(app, "/rgpd/retention", {
                                        **corps,
                                        "retention_reprise_audit_mois_actuelle": r_av,
                                    })
                                    assert st_partiel2 == 409, (p_av, p_ap, j_av, j_ap, r_av, r_ap)
                                    st_ok, _ = _put(app, "/rgpd/retention", {
                                        **corps,
                                        "retention_audit_mois_actuelle": j_av,
                                        "retention_reprise_audit_mois_actuelle": r_av,
                                    })
                                    assert st_ok == 200, (p_av, p_ap, j_av, j_ap, r_av, r_ap)
                                else:
                                    # Seul journal baisse : audit_actuelle suffit
                                    st_ok, _ = _put(app, "/rgpd/retention", {
                                        **corps,
                                        "retention_audit_mois_actuelle": j_av,
                                    })
                                    assert st_ok == 200, (p_av, p_ap, j_av, j_ap, r_av, r_ap)
    assert combinaisons == 256
