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
import os
import secrets
import socket

import pytest

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import glpi, ldap_auth, netguard, storage_docuware, storage_sharepoint  # noqa: E402
from app.netguard import AdresseInterditeError, adresse_interdite, probleme_hote, resoudre_cible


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


# --- IPv4 contenue dans une IPv6, dans les deux modes, par adresse_interdite et par resoudre_cible (adresse ecrite et nom resolu) ---

def _bloc(prefixe, v4, decalage=0):
    return str(ipaddress.IPv6Address(int(ipaddress.IPv6Address(prefixe)) | int(ipaddress.IPv4Address(v4)) << decalage))


def _nat64_local(longueur, v4):
    """RFC 6052 : place de l'IPv4 selon la longueur du prefixe choisi dans 64:ff9b:1::/48 (les bits 64 a 71 restent nuls)."""
    n = int(ipaddress.IPv4Address(v4))
    place = {96: n, 64: n << 24, 56: (n >> 24) << 64 | (n & 0xFFFFFF) << 32, 48: (n >> 16) << 64 | (n & 0xFFFF) << 40}[longueur]
    return str(ipaddress.IPv6Address(int(ipaddress.IPv6Address("64:ff9b:1::")) | place))


FORMES = {
    "mappee": lambda v4: _bloc("::ffff:0:0", v4),
    "nat64": lambda v4: _bloc("64:ff9b::", v4),
    "compatible": lambda v4: _bloc("::", v4),
    "traduite": lambda v4: _bloc("::ffff:0:0:0", v4),
    "6to4": lambda v4: _bloc("2002::1", v4, 80),
    "teredo_client": lambda v4: _bloc("2001:0:c000:20a::", str(ipaddress.IPv4Address(int(ipaddress.IPv4Address(v4)) ^ 0xFFFFFFFF))),
    "teredo_serveur": lambda v4: _bloc("2001::3fff:fdf5", v4, 64),   # client : 192.0.2.10
    "nat64_local_96": lambda v4: _nat64_local(96, v4),
    "nat64_local_64": lambda v4: _nat64_local(64, v4),
    "nat64_local_56": lambda v4: _nat64_local(56, v4),
    "nat64_local_48": lambda v4: _nat64_local(48, v4),
}
JUGEES_SUR_L_IPV4 = ("mappee", "nat64")   # les autres formes sont des adresses reservees : jamais en reseau prive refuse


def verifier(monkeypatch, adresse, reseau_prive, refusee):
    assert adresse_interdite(ipaddress.ip_address(adresse), reseau_prive=reseau_prive) is refusee
    faux_dns(monkeypatch, adresse)
    for hote in (adresse, f"[{adresse}]", "serveur.exemple.test"):
        if refusee:
            with pytest.raises(AdresseInterditeError):
                resoudre_cible(hote, 443, reseau_prive=reseau_prive)
        else:
            assert [c[3][:2] for c in resoudre_cible(hote, 443, reseau_prive=reseau_prive)] == [(adresse, 443)]


@pytest.mark.parametrize("reseau_prive", [True, False])
@pytest.mark.parametrize("v4", ["169.254.169.254", "100.100.100.200", "168.63.129.16", "224.0.0.1"])
@pytest.mark.parametrize("forme", FORMES)
def test_ipv4_contenue_toujours_interdite(monkeypatch, forme, v4, reseau_prive):
    verifier(monkeypatch, FORMES[forme](v4), reseau_prive, True)


@pytest.mark.parametrize("v4", ["127.0.0.1", "10.0.0.5", "192.168.1.10", "100.64.0.1", "192.0.0.8"])
@pytest.mark.parametrize("forme", FORMES)
def test_ipv4_contenue_interne_selon_le_mode(monkeypatch, forme, v4):
    verifier(monkeypatch, FORMES[forme](v4), True, False)
    verifier(monkeypatch, FORMES[forme](v4), False, True)


@pytest.mark.parametrize("forme", FORMES)
def test_ipv4_contenue_publique(monkeypatch, forme):
    adresse = FORMES[forme]("93.184.216.34")
    verifier(monkeypatch, adresse, True, False)
    verifier(monkeypatch, adresse, False, forme not in JUGEES_SUR_L_IPV4)


@pytest.mark.parametrize("adresse", ["64:ff9b::", "64:ff9b:1::", "2002::1", "2001::1"])
def test_ipv4_contenue_nulle_refusee(monkeypatch, adresse):
    verifier(monkeypatch, adresse, True, True)
    verifier(monkeypatch, adresse, False, True)


@pytest.mark.parametrize("adresse", ["fec0::1", "feff::1", "192.0.0.1", "192.0.0.8", "192.0.0.9", "192.0.0.171", "::1", "fd00::5", "10.0.0.5"])
def test_adresses_privees_selon_le_mode(monkeypatch, adresse):
    verifier(monkeypatch, adresse, True, False)
    verifier(monkeypatch, adresse, False, True)


@pytest.mark.parametrize("adresse", ["93.184.216.34", "192.0.1.1", "2606:4700::1111", "2003::1"])
def test_adresses_publiques_dans_les_deux_modes(monkeypatch, adresse):
    verifier(monkeypatch, adresse, True, False)
    verifier(monkeypatch, adresse, False, False)


def test_nat64_local_ambigu_refuse_par_prudence(monkeypatch):
    """Prefixe /64 et 10.0.0.230 : la meme adresse se lit 230.0.0.0 (multicast) avec un prefixe /96. Avec /96, aucune ambiguite."""
    verifier(monkeypatch, _nat64_local(64, "10.0.0.230"), True, True)
    verifier(monkeypatch, _nat64_local(96, "10.0.0.230"), True, False)


def test_adresse_nulle_refusee_dans_les_deux_modes(monkeypatch):
    verifier(monkeypatch, "::", True, True)
    verifier(monkeypatch, "::", False, True)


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


# --- ecarts entre le nom controle et le nom que le client HTTP ou LDAP utilise vraiment ---

REFUS = "\u00c9criture du nom de serveur non autoris\u00e9e"


@pytest.mark.parametrize("hote", [
    "%31%32%37.0.0.1",                     # urllib decode : 127.0.0.1
    "%6cocalhost",
    "serveur.exemple.test%00",
    "1.1.1.1%2e127.0.0.1.exemple.test",    # le debut ressemble a une IP publique
    "127.0.0.1%eth0",                      # pas de zone en IPv4
    "[::ffff:127.0.0.%31]",
    "fd00:ec2::25%34",                     # urllib decode : fd00:ec2::254 (metadonnees AWS)
    "[2001:db8::%31]",
    "a@127.0.0.1",
    "serveur.exemple.test\\127.0.0.1",
    "127.0.0.1 serveur.exemple.test",
    "serveur\n.exemple.test",
    "serveur\t.exemple.test",
    "serveur.exemple.test\x00",
    "serveur.exemple.test/chemin",
    "serveur.exemple.test?x",
    "serveur.exemple.test#x",
    "169.254.169.254:389",
    "ldap://169.254.169.254",
    "\uff05\uff13\uff11.exemple.test",     # pourcent et chiffres pleine chasse
    "127.0.0.1.",                          # une IP suivie d'un point n'est ni une IP ni un nom
    "169.254.169.254..",
])
def test_nom_ambigu_refuse_sans_resolution(hote):
    for reseau_prive in (True, False):
        assert probleme_hote(hote, reseau_prive=reseau_prive) == REFUS
        with pytest.raises(AdresseInterditeError, match=REFUS):
            resoudre_cible(hote, 443, reseau_prive=reseau_prive)


@pytest.mark.parametrize("hote", ["fe80::1%eth0", "[fe80::1%25eth0]"])
def test_zone_ipv6_link_local_toujours_refusee(hote):
    assert probleme_hote(hote) == "Adresse de serveur non autoris\u00e9e"


@pytest.mark.parametrize("hote", ["2001:db8::1%eth0", "[2001:db8::1%25eth0]", "2001:db8::1%3"])
def test_zone_ipv6_acceptee_comme_avant(hote):
    assert probleme_hote(hote) is None
    assert resoudre_cible(hote, 443)[0][0] == socket.AF_INET6


@pytest.mark.parametrize("hote", [
    "glpi.exemple.test", "glpi.exemple.test.", "mon_serveur-1", "b\u00fccher.exemple.test",
    "\u0939\u093f\u0928\u094d\u0926\u0940.exemple.test",   # marques combinantes d'un nom international
])
def test_noms_ordinaires_toujours_resolus(monkeypatch, hote):
    demandes = faux_dns(monkeypatch, "10.0.0.5")
    assert probleme_hote(hote) is None
    assert demandes == [hote]


def test_chiffres_pleine_chasse_juges_sur_l_adresse_resolue(monkeypatch):
    """La resolution normalise ces chiffres (IDNA), comme a la connexion : l'adresse obtenue est jugee."""
    demandes = faux_dns(monkeypatch, "169.254.169.254")
    hote = "\uff11\uff16\uff19.254.169.254"
    assert probleme_hote(hote) is not None
    assert demandes == [hote]


@pytest.mark.parametrize("entree", [
    "ldap://169.254.169.254", "ldaps://169.254.169.254:636", "169.254.169.254:389", "169.254.169.254/",
    "%31%32%37.0.0.1", "ldapi:///run/slapd.sock", "[::1]:389",
])
def test_ldap_hote_controle_tel_que_ldap3_le_lit(entree):
    assert ldap_auth._validate_hosts([entree]) == []


@pytest.mark.parametrize("entree", ["ldaps://dc1.exemple.test", "dc1.exemple.test:636", "dc1.exemple.test"])
def test_ldap_ecritures_habituelles_conservees(monkeypatch, entree):
    demandes = faux_dns(monkeypatch, "10.0.0.5")
    assert ldap_auth._validate_hosts([entree]) == [entree]
    assert demandes == ["dc1.exemple.test"]


# --- metadonnees Oracle et blocs IPv6 reserves, quelle que soit la version de Python ---

@pytest.mark.parametrize("adresse", ["192.0.0.192", "::ffff:192.0.0.192", "64:ff9b::c000:c0"])
def test_metadonnees_oracle_refusees_par_defaut(monkeypatch, adresse):
    verifier(monkeypatch, adresse, True, True)
    verifier(monkeypatch, adresse, False, True)


@pytest.mark.parametrize("adresse", ["2001:1::1", "2001:3::1", "2001:20::1", "2001:1ff:ffff::1", "3fff::1", "3fff:fff:ffff::1"])
def test_blocs_ipv6_refuses_avec_le_reseau_prive_sans_dependre_de_python(monkeypatch, adresse):
    for attribut in ("is_private", "is_reserved"):
        monkeypatch.setattr(ipaddress.IPv6Address, attribut, property(lambda self: False))
    verifier(monkeypatch, adresse, True, False)
    verifier(monkeypatch, adresse, False, True)


# --- URL recue : sans crochets, urlparse lit "fd00" et http.client "fd00:ec2::254" (port coupe au dernier deux-points) ---

URL_SANS_CROCHETS = ["https://fd00:ec2::254:443/x", "https://fe80::1:443/x", "https://fd00:ec2::254/x"]


def sans_dns(monkeypatch):
    def getaddrinfo(*args, **kwargs):
        raise socket.gaierror("introuvable")
    monkeypatch.setattr(netguard.socket, "getaddrinfo", getaddrinfo)


def interdit_de_sortir(*args, **kwargs):
    raise AssertionError("la requete est partie")


@pytest.mark.parametrize("url", URL_SANS_CROCHETS)
def test_url_au_port_illisible_refusee(monkeypatch, url):
    sans_dns(monkeypatch)
    assert netguard.probleme_url(url) == REFUS


@pytest.mark.parametrize("url", ["https://[2001:db8::1]:443/x", "https://10.0.0.5:8443/x", "https://10.0.0.5/x"])
def test_url_bien_ecrite_acceptee(url):
    assert netguard.probleme_url(url) is None


@pytest.mark.parametrize("url", URL_SANS_CROCHETS)
def test_sharepoint_televersement_refuse_l_adresse_sans_crochets(monkeypatch, url):
    sans_dns(monkeypatch)
    depot = storage_sharepoint.SharePointBackend.__new__(storage_sharepoint.SharePointBackend)
    depot.graph = "https://graph.exemple.test/v1.0"
    monkeypatch.setattr(depot, "_item", lambda key: "/item", raising=False)
    monkeypatch.setattr(depot, "_graph", lambda *a, **k: (200, {}, ('{"uploadUrl": "%s"}' % url).encode()), raising=False)
    monkeypatch.setattr(depot, "_raw", interdit_de_sortir, raising=False)
    with pytest.raises(storage_sharepoint.StorageError, match="adresse de t"):
        depot.write("cle.pdf", b"x" * (storage_sharepoint.CHUNK * 2))


@pytest.mark.parametrize("url", URL_SANS_CROCHETS)
def test_sharepoint_telechargement_refuse_l_adresse_sans_crochets(monkeypatch, url):
    sans_dns(monkeypatch)
    depot = storage_sharepoint.SharePointBackend.__new__(storage_sharepoint.SharePointBackend)
    depot.graph = "https://graph.exemple.test/v1.0"
    monkeypatch.setattr(depot, "_item", lambda key: "/item", raising=False)
    monkeypatch.setattr(depot, "_graph", lambda *a, **k: (302, {"Location": url}, b""), raising=False)
    monkeypatch.setattr(depot, "_raw", interdit_de_sortir, raising=False)
    with pytest.raises(storage_sharepoint.StorageError, match="adresse de t"):
        depot.read("cle.pdf")


@pytest.mark.parametrize("url", URL_SANS_CROCHETS)
def test_docuware_refuse_l_adresse_d_identite_sans_crochets(monkeypatch, url):
    sans_dns(monkeypatch)
    depot = storage_docuware.DocuWareBackend.__new__(storage_docuware.DocuWareBackend)
    depot.url, depot._identity = "https://docuware.exemple.test/DocuWare/Platform", None
    monkeypatch.setattr(depot, "_raw", lambda *a, **k: (200, {}, ('{"IdentityServiceUrl": "%s"}' % url).encode()), raising=False)
    with pytest.raises(storage_docuware.StorageError, match="adresse du service"):
        depot._identity_url()


@pytest.mark.parametrize("url", URL_SANS_CROCHETS + ["https://glpi.exemple.test:abc", "https://glpi.exemple.test:70000"])
def test_glpi_port_illisible_refuse_proprement(monkeypatch, url):
    sans_dns(monkeypatch)
    assert glpi.url_problem(url) is not None
    monkeypatch.setenv("KIKAN_GLPI_USER_TOKEN", secrets.token_urlsafe(16))
    cfg = glpi.GlpiConfig(actif=True, url=url, verifier_cert=True, types_computer=[], types_phone=[], entites={}, champs={},
                          entite_kikan=None, entite_glpi=0, profil="")
    with pytest.raises(glpi.GlpiError):
        glpi.GlpiClient(cfg)
