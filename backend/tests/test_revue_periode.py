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

"""Tests unitaires de la periode de revue des droits d'acces (app/revue_periode.py) : mois calendaires, etats, rappel,
reference SMSI, detail d'audit. Sans base de donnees ; route, droits, audit et rappels sont dans tests/revue_check.py."""
from datetime import date, datetime

import pytest

from app import revue_periode as rp

AUJOURDHUI = date(2026, 11, 29)


@pytest.mark.parametrize("depart, mois, attendu", [
    (date(2026, 9, 15), 3, date(2026, 12, 15)),
    (date(2026, 9, 15), 12, date(2027, 9, 15)),
    (date(2026, 8, 31), 6, date(2027, 2, 28)),     # fin de mois ramenee au dernier jour
    (date(2027, 8, 31), 6, date(2028, 2, 29)),     # annee bissextile
    (date(2028, 2, 29), 12, date(2029, 2, 28)),
    (date(2026, 1, 31), 1, date(2026, 2, 28)),
    (date(2026, 12, 10), 1, date(2027, 1, 10)),    # passage d'annee
])
def test_mois_calendaires(depart, mois, attendu):
    assert rp.ajouter_mois(depart, mois) == attendu


def test_periode_par_defaut_et_valeurs_inattendues():
    assert rp.PERIODES_MOIS == (1, 3, 6, 12)
    assert rp.lire_periode(None) == 12
    assert rp.lire_periode("3") == 3
    for inattendue in ("2", "24", "abc", "", "0"):
        assert rp.lire_periode(inattendue) == 12


def test_revue_complete_seulement_sans_case_cochee():
    assert rp.est_complete(None)
    assert rp.est_complete({"entites": [], "applications": []})
    assert not rp.est_complete({"entites": [3], "applications": []})
    assert not rp.est_complete({"entites": [], "applications": [7]})


@pytest.mark.parametrize("echeance, en_cours, code, jours", [
    (date(2027, 9, 15), False, "a_jour", 290),
    (date(2026, 12, 6), False, "bientot_due", 7),    # 7 jours pile : preavis
    (date(2026, 12, 7), False, "a_jour", 8),
    (date(2026, 11, 29), False, "bientot_due", 0),   # le jour meme : pas encore en retard
    (date(2026, 10, 15), False, "en_retard", -45),
    (None, False, "aucune", None),
    (date(2026, 10, 15), True, "en_cours", -45),     # une revue en cours prime sur le retard
])
def test_etats(echeance, en_cours, code, jours):
    assert rp.etat(echeance, AUJOURDHUI, en_cours) == {"etat": code, "jours_restants": jours}


def test_rappel_a_partir_de_sept_jours_avant():
    assert rp.rappel_du(None, AUJOURDHUI)
    assert rp.rappel_du(date(2026, 12, 6), AUJOURDHUI)
    assert not rp.rappel_du(date(2026, 12, 7), AUJOURDHUI)
    assert rp.rappel_du(date(2026, 10, 1), AUJOURDHUI)


def test_date_limite_proposee():
    assert rp.date_limite_proposee(date(2026, 12, 15), AUJOURDHUI) == date(2026, 12, 15)
    assert rp.date_limite_proposee(date(2026, 10, 15), AUJOURDHUI) == date(2026, 12, 29)
    assert rp.date_limite_proposee(AUJOURDHUI, AUJOURDHUI) == date(2026, 12, 29)
    assert rp.date_limite_proposee(None, AUJOURDHUI) == date(2026, 12, 29)


def test_reference_smsi():
    assert rp.nettoyer_reference(None) is None
    assert rp.nettoyer_reference("   ") is None
    assert rp.nettoyer_reference("  PSSI v4, section 5.18 ") == "PSSI v4, section 5.18"
    assert rp.nettoyer_reference("x" * 100) == "x" * 100
    with pytest.raises(rp.ReferenceInvalide):
        rp.nettoyer_reference("x" * 101)
    with pytest.raises(rp.ReferenceInvalide):
        rp.nettoyer_reference("PSSI" + chr(10) + "v4")
    with pytest.raises(rp.ReferenceInvalide):
        rp.nettoyer_reference("PSSI" + chr(0) + "v4")


def test_detail_audit_aller_retour():
    assert rp.detail_audit(12, 3, None) == "12 mois -> 3 mois"
    assert rp.detail_audit(12, 3, "PSSI v4") == "12 mois -> 3 mois ; reference : PSSI v4"
    assert rp.lire_detail_audit("12 mois -> 3 mois ; reference : PSSI v4") == {"ancienne": 12, "nouvelle": 3, "reference": "PSSI v4"}
    assert rp.lire_detail_audit("6 mois -> 12 mois") == {"ancienne": 6, "nouvelle": 12, "reference": None}
    assert rp.lire_detail_audit("autre chose") is None
    assert rp.lire_detail_audit(None) is None


def test_allongement_aller_retour():
    le = datetime(2026, 11, 29, 11, 42, 5)
    valeur = rp.valeur_allongement(le, "info.demo", 3, 12)
    assert rp.lire_allongement(valeur) == {"le": le, "auteur": "info.demo", "ancienne": 3, "nouvelle": 12}
    assert rp.lire_allongement(None) is None
    assert rp.lire_allongement("") is None
    assert rp.lire_allongement("pas une date|x|3|12") is None


# --- Etape 2 : periode propre a une application ---

@pytest.mark.parametrize("valeur, attendu", [(None, None), (1, 1), (3, 3), (6, 6), (12, 12), (2, None), (24, None), (0, None)])
def test_periode_application_liste_fermee_sinon_globale(valeur, attendu):
    assert rp.lire_periode_application(valeur) == attendu


@pytest.mark.parametrize("propre, globale, attendu", [(None, 12, 12), (None, 3, 3), (1, 12, 1), (12, 3, 12)])
def test_periode_effective_propre_sinon_globale_plus_courte_ou_plus_longue(propre, globale, attendu):
    assert rp.periode_effective(propre, globale) == attendu


@pytest.mark.parametrize("perimetre, attendu", [
    (None, True), ({"entites": [], "applications": []}, True), ({"entites": [], "applications": [7, 9]}, True),
    ({"entites": [], "applications": [9]}, False), ({"entites": [1], "applications": []}, False),
    ({"entites": [1], "applications": [7]}, False),
])
def test_revue_couvrant_une_application_toutes_entites(perimetre, attendu):
    assert rp.couvre_application(perimetre, 7) is attendu


def test_revue_complete_exclut_les_applications_a_periode_propre():
    globales = {1, 2}
    assert rp.est_complete({"entites": [], "applications": []}, globales)
    assert rp.est_complete({"entites": [], "applications": [1, 2]}, globales)
    assert rp.est_complete({"entites": [], "applications": [1, 2, 3]}, globales)
    assert not rp.est_complete({"entites": [], "applications": [1]}, globales)
    assert not rp.est_complete({"entites": [4], "applications": [1, 2]}, globales)


def test_revue_complete_sans_liste_globale_seulement_sans_rien_de_coche():
    assert rp.est_complete({"entites": [], "applications": []})
    assert not rp.est_complete({"entites": [], "applications": [1]})


def test_toutes_les_applications_a_periode_propre_toute_revue_toutes_entites_est_complete():
    assert rp.est_complete({"entites": [], "applications": [5]}, set())


@pytest.mark.parametrize("ancienne, nouvelle, reference, attendu", [
    (None, 3, None, "globale -> 3 mois"), (3, None, "PSSI v4", "3 mois -> globale ; reference : PSSI v4"), (1, 12, None, "1 mois -> 12 mois"),
])
def test_detail_audit_application(ancienne, nouvelle, reference, attendu):
    assert rp.detail_audit_application(ancienne, nouvelle, reference) == attendu


def test_allongement_application_aller_retour():
    le = datetime(2026, 11, 29, 10, 5, 0)
    valeur = rp.valeur_allongement_application(le, "info|2", 42, 3, 12)
    assert rp.lire_allongement_application(valeur) == {"le": le, "application_id": 42, "ancienne": 3, "nouvelle": 12, "auteur": "info|2"}


@pytest.mark.parametrize("valeur", [None, "", "x|y", "2026-11-29T10:00:00|abc|3|12|info", "pas-une-date|1|3|12|info"])
def test_allongement_application_illisible(valeur):
    assert rp.lire_allongement_application(valeur) is None
