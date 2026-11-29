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

"""Tests unitaires des regles des postes (app/postes.py) : code propose, nettoyage, cles sans accents, alias apres changement
de code. Sans base de donnees ; les regles en base (unicite, salaries mis a jour, droits) sont dans tests/postes_check.py.

Valeurs fictives. Accents ecrits avec chr() : ce fichier reste en ASCII.
"""
import pytest

from app.postes import (MAX_ALIAS, MAX_CODE, MAX_LIBELLE, MAX_NB_ALIAS, MOTIF_CODE, PosteInvalide, alias_apres_changement, cle,
                        nettoyer_alias, nettoyer_code, nettoyer_libelle, noms, proposer_code)

E_AIGU, E_GRAVE, C_CEDILLE = chr(0xE9), chr(0xE8), chr(0xE7)


# --- code propose ---

@pytest.mark.parametrize("libelle, code", [
    ("Agent de silo", "AGENT-DE-SILO"),
    ("Conducteur d'engins", "CONDUCTEUR-D-ENGINS"),
    ("  Assistante   RH ", "ASSISTANTE-RH"),
    ("Responsable s" + E_AIGU + "curit" + E_AIGU, "RESPONSABLE-SECURITE"),
    ("Gar" + C_CEDILLE + "on de caf" + E_AIGU, "GARCON-DE-CAFE"),
    ("Technicien informatique N2", "TECHNICIEN-INFORMATIQUE-N2"),
])
def test_proposer_code(libelle, code):
    assert proposer_code(libelle) == code
    assert MOTIF_CODE.match(code)


def test_proposer_code_tronque_sans_tiret_final():
    code = proposer_code("Responsable de la maintenance des installations")
    assert len(code) <= MAX_CODE and not code.endswith("-") and MOTIF_CODE.match(code)


def test_proposer_code_sans_lettre_ni_chiffre_vide():
    assert proposer_code("!!! ???") == ""
    assert proposer_code(None) == ""


# --- nettoyage et injection ---

def test_libelle_espaces_reduits():
    assert nettoyer_libelle("  Agent   de silo ") == "Agent de silo"


@pytest.mark.parametrize("valeur", ["", "   ", "x" * (MAX_LIBELLE + 1), "Agent\x00silo", "Agent\nsilo", "Agent\x1bsilo", None, 12])
def test_libelle_refuse(valeur):
    with pytest.raises(PosteInvalide):
        nettoyer_libelle(valeur)


def test_libelle_longueur_maximale_acceptee():
    assert nettoyer_libelle("x" * MAX_LIBELLE) == "x" * MAX_LIBELLE


def test_code_mis_en_majuscules():
    assert nettoyer_code(" agent-de-silo ") == "AGENT-DE-SILO"


@pytest.mark.parametrize("valeur", ["chef equipe", "-DEBUT", "A_B", "A" * (MAX_CODE + 1), "CODE\x00", "CAF" + E_AIGU, ""])
def test_code_refuse(valeur):
    with pytest.raises(PosteInvalide):
        nettoyer_code(valeur)


def test_alias_doublons_sans_accents_ni_casse_et_vides_ignores():
    assert nettoyer_alias(["Cariste", "cariste", " ", "CARISTE", "Operateur", "Op" + E_AIGU + "rateur"]) == ["Cariste", "Operateur"]


@pytest.mark.parametrize("valeurs", [["x" * (MAX_ALIAS + 1)], ["ok", "mal\tforme"], "Cariste", [3]])
def test_alias_refuses(valeurs):
    with pytest.raises(PosteInvalide):
        nettoyer_alias(valeurs)


def test_alias_nombre_maximal():
    assert len(nettoyer_alias([f"A{i}" for i in range(MAX_NB_ALIAS)])) == MAX_NB_ALIAS
    with pytest.raises(PosteInvalide):
        nettoyer_alias([f"A{i}" for i in range(MAX_NB_ALIAS + 1)])


def test_alias_absents():
    assert nettoyer_alias(None) == []


# --- comparaison ---

def test_cle_sans_accents_ni_casse():
    assert cle("  Agent de SILO ") == cle("agent de silo")
    assert cle("Secr" + E_AIGU + "taire") == cle("SECRETAIRE")
    assert cle("Fen" + E_GRAVE + "tre") == "fenetre"


def test_noms_regroupe_code_libelle_alias():
    assert noms("COMPTABLE", "Comptable", ["Comptable general"]) == {"comptable", "comptable general"}


# --- changement de code ---

def test_ancien_code_rejoint_les_alias():
    assert alias_apres_changement(["Cariste"], "CONDUCTEUR-ENGINS", "CONDUCTEUR") == ["Cariste", "CONDUCTEUR-ENGINS"]


def test_retour_a_un_ancien_code_le_retire_des_alias():
    assert alias_apres_changement(["Cariste", "CONDUCTEUR"], "CONDUCTEUR-ENGINS", "CONDUCTEUR") == ["Cariste", "CONDUCTEUR-ENGINS"]


def test_ancien_code_jamais_en_double():
    assert alias_apres_changement(["conducteur-engins"], "CONDUCTEUR-ENGINS", "CARISTE") == ["CONDUCTEUR-ENGINS"]
    assert alias_apres_changement(None, "A", "B") == ["A"]


# --- import CSV (lecture du fichier ; la creation en base est dans tests/postes_check.py) ---

from app.postes import IMPORT_MAX_LIGNES, empreinte_import, lire_csv  # noqa: E402

CSV = "code;libelle;alias\nCOMPTABLE;Comptable;Comptable general\n\nAGENT-DE-SILO;Agent de silo;Operateur silo, Silotier\n;Chef d'equipe;\n"


def test_csv_lecture_lignes_numerotees_et_alias():
    lignes = lire_csv(CSV)
    assert [(l.numero, l.code, l.libelle, l.alias) for l in lignes] == [
        (2, "COMPTABLE", "Comptable", ["Comptable general"]),
        (4, "AGENT-DE-SILO", "Agent de silo", ["Operateur silo", "Silotier"]),
        (5, "", "Chef d'equipe", []),
    ]


def test_csv_bom_crlf_et_entete_sans_casse():
    lignes = lire_csv(chr(0xFEFF) + "Code;Libell" + chr(0xE9) + ";ALIAS\r\nA;B;\r\n")
    assert [(l.code, l.libelle) for l in lignes] == [("A", "B")]


@pytest.mark.parametrize("texte", ["", "   ", "nom;libelle\nA;B", "code,libelle,alias\nA,B,", None, "x" * 200_001])
def test_csv_fichier_refuse(texte):
    with pytest.raises(PosteInvalide):
        lire_csv(texte)


def test_csv_ligne_a_quatre_colonnes_signalee():
    (ligne,) = lire_csv("code;libelle;alias\nA;B;C;D\n")
    assert ligne.erreur and ligne.numero == 2


def test_csv_trop_de_lignes():
    with pytest.raises(PosteInvalide):
        lire_csv("code;libelle;alias\n" + "".join(f"C{i};L{i};\n" for i in range(IMPORT_MAX_LIGNES + 1)))


def test_empreinte_change_avec_le_fichier():
    assert empreinte_import(CSV) == empreinte_import(CSV)
    assert empreinte_import(CSV) != empreinte_import(CSV + "X;Y;\n")
    assert len(empreinte_import(CSV)) == 64
