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
"""Prochaine action du parcours d'arrivee (routers/arrivee.py, _prochaine_action) : chaque etape mene a la bonne page, et
"Creer la remise" ouvre la feuille de la page Remises avec le salarie deja choisi. Sans base de donnees ; la route est
couverte par tests/arrivee_check.py. Identifiants fictifs."""
import os
import secrets

# app.auth refuse de se charger sans cle de session solide : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app.routers.arrivee import _prochaine_action  # noqa: E402


@pytest.mark.parametrize("cle, remise, qui, vers", [
    ("besoins", None, "rh", "/besoins?user=42"),
    ("preparation", None, "informatique", "/besoins?user=42"),
    ("remise", 7, "informatique", "/signer/remise/7"),
    ("remise", None, "informatique", "/remises?user=42"),
    ("acces", None, "rh_ou_informatique", "/acces"),
])
def test_chaque_etape_mene_a_sa_page(cle, remise, qui, vers):
    action = _prochaine_action(cle, 42, remise)
    assert (action["etape"], action["qui"], action["vers"]) == (cle, qui, vers)


def test_creer_la_remise_designe_le_salarie_par_son_identifiant_seul():
    action = _prochaine_action("remise", 42, None)
    e_aigu = chr(0xE9)  # tests en ASCII (tests/hygiene_check.py)
    assert action["texte"] == f"Cr{e_aigu}er la remise du mat{e_aigu}riel."
    assert action["vers"] == "/remises?user=42"
    assert set(action) == {"etape", "qui", "texte", "vers"}
