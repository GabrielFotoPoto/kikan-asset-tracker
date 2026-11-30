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

"""Regles du depart d'un salarie (lot 0d-3), communes a l'interface et a l'API /v1. Fichier ASCII."""
import pytest

from app.depart_regles import (CLOTURE_HUMAINE, DECLARATION_REFUSEE, DEJA_SORTI, PAS_EN_DEPART, PROFIL_OUTIL,
                               materiel_restant, refus_cloture, refus_declaration)


# --- Declaration ---

@pytest.mark.parametrize("profil", ["rh", "informatique", PROFIL_OUTIL])
@pytest.mark.parametrize("statut", ["prevu", "actif", "en_depart"])
def test_declaration_permise_tant_que_le_salarie_n_est_pas_sorti(profil, statut):
    assert refus_declaration(statut, profil) is None


@pytest.mark.parametrize("profil", ["rh", "informatique", PROFIL_OUTIL])
def test_un_salarie_sorti_ne_repart_pas(profil):
    assert refus_declaration("sorti", profil) == (409, DEJA_SORTI)


@pytest.mark.parametrize("profil", ["lecture", "demandeur", "", None])
def test_declaration_refusee_par_defaut_aux_autres_profils(profil):
    assert refus_declaration("actif", profil) == (403, DECLARATION_REFUSEE)
    assert refus_declaration("sorti", profil) == (403, DECLARATION_REFUSEE)   # le role d'abord : rien sur l'etat


# --- Cloture ---

@pytest.mark.parametrize("profil", ["rh", "informatique"])
def test_cloture_d_un_depart_sans_materiel(profil):
    assert refus_cloture("en_depart", 0, profil) is None


@pytest.mark.parametrize("statut", ["prevu", "actif", "sorti"])
def test_cloture_seulement_d_un_salarie_en_depart(statut):
    assert refus_cloture(statut, 0, "rh") == (409, PAS_EN_DEPART)


def test_cloture_refusee_tant_que_du_materiel_est_affecte():
    assert refus_cloture("en_depart", 2, "informatique") == (409, materiel_restant(2))
    assert "2 mat" in materiel_restant(2)


@pytest.mark.parametrize("profil", [PROFIL_OUTIL, "lecture", "demandeur", "", None])
def test_cloture_jamais_par_un_jeton_outil_ni_un_autre_profil(profil):
    for statut, nb in (("en_depart", 0), ("actif", 0), ("en_depart", 3)):
        assert refus_cloture(statut, nb, profil) == (403, CLOTURE_HUMAINE)
