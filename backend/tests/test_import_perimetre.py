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

"""Tests unitaires des regles de perimetre de l'import (app/importer.py) : motif de refus d'une ligne, creation d'entite,
lot hors perimetre.

Sans base de donnees. Portee fictive qui reproduit Scope.allows (app.scope n'est pas importe : il charge l'authentification).
L'import et l'annulation reels sont couverts par tests/perimetre_parc_check.py sur la pile de test.
"""
from dataclasses import dataclass

import pytest

from app.importer import REFUS_ENTITE_PORTEE_LIMITEE, contient_hors_perimetre, refus_creation_entite, refus_entite


@dataclass(frozen=True)
class PorteeFictive:
    globale: bool
    ids: frozenset = frozenset()

    def allows(self, entite_id):
        return self.globale or (entite_id is not None and entite_id in self.ids)


GLOBALE = PorteeFictive(True)
LIMITEE = PorteeFictive(False, frozenset({1, 2}))
VIDE = PorteeFictive(False)


# --- refus_entite : motif d'une ligne ---

@pytest.mark.parametrize("portee", [GLOBALE, LIMITEE, VIDE])
def test_entite_inconnue_refusee_pour_tous(portee):
    assert refus_entite(portee, "FILIALE-X", None) == "entit\u00e9 inconnue: FILIALE-X"


def test_compte_global_accepte_toute_entite_et_l_absence_d_entite():
    assert refus_entite(GLOBALE, "FILIALE-B", 9) is None
    assert refus_entite(GLOBALE, None, None) is None


@pytest.mark.parametrize("entite_id", [1, 2])
def test_compte_limite_accepte_son_perimetre(entite_id):
    assert refus_entite(LIMITEE, "FILIALE-A", entite_id) is None


def test_compte_limite_refuse_une_entite_hors_perimetre_avec_son_code():
    assert refus_entite(LIMITEE, "FILIALE-B", 9) == "entit\u00e9 hors de votre p\u00e9rim\u00e8tre: FILIALE-B"


def test_compte_limite_exige_une_entite():
    assert refus_entite(LIMITEE, None, None) == "code_entite obligatoire: une entit\u00e9 de votre p\u00e9rim\u00e8tre est requise"


def test_compte_sans_perimetre_refuse_tout():
    assert refus_entite(VIDE, "FILIALE-A", 1) == "entit\u00e9 hors de votre p\u00e9rim\u00e8tre: FILIALE-A"
    assert refus_entite(VIDE, None, None) is not None


def test_le_motif_ne_revele_rien_d_autre_que_le_code_saisi():
    motif = refus_entite(LIMITEE, "FILIALE-B", 9)
    assert "9" not in motif


# --- refus_creation_entite : import des entites ---

def test_compte_global_peut_creer_des_entites():
    assert refus_creation_entite(GLOBALE) is None


@pytest.mark.parametrize("portee", [LIMITEE, VIDE])
def test_compte_limite_ou_sans_perimetre_ne_cree_pas_d_entite(portee):
    assert refus_creation_entite(portee) == REFUS_ENTITE_PORTEE_LIMITEE


def test_le_refus_de_creation_d_entite_ne_nomme_aucune_entite():
    assert REFUS_ENTITE_PORTEE_LIMITEE == "cr\u00e9ation d'entit\u00e9 r\u00e9serv\u00e9e aux comptes \u00e0 port\u00e9e globale"


# --- contient_hors_perimetre : lot d'import ---

def test_lot_entierement_dans_le_perimetre():
    assert contient_hors_perimetre(LIMITEE, [1, 2, 1]) is False


def test_lot_avec_un_element_hors_perimetre():
    assert contient_hors_perimetre(LIMITEE, [1, 9]) is True


def test_element_sans_entite_hors_perimetre_d_un_compte_limite():
    assert contient_hors_perimetre(LIMITEE, [1, None]) is True


def test_compte_global_jamais_hors_perimetre():
    assert contient_hors_perimetre(GLOBALE, [1, 9, None]) is False


def test_lot_vide_jamais_hors_perimetre():
    assert contient_hors_perimetre(LIMITEE, []) is False
    assert contient_hors_perimetre(VIDE, []) is False
