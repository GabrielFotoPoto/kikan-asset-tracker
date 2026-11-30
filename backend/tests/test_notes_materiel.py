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

"""Tests unitaires des notes libres d'un materiel (app/notes_materiel.py) : seul le role informatique les recoit ; pour les
autres roles le champ est absent de la reponse serialisee (ni vide ni null). Les routes sont couvertes par
tests/notes_materiel_check.py."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.models import Asset, Role
from app.notes_materiel import AssetLu, actif_lu, actifs_lus, voit_notes

NOTE = "ZZ note fictive de test"


def actif(notes=NOTE):
    return Asset(id=7, type="Portable", marque="ZZ", numero_serie="ZZ-NM-1", notes=notes,
                 cree_le=datetime(2026, 1, 2), maj_le=datetime(2026, 1, 3))


def compte(role):
    return SimpleNamespace(role=role)


def serialise(lu: AssetLu) -> dict:
    return lu.model_dump(mode="json", exclude_unset=True)


@pytest.mark.parametrize("role", [Role.informatique, "informatique"])
def test_informatique_recoit_la_note(role):
    assert voit_notes(compte(role))
    assert serialise(actif_lu(actif(), compte(role)))["notes"] == NOTE


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur", Role.rh, Role.lecture, Role.demandeur, "", None])
def test_autres_roles_sans_champ_notes(role):
    assert not voit_notes(compte(role))
    assert "notes" not in serialise(actif_lu(actif(), compte(role)))


@pytest.mark.parametrize("role", ["rh", "lecture"])
def test_absence_de_note_indiscernable_d_une_note_masquee(role):
    """Pour un role sans acces, un materiel avec note et un materiel sans note donnent la meme forme de reponse."""
    avec = serialise(actif_lu(actif(NOTE), compte(role)))
    sans = serialise(actif_lu(actif(None), compte(role)))
    assert avec.keys() == sans.keys()


def test_informatique_recoit_null_si_aucune_note():
    assert serialise(actif_lu(actif(None), compte("informatique")))["notes"] is None


def test_autres_champs_inchanges_pour_un_role_sans_note():
    lu = serialise(actif_lu(actif(), compte("lecture")))
    assert lu["id"] == 7 and lu["numero_serie"] == "ZZ-NM-1" and lu["marque"] == "ZZ" and lu["statut"] == "stock"
    assert lu["cree_le"].startswith("2026-01-02")


def test_liste_filtree_element_par_element():
    lus = [serialise(x) for x in actifs_lus([actif(), actif(None)], compte("rh"))]
    assert all("notes" not in x for x in lus) and len(lus) == 2


@pytest.mark.parametrize("role", ["informatique", "rh"])
def test_valeur_historique_trop_longue_reste_lisible(role):
    """Une lecture ne repasse pas les bornes d'ecriture : une note ou une marque historiques au-dela de la limite ne
    levent pas d'erreur (sinon GET /assets repondrait 500)."""
    a = actif()
    a.notes, a.marque = "n" * 2500, "m" * 150  # au-dela des bornes (2000 et 100), comme une donnee anterieure aux bornes
    lu = serialise(actif_lu(a, compte(role)))
    assert lu["marque"] == "m" * 150
    assert ("notes" in lu) == (role == "informatique")
    assert lu.get("notes") == ("n" * 2500 if role == "informatique" else None)


def test_la_note_de_l_objet_source_n_est_pas_modifiee():
    a = actif()
    actif_lu(a, compte("lecture"))
    assert a.notes == NOTE
