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

"""Tests unitaires de GET /accueil/compteurs : comptages SQL, parite avec /stats et /renouvellements, portee et roles."""
from contextlib import contextmanager
from datetime import date, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app.accueil_service import compter_besoins, compter_mouvements, compter_retard, compteurs_accueil
from app.auth import require_roles_or_404
from app.docname import jour_local
from app.models import Account, Asset, AssetStatus, Besoin, EmployeeStatus, Entite, Role, User
from app.routers import accueil as accueil_router, renouvellements as renouvellements_router, stats as stats_router
from app.scope import GLOBAL, Scope, expand_scope


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    return eng


@contextmanager
def capturer_sql(eng):
    requetes = []

    def avant(_conn, _cursor, statement, _params, _ctx, _many):
        requetes.append(" ".join(statement.split()))

    event.listen(eng, "before_cursor_execute", avant)
    try:
        yield requetes
    finally:
        event.remove(eng, "before_cursor_execute", avant)


def _peupler(session: Session, aujourd_hui: date) -> dict[str, int]:
    ea = Entite(code="ENT-A", nom="Filiale A")
    ea1 = Entite(code="ENT-A1", nom="Site A1", code_parent="ENT-A")
    eb = Entite(code="ENT-B", nom="Filiale B")
    session.add_all([ea, ea1, eb])
    session.flush()

    ua = User(nom="Dupont", prenom="Alice", matricule="M-A", entite_id=ea.id, statut=EmployeeStatus.actif)
    ua_prev = User(nom="PrevuA", prenom="Anne", matricule="M-A-P", entite_id=ea.id, statut=EmployeeStatus.prevu)
    ua1 = User(nom="Martin", prenom="Bruno", matricule="M-A1", entite_id=ea1.id, statut=EmployeeStatus.en_depart)
    ub = User(nom="Durand", prenom="Claire", matricule="M-B", entite_id=eb.id, statut=EmployeeStatus.prevu)
    ub_dep = User(nom="DepartB", prenom="Benoit", matricule="M-B-D", entite_id=eb.id, statut=EmployeeStatus.en_depart)
    ub_sorti = User(nom="SortiB", prenom="Bastien", matricule="M-B-S", entite_id=eb.id, statut=EmployeeStatus.sorti)
    un = User(nom="SansEntite", prenom="Denis", matricule="M-N", entite_id=None, statut=EmployeeStatus.en_depart)
    session.add_all([ua, ua_prev, ua1, ub, ub_dep, ub_sorti, un])
    session.flush()

    # Besoins : seuls demande et en_preparation comptent (pas satisfait ni annule).
    session.add_all([
        Besoin(user_id=ua.id, type="PC", statut="demande"),
        Besoin(user_id=ua.id, type="Ecran", statut="satisfait"),
        Besoin(user_id=ua.id, type="Clavier", statut="annule"),
        Besoin(user_id=ua1.id, type="PC", statut="en_preparation"),
        Besoin(user_id=ub.id, type="PC", statut="demande"),
        Besoin(user_id=ub.id, type="Telephone", statut="en_preparation"),
        Besoin(user_id=un.id, type="PC", statut="demande"),
    ])

    hier = aujourd_hui - timedelta(days=1)
    vieux = aujourd_hui - timedelta(days=40)
    demain = aujourd_hui + timedelta(days=1)

    # Materiels : seuls stock et affecte avec echeance < aujourd_hui comptent en retard.
    session.add_all([
        Asset(marque="M", statut=AssetStatus.stock, entite_id=ea.id, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.affecte, entite_id=ea.id, echeance_renouvellement=aujourd_hui),
        Asset(marque="M", statut=AssetStatus.affecte, entite_id=ea.id, echeance_renouvellement=demain),
        Asset(marque="M", statut=AssetStatus.rendu, entite_id=ea.id, echeance_renouvellement=vieux),
        Asset(marque="M", statut=AssetStatus.reforme, entite_id=ea.id, echeance_renouvellement=vieux),
        Asset(marque="M", statut=AssetStatus.non_restitue, entite_id=ea.id, echeance_renouvellement=vieux),
        Asset(marque="M", statut=AssetStatus.stock, entite_id=ea.id, echeance_renouvellement=None),
        Asset(marque="M", statut=AssetStatus.affecte, entite_id=ea1.id, echeance_renouvellement=vieux),
        Asset(marque="M", statut=AssetStatus.stock, entite_id=eb.id, echeance_renouvellement=vieux),
        Asset(marque="M", statut=AssetStatus.affecte, entite_id=eb.id, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.stock, entite_id=None, echeance_renouvellement=vieux),
    ])
    session.commit()
    return {"ea": ea.id, "ea1": ea1.id, "eb": eb.id}


def test_parite_avec_stats_et_renouvellements_par_portee(engine_memoire):
    aujourd_hui = jour_local()
    with Session(engine_memoire) as session:
        ids = _peupler(session, aujourd_hui)
        portees = {
            "global": GLOBAL,
            "entite_a": expand_scope(session, {ids["ea"]}),
            "entite_b": expand_scope(session, {ids["eb"]}),
            "vide": Scope(False),
        }
        attendus = {
            # (besoins, retard, arrivees, departs)
            "global": (5, 5, 2, 3),    # A+A1+B+N
            "entite_a": (2, 2, 1, 1),  # A + sous-entite A1 seulement
            "entite_b": (2, 2, 1, 1),  # B seulement
            "vide": (0, 0, 0, 0),
        }
        for nom, scope in portees.items():
            ancien_besoins = stats_router.calculer(session, scope)["besoins_a_traiter"]
            ancien_retard = renouvellements_router.lire_renouvellements(
                session, scope, horizon_mois=0, entite_id=None, avec_historique=False
            )["totaux"]["en_retard"]
            nb_besoins = compter_besoins(session, scope)
            nb_retard = compter_retard(session, scope, aujourd_hui)
            nb_arrivees, nb_departs = compter_mouvements(session, scope)
            assert (nb_besoins, nb_retard, nb_arrivees, nb_departs) == attendus[nom], nom
            assert nb_besoins == ancien_besoins, nom
            assert nb_retard == ancien_retard, nom


def test_roles_payload_et_sql_count_uniquement(engine_memoire):
    aujourd_hui = jour_local()
    with Session(engine_memoire) as session:
        ids = _peupler(session, aujourd_hui)
        scope_a = expand_scope(session, {ids["ea"]})

        with capturer_sql(engine_memoire) as sql_it:
            res_it = compteurs_accueil(session, GLOBAL, Role.informatique.value, aujourd_hui=aujourd_hui)
        assert res_it == {"besoins": 5, "retard": 5, "arrivees": 2, "departs": 3}
        # 3 COUNT des badges, puis veille CERT-FR (1 COUNT + 1 reglage) et fuites fournisseurs (1 COUNT).
        assert len(sql_it) == 6
        assert sum("count(" in q.lower() for q in sql_it) == 5

        with capturer_sql(engine_memoire) as sql_lec:
            res_lec = compteurs_accueil(session, scope_a, Role.lecture.value, aujourd_hui=aujourd_hui)
        assert res_lec == {"besoins": 2}
        assert "retard" not in res_lec
        assert "arrivees" not in res_lec
        assert "departs" not in res_lec
        assert len(sql_lec) == 1
        assert "count(" in sql_lec[0].lower()

        with capturer_sql(engine_memoire) as sql_rh:
            res_rh = compteurs_accueil(session, scope_a, Role.rh.value, aujourd_hui=aujourd_hui)
        assert res_rh == {"arrivees": 1, "departs": 1}
        assert "besoins" not in res_rh
        assert "retard" not in res_rh
        assert len(sql_rh) == 1
        assert "count(" in sql_rh[0].lower()


def test_garde_role_refuse_autre_role_en_404():
    garde = require_roles_or_404(*accueil_router.ROLES_ACCUEIL)
    for role_ok in (Role.informatique, Role.rh, Role.lecture):
        acc = Account(username="u_" + role_ok.value, role=role_ok, hashed_password="x")
        assert garde(acc) is acc

    acc_autre = Account(username="u_autre", role=Role.demandeur, hashed_password="x")
    with pytest.raises(HTTPException) as exc:
        garde(acc_autre)
    assert exc.value.status_code == 404
