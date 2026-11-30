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

"""Perimetre de GET /tickets/materiel-salarie/{user_id} : un compte limite a une entite ne voit ni un salarie hors de son
perimetre (404, comme un inexistant) ni le materiel d'une entite hors perimetre. Sans base de donnees : la session SQL est
remplacee par un objet qui renvoie les salaries voulus, la lecture des detentions par une liste fictive. Le controle reel
(roles, pile de test) est dans tests/tickets_check.py. Donnees fictives uniquement."""
import os
import secrets
from types import SimpleNamespace

# app.auth refuse de se charger sans cle de session solide hors developpement : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app.models import User  # noqa: E402
from app.routers import tickets as route_tickets  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402

ENTITE_A, ENTITE_B = 1, 2
LIMITE_A = Scope(False, frozenset({ENTITE_A}))
SALARIE_A = SimpleNamespace(id=10, entite_id=ENTITE_A)
SALARIE_B = SimpleNamespace(id=20, entite_id=ENTITE_B)
SALARIE_SANS_ENTITE = SimpleNamespace(id=30, entite_id=None)
CHAMPS = {"id", "identifiant_interne", "type", "marque", "modele", "numero_serie"}


def materiel(ident, entite_id):
    return SimpleNamespace(id=ident, entite_id=entite_id, identifiant_interne=f"ZZ-ID-{ident}", type="ZZ portable",
                           marque="ZZ", modele=f"M{ident}", numero_serie=f"ZZ-SN-{ident}", notes="note fictive")


DETENU = {SALARIE_A.id: [materiel(1, ENTITE_A), materiel(2, ENTITE_B), materiel(3, None)],
          SALARIE_B.id: [materiel(4, ENTITE_B)], SALARIE_SANS_ENTITE.id: [materiel(5, None)]}


class SessionFactice:
    def get(self, modele, ident):
        salaries = {s.id: s for s in (SALARIE_A, SALARIE_B, SALARIE_SANS_ENTITE)}
        return salaries.get(ident) if modele is User else None


@pytest.fixture(autouse=True)
def detentions_fictives(monkeypatch):
    monkeypatch.setattr(route_tickets, "actifs_detenus_salarie",
                        lambda _session, user_id: [(asset, None) for asset in DETENU.get(user_id, [])])


def lire(user_id, scope):
    return route_tickets.get_materiel_salarie_it(user_id, session=SessionFactice(), scope=scope)


def test_compte_limite_voit_le_materiel_de_son_perimetre_seulement():
    assert [m["id"] for m in lire(SALARIE_A.id, LIMITE_A)] == [1]


def test_reponse_sans_champ_superflu():
    assert all(set(m) == CHAMPS for m in lire(SALARIE_A.id, LIMITE_A))


@pytest.mark.parametrize("user_id", [SALARIE_B.id, SALARIE_SANS_ENTITE.id])
def test_salarie_hors_perimetre_introuvable_comme_un_inexistant(user_id):
    with pytest.raises(HTTPException) as hors:
        lire(user_id, LIMITE_A)
    with pytest.raises(HTTPException) as inexistant:
        lire(999999, LIMITE_A)
    assert hors.value.status_code == inexistant.value.status_code == 404
    assert hors.value.detail == inexistant.value.detail


def test_portee_vide_ne_voit_aucun_salarie():
    with pytest.raises(HTTPException) as refus:
        lire(SALARIE_A.id, Scope(False))
    assert refus.value.status_code == 404


def test_compte_global_voit_tout_le_materiel_detenu():
    assert [m["id"] for m in lire(SALARIE_A.id, GLOBAL)] == [1, 2, 3]
    assert [m["id"] for m in lire(SALARIE_SANS_ENTITE.id, GLOBAL)] == [5]
