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

"""Caractere NUL sur /v1 (app.nul_v1) : chemin remplace (404 naturel de la route), 422 pour requete, corps et PUT {id_externe}.

L'effet sur les vraies routes est verifie par tests/v1_nul_check.py."""
import asyncio

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import nul_v1


def requete(methode="GET", chemin=None, query=b"", corps=b"", type_contenu=b"application/json"):
    async def recevoir():
        return {"type": "http.request", "body": corps, "more_body": False}
    return Request({"type": "http", "method": methode, "path": "/v1/x", "query_string": query,
                    "headers": [(b"content-type", type_contenu)] if type_contenu else [],
                    "path_params": dict(chemin or {})}, recevoir)


def statut(r, corps_nul=False):
    try:
        nul_v1.refuser_nul(r, corps_nul)
    except HTTPException as e:
        return e.status_code
    return 200


def corps_nul(brut, methode="POST", chemin=(("reference", "TCK-1"),), **kw):
    return asyncio.run(nul_v1.corps_contient_nul(requete(methode, dict(chemin), corps=brut, **kw)))


@pytest.mark.parametrize("methode", ["GET", "POST", "PATCH", "DELETE", "PUT"])
def test_chemin_nul_remplace(methode):
    r = requete(methode, {"reference": "TCK\x001", "pj_id": "3"})
    assert statut(r) == 200
    assert "\x00" not in r.path_params["reference"] and r.path_params["reference"] != "TCK1"
    assert r.path_params["pj_id"] == "3"


def test_chemin_ordinaire_inchange():
    r = requete(chemin={"reference": "TCK-1"})
    assert statut(r) == 200 and r.path_params == {"reference": "TCK-1"}


def test_put_id_externe_nul_422():
    assert statut(requete("PUT", {"id_externe": "a\x00"})) == 422


@pytest.mark.parametrize("query", [b"q=a%00b", b"a%00b=1", b"q=ok&q=%00"])
def test_requete_nul_422(query):
    assert statut(requete(query=query)) == 422


def test_requete_ordinaire_acceptee():
    assert statut(requete(query=b"q=%2500")) == 200


@pytest.mark.parametrize("brut", [rb'{"a":"x\u0000"}', rb'{"a":[{"b":"\u0000"}]}', rb'{"x\u0000":1}', rb'"\u0000"'])
def test_corps_nul_detecte(brut):
    assert corps_nul(brut) is True
    assert statut(requete("POST", {"reference": "TCK-1"}), True) == 422


@pytest.mark.parametrize("chemin", [{}, {"id_externe": "a"}])
def test_corps_nul_laisse_aux_routes_ailleurs(chemin):
    assert statut(requete("PUT", chemin), True) == 200


def test_refus_du_pilote_reconnu():
    assert nul_v1.est_refus_nul(ValueError("A string literal cannot contain NUL (0x00) characters."))
    assert not nul_v1.est_refus_nul(ValueError("autre"))


@pytest.mark.parametrize("brut", [rb'{"a":"\\u0000 en texte"}', b"{}", b"", b"pas du json", b'{"a":1,"b":null}'])
def test_corps_sans_nul(brut):
    assert corps_nul(brut) is False


def test_corps_tres_imbrique():
    assert corps_nul(b'{"a":' + b"[" * 900 + rb'"\u0000"' + b"]" * 900 + b"}") is True


@pytest.mark.parametrize("type_contenu", [b"Application/JSON", b"application/problem+json; charset=utf-8"])
def test_type_json_sans_tenir_compte_de_la_casse(type_contenu):
    assert corps_nul(rb'{"a":"\u0000"}', type_contenu=type_contenu) is True


@pytest.mark.parametrize("cas", [{"methode": "GET"}, {"methode": "DELETE"}, {"chemin": ()},
                                 {"type_contenu": b"multipart/form-data; boundary=json1"}])
def test_corps_jamais_lu_hors_actions_ticket(cas):
    async def interdit():
        raise AssertionError("corps lu")
    r = requete(cas.get("methode", "POST"), dict(cas.get("chemin", (("reference", "TCK-1"),))),
                type_contenu=cas.get("type_contenu", b"application/json"))
    r._receive = interdit
    assert asyncio.run(nul_v1.corps_contient_nul(r)) is False


def test_remplacant_impossible_a_pre_creer():
    assert len(nul_v1._REMPLACANT) > 16 and len(nul_v1._REMPLACANT) <= 32


def test_corps_non_json_non_lu():
    assert corps_nul(rb'{"a":"\u0000"}', type_contenu=b"multipart/form-data; boundary=z") is False
