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
"""Horodatage RFC 3161 (app/horodatage.py, signing.seal_pdf) : garde reseau, repli propre, etat, essai a la demande.

Autorite fictive : serveur HTTP local (127.0.0.1, port ephemere) qui fabrique de vrais jetons RFC 3161 avec le client factice de
pyHanko. Aucune requete vers l'exterieur ; noms fictifs en .test.
"""
import asyncio
import datetime
import hashlib
import io
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from asn1crypto import keys as asn1_keys, tsp, x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pyhanko.sign.timestamps.dummy_client import DummyTimeStamper

from app import horodatage, netguard, signing


@pytest.fixture(scope="module")
def jeton_factory():
    """Fabrique de jetons : certificat d'autorite fictif (usage horodatage) et client factice de pyHanko."""
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Autorite de temps fictive ZZ")])
    debut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    cert = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(cle.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(debut).not_valid_after(debut + datetime.timedelta(days=30))
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]), critical=True)
            .sign(cle, hashes.SHA256()))
    return DummyTimeStamper(
        asn1_x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER)),
        asn1_keys.PrivateKeyInfo.load(cle.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption())))


class FausseAutorite:
    """Serveur d'horodatage local ; `mode` choisit la reponse : ok, erreur500, type, brut, refus, lent, gros, redirection."""

    def __init__(self, fabrique, mode="ok", redirection=None):
        self.mode, self.recus, self.redirection = mode, [], redirection
        parent = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return None

            def do_POST(self):
                corps = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                parent.recus.append(corps)
                try:
                    parent._repondre(self, corps, fabrique)
                except OSError:
                    pass  # le client a abandonne (delai depasse) : sans importance pour le test

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self.serveur.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/tsa"
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()

    def _envoyer(self, h, statut, type_, corps, entetes=()):
        h.send_response(statut)
        h.send_header("Content-Type", type_)
        h.send_header("Content-Length", str(len(corps)))
        for nom, valeur in entetes:
            h.send_header(nom, valeur)
        h.end_headers()
        h.wfile.write(corps)

    def _repondre(self, h, corps, fabrique):
        reponse_type = "application/timestamp-reply"
        if self.mode == "erreur500":
            return self._envoyer(h, 500, "text/plain", b"panne")
        if self.mode == "redirection":
            return self._envoyer(h, 302, "text/plain", b"", [("Location", self.redirection)])
        if self.mode == "type":
            return self._envoyer(h, 200, "text/html", b"<html>portail captif</html>")
        if self.mode == "brut":
            return self._envoyer(h, 200, reponse_type, b"pas-un-jeton")
        if self.mode == "gros":
            return self._envoyer(h, 200, reponse_type, b"\x00" * (horodatage.REPONSE_MAX_OCTETS + 10))
        if self.mode == "refus":
            return self._envoyer(h, 200, reponse_type, bytes.fromhex("3005300302010" + "2"))  # TimeStampResp : status rejection (2)
        if self.mode == "lent":
            time.sleep(3)
        requete = tsp.TimeStampReq.load(corps)
        self._envoyer(h, 200, reponse_type, asyncio.run(fabrique.async_request_tsa_response(requete)).dump())

    def fermer(self):
        self.serveur.shutdown()
        self.serveur.server_close()


@pytest.fixture
def autorite(jeton_factory):
    creees = []

    def creer(mode="ok", redirection=None):
        a = FausseAutorite(jeton_factory, mode, redirection)
        creees.append(a)
        return a
    yield creer
    for a in creees:
        a.fermer()


@pytest.fixture(autouse=True)
def etat_propre(monkeypatch, tmp_path):
    monkeypatch.delenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", raising=False)
    dossier = tmp_path / "certs"
    for nom, fichier in (("CERT_DIR", ""), ("KEY_PATH", "kikan-key.pem"), ("CERT_PATH", "kikan-cert.pem"),
                         ("CHAIN_PATH", "kikan-chain.pem")):
        monkeypatch.setattr(signing, nom, str(dossier / fichier) if fichier else str(dossier))
    monkeypatch.setattr(signing, "TSA_URL", None)
    monkeypatch.setattr(signing, "_dernier_etat_journalise", None)
    horodatage.reinitialiser()
    yield
    horodatage.reinitialiser()


def pdf_minimal():
    from reportlab.pdfgen import canvas
    tampon = io.BytesIO()
    page = canvas.Canvas(tampon)
    page.drawString(72, 720, "Document fictif ZZ")
    page.save()
    return tampon.getvalue()


def horodatage_attache(pdf) -> bool:
    from pyhanko.pdf_utils.reader import PdfFileReader
    signature = PdfFileReader(io.BytesIO(pdf)).embedded_signatures[0]
    attributs = signature.signed_data["signer_infos"][0]["unsigned_attrs"].native or []
    return any(a["type"] == "signature_time_stamp_token" for a in attributs)


# --- adresse de l'autorite ---

@pytest.mark.parametrize("url", ["https://tsa.exemple.test/tsr", "http://tsa.exemple.test:8080/x", "http://127.0.0.1:3180/",
                                 "https://[2001:db8::1]/tsr"])
def test_adresses_acceptees(url):
    assert horodatage.probleme_url(url) is None


@pytest.mark.parametrize("url", ["", "   ", "ftp://tsa.exemple.test/", "file:///etc/passwd", "tsa.exemple.test", "//tsa.test/x",
                                 "https://utilisateur:secret@tsa.exemple.test/", "https://tsa.exemple.test:99999/",
                                 "https://tsa.exemple.test:abc/", "https://tsa .exemple.test/", "https://",
                                 "https://tsa.exemple.test/\nHost: autre", "https://tsa.exemple.test/" + "a" * 3000])
def test_adresses_refusees(url):
    assert horodatage.probleme_url(url) == horodatage.MOTIF_ADRESSE_INVALIDE


# --- desactive par defaut ---

def test_sans_adresse_rien_ne_part_et_etat_desactive(monkeypatch):
    def interdit(*args, **kwargs):
        raise AssertionError("trafic reseau alors que l'horodatage est desactive")
    monkeypatch.setattr(horodatage, "AutoriteTemps", interdit)
    monkeypatch.setattr(netguard, "resoudre_cible", interdit)
    for url in (None, "", "  "):
        monkeypatch.setattr(signing, "TSA_URL", url)
        assert horodatage.etat(url)["statut"] == "desactive"
        pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
        assert not horodatage_attache(pdf)
    assert horodatage.etat(None)["scelles_sans_horodatage"] == 0


# --- scellement avec autorite ---

def test_scellement_horodate_et_etat_ok(autorite, monkeypatch):
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert horodatage.etat(a.url)["statut"] == "non_verifie"
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert horodatage_attache(pdf)
    etat = horodatage.etat(a.url)
    assert etat["statut"] == "ok" and etat["scelles_sans_horodatage"] == 0 and etat["motif"] is None
    assert etat["derniere_tentative"].endswith("+00:00")


def test_requete_ne_porte_qu_une_empreinte_sha256(autorite, monkeypatch):
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    pdf = pdf_minimal()
    signing.seal_pdf(pdf, reason="Test ZZ")
    requete = tsp.TimeStampReq.load(a.recus[-1])
    imprint = requete["message_imprint"]
    assert imprint["hash_algorithm"]["algorithm"].native == "sha256" and len(imprint["hashed_message"].native) == 32
    assert all(b"Document fictif ZZ" not in corps and pdf[:200] not in corps for corps in a.recus)


def test_une_seule_requete_par_scellement_apres_la_premiere(autorite, monkeypatch):
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    avant = len(a.recus)
    signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert len(a.recus) - avant == 1


@pytest.mark.parametrize("mode,motif", [
    ("erreur500", horodatage.MOTIF_ERREUR_AUTORITE),
    ("type", horodatage.MOTIF_REPONSE_INVALIDE),
    ("brut", horodatage.MOTIF_REPONSE_INVALIDE),
    ("gros", horodatage.MOTIF_REPONSE_INVALIDE),
    ("refus", horodatage.MOTIF_REPONSE_INVALIDE),
])
def test_repli_pdf_scelle_sans_horodatage_et_motif_neutre(autorite, monkeypatch, mode, motif):
    a = autorite(mode)
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert pdf.startswith(b"%PDF") and not horodatage_attache(pdf)
    etat = horodatage.etat(a.url)
    assert etat["statut"] == "repli" and etat["motif"] == motif and etat["scelles_sans_horodatage"] == 1
    assert str(a.port) not in json.dumps(etat) and "127.0.0.1" not in json.dumps(etat)


def test_autorite_eteinte_repli(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]            # port libre : rien n'ecoute
    url = f"http://127.0.0.1:{port}/tsa"
    monkeypatch.setattr(signing, "TSA_URL", url)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert not horodatage_attache(pdf)
    assert horodatage.etat(url)["motif"] == horodatage.MOTIF_INJOIGNABLE


def test_autorite_lente_delai_et_repli(autorite, monkeypatch):
    monkeypatch.setattr(horodatage, "TIMEOUT_SEC", 1)
    a = autorite("lent")
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    debut = time.monotonic()
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert time.monotonic() - debut < 2.9 and not horodatage_attache(pdf)
    assert horodatage.etat(a.url)["motif"] == horodatage.MOTIF_DELAI


def test_pause_apres_echec_puis_nouvel_essai(autorite, monkeypatch):
    a = autorite("erreur500")
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    contactee = len(a.recus)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert len(a.recus) == contactee                      # pause : l'autorite n'est pas recontactee
    assert pdf.startswith(b"%PDF") and horodatage.etat(a.url)["scelles_sans_horodatage"] == 2
    monkeypatch.setattr(horodatage, "_pause_jusqua", 0.0)
    a.mode = "ok"
    assert horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["statut"] == "ok"


def test_adresse_invalide_scelle_sans_horodatage_ni_requete(monkeypatch):
    monkeypatch.setattr(signing, "TSA_URL", "ftp://tsa.exemple.test/")
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert not horodatage_attache(pdf)
    etat = horodatage.etat("ftp://tsa.exemple.test/")
    assert etat["statut"] == "invalide" and etat["scelles_sans_horodatage"] == 1


def test_erreur_de_scellement_n_est_pas_masquee_par_le_repli(autorite, monkeypatch):
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    monkeypatch.setattr(signing, "KEY_PATH", "/inexistant/cle.pem")
    with pytest.raises(Exception):
        signing.seal_pdf(pdf_minimal(), reason="Test ZZ")


# --- garde reseau (netguard) ---

def test_redirection_non_suivie(autorite, monkeypatch):
    cible = autorite()
    a = autorite("redirection", redirection=cible.url)
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert not horodatage_attache(pdf) and cible.recus == []
    assert horodatage.etat(a.url)["motif"] == horodatage.MOTIF_ERREUR_AUTORITE


@pytest.mark.parametrize("url", ["http://169.254.169.254/latest/", "http://224.0.0.1/x", "http://100.100.100.200/x"])
def test_adresses_toujours_interdites_refusees(monkeypatch, url):
    monkeypatch.setattr(signing, "TSA_URL", url)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert not horodatage_attache(pdf)
    assert horodatage.etat(url)["motif"] == horodatage.MOTIF_ADRESSE_REFUSEE


def test_nom_qui_pointe_vers_une_adresse_interdite_refuse(monkeypatch):
    def faux_dns(hote, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]
    monkeypatch.setattr(netguard.socket, "getaddrinfo", faux_dns)
    url = "http://tsa.exemple.test/tsr"
    etat = horodatage.essayer(url)
    assert etat["statut"] == "repli" and etat["motif"] == horodatage.MOTIF_ADRESSE_REFUSEE


def test_reseau_prive_refuse_puis_autorise(autorite, monkeypatch):
    a = autorite()
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "refuser")
    etat = horodatage.essayer(a.url)
    assert etat["motif"] == horodatage.MOTIF_ADRESSE_REFUSEE and a.recus == []
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    assert horodatage.essayer(a.url)["statut"] == "ok"


def test_pas_de_proxy_d_environnement(autorite, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    assert horodatage.essayer(autorite().url)["statut"] == "ok"


# --- essai a la demande ---

def test_essai_ok_met_a_jour_l_etat(autorite):
    a = autorite()
    etat = horodatage.essayer(a.url)
    assert etat["statut"] == "ok" and len(a.recus) == 1
    assert len(tsp.TimeStampReq.load(a.recus[0])["message_imprint"]["hashed_message"].native) == 32


def test_essai_echec_repli_sans_exception(autorite):
    etat = horodatage.essayer(autorite("erreur500").url)
    assert etat["statut"] == "repli" and etat["motif"] == horodatage.MOTIF_ERREUR_AUTORITE


def test_essai_reussi_leve_la_pause(autorite, monkeypatch):
    a = autorite("erreur500")
    horodatage.essayer(a.url)
    assert horodatage.pour_scellement(a.url) is None      # pause en cours
    a.mode = "ok"
    horodatage.essayer(a.url)
    assert horodatage.pour_scellement(a.url) is not None


def test_essai_adresse_invalide_sans_reseau():
    etat = horodatage.essayer("gopher://x")
    assert etat["statut"] == "invalide"


def test_journal_sans_adresse_ni_secret(autorite, caplog):
    import logging
    a = autorite("erreur500")
    with caplog.at_level(logging.INFO, logger="kikan.horodatage"):
        horodatage.essayer(a.url)
    assert str(a.port) not in caplog.text and "127.0.0.1" not in caplog.text and "/tsa" not in caplog.text
    assert "PDF scelles sans horodatage" in caplog.text
