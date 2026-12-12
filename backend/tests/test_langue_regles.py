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

"""Langue de l'instance (#539, lot L2) : liste blanche, valeur par defaut, repli sur une valeur corrompue.
Sans base de donnees ; la route est couverte sur pile Docker par tests/branding_check.py (droits, validation, audit) et tests/security_check.py (demandeur)."""
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from sqlalchemy.dialects import postgresql

from app.langue import CLE_LANGUE, LANGUE_DEFAUT, LANGUES, LangueIn, langue_instance, requete_ecrire_langue


class FauxSession:
    """Remplace la session : seule la lecture d'une ligne Setting est utilisee."""

    def __init__(self, valeur=None, presente=True):
        self.ligne = SimpleNamespace(value=valeur) if presente else None
        self.cles_lues = []

    def get(self, modele, cle):
        self.cles_lues.append(cle)
        return self.ligne


def test_langues_autorisees_et_defaut():
    assert LANGUES == ("fr", "en")
    assert LANGUE_DEFAUT == "fr"


def test_sans_reglage_la_langue_est_le_francais():
    session = FauxSession(presente=False)
    assert langue_instance(session) == "fr"
    assert session.cles_lues == [CLE_LANGUE]


@pytest.mark.parametrize("valeur", ["fr", "en"])
def test_langue_enregistree_renvoyee(valeur):
    assert langue_instance(FauxSession(valeur)) == valeur


@pytest.mark.parametrize("valeur", ["de", "", None, "EN", "en-GB", "../etc", "<script>"])
def test_valeur_corrompue_en_base_retombe_sur_le_francais(valeur):
    assert langue_instance(FauxSession(valeur)) == "fr"


@pytest.mark.parametrize("valeur", ["fr", "en"])
def test_entree_valide(valeur):
    assert LangueIn(langue=valeur).langue == valeur


@pytest.mark.parametrize("valeur", ["de", "", None, "EN", "fr-FR", 1, ["en"]])
def test_entree_hors_liste_blanche_refusee(valeur):
    with pytest.raises(ValidationError):
        LangueIn(langue=valeur)


def test_ecriture_en_upsert_atomique():
    sql = str(requete_ecrire_langue("en").compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (key) DO UPDATE" in sql
    assert sql.startswith("INSERT INTO settings")


def test_entree_sans_champ_refusee():
    with pytest.raises(ValidationError):
        LangueIn()
