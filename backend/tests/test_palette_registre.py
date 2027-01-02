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

"""Registre de la palette Ctrl K (app/palette_registre.py) : droits par role et contrat avec la barre laterale.

Sans base de donnees. La route POST /palette, la portee par entite et le 404 du portail salarie sont couverts par
tests/search_check.py (pile de test).
"""
import re
from pathlib import Path

import pytest

from app.palette_registre import ACTIONS, INFORMATIQUE, PAGES, TOUS_LES_AGENTS, entrees_autorisees

NAV_JS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "nav.js"


def cles(reponse, groupe):
    return {e["cle"] for e in reponse[groupe]}


def test_rh_ne_voit_aucune_action_ni_page_reservee_a_l_informatique():
    rh = entrees_autorisees("rh", [])
    reservees = {e.cle for e in PAGES + ACTIONS if e.roles == INFORMATIQUE}
    assert reservees, "le registre doit contenir des entrees reservees a l'informatique"
    assert not (cles(rh, "pages") | cles(rh, "actions")) & reservees
    assert cles(rh, "actions") == {"action-salarie", "action-depart"}


def test_lecture_n_a_aucune_action():
    assert entrees_autorisees("lecture", [])["actions"] == []
    assert "page-tickets" not in cles(entrees_autorisees("lecture", ["tickets"]), "pages")


@pytest.mark.parametrize("role", ["demandeur", "", "admin", "INFORMATIQUE"])
def test_role_inconnu_ou_portail_ne_recoit_rien(role):
    assert entrees_autorisees(role, []) == {"pages": [], "actions": []}


def test_informatique_voit_les_actions_reservees():
    it = entrees_autorisees("informatique", [])
    assert {"action-ticket", "action-import", "action-materiel"} <= cles(it, "actions")


def test_filtre_ignore_casse_et_accents_et_exige_tous_les_termes():
    assert cles(entrees_autorisees("informatique", ["parametrage"]), "pages") == {"page-parametres"}
    assert cles(entrees_autorisees("informatique", ["journal", "audit"]), "pages") == {"page-journal"}
    assert cles(entrees_autorisees("informatique", ["journal", "zzz"]), "pages") == set()
    assert "action-salarie" in cles(entrees_autorisees("rh", ["embauche"]), "actions")
    assert "page-accueil" in cles(entrees_autorisees("informatique", ["tableau", "bord"]), "pages")
    assert "page-accueil" in cles(entrees_autorisees("informatique", ["aujourd"]), "pages")
    assert "page-utilisateurs" in cles(entrees_autorisees("rh", ["utilisateurs"]), "pages")
    assert "page-sorties" in cles(entrees_autorisees("rh", ["sorties"]), "pages")


def test_recherche_pluriel_page_acces():
    # Les termes au pluriel trouvent bien l'entree 'page-acces'
    assert "page-acces" in cles(entrees_autorisees("informatique", ["revues"]), "pages")
    assert "page-acces" in cles(entrees_autorisees("informatique", ["applications"]), "pages")


def test_recherche_edr_synchroniser_trouve_import():
    assert "page-import" in cles(entrees_autorisees("informatique", ["edr"]), "pages")
    assert "page-import" in cles(entrees_autorisees("informatique", ["synchroniser"]), "pages")
    assert "page-import" not in cles(entrees_autorisees("rh", ["edr"]), "pages")
    assert "page-import" not in cles(entrees_autorisees("lecture", ["synchroniser"]), "pages")


def test_destination_acces_et_revues_en_une_seule_page():
    # Lot B4 : Acces applicatifs et Revue des acces sont deux vues d'une destination unique (/acces).
    assert [e.vers for e in PAGES].count("/acces") == 1
    assert "/revues" not in {e.vers for e in PAGES}
    page = next(e for e in PAGES if e.cle == "page-acces")
    assert page.section == "Personnes"
    # La recherche retrouve la destination par son ancien nom comme par le nouveau.
    assert "page-acces" in cles(entrees_autorisees("informatique", ["revue"]), "pages")
    assert "page-acces" in cles(entrees_autorisees("lecture", ["acces"]), "pages")


def test_reponse_sans_les_roles_ni_les_synonymes():
    entree = entrees_autorisees("informatique", [])["pages"][0]
    assert set(entree) == {"cle", "libelle", "vers", "section"}
    assert entree["cle"] == "page-accueil"
    assert entree["libelle"] == "Aujourd'hui"


def test_cles_uniques_et_chemins_internes():
    toutes = PAGES + ACTIONS
    assert len({e.cle for e in toutes}) == len(toutes)
    assert all(e.vers.startswith("/") and not e.vers.startswith("//") for e in toutes)
    assert all(e.roles and e.roles <= TOUS_LES_AGENTS for e in toutes)


def _pages_de_la_barre_laterale():
    """(chemin, libelle, section, reservee a l'informatique) pour chaque entree de SECTIONS dans nav.js."""
    source = NAV_JS.read_text(encoding="utf-8")
    sections = source[source.index("export const SECTIONS"):source.index("export const visible")]
    # Decoupe par entete d'espace (`{ id: ..., label: ...`) : le corps d'un espace peut contenir des tableaux
    # imbriques (vues: [...]), qu'un findall borne aux seuls crochets tronquerait a la premiere fermeture.
    morceaux = re.split(r'\{ id: "[^"]+", label: "([^"]+)"', sections)
    item_re = re.compile(r'\{ to: "([^"]+)", label: "([^"]+)"([^}]*)\}')
    resultat = set()
    for section, corps in zip(morceaux[1::2], morceaux[2::2]):
        for to, label, reste in item_re.findall(corps):
            resultat.add((to, label, section, "roles: IT" in reste))
    return resultat


@pytest.mark.skipif(not NAV_JS.exists(), reason="depot partiel : nav.js absent")
def test_contrat_pages_alignees_sur_la_barre_laterale():
    barre = _pages_de_la_barre_laterale()
    assert len(barre) > 15
    registre = {(e.vers, e.libelle, e.section, e.roles == INFORMATIQUE) for e in PAGES if e.section}
    assert registre == barre
