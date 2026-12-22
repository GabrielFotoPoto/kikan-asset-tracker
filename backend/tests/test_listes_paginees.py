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

"""Tests unitaires : listes Renouvellements, Previsions et Statistiques (contenu, ordre, portee, nombre de requetes)."""
import os
import secrets
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app.docname import jour_local
from app.models import Asset, AssetStatus, Assignment, AssignmentAsset, EcheanceReport, Entite, User
from app.routers import previsions, renouvellements, stats
from app.scope import GLOBAL, Scope


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    return eng


@contextmanager
def capturer_sql(eng):
    requetes = []

    def avant(_conn, _cursor, statement, _params, _ctx, _many):
        requetes.append(statement)

    event.listen(eng, "before_cursor_execute", avant)
    try:
        yield requetes
    finally:
        event.remove(eng, "before_cursor_execute", avant)


def _peupler(eng, nombre: int) -> tuple[int, int]:
    """Deux entites ; `nombre` materiels affectes chacun a un salarie different, avec un report."""
    with Session(eng) as s:
        e1, e2 = Entite(code="ZZ-E1", nom="Entite Une"), Entite(code="ZZ-E2", nom="Entite Deux")
        s.add_all([e1, e2])
        s.flush()
        for i in range(nombre):
            entite = e1 if i % 2 == 0 else e2
            u = User(nom=f"Nom{i}", prenom="Demo", matricule=f"ZZ-TEST-{i}", entite_id=entite.id, service="IT")
            a = Asset(identifiant_interne=f"ZZ-TEST-{i}", type="PC", marque="Demo", modele="M1", statut=AssetStatus.affecte,
                      entite_id=entite.id, echeance_renouvellement=jour_local() - timedelta(days=nombre - i))
            s.add_all([u, a])
            s.flush()
            aff = Assignment(user_id=u.id)
            s.add(aff)
            s.flush()
            s.add(AssignmentAsset(assignment_id=aff.id, asset_id=a.id))
            s.add(EcheanceReport(asset_id=a.id, ancienne=None, nouvelle=a.echeance_renouvellement, par="admin", motif="ancien"))
            s.add(EcheanceReport(asset_id=a.id, ancienne=None, nouvelle=a.echeance_renouvellement, par="admin", motif="dernier"))
        # Hors liste : rendu, sans echeance, echeance au-dela de l'horizon.
        s.add(Asset(identifiant_interne="ZZ-TEST-RENDU", statut=AssetStatus.rendu, entite_id=e1.id,
                    echeance_renouvellement=jour_local()))
        s.add(Asset(identifiant_interne="ZZ-TEST-SANS", statut=AssetStatus.stock, entite_id=e1.id))
        s.add(Asset(identifiant_interne="ZZ-TEST-LOIN", statut=AssetStatus.stock, entite_id=e1.id,
                    echeance_renouvellement=jour_local() + timedelta(days=900)))
        s.commit()
        return e1.id, e2.id


LECTURES = {
    "renouvellements": lambda s: renouvellements.lire_renouvellements(s, GLOBAL, 3, None),
    "previsions": lambda s: previsions.calculer(s, GLOBAL),
    "stats": lambda s: stats.calculer(s, GLOBAL, du=date(2020, 1, 1), au=date(2030, 1, 1)),
}


@pytest.mark.parametrize("liste", sorted(LECTURES))
def test_nombre_de_requetes_independant_du_nombre_de_lignes(liste):
    comptes = []
    for nombre in (3, 30):
        eng = create_engine("sqlite:///:memory:")
        SQLModel.metadata.create_all(eng)
        _peupler(eng, nombre)
        with Session(eng) as s, capturer_sql(eng) as requetes:
            LECTURES[liste](s)
        comptes.append(len(requetes))
    assert comptes[0] == comptes[1], comptes


def test_renouvellements_contenu_ordre_totaux(engine_memoire):
    _peupler(engine_memoire, 4)
    with Session(engine_memoire) as s:
        r = renouvellements.lire_renouvellements(s, GLOBAL, 3, None)
    assert [i["identifiant_interne"] for i in r["items"]] == [f"ZZ-TEST-{i}" for i in range(4)]
    assert sum(r["totaux"].values()) == 4
    premier = r["items"][0]
    assert premier["statut"] == "affecte" and premier["entite"] == "Entite Une" and premier["jours"] == -4
    assert premier["detenteur"]["nom"] == "Demo Nom0"
    assert premier["dernier_report"]["motif"] == "dernier" and premier["dernier_report"]["par"] == "admin"


@pytest.mark.parametrize("liste", sorted(LECTURES))
def test_portee_limitee_a_une_entite(engine_memoire, liste):
    e1, _ = _peupler(engine_memoire, 4)
    scope = Scope(False, frozenset({e1}))
    with Session(engine_memoire) as s:
        if liste == "renouvellements":
            items = renouvellements.lire_renouvellements(s, scope, 3, None)["items"]
        elif liste == "previsions":
            items = previsions.calculer(s, scope, du=jour_local() - timedelta(days=30), au=jour_local() + timedelta(days=1000))["items"]
        else:
            items = stats.calculer(s, scope, du=jour_local() - timedelta(days=30), au=jour_local() + timedelta(days=1000))["renouvellements"]["items"]
    assert items and {i["identifiant_interne"] for i in items} <= {"ZZ-TEST-0", "ZZ-TEST-2", "ZZ-TEST-LOIN"}
