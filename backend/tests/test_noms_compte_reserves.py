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

"""Refus des noms de compte reserves aux acteurs techniques du journal (local, LDAP, SSO)."""
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlmodel import SQLModel, Session, select

from app import ldap_auth, sso
from app.models import Account, Role, User
from app.routers import auth as auth_router
from app.routers import sso as sso_router

NOMS_RESERVES = ("anonyme", "api", "systeme", "jeton-invalide")


@pytest.fixture
def session_memoire():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.mark.parametrize("nom", ["anonyme", "api", "systeme", "jeton-invalide", "Anonyme", " SYSTEME "])
def test_creation_locale_refuse_nom_reserve(nom):
    with pytest.raises(ValidationError):
        auth_router.AccountCreate(username=nom, role=Role.informatique)


def test_creation_locale_accepte_nom_normal():
    c = auth_router.AccountCreate(username="jean.dupont", role=Role.informatique)
    assert c.username == "jean.dupont"


@pytest.mark.parametrize("nom", NOMS_RESERVES)
def test_ldap_refuse_provisionnement_nom_reserve(session_memoire, nom):
    user = User(matricule="ZZ-TEST-1", nom="Dupont", prenom="Jean", email=nom, statut="actif")
    session_memoire.add(user)
    session_memoire.commit()
    session_memoire.refresh(user)

    ident = ldap_auth.LdapIdentity(
        external_uid="uid-test-1",
        sam=nom,
        upn=nom,
        email=nom,
        display_name="Jean Dupont",
        attribut="mail",
    )
    res = ldap_auth.resolve_ldap_account(session_memoire, ident)
    assert res is None
    assert session_memoire.exec(select(Account)).all() == []


@pytest.mark.parametrize("nom", NOMS_RESERVES)
def test_sso_refuse_provisionnement_nom_reserve(session_memoire, nom):
    cfg = {"creation_auto": True}
    claims = {"oid": "oid-test-1", "preferred_username": nom, "name": "Test"}
    with pytest.raises(sso.SsoError):
        sso_router._resolve_account(session_memoire, claims, Role.informatique, cfg)
    assert session_memoire.exec(select(Account)).all() == []


@pytest.mark.parametrize("nom", NOMS_RESERVES)
def test_sso_demandeur_refuse_provisionnement_nom_reserve(session_memoire, nom):
    user = User(matricule="ZZ-TEST-2", nom="Martin", prenom="Paul", email=nom, statut="actif")
    session_memoire.add(user)
    session_memoire.commit()
    claims = {"oid": "oid-test-2", "preferred_username": nom, "email": nom}
    with pytest.raises(sso.SsoError):
        sso_router._resolve_demandeur_account(session_memoire, claims)
    assert session_memoire.exec(select(Account)).all() == []
