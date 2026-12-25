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

"""Perimetre de POST /policies et POST /policies/{policy_id}/archiver :
- charte globale : portee globale requise, sinon 403 ;
- charte ou entite hors perimetre (y compris une entite parente en lecture) : 404 identique a un inexistant.

Sans base de donnees ni stockage reel : session SQL, normalisation et filestore sont factices.
Donnees fictives uniquement. ASCII uniquement.
"""
import io
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException, UploadFile  # noqa: E402

from app.models import Entite, Policy  # noqa: E402
from app.routers import policies as route_policies  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402

ENTITE_PARENT = 1
ENTITE_A = 2
ENTITE_B = 3

LIMITE_A = Scope(False, frozenset({ENTITE_A}), frozenset({ENTITE_PARENT}))
VIDE = Scope(False)

COMPTE_IT = SimpleNamespace(username="sec_pol_it")


def _charte(ident, entite_id, statut="active"):
    return SimpleNamespace(
        id=ident,
        titre=f"ZZ Charte {ident}",
        version=1,
        statut=statut,
        entite_id=entite_id,
        format_source="markdown",
        source_nom="charte.md",
        nb_pages=1,
        sha256="a" * 64,
        source_sha256="b" * 64,
        fichier_ref=f"chartes/{ident}/charte.pdf",
        source_ref=f"chartes/{ident}/origine.md",
        depose_par="sec_pol_it",
        depose_le=None,
        date_version=None,
    )


class _ExecResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class SessionFactice:
    def __init__(self):
        self.entites = {
            ENTITE_PARENT: SimpleNamespace(id=ENTITE_PARENT, code="ZZ-P", nom="ZZ Parent"),
            ENTITE_A: SimpleNamespace(id=ENTITE_A, code="ZZ-A", nom="ZZ Filiale A"),
            ENTITE_B: SimpleNamespace(id=ENTITE_B, code="ZZ-B", nom="ZZ Filiale B"),
        }
        self.policies = {
            10: _charte(10, None),
            11: _charte(11, ENTITE_A),
            12: _charte(12, ENTITE_B),
            13: _charte(13, ENTITE_PARENT),
            14: _charte(14, ENTITE_B, statut="archivee"),
        }
        self.committed = False
        self.next_id = 100

    def get(self, modele, ident, with_for_update=None):
        if modele is Entite:
            return self.entites.get(ident)
        if modele is Policy:
            return self.policies.get(ident)
        return None

    def exec(self, _stmt):
        return _ExecResult([])

    def add(self, obj):
        if isinstance(obj, Policy) and obj.id is None:
            self.next_id += 1
            obj.id = self.next_id
            self.policies[obj.id] = obj

    def flush(self):
        return None

    def commit(self):
        self.committed = True

    def rollback(self):
        self.committed = False

    def refresh(self, _obj):
        return None


def _fichier_md():
    return UploadFile(filename="charte.md", file=io.BytesIO(b"# Charte ZZ\n\nContenu fictif.\n"))


def _dependances(route):
    noms, pile = [], list(route.dependant.dependencies)
    while pile:
        dep = pile.pop()
        noms.append(getattr(dep.call, "__name__", ""))
        pile.extend(dep.dependencies)
    return noms


def test_toutes_les_routes_policies_declarent_scope_dep():
    routes = [r for r in route_policies.router.routes if hasattr(r, "dependant")]
    assert len(routes) >= 7
    sans_portee = [r.path for r in routes if "scope_dep" not in _dependances(r)]
    assert sans_portee == []


@pytest.mark.parametrize("scope", [LIMITE_A, VIDE])
def test_depot_charte_globale_refuse_sans_portee_globale(scope):
    session = SessionFactice()
    with pytest.raises(HTTPException) as exc:
        route_policies.upload_policy(
            file=_fichier_md(),
            titre="ZZ Globale",
            entite_id=None,
            session=session,
            account=COMPTE_IT,
            scope=scope,
        )
    assert exc.value.status_code == 403
    assert not session.committed


@pytest.mark.parametrize("entite_id", [ENTITE_B, ENTITE_PARENT])
def test_depot_entite_hors_perimetre_renvoie_404_identique_a_inexistant(entite_id):
    session = SessionFactice()
    with pytest.raises(HTTPException) as hors:
        route_policies.upload_policy(
            file=_fichier_md(),
            titre="ZZ Hors perimetre",
            entite_id=entite_id,
            session=session,
            account=COMPTE_IT,
            scope=LIMITE_A,
        )
    with pytest.raises(HTTPException) as inexistant:
        route_policies.upload_policy(
            file=_fichier_md(),
            titre="ZZ Inexistant",
            entite_id=999999,
            session=session,
            account=COMPTE_IT,
            scope=LIMITE_A,
        )
    assert hors.value.status_code == inexistant.value.status_code == 404
    assert hors.value.detail == inexistant.value.detail
    assert not session.committed


def test_depot_entite_dans_perimetre_et_globale_en_portee_globale(monkeypatch):
    monkeypatch.setattr(route_policies.charte, "normalize", lambda _name, _raw, _titre: ("markdown", b"%PDF-1.4\n", 1))
    monkeypatch.setattr(route_policies.charte, "next_version", lambda _session, _entite_id: 1)
    monkeypatch.setattr(route_policies, "store_document", lambda key, _data: key)

    session_limite = SessionFactice()
    res_a = route_policies.upload_policy(
        file=_fichier_md(),
        titre="ZZ Filiale A",
        entite_id=ENTITE_A,
        session=session_limite,
        account=COMPTE_IT,
        scope=LIMITE_A,
    )
    assert session_limite.committed is True
    assert res_a["entite_id"] == ENTITE_A

    session_globale = SessionFactice()
    res_g = route_policies.upload_policy(
        file=_fichier_md(),
        titre="ZZ Globale",
        entite_id=None,
        session=session_globale,
        account=COMPTE_IT,
        scope=GLOBAL,
    )
    assert session_globale.committed is True
    assert res_g["entite_id"] is None


@pytest.mark.parametrize("scope", [LIMITE_A, VIDE])
def test_archivage_charte_globale_refuse_sans_portee_globale(scope):
    session = SessionFactice()
    with pytest.raises(HTTPException) as exc:
        route_policies.archive_policy(10, session=session, scope=scope)
    assert exc.value.status_code == 403
    assert session.policies[10].statut == "active"
    assert not session.committed


@pytest.mark.parametrize("policy_id", [12, 13, 14])
def test_archivage_charte_hors_perimetre_renvoie_404_identique_a_inexistant(policy_id):
    session = SessionFactice()
    with pytest.raises(HTTPException) as hors:
        route_policies.archive_policy(policy_id, session=session, scope=LIMITE_A)
    with pytest.raises(HTTPException) as inexistant:
        route_policies.archive_policy(999999, session=session, scope=LIMITE_A)
    assert hors.value.status_code == inexistant.value.status_code == 404
    assert hors.value.detail == inexistant.value.detail
    assert not session.committed


def test_archivage_dans_perimetre_et_portee_globale():
    session_limite = SessionFactice()
    res_a = route_policies.archive_policy(11, session=session_limite, scope=LIMITE_A, account=COMPTE_IT)
    assert session_limite.committed is True
    assert res_a["statut"] == "archivee"

    session_globale = SessionFactice()
    res_g = route_policies.archive_policy(10, session=session_globale, scope=GLOBAL, account=COMPTE_IT)
    assert session_globale.committed is True
    assert res_g["statut"] == "archivee"
