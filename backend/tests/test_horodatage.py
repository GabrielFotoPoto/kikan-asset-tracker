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
    fabrique = _fabrique_de_jetons(cert, cle)
    fabrique.pem = cert.public_bytes(serialization.Encoding.PEM)
    return fabrique


def _fabrique_de_jetons(cert, cle):
    return DummyTimeStamper(
        asn1_x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER)),
        asn1_keys.PrivateKeyInfo.load(cle.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption())))


@pytest.fixture(scope="module")
def jeton_factory_sans_usage_horodatage():
    """Autorite dont le certificat n'a PAS l'usage etendu horodatage : signature saine, certificat inapte (RFC 3161, 2.3)."""
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Pas une autorite de temps ZZ")])
    debut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    cert = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(cle.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(debut).not_valid_after(debut + datetime.timedelta(days=30))
            .sign(cle, hashes.SHA256()))
    return _fabrique_de_jetons(cert, cle)


def _autre_empreinte(requete):
    return _requete_avec(requete, "sha256", bytes([1]) * 32, requete["nonce"].native)


def _autre_algorithme(requete):
    return _requete_avec(requete, "sha512", bytes([2]) * 64, requete["nonce"].native)


def _requete_avec(requete, algorithme, empreinte, nonce):
    from asn1crypto import algos, cms
    return tsp.TimeStampReq({
        "version": 1, "cert_req": True, "nonce": cms.Integer(nonce),
        "message_imprint": tsp.MessageImprint({"hash_algorithm": algos.DigestAlgorithm({"algorithm": algorithme}),
                                               "hashed_message": empreinte})})


_REQUETES_ALTEREES = {"autre_empreinte": _autre_empreinte, "autre_algorithme": _autre_algorithme}


class FausseAutorite:
    """Serveur d'horodatage local ; `mode` choisit la reponse : ok, erreur500, type, brut, refus, lent, gros, redirection."""

    def __init__(self, fabrique, mode="ok", redirection=None, delai=0.0):
        self.mode, self.recus, self.redirection, self.delai = mode, [], redirection, delai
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
        time.sleep(self.delai)
        requete = tsp.TimeStampReq.load(corps)
        if self.mode in _REQUETES_ALTEREES:
            requete = _REQUETES_ALTEREES[self.mode](requete)
        jeton = asyncio.run(fabrique.async_request_tsa_response(requete)).dump()
        if self.mode == "signature_alteree":
            signature = tsp.TimeStampResp.load(jeton)["time_stamp_token"]["content"]["signer_infos"][0]["signature"].native
            jeton = jeton.replace(signature, signature[:-1] + bytes([signature[-1] ^ 1]), 1)
        if self.mode == "gros_apres_jeton":     # jeton valide suivi de remplissage : la reponse depasse la borne
            jeton += bytes(horodatage.REPONSE_MAX_OCTETS + 10)
        if self.mode == "fragmente":            # reponse valide livree en petits morceaux separes
            h.send_response(200)
            h.send_header("Content-Type", reponse_type)
            h.send_header("Content-Length", str(len(jeton)))
            h.end_headers()
            for debut in range(0, len(jeton), 40):
                h.wfile.write(jeton[debut:debut + 40])
                h.wfile.flush()
                time.sleep(0.01)
            return None
        self._envoyer(h, 200, reponse_type, jeton)

    def fermer(self):
        self.serveur.shutdown()
        self.serveur.server_close()


@pytest.fixture
def autorite(jeton_factory):
    creees = []

    def creer(mode="ok", redirection=None, delai=0.0, fabrique=None):
        a = FausseAutorite(fabrique or jeton_factory, mode, redirection, delai)
        creees.append(a)
        return a
    yield creer
    for a in creees:
        a.fermer()


@pytest.fixture(scope="module")
def secrets_scellement_module(tmp_path_factory):
    from aide_scellement import preparer_secrets
    dossier = tmp_path_factory.mktemp("secrets-scellement")
    cle, phrase = preparer_secrets(dossier)
    return cle.read_bytes(), phrase.read_bytes()


@pytest.fixture(autouse=True)
def etat_propre(monkeypatch, tmp_path, secrets_scellement_module):
    monkeypatch.delenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", raising=False)
    dossier = tmp_path / "certs"
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    cle, phrase = secrets / "kikan-sign-key.pem", secrets / "kikan-sign-key-passphrase"
    cle.write_bytes(secrets_scellement_module[0])
    phrase.write_bytes(secrets_scellement_module[1])
    monkeypatch.setattr(signing, "CERT_DIR", str(dossier))
    monkeypatch.setattr(signing, "KEY_PATH", str(cle))
    monkeypatch.setattr(signing, "KEY_PASSPHRASE_FILE", str(phrase))
    monkeypatch.setattr(signing, "CERT_PATH", str(dossier / "kikan-cert.pem"))
    monkeypatch.setattr(signing, "CHAIN_PATH", str(dossier / "kikan-chain.pem"))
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
    monkeypatch.setattr(horodatage, "_dernier_essai", 0.0)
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
    assert horodatage.demarrer_tentative(a.url) is None      # pause en cours
    a.mode = "ok"
    monkeypatch.setattr(horodatage, "_dernier_essai", 0.0)
    horodatage.essayer(a.url)
    assert horodatage.demarrer_tentative(a.url) is not None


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


# --- validation du jeton avant incorporation (RFC 3161, 2.2 et 2.3) ---

@pytest.mark.parametrize("mode", ["autre_empreinte", "autre_algorithme", "signature_alteree"])
def test_jeton_qui_ne_correspond_pas_ou_a_signature_alteree_est_rejete(autorite, monkeypatch, mode):
    a = autorite(mode)
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert pdf.startswith(b"%PDF") and not horodatage_attache(pdf)
    etat = horodatage.etat(a.url)
    assert etat["statut"] == "repli" and etat["motif"] == horodatage.MOTIF_JETON_INVALIDE


def test_certificat_sans_usage_horodatage_rejete(autorite, jeton_factory_sans_usage_horodatage, monkeypatch):
    a = autorite(fabrique=jeton_factory_sans_usage_horodatage)
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert not horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["motif"] == horodatage.MOTIF_JETON_INVALIDE


def test_essai_rejette_un_jeton_incorrect(autorite):
    etat = horodatage.essayer(autorite("autre_empreinte").url)
    assert etat["statut"] == "repli" and etat["motif"] == horodatage.MOTIF_JETON_INVALIDE


def test_jeton_valide_accepte_sans_ancre_de_confiance(autorite, monkeypatch):
    monkeypatch.delenv("KIKAN_TSA_CA_BUNDLE", raising=False)
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["statut"] == "ok"


def test_ancre_de_confiance_correspondante_accepte(autorite, jeton_factory, monkeypatch, tmp_path):
    ancres = tmp_path / "ancres.pem"
    ancres.write_bytes(jeton_factory.pem)
    monkeypatch.setenv("KIKAN_TSA_CA_BUNDLE", str(ancres))
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["statut"] == "ok"


def test_ancre_de_confiance_autre_rejette_le_jeton(autorite, monkeypatch, tmp_path):
    autre = tmp_path / "autre.pem"
    autre.write_bytes(_pem_autre_autorite())
    monkeypatch.setenv("KIKAN_TSA_CA_BUNDLE", str(autre))
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert not horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["motif"] == horodatage.MOTIF_JETON_INVALIDE


def test_ancres_illisibles_ferment_la_porte(autorite, monkeypatch, tmp_path):
    casse = tmp_path / "vide.pem"
    casse.write_bytes(b"pas un certificat")
    monkeypatch.setenv("KIKAN_TSA_CA_BUNDLE", str(casse))
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert not horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["motif"] == horodatage.MOTIF_ANCRES_ILLISIBLES


def _pem_autre_autorite():
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Autre autorite ZZ")])
    debut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    cert = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(cle.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(debut).not_valid_after(debut + datetime.timedelta(days=30))
            .sign(cle, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM)


# --- lecture complete de la reponse, echeance commune, budget total ---

def test_reponse_valide_fragmentee_acceptee(autorite, monkeypatch):
    a = autorite("fragmente")
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["statut"] == "ok"


def test_jeton_valide_suivi_d_un_corps_trop_gros_rejete(autorite, monkeypatch):
    a = autorite("gros_apres_jeton")
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert not horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))
    assert horodatage.etat(a.url)["motif"] == horodatage.MOTIF_REPONSE_INVALIDE


def test_resolution_lente_comprise_dans_l_echeance(monkeypatch):
    monkeypatch.setattr(horodatage, "TIMEOUT_SEC", 1)
    monkeypatch.setattr(horodatage.netguard, "probleme_hote", lambda hote: time.sleep(3) or None)
    debut = time.monotonic()
    etat = horodatage.essayer("http://tsa.exemple.test/tsr")
    assert time.monotonic() - debut < 2.5
    assert etat["statut"] == "repli" and etat["motif"] == horodatage.MOTIF_DELAI


def test_budget_total_borne_la_requete_de_dimensionnement_et_la_requete_reelle(autorite, monkeypatch):
    monkeypatch.setattr(horodatage, "TIMEOUT_SEC", 2)
    monkeypatch.setattr(horodatage, "BUDGET_TOTAL_SEC", 2.0)
    a = autorite(delai=1.4)               # chaque requete passe seule (1,4 s < 2 s), les deux ensemble depassent le budget
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    debut = time.monotonic()
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert time.monotonic() - debut < 3.3
    assert not horodatage_attache(pdf) and horodatage.etat(a.url)["motif"] == horodatage.MOTIF_DELAI


# --- TSTInfo signe : decodage strict, champs verifies dans le jeton, identifiant du certificat (RFC 3161, 2.4.2 ; RFC 5035) ---

class _AvecChampEnPlus:
    """TSTInfo DER valide dont la sequence signee porte un champ inconnu de plus (que asn1crypto charge sans protester)."""

    def __init__(self, info):
        self.info = info

    def dump(self):
        corps = self.info.dump() and self.info.contents + b"\x05\x00"
        taille = len(corps)
        entete = bytes([taille]) if taille < 0x80 else bytes([0x81, taille]) if taille < 0x100 else bytes([0x82, taille >> 8, taille & 0xFF])
        return b"\x30" + entete + corps


def _heure_brute(dt, forme):
    """genTime GeneralizedTime dont le TEXTE n'est pas celui de RFC 3161 2.4.2 (UTC avec Z), pour le meme instant."""
    from asn1crypto import core
    local = dt + datetime.timedelta(hours=1)
    texte = {"decalage": f"{local:%Y%m%d%H%M%S}+0100",
             "sans_suffixe": f"{dt:%Y%m%d%H%M%S}",
             "zero_final": f"{dt:%Y%m%d%H%M%S}.50Z"}[forme].encode()
    return core.GeneralizedTime.load(b"\x18" + bytes([len(texte)]) + texte)


class FabriqueAlteree(DummyTimeStamper):
    """Autorite fictive qui fabrique des jetons correctement signes mais dont le TSTInfo ou l'identifiant de certificat est defectueux."""

    def __init__(self, base, *, octets_en_trop=False, version=1, ecart_sec=0, numero=None, identifiant="v1", autre_cert=None,
                 champ_en_plus=False, heure=None):
        dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=ecart_sec)
        super().__init__(base.tsa_cert, base.tsa_key, fixed_dt=dt)
        self.octets_en_trop, self.version, self.numero = octets_en_trop, version, numero
        self.identifiant, self.autre_cert, self.champ_en_plus, self.heure = identifiant, autre_cert, champ_en_plus, heure

    def _build_tst_info(self, message_imprint, dt, req):
        info = super()._build_tst_info(message_imprint, dt, req)
        champs = {nom: info[nom] for nom in ("policy", "message_imprint", "serial_number", "gen_time", "tsa", "nonce")}
        champs["version"] = self.version
        if self.numero is not None:
            champs["serial_number"] = self.numero
        if self.heure:
            champs["gen_time"] = _heure_brute(dt, self.heure)
        info = tsp.TSTInfo(champs)
        if self.champ_en_plus:
            return _AvecChampEnPlus(info)
        if not self.octets_en_trop:
            return info

        class AvecOctetsEnTrop:
            def dump(self_interne):
                return info.dump() + b"\x00\x00"
        return AvecOctetsEnTrop()

    def _sign_tst_info(self, tst_info_data, md_algorithm, dt):
        from asn1crypto import cms, core
        from pyhanko.sign import general
        from pyhanko.sign.general import simple_cms_attribute
        signe = self.autre_cert or self.tsa_cert
        attributs = [simple_cms_attribute("content_type", "tst_info"),
                     simple_cms_attribute("signing_time", cms.Time({"utc_time": core.UTCTime(dt)}))]
        v1 = simple_cms_attribute("signing_certificate", general.as_signing_certificate(signe))
        v2 = simple_cms_attribute("signing_certificate_v2", general.as_signing_certificate_v2(signe))
        attributs += {"v1": [v1], "v2": [v2], "v1_v1": [v1, v1], "v1_v2": [v1, v2], "v2_v2": [v2, v2], None: []}[self.identifiant]
        attributs.append(simple_cms_attribute("message_digest", hashlib.sha256(tst_info_data).digest()))
        attrs = cms.CMSAttributes(attributs)
        cle = serialization.load_der_private_key(self.tsa_key.dump(), password=None)
        from cryptography.hazmat.primitives.asymmetric import padding
        return cle.sign(attrs.dump(), padding.PKCS1v15(), hashes.SHA256()), attrs


@pytest.fixture
def fabrique_alteree(jeton_factory):
    return lambda **options: FabriqueAlteree(jeton_factory, **options)


def _autre_certificat_asn1():
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Autre certificat ZZ")])
    debut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    cert = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(cle.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(debut).not_valid_after(debut + datetime.timedelta(days=30))
            .sign(cle, hashes.SHA256()))
    return asn1_x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER))


@pytest.mark.parametrize("options", [
    {"octets_en_trop": True},
    {"version": 2},
    {"ecart_sec": 3 * 86400},
    {"ecart_sec": -3 * 86400},
    {"numero": -5},
    {"identifiant": None},
    {"identifiant": "v1", "autre_cert": "autre"},
    {"identifiant": "v2", "autre_cert": "autre"},
    {"champ_en_plus": True},
    {"heure": "decalage"},
    {"heure": "sans_suffixe"},
    {"heure": "zero_final"},
    {"identifiant": "v1_v1"},
    {"identifiant": "v2_v2"},
    {"identifiant": "v1_v2"},
], ids=["octets_en_trop", "version_2", "date_future", "date_passee", "numero_negatif", "sans_identifiant_certificat",
        "identifiant_v1_autre_certificat", "identifiant_v2_autre_certificat", "champ_inconnu_dans_le_tstinfo",
        "heure_avec_decalage_au_lieu_de_Z", "heure_sans_suffixe_Z", "heure_a_zero_final", "deux_attributs_v1_identiques",
        "deux_attributs_v2", "attributs_v1_et_v2"])
def test_jeton_au_tstinfo_ou_a_l_identifiant_defectueux_rejete_et_repli(autorite, fabrique_alteree, monkeypatch, options):
    if options.get("autre_cert") == "autre":
        options = {**options, "autre_cert": _autre_certificat_asn1()}
    a = autorite(fabrique=fabrique_alteree(**options))
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert pdf.startswith(b"%PDF") and not horodatage_attache(pdf)
    etat = horodatage.etat(a.url)
    assert etat["statut"] == "repli" and etat["motif"] == horodatage.MOTIF_JETON_INVALIDE


def test_jeton_a_identifiant_de_certificat_v2_valide_accepte(autorite, fabrique_alteree, monkeypatch):
    a = autorite(fabrique=fabrique_alteree(identifiant="v2"))
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    assert horodatage_attache(signing.seal_pdf(pdf_minimal(), reason="Test ZZ"))


def test_nonce_du_tstinfo_signe_different_de_celui_envoye_rejete(jeton_factory):
    empreinte = hashlib.sha256(b"ZZ").digest()
    nonce, requete = jeton_factory.request_cms(empreinte, "sha256")
    jeton = asyncio.run(jeton_factory.async_request_tsa_response(requete))["time_stamp_token"]
    asyncio.run(horodatage._verifier_jeton(jeton, empreinte, "sha256", nonce))        # le bon nonce passe
    with pytest.raises(horodatage.EchecHorodatage):
        asyncio.run(horodatage._verifier_jeton(jeton, empreinte, "sha256", nonce + 1))
    with pytest.raises(horodatage.EchecHorodatage):
        asyncio.run(horodatage._verifier_jeton(jeton, empreinte, "sha256", None))        # un jeton sans nonce attendu n'est pas accepte


def _jeton_pour(jeton_factory):
    empreinte = hashlib.sha256(b"ZZ").digest()
    nonce, requete = jeton_factory.request_cms(empreinte, "sha256")
    return asyncio.run(jeton_factory.async_request_tsa_response(requete))["time_stamp_token"], empreinte, nonce


def test_lecture_des_ancres_et_attente_du_verrou_sous_l_echeance(jeton_factory, monkeypatch, tmp_path):
    jeton, empreinte, nonce = _jeton_pour(jeton_factory)
    fichier = tmp_path / "ancres.pem"
    fichier.write_bytes(jeton_factory.pem)
    monkeypatch.setenv("KIKAN_TSA_CA_BUNDLE", str(fichier))
    monkeypatch.setattr(horodatage, "BUDGET_TOTAL_SEC", 0.3)
    reelle = horodatage._charger_ancres
    monkeypatch.setattr(horodatage, "_charger_ancres", lambda chemin: time.sleep(1.5) or reelle(chemin))   # lecture lente du fichier

    def validation_sous_budget():
        with horodatage.budget():
            return asyncio.run(horodatage._verifier_jeton(jeton, empreinte, "sha256", nonce))
    debut = time.monotonic()
    with pytest.raises(horodatage.EchecHorodatage) as erreur:
        validation_sous_budget()
    assert erreur.value.motif == horodatage.MOTIF_DELAI and time.monotonic() - debut < 1.0

    horodatage.reinitialiser()
    monkeypatch.setattr(horodatage, "_charger_ancres", reelle)
    verrou_pris = threading.Event()
    liberer = threading.Event()

    def tenir_le_verrou():
        with horodatage._verrou_ancres:
            verrou_pris.set()
            liberer.wait(5)
    fil = threading.Thread(target=tenir_le_verrou)
    fil.start()
    verrou_pris.wait(2)
    debut = time.monotonic()
    try:
        with pytest.raises(horodatage.EchecHorodatage) as erreur:
            validation_sous_budget()                                   # l'attente du verrou des ancres est sous l'echeance
        assert erreur.value.motif == horodatage.MOTIF_DELAI and time.monotonic() - debut < 1.0
    finally:
        liberer.set()
        fil.join()


def test_traitement_synchrone_qui_depasse_l_echeance_est_rejete_a_la_fin(jeton_factory, monkeypatch):
    jeton, empreinte, nonce = _jeton_pour(jeton_factory)
    from pyhanko.sign.validation import generic_cms
    reelle = generic_cms.validate_tst_signed_data

    async def validation_lente(*args, **kwargs):
        time.sleep(0.6)                                                # calcul sans point d'attente : rien ne l'interrompt
        return await reelle(*args, **kwargs)
    monkeypatch.setattr(generic_cms, "validate_tst_signed_data", validation_lente)
    monkeypatch.setattr(horodatage, "BUDGET_TOTAL_SEC", 0.3)
    with horodatage.budget(), pytest.raises(horodatage.EchecHorodatage) as erreur:
        asyncio.run(horodatage._verifier_jeton(jeton, empreinte, "sha256", nonce))
    assert erreur.value.motif == horodatage.MOTIF_DELAI


def test_validation_hors_budget_refusee_sans_travail(jeton_factory):
    empreinte = hashlib.sha256(b"ZZ").digest()
    nonce, requete = jeton_factory.request_cms(empreinte, "sha256")
    jeton = asyncio.run(jeton_factory.async_request_tsa_response(requete))["time_stamp_token"]

    async def apres_echeance():
        horodatage._echeance.set(time.monotonic() - 1)
        await horodatage._verifier_jeton(jeton, empreinte, "sha256", nonce)
    with pytest.raises(horodatage.EchecHorodatage) as erreur:
        asyncio.run(apres_echeance())
    assert erreur.value.motif == horodatage.MOTIF_DELAI


def test_ancres_lues_une_fois_puis_rechargees_si_le_fichier_change(jeton_factory, monkeypatch, tmp_path):
    lectures = []
    reelle = horodatage._charger_ancres
    monkeypatch.setattr(horodatage, "_charger_ancres", lambda chemin: lectures.append(chemin) or reelle(chemin))
    fichier = tmp_path / "ancres.pem"
    fichier.write_bytes(jeton_factory.pem)
    monkeypatch.setenv("KIKAN_TSA_CA_BUNDLE", str(fichier))
    for _ in range(3):
        assert horodatage._ancres_de_confiance()
    assert len(lectures) == 1                                       # une seule lecture, pas une par jeton
    fichier.write_bytes(jeton_factory.pem + _pem_autre_autorite())
    assert len(horodatage._ancres_de_confiance()) == 2 and len(lectures) == 2   # fichier modifie : rechargement


# --- concurrence : pause, un seul essai a la fois, succes tardif ---

def test_un_seul_scellement_tente_l_autorite_quand_son_etat_est_inconnu(autorite):
    a = autorite()
    premiere = horodatage.demarrer_tentative(a.url)
    suivantes = [horodatage.demarrer_tentative(a.url) for _ in range(4)]
    assert premiere is not None and suivantes == [None] * 4
    assert horodatage.etat(a.url)["scelles_sans_horodatage"] == 4
    horodatage.terminer_tentative(premiere, True)
    assert horodatage.demarrer_tentative(a.url) is not None       # etat connu bon : les scellements simultanes passent


def test_un_succes_concurrent_ne_leve_pas_la_pause(autorite):
    a = autorite()
    assert horodatage.essayer(a.url)["statut"] == "ok"
    ancien, concurrent = horodatage.demarrer_tentative(a.url), horodatage.demarrer_tentative(a.url)
    assert ancien is not None and concurrent is not None
    horodatage.terminer_tentative(ancien, False)                  # l'echec pose la pause
    horodatage.terminer_tentative(concurrent, True)               # un succes parti AVANT l'echec ne l'efface pas
    assert horodatage.etat(a.url)["statut"] == "repli"
    assert horodatage.demarrer_tentative(a.url) is None


def test_les_essais_sont_espaces_et_ne_se_chevauchent_pas(autorite, monkeypatch):
    a = autorite()
    monkeypatch.setattr(horodatage, "_dernier_essai", 0.0)
    assert horodatage.essayer(a.url)["statut"] == "ok"
    with pytest.raises(horodatage.EssaiTropRapproche):
        horodatage.essayer(a.url)
    assert len(a.recus) == 1                                       # le second essai n'a rien envoye
    monkeypatch.setattr(horodatage, "_dernier_essai", 0.0)
    assert horodatage.essayer(a.url)["statut"] == "ok"


def test_essai_et_pause_scellements_independants(autorite, monkeypatch):
    a = autorite("erreur500")
    horodatage.essayer(a.url)
    assert horodatage.demarrer_tentative(a.url) is None            # pause posee par l'essai : les scellements l'evitent
    monkeypatch.setattr(horodatage, "_dernier_essai", 0.0)
    a.mode = "ok"
    assert horodatage.essayer(a.url)["statut"] == "ok"             # un essai reussi leve la pause (decision de l'informatique)
    assert horodatage.demarrer_tentative(a.url) is not None


def test_essai_commence_avant_un_echec_concurrent_ne_leve_pas_la_pause(autorite):
    a = autorite(delai=1.0)
    resultat = []
    fil = threading.Thread(target=lambda: resultat.append(horodatage.essayer(a.url)["statut"]))
    fil.start()
    time.sleep(0.3)                                                # l'essai est parti, la reponse n'est pas revenue
    scellement = horodatage.demarrer_tentative(a.url)
    horodatage.terminer_tentative(scellement, False)               # un echec concurrent pose la pause
    fil.join(timeout=10)
    assert resultat == ["repli"]                                   # l'essai a reussi mais n'efface pas ce qui est arrive depuis son depart
    assert horodatage.demarrer_tentative(a.url) is None


def test_deux_essais_simultanes_un_seul_part(autorite):
    a = autorite(delai=1.0)
    resultat = []
    fil = threading.Thread(target=lambda: resultat.append(horodatage.essayer(a.url)["statut"]))
    fil.start()
    time.sleep(0.3)
    with pytest.raises(horodatage.EssaiTropRapproche):
        horodatage.essayer(a.url)
    fil.join(timeout=10)
    assert resultat == ["ok"] and len(a.recus) == 1


# --- route de l'ecran : quota commun et audit ---

def test_route_essai_ecran_429_si_trop_rapproche_et_audit(autorite, monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.routers import parametres
    traces = []
    monkeypatch.setattr(parametres, "audit", lambda acteur, action, **kw: traces.append((action, kw.get("status"), kw.get("detail"))))
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    admin = SimpleNamespace(username="compte_fictif")
    assert parametres.essayer_horodatage(admin=admin)["statut"] == "ok"
    with pytest.raises(HTTPException) as erreur:
        parametres.essayer_horodatage(admin=admin)
    assert erreur.value.status_code == 429 and "127.0.0.1" not in str(erreur.value.detail)
    assert traces == [("horodatage_essai", 200, None)]          # le refus n'envoie rien et n'ecrit pas d'essai
    assert len(a.recus) == 1


# --- repli du scellement : une exception pendant le scellement avec autorite ne produit ni deux PDF ni etat incoherent ---

def test_exception_pendant_le_scellement_avec_autorite_un_seul_pdf_une_seule_signature(autorite, monkeypatch):
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign import signers
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)
    reelle, appels = signers.sign_pdf, []

    def sign_pdf_qui_echoue_avec_autorite(*args, **kwargs):
        appels.append(kwargs.get("timestamper") is not None)
        if kwargs.get("timestamper") is not None:
            raise RuntimeError("panne ZZ pendant le scellement")
        return reelle(*args, **kwargs)
    monkeypatch.setattr(signers, "sign_pdf", sign_pdf_qui_echoue_avec_autorite)
    pdf = signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert appels == [True, False]                                 # une tentative avec autorite, un seul repli sans
    assert len(PdfFileReader(io.BytesIO(pdf)).embedded_signatures) == 1 and not horodatage_attache(pdf)
    etat = horodatage.etat(a.url)
    assert etat["statut"] == "repli" and etat["scelles_sans_horodatage"] == 1
    assert horodatage._en_cours == 0                               # la place de la tentative est rendue
    assert horodatage.demarrer_tentative(a.url) is None            # la pause est posee


def test_si_le_scellement_seul_echoue_aussi_l_erreur_remonte_et_l_etat_reste_sain(autorite, monkeypatch):
    from pyhanko.sign import signers
    a = autorite()
    monkeypatch.setattr(signing, "TSA_URL", a.url)

    def toujours(*args, **kwargs):
        raise RuntimeError("panne ZZ")
    monkeypatch.setattr(signers, "sign_pdf", toujours)
    with pytest.raises(RuntimeError):
        signing.seal_pdf(pdf_minimal(), reason="Test ZZ")
    assert horodatage._en_cours == 0 and horodatage.etat(a.url)["statut"] == "non_verifie"
    assert horodatage.etat(a.url)["scelles_sans_horodatage"] == 0
