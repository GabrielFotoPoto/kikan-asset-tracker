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

"""Minimum d'informations d'un materiel saisi dans l'interface (app/regles_materiel.py). Regle proposee, a valider.
Sans base de donnees ; la route (422, droits) est controlee par tests/crud_check.py. Donnees fictives."""
import pytest

from app.models import AssetBase
from app.regles_materiel import champs_manquants, message_refus


def saisie(**champs):
    return AssetBase(**champs)


def test_envoi_entierement_vide_refuse():
    assert champs_manquants(saisie()) == ["type", "num\u00e9ro de s\u00e9rie ou identifiant interne"]
    assert message_refus(saisie()) == "Champs obligatoires manquants : type ; num\u00e9ro de s\u00e9rie ou identifiant interne"


@pytest.mark.parametrize("identifiant", [
    {"numero_serie": "ZZ-SN-1"},
    {"identifiant_interne": "ZZ-PC-1"},
    {"id_externe": "glpi-42"},   # materiel importe : reste modifiable dans l'interface
])
def test_type_et_un_identifiant_suffisent(identifiant):
    assert champs_manquants(saisie(type="PC portable", **identifiant)) == []
    assert message_refus(saisie(type="PC portable", **identifiant)) is None


def test_espaces_seuls_comptent_comme_vides():
    assert champs_manquants(saisie(type="  ", numero_serie=" ", identifiant_interne="\t")) == [
        "type", "num\u00e9ro de s\u00e9rie ou identifiant interne"]


def test_marque_et_modele_ne_remplacent_pas_un_identifiant():
    assert champs_manquants(saisie(type="Ecran", marque="Fictive", modele="M1")) == ["num\u00e9ro de s\u00e9rie ou identifiant interne"]


def test_entite_non_exigee():
    assert champs_manquants(saisie(type="Ecran", numero_serie="ZZ-SN-2", entite_id=None)) == []
