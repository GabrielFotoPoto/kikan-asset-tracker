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

from app.acces_regles import ACCES_HUMAIN, PROFIL_OUTIL, SALARIE_SORTI, detail_journal, refus_acces, refus_etat, resultat_attribution


@pytest.mark.parametrize("profil", ["rh", "informatique"])
def test_rh_et_informatique_attribuent_et_retirent(profil):
    assert refus_acces(profil) is None


@pytest.mark.parametrize("profil", [PROFIL_OUTIL, "lecture", "demandeur", "admin", "", None])
def test_jeton_outil_et_autres_roles_refuses_403(profil):
    assert refus_acces(profil) == (403, ACCES_HUMAIN)


@pytest.mark.parametrize("actuel, accorde, note, attendu", [
    (None, True, None, "cree"),
    (None, False, "refuse", "cree"),
    ((True, None), True, None, "inchange"),
    ((True, "admin"), True, "admin", "inchange"),
    ((True, "admin"), True, "lecture", "modifie"),
    ((True, "admin"), False, "admin", "modifie"),
    ((False, None), True, None, "modifie"),
    ((True, "admin"), True, None, "modifie"),
])
def test_resultat_d_une_attribution(actuel, accorde, note, attendu):
    assert resultat_attribution(actuel, accorde, note) == attendu


@pytest.mark.parametrize("resultat, avant, apres, attendu", [
    ("cree", None, (True, "admin"), "cree, application 3, acces oui, salarie 12, acces precedent aucun"),
    ("modifie", (True, "admin"), (False, "admin"), "modifie, application 3, acces non, salarie 12, acces precedent oui"),
    ("modifie", (True, "admin"), (True, None), "modifie, application 3, acces oui, salarie 12, acces precedent oui, note modifiee"),
    ("supprime", (True, "admin"), None, "supprime, application 3, acces aucun, salarie 12, acces precedent oui"),
])
def test_detail_du_journal_avant_apres_sans_le_texte_de_la_note(resultat, avant, apres, attendu):
    assert detail_journal(resultat, user_id=12, application_id=3, avant=avant, apres=apres) == attendu


@pytest.mark.parametrize("statut", ["prevu", "actif", "en_depart", None])
def test_un_salarie_present_recoit_un_acces(statut):
    assert refus_etat(statut, True) is None


def test_aucun_acces_accorde_a_un_salarie_sorti_409():
    assert refus_etat("sorti", True) == (409, SALARIE_SORTI)


def test_salarie_sorti_acces_enregistre_comme_refuse_permis():
    assert refus_etat("sorti", False) is None
