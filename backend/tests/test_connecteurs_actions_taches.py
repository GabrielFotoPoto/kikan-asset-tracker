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

"""Actions des connecteurs (lot 1g, partie 2) : une synchronisation GLPI a la fois, verrous des reglages, cache des apercus."""
from contextlib import contextmanager

import pytest

from app import connecteurs_actions as actions
from app import connecteurs_actions_regles as regles


@pytest.fixture
def traces(monkeypatch):
    lignes = []
    monkeypatch.setattr(actions, "audit", lambda acteur, action, **kw: lignes.append((action, kw.get("detail"))))
    return lignes


def _verrou(pris):
    @contextmanager
    def faux(_cle):
        yield pris
    return faux


def test_une_synchronisation_glpi_a_la_fois(monkeypatch, traces):
    lancees = []
    monkeypatch.setattr(actions, "_synchroniser", lambda genre, options, valide_par, acteur: lancees.append((genre, acteur)) or "cree=1")
    monkeypatch.setattr(actions, "verrou_unique", _verrou(False))
    actions.executer_tache(regles.GLPI_IMPORT, {"selection": {}}, "api:fictif", "compte_fictif")
    assert lancees == [] and traces == [("api_glpi_import_termine", regles.SYNCHRO_EN_COURS)]
    monkeypatch.setattr(actions, "verrou_unique", _verrou(True))
    actions.executer_tache(regles.GLPI_EXPORT, {"selection": {}}, "api:fictif", "compte_fictif")
    assert lancees == [(regles.GLPI_EXPORT, "api:fictif")] and traces[-1] == ("api_glpi_export_termine", "cree=1")


def test_synchroniser_import_trace_acteur_jeton_et_confirme_par(monkeypatch):
    scellees = []

    class _SessionFactice:
        def __init__(self, _engine):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def _faux_import(_s, _cfg, _snap, _actifs, _salaries, avant_commit=None):
        outcome = {"resume": {"salarie_cree": 1}}
        if avant_commit:
            avant_commit(outcome)
        return outcome

    monkeypatch.setattr(actions, "Session", _SessionFactice)
    monkeypatch.setattr(actions.glpi_admin, "lire_glpi", lambda _s: (None, None, None))
    monkeypatch.setattr(actions.glpi, "import_apply", _faux_import)
    monkeypatch.setattr(actions.glpi_admin, "_run", lambda *_a, **_k: None)
    monkeypatch.setattr(actions, "sceller", lambda _s, traces, attente_sec=None: scellees.extend(traces))

    bilan = actions._synchroniser(regles.GLPI_IMPORT, {"selection": {"actifs": [], "salaries": []}}, "compte_fictif", "api:fictif")

    assert bilan == "salarie_cree=1"
    assert scellees == [{
        "actor": "api:fictif",
        "action": "glpi_import",
        "confirme_par": "compte_fictif",
        "detail": "salarie_cree=1",
    }]


class _Enregistreuse:
    def __init__(self):
        self.requetes = []

    def execute(self, requete, *_args):
        self.requetes.append(str(requete))

    def exec(self, requete):
        self.requetes.append(str(requete.compile(compile_kwargs={"literal_binds": True})))
        return self

    def all(self):
        return []


def test_reglages_glpi_verrouilles_dans_l_ordre_de_l_ecran():
    session = _Enregistreuse()
    actions._verrouiller(session, regles.GLPI_REGLAGES)
    verrou = session.requetes[1]
    assert "FOR UPDATE" in verrou and "ORDER BY settings.key" in verrou and "'glpi_url'" in verrou
    assert list(regles.CLES_REGLAGES_GLPI) == sorted(regles.CLES_REGLAGES_GLPI)
    autre = _Enregistreuse()
    actions._verrouiller(autre, regles.GLPI_TEST)
    assert len(autre.requetes) == 1


def test_apercu_glpi_lu_une_fois_par_periode(monkeypatch):
    lectures = []

    class _Cfg:
        profil = ""

    class _Snap:
        profils = []

    monkeypatch.setattr(actions, "_apercus", {})
    monkeypatch.setattr(actions, "_verifier", lambda profil, scope: None)
    monkeypatch.setattr(actions, "lire_glpi", lambda session: lectures.append(1) or (_Cfg(), None, _Snap()))
    monkeypatch.setattr(actions.glpi, "import_proposals", lambda session, cfg, snap: {"actifs": [], "salaries": []})
    horloge = [1000.0]
    monkeypatch.setattr(actions.time, "monotonic", lambda: horloge[0])
    for _ in range(3):
        actions.apercu_glpi(None, "import", None, profil="informatique")
    assert len(lectures) == 1
    horloge[0] += actions.APERCU_DUREE
    actions.apercu_glpi(None, "import", None, profil="informatique")
    assert len(lectures) == 2
