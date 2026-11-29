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

"""Translitteration des ligatures et des lettres que NFKD ne decompose pas (app/accents.py, LIGATURES) et des replis qui
l'utilisent : nom des PDF scelles et acronymes (docname), catalogue du materiel (asset_catalog), postes, identifiant GLPI.
Fonctions pures, noms fictifs ; caracteres non ASCII en sequences d'echappement (fichier en ASCII)."""
import os
import secrets
from types import SimpleNamespace

import pytest

# app.glpi charge l'authentification, qui exige une cle de session : cle jetable propre a ce test (comme test_connexion_uniforme).
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app.accents import LIGATURES, replier, translitterer  # noqa: E402
from app.asset_catalog import fold  # noqa: E402
from app.docname import acronyme_defaut, ascii_maj  # noqa: E402
from app.glpi import login_for  # noqa: E402
from app.postes import cle  # noqa: E402

AE, OE, OE_MAJ, ESZETT, L_BARRE, O_BARRE = "\u00e6", "\u0153", "\u0152", "\u00df", "\u0141", "\u00f8"
E_AIGU, E_GRAVE = "\u00e9", "\u00e8"


@pytest.mark.parametrize("entree,attendu", [
    ("L" + AE + "titia", "Laetitia"),
    ("B" + OE + "uf", "Boeuf"),
    (OE_MAJ + "dipe", "OEdipe"),
    ("Stra" + ESZETT + "e", "Strasse"),
    (L_BARRE + "ukasz", "Lukasz"),
    ("S" + O_BARRE + "ren", "Soren"),
    ("H" + E_AIGU + "l" + E_GRAVE + "ne", "Helene"),
    ("", ""),
    (None, ""),
])
def test_translitterer(entree, attendu):
    assert translitterer(entree) == attendu


def test_table_de_lettres_non_ascii_vers_ascii():
    assert all(not c.isascii() and v.isascii() and v for c, v in LIGATURES.items())


def test_nom_de_pdf_ne_perd_plus_la_ligature():
    # Avant : "L-TITIA" (la ligature etait remplacee par un tiret).
    assert ascii_maj("L" + AE + "titia") == "LAETITIA"
    assert ascii_maj("C" + OE + "ur de " + L_BARRE + "odz") == "COEUR-DE-LODZ"


def test_acronyme_avec_ligature():
    assert acronyme_defaut("L" + AE + "titia", OE_MAJ + "uvre") == "LOE"
    assert acronyme_defaut(L_BARRE + "ukasz", "Nowak") == "LNO"


def test_catalogue_du_materiel_rapproche_ligature_et_lettres():
    assert fold("C" + OE + "ur") == fold("coeur") == "coeur"
    assert fold("Stra" + ESZETT + "e") == fold("strasse")


def test_cle_de_poste_rapproche_ligature_et_lettres():
    assert cle("Ma" + OE + "uvre") == cle("maoeuvre")


def test_identifiant_glpi_garde_la_ligature_developpee():
    user = SimpleNamespace(email=None, prenom="L" + AE + "titia", nom="B" + OE + "uf")
    assert login_for(user, set()) == "laetitia.boeuf"


def test_replier_inchange_pour_rester_identique_au_sql():
    # translate() en SQL remplace un caractere par un caractere : replier garde la ligature (comportement documente de #267).
    assert replier("B" + OE + "uf") == "b" + OE + "uf"
