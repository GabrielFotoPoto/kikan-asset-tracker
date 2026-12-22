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

<#
.SYNOPSIS
Liste les machines virtuelles Hyper-V dans un fichier CSV a importer dans Kikan.

.DESCRIPTION
LECTURE SEULE : aucune machine n'est demarree, arretee ni modifiee. La seule ecriture est le fichier CSV demande,
jamais par-dessus un fichier existant. Aucun mot de passe n'est demande : le script lit avec les droits du compte qui
le lance. Ni adresses, ni notes, ni disques ne sont lus.

Sans -Serveur : tous les noeuds de la grappe si ce serveur en fait partie, sinon ce serveur. Si un serveur ne repond
pas, le script s'arrete sans ecrire : un fichier partiel ferait passer des machines pour disparues.

.EXAMPLE
.\export_hyperv.ps1 -Sortie .\machines.csv

.EXAMPLE
.\export_hyperv.ps1 -Serveur demo-hote-1,demo-hote-2 -Sortie .\machines.csv
#>
param(
    [string[]]$Serveur,
    [string]$Sortie = ".\machines-virtuelles-hyperv.csv"
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

if (Test-Path -LiteralPath $Sortie) { throw "Le fichier $Sortie existe deja : choisissez un autre nom." }

$grappe = ''
if (Get-Command Get-Cluster -ErrorAction SilentlyContinue) {
    $membre = Get-Cluster -ErrorAction SilentlyContinue
    if ($membre) { $grappe = $membre.Name }
}
if (-not $Serveur) {
    if ($grappe) { $Serveur = @(Get-ClusterNode | ForEach-Object { $_.Name }) } else { $Serveur = @($env:COMPUTERNAME) }
}

# Un texte commencant par = + - @ serait execute comme une formule par un tableur : Kikan retire l'apostrophe a l'import.
function ConvertTo-TexteSur([string]$Texte) {
    if ($Texte -match '^[=+\-@]') { return "'" + $Texte }
    return $Texte
}

# Nom du systeme invite, publie par les services d'integration. Vide si la machine est arretee ou ne le publie pas.
function Get-SystemeInvite([string]$Hote, [string]$Identifiant) {
    try {
        $echange = Get-CimInstance -ComputerName $Hote -Namespace 'root\virtualization\v2' `
            -ClassName Msvm_KvpExchangeComponent -Filter "SystemName='$Identifiant'"
        foreach ($element in $echange.GuestIntrinsicExchangeItems) {
            $valeurs = @{}
            foreach ($propriete in ([xml]$element).INSTANCE.PROPERTY) { $valeurs[$propriete.NAME] = $propriete.VALUE }
            if ($valeurs['Name'] -eq 'OSName') { return $valeurs['Data'] }
        }
    } catch {
        return ''
    }
    return ''
}

$etats = @{ 'Running' = 'marche'; 'Off' = 'arret'; 'Paused' = 'suspendue'; 'Saved' = 'suspendue' }

$lignes = @(foreach ($hote in $Serveur) {
    foreach ($vm in @(Get-VM -ComputerName $hote)) {
        $identifiant = $vm.Id.ToString()
        $etat = $etats[$vm.State.ToString()]
        if (-not $etat) { $etat = 'inconnu' }
        [pscustomobject]@{
            nom         = ConvertTo-TexteSur $vm.Name
            identifiant = $identifiant
            type        = 'vm'
            etat        = $etat
            systeme     = ConvertTo-TexteSur (Get-SystemeInvite $hote $identifiant)
            vcpu        = $vm.ProcessorCount
            ram_go      = [math]::Round($vm.MemoryStartup / 1GB, 3).ToString([cultureinfo]::InvariantCulture)
            hote        = $hote
            grappe      = $grappe
            gabarit     = 'non'
        }
    }
})

if ($lignes.Count -eq 0) { throw "Aucune machine virtuelle trouvee sur : $($Serveur -join ', ')." }
$lignes | Export-Csv -LiteralPath $Sortie -Delimiter ';' -NoTypeInformation -Encoding UTF8 -NoClobber
Write-Host "$($lignes.Count) machines virtuelles ecrites dans $Sortie"
