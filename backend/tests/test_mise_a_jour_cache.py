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

"""Verification de mise a jour en /v1 : lecture du cache seul, jamais d'appel reseau sortant."""
from types import SimpleNamespace
import urllib.request

import pytest

from app.routers import api_v1, apropos


@pytest.fixture(autouse=True)
def _vider_cache():
    apropos.reset_update_cache()
    yield
    apropos.reset_update_cache()


def _espion_reseau(monkeypatch):
    appels = {"github": 0, "opener": 0}

    def _faux_github():
        appels["github"] += 1
        raise AssertionError("appel reseau interdit depuis /v1")

    def _faux_opener(*_args, **_kwargs):
        appels["opener"] += 1
        raise AssertionError("urllib.request.build_opener interdit depuis /v1")

    monkeypatch.setattr(apropos, "_interroger_github", _faux_github)
    monkeypatch.setattr(urllib.request, "build_opener", _faux_opener)
    return appels


def test_cache_vide_renvoie_inconnu_sans_appel_reseau(monkeypatch):
    monkeypatch.setenv("KIKAN_UPDATE_CHECK", "true")
    monkeypatch.setenv("KIKAN_VERSION", "0.9.4")
    appels = _espion_reseau(monkeypatch)
    res = apropos.lire_mise_a_jour_cache()
    assert appels == {"github": 0, "opener": 0}
    assert res["etat"] == "inconnu"
    assert res["verification_active"] is True
    assert res["disponible"] is False
    assert res["derniere_version"] is None
    assert res["erreur"] is None


def test_cache_perime_renvoie_inconnu_sans_appel_reseau(monkeypatch):
    monkeypatch.setenv("KIKAN_UPDATE_CHECK", "true")
    monkeypatch.setenv("KIKAN_VERSION", "0.9.4")
    monkeypatch.setattr(apropos, "_interroger_github", lambda: {
        "tag_name": "v0.10.0",
        "published_at": "2026-12-01T10:00:00Z",
        "html_url": "https://github.com/GabrielFotoPoto/kikan-asset-tracker/releases/tag/v0.10.0",
    })
    apropos.verifier_mise_a_jour(forcer=False)
    apropos._maj_cache["ts"] -= (apropos.CACHE_TTL_SEC + 10)
    appels = _espion_reseau(monkeypatch)
    res = apropos.lire_mise_a_jour_cache()
    assert appels == {"github": 0, "opener": 0}
    assert res["etat"] == "inconnu"
    assert res["disponible"] is False
    assert res["derniere_version"] is None


def test_cache_rempli_par_ecran_relu_sans_appel_reseau(monkeypatch):
    monkeypatch.setenv("KIKAN_UPDATE_CHECK", "true")
    monkeypatch.setenv("KIKAN_VERSION", "0.9.4")
    appels_ecran = {"n": 0}

    def _github_dispo():
        appels_ecran["n"] += 1
        return {
            "tag_name": "v0.10.0",
            "published_at": "2026-12-01T10:00:00Z",
            "html_url": "https://github.com/GabrielFotoPoto/kikan-asset-tracker/releases/tag/v0.10.0",
        }

    monkeypatch.setattr(apropos, "_interroger_github", _github_dispo)
    ecran = apropos.verifier_mise_a_jour(forcer=False)
    assert appels_ecran["n"] == 1 and ecran["disponible"] is True

    appels = _espion_reseau(monkeypatch)
    res = apropos.lire_mise_a_jour_cache()
    assert appels == {"github": 0, "opener": 0}
    assert res["etat"] == "disponible"
    assert res["disponible"] is True
    assert res["derniere_version"] == "0.10.0"


def test_cache_a_jour_et_erreur_et_desactive(monkeypatch):
    monkeypatch.setenv("KIKAN_UPDATE_CHECK", "true")
    monkeypatch.setenv("KIKAN_VERSION", "0.10.0")
    monkeypatch.setattr(apropos, "_interroger_github", lambda: {
        "tag_name": "v0.10.0",
        "published_at": "2026-12-01T10:00:00Z",
        "html_url": "https://github.com/GabrielFotoPoto/kikan-asset-tracker/releases/tag/v0.10.0",
    })
    apropos.verifier_mise_a_jour(forcer=False)
    appels = _espion_reseau(monkeypatch)
    res_ok = apropos.lire_mise_a_jour_cache()
    assert appels == {"github": 0, "opener": 0}
    assert res_ok["etat"] == "a_jour" and res_ok["disponible"] is False

    apropos.reset_update_cache()
    def _echec():
        raise ValueError("panne simulee")
    monkeypatch.setattr(apropos, "_interroger_github", _echec)
    apropos.verifier_mise_a_jour(forcer=False)
    appels = _espion_reseau(monkeypatch)
    res_err = apropos.lire_mise_a_jour_cache()
    assert appels == {"github": 0, "opener": 0}
    assert res_err["etat"] == "erreur" and res_err["erreur"]

    monkeypatch.setenv("KIKAN_UPDATE_CHECK", "false")
    res_off = apropos.lire_mise_a_jour_cache()
    assert appels == {"github": 0, "opener": 0}
    assert res_off["etat"] == "desactive" and res_off["verification_active"] is False


def test_route_v1_mise_a_jour_ne_declenche_aucun_appel_reseau(monkeypatch):
    monkeypatch.setenv("KIKAN_UPDATE_CHECK", "true")
    monkeypatch.setenv("KIKAN_VERSION", "0.9.4")
    appels = _espion_reseau(monkeypatch)
    monkeypatch.setattr(api_v1, "_exiger_portee_globale", lambda _auth: None)
    monkeypatch.setattr(api_v1, "_auditer_lecture", lambda _auth, _action: None)
    auth = SimpleNamespace(need=lambda _droit: None)
    res = api_v1.mise_a_jour_v1(auth=auth)
    assert appels == {"github": 0, "opener": 0}
    assert res["etat"] == "inconnu" and res["disponible"] is False
