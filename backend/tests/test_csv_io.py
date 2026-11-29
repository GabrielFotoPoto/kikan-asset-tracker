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

"""Encodage des CSV : decodage commun des imports (UTF-8 avec ou sans BOM, Windows-1252 d'Excel) et ecriture des exports.

Fichiers fictifs generes ici. Accents ecrits avec chr() et en octets : ce fichier reste en ASCII."""
import base64
import codecs

import pytest

from app.csv_io import (MENTION_WINDOWS_1252, UTF8, WINDOWS_1252, EncodageIllisible, decoder_csv, ecrire_csv,
                        mention_encodage)
from app.importer import read_csv
from app.postes import IMPORT_MAX_OCTETS, PosteInvalide, lire_csv, texte_du_fichier

E_AIGU, E_GRAVE, C_CEDILLE = chr(0xE9), chr(0xE8), chr(0xE7)
OPERATEUR = "Op" + E_AIGU + "rateur"
REMPLACEMENT = chr(0xFFFD)


def _fichier(separateur: str) -> str:
    """CSV fictif des salaries, avec accents (e aigu, e grave, c cedille)."""
    return separateur.join(["matricule", "nom", "prenom", "service"]) + "\r\n" + separateur.join(
        ["ZZ-001", "Fictif", "H" + E_AIGU + "l" + E_GRAVE + "ne", OPERATEUR + " fa" + C_CEDILLE + "on"]) + "\r\n"


ENCODAGES = {
    "utf8_sans_bom": (lambda t: t.encode("utf-8"), UTF8),
    "utf8_avec_bom": (lambda t: codecs.BOM_UTF8 + t.encode("utf-8"), UTF8),
    "windows_1252": (lambda t: t.encode("cp1252"), WINDOWS_1252),
}


@pytest.mark.parametrize("separateur", [";", ","])
@pytest.mark.parametrize("nom", sorted(ENCODAGES))
def test_import_garde_les_accents_quel_que_soit_l_encodage_d_excel(nom, separateur):
    encoder, encodage = ENCODAGES[nom]
    rows, headers, info = read_csv(encoder(_fichier(separateur)))
    assert headers == ["matricule", "nom", "prenom", "service"]  # BOM retire de la premiere colonne
    assert rows == [{"matricule": "ZZ-001", "nom": "Fictif", "prenom": "H" + E_AIGU + "l" + E_GRAVE + "ne",
                     "service": OPERATEUR + " fa" + C_CEDILLE + "on"}]
    assert info["encodage"] == encodage and info["separateur"] == separateur
    assert info.get("mention_encodage") == (MENTION_WINDOWS_1252 if encodage == WINDOWS_1252 else None)


def test_utf8_valide_jamais_relu_en_windows_1252():
    assert decoder_csv(OPERATEUR.encode("utf-8")) == (OPERATEUR, UTF8)


def test_bom_retire_une_seule_fois():
    assert decoder_csv(codecs.BOM_UTF8 + b"code") == ("code", UTF8)


@pytest.mark.parametrize("brut", [
    b"code\r\nOp\xe9rateur \x81\r\n",           # 0x81 : octet non defini en Windows-1252
    codecs.BOM_UTF8 + b"code\r\nOp\xe9rateur",  # BOM UTF-8 suivi d'octets Windows-1252 : pas de repli
])
def test_jamais_de_caractere_remplace_en_silence(brut):
    with pytest.raises(EncodageIllisible):
        decoder_csv(brut)
    with pytest.raises(ValueError):
        read_csv(brut)


def test_mention_seulement_pour_windows_1252():
    assert mention_encodage(UTF8) is None
    assert mention_encodage(WINDOWS_1252) == MENTION_WINDOWS_1252


def test_export_utf8_avec_bom_point_virgule_crlf():
    brut = ecrire_csv([["Nom", "Service"], ["Fictif", OPERATEUR], ["a;b", 'c"d']])
    assert brut.startswith(codecs.BOM_UTF8)
    assert brut[len(codecs.BOM_UTF8):].decode("utf-8") == (
        "Nom;Service\r\nFictif;" + OPERATEUR + '\r\n"a;b";"c""d"\r\n')
    assert REMPLACEMENT not in decoder_csv(brut)[0]


def test_export_relu_par_l_import():
    rows, _, info = read_csv(ecrire_csv([["matricule", "service"], ["ZZ-002", OPERATEUR]]))
    assert rows == [{"matricule": "ZZ-002", "service": OPERATEUR}] and info["encodage"] == UTF8


# --- import des postes : le fichier arrive en base64, decode par le serveur ---

POSTES = "code;libelle;alias\r\nOPERATEUR;" + OPERATEUR + ";" + OPERATEUR + " silo\r\n"


@pytest.mark.parametrize("nom", sorted(ENCODAGES))
def test_postes_fichier_excel_decode_par_le_serveur(nom):
    encoder, encodage = ENCODAGES[nom]
    texte, lu = texte_du_fichier(base64.b64encode(encoder(POSTES)).decode("ascii"))
    assert lu == encodage
    (ligne,) = lire_csv(texte)
    assert (ligne.libelle, ligne.alias) == (OPERATEUR, [OPERATEUR + " silo"])


@pytest.mark.parametrize("fichier", [
    "pas du base64 !",
    base64.b64encode(b"code;libelle;alias\r\nX;Op\xe9rateur \x81;\r\n").decode("ascii"),
    base64.b64encode(b"x" * (IMPORT_MAX_OCTETS + 1)).decode("ascii"),
])
def test_postes_fichier_refuse(fichier):
    with pytest.raises(PosteInvalide):
        texte_du_fichier(fichier)


# --- en-tetes reconnues sans accents ni casse (anciens fichiers et macros Excel) ---

from app.accents import ACCENTUEES, SANS_ACCENT, replier  # noqa: E402
from app.importer import aligner_entetes  # noqa: E402

ATTENDUES = ["matricule", "nom", "prenom", "service"]


def test_entetes_accentuees_ou_en_capitales_rattachees_aux_colonnes():
    lignes = [{"MATRICULE": "ZZ-003", "Nom": "Fictif", "Pr" + E_AIGU + "nom": "Ana", "Service": OPERATEUR}]
    rows, headers = aligner_entetes(lignes, list(lignes[0]), ATTENDUES)
    assert headers == ATTENDUES
    assert rows == [{"matricule": "ZZ-003", "nom": "Fictif", "prenom": "Ana", "service": OPERATEUR}]


def test_entete_sans_accent_reste_reconnue_si_la_colonne_attendue_en_prend():
    attendues = ["code", "libell" + E_AIGU]
    rows, headers = aligner_entetes([{"code": "A", "libelle": "B"}], ["code", "libelle"], attendues)
    assert headers == attendues and rows == [{"code": "A", "libell" + E_AIGU: "B"}]


def test_entetes_exactes_ou_inconnues_inchangees_jamais_fusionnees():
    lignes = [{"nom": "exact", "NOM": "doublon", "autre": "x"}]
    rows, headers = aligner_entetes(lignes, ["nom", "NOM", "autre"], ATTENDUES)
    assert headers == ["nom", "NOM", "autre"] and rows == lignes


def test_replier_sans_accent_ni_casse():
    assert replier("  " + OPERATEUR.upper() + " ") == "operateur"
    assert replier("Gar" + C_CEDILLE + "on") == "garcon"
    assert replier(None) == ""


def test_table_sql_et_python_identiques():
    assert len(ACCENTUEES) == len(SANS_ACCENT) and SANS_ACCENT.isascii() and SANS_ACCENT.isalpha()
    assert replier(ACCENTUEES) == SANS_ACCENT.lower()
    for lettre in (E_AIGU, E_GRAVE, C_CEDILLE, chr(0xC9), chr(0x153)):  # oe ligature : hors table, inchangee
        assert (lettre in ACCENTUEES) == (lettre != chr(0x153))
