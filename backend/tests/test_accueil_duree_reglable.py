# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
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

"""Lot 7 : la duree des sortis recents du tableau de bord est reglable (global), bornee et auditee."""
from contextlib import contextmanager
from datetime import date, timedelta
import asyncio
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import FastAPI
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import appsettings, audit, parametrage_service, accueil_service
from app.accueil_service import (
    JOURS_SORTIS_RECENTS,
    JOURS_SORTIS_RECENTS_KEY,
    JOURS_SORTIS_RECENTS_MAX,
    JOURS_SORTIS_RECENTS_MIN,
    lire_jours_sortis_recents,
    tableau_de_bord_accueil,
)
from app.auth import get_current_account
from app.db import get_session
from app.models import Account, AuditLog, EmployeeStatus, Entite, Role, Setting, User
from app.routers import parametres as parametres_router
from app.scope import GLOBAL


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _sqlite_translate(dbapi_conn, _rec):
        dbapi_conn.create_function(
            "translate",
            3,
            lambda s, src, dst: None if s is None else s.translate(str.maketrans(src, dst)),
        )

    SQLModel.metadata.create_all(eng)
    return eng


@pytest.fixture
def session(engine_memoire):
    with Session(engine_memoire) as s:
        yield s


@pytest.fixture
def donnees(session):
    ent = Entite(code="ENT-DUREE", nom="Filiale Duree")
    session.add(ent)
    session.flush()
    jour = date(2026, 12, 20)
    session.add_all([
        User(nom="Vingt", prenom="Alice", matricule="M-20", entite_id=ent.id,
             statut=EmployeeStatus.sorti, date_sortie=jour - timedelta(days=20)),
        User(nom="Quarante", prenom="Bob", matricule="M-40", entite_id=ent.id,
             statut=EmployeeStatus.sorti, date_sortie=jour - timedelta(days=40)),
        User(nom="QuatreVingt", prenom="Claire", matricule="M-80", entite_id=ent.id,
             statut=EmployeeStatus.sorti, date_sortie=jour - timedelta(days=80)),
        User(nom="Cent", prenom="Denis", matricule="M-100", entite_id=ent.id,
             statut=EmployeeStatus.sorti, date_sortie=jour - timedelta(days=100)),
    ])
    session.commit()
    return jour


def test_sans_reglage_la_duree_est_90_et_la_liste_suit_90_jours(session, donnees):
    assert lire_jours_sortis_recents(session) == JOURS_SORTIS_RECENTS == 90
    res = tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value, aujourd_hui=donnees)
    assert res["departs"]["jours_sortis_recents"] == 90
    assert [u["matricule"] for u in res["departs"]["sortis_recents"]] == ["M-20", "M-40", "M-80"]
    assert res["departs"]["sortis_recents_total"] == 3


def test_reglage_30_jours_borne_la_liste_et_reste_dans_la_reponse(session, donnees):
    appsettings.put(session, JOURS_SORTIS_RECENTS_KEY, "30")
    session.commit()
    res = tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value, aujourd_hui=donnees)
    assert res["departs"]["jours_sortis_recents"] == 30
    assert [u["matricule"] for u in res["departs"]["sortis_recents"]] == ["M-20"]
    assert res["departs"]["sortis_recents_total"] == 1


def test_bornes_et_valeur_illisible_en_base_retombent_sur_90_sans_500(session):
    for valeur in ("\u00b2", "beaucoup", "9" * 5000, str(10 ** 100), "0", "-5", "6", "366", ""):
        appsettings.put(session, JOURS_SORTIS_RECENTS_KEY, valeur)
        session.commit()
        assert lire_jours_sortis_recents(session) == 90, valeur[:20]
    for valeur in ("7", "365"):
        appsettings.put(session, JOURS_SORTIS_RECENTS_KEY, valeur)
        session.commit()
        assert lire_jours_sortis_recents(session) == int(valeur)


def test_vue_et_enregistrement_du_reglage(session):
    assert parametrage_service.reglage_accueil(session) == {
        "jours_sortis_recents": 90, "min": JOURS_SORTIS_RECENTS_MIN,
        "max": JOURS_SORTIS_RECENTS_MAX, "defaut": JOURS_SORTIS_RECENTS,
    }
    resultat = parametrage_service.enregistrer_jours_sortis_recents(session, 30, profil="informatique")
    session.commit()
    assert resultat["jours_sortis_recents"] == 30
    assert resultat["diffs"] == "jours_sortis_recents : 90 -> 30"
    assert appsettings.get(session, JOURS_SORTIS_RECENTS_KEY) == "30"


@pytest.mark.parametrize("valeur", [6, 366, 0, -1])
def test_enregistrement_hors_bornes_refuse_422_sans_ecriture(session, valeur):
    with pytest.raises(Exception) as exc:
        parametrage_service.enregistrer_jours_sortis_recents(session, valeur, profil="informatique")
    assert getattr(exc.value, "status_code", None) == 422
    assert "7 \u00e0 365 jours" in exc.value.detail
    assert session.get(Setting, JOURS_SORTIS_RECENTS_KEY) is None


def test_enregistrement_refuse_hors_profil_ou_portee(session):
    for profil, portee in (("rh", True), ("lecture", True), ("informatique", False)):
        with pytest.raises(Exception) as exc:
            parametrage_service.enregistrer_jours_sortis_recents(
                session, 30, profil=profil, portee_globale=portee
            )
        assert getattr(exc.value, "status_code", None) == 403
    assert session.get(Setting, JOURS_SORTIS_RECENTS_KEY) is None


def _appeler_asgi(app, path, method="GET", corps=None):
    """Appel ASGI minimal, sans TestClient."""
    charge = b"" if corps is None else json.dumps(corps).encode("utf-8")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path,
        "raw_path": path.encode("ascii"), "query_string": b"",
        "headers": [(b"content-type", b"application/json")] if corps is not None else [],
        "server": ("testserver", 80), "client": ("127.0.0.1", 12345),
    }
    statut = 0
    morceaux = []

    async def receive():
        return {"type": "http.request", "body": charge, "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, b"".join(morceaux)


@contextmanager
def _client(session, role):
    app = FastAPI()
    app.include_router(parametres_router.router)
    compte = Account(username="info.test", role=role, hashed_password="x")
    app.dependency_overrides[get_current_account] = lambda: compte
    app.dependency_overrides[get_session] = lambda: session
    yield app
    app.dependency_overrides.clear()


def test_route_accueil_get_et_put_auditee(session):
    with _client(session, Role.informatique) as app:
        statut, corps = _appeler_asgi(app, "/parametres/accueil")
        assert statut == 200
        assert json.loads(corps)["jours_sortis_recents"] == 90

        statut, corps = _appeler_asgi(app, "/parametres/accueil", "PUT", {"jours_sortis_recents": 30})
        assert statut == 200
        assert json.loads(corps)["jours_sortis_recents"] == 30
        assert appsettings.get(session, JOURS_SORTIS_RECENTS_KEY) == "30"
        traces = session.exec(select(AuditLog)).all()
        assert any(
            t.action == "parametrage" and t.target == "parametres/accueil"
            and t.detail == "jours_sortis_recents : 90 -> 30" and t.actor == "info.test"
            for t in traces
        )

        statut, _ = _appeler_asgi(app, "/parametres/accueil", "PUT", {"jours_sortis_recents": 30})
        assert statut == 200
        assert len(session.exec(select(AuditLog)).all()) == len(traces)


@pytest.mark.parametrize("valeur", [6, 366, "30", None, 90.5, True])
def test_route_put_valeur_invalide_422_et_rien_ecrit(session, valeur):
    with _client(session, Role.informatique) as app:
        avant = len(session.exec(select(AuditLog)).all())
        statut, _ = _appeler_asgi(app, "/parametres/accueil", "PUT", {"jours_sortis_recents": valeur})
        assert statut == 422
        assert session.get(Setting, JOURS_SORTIS_RECENTS_KEY) is None
        assert len(session.exec(select(AuditLog)).all()) == avant


def test_route_get_et_put_refuse_sans_droit_informatique(session):
    with _client(session, Role.rh) as app:
        statut, _ = _appeler_asgi(app, "/parametres/accueil")
        assert statut == 403
        statut, _ = _appeler_asgi(app, "/parametres/accueil", "PUT", {"jours_sortis_recents": 30})
        assert statut == 403
        assert session.get(Setting, JOURS_SORTIS_RECENTS_KEY) is None
