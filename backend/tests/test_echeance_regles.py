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

"""Regles du report d'echeance de renouvellement (lot 0d-5), communes a l'interface et a l'API /v1. Fichier ASCII."""
from datetime import date, timedelta

import pytest

from app.echeance_regles import (DANS_LE_PASSE, DEJA_CETTE_ECHEANCE, PLUS_A_RENOUVELER, PROFIL_OUTIL, REPORT_HUMAIN,
                                 TROP_LOIN, _message_trop_loin, ajouter_mois, echeance_max, est_refus_saisie,
                                 refus_report, refus_saisie)

AUJ = date(2026, 11, 30)


@pytest.mark.parametrize("statut", ["stock", "affecte"])
def test_l_informatique_reporte_ou_avance_l_echeance(statut):
    assert refus_report(statut, date(2027, 1, 1), date(2028, 1, 1), AUJ, "informatique") is None
    assert refus_report(statut, date(2027, 1, 1), date(2026, 12, 15), AUJ, "informatique") is None
    assert refus_report(statut, None, AUJ, AUJ, "informatique") is None


@pytest.mark.parametrize("profil", [PROFIL_OUTIL, "rh", "lecture", "", None])
def test_autres_profils_refuses_403_avant_tout(profil):
    assert refus_report(None, None, None, AUJ, profil) == (403, REPORT_HUMAIN)
    assert refus_report("rendu", None, date(2020, 1, 1), AUJ, profil) == (403, REPORT_HUMAIN)


@pytest.mark.parametrize("statut", ["rendu", "reforme", "non_restitue"])
def test_materiel_qui_n_est_plus_a_renouveler_409(statut):
    assert refus_report(statut, None, date(2027, 6, 1), AUJ, "informatique") == (409, PLUS_A_RENOUVELER)


def test_echeance_passee_400():
    assert refus_report("stock", None, AUJ - timedelta(days=1), AUJ, "informatique") == (400, DANS_LE_PASSE)


def test_echeance_au_dela_de_cinq_ans_400():
    assert echeance_max(AUJ) == date(2031, 11, 30)
    assert refus_report("stock", None, date(2031, 11, 30), AUJ, "informatique") is None
    assert refus_report("stock", None, date(2031, 12, 1), AUJ, "informatique") == (400, TROP_LOIN)


def test_meme_echeance_409_et_suppression_permise():
    assert refus_report("stock", date(2027, 6, 1), date(2027, 6, 1), AUJ, "informatique") == (409, DEJA_CETTE_ECHEANCE)
    assert refus_report("stock", None, None, AUJ, "informatique") == (409, DEJA_CETTE_ECHEANCE)
    assert refus_report("stock", date(2027, 6, 1), None, AUJ, "informatique") is None


def test_statut_inconnu_ne_controle_que_le_profil():
    assert refus_report(None, None, None, AUJ, "informatique") is None


@pytest.mark.parametrize("jour, n, attendu", [
    (date(2026, 1, 31), 1, date(2026, 2, 28)),
    (date(2028, 1, 31), 1, date(2028, 2, 29)),
    (date(2026, 11, 30), 3, date(2027, 2, 28)),
    (date(2026, 5, 15), 0, date(2026, 5, 15)),
    (date(2026, 12, 1), 12, date(2027, 12, 1)),
])
def test_ajouter_mois(jour, n, attendu):
    assert ajouter_mois(jour, n) == attendu


def test_saisie_bornes_exactes():
    # Regle commune au report et a la creation d'un materiel par /v1 (integration.upsert_asset).
    assert refus_saisie(AUJ, AUJ) is None
    assert refus_saisie(echeance_max(AUJ), AUJ) is None
    assert refus_saisie(None, AUJ) is None
    assert refus_saisie(AUJ - timedelta(days=1), AUJ) == (400, DANS_LE_PASSE)
    assert refus_saisie(echeance_max(AUJ) + timedelta(days=1), AUJ) == (400, TROP_LOIN)


def test_est_refus_saisie_reconnait_tous_les_maximums():
    assert est_refus_saisie(DANS_LE_PASSE)
    assert est_refus_saisie(TROP_LOIN)
    for max_mois in (1, 12, 18, 48, 60, 120):
        assert est_refus_saisie(_message_trop_loin(max_mois))
    for autre in (None, "", DEJA_CETTE_ECHEANCE, PLUS_A_RENOUVELER, REPORT_HUMAIN,
                  "La p\u00e9riode ne peut pas d\u00e9passer 12 mois"):
        assert not est_refus_saisie(autre)
