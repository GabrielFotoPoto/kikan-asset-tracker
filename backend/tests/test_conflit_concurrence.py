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
"""Quelles erreurs de base sont un conflit d'ecritures reessayable, et ce que la reponse et le journal en disent."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from app import conflit_concurrence as cc
from app.main import conflit_concurrence_handler

SECRET = "zz-valeur-fictive@exemple.test"


def erreur(pgcode):
    orig = Exception("detail " + SECRET)
    orig.pgcode = pgcode
    return OperationalError("UPDATE users SET email=%(email)s", {"email": SECRET}, orig)


def requete():
    return SimpleNamespace(method="PUT", scope={"route": SimpleNamespace(path="/users/{user_id}")})


@pytest.mark.parametrize("pgcode", ["40P01", "40001"])
def test_interblocage_et_serialisation_repondent_409_sans_sql_ni_valeur(pgcode, caplog):
    reponse = asyncio.run(conflit_concurrence_handler(requete(), erreur(pgcode)))
    assert reponse.status_code == 409
    assert json.loads(reponse.body) == {"detail": cc.MESSAGE, "code": cc.CODE}
    assert pgcode in caplog.text and SECRET not in caplog.text and "UPDATE" not in caplog.text


@pytest.mark.parametrize("pgcode", ["55P03", "23505", "22001", "57014", None])
def test_toute_autre_erreur_de_base_reste_inchangee(pgcode):
    exc = erreur(pgcode)
    assert not cc.est_conflit(exc)
    with pytest.raises(OperationalError) as leve:
        asyncio.run(conflit_concurrence_handler(requete(), exc))
    assert leve.value is exc


def test_element_de_lot_conflit_distinct_de_la_donnee_non_traitable():
    assert cc.refus_element(erreur("40P01")) == {"message": cc.MESSAGE, "code": cc.CODE}
    assert cc.refus_element(erreur("22001")) == {"message": "Donn\u00e9es non traitables"}
    assert cc.refus_element(ValueError("x")) == {"message": "Donn\u00e9es non traitables"}
