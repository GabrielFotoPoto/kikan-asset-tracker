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

"""Tests unitaires des durcissements securite :
- filtrage des cles input/url dans les erreurs 422 ;
- en-tetes de defense en profondeur dans le middleware API (sans ecraser Cache-Control) ;
- directive explicite script-src 'self' dans frontend/nginx.conf.
"""
import asyncio
import json
import json as json_mod
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response

from app import recherche_erreurs
from app.audit_revues_regles import RECHERCHE_LIGNES_V1
from app.lectures_regles import RECHERCHE_V1


@pytest.fixture
def main_mod(monkeypatch):
    """app.main exige une cle de session en production : mode developpement le temps de l'import."""
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import main as module
    return module


def _fake_request(path: str, method: str = "GET", route_path: str | None = None) -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "scheme": "http",
        "server": ("testserver", 80),
    }
    if route_path is not None:
        scope["route"] = SimpleNamespace(path=route_path)
    return Request(scope)


def test_filtrer_erreurs_validation_retire_input_et_url(main_mod):
    brut = [
        {
            "type": "string_type",
            "loc": ("body", "password"),
            "msg": "Input should be a valid string",
            "input": ["SECRET_123"],
            "url": "https://errors.pydantic.dev/2.14/v/string_type",
        },
        {
            "type": "value_error",
            "loc": ("body", "email"),
            "msg": "Value error, Adresse e-mail invalide",
            "input": "jean.dupont@exemple.test",
            "ctx": {"error": ValueError("Adresse e-mail invalide")},
            "url": "https://errors.pydantic.dev/2.14/v/value_error",
        },
    ]
    nettoye = main_mod._filtrer_erreurs_validation(brut)
    assert len(nettoye) == 2
    for item in nettoye:
        assert "input" not in item
        assert "url" not in item
    assert nettoye[0]["loc"] == ("body", "password")
    assert nettoye[0]["type"] == "string_type"
    assert "ctx" in nettoye[1]


def test_validation_handler_sans_input_ni_url_ni_valeur_saisie(main_mod):
    exc = RequestValidationError(
        [
            {
                "type": "missing",
                "loc": ("body", "username"),
                "msg": "Field required",
                "input": {"password": "MON_MOT_DE_PASSE_SECRET"},
                "url": "https://errors.pydantic.dev/2.14/v/missing",
            },
            {
                "type": "value_error",
                "loc": ("body", "email"),
                "msg": "Value error, Adresse invalide",
                "input": "nom@exemple.test",
                "ctx": {"error": ValueError("Adresse invalide")},
                "url": "https://errors.pydantic.dev/2.14/v/value_error",
            },
        ]
    )
    req = _fake_request("/auth/login", method="POST", route_path="/auth/login")
    resp = asyncio.run(main_mod.validation_handler(req, exc))
    assert resp.status_code == 422
    txt = resp.body.decode("utf-8")
    assert "MON_MOT_DE_PASSE_SECRET" not in txt
    assert "nom@exemple.test" not in txt
    data = json.loads(txt)
    assert len(data["detail"]) == 2
    for err in data["detail"]:
        assert "input" not in err
        assert "url" not in err


def test_validation_handler_designe_le_champ_fautif_des_recherches_v1(main_mod):
    """Le champ a corriger est designe : le modele de la route donne la liste des champs declares."""
    cas = [
        (RECHERCHE_V1, "limit", ("body", "limit")),
        (RECHERCHE_V1, "q", ("body", "q")),
        (RECHERCHE_LIGNES_V1, "limit", ("body", "limit")),
        (RECHERCHE_LIGNES_V1, "offset", ("body", "offset")),
    ]
    for route, champ, attendu in cas:
        exc = RequestValidationError(
            [{"type": "value_error", "loc": ("body", champ), "msg": "Valeur invalide",
              "input": "DONNEE_NOMINATIVE", "ctx": {"error": ValueError("x")},
              "url": "https://errors.pydantic.dev/2.14/v/value_error"}]
        )
        req = _fake_request(route, method="POST", route_path=route)
        resp = asyncio.run(main_mod.validation_handler(req, exc))
        assert resp.status_code == 422
        corps = json.loads(resp.body.decode("utf-8"))
        assert corps == {"detail": [{"loc": list(attendu), "msg": "Recherche invalide", "type": "value_error"}]}
        # La valeur envoyee, le detail technique et l'url de Pydantic ne sont jamais renvoyes.
        texte = resp.body.decode("utf-8")
        assert "DONNEE_NOMINATIVE" not in texte
        assert "input" not in texte
        assert "ctx" not in texte
        assert "url" not in texte


def test_validation_handler_cache_un_champ_inconnu_des_recherches_v1(main_mod):
    """Champ inconnu : le nom vient du client, il ne doit pas etre renvoye (vie privee)."""
    for route in (RECHERCHE_V1, RECHERCHE_LIGNES_V1):
        exc = RequestValidationError(
            [{"type": "extra_forbidden", "loc": ("body", "nom@exemple.test"),
              "msg": "Extra inputs are not permitted", "input": {"nom@exemple.test": 1},
              "url": "https://errors.pydantic.dev/2.14/v/extra_forbidden"}]
        )
        req = _fake_request(route, method="POST", route_path=route)
        resp = asyncio.run(main_mod.validation_handler(req, exc))
        assert resp.status_code == 422
        corps = json.loads(resp.body.decode("utf-8"))
        assert corps == {
            "detail": [{"loc": ["body"], "msg": "Recherche invalide", "type": "value_error"}]
        }
        assert "nom@exemple.test" not in resp.body.decode("utf-8")


def test_validation_handler_conserve_comportement_minimal_recherches_v1(main_mod):
    """Corps illisible (erreur sans champ designable) : message generique conserve."""
    exc = RequestValidationError(
        [{"type": "missing", "loc": ("body", "terme"), "msg": "Field required", "input": {"terme": "Dupont"}}]
    )
    for route in (RECHERCHE_V1, RECHERCHE_LIGNES_V1):
        req = _fake_request(route, method="POST", route_path=route)
        resp = asyncio.run(main_mod.validation_handler(req, exc))
        assert resp.status_code == 422
        assert json.loads(resp.body.decode("utf-8")) == {
            "detail": [{"loc": ["body"], "msg": "Recherche invalide", "type": "value_error"}]
        }


def test_champ_fautif_refuse_un_champ_non_declare():
    """Un nom de champ absent du modele de la route n'est jamais designe, meme s'il n'est pas inconnu."""
    erreurs = [{"type": "value_error", "loc": ("body", "secret"), "msg": "invalide"}]
    assert recherche_erreurs.champ_fautif(RECHERCHE_V1, erreurs) is None
    assert recherche_erreurs.champ_fautif(RECHERCHE_V1, []) is None
    assert recherche_erreurs.champ_fautif("/v1/autre", erreurs) is None
    erreurs_deux = [
        {"type": "value_error", "loc": ("body", "limit"), "msg": "invalide"},
        {"type": "value_error", "loc": ("body", "q"), "msg": "invalide"},
    ]
    assert recherche_erreurs.champ_fautif(RECHERCHE_V1, erreurs_deux) is None


def test_champ_fautif_ignore_un_sous_champ_imbrique():
    """Un sous-champ imbrique n'est pas designe : seul un champ directement declare l'est."""
    erreurs = [{"type": "value_error", "loc": ("body", "filtre", "q"), "msg": "invalide"}]
    assert recherche_erreurs.champ_fautif(RECHERCHE_V1, erreurs) is None
    erreurs_profonde = [{"type": "value_error", "loc": ("body", "a", "b", "c"), "msg": "invalide"}]
    assert recherche_erreurs.champ_fautif(RECHERCHE_V1, erreurs_profonde) is None
    # Un champ declare reste designe quand le loc est exactement (body, champ).
    erreurs_directes = [{"type": "value_error", "loc": ("body", "q"), "msg": "invalide"}]
    assert recherche_erreurs.champ_fautif(RECHERCHE_V1, erreurs_directes) == "q"
    # Un loc qui ne commence pas par body n'est pas designe non plus.
    erreurs_query = [{"type": "value_error", "loc": ("query", "q"), "msg": "invalide"}]
    assert recherche_erreurs.champ_fautif(RECHERCHE_V1, erreurs_query) is None


def test_middleware_pose_entetes_securite_et_cache_control_si_absent(main_mod):
    for path in ("/health", "/auth/login", "/v1/entites"):
        req = _fake_request(path, method="GET")

        async def _call_next(_req):
            return Response(content=b"ok", status_code=200)

        resp = asyncio.run(main_mod.audit_and_headers(req, _call_next))
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("Referrer-Policy") == "no-referrer"
        assert resp.headers.get("Cache-Control") == "no-store"


def test_middleware_necrase_pas_cache_control_existant(main_mod):
    for header_name, header_val in (
        ("Cache-Control", "private, max-age=300"),
        ("cache-control", "public, max-age=60"),
    ):
        req = _fake_request("/branding/icone", method="GET")

        async def _call_next(_req, k=header_name, v=header_val):
            return Response(content=b"png", status_code=200, headers={k: v})

        resp = asyncio.run(main_mod.audit_and_headers(req, _call_next))
        assert resp.headers.get("Cache-Control") == header_val
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("Referrer-Policy") == "no-referrer"


def test_nginx_csp_contient_script_src_self():
    nginx_conf = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"
    if not nginx_conf.is_file():
        return
    txt = nginx_conf.read_text(encoding="utf-8")
    m = re.search(r'add_header\s+Content-Security-Policy\s+"([^"]+)"', txt)
    assert m is not None
    csp = m.group(1)
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "font-src 'self'" in csp
    font_dir = next((d.strip() for d in csp.split(";") if d.strip().startswith("font-src")), "")
    assert font_dir == "font-src 'self'"
    script_dir = next((d.strip() for d in csp.split(";") if d.strip().startswith("script-src")), "")
    assert "unsafe-inline" not in script_dir
    assert "unsafe-eval" not in script_dir


# --- #625 : loc des 422 /v1 hors recherche : jamais une cle choisie par le client ---

ROUTE_REVUE_V1 = "/v1/parametres/revue-acces"
CLES_HOSTILES = [
    "jean.dupont@exemple.test",
    "DEMO-" + "A" * 5000,
    "<script>alert(1)</script>'\"; DROP TABLE x;--",
    "ZZ-TEST-0001\n\u202e",
]


def _route(main_mod, chemin):
    from app.routers import api_v1
    return next(r for r in api_v1.router.routes if getattr(r, "path", None) == chemin and "PUT" in r.methods)


def _validation_v1(main_mod, erreurs):
    route = _route(main_mod, ROUTE_REVUE_V1)
    req = _fake_request(ROUTE_REVUE_V1, method="PUT", route_path=ROUTE_REVUE_V1)
    req.scope["route"] = route
    resp = asyncio.run(main_mod.validation_handler(req, RequestValidationError(erreurs)))
    assert resp.status_code == 422
    return resp.body.decode("utf-8"), json.loads(resp.body)["detail"]


@pytest.mark.parametrize("cle", CLES_HOSTILES)
def test_422_v1_ne_reflechit_pas_une_cle_hostile(main_mod, cle):
    txt, detail = _validation_v1(main_mod, [
        {"type": "extra_forbidden", "loc": ("body", cle), "msg": "Extra inputs are not permitted", "input": "x"},
        {"type": "int_type", "loc": ("body", "periode_mois", cle), "msg": "invalide", "input": "x"},
    ])
    assert cle not in txt
    assert "DEMO-" not in txt and "exemple.test" not in txt and "script" not in txt
    assert detail[0]["loc"] == ["body", "(champ inconnu)"]
    assert detail[1]["loc"] == ["body", "periode_mois", "(champ inconnu)"]
    assert len(txt) < 1000


def test_422_v1_conserve_les_champs_declares_et_les_indices(main_mod):
    _, detail = _validation_v1(main_mod, [
        {"type": "missing", "loc": ("body", "periode_mois"), "msg": "Field required", "input": {}},
        {"type": "int_type", "loc": ("body", "periode_mois", 0), "msg": "invalide"},
    ])
    assert detail[0]["loc"] == ["body", "periode_mois"]
    assert detail[0]["msg"] == "Field required" and detail[0]["type"] == "missing"
    assert detail[1]["loc"] == ["body", "periode_mois", 0]


def test_422_hors_v1_inchange(main_mod):
    exc = RequestValidationError([{"type": "extra_forbidden", "loc": ("body", "champ_libre"), "msg": "m"}])
    req = _fake_request("/auth/login", method="POST", route_path="/auth/login")
    resp = asyncio.run(main_mod.validation_handler(req, exc))
    assert json.loads(resp.body)["detail"][0]["loc"] == ["body", "champ_libre"]

# --- collisions : une cle libre qui porte le nom d'un champ declare ailleurs ---

class _ClientASGI:
    """Client minimal qui appelle l'application ASGI directement (sans httpx ni TestClient)."""

    def __init__(self, app):
        self.app = app

    def put(self, chemin, json):
        corps = json_mod.dumps(json).encode("utf-8")
        envoyes = []
        livre = False

        async def receive():
            nonlocal livre
            if livre:
                return {"type": "http.disconnect"}
            livre = True
            return {"type": "http.request", "body": corps, "more_body": False}

        async def send(message):
            envoyes.append(message)

        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "PUT",
            "scheme": "http", "path": chemin, "raw_path": chemin.encode("ascii"), "query_string": b"",
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(corps)).encode())],
            "client": ("127.0.0.1", 50000), "server": ("testserver", 80),
        }
        asyncio.run(self.app(scope, receive, send))
        statut = next(m["status"] for m in envoyes if m["type"] == "http.response.start")
        brut = b"".join(m.get("body", b"") for m in envoyes if m["type"] == "http.response.body")
        return SimpleNamespace(status_code=statut, text=brut.decode("utf-8"), json=lambda: json_mod.loads(brut))


@pytest.fixture
def client_v1(main_mod):
    """Vraies requetes sur les vraies routes : seuls l'authentification et la session sont remplaces."""
    from app.apitoken import api_auth
    from app.db import get_session
    main_mod.app.dependency_overrides[api_auth] = lambda: SimpleNamespace(need=lambda *_: None)
    main_mod.app.dependency_overrides[get_session] = lambda: None
    yield _ClientASGI(main_mod.app)
    main_mod.app.dependency_overrides.clear()


def _locs(reponse):
    assert reponse.status_code == 422
    return [e["loc"] for e in reponse.json()["detail"]]


def test_422_reel_cle_de_dict_nommee_comme_un_champ_declare(client_v1):
    # delais_cibles_heures est un dict[str, int] : "cloture_auto_jours" y est une cle libre, pas le champ racine.
    rep = client_v1.put("/v1/parametres/tickets", json={
        "cloture_auto_jours": 1,
        "delais_cibles_heures": {"cloture_auto_jours": "x", "jean.dupont@exemple.test": "y"}})
    locs = _locs(rep)
    assert locs == [["body", "delais_cibles_heures", "(champ inconnu)"]] * 2
    assert "exemple.test" not in rep.text and "cloture_auto_jours" not in rep.text


def test_422_reel_cles_de_dicts_glpi_nommees_comme_des_champs_declares(client_v1):
    rep = client_v1.put("/v1/glpi/config", json={"entites": {"profil": "x"}, "champs": {"entite_glpi": 1}})
    assert _locs(rep) == [["body", "entites", "(champ inconnu)"], ["body", "champs", "(champ inconnu)"]]
    assert "profil" not in rep.text and "entite_glpi" not in rep.text


def test_422_reel_champ_declare_conserve_et_extra_a_la_racine_masque(client_v1):
    rep = client_v1.put("/v1/parametres/tickets",
                        json={"cloture_auto_jours": "x", "delais_cibles_heures": {}, "profil": 1})
    locs = _locs(rep)
    assert ["body", "cloture_auto_jours"] in locs
    assert ["body", "(champ inconnu)"] in locs   # "profil" n'est declare que dans un autre modele
    assert "profil" not in rep.text


def test_loc_sur_suit_le_chemin_dans_un_modele_imbrique_avec_alias():
    from typing import Any
    from pydantic import BaseModel, ConfigDict, Field
    from app.erreurs_validation_v1 import loc_sur

    class Interne(BaseModel):
        model_config = ConfigDict(populate_by_name=True)
        valeur_interne: int = Field(alias="valeurInterne")
        libre: dict[str, Any] = {}

    class Racine(BaseModel):
        enfant: Interne
        liste: list[Interne] = []
        valeur_interne: int = 0

    racines = {"body": Racine}
    assert loc_sur(("body", "enfant", "valeurInterne"), racines) == ["body", "enfant", "valeurInterne"]
    assert loc_sur(("body", "liste", 2, "valeurInterne"), racines) == ["body", "liste", 2, "valeurInterne"]
    # l'alias de Interne n'est pas un champ de Racine, et rien n'est declare sous une cle libre
    assert loc_sur(("body", "valeurInterne"), racines) == ["body", "(champ inconnu)"]
    assert loc_sur(("body", "enfant", "libre", "valeur_interne"), racines) == ["body", "enfant", "libre", "(champ inconnu)"]
    assert loc_sur(("body", "enfant", "libre", "valeur_interne", "enfant"), racines) == \
        ["body", "enfant", "libre", "(champ inconnu)", "(champ inconnu)"]
    assert loc_sur(("body", "enfant", "enfant"), racines) == ["body", "enfant", "(champ inconnu)"]


def test_loc_sur_parametres_de_requete_et_origine_inconnue():
    from app.erreurs_validation_v1 import loc_sur
    racines = {"query": {"dry_run": bool}, "body": None}
    assert loc_sur(("query", "dry_run"), racines) == ["query", "dry_run"]
    assert loc_sur(("query", "autre"), racines) == ["query", "(champ inconnu)"]
    assert loc_sur(("jean.dupont@exemple.test", "dry_run"), racines)[0] == "(champ inconnu)"
