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
"""Export VMware entierement fictif, au format RVTools (onglet vInfo), pour les tests et les essais de l'import.

Usage :  python backend/tests/export_vmware_fictif.py sortie.xlsx [nombre_de_machines]

Cas couverts : identifiants apres la 60e colonne, machines eteintes et suspendues, modeles, noms en double, UUID vide ou en
double, accents, cellules vides. Aucune donnee reelle : noms DEMO-*, adresses reservees a la documentation. ASCII.
"""
import io
import sys

import openpyxl

AVANT = ["VM", "Powerstate", "Template", "SRM Placeholder", "Config status", "DNS Name", "Connection state", "Guest state",
         "Heartbeat", "Consolidation Needed", "PowerOn", "Suspend time", "Creation date", "Change Version", "CPUs",
         "Memory", "Active Memory", "NICs", "Disks", "Total disk capacity MiB", "Primary IP Address",
         "Network #1", "Network #2", "Network #3", "Network #4", "Resource pool", "Folder", "vApp", "DAS protection",
         "FT State", "Provisioned MiB", "In Use MiB", "Unshared MiB", "HA Restart Priority", "HA Isolation Response",
         "Cluster rules", "Cluster rule names", "Boot Required", "Boot delay", "Boot retry delay", "Boot retry enabled",
         "Boot BIOS setup", "Reboot PowerOff", "EFI Secure boot", "Firmware", "HW version", "HW upgrade status",
         "HW upgrade policy", "HW target", "Path", "Log directory", "Snapshot directory", "Suspend directory",
         "Annotation", "Datacenter", "Cluster", "Host", "OS according to the configuration file",
         "OS according to the VMware Tools", "VM ID"]
IDENTIFIANTS = ["SMBIOS UUID", "VM UUID", "VI SDK Server type", "VI SDK API Version", "VI SDK Server", "VI SDK UUID"]
ENTETES = AVANT + IDENTIFIANTS
ROLES = ["WEB", "APP", "BDD", "MAIL", "FICHIERS", "SUPERVISION", "SAUVEGARDE", "ANNUAIRE"]
SYSTEMES = ["Debian GNU/Linux 13 (64-bit)", "Ubuntu Linux (64-bit)", "Microsoft Windows Server 2025 (64-bit)",
            "Red Hat Enterprise Linux 10 (64-bit)"]
CAS_PARTICULIERS = 9  # lignes ajoutees apres les machines ordinaires


def machine(numero: int, **autres) -> dict:
    nom = f"DEMO-SRV-{ROLES[numero % len(ROLES)]}-{numero:04d}"
    valeurs = {
        "VM": nom, "Powerstate": "poweredOn", "Template": "False", "CPUs": 2 + 2 * (numero % 3),
        "Memory": 4096 * (1 + numero % 4), "DNS Name": f"{nom.lower()}.exemple.test", "Primary IP Address": "192.0.2.10",
        "Annotation": "annotation fictive a ne jamais importer", "Datacenter": "DEMO-datacenter", "Cluster": "DEMO-grappe",
        "Host": f"demo-hote-{numero % 4 + 1:02d}.exemple.test",
        "OS according to the configuration file": SYSTEMES[numero % len(SYSTEMES)],
        "OS according to the VMware Tools": SYSTEMES[numero % len(SYSTEMES)], "VM ID": f"vm-{numero}",
        "SMBIOS UUID": f"42000000-0000-0000-0000-{numero:012d}", "VM UUID": f"50000000-0000-0000-0000-{numero:012d}",
        "VI SDK Server": "demo-vcenter.exemple.test", "VI SDK UUID": "00000000-demo-0000-0000-000000000001",
    }
    valeurs.update(autres)
    return valeurs


def machines(nombre: int) -> list[dict]:
    """`nombre` machines ordinaires, puis les cas particuliers (numeros a partir de nombre + 1)."""
    lignes = [machine(i) for i in range(1, nombre + 1)]
    n = nombre
    return lignes + [
        machine(n + 1, Powerstate="poweredOff", **{"OS according to the VMware Tools": ""}),
        machine(n + 2, Powerstate="suspended"),
        machine(n + 3, VM="DEMO-MODELE-Debian", Template="True"),
        machine(n + 4, VM="DEMO-SRV-Comptabilit\u00e9-\u00e9t\u00e9", Cluster="DEMO-Grappe d'\u00e9tude"),
        machine(n + 5, VM=lignes[0]["VM"]),                                    # meme nom, identifiant different
        machine(n + 6, **{"VM UUID": ""}),                                     # repli sur SMBIOS UUID
        machine(n + 7, **{"VM UUID": "", "SMBIOS UUID": ""}),                  # repli sur le nom
        machine(n + 8, CPUs="", Memory="", Host="", Cluster="", **{"OS according to the configuration file": "",
                                                                    "OS according to the VMware Tools": ""}),
        machine(n + 9, **{"VM UUID": lignes[1]["VM UUID"]}),                   # identifiant en double
    ]


def classeur(lignes: list[dict], entetes: list[str] = ENTETES) -> bytes:
    wb = openpyxl.Workbook(write_only=True)
    feuille = wb.create_sheet("vInfo")
    feuille.append(entetes)
    for valeurs in lignes:
        feuille.append([valeurs.get(c, "") for c in entetes])
    for autre in ("vCPU", "vMemory", "vDisk", "vNetwork"):
        wb.create_sheet(autre).append(["VM"])
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def export(nombre: int = 20, entetes: list[str] = ENTETES) -> bytes:
    return classeur(machines(nombre), entetes)


if __name__ == "__main__":
    if not 2 <= len(sys.argv) <= 3:
        sys.exit(__doc__)
    with open(sys.argv[1], "xb") as fichier:  # ne remplace jamais un fichier existant
        fichier.write(export(int(sys.argv[2]) if len(sys.argv) == 3 else 20))
