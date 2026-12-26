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

"""Un seul depot vers le stockage a la fois : ecran, demarrage et API /v1 prennent le meme verrou (depot_verrou)."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import depot_verrou, exploitation_actions
from app.routers import storage_admin


@pytest.fixture
def main(monkeypatch):
    """app.main exige une cle de session en production : mode developpement (cle aleatoire) le temps de l'import."""
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import main as module
    return module


def _verrou(pris):
    @contextmanager
    def faux():
        yield pris
    return faux


def test_un_seul_mecanisme_pour_tous_les_chemins(main):
    assert exploitation_actions._depot_unique is depot_verrou.depot_unique
    assert storage_admin.depot_unique is depot_verrou.depot_unique
    assert main.depot_unique is depot_verrou.depot_unique
    from app import connecteurs_actions
    assert connecteurs_actions.verrou_unique is depot_verrou.verrou_unique   # synchronisations GLPI : meme connexion hors pool


@pytest.mark.parametrize("route", [storage_admin.sync, storage_admin.sync_attachments])
def test_ecran_refuse_un_second_depot_sans_attendre(monkeypatch, route):
    appels = []
    monkeypatch.setattr(storage_admin, "depot_unique", _verrou(False))
    monkeypatch.setattr(storage_admin.storage, "sync_pending", lambda s: appels.append("doc"))
    monkeypatch.setattr(storage_admin.storage, "sync_pending_attachments", lambda s: appels.append("pj"))
    with pytest.raises(HTTPException) as exc:
        route(object(), admin=SimpleNamespace(username="zz_test"))
    assert exc.value.status_code == 409 and exc.value.detail == depot_verrou.DEPOT_EN_COURS and appels == []


def test_ecran_depose_quand_il_est_seul(monkeypatch):
    monkeypatch.setattr(storage_admin, "depot_unique", _verrou(True))
    monkeypatch.setattr(storage_admin, "_en_attente_documents", lambda s: 1)
    monkeypatch.setattr(storage_admin, "audit_scelle", lambda *_a, **_k: None)
    monkeypatch.setattr(storage_admin, "audit_en_file", lambda *_a, **_k: None)
    monkeypatch.setattr(storage_admin.storage, "sync_pending", lambda s: {"pending": 1, "synced": 1, "failed": 0})
    session = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    assert storage_admin.sync(session, admin=SimpleNamespace(username="zz_test")) == {"pending": 1, "synced": 1, "failed": 0}


def test_demarrage_passe_son_tour_si_un_depot_est_en_cours(monkeypatch, main):
    appels = []
    monkeypatch.setattr(main, "sync_pending", lambda s: appels.append("depot") or {"pending": 0})
    monkeypatch.setattr(main, "depot_unique", _verrou(False))
    main._sync_storage_in_background()
    assert appels == []
    monkeypatch.setattr(main, "depot_unique", _verrou(True))
    monkeypatch.setattr(main, "Session", lambda *_a, **_k: _Session())
    main._sync_storage_in_background()
    assert appels == ["depot"]


def test_connexion_du_verrou_hors_des_pools():
    """L'ecran tient deja une connexion du pool principal : le verrou n'en emprunte pas une seconde (interblocage de db.py),
    et une connexion fermee est coupee, donc jamais rendue a un pool avec le verrou."""
    from sqlalchemy.pool import NullPool
    from app import db
    assert isinstance(depot_verrou._engine_verrou.pool, NullPool)
    assert depot_verrou._engine_verrou is not db.engine and depot_verrou._engine_verrou is not db.engine_annexe


class _ConnexionPerdue:
    def execute(self, *_a, **_k):
        raise RuntimeError("connexion perdue")


def test_deverrouillage_en_echec_ne_masque_rien():
    depot_verrou._rendre(_ConnexionPerdue(), depot_verrou.VERROU_DEPOT)   # aucune exception : la fermeture de la connexion rend le verrou


def test_message_neutre():
    assert "stockage" in depot_verrou.DEPOT_EN_COURS and "/" not in depot_verrou.DEPOT_EN_COURS


class _Session:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False
