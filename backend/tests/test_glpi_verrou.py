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

"""Une seule synchronisation GLPI a la fois : l'ecran et l'API /v1 prennent le meme verrou (app/depot_verrou.py)."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import connecteurs_actions, depot_verrou
from app.routers import glpi_admin


def _verrou(pris, cles):
    @contextmanager
    def faux(cle):
        cles.append(cle)
        yield pris
    return faux


def test_un_seul_mecanisme_et_une_seule_cle_pour_les_deux_sens():
    assert glpi_admin.verrou_unique is depot_verrou.verrou_unique
    assert connecteurs_actions.verrou_unique is depot_verrou.verrou_unique
    assert connecteurs_actions.VERROU_SYNCHRO_GLPI == glpi_admin.VERROU_SYNCHRO_GLPI == depot_verrou.VERROU_SYNCHRO_GLPI
    assert depot_verrou.VERROU_SYNCHRO_GLPI != depot_verrou.VERROU_DEPOT


@pytest.fixture
def glpi_factice(monkeypatch):
    appels = []
    monkeypatch.setattr(glpi_admin, "lire_glpi", lambda s: (None, None, None))
    monkeypatch.setattr(glpi_admin, "_ready", lambda s: SimpleNamespace())
    monkeypatch.setattr(glpi_admin, "_client", lambda cfg: _Client())
    monkeypatch.setattr(glpi_admin.glpi, "read_glpi", lambda client: None)
    monkeypatch.setattr(glpi_admin.glpi, "import_apply", lambda *a, **k: appels.append("import") or {"resume": {}})
    monkeypatch.setattr(glpi_admin.glpi, "export_apply", lambda *a: appels.append("export") or {"resume": {}})
    monkeypatch.setattr(glpi_admin, "_run", lambda *a, **k: None)
    monkeypatch.setattr(glpi_admin, "sceller", lambda *a, **k: None)
    monkeypatch.setattr(glpi_admin, "audit", lambda *a, **k: None)
    return appels


class _FausseSession:
    def commit(self):
        return None


def _appliquer(sens):
    admin = SimpleNamespace(username="compte_fictif")
    if sens == "import":
        return glpi_admin.import_apply(glpi_admin.ImportIn(actifs=[{"externe_id": "Computer:1"}]), _FausseSession(), admin)
    return glpi_admin.export_apply(glpi_admin.ExportIn(user_ids=[1]), _FausseSession(), admin)


@pytest.mark.parametrize("sens", ["import", "export"])
def test_ecran_refuse_une_seconde_synchronisation_sans_attendre(monkeypatch, glpi_factice, sens):
    cles = []
    monkeypatch.setattr(glpi_admin, "verrou_unique", _verrou(False, cles))
    with pytest.raises(HTTPException) as exc:
        _appliquer(sens)
    assert exc.value.status_code == 409 and exc.value.detail == depot_verrou.SYNCHRO_GLPI_EN_COURS
    assert glpi_factice == [] and cles == [depot_verrou.VERROU_SYNCHRO_GLPI]


@pytest.mark.parametrize("sens", ["import", "export"])
def test_ecran_synchronise_quand_il_est_seul(monkeypatch, glpi_factice, sens):
    cles = []
    monkeypatch.setattr(glpi_admin, "verrou_unique", _verrou(True, cles))
    _appliquer(sens)
    assert glpi_factice == [sens] and cles == [depot_verrou.VERROU_SYNCHRO_GLPI]


def test_verrou_rendu_meme_si_la_synchronisation_echoue(monkeypatch, glpi_factice):
    rendus = []

    @contextmanager
    def suivi(cle):
        try:
            yield True
        finally:
            rendus.append(cle)
    monkeypatch.setattr(glpi_admin, "verrou_unique", suivi)
    monkeypatch.setattr(glpi_admin.glpi, "export_apply", lambda *a: (_ for _ in ()).throw(RuntimeError("panne fictive")))
    with pytest.raises(RuntimeError):
        _appliquer("export")
    assert rendus == [depot_verrou.VERROU_SYNCHRO_GLPI]


def test_message_neutre():
    assert "GLPI" in depot_verrou.SYNCHRO_GLPI_EN_COURS and "/" not in depot_verrou.SYNCHRO_GLPI_EN_COURS


class _Client:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False
