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

"""Encodage des e-mails (app/mailer.py, composer) : objet accentue encode selon la RFC 2047, corps UTF-8 en quoted-printable,
nom de piece jointe selon la RFC 2231, message entierement en 7 bits et relu a l'identique. Caracteres non ASCII par chr()."""
import email
import email.policy
import os
import secrets

import pytest

# app.mailer charge le parametrage (base) mais pas l'authentification ; cle jetable par precaution, comme les autres tests.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app.mailer import MailError, composer  # noqa: E402

E_AIGU, E_GRAVE, OE, A_GRAVE_MAJ, EURO = chr(0xE9), chr(0xE8), chr(0x153), chr(0xC0), chr(0x20AC)
OBJET = "[Kikan] " + A_GRAVE_MAJ + " valider : mat" + E_AIGU + "riel r" + E_AIGU + "form" + E_AIGU
CORPS = "Bonjour,\n\nL" + chr(0x2019) + "acc" + E_GRAVE + "s au mat" + E_AIGU + "riel " + OE + "uvre : 12 " + EURO + ".\n"
PJ = "Rapport d" + chr(0x2019) + "activit" + E_AIGU + ".xlsx"


def _relu(msg):
    brut = msg.as_bytes()
    return brut, email.message_from_bytes(brut, policy=email.policy.default)


def test_message_en_sept_bits_et_relu_a_l_identique():
    brut, relu = _relu(composer("kikan@exemple.test", ["it@exemple.test"], OBJET, CORPS))
    assert brut.isascii()                                   # aucun octet 8 bits : passe par tout relais
    assert b"=?utf-8?" in brut.lower()                     # objet encode (RFC 2047)
    assert relu["Subject"] == OBJET
    assert relu.get_content_charset() == "utf-8"
    assert relu["Content-Transfer-Encoding"] == "quoted-printable"
    assert relu.get_content() == CORPS


def test_piece_jointe_au_nom_accentue():
    msg = composer("kikan@exemple.test", ["it@exemple.test"], OBJET, CORPS,
                   [(PJ, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK\x03\x04")])
    brut, relu = _relu(msg)
    assert brut.isascii()
    pieces = list(relu.iter_attachments())
    assert len(pieces) == 1 and pieces[0].get_filename() == PJ and pieces[0].get_content() == b"PK\x03\x04"


@pytest.mark.parametrize("objet", ["a\r\nBcc: x@exemple.test", "a\nb"])
def test_saut_de_ligne_dans_l_objet_refuse(objet):
    with pytest.raises(MailError):
        composer("kikan@exemple.test", ["it@exemple.test"], objet, CORPS)
