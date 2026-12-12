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

"""Tests du lot L25a (issue #539, T2) : codes stables pour les messages LDAP/SSO dynamiques reserves aux
administrateurs (4 f-strings et 3 concatenations de liste).

Verifie :
- C1 : hote LDAP refuse -> 400, detail francais inchange, code stable sans hote ni erreur ;
- C2 : un compte non informatique recoit le refus de role inchange, sans code propre au LDAP/SSO ;
- C3 : une erreur contenant un identifiant d'annuaire ne fuit pas dans le code ; rien n'est journalise ;
- C4 : motifs ancres (fullmatch) : un message sans rapport a le meme prefixe -> pas de code ;
- C5 : plus d'exemption par squelette, les 3 concatenations quittent la liste d'attente ;
- C6 : le detail technique reste affichable en anglais (cles frontend presentes, sinon skip)."""
import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import ldap_auth, netguard, sso, sso_policy
from app.auth import get_current_account
from app.codes_erreurs import TOUS_LES_CODES, code_pour_message
from app.db import get_session
from app.routers import ldap_admin, sso as routeur_sso
from tests.test_codes_erreurs import (
    EXCEPTIONS_LDAP_SSO_DYNAMIQUES,
    MESSAGES_NON_LITTERAUX_EN_ATTENTE,
    _appeler_asgi,
    _construire_app_test,
)

RACINE_DEPOT = Path(__file__).resolve().parents[2]
E_AIGU = chr(0xE9)
E_GRAVE = chr(0xE8)
HOTE_INTERDIT = "ldap.demo-interdit.exemple.test"
ERREUR_NETGUARD = f"Adresse de serveur non autoris{E_AIGU}e"
DN_SERVICE = "cn=svc-demo,dc=exemple,dc=test"

MESSAGES_ATTENDUS: tuple[tuple[str, str], ...] = (
    (f"Hote LDAP refus{E_AIGU} ({HOTE_INTERDIT}) : {ERREUR_NETGUARD}", "ldap_hote_refuse"),
    (f"Annuaire LDAP injoignable ou refus{E_AIGU} (OSError)", "ldap_annuaire_injoignable"),
    (f"Configuration LDAP incompl{E_GRAVE}te : KIKAN_LDAP_HOSTS, KIKAN_LDAP_BASE_DN", "ldap_configuration_incomplete_champs"),
    (f"Microsoft injoignable ou configuration refus{E_AIGU}e (reseau : OSError: boom)", "sso_microsoft_injoignable"),
    ("Test impossible (config)", "sso_test_impossible"),
    (f"Configuration incompl{E_GRAVE}te : KIKAN_SSO_TENANT_ID", "sso_configuration_incomplete_champs"),
    (
        f"Activation impossible : Aucun compte local de secours actif (r{chr(0xF4)}le informatique)",
        "sso_activation_impossible",
    ),
)


def _compte(role: str) -> SimpleNamespace:
    return SimpleNamespace(role=role, username="demo-admin")


def _app_admin(role: str) -> FastAPI:
    app_test = _construire_app_test()
    app_test.include_router(ldap_admin.router)
    app_test.include_router(routeur_sso.router)
    app_test.dependency_overrides[get_current_account] = lambda: _compte(role)
    app_test.dependency_overrides[get_session] = lambda: object()
    return app_test


def _appeler(app_test: FastAPI, chemin: str) -> tuple[int, dict]:
    statut, _, corps = _appeler_asgi(app_test, chemin, method="POST")
    return statut, json.loads(corps)


def test_c0_chaque_message_a_son_code_stable_et_sans_valeur():
    for message, code in MESSAGES_ATTENDUS:
        assert code_pour_message(message) == code, message
        assert code in TOUS_LES_CODES
        assert re.fullmatch(r"[a-z][a-z0-9_]*", code)
        assert HOTE_INTERDIT not in code and "demo" not in code


def test_c1_hote_refuse_400_detail_inchange_code_stable(monkeypatch):
    monkeypatch.setattr(ldap_auth, "config_summary", lambda: {
        "configure": True, "hosts": [HOTE_INTERDIT], "manque": [], "tls": "ldaps",
    })
    monkeypatch.setattr(netguard, "probleme_hote", lambda hote, **_: ERREUR_NETGUARD)
    statut, corps = _appeler(_app_admin("informatique"), "/admin/ldap/test")
    assert statut == 400
    assert corps == {
        "detail": f"Hote LDAP refus{E_AIGU} ({HOTE_INTERDIT}) : {ERREUR_NETGUARD}",
        "code": "ldap_hote_refuse",
    }


def test_c1_config_ldap_incomplete_409_detail_inchange(monkeypatch):
    monkeypatch.setattr(ldap_auth, "config_summary", lambda: {
        "configure": False, "hosts": [], "manque": ["KIKAN_LDAP_HOSTS", "KIKAN_LDAP_BASE_DN"], "tls": "",
    })
    statut, corps = _appeler(_app_admin("informatique"), "/admin/ldap/test")
    assert statut == 409
    assert corps["detail"] == f"Configuration LDAP incompl{E_GRAVE}te : KIKAN_LDAP_HOSTS, KIKAN_LDAP_BASE_DN"
    assert corps["code"] == "ldap_configuration_incomplete_champs"


def test_c3_erreur_ldap_avec_identifiant_ne_fuit_ni_dans_le_code_ni_dans_les_journaux(monkeypatch, caplog):
    monkeypatch.setattr(ldap_auth, "config_summary", lambda: {
        "configure": True, "hosts": ["ldap.demo.exemple.test"], "manque": [], "tls": "ldaps",
    })
    monkeypatch.setattr(netguard, "probleme_hote", lambda hote, **_: None)

    def _ouvrir(*_args, **_kwargs):
        raise OSError(f"bind refuse pour {DN_SERVICE}")

    monkeypatch.setattr(ldap_auth, "_open_connection", _ouvrir)
    with caplog.at_level(logging.DEBUG):
        statut, corps = _appeler(_app_admin("informatique"), "/admin/ldap/test")
    assert statut == 502
    assert corps["code"] == "ldap_annuaire_injoignable"
    assert corps["detail"] == f"Annuaire LDAP injoignable ou refus{E_AIGU} (OSError)"
    assert "svc-demo" not in json.dumps(corps) and "svc-demo" not in caplog.text


def test_c1_sso_microsoft_injoignable_et_test_impossible(monkeypatch):
    monkeypatch.setattr(sso, "configured", lambda: True)
    monkeypatch.setattr(sso, "reset_caches", lambda: None)

    def _decouverte(force=False):
        raise sso.SsoError("reseau", "OSError: boom")

    monkeypatch.setattr(sso, "discovery", _decouverte)
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/tester-config")
    assert statut == 502
    assert corps == {
        "detail": f"Microsoft injoignable ou configuration refus{E_AIGU}e (reseau : OSError: boom)",
        "code": "sso_microsoft_injoignable",
    }

    def _flux(*_args, **_kwargs):
        raise sso.SsoError("config", "SSO non configure")

    monkeypatch.setattr(sso, "new_flow", _flux)
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/test-start")
    assert (statut, corps) == (409, {"detail": "Test impossible (config)", "code": "sso_test_impossible"})


def test_c1_sso_configuration_incomplete_et_activation_impossible(monkeypatch):
    monkeypatch.setattr(sso, "configured", lambda: False)
    monkeypatch.setattr(sso, "config_summary", lambda: {"manque": ["KIKAN_SSO_TENANT_ID"]})
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/tester-config")
    assert statut == 409
    assert corps["detail"] == f"Configuration incompl{E_GRAVE}te : KIKAN_SSO_TENANT_ID"
    assert corps["code"] == "sso_configuration_incomplete_champs"

    monkeypatch.setattr(sso_policy, "activation_blockers", lambda session, username: ["Raison A", "Raison B"])
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/activer")
    assert statut == 409
    assert corps == {"detail": "Activation impossible : Raison A ; Raison B", "code": "sso_activation_impossible"}


@pytest.mark.parametrize("role", ["lecture", "rh", "demandeur"])
@pytest.mark.parametrize("chemin", [
    "/admin/ldap/test", "/auth/sso/admin/tester-config", "/auth/sso/admin/test-start", "/auth/sso/admin/activer",
])
def test_c2_un_non_informatique_ne_voit_aucun_detail_technique(role, chemin, monkeypatch):
    """Droits : meme refus qu'avant (403 neutre), le detail technique n'est jamais atteint."""
    monkeypatch.setattr(ldap_auth, "config_summary", lambda: {
        "configure": True, "hosts": [HOTE_INTERDIT], "manque": [], "tls": "ldaps",
    })
    monkeypatch.setattr(netguard, "probleme_hote", lambda hote, **_: ERREUR_NETGUARD)
    statut, corps = _appeler(_app_admin(role), chemin)
    assert statut == 403
    assert corps == {"detail": "Droits insuffisants", "code": "droits_insuffisants"}
    assert HOTE_INTERDIT not in json.dumps(corps)


def test_c4_motifs_ancres_un_prefixe_sans_rapport_ne_correspond_pas():
    sans_rapport = (
        f"Note : Hote LDAP refus{E_AIGU} (x) : y",
        f"Hote LDAP refus{E_AIGU}",
        f"Annuaire LDAP injoignable ou refus{E_AIGU}",
        f"Configuration LDAP incompl{E_GRAVE}te dans l'environnement",
        f"Configuration incompl{E_GRAVE}te",
        "Test impossible",
        "Activation impossible",
        f"Microsoft injoignable ou configuration refus{E_AIGU}e",
        "Suite : Activation impossible : x",
    )
    for message in sans_rapport:
        assert code_pour_message(message) is None, message


def test_c4_message_existant_garde_son_code_exact():
    """Le motif d'activation ne masque pas le message exact deja enregistre (exact avant motif)."""
    message = f"Activation impossible : configuration LDAP incompl{E_GRAVE}te dans l'environnement"
    assert code_pour_message(message) == "ldap_configuration_incomplete"


def test_c5_plus_dexemption_par_squelette_ni_concatenation_en_attente():
    assert EXCEPTIONS_LDAP_SSO_DYNAMIQUES == frozenset()
    for cle in (("ldap_auth.py", 281), ("routers/sso.py", 422), ("routers/sso.py", 447)):
        assert cle not in MESSAGES_NON_LITTERAUX_EN_ATTENTE, cle


def test_c6_cles_frontend_du_detail_technique_presentes_en_fr_et_en():
    dossier = RACINE_DEPOT / "frontend" / "src" / "i18n"
    if not dossier.is_dir():
        pytest.skip("frontend/ absent dans l'image backend (couvert par le job pytest du runner)")
    for langue in ("fr", "en"):
        texte = (dossier / langue / "erreurs.js").read_text(encoding="utf-8")
        for _, code in MESSAGES_ATTENDUS:
            assert f'"erreurs.code.{code}"' in texte, (langue, code)
            assert f'"erreurs.detail.{code}"' in texte, (langue, code)
