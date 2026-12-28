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

from app.besoins_regles import (CHAMPS_INFORMATIQUE, CLOS, DEJA_CE_STATUT, PRIS_EN_CHARGE, RH_ANNULE_SEULEMENT,
                                PROFIL_REFUSE, SATISFAIT_PAR_REMISE, controler_correction, pour_role,
                                refus_correction, refus_statut)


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


# --- Changement de statut (interface et API /v1, lot 0d-2) ---

@pytest.mark.parametrize("actuel,demande", [("demande", "en_preparation"), ("en_preparation", "demande"),
                                            ("demande", "annule"), ("en_preparation", "annule")])
def test_informatique_prend_en_charge_remet_en_demande_et_annule(actuel, demande):
    assert refus_statut(actuel, demande, "informatique") is None


@pytest.mark.parametrize("profil", ["rh", "informatique"])
@pytest.mark.parametrize("actuel", ["demande", "en_preparation", "satisfait", "annule"])
def test_satisfait_ne_resulte_que_d_une_remise(profil, actuel):
    assert refus_statut(actuel, "satisfait", profil) == (409, SATISFAIT_PAR_REMISE)


@pytest.mark.parametrize("actuel", ["satisfait", "annule"])
def test_besoin_clos_ne_change_plus(actuel):
    assert refus_statut(actuel, "demande", "informatique") == (409, CLOS)
    assert refus_statut(actuel, "annule", "rh") == (409, CLOS)


def test_meme_statut_refuse():
    assert refus_statut("en_preparation", "en_preparation", "informatique") == (409, DEJA_CE_STATUT)


def test_rh_annule_seulement_un_besoin_en_demande():
    assert refus_statut("demande", "annule", "rh") is None
    assert refus_statut("en_preparation", "annule", "rh") == (409, PRIS_EN_CHARGE)
    assert refus_statut("demande", "en_preparation", "rh") == (403, RH_ANNULE_SEULEMENT)
    assert refus_statut("en_preparation", "demande", "rh") == (403, RH_ANNULE_SEULEMENT)


@pytest.mark.parametrize("profil", ["lecture", "demandeur", "", None])
def test_autre_profil_refuse_par_defaut(profil):
    for actuel, demande in (("demande", "annule"), ("demande", "en_preparation"), ("en_preparation", "demande")):
        assert refus_statut(actuel, demande, profil) == (403, PROFIL_REFUSE)


# --- refus_correction (#758) ---

def test_refus_correction_demande_et_en_preparation():
    assert refus_correction("demande", "rh") is None
    assert refus_correction("demande", "informatique") is None
    assert refus_correction("en_preparation", "informatique") is None
    assert refus_correction("en_preparation", "rh") == (409, PRIS_EN_CHARGE)
    assert refus_correction("satisfait", "informatique")[0] == 409
    assert refus_correction("annule", "rh")[0] == 409


@pytest.mark.parametrize("profil", ["lecture", "demandeur", "", None])
def test_refus_correction_autre_profil_refuse_par_defaut(profil):
    assert refus_correction("demande", profil)[0] == 403
