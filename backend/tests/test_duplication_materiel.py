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

"""Tests unitaires de la duplication de materiel (app/duplication_materiel.py), sans base de donnees.

La creation reelle, les droits, le perimetre et le journal sont couverts par tests/duplication_materiel_check.py (pile de test).
"""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.duplication_materiel import (DuplicationIn, LIGNE_VIDE, LignesInvalides, SOURCE_SANS_TYPE, controler_lignes,
                                      dupliquer, refus_lignes, trace)


def libre(champ, valeur):
    return None


def pris_par(*, serie=None, interne=None):
    """Fausse recherche : serie / interne = {valeur en minuscules: nom ('' : non nommable)}."""
    table = {"numero_serie": serie or {}, "identifiant_interne": interne or {}}
    return lambda champ, valeur: table[champ].get(valeur)


def test_lignes_valides_sans_erreur():
    assert controler_lignes([("DEMO-SN-2", None), (None, "DEMO-PC-3"), ("DEMO-SN-4", "DEMO-PC-4")], libre) == []


def test_ligne_vide_refusee_avec_son_numero():
    assert controler_lignes([("DEMO-SN-2", None), (None, None)], libre) == [
        {"ligne": 2, "champ": "numero_serie", "erreur": LIGNE_VIDE}]


def test_numero_deja_utilise_nomme_son_detenteur():
    erreurs = controler_lignes([("DEMO-SN-1", None)], pris_par(serie={"demo-sn-1": "DEMO-PC-001"}))
    assert erreurs == [{"ligne": 1, "champ": "numero_serie", "erreur": "D\u00e9j\u00e0 utilis\u00e9 par DEMO-PC-001."}]


def test_detenteur_hors_perimetre_non_nomme():
    erreurs = controler_lignes([(None, "DEMO-PC-9")], pris_par(interne={"demo-pc-9": ""}))
    assert erreurs == [{"ligne": 1, "champ": "identifiant_interne", "erreur": "D\u00e9j\u00e0 utilis\u00e9."}]


def test_doublon_dans_la_saisie_insensible_a_la_casse():
    erreurs = controler_lignes([("DEMO-SN-5", None), ("demo-sn-5", None), (None, "DEMO-PC-5"), (None, "demo-pc-5")], libre)
    assert [(e["ligne"], e["champ"], e["erreur"]) for e in erreurs] == [
        (2, "numero_serie", "D\u00e9j\u00e0 saisi \u00e0 la ligne 1."), (4, "identifiant_interne", "D\u00e9j\u00e0 saisi \u00e0 la ligne 3.")]


def test_meme_valeur_en_serie_et_en_interne_n_est_pas_un_doublon():
    assert controler_lignes([("DEMO-X", "DEMO-X")], libre) == []


def test_toutes_les_erreurs_sont_rendues_pas_seulement_la_premiere():
    erreurs = controler_lignes([(None, None), ("DEMO-SN-1", None), ("DEMO-SN-1", None)], pris_par(serie={"demo-sn-1": "A"}))
    assert [e["ligne"] for e in erreurs] == [1, 2, 3]


@pytest.mark.parametrize("n, valide", [(0, False), (1, True), (50, True), (51, False)])
def test_nombre_d_exemplaires_de_1_a_50(n, valide):
    corps = {"exemplaires": [{"numero_serie": f"DEMO-SN-{i}"} for i in range(n)]}
    if valide:
        assert len(DuplicationIn(**corps).exemplaires) == n
    else:
        with pytest.raises(ValidationError):
            DuplicationIn(**corps)


def test_notes_non_copiees_par_defaut_et_champ_inconnu_refuse():
    assert DuplicationIn(exemplaires=[{"numero_serie": "DEMO-SN-1"}]).copier_notes is False
    with pytest.raises(ValidationError):
        DuplicationIn(exemplaires=[{"numero_serie": "DEMO-SN-1", "statut": "affecte"}])
    with pytest.raises(ValidationError):
        DuplicationIn(exemplaires=[{"numero_serie": "DEMO-SN-1", "id_externe": "X"}])


def test_valeur_trop_longue_refusee():
    with pytest.raises(ValidationError):
        DuplicationIn(exemplaires=[{"numero_serie": "x" * 101}])


def test_modele_sans_type_refuse_avant_toute_lecture_de_la_base():
    modele = SimpleNamespace(type="  ")
    with pytest.raises(HTTPException) as exc:
        dupliquer(None, modele, DuplicationIn(exemplaires=[{"numero_serie": "DEMO-SN-1"}]), permet=lambda e: True, source="manuel")
    assert exc.value.status_code == 409 and exc.value.detail == SOURCE_SANS_TYPE


def test_refus_422_porte_le_detail_et_les_lignes():
    reponse = refus_lignes(LignesInvalides([{"ligne": 3, "champ": "numero_serie", "erreur": "D\u00e9j\u00e0 utilis\u00e9."}]))
    corps = json.loads(reponse.body)
    assert reponse.status_code == 422
    assert corps["lignes"][0]["ligne"] == 3 and corps["detail"].startswith("1 ligne \u00e0 corriger")


def test_trace_sans_numero_de_serie_ni_note():
    modele = SimpleNamespace(id=7)
    crees = [SimpleNamespace(id=11, numero_serie="DEMO-SN-SECRET"), SimpleNamespace(id=12, numero_serie="DEMO-SN-2")]
    detail = trace(modele, crees, True)
    assert "assets/7" in detail and "11,12" in detail and "notes copi\u00e9es" in detail
    assert "DEMO-SN" not in detail
