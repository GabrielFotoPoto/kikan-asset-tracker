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


# --- Duplication par un assistant sous carte (issue #758 ligne 1) ---

def test_empreinte_modele_detecte_changements_et_ignore_notes():
    from datetime import date
    from app.duplication_materiel import empreinte_modele

    base = SimpleNamespace(
        id=42, type="Portable", marque="ZZ", modele="X1",
        date_achat=date(2026, 1, 10), fin_garantie=date(2029, 1, 10),
        entite_id=3, notes="Note A",
    )
    meme_avec_autre_note = SimpleNamespace(**{**base.__dict__, "notes": "Note B confidentielle"})
    assert empreinte_modele(base) == empreinte_modele(meme_avec_autre_note)

    for champ, valeur in (
        ("id", 43), ("type", "Fixe"), ("marque", "YY"), ("modele", "X2"),
        ("date_achat", date(2026, 2, 10)), ("fin_garantie", None), ("entite_id", 4),
    ):
        modifie = SimpleNamespace(**{**base.__dict__, champ: valeur})
        assert empreinte_modele(base) != empreinte_modele(modifie), champ


def test_regles_confirmation_duplication_materiel():
    import re
    from app import apitoken, confirmation_regles as r

    assert "materiel_duplication" in apitoken.DROITS
    assert "materiel_duplication" in r.ROLE_DROITS["informatique"]
    assert "materiel_duplication" not in r.ROLE_DROITS["rh"]
    assert "materiel_duplication" not in r.ROLE_DROITS["lecture"]
    assert "materiel_duplication" in r.DROITS_RESERVES_ASSISTANT
    assert r.CONFIRMABLES[("POST", "/v1/materiel/{asset_id}/duplication")] == "materiel_duplication"
    assert r.DROIT_ECRITURE["materiel_duplication"] == "materiel_duplication"
    assert r.operation_de("materiel_duplication", "cree") == "materiel_duplication.creer"
    assert r.action_clic("materiel_duplication") == "api_materiel_duplication"

    exemplaires = [{"numero_serie": f"ZZ-TEST-{i:03d}", "identifiant_interne": f"ZZ-PC-{i:03d}"} for i in range(1, 51)]
    contenu = {
        "asset_id": 12,
        "notes_copiees": False,
        "nb_exemplaires": 50,
        "statut": "stock",
        "exemplaires": exemplaires,
    }
    cible = r.cible_de("materiel_duplication", contenu)
    assert re.fullmatch(r"materiel/12/duplication/[0-9a-f]{12}", cible), cible
    assert "ZZ-TEST" not in cible

    # Reponse 202 vers l'assistant (contexte=None) : aucun champ du modele ni entite
    recap_assistant = r.recapitulatif("materiel_duplication.creer", contenu, contexte=None)
    champs_assistant = {l["champ"]: l for l in recap_assistant}
    for interdit in ("modele_resume", "type", "marque", "modele", "date_achat", "fin_garantie", "entite_code"):
        assert interdit not in champs_assistant, interdit
    assert champs_assistant["notes_copiees"]["libelle"] == "Notes copi\u00e9es"
    assert champs_assistant["notes_copiees"]["valeur"] == "non"
    assert champs_assistant["nb_exemplaires"]["valeur"] == "50"
    assert champs_assistant["statut"]["valeur"] == "stock"

    # Carte de la personne (contexte relu cote serveur) : champs du modele + tous les 50 exemplaires, sans troncature
    ctx = {
        "modele_resume": "#12 - ZZ-TEST-000",
        "type": "Portable",
        "marque": "ZZ-MARQUE",
        "modele": "ZZ-MODELE",
        "date_achat": "2026-03-02",
        "fin_garantie": "2029-03-02",
        "entite_code": "ZZ-ENT-A",
    }
    recap = r.recapitulatif("materiel_duplication.creer", contenu, contexte=ctx)
    par_champ = {l["champ"]: l for l in recap}
    assert par_champ["modele_resume"]["valeur"] == "#12 - ZZ-TEST-000"
    assert par_champ["type"]["valeur"] == "Portable"
    assert par_champ["marque"]["valeur"] == "ZZ-MARQUE"
    assert par_champ["modele"]["valeur"] == "ZZ-MODELE"
    assert par_champ["date_achat"]["valeur"] == "2026-03-02"
    assert par_champ["fin_garantie"]["valeur"] == "2029-03-02"
    assert par_champ["entite_code"]["valeur"] == "ZZ-ENT-A"
    assert par_champ["notes_copiees"]["valeur"] == "non"
    assert par_champ["nb_exemplaires"]["valeur"] == "50"
    assert par_champ["statut"]["valeur"] == "stock"
    assert par_champ["exemplaires.0"]["valeur"] == "ZZ-TEST-001 / ZZ-PC-001"
    assert par_champ["exemplaires.24"]["valeur"] == "ZZ-TEST-025 / ZZ-PC-025"
    assert par_champ["exemplaires.49"]["valeur"] == "ZZ-TEST-050 / ZZ-PC-050"
    assert "exemplaires.suite" not in par_champ
    assert not any("autres" in str(l.get("valeur") or "") for l in recap)


def test_entite_de_duplication_sans_entite_code_ni_objet_id():
    from app import confirmations
    from app.models import Asset

    class FakeSession:
        def get(self, model, pk):
            if model is Asset and pk == 12:
                return SimpleNamespace(id=12, entite_id=7)
            return None

    entite_id = confirmations.entite_de(FakeSession(), "materiel_duplication", {"asset_id": 12}, None)
    assert entite_id == 7


def test_preneurs_masque_detenteur_sans_droit_lecture():
    from app.duplication_materiel import _preneurs

    class FakeExec:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeSession:
        def __init__(self, rows):
            self._rows = rows

        def exec(self, stmt):
            return FakeExec(self._rows)

    existant = SimpleNamespace(id=99, numero_serie="ZZ-TEST-001", identifiant_interne="ZZ-SECRET-99", entite_id=1)
    session = FakeSession([existant])
    # Avec nommer_detenteur=False (assistant sans assets_lecture), meme dans le perimetre -> "" (jamais nomme)
    fn_masque = _preneurs(session, [("ZZ-TEST-001", None)], lambda e: True, nommer_detenteur=False)
    assert fn_masque("numero_serie", "zz-test-001") == ""
    # Avec nommer_detenteur=True dans le perimetre -> nomme
    fn_visible = _preneurs(session, [("ZZ-TEST-001", None)], lambda e: True, nommer_detenteur=True)
    assert fn_visible("numero_serie", "zz-test-001") == "ZZ-SECRET-99"
    # Hors perimetre -> "" meme avec nommer_detenteur=True
    fn_hors = _preneurs(session, [("ZZ-TEST-001", None)], lambda e: False, nommer_detenteur=True)
    assert fn_hors("numero_serie", "zz-test-001") == ""

