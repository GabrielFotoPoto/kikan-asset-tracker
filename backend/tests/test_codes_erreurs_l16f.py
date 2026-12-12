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

"""Tests du lot L16f (issue #539) : codes d'erreur parametrage, apparence/chartes et exploitation."""
import json
import re
from pathlib import Path

from fastapi import HTTPException

from app.codes_erreurs import FORMAT_CODE, code_pour_message
from tests.test_codes_erreurs import (
    FICHIERS_EN_ATTENTE_SUIVI_REFUS,
    _appeler_asgi,
    _construire_app_test,
)

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

# Echantillon couvrant les 28 messages du lot L16f (parametrage_service, apparence_chartes_api,
# exploitation_actions, routers/parametres) avec donnees fictives uniquement.
CAS_L16F: tuple[tuple[str, str], ...] = (
    # parametrage_service.py et routers/parametres.py
    ("D\u00e9j\u00e0 pr\u00e9sent : DEMO-TYPE", "element_deja_present"),
    (
        "Suppression impossible : 3 actifs utilisent encore cet \u00e9l\u00e9ment. "
        "D\u00e9sactivez-le plut\u00f4t que de le supprimer.",
        "suppression_element_utilise",
    ),
    (
        "Type inconnu : ajoutez-le d'abord dans les types de mat\u00e9riel",
        "type_materiel_inconnu",
    ),
    ("Application d\u00e9j\u00e0 pr\u00e9sente : DEMO-APP", "application_deja_presente"),
    (
        "Suppression impossible : 2 acc\u00e8s attribu\u00e9(s) utilisent encore cette application. "
        "D\u00e9sactivez l'application (actif = non) plut\u00f4t que de la supprimer.",
        "suppression_application_utilisee",
    ),
    ("Une nature avec ce code existe d\u00e9j\u00e0", "ticket_nature_code_existant"),
    (
        "D\u00e9lai de cl\u00f4ture auto hors bornes (0 \u00e0 365 jours)",
        "ticket_cloture_auto_hors_bornes",
    ),
    (
        "D\u00e9lai cible 'haute' hors bornes (1 \u00e0 720 h)",
        "ticket_delai_cible_hors_bornes",
    ),
    ("Taille max PJ hors bornes (1 \u00e0 50 Mio)", "ticket_pj_taille_max_hors_bornes"),
    ("Plafond global PJ hors bornes (100 \u00e0 102400 Mio)", "ticket_pj_plafond_global_hors_bornes"),
    # apparence_chartes_api.py
    ("Langue inconnue : fr ou en", "langue_inconnue"),
    ("Champ titre trop long (maximum 120 caract\u00e8res)", "modele_pdf_champ_trop_long"),
    ("Charte inaccessible sur le stockage : indisponible", "charte_stockage_inaccessible"),
    (
        "Le fichier d'origine est r\u00e9serv\u00e9 \u00e0 un assistant informatique "
        "(utilisez /fichier pour le PDF normalis\u00e9)",
        "charte_source_reservee_informatique",
    ),
    ("Fichier inaccessible sur le stockage : indisponible", "fichier_stockage_inaccessible"),
    ("Fichier trop volumineux (maximum 10 Mo)", "charte_fichier_trop_volumineux"),
    ("Fichier illisible (base64 invalide)", "fichier_base64_invalide"),
    ("Nom de fichier requis", "nom_fichier_requis"),
    ("situation_modifiee", "confirmation_situation_modifiee"),
    ("D\u00e9p\u00f4t de la charte impossible : stockage plein", "charte_depot_impossible"),
    # exploitation_actions.py
    (
        "Aucune autorit\u00e9 de temps n'est configur\u00e9e (KIKAN_TSA_URL) : il n'y a rien \u00e0 tester",
        "tsa_non_configuree",
    ),
    (
        "Renseignez l'e-mail de votre compte (page Comptes) : l'e-mail de test part \u00e0 cette adresse",
        "mail_destinataire_compte_requis",
    ),
    ("Activez et configurez les e-mails \u00e0 l'\u00e9cran d'abord", "mail_non_configure"),
    ("situation modifiee", "confirmation_situation_modifiee"),
)


def test_l16f_tous_les_messages_ont_un_code_et_une_cle_i18n():
    """Critere 1 : chaque message du lot L16f (exact ou motif) resout vers un code valide et present en fr/en."""
    codes_attendus: set[str] = set()
    for message, code_attendu in CAS_L16F:
        assert FORMAT_CODE.match(code_attendu), f"Code mal forme : {code_attendu!r}"
        obtenu = code_pour_message(message)
        assert obtenu == code_attendu, f"Message {message!r} -> {obtenu!r} (attendu {code_attendu!r})"
        codes_attendus.add(code_attendu)

    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if dossier_i18n.is_dir():
        for langue in ("fr", "en"):
            cles_js = set(CLE_CODE_JS.findall((dossier_i18n / langue / "erreurs.js").read_text(encoding="utf-8")))
            absents = sorted(codes_attendus - cles_js)
            assert not absents, f"Codes L16f absents de i18n/{langue}/erreurs.js : {absents}"


def test_l16f_reponses_hors_v1_et_v1_droits_et_neutralite():
    """Criteres 2, 4 et 5 : hors /v1 detail conserve + code ajoute ; 403/404 sans fuite ; /v1 sans code."""
    app_test = _construire_app_test()

    msg_403 = (
        "Le fichier d'origine est r\u00e9serv\u00e9 \u00e0 un assistant informatique "
        "(utilisez /fichier pour le PDF normalis\u00e9)"
    )
    msg_409 = "D\u00e9j\u00e0 pr\u00e9sent : DEMO-TYPE"
    msg_422 = "Langue inconnue : fr ou en"

    @app_test.get("/demo/l16f-403")
    def route_403():
        raise HTTPException(403, msg_403)

    @app_test.get("/v1/demo/l16f-403")
    def route_v1_403():
        raise HTTPException(403, msg_403)

    @app_test.get("/demo/l16f-409")
    def route_409():
        raise HTTPException(409, msg_409)

    @app_test.get("/v1/demo/l16f-409")
    def route_v1_409():
        raise HTTPException(409, msg_409)

    @app_test.get("/demo/l16f-422")
    def route_422():
        raise HTTPException(422, msg_422)

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16f-403")
    assert statut == 403
    assert json.loads(corps) == {"detail": msg_403, "code": "charte_source_reservee_informatique"}

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l16f-403")
    assert statut == 403
    assert json.loads(corps) == {"detail": msg_403}

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16f-409")
    assert statut == 409
    assert json.loads(corps) == {"detail": msg_409, "code": "element_deja_present"}

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l16f-409")
    assert statut == 409
    assert json.loads(corps) == {"detail": msg_409}

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16f-422")
    assert statut == 422
    assert json.loads(corps) == {"detail": msg_422, "code": "langue_inconnue"}


def test_l16f_exploitation_actions_retire_de_la_liste_attente():
    """Critere 6 : exploitation_actions.py (sans f-string) est retire de FICHIERS_EN_ATTENTE_SUIVI_REFUS."""
    assert "exploitation_actions.py" not in FICHIERS_EN_ATTENTE_SUIVI_REFUS
