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

"""Import CSV : l'apostrophe ajoutee contre les formules (csv_io.cellule_sure, script Hyper-V) est retiree a la lecture,
une vraie apostrophe est gardee, et un nouvel export neutralise de nouveau. Donnees fictives."""
import io
import os
import re
import secrets
from pathlib import Path

# app.auth refuse de se charger sans cle de session : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import openpyxl  # noqa: E402
import pytest  # noqa: E402

from app import xlsx_io  # noqa: E402
from app.csv_io import cellule_sure, ecrire_csv, sans_protection  # noqa: E402
from app.importer import read_csv  # noqa: E402
from app.routers import reports  # noqa: E402

VALEURS = ["=1+1", "+33 1 23", "-5", "@DEMO", "'t Hooft", "O'Brien", "' DEMO", "DEMO-'=x", "DEMO", ""]


def reimporter(valeurs):
    colonnes = [(f"c{i}", f"c{i}") for i in range(len(valeurs))]
    export = reports._csv([dict(zip((c for c, _ in colonnes), valeurs))], colonnes)
    lignes, entetes, _ = read_csv(export)
    return [lignes[0][e] for e in entetes], export


def test_un_export_des_detentions_reimporte_rend_les_valeurs():
    colonnes = [(c, libelle) for c, libelle in reports.COLUMNS]
    valeurs = dict.fromkeys((c for c, _ in colonnes), "DEMO")
    valeurs |= {"nom": "'t Hooft", "prenom": "-5", "service": "+33 1 23", "modele": "=1+1"}
    export = reports._csv([valeurs], colonnes)
    lignes, _, _ = read_csv(export)
    assert [lignes[0][libelle] for _, libelle in colonnes] == [valeurs[c] for c, _ in colonnes]


def test_aller_retour_puis_nouvel_export_identique():
    relues, export = reimporter(VALEURS)
    assert relues == VALEURS
    assert reimporter(relues)[1] == export  # la neutralisation revient : aucune formule active


@pytest.mark.parametrize("valeur", ["=1+1", "+33 1 23", "-5", "@x", " =1+1"])
def test_valeur_reimportee_jamais_active_en_tableur(valeur):
    relue = reimporter([valeur])[0][0]
    assert cellule_sure(relue) == "'" + relue
    classeur = openpyxl.load_workbook(io.BytesIO(xlsx_io.build_table("DEMO", ["c"], [[relue]])))
    assert classeur.active["A2"].data_type == "s"


def test_une_seule_apostrophe_retiree():
    lignes, _, _ = read_csv(ecrire_csv([["a", "b"], ["''=x", "''DEMO"]]))
    assert (lignes[0]["a"], lignes[0]["b"]) == ("'=x", "''DEMO")


# --- Les deux regles : cellule_sure (serveur) et ConvertTo-TexteSur (script Hyper-V) ---

COMMUNES = ["=x", "+x", "-x", "@x", "  =x", "\ufeff=x", " \ufeff @x", "\tDEMO", "\rDEMO", "\nDEMO", "DEMO", "'DEMO", "' DEMO",
            "O'Brien", "A=B", ""]
DIVERGENTES = ["'=x", "''+x", "'\ufeff@x"]  # le script ajoute une apostrophe de plus, pas le serveur


def regle_du_script():
    script = Path(__file__).resolve().parents[2] / "scripts" / "export_hyperv.ps1"
    if not script.parent.is_dir():
        pytest.skip("scripts/ absent de l'image backend")
    motif = re.search(r'if \(\$Texte -match "(.+?)"\)', script.read_text(encoding="ascii")).group(1)
    return lambda texte: "'" + texte if re.match(motif, texte) else texte


@pytest.mark.parametrize("valeur", COMMUNES)
def test_les_deux_regles_protegent_pareil_et_le_retrait_rend_la_valeur(valeur):
    script = regle_du_script()
    assert script(valeur) == cellule_sure(valeur)
    assert sans_protection(cellule_sure(valeur)) == valeur


@pytest.mark.parametrize("valeur", DIVERGENTES)
def test_divergence_connue_entre_les_deux_regles(valeur):
    script = regle_du_script()
    assert cellule_sure(valeur) == valeur
    assert script(valeur) == "'" + valeur
    assert sans_protection(script(valeur)) == valeur
    # Limite assumee : exportee par le serveur, une telle valeur perd son apostrophe (et reste neutralisee ensuite).
    assert sans_protection(cellule_sure(valeur)) == valeur[1:]
