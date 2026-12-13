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

"""Palette Ctrl K : champ optionnel `groupes` (formulaire de ticket) : validation et groupes lus (app/routers/palette.py).

Sans base de donnees. La portee par entite et la forme de la reponse sont couvertes
par tests/search_check.py (pile de test). La recherche est une lecture : /palette est dans LECTURES_PAR_POST (main.py), donc absente du journal d'audit ;
les refus d'acces (401/403, 404 du portail) y restent traces (middleware audit_and_headers, main.py).
"""
import os
import secrets

import pytest
from pydantic import ValidationError

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app.models import Asset, Ticket, User
from app.recherche import rechercher_pour_choisir
from app.routers.palette import DemandePalette
from app.scope import GLOBAL


def test_sans_groupes_la_demande_est_inchangee():
    demande = DemandePalette(q="mar")
    assert demande.groupes is None
    assert demande.limit == 5


@pytest.mark.parametrize("groupes", [["utilisateurs"], ["materiel"], ["utilisateurs", "materiel"]])
def test_groupes_connus_acceptes(groupes):
    assert DemandePalette(q="mar", groupes=groupes).groupes == groupes


@pytest.mark.parametrize("groupes", [["tickets"], ["utilisateurs", "inconnu"], [], "utilisateurs", [1]])
def test_groupes_inconnus_ou_mal_formes_refuses(groupes):
    with pytest.raises(ValidationError):
        DemandePalette(q="mar", groupes=groupes)


class _SessionEspion:
    """Session factice : note les tables lues par chaque requete, ne renvoie aucune ligne."""

    def __init__(self):
        self.tables = set()

    def exec(self, requete):
        self.tables |= {t.name for t in requete.get_final_froms()}
        return type("Vide", (), {"all": lambda self: []})()


@pytest.mark.parametrize("groupes, lues", [
    ({"utilisateurs"}, {User.__tablename__}),
    ({"materiel"}, {Asset.__tablename__}),
    ({"utilisateurs", "materiel"}, {User.__tablename__, Asset.__tablename__}),
])
def test_seuls_les_groupes_demandes_sont_lus(groupes, lues):
    session = _SessionEspion()
    rechercher_pour_choisir(session, GLOBAL, ["mar"], 5, groupes)
    assert session.tables == lues
    assert Ticket.__tablename__ not in session.tables


def test_terme_trop_court_ne_lit_rien():
    session = _SessionEspion()
    assert rechercher_pour_choisir(session, GLOBAL, [], 5, {"utilisateurs", "materiel"}) == {"utilisateurs": [], "materiel": []}
    assert session.tables == set()


def test_la_recherche_de_la_palette_est_une_lecture_absente_du_journal_d_audit():
    from app.main import LECTURES_PAR_POST
    assert "/palette" in LECTURES_PAR_POST
