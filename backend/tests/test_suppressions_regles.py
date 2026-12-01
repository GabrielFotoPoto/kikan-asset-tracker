# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Tests unitaires (sans base) des regles de suppressions et reforme /v1 (lot 1b)."""
import pytest

from app import confirmation_regles as conf_regles
from app import suppressions_regles as r


def test_droits_reserves_a_informatique_uniquement():
    assert r.DROITS == frozenset({
        "salaries_suppression",
        "materiel_suppression",
        "materiel_reforme",
        "pieces_jointes_tickets_suppression",
    })
    assert r.DROITS <= conf_regles.ROLE_DROITS["informatique"]
    assert not (r.DROITS & conf_regles.ROLE_DROITS["rh"])
    assert not (r.DROITS & conf_regles.ROLE_DROITS["lecture"])


@pytest.mark.parametrize("profil,attendu", [
    ("informatique", None),
    ("rh", 403),
    ("lecture", 403),
    ("outil", 403),
    ("", 403),
])
def test_refus_role(profil, attendu):
    res = r.refus_role(profil)
    if attendu is None:
        assert res is None
    else:
        assert res is not None and res[0] == attendu


def test_ids_uniques_et_empreinte_deterministe():
    assert r.ids_uniques([3, 1, 3, 2, 1]) == [3, 1, 2]
    assert r.empreinte_ids([1, 2, 3]) == r.empreinte_ids([3, 1, 2, 2])
    assert r.empreinte_ids([1, 2]) != r.empreinte_ids([1, 3])
    assert len(r.empreinte_ids([1, 2])) == 12


def test_cibles_sans_donnee_personnelle():
    assert r.cible_de(r.SALARIE_SUPPRESSION, {"user_id": 42}) == "salaries/42"
    assert r.cible_de(r.MATERIEL_SUPPRESSION, {"asset_id": 17}) == "materiel/17"
    assert r.cible_de(r.PIECE_JOINTE_SUPPRESSION, {"reference": "tkt-2026-0001", "pj_id": 9}) == (
        "tickets/TKT-2026-0001/pieces-jointes/9"
    )
    cible_lot = r.cible_de(r.SALARIES_SUPPRESSION_LOT, {"ids": [10, 20]})
    assert cible_lot.startswith("salaries/suppression-lot/")
    assert cible_lot == r.cible_de(r.SALARIES_SUPPRESSION_LOT, {"ids": [20, 10]})


def test_champs_minimises_sans_nom_ni_nom_fichier():
    interdits = {"nom", "prenom", "email", "matricule", "display_name", "nom_fichier"}
    for genre, champs in r.CHAMPS.items():
        noms = {c for c, _ in champs}
        assert not (noms & interdits), f"{genre} expose un champ interdit : {noms & interdits}"


def test_lignes_detail_lot_plafonnees_a_25():
    elements = [{"id": i, "statut": "actif", "entite_code": "SIEGE"} for i in range(1, 31)]
    refus = [{"id": 100 + i, "raison": "Deja utilise"} for i in range(1, 29)]
    contenu = {"ids": list(range(1, 59)), "a_supprimer": 30, "refuses": 28, "tickets_a_purger": 0,
               "elements": elements, "refus_details": refus}
    lignes = r.lignes_detail_lot(r.SALARIES_SUPPRESSION_LOT, contenu)
    champs = [l["champ"] for l in lignes]
    assert "elements.24" in champs and "elements.25" not in champs
    assert any(l["champ"] == "elements.suite" and l["valeur"] == "+ 5 autres" for l in lignes)
    assert "refus.24" in champs and "refus.25" not in champs
    assert any(l["champ"] == "refus.suite" and l["valeur"] == "+ 3 autres" for l in lignes)


def test_recapitulatif_lot_via_confirmation_regles():
    contenu = {
        "ids": [1, 2],
        "a_reformer": 1,
        "refuses": 1,
        "elements": [{"id": 1, "identifiant_interne": "PC-01", "type": "PC", "statut": "stock", "entite_code": "ENT1"}],
        "refus_details": [{"id": 2, "identifiant": "PC-02", "raison": "Deja reforme"}],
    }
    lignes = conf_regles.recapitulatif("materiel_reforme_lot.reformer", contenu, contexte={})
    champs = {l["champ"]: l["valeur"] for l in lignes}
    assert champs["a_reformer"] == "1"
    assert champs["refuses"] == "1"
    assert "PC-01" in champs["elements.0"]
    assert "PC-02" in champs["refus.0"]


def test_coherence_generale_avec_confirmation_regles():
    for genre in r.GENRES:
        assert genre in conf_regles.DROIT_ECRITURE
        assert genre in conf_regles.ESPACE_CIBLE
        assert genre in conf_regles.ACTION_CLIC
        assert genre in conf_regles.CHAMPS
        assert conf_regles.operation_de(genre, "supprime") in conf_regles.OPERATIONS
