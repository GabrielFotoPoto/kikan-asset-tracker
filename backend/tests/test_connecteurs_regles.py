# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Droits, minimisation et absence d'appel sortant des lectures /v1 de l'import et des connecteurs (lot 1g, partie 1)."""
import json
import socket
from datetime import datetime

import pytest

from app import connecteurs_regles as regles, glpi, ldap_auth, sso
from app.apitoken import DROITS
from app.confirmation_regles import droits_effectifs
from app.routers import glpi_admin

DOMAINE = "zz.exemple.test"


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_connecteurs_jamais_hors_informatique(role):
    assert droits_effectifs(regles.DROITS, role, role) == frozenset()


def test_connecteurs_pour_informatique_et_declares_cote_jeton():
    assert droits_effectifs(regles.DROITS, "informatique", "informatique") == regles.DROITS
    assert regles.DROITS <= set(DROITS)


@pytest.fixture
def sans_reseau(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("appel reseau interdit")
    for nom in ("getaddrinfo", "gethostbyname", "create_connection"):
        monkeypatch.setattr(socket, nom, refuse)


def test_glpi_lu_sans_resolution_dns(monkeypatch, sans_reseau):
    config = glpi.GlpiConfig(actif=True, url="https://glpi." + DOMAINE, verifier_cert=True, types_computer=[], types_phone=[],
                             entites={}, entite_kikan=None, entite_glpi=0, champs={}, profil="")
    monkeypatch.setattr(glpi, "load_config", lambda _session: config)
    monkeypatch.setattr(glpi, "url_problem", lambda _url: pytest.fail("url_problem resout le nom"))
    vue = glpi_admin.vue_config(None, verifier_adresse=False)
    sortie = regles.config_glpi(vue)
    assert DOMAINE not in json.dumps(sortie) and "probleme_url" not in vue


def test_ldap_et_sso_lus_sans_reseau(monkeypatch, sans_reseau):
    monkeypatch.setenv("KIKAN_LDAP_HOSTS", "ldap." + DOMAINE)
    monkeypatch.setenv("KIKAN_LDAP_BIND_DN", "CN=service,DC=zz,DC=exemple,DC=test")
    monkeypatch.setenv("KIKAN_LDAP_BIND_PASSWORD", "fictif-ne-pas-utiliser")
    monkeypatch.setenv("KIKAN_SSO_TENANT_ID", "00000000-fictif-tenant")
    monkeypatch.setenv("KIKAN_SSO_CLIENT_ID", "11111111-fictif-client")
    ldap = regles.etat_ldap({"config": ldap_auth.config_summary(),
                             "reglages": {"actif": True, "attribut": "mail", "groupe_dn": "CN=G,DC=zz"}, "actif": True})
    etat = regles.etat_sso(sso.config_summary(), _reglages_sso(), 1, None, 1800)
    texte = json.dumps(ldap) + json.dumps(etat, default=str)
    for interdit in (DOMAINE, "CN=", "fictif-ne-pas-utiliser", "fictif-tenant", "fictif-client", "00000000", "11111111"):
        assert interdit not in texte
    assert ldap["mot_de_passe_present"] is True and ldap["reglages"]["groupe_defini"] is True


def test_etat_webhooks_sans_hote():
    etat = regles.etat_webhooks({"actif": True, "etat": "normal", "motif_desactivation": None,
                                 "hote": "n8n." + DOMAINE, "evenements": ["test.ping"], "envoyes": 3,
                                 "secret_defini": True})
    assert "hote" not in etat and etat["hote_defini"] is True
    assert DOMAINE not in json.dumps(etat)
    assert regles.etat_webhooks({"hote": None})["hote_defini"] is False


def _reglages_sso(test=None):
    return {"actif": False, "mode_local": "secours", "creation_auto": True, "exiger_mfa": True, "role_it": "Kikan.IT",
            "role_rh": "Kikan.RH", "role_demandeur": "Kikan.Demandeur", "demandeur_membres_tenant": False,
            "secret_expire": "", "ttl": 480, "test": test}


def test_dernier_test_sso_sans_compte_ni_adresse():
    test = {"par": "compte_fictif", "upn": "x@" + DOMAINE, "role": "informatique", "ts": 1_000_000.0, "mfa": True}
    config = {"configure": True, "secret_present": True, "manque": [], "tenant": "abc...", "client_id": "def..."}
    etat = regles.etat_sso(config, _reglages_sso(test), 2, None, 1800, maintenant=1_000_100.0)
    texte = json.dumps(etat, default=str)
    assert "compte_fictif" not in texte and DOMAINE not in texte and "abc" not in texte
    assert etat["dernier_test"]["recent"] is True and etat["dernier_test"]["le"] == datetime(1970, 1, 12, 13, 46, 40)
    assert regles.etat_sso(config, _reglages_sso(test), 2, None, 1800, maintenant=1_010_000.0)["dernier_test"]["recent"] is False


def test_lot_et_passage_glpi_sans_compte_ni_texte_d_erreur():
    lot = {c: 1 for c in regles.CHAMPS_LOT} | {"cree_par": "compte_fictif", "annule_par": "compte_fictif"}
    assert "compte_fictif" not in json.dumps(regles.lot_import(lot))
    passage = {"id": 1, "sens": "import", "lance_par": "compte_fictif", "debut": None, "fin": None, "resume": {"actif_cree": 2},
               "erreurs": "echec pour x@" + DOMAINE}
    sortie = regles.passage_glpi(passage)
    assert sortie["erreur"] is True and "compte_fictif" not in json.dumps(sortie) and DOMAINE not in json.dumps(sortie)


def test_ecran_glpi_verifie_toujours_l_adresse(monkeypatch):
    """Ecran inchange : par defaut, l'adresse est verifiee (pret et probleme_url), comme avant l'option verifier_adresse."""
    config = glpi.GlpiConfig(actif=True, url="https://glpi." + DOMAINE, verifier_cert=True, types_computer=[], types_phone=[],
                             entites={}, entite_kikan=None, entite_glpi=0, champs={}, profil="")
    monkeypatch.setattr(glpi, "load_config", lambda _session: config)
    monkeypatch.setattr(glpi, "user_token", lambda: "jeton-fictif")
    appels = []
    monkeypatch.setattr(glpi, "url_problem", lambda url: appels.append(url) or "Adresse refusee (fictif)")
    vue = glpi_admin.vue_config(None)
    assert vue["pret"] is False and vue["probleme_url"] == "Adresse refusee (fictif)" and appels
    assert vue["config"]["url"] == "https://glpi." + DOMAINE
    monkeypatch.setattr(glpi, "url_problem", lambda url: None)
    vue = glpi_admin.vue_config(None)
    assert vue["pret"] is True and vue["probleme_url"] is None
