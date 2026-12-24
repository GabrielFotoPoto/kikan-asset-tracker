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

"""Avertissement a l'informatique : comptes a role encore actifs dont l'adresse est celle d'une fiche en depart ou sortie.
Calcule a l'affichage, aucune ecriture. Donnees fictives."""
import inspect
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import depart_comptes
from app.docname import jour_local
from app.models import Account, EmployeeStatus, Role, User
from app.routers import lifecycle
from app.scope import Scope

ADRESSE = "zz.depart@exemple.test"
ROUTE = "/lifecycle/comptes-a-desactiver"
AUJOURD_HUI = jour_local()
DEMAIN = AUJOURD_HUI + timedelta(days=1)


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as s:
        yield s


def ajouter(session, objet):
    session.add(objet)
    session.commit()
    session.refresh(objet)
    return objet


def compte(session, nom, role=Role.informatique, **champs):
    champs.setdefault("email", ADRESSE)
    return ajouter(session, Account(username=nom, role=role, hashed_password="x", **champs))


def fiche(session, matricule="ZZ-TEST-1", email=ADRESSE, statut=EmployeeStatus.en_depart, date_sortie=DEMAIN):
    return ajouter(session, User(nom="Essai", prenom="Depart", matricule=matricule, email=email, statut=statut,
                                 date_sortie=date_sortie))


def lire(session, role, portee=None):
    """La route telle que FastAPI l'appelle : ses gardes, puis sa fonction."""
    route = next(r for r in lifecycle.router.routes if r.path == ROUTE)
    qui = Account(id=9999, username="zz-vu-par", role=role)
    for garde in route.dependencies:
        attendus = inspect.signature(garde.dependency).parameters
        garde.dependency(**({"request": SimpleNamespace(method="GET")} if "request" in attendus else {}), account=qui)
    return jsonable_encoder(route.endpoint(session=session, scope=portee or Scope(globale=True, ids=set())))


def vus(session):
    return lire(session, Role.informatique)


@pytest.mark.parametrize("statut, date_sortie, niveau", [
    (EmployeeStatus.en_depart, DEMAIN, "information"),
    (EmployeeStatus.en_depart, AUJOURD_HUI, "avertissement"),
    (EmployeeStatus.en_depart, AUJOURD_HUI - timedelta(days=1), "avertissement"),
    (EmployeeStatus.en_depart, None, "avertissement"),
    (EmployeeStatus.sorti, DEMAIN, "avertissement"),
])
def test_niveau(session, monkeypatch, statut, date_sortie, niveau):
    # AUJOURD_HUI date de l'import : la suite peut passer minuit (Paris) avant cet essai.
    monkeypatch.setattr(depart_comptes, "jour_local", lambda: AUJOURD_HUI)
    c = compte(session, "zz-cible")
    u = fiche(session, statut=statut, date_sortie=date_sortie)
    assert vus(session) == [{"compte_id": c.id, "username": "zz-cible", "role": "informatique", "user_id": u.id,
                             "prenom": "Depart", "nom": "Essai", "niveau": niveau,
                             "date_sortie": date_sortie.isoformat() if date_sortie else None}]


@pytest.mark.parametrize("champs", [
    {"email": ADRESSE.upper(), "role": Role.rh},
    {"email": None, "sso_upn": ADRESSE.upper(), "role": Role.lecture, "source_auth": "sso"},
])
def test_adresse_ou_upn_sans_casse(session, champs):
    compte(session, "zz-cible", **champs)
    fiche(session, email=f" {ADRESSE} ")
    assert [ligne["username"] for ligne in vus(session)] == ["zz-cible"]


def test_ignores(session):
    compte(session, "zz-inactif", actif=False)
    compte(session, "zz-portail", role=Role.demandeur)
    compte(session, "zz-autre", email="zz.autre@exemple.test")
    compte(session, "zz-sans", email=None)
    fiche(session)
    fiche(session, "ZZ-TEST-2", None)
    fiche(session, "ZZ-TEST-3", "zz.actif@exemple.test", statut=EmployeeStatus.actif, date_sortie=None)
    compte(session, "zz-reste", email="zz.actif@exemple.test")
    assert vus(session) == []


def test_disparait_a_la_desactivation_sans_rien_ecrire(session):
    c = compte(session, "zz-cible")
    fiche(session)
    assert len(vus(session)) == 1
    assert not session.new and not session.dirty
    c.actif = False
    ajouter(session, c)
    assert vus(session) == []


def test_avertissements_d_abord(session):
    compte(session, "zz-plus-tard", email="zz.tard@exemple.test")
    compte(session, "zz-maintenant")
    fiche(session, "ZZ-TEST-2", "zz.tard@exemple.test")
    fiche(session, statut=EmployeeStatus.sorti, date_sortie=AUJOURD_HUI)
    assert [ligne["username"] for ligne in vus(session)] == ["zz-maintenant", "zz-plus-tard"]


@pytest.mark.parametrize("role", [Role.rh, Role.lecture, Role.demandeur])
def test_reserve_a_l_informatique(session, role):
    compte(session, "zz-cible")
    fiche(session)
    with pytest.raises(HTTPException) as refus:
        lire(session, role)
    assert refus.value.status_code == 403


def test_fiches_hors_portee_ecartees(session):
    """L'informatique est toujours de portee globale ; la route applique neanmoins la portee recue."""
    compte(session, "zz-cible")
    fiche(session)
    assert lire(session, Role.informatique, Scope(globale=False, ids={999})) == []
