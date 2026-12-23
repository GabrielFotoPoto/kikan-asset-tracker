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

"""Import d'un export VMware (onglet vInfo) dans l'inventaire des machines virtuelles (lot A2), commun a l'ecran et a /v1.

Trois temps : lire le classeur (liste blanche de colonnes : ni adresse, ni annotation, ni disque), trier par rapport a la
source (`comparer`, sans base), puis montrer (`apercu`) ou ecrire (`importer`). L'empreinte rendue par l'apercu lie la
validation au fichier et a l'etat de la source : si l'un change, l'import est refuse.

Un import ne supprime jamais de VM : une absente d'un fichier complet est marquee disparue (la purge est a part).
Aucun nom de machine ni de source ne va dans le journal ni dans l'historique : des nombres seulement.
"""
import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import func, text
from sqlmodel import Session, select

from . import vm_service, xlsx_io
from .importer import read_csv, replier
from .models import Asset, HorodatageUTC, IntegrationRun, MachineVirtuelle, VmSource, utcnow
from .scope import Scope

VERROU = 4_100_871  # un import de VM a la fois (la creation d'une source n'a pas d'autre cle unique que son nom)
MAX_COLONNES = 300  # les identifiants VMware sont apres la 60e colonne
MAX_LIGNES = 20_000
FEUILLE = "vInfo"
PART_DISPARUES = 0.2
MIN_DISPARUES = 5
MAX_DETAILS = 1000  # lignes detaillees renvoyees (les compteurs restent exacts)
MAX_OCTETS_API = 2 * 1024 * 1024

FICHIER_ILLISIBLE = "L'import de machines virtuelles attend un classeur Excel (.xlsx) ou un fichier CSV au modèle Kikan."
SANS_COLONNE_CSV = "Colonne « nom » introuvable dans le fichier CSV : utilisez le modèle CSV de Kikan."
SANS_COLONNE_NOM = "Colonne « VM » introuvable : déposez un export VMware (onglet vInfo)."
SANS_ONGLET_VINFO = "Onglet « vInfo » introuvable, et pas de colonne « VM » dans le premier onglet : déposez un export VMware."
AUCUNE_VM = "Aucune machine virtuelle dans le fichier."
TROP_DE_LIGNES = "Trop de lignes dans le fichier."
PLUSIEURS_VCENTER = "Le fichier mélange plusieurs vCenter : exportez-les un par un."
FICHIER_CHANGE = "Le fichier ou les machines ont changé depuis l'aperçu : refaites l'aperçu."
CONFIRMATION_REQUISE = "Trop de machines disparaîtraient : confirmez explicitement."
SOURCE_A_CHOISIR = "Choisissez la source du fichier ou donnez-lui un nom."
SOURCE_RECONNUE = "Ce fichier appartient à une source déjà connue : importez-le dans celle-ci."
SOURCE_DIFFERENTE = "Ce fichier vient d'un autre vCenter que la source choisie."
NOM_PRIS = "Ce nom de source est déjà pris."
DECISION_INVALIDE = "Décision de doublon invalide."
BASE64_INVALIDE = "Fichier : encodage base64 invalide."

CHAMPS_COMPARES = ("nom", "systeme", "vcpu", "ram_mo", "grappe")
COLONNES = {
    "nom": "vm", "etat": "powerstate", "modele": "template", "vcpu": "cpus", "ram_mo": "memory", "hote": "host",
    "grappe": "cluster", "os_config": "os according to the configuration file",
    "os_outils": "os according to the vmware tools", "vm_uuid": "vm uuid", "smbios": "smbios uuid",
    "vi_serveur": "vi sdk server", "vi_uuid": "vi sdk uuid",
}
# Colonnes facultatives, sous le nom que porte l'export : leur absence est signalee dans l'apercu.
COLONNES_ATTENDUES = ("Powerstate", "Template", "CPUs", "Memory", "Host", "Cluster", "OS according to the configuration file",
                      "OS according to the VMware Tools", "VM UUID", "SMBIOS UUID", "VI SDK Server", "VI SDK UUID")
ETATS = {"poweredon": "marche", "poweredoff": "arret", "suspended": "suspendue"}
_MILLIERS = re.compile(r"^\d{1,3}([ \u00a0\u202f,.]\d{3})+$")
_ENTIER = re.compile(r"^\d+(\.0+)?$")
_DECIMAL = re.compile(r"^\d{1,7}(\.\d+)?$")
# Modele CSV de Kikan (frontend/public/modele-machines-virtuelles.csv, scripts/export_hyperv.ps1) : champ lu -> colonne.
COLONNES_CSV = {"nom": "nom", "vm_uuid": "identifiant", "genre": "type", "etat": "etat", "systeme": "systeme",
                "vcpu": "vcpu", "ram_mo": "ram_go", "hote": "hote", "grappe": "grappe", "modele": "gabarit"}
ETATS_CSV = {"marche": "marche", "arret": "arret", "suspendue": "suspendue"}


# --- Lecture ---

@dataclass(frozen=True)
class VmLue:
    ligne: int
    cle: str
    uuid_materiel: Optional[str]
    nom: str
    etat: str
    systeme: Optional[str]
    vcpu: Optional[int]
    ram_mo: Optional[int]
    hote: Optional[str]
    grappe: Optional[str]
    genre: str = "vm"


@dataclass
class Lecture:
    vms: list[VmLue]
    champs: set[str]  # champs dont la colonne est presente : les autres ne sont pas touches
    refusees: list[dict]
    cles_refusees: set[str]
    modeles: int
    vi_uuid: Optional[str]
    vi_serveur: Optional[str]
    absentes: list[str]


def _borne(valeur: str, maximum: int) -> Optional[str]:
    return valeur.replace("\x00", "").strip()[:maximum] or None


def _entier(valeur: str, maximum: int) -> Optional[int]:
    valeur = valeur.strip()
    if _MILLIERS.match(valeur):
        valeur = re.sub(r"\D", "", valeur)
    if not _ENTIER.match(valeur):
        return None
    nombre = int(valeur.split(".")[0])
    return nombre if nombre <= maximum else None


def _cle(vm_uuid: Optional[str], smbios: Optional[str], nom: Optional[str]) -> Optional[str]:
    """Identifiant dans la source : UUID de la VM, a defaut UUID materiel, a defaut le nom (hache s'il est trop long)."""
    if vm_uuid or smbios:
        return vm_uuid or smbios
    if not nom:
        return None
    nom = nom.casefold()
    return f"nom:{nom}" if len(nom) <= 96 else f"nom-sha256:{hashlib.sha256(nom.encode()).hexdigest()}"


def _refus_classeur(motif: str) -> HTTPException:
    """Raison du refus, en message litteral : chacun a son code d'erreur."""
    if "macros" in motif:
        return HTTPException(400, "Les classeurs avec macros sont refusés : enregistrez-les en .xlsx sans macro, ou en CSV.")
    if "liens vers" in motif:
        return HTTPException(
            400, "Le classeur contient des liens vers d'autres fichiers : collez les valeurs puis enregistrez-le.")
    if "mot de passe" in motif:
        return HTTPException(400, "Format Excel ancien (.xls) ou classeur protégé par mot de passe : "
                                  "enregistrez-le en .xlsx sans mot de passe, ou en CSV.")
    if "volumineuse" in motif:
        return HTTPException(400, "Classeur refusé (archive anormalement volumineuse).")
    return HTTPException(400, "Classeur Excel illisible ou corrompu.")


def _feuille_vinfo(raw: bytes) -> tuple[list[dict], list[str], dict]:
    try:
        return xlsx_io.read_xlsx(raw, MAX_LIGNES, max_colonnes=MAX_COLONNES, feuille=FEUILLE)
    except xlsx_io.XlsxError as exc:
        raise _refus_classeur(str(exc)) from exc


@dataclass
class _Tableau:
    """Lignes d'un fichier, ramenees aux memes champs quel que soit le format."""
    lignes: list[dict]  # champ -> texte brut
    numeros: list[int]
    colonnes: set[str]
    absentes: list[str]


def _tableau(lignes: list[dict], numeros: list[int], entetes: list[str], attendues: dict[str, str],
             signalees: tuple[str, ...]) -> _Tableau:
    par_nom = {replier(entete): entete for entete in entetes}
    colonnes = {champ: par_nom[replier(nom)] for champ, nom in attendues.items() if replier(nom) in par_nom}
    return _Tableau(lignes=[{champ: ligne.get(entete) or "" for champ, entete in colonnes.items()} for ligne in lignes],
                    numeros=numeros, colonnes=set(colonnes),
                    absentes=[nom for nom in signalees if replier(nom) not in par_nom])


def _export_vmware(raw: bytes) -> _Tableau:
    lignes, entetes, infos = _feuille_vinfo(raw)
    tableau = _tableau(lignes, infos["numeros_lignes"], entetes, COLONNES, COLONNES_ATTENDUES)
    if "nom" not in tableau.colonnes:
        raise HTTPException(422, SANS_COLONNE_NOM if infos["feuille"] == FEUILLE else SANS_ONGLET_VINFO)
    for ligne in tableau.lignes:
        ligne["etat"] = ETATS.get(ligne.get("etat", "").strip().casefold(), "inconnu")
        ligne["systeme"] = ligne.get("os_outils", "").strip() or ligne.get("os_config", "")
        ligne["genre"] = "vm"
    if tableau.colonnes & {"os_config", "os_outils"}:
        tableau.colonnes.add("systeme")
    tableau.colonnes -= {"os_config", "os_outils"}
    return tableau


def _memoire_mo(gigaoctets: str) -> str:
    """Go du modele CSV vers les Mo gardes en base ; vide si la valeur n'est pas un nombre positif."""
    valeur = gigaoctets.strip().replace(",", ".")
    return str(round(float(valeur) * 1024)) if _DECIMAL.match(valeur) else ""


# Meme regle que ConvertTo-TexteSur (scripts/export_hyperv.ps1).
_PROTEGE = re.compile(r"'(?='*([\s\ufeff]*[=+\-@]|[\t\r\n]))")


def _sans_protection(valeur: str) -> str:
    """Retire l'apostrophe que le script d'export ajoute devant un texte qu'un tableur prendrait pour une formule."""
    return valeur[1:] if _PROTEGE.match(valeur) else valeur


def _modele_csv(raw: bytes) -> _Tableau:
    try:
        lignes, entetes, _ = read_csv(raw)
    except (ValueError, csv.Error) as exc:
        raise HTTPException(400, FICHIER_ILLISIBLE) from exc
    if len(lignes) > MAX_LIGNES:
        raise HTTPException(413, TROP_DE_LIGNES)
    remplies = [(numero, ligne) for numero, ligne in enumerate(lignes, start=2) if any(ligne.values())]
    tableau = _tableau([ligne for _, ligne in remplies], [numero for numero, _ in remplies], entetes[:MAX_COLONNES],
                       COLONNES_CSV, tuple(COLONNES_CSV.values())[1:])
    if "nom" not in tableau.colonnes:
        raise HTTPException(422, SANS_COLONNE_CSV)
    for ligne in tableau.lignes:
        ligne.update({champ: _sans_protection(valeur) for champ, valeur in ligne.items()})
        ligne["etat"] = ETATS_CSV.get(replier(ligne.get("etat", "")), "inconnu")
        ligne["genre"] = "conteneur" if replier(ligne.get("genre", "")) == "conteneur" else "vm"
        ligne["ram_mo"] = _memoire_mo(ligne.get("ram_mo", ""))
    return tableau


def lire(raw: bytes) -> Lecture:
    """Export VMware (.xlsx) ou fichier CSV au modele Kikan."""
    classeur = xlsx_io.is_xlsx(raw) or xlsx_io.is_legacy_office(raw)
    tableau = _export_vmware(raw) if classeur else _modele_csv(raw)
    lignes = tableau.lignes
    if len(lignes) > MAX_LIGNES:
        raise HTTPException(413, TROP_DE_LIGNES)

    def cellule(ligne: dict, champ: str, maximum: int = 200) -> Optional[str]:
        return _borne(ligne.get(champ, ""), maximum)

    for champ in ("vi_uuid", "vi_serveur"):
        if len({cellule(ligne, champ) for ligne in lignes} - {None}) > 1:
            raise HTTPException(400, PLUSIEURS_VCENTER)

    vms, sans_nom, cles_refusees, modeles = [], [], set(), 0
    for numero, ligne in zip(tableau.numeros, lignes):
        if (cellule(ligne, "modele") or "").casefold() in ("oui", "true", "1"):
            modeles += 1
            continue
        nom = cellule(ligne, "nom")
        uuid_materiel = cellule(ligne, "smbios", 100)
        cle = _cle(cellule(ligne, "vm_uuid", 100), uuid_materiel, nom)
        if not nom:
            sans_nom.append({"ligne": numero, "motif": "sans_nom"})
            cles_refusees.update({cle} - {None})
            continue
        vms.append(VmLue(
            ligne=numero, cle=cle, uuid_materiel=uuid_materiel, nom=nom,
            etat=ligne["etat"], genre=ligne["genre"], systeme=cellule(ligne, "systeme"),
            vcpu=_entier(cellule(ligne, "vcpu") or "", 100_000),
            ram_mo=_entier(cellule(ligne, "ram_mo") or "", 2_147_483_647),
            hote=cellule(ligne, "hote"), grappe=cellule(ligne, "grappe")))

    compte: dict[str, int] = {}
    for vm in vms:
        compte[vm.cle] = compte.get(vm.cle, 0) + 1
    doubles = [{"ligne": vm.ligne, "motif": "identifiant_en_double"} for vm in vms if compte[vm.cle] > 1]
    cles_refusees.update(cle for cle, nombre in compte.items() if nombre > 1)
    vms = [vm for vm in vms if compte[vm.cle] == 1]
    if not vms and not doubles and not sans_nom:
        raise HTTPException(400, AUCUNE_VM)

    premiere = lignes[0] if lignes else {}
    return Lecture(vms=vms, champs=tableau.colonnes, refusees=sorted(doubles + sans_nom, key=lambda r: r["ligne"]),
                   cles_refusees=cles_refusees, modeles=modeles,
                   vi_uuid=next((v for v in (cellule(x, "vi_uuid", 100) for x in lignes) if v), None),
                   vi_serveur=cellule(premiere, "vi_serveur", 120),
                   absentes=tableau.absentes)


# --- Tri ---

class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cle: str = Field(min_length=1, max_length=100)
    choix: Literal["meme", "nouvelle", "ignorer"]
    vm_id: Optional[int] = Field(default=None, ge=1, le=2_147_483_647)


@dataclass
class Doublon:
    lue: VmLue
    candidates: list
    choix: Optional[str]


@dataclass
class Plan:
    nouvelles: list = field(default_factory=list)      # VmLue
    modifiees: list = field(default_factory=list)      # (vm, VmLue, changements)
    inchangees: list = field(default_factory=list)     # (vm, VmLue)
    reapparues: list = field(default_factory=list)     # (vm, VmLue), aussi dans modifiees ou inchangees
    disparues: list = field(default_factory=list)      # vm
    doublons: list = field(default_factory=list)       # Doublon
    etat_hote: int = 0
    ignorees: int = 0
    confirmation_requise: bool = False

    @property
    def doublons_a_decider(self) -> list:
        return [d for d in self.doublons if d.choix is None]


def _apparier(plan: Plan, vm, lue: VmLue, champs: set[str]) -> None:
    changements = [{"champ": champ, "avant": getattr(vm, champ), "apres": getattr(lue, champ)}
                   for champ in CHAMPS_COMPARES if champ in champs and getattr(vm, champ) != getattr(lue, champ)]
    if any(champ in champs and getattr(vm, champ) != getattr(lue, champ) for champ in ("etat", "hote")):
        plan.etat_hote += 1
    if changements:
        plan.modifiees.append((vm, lue, changements))
    else:
        plan.inchangees.append((vm, lue))
    if vm.disparue_le is not None:
        plan.reapparues.append((vm, lue))


def _cible(doublon: Doublon, decision: Decision, prises: set[int]):
    libres = [vm for vm in doublon.candidates if vm.id not in prises]
    if decision.vm_id is not None:
        libres = [vm for vm in libres if vm.id == decision.vm_id]
    if len(libres) != 1:
        raise HTTPException(422, DECISION_INVALIDE)
    return libres[0]


def comparer(connues: list, lecture: Lecture, complet: bool, decisions: list[Decision]) -> Plan:
    plan = Plan()
    par_cle = {vm.id_externe: vm for vm in connues}
    par_nom: dict[str, list] = {}
    for vm in connues:
        par_nom.setdefault(vm.nom.casefold(), []).append(vm)
    prises: set[int] = set()
    restantes = []
    for lue in lecture.vms:
        vm = par_cle.get(lue.cle)
        if vm is None:
            restantes.append(lue)
        else:
            prises.add(vm.id)
            _apparier(plan, vm, lue, lecture.champs)

    choix = {d.cle: d for d in decisions}
    retenues: set[int] = set()  # candidates d'un doublon non tranche ou ignore : ni modifiees ni disparues
    appariees = frozenset(prises)  # reconnues par leur identifiant : jamais proposees comme « meme VM »
    for lue in restantes:
        homonymes = par_nom.get(lue.nom.casefold(), [])
        if not homonymes:
            plan.nouvelles.append(lue)
            continue
        candidates = [vm for vm in homonymes if vm.id not in appariees]
        decision = choix.pop(lue.cle, None)
        doublon = Doublon(lue, candidates, decision.choix if decision else None)
        plan.doublons.append(doublon)
        if decision is None or decision.choix == "ignorer":
            retenues.update(vm.id for vm in candidates)
            plan.ignorees += decision is not None
        elif decision.choix == "nouvelle":
            plan.nouvelles.append(lue)
        else:
            vm = _cible(doublon, decision, prises)
            prises.add(vm.id)
            _apparier(plan, vm, lue, lecture.champs)
    if choix:
        raise HTTPException(422, DECISION_INVALIDE)

    if complet:
        plan.disparues = [vm for vm in connues if vm.disparue_le is None and vm.id not in prises | retenues
                          and vm.id_externe not in lecture.cles_refusees]
    presentes = sum(vm.disparue_le is None for vm in connues)
    plan.confirmation_requise = len(plan.disparues) > max(MIN_DISPARUES, PART_DISPARUES * presentes)
    return plan


# --- Demande et reponse ---

class Demande(BaseModel):
    source_id: Optional[int] = Field(default=None, ge=1, le=2_147_483_647)
    source_nom: Optional[str] = Field(default=None, max_length=120)
    complet: bool = True
    confirmer_disparitions: bool = False
    decisions: list[Decision] = Field(default_factory=list, max_length=5000)
    attendu: Optional[str] = Field(default=None, max_length=64)


DECISIONS = TypeAdapter(list[Decision])


def lire_decisions(brut: Optional[str]) -> list[Decision]:
    """Decisions envoyees par l'ecran dans un champ de formulaire (JSON)."""
    try:
        return DECISIONS.validate_json(brut) if brut else []
    except ValidationError as exc:
        raise HTTPException(422, DECISION_INVALIDE) from exc


class SourceImportOut(BaseModel):
    id: Optional[int] = Field(description="Vide : la source sera creee")
    nom: Optional[str]
    reconnue: bool = Field(default=False, description="Reconnue par l'identifiant du vCenter lu dans le fichier")


class SourceChoixOut(BaseModel):
    id: int
    nom: str


class CompteImportOut(BaseModel):
    lues: int
    nouvelles: int
    modifiees: int
    inchangees: int
    etat_hote: int = Field(description="VM dont l'etat ou l'hote change (hors « modifiee »)")
    disparues: int
    reapparues: int
    doublons_a_decider: int
    ignorees: int
    refusees: int
    modeles_ignores: int


class NouvelleOut(BaseModel):
    nom: str
    systeme: Optional[str]
    vcpu: Optional[int]
    ram_mo: Optional[int]


class ChangementOut(BaseModel):
    champ: str
    avant: str | int | None
    apres: str | int | None


class ModifieeOut(BaseModel):
    vm_id: int
    nom: str
    changements: list[ChangementOut]


class DisparueOut(BaseModel):
    vm_id: int
    nom: str


class CandidateOut(BaseModel):
    vm_id: int
    systeme: Optional[str] = None
    vue_le: Optional[HorodatageUTC] = None
    disparue_le: Optional[HorodatageUTC] = None


class DoublonOut(BaseModel):
    cle: str
    ligne: int
    nom: str
    choix: Optional[str]
    candidates: list[CandidateOut]


class RefuseeOut(BaseModel):
    ligne: int
    motif: str = Field(description="sans_nom ou identifiant_en_double")


class ImportVmOut(BaseModel):
    simulation: bool
    empreinte: str = Field(description="A renvoyer dans `attendu` pour valider exactement cet apercu")
    complet: bool
    confirmation_requise: bool
    colonnes_absentes: list[str] = Field(description="Colonnes facultatives non trouvees : leurs champs ne changent pas")
    source: SourceImportOut
    sources: list[SourceChoixOut] = Field(description="Sources existantes compatibles avec le fichier")
    compte: CompteImportOut
    nouvelles: list[NouvelleOut]
    modifiees: list[ModifieeOut]
    disparues: list[DisparueOut]
    doublons: list[DoublonOut]
    refusees: list[RefuseeOut]
    avertissements_materiel: list[str] = Field(description="Noms de nouvelles VM identiques a l'identifiant d'un materiel")


# --- Source, apercu, ecriture ---

def _compatibles(session: Session, vi_uuid: Optional[str]) -> list[VmSource]:
    sources = session.exec(select(VmSource).where(VmSource.genre == "fichier").order_by(func.lower(VmSource.nom))).all()
    return [s for s in sources if not (vi_uuid and s.ref_externe and s.ref_externe != vi_uuid)]


def _nom_libre(session: Session, nom: str) -> str:
    nom = nom.replace("\x00", "").strip()
    if not nom:
        raise HTTPException(422, SOURCE_A_CHOISIR)
    if session.exec(select(VmSource.id).where(func.lower(VmSource.nom) == nom.lower())).first():
        raise HTTPException(409, NOM_PRIS)
    return nom


def _source(session: Session, lecture: Lecture, demande: Demande, ecriture: bool) -> tuple[Optional[VmSource], str, bool]:
    """(source existante ou None, nom, reconnue). En apercu, la seule source compatible est preselectionnee."""
    reconnue = lecture.vi_uuid and session.exec(
        select(VmSource).where(VmSource.ref_externe == lecture.vi_uuid)).first()
    if reconnue:
        if demande.source_nom or demande.source_id not in (None, reconnue.id):
            raise HTTPException(409, SOURCE_RECONNUE)
        return reconnue, reconnue.nom, True
    if demande.source_id is not None:
        source = session.get(VmSource, demande.source_id)
        if not source:
            raise HTTPException(404, vm_service.SOURCE_INTROUVABLE)
        if source.genre != "fichier" or (lecture.vi_uuid and source.ref_externe and source.ref_externe != lecture.vi_uuid):
            raise HTTPException(409, SOURCE_DIFFERENTE)
        return source, source.nom, False
    if demande.source_nom is not None:
        return None, _nom_libre(session, demande.source_nom), False
    if ecriture:
        raise HTTPException(422, SOURCE_A_CHOISIR)
    compatibles = _compatibles(session, lecture.vi_uuid)
    if len(compatibles) == 1:
        return compatibles[0], compatibles[0].nom, False
    return None, lecture.vi_serveur or "", False


def _connues(session: Session, source: Optional[VmSource], verrou: bool) -> list[MachineVirtuelle]:
    if source is None:
        return []
    requete = select(MachineVirtuelle).where(MachineVirtuelle.source_id == source.id).order_by(MachineVirtuelle.id)
    return session.exec(requete.with_for_update() if verrou else requete).all()


def _empreinte(raw: bytes, source: Optional[VmSource], connues: list) -> str:
    etat = [[vm.id, vm.id_externe, vm.nom, vm.systeme, vm.vcpu, vm.ram_mo, vm.hote, vm.grappe, vm.etat,
             str(vm.disparue_le), str(vm.vue_le)] for vm in connues]
    contenu = json.dumps([hashlib.sha256(raw).hexdigest(), source.id if source else 0, etat])
    return hashlib.sha256(contenu.encode()).hexdigest()


def _avertissements(session: Session, scope: Scope, noms: list[str]) -> list[str]:
    """Noms deja portes par un materiel de la portee : simple avertissement."""
    requete = select(func.lower(Asset.identifiant_interne)).where(
        func.lower(Asset.identifiant_interne).in_([n.lower() for n in noms]))
    materiels = set(session.exec(scope.where(requete, Asset.entite_id)).all()) if noms else set()
    return [n for n in noms if n.lower() in materiels]


def _reponse(session: Session, scope: Scope, lecture: Lecture, plan: Plan, demande: Demande,
             source: Optional[VmSource], nom: str, reconnue: bool, empreinte: str) -> dict:
    avertissements = _avertissements(session, scope, [v.nom for v in plan.nouvelles])
    return {
        "simulation": True, "empreinte": empreinte, "complet": demande.complet,
        "confirmation_requise": plan.confirmation_requise, "colonnes_absentes": lecture.absentes,
        "source": {"id": source.id if source else None, "nom": nom, "reconnue": reconnue},
        "sources": [{"id": s.id, "nom": s.nom} for s in _compatibles(session, lecture.vi_uuid)],
        "compte": {
            "lues": len(lecture.vms) + len(lecture.refusees) + lecture.modeles,
            "nouvelles": len(plan.nouvelles), "modifiees": len(plan.modifiees), "inchangees": len(plan.inchangees),
            "etat_hote": plan.etat_hote, "disparues": len(plan.disparues), "reapparues": len(plan.reapparues),
            "doublons_a_decider": len(plan.doublons_a_decider), "ignorees": plan.ignorees,
            "refusees": len(lecture.refusees), "modeles_ignores": lecture.modeles,
        },
        "nouvelles": [{"nom": v.nom, "systeme": v.systeme, "vcpu": v.vcpu, "ram_mo": v.ram_mo}
                      for v in plan.nouvelles[:MAX_DETAILS]],
        "modifiees": [{"vm_id": vm.id, "nom": vm.nom, "changements": changements}
                      for vm, _, changements in plan.modifiees[:MAX_DETAILS]],
        "disparues": [{"vm_id": vm.id, "nom": vm.nom} for vm in plan.disparues[:MAX_DETAILS]],
        "doublons": [{"cle": d.lue.cle, "ligne": d.lue.ligne, "nom": d.lue.nom, "choix": d.choix,
                      "candidates": [{"vm_id": vm.id, "systeme": vm.systeme, "vue_le": vm.vue_le,
                                      "disparue_le": vm.disparue_le} for vm in d.candidates]}
                     for d in plan.doublons[:MAX_DETAILS]],
        "refusees": lecture.refusees[:MAX_DETAILS],
        "avertissements_materiel": avertissements[:MAX_DETAILS],
    }


def apercu(session: Session, raw: bytes, demande: Demande, scope: Scope) -> dict:
    """Ce que ferait l'import : rien n'est ecrit."""
    lecture = lire(raw)
    source, nom, reconnue = _source(session, lecture, demande, ecriture=False)
    connues = _connues(session, source, verrou=False)
    plan = comparer(connues, lecture, demande.complet, demande.decisions)
    return _reponse(session, scope, lecture, plan, demande, source, nom, reconnue, _empreinte(raw, source, connues))


def _ecrire(session: Session, source: VmSource, lecture: Lecture, plan: Plan, maintenant: datetime) -> None:
    for vm, lue in [(vm, lue) for vm, lue, _ in plan.modifiees] + plan.inchangees:
        for champ in ("nom", "genre", "etat", "systeme", "vcpu", "ram_mo", "hote", "grappe"):
            if champ in lecture.champs:
                setattr(vm, champ, getattr(lue, champ))
        vm.id_externe = lue.cle
        vm.uuid_materiel = lue.uuid_materiel or vm.uuid_materiel
        vm.vue_le, vm.disparue_le = maintenant, None
        session.add(vm)
    for lue in plan.nouvelles:
        session.add(MachineVirtuelle(
            source_id=source.id, id_externe=lue.cle, uuid_materiel=lue.uuid_materiel, nom=lue.nom, genre=lue.genre,
            etat=lue.etat, systeme=lue.systeme, vcpu=lue.vcpu, ram_mo=lue.ram_mo, hote=lue.hote, grappe=lue.grappe,
            cree_le=maintenant, vue_le=maintenant))
    for vm in plan.disparues:
        vm.disparue_le = maintenant
        session.add(vm)


def importer(session: Session, raw: bytes, demande: Demande, scope: Scope, acteur: str) -> dict:
    """Valide un apercu : une seule transaction, a l'identique de ce qui a ete montre."""
    lecture = lire(raw)
    session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU})
    source, nom, reconnue = _source(session, lecture, demande, ecriture=True)
    if source is not None:  # la source avant ses VM, comme sa suppression : sinon interblocage
        source = session.get(VmSource, source.id, with_for_update=True, populate_existing=True)
        if source is None:
            raise HTTPException(404, vm_service.SOURCE_INTROUVABLE)
    connues = _connues(session, source, verrou=True)
    empreinte = _empreinte(raw, source, connues)
    if demande.attendu != empreinte:
        raise HTTPException(409, FICHIER_CHANGE)
    plan = comparer(connues, lecture, demande.complet, demande.decisions)
    if plan.confirmation_requise and not demande.confirmer_disparitions:
        raise HTTPException(409, CONFIRMATION_REQUISE)
    reponse = _reponse(session, scope, lecture, plan, demande, source, nom, reconnue, empreinte)

    maintenant = utcnow()
    if source is None:
        source = VmSource(nom=nom, genre="fichier")
    source.ref_externe = source.ref_externe or lecture.vi_uuid
    source.dernier_import_le = maintenant
    session.add(source)
    session.flush()
    _ecrire(session, source, lecture, plan, maintenant)
    session.add(IntegrationRun(systeme="vm", sens="import", lance_par=acteur, debut=maintenant, fin=maintenant,
                               resume=json.dumps(reponse["compte"])))
    session.commit()
    return {**reponse, "simulation": False, "source": {"id": source.id, "nom": nom, "reconnue": reconnue}}


def detail_trace(compte: dict) -> str:
    """Trace d'audit : des nombres, aucun nom."""
    return ", ".join(f"{cle} : {compte[cle]}" for cle in
                     ("nouvelles", "modifiees", "disparues", "reapparues", "doublons_a_decider", "refusees"))
