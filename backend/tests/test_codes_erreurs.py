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

"""Socle des codes d'erreur (issue #539, lot L14, criteres 11 a 15).

Verifie :
- registre message -> code assemble depuis backend/app/codes/*.py, format strict des codes ;
- test AST (critere 14) : tout HTTPException a texte litteral hors /v1 est dans le registre,
  sauf les fichiers explicitement en attente des lots L15 a L17 ;
- gestionnaire d'exceptions (criteres 11, 12, 15) : ajoute "code" hors /v1, jamais sur /v1,
  corps 404 identique entre route inconnue et refus neutre ;
- coherence entre les codes du registre backend et frontend/src/i18n/{fr,en}/erreurs.js ;
- contrat OpenAPI /v1 inchange par rapport a docs/api/openapi-v1.json (critere 12).
"""
import asyncio
import json
import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import IntegrityError, TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.charte import MESSAGE_SATURATION, ServiceSature
from app.codes_erreurs import (
    FORMAT_CODE,
    REGISTRE,
    assembler_registres,
    code_pour_message,
    extraire_appels_a_message_hors_v1,
    extraire_http_exceptions_code,
    extraire_http_exceptions_litterales,
)

RACINE_DEPOT = Path(__file__).resolve().parents[2]
DOSSIER_APP = Path(__file__).resolve().parents[1] / "app"
CLE_CODE_JS = re.compile(r'"erreurs\.code\.([a-z][a-z0-9_]*)"\s*:')

# Liste justifiee des fichiers non encore migres (vide depuis la fin des lots L15 a L17 de #539).
# Chaque lot retire ses fichiers en meme temps qu'il ajoute ses modules dans backend/app/codes/.
FICHIERS_EN_ATTENTE_LOTS: dict[str, str] = {
}

# Messages dynamiques LDAP/SSO reserves aux administrateurs (hote, annuaire, erreur de connexion Microsoft) :
# jamais saisis par un utilisateur final, jamais dans le registre (lot L16b, #539).
EXCEPTIONS_LDAP_SSO_DYNAMIQUES: frozenset[tuple[str, int]] = frozenset({
    ("ldap_auth.py", 194),
    ("ldap_auth.py", 305),
    ("routers/sso.py", 428),
    ("routers/sso.py", 438),
})

# Fichiers ou le test etendu (suivi de Refus/RefusDeRole et f-strings, lot L16b) trouve des trous : 146 messages
# repartis sur 29 fichiers, trop pour une seule PR lisible. Decoupage propose (lots suivants de l'issue #539) :
# - L16c (arrivees/RH) : arrivees.py, besoins_api.py, remise_api.py, remise_service.py,
#   comptes_entites_actions.py, postes_api.py
# - L16d (RGPD/suppressions) : suppressions_api.py, revues_rgpd_actions.py, revue_acces.py
# - L16e (tickets/pieces jointes) : tickets.py, tickets_securite_api.py, attachments.py,
#   routers/assignments.py, routers/besoins.py
# - L16f (parametrage/connecteurs/apparence) : parametrage_service.py, connecteurs_actions.py,
#   apparence_chartes_api.py, exploitation_actions.py, routers/parametres.py, routers/policies.py,
#   routers/webhooks_api.py, rules.py
# - L16g (auth/integrations/import) : auth.py, routers/integrations.py, routers/import_data.py,
#   routers/applications.py, routers/previsions.py, routers/revue_periode.py, routers/revues.py
# Chaque lot retire ses fichiers de cette liste en meme temps qu'il ajoute ses codes.
FICHIERS_EN_ATTENTE_SUIVI_REFUS: frozenset[str] = frozenset({
    # L16c : postes_api.py et remise_service.py couverts par MOTIFS, restent ici jusqu'a L16b2
    "remise_service.py", "postes_api.py",
    # L16d : revues_rgpd_actions.py et revue_acces.py couverts par MOTIFS, restent ici jusqu'a L16b2
    "revues_rgpd_actions.py", "revue_acces.py", "tickets.py",
    "attachments.py", "routers/assignments.py", "routers/besoins.py",
    "parametrage_service.py", "connecteurs_actions.py", "apparence_chartes_api.py",
    "routers/parametres.py", "routers/policies.py", "routers/webhooks_api.py", "rules.py", "auth.py",
    "routers/integrations.py", "routers/import_data.py", "routers/applications.py", "routers/previsions.py",
    "routers/revue_periode.py", "routers/revues.py",
})


def test_format_strict_des_codes_du_registre():
    """Aucun code ne peut contenir d'espace, de majuscule, de parametre ou d'identifiant."""
    assert REGISTRE, "Le registre du socle ne doit pas etre vide"
    for message, code in REGISTRE.items():
        assert isinstance(message, str) and message.strip(), f"Message vide pour {code}"
        assert isinstance(code, str) and FORMAT_CODE.match(code), f"Code invalide : {code!r}"


def test_collision_entre_modules_refusee():
    """Deux modules ne peuvent pas associer deux codes differents au meme message."""
    with pytest.raises(ValueError, match="Conflit"):
        assembler_registres([
            ("module_a", {"Erreur A": "code_a"}),
            ("module_b", {"Erreur A": "code_b"}),
        ])
    # Meme code pour le meme message : autorise (idempotent).
    fusion = assembler_registres([
        ("module_a", {"Erreur A": "code_a"}),
        ("module_b", {"Erreur A": "code_a"}),
    ])
    assert fusion == {"Erreur A": "code_a"}


def test_code_invalide_refuse_a_lassemblage():
    with pytest.raises(ValueError, match="invalide"):
        assembler_registres([("module_x", {"Msg": "Code Invalide!"})])


def test_ast_detecte_http_exception_non_enregistre():
    """Critere 14 : l'analyseur AST repere les HTTPException litteraux positionnels et nommes."""
    source = (
        "from fastapi import HTTPException\n"
        "def f():\n"
        "    raise HTTPException(400, 'Message oublie positionnel')\n"
        "def g():\n"
        "    raise HTTPException(status_code=403, detail='Message oublie nomme')\n"
        "def h(x):\n"
        "    raise HTTPException(400, f'Dynamique {x}')\n"
    )
    trouves = extraire_http_exceptions_code(source)
    messages = [msg for _, msg in trouves]
    assert messages == ["Message oublie positionnel", "Message oublie nomme"]
    manquants = [msg for msg in messages if code_pour_message(msg) is None]
    assert len(manquants) == 2


def test_ast_couverture_http_exceptions_hors_v1():
    """Critere 14 : chaque HTTPException a texte litteral hors /v1 figure dans le registre,
    sauf les fichiers explicitement en attente de L15 a L17."""
    occurrences = extraire_http_exceptions_litterales(DOSSIER_APP)
    manquants = []
    for chemin, ligne, message in occurrences:
        if chemin in FICHIERS_EN_ATTENTE_LOTS:
            continue
        if code_pour_message(message) is None:
            manquants.append(f"{chemin}:{ligne}: {message!r}")
    assert not manquants, "HTTPException hors /v1 absents du registre :\n" + "\n".join(manquants)


def test_ast_suit_refus_jusqu_au_message_et_liste_les_fstrings_non_couvertes():
    """Lot L16b : suit HTTPException(x.code, x.message) jusqu'au message litteral ou a la constante de module de
    la classe Refus/RefusDeRole ; liste toute f-string de HTTPException/Refus hors /v1 ni dans CODES ni couverte
    par un MOTIFS, sauf les messages dynamiques LDAP/SSO reserves aux administrateurs (admis hors registre)."""
    occurrences = extraire_appels_a_message_hors_v1(DOSSIER_APP)
    manquants = []
    for chemin, ligne, message, est_fstring in occurrences:
        if (chemin, ligne) in EXCEPTIONS_LDAP_SSO_DYNAMIQUES or chemin in FICHIERS_EN_ATTENTE_SUIVI_REFUS:
            continue
        if est_fstring:
            manquants.append(f"{chemin}:{ligne}: f-string non couverte par CODES ni par un MOTIFS")
            continue
        if code_pour_message(message) is None:
            manquants.append(f"{chemin}:{ligne}: {message!r}")
    assert not manquants, "Messages Refus/HTTPException hors /v1 absents du registre :\n" + "\n".join(manquants)


def test_coherence_codes_backend_et_dictionnaires_frontend():
    """Chaque code du registre backend possede sa cle erreurs.code.<code> en fr et en en."""
    dossier_i18n = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier_i18n.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    codes_backend = set(REGISTRE.values())
    for langue in ("fr", "en"):
        fichier = dossier_i18n / langue / "erreurs.js"
        cles_js = set(CLE_CODE_JS.findall(fichier.read_text(encoding="utf-8")))
        absents = sorted(codes_backend - cles_js)
        assert not absents, f"Codes absents de i18n/{langue}/erreurs.js : {absents}"


def _construire_app_test() -> FastAPI:
    """Application minimale utilisant exactement les gestionnaires de app.main."""
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.main import (
        http_exception_handler,
        integrity_error_handler,
        pool_timeout_handler,
        service_sature_handler,
    )

    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    test_app.add_exception_handler(PoolTimeoutError, pool_timeout_handler)
    test_app.add_exception_handler(ServiceSature, service_sature_handler)
    test_app.add_exception_handler(IntegrityError, integrity_error_handler)

    @test_app.get("/demo/interdit")
    def route_interdit():
        raise HTTPException(403, "Droits insuffisants")

    @test_app.get("/demo/interdit-action")
    def route_interdit_action():
        raise HTTPException(403, "Droits insuffisants pour cette action")

    @test_app.get("/demo/refus-404")
    def route_refus_404():
        raise HTTPException(404, "Not Found")

    @test_app.get("/demo/non-enregistre")
    def route_non_enregistre():
        raise HTTPException(400, "Message temporaire non encore enregistre")

    @test_app.get("/demo/headers")
    def route_headers():
        raise HTTPException(401, "Authentification requise", headers={"WWW-Authenticate": "Bearer"})

    @test_app.get("/demo/surcharge")
    def route_surcharge():
        raise PoolTimeoutError("timeout")

    @test_app.get("/demo/sature")
    def route_sature():
        raise ServiceSature()

    @test_app.get("/v1/demo/interdit")
    def route_v1_interdit():
        raise HTTPException(403, "Droits insuffisants")

    @test_app.get("/v1/demo/sature")
    def route_v1_sature():
        raise ServiceSature()

    @test_app.get("/demo/l17-notes-interdites")
    def route_l17_notes_interdites():
        raise HTTPException(403, "Notes internes r\u00e9serv\u00e9es \u00e0 l'informatique")

    @test_app.get("/demo/l17-ticket-introuvable")
    def route_l17_ticket_introuvable():
        raise HTTPException(404, "Ticket introuvable")

    @test_app.get("/v1/demo/l17-ticket-introuvable")
    def route_v1_l17_ticket_introuvable():
        raise HTTPException(404, "Ticket introuvable")

    return test_app


def _appeler_asgi(app: FastAPI, path: str, method: str = "GET") -> tuple[int, dict[str, str], bytes]:
    """Appelle une application ASGI sans dependre de httpx/TestClient."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    entetes: dict[str, str] = {}
    morceaux: list[bytes] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
            for k, v in message.get("headers", ()):
                entetes[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, entetes, b"".join(morceaux)


def test_handler_ajoute_code_hors_v1_et_preserve_detail_et_entetes():
    """Critere 11 : hors /v1, detail francais inchange + code stable + en-tetes conserves."""
    app_test = _construire_app_test()

    statut, _, corps = _appeler_asgi(app_test, "/demo/interdit")
    assert statut == 403
    assert json.loads(corps) == {"detail": "Droits insuffisants", "code": "droits_insuffisants"}

    statut, hdrs, corps = _appeler_asgi(app_test, "/demo/headers")
    assert statut == 401
    assert hdrs.get("www-authenticate") == "Bearer"
    assert json.loads(corps) == {"detail": "Authentification requise", "code": "authentification_requise"}

    statut, _, corps = _appeler_asgi(app_test, "/demo/surcharge")
    assert statut == 503
    assert json.loads(corps)["code"] == "service_surcharge"

    statut, _, corps = _appeler_asgi(app_test, "/demo/sature")
    assert statut == 503
    assert json.loads(corps) == {"detail": MESSAGE_SATURATION, "code": "service_sature"}


def test_handler_sans_code_si_message_non_enregistre():
    """Un message non enregistre reste fonctionnel : detail seul, sans champ code."""
    app_test = _construire_app_test()
    statut, _, corps = _appeler_asgi(app_test, "/demo/non-enregistre")
    assert statut == 400
    data = json.loads(corps)
    assert data == {"detail": "Message temporaire non encore enregistre"}
    assert "code" not in data


def test_handler_v1_jamais_de_code():
    """Critere 12 : sur /v1 (y compris //v1/...), aucun champ code n'est ajoute."""
    app_test = _construire_app_test()

    for chemin in ("/v1/demo/interdit", "/v1/inconnue", "//v1/inconnue"):
        _, _, corps = _appeler_asgi(app_test, chemin)
        data = json.loads(corps)
        assert "detail" in data
        assert "code" not in data, f"Champ code present sur {chemin} : {data}"

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/sature")
    assert statut == 503
    assert json.loads(corps) == {"detail": MESSAGE_SATURATION}


def test_neutralite_404_et_403_pas_de_fuite_existence():
    """Critere 15 : 404 route inconnue == 404 refus neutre (corps identique) ;
    403 droits insuffisants partage le meme code neutre."""
    app_test = _construire_app_test()

    s_inconnue, _, b_inconnue = _appeler_asgi(app_test, "/route-qui-nexiste-pas")
    s_refus, _, b_refus = _appeler_asgi(app_test, "/demo/refus-404")
    assert s_inconnue == 404
    assert s_refus == 404
    assert b_inconnue == b_refus
    assert json.loads(b_refus) == {"detail": "Not Found", "code": "introuvable"}

    s_403_a, _, b_403_a = _appeler_asgi(app_test, "/demo/interdit")
    s_403_b, _, b_403_b = _appeler_asgi(app_test, "/demo/interdit-action")
    assert s_403_a == 403
    assert s_403_b == 403
    assert json.loads(b_403_a)["code"] == json.loads(b_403_b)["code"] == "droits_insuffisants"


def test_contrat_openapi_v1_inchange():
    """Critere 12 : docs/api/openapi-v1.json reste identique a l'export genere."""
    fichier_ref = RACINE_DEPOT / "docs" / "api" / "openapi-v1.json"
    if not fichier_ref.is_file():
        pytest.skip("docs/api/openapi-v1.json absent dans l'image backend (couvert par le job pytest du runner)")
    os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")
    from app.openapi_v1 import texte_v1

    reference = fichier_ref.read_text(encoding="utf-8")
    assert json.loads(texte_v1()) == json.loads(reference)


def test_l17_codes_droits_et_introuvable_hors_v1_vs_v1():
    """Lot L17 : 403/404 L17 enrichis d'un code hors /v1, sans code sur /v1."""
    app_test = _construire_app_test()

    statut, _, corps = _appeler_asgi(app_test, "/demo/l17-notes-interdites")
    assert statut == 403
    assert json.loads(corps) == {
        "detail": "Notes internes r\u00e9serv\u00e9es \u00e0 l'informatique",
        "code": "ticket_notes_internes_informatique",
    }

    statut, _, corps = _appeler_asgi(app_test, "/demo/l17-ticket-introuvable")
    assert statut == 404
    assert json.loads(corps) == {
        "detail": "Ticket introuvable",
        "code": "ticket_introuvable",
    }

    statut, _, corps = _appeler_asgi(app_test, "/v1/demo/l17-ticket-introuvable")
    assert statut == 404
    assert json.loads(corps) == {"detail": "Ticket introuvable"}
