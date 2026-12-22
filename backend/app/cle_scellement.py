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

"""Outils de migration et de generation de la cle de scellement chiffree (secret Docker).

La phrase de passe n'est jamais affichee : les commandes n'ecrivent que des messages courts.
"""
import argparse
import os
from pathlib import Path
import secrets
import sys

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


class ErreurMigration(RuntimeError):
    """Echec de migration ou de generation, avec un message sans secret."""


def _lire_phrase(chemin: Path) -> bytes:
    try:
        brut = chemin.read_bytes()
    except OSError:
        raise ErreurMigration("phrase de passe illisible") from None
    if len(brut) > 4096:
        raise ErreurMigration("phrase de passe trop longue")
    phrase = brut.rstrip(b"\r\n")
    if not phrase:
        raise ErreurMigration("phrase de passe vide")
    return phrase


def _ecrire_atomique(chemin: Path, contenu: bytes, mode: int = 0o600) -> None:
    """Cree le fichier en exclusivite (jamais de remplacement) ; un nom deja pris est refuse."""
    try:
        fd = os.open(str(chemin), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    except FileExistsError:
        raise ErreurMigration(f"le fichier existe deja : {chemin.name}") from None
    except OSError:
        raise ErreurMigration("dossier de destination inaccessible") from None
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as fichier:
            fichier.write(contenu)
            fichier.flush()
            os.fsync(fichier.fileno())
        os.chmod(chemin, mode)
    except BaseException:
        try:
            os.unlink(chemin)
        except OSError:
            pass
        raise


def ecrire_cle_chiffree(cle, chemin: Path, phrase: bytes) -> None:
    """Ecrit une cle PKCS#8 chiffree (AES-256), mode 0600, sans ecraser une cle existante."""
    if not phrase:
        raise ErreurMigration("phrase de passe vide")
    chiffree = cle.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(phrase),
    )
    _ecrire_atomique(Path(chemin), chiffree, 0o600)


def _phrase_aleatoire() -> bytes:
    return secrets.token_urlsafe(48).encode("ascii")


def generer_phrase(phrase_fichier: Path) -> None:
    """Ecrit une nouvelle phrase de passe en exclusivite (0600), sans jamais ecraser un fichier existant."""
    _ecrire_atomique(Path(phrase_fichier), _phrase_aleatoire() + b"\n", 0o600)


def generer_cle(cle_chiffree: Path, phrase_fichier: Path) -> None:
    """Genere une cle RSA-2048 chiffree et une phrase de passe aleatoire, toutes deux en 0600."""
    cle_chiffree, phrase_fichier = Path(cle_chiffree), Path(phrase_fichier)
    if cle_chiffree.exists() or phrase_fichier.exists():
        raise ErreurMigration("un fichier de secret existe deja")
    phrase = _phrase_aleatoire()
    _ecrire_atomique(phrase_fichier, phrase + b"\n", 0o600)
    try:
        ecrire_cle_chiffree(rsa.generate_private_key(public_exponent=65537, key_size=2048), cle_chiffree, phrase)
    except BaseException:
        try:
            phrase_fichier.unlink()
        except OSError:
            pass
        raise


def _publique(cle) -> bytes:
    return cle.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _verifier_certificat(cle, certificat: Path | None) -> None:
    if certificat is None:
        return
    try:
        cert = x509.load_pem_x509_certificate(Path(certificat).read_bytes())
    except (OSError, ValueError):
        raise ErreurMigration("certificat illisible") from None
    verifier_correspondance(cle, cert)


def verifier_correspondance(cle, cert: x509.Certificate) -> None:
    cert_publique = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if cert_publique != _publique(cle):
        raise ErreurMigration("le certificat ne correspond pas a la cle source")


def _charger_cle_source(cle_source: Path):
    if not cle_source.is_file():
        raise ErreurMigration("cle source introuvable")
    try:
        return serialization.load_pem_private_key(cle_source.read_bytes(), password=None)
    except (OSError, TypeError, ValueError, UnsupportedAlgorithm):
        raise ErreurMigration("cle source illisible ou deja chiffree") from None


def migrer_cle(cle_source: Path, cle_chiffree: Path, phrase_fichier: Path, certificat: Path | None = None) -> None:
    """Chiffre une cle PKCS#8 en clair, verifie la copie chiffree et laisse le clair en place (sauvegarde)."""
    cle_source, cle_chiffree = Path(cle_source), Path(cle_chiffree)
    if cle_source.resolve() == cle_chiffree.resolve():
        raise ErreurMigration("la cle chiffree doit etre ecrite hors de la cle source")
    phrase = _lire_phrase(Path(phrase_fichier))
    cle = _charger_cle_source(cle_source)
    publique = _publique(cle)
    _verifier_certificat(cle, certificat)
    ecrire_cle_chiffree(cle, cle_chiffree, phrase)
    try:
        relue = serialization.load_pem_private_key(cle_chiffree.read_bytes(), password=phrase)
        if _publique(relue) != publique:
            raise ErreurMigration("verification de la cle chiffree impossible")
    except (OSError, TypeError, ValueError, UnsupportedAlgorithm, ErreurMigration):
        try:
            cle_chiffree.unlink()
        except OSError:
            pass
        raise ErreurMigration("migration interrompue : la cle chiffree a ete retiree") from None


def supprimer_cle_en_clair(cle_source: Path, cle_chiffree: Path, phrase_fichier: Path,
                           certificat: Path | None = None) -> None:
    """Etape explicite : verifie que la cle chiffree est une copie fidele de la cle en clair, puis supprime le clair."""
    cle_source, cle_chiffree = Path(cle_source), Path(cle_chiffree)
    if cle_source.resolve() == cle_chiffree.resolve():
        raise ErreurMigration("la cle source et la cle chiffree designent le meme fichier")
    phrase = _lire_phrase(Path(phrase_fichier))
    claire = _charger_cle_source(cle_source)
    _verifier_certificat(claire, certificat)
    try:
        chiffree = serialization.load_pem_private_key(cle_chiffree.read_bytes(), password=phrase)
    except (OSError, TypeError, ValueError, UnsupportedAlgorithm):
        raise ErreurMigration("cle chiffree illisible ou phrase de passe incorrecte") from None
    if _publique(chiffree) != _publique(claire):
        raise ErreurMigration("la cle chiffree ne correspond pas a la cle en clair")
    _verifier_certificat(chiffree, certificat)
    try:
        cle_source.unlink()
    except OSError:
        raise ErreurMigration("suppression de la cle en clair impossible") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cle_scellement",
                                     description="Migration et generation de la cle de scellement chiffree.")
    commandes = parser.add_subparsers(dest="commande", required=True)
    gen = commandes.add_parser("generer", help="generer une cle chiffree et sa phrase de passe")
    gen.add_argument("--cle-chiffree", required=True)
    gen.add_argument("--phrase-fichier", required=True)
    phr = commandes.add_parser("generer-phrase", help="generer une nouvelle phrase de passe sans ecraser")
    phr.add_argument("--phrase-fichier", required=True)
    mig = commandes.add_parser("chiffrer", help="chiffrer une cle existante sans changer le certificat")
    mig.add_argument("--cle-source", required=True)
    mig.add_argument("--cle-chiffree", required=True)
    mig.add_argument("--phrase-fichier", required=True)
    mig.add_argument("--certificat")
    sup = commandes.add_parser("supprimer-clair", help="supprimer la cle en clair apres verification de la copie chiffree")
    sup.add_argument("--cle-source", required=True)
    sup.add_argument("--cle-chiffree", required=True)
    sup.add_argument("--phrase-fichier", required=True)
    sup.add_argument("--certificat")
    args = parser.parse_args(argv)
    try:
        if args.commande == "generer":
            generer_cle(Path(args.cle_chiffree), Path(args.phrase_fichier))
            print("Cle de scellement chiffree generee.")
        elif args.commande == "generer-phrase":
            generer_phrase(Path(args.phrase_fichier))
            print("Phrase de passe generee.")
        elif args.commande == "supprimer-clair":
            supprimer_cle_en_clair(Path(args.cle_source), Path(args.cle_chiffree), Path(args.phrase_fichier),
                                   Path(args.certificat) if args.certificat else None)
            print("Cle en clair supprimee apres verification de la cle chiffree.")
        else:
            migrer_cle(Path(args.cle_source), Path(args.cle_chiffree), Path(args.phrase_fichier),
                       Path(args.certificat) if args.certificat else None)
            print("Cle de scellement chiffree ; la cle en clair est conservee jusqu'a suppression explicite.")
    except ErreurMigration as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("Erreur : operation impossible (fichier ou dossier inaccessible).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
