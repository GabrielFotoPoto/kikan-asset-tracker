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
"""Lot L25a (correctif de revue) : un detail variable hostile (saut de ligne, retour chariot, tabulation,
caracteres de controle, vide) doit quand meme recevoir son code, au niveau HTTP et du controle AST."""
import ast
import itertools
import json

import pytest

from app import ldap_auth, netguard, sso, sso_policy
from app.codes_erreurs import code_pour_message
from tests.test_codes_erreurs import DOSSIER_APP
from tests.test_codes_erreurs_l25a import _app_admin, _appeler

HOSTILES = ["a\nb", "a\rb", "a\tb", "a\x00\x1f\x7fb", "\n", "x\n"]
HOSTILES_VIDES = HOSTILES + [""]


@pytest.mark.parametrize("v", HOSTILES_VIDES)
def test_sso_microsoft_injoignable_detail_hostile_garde_son_code(monkeypatch, v):
    monkeypatch.setattr(sso, "configured", lambda: True)
    monkeypatch.setattr(sso, "reset_caches", lambda: None)

    def _decouverte(force=False):
        raise sso.SsoError("echange", v)

    monkeypatch.setattr(sso, "discovery", _decouverte)
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/tester-config")
    assert statut == 502
    assert corps["code"] == "sso_microsoft_injoignable"
    assert corps["detail"] == f"Microsoft injoignable ou configuration refus\u00e9e (echange : {v})"


@pytest.mark.parametrize("v", HOSTILES_VIDES)
def test_sso_test_impossible_detail_hostile_garde_son_code(monkeypatch, v):
    def _flux(*_a, **_k):
        raise sso.SsoError(v, "x")

    monkeypatch.setattr(sso, "new_flow", _flux)
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/test-start")
    assert (statut, corps["code"], corps["detail"]) == (409, "sso_test_impossible", f"Test impossible ({v})")


@pytest.mark.parametrize("v", HOSTILES)
def test_sso_configuration_incomplete_et_activation_hostiles_gardent_leur_code(monkeypatch, v):
    monkeypatch.setattr(sso, "configured", lambda: False)
    monkeypatch.setattr(sso, "config_summary", lambda: {"manque": [v]})
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/tester-config")
    assert (statut, corps["code"]) == (409, "sso_configuration_incomplete_champs")
    monkeypatch.setattr(sso_policy, "activation_blockers", lambda session, username: [v])
    statut, corps = _appeler(_app_admin("informatique"), "/auth/sso/admin/activer")
    assert (statut, corps["code"]) == (409, "sso_activation_impossible")


@pytest.mark.parametrize("v", HOSTILES)
def test_ldap_hote_refuse_detail_hostile_garde_son_code(monkeypatch, v):
    monkeypatch.setattr(ldap_auth, "config_summary", lambda: {"configure": True, "hosts": [v], "manque": [], "tls": "ldaps"})
    monkeypatch.setattr(netguard, "probleme_hote", lambda hote, **_: v)
    statut, corps = _appeler(_app_admin("informatique"), "/admin/ldap/test")
    assert (statut, corps["code"]) == (400, "ldap_hote_refuse")


@pytest.mark.parametrize("v", HOSTILES_VIDES)
def test_motifs_ldap_et_sso_acceptent_tout_contenu(v):
    e, g = "\u00e9", "\u00e8"
    messages = {
        f"Hote LDAP refus{e} ({v}) : {v}": "ldap_hote_refuse",
        f"Annuaire LDAP injoignable ou refus{e} ({v})": "ldap_annuaire_injoignable",
        f"Configuration LDAP incompl{g}te : {v}": "ldap_configuration_incomplete_champs",
        f"Microsoft injoignable ou configuration refus{e}e ({v} : {v})": "sso_microsoft_injoignable",
        f"Test impossible ({v})": "sso_test_impossible",
        f"Configuration incompl{g}te : {v}": "sso_configuration_incomplete_champs",
        f"Activation impossible : {v}": "sso_activation_impossible",
    }
    for message, code in messages.items():
        assert code_pour_message(message) == code, repr(message)


ECHANTILLONS_HOSTILES = ("0", "", "a\nb\r\tc\x00\x1f\n")


def _fstrings_de_messages(chemin: str) -> list[ast.JoinedStr]:
    fichier = DOSSIER_APP / chemin
    if not fichier.is_file():
        pytest.skip("sources de app/ absentes (conteneur de tests sans le code de l'API) : couvert par le job pytest")
    source = fichier.read_text(encoding="utf-8")
    trouves = []
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "HTTPException" and len(n.args) >= 2:
            if isinstance(n.args[1], ast.JoinedStr):
                trouves.append(n.args[1])
    return trouves


@pytest.mark.parametrize("chemin", ["routers/sso.py", "ldap_auth.py"])
def test_controle_ast_chaque_fstring_ldap_sso_accepte_tout_echantillon_hostile(chemin):
    """Contrairement a codes_erreurs._resoudre_fstring (un seul echantillon suffit), ici TOUTES les combinaisons
    d'echantillons hostiles (vide, saut de ligne, controle) doivent recevoir un code."""
    fstrings = _fstrings_de_messages(chemin)
    assert fstrings
    for noeud in fstrings:
        champs = [v for v in noeud.values if isinstance(v, ast.FormattedValue)]
        for combinaison in itertools.product(ECHANTILLONS_HOSTILES, repeat=len(champs)):
            it = iter(combinaison)
            message = "".join(next(it) if isinstance(v, ast.FormattedValue) else v.value for v in noeud.values)
            assert code_pour_message(message) is not None, (chemin, noeud.lineno, message)
