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

"""Tests unitaires (sans BDD) des regles pures du parametrage /v1 (lot 1a, partie 1). Ce fichier reste en ASCII."""
from decimal import Decimal

import pytest

from app import apitoken, confirmation_regles as cr, parametrage_regles as pr


def test_refus_admin_profil_et_portee():
    assert pr.refus_admin("informatique", portee_globale=True) is None
    assert pr.refus_admin(pr.PROFIL_OUTIL, portee_globale=True)[0] == 403
    assert pr.refus_admin("rh", portee_globale=True)[0] == 403
    assert pr.refus_admin("lecture", portee_globale=True)[0] == 403
    assert pr.refus_admin("", portee_globale=True)[0] == 403
    assert pr.refus_admin("informatique", portee_globale=False)[0] == 403


def test_nettoyer_nom():
    nom, err = pr.nettoyer_nom("  Ordinateur\t portable  ")
    assert err is None and nom == "Ordinateur portable"
    assert pr.nettoyer_nom("   ")[1][0] == 422
    assert pr.nettoyer_nom("a" * 101)[1][0] == 422
    nom2, err2 = pr.nettoyer_nom("b" * 150, limite=200)
    assert err2 is None and len(nom2) == 150


def test_nettoyer_gammes():
    g, err = pr.nettoyer_gammes(["  Pro ", "pro", "Standard", "", "XL"])
    assert err is None and g == ["Pro", "Standard", "XL"]
    assert pr.nettoyer_gammes(["x" * 41])[1][0] == 422
    assert pr.nettoyer_gammes([f"G{i}" for i in range(11)])[1][0] == 422


def test_valider_cout():
    val, err = pr.valider_cout(None, None, Decimal("1200.50"))
    assert err is None and val == (None, None, 120050)
    val2, err2 = pr.valider_cout("Dell", "Latitude 5440", Decimal("0"))
    assert err2 is None and val2 == ("Dell", "Latitude 5440", 0)
    assert pr.valider_cout(None, None, Decimal("0.125"))[1][0] == 422
    assert pr.valider_cout(None, None, Decimal("12.345"))[1][0] == 422
    assert pr.valider_cout("Dell", None, Decimal("100"))[1][0] == 422
    assert pr.valider_cout(None, "Latitude", Decimal("100"))[1][0] == 422
    assert pr.valider_cout(None, None, Decimal("-1"))[1][0] == 422
    assert pr.valider_cout(None, None, Decimal("1000001"))[1][0] == 422


def test_valider_fusion():
    val, err = pr.valider_fusion("marques", ["dell", "DELL", "Dell Inc"], "Dell")
    assert err is None and val == (["DELL", "Dell Inc", "dell"], "Dell", None)
    val_same, err_same = pr.valider_fusion("marques", ["Dell"], "Dell")
    assert err_same is None and val_same == (["Dell"], "Dell", None)
    assert pr.valider_fusion("marques", ["x" * 101], "Dell")[1][0] == 422
    assert pr.valider_fusion("marques", [], "Dell")[1][0] == 422
    assert pr.valider_fusion("modeles", ["L5440"], "Latitude 5440", None)[1][0] == 422
    val2, err2 = pr.valider_fusion("modeles", ["L5440"], "Latitude 5440", "Dell")
    assert err2 is None and val2 == (["L5440"], "Latitude 5440", "Dell")


def test_droits_et_confirmation_regles_parametrage():
    nouveaux = {"parametrage_lecture", "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion"}
    assert nouveaux <= set(apitoken.DROITS)
    assert nouveaux <= cr.ROLE_DROITS["informatique"]
    assert not (nouveaux & cr.ROLE_DROITS["rh"])
    for genre in cr.GENRES_PARAMETRAGE:
        assert genre in cr.DROIT_ECRITURE
        assert genre in cr.CHAMPS
        assert cr.CONTEXTE_DE[genre] == ()
        op = cr.operation_de(genre, "modifie")
        assert op in cr.OPERATIONS
        assert cr.cible_de(genre, {"liste": "types", "item_id": 7, "application_id": 3, "nature_id": 4, "cout_id": 5,
                                   "nom": "X", "code": "x", "type": "PC", "catalogue": "marques", "cible": "Dell",
                                   "demande_id": 1, "poste_id": 2, "libelle": "L", "empreinte": "a" * 64, "policy_id": 9})
    recap = cr.recapitulatif("fusion_catalogue.fusionner",
                             {"catalogue": "marques", "marque": None, "sources": ["DELL"], "cible": "Dell", "materiels": 2},
                             contexte={})
    assert any(ligne["champ"] == "cible" and ligne["valeur"] == "Dell" for ligne in recap)
    assert any(ligne["champ"] == "materiels" and ligne["valeur"] == "2" for ligne in recap)


@pytest.mark.parametrize("droit", ["parametrage_ecriture", "parametrage_suppression", "parametrage_fusion"])
def test_droits_ecriture_parametrage_exclus_rh(droit):
    eff = cr.droits_effectifs(droit, "rh", "rh,informatique")
    assert droit not in eff
    eff_it = cr.droits_effectifs(droit, "informatique", "rh,informatique")
    assert droit in eff_it
