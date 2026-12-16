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


"""Etat du scellement : la lecture /v1 ne cree jamais le certificat, l'ecran Parametrage le cree depuis la cle chiffree."""
import os

import pytest

from app import signing
from app.routers import parametres
from aide_scellement import preparer_secrets


@pytest.fixture
def certs_vides(tmp_path, monkeypatch):
    dossier = tmp_path / "certs"
    cle, phrase = preparer_secrets(tmp_path / "secrets")
    monkeypatch.setattr(signing, "CERT_DIR", str(dossier))
    monkeypatch.setattr(signing, "KEY_PATH", str(cle))
    monkeypatch.setattr(signing, "KEY_PASSPHRASE_FILE", str(phrase))
    monkeypatch.setattr(signing, "CERT_PATH", str(dossier / "kikan-cert.pem"))
    monkeypatch.setattr(signing, "CHAIN_PATH", str(dossier / "kikan-chain.pem"))
    monkeypatch.setattr(signing, "TSA_URL", None)
    return dossier


def test_lecture_sans_certificat_ne_cree_rien(certs_vides):
    etat = parametres.etat_scellement()
    assert etat["certificat"] is None and etat["chaine"]["etat"] == "absente"
    assert not os.path.exists(certs_vides)


def test_ecran_cree_le_certificat_s_il_manque(certs_vides):
    etat = parametres.state()
    assert os.path.isfile(signing.CERT_PATH)
    assert not os.path.exists(os.path.join(signing.CERT_DIR, "kikan-key.pem"))
    assert etat["certificat"]["auto_signe"] is True and etat["certificat"]["jours_restants"] > 3000
