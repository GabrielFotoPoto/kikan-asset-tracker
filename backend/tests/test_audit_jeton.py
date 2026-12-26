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
"""Porteur de l'identifiant du jeton (`app.audit`) : rempli par Kikan pour une ecriture, jamais garde d'une requete a l'autre."""
import contextvars
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import audit


@pytest.fixture(autouse=True)
def sans_porteur():
    audit.ouvrir_porteur_jeton(False)
    yield
    audit.ouvrir_porteur_jeton(False)


def test_une_requete_neuve_ne_garde_pas_le_jeton_de_la_precedente():
    audit.ouvrir_porteur_jeton(True)
    audit.porter_jeton(7)
    assert audit._avec_jeton("api:zz", "d") == "d jeton=7"
    audit.ouvrir_porteur_jeton(True)
    assert audit._avec_jeton("api:zz", "d") == "d"


def test_une_lecture_n_a_pas_de_porteur():
    audit.ouvrir_porteur_jeton(False)
    audit.porter_jeton(7)
    assert audit._avec_jeton("api:zz", "d") == "d"


def test_pose_dans_un_fil_du_pool_il_est_vu_par_la_requete():
    audit.ouvrir_porteur_jeton(True)
    with ThreadPoolExecutor(1) as fil:
        fil.submit(contextvars.copy_context().run, audit.porter_jeton, 7).result()
    assert audit._avec_jeton("api", None) == "jeton=7"


@pytest.mark.parametrize("acteur, detail, attendu", [
    ("api", None, "jeton=7"),
    ("api:zz", "cree=1", "cree=1 jeton=7"),
    ("api:zz", "jeton=7 lignes=2", "jeton=7 lignes=2"),
    ("api:zz", "nom = jeton=999", "nom = jeton=999 jeton=7"),
    ("api:zz", "jeton=70", "jeton=70 jeton=7"),
    ("admin", "cree=1", "cree=1"),
    ("apiculteur", "cree=1", "cree=1"),
])
def test_mention_ajoutee_a_la_fin_une_seule_fois(acteur, detail, attendu):
    audit.ouvrir_porteur_jeton(True)
    audit.porter_jeton(7)
    assert audit._avec_jeton(acteur, detail) == attendu
