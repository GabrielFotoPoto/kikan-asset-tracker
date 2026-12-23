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
import csv as _csv
import io
import json
import os
import re
import shutil
import subprocess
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


def test_octet_nul_au_dela_du_debut_refuse():
    brut = b"nom\r\n" + b"DEMO-A\r\n" * 1000 + b"DEMO-\x00B\r\n"
    assert brut.index(b"\x00") > 4096
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(brut)
    assert refus.value.status_code == 400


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
                "Set-StrictMode", "ConvertTo-TexteSur", "Move-Item", "Remove-Item"}
    commandes = set(re.findall(r"\b[A-Z][a-z]+-[A-Z][A-Za-z]+\b", code))
    assert {c for c in commandes if not c.startswith("Get-")} <= permises, commandes
    assert "Invoke-" not in code and not re.search(r"\.(Delete|Put|InvokeMethod|Create|SetInfo)\(", code)
    assert "-NoClobber" in code and "-Delimiter ';'" in code


# --- Neutralisation des formules et aller-retour ---

DANGEREUX = ["=1+1", "+x", "-x", "@x", "\t=x", "\r\n=x", "\n@x", "  =x", " \t -x", "'=x", "''+x", "\tDEMO",
             "\ufeff=x", "\ufeff+x", "\ufeff-x", "\ufeff@x", " \ufeff =x", "'\ufeff=x"]
INTACTS = ["'DEMO", "DEMO-'=x", "O'Brien", "' DEMO"]
_FORMULE = re.compile(r"^([\s\ufeff]*[=+\-@]|[\t\r\n])")


@pytest.mark.parametrize("valeur", DANGEREUX)
def test_apostrophe_de_protection_retiree_a_l_import(valeur):
    contenu = 'nom;systeme\r\n"\'%s";DEMO-OS' % valeur
    assert vm_import.lire(contenu.encode("utf-8")).vms[0].nom == valeur.strip()


@pytest.mark.parametrize("valeur", INTACTS)
def test_vraie_apostrophe_conservee(valeur):
    assert vm_import.lire(csv(valeur, entete="nom")).vms[0].nom == valeur


def test_colonnes_au_dela_de_la_limite_ignorees_comme_en_xlsx():
    remplissage = [f"c{i}" for i in range(vm_import.MAX_COLONNES - 1)]
    entete = ";".join(["nom", *remplissage, "vcpu"])
    lu = vm_import.lire(csv(";".join(["DEMO-A", *[""] * len(remplissage), "4"]), entete=entete))
    assert lu.vms[0].vcpu is None and "vcpu" in lu.absentes
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(csv("x", entete=";".join([*remplissage, "c", "nom"])))
    assert refus.value.status_code == 422


# --- Le script, execute avec des commandes Hyper-V simulees (si PowerShell est la) ---

POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
avec_powershell = pytest.mark.skipif(not POWERSHELL, reason="PowerShell absent : filet textuel seul")

SIMULATION = r'''
param([string]$Script, [string]$Donnees, [string]$Sortie, [string]$Panne = '')
$d = Get-Content -LiteralPath $Donnees -Raw -Encoding UTF8 | ConvertFrom-Json
function Get-Cluster { [pscustomobject]@{ Name = $d.grappe } }
function Get-ClusterNode { [pscustomobject]@{ Name = $d.hote } }
function Get-VM {
    param($ComputerName)
    $i = 0
    foreach ($v in $d.vms) {
        $i++
        [pscustomobject]@{ Id = "demo-$i"; Name = $v.nom; State = 'Running'; ProcessorCount = 2; MemoryStartup = 1GB }
    }
}
function Get-CimInstance {
    param($ComputerName, $Namespace, $ClassName, $Filter)
    $i = [int]($Filter -replace '\D', '')
    $xml = New-Object System.Xml.XmlDocument
    $racine = $xml.AppendChild($xml.CreateElement('INSTANCE'))
    foreach ($paire in @(@('Name', 'OSName'), @('Data', $d.vms[$i - 1].systeme))) {
        $p = $racine.AppendChild($xml.CreateElement('PROPERTY'))
        $p.SetAttribute('NAME', $paire[0])
        $v = $p.AppendChild($xml.CreateElement('VALUE'))
        $v.InnerText = $paire[1]
    }
    # Retours chariot en references : un analyseur XML normaliserait sinon les fins de ligne.
    [pscustomobject]@{ GuestIntrinsicExchangeItems = @($xml.OuterXml.Replace("`r", '&#13;')) }
}
if ($Panne) {
    function Export-Csv {
        param([Parameter(ValueFromPipeline = $true)]$InputObject, $LiteralPath, $Delimiter, [switch]$NoTypeInformation,
              $Encoding, [switch]$NoClobber)
        end {
            Set-Content -LiteralPath $LiteralPath -Value 'partiel'
            if ($Panne -eq 'coupure') { throw 'disque plein' }
            Set-Content -LiteralPath $Sortie -Value 'existant'
        }
    }
}
& $Script -Sortie $Sortie
'''


def _executer(dossier, fichier, *arguments):
    lanceur = dossier / fichier
    return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(lanceur), *arguments],
                          capture_output=True, timeout=120)


def _exporter(tmp_path, vms, hote="DEMO-hote", grappe="DEMO-grappe", panne=""):
    script = RACINE / "scripts" / "export_hyperv.ps1"
    _fichier_du_depot("scripts/export_hyperv.ps1")
    (tmp_path / "simulation.ps1").write_text(SIMULATION, encoding="ascii")
    donnees = tmp_path / "donnees.json"
    donnees.write_text(json.dumps({"hote": hote, "grappe": grappe, "vms": vms}), encoding="ascii")
    sortie = tmp_path / "export" / "machines.csv"
    sortie.parent.mkdir()
    fait = _executer(tmp_path, "simulation.ps1", "-Script", str(script), "-Donnees", str(donnees),
                     "-Sortie", str(sortie), *(["-Panne", panne] if panne else []))
    return fait, sortie


def test_powershell_present_en_integration_continue():
    """En CI, un PowerShell absent ferait sauter en silence les tests du script : il doit faire echouer le passage."""
    assert POWERSHELL or not os.environ.get("CI"), "pwsh absent en integration continue : script Hyper-V non teste"


@avec_powershell
def test_script_neutralise_toutes_les_colonnes_de_texte_et_l_import_rend_la_valeur(tmp_path):
    valeurs = DANGEREUX + INTACTS
    fait, sortie = _exporter(tmp_path, [{"nom": v, "systeme": v} for v in valeurs], hote="=DEMO-hote", grappe="\t@DEMO")
    assert fait.returncode == 0, fait.stderr
    brut = sortie.read_bytes()
    lignes = list(_csv.DictReader(io.StringIO(brut.decode("utf-8-sig"), newline=""), delimiter=";"))
    assert len(lignes) == len(valeurs)
    assert [c for ligne in lignes for c in ligne.values() if _FORMULE.match(c)] == []
    lu = vm_import.lire(brut)
    attendues = [v.strip() for v in valeurs]
    assert [vm.nom for vm in lu.vms] == attendues
    assert [vm.systeme for vm in lu.vms] == attendues
    assert {(vm.hote, vm.grappe) for vm in lu.vms} == {("=DEMO-hote", "@DEMO")}


@avec_powershell
def test_script_ecriture_coupee_aucun_fichier_laisse(tmp_path):
    fait, sortie = _exporter(tmp_path, [{"nom": "DEMO-A", "systeme": ""}], panne="coupure")
    assert fait.returncode != 0
    assert list(sortie.parent.iterdir()) == []


@avec_powershell
def test_script_n_ecrase_jamais_un_fichier_apparu_pendant_l_export(tmp_path):
    fait, sortie = _exporter(tmp_path, [{"nom": "DEMO-A", "systeme": ""}], panne="concurrence")
    assert fait.returncode != 0
    assert sortie.read_text(encoding="utf-8-sig").strip() == "existant"
    assert list(sortie.parent.iterdir()) == [sortie]


# --- Lecture seule : analyse de l'arbre syntaxique du script ---

ANALYSE = r'''
param([string]$Script)
$jetons = $null; $erreurs = $null
$arbre = [System.Management.Automation.Language.Parser]::ParseFile($Script, [ref]$jetons, [ref]$erreurs)
$noeuds = $arbre.FindAll({ $true }, $true)
$resultat = @{
    erreurs = @($erreurs | ForEach-Object { $_.Message })
    commandes = @($noeuds | Where-Object { $_ -is [System.Management.Automation.Language.CommandAst] } | ForEach-Object {
        @{ nom = [string]$_.GetCommandName(); texte = $_.Extent.Text; appel = [string]$_.InvocationOperator } })
    methodes = @($noeuds | Where-Object { $_ -is [System.Management.Automation.Language.InvokeMemberExpressionAst] } |
        ForEach-Object { [string]$_.Member.Extent.Text })
    redirections = @($noeuds | Where-Object { $_ -is [System.Management.Automation.Language.RedirectionAst] } |
        ForEach-Object { $_.Extent.Text })
    proprietes_ecrites = @($noeuds | Where-Object {
        $_ -is [System.Management.Automation.Language.AssignmentStatementAst] -and
        $_.Left -is [System.Management.Automation.Language.MemberExpressionAst] } | ForEach-Object { $_.Extent.Text })
}
$resultat | ConvertTo-Json -Depth 4
'''

LECTURES = {"Get-Cluster", "Get-ClusterNode", "Get-Command", "Get-VM", "Get-CimInstance", "Test-Path"}
NEUTRES = {"Set-StrictMode", "ForEach-Object", "Where-Object", "Write-Host", "ConvertTo-TexteSur", "Get-SystemeInvite"}
# Les seules commandes qui ecrivent, avec leurs arguments exacts.
ECRITURES = {
    "Export-Csv -LiteralPath $temporaire -Delimiter ';' -NoTypeInformation -Encoding UTF8 -NoClobber",
    "Move-Item -LiteralPath $temporaire -Destination $Sortie",
    "Remove-Item -LiteralPath $temporaire",
}
METHODES = {"ToString", "Round", "NewGuid"}


def _interdits(tmp_path, texte):
    (tmp_path / "analyse.ps1").write_text(ANALYSE, encoding="ascii")
    (tmp_path / "cible.ps1").write_bytes(texte.replace("\r\n", "\n").encode("ascii"))
    fait = _executer(tmp_path, "analyse.ps1", "-Script", str(tmp_path / "cible.ps1"))
    assert fait.returncode == 0, fait.stderr
    r = json.loads(fait.stdout.decode("utf-8", errors="replace"))
    hors = list(r["erreurs"]) + list(r["redirections"]) + list(r["proprietes_ecrites"])
    hors += [m for m in r["methodes"] if m not in METHODES]
    hors += [c["texte"] for c in r["commandes"]
             if c["appel"] != "Unknown" or (c["nom"] not in LECTURES | NEUTRES and c["texte"] not in ECRITURES)]
    return hors


@avec_powershell
def test_script_lecture_seule_par_l_arbre_syntaxique(tmp_path):
    assert _interdits(tmp_path, _fichier_du_depot("scripts/export_hyperv.ps1").decode("ascii")) == []


@avec_powershell
@pytest.mark.parametrize("ajout", [
    "Stop-VM -Name demo", "stop-vm demo", "& $commande", ". .\\autre.ps1", "$vm.Stop()", "'x' > fichier.txt",
    "$vm.Name = 'x'", "Remove-Item -LiteralPath $Sortie", "[IO.File]::Delete('x')", "iex 'x'",
])
def test_analyse_refuse_une_ecriture_ajoutee(tmp_path, ajout):
    hors = _interdits(tmp_path, _fichier_du_depot("scripts/export_hyperv.ps1").decode("ascii") + "\n" + ajout + "\n")
    assert len(hors) >= 1 and all(element in ajout for element in hors), hors
