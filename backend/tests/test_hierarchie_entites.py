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
"""Tests unitaires du controle de l'entite parente (app/hierarchie_entites.py), commun a l'ecran et a l'import.

Sans base de donnees : la recherche par code est un dictionnaire d'entites fictives. Les routes reelles sont couvertes par
tests/perimetre_parc_check.py sur la pile de test.
"""
from dataclasses import dataclass

import pytest

from app.hierarchie_entites import BOUCLE, PROPRE_PARENT, motif_parent_invalide


@dataclass
class EntiteFictive:
    id: int
    code: str
    code_parent: str | None = None


def recherche(*entites):
    par_code = {e.code: e for e in entites}
    return par_code.get


GROUPE = EntiteFictive(1, "GROUPE")
FILIALE = EntiteFictive(2, "FILIALE", "GROUPE")
ATELIER = EntiteFictive(3, "ATELIER", "FILIALE")
ARBRE = recherche(GROUPE, FILIALE, ATELIER)


@pytest.mark.parametrize("code_parent", [None, ""])
def test_sans_parente_toujours_accepte(code_parent):
    assert motif_parent_invalide("NOUVELLE", code_parent, None, ARBRE) is None


@pytest.mark.parametrize("code_parent", ["GROUPE", "FILIALE", "ATELIER"])
def test_creation_sous_une_parente_existante(code_parent):
    assert motif_parent_invalide("NOUVELLE", code_parent, None, ARBRE) is None


def test_parente_inconnue_refusee_avec_le_seul_code_saisi():
    assert motif_parent_invalide("NOUVELLE", "FANTOME", None, ARBRE) == "Entit\u00e9 parente inconnue : FANTOME"


@pytest.mark.parametrize("own_id", [None, 2])
def test_propre_parent_refuse(own_id):
    assert motif_parent_invalide("FILIALE", "FILIALE", own_id, ARBRE) == PROPRE_PARENT


def test_modification_sous_une_descendante_refusee():
    assert motif_parent_invalide("GROUPE", "ATELIER", 1, ARBRE) == BOUCLE


def test_modification_sous_une_entite_d_une_autre_branche_acceptee():
    autre = EntiteFictive(4, "AUTRE")
    assert motif_parent_invalide("FILIALE", "AUTRE", 2, recherche(GROUPE, FILIALE, ATELIER, autre)) is None


def test_modification_avec_changement_de_code_sous_une_descendante_refusee():
    assert motif_parent_invalide("GROUPE-2", "ATELIER", 1, ARBRE) == BOUCLE


def test_creation_fermant_une_boucle_sur_un_code_attendu_refusee():
    """Donnees anciennes : ORPHELINE designe un parent X qui n'existe pas encore ; creer X sous ORPHELINE ferait une boucle."""
    orpheline = EntiteFictive(5, "ORPHELINE", "X")
    assert motif_parent_invalide("X", "ORPHELINE", None, recherche(orpheline)) == BOUCLE


def test_boucle_deja_en_base_ne_bloque_pas_le_controle():
    """Une boucle ancienne entre deux autres entites ne fait pas tourner le controle sans fin."""
    a, b = EntiteFictive(6, "A", "B"), EntiteFictive(7, "B", "A")
    assert motif_parent_invalide("NOUVELLE", "A", None, recherche(a, b)) is None


def test_chaine_orpheline_acceptee():
    """Une parente dont la propre parente n'existe plus reste une parente valable (pas de boucle)."""
    assert motif_parent_invalide("NOUVELLE", "ORPH", None, recherche(EntiteFictive(8, "ORPH", "DISPARUE"))) is None
