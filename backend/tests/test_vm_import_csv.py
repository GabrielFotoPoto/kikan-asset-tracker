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

"""Import CSV au modele Kikan et script d'export Hyper-V (lot A3), sans base. Donnees fictives. ASCII."""
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from app import vm_import

RACINE = Path(__file__).resolve().parents[2]
ENTETE = "nom;identifiant;type;etat;systeme;vcpu;ram_go;hote;grappe;gabarit"


def csv(*lignes, entete=ENTETE, encodage="utf-8-sig"):
    return "\r\n".join((entete,) + lignes).encode(encodage)


def test_csv_au_modele_kikan_lu():
    lu = vm_import.lire(csv("DEMO-SRV-01;demo-id-1;vm;marche;Debian 13;4;8;demo-hote-1;DEMO-grappe;",
                            "DEMO-CT-01;demo-id-2;conteneur;Arr\u00eat;;2;0,5;;;non"))
    premiere, seconde = lu.vms
    assert (premiere.cle, premiere.genre, premiere.etat, premiere.vcpu, premiere.ram_mo) == ("demo-id-1", "vm", "marche", 4, 8192)
    assert (seconde.genre, seconde.etat, seconde.systeme, seconde.ram_mo) == ("conteneur", "arret", None, 512)
    assert premiere.hote == "demo-hote-1" and premiere.grappe == "DEMO-grappe" and premiere.uuid_materiel is None
    assert lu.absentes == [] and lu.vi_uuid is None


@pytest.mark.parametrize("encodage", ["utf-8", "cp1252"])
def test_virgule_accents_et_entetes_en_majuscules(encodage):
    lu = vm_import.lire(csv("DEMO-Syst\u00e8me,en marche ?", entete="NOM,\u00c9tat", encodage=encodage))
    assert lu.vms[0].nom == "DEMO-Syst\u00e8me" and lu.vms[0].etat == "inconnu"


def test_sans_identifiant_le_nom_sert_de_cle():
    assert vm_import.lire(csv("DEMO-SRV-01", entete="nom")).vms[0].cle == "nom:demo-srv-01"


def test_colonnes_facultatives_absentes_signalees_et_non_touchees():
    lu = vm_import.lire(csv("DEMO-SRV-01;4", entete="nom;vcpu"))
    assert lu.champs == {"nom", "vcpu"}
    assert lu.absentes == ["identifiant", "type", "etat", "systeme", "ram_go", "hote", "grappe", "gabarit"]


def test_colonne_nom_absente_refusee_en_la_nommant():
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(csv("DEMO-SRV-01", entete="Machine"))
    assert refus.value.status_code == 422 and "nom" in refus.value.detail and "CSV" in refus.value.detail


def test_colonnes_en_plus_ignorees():
    lu = vm_import.lire(csv("192.0.2.7;DEMO-SRV-01;ZZ-annotation", entete="IP;nom;annotation"))
    assert "192.0.2.7" not in repr(lu.vms) and "ZZ-annotation" not in repr(lu.vms)


def test_gabarits_doublons_et_lignes_sans_nom():
    lu = vm_import.lire(csv("DEMO-GABARIT;g;;;;;;;;oui", ";x;;;;;;;;", "DEMO-A;d;;;;;;;;", "DEMO-B;d;;;;;;;;"))
    assert lu.modeles == 1 and lu.vms == []
    assert [(r["ligne"], r["motif"]) for r in lu.refusees] == [(3, "sans_nom"), (4, "identifiant_en_double"),
                                                             (5, "identifiant_en_double")]


@pytest.mark.parametrize("valeur,attendu", [("8", 8192), ("0.5", 512), ("1,5", 1536), ("", None), ("huit", None),
                                            ("-1", None), ("99999999", None)])
def test_memoire_en_go(valeur, attendu):
    assert vm_import.lire(csv(f"DEMO-SRV-01;{valeur}", entete="nom;ram_go")).vms[0].ram_mo == attendu


def test_apostrophe_de_protection_contre_les_formules_retiree():
    assert vm_import.lire(csv("'=DEMO", entete="nom")).vms[0].nom == "=DEMO"
    assert vm_import.lire(csv("'DEMO'", entete="nom")).vms[0].nom == "'DEMO'"


@pytest.mark.parametrize("brut,statut", [(b"nom\r\n", 400), (b"\x00\x01\x02binaire", 400),
                                         (b"nom\r\n\"" + b"a" * 200_000 + b"\"\r\n", 400)])
def test_fichiers_refuses(brut, statut):
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(brut)
    assert refus.value.status_code == statut


def test_trop_de_lignes(monkeypatch):
    monkeypatch.setattr(vm_import, "MAX_LIGNES", 2)
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(csv("a", "b", "c", entete="nom"))
    assert refus.value.status_code == 413


def _fichier_du_depot(chemin):
    fichier = RACINE / chemin
    if not fichier.parent.is_dir():
        pytest.skip(f"{chemin} absent de l'image backend")
    return fichier.read_bytes()


def test_modele_telechargeable_lisible_par_l_import():
    lu = vm_import.lire(_fichier_du_depot("frontend/public/modele-machines-virtuelles.csv"))
    assert len(lu.vms) == 2 and lu.absentes == [] and lu.refusees == []
    assert all(vm.nom.startswith("DEMO-") and vm.ram_mo and vm.vcpu for vm in lu.vms)


def test_script_hyper_v_en_lecture_seule():
    """Seules des commandes de lecture, plus l'ecriture du seul fichier CSV."""
    texte = _fichier_du_depot("scripts/export_hyperv.ps1").decode("ascii")
    code = re.sub(r"<#.*?#>|#[^\n]*", "", texte, flags=re.S)
    permises = {"Export-Csv", "ForEach-Object", "Where-Object", "Write-Host", "Test-Path",
                "Set-StrictMode", "ConvertTo-TexteSur"}
    commandes = set(re.findall(r"\b[A-Z][a-z]+-[A-Z][A-Za-z]+\b", code))
    assert {c for c in commandes if not c.startswith("Get-")} <= permises, commandes
    assert "Invoke-" not in code and not re.search(r"\.(Delete|Put|InvokeMethod|Create|SetInfo)\(", code)
    assert "-NoClobber" in code and "-Delimiter ';'" in code
