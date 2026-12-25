# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek, DeepSeek).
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

"""Reglages hors conservation illisibles : entite Kikan GLPI et periodicites des rappels.

Sans base de donnees : appsettings.get est remplace par un dictionnaire en memoire.
ASCII strict, donnees fictives uniquement.
"""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app import appsettings, glpi, mailer  # noqa: E402

EXPOSANT = "\u00b2"
GEANT = "9" * 40
ILLISIBLES = (EXPOSANT, "abc", "", "-5", GEANT)


def avec(monkeypatch, valeurs):
    monkeypatch.setattr(appsettings, "get", lambda _session, cle, defaut=None: valeurs.get(cle, defaut))


@pytest.mark.parametrize("valeur", ILLISIBLES + ("0", "9999999999"))
def test_glpi_entite_kikan_illisible_vaut_non_reglee(monkeypatch, valeur):
    avec(monkeypatch, {"glpi_entite_kikan": valeur})
    assert glpi.load_config(None).entite_kikan is None


@pytest.mark.parametrize("valeur, attendu", [("1", 1), ("12", 12), ("999999999", 999999999)])
def test_glpi_entite_kikan_valide_inchangee(monkeypatch, valeur, attendu):
    avec(monkeypatch, {"glpi_entite_kikan": valeur})
    assert glpi.load_config(None).entite_kikan == attendu


@pytest.mark.parametrize(("cle", "attribut", "defaut"), [
    ("rappel_nonrestit_sem", "nonrestit_sem", 2),
    ("rappel_purge_sem", "purge_sem", 1),
])
@pytest.mark.parametrize("valeur", ILLISIBLES)
def test_periode_relance_illisible_retombe_sur_defaut(monkeypatch, cle, attribut, defaut, valeur):
    avec(monkeypatch, {cle: valeur})
    assert getattr(mailer.load_config(None), attribut) == defaut


@pytest.mark.parametrize(("cle", "attribut"), [
    ("rappel_nonrestit_sem", "nonrestit_sem"),
    ("rappel_purge_sem", "purge_sem"),
])
@pytest.mark.parametrize(("valeur", "attendu"), [("0", 1), ("99", 12)])
def test_periode_relance_hors_bornes_prend_la_borne_la_plus_proche(monkeypatch, cle, attribut, valeur, attendu):
    avec(monkeypatch, {cle: valeur})
    assert getattr(mailer.load_config(None), attribut) == attendu


@pytest.mark.parametrize(("cle", "attribut", "valeur", "attendu"), [
    ("rappel_nonrestit_sem", "nonrestit_sem", "1", 1),
    ("rappel_nonrestit_sem", "nonrestit_sem", "2", 2),
    ("rappel_nonrestit_sem", "nonrestit_sem", "12", 12),
    ("rappel_purge_sem", "purge_sem", "1", 1),
    ("rappel_purge_sem", "purge_sem", "5", 5),
    ("rappel_purge_sem", "purge_sem", "12", 12),
])
def test_periode_relance_valide_inchangee(monkeypatch, cle, attribut, valeur, attendu):
    avec(monkeypatch, {cle: valeur})
    assert getattr(mailer.load_config(None), attribut) == attendu
