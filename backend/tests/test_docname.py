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

"""Tests unitaires du nommage des PDF scelles (app/docname.py) : fonctions pures, sans base de donnees.

Noms fictifs seulement. Les caracteres accentues sont ecrits en sequences d'echappement pour que le fichier reste en ASCII.
"""
import re
from datetime import date, datetime

import pytest

from app.docname import (acronyme_defaut, ascii_maj, cle_sans_nom, fuseau, heure_locale, jour_local,
                         normaliser_acronyme)

E_AIGU, E_AIGU_MAJ, C_CEDILLE, ESZETT, IDEOGRAMME = "\u00e9", "\u00c9", "\u00e7", "\u00df", "\u674e"


# --- ascii_maj ---

@pytest.mark.parametrize("valeur, attendu", [
    (None, ""),
    ("", ""),
    ("   ", ""),
    ("martin", "MARTIN"),
    (E_AIGU_MAJ + "lodie", "ELODIE"),               # accent retire
    ("Fran" + C_CEDILLE + "ois", "FRANCOIS"),       # cedille retiree
    ("d'Artagnan", "D-ARTAGNAN"),                   # apostrophe -> tiret
    ("Jean  Pierre", "JEAN-PIERRE"),                # plusieurs separateurs -> un seul tiret
    ("Le Bihan--Kerjean", "LE-BIHAN-KERJEAN"),
    ("  -Zo" + E_AIGU + "- ", "ZOE"),               # pas de tiret aux bouts
    ("Agent 007", "AGENT-007"),                     # chiffres gardes
    ("Stra" + ESZETT + "e", "STRASSE"),             # eszett : majuscule en deux lettres
    ("\uff21\uff22\uff23", "ABC"),                  # lettres pleine chasse ramenees en ASCII (NFKD)
    (IDEOGRAMME, ""),                               # ecriture sans equivalent latin : rien ne reste
    ("a/b\\c..d", "A-B-C-D"),                       # aucun caractere de chemin ne survit
])
def test_ascii_maj(valeur, attendu):
    assert ascii_maj(valeur) == attendu


@pytest.mark.parametrize("valeur", ["../../etc/passwd", "a\x00b", "nom\nprenom", "<script>", "x" * 500 + E_AIGU])
def test_ascii_maj_ne_produit_que_des_majuscules_chiffres_et_tirets(valeur):
    assert re.fullmatch(r"[A-Z0-9]+(-[A-Z0-9]+)*", ascii_maj(valeur))


# --- acronyme_defaut ---

@pytest.mark.parametrize("prenom, nom, attendu", [
    ("Camille", "Martin", "CMA"),                   # exemple de la documentation
    (E_AIGU_MAJ + "lodie", E_AIGU_MAJ + "tienne", "EET"),
    ("Jean-Pierre", "O'Neil", "JON"),               # tiret et apostrophe ignores
    ("Li", "Wu", "LWU"),
    ("Al", "X", "AXX"),                             # nom trop court : complete par X
    ("Camille", None, "CXX"),
    ("", "Martin", "MAX"),                          # sans prenom : 2 lettres du nom puis X
    (None, None, "XXX"),
    ("", "", "XXX"),
    ("123", "456", "XXX"),                          # chiffres ignores
    ("  ", IDEOGRAMME, "XXX"),
])
def test_acronyme_defaut(prenom, nom, attendu):
    assert acronyme_defaut(prenom, nom) == attendu


@pytest.mark.parametrize("prenom, nom", [("A", "B"), ("Zo" + E_AIGU, "Du"), (None, "Martin"), ("x" * 300, "y" * 300),
                                         ("7", "Martin")])
def test_acronyme_defaut_toujours_trois_lettres(prenom, nom):
    assert re.fullmatch(r"[A-Z]{3}", acronyme_defaut(prenom, nom))


def test_acronyme_defaut_est_accepte_par_normaliser_acronyme():
    acr = acronyme_defaut(E_AIGU_MAJ + "lodie", "Martin")
    assert normaliser_acronyme(acr) == acr == "EMA"


# --- normaliser_acronyme ---

@pytest.mark.parametrize("valeur", [None, "", "   ", "---", "-", IDEOGRAMME * 3])
def test_normaliser_acronyme_vide_donne_none(valeur):
    assert normaliser_acronyme(valeur) is None


@pytest.mark.parametrize("valeur, attendu", [
    ("CMA", "CMA"),
    ("cma", "CMA"),
    (E_AIGU + "ma", "EMA"),
    ("c-m-a", "CMA"),
    (" c m a ", "CMA"),
    ("C'MA", "CMA"),
])
def test_normaliser_acronyme(valeur, attendu):
    assert normaliser_acronyme(valeur) == attendu


@pytest.mark.parametrize("valeur", ["CM", "CMAX", "C1A", "123", "A", "ABCD-E", "C" + IDEOGRAMME + "A"])
def test_normaliser_acronyme_refuse_autre_chose_que_trois_lettres(valeur):
    with pytest.raises(ValueError, match="exactement 3 lettres"):
        normaliser_acronyme(valeur)


# --- cle_sans_nom ---

@pytest.mark.parametrize("cle, attendu", [
    ("2026/2026_11_02_MARTIN_CAMILLE_CMA_003.pdf", "2026/2026_11_02_CMA_003.pdf"),
    ("2026/2026_11_02_LE-BIHAN_JEAN-PIERRE_JLE_012.pdf", "2026/2026_11_02_JLE_012.pdf"),
    ("2026/2026_11_02_MARTIN_CAMILLE_CMA_003-2.pdf", "2026/2026_11_02_CMA_003-2.pdf"),   # homonyme
    ("2026/2026_11_02_CMA_003.pdf", "2026/2026_11_02_CMA_003.pdf"),                      # deja sans nom : inchange
    ("autre/fichier.pdf", "autre/fichier.pdf"),                                          # hors format : inchange
    ("2026/2026_11_02_MARTIN_CAMILLE_cma_003.pdf", "2026/2026_11_02_MARTIN_CAMILLE_cma_003.pdf"),
    ("", ""),
])
def test_cle_sans_nom(cle, attendu):
    assert cle_sans_nom(cle) == attendu


# --- fuseau, heure_locale, jour_local ---

def test_fuseau_par_defaut_europe_paris(monkeypatch):
    monkeypatch.delenv("KIKAN_TIMEZONE", raising=False)
    assert fuseau().key == "Europe/Paris"


@pytest.mark.parametrize("valeur, attendu", [
    ("America/Montreal", "America/Montreal"),
    ("  ", "Europe/Paris"),
    ("Pas/UnFuseau", "Europe/Paris"),                # inconnu : repli sans erreur
])
def test_fuseau_reglable(monkeypatch, valeur, attendu):
    monkeypatch.setenv("KIKAN_TIMEZONE", valeur)
    assert fuseau().key == attendu


@pytest.mark.parametrize("utc, attendu", [
    (datetime(2026, 7, 1, 22, 30), datetime(2026, 7, 2, 0, 30)),     # heure d'ete : UTC+2
    (datetime(2026, 1, 15, 23, 30), datetime(2026, 1, 16, 0, 30)),   # heure d'hiver : UTC+1
    (datetime(2026, 3, 29, 1, 0), datetime(2026, 3, 29, 3, 0)),      # passage a l'heure d'ete
])
def test_heure_locale_paris(monkeypatch, utc, attendu):
    monkeypatch.delenv("KIKAN_TIMEZONE", raising=False)
    local = heure_locale(utc)
    assert local == attendu and local.tzinfo is None


def test_jour_local_apres_minuit_a_paris(monkeypatch):
    monkeypatch.delenv("KIKAN_TIMEZONE", raising=False)
    assert jour_local(datetime(2026, 11, 2, 23, 15)) == date(2026, 11, 3)   # 00:15 a Paris, encore le 2 en UTC
