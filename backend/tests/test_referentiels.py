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

"""Tests unitaires des referentiels /v1 (app/referentiels.py) : version, ETag, If-None-Match, ordre. Sans base de donnees.

Valeurs fictives. La lecture en base (lister) est couverte par tests/referentiels_check.py sur la pile de test.
"""
import re
from types import SimpleNamespace

import pytest

from app.referentiels import (LONGUEUR_VERSION, MAX_LIBELLE, TYPES, TYPES_COMPLETS, element, element_complet, etag,
                              etag_correspond, libelle_acceptable, par_nom, version_liste)

E_AIGU = chr(0xE9)
LISTE = [element("Comptabilite", "Comptabilite"), element("Achats", "Achats")]


def lignes(*noms):
    return [SimpleNamespace(nom=n) for n in noms]


# --- element et ordre ---

def test_element_forme_du_contrat():
    assert element("RH", "Ressources humaines") == {"code": "RH", "libelle": "Ressources humaines", "alias": [], "gammes": []}


def test_element_alias_jamais_partage_entre_elements():
    a, b = element("A", "A"), element("B", "B")
    a["alias"].append("x")
    assert b["alias"] == []


def test_par_nom_ordre_alphabetique_sans_casse_et_nom_comme_code():
    assert [e["code"] for e in par_nom(lignes("achats", "Comptabilite", "Achats", "b"))] == ["Achats", "achats", "b", "Comptabilite"]
    assert all(e["code"] == e["libelle"] for e in par_nom(lignes("x", "Y")))


def test_par_nom_vide():
    assert par_nom([]) == []


def test_types_du_lot_0b1_puis_postes_0b2():
    assert TYPES == ("services", "types-materiel", "categories-besoin", "natures-ticket", "entites", "postes")


def test_element_alias_des_postes_copies():
    alias = ["Cariste", "ANCIEN-CODE"]
    e = element("CONDUCTEUR-ENGINS", "Conducteur d'engins", alias)
    assert e["alias"] == alias and e["alias"] is not alias


# --- version_liste ---

def test_version_hexadecimale_de_longueur_fixe():
    assert re.fullmatch(f"[0-9a-f]{{{LONGUEUR_VERSION}}}", version_liste("services", LISTE))


def test_version_stable_pour_le_meme_contenu():
    assert version_liste("services", LISTE) == version_liste("services", [dict(e) for e in LISTE])


@pytest.mark.parametrize("autre", [
    LISTE + [element("Direction", "Direction")],                              # ajout
    LISTE[:1],                                                                # retrait (desactivation)
    [element("Comptabilite", "Comptabilite generale"), LISTE[1]],             # libelle change
    [element("Comptabilit" + E_AIGU, "Comptabilite"), LISTE[1]],              # accent dans le code
    list(reversed(LISTE)),                                                    # ordre change
    [],                                                                       # liste vide
])
def test_version_change_a_chaque_modification(autre):
    assert version_liste("services", autre) != version_liste("services", LISTE)


def test_version_depend_du_type():
    assert version_liste("services", LISTE) != version_liste("types-materiel", LISTE)


def test_version_ne_confond_pas_les_separateurs():
    # "a,b" en un element n'a pas la meme empreinte que deux elements "a" et "b"
    assert version_liste("services", [element("a,b", "a,b")]) != version_liste("services", [element("a", "a"), element("b", "b")])


# --- etag et If-None-Match ---

def test_etag_fort_entre_guillemets():
    assert etag("abc123") == '"abc123"'


@pytest.mark.parametrize("entete", ['"v1"', 'W/"v1"', '"autre", "v1"', ' "v1" ', '"x",W/"v1"', "*"])
def test_if_none_match_correspond(entete):
    assert etag_correspond(entete, '"v1"') is True


@pytest.mark.parametrize("entete", [None, "", '"v2"', "v1", '"V1"', '"v1', ",,", "W/", '"v1"x'])
def test_if_none_match_ne_correspond_pas(entete):
    assert etag_correspond(entete, '"v1"') is False


def test_if_none_match_tres_long_sans_correspondance():
    assert etag_correspond(", ".join(f'"{i}"' for i in range(5000)), '"v1"') is False


# --- libelle_acceptable (mode strict : ce qu'une liste peut contenir) ---

@pytest.mark.parametrize("valeur", ["Comptabilite", "Ressources humaines", "R&D", "Comptabilit" + E_AIGU, "  Achats  ", "a",
                                    "x" * MAX_LIBELLE, "Service 2", "C'est un test", "<b>gras</b>", "100%", "a; DROP TABLE x",
                                    "a" + chr(13), chr(10) + "a"])   # espaces de bord retires, comme dans la liste souple
def test_libelle_acceptable(valeur):
    assert libelle_acceptable(valeur) is True


@pytest.mark.parametrize("valeur", [None, "", "   ", chr(9), "x" * (MAX_LIBELLE + 1), "a" + chr(0) + "b", "a" + chr(7), "a" + chr(10) + "b",
                                    "a" + chr(0x7F), "a" + chr(0x85) + "b", chr(27) + "[31mrouge"])
def test_libelle_inacceptable(valeur):
    assert libelle_acceptable(valeur) is False


@pytest.mark.parametrize("valeur", [123, 1.5, ["a"], {"nom": "a"}, b"abc", True])
def test_libelle_non_chaine_refuse_sans_erreur(valeur):
    assert libelle_acceptable(valeur) is False


def test_libelle_longueur_comptee_apres_retrait_des_espaces():
    assert libelle_acceptable(" " * 5 + "x" * MAX_LIBELLE + " " * 5) is True
    assert libelle_acceptable("x" * (MAX_LIBELLE + 1)) is False


def test_limite_alignee_sur_les_listes_souples():
    from app.catalogs import MAX_NAME
    assert MAX_LIBELLE == MAX_NAME


def test_element_gammes_des_categories_de_besoin_copiees():
    gammes = ["Standard", "Pro"]
    e = element("Portable", "Portable", gammes=gammes)
    assert e["gammes"] == gammes and e["gammes"] is not gammes and e["alias"] == []


# --- Mode complet (#759) ---

def test_types_complets_du_lot_759():
    assert TYPES_COMPLETS == ("services", "types-materiel", "categories-besoin", "postes")


def test_element_complet_forme_et_copie():
    alias = ["Ancien"]
    gammes = ["Pro"]
    e = element_complet(12, "DEV", "Developpeur", False, 3, alias=alias, gammes=gammes)
    assert e == {"id": 12, "code": "DEV", "libelle": "Developpeur", "actif": False, "utilise": 3,
                 "alias": ["Ancien"], "gammes": ["Pro"]}
    e["alias"].append("Autre")
    e["gammes"].append("Standard")
    assert alias == ["Ancien"] and gammes == ["Pro"]


def test_version_liste_complete_distincte_meme_vide():
    # Empreinte litterale calculee sur main (c4903a88) : non-regression stricte de la reponse par defaut.
    assert version_liste("services", LISTE) == "941a48322583961e4fa9"
    assert version_liste("services", LISTE, complet=False) == "941a48322583961e4fa9"
    assert version_liste("services", LISTE, complet=True) != "941a48322583961e4fa9"
    assert version_liste("services", [], complet=True) != version_liste("services", [])
