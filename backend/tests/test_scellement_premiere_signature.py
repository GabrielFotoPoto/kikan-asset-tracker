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

"""Premieres signatures simultanees sur une instance neuve : le certificat de scellement est cree une seule fois, publie entier,
et un certificat deja present n'est jamais remplace."""
from __future__ import annotations

import io
import os
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa

from aide_scellement import preparer_secrets

from app import signing

SIGNATURES = 8
ESSAIS = 10


@pytest.fixture(scope="module")
def cle_privee():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def instance(tmp_path, monkeypatch, cle_privee):
    """Instance neuve : secret present, dossier des certificats vide."""
    cle, phrase = preparer_secrets(tmp_path / "secrets", cle_privee)
    certs = tmp_path / "certs"
    monkeypatch.setattr(signing, "CERT_DIR", str(certs))
    monkeypatch.setattr(signing, "KEY_PATH", str(cle))
    monkeypatch.setattr(signing, "KEY_PASSPHRASE_FILE", str(phrase))
    monkeypatch.setattr(signing, "CERT_PATH", str(certs / "kikan-cert.pem"))
    monkeypatch.setattr(signing, "CHAIN_PATH", str(certs / "kikan-chain.pem"))
    monkeypatch.setattr(signing, "TSA_URL", None)
    return certs


def _pdf():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    page = canvas.Canvas(buf)
    page.drawString(72, 720, "Document fictif ZZ")
    page.save()
    return buf.getvalue()


def _certificat_embarque(pdf):
    from pyhanko.pdf_utils.reader import PdfFileReader
    return PdfFileReader(io.BytesIO(pdf)).embedded_signatures[0].signer_cert.sha256


def _signer_en_meme_temps(nombre):
    depart = threading.Barrier(nombre)
    pdfs, erreurs = [], []
    document = _pdf()

    def signer():
        depart.wait()
        try:
            pdfs.append(signing.seal_pdf(document, reason="Test ZZ"))
        except signing.ErreurCleScellement as exc:
            erreurs.append(exc)

    fils = [threading.Thread(target=signer) for _ in range(nombre)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    return pdfs, erreurs


def test_huit_signatures_simultanees_dix_essais_sur_dix(instance):
    for essai in range(ESSAIS):
        pdfs, erreurs = _signer_en_meme_temps(SIGNATURES)
        assert (len(pdfs), erreurs) == (SIGNATURES, []), f"essai {essai}"
        assert len({_certificat_embarque(p) for p in pdfs}) == 1, f"essai {essai} : plusieurs certificats"
        assert os.listdir(instance) == ["kikan-cert.pem"], "fichier temporaire oublie"
        os.unlink(signing.CERT_PATH)


def test_certificat_pas_visible_avant_d_etre_entier(instance, monkeypatch):
    """Un lecteur qui arrive pendant l'ecriture ne voit rien : jamais un fichier vide ou tronque."""
    vus = []
    reel = os.fsync

    def observer(descripteur):
        vus.append(os.path.exists(signing.CERT_PATH))
        reel(descripteur)

    monkeypatch.setattr(os, "fsync", observer)
    signing.ensure_self_signed_cert()
    assert vus == [False] and os.path.exists(signing.CERT_PATH)


def test_certificat_present_jamais_remplace(instance, cle_privee):
    signing.ensure_self_signed_cert()
    avant = open(signing.CERT_PATH, "rb").read()
    signing._ecrire_certificat_auto_signe(cle_privee, org="ZZ-TEST second")   # le perdant d'une course
    signing.ensure_self_signed_cert()
    signing.seal_pdf(_pdf(), reason="Test ZZ")
    assert open(signing.CERT_PATH, "rb").read() == avant
    assert os.listdir(instance) == ["kikan-cert.pem"]


@pytest.mark.parametrize("contenu", [b"", b"-----BEGIN CERTIFICATE-----\ntronque"])
def test_certificat_illisible_refuse_sans_etre_remplace(instance, contenu):
    instance.mkdir()
    (instance / "kikan-cert.pem").write_bytes(contenu)
    with pytest.raises(signing.ErreurCleScellement):
        signing.seal_pdf(_pdf(), reason="Test ZZ")
    assert (instance / "kikan-cert.pem").read_bytes() == contenu


@pytest.mark.skipif(os.name == "nt", reason="droits POSIX")
def test_certificat_lisible_par_les_autres_services(instance):
    signing.ensure_self_signed_cert()
    assert os.stat(signing.CERT_PATH).st_mode & 0o777 == 0o644


def test_ecriture_impossible_refus_explicite_sans_reste(instance, monkeypatch):
    def refuser(*_):
        raise PermissionError("ZZ")

    monkeypatch.setattr(os, "link", refuser)
    with pytest.raises(signing.ErreurCleScellement):
        signing.ensure_self_signed_cert()
    assert os.listdir(instance) == []


def _certificat_d_une_autre_cle():
    """PEM d'un certificat etranger a la cle du secret."""
    certificat_en_place = signing.CERT_PATH
    signing.CERT_PATH = certificat_en_place + ".autre"
    try:
        signing._ecrire_certificat_auto_signe(rsa.generate_private_key(public_exponent=65537, key_size=2048), org="ZZ autre")
        with open(signing.CERT_PATH, "rb") as f:
            return f.read()
    finally:
        os.unlink(signing.CERT_PATH)
        signing.CERT_PATH = certificat_en_place


def test_fichier_remplace_apres_la_verification_le_certificat_etranger_ne_signe_jamais(instance, monkeypatch):
    signing.ensure_self_signed_cert()
    verifie = x509.load_pem_x509_certificate((instance / "kikan-cert.pem").read_bytes()).fingerprint(hashes.SHA256())
    etranger = _certificat_d_une_autre_cle()
    reel = signing.etat_chaine  # appele entre la verification et la construction du signataire

    def remplacer_puis_lire_la_chaine():
        (instance / "kikan-cert.pem").write_bytes(etranger)
        return reel()

    monkeypatch.setattr(signing, "etat_chaine", remplacer_puis_lire_la_chaine)
    assert _certificat_embarque(signing.seal_pdf(_pdf(), reason="Test ZZ")) == verifie


def test_fichier_a_plusieurs_certificats_toujours_refuse(instance):
    signing.ensure_self_signed_cert()
    chemin = instance / "kikan-cert.pem"
    chemin.write_bytes(chemin.read_bytes() + _certificat_d_une_autre_cle())
    with pytest.raises(signing.ErreurCleScellement, match=signing.MESSAGE_SCELLEMENT_INDISPONIBLE):
        signing.seal_pdf(_pdf(), reason="Test ZZ")
