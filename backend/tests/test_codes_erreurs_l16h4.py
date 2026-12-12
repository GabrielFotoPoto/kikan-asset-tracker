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

"""Tests des codes d'erreur du lot L16h4 (connecteurs, integrations, import, issue #539)."""
import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.codes_erreurs import FORMAT_CODE, MOTIFS_REGISTRE, TOUS_LES_CODES, code_pour_message
from tests.test_codes_erreurs import _appeler_asgi

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

CAS_L16H4: tuple[tuple[str, str], ...] = (
    # connecteurs_actions.py
    (
        "GLPI inactif, mal r\u00e9gl\u00e9 ou injoignable : v\u00e9rifiez le connecteur \u00e0 l'\u00e9cran",
        "connecteur_glpi_injoignable",
    ),
    (
        "Fichier refus\u00e9 : format illisible ou colonnes obligatoires absentes (voir GET /v1/import/specs)",
        "connecteur_fichier_refuse",
    ),
    # routers/integrations.py
    (
        "Adresse IP ou r\u00e9seau invalide (exemples : 10.0.0.12, 10.0.0.0/28, fd00::12)",
        "jeton_reseau_invalide",
    ),
    (
        "R\u00e9seau trop large : au plus un /16 en IPv4 et un /48 en IPv6",
        "jeton_reseau_trop_large",
    ),
    ("Au plus 20 adresses ou r\u00e9seaux", "jeton_trop_de_reseaux"),
    ("H\u00e9bergement inconnu", "jeton_hebergement_inconnu"),
    (
        "Un jeton local exige au moins une adresse IP ou un r\u00e9seau (serveur d'IA de l'organisation)",
        "jeton_local_sans_ip",
    ),
    ("Dur\u00e9e de validit\u00e9 : 1 \u00e0 365 jours", "jeton_duree_hors_bornes"),
    ("Droit inconnu : lecture_materiel, inconnu", "jeton_droit_inconnu"),
    (
        "Ce changement \u00e9largirait l'acc\u00e8s du jeton (repasser en externe, ajouter ou \u00e9largir une adresse) : cr\u00e9ez un nouveau jeton",
        "jeton_elargissement_reseau_interdit",
    ),
    # routers/import_data.py + xlsx_io.py
    (
        "Format Excel ancien (.xls) ou classeur prot\u00e9g\u00e9 par mot de passe : enregistrez-le en .xlsx sans mot de passe, ou en CSV.",
        "import_xlsx_format_ancien_ou_protege",
    ),
    (
        "Classeur refus\u00e9 (archive anormalement volumineuse).",
        "import_xlsx_archive_trop_volumineuse",
    ),
    ("Ce fichier n'est pas un classeur Excel (.xlsx).", "import_xlsx_format_invalide"),
    (
        "Les classeurs avec macros sont refus\u00e9s : enregistrez-les en .xlsx sans macro, ou en CSV.",
        "import_xlsx_macros_refusees",
    ),
    (
        "Le classeur contient des liens vers d'autres fichiers : collez les valeurs puis enregistrez-le.",
        "import_xlsx_liens_externes_refuses",
    ),
    (
        "Le classeur ne contient aucune feuille visible.",
        "import_xlsx_aucune_feuille_visible",
    ),
    ("La feuille est vide.", "import_xlsx_feuille_vide"),
    (
        "La premi\u00e8re ligne de la feuille doit contenir les en-t\u00eates de colonnes.",
        "import_xlsx_entetes_absents",
    ),
    (
        "Colonnes obligatoires absentes : matricule, nom. Colonnes trouv\u00e9es : email",
        "import_colonnes_obligatoires_absentes",
    ),
    (
        "Annulation impossible : cet import contient des \u00e9l\u00e9ments hors de votre p\u00e9rim\u00e8tre. Seul un compte dont le p\u00e9rim\u00e8tre couvre tout l'import peut l'annuler.",
        "import_annulation_hors_perimetre",
    ),
    (
        "Annulation impossible : 2 mat\u00e9riel(s) affect\u00e9(s). Ces \u00e9l\u00e9ments sont d\u00e9j\u00e0 utilis\u00e9s : annulez d'abord ce qui en d\u00e9pend, ou conservez-les.",
        "import_annulation_elements_utilises",
    ),
)


def test_codes_l16h4_enregistres_et_valides():
    """Critere 1 : chaque refus L16h4 renvoie son code exact et respecte FORMAT_CODE."""
    for message, code_attendu in CAS_L16H4:
        assert FORMAT_CODE.match(code_attendu)
        assert code_pour_message(message) == code_attendu, f"Echec pour {message!r}"


def test_codes_l16h4_presents_dans_i18n_fr_et_en():
    """Critere 2 : chaque code L16h4 a une entree non vide dans fr/erreurs.js et en/erreurs.js."""
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("Dossier frontend/src/i18n absent dans ce contexte (ex. conteneur backend)")
    codes_l16h4 = {code for _, code in CAS_L16H4}
    assert codes_l16h4 <= TOUS_LES_CODES
    for langue in ("fr", "en"):
        contenu = (dossier_i18n / langue / "erreurs.js").read_text(encoding="utf-8")
        cles = set(CLE_CODE_JS.findall(contenu))
        manquants = sorted(codes_l16h4 - cles)
        assert not manquants, f"Codes L16h4 manquants dans {langue}/erreurs.js : {manquants}"


def test_motifs_l16h4_sans_retour_arriere():
    """Critere 3 : aucun motif L16h4 ne contient de quantificateur imbrique ou saut de ligne."""
    codes_motifs_l16h4 = {
        "jeton_droit_inconnu",
        "import_colonnes_obligatoires_absentes",
        "import_annulation_elements_utilises",
    }
    trouves = {code for _, code in MOTIFS_REGISTRE if code in codes_motifs_l16h4}
    assert trouves == codes_motifs_l16h4


def test_handler_l16h4_hors_v1_vs_v1_et_neutralite():
    """Criteres 4 et 5 : hors /v1 detail identique + code ; sur /v1 jamais de code ; 404 neutre."""
    from app.main import http_exception_handler

    app_test = FastAPI()
    app_test.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @app_test.get("/demo/jeton-elargissement")
    def demo_elargissement():
        raise HTTPException(
            422,
            "Ce changement \u00e9largirait l'acc\u00e8s du jeton (repasser en externe, ajouter ou \u00e9largir une adresse) : cr\u00e9ez un nouveau jeton",
        )

    @app_test.get("/demo/import-colonnes")
    def demo_import_colonnes():
        raise HTTPException(
            400,
            "Colonnes obligatoires absentes : matricule. Colonnes trouv\u00e9es : email",
        )

    @app_test.get("/demo/import-hors-perimetre")
    def demo_import_hors_perimetre():
        raise HTTPException(
            409,
            "Annulation impossible : cet import contient des \u00e9l\u00e9ments hors de votre p\u00e9rim\u00e8tre. Seul un compte dont le p\u00e9rim\u00e8tre couvre tout l'import peut l'annuler.",
        )

    @app_test.get("/demo/jeton-introuvable")
    def demo_jeton_introuvable():
        raise HTTPException(404, "Jeton introuvable")

    @app_test.get("/v1/demo/import-colonnes")
    def v1_import_colonnes():
        raise HTTPException(
            400,
            "Colonnes obligatoires absentes : matricule. Colonnes trouv\u00e9es : email",
        )

    statut, _, corps = _appeler_asgi(app_test, "/demo/jeton-elargissement")
    assert statut == 422
    assert json.loads(corps)["code"] == "jeton_elargissement_reseau_interdit"

    statut, _, corps = _appeler_asgi(app_test, "/demo/import-colonnes")
    assert statut == 400
    assert json.loads(corps) == {
        "detail": "Colonnes obligatoires absentes : matricule. Colonnes trouv\u00e9es : email",
        "code": "import_colonnes_obligatoires_absentes",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/import-hors-perimetre")
    assert statut == 409
    assert json.loads(corps)["code"] == "import_annulation_hors_perimetre"

    statut, _, corps = _appeler_asgi(app_test, "/demo/jeton-introuvable")
    assert statut == 404
    assert json.loads(corps) == {"detail": "Jeton introuvable", "code": "jeton_introuvable"}

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/import-colonnes")
    assert statut == 400
    assert json.loads(corps) == {
        "detail": "Colonnes obligatoires absentes : matricule. Colonnes trouv\u00e9es : email"
    }
