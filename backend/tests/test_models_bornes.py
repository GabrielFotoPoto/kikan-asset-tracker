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

"""Tests unitaires des bornes de longueur des champs texte (app/models.py, _borne) : sans base de donnees.

Les modeles "Base" (non lies a une table) valident a la construction : on verifie aussi que les validateurs appellent bien _borne.
"""
import pytest
from pydantic import ValidationError

from app.models import ApplicationBase, EntiteBase, UserBase, _borne

LIMITES = {"nom": 5, "notes": 20}


# --- _borne, directement ---

@pytest.mark.parametrize("valeur", ["", "abc", "abcde"])
def test_borne_accepte_jusqu_a_la_limite_et_rend_la_valeur(valeur):
    assert _borne(valeur, "nom", LIMITES) is valeur


def test_borne_refuse_au_dela_de_la_limite():
    with pytest.raises(ValueError, match=r"^nom : 5 caract\u00e8res maximum$"):
        _borne("abcdef", "nom", LIMITES)


def test_borne_compte_des_caracteres_et_non_des_octets():
    assert _borne("\u00e9" * 5, "nom", LIMITES) == "\u00e9" * 5      # 10 octets en UTF-8, 5 caracteres
    with pytest.raises(ValueError):
        _borne("\u00e9" * 6, "nom", LIMITES)


@pytest.mark.parametrize("valeur", [None, 123456, 1.5, ["a"] * 10, b"abcdefgh"])
def test_borne_laisse_passer_ce_qui_n_est_pas_une_chaine(valeur):
    assert _borne(valeur, "nom", LIMITES) is valeur


def test_borne_sans_limite_pour_un_champ_non_declare():
    assert _borne("x" * 10_000, "autre", LIMITES) == "x" * 10_000


@pytest.mark.parametrize("limite", [0, None])
def test_borne_limite_nulle_ou_absente_ne_borne_pas(limite):
    assert _borne("x" * 50, "nom", {"nom": limite}) == "x" * 50


# --- branchement dans les modeles ---

def test_salarie_nom_a_200_caracteres_maximum():
    assert len(UserBase(nom="N" * 200, prenom="Camille").nom) == 200
    with pytest.raises(ValidationError, match="nom : 200 caract\u00e8res maximum"):
        UserBase(nom="N" * 201, prenom="Camille")


@pytest.mark.parametrize("champ, limite", [("matricule", 50), ("prenom", 200), ("email", 200), ("service", 100)])
def test_salarie_bornes_des_autres_champs(champ, limite):
    valeurs = {"nom": "Martin", "prenom": "Camille"}
    assert getattr(UserBase(**{**valeurs, champ: "a" * limite}), champ) == "a" * limite
    with pytest.raises(ValidationError, match=f"{champ} : {limite} caract\u00e8res maximum"):
        UserBase(**{**valeurs, champ: "a" * (limite + 1)})


def test_salarie_acronyme_normalise_ou_refuse():
    assert UserBase(nom="Martin", prenom="Camille", acronyme="c-m-a").acronyme == "CMA"
    assert UserBase(nom="Martin", prenom="Camille", acronyme="").acronyme is None
    with pytest.raises(ValidationError, match="exactement 3 lettres"):
        UserBase(nom="Martin", prenom="Camille", acronyme="CM")


def test_entite_code_a_50_caracteres_maximum():
    assert EntiteBase(code="C" * 50, nom="Filiale fictive").code == "C" * 50
    with pytest.raises(ValidationError, match="code : 50 caract\u00e8res maximum"):
        EntiteBase(code="C" * 51, nom="Filiale fictive")


def test_application_description_a_2000_caracteres_maximum():
    assert len(ApplicationBase(nom="Appli fictive", description="d" * 2000).description) == 2000
    with pytest.raises(ValidationError, match="description : 2000 caract\u00e8res maximum"):
        ApplicationBase(nom="Appli fictive", description="d" * 2001)
