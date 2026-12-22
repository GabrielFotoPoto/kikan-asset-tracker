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

"""Codes d'erreur de l'inventaire des machines virtuelles (vm_service.py)."""

import re

CODES: dict[str, str] = {
    "Machine virtuelle introuvable": "vm_introuvable",
    "Source de machines virtuelles introuvable": "vm_source_introuvable",
    "Seule une machine virtuelle disparue peut être supprimée": "vm_presente_non_supprimable",
    "L'import de machines virtuelles attend un classeur Excel (.xlsx).": "vm_import_xlsx_attendu",
    "Colonne « VM » introuvable : déposez un export VMware (onglet vInfo).": "vm_import_colonne_nom",
    "Onglet « vInfo » introuvable, et pas de colonne « VM » dans le premier onglet : déposez un export VMware.": "vm_import_onglet_vinfo",
    "Aucune machine virtuelle dans le fichier.": "vm_import_aucune_machine",
    "Trop de lignes dans le fichier.": "vm_import_trop_de_lignes",
    "Le fichier mélange plusieurs vCenter : exportez-les un par un.": "vm_import_plusieurs_vcenter",
    "Le fichier ou les machines ont changé depuis l'aperçu : refaites l'aperçu.": "vm_import_apercu_perime",
    "Trop de machines disparaîtraient : confirmez explicitement.": "vm_import_confirmation",
    "Choisissez la source du fichier ou donnez-lui un nom.": "vm_import_source_requise",
    "Ce fichier appartient à une source déjà connue : importez-le dans celle-ci.": "vm_import_source_reconnue",
    "Ce fichier vient d'un autre vCenter que la source choisie.": "vm_import_source_differente",
    "Ce nom de source est déjà pris.": "vm_import_nom_pris",
    "Décision de doublon invalide.": "vm_import_decision_invalide",
    "Fichier : encodage base64 invalide.": "vm_import_base64",
    "Les classeurs avec macros sont refusés : enregistrez-les en .xlsx sans macro.": "vm_import_macros",
    "Format Excel ancien (.xls) ou classeur protégé par mot de passe : enregistrez-le en .xlsx sans mot de passe.": (
        "vm_import_mot_de_passe"
    ),
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Fichier de machines virtuelles trop volumineux \(maximum \d+ Mo\)$"), "vm_import_fichier_trop_volumineux"),
)
