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

"""Tests unitaires TDD du lot 3 des durees (revues d'acces et rappels) :
bornes, repli sur valeur illisible, regles d'incompatibilite et validation stricte des entiers.
"""
from datetime import date

import pytest
from pydantic import ValidationError

from app import revue_periode as rp
from app.routers import mail_admin, revue_periode as revue_periode_router

AUJOURDHUI = date(2026, 11, 29)


def test_repli_delais_revue_defauts_et_illisibles():
    assert rp.lire_preavis_jours(None) == 7
    assert rp.lire_preavis_jours("1") == 1
    assert rp.lire_preavis_jours("90") == 90
    for bad in ("0", "91", "-1", "", "abc", "7.5", "1000000000000", "\u00b2"):
        assert rp.lire_preavis_jours(bad) == 7

    assert rp.lire_retrait_delai_jours(None) == 7
    assert rp.lire_retrait_delai_jours("1") == 1
    assert rp.lire_retrait_delai_jours("30") == 30
    for bad in ("0", "31", "-3", "", "abc", "\u00b2"):
        assert rp.lire_retrait_delai_jours(bad) == 7

    assert rp.lire_delai_date_limite_jours(None) == 30
    assert rp.lire_delai_date_limite_jours("7") == 7
    assert rp.lire_delai_date_limite_jours("90") == 90
    for bad in ("6", "91", "0", "", "abc", "\u00b2"):
        assert rp.lire_delai_date_limite_jours(bad) == 30

    assert rp.lire_allongement_signale_jours(None) == 30
    assert rp.lire_allongement_signale_jours("7") == 7
    assert rp.lire_allongement_signale_jours("180") == 180
    for bad in ("6", "181", "0", "", "abc", "\u00b2"):
        assert rp.lire_allongement_signale_jours(bad) == 30


def test_etat_rappel_et_date_limite_avec_delais_regles():
    # Preavis regle a 14 jours : a 14 jours -> bientot_due, a 15 jours -> a_jour
    assert rp.etat(date(2026, 12, 13), AUJOURDHUI, False, preavis_jours=14)["etat"] == "bientot_due"
    assert rp.etat(date(2026, 12, 14), AUJOURDHUI, False, preavis_jours=14)["etat"] == "a_jour"
    assert rp.rappel_du(date(2026, 12, 13), AUJOURDHUI, preavis_jours=14)
    assert not rp.rappel_du(date(2026, 12, 14), AUJOURDHUI, preavis_jours=14)
    # Delai date limite regle a 45 jours
    assert rp.date_limite_proposee(None, AUJOURDHUI, delai_jours=45) == date(2027, 1, 13)
    assert rp.date_limite_proposee(date(2026, 10, 1), AUJOURDHUI, delai_jours=45) == date(2027, 1, 13)


def test_incompatibilites_delais_revue():
    # OK
    rp.valider_coherence_delais(periode_mois=1, preavis_jours=27, delai_date_limite_jours=30)
    rp.valider_coherence_delais(periode_mois=3, preavis_jours=29, delai_date_limite_jours=30)
    # preavis >= delai_date_limite -> ValueError
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(periode_mois=12, preavis_jours=30, delai_date_limite_jours=30)
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(periode_mois=12, preavis_jours=35, delai_date_limite_jours=30)
    # preavis >= periode_mois * 28 -> ValueError
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(periode_mois=1, preavis_jours=28, delai_date_limite_jours=60)
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(periode_mois=3, preavis_jours=84, delai_date_limite_jours=90)


@pytest.mark.parametrize("champ, mauvais", [
    ("preavis_jours", True),
    ("preavis_jours", False),
    ("preavis_jours", 7.0),
    ("preavis_jours", "7"),
    ("preavis_jours", ""),
    ("preavis_jours", "\u00b2"),
    ("preavis_jours", 0),
    ("preavis_jours", 91),
    ("preavis_jours", 10**30),
    ("preavis_jours", None),
    ("retrait_delai_jours", True),
    ("retrait_delai_jours", 0),
    ("retrait_delai_jours", 31),
    ("retrait_delai_jours", None),
    ("delai_date_limite_jours", 6),
    ("delai_date_limite_jours", 91),
    ("delai_date_limite_jours", None),
    ("allongement_signale_jours", 6),
    ("allongement_signale_jours", 181),
    ("allongement_signale_jours", None),
])
def test_validation_stricte_periode_in(champ, mauvais):
    with pytest.raises(ValidationError):
        revue_periode_router.PeriodeIn(**{champ: mauvais})


@pytest.mark.parametrize("champ, mauvais", [
    ("relance_renouv_jours", True),
    ("relance_renouv_jours", False),
    ("relance_renouv_jours", 30.0),
    ("relance_renouv_jours", "30"),
    ("relance_renouv_jours", ""),
    ("relance_renouv_jours", "\u00b2"),
    ("relance_renouv_jours", 0),
    ("relance_renouv_jours", 181),
    ("relance_renouv_jours", 10**30),
    ("relance_renouv_jours", None),
    ("relance_jours", True),
    ("relance_jours", False),
    ("relance_jours", 7.5),
    ("relance_jours", "7"),
    ("relance_jours", ""),
    ("relance_jours", "\u00b2"),
    ("relance_jours", 0),
    ("relance_jours", 31),
    ("relance_jours", 10**30),
    ("relance_jours", None),
])
def test_validation_stricte_mail_config_in(champ, mauvais):
    with pytest.raises(ValidationError):
        mail_admin.MailConfigIn(**{champ: mauvais})
