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

"""Hebergement des jetons d'API (local ou externe) et adresses autorisees : analyse CIDR, IPv4, IPv6, controle a
l'authentification, sens unique de la modification, adresse du client derriere le proxy (en-tetes falsifies ignores)."""
import ipaddress
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import apitoken, auth, jetons_reseau as r, proxies_confiance


def nginx_seul():
    """Configuration par defaut : seul le conteneur web (172.18.0.5 ici) est un proxy de confiance."""
    return proxies_confiance.analyser("", resolveur=lambda nom: frozenset({ipaddress.ip_address("172.18.0.5")}))


def jeton(hebergement="externe", ips=None, actif=True, nom="IA"):
    return SimpleNamespace(id=1, nom=nom, hebergement=hebergement, ips_autorisees=ips, actif=actif)


def requete(pair, entetes=None):
    return SimpleNamespace(client=SimpleNamespace(host=pair), headers=entetes or {})


# --- Analyse des adresses ---

def test_analyse_normalise_trie_et_dedoublonne():
    assert r.analyser_reseaux(" 10.0.0.12, 10.0.0.12/32 fd00::12\n10.0.0.0/28 ") == (
        "10.0.0.0/28", "10.0.0.12/32", "fd00::12/128")
    assert r.analyser_reseaux(["192.168.1.5"]) == ("192.168.1.5/32",)


@pytest.mark.parametrize("vide", [None, "", "  ", [], ["", " "]])
def test_liste_vide(vide):
    assert r.analyser_reseaux(vide) == ()


@pytest.mark.parametrize("mauvais", ["10.0.0.300", "abc", "10.0.0.0/33", "fd00::/129", "10.0.0.1; rm"])
def test_adresse_invalide_refusee(mauvais):
    with pytest.raises(ValueError, match="invalide"):
        r.analyser_reseaux(mauvais)


@pytest.mark.parametrize("large", ["0.0.0.0/0", "10.0.0.0/8", "::/0", "fd00::/16"])
def test_reseau_trop_large_refuse(large):
    with pytest.raises(ValueError, match="trop large"):
        r.analyser_reseaux(large)


def test_trop_de_reseaux():
    with pytest.raises(ValueError, match="Au plus"):
        r.analyser_reseaux([f"10.0.0.{i}" for i in range(r.MAX_RESEAUX + 1)])


def test_local_exige_une_adresse():
    with pytest.raises(ValueError, match="exige"):
        r.verifier_creation("local", ())
    r.verifier_creation("externe", ())
    r.verifier_creation("local", ("10.0.0.12/32",))
    with pytest.raises(ValueError):
        r.verifier_creation("autre", ("10.0.0.12/32",))


# --- Controle a l'authentification ---

@pytest.mark.parametrize("ip,attendu", [
    ("10.0.0.12", True), ("10.0.0.13", False), ("fd00::12", True), ("fd00::13", False),
    ("::ffff:10.0.0.12", True),   # IPv4 vue en IPv6 (pile double)
    ("", False), (None, False), ("?", False), ("10.0.0.12\n", True), ("evil", False),
])
def test_ip_dans_la_liste(ip, attendu):
    assert r.acces_reseau_autorise("local", "10.0.0.12/32,fd00::12/128", ip) is attendu


def test_externe_sans_liste_inchange():
    assert r.acces_reseau_autorise("externe", None, "203.0.113.7")
    assert r.acces_reseau_autorise("externe", "", "?")


def test_externe_avec_liste_refuse_hors_liste():
    assert r.acces_reseau_autorise("externe", "198.51.100.0/24", "198.51.100.9")
    assert not r.acces_reseau_autorise("externe", "198.51.100.0/24", "203.0.113.7")


def test_local_sans_liste_toujours_refuse():
    assert not r.acces_reseau_autorise("local", None, "10.0.0.12")
    assert not r.acces_reseau_autorise("local", "illisible", "10.0.0.12")


def test_hebergement_inconnu_refuse():
    assert not r.acces_reseau_autorise("autre", None, "10.0.0.12")


def test_jeton_est_local():
    assert r.jeton_est_local(jeton("local", "10.0.0.12/32"), "10.0.0.12")
    assert not r.jeton_est_local(jeton("local", "10.0.0.12/32"), "10.0.0.13")
    assert not r.jeton_est_local(jeton("local", "10.0.0.12/32", actif=False), "10.0.0.12")
    assert not r.jeton_est_local(jeton("externe", "10.0.0.12/32"), "10.0.0.12")
    assert not r.jeton_est_local(jeton("externe", None), "10.0.0.12")
    assert not r.jeton_est_local(jeton("local", None), "10.0.0.12")


# --- Sens unique de la modification ---

@pytest.mark.parametrize("avant,apres,attendu", [
    (("externe", None), ("local", ("10.0.0.12/32",)), True),               # externe -> local : restreint
    (("externe", None), ("externe", ("10.0.0.0/28",)), True),              # pose d'une liste
    (("externe", "10.0.0.0/28"), ("local", ("10.0.0.12/32",)), True),      # local et liste resserree
    (("local", "10.0.0.0/28,fd00::12/128"), ("local", ("10.0.0.12/32",)), True),   # adresse retiree
    (("local", "10.0.0.12/32"), ("externe", ("10.0.0.12/32",)), False),    # repasser en externe
    (("local", "10.0.0.12/32"), ("local", ("10.0.0.0/28",)), False),       # reseau elargi
    (("local", "10.0.0.12/32"), ("local", ("10.0.0.12/32", "10.0.0.13/32")), False),   # adresse ajoutee
    (("externe", "10.0.0.12/32"), ("externe", ()), False),                 # liste videe
    (("local", "10.0.0.12/32"), ("local", ("::ffff:a00:c/128",)), False),  # autre famille
])
def test_restriction_seulement(avant, apres, attendu):
    assert r.est_restriction(avant, apres) is attendu


# --- Refus a l'authentification : 401 neutre et trace ---

class Traces(list):
    alertes: list


@pytest.fixture
def traces(monkeypatch):
    lignes = Traces()
    monkeypatch.setattr(apitoken, "audit", lambda *a, **k: lignes.append((a, k)))
    alertes = []
    monkeypatch.setattr(apitoken, "alerter_refus_reseau", lambda *a: alertes.append(a))
    monkeypatch.setattr(apitoken.threading, "Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args)))
    lignes.alertes = alertes
    for registre in (apitoken._traces_reseau, apitoken._refus_non_traces, apitoken._alertes_reseau):
        registre.clear()
    return lignes


def test_refus_hors_liste_neutre_et_trace(monkeypatch, traces):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    t = jeton("local", "10.0.0.12/32")
    with pytest.raises(HTTPException) as exc:
        apitoken._refuser_hors_reseau(requete("198.51.100.2"), t)
    assert exc.value.status_code == 401 and exc.value.detail == apitoken.JETON_INVALIDE
    assert traces and traces[0][0][1] == "jeton_api_adresse_refusee" and traces[0][1]["ip"] == "198.51.100.2"
    assert traces[0][1]["status"] == 401


def test_acceptee_depuis_le_proxy_de_confiance(monkeypatch, traces):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())   # defaut : le conteneur web (le nginx de Kikan)
    apitoken._refuser_hors_reseau(requete("172.18.0.5", {"x-real-ip": "10.0.0.12"}), jeton("local", "10.0.0.12/32"))
    assert not traces


@pytest.mark.parametrize("entetes", [{"x-real-ip": "10.0.0.12"}, {"x-forwarded-for": "10.0.0.12"},
                                     {"x-forwarded-for": "10.0.0.12", "x-real-ip": "10.0.0.12", "forwarded": "for=10.0.0.12"}])
def test_entetes_falsifies_ignores_hors_proxy_de_confiance(monkeypatch, traces, entetes):
    """Un client qui joint l'API sans passer par un proxy de confiance ne choisit pas son adresse."""
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    with pytest.raises(HTTPException) as exc:
        apitoken._refuser_hors_reseau(requete("198.51.100.2", entetes), jeton("local", "10.0.0.12/32"))
    assert exc.value.status_code == 401


def test_x_forwarded_for_jamais_lu_meme_depuis_le_proxy(monkeypatch, traces):
    """Seul X-Real-IP (que le nginx de Kikan ecrase a chaque requete) compte ; X-Forwarded-For n'est jamais lu."""
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    with pytest.raises(HTTPException):
        apitoken._refuser_hors_reseau(requete("172.18.0.5", {"x-forwarded-for": "10.0.0.12"}), jeton("local", "10.0.0.12/32"))


def test_proxies_de_confiance_desactives(monkeypatch, traces):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", proxies_confiance.analyser("none"))   # KIKAN_TRUSTED_PROXIES=none : X-Real-IP toujours ignore
    with pytest.raises(HTTPException):
        apitoken._refuser_hors_reseau(requete("172.18.0.5", {"x-real-ip": "10.0.0.12"}), jeton("local", "10.0.0.12/32"))


def test_jeton_externe_sans_liste_jamais_refuse(monkeypatch, traces):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    apitoken._refuser_hors_reseau(requete("203.0.113.7"), jeton("externe", None))
    assert not traces


def test_traces_de_refus_bornees(monkeypatch, traces):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    for _ in range(apitoken.TRACES_RESEAU_PAR_MINUTE + 5):
        with pytest.raises(HTTPException):
            apitoken._refuser_hors_reseau(requete("198.51.100.2"), jeton("local", "10.0.0.12/32"))
    assert len(traces) == apitoken.TRACES_RESEAU_PAR_MINUTE


def test_refus_non_traces_comptes_dans_la_trace_suivante(monkeypatch, traces):
    """Au-dela du plafond, les refus sont comptes : la premiere trace de la minute suivante les cite (attaque visible)."""
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    horloge = [1000.0]
    monkeypatch.setattr(apitoken.time, "monotonic", lambda: horloge[0])
    for _ in range(apitoken.TRACES_RESEAU_PAR_MINUTE + 7):
        with pytest.raises(HTTPException):
            apitoken._refuser_hors_reseau(requete("198.51.100.2"), jeton("local", "10.0.0.12/32"))
    horloge[0] += 61
    with pytest.raises(HTTPException):
        apitoken._refuser_hors_reseau(requete("198.51.100.2"), jeton("local", "10.0.0.12/32"))
    assert len(traces) == apitoken.TRACES_RESEAU_PAR_MINUTE + 1
    assert "7 refus non trace(s)" in traces[-1][1]["detail"]
    assert "non trace" not in traces[0][1]["detail"]


def test_alerte_au_premier_refus_puis_une_fois_par_24_heures(monkeypatch, traces):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    horloge = [5000.0]
    monkeypatch.setattr(apitoken.time, "monotonic", lambda: horloge[0])
    for decalage in (0, 61, 3600, apitoken.ALERTE_RESEAU_INTERVALLE_S + 1):
        horloge[0] = 5000.0 + decalage
        with pytest.raises(HTTPException):
            apitoken._refuser_hors_reseau(requete("198.51.100.2"), jeton("local", "10.0.0.12/32", nom="IA locale"))
    assert traces.alertes == [(1, "IA locale"), (1, "IA locale")]


def test_aucune_alerte_ni_trace_pour_un_jeton_accepte(monkeypatch, traces):
    monkeypatch.setattr(auth, "_TRUSTED_PROXIES", nginx_seul())
    apitoken._refuser_hors_reseau(requete("172.18.0.5", {"x-real-ip": "10.0.0.12"}), jeton("local", "10.0.0.12/32"))
    assert not traces and not traces.alertes
