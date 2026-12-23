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

"""Commande verify de la sauvegarde : une reference lue en base ne fait jamais lire un fichier hors de l'archive."""
import hashlib
import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import psycopg2
import pytest


def _load_backup_module():
    path = Path(__file__).resolve().parents[2] / "backup" / "kikan_backup.py"
    spec = importlib.util.spec_from_file_location("kikan_backup", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


kb = _load_backup_module()

PDF = b"%PDF-1.7 ZZ-TEST"
EMPREINTE = hashlib.sha256(PDF).hexdigest()   # aussi celle du fichier exterieur : seul le controle du chemin peut le refuser
SAIN = "2026/DEMO-001.pdf"
REFUS = "Reference de PDF invalide ou hors de l'archive"

toutes_les_references = pytest.mark.parametrize("forme", ["local:", "/archive/"])
tous_les_documents = pytest.mark.parametrize("document", ["signature 12", "revue 3"])


class BaseFictive:
    """Connexion psycopg2 reduite aux requetes de cmd_verify."""

    def __init__(self, documents):
        self.documents = documents
        self.lignes = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self

    def close(self):
        pass

    def execute(self, sql):
        if "from signatures where" in sql:
            self.lignes = [d for d in self.documents if d[0].startswith("signature ")]
        elif "from revues_acces where" in sql:
            self.lignes = [d for d in self.documents if d[0].startswith("revue ")]
        else:
            self.lignes = [("1",)]

    def fetchone(self):
        return self.lignes[0]

    def fetchall(self):
        return list(self.lignes)


@pytest.fixture
def coffre(tmp_path, monkeypatch, capsys):
    """Archive avec un PDF sain, dossier exterieur avec un PDF de meme empreinte, et trace des fichiers ouverts."""
    archive, exterieur = tmp_path / "data" / "archive", tmp_path / "exterieur"
    (archive / "2026").mkdir(parents=True)
    (archive / SAIN).write_bytes(PDF)
    exterieur.mkdir()
    (exterieur / "ZZ-TEST-SECRET.pdf").write_bytes(PDF)
    monkeypatch.setenv("KIKAN_BACKUP_DATA_ROOT", str(tmp_path / "data"))
    ouverts = []

    def ouvrir(path, *args):
        ouverts.append(Path(path).resolve())
        return open(path, *args)

    monkeypatch.setattr(kb, "open", ouvrir, raising=False)

    def verifier(document, reference):
        """Verifie `document`, puis un document sain de chaque type : un refus ne doit pas arreter les suivants."""
        documents = [(document, reference, EMPREINTE), ("signature 98", f"local:{SAIN}", EMPREINTE), ("revue 99", f"local:{SAIN}", EMPREINTE)]
        monkeypatch.setattr(psycopg2, "connect", lambda **kw: BaseFictive(documents))
        code = kb.cmd_verify(None)
        sortie = capsys.readouterr().out
        rapport = json.loads(sortie.splitlines()[0].removeprefix("Verification : "))
        return SimpleNamespace(code=code, sortie=sortie, rapport=rapport)

    return SimpleNamespace(archive=archive, exterieur=exterieur, ouverts=ouverts, verifier=verifier)


def _controle_un_seul_probleme(coffre, resultat, probleme):
    assert resultat.code == 1
    assert re.fullmatch(f"PROBLEMES : {probleme}", resultat.sortie.splitlines()[-1])
    assert (resultat.rapport["pdf_locaux_verifies"], resultat.rapport["pdf_alteres_ou_manquants"]) == (3, 1)
    assert coffre.ouverts == [(coffre.archive / SAIN).resolve()] * 2   # les deux documents sains, rien d'autre


@tous_les_documents
@toutes_les_references
@pytest.mark.parametrize("sortie", ["absolue", "remontee", "lien_fichier", "lien_dossier"])
def test_fichier_hors_de_l_archive_jamais_lu(coffre, sortie, forme, document):
    secret = coffre.exterieur / "ZZ-TEST-SECRET.pdf"
    (coffre.archive / "lien.pdf").symlink_to(secret)
    (coffre.archive / "2025").symlink_to(coffre.exterieur, target_is_directory=True)
    cle = {"absolue": str(secret), "remontee": "../../exterieur/ZZ-TEST-SECRET.pdf", "lien_fichier": "lien.pdf",
           "lien_dossier": "2025/ZZ-TEST-SECRET.pdf"}[sortie]

    resultat = coffre.verifier(document, forme + cle)

    _controle_un_seul_probleme(coffre, resultat, rf"{REFUS} \({document}\)")
    assert "exterieur" not in resultat.sortie and "SECRET" not in resultat.sortie


@toutes_les_references
@pytest.mark.parametrize("ecriture", ["absolue", "remontee"])
def test_reference_absolue_ou_avec_remontee_refusee_meme_dans_l_archive(coffre, ecriture, forme):
    cle = {"absolue": str(coffre.archive / SAIN), "remontee": f"2026/../{SAIN}"}[ecriture]
    _controle_un_seul_probleme(coffre, coffre.verifier("signature 12", forme + cle), rf"{REFUS} \(signature 12\)")


@tous_les_documents
@toutes_les_references
@pytest.mark.parametrize("cle", ["", "ZZ-TEST" * 50 + ".pdf", "ZZ-TEST\0.pdf", "boucle.pdf"],
                         ids=["vide", "trop_longue", "octet_nul", "boucle_de_liens"])
def test_cle_vide_ou_illisible_est_un_probleme_pas_un_plantage(coffre, cle, forme, document):
    (coffre.archive / "boucle.pdf").symlink_to("boucle.pdf")

    _controle_un_seul_probleme(coffre, coffre.verifier(document, forme + cle), rf"PDF (manquant|illisible) \({document}\)")


@tous_les_documents
@toutes_les_references
@pytest.mark.parametrize("racine_liee", [False, True], ids=["racine_reelle", "racine_liee"])
@pytest.mark.parametrize("cle", ["DEMO-002.pdf", "2026/12/DEMO-002.pdf", "lien-interne.pdf"])
def test_reference_normale_acceptee_et_controlee(coffre, cle, racine_liee, forme, document):
    pdf = coffre.archive / ("2026/12/DEMO-002.pdf" if cle == "lien-interne.pdf" else cle)
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(PDF)
    (coffre.archive / "lien-interne.pdf").symlink_to(pdf)
    if racine_liee:
        volume = coffre.archive.rename(coffre.archive.parent.parent / "volume")
        coffre.archive.symlink_to(volume, target_is_directory=True)

    resultat = coffre.verifier(document, forme + cle)
    assert resultat.code == 0 and resultat.sortie.endswith("Verification reussie.\n")
    assert pdf.resolve() in coffre.ouverts

    pdf.write_bytes(PDF + b"altere")
    resultat = coffre.verifier(document, forme + cle)
    assert resultat.code == 1
    assert resultat.sortie.endswith(f"PROBLEMES : PDF altere : empreinte differente ({document})\n")
