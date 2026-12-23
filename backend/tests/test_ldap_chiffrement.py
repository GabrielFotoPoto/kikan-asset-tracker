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

"""LDAP jamais en clair : le reglage KIKAN_LDAP_TLS fait foi, verifie contre un ecouteur local."""
import datetime as dt
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from ldap3 import MOCK_SYNC, Server
from ldap3.core.exceptions import LDAPException

from app import ldap_auth

SERVICE_DN = "CN=svc-fictif,DC=zz,DC=exemple,DC=test"
SERVICE_MDP = "Fictif-Service-Ne-Pas-Utiliser"
SALARIE_DN = "CN=zz-test,DC=zz,DC=exemple,DC=test"
SALARIE_MDP = "Fictif-Salarie-Ne-Pas-Utiliser"
ERREURS = (LDAPException, OSError, RuntimeError)
BIND_REQUEST, BIND_REPONSE, STARTTLS_REPONSE = 0x60, 0x61, 0x78


@pytest.fixture(scope="module")
def certificat(tmp_path_factory):
    cle = ec.generate_private_key(ec.SECP256R1())
    nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "annuaire.exemple.test")])
    maintenant = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(nom)
        .issuer_name(nom)
        .public_key(cle.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(maintenant - dt.timedelta(hours=1))
        .not_valid_after(maintenant + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(cle.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cle.public_key()), critical=False)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .sign(cle, hashes.SHA256())
    )
    dossier = tmp_path_factory.mktemp("ldap-tls")
    chemin_cert, chemin_cle = dossier / "cert.pem", dossier / "cle.pem"
    chemin_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    chemin_cle.write_bytes(cle.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(chemin_cert), str(chemin_cle)


class Ecouteur:
    """Faux annuaire d'une connexion : garde ce qui passe en clair et ce qui passe sous TLS."""

    def __init__(self, mode: str, certificat: tuple[str, str]):
        self.mode = mode
        self.clair = b""
        self.chiffre = b""
        self.connexions = 1
        self.fermee_par_le_client = threading.Event()
        self._contexte = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._contexte.load_cert_chain(*certificat)
        self._srv = socket.create_server(("127.0.0.1", 0))
        self._srv.settimeout(5)
        self.port = self._srv.getsockname()[1]
        self._fil = threading.Thread(target=self._servir, daemon=True)
        self._fil.start()

    def _lire(self, conn) -> bytes:
        recu = conn.recv(4096)
        if isinstance(conn, ssl.SSLSocket):
            self.chiffre += recu
        else:
            self.clair += recu
        return recu

    def _repondre(self, conn, requete: bytes, operation: int, code: int = 0) -> None:
        position = requete.find(b"\x02\x01")
        conn.sendall(bytes([0x30, 0x0C, 0x02, 0x01, requete[position + 2],
                            operation, 0x07, 0x0A, 0x01, code, 0x04, 0x00, 0x04, 0x00]))

    def _servir(self) -> None:
        servies = 0
        while servies < self.connexions:
            try:
                conn, _ = self._srv.accept()
                servies += 1
                self._dialoguer(conn)
            except OSError:
                if not servies:
                    return

    def _dialoguer(self, conn) -> None:
        conn.settimeout(2)
        if self.mode == "ldaps":
            conn = self._contexte.wrap_socket(conn, server_side=True)
        elif self.mode.startswith("starttls"):
            demande = self._lire(conn)
            refus = self.mode == "starttls-refuse"
            self._repondre(conn, demande, STARTTLS_REPONSE, 2 if refus else 0)
            if not refus:
                conn = self._contexte.wrap_socket(conn, server_side=True)
        while True:
            requete = self._lire(conn)
            if not requete:
                self.fermee_par_le_client.set()
                break
            if BIND_REQUEST in requete[:8]:
                self._repondre(conn, requete, BIND_REPONSE)

    def fermer(self) -> None:
        self._fil.join(timeout=6)
        self._srv.close()


@pytest.fixture
def annuaire(certificat, monkeypatch):
    ouverts: list[Ecouteur] = []
    monkeypatch.setenv("KIKAN_LDAP_CA_BUNDLE", certificat[0])
    monkeypatch.setenv("KIKAN_LDAP_TIMEOUT_SEC", "2")
    monkeypatch.delenv("KIKAN_LDAP_ALLOW_INSECURE", raising=False)
    monkeypatch.setattr(ldap_auth, "_TEST_CLIENT_FACTORY", None)

    def ouvrir(mode: str, tls: str) -> Ecouteur:
        ecouteur = Ecouteur(mode, certificat)
        ouverts.append(ecouteur)
        monkeypatch.setenv("KIKAN_LDAP_TLS", tls)
        monkeypatch.setenv("KIKAN_LDAP_PORT", str(ecouteur.port))
        return ecouteur

    yield ouvrir
    for ecouteur in ouverts:
        ecouteur.fermer()


def _tenter(hote: str, dn: str = SERVICE_DN, mdp: str = SERVICE_MDP):
    try:
        conn = ldap_auth._open_connection(hote, dn, mdp)
    except ERREURS as exc:
        return None, exc
    lie = conn.bound
    conn.unbind()
    return lie, None


def _rien_en_clair(ecouteur: Ecouteur) -> None:
    ecouteur.fermer()
    assert SERVICE_MDP.encode() not in ecouteur.clair
    assert SERVICE_DN.encode() not in ecouteur.clair


@pytest.mark.parametrize("schema", ["ldap://", "LDAP://", "ldaps://", ""])
def test_ldaps_etablit_tls_avant_tout_identifiant_quel_que_soit_le_schema(annuaire, schema):
    ecouteur = annuaire("ldaps", "ldaps")
    lie, erreur = _tenter(f"{schema}localhost")
    _rien_en_clair(ecouteur)
    assert erreur is None and lie
    assert SERVICE_MDP.encode() in ecouteur.chiffre


def test_ldaps_sur_un_serveur_sans_tls_echoue_sans_rien_envoyer(annuaire):
    ecouteur = annuaire("clair", "ldaps")
    lie, erreur = _tenter("ldap://localhost")
    _rien_en_clair(ecouteur)
    assert lie is None and erreur is not None


@pytest.mark.parametrize("schema", ["ldaps://", "ldap://", ""])
def test_starttls_reste_starttls_quel_que_soit_le_schema(annuaire, schema):
    ecouteur = annuaire("starttls", "starttls")
    lie, erreur = _tenter(f"{schema}localhost:{ecouteur.port}")
    _rien_en_clair(ecouteur)
    assert erreur is None and lie
    assert SERVICE_MDP.encode() in ecouteur.chiffre


def test_starttls_refuse_par_le_serveur_rien_envoye(annuaire):
    ecouteur = annuaire("starttls-refuse", "starttls")
    lie, erreur = _tenter("ldaps://localhost")
    _rien_en_clair(ecouteur)
    assert lie is None and erreur is not None


def test_starttls_refuse_ferme_la_connexion_sans_attendre_le_ramasse_miettes(annuaire):
    ecouteur = annuaire("starttls-refuse", "starttls")
    _, erreur = _tenter("localhost")
    # `erreur` garde la pile d'appels, donc la connexion : seule une fermeture explicite ferme la socket.
    assert erreur is not None
    assert ecouteur.fermee_par_le_client.wait(1)


@pytest.mark.parametrize(("serveur", "tls"), [("ldaps", "ldaps"), ("starttls", "starttls")])
def test_certificat_dun_autre_nom_refuse_sans_rien_envoyer(annuaire, serveur, tls):
    ecouteur = annuaire(serveur, tls)
    lie, erreur = _tenter("127.0.0.1")
    _rien_en_clair(ecouteur)
    assert lie is None and "doesn't match" in str(erreur)
    assert SERVICE_MDP.encode() not in ecouteur.chiffre


@pytest.mark.parametrize(("tls", "hote", "port_reglage", "conseille"), [
    ("ldaps", "ldap://annuaire.exemple.test:389", "", 636),
    ("ldaps", "annuaire.exemple.test", "389", 636),
    ("ldaps", "annuaire.exemple.test:3268", "", 3269),
    ("starttls", "ldaps://annuaire.exemple.test:636", "", 389),
    ("starttls", "annuaire.exemple.test", "636", 389),
    ("starttls", "[2001:db8::1]:3269", "", 3268),
])
def test_port_contraire_au_mode_refuse_avant_toute_connexion(monkeypatch, tls, hote, port_reglage, conseille):
    monkeypatch.setenv("KIKAN_LDAP_TLS", tls)
    monkeypatch.setenv("KIKAN_LDAP_PORT", port_reglage)
    monkeypatch.setattr(ldap_auth, "Server", lambda *a, **k: pytest.fail("aucune connexion attendue"))
    _, erreur = _tenter(hote)
    assert str(erreur).endswith(f"incompatible avec KIKAN_LDAP_TLS={tls} : utilisez {conseille}")
    assert SERVICE_MDP not in str(erreur) and SERVICE_DN not in str(erreur)


@pytest.mark.parametrize("hote", [
    "ldapi://%2Fvar%2Frun%2Fslapd.sock",
    "http://annuaire.exemple.test",
    "ldap://compte:Fictif-Secret@annuaire.exemple.test",
    "ldaps://annuaire.exemple.test/DC=zz",
    "annuaire.exemple.test:abc",
    "annuaire.exemple.test:70000",
    "ldaps://",
])
def test_adresse_illisible_refusee_avec_un_message_sans_secret(monkeypatch, hote):
    monkeypatch.setenv("KIKAN_LDAP_TLS", "ldaps")
    monkeypatch.setattr(ldap_auth, "Server", lambda *a, **k: pytest.fail("aucune connexion attendue"))
    _, erreur = _tenter(hote)
    assert str(erreur).startswith("Adresse LDAP refus\u00e9e")
    assert "Fictif-Secret" not in str(erreur) and SERVICE_MDP not in str(erreur)


@pytest.mark.parametrize(("entree", "tls", "attendu"), [
    ("annuaire.exemple.test", "ldaps", ("annuaire.exemple.test", 636, True)),
    ("annuaire.exemple.test:636", "ldaps", ("annuaire.exemple.test", 636, True)),
    ("annuaire.exemple.test:10636", "ldaps", ("annuaire.exemple.test", 10636, True)),
    ("annuaire.exemple.test", "starttls", ("annuaire.exemple.test", 389, False)),
    ("ldap://annuaire.exemple.test/", "ldaps", ("annuaire.exemple.test", 636, True)),
    ("ldaps://annuaire.exemple.test", "starttls", ("annuaire.exemple.test", 389, False)),
    ("2001:db8::1", "ldaps", ("2001:db8::1", 636, True)),
    ("ldap://[2001:db8::1]:10636", "ldaps", ("2001:db8::1", 10636, True)),
])
def test_hote_et_port_transmis(monkeypatch, entree, tls, attendu):
    monkeypatch.setenv("KIKAN_LDAP_TLS", tls)
    monkeypatch.setenv("KIKAN_LDAP_PORT", "")
    vus = []

    def fabrique(hote, port, use_ssl, tls_obj, timeout):
        vus.append((hote, port, use_ssl))
        return Server("annuaire.exemple.test"), MOCK_SYNC

    monkeypatch.setattr(ldap_auth, "_TEST_CLIENT_FACTORY", fabrique)
    _tenter(entree)
    assert vus == [attendu]


def _serveur_sans_chiffrement(hote, **options):
    """Simule une bibliotheque qui ignorerait le reglage : le dernier controle avant le bind doit refuser."""
    return Server(hote, **{**options, "use_ssl": False})


def test_dernier_controle_refuse_le_bind_du_compte_de_service(annuaire, monkeypatch):
    ecouteur = annuaire("clair", "ldaps")
    monkeypatch.setattr(ldap_auth, "Server", _serveur_sans_chiffrement)
    _, erreur = _tenter("127.0.0.1")
    _rien_en_clair(ecouteur)
    assert str(erreur) == "Connexion LDAP non chiffr\u00e9e : identifiant non envoy\u00e9"


@pytest.mark.parametrize(("tls", "serveur"), [("starttls", "starttls"), ("ldaps", "ldaps")])
def test_connexion_fermee_juste_avant_le_bind_jamais_rouverte_en_clair(annuaire, monkeypatch, tls, serveur):
    """ldap3 rouvre de lui-meme une connexion fermee au moment du bind, sans refaire StartTLS."""
    ecouteur = annuaire(serveur, tls)
    ecouteur.connexions = 2
    bind = ldap_auth.Connection.bind

    def fermer_puis_lier(conn, *args, **kwargs):
        conn.strategy.close()
        return bind(conn, *args, **kwargs)

    monkeypatch.setattr(ldap_auth.Connection, "bind", fermer_puis_lier)
    lie, erreur = _tenter("localhost")
    _rien_en_clair(ecouteur)
    if tls == "starttls":
        assert str(erreur) == "Connexion LDAP non chiffr\u00e9e : identifiant non envoy\u00e9"
    else:
        assert erreur is None and lie
        assert SERVICE_MDP.encode() in ecouteur.chiffre


class _Valeur:
    def __init__(self, value):
        self.value = value
        self.values = value
        self.raw_values = [value]


class _Entree(dict):
    entry_dn = SALARIE_DN


class _ServiceSimule:
    bound = True
    entries = [_Entree(objectGUID=_Valeur(b"\x01\x02"))]

    def search(self, **_options):
        return True

    def unbind(self):
        pass


def test_dernier_controle_refuse_le_bind_du_salarie(annuaire, monkeypatch):
    ecouteur = annuaire("clair", "ldaps")
    monkeypatch.setenv("KIKAN_LDAP_HOSTS", "127.0.0.1")
    monkeypatch.setenv("KIKAN_LDAP_BASE_DN", "DC=zz,DC=exemple,DC=test")
    monkeypatch.setenv("KIKAN_LDAP_BIND_DN", SERVICE_DN)
    monkeypatch.setenv("KIKAN_LDAP_BIND_PASSWORD", SERVICE_MDP)
    monkeypatch.setattr(ldap_auth, "Server", _serveur_sans_chiffrement)
    ouvrir = ldap_auth._open_connection
    monkeypatch.setattr(ldap_auth, "_open_connection",
                        lambda h, dn, mdp: _ServiceSimule() if dn == SERVICE_DN else ouvrir(h, dn, mdp))
    assert ldap_auth.authenticate("zz-test@exemple.test", SALARIE_MDP) is None
    ecouteur.fermer()
    assert SALARIE_MDP.encode() not in ecouteur.clair
    assert SALARIE_DN.encode() not in ecouteur.clair


@pytest.mark.parametrize("production", [False, True])
def test_option_dessai_hors_production_seule_exception(annuaire, monkeypatch, production):
    ecouteur = annuaire("clair", "none")
    monkeypatch.setenv("KIKAN_LDAP_ALLOW_INSECURE", "true")
    monkeypatch.setattr(ldap_auth, "IS_PROD", production)
    lie, _ = _tenter("127.0.0.1")
    ecouteur.fermer()
    assert bool(lie) is not production
    assert (SERVICE_MDP.encode() in ecouteur.clair) is not production


def test_le_message_clair_atteint_ladministrateur(monkeypatch):
    monkeypatch.setenv("KIKAN_LDAP_TLS", "starttls")
    monkeypatch.setenv("KIKAN_LDAP_PORT", "636")
    monkeypatch.setenv("KIKAN_LDAP_HOSTS", "localhost,localhost:1")
    monkeypatch.setattr(ldap_auth.netguard, "probleme_hote", lambda _hote: None)
    monkeypatch.setenv("KIKAN_LDAP_TIMEOUT_SEC", "1")
    monkeypatch.setenv("KIKAN_LDAP_BASE_DN", "DC=zz,DC=exemple,DC=test")
    monkeypatch.setenv("KIKAN_LDAP_BIND_DN", SERVICE_DN)
    monkeypatch.setenv("KIKAN_LDAP_BIND_PASSWORD", SERVICE_MDP)
    with pytest.raises(ldap_auth.HTTPException) as refus:
        ldap_auth.test_connection()
    assert refus.value.status_code == 502
    assert "Port LDAP 636 incompatible avec KIKAN_LDAP_TLS=starttls" in refus.value.detail
    assert SERVICE_MDP not in refus.value.detail
