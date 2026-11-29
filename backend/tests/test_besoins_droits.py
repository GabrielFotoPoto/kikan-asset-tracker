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

"""Tests unitaires des droits des RH sur un besoin (app/besoins_regles.py) : correction selon le statut, reponse sans les champs
du traitement informatique. Sans base de donnees ; les routes et le perimetre sont couverts par tests/besoins_check.py."""
import pytest
from fastapi import HTTPException

from app.besoins_regles import CHAMPS_INFORMATIQUE, PRIS_EN_CHARGE, controler_correction, pour_role


def refus(statut, role):
    with pytest.raises(HTTPException) as e:
        controler_correction(statut, role)
    return e.value


@pytest.mark.parametrize("role", ["rh", "informatique"])
def test_besoin_en_demande_corrigeable_par_rh_et_informatique(role):
    controler_correction("demande", role)


def test_besoin_en_preparation_corrigeable_par_l_informatique_seule():
    controler_correction("en_preparation", "informatique")
    e = refus("en_preparation", "rh")
    assert e.status_code == 409 and e.detail == PRIS_EN_CHARGE


@pytest.mark.parametrize("statut", ["satisfait", "annule"])
@pytest.mark.parametrize("role", ["rh", "informatique"])
def test_besoin_clos_jamais_corrigeable(statut, role):
    assert refus(statut, role).status_code == 409


def item():
    return {"id": 1, "type": "Portable fictif", "cree_par": "rh_fictif", "traite_par": "it_fictif", "assignment_id": 7}


def test_reponse_rh_sans_champs_informatique():
    sortie = pour_role("rh", item())
    assert not set(CHAMPS_INFORMATIQUE) & set(sortie)
    assert sortie["cree_par"] == "rh_fictif" and sortie["type"] == "Portable fictif"


@pytest.mark.parametrize("role", ["informatique", "lecture"])
def test_reponse_inchangee_pour_informatique_et_lecture(role):
    assert pour_role(role, item()) == item()
