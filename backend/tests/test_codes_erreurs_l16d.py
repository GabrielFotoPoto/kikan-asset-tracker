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
- neutralite en simulation sur les chemins reels (suppressions_api.preparer et
  revues_rgpd_actions.preparer) : cible inexistante vs hors perimetre (404),
  et refus de role / portee (403) sans fuite d'existence ;
- /v1 ne recoit jamais de champ code ;
- coherence des codes L16d (CODES et MOTIFS) avec frontend/src/i18n/{fr,en}/erreurs.js.
"""
import asyncio
import json
import os
import re
from pathlib import Path

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

import pytest
from fastapi import FastAPI, HTTPException
from sqlmodel import Session, SQLModel, create_engine
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import arrivees, parametrage_regles, revues_rgpd_actions, revues_rgpd_actions_regles
from app import suppressions_api, suppressions_regles
from app.codes_erreurs import FORMAT_CODE, TOUS_LES_CODES, code_pour_message
from app.models import Application, EmployeeStatus, Entite, User, UserApplication
from app.scope import Scope

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')


def _construire_app_l16d() -> FastAPI:
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.main import http_exception_handler

    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @test_app.get("/demo/l16d-entite-app")
    def route_entite_app():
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


def test_l16d_fr_identique_plus_code():
    """Critere 2 : hors /v1, detail fr identique octet pour octet + champ code."""
    app_test = _construire_app_l16d()

    s, b = _appeler_asgi(app_test, "/demo/l16d-entite-app")
    assert s == 404
    assert json.loads(b) == {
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


def _serialiser_refus(fn) -> tuple[int, bytes, dict]:
    """Execute un appel reel de simulation et serialise son arrivees.Refus via http_exception_handler."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.main import http_exception_handler

    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @test_app.get("/simulation/reel")
    async def route_reelle():
        try:
            fn()
        except arrivees.Refus as exc:
            raise HTTPException(exc.code, exc.message) from exc
        raise AssertionError("Un arrivees.Refus etait attendu")

    statut, corps = _appeler_asgi(test_app, "/simulation/reel")
    return statut, corps, json.loads(corps)


def test_l16d_neutralite_simulation_chemin_reel_404_et_403():
    """Critere 4 (simulation) : sur les chemins reels suppressions_api.preparer et revues_rgpd_actions.preparer,
    cible inexistante et cible hors perimetre donnent le meme statut, le meme detail et le meme code (404 et 403)."""
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as session:
        ent_a = Entite(code="DEMO-ENT-A", nom="Entite A")
        ent_b = Entite(code="DEMO-ENT-B", nom="Entite B")
        session.add_all([ent_a, ent_b])
        session.flush()

        app_erp = Application(nom="DEMO-ERP")
        u_hors = User(
            matricule="DEMO-L16D-01",
            nom="Durand",
            prenom="Alex",
            entite_id=ent_b.id,
            statut=EmployeeStatus.sorti,
        )
        session.add_all([app_erp, u_hors])
        session.flush()

        ua_hors = UserApplication(user_id=u_hors.id, application_id=app_erp.id, acces=True)
        session.add(ua_hors)
        session.commit()

        scope_a = Scope(False, frozenset({ent_a.id}))

        # 1) Simulation suppression salarie unitaire : inexistant vs hors perimetre -> meme 404 + detail + code
        s_inex, b_inex, j_inex = _serialiser_refus(
            lambda: suppressions_api.preparer(
                session, suppressions_regles.SALARIE_SUPPRESSION, {"user_id": 999999}, scope_a, profil="informatique"
            )
        )
        s_hors, b_hors, j_hors = _serialiser_refus(
            lambda: suppressions_api.preparer(
                session, suppressions_regles.SALARIE_SUPPRESSION, {"user_id": u_hors.id}, scope_a, profil="informatique"
            )
        )
        assert s_inex == s_hors == 404
        assert b_inex == b_hors
        assert j_inex == j_hors == {"detail": "Salari\u00e9 introuvable", "code": "salarie_introuvable"}

        # 2) Simulation suppression salaries en lot : inexistant vs hors perimetre -> meme 404 + detail + code
        s_inex, b_inex, j_inex = _serialiser_refus(
            lambda: suppressions_api.preparer(
                session, suppressions_regles.SALARIES_SUPPRESSION_LOT, {"ids": [999999]}, scope_a, profil="informatique"
            )
        )
        s_hors, b_hors, j_hors = _serialiser_refus(
            lambda: suppressions_api.preparer(
                session, suppressions_regles.SALARIES_SUPPRESSION_LOT, {"ids": [u_hors.id]}, scope_a, profil="informatique"
            )
        )
        assert s_inex == s_hors == 404
        assert b_inex == b_hors
        assert j_inex == j_hors == {"detail": "Salari\u00e9 introuvable", "code": "salarie_introuvable"}

        # 3) Simulation retrait anomalies : inexistant vs hors perimetre -> meme 404 + detail + code
        s_inex, b_inex, j_inex = _serialiser_refus(
            lambda: revues_rgpd_actions.preparer(
                session, revues_rgpd_actions_regles.RETRAIT_ANOMALIES, {"acces_ids": [999999]}, scope_a, profil="informatique"
            )
        )
        s_hors, b_hors, j_hors = _serialiser_refus(
            lambda: revues_rgpd_actions.preparer(
                session, revues_rgpd_actions_regles.RETRAIT_ANOMALIES, {"acces_ids": [ua_hors.id]}, scope_a, profil="informatique"
            )
        )
        assert s_inex == s_hors == 404
        assert b_inex == b_hors
        assert j_inex == j_hors == {"detail": "Acc\u00e8s introuvable", "code": "acces_introuvable"}

        # 4) Refus 403 (role insuffisant) sur suppressions_api.preparer : neutre entre inexistant et hors perimetre
        s_inex, b_inex, j_inex = _serialiser_refus(
            lambda: suppressions_api.preparer(
                session, suppressions_regles.SALARIE_SUPPRESSION, {"user_id": 999999}, scope_a, profil="rh"
            )
        )
        s_hors, b_hors, j_hors = _serialiser_refus(
            lambda: suppressions_api.preparer(
                session, suppressions_regles.SALARIE_SUPPRESSION, {"user_id": u_hors.id}, scope_a, profil="rh"
            )
        )
        assert s_inex == s_hors == 403
        assert b_inex == b_hors
        assert j_inex == j_hors == {"detail": suppressions_regles.RESERVE_INFORMATIQUE}
        assert j_inex.get("code") == j_hors.get("code") is None

        # 5) Refus 403 (role insuffisant et portee non globale) sur revues_rgpd_actions.preparer
        s_inex, b_inex, j_inex = _serialiser_refus(
            lambda: revues_rgpd_actions.preparer(
                session, revues_rgpd_actions_regles.RETRAIT_ANOMALIES, {"acces_ids": [999999]}, scope_a, profil="rh"
            )
        )
        s_hors, b_hors, j_hors = _serialiser_refus(
            lambda: revues_rgpd_actions.preparer(
                session, revues_rgpd_actions_regles.RETRAIT_ANOMALIES, {"acces_ids": [ua_hors.id]}, scope_a, profil="rh"
            )
        )
        assert s_inex == s_hors == 403
        assert b_inex == b_hors
        assert j_inex == j_hors == {"detail": parametrage_regles.ECRITURE_HUMAINE, "code": "droits_insuffisants"}
        assert j_inex.get("code") == j_hors.get("code") == "droits_insuffisants"

        s_inex, b_inex, j_inex = _serialiser_refus(
            lambda: revues_rgpd_actions.preparer(
                session, revues_rgpd_actions_regles.REVUE_CREATION, {"entite_ids": [999999]}, scope_a, profil="informatique"
            )
        )
        s_hors, b_hors, j_hors = _serialiser_refus(
            lambda: revues_rgpd_actions.preparer(
                session, revues_rgpd_actions_regles.REVUE_CREATION, {"entite_ids": [ent_b.id]}, scope_a, profil="informatique"
            )
        )
        assert s_inex == s_hors == 403
        assert b_inex == b_hors
        assert j_inex == j_hors == {"detail": parametrage_regles.PORTEE_GLOBALE_REQUISE, "code": "droits_insuffisants"}
        assert j_inex.get("code") == j_hors.get("code") == "droits_insuffisants"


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
