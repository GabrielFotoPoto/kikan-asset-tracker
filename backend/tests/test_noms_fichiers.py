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

"""Noms de fichiers (app/noms_fichiers.py) : en-tete Content-Disposition toujours ASCII avec le nom exact en UTF-8, et nom
d'affichage d'une piece jointe qui garde ses accents. Fonctions pures ; caracteres non ASCII construits par chr() (fichier ASCII)."""
import os
import secrets
from urllib.parse import unquote

import pytest

# app.attachments charge l'authentification, qui exige une cle de session : cle jetable propre a ce test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app.attachments import nettoyer_nom_affichage  # noqa: E402
from app.noms_fichiers import content_disposition, nom_affichage_sur  # noqa: E402

E_AIGU, EURO, ESPACE_FINE, OE, RLO = chr(0xE9), chr(0x20AC), chr(0x202F), chr(0x153), chr(0x202E)
FACTURE = "Facture " + E_AIGU + "t" + E_AIGU + ".pdf"


def test_nom_ascii_sans_filename_etoile():
    assert content_disposition("kikan-acces-2026-11-29.csv") == 'attachment; filename="kikan-acces-2026-11-29.csv"'


@pytest.mark.parametrize("nom", [FACTURE, "Devis 12" + EURO + ".pdf", "Rapport" + ESPACE_FINE + "final.pdf", "C" + OE + "ur.png"])
def test_en_tete_toujours_latin1_et_nom_exact_retrouve(nom):
    entete = content_disposition(nom)
    entete.encode("latin-1")  # Starlette encode les en-tetes en latin-1 : plus d'erreur 500 sur EUR, espace fine, oe
    assert entete.isascii()
    repli = entete.split('filename="')[1].split('"')[0]
    assert repli.isascii() and repli
    assert unquote(entete.split("filename*=UTF-8''")[1]) == nom


def test_repli_translittere():
    assert content_disposition(FACTURE).startswith('attachment; filename="Facture ete.pdf"; filename*=UTF-8')
    assert content_disposition("x.pdf", "inline").startswith("inline; ")


def test_guillemets_et_retours_neutralises_dans_l_en_tete():
    entete = content_disposition('a"b\r\nSet-Cookie: x.pdf')
    assert "\r" not in entete and "\n" not in entete and entete.count('"') == 2


def test_nom_affichage_garde_les_accents_et_les_ecritures():
    assert nom_affichage_sur(FACTURE) == FACTURE
    assert nom_affichage_sur("C" + OE + "ur.png") == "C" + OE + "ur.png"


def test_nom_affichage_remplace_controles_inversion_et_symboles():
    # U+202E (inversion du sens d'ecriture) servirait a deguiser l'extension : remplace, comme les controles et les guillemets.
    assert nom_affichage_sur("facture" + RLO + "fdp.exe") == "facture_fdp.exe"
    assert nom_affichage_sur('a"<>|b.pdf') == "a_b.pdf"
    assert nom_affichage_sur("12" + EURO + ".pdf") == "12_.pdf"


def test_nom_affichage_forme_composee():
    decompose = "Facture e" + chr(0x301) + ".pdf"
    assert nom_affichage_sur(decompose) == "Facture " + E_AIGU + ".pdf"


def test_piece_jointe_deposee_garde_son_nom_accentue():
    assert nettoyer_nom_affichage(chr(92).join(["C:", "Users", "x", FACTURE]), "pdf") == FACTURE
    assert nettoyer_nom_affichage("../../" + FACTURE, "pdf") == FACTURE
    assert nettoyer_nom_affichage("...", "pdf") == "piece_jointe.pdf"
