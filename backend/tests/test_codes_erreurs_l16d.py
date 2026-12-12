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

"""Tests du lot L16d (issue #539, RGPD et suppressions, T2).

Couvre :
- chaque message (exact ou f-string via MOTIFS) de suppressions_api.py,
  revues_rgpd_actions.py et revue_acces.py dispose d'un code stable ;
- aucune valeur saisie ni identifiant n'entre dans le code ;
- en fr hors /v1 : detail identique octet pour octet + champ code ;
- 404/403 neutres sans fuite d'existence ;
- /v1 ne recoit jamais de champ code ;
- coherence des codes L16d (CODES et MOTIFS) avec frontend/src/i18n/{fr,en}/erreurs.js.
"""
import asyncio
import json
import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.codes_erreurs import FORMAT_CODE, TOUS_LES_CODES, code_pour_message

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')


def _construire_app_l16d() -> FastAPI:
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.main import http_exception_handler

    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @test_app.get("/demo/l16d-entite-app-inexistante")
    def route_entite_app_inexistante():
        raise HTTPException(404, "Entit\u00e9 ou application introuvable")

    @test_app.get("/demo/l16d-entite-app-hors-perimetre")
    def route_entite_app_hors_perimetre():
        raise HTTPException(404, "Entit\u00e9 ou application introuvable")

    @test_app.get("/demo/l16d-hors-perimetre")
    def route_hors_perimetre():
        raise HTTPException(404, "hors perimetre")

    @test_app.get("/demo/l16d-situation-modifiee")
    def route_situation_modifiee():
        raise HTTPException(409, "situation modifiee")

    @test_app.get("/demo/l16d-aucun-acces")
    def route_aucun_acces():
        raise HTTPException(422, "Aucun acc\u00e8s \u00e0 retirer")

    @test_app.get("/demo/l16d-lot-trop-grand")
    def route_lot_trop_grand():
        raise HTTPException(422, "Au plus 200 acc\u00e8s par lot")

    @test_app.get("/demo/l16d-restant")
    def route_restant():
        raise HTTPException(
            409,
            "3 acc\u00e8s restent \u00e0 traiter : toutes les lignes doivent \u00eatre d\u00e9cid\u00e9es avant la cl\u00f4ture.",
        )

    @test_app.get("/v1/demo/l16d-entite-app")
    def route_v1_entite_app():
        raise HTTPException(404, "Entit\u00e9 ou application introuvable")

    @test_app.get("/v1/demo/l16d-restant")
    def route_v1_restant():
        raise HTTPException(
            409,
            "3 acc\u00e8s restent \u00e0 traiter : toutes les lignes doivent \u00eatre d\u00e9cid\u00e9es avant la cl\u00f4ture.",
        )

    return test_app


def _appeler_asgi(app: FastAPI, path: str) -> tuple[int, bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    morceaux: list[bytes] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, b"".join(morceaux)


def test_l16d_tous_les_messages_ont_un_code_stable_sans_valeur_saisie():
    """Critere 1 : chaque message exact ou dynamique du lot L16d a un code snake_case sans valeur."""
    attendus = [
        ("situation modifiee", "confirmation_situation_modifiee"),
        ("hors perimetre", "confirmation_hors_perimetre"),
        ("Entit\u00e9 ou application introuvable", "entite_ou_application_introuvable"),
        ("Aucun acc\u00e8s \u00e0 retirer", "revue_aucun_acces_a_retirer"),
        ("Au plus 50 acc\u00e8s par lot", "revue_lot_retrait_trop_grand"),
        ("Au plus 200 acc\u00e8s par lot", "revue_lot_retrait_trop_grand"),
        (
            "1 acc\u00e8s restent \u00e0 traiter : toutes les lignes doivent \u00eatre d\u00e9cid\u00e9es avant la cl\u00f4ture.",
            "revue_acces_restants_a_traiter",
        ),
        (
            "42 acc\u00e8s restent \u00e0 traiter : toutes les lignes doivent \u00eatre d\u00e9cid\u00e9es avant la cl\u00f4ture.",
            "revue_acces_restants_a_traiter",
        ),
    ]
    for message, code_attendu in attendus:
        code = code_pour_message(message)
        assert code == code_attendu, f"Code inattendu pour {message!r} : {code!r}"
        assert FORMAT_CODE.match(code)
        assert code in TOUS_LES_CODES
        # Aucune valeur numerique de la f-string ne fuite dans le code.
        assert "50" not in code and "200" not in code and "42" not in code


def test_l16d_motifs_refusent_valeurs_non_numeriques():
    """Les motifs lineaires de L16d ne capturent que des entiers positifs."""
    assert code_pour_message("Au plus ZZ-TEST-1 acc\u00e8s par lot") is None
    assert (
        code_pour_message(
            "ZZ-TEST-1 acc\u00e8s restent \u00e0 traiter : toutes les lignes doivent \u00eatre d\u00e9cid\u00e9es avant la cl\u00f4ture."
        )
        is None
    )


def test_l16d_fr_identique_plus_code_et_neutralite_404():
    """Criteres 2 et 4 : hors /v1, detail fr identique octet pour octet + code ; 404 neutre sans fuite."""
    app_test = _construire_app_l16d()

    s1, b1 = _appeler_asgi(app_test, "/demo/l16d-entite-app-inexistante")
    s2, b2 = _appeler_asgi(app_test, "/demo/l16d-entite-app-hors-perimetre")
    assert s1 == s2 == 404
    assert b1 == b2
    assert json.loads(b1) == {
        "detail": "Entit\u00e9 ou application introuvable",
        "code": "entite_ou_application_introuvable",
    }

    s, b = _appeler_asgi(app_test, "/demo/l16d-hors-perimetre")
    assert s == 404
    assert json.loads(b) == {"detail": "hors perimetre", "code": "confirmation_hors_perimetre"}

    s, b = _appeler_asgi(app_test, "/demo/l16d-situation-modifiee")
    assert s == 409
    assert json.loads(b) == {"detail": "situation modifiee", "code": "confirmation_situation_modifiee"}

    s, b = _appeler_asgi(app_test, "/demo/l16d-aucun-acces")
    assert s == 422
    assert json.loads(b) == {"detail": "Aucun acc\u00e8s \u00e0 retirer", "code": "revue_aucun_acces_a_retirer"}

    s, b = _appeler_asgi(app_test, "/demo/l16d-lot-trop-grand")
    assert s == 422
    assert json.loads(b) == {
        "detail": "Au plus 200 acc\u00e8s par lot",
        "code": "revue_lot_retrait_trop_grand",
    }

    s, b = _appeler_asgi(app_test, "/demo/l16d-restant")
    assert s == 409
    assert json.loads(b) == {
        "detail": "3 acc\u00e8s restent \u00e0 traiter : toutes les lignes doivent \u00eatre d\u00e9cid\u00e9es avant la cl\u00f4ture.",
        "code": "revue_acces_restants_a_traiter",
    }


def test_l16d_v1_jamais_de_code():
    """Critere 5 : sur /v1, aucun champ code n'est ajoute (message exact comme motif)."""
    app_test = _construire_app_l16d()

    s, b = _appeler_asgi(app_test, "/v1/demo/l16d-entite-app")
    assert s == 404
    assert json.loads(b) == {"detail": "Entit\u00e9 ou application introuvable"}

    s, b = _appeler_asgi(app_test, "/v1/demo/l16d-restant")
    assert s == 409
    assert json.loads(b) == {
        "detail": "3 acc\u00e8s restent \u00e0 traiter : toutes les lignes doivent \u00eatre d\u00e9cid\u00e9es avant la cl\u00f4ture."
    }


def test_l16d_coherence_codes_et_motifs_avec_dictionnaires_frontend():
    """Chaque code L16d (y compris ceux issus de MOTIFS) existe dans fr/erreurs.js et en/erreurs.js."""
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    codes_l16d = {
        "confirmation_situation_modifiee",
        "confirmation_hors_perimetre",
        "entite_ou_application_introuvable",
        "revue_aucun_acces_a_retirer",
        "revue_lot_retrait_trop_grand",
        "revue_acces_restants_a_traiter",
    }
    for langue in ("fr", "en"):
        fichier = dossier_i18n / langue / "erreurs.js"
        cles_js = set(CLE_CODE_JS.findall(fichier.read_text(encoding="utf-8")))
        absents = sorted(codes_l16d - cles_js)
        assert not absents, f"Codes L16d absents de i18n/{langue}/erreurs.js : {absents}"
