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

"""Tests unitaires de la chaine de certification du scellement (app/signing.py), sans base de donnees.

AC et certificats fictifs generes pendant le test (cles RSA jetables), dossier de certificats temporaire.
"""
import datetime
import io
import logging

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app import signing

MAINTENANT = datetime.datetime(2026, 11, 29, 12, 0, tzinfo=datetime.timezone.utc)
UN_JOUR = datetime.timedelta(days=1)


def _nom(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Organisation fictive ZZ")])


def _cle():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _certificat(sujet, cle, emetteur=None, cle_emetteur=None, ac=False, debut=None, fin=None):
    """Certificat fictif ; sans emetteur, il est auto-signe."""
    emetteur = emetteur or sujet
    cle_emetteur = cle_emetteur or cle
    usage = dict(digital_signature=not ac, content_commitment=not ac, key_encipherment=False, data_encipherment=False,
                 key_agreement=False, key_cert_sign=ac, crl_sign=ac, encipher_only=False, decipher_only=False)
    return (
        x509.CertificateBuilder()
        .subject_name(_nom(sujet))
        .issuer_name(_nom(emetteur))
        .public_key(cle.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(debut or MAINTENANT - 10 * UN_JOUR)
        .not_valid_after(fin or MAINTENANT + 365 * UN_JOUR)
        .add_extension(x509.BasicConstraints(ca=ac, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(**usage), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(cle.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cle_emetteur.public_key()), critical=False)
        .sign(cle_emetteur, hashes.SHA256())
    )


def _pem(*certificats):
    return b"".join(c.public_bytes(serialization.Encoding.PEM) for c in certificats)


@pytest.fixture(scope="module")
def pki():
    """Racine -> intermediaire -> certificat de scellement, plus une AC sans rapport."""
    cle_racine, cle_inter, cle_sceau, cle_autre = _cle(), _cle(), _cle(), _cle()
    racine = _certificat("AC Racine ZZ", cle_racine, ac=True)
    inter = _certificat("AC Intermediaire ZZ", cle_inter, "AC Racine ZZ", cle_racine, ac=True)
    sceau = _certificat("Kikan Seal ZZ", cle_sceau, "AC Intermediaire ZZ", cle_inter)
    autre = _certificat("AC Autre ZZ", cle_autre, ac=True)
    return {"racine": racine, "inter": inter, "sceau": sceau, "cle_sceau": cle_sceau, "autre": autre,
            "cle_racine": cle_racine, "cle_inter": cle_inter}


# --- analyser_chaine : fonction pure ---

def test_chaine_complete_valide(pki):
    etat = signing.analyser_chaine(pki["sceau"], _pem(pki["inter"], pki["racine"]), MAINTENANT)
    assert etat.etat == "valide" and etat.certificats == 2 and etat.message is None
    assert etat.emetteurs == (pki["inter"].subject.rfc4514_string(), pki["racine"].subject.rfc4514_string())


def test_ordre_des_certificats_indifferent(pki):
    etat = signing.analyser_chaine(pki["sceau"], _pem(pki["racine"], pki["inter"]), MAINTENANT)
    assert etat.etat == "valide" and etat.certificats == 2


def test_intermediaire_seul_accepte(pki):
    """La racine peut etre installee a part sur les postes : une chaine sans racine reste utile."""
    etat = signing.analyser_chaine(pki["sceau"], _pem(pki["inter"]), MAINTENANT)
    assert etat.etat == "valide" and etat.certificats == 1


def test_chaine_sans_l_ac_emettrice(pki):
    etat = signing.analyser_chaine(pki["sceau"], _pem(pki["racine"]), MAINTENANT)
    assert etat.etat == "invalide" and "AC Intermediaire ZZ" in etat.message


def test_chaine_d_une_autre_ac(pki):
    etat = signing.analyser_chaine(pki["sceau"], _pem(pki["autre"]), MAINTENANT)
    assert etat.etat == "invalide" and "ne contient pas" in etat.message


def test_certificat_en_trop(pki):
    etat = signing.analyser_chaine(pki["sceau"], _pem(pki["inter"], pki["racine"], pki["autre"]), MAINTENANT)
    assert etat.etat == "invalide" and etat.message.startswith("1 certificat(s)")


def test_ac_usurpee_meme_nom_autre_cle(pki):
    """Meme nom distingue que l'intermediaire, mais une autre cle : la signature ne se verifie pas."""
    fausse = _certificat("AC Intermediaire ZZ", _cle(), "AC Racine ZZ", pki["cle_racine"], ac=True)
    etat = signing.analyser_chaine(pki["sceau"], _pem(fausse, pki["racine"]), MAINTENANT)
    assert etat.etat == "invalide"


def test_ac_expiree(pki):
    expiree = _certificat("AC Intermediaire ZZ", pki["cle_inter"], "AC Racine ZZ", pki["cle_racine"], ac=True,
                          debut=MAINTENANT - 400 * UN_JOUR, fin=MAINTENANT - UN_JOUR)
    etat = signing.analyser_chaine(pki["sceau"], _pem(expiree, pki["racine"]), MAINTENANT)
    assert etat.etat == "invalide" and "p\u00e9riode de validit\u00e9" in etat.message


@pytest.mark.parametrize("contenu", [b"", b"ceci n'est pas un certificat", b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"])
def test_fichier_illisible(pki, contenu):
    etat = signing.analyser_chaine(pki["sceau"], contenu, MAINTENANT)
    assert etat.etat == "invalide" and "illisible" in etat.message


def test_cle_privee_refusee_sans_la_citer(pki):
    cle_pem = pki["cle_sceau"].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption())
    etat = signing.analyser_chaine(pki["sceau"], _pem(pki["inter"]) + cle_pem, MAINTENANT)
    assert etat.etat == "invalide" and "cl\u00e9 priv\u00e9e" in etat.message
    assert "BEGIN" not in etat.message and cle_pem.decode()[40:80] not in etat.message


def test_certificat_auto_signe_avec_chaine(pki):
    auto = _certificat("Kikan Seal", _cle())
    etat = signing.analyser_chaine(auto, _pem(pki["racine"]), MAINTENANT)
    assert etat.etat == "invalide" and "auto-sign\u00e9" in etat.message


# --- etat_chaine et seal_pdf : dossier de certificats temporaire ---

@pytest.fixture
def dossier(tmp_path, monkeypatch, pki):
    """Dossier de certificats fictif avec la cle et le certificat de scellement emis par l'intermediaire."""
    cle = tmp_path / "kikan-key.pem"
    cle.write_bytes(pki["cle_sceau"].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption()))
    (tmp_path / "kikan-cert.pem").write_bytes(_pem(pki["sceau"]))
    monkeypatch.setattr(signing, "CERT_DIR", str(tmp_path))
    monkeypatch.setattr(signing, "KEY_PATH", str(cle))
    monkeypatch.setattr(signing, "CERT_PATH", str(tmp_path / "kikan-cert.pem"))
    monkeypatch.setattr(signing, "CHAIN_PATH", str(tmp_path / "kikan-chain.pem"))
    monkeypatch.setattr(signing, "TSA_URL", None)
    monkeypatch.setattr(signing, "_dernier_etat_journalise", None)
    return tmp_path


def test_sans_fichier_de_chaine(dossier):
    assert signing.etat_chaine() == signing.CHAINE_ABSENTE


def test_chaine_qui_est_un_dossier(dossier):
    (dossier / "kikan-chain.pem").mkdir()
    etat = signing.etat_chaine()
    assert etat.etat == "invalide" and "illisible" in etat.message


def test_journal_une_fois_par_changement_sans_secret(dossier, pki, caplog):
    (dossier / "kikan-chain.pem").write_bytes(b"contenu-fictif-ZZ-pas-un-certificat")
    with caplog.at_level(logging.INFO, logger="kikan.signing"):
        signing.etat_chaine()
        signing.etat_chaine()
    avertissements = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(avertissements) == 1 and "ignoree" in avertissements[0].getMessage()
    assert "contenu-fictif-ZZ" not in caplog.text and "PRIVATE" not in caplog.text
    caplog.clear()
    (dossier / "kikan-chain.pem").write_bytes(_pem(pki["inter"], pki["racine"]))
    with caplog.at_level(logging.INFO, logger="kikan.signing"):
        assert signing.etat_chaine().etat == "valide"
    assert "chargee : 2 certificat(s)" in caplog.text


def _pdf_minimal():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    page = canvas.Canvas(buf)
    page.drawString(72, 720, "Document fictif ZZ")
    page.save()
    return buf.getvalue()


def _certificats_embarques(pdf):
    from pyhanko.pdf_utils.reader import PdfFileReader
    signature = PdfFileReader(io.BytesIO(pdf)).embedded_signatures[0]
    return {c.chosen.sha256 for c in signature.signed_data["certificates"]}


def _empreinte(certificat):
    return certificat.fingerprint(hashes.SHA256())


def test_pdf_scelle_embarque_la_chaine(dossier, pki):
    (dossier / "kikan-chain.pem").write_bytes(_pem(pki["inter"], pki["racine"]))
    embarques = _certificats_embarques(signing.seal_pdf(_pdf_minimal(), reason="Test ZZ"))
    assert embarques == {_empreinte(pki["sceau"]), _empreinte(pki["inter"]), _empreinte(pki["racine"])}


def test_pdf_scelle_sans_chaine_inchange(dossier, pki):
    embarques = _certificats_embarques(signing.seal_pdf(_pdf_minimal(), reason="Test ZZ"))
    assert embarques == {_empreinte(pki["sceau"])}


def test_chaine_invalide_ignoree_sans_bloquer(dossier, pki):
    (dossier / "kikan-chain.pem").write_bytes(_pem(pki["autre"]))
    embarques = _certificats_embarques(signing.seal_pdf(_pdf_minimal(), reason="Test ZZ"))
    assert embarques == {_empreinte(pki["sceau"])}
