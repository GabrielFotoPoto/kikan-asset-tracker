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

"""Import de fichier des machines virtuelles (lot A2) : lecture d'un export VMware (onglet vInfo) et tri, sans base.
Toutes les donnees sont fictives. ASCII."""
import ast
import datetime
import io
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import export_vmware_fictif
import pytest
from fastapi import HTTPException

from pydantic import ValidationError

from app import revues_rgpd_actions_regles as rgpd_regles
from app import audit_chaine, ordre_verrous, purge, vm_import, vm_service
from app.routers import rgpd

ENTETES = ["VM", "Powerstate", "Template", "CPUs", "Memory", "Host", "Cluster",
           "OS according to the configuration file", "OS according to the VMware Tools",
           "VM UUID", "SMBIOS UUID", "VI SDK Server", "VI SDK UUID"]
REMPLISSAGE = [f"Colonne {i}" for i in range(70)]  # pousse les identifiants au-dela de la 60e colonne


def ligne(nom="DEMO-SRV-01", uuid="demo-uuid-1", **autres):
    valeurs = {"VM": nom, "Powerstate": "poweredOn", "Template": False, "CPUs": 4, "Memory": 8192,
               "Host": "demo-hote-1", "Cluster": "DEMO-grappe",
               "OS according to the configuration file": "Debian (configuration)",
               "OS according to the VMware Tools": "Debian 13", "VM UUID": uuid, "SMBIOS UUID": "demo-smbios-1",
               "VI SDK Server": "demo-vcenter.exemple.test", "VI SDK UUID": "demo-vc-uuid"}
    valeurs.update(autres)
    return valeurs


def classeur(lignes, entetes=ENTETES, avant=REMPLISSAGE, feuille_avant=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    if feuille_avant:
        ws.title = feuille_avant
        ws.append(["autre"])
        ws = wb.create_sheet()
    ws.title = "vInfo"
    colonnes = entetes[:1] + avant + entetes[1:]
    ws.append(colonnes)
    for valeurs in lignes:
        ws.append([valeurs.get(c, "DEMO-remplissage") for c in colonnes])
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def test_identifiants_apres_la_60e_colonne():
    """Critere A-03."""
    lecture = vm_import.lire(classeur([ligne()]))
    vm = lecture.vms[0]
    assert (vm.cle, vm.uuid_materiel, lecture.vi_uuid) == ("demo-uuid-1", "demo-smbios-1", "demo-vc-uuid")


def test_champs_lus():
    vm = vm_import.lire(classeur([ligne()])).vms[0]
    assert (vm.nom, vm.etat, vm.systeme, vm.vcpu, vm.ram_mo, vm.hote, vm.grappe) == (
        "DEMO-SRV-01", "marche", "Debian 13", 4, 8192, "demo-hote-1", "DEMO-grappe")


def test_feuille_vinfo_meme_si_elle_n_est_pas_la_premiere():
    assert vm_import.lire(classeur([ligne()], feuille_avant="autre")).vms[0].nom == "DEMO-SRV-01"


@pytest.mark.parametrize("brut, attendu", [("8 192", 8192), ("8,192", 8192), ("8192.0", 8192), ("n/a", None), ("", None)])
def test_memoire(brut, attendu):
    assert vm_import.lire(classeur([ligne(Memory=brut)])).vms[0].ram_mo == attendu


def test_systeme_repli_sur_la_configuration_et_etats():
    lecture = vm_import.lire(classeur([
        ligne(**{"OS according to the VMware Tools": "", "Powerstate": "poweredOff"}),
        ligne("DEMO-SRV-02", "demo-uuid-2", Powerstate="suspended"),
        ligne("DEMO-SRV-03", "demo-uuid-3", Powerstate="?")]))
    assert lecture.vms[0].systeme == "Debian (configuration)"
    assert [v.etat for v in lecture.vms] == ["arret", "suspendue", "inconnu"]


def test_identifiant_de_repli_smbios_puis_nom():
    lecture = vm_import.lire(classeur([
        ligne(uuid=""), ligne("DEMO-SRV-02", "", **{"SMBIOS UUID": ""})]))
    assert [v.cle for v in lecture.vms] == ["demo-smbios-1", "nom:demo-srv-02"]


def test_modeles_ignores_et_lignes_refusees():
    """Critere A-11 : les deux lignes au meme identifiant sont refusees, numeros de ligne affiches."""
    lecture = vm_import.lire(classeur([
        ligne("DEMO-modele", "demo-uuid-m", Template=True),
        ligne(), ligne("DEMO-SRV-02", "demo-uuid-1"),
        ligne("", "demo-uuid-9"),
        ligne("DEMO-SRV-03", "demo-uuid-3")]))
    assert lecture.modeles == 1
    assert [v.nom for v in lecture.vms] == ["DEMO-SRV-03"]
    assert lecture.refusees == [{"ligne": 3, "motif": "identifiant_en_double"},
                                {"ligne": 4, "motif": "identifiant_en_double"},
                                {"ligne": 5, "motif": "sans_nom"}]
    assert lecture.cles_refusees == {"demo-uuid-1", "demo-uuid-9"}


@pytest.mark.parametrize("brut, code", [
    (b"nom;etat\n", 400),
    (b"PK\x03\x04pas un classeur", 400),
])
def test_fichier_illisible(brut, code):
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(brut)
    assert refus.value.status_code == code


def test_classeur_a_macros_refuse_avec_la_raison():
    sortie = io.BytesIO()
    with zipfile.ZipFile(sortie, "w") as archive:
        for nom in ("[Content_Types].xml", "xl/workbook.xml", "xl/vbaProject.bin"):
            archive.writestr(nom, "<x/>")
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(sortie.getvalue())
    assert "macros" in refus.value.detail


def test_sans_colonne_nom_ni_machine_ni_melange_de_vcenter():
    """Critere A-13."""
    for brut, code in ((classeur([ligne()], entetes=["Name"] + ENTETES[1:]), 422),
                       (classeur([]), 400),
                       (classeur([ligne(), ligne("DEMO-SRV-02", "demo-uuid-2", **{"VI SDK UUID": "demo-autre"})]), 400)):
        with pytest.raises(HTTPException) as refus:
            vm_import.lire(brut)
        assert refus.value.status_code == code


def connue(ident, cle, nom, **autres):
    valeurs = dict(id=ident, id_externe=cle, nom=nom, systeme="Debian 13", vcpu=4, ram_mo=8192, hote="demo-hote-1",
                   grappe="DEMO-grappe", etat="marche", disparue_le=None, vue_le=datetime.datetime(2026, 1, 1),
                   uuid_materiel="demo-smbios-1")
    valeurs.update(autres)
    return SimpleNamespace(**valeurs)


def trier(connues, lignes, complet=True, decisions=(), entetes=ENTETES):
    return vm_import.comparer(connues, vm_import.lire(classeur(lignes, entetes=entetes)), complet,
                              [vm_import.Decision(**d) for d in decisions])


def test_renommage_meme_identifiant_est_une_modification():
    """Critere A-04."""
    plan = trier([connue(1, "demo-uuid-1", "DEMO-SRV-01")], [ligne("DEMO-SRV-renomme")])
    assert (len(plan.nouvelles), len(plan.disparues), len(plan.modifiees)) == (0, 0, 1)
    assert plan.modifiees[0][2] == [{"champ": "nom", "avant": "DEMO-SRV-01", "apres": "DEMO-SRV-renomme"}]


def test_etat_et_hote_sont_mis_a_jour_sans_compter_comme_modifiee():
    plan = trier([connue(1, "demo-uuid-1", "DEMO-SRV-01", hote="demo-hote-9", etat="arret")], [ligne()])
    assert (len(plan.modifiees), plan.etat_hote, len(plan.inchangees)) == (0, 1, 1)


def test_disparues_seulement_si_le_fichier_est_complet():
    """Criteres A-06 et A-07."""
    connues = [connue(1, "demo-uuid-1", "DEMO-SRV-01"), connue(2, "demo-uuid-2", "DEMO-SRV-02"),
               connue(3, "demo-uuid-3", "DEMO-SRV-03")]
    assert [v.id for v in trier(connues, [ligne()]).disparues] == [2, 3]
    assert trier(connues, [ligne()], complet=False).disparues == []


def test_une_ligne_refusee_ne_fait_pas_disparaitre_la_vm():
    connues = [connue(2, "demo-uuid-2", "DEMO-SRV-02")]
    plan = trier(connues, [ligne(), ligne("", "demo-uuid-2")])
    assert plan.disparues == []


def test_reapparition():
    plan = trier([connue(1, "demo-uuid-1", "DEMO-SRV-01", disparue_le=datetime.datetime(2026, 1, 1))], [ligne()])
    assert [v.id for v, _ in plan.reapparues] == [1]


def test_confirmation_au_dela_de_20_pourcent_et_de_5_vm():
    """Critere A-08."""
    connues = [connue(i, f"demo-uuid-{i}", f"DEMO-SRV-{i}") for i in range(1, 49)]
    lignes = [ligne(f"DEMO-SRV-{i}", f"demo-uuid-{i}") for i in range(31, 49)]
    assert trier(connues, lignes).confirmation_requise
    assert not trier(connues[:8], lignes=[ligne("DEMO-SRV-1", "demo-uuid-1"), ligne("DEMO-SRV-2", "demo-uuid-2"),
                                          ligne("DEMO-SRV-3", "demo-uuid-3")]).confirmation_requise  # 5 disparues
    tout = [ligne(f"DEMO-SRV-{i}", f"demo-uuid-{i}") for i in range(7, 49)]
    assert not trier(connues, tout).confirmation_requise  # 6 sur 48 : sous les 20 %


DOUBLON = [ligne("demo-srv-01", "demo-uuid-neuf")]


def test_doublon_non_tranche_ignore_ou_nouveau():
    """Critere A-10 : sans choix il n'est pas importe, et la VM connue reste telle quelle."""
    connues = [connue(1, "demo-uuid-1", "DEMO-SRV-01")]
    plan = trier(connues, DOUBLON)
    assert (plan.nouvelles, plan.disparues, len(plan.doublons_a_decider)) == ([], [], 1)
    plan = trier(connues, DOUBLON, decisions=[{"cle": "demo-uuid-neuf", "choix": "ignorer"}])
    assert (plan.nouvelles, plan.disparues, plan.doublons_a_decider, plan.ignorees) == ([], [], [], 1)
    plan = trier(connues, DOUBLON, decisions=[{"cle": "demo-uuid-neuf", "choix": "nouvelle"}])
    assert (len(plan.nouvelles), [v.id for v in plan.disparues]) == (1, [1])


def test_un_homonyme_deja_apparie_n_est_pas_propose_comme_meme_vm():
    plan = trier([connue(1, "demo-uuid-1", "DEMO-SRV-01")], [ligne(), ligne("DEMO-SRV-01", "demo-uuid-neuf")])
    assert (plan.nouvelles, [d.candidates for d in plan.doublons_a_decider]) == ([], [[]])


def test_doublon_meme_vm():
    connues = [connue(1, "demo-uuid-1", "DEMO-SRV-01")]
    plan = trier(connues, DOUBLON, decisions=[{"cle": "demo-uuid-neuf", "choix": "meme"}])
    assert (plan.nouvelles, plan.disparues, [v.id for v, _, _ in plan.modifiees]) == ([], [], [1])


@pytest.mark.parametrize("decision", [
    {"cle": "demo-uuid-neuf", "choix": "meme", "vm_id": 99},
    {"cle": "demo-inconnu", "choix": "nouvelle"},
])
def test_decision_invalide(decision):
    with pytest.raises(HTTPException) as refus:
        trier([connue(1, "demo-uuid-1", "DEMO-SRV-01")], DOUBLON, decisions=[decision])
    assert refus.value.status_code == 422


def test_colonne_absente_ne_vide_pas_le_champ():
    entetes = [e for e in ENTETES if e != "Cluster"]
    plan = trier([connue(1, "demo-uuid-1", "DEMO-SRV-01")], [ligne()], entetes=entetes)
    assert plan.modifiees == []
    assert "grappe" not in vm_import.lire(classeur([ligne()], entetes=entetes)).champs


# --- Export fictif au format RVTools (backend/tests/export_vmware_fictif.py) ---

def test_export_fictif_complet():
    assert export_vmware_fictif.ENTETES.index("VM UUID") >= 60
    lecture = vm_import.lire(export_vmware_fictif.export(20))
    assert (lecture.modeles, lecture.absentes) == (1, [])
    assert [r["motif"] for r in lecture.refusees] == ["identifiant_en_double"] * 2
    assert len(lecture.vms) == 20 + export_vmware_fictif.CAS_PARTICULIERS - 3
    par_nom = {v.nom: v for v in lecture.vms}
    assert par_nom["DEMO-SRV-Comptabilit\u00e9-\u00e9t\u00e9"].grappe == "DEMO-Grappe d'\u00e9tude"
    assert {v.etat for v in lecture.vms} == {"marche", "arret", "suspendue"}
    assert any(v.cle.startswith("42000000") for v in lecture.vms) and any(v.cle.startswith("nom:") for v in lecture.vms)


def test_colonnes_en_plus_ou_dans_un_autre_ordre():
    reference = vm_import.lire(export_vmware_fictif.export(5))
    entetes = ["Colonne en plus"] + export_vmware_fictif.ENTETES[::-1] + ["Autre colonne"]
    assert vm_import.lire(export_vmware_fictif.export(5, entetes)).vms == reference.vms


def test_grand_export_sous_la_limite_de_l_ecran():
    brut = export_vmware_fictif.export(3000)
    assert len(brut) < 2 * 1024 * 1024
    assert len(vm_import.lire(brut).vms) == 3000 + export_vmware_fictif.CAS_PARTICULIERS - 3


def test_colonne_necessaire_absente_422_qui_la_nomme():
    entetes = [e for e in export_vmware_fictif.ENTETES if e != "VM"]
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(export_vmware_fictif.export(3, entetes))
    assert refus.value.status_code == 422 and "\u00ab VM \u00bb" in refus.value.detail


def test_sans_onglet_vinfo_le_refus_le_dit():
    wb = openpyxl.Workbook()
    wb.active.append(["Autre"])
    sortie = io.BytesIO()
    wb.save(sortie)
    with pytest.raises(HTTPException) as refus:
        vm_import.lire(sortie.getvalue())
    assert refus.value.status_code == 422 and "vInfo" in refus.value.detail and "\u00ab VM \u00bb" in refus.value.detail


def test_colonnes_facultatives_absentes_sont_nommees():
    absentes = ["CPUs", "Cluster", "VM UUID", "OS according to the VMware Tools", "OS according to the configuration file"]
    entetes = [e for e in export_vmware_fictif.ENTETES if e not in absentes]
    assert vm_import.lire(export_vmware_fictif.export(3, entetes)).absentes == [
        "CPUs", "Cluster", "OS according to the configuration file", "OS according to the VMware Tools", "VM UUID"]


def test_conservation_des_disparues_reglee_avec_les_durees_rgpd():
    """Meme ecran, memes bornes et meme refus de baisse par /v1 que les autres durees."""
    assert rgpd.RetentionSetting(mois=12, retention_vm_disparues_mois=120).retention_vm_disparues_mois == 120
    for hors_bornes in (0, 121):
        with pytest.raises(ValidationError):
            rgpd.RetentionSetting(mois=12, retention_vm_disparues_mois=hors_bornes)
    assert vm_service.RETENTION_KEY in rgpd_regles.CLES_CONSERVATION
    actuelles = {c: 12 for c in rgpd_regles.CHAMPS_CONSERVATION}
    nouvelles, modifies = rgpd_regles.conservation_demandee(actuelles, {"retention_vm_disparues_mois": 24})
    assert modifies == ["retention_vm_disparues_mois"] and nouvelles["retention_vm_disparues_mois"] == 24
    with pytest.raises(ValueError):
        rgpd_regles.conservation_demandee(actuelles, {"retention_vm_disparues_mois": 6})


def _numeros_de_verrou():
    """Constantes entieres des verrous consultatifs declares dans app/ : {numero: [fichier:nom]}."""
    numeros = {}
    for fichier in Path(vm_import.__file__).parent.rglob("*.py"):
        for noeud in ast.parse(fichier.read_text(encoding="utf-8")).body:
            if not isinstance(noeud, ast.Assign) or not re.search("VERROU|LOCK", noeud.targets[0].id if isinstance(
                    noeud.targets[0], ast.Name) else ""):
                continue
            for valeur in ast.walk(noeud.value):
                if isinstance(valeur, ast.Constant) and type(valeur.value) is int and valeur.value >= 1000:
                    numeros.setdefault(valeur.value, []).append(f"{fichier.name}:{noeud.targets[0].id}")
    return numeros


def test_aucun_numero_de_verrou_consultatif_en_double():
    numeros = _numeros_de_verrou()
    assert {vm_import.VERROU, audit_chaine.VERROU_CHAINE, purge.VERROU_PURGE_AUDIT} <= set(numeros)
    assert {n: ou for n, ou in numeros.items() if len(ou) > 1} == {}


def test_verrou_de_l_import_declare_dans_l_ordre_des_verrous():
    # 4_100_861 est pris par la veille CERT-FR.
    assert vm_import.VERROU == 4_100_871
    assert "4_100_871" in ordre_verrous.__doc__


@pytest.mark.parametrize("motif", ["classeur a macros", "classeur protege par mot de passe"])
def test_refus_de_classeur_sans_proposer_le_csv(motif):
    assert "CSV" not in vm_import._refus_classeur(motif.replace("protege", "prot\u00e9g\u00e9")).detail
