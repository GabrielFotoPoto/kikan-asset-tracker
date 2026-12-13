# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Lot 3a : plafond de recherches par compte (criteres C1 a C7 et C9 cote serveur). Fichier ASCII.

Le compteur est unique par compte et partage par les 5 routes de recherche de l'interface ; les imports ne le touchent pas."""
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app import anti_flood, plafond_recherche as pr  # noqa: E402
from app.codes_erreurs import code_pour_message  # noqa: E402

AGENT = SimpleNamespace(id=11, role="informatique")
RH = SimpleNamespace(id=12, role="rh")
ROUTES_PLAFONNEES = {
    ("POST", "/palette"),
    ("POST", "/tickets/recherche"),
    ("POST", "/revues/{revue_id}/lignes/recherche"),
    ("GET", "/assets/catalogue/marques"),
    ("GET", "/assets/catalogue/modeles"),
}


class Horloge:
    def __init__(self):
        self.t = 100000.0


@pytest.fixture(autouse=True)
def etat_propre(monkeypatch):
    horloge = Horloge()
    monkeypatch.setattr(pr, "_maintenant", lambda: horloge.t)
    monkeypatch.delenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", raising=False)
    monkeypatch.delenv("KIKAN_RECHERCHES_MAX_PAR_HEURE", raising=False)
    journal = []
    monkeypatch.setattr(anti_flood, "audit", lambda acteur, action, **kw: journal.append((acteur, action, kw)))
    anti_flood._TRACES.clear()
    pr.reinitialiser()
    yield SimpleNamespace(horloge=horloge, journal=journal)
    pr.reinitialiser()
    anti_flood._TRACES.clear()


def _refus(compte):
    with pytest.raises(HTTPException) as exc:
        pr.plafond_recherche(compte)
    return exc.value


def test_c1_trois_cents_recherches_en_une_minute_passent_toutes():
    for _ in range(300):
        pr.plafond_recherche(AGENT)


def test_c2_la_301e_recherche_est_refusee_429_avec_retry_after(etat_propre):
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    refus = _refus(AGENT)
    assert refus.status_code == 429
    assert int(refus.headers["Retry-After"]) > 0


def test_c3_le_plafond_d_un_compte_ne_touche_pas_un_autre():
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    _refus(AGENT)
    pr.plafond_recherche(RH)


def test_c4_la_fenetre_ecoulee_rend_la_main(etat_propre):
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    _refus(AGENT)
    etat_propre.horloge.t += 61
    pr.plafond_recherche(AGENT)


def test_plafond_horaire_3000_puis_retry_after_long(etat_propre):
    for i in range(3000):
        etat_propre.horloge.t += 1.0  # 1 recherche par seconde : jamais 300 par minute
        pr.plafond_recherche(AGENT)
    etat_propre.horloge.t += 1.0
    refus = _refus(AGENT)
    assert refus.status_code == 429
    assert int(refus.headers["Retry-After"]) > 60


def test_reglages_par_variable_et_zero_desactive(monkeypatch):
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", "2")
    pr.plafond_recherche(AGENT)
    pr.plafond_recherche(AGENT)
    assert _refus(AGENT).status_code == 429
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", "0")
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_HEURE", "0")
    for _ in range(500):
        pr.plafond_recherche(AGENT)


def test_reglage_invalide_retombe_sur_le_defaut(monkeypatch):
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", "beaucoup")
    assert anti_flood.reglage("recherches_minute") == 300
    assert anti_flood.reglage("recherches_heure") == 3000


def test_c6_le_corps_du_refus_est_constant_et_a_un_code_stable():
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    refus = _refus(AGENT)
    assert refus.detail == pr.TROP_DE_RECHERCHES
    assert "DEMO-0001" not in str(refus.detail)
    assert code_pour_message(pr.TROP_DE_RECHERCHES) == "recherches_trop_nombreuses"


def test_c7_une_ligne_de_journal_par_heure_et_par_compte_sans_terme(etat_propre):
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    for _ in range(5):
        _refus(AGENT)
    pr.plafond_recherche(RH)
    lignes = [j for j in etat_propre.journal if j[1] == "recherche_plafond"]
    assert len(lignes) == 1
    assert lignes[0][2]["target"] == "compte#11"
    assert "DEMO" not in str(lignes[0])
    etat_propre.horloge.t += 3601  # monotonic de tracer_plafond : on rejoue apres une heure
    anti_flood._TRACES[("recherche_plafond", "compte#11")] = (anti_flood._TRACES[("recherche_plafond", "compte#11")][0] - 3601, 0)
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    _refus(AGENT)
    assert len([j for j in etat_propre.journal if j[1] == "recherche_plafond"]) == 2


def _routes_de(app):
    """Routes effectives (FastAPI recent : les routeurs inclus exposent leurs contextes de route)."""
    for route in app.routes:
        contextes = route.effective_route_contexts() if hasattr(route, "effective_route_contexts") else [route]
        for ctx in contextes:
            for methode in getattr(ctx, "methods", None) or ():
                yield methode, ctx


def _appels(dependant):
    for sous in dependant.dependencies:
        yield sous.call
        yield from _appels(sous)


def test_seules_les_cinq_routes_de_recherche_portent_le_plafond():
    """C9 : aucune route d'import (GLPI, CSV, XLSX, /v1) ne passe par le compteur."""
    from app.main import app
    portent = {(m, r.path) for m, r in _routes_de(app) if pr.plafond_recherche in set(_appels(r.dependant))}
    assert portent == ROUTES_PLAFONNEES


def test_c5_la_garde_de_role_s_execute_avant_le_plafond():
    """Un compte sans droit recoit le refus de role (404 ou 403) avant tout 429 : le plafond ne l'atteint pas."""
    from app.main import app
    for m, r in _routes_de(app):
        if (m, r.path) not in ROUTES_PLAFONNEES:
            continue
        ordre = [d.call for d in r.dependant.dependencies]
        i_plafond = ordre.index(pr.plafond_recherche)
        noms = [getattr(c, "__qualname__", "") for c in ordre[:i_plafond]]
        assert any(n.startswith(("require_roles", "writer_guard", "get_current_account")) for n in noms), (m, r.path, noms)
    palette = next(r for m, r in _routes_de(app) if r.path == "/palette")
    noms = [getattr(d.call, "__qualname__", "") for d in palette.dependant.dependencies]
    assert noms.index(next(n for n in noms if n.startswith("require_roles_or_404"))) < \
        [d.call for d in palette.dependant.dependencies].index(pr.plafond_recherche)
