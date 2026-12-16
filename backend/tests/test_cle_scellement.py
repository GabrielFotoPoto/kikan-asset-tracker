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

"""Cle de scellement chiffree en secret, refus explicites et migration (lot 1, criteres 1 a 3)."""
import builtins
import datetime
import io
import logging
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app import cle_scellement, signing

PHRASE = b"Phrase-de-test-ZZ-2026"
MESSAGE_SCELLEMENT = "Scellement indisponible : configuration du scellement invalide"


def _cle():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _certificat(cle, nom="Kikan Seal DEMO-001"):
    sujet = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nom),
                       x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Organisation fictive ZZ")])
    maintenant = datetime.datetime.now(datetime.timezone.utc)
    return (
        x509.CertificateBuilder()
        .subject_name(sujet)
        .issuer_name(sujet)
        .public_key(cle.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(maintenant - datetime.timedelta(days=1))
        .not_valid_after(maintenant + datetime.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(
            digital_signature=True, content_commitment=True, key_encipherment=False,
            data_encipherment=False, key_agreement=False, key_cert_sign=False,
            crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .sign(cle, hashes.SHA256())
    )


def _pem_cle(cle, chiffree=False, phrase=None):
    if chiffree:
        return cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.BestAvailableEncryption(phrase))
    return cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _pdf_demo():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    page = canvas.Canvas(buf)
    page.drawString(72, 720, "Document fictif DEMO-001")
    page.save()
    return buf.getvalue()


def _valider(pdf):
    from pyhanko.keys import load_cert_from_pemder
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    racine = load_cert_from_pemder(signing.CERT_PATH)
    signature = PdfFileReader(io.BytesIO(pdf)).embedded_signatures[0]
    return validate_pdf_signature(signature, ValidationContext(trust_roots=[racine], allow_fetching=False))


@pytest.fixture
def secrets_et_certs(tmp_path, monkeypatch):
    certs = tmp_path / "certs"
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    cle = _cle()
    cle_path = secrets / "kikan-sign-key.pem"
    cle_path.write_bytes(_pem_cle(cle, chiffree=True, phrase=PHRASE))
    os.chmod(cle_path, 0o400)
    phrase_path = secrets / "kikan-sign-key-passphrase"
    phrase_path.write_bytes(PHRASE + b"\n")
    os.chmod(phrase_path, 0o400)
    monkeypatch.setattr(signing, "CERT_DIR", str(certs))
    monkeypatch.setattr(signing, "KEY_PATH", str(cle_path))
    monkeypatch.setattr(signing, "KEY_PASSPHRASE_FILE", str(phrase_path))
    monkeypatch.setattr(signing, "CERT_PATH", str(certs / "kikan-cert.pem"))
    monkeypatch.setattr(signing, "CHAIN_PATH", str(certs / "kikan-chain.pem"))
    monkeypatch.setattr(signing, "TSA_URL", None)
    return {"certs": certs, "secrets": secrets, "key": cle_path, "passphrase": phrase_path,
            "key_bytes": cle_path.read_bytes(), "cert": _certificat(cle)}


def test_critere_1_cle_chiffree_en_secret_lecture_seule_scelle_demo_001_sans_cle_dans_certs(secrets_et_certs):
    scelle = signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001", name="DEMO-001")
    etat = _valider(scelle)
    assert etat.intact and etat.valid and etat.trusted
    from pypdf import PdfReader
    assert "DEMO-001" in PdfReader(io.BytesIO(scelle)).pages[0].extract_text()
    noms = sorted(p.name for p in secrets_et_certs["certs"].iterdir()) if secrets_et_certs["certs"].exists() else []
    assert noms == ["kikan-cert.pem"], noms
    assert not (secrets_et_certs["certs"] / "kikan-key.pem").exists()
    assert secrets_et_certs["key"].read_bytes() == secrets_et_certs["key_bytes"]
    assert not os.access(secrets_et_certs["key"], os.W_OK)
    assert not os.access(secrets_et_certs["passphrase"], os.W_OK)


def test_critere_2_phrase_fausse_refus_explicite_journalise_sans_secret_ni_regeneration(
        secrets_et_certs, monkeypatch, caplog):
    certificat = _certificat(_cle())
    cert_path = secrets_et_certs["certs"] / "kikan-cert.pem"
    secrets_et_certs["certs"].mkdir(parents=True, exist_ok=True)
    cert_path.write_bytes(certificat.public_bytes(serialization.Encoding.PEM))
    avant_cert = cert_path.read_bytes()
    fausse = b"Phrase-fausse-ZZ-2026"
    secrets_et_certs["passphrase"].chmod(0o600)
    secrets_et_certs["passphrase"].write_bytes(fausse + b"\n")
    with caplog.at_level(logging.ERROR, logger="kikan.signing"):
        with pytest.raises(signing.ErreurCleScellement) as err:
            signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001")
    message = str(err.value)
    assert message == MESSAGE_SCELLEMENT
    assert fausse.decode() not in message and "BEGIN" not in message
    assert fausse.decode() not in caplog.text and "BEGIN" not in caplog.text
    assert any("Scellement" in r.getMessage() for r in caplog.records)
    assert secrets_et_certs["key"].read_bytes() == secrets_et_certs["key_bytes"]
    assert not (secrets_et_certs["certs"] / "kikan-key.pem").exists()
    assert cert_path.read_bytes() == avant_cert


@pytest.mark.parametrize("manquant", ["phrase", "cle"])
def test_critere_2_fichier_secret_absent_refus_sans_creer_de_cle(secrets_et_certs, caplog, manquant):
    chemin = secrets_et_certs["passphrase"] if manquant == "phrase" else secrets_et_certs["key"]
    chemin.chmod(0o600)
    chemin.unlink()
    with caplog.at_level(logging.ERROR, logger="kikan.signing"):
        with pytest.raises(signing.ErreurCleScellement):
            signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001")
    assert not (secrets_et_certs["certs"] / "kikan-key.pem").exists()
    assert not (secrets_et_certs["certs"] / "kikan-cert.pem").exists()
    if manquant == "phrase":
        assert secrets_et_certs["key"].read_bytes() == secrets_et_certs["key_bytes"]
    assert "Scellement" in caplog.text


def test_critere_2_cle_en_clair_refusee_sans_regeneration_ni_repli(secrets_et_certs, caplog):
    secrets_et_certs["key"].chmod(0o600)
    secrets_et_certs["key"].write_bytes(_pem_cle(_cle(), chiffree=False))
    ecriture_avant = secrets_et_certs["key"].read_bytes()
    with caplog.at_level(logging.ERROR, logger="kikan.signing"):
        with pytest.raises(signing.ErreurCleScellement) as err:
            signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001")
    assert str(err.value) == MESSAGE_SCELLEMENT
    assert secrets_et_certs["key"].read_bytes() == ecriture_avant
    assert not (secrets_et_certs["certs"] / "kikan-key.pem").exists()
    assert not (secrets_et_certs["certs"] / "kikan-cert.pem").exists()
    assert "BEGIN" not in caplog.text


@pytest.mark.parametrize("cas", ["absent", "phrase_fausse", "cle_en_clair", "certificat_autre_cle"])
def test_critere_4_message_public_uniforme_et_detail_admin_sans_secret(secrets_et_certs, caplog, cas):
    if cas == "absent":
        secrets_et_certs["key"].chmod(0o600)
        secrets_et_certs["key"].unlink()
    elif cas == "phrase_fausse":
        secrets_et_certs["passphrase"].chmod(0o600)
        secrets_et_certs["passphrase"].write_bytes(b"Phrase-fausse-ZZ-2026\n")
    elif cas == "cle_en_clair":
        secrets_et_certs["key"].chmod(0o600)
        secrets_et_certs["key"].write_bytes(_pem_cle(_cle()))
    else:
        secrets_et_certs["certs"].mkdir(parents=True, exist_ok=True)
        (secrets_et_certs["certs"] / "kikan-cert.pem").write_bytes(
            _certificat(_cle()).public_bytes(serialization.Encoding.PEM))
    with caplog.at_level(logging.ERROR, logger="kikan.signing"):
        with pytest.raises(signing.ErreurCleScellement) as err:
            signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001")
    assert str(err.value) == MESSAGE_SCELLEMENT
    assert "Scellement refuse" in caplog.text
    assert "BEGIN" not in caplog.text and PHRASE.decode() not in caplog.text


def test_certificat_d_une_autre_cle_refuse_au_scellement_et_a_la_preparation(secrets_et_certs, caplog):
    certs = secrets_et_certs["certs"]
    certs.mkdir(parents=True, exist_ok=True)
    cert_path = certs / "kikan-cert.pem"
    cert_path.write_bytes(_certificat(_cle()).public_bytes(serialization.Encoding.PEM))
    avant_cert = cert_path.read_bytes()
    with caplog.at_level(logging.ERROR, logger="kikan.signing"):
        with pytest.raises(signing.ErreurCleScellement) as err:
            signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001")
    assert str(err.value) == MESSAGE_SCELLEMENT
    assert "certificat" in caplog.text.lower() and "BEGIN" not in caplog.text
    assert cert_path.read_bytes() == avant_cert
    assert not (certs / "kikan-key.pem").exists()
    assert secrets_et_certs["key"].read_bytes() == secrets_et_certs["key_bytes"]
    with pytest.raises(signing.ErreurCleScellement) as err2:
        signing.ensure_self_signed_cert()
    assert str(err2.value) == MESSAGE_SCELLEMENT
    assert cert_path.read_bytes() == avant_cert


def test_critere_3_migration_chiffre_la_meme_cle_sans_changer_le_certificat_puis_supprime_le_clair(tmp_path):
    cle = _cle()
    certificat = _certificat(cle)
    source = tmp_path / "certs" / "kikan-key.pem"
    source.parent.mkdir()
    source.write_bytes(_pem_cle(cle))
    os.chmod(source, 0o600)
    cert_path = tmp_path / "certs" / "kikan-cert.pem"
    cert_bytes = certificat.public_bytes(serialization.Encoding.PEM)
    cert_path.write_bytes(cert_bytes)
    phrase_path = tmp_path / "secrets" / "kikan-sign-key-passphrase"
    phrase_path.parent.mkdir()
    phrase_path.write_bytes(PHRASE + b"\n")
    destination = tmp_path / "secrets" / "kikan-sign-key.pem"
    cle_scellement.migrer_cle(source, destination, phrase_path, cert_path)
    assert source.exists(), "le clair reste en place jusqu'a la suppression explicite"
    assert cert_path.read_bytes() == cert_bytes
    contenu = destination.read_bytes()
    assert contenu.startswith(b"-----BEGIN " + b"ENCRYPTED PRIVATE KEY-----")
    if os.name == "posix":
        assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    relue = serialization.load_pem_private_key(contenu, password=PHRASE)
    assert relue.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) == \
        cle.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert PHRASE.decode() not in contenu.decode("latin-1")
    cle_scellement.supprimer_cle_en_clair(source, destination, phrase_path, cert_path)
    assert not source.exists()


def test_suppression_du_clair_refuse_si_la_cle_chiffree_ne_correspond_pas_et_conserve_le_clair(tmp_path):
    cle = _cle()
    source = tmp_path / "kikan-key.pem"
    source.write_bytes(_pem_cle(cle))
    autre = _cle()
    destination = tmp_path / "kikan-sign-key.pem"
    destination.write_bytes(_pem_cle(autre, chiffree=True, phrase=PHRASE))
    phrase_path = tmp_path / "phrase"
    phrase_path.write_bytes(PHRASE + b"\n")
    with pytest.raises(cle_scellement.ErreurMigration):
        cle_scellement.supprimer_cle_en_clair(source, destination, phrase_path)
    assert source.exists()
    assert source.read_bytes() == _pem_cle(cle)


def test_generer_phrase_refuse_d_ecraser_un_fichier_existant(tmp_path):
    phrase_path = tmp_path / "kikan-sign-key-passphrase"
    phrase_path.write_bytes(b"phrase-deja-presente\n")
    with pytest.raises(cle_scellement.ErreurMigration):
        cle_scellement.generer_phrase(phrase_path)
    assert phrase_path.read_bytes() == b"phrase-deja-presente\n"


def test_publication_exclusive_ne_remplace_jamais_une_destination_apparue(tmp_path, monkeypatch):
    from pathlib import Path

    destination = tmp_path / "kikan-sign-key.pem"
    destination.write_bytes(b"contenu-existant")
    monkeypatch.setattr(Path, "exists", lambda _p: False)
    with pytest.raises(cle_scellement.ErreurMigration):
        cle_scellement.ecrire_cle_chiffree(_cle(), destination, PHRASE)
    assert destination.read_bytes() == b"contenu-existant"


def test_scellement_lit_le_secret_une_seule_fois_et_ne_journalise_ni_secret_ni_trace_pyhanko(
        secrets_et_certs, monkeypatch, caplog):
    from pathlib import Path
    cle = Path(signing.KEY_PATH).resolve()
    phrase = Path(signing.KEY_PASSPHRASE_FILE).resolve()
    comptes = {str(cle): 0, str(phrase): 0}
    vrai_open = builtins.open

    def espion(*args, **kwargs):
        try:
            chemin = str(Path(args[0]).resolve())
        except (TypeError, ValueError):
            chemin = ""
        if chemin in comptes:
            comptes[chemin] += 1
        return vrai_open(*args, **kwargs)

    monkeypatch.setattr(builtins, "open", espion)
    scelle = signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001")
    assert scelle.startswith(b"%PDF")
    assert comptes[str(cle)] == 1, comptes
    assert comptes[str(phrase)] == 1, comptes

    monkeypatch.setattr(builtins, "open", vrai_open)
    cert_path = secrets_et_certs["certs"] / "kikan-cert.pem"
    cert_path.write_bytes(b"certificat-corrompu-ZZ")
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(signing.ErreurCleScellement):
            signing.seal_pdf(_pdf_demo(), reason="Test DEMO-001")
    traces_pyhanko = [r for r in caplog.records if r.name.startswith("pyhanko") and "Could not load" in r.getMessage()]
    assert not traces_pyhanko, [r.getMessage() for r in traces_pyhanko]
    assert "BEGIN" not in caplog.text and PHRASE.decode() not in caplog.text


def test_migration_refuse_un_certificat_qui_ne_correspond_pas_et_ne_touche_rien(tmp_path):
    cle = _cle()
    source = tmp_path / "kikan-key.pem"
    source.write_bytes(_pem_cle(cle))
    autre_cert = tmp_path / "kikan-cert.pem"
    autre_cert.write_bytes(_certificat(_cle()).public_bytes(serialization.Encoding.PEM))
    phrase_path = tmp_path / "phrase"
    phrase_path.write_bytes(PHRASE)
    destination = tmp_path / "sortie.pem"
    with pytest.raises(cle_scellement.ErreurMigration):
        cle_scellement.migrer_cle(source, destination, phrase_path, autre_cert)
    assert source.exists() and not destination.exists()
    assert source.read_bytes() == _pem_cle(cle)


def test_generation_ecrit_une_cle_chiffree_et_une_phrase_sans_les_afficher(tmp_path, capsys):
    destination = tmp_path / "kikan-sign-key.pem"
    phrase_path = tmp_path / "kikan-sign-key-passphrase"
    assert cle_scellement.main(["generer", "--cle-chiffree", str(destination), "--phrase-fichier", str(phrase_path)]) == 0
    sortie = capsys.readouterr()
    contenu = destination.read_bytes()
    phrase = phrase_path.read_bytes().rstrip(b"\r\n")
    assert contenu.startswith(b"-----BEGIN " + b"ENCRYPTED PRIVATE KEY-----")
    if os.name == "posix":
        assert stat.S_IMODE(destination.stat().st_mode) == 0o600
        assert stat.S_IMODE(phrase_path.stat().st_mode) == 0o600
    assert phrase and phrase.decode() not in sortie.out and phrase.decode() not in sortie.err
    assert "BEGIN" not in sortie.out and "BEGIN" not in sortie.err
    serialization.load_pem_private_key(contenu, password=phrase)


def test_pdf_ua_echantillons_supprime_ses_dossiers_temporaires(tmp_path):
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    sortie = tmp_path / "pdf"
    env = {**os.environ, "TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp)}
    for nom in ("KIKAN_SIGN_KEY_PATH", "KIKAN_SIGN_KEY_PASSPHRASE_FILE"):
        env.pop(nom, None)
    script = Path(__file__).resolve().parents[2] / "scripts" / "pdf_ua_echantillons.py"
    if not script.is_file():
        pytest.skip("scripts/ n'est pas monte dans l'image des tests unitaires (le test tourne sur l'hote, en CI)")
    r = subprocess.run([sys.executable, str(script), str(sortie)], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout[-500:] + r.stderr[-500:]
    assert sorted(p.name for p in sortie.iterdir())
    assert list(tmp.iterdir()) == [], [p.name for p in tmp.iterdir()]
