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

"""Couverture prouvee des 6 relais RGPD / chartes / suppressions (issue #539, lot L17b).

Verifie sans base ni frontend/ :
- exhaustivite des relais revues_rgpd_actions._refus, _situation_conservation, _appliquer_conservation ;
- exhaustivite du relai routers/policies._erreur_charte face a tous les CharteError de charte.py et docx_convert.py ;
- relais suppressions_api._preparer_salarie et _preparer_materiel ;
- fermeture par defaut (aucun detail interne ne ressort sur exception inattendue) ;
- neutralite et identite des refus 403/404 hors champ "code".
"""
import ast
import asyncio
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", "cle-test-unitaire-factice-32-caracteres-minimum")

import pytest
from fastapi import FastAPI, HTTPException, UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import charte, docx_convert, revues_rgpd_actions, revues_rgpd_actions_regles as rgpd_regles, suppressions_api
from app.arrivees import Refus
from app.codes_erreurs import code_pour_message
from app.main import http_exception_handler
from app.models import AssetStatus
from app.routers import policies as policies_ui
from app.scope import Scope

DOSSIER_APP = Path(__file__).resolve().parents[1] / "app"


def _appeler_asgi(app: FastAPI, path: str, method: str = "GET") -> tuple[int, dict]:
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
    return statut, json.loads(b"".join(morceaux).decode("utf-8"))


def _extraire_messages_exception(chemin: Path, nom_exc: str, fonctions: set[str] | None = None) -> list[str]:
    """Extrait tous les messages passes a `nom_exc(...)` dans un module (ou un sous-ensemble de fonctions)."""
    arbre = ast.parse(chemin.read_text(encoding="utf-8"))
    constantes: dict[str, str] = {}
    for noeud in ast.iter_child_nodes(arbre):
        if isinstance(noeud, ast.Assign) and len(noeud.targets) == 1 and isinstance(noeud.targets[0], ast.Name):
            if isinstance(noeud.value, ast.Constant) and isinstance(noeud.value.value, str):
                constantes[noeud.targets[0].id] = noeud.value.value

    def _resoudre(noeud: ast.AST) -> str:
        if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
            return noeud.value
        if isinstance(noeud, ast.Name) and noeud.id in constantes:
            return constantes[noeud.id]
        if isinstance(noeud, ast.Attribute) and noeud.attr == "REVUE_LANCEMENT_EN_COURS":
            return "Un lancement de revue est d\xe9j\xe0 en cours : r\xe9essayez dans quelques instants"
        if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Add):
            return _resoudre(noeud.left) + _resoudre(noeud.right)
        if isinstance(noeud, ast.JoinedStr):
            return "".join(
                v.value if isinstance(v, ast.Constant) else "12"
                for v in noeud.values
            )
        raise AssertionError(f"Expression non resolue dans {chemin.name}: {ast.dump(noeud)}")

    racines = (
        [n for n in ast.iter_child_nodes(arbre) if isinstance(n, ast.FunctionDef) and n.name in fonctions]
        if fonctions is not None
        else [arbre]
    )
    messages: list[str] = []
    for racine in racines:
        for noeud in ast.walk(racine):
            if not isinstance(noeud, ast.Call):
                continue
            fn = noeud.func
            nom = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
            if nom != nom_exc:
                continue
            arg = noeud.args[1] if nom_exc == "HTTPException" else noeud.args[0]
            messages.append(_resoudre(arg))
    return messages


def test_erreur_charte_couvre_tous_les_charte_error_et_echoue_ferme():
    """Tous les CharteError de charte.py et docx_convert.py conservent leur texte exact et ont un code."""
    messages = (
        _extraire_messages_exception(DOSSIER_APP / "charte.py", "CharteError")
        + _extraire_messages_exception(DOSSIER_APP / "docx_convert.py", "CharteError")
    )
    assert messages
    for msg in messages:
        exc = policies_ui._erreur_charte(charte.CharteError(msg))
        assert exc.status_code == 400
        assert exc.detail == msg
        assert code_pour_message(exc.detail) is not None

    # Fermeture par defaut : un detail interne inattendu ne ressort jamais.
    inattendu = policies_ui._erreur_charte(charte.CharteError("trace interne /etc/passwd"))
    assert inattendu.status_code == 400
    assert "passwd" not in str(inattendu.detail)
    assert code_pour_message(inattendu.detail) is not None


def test_refus_revues_couvre_tous_les_http_exception_sources_et_echoue_ferme():
    """Tous les HTTPException relayes par revues_rgpd_actions._refus conservent texte et statut (400 -> 409)."""
    messages = (
        _extraire_messages_exception(
            DOSSIER_APP / "revue_acces.py",
            "HTTPException",
            fonctions={"_creer_dans_session", "creer", "_retirer_dans_session"},
        )
        + _extraire_messages_exception(
            DOSSIER_APP / "routers" / "revue_periode.py",
            "HTTPException",
            fonctions={"_application", "appliquer_periode", "appliquer_periode_application"},
        )
    )
    assert messages
    for msg in messages:
        statut_source = 404 if "introuvable" in msg.lower() else (400 if "Aucun acc\xe8s actif" in msg else 409)
        refus = revues_rgpd_actions._refus(HTTPException(statut_source, msg))
        assert refus.code == (409 if statut_source in (400, 409) else statut_source)
        assert refus.message == msg
        assert code_pour_message(refus.message) is not None

    # Fermeture par defaut : un detail interne inattendu ne ressort jamais.
    inattendu = revues_rgpd_actions._refus(HTTPException(400, "erreur SQL interne"))
    assert inattendu.code == 409
    assert "SQL" not in inattendu.message
    assert code_pour_message(inattendu.message) is not None


def test_situation_conservation_relaye_les_4_refus_et_echoue_ferme(monkeypatch):
    actuelles = {c: 12 for c in rgpd_regles.CHAMPS_CONSERVATION}
    monkeypatch.setattr(revues_rgpd_actions.rgpd_ui, "reglages", lambda _s: dict(actuelles))

    cas = [
        ({"champ_inconnu": 24}, "Champ inconnu : champ_inconnu", "rgpd_conservation_champ_inconnu"),
        ({"retention_audit_mois": 0}, rgpd_regles.AUDIT_ILLIMITE_A_L_ECRAN, "rgpd_audit_illimite_api_interdit"),
        ({"retention_audit_mois": 3}, rgpd_regles.AUDIT_BORNES_API, "rgpd_audit_retention_hors_bornes"),
        ({"mois": 6}, rgpd_regles.BAISSE_A_L_ECRAN, "rgpd_conservation_baisse_interdite"),
    ]
    for item, attendu, code_attendu in cas:
        with pytest.raises(Refus) as exc_info:
            revues_rgpd_actions._situation_conservation(None, item)
        assert exc_info.value.code == 422
        assert exc_info.value.message == attendu
        assert code_pour_message(exc_info.value.message) == code_attendu

    # ValueError inattendu -> fermeture par defaut sans fuite.
    monkeypatch.setattr(
        revues_rgpd_actions.regles,
        "conservation_demandee",
        lambda _a, _d: (_ for _ in ()).throw(ValueError("detail interne secret")),
    )
    with pytest.raises(Refus) as exc_info:
        revues_rgpd_actions._situation_conservation(None, {"mois": 24})
    assert exc_info.value.code == 422
    assert exc_info.value.message == "Dur\xe9e refus\xe9e"
    assert code_pour_message(exc_info.value.message) == "rgpd_conservation_duree_refusee"


def test_appliquer_conservation_relaye_stats_inferieure_et_echoue_ferme(monkeypatch):
    msg_stats = "La dur\xe9e de conservation des statistiques de tickets ne peut pas \xeatre inf\xe9rieure \xe0 celle des tickets clos"
    monkeypatch.setattr(
        revues_rgpd_actions.rgpd_ui,
        "appliquer_retention",
        lambda _s, _d: (_ for _ in ()).throw(HTTPException(422, msg_stats)),
    )
    with pytest.raises(Refus) as exc_info:
        revues_rgpd_actions._appliquer_conservation(None, {"mois": 12})
    assert exc_info.value.code == 422
    assert exc_info.value.message == msg_stats
    assert code_pour_message(exc_info.value.message) == "rgpd_conservation_stats_inferieure"

    # Erreur Pydantic (ValueError) -> "Duree refusee"
    with pytest.raises(Refus) as exc_info:
        revues_rgpd_actions._appliquer_conservation(None, {"mois": -1})
    assert exc_info.value.code == 422
    assert exc_info.value.message == "Dur\xe9e refus\xe9e"
    assert code_pour_message(exc_info.value.message) == "rgpd_conservation_duree_refusee"

    # HTTPException inattendu -> fermeture par defaut sans fuite
    monkeypatch.setattr(
        revues_rgpd_actions.rgpd_ui,
        "appliquer_retention",
        lambda _s, _d: (_ for _ in ()).throw(HTTPException(422, "fuite interne")),
    )
    with pytest.raises(Refus) as exc_info:
        revues_rgpd_actions._appliquer_conservation(None, {"mois": 12})
    assert exc_info.value.code == 422
    assert exc_info.value.message == "Dur\xe9e refus\xe9e"


def test_suppressions_api_relais_salarie_et_materiel(monkeypatch):
    fake_user = SimpleNamespace(id=1, entite_id=10)
    fake_session = SimpleNamespace(get=lambda _m, _id: fake_user)
    scope_ok = Scope(globale=False, ids=frozenset({10}))
    scope_ko = Scope(globale=False, ids=frozenset({99}))

    # 404 neutre salarie hors perimetre
    with pytest.raises(Refus) as exc_info:
        suppressions_api._preparer_salarie(fake_session, {"user_id": 1}, scope_ko)
    assert exc_info.value.code == 404
    assert exc_info.value.message == "Salari\xe9 introuvable"

    # 409 salarie utilise
    monkeypatch.setattr(suppressions_api.users_ui, "_usages_user", lambda _s, _uid: {"remises": 2})
    with pytest.raises(Refus) as exc_info:
        suppressions_api._preparer_salarie(fake_session, {"user_id": 1}, scope_ok)
    assert exc_info.value.code == 409
    assert exc_info.value.message == (
        "Suppression impossible : ce salari\xe9 est utilis\xe9(e) par 2 remises. "
        "Un salari\xe9 avec historique se conserve (statut sorti via la page Sorties) ; "
        "son effacement d\xe9finitif rel\xe8ve de la purge RGPD."
    )
    assert code_pour_message(exc_info.value.message) == "suppression_salarie_utilise"

    # 409 materiel non restitue / deja remis + 404 neutre
    monkeypatch.setattr(suppressions_api, "count", lambda _s, _m, _cond: 1)
    asset_nr = SimpleNamespace(id=2, entite_id=10, statut=AssetStatus.non_restitue)
    asset_ok = SimpleNamespace(id=3, entite_id=10, statut=AssetStatus.affecte)

    with pytest.raises(Refus) as exc_info:
        suppressions_api._preparer_materiel(SimpleNamespace(get=lambda _m, _id: asset_nr), {"asset_id": 2}, scope_ko)
    assert exc_info.value.code == 404
    assert exc_info.value.message == "Actif introuvable"

    with pytest.raises(Refus) as exc_info:
        suppressions_api._preparer_materiel(SimpleNamespace(get=lambda _m, _id: asset_nr), {"asset_id": 2}, scope_ok)
    assert exc_info.value.code == 409
    assert exc_info.value.message == "Non restitu\xe9 : conserv\xe9 dans l'inventaire"
    assert code_pour_message(exc_info.value.message) == "suppression_materiel_non_restitue_conserve"

    with pytest.raises(Refus) as exc_info:
        suppressions_api._preparer_materiel(SimpleNamespace(get=lambda _m, _id: asset_ok), {"asset_id": 3}, scope_ok)
    assert exc_info.value.code == 409
    assert exc_info.value.message == "D\xe9j\xe0 remis : passez-le au statut r\xe9form\xe9"
    assert code_pour_message(exc_info.value.message) == "suppression_materiel_deja_remis_reformer"


def test_refus_403_et_404_policies_identiques_hors_champ_code():
    """Critere L17b : statut et corps 403/404 inchanges hors champ 'code', 404 neutre (absent == hors perimetre)."""
    test_app = FastAPI()
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    fake_account = SimpleNamespace(username="admin_test")
    scope_restreint = Scope(globale=False, ids=frozenset({1}))
    entite_existante = SimpleNamespace(id=2, nom="Autre")

    @test_app.post("/policies-403")
    def _route_403():
        up = UploadFile(filename="charte.pdf", file=io.BytesIO(b""))
        return policies_ui.upload_policy(
            file=up, titre="Charte", entite_id=None,
            session=SimpleNamespace(get=lambda _m, _id: None),
            account=fake_account, scope=scope_restreint,
        )

    @test_app.post("/policies-404-absent")
    def _route_404_absent():
        up = UploadFile(filename="charte.pdf", file=io.BytesIO(b""))
        return policies_ui.upload_policy(
            file=up, titre="Charte", entite_id=999,
            session=SimpleNamespace(get=lambda _m, _id: None),
            account=fake_account, scope=Scope(globale=True, ids=frozenset()),
        )

    @test_app.post("/policies-404-hors-perimetre")
    def _route_404_hors_perimetre():
        up = UploadFile(filename="charte.pdf", file=io.BytesIO(b""))
        return policies_ui.upload_policy(
            file=up, titre="Charte", entite_id=2,
            session=SimpleNamespace(get=lambda _m, _id: entite_existante),
            account=fake_account, scope=scope_restreint,
        )

    st_403, corps_403 = _appeler_asgi(test_app, "/policies-403", method="POST")
    assert st_403 == 403
    assert corps_403 == {
        "detail": "Une port\xe9e globale est requise pour d\xe9poser une charte globale",
        "code": "charte_globale_depot_portee_requise",
    }

    st_abs, corps_abs = _appeler_asgi(test_app, "/policies-404-absent", method="POST")
    st_hp, corps_hp = _appeler_asgi(test_app, "/policies-404-hors-perimetre", method="POST")
    assert st_abs == st_hp == 404
    assert corps_abs == corps_hp == {"detail": "Entit\xe9 introuvable", "code": "entite_introuvable"}
