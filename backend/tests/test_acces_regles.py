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

"""Regles des acces applicatifs (lot 0d-5), communes a l'interface et a l'API /v1. Fichier ASCII."""
import pytest

from app.acces_regles import (ACCES_HUMAIN, PROFIL_OUTIL, SALARIE_SORTI, refus_acces, refus_retrait,
                              resultat_attribution)


@pytest.mark.parametrize("profil", ["rh", "informatique"])
@pytest.mark.parametrize("statut", [None, "prevu", "actif", "en_depart"])
def test_rh_et_informatique_accordent_un_acces_tant_que_le_salarie_n_est_pas_sorti(profil, statut):
    assert refus_acces(statut, profil, accorde=True) is None


@pytest.mark.parametrize("profil", [PROFIL_OUTIL, "lecture", "demandeur", "", None])
def test_jeton_outil_et_autres_roles_refuses_403(profil):
    assert refus_acces("actif", profil, accorde=True) == (403, ACCES_HUMAIN)
    assert refus_acces(None, profil) == (403, ACCES_HUMAIN)
    assert refus_retrait(profil) == (403, ACCES_HUMAIN)


def test_salarie_sorti_aucun_acces_accorde_409():
    assert refus_acces("sorti", "rh", accorde=True) == (409, SALARIE_SORTI)


def test_salarie_sorti_acces_refuse_et_retrait_permis():
    assert refus_acces("sorti", "rh", accorde=False) is None
    assert refus_retrait("rh") is None and refus_retrait("informatique") is None


def test_profil_controle_avant_le_statut():
    assert refus_acces("sorti", PROFIL_OUTIL, accorde=True)[0] == 403


@pytest.mark.parametrize("actuel, accorde, note, attendu", [
    (None, True, None, "cree"),
    (None, False, "refuse", "cree"),
    ((True, None), True, None, "inchange"),
    ((True, "admin"), True, "admin", "inchange"),
    ((True, "admin"), True, "lecture", "modifie"),
    ((True, "admin"), False, "admin", "modifie"),
    ((False, None), True, None, "modifie"),
])
def test_resultat_d_une_attribution(actuel, accorde, note, attendu):
    assert resultat_attribution(actuel, accorde, note) == attendu
