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

"""Scellement PAdES du PDF avec un certificat auto-signe de l'organisation.

Le certificat est genere au premier usage dans KIKAN_CERT_DIR (monte en volume,
hors image). Pour la production, remplacer par le certificat de l'organisation
et deposer sa chaine (AC intermediaires et racine) dans kikan-chain.pem : elle est
alors embarquee dans chaque PDF scelle. Une chaine illisible ou sans rapport avec
le certificat est ignoree (scellement avec le certificat seul) et signalee dans
les journaux et dans Parametrage.
"""
import datetime
import io
import logging
import os
from dataclasses import dataclass

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from . import horodatage

log = logging.getLogger("kikan.signing")

CERT_DIR = os.environ.get("KIKAN_CERT_DIR", "/certs")
KEY_PATH = os.path.join(CERT_DIR, "kikan-key.pem")
CERT_PATH = os.path.join(CERT_DIR, "kikan-cert.pem")
CHAIN_PATH = os.path.join(CERT_DIR, "kikan-chain.pem")  # facultatif : AC intermediaires puis racine (PEM)
TSA_URL = os.environ.get("KIKAN_TSA_URL")  # optionnel (RFC 3161) -> PAdES-B-T


def ensure_self_signed_cert(org: str = "Kikan Organisation") -> None:
    os.makedirs(CERT_DIR, exist_ok=True)
    if os.path.exists(KEY_PATH) and os.path.exists(CERT_PATH):
        return
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "Kikan Seal"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, org),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=True,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    fd = os.open(KEY_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
    with open(CERT_PATH, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))


@dataclass(frozen=True)
class EtatChaine:
    """Etat du fichier de chaine : absente, valide (embarquee dans les PDF) ou invalide (ignoree)."""
    etat: str
    certificats: int = 0
    emetteurs: tuple[str, ...] = ()
    message: str | None = None


CHAINE_ABSENTE = EtatChaine("absente")


def _invalide(message: str) -> EtatChaine:
    return EtatChaine("invalide", message=message)


def _emis_par(enfant: x509.Certificate, parent: x509.Certificate) -> bool:
    if enfant.issuer != parent.subject:
        return False
    try:
        enfant.verify_directly_issued_by(parent)
    except (ValueError, TypeError, InvalidSignature):
        return False
    return True


def _remonter(certificat: x509.Certificate, candidats: list[x509.Certificate]) -> list[x509.Certificate]:
    """Chemin du certificat vers sa racine parmi les candidats (retires de la liste au fur et a mesure)."""
    chemin: list[x509.Certificate] = []
    courant = certificat
    while (parent := next((c for c in candidats if _emis_par(courant, c)), None)) is not None:
        chemin.append(parent)
        candidats.remove(parent)
        if parent.subject == parent.issuer:
            break
        courant = parent
    return chemin


def analyser_chaine(certificat: x509.Certificate, contenu: bytes, maintenant: datetime.datetime) -> EtatChaine:
    """Verifie que le contenu PEM relie le certificat de scellement a son AC, maillon par maillon.

    Les messages ne citent que des noms distingues et des nombres, jamais le contenu du fichier.
    """
    if b"PRIVATE KEY" in contenu:
        # Le fichier de chaine est public par nature (il part dans chaque PDF) : une cle n'a rien a y faire.
        return _invalide("le fichier de chaîne contient une clé privée : la retirer (seuls les certificats des AC sont attendus)")
    try:
        candidats = x509.load_pem_x509_certificates(contenu)
    except ValueError:
        return _invalide("fichier de chaîne illisible : certificats PEM attendus (-----BEGIN CERTIFICATE-----)")
    if certificat.subject == certificat.issuer:
        return _invalide("le certificat de scellement est auto-signé : une chaîne n'a de sens qu'avec un certificat émis par une AC")
    chemin = _remonter(certificat, candidats)
    if not chemin:
        return _invalide("la chaîne ne contient pas l'AC émettrice du certificat de scellement "
                         f"({certificat.issuer.rfc4514_string()})")
    if candidats:
        return _invalide(f"{len(candidats)} certificat(s) de la chaîne sans rapport avec le certificat de scellement")
    for ac in chemin:
        if not ac.not_valid_before_utc <= maintenant <= ac.not_valid_after_utc:
            return _invalide(f"certificat de la chaîne hors de sa période de validité : {ac.subject.rfc4514_string()}")
    return EtatChaine("valide", certificats=len(chemin), emetteurs=tuple(c.subject.rfc4514_string() for c in chemin))


_dernier_etat_journalise: EtatChaine | None = None


def _journaliser(etat: EtatChaine) -> None:
    """Un message par changement d'etat (pas un par PDF scelle)."""
    global _dernier_etat_journalise
    if etat == _dernier_etat_journalise:
        return
    _dernier_etat_journalise = etat
    if etat.etat == "invalide":
        log.warning("Chaine de certification du scellement ignoree (%s) : %s. Les PDF sont scelles avec le certificat seul.",
                    CHAIN_PATH, etat.message)
    elif etat.etat == "valide":
        log.info("Chaine de certification du scellement chargee : %d certificat(s) d'AC.", etat.certificats)


def etat_chaine() -> EtatChaine:
    """Lit et valide le fichier de chaine facultatif (a chaque appel : un remplacement est pris en compte sans redemarrer)."""
    if not os.path.lexists(CHAIN_PATH):
        etat = CHAINE_ABSENTE
    else:
        try:
            with open(CHAIN_PATH, "rb") as f:
                contenu = f.read()
            with open(CERT_PATH, "rb") as f:
                certificat = x509.load_pem_x509_certificate(f.read())
        except (OSError, ValueError):
            etat = _invalide("fichier de chaîne ou certificat de scellement illisible (droits, format)")
        else:
            try:
                etat = analyser_chaine(certificat, contenu, datetime.datetime.now(datetime.timezone.utc))
            except Exception:  # noqa: BLE001  (certificat atypique : jamais bloquant, la chaine est ignoree)
                etat = _invalide("chaîne impossible à analyser (certificat atypique)")
    _journaliser(etat)
    return etat


def seal_pdf(pdf_bytes: bytes, *, reason: str, name: str | None = None) -> bytes:
    """Scelle le PDF (PAdES). Horodatage RFC 3161 si KIKAN_TSA_URL est defini."""
    # Imports locaux : pyHanko n'est necessaire qu'ici.
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers
    from pyhanko.sign.fields import SigSeedSubFilter

    ensure_self_signed_cert()
    chaine = [CHAIN_PATH] if etat_chaine().etat == "valide" else None
    signer = signers.SimpleSigner.load(KEY_PATH, CERT_PATH, ca_chain_files=chaine)

    meta = signers.PdfSignatureMetadata(
        field_name="SignatureKikan",
        subfilter=SigSeedSubFilter.PADES,
        reason=reason,
        name=name,
    )

    def sceller(timestamper) -> bytes:
        writer = IncrementalPdfFileWriter(io.BytesIO(pdf_bytes))
        return signers.sign_pdf(writer, meta, signer=signer, timestamper=timestamper).getvalue()

    tentative = horodatage.demarrer_tentative(TSA_URL)
    if tentative is None:
        return sceller(None)
    try:
        try:
            with horodatage.budget():
                pdf = sceller(tentative.autorite)
        except Exception as exc:  # noqa: BLE001  (repli : une autorite en panne ne bloque jamais une remise)
            pdf = sceller(None)  # si le scellement seul echoue aussi, c'est lui l'erreur : elle remonte
            horodatage.terminer_tentative(tentative, False, exc)
            return pdf
        horodatage.terminer_tentative(tentative, True)
        return pdf
    finally:
        horodatage.abandonner_tentative(tentative)  # sans effet si la tentative est terminee
