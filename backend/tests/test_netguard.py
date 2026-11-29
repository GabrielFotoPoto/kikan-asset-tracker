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

"""Tests unitaires de la garde des serveurs sortants (app/netguard.py) : sans reseau.

La resolution DNS est toujours remplacee par une fausse : aucun test ne sort de la machine. Noms de serveur fictifs (domaine
reserve .test) et adresses de documentation (192.0.2.0/24, 2001:db8::/32) quand l'adresse importe peu.
"""
import ipaddress
import socket

import pytest

from app import netguard
from app.netguard import adresse_interdite, probleme_hote


@pytest.fixture(autouse=True)
def pas_de_dns_reel(monkeypatch):
    def interdit(*args, **kwargs):
        raise AssertionError("resolution DNS reelle dans un test unitaire")
    monkeypatch.setattr(netguard.socket, "getaddrinfo", interdit)


def faux_dns(monkeypatch, *adresses):
    """Remplace getaddrinfo par une reponse fixe et rend la liste des noms demandes."""
    demandes = []

    def getaddrinfo(hote, port, *args, **kwargs):
        demandes.append(hote)
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in adresses]
    monkeypatch.setattr(netguard.socket, "getaddrinfo", getaddrinfo)
    return demandes


# --- adresse_interdite ---

@pytest.mark.parametrize("adresse", [
    "169.254.169.254",          # metadonnees cloud (link-local)
    "169.254.0.1",
    "224.0.0.1",                # multicast
    "239.255.255.250",
    "0.0.0.0",                  # nosec B104 - non specifiee, donnee de test (adresse refusee)
    "::",
    "fe80::1",                  # link-local IPv6
    "ff02::1",                  # multicast IPv6
    "100.100.100.200",          # metadonnees Alibaba Cloud
    "168.63.129.16",            # service d'hote Azure
    "fd00:ec2::254",            # metadonnees AWS en IPv6
    "::ffff:169.254.169.254",   # IPv4 dans IPv6 : controlee comme IPv4
    "::ffff:100.100.100.200",
])
def test_adresses_interdites(adresse):
    assert adresse_interdite(ipaddress.ip_address(adresse)) is True


@pytest.mark.parametrize("adresse", [
    "10.0.0.5",                 # reseaux prives et bouclage : un serveur interne est le cas normal
    "172.16.0.1",
    "192.168.1.10",
    "127.0.0.1",
    "::1",
    "fd00:ec2::253",            # voisine de l'adresse AWS
    "100.100.100.201",          # voisine de l'adresse Alibaba
    "192.0.2.10",
    "2001:db8::1",
    "::ffff:10.0.0.5",
])
def test_adresses_permises(adresse):
    assert adresse_interdite(ipaddress.ip_address(adresse)) is False


# --- probleme_hote : adresses IP ecrites telles quelles (jamais de DNS) ---

@pytest.mark.parametrize("hote", [None, "", "   ", "[]"])
def test_hote_vide_sans_avis(hote):
    assert probleme_hote(hote) is None


@pytest.mark.parametrize("hote", ["169.254.169.254", " 169.254.169.254 ", "[fe80::1]", "fe80::1%eth0", "0.0.0.0",  # nosec B104
                                  "[::ffff:169.254.169.254]"])
def test_ip_interdite_refusee(hote):
    assert probleme_hote(hote) == "Adresse de serveur non autoris\u00e9e"


@pytest.mark.parametrize("hote", ["10.0.0.5", " 192.168.1.10 ", "[2001:db8::1]", "127.0.0.1"])
def test_ip_permise_acceptee(hote):
    assert probleme_hote(hote) is None


# --- probleme_hote : noms resolus ---

def test_nom_vers_adresse_privee_accepte(monkeypatch):
    demandes = faux_dns(monkeypatch, "10.0.0.5")
    assert probleme_hote("  glpi.exemple.test ") is None
    assert demandes == ["glpi.exemple.test"]


def test_nom_vers_adresse_interdite_refuse(monkeypatch):
    faux_dns(monkeypatch, "169.254.169.254")
    assert probleme_hote("metadonnees.exemple.test") == "Adresse de serveur non autoris\u00e9e (le nom pointe vers une adresse r\u00e9serv\u00e9e)"


def test_une_seule_adresse_interdite_parmi_plusieurs_suffit(monkeypatch):
    faux_dns(monkeypatch, "192.0.2.10", "2001:db8::1", "fe80::1%eth0")
    assert probleme_hote("double.exemple.test") is not None


def test_adresse_illisible_dans_la_reponse_ignoree(monkeypatch):
    faux_dns(monkeypatch, "pas-une-adresse", "192.0.2.10")
    assert probleme_hote("bizarre.exemple.test") is None


@pytest.mark.parametrize("erreur", [socket.gaierror("introuvable"), UnicodeError("nom invalide"), OSError("reseau")])
def test_nom_non_resolu_laisse_la_connexion_decider(monkeypatch, erreur):
    def getaddrinfo(*args, **kwargs):
        raise erreur
    monkeypatch.setattr(netguard.socket, "getaddrinfo", getaddrinfo)
    assert probleme_hote("injoignable.exemple.test") is None
