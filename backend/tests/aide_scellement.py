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

"""Secrets de scellement chiffres pour les tests unitaires (cles RSA jetables)."""
import os
from pathlib import Path

from app import cle_scellement

PHRASE_TEST = b"Phrase-de-test-ZZ-2026"


def preparer_secrets(dossier: Path, cle=None) -> tuple[Path, Path]:
    """Ecrit une cle PKCS#8 chiffree et sa phrase de passe dans dossier, hors du dossier des certificats."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    cle_path = dossier / "kikan-sign-key.pem"
    phrase_path = dossier / "kikan-sign-key-passphrase"
    if cle is None:
        cle_scellement.generer_cle(cle_path, phrase_path)
    else:
        cle_scellement.ecrire_cle_chiffree(cle, cle_path, PHRASE_TEST)
        phrase_path.write_bytes(PHRASE_TEST + b"\n")
        os.chmod(phrase_path, 0o600)
    return cle_path, phrase_path
