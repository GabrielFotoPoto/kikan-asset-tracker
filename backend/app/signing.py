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

"""Scellement PAdES du PDF avec la cle privee chiffree fournie en secret Docker.

La cle PKCS#8 chiffree est lue depuis KIKAN_SIGN_KEY_PATH et dechiffree avec la phrase de passe lue dans
KIKAN_SIGN_KEY_PASSPHRASE_FILE ; elle n'est jamais ecrite dans KIKAN_CERT_DIR. Le certificat auto-signe y est cree
au premier usage a partir de cette cle, et sa chaine facultative (kikan-chain.pem) est embarquee dans chaque PDF
scelle. Une chaine illisible ou sans rapport avec le certificat est ignoree (scellement avec le certificat seul) et
signalee dans les journaux et dans Parametrage. Tout refus de cle est explicite : Kikan ne regenere jamais de cle.
"""
import contextlib
import datetime
import io
import logging
import os
import tempfile
from dataclasses import dataclass

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from . import cle_scellement, horodatage

log = logging.getLogger("kikan.signing")

CERT_DIR = os.environ.get("KIKAN_CERT_DIR", "/certs")
KEY_PATH = os.environ.get("KIKAN_SIGN_KEY_PATH", "/run/secrets/kikan-sign-key.pem")
KEY_PASSPHRASE_FILE = os.environ.get("KIKAN_SIGN_KEY_PASSPHRASE_FILE", "/run/secrets/kikan-sign-key-passphrase")
CERT_PATH = os.path.join(CERT_DIR, "kikan-cert.pem")
CHAIN_PATH = os.path.join(CERT_DIR, "kikan-chain.pem")  # facultatif : AC intermediaires puis racine (PEM)
TSA_URL = os.environ.get("KIKAN_TSA_URL")  # optionnel (RFC 3161) -> PAdES-B-T


class ErreurCleScellement(RuntimeError):
    """Refus explicite du scellement : cle absente, non chiffree, illisible ou phrase de passe incorrecte."""


class ErreurDemarrageScellement(RuntimeError):
    """Refus de demarrage : motif fixe, sans chemin ni valeur issue du secret."""


MESSAGE_SCELLEMENT_INDISPONIBLE = "Scellement indisponible : configuration du scellement invalide"


def _refuser(message: str) -> ErreurCleScellement:
    """Trace le motif detaille (sans secret) pour l'administrateur et rend un message public uniforme."""
    log.error("Scellement refuse : %s", message)
    return ErreurCleScellement(MESSAGE_SCELLEMENT_INDISPONIBLE)


def _refuser_code(code: int) -> ErreurCleScellement:
    """Journalise un motif fixe a partir d'un code, sans jamais journaliser de valeur issue du secret."""
    if code == 1:
        return _refuser("phrase de passe du scellement absente")
    if code == 2:
        return _refuser("phrase de passe du scellement illisible (droits ou proprietaire)")
    if code == 3:
        return _refuser("phrase de passe du scellement trop longue")
    if code == 4:
        return _refuser("phrase de passe du scellement vide")
    if code == 5:
        return _refuser("cle de scellement absente")
    if code == 6:
        return _refuser("cle de scellement illisible (droits ou proprietaire)")
    if code == 7:
        return _refuser("cle de scellement non chiffree")
    if code == 8:
        return _refuser("cle de scellement illisible ou corrompue")
    if code == 9:
        return _refuser("phrase de passe du scellement incorrecte")
    return _refuser("configuration du scellement invalide")


def _lire_fichier_secret(chemin: str, code_absent: int, code_illisible: int, limite: int | None = None):
    try:
        with open(chemin, "rb") as f:
            return (f.read() if limite is None else f.read(limite)), 0
    except FileNotFoundError:
        return None, code_absent
    except OSError:
        return None, code_illisible


def _inspecter_secret():
    """Lit la phrase et la cle une seule fois ; rend (cle, code d'echec) sans journaliser ni exposer de secret."""
    contenu, code = _lire_fichier_secret(KEY_PATH, 5, 6)
    if code:
        return None, code
    try:
        serialization.load_pem_private_key(contenu, password=None)
    except TypeError:
        pass  # cle chiffree : la phrase sera verifiee apres sa lecture
    except (ValueError, UnsupportedAlgorithm):
        return None, 8
    else:
        return None, 7
    brut, code = _lire_fichier_secret(KEY_PASSPHRASE_FILE, 1, 2, 4097)
    if code:
        return None, code
    if len(brut) > 4096:
        return None, 3
    phrase = brut.rstrip(b"\r\n")
    if not phrase:
        return None, 4
    try:
        return serialization.load_pem_private_key(contenu, password=phrase), 0
    except (ValueError, TypeError, UnsupportedAlgorithm):
        return None, 9


def _lire_materiau():
    """Lit la phrase et la cle une seule fois et rend la cle privee validee."""
    cle, code = _inspecter_secret()
    if code:
        raise _refuser_code(code)
    return cle


def _message_demarrage(code: int) -> str:
    if code == 1:
        return "phrase de passe du scellement absente : voir docs/INSTALLATION.md"
    if code == 2:
        return "phrase de passe du scellement illisible (droits ou proprietaire) : voir docs/INSTALLATION.md"
    if code == 3:
        return "phrase de passe du scellement trop longue : voir docs/INSTALLATION.md"
    if code == 4:
        return "phrase de passe du scellement vide : voir docs/INSTALLATION.md"
    if code == 5:
        return "secret de scellement absent : voir docs/INSTALLATION.md"
    if code == 6:
        return "cle de scellement illisible (droits ou proprietaire) : voir docs/INSTALLATION.md"
    if code == 7:
        return "cle de scellement non chiffree : voir docs/INSTALLATION.md"
    if code == 8:
        return "cle de scellement illisible ou corrompue : voir docs/INSTALLATION.md"
    if code == 9:
        return "phrase de passe du scellement incorrecte : voir docs/INSTALLATION.md"
    return "configuration du scellement invalide : voir docs/INSTALLATION.md"


MESSAGE_DEMARRAGE_CERTIFICAT = (
    "certificat de scellement illisible ou ne correspond pas a la cle du secret : voir docs/INSTALLATION.md")


def verifier_secret_demarrage() -> None:
    """Verifie le secret et le certificat au demarrage (lifespan), sans rien ecrire ni creer de certificat.

    Le detail du refus est un motif fixe choisi par code : aucun chemin de secret, contenu de cle ou phrase.
    """
    cle, code = _inspecter_secret()
    if code:
        raise ErreurDemarrageScellement(_message_demarrage(code))
    if os.path.exists(CERT_PATH):
        try:
            cle_scellement._verifier_certificat(cle, CERT_PATH)
        except cle_scellement.ErreurMigration:
            raise ErreurDemarrageScellement(MESSAGE_DEMARRAGE_CERTIFICAT) from None


def etat_secret() -> dict:
    """Lecture seule de l'etat du secret, de sa correspondance au certificat et de l'ancienne cle en clair."""
    cle_en_clair = os.path.exists(os.path.join(CERT_DIR, "kikan-key.pem"))
    if not os.path.exists(KEY_PATH) or not os.path.exists(KEY_PASSPHRASE_FILE):
        return {"etat": "absent", "certificat_correspond": None, "cle_en_clair": cle_en_clair}
    cle, code = _inspecter_secret()
    if code:
        return {"etat": "invalide", "certificat_correspond": None, "cle_en_clair": cle_en_clair}
    correspond = None
    if os.path.exists(CERT_PATH):
        try:
            cle_scellement._verifier_certificat(cle, CERT_PATH)
            correspond = True
        except cle_scellement.ErreurMigration:
            correspond = False
    return {"etat": "present", "certificat_correspond": correspond, "cle_en_clair": cle_en_clair}


def _lire_certificat_du_secret(cle) -> x509.Certificate:
    """Lit le certificat une seule fois et le rend apres verification : c'est cet objet qui signe, pas une relecture."""
    try:
        with open(CERT_PATH, "rb") as f:
            (certificat,) = x509.load_pem_x509_certificates(f.read())
        cle_scellement.verifier_correspondance(cle, certificat)
    except (OSError, ValueError, cle_scellement.ErreurMigration):
        raise _refuser("certificat de scellement illisible ou ne correspond pas a la cle du secret") from None
    return certificat


def _ecrire_certificat_auto_signe(key, org: str = "Kikan Organisation") -> None:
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
    try:
        _publier_sans_remplacer(cert.public_bytes(serialization.Encoding.PEM))
    except OSError:
        raise _refuser("ecriture du certificat de scellement impossible") from None


def _publier_sans_remplacer(contenu: bytes) -> None:
    """Ecrit le certificat a cote puis le publie par lien dur : il apparait entier ou pas du tout, et un certificat deja la
    (signature simultanee, autre instance sur le meme volume) reste en place. Lisible des services qui montent le volume."""
    os.makedirs(CERT_DIR, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(prefix=".kikan-cert-", suffix=".tmp", dir=CERT_DIR)
    try:
        with os.fdopen(descripteur, "wb") as f:
            f.write(contenu)
            f.flush()
            os.chmod(provisoire, 0o644)
            os.fsync(f.fileno())
        with contextlib.suppress(FileExistsError):
            os.link(provisoire, CERT_PATH)
    finally:
        os.unlink(provisoire)


def ensure_self_signed_cert(org: str = "Kikan Organisation") -> None:
    """Cree le certificat dans KIKAN_CERT_DIR s'il manque, et verifie qu'il correspond a la cle du secret."""
    _assurer_certificat(_lire_materiau(), org)


def _assurer_certificat(cle, org: str = "Kikan Organisation") -> x509.Certificate:
    if not os.path.exists(CERT_PATH):
        _ecrire_certificat_auto_signe(cle, org)
    return _lire_certificat_du_secret(cle)  # aussi apres creation : un autre a pu publier le sien le premier


def _construire_signer(cle, certificat: x509.Certificate, avec_chaine: bool):
    """Construit le signer pyHanko a partir du materiau deja valide, sans relire la cle ni journaliser de trace."""
    from asn1crypto import keys as asn1_keys, x509 as asn1_x509
    from pyhanko.keys import load_certs_from_pemder
    from pyhanko.sign.signers.pdf_cms import SimpleSigner
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    try:
        cert = asn1_x509.Certificate.load(certificat.public_bytes(serialization.Encoding.DER))
        chaine = list(load_certs_from_pemder([CHAIN_PATH])) if avec_chaine else []
        registre = SimpleCertificateStore()
        registre.register_multiple(chaine)
        der = cle.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        return SimpleSigner(signing_cert=cert, signing_key=asn1_keys.PrivateKeyInfo.load(der),
                            cert_registry=registre)
    except Exception:  # noqa: BLE001  (jamais le detail brut : il pourrait refleter un contenu sensible)
        raise _refuser("certificat ou chaine de scellement illisible") from None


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

    cle = _lire_materiau()
    certificat = _assurer_certificat(cle)
    chaine_valide = etat_chaine().etat == "valide"
    signer = _construire_signer(cle, certificat, chaine_valide)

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
