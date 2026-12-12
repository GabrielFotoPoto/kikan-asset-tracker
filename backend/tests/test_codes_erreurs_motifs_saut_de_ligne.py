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

"""Issue #539 (correctif T1) : les motifs dynamiques dont la valeur peut contenir
un saut de ligne doivent conserver leur code stable sans elargir l'ancrage."""

import json

import pytest
from starlette.requests import Request

from app.codes_erreurs import code_pour_message
from app.main import _reponse_erreur

VALEUR_MULTILIGNE = "zz_test\nDEMO_VALEUR"

CAS_CORRIGES = [
    (
        f"Application d\u00e9j\u00e0 pr\u00e9sente : {VALEUR_MULTILIGNE}",
        "application_deja_presente",
    ),
    (
        f"Mat\u00e9riel {VALEUR_MULTILIGNE} non restitu\u00e9 : il ne peut pas \u00eatre remis",
        "materiel_non_restitue_remise_impossible",
    ),
    (
        f"Format de fichier interdit (.{VALEUR_MULTILIGNE})",
        "piece_jointe_format_interdit",
    ),
    (
        f"Entit\u00e9 parente inconnue : {VALEUR_MULTILIGNE}",
        "entite_parente_inconnue",
    ),
    (
        f"Colonnes obligatoires absentes : matricule. Colonnes trouv\u00e9es : {VALEUR_MULTILIGNE}",
        "import_colonnes_obligatoires_absentes",
    ),
    (
        f"Droit inconnu : {VALEUR_MULTILIGNE}",
        "jeton_droit_inconnu",
    ),
    (
        f"D\u00e9j\u00e0 pr\u00e9sent : {VALEUR_MULTILIGNE}",
        "element_deja_present",
    ),
    (
        f'"{VALEUR_MULTILIGNE}" est d\u00e9j\u00e0 port\u00e9 par le poste POSTE-01',
        "poste_nom_deja_porte",
    ),
    (
        f"Fichier illisible : {VALEUR_MULTILIGNE}",
        "postes_import_fichier_illisible",
    ),
    (
        f"Ce poste existe d\u00e9j\u00e0 : {VALEUR_MULTILIGNE} (POSTE-01)",
        "poste_existe_deja",
    ),
    (
        f"Champ inconnu : {VALEUR_MULTILIGNE}",
        "rgpd_conservation_champ_inconnu",
    ),
]

MESSAGES_SANS_RAPPORT = [
    f"Note : Application d\u00e9j\u00e0 pr\u00e9sente : {VALEUR_MULTILIGNE}",
    "Application d\u00e9j\u00e0 pr\u00e9sente : ",
    f"Mat\u00e9riel {VALEUR_MULTILIGNE} non restitu\u00e9 : autre suite",
    f"Format de fichier interdit (.exe) ({VALEUR_MULTILIGNE})",
    f"Note : Entit\u00e9 parente inconnue : {VALEUR_MULTILIGNE}",
    f"Colonnes obligatoires absentes : matricule\nDEMO. Colonnes trouv\u00e9es : nom",
    f"Note : Droit inconnu : {VALEUR_MULTILIGNE}",
    f"Note : D\u00e9j\u00e0 pr\u00e9sent : {VALEUR_MULTILIGNE}",
    f'"{VALEUR_MULTILIGNE}" est d\u00e9j\u00e0 port\u00e9 par le poste invalide',
    f'"{VALEUR_MULTILIGNE}" "extra" est d\u00e9j\u00e0 port\u00e9 par le poste POSTE-01',
    f"Note : Fichier illisible : {VALEUR_MULTILIGNE}",
    f"Ce poste existe d\u00e9j\u00e0 : {VALEUR_MULTILIGNE} (invalide)",
    f"Note : Champ inconnu : {VALEUR_MULTILIGNE}",
]


def _requete_hors_v1() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/api/test", "headers": []})


@pytest.mark.parametrize("message,code_attendu", CAS_CORRIGES)
def test_motif_saut_de_ligne_resout_code_et_preserve_detail(message, code_attendu):
    code = code_pour_message(message)
    assert code == code_attendu
    assert "zz_test" not in code
    assert "DEMO_VALEUR" not in code
    assert "\n" not in code

    reponse = _reponse_erreur(_requete_hors_v1(), 400, message)
    corps = json.loads(reponse.body)
    assert corps["code"] == code_attendu
    assert corps["detail"] == message


@pytest.mark.parametrize("message", MESSAGES_SANS_RAPPORT)
def test_message_sans_rapport_meme_prefixe_na_pas_de_code(message):
    assert code_pour_message(message) is None
