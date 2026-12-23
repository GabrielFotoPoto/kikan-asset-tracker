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

"""Commande verify de la sauvegarde : reference non reconnue et PDF sans empreinte signales, jamais comptes comme sains."""
import json
from types import SimpleNamespace

import psycopg2
import pytest

from app import filestore
from test_backup_verification_chemins import EMPREINTE, PDF, SAIN, BaseFictive, kb

NON_VERIFIABLE = "PDF non verifiable : aucune empreinte enregistree"
CLE = "2026/ZZ-TEST-SECRET.pdf"
MAL_FORMEES = ["", "local", "smb", "smb:", "smb:/" + CLE, "webdav:../" + CLE, "docuware:12/./" + CLE, "sharepoint:ZZ-TEST SECRET.pdf",
               "ftp:" + CLE, "SMB:" + CLE, "Local:" + CLE, ":" + CLE, CLE, "/archives/" + CLE, "https://exemple.test/" + CLE]

tous_les_documents = pytest.mark.parametrize("document", ["signature 12", "revue 3"])


@pytest.fixture
def verifier(tmp_path, monkeypatch, capsys):
    """Verifie un document, puis un document sain de chaque type : une anomalie ne doit pas arreter les suivants."""
    (tmp_path / "archive" / "2026").mkdir(parents=True)
    (tmp_path / "archive" / SAIN).write_bytes(PDF)
    monkeypatch.setenv("KIKAN_BACKUP_DATA_ROOT", str(tmp_path))

    def lancer(document, reference, empreinte=EMPREINTE):
        documents = [(document, reference, empreinte), ("signature 98", f"local:{SAIN}", EMPREINTE), ("revue 99", f"local:{SAIN}", EMPREINTE)]
        monkeypatch.setattr(psycopg2, "connect", lambda **kw: BaseFictive(documents))
        code = kb.cmd_verify(None)
        lignes = capsys.readouterr().out.splitlines()
        rapport = json.loads(lignes[0].removeprefix("Verification : "))
        compteurs = {cle: n for cle, n in rapport.items() if cle.startswith(("pdf_", "references_")) and n}
        return SimpleNamespace(code=code, sortie="\n".join(lignes), fin=lignes[-1], compteurs=compteurs)

    return lancer


@tous_les_documents
@pytest.mark.parametrize("reference", MAL_FORMEES)
def test_reference_non_reconnue_signalee_sans_sa_valeur(verifier, reference, document):
    resultat = verifier(document, reference)

    assert (resultat.code, resultat.fin) == (1, f"PROBLEMES : Reference de PDF non reconnue ({document})")
    assert resultat.compteurs == {"pdf_locaux_verifies": 2, "references_non_reconnues": 1}
    assert "SECRET" not in resultat.sortie and "stockage externe" not in resultat.sortie


@pytest.mark.parametrize("reference", MAL_FORMEES)
def test_l_application_refuse_les_memes_references(reference):
    with pytest.raises(filestore.StorageError):
        filestore.parse_reference(reference)


@tous_les_documents
@pytest.mark.parametrize("empreinte", [EMPREINTE, None], ids=["avec_empreinte", "sans_empreinte"])
@pytest.mark.parametrize("moteur", [m for m in filestore.BACKENDS if m != "local"])
def test_stockage_externe_connu_compte_sans_anomalie(verifier, moteur, empreinte, document):
    resultat = verifier(document, filestore.make_reference(moteur, f"12/{CLE}"), empreinte)

    assert (resultat.code, resultat.fin) == (0, "Verification reussie.")
    assert resultat.compteurs == {"pdf_locaux_verifies": 2, "pdf_sur_stockage_externe": 1}


def test_memes_moteurs_que_l_application():
    assert set(kb.MOTEURS_EXTERNES) == set(filestore.BACKENDS) - {"local"}


@tous_les_documents
@pytest.mark.parametrize("empreinte", [None, ""], ids=["nulle", "vide"])
@pytest.mark.parametrize("forme", ["local:", "/archive/"])
def test_pdf_present_sans_empreinte_est_non_verifiable(verifier, forme, empreinte, document):
    resultat = verifier(document, forme + SAIN, empreinte)

    assert (resultat.code, resultat.fin) == (1, f"PROBLEMES : {NON_VERIFIABLE} ({document})")
    assert resultat.compteurs == {"pdf_locaux_verifies": 2, "pdf_non_verifiables": 1}


@tous_les_documents
@pytest.mark.parametrize("empreinte", [EMPREINTE, None], ids=["avec_empreinte", "sans_empreinte"])
def test_pdf_manquant_reste_une_anomalie(verifier, empreinte, document):
    resultat = verifier(document, f"local:{CLE}", empreinte)

    assert (resultat.code, resultat.fin) == (1, f"PROBLEMES : PDF manquant ({document})")
    assert resultat.compteurs == {"pdf_locaux_verifies": 3, "pdf_alteres_ou_manquants": 1}


@pytest.mark.parametrize("reference", [f"local:/archive/{SAIN}", f"/archive/local:{SAIN}", f"local:local:{SAIN}"])
def test_un_seul_prefixe_local_est_retire(verifier, reference):
    resultat = verifier("signature 12", reference)

    assert resultat.code == 1 and resultat.compteurs == {"pdf_locaux_verifies": 3, "pdf_alteres_ou_manquants": 1}
