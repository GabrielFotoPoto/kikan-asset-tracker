# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Tests des codes d'erreur du lot L16c : arrivees et RH (issue #539).

Verifie :
- C1 : les 6 modules de service existent sous backend/app/codes/ et chaque message du lot
  (statique ou f-string) produit un code stable snake_case ASCII sans valeur saisie ;
- C2/C4 : hors /v1, le corps conserve detail identique octet pour octet + code neutre sur
  403/404 sans fuite d'existence ;
- C5 : sur /v1, aucun champ code n'est ajoute ;
- C6 : les fichiers sans f-string sont retires de FICHIERS_EN_ATTENTE_SUIVI_REFUS et tous
  les codes utilises figurent dans frontend/src/i18n/{fr,en}/erreurs.js.
"""
import importlib
import json

import pytest
from fastapi import HTTPException

from app.codes_erreurs import FORMAT_CODE, code_pour_message
from tests.test_codes_erreurs import (
    CLE_CODE_JS,
    FICHIERS_EN_ATTENTE_SUIVI_REFUS,
    RACINE_DEPOT,
    _appeler_asgi,
    _construire_app_test,
)

MODULES_L16C = (
    "arrivees",
    "besoins_api",
    "comptes_entites_actions",
    "postes_api",
    "remise_api",
    "remise_service",
)

FICHIERS_RETIRES_L16C = (
    "arrivees.py",
    "besoins_api.py",
    "comptes_entites_actions.py",
    "remise_api.py",
)

CAS_L16C = (
    # arrivees.py
    ("Une entit\u00e9 du p\u00e9rim\u00e8tre du jeton est requise", "entite_perimetre_jeton_requise"),
    ("Entit\u00e9 hors p\u00e9rim\u00e8tre du jeton", "entite_hors_perimetre_jeton"),
    ("Identifiant externe d\u00e9j\u00e0 utilis\u00e9", "id_externe_deja_utilise"),
    ("Le nom et le pr\u00e9nom ne peuvent pas \u00eatre vides", "arrivee_nom_prenom_requis"),
    (
        "Un salari\u00e9 porte d\u00e9j\u00e0 ce nom et ce pr\u00e9nom : envoyer homonyme = creer pour cr\u00e9er "
        "une autre fiche, ou lier la fiche existante par PUT /v1/users/{id_externe}",
        "arrivee_homonyme_detecte",
    ),
    (
        "E-mail ou matricule d'un salari\u00e9 qui a un compte Kikan : \u00e0 modifier dans l'interface, "
        "pas par l'API",
        "salarie_compte_identifiant_interface_uniquement",
    ),
    (
        "Ce statut ne se change pas ici : le d\u00e9part et la sortie suivent leur propre parcours",
        "arrivee_statut_parcours_dedie",
    ),
    # comptes_entites_actions.py
    ("situation modifiee", "confirmation_situation_modifiee"),
    # postes_api.py
    ("Compte informatique requis", "droits_insuffisants"),
    (
        "Caract\u00e8res invisibles ou de contr\u00f4le refus\u00e9s dans le CSV : ligne 12, caract\u00e8re U+200B",
        "postes_import_caracteres_invisibles",
    ),
    ("Fournissez un fichier ou un texte CSV (pas les deux)", "postes_import_source_requise"),
    ("Le fichier a chang\u00e9 depuis la simulation", "postes_import_fichier_modifie"),
    # remise_service.py (f-strings couvertes par MOTIFS)
    ("Actif 42 introuvable", "actif_introuvable"),
    ("Actif 42 d\u00e9j\u00e0 affect\u00e9", "actif_deja_affecte"),
    ("Actif 42 r\u00e9form\u00e9 : il ne peut pas \u00eatre remis", "actif_reforme_remise_impossible"),
    (
        "Mat\u00e9riel DEMO-PC-01 non restitu\u00e9 : il ne peut pas \u00eatre remis",
        "materiel_non_restitue_remise_impossible",
    ),
)


def test_c1_modules_l16c_et_retrait_liste_attente():
    for chemin in FICHIERS_RETIRES_L16C:
        assert chemin not in FICHIERS_EN_ATTENTE_SUIVI_REFUS, f"{chemin} encore en attente"
    for nom in MODULES_L16C:
        mod = importlib.import_module(f"app.codes.{nom}")
        assert isinstance(getattr(mod, "CODES", None), dict), f"CODES absent de app.codes.{nom}"


def test_c1_messages_l16c_produisent_codes_stables_sans_valeur():
    for message, code_attendu in CAS_L16C:
        code = code_pour_message(message)
        assert code == code_attendu, f"Pour {message!r} : attendu {code_attendu!r}, obtenu {code!r}"
        assert FORMAT_CODE.match(code)
        for interdit in ("42", "DEMO-PC-01", "12", "200B"):
            assert interdit not in code


def test_c2_c4_c5_reponses_hors_v1_vs_v1_et_neutralite_droits():
    app_test = _construire_app_test()

    @app_test.get("/demo/l16c-role")
    def route_role():
        raise HTTPException(403, "Compte informatique requis")

    @app_test.get("/demo/l16c-perimetre")
    def route_perimetre():
        raise HTTPException(403, "Entit\u00e9 hors p\u00e9rim\u00e8tre du jeton")

    @app_test.get("/demo/l16c-actif-404")
    def route_actif_404():
        raise HTTPException(404, "Actif 99 introuvable")

    @app_test.get("/demo/l16c-csv-invisible")
    def route_csv_invisible():
        raise HTTPException(
            422,
            "Caract\u00e8res invisibles ou de contr\u00f4le refus\u00e9s dans le CSV : ligne 3, caract\u00e8re U+0000",
        )

    @app_test.get("/v1/demo/l16c-perimetre")
    def route_v1_perimetre():
        raise HTTPException(403, "Entit\u00e9 hors p\u00e9rim\u00e8tre du jeton")

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16c-role")
    assert statut == 403
    assert json.loads(corps) == {"detail": "Compte informatique requis", "code": "droits_insuffisants"}

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16c-perimetre")
    assert statut == 403
    assert json.loads(corps) == {
        "detail": "Entit\u00e9 hors p\u00e9rim\u00e8tre du jeton",
        "code": "entite_hors_perimetre_jeton",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16c-actif-404")
    assert statut == 404
    assert json.loads(corps) == {"detail": "Actif 99 introuvable", "code": "actif_introuvable"}

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16c-csv-invisible")
    assert statut == 422
    assert json.loads(corps) == {
        "detail": "Caract\u00e8res invisibles ou de contr\u00f4le refus\u00e9s dans le CSV : ligne 3, caract\u00e8re U+0000",
        "code": "postes_import_caracteres_invisibles",
    }

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l16c-perimetre")
    assert statut == 403
    assert json.loads(corps) == {"detail": "Entit\u00e9 hors p\u00e9rim\u00e8tre du jeton"}


def test_c3_c6_codes_l16c_presents_dans_dictionnaires_frontend():
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    codes_l16c = {code for _, code in CAS_L16C}
    for langue in ("fr", "en"):
        fichier = dossier_i18n / langue / "erreurs.js"
        cles_js = set(CLE_CODE_JS.findall(fichier.read_text(encoding="utf-8")))
        absents = sorted(codes_l16c - cles_js)
        assert not absents, f"Codes L16c absents de i18n/{langue}/erreurs.js : {absents}"
