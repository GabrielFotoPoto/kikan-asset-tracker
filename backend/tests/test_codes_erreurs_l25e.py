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

"""Tests du lot L25e (issue #539) : codes d'erreur syntaxe URL GLPI et droits sur PUT /glpi/config."""
import ast
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

import pytest
from fastapi import FastAPI
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import glpi
from app.auth import get_current_account
from app.codes_erreurs import code_pour_message
from app.db import get_session
from app.main import http_exception_handler
from app.routers import glpi_admin


def _appeler_put_glpi_config(role: str, payload: dict) -> tuple[int, dict]:
    """Appelle PUT /glpi/config via ASGI avec le vrai gestionnaire d'exceptions et require_roles."""
    app_test = FastAPI()
    app_test.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app_test.include_router(glpi_admin.router)
    app_test.dependency_overrides[get_current_account] = lambda: SimpleNamespace(username="demo-test", role=role)
    app_test.dependency_overrides[get_session] = lambda: None

    body = json.dumps(payload).encode("utf-8")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "PUT",
        "scheme": "http",
        "path": "/glpi/config",
        "raw_path": b"/glpi/config",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode("ascii"))],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    morceaux: list[bytes] = []
    envoye = False

    async def receive():
        nonlocal envoye
        if not envoye:
            envoye = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app_test(scope, receive, send))
    return statut, json.loads(b"".join(morceaux))


def test_url_glpi_mal_formee_renvoie_400_avec_code_stable(monkeypatch):
    """GIVEN une URL GLPI mal formee WHEN on enregistre la config THEN 400 avec code stable et detail inchange."""
    statut, corps = _appeler_put_glpi_config("informatique", {"url": "glpi.exemple.test"})
    assert statut == 400
    assert corps == {
        "detail": "Adresse invalide : http(s)://serveur attendu",
        "code": "glpi_adresse_invalide",
    }

    statut, corps = _appeler_put_glpi_config("informatique", {"url": "https://demo:secret@glpi.exemple.test"})
    assert statut == 400
    assert corps == {
        "detail": "L'adresse ne doit contenir ni identifiants ni param\u00e8tres",
        "code": "glpi_adresse_identifiants_parametres_interdits",
    }

    monkeypatch.setattr(glpi, "IS_PROD", True)
    monkeypatch.delenv("KIKAN_GLPI_ALLOW_HTTP", raising=False)
    statut, corps = _appeler_put_glpi_config("informatique", {"url": "http://glpi.exemple.test"})
    assert statut == 400
    assert corps == {
        "detail": "HTTPS est exige en production (les jetons ne doivent pas circuler en clair)",
        "code": "glpi_https_exige_production",
    }


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_put_glpi_config_refuse_hors_informatique_sans_fuite(role):
    """GIVEN un utilisateur sans droit d'admin GLPI WHEN il appelle PUT /glpi/config THEN 403 inchange sans fuite."""
    statut, corps = _appeler_put_glpi_config(role, {"url": "glpi.exemple.test"})
    assert statut == 403
    assert corps == {"detail": "Droits insuffisants", "code": "droits_insuffisants"}


def test_tous_les_messages_de_url_syntax_problem_sont_enregistres():
    """Preuve AST : chaque chaine renvoyee par glpi._url_syntax_problem possede un code stable au registre."""
    arbre = ast.parse(Path(glpi.__file__).read_text(encoding="utf-8"))
    fn = next(
        n for n in ast.iter_child_nodes(arbre) if isinstance(n, ast.FunctionDef) and n.name == "_url_syntax_problem"
    )
    messages = [
        n.value.value
        for n in ast.walk(fn)
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
    ]
    assert len(messages) == 3
    for msg in messages:
        assert code_pour_message(msg) is not None, f"Message absent du registre : {msg!r}"
