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

"""Codes d'erreur du lot L15 : authentification, droits, RGPD (issue #539, T2).

Verifie :
- couverture des constantes de messages des modules L15 (en plus du test AST des litteraux) ;
- reponses uniformes de connexion et de reinitialisation (aucune distinction de code) ;
- neutralite des 404 hors perimetre / inconnus et des confirmations ;
- ajout du code hors /v1 et absence sur /v1 pour un message L15.
"""
import asyncio
import json
import os

from fastapi import FastAPI, HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

from app.apitoken import CONFIRMATION_REQUISE, JETON_INVALIDE
from app.auth import MAX_PASSWORD_BYTES, MIN_PASSWORD_LEN
from app.codes_erreurs import code_pour_message
from app.confirmations import DELEGATION_INVALIDE, INTROUVABLE, MESSAGES, TROP_EN_ATTENTE
from app.main import http_exception_handler
from app.routers.auth import AUTO_DESACTIVATION, DERNIER_INFORMATIQUE, DERNIER_SECOURS, SESSION_TERMINEE
from app.scope import HORS_PERIMETRE


def test_constantes_l15_toutes_enregistrees():
    """Toutes les constantes de messages d'erreur du lot L15 ont un code stable."""
    constantes = [
        f"Mot de passe trop long ({MAX_PASSWORD_BYTES} octets maximum)",
        f"Mot de passe trop court ({MIN_PASSWORD_LEN} caract\u00e8res minimum)",
        SESSION_TERMINEE,
        AUTO_DESACTIVATION,
        DERNIER_INFORMATIQUE,
        DERNIER_SECOURS,
        JETON_INVALIDE,
        CONFIRMATION_REQUISE,
        DELEGATION_INVALIDE,
        INTROUVABLE,
        TROP_EN_ATTENTE,
        HORS_PERIMETRE,
        "Une entit\u00e9 de votre p\u00e9rim\u00e8tre est requise",
        *MESSAGES.values(),
    ]
    manquantes = [m for m in constantes if code_pour_message(m) is None]
    assert not manquantes, f"Constantes L15 absentes du registre : {manquantes}"


def test_uniformite_connexion_reinitialisation_et_neutralite_404():
    """Aucun code ne distingue compte inconnu / mot de passe faux / compte desactive ;
    les 404 neutres et doublons de formulation partagent un code unique."""
    assert code_pour_message("Identifiants invalides") == "identifiants_invalides"
    assert (
        code_pour_message("Lien invalide ou expir\u00e9 : refaites une demande de r\u00e9initialisation")
        == "lien_reinitialisation_invalide"
    )
    assert code_pour_message("Compte inconnu ou d\u00e9sactiv\u00e9") == "compte_inconnu_ou_desactive"

    # Neutralite 404 confirmations : introuvable ou autre conversation -> meme code.
    assert code_pour_message(INTROUVABLE) == "confirmation_introuvable"
    assert (
        code_pour_message("Confirmation introuvable ou d'une autre conversation")
        == "confirmation_introuvable"
    )

    # Neutralite 404 portee : meme code pour entite, salarie, affectation.
    assert code_pour_message("Entit\u00e9 introuvable") == "entite_introuvable"
    assert code_pour_message("Utilisateur introuvable") == "utilisateur_introuvable"
    assert code_pour_message("Affectation introuvable") == "affectation_introuvable"

    # Deux formulations equivalentes du compte gere par M365/AD -> meme code.
    assert (
        code_pour_message(
            "Ce compte est g\u00e9r\u00e9 par Microsoft 365 ou Active Directory : il n'a pas de mot de passe local"
        )
        == code_pour_message(
            "Ce compte est g\u00e9r\u00e9 par Microsoft 365 ou Active Directory : pas de mot de passe local"
        )
        == "compte_externe_sans_mot_de_passe"
    )

    # Session invalide (auth.py et routers/confirmations.py) -> meme code.
    assert (
        code_pour_message("Token invalide ou expir\u00e9")
        == code_pour_message("Session invalide ou expir\u00e9e")
        == "session_invalide"
    )


def _appeler_asgi(app: FastAPI, path: str) -> tuple[int, bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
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


def test_handler_l15_hors_v1_et_sans_code_sur_v1():
    """Hors /v1 : detail francais inchange + code L15 ; sur /v1 : jamais de champ code."""
    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @test_app.post("/auth/login-demo")
    def login_demo():
        raise HTTPException(401, "Identifiants invalides")

    @test_app.post("/v1/auth-demo")
    def v1_demo():
        raise HTTPException(401, JETON_INVALIDE)

    statut, corps = _appeler_asgi(test_app, "/auth/login-demo")
    assert statut == 401
    assert json.loads(corps) == {"detail": "Identifiants invalides", "code": "identifiants_invalides"}

    statut_v1, corps_v1 = _appeler_asgi(test_app, "/v1/auth-demo")
    assert statut_v1 == 401
    data_v1 = json.loads(corps_v1)
    assert data_v1 == {"detail": JETON_INVALIDE}
    assert "code" not in data_v1
