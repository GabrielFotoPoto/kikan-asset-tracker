# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

import pytest
from pydantic import ValidationError

from app.confirmation_regles import CONFIRMABLES, LECTURES_PAR_POST, droits_effectifs
from app.lectures_api import RechercheV1In
from app.lectures_regles import DROITS_COMMUNS, DROITS_LECTURES, RECHERCHE_V1, statistiques_parc


@pytest.mark.parametrize(("role", "droits"), [
    ("informatique", DROITS_LECTURES),
    ("rh", DROITS_COMMUNS),
    ("lecture", DROITS_COMMUNS),
    ("demandeur", frozenset()),
])
def test_lectures_selon_le_role_et_le_jeton(role, droits):
    assert droits_effectifs(DROITS_LECTURES, role, role) == droits
    assert droits_effectifs({"recherche_lecture"}, role, "informatique") == (
        {"recherche_lecture"} if role == "informatique" else frozenset()
    )


def test_lecture_ne_recupere_aucun_droit_anterieur():
    assert not droits_effectifs("assets_lecture,users_lecture,assets_ecriture,tickets_lecture", "lecture", "lecture")


@pytest.mark.parametrize(("role", "par_service", "besoins"), [
    ("informatique", True, 3), ("rh", True, None), ("lecture", False, 3),
])
def test_statistiques_ne_contiennent_que_des_agregats(role, par_service, besoins):
    detail = {"identifiant_interne": "ZZ1D-TEST", "echeance": "2030-01-03"}
    calcul = {
        "renouvellements_12m": {"count": 1, "items": [detail]},
        "renouvellements": {"du": "2030-01-01", "au": "2030-12-31", "count": 1, "items": [detail]},
        "par_service": [{"service": "ZZ1D Fictif", "count": 1}],
        "besoins_a_traiter": 3,
    }
    sortie = statistiques_parc(calcul, role, avec_service=par_service)
    assert sortie["renouvellements_12m"] == {"count": 1}
    assert sortie["renouvellements"] == {"du": "2030-01-01", "au": "2030-12-31", "count": 1}
    assert ("par_service" in sortie) is par_service
    assert sortie["besoins_a_traiter"] == besoins
    assert calcul["renouvellements"]["items"] == [detail]


@pytest.mark.parametrize("corps", [
    {}, {"q": "  A "}, {"q": "x" * 81}, {"q": "ZZ", "limit": 11},
    {"q": "ZZ", "entite_id": 1},
])
def test_recherche_valide_le_corps(corps):
    with pytest.raises(ValidationError):
        RechercheV1In.model_validate(corps)


def test_recherche_est_une_lecture():
    assert RechercheV1In(q="  ZZ Test  ").q == "ZZ Test"
    assert ("POST", RECHERCHE_V1) in LECTURES_PAR_POST
    assert ("POST", RECHERCHE_V1) not in CONFIRMABLES
