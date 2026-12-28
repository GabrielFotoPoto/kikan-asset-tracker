# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek, DeepSeek).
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

"""Tests du lot 1 mTLS syslog (criteres C1 a C13, C16, C17 du cadrage Ganken)."""
from datetime import datetime, timedelta, timezone
import ipaddress
import logging
import os
import re
import shutil
import socket
import ssl
import struct
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("KIKAN_ENV", "development")

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import pytest
from sqlmodel import Session, create_engine, select

from app import siem
from app.models import AuditAncre, AuditLog, Setting
from tests.lignes_signees import ajouter_a_la_suite, poser_position_zero


@pytest.fixture
def tmp_path():
    dossier = tempfile.mkdtemp(prefix="ZZ-TEST-mtls-")
    yield Path(dossier)
    shutil.rmtree(dossier, ignore_errors=True)


def _moteur_siem(tmp_path, nom="siem"):
    moteur = create_engine(
        f"sqlite:///{tmp_path.as_posix()}/{nom}.db",
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    AuditLog.__table__.create(moteur)
    AuditAncre.__table__.create(moteur)
    Setting.__table__.create(moteur)
    with Session(moteur) as s:
        poser_position_zero(s)
    return moteur


def _poser_curseur(moteur, valeur):
    with Session(moteur) as s:
        s.add(Setting(key=siem.CLE_CURSEUR, value=str(valeur)))
        s.commit()


def _curseur(moteur):
    with Session(moteur) as s:
        row = s.get(Setting, siem.CLE_CURSEUR)
        return None if row is None else row.value


def _ajouter_audit(moteur, seq, action="evt_test", status=200):
    with Session(moteur) as s:
        ajouter_a_la_suite(s, seq, action=action, status=status)


def _entree(seq, action="evt_test"):
    return siem.EntreeSiem(
        id=seq, ts=datetime(2026, 12, 2, 10, 0, 0), actor="admin", action=action,
        status=200, chaine_seq=seq, chaine_empreinte="ab" * 32,
    )


def _attendre(predicat, timeout=5.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if predicat():
            return True
        time.sleep(0.01)
    return False


def _cn(nom):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nom)])


def _generer_cle():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _generer_cert(cn, issuer_name, public_key, issuer_key, *, ca=False, san=None,
                  not_before=None, not_after=None, eku=None):
    maintenant = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(_cn(cn))
        .issuer_name(issuer_name)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before or (maintenant - timedelta(minutes=5)))
        .not_valid_after(not_after or (maintenant + timedelta(hours=1)))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if san is not None:
        builder = builder.add_extension(x509.SubjectAlternativeName(san), critical=False)
    if eku is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage(eku), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


def _ecrire_pem(dossier, nom, cert=None, cle=None):
    chemin = dossier / nom
    if cert is not None:
        chemin.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    if cle is not None:
        chemin.write_bytes(
            cle.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
    return str(chemin)


def _generer_pki(tmp_path):
    dossier = tmp_path / "pki"
    dossier.mkdir()
    maintenant = datetime.now(timezone.utc)
    ca_cle, ca_nom = _generer_cle(), _cn("ZZ-TEST-CA")
    ca = _generer_cert("ZZ-TEST-CA", ca_nom, ca_cle.public_key(), ca_cle, ca=True)
    autre_cle, autre_nom = _generer_cle(), _cn("ZZ-TEST-AUTRE-CA")
    autre_ca = _generer_cert("ZZ-TEST-AUTRE-CA", autre_nom, autre_cle.public_key(), autre_cle, ca=True)
    san_service = [
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.DNSName("localhost"),
        x509.DNSName("siem.exemple.test"),
    ]
    srv_cle = _generer_cle()
    serveur = _generer_cert(
        "ZZ-TEST-SERVEUR", ca_nom, srv_cle.public_key(), ca_cle,
        san=san_service, eku=[ExtendedKeyUsageOID.SERVER_AUTH],
    )
    autre_srv_cle = _generer_cle()
    serveur_autre_ca = _generer_cert(
        "ZZ-TEST-SERVEUR-AUTRE-CA", autre_nom, autre_srv_cle.public_key(), autre_cle,
        san=san_service, eku=[ExtendedKeyUsageOID.SERVER_AUTH],
    )
    mauvais_san_cle = _generer_cle()
    serveur_mauvais_san = _generer_cert(
        "ZZ-TEST-SERVEUR-MAUVAIS-SAN", ca_nom, mauvais_san_cle.public_key(), ca_cle,
        san=[x509.DNSName("autre.exemple.test")], eku=[ExtendedKeyUsageOID.SERVER_AUTH],
    )
    expire_srv_cle = _generer_cle()
    serveur_expire = _generer_cert(
        "ZZ-TEST-SERVEUR-EXPIRE", ca_nom, expire_srv_cle.public_key(), ca_cle,
        san=san_service, not_before=maintenant - timedelta(days=10),
        not_after=maintenant - timedelta(days=1), eku=[ExtendedKeyUsageOID.SERVER_AUTH],
    )
    cli_cle = _generer_cle()
    client = _generer_cert(
        "ZZ-TEST-CLIENT", ca_nom, cli_cle.public_key(), ca_cle,
        eku=[ExtendedKeyUsageOID.CLIENT_AUTH],
    )
    cli_nouveau_cle = _generer_cle()
    client_nouveau = _generer_cert(
        "ZZ-TEST-CLIENT-NOUVEAU", ca_nom, cli_nouveau_cle.public_key(), ca_cle,
        eku=[ExtendedKeyUsageOID.CLIENT_AUTH],
    )
    cli_expire_cle = _generer_cle()
    client_expire = _generer_cert(
        "ZZ-TEST-CLIENT-EXPIRE", ca_nom, cli_expire_cle.public_key(), ca_cle,
        not_before=maintenant - timedelta(days=10), not_after=maintenant - timedelta(days=1),
        eku=[ExtendedKeyUsageOID.CLIENT_AUTH],
    )
    cli_futur_cle = _generer_cle()
    client_futur = _generer_cert(
        "ZZ-TEST-CLIENT-FUTUR", ca_nom, cli_futur_cle.public_key(), ca_cle,
        not_before=maintenant + timedelta(days=1), not_after=maintenant + timedelta(days=10),
        eku=[ExtendedKeyUsageOID.CLIENT_AUTH],
    )
    cli_autre_cle = _generer_cle()
    client_autre_ca = _generer_cert(
        "ZZ-TEST-CLIENT-AUTRE-CA", autre_nom, cli_autre_cle.public_key(), autre_cle,
        eku=[ExtendedKeyUsageOID.CLIENT_AUTH],
    )
    return {
        "dossier": str(dossier),
        "ca": _ecrire_pem(dossier, "zz-test-ca.pem", cert=ca),
        "autre_ca": _ecrire_pem(dossier, "zz-test-autre-ca.pem", cert=autre_ca),
        "serveur": (_ecrire_pem(dossier, "zz-test-serveur.pem", cert=serveur),
                    _ecrire_pem(dossier, "zz-test-serveur.key", cle=srv_cle)),
        "serveur_autre_ca": (_ecrire_pem(dossier, "zz-test-serveur-autre-ca.pem", cert=serveur_autre_ca),
                             _ecrire_pem(dossier, "zz-test-serveur-autre-ca.key", cle=autre_srv_cle)),
        "serveur_mauvais_san": (_ecrire_pem(dossier, "zz-test-serveur-mauvais-san.pem", cert=serveur_mauvais_san),
                                _ecrire_pem(dossier, "zz-test-serveur-mauvais-san.key", cle=mauvais_san_cle)),
        "serveur_expire": (_ecrire_pem(dossier, "zz-test-serveur-expire.pem", cert=serveur_expire),
                           _ecrire_pem(dossier, "zz-test-serveur-expire.key", cle=expire_srv_cle)),
        "client": (_ecrire_pem(dossier, "zz-test-client.pem", cert=client),
                   _ecrire_pem(dossier, "zz-test-client.key", cle=cli_cle)),
        "client_nouveau": (_ecrire_pem(dossier, "zz-test-client-nouveau.pem", cert=client_nouveau),
                           _ecrire_pem(dossier, "zz-test-client-nouveau.key", cle=cli_nouveau_cle)),
        "client_expire": (_ecrire_pem(dossier, "zz-test-client-expire.pem", cert=client_expire),
                          _ecrire_pem(dossier, "zz-test-client-expire.key", cle=cli_expire_cle)),
        "client_futur": (_ecrire_pem(dossier, "zz-test-client-futur.pem", cert=client_futur),
                         _ecrire_pem(dossier, "zz-test-client-futur.key", cle=cli_futur_cle)),
        "client_autre_ca": (_ecrire_pem(dossier, "zz-test-client-autre-ca.pem", cert=client_autre_ca),
                            _ecrire_pem(dossier, "zz-test-client-autre-ca.key", cle=cli_autre_cle)),
        "client_autre_cle": _ecrire_pem(dossier, "zz-test-client-autre-cle.key", cle=cli_autre_cle),
        "sujets": {
            "ca": ca.subject.rfc4514_string(), "autre_ca": autre_ca.subject.rfc4514_string(),
            "serveur": serveur.subject.rfc4514_string(), "client": client.subject.rfc4514_string(),
            "client_nouveau": client_nouveau.subject.rfc4514_string(),
            "client_expire": client_expire.subject.rfc4514_string(),
            "client_futur": client_futur.subject.rfc4514_string(),
        },
    }


def _cn_pair(cert):
    if not cert:
        return None
    for rdn in cert.get("subject", ()):
        for cle, valeur in rdn:
            if cle == "commonName":
                return valeur
    return None


class _ServeurTls:
    def __init__(self, certfile, keyfile, *, client_ca=None, tls13=False, mode="garder"):
        self.mode = mode
        self.recus = []
        self.pairs = []
        self.erreurs = []
        self.close_notify_envoye = False
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        if tls13:
            self.ctx.minimum_version = ssl.TLSVersion.TLSv1_3
            self.ctx.maximum_version = ssl.TLSVersion.TLSv1_3
        self.ctx.load_cert_chain(certfile=certfile, keyfile=keyfile)
        if client_ca:
            self.ctx.verify_mode = ssl.CERT_REQUIRED
            self.ctx.load_verify_locations(cafile=client_ca)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(32)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._boucle, daemon=True)
        self._thread.start()

    def _boucle(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._traiter, args=(conn,), daemon=True).start()

    def _traiter(self, conn):
        try:
            with self.ctx.wrap_socket(conn, server_side=True) as tls:
                self.pairs.append((tls.version(), _cn_pair(tls.getpeercert())))
                tls.settimeout(3.0)
                donnees = tls.recv(4096)
                if donnees:
                    self.recus.append(donnees.decode("utf-8", errors="replace"))
                if self.mode == "fermer":
                    return
                if self.mode == "rst":
                    conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    return
                if self.mode == "close_notify":
                    self.close_notify_envoye = True
                    tls.settimeout(0.5)
                    try:
                        tls.unwrap()
                    except (OSError, ssl.SSLError):
                        pass
                    return
                try:
                    while tls.recv(1024):
                        pass
                except (TimeoutError, OSError, ssl.SSLError):
                    pass
        except Exception as exc:
            self.erreurs.append(type(exc).__name__)
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def arreter(self):
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)


def _poser_env(monkeypatch, port, *, proto="tls", ca=None, cert=None, cle=None, mtls=True,
               hote="127.0.0.1", nom_serveur=None, fenetre=None, timeout=2):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true")
    monkeypatch.setenv("KIKAN_SIEM_HOTE", hote)
    monkeypatch.setenv("KIKAN_SIEM_PORT", str(port))
    monkeypatch.setenv("KIKAN_SIEM_PROTOCOLE", proto)
    for nom, valeur in (
        ("KIKAN_SIEM_CA_BUNDLE", ca),
        ("KIKAN_SIEM_CERT_CLIENT", cert),
        ("KIKAN_SIEM_CLE_CLIENT", cle),
        ("KIKAN_SIEM_NOM_SERVEUR", nom_serveur),
    ):
        if valeur:
            monkeypatch.setenv(nom, valeur)
        else:
            monkeypatch.delenv(nom, raising=False)
    monkeypatch.setenv("KIKAN_SIEM_MTLS_OBLIGATOIRE", "true" if mtls else "false")
    if fenetre is not None:
        monkeypatch.setenv("KIKAN_SIEM_FENETRE_ALERTE_MS", str(fenetre))
    else:
        monkeypatch.delenv("KIKAN_SIEM_FENETRE_ALERTE_MS", raising=False)
    monkeypatch.setenv("KIKAN_SIEM_TIMEOUT_SEC", str(timeout))


@pytest.fixture(autouse=True)
def _env_propre(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    for nom in (
        "KIKAN_SIEM_ACTIF", "KIKAN_SIEM_HOTE", "KIKAN_SIEM_PORT", "KIKAN_SIEM_PROTOCOLE",
        "KIKAN_SIEM_CA_BUNDLE", "KIKAN_SIEM_CERT_CLIENT", "KIKAN_SIEM_CLE_CLIENT",
        "KIKAN_SIEM_MTLS_OBLIGATOIRE", "KIKAN_SIEM_NOM_SERVEUR", "KIKAN_SIEM_FENETRE_ALERTE_MS",
        "KIKAN_SIEM_TIMEOUT_SEC", "KIKAN_SIEM_ALERTE_RETARD_SEC",
    ):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setattr(siem, "_INTERVALLE_LOG_SEC", 0.0)
    siem.recharger(siem.ConfigSiem(actif=False))
    yield
    siem.recharger(siem.ConfigSiem(actif=False))


def _lancer_envoi(moteur, exp, seq, action):
    _ajouter_audit(moteur, seq, action)
    assert exp.enfiler(_entree(seq, action)) is True


def _verifier_echec(moteur, exp, caplog, categorie):
    assert _attendre(lambda: exp.etat()["echecs"] >= 1, 4.0)
    _attendre(lambda: categorie in caplog.text, 2.0)  # journal emis hors verrou juste apres le compteur
    assert categorie in caplog.text
    assert _attendre(lambda: exp.etat()["envoyes"] == 0)  # compteur note apres le curseur
    assert exp.etat()["envoyes"] == 0
    assert _curseur(moteur) == "0"
    with Session(moteur) as s:
        assert len(s.exec(select(AuditLog)).all()) == 1


# C1
def test_c1_mtls_nominal_serveur_exigeant_le_client(tmp_path, monkeypatch):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            _lancer_envoi(moteur, exp, 1, "mtls_nominal")
            assert _attendre(lambda: _curseur(moteur) == "1", 4.0)
            assert _attendre(lambda: exp.etat()["envoyes"] == 1)  # compteur note apres le curseur
            assert exp.etat()["envoyes"] == 1 and exp.etat()["echecs"] == 0
            assert _attendre(lambda: len(srv.recus) == 1, 3.0)
            longueur, trame = srv.recus[0].split(" ", 1)
            assert int(longueur) == len(trame.encode("utf-8"))
            assert 'seq="1"' in trame and "hash=" in trame and "detail=" not in trame
            assert srv.pairs and srv.pairs[0][1] == "ZZ-TEST-CLIENT"
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C2
def test_c2_tls_simple_conserve_sans_certificat_client(tmp_path, monkeypatch):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], mtls=False)
        assert siem.charger_config().actif is True
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            _lancer_envoi(moteur, exp, 1, "tls_simple")
            assert _attendre(lambda: _curseur(moteur) == "1", 4.0)
            assert _attendre(lambda: exp.etat()["envoyes"] == 1)  # compteur note apres le curseur
            assert exp.etat()["envoyes"] == 1 and exp.etat()["echecs"] == 0
            assert _attendre(lambda: len(srv.recus) == 1, 3.0)
            assert 'action="tls_simple"' in srv.recus[0]
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C3
def test_c3_certificat_client_absent_ou_incomplet_refuse_au_demarrage(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        cas = [
            {"mtls": True},
            {"mtls": False, "cert": pki["client"][0]},
            {"mtls": False, "cert": pki["client"][0], "cle": str(tmp_path / "absent.key")},
        ]
        for params in cas:
            caplog.clear()
            _poser_env(monkeypatch, 6514, ca=pki["ca"], **params)
            cfg = siem.charger_config()
            assert cfg.actif is False
            assert "certificat" in caplog.text.lower() or "KIKAN_SIEM_CERT_CLIENT" in caplog.text


# C3b
@pytest.mark.parametrize("proto", ["udp", "tcp"])
def test_c3b_drapeau_mtls_incompatible_udp_tcp(monkeypatch, caplog, proto):
    _poser_env(monkeypatch, 514, proto=proto, mtls=True)
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        cfg = siem.charger_config()
    assert cfg.actif is False
    assert "KIKAN_SIEM_MTLS_OBLIGATOIRE" in caplog.text
    assert proto in caplog.text


# C4
@pytest.mark.parametrize("cas", ["client_expire", "client_futur"])
def test_c4_certificat_client_expire_ou_pas_encore_valide(tmp_path, monkeypatch, caplog, cas):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        cert, cle = pki[cas]
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=cert, cle=cle, mtls=True)
        cfg = siem.charger_config()
        assert cfg.actif is True
        exp = siem.ExpediteurSiem(cfg)
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "client_invalide")
                _verifier_echec(moteur, exp, caplog, "certificat_client_expire")
            assert "BEGIN" not in caplog.text and str(tmp_path) not in caplog.text
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C4 : si le serveur rejette le certificat client sans que l'alerte TLS arrive (course
# fermeture/alerte en TLS 1.3), la categorie doit rester celle du certificat client invalide.
@pytest.mark.parametrize("cas", ["client_expire", "client_futur"])
def test_c4_certificat_client_invalide_sans_alerte_garde_la_categorie_expire(
    tmp_path, monkeypatch, caplog, cas
):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _poser_env(monkeypatch, 6514, ca=pki["ca"], cert=pki[cas][0], cle=pki[cas][1], mtls=True)
    cfg = siem.charger_config()
    assert cfg.actif is True

    def fermeture_sans_alerte(_trame, _cfg):
        raise siem._FermeturePrematuree()

    monkeypatch.setattr(siem, "envoyer_trame", fermeture_sans_alerte)
    exp = siem.ExpediteurSiem(cfg)
    exp.demarrer()
    try:
        with caplog.at_level(logging.WARNING, logger="kikan.siem"):
            _lancer_envoi(moteur, exp, 1, "sans_alerte")
            _verifier_echec(moteur, exp, caplog, "certificat_client_expire")
        assert "BEGIN" not in caplog.text and str(tmp_path) not in caplog.text
    finally:
        exp.arreter()


# Branche SSLEOFError / UNEXPECTED_EOF de classer_erreur : un certificat client
# valide garde fermeture_prematuree, expire ou futur donne certificat_client_expire.
@pytest.mark.parametrize("forme", ["SSLEOFError", "UNEXPECTED_EOF"])
@pytest.mark.parametrize(
    ("cas", "categorie"),
    [
        ("client", "fermeture_prematuree"),
        ("client_expire", "certificat_client_expire"),
        ("client_futur", "certificat_client_expire"),
    ],
)
def test_classer_erreur_eof_selon_validite_certificat_client(tmp_path, forme, cas, categorie):
    pki = _generer_pki(tmp_path)
    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", cert_client=pki[cas][0])
    if forme == "SSLEOFError":
        exc = ssl.SSLEOFError(8, "EOF occurred in violation of protocol")
    else:
        exc = ssl.SSLError(1, "EOF occurred in violation of protocol")
        exc.reason = "UNEXPECTED_EOF_WHILE_READING"
    assert siem.classer_erreur(exc, cfg) == categorie


# Branche SSLError generique de classer_erreur : un certificat client valide garde
# autre, expire ou futur donne certificat_client_expire.
@pytest.mark.parametrize(
    ("cas", "categorie"),
    [
        ("client", "autre"),
        ("client_expire", "certificat_client_expire"),
        ("client_futur", "certificat_client_expire"),
    ],
)
def test_classer_erreur_generique_selon_validite_certificat_client(tmp_path, cas, categorie):
    pki = _generer_pki(tmp_path)
    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", cert_client=pki[cas][0])
    exc = ssl.SSLError(1, "erreur TLS sans raison reconnue")
    assert siem.classer_erreur(exc, cfg) == categorie


# C5
def test_c5_cle_non_appariee_refusee_au_demarrage(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    _poser_env(monkeypatch, 6514, ca=pki["ca"], cert=pki["client"][0],
               cle=pki["client_autre_cle"], mtls=True)
    with caplog.at_level(logging.WARNING, logger="kikan.siem"):
        cfg = siem.charger_config()
    assert cfg.actif is False
    assert "cle_non_appariee" in caplog.text
    assert "BEGIN" not in caplog.text and str(tmp_path) not in caplog.text


# C6
def test_c6_ac_serveur_inconnue(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur_autre_ca"][0], pki["serveur_autre_ca"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "ac_inconnue")
                _verifier_echec(moteur, exp, caplog, "ac_inconnue")
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C7
def test_c7_mauvais_nom_san_distinct_ac_inconnue(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur_mauvais_san"][0], pki["serveur_mauvais_san"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "mauvais_san")
                _verifier_echec(moteur, exp, caplog, "nom_serveur_invalide")
                assert "ac_inconnue" not in caplog.text
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C7b
def test_c7b_nom_serveur_verifie_distinct_de_l_adresse(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    moteur_ok = _moteur_siem(tmp_path, "ok")
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur_ok)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
                   mtls=True, nom_serveur="siem.exemple.test")
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            _lancer_envoi(moteur_ok, exp, 1, "nom_ok")
            assert _attendre(lambda: _curseur(moteur_ok) == "1", 4.0)
            assert _attendre(lambda: exp.etat()["envoyes"] == 1)  # compteur note apres le curseur
            assert exp.etat()["envoyes"] == 1 and exp.etat()["echecs"] == 0
        finally:
            exp.arreter()
    finally:
        srv.arreter()
    moteur_ko = _moteur_siem(tmp_path, "ko")
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur_ko)
    srv2 = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv2.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
                   mtls=True, nom_serveur="absent.exemple.test")
        exp2 = siem.ExpediteurSiem(siem.charger_config())
        exp2.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur_ko, exp2, 1, "nom_ko")
                _verifier_echec(moteur_ko, exp2, caplog, "nom_serveur_invalide")
        finally:
            exp2.arreter()
    finally:
        srv2.arreter()


# C8
def test_c8_certificat_serveur_expire(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur_expire"][0], pki["serveur_expire"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "serveur_expire")
                _verifier_echec(moteur, exp, caplog, "certificat_serveur_expire")
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C9
def test_c9_refus_client_tls13_detecte_et_curseur_inchange(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["autre_ca"], tls13=True)
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "refus_tls13")
                _verifier_echec(moteur, exp, caplog, "certificat_refuse")
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C9 bis : le collecteur a refuse le certificat et coupe AVANT que Kikan ait envoye (ou ferme) : l'envoi echoue sur la
# coupure alors que l'alerte de refus attend d'etre lue. Le moment est force, sinon le cas ne se produit qu'une fois sur cent.
def _en_retard(monkeypatch, methode):
    original = getattr(ssl.SSLSocket, methode)

    def lent(self, *args, **kwargs):
        time.sleep(0.3)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ssl.SSLSocket, methode, lent)


@pytest.mark.parametrize("par_lot,methode", [(False, "sendall"), (True, "sendall"), (True, "unwrap")])
def test_c9_refus_lu_apres_un_envoi_coupe(tmp_path, monkeypatch, caplog, par_lot, methode):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    _en_retard(monkeypatch, methode)
    if par_lot:          # alerte arrivee apres les fenetres de lecture : elles ne voient rien
        monkeypatch.setattr(siem, "_lire_alerte_bornee", lambda *_: None)
        monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true")
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["autre_ca"], tls13=True)
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        assert exp.config.tls_par_lot is par_lot
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "refus_coupe")
                _verifier_echec(moteur, exp, caplog, "certificat_refuse")
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# Sans alerte du collecteur, une coupure a l'envoi reste une erreur reseau : aucun refus n'est suppose.
@pytest.mark.parametrize("par_lot", [False, True])
def test_c9_envoi_coupe_sans_alerte_reste_reseau(tmp_path, monkeypatch, caplog, par_lot):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)

    def coupe(self, *_args, **_kwargs):
        raise ConnectionResetError(104, "coupure")

    monkeypatch.setattr(ssl.SSLSocket, "sendall", coupe)
    if par_lot:
        monkeypatch.setenv("KIKAN_SIEM_TLS_PAR_LOT", "true")
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"], tls13=True)
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "coupure_seche")
                _verifier_echec(moteur, exp, caplog, "categorie=reseau")
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C9b
@pytest.mark.parametrize("mode", ["fermer", "rst"])
def test_c9b_fermeture_prematuree_sans_alerte(tmp_path, monkeypatch, caplog, mode):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"], mode=mode)
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "fermeture_prematuree")
                _verifier_echec(moteur, exp, caplog, "fermeture_prematuree")
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C9b (close_notify sans alerte)
def test_c9b_fermeture_close_notify_sans_alerte_compte_comme_echec(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"], mode="close_notify")
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "close_notify")
                _verifier_echec(moteur, exp, caplog, "fermeture_prematuree")
        finally:
            exp.arreter()
    finally:
        srv.arreter()
    assert srv.close_notify_envoye, "le serveur de test doit avoir envoye un close_notify"


# C10
def test_c10_serveur_injoignable_coupure_et_reprise_sans_trou(tmp_path, monkeypatch):
    assert siem.BACKOFF_MIN_SEC == 30.0 and siem.BACKOFF_MAX_SEC == 60.0
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    monkeypatch.setattr(siem, "BACKOFF_MIN_SEC", 0.05)
    monkeypatch.setattr(siem, "BACKOFF_MAX_SEC", 0.1)
    monkeypatch.setattr(siem, "ATTENTE_SEC", 0.02)
    _poser_curseur(moteur, 0)
    for seq in range(1, 6):
        _ajouter_audit(moteur, seq, f"evt_{seq}")
    recus = []
    echec_fait = [False]
    reprise = threading.Event()  # retient le nouvel essai tant que le curseur d'apres l'echec n'est pas verifie

    def faux_envoyer(trame, _cfg):
        if echec_fait[0]:
            assert reprise.wait(5.0)
        seq = int(re.search(r'seq="(\d+)"', trame.decode("utf-8")).group(1))
        if not echec_fait[0] and seq == 3:
            echec_fait[0] = True
            raise OSError("coupure milieu de lot")
        recus.append(seq)

    monkeypatch.setattr(siem, "envoyer_trame", faux_envoyer)
    _poser_env(monkeypatch, 6514, proto="udp", hote="127.0.0.1", mtls=False)
    exp = siem.ExpediteurSiem(siem.charger_config())
    try:
        t0 = time.monotonic()
        exp.demarrer()
        assert (time.monotonic() - t0) < 0.5
        assert _attendre(lambda: exp.etat()["echecs"] >= 1, 4.0)
        assert _curseur(moteur) == "0"
        t1 = time.monotonic()
        assert exp.enfiler(_entree(1, "wake")) is True
        assert (time.monotonic() - t1) < 0.2
        reprise.set()
        assert _attendre(lambda: _curseur(moteur) == "5", 4.0)
        assert sorted(set(recus)) == [1, 2, 3, 4, 5]
        assert len(recus) - len(set(recus)) <= 10
        with Session(moteur) as s:
            assert len(s.exec(select(AuditLog)).all()) == 5
    finally:
        reprise.set()
        exp.arreter()


# C11
def test_c11_rotation_certificat_client_par_redemarrage(tmp_path, monkeypatch):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1], mtls=True)
        exp1 = siem.ExpediteurSiem(siem.charger_config())
        exp1.demarrer()
        try:
            _lancer_envoi(moteur, exp1, 1, "avant_rotation")
            assert _attendre(lambda: _curseur(moteur) == "1", 4.0)
        finally:
            exp1.arreter()
        _poser_env(monkeypatch, srv.port, ca=pki["ca"],
                   cert=pki["client_nouveau"][0], cle=pki["client_nouveau"][1], mtls=True)
        exp2 = siem.ExpediteurSiem(siem.charger_config())
        exp2.demarrer()
        try:
            _lancer_envoi(moteur, exp2, 2, "apres_rotation")
            assert _attendre(lambda: _curseur(moteur) == "2", 4.0)
        finally:
            exp2.arreter()
        assert _attendre(lambda: len(srv.recus) == 2, 3.0)
        cn = [pair[1] for pair in srv.pairs]
        assert "ZZ-TEST-CLIENT" in cn and "ZZ-TEST-CLIENT-NOUVEAU" in cn
        seqs = [int(re.search(r'seq="(\d+)"', t).group(1)) for t in srv.recus]
        assert seqs == [1, 2]
    finally:
        srv.arreter()


# C12
def test_c12_revocation_client_refusee_par_serveur(tmp_path, monkeypatch, caplog):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"],
                   cert=pki["client_autre_ca"][0], cle=pki["client_autre_ca"][1], mtls=True)
        exp = siem.ExpediteurSiem(siem.charger_config())
        exp.demarrer()
        try:
            with caplog.at_level(logging.WARNING, logger="kikan.siem"):
                _lancer_envoi(moteur, exp, 1, "client_revoque")
                _verifier_echec(moteur, exp, caplog, "certificat_refuse")
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C16
def test_c16_debit_mesurable_avec_fenetre_dediee(tmp_path, monkeypatch):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
                   mtls=True, timeout=3)
        cfg = siem.charger_config()
        assert cfg.fenetre_alerte_ms == 50
        exp = siem.ExpediteurSiem(cfg)
        exp.demarrer()
        try:
            for seq in range(1, 21):
                _lancer_envoi(moteur, exp, seq, f"debit_{seq}")
            t0 = time.monotonic()
            assert _attendre(lambda: _curseur(moteur) == "20", 4.0)
            ecoule = time.monotonic() - t0
            assert ecoule < 4.0, ecoule
            assert _attendre(lambda: exp.etat()["envoyes"] == 20)  # compteur note apres le curseur
            assert exp.etat()["envoyes"] == 20 and exp.etat()["echecs"] == 0
            assert 20.0 / ecoule >= 5.0
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C16b
def test_c16b_fenetre_alerte_hors_defaut_est_prise_en_compte(tmp_path, monkeypatch):
    pki = _generer_pki(tmp_path)
    moteur = _moteur_siem(tmp_path)
    monkeypatch.setattr(siem, "_moteur_db", lambda: moteur)
    srv = _ServeurTls(pki["serveur"][0], pki["serveur"][1], client_ca=pki["ca"])
    try:
        _poser_env(monkeypatch, srv.port, ca=pki["ca"], cert=pki["client"][0], cle=pki["client"][1],
                   mtls=True, fenetre=300, timeout=2)
        cfg = siem.charger_config()
        assert cfg.fenetre_alerte_ms == 300
        exp = siem.ExpediteurSiem(cfg)
        exp.demarrer()
        try:
            t0 = time.monotonic()
            _lancer_envoi(moteur, exp, 1, "fenetre_hors_defaut")
            assert _attendre(lambda: exp.etat()["envoyes"] >= 1, 3.0)
            ecoule = time.monotonic() - t0
            assert 0.2 <= ecoule < 2.0, ecoule
            assert _attendre(lambda: _curseur(moteur) == "1", 2.0)
        finally:
            exp.arreter()
    finally:
        srv.arreter()


# C17
def test_c17_certificats_d_essai_zz_test_ephemeres(tmp_path):
    pki = _generer_pki(tmp_path)
    dossier = Path(pki["dossier"])
    assert dossier.parent == tmp_path
    assert dossier.is_dir()
    for nom, sujet in pki["sujets"].items():
        assert "ZZ-TEST" in sujet, (nom, sujet)
    assert Path(pki["ca"]).is_file() and Path(pki["autre_ca"]).is_file()
    for nom in ("client", "client_nouveau", "client_expire", "client_futur"):
        cert, cle = pki[nom]
        assert Path(cert).is_file() and Path(cle).is_file()
    for nom in ("serveur", "serveur_autre_ca", "serveur_mauvais_san", "serveur_expire"):
        cert, cle = pki[nom]
        assert Path(cert).is_file() and Path(cle).is_file()


def test_config_siem_repr_masque_chemins_certificat_et_cle(monkeypatch):
    cert = "/run/secrets/ZZ-TEST-client-cert.pem"
    cle = "/run/secrets/ZZ-TEST-client-key.key"
    cfg = siem.ConfigSiem(actif=True, hote="127.0.0.1", cert_client=cert, cle_client=cle)
    texte = repr(cfg)
    assert cert not in texte and cle not in texte
    assert "cert_client" not in texte and "cle_client" not in texte
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true")
    monkeypatch.setenv("KIKAN_SIEM_HOTE", "127.0.0.1")
    monkeypatch.setenv("KIKAN_SIEM_PROTOCOLE", "tcp")
    monkeypatch.setenv("KIKAN_SIEM_CERT_CLIENT", cert)
    monkeypatch.setenv("KIKAN_SIEM_CLE_CLIENT", cle)
    texte_env = repr(siem.charger_config())
    assert cert not in texte_env and cle not in texte_env
    assert "cert_client" not in texte_env and "cle_client" not in texte_env


def test_compose_garde_export_siem_desactive_sans_secret_client_obligatoire():
    chemin = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    if not chemin.is_file():
        pytest.skip("docker-compose.yml hors du conteneur backend")
    compose = chemin.read_text(encoding="utf-8")
    assert "KIKAN_SIEM_ACTIF: ${KIKAN_SIEM_ACTIF:-false}" in compose
    assert "KIKAN_SIEM_CERT_CLIENT: ${KIKAN_SIEM_CERT_CLIENT:-}" in compose
    assert "KIKAN_SIEM_CLE_CLIENT: ${KIKAN_SIEM_CLE_CLIENT:-}" in compose
    assert "KIKAN_SIEM_ALERTE_RETARD_SEC: ${KIKAN_SIEM_ALERTE_RETARD_SEC:-900}" in compose
    assert "kikan-siem-client" not in compose
    assert "kikan_siem_client" not in compose
    env_exemple = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
    assert "KIKAN_SIEM_ALERTE_RETARD_SEC=900" in env_exemple


def test_c14_categorie_erreur_tls_conservee_dans_etat(tmp_path, monkeypatch):
    pki = _generer_pki(tmp_path)
    absent = tmp_path / "ZZ-TEST-absent"
    _poser_env(monkeypatch, 6514, ca=pki["ca"], cert=f"{absent}.pem", cle=f"{absent}.key", mtls=True)
    cfg = siem.charger_config()
    assert cfg.actif is False
    assert cfg.categorie_erreur == "certificat_absent"
    exp = siem.ExpediteurSiem(cfg)
    assert exp.etat()["categorie_erreur"] == "certificat_absent"
    assert f"{absent}.pem" not in repr(exp.etat())
    _poser_env(monkeypatch, 6514, ca=pki["ca"], cert=pki["client"][0], cle=pki["client_autre_cle"], mtls=True)
    cfg2 = siem.charger_config()
    assert cfg2.actif is False
    assert cfg2.categorie_erreur == "cle_non_appariee"
    exp2 = siem.ExpediteurSiem(cfg2)
    assert exp2.etat()["categorie_erreur"] == "cle_non_appariee"
    assert pki["client_autre_cle"] not in repr(exp2.etat())
