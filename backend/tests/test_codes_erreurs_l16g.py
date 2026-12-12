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

"""Tests des codes d'erreur du lot L16g (connecteurs, auth, import, revues, webhooks, issue #539)."""
import json
import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.codes_erreurs import FORMAT_CODE, MOTIFS_REGISTRE, TOUS_LES_CODES, code_pour_message
from tests.test_codes_erreurs import _appeler_asgi

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

CAS_L16G: tuple[tuple[str, str], ...] = (
    # connecteurs_actions.py
    ("fichier : base64 invalide", "connecteur_fichier_base64_invalide"),
    ("fichier : vide", "connecteur_fichier_vide"),
    ("Fichier trop volumineux par l'API (maximum 10 Mo)", "import_fichier_trop_volumineux_api"),
    ("Type d'import inconnu (voir GET /v1/import/specs)", "import_type_inconnu_api"),
    ("situation modifiee", "confirmation_situation_modifiee"),
    ("Renseignez l'adresse du serveur GLPI \u00e0 l'\u00e9cran", "glpi_adresse_serveur_requise"),
    (
        "Configuration de l'annuaire LDAP incompl\u00e8te : \u00e0 compl\u00e9ter dans l'environnement",
        "ldap_configuration_incomplete_env",
    ),
    (
        "Configuration Microsoft 365 incompl\u00e8te : \u00e0 compl\u00e9ter dans l'environnement",
        "sso_configuration_incomplete_env",
    ),
    # routers/import_data.py
    ("Type inconnu. Attendu: salaries, materiel", "import_type_inconnu"),
    ("Fichier trop volumineux (maximum 5 Mo)", "charte_fichier_trop_volumineux"),
    ("CSV illisible: encodage invalide", "import_csv_illisible"),
    ("Trop de lignes (maximum 2000)", "import_trop_de_lignes"),
    (
        "Import refus\u00e9 : 3 ligne(s) en erreur. Corrigez le fichier puis relancez la simulation.",
        "import_refuse_lignes_en_erreur",
    ),
    # routers/integrations.py
    (
        "Ces droits exigent un jeton assistant avec validation humaine : materiel_ecriture",
        "jeton_droits_assistant_requis",
    ),
    (
        "Ces droits exigent un jeton outil (jamais un assistant) : connecteurs_action",
        "jeton_droits_outil_requis",
    ),
    (
        "Mode souple impossible pour un assistant : une IA ne cr\u00e9e jamais de valeur de liste",
        "jeton_assistant_mode_souple_interdit",
    ),
    # routers/policies.py
    ("Charte inaccessible sur le stockage : fichier absent", "charte_stockage_inaccessible"),
    ("D\u00e9p\u00f4t de la charte impossible : disque plein", "charte_depot_impossible"),
    ("Fichier inaccessible sur le stockage : erreur E/S", "fichier_stockage_inaccessible"),
    # auth.py (motifs dynamiques sur la longueur)
    ("Mot de passe trop long (72 octets maximum)", "mot_de_passe_trop_long"),
    ("Mot de passe trop long (128 octets maximum)", "mot_de_passe_trop_long"),
    ("Mot de passe trop court (12 caract\u00e8res minimum)", "mot_de_passe_trop_court"),
    ("Mot de passe trop court (16 caract\u00e8res minimum)", "mot_de_passe_trop_court"),
    # routers/revue_periode.py
    (
        "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
        "(valeur actuelle : 6 mois) : rechargez la page.",
        "revue_periode_application_conflit_modification",
    ),
    (
        "La p\u00e9riode de cette application a \u00e9t\u00e9 modifi\u00e9e entre-temps "
        "(valeur actuelle : p\u00e9riode globale) : rechargez la page.",
        "revue_periode_application_conflit_modification",
    ),
    (
        "La p\u00e9riode a \u00e9t\u00e9 modifi\u00e9e entre-temps (valeur actuelle : 12 mois) : rechargez la page.",
        "revue_periode_conflit_modification",
    ),
    # routers/webhooks_api.py
    ("Envoi des \u00e9v\u00e9nements d\u00e9sactiv\u00e9", "webhook_envoi_desactive"),
    ("Un test par minute au plus", "webhook_un_test_par_minute"),
    # routers/applications.py
    ("Application d\u00e9j\u00e0 pr\u00e9sente : DEMO-App", "application_deja_presente"),
    # routers/revues.py
    ("Rapport momentan\u00e9ment indisponible : stockage hors ligne", "revue_rapport_indisponible"),
)


def test_tous_les_messages_l16g_resolus_avec_format_strict():
    """Critere 1 : chaque message et motif du lot L16g a un code snake_case valide."""
    for message, attendu in CAS_L16G:
        assert FORMAT_CODE.match(attendu)
        assert code_pour_message(message) == attendu, f"Echec pour {message!r}"


def test_tous_les_codes_et_motifs_presents_dans_erreurs_js():
    """Critere 3 : chaque code (exact et motif) possede sa cle fr et en dans erreurs.js."""
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    codes_motifs = {code for _, code in MOTIFS_REGISTRE}
    codes_attendus = TOUS_LES_CODES | codes_motifs
    for langue in ("fr", "en"):
        fichier = dossier_i18n / langue / "erreurs.js"
        cles_js = set(CLE_CODE_JS.findall(fichier.read_text(encoding="utf-8")))
        absents = sorted(codes_attendus - cles_js)
        assert not absents, f"Codes absents de i18n/{langue}/erreurs.js : {absents}"


def _construire_app_l16g() -> FastAPI:
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.main import http_exception_handler

    app_test = FastAPI()
    app_test.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @app_test.get("/demo/webhook-desactive")
    def webhook_desactive():
        raise HTTPException(409, "Envoi des \u00e9v\u00e9nements d\u00e9sactiv\u00e9")

    @app_test.get("/demo/import-trop-lignes")
    def import_trop_lignes():
        raise HTTPException(413, "Trop de lignes (maximum 2000)")

    @app_test.get("/demo/auth-mdp-court")
    def auth_mdp_court():
        raise HTTPException(400, "Mot de passe trop court (16 caract\u00e8res minimum)")

    @app_test.get("/demo/import-type-inconnu")
    def import_type_inconnu():
        raise HTTPException(404, "Type inconnu. Attendu: salaries, materiel")

    @app_test.get("/demo/droits-insuffisants")
    def droits_insuffisants():
        raise HTTPException(403, "Droits insuffisants")

    @app_test.get("/v1/demo/import-trop-lignes")
    def v1_import_trop_lignes():
        raise HTTPException(413, "Trop de lignes (maximum 2000)")

    return app_test


def test_handler_l16g_hors_v1_vs_v1_et_neutralite():
    """Criteres 2, 4 et 5 : hors /v1 detail identique + code ; sur /v1 jamais de code ; 403/404 neutres."""
    app_test = _construire_app_l16g()

    statut, _, corps = _appeler_asgi(app_test, "/demo/webhook-desactive")
    assert statut == 409
    assert json.loads(corps) == {
        "detail": "Envoi des \u00e9v\u00e9nements d\u00e9sactiv\u00e9",
        "code": "webhook_envoi_desactive",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/import-trop-lignes")
    assert statut == 413
    assert json.loads(corps) == {
        "detail": "Trop de lignes (maximum 2000)",
        "code": "import_trop_de_lignes",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/auth-mdp-court")
    assert statut == 400
    assert json.loads(corps) == {
        "detail": "Mot de passe trop court (16 caract\u00e8res minimum)",
        "code": "mot_de_passe_trop_court",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/import-type-inconnu")
    assert statut == 404
    assert json.loads(corps) == {
        "detail": "Type inconnu. Attendu: salaries, materiel",
        "code": "import_type_inconnu",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/droits-insuffisants")
    assert statut == 403
    assert json.loads(corps) == {"detail": "Droits insuffisants", "code": "droits_insuffisants"}

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/import-trop-lignes")
    assert statut == 413
    assert json.loads(corps) == {"detail": "Trop de lignes (maximum 2000)"}
