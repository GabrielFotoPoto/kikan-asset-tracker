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

"""Tests des codes d'erreur du lot L16h1 : RH, postes, remises, besoins et previsions (issue #539).

Verifie :
- C1 : les 5 fichiers du lot sont retires de FICHIERS_EN_ATTENTE_SUIVI_REFUS et les 5 entrees
  resolues sont retirees de MESSAGES_NON_LITTERAUX_EN_ATTENTE ;
- C2 : chaque message du lot (statique ou motif lineaire) produit un code stable snake_case ASCII
  sans valeur saisie ;
- C3 : hors /v1, le corps conserve detail identique + code neutre sur 403 sans fuite d'existence ;
  sur /v1, aucun champ code n'est ajoute ;
- C4 : tous les codes du lot figurent dans frontend/src/i18n/{fr,en}/erreurs.js (ignore si
  frontend/ absent dans l'image Docker backend).
"""
import json

import pytest
from fastapi import HTTPException

from app.codes_erreurs import FORMAT_CODE, code_pour_message
from tests.test_codes_erreurs import (
    CLE_CODE_JS,
    FICHIERS_EN_ATTENTE_SUIVI_REFUS,
    MESSAGES_NON_LITTERAUX_EN_ATTENTE,
    RACINE_DEPOT,
    _appeler_asgi,
    _construire_app_test,
)

FICHIERS_RETIRES_L16H1 = (
    "remise_service.py",
    "postes_api.py",
    "routers/assignments.py",
    "routers/besoins.py",
    "routers/previsions.py",
)

ENTREES_RETIREES_L16H1 = (
    ("arrivees.py", 114),
    ("arrivees.py", 129),
    ("comptes_entites_actions.py", 147),
    ("comptes_entites_actions.py", 149),
    ("comptes_entites_actions.py", 187),
)

CAS_L16H1 = (
    # arrivees.py
    ("Valeur hors referentiel : service", "arrivee_service_hors_referentiel"),
    ("Valeur hors referentiel : code_poste", "arrivee_poste_hors_referentiel"),
    ("Matricule d\u00e9j\u00e0 utilis\u00e9", "matricule_deja_utilise"),
    ("E-mail d\u00e9j\u00e0 utilis\u00e9", "email_deja_utilise"),
    ("Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9", "numero_serie_deja_utilise"),
    ("Identifiant interne d\u00e9j\u00e0 utilis\u00e9", "identifiant_interne_deja_utilise"),
    ("L'acronyme doit comporter exactement 3 lettres", "acronyme_trois_lettres_requis"),
    # comptes_entites_actions.py
    (
        "Un jeton ne se r\u00e9voque pas lui-m\u00eame par l'API : la r\u00e9vocation terminerait la "
        "d\u00e9l\u00e9gation qui porte la confirmation. R\u00e9voquez-le \u00e0 l'\u00e9cran "
        "Int\u00e9grations, ou terminez la d\u00e9l\u00e9gation.",
        "jeton_auto_revocation_interdite",
    ),
    ("Jeton d\u00e9j\u00e0 r\u00e9voqu\u00e9", "jeton_deja_revoque"),
    ("Compte d\u00e9j\u00e0 d\u00e9sactiv\u00e9", "compte_deja_desactive"),
    # remise_service.py
    (
        "Motif invalide : doit \u00eatre parmi perte, vol, refus_de_restituer, salarie_injoignable, autre",
        "remise_motif_non_restitution_invalide",
    ),
    # postes_api.py (refus_admin 403 neutres + motif CSV)
    (
        "Le param\u00e9trage est r\u00e9serv\u00e9 \u00e0 l'informatique : dans l'interface, ou par un "
        "assistant dont la personne valide la demande",
        "droits_insuffisants",
    ),
    ("Le param\u00e9trage global exige un jeton de port\u00e9e globale", "droits_insuffisants"),
    (
        "Caract\u00e8res invisibles ou de contr\u00f4le refus\u00e9s dans le CSV : ligne 7, caract\u00e8re U+000B",
        "postes_import_caracteres_invisibles",
    ),
    # routers/previsions.py (motif periode max)
    ("La p\u00e9riode ne peut pas d\u00e9passer 60 mois", "previsions_periode_trop_longue"),
    ("La p\u00e9riode ne peut pas d\u00e9passer 24 mois", "previsions_periode_trop_longue"),
)


def test_c1_fichiers_et_entrees_resolus_retires_des_listes_attente():
    for chemin in FICHIERS_RETIRES_L16H1:
        assert chemin not in FICHIERS_EN_ATTENTE_SUIVI_REFUS, f"{chemin} encore en attente"
    for entree in ENTREES_RETIREES_L16H1:
        assert entree not in MESSAGES_NON_LITTERAUX_EN_ATTENTE, f"{entree} encore en attente"


def test_c2_messages_l16h1_produisent_codes_stables_sans_valeur():
    for message, code_attendu in CAS_L16H1:
        code = code_pour_message(message)
        assert code == code_attendu, f"Pour {message!r} : attendu {code_attendu!r}, obtenu {code!r}"
        assert FORMAT_CODE.match(code)
        for interdit in ("60", "24", "000B"):
            assert interdit not in code


def test_c3_reponses_hors_v1_vs_v1_et_neutralite_droits():
    app_test = _construire_app_test()

    @app_test.get("/demo/l16h1-admin")
    def route_admin():
        raise HTTPException(
            403,
            "Le param\u00e9trage est r\u00e9serv\u00e9 \u00e0 l'informatique : dans l'interface, ou par un "
            "assistant dont la personne valide la demande",
        )

    @app_test.get("/demo/l16h1-portee")
    def route_portee():
        raise HTTPException(403, "Le param\u00e9trage global exige un jeton de port\u00e9e globale")

    @app_test.get("/demo/l16h1-motif")
    def route_motif():
        raise HTTPException(
            422,
            "Motif invalide : doit \u00eatre parmi perte, vol, refus_de_restituer, salarie_injoignable, autre",
        )

    @app_test.get("/v1/demo/l16h1-admin")
    def route_v1_admin():
        raise HTTPException(403, "Le param\u00e9trage global exige un jeton de port\u00e9e globale")

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16h1-admin")
    assert statut == 403
    assert json.loads(corps)["code"] == "droits_insuffisants"

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16h1-portee")
    assert statut == 403
    assert json.loads(corps) == {
        "detail": "Le param\u00e9trage global exige un jeton de port\u00e9e globale",
        "code": "droits_insuffisants",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/l16h1-motif")
    assert statut == 422
    assert json.loads(corps) == {
        "detail": "Motif invalide : doit \u00eatre parmi perte, vol, refus_de_restituer, salarie_injoignable, autre",
        "code": "remise_motif_non_restitution_invalide",
    }

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l16h1-admin")
    assert statut == 403
    assert json.loads(corps) == {"detail": "Le param\u00e9trage global exige un jeton de port\u00e9e globale"}


def test_c4_codes_l16h1_presents_dans_dictionnaires_frontend():
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    codes_l16h1 = {code for _, code in CAS_L16H1}
    for langue in ("fr", "en"):
        fichier = dossier_i18n / langue / "erreurs.js"
        cles_js = set(CLE_CODE_JS.findall(fichier.read_text(encoding="utf-8")))
        absents = sorted(codes_l16h1 - cles_js)
        assert not absents, f"Codes L16h1 absents de i18n/{langue}/erreurs.js : {absents}"
