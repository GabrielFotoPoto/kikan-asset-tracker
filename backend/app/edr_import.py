# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Import CSV generique et cycle de vie d'une source d'inventaire et de vulnerabilites (lot E2a).

Reprend le modele apercu/validation par empreinte SHA-256 de vm_import.py : rien n'est ecrit tant que
l'empreinte renvoyee par l'apercu n'est pas confirmee a l'identique (409 sinon).
Toute ecriture ou suppression sur edr_machines, edr_machine_cves, edr_machine_logiciels ou edr_sources
passe par ordre_verrous.verrouiller_edr_machines (rang 7) et scelle sa trace d'audit (rang 8) dans la
meme transaction avec des nombres uniquement (aucun nom de machine, aucune CVE, aucun nom de fichier).
"""
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import re
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, text
from sqlmodel import Session, col, select

from . import edr_moteur, edr_socle
from .accents import replier
from .audit import audit_scelle
from .csv_io import EncodageIllisible, decoder_csv, sans_protection
from .models import (
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    HorodatageUTC,
    utcnow,
)
from .ordre_verrous import verrouiller_edr_machines

VERROU = 4_100_881  # Rang 1 (ordre_verrous.py) : un import ou une suppression de source EDR a la fois
MAX_OCTETS_ECRAN = 5 * 1024 * 1024
MAX_OCTETS_API = 2 * 1024 * 1024
MAX_LIGNES = 20_000
MAX_COLONNES = 100
MAX_CARACTERES_CELLULE = 8_192
MAX_CVES_PAR_MACHINE = 2_000
MAX_LOGICIELS_PAR_MACHINE = 2_000
MAX_CVES_TOTAL = 200_000
MAX_LOGICIELS_TOTAL = 200_000
PART_DISPARUES = 0.2
MIN_DISPARUES = 5

FICHIER_VIDE = "Le fichier CSV EDR est vide."
FICHIER_TROP_VOLUMINEUX = "Fichier CSV EDR trop volumineux."
CARACTERE_NUL = "Le fichier CSV EDR contient un caractere nul interdit."
ENCODAGE_INVALIDE = "Encodage du fichier CSV EDR invalide (UTF-8 ou Windows-1252 attendu)."
CSV_MAL_FORME = "Fichier CSV EDR illisible ou mal forme."
TROP_DE_COLONNES = "Trop de colonnes dans le fichier CSV EDR."
TROP_DE_LIGNES = "Trop de lignes dans le fichier CSV EDR."
CELLULE_TROP_LONGUE = "Une cellule du fichier CSV EDR depasse la taille maximale autorisee."
COLONNES_OBLIGATOIRES = "Colonnes obligatoires manquantes dans le fichier CSV EDR (id_edr et nom_hote requises)."
FORMULE_INTERDITE = "Cellule commencant par une formule interdite (=, +, - ou @) dans le fichier CSV EDR."
ID_EDR_MANQUANT = "Identifiant id_edr ou nom_hote manquant sur une ligne du fichier CSV EDR."
ID_EDR_EN_DOUBLE = "Identifiant id_edr repete dans le fichier CSV EDR."
TROP_DE_CVES = "Trop de CVE dans le fichier CSV EDR."
TROP_DE_LOGICIELS = "Trop de logiciels dans le fichier CSV EDR."
APERCU_PERIME = "Le fichier ou les machines EDR ont change depuis l'apercu : refaites l'apercu."
CONFIRMATION_REQUISE = "Le fichier reduit fortement le cliche EDR : confirmez explicitement les disparitions."
SOURCE_A_CHOISIR = "Choisissez une source EDR existante ou donnez un nom de source."
SOURCE_INTROUVABLE = "Source EDR introuvable."
SOURCE_NOM_PRIS = "Ce nom de source EDR est deja utilise."
BASE64_INVALIDE = "Fichier EDR : encodage base64 invalide."

_FORMULE_CELLULE = re.compile(r"^[\s\ufeff]*[=+\-@]")
_SEP_CVES = re.compile(r"[\s,;|]+")

# Liste blanche stricte des colonnes autorisees (replier(nom) -> champ interne).
# Toute autre colonne (IP, MAC, utilisateur, alertes, etc.) est ignoree et jamais stockee ni journalisee.
_COLONNES_ALIAS: dict[str, str] = {
    "id_edr": "id_edr",
    "nom_hote": "nom_hote",
    "numero_serie": "numero_serie",
    "uuid_materiel": "uuid_materiel",
    "os_nom": "os_nom",
    "os": "os_nom",
    "systeme": "os_nom",
    "derniere_vue_le": "derniere_vue_le",
    "cves": "cves",
    "cve": "cves",
    "cve_id": "cves",
    "logiciels": "logiciels",
    "editeur": "editeur",
    "produit": "produit",
    "version": "version",
}


# --- Structures de lecture et de comparaison ---

@dataclass(frozen=True)
class LogicielLu:
    produit: str
    version: Optional[str] = None
    editeur: Optional[str] = None


@dataclass(frozen=True)
class MachineLue:
    id_edr: str
    nom_hote: str
    numero_serie: Optional[str]
    uuid_materiel: Optional[str]
    os_nom: Optional[str]
    derniere_vue_le: Optional[datetime]
    cves: tuple[str, ...]
    logiciels: tuple[LogicielLu, ...]


@dataclass
class LectureCsv:
    machines: list[MachineLue]
    cves_total: int
    cves_ignorees: int
    logiciels_total: int
    colonnes_ignorees: int


@dataclass
class PlanImport:
    nouvelles: list[MachineLue]
    mises_a_jour: list[tuple[EdrMachine, MachineLue]]
    reapparues: list[tuple[EdrMachine, MachineLue]]
    disparues: list[EdrMachine]
    confirmation_requise: bool
    alerte_reduction: Optional[str]


# --- Modeles Pydantic ---

class DemandeImportEdr(BaseModel):
    source_id: Optional[int] = Field(default=None, ge=1, le=2_147_483_647)
    source_nom: Optional[str] = Field(default=None, max_length=120)
    confirmer_disparitions: bool = False
    attendu: Optional[str] = Field(default=None, max_length=64)


class SourceEdrRefOut(BaseModel):
    id: Optional[int] = Field(description="Vide : la source sera creee lors de la validation")
    nom: str


class SourceEdrOut(BaseModel):
    id: int
    nom: str
    mode: str
    cree_le: HorodatageUTC
    derniere_lecture_le: Optional[HorodatageUTC]
    dernier_statut: Optional[str]
    dernier_motif: Optional[str]
    nb_machines: int
    nb_disparues: int
    nb_cves: int
    nb_logiciels: int


class CompteImportEdrOut(BaseModel):
    lues: int
    nouvelles: int
    mises_a_jour: int
    disparues: int
    reapparues: int
    cves: int
    cves_ignorees: int
    logiciels: int
    colonnes_ignorees: int


class ImportEdrOut(BaseModel):
    simulation: bool
    empreinte: str = Field(description="A renvoyer dans attendu pour valider exactement cet apercu")
    confirmation_requise: bool
    alerte_reduction: Optional[str] = None
    source: SourceEdrRefOut
    compte: CompteImportEdrOut


class ReglagesEdrOut(BaseModel):
    actif: bool
    mode: str
    frequence_heures: int
    delai_nouvel_essai_minutes: int
    seuil_obsolescence_jours: int
    seuil_alerte_heures: int
    conservation_jours: int


class ReglagesEdrV1Out(ReglagesEdrOut):
    simulation: bool = False


class ReglagesEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actif: Optional[bool] = None
    mode: Optional[str] = None
    frequence_heures: Optional[int] = None
    delai_nouvel_essai_minutes: Optional[int] = None
    seuil_obsolescence_jours: Optional[int] = None
    seuil_alerte_heures: Optional[int] = None
    conservation_jours: Optional[int] = None


# --- Lecture et validation stricte du CSV ---

def _nettoyer_cellule(valeur: Optional[str], *, verifier_formule: bool = True) -> str:
    if valeur is None:
        return ""
    if len(valeur) > MAX_CARACTERES_CELLULE:
        raise HTTPException(422, CELLULE_TROP_LONGUE)
    propre = sans_protection(valeur.strip())
    if propre and verifier_formule and _FORMULE_CELLULE.match(propre):
        raise HTTPException(422, FORMULE_INTERDITE)
    return propre


def _parser_date(valeur: str) -> Optional[datetime]:
    if not valeur:
        return None
    brut = valeur.strip()
    if brut.endswith("Z"):
        brut = brut[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(brut)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _parser_cves(valeur: str) -> tuple[tuple[str, ...], int]:
    if not valeur:
        return (), 0
    valides: list[str] = []
    vues: set[str] = set()
    ignorees = 0
    for morceau in _SEP_CVES.split(valeur):
        jeton = morceau.strip()
        if not jeton:
            continue
        norm = edr_moteur.normaliser_cve(jeton)
        if norm is None:
            ignorees += 1
            continue
        if norm not in vues:
            vues.add(norm)
            valides.append(norm)
    if len(valides) > MAX_CVES_PAR_MACHINE:
        raise HTTPException(422, TROP_DE_CVES)
    return tuple(valides), ignorees


def _parser_logiciels(valeur: str, editeur_col: str, produit_col: str, version_col: str) -> tuple[LogicielLu, ...]:
    resultat: list[LogicielLu] = []
    if valeur:
        for entree in re.split(r"[;\n]+", valeur):
            bloc = entree.strip()
            if not bloc:
                continue
            parts = [p.strip() for p in bloc.split("|")]
            produit = parts[0][:200] if parts and parts[0] else ""
            if not produit:
                continue
            if _FORMULE_CELLULE.match(produit):
                raise HTTPException(422, FORMULE_INTERDITE)
            version = parts[1][:100] if len(parts) > 1 and parts[1] else None
            editeur = parts[2][:160] if len(parts) > 2 and parts[2] else None
            if (version and _FORMULE_CELLULE.match(version)) or (editeur and _FORMULE_CELLULE.match(editeur)):
                raise HTTPException(422, FORMULE_INTERDITE)
            resultat.append(LogicielLu(produit=produit, version=version, editeur=editeur))
    if produit_col:
        resultat.append(
            LogicielLu(
                produit=produit_col[:200],
                version=version_col[:100] or None,
                editeur=editeur_col[:160] or None,
            )
        )
    if len(resultat) > MAX_LOGICIELS_PAR_MACHINE:
        raise HTTPException(422, TROP_DE_LOGICIELS)
    return tuple(resultat)


def lire(raw: bytes, *, max_octets: int = MAX_OCTETS_ECRAN) -> LectureCsv:
    """Parse et valide un fichier CSV EDR. Leve HTTPException(422) sur tout fichier hostile."""
    if not raw or not raw.strip():
        raise HTTPException(422, FICHIER_VIDE)
    if len(raw) > max_octets:
        raise HTTPException(422, FICHIER_TROP_VOLUMINEUX)
    if b"\x00" in raw:
        raise HTTPException(422, CARACTERE_NUL)
    try:
        texte, _encodage = decoder_csv(raw)
    except EncodageIllisible as exc:
        raise HTTPException(422, ENCODAGE_INVALIDE) from exc

    premiere = next((ligne for ligne in texte.splitlines() if ligne.strip()), "")
    if not premiere:
        raise HTTPException(422, FICHIER_VIDE)
    delim = ";" if premiere.count(";") >= premiere.count(",") else ","

    try:
        lecteur = csv.reader(io.StringIO(texte), delimiter=delim)
        entetes_bruts = next(lecteur, None)
    except csv.Error as exc:
        raise HTTPException(422, CSV_MAL_FORME) from exc

    if not entetes_bruts:
        raise HTTPException(422, FICHIER_VIDE)
    if len(entetes_bruts) > MAX_COLONNES:
        raise HTTPException(422, TROP_DE_COLONNES)

    correspondance: dict[str, int] = {}
    colonnes_ignorees = 0
    for idx, entete in enumerate(entetes_bruts):
        cle = replier(entete.strip())
        champ = _COLONNES_ALIAS.get(cle)
        if champ and champ not in correspondance:
            correspondance[champ] = idx
        else:
            colonnes_ignorees += 1

    if "id_edr" not in correspondance or "nom_hote" not in correspondance:
        raise HTTPException(422, COLONNES_OBLIGATOIRES)

    machines: list[MachineLue] = []
    ids_vus: set[str] = set()
    cves_total = 0
    cves_ignorees = 0
    logiciels_total = 0
    nb_lignes = 0

    try:
        for ligne in lecteur:
            if not any(cell.strip() for cell in ligne):
                continue
            nb_lignes += 1
            if nb_lignes > MAX_LIGNES:
                raise HTTPException(422, TROP_DE_LIGNES)
            if len(ligne) > MAX_COLONNES:
                raise HTTPException(422, TROP_DE_COLONNES)

            def _val(champ: str, *, verifier_formule: bool = True) -> str:
                pos = correspondance.get(champ)
                if pos is None or pos >= len(ligne):
                    return ""
                return _nettoyer_cellule(ligne[pos], verifier_formule=verifier_formule)

            id_edr = _val("id_edr")[:120]
            nom_hote = _val("nom_hote")[:200]
            if not id_edr or not nom_hote:
                raise HTTPException(422, ID_EDR_MANQUANT)
            cle_id = id_edr.casefold()
            if cle_id in ids_vus:
                raise HTTPException(422, ID_EDR_EN_DOUBLE)
            ids_vus.add(cle_id)

            numero_serie = edr_moteur.normaliser_numero_serie(_val("numero_serie"))
            if numero_serie:
                numero_serie = numero_serie[:120]
            uuid_materiel = edr_moteur.normaliser_uuid(_val("uuid_materiel"))
            if uuid_materiel:
                uuid_materiel = uuid_materiel[:64]
            os_nom = _val("os_nom")[:200] or None
            derniere_vue = _parser_date(_val("derniere_vue_le"))

            cves, ign = _parser_cves(_val("cves"))
            cves_ignorees += ign
            cves_total += len(cves)
            if cves_total > MAX_CVES_TOTAL:
                raise HTTPException(422, TROP_DE_CVES)

            logiciels = _parser_logiciels(
                _val("logiciels"),
                _val("editeur"),
                _val("produit"),
                _val("version"),
            )
            logiciels_total += len(logiciels)
            if logiciels_total > MAX_LOGICIELS_TOTAL:
                raise HTTPException(422, TROP_DE_LOGICIELS)

            machines.append(
                MachineLue(
                    id_edr=id_edr,
                    nom_hote=nom_hote,
                    numero_serie=numero_serie,
                    uuid_materiel=uuid_materiel,
                    os_nom=os_nom,
                    derniere_vue_le=derniere_vue,
                    cves=cves,
                    logiciels=logiciels,
                )
            )
    except csv.Error as exc:
        raise HTTPException(422, CSV_MAL_FORME) from exc

    return LectureCsv(
        machines=machines,
        cves_total=cves_total,
        cves_ignorees=cves_ignorees,
        logiciels_total=logiciels_total,
        colonnes_ignorees=colonnes_ignorees,
    )


# --- Comparaison, empreinte et persistance ---

def _verrouiller_brique(session: Session) -> None:
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU})


def _nom_libre(session: Session, nom: str) -> str:
    propre = nom.replace("\x00", "").strip()
    if not propre:
        raise HTTPException(422, SOURCE_A_CHOISIR)
    existant = session.exec(select(EdrSource.id).where(func.lower(EdrSource.nom) == propre.lower())).first()
    if existant is not None:
        raise HTTPException(409, SOURCE_NOM_PRIS)
    return propre


def _resoudre_source(session: Session, demande: DemandeImportEdr, *, ecriture: bool) -> tuple[Optional[EdrSource], str]:
    if demande.source_id is not None:
        source = session.get(EdrSource, demande.source_id)
        if source is None:
            raise HTTPException(404, SOURCE_INTROUVABLE)
        return source, source.nom
    if demande.source_nom is not None:
        return None, _nom_libre(session, demande.source_nom)
    if ecriture:
        raise HTTPException(422, SOURCE_A_CHOISIR)
    existantes = session.exec(select(EdrSource).where(EdrSource.mode == "csv").order_by(EdrSource.id)).all()
    if len(existantes) == 1:
        return existantes[0], existantes[0].nom
    return None, ""


def _connues_source(session: Session, source: Optional[EdrSource]) -> list[EdrMachine]:
    if source is None or source.id is None:
        return []
    return list(
        session.exec(
            select(EdrMachine).where(EdrMachine.source_id == source.id).order_by(EdrMachine.id)
        ).all()
    )


def _empreinte(raw: bytes, source: Optional[EdrSource], connues: list[EdrMachine]) -> str:
    etat = [
        [
            m.id,
            m.id_edr,
            m.nom_hote,
            m.numero_serie,
            m.uuid_materiel,
            m.os_nom,
            str(m.disparue_le),
            str(m.derniere_vue_le),
        ]
        for m in connues
    ]
    contenu = json.dumps([hashlib.sha256(raw).hexdigest(), source.id if source else 0, etat])
    return hashlib.sha256(contenu.encode("utf-8")).hexdigest()


def _comparer(connues: list[EdrMachine], lecture: LectureCsv) -> PlanImport:
    par_id = {m.id_edr.casefold(): m for m in connues}
    nouvelles: list[MachineLue] = []
    mises_a_jour: list[tuple[EdrMachine, MachineLue]] = []
    reapparues: list[tuple[EdrMachine, MachineLue]] = []
    vues_ids: set[int] = set()

    for lue in lecture.machines:
        existante = par_id.get(lue.id_edr.casefold())
        if existante is None:
            nouvelles.append(lue)
        else:
            vues_ids.add(existante.id)
            mises_a_jour.append((existante, lue))
            if existante.disparue_le is not None:
                reapparues.append((existante, lue))

    actives = [m for m in connues if m.disparue_le is None]
    disparues = [m for m in actives if m.id not in vues_ids]

    nb_actives = len(actives)
    nb_disp = len(disparues)
    alerte: Optional[str] = None
    confirmation = False
    if nb_actives > 0:
        if len(lecture.machines) == 0:
            confirmation = True
            alerte = f"Fichier vide : toutes les {nb_actives} machines actives seraient marquees disparues."
        elif nb_disp > max(MIN_DISPARUES, PART_DISPARUES * nb_actives) or (nb_actives >= 2 and nb_disp * 2 >= nb_actives):
            confirmation = True
            alerte = f"Chute importante : {nb_disp} machines actives sur {nb_actives} seraient marquees disparues."

    return PlanImport(
        nouvelles=nouvelles,
        mises_a_jour=mises_a_jour,
        reapparues=reapparues,
        disparues=disparues,
        confirmation_requise=confirmation,
        alerte_reduction=alerte,
    )


def _construire_reponse(
    lecture: LectureCsv,
    plan: PlanImport,
    source: Optional[EdrSource],
    nom: str,
    empreinte: str,
    *,
    simulation: bool,
) -> dict:
    return {
        "simulation": simulation,
        "empreinte": empreinte,
        "confirmation_requise": plan.confirmation_requise,
        "alerte_reduction": plan.alerte_reduction,
        "source": {"id": source.id if source else None, "nom": nom},
        "compte": {
            "lues": len(lecture.machines),
            "nouvelles": len(plan.nouvelles),
            "mises_a_jour": len(plan.mises_a_jour),
            "disparues": len(plan.disparues),
            "reapparues": len(plan.reapparues),
            "cves": lecture.cves_total,
            "cves_ignorees": lecture.cves_ignorees,
            "logiciels": lecture.logiciels_total,
            "colonnes_ignorees": lecture.colonnes_ignorees,
        },
    }


def detail_trace(compte: dict) -> str:
    """Trace d'audit minimale : des nombres uniquement, aucun nom de machine, CVE ou fichier."""
    return (
        f"lues : {compte['lues']} ; nouvelles : {compte['nouvelles']} ; "
        f"mises_a_jour : {compte['mises_a_jour']} ; disparues : {compte['disparues']} ; "
        f"reapparues : {compte['reapparues']} ; cves : {compte['cves']} ; "
        f"cves_ignorees : {compte['cves_ignorees']} ; logiciels : {compte['logiciels']}"
    )


def apercu(
    session: Session,
    raw: bytes,
    demande: DemandeImportEdr,
    *,
    max_octets: int = MAX_OCTETS_ECRAN,
) -> dict:
    """Apercu d'un import CSV EDR : valide, calcule les compteurs et l'empreinte, n'ecrit rien en base."""
    lecture = lire(raw, max_octets=max_octets)
    source, nom = _resoudre_source(session, demande, ecriture=False)
    connues = _connues_source(session, source)
    if not lecture.machines and not connues:
        raise HTTPException(422, FICHIER_VIDE)
    plan = _comparer(connues, lecture)
    empreinte = _empreinte(raw, source, connues)
    return _construire_reponse(lecture, plan, source, nom, empreinte, simulation=True)


def importer(
    session: Session,
    raw: bytes,
    demande: DemandeImportEdr,
    acteur: str,
    *,
    max_octets: int = MAX_OCTETS_ECRAN,
    action_audit: str = "edr_import",
    ip: Optional[str] = None,
) -> dict:
    """Valide un apercu CSV EDR dans une seule transaction avec verrouillage et trace scellee."""
    lecture = lire(raw, max_octets=max_octets)
    _verrouiller_brique(session)

    # Rang 7 : verrouiller d'abord les machines de la source via verrouiller_edr_machines
    # avant toute ecriture/suppression sur edr_machines, tables filles ou edr_sources.
    cible_source_id = demande.source_id if demande.source_id is not None else -1
    verrouiller_edr_machines(session, col(EdrMachine.source_id) == cible_source_id)

    source, nom = _resoudre_source(session, demande, ecriture=True)
    if source is not None:
        source = session.get(EdrSource, source.id, with_for_update=True, populate_existing=True)
        if source is None:
            raise HTTPException(404, SOURCE_INTROUVABLE)

    connues = _connues_source(session, source)
    if not lecture.machines and not connues:
        raise HTTPException(422, FICHIER_VIDE)

    empreinte = _empreinte(raw, source, connues)
    if demande.attendu != empreinte:
        raise HTTPException(409, APERCU_PERIME)

    plan = _comparer(connues, lecture)
    if plan.confirmation_requise and not demande.confirmer_disparitions:
        raise HTTPException(409, CONFIRMATION_REQUISE)

    maintenant = utcnow()
    if source is None:
        source = EdrSource(nom=nom, mode="csv")
    source.derniere_lecture_le = maintenant
    source.dernier_statut = "ok"
    source.dernier_motif = None
    session.add(source)
    session.flush()

    ids_maj = [m.id for m, _ in plan.mises_a_jour if m.id is not None]
    if ids_maj:
        session.exec(delete(EdrMachineCve).where(col(EdrMachineCve.machine_id).in_(ids_maj)))
        session.exec(delete(EdrMachineLogiciel).where(col(EdrMachineLogiciel.machine_id).in_(ids_maj)))

    for existante, lue in plan.mises_a_jour:
        existante.nom_hote = lue.nom_hote
        existante.numero_serie = lue.numero_serie
        existante.uuid_materiel = lue.uuid_materiel
        existante.os_nom = lue.os_nom
        existante.derniere_vue_le = lue.derniere_vue_le or maintenant
        existante.disparue_le = None
        session.add(existante)

    nouvelles_objs: list[tuple[EdrMachine, MachineLue]] = []
    for lue in plan.nouvelles:
        m = EdrMachine(
            source_id=source.id,
            id_edr=lue.id_edr,
            nom_hote=lue.nom_hote,
            numero_serie=lue.numero_serie,
            uuid_materiel=lue.uuid_materiel,
            os_nom=lue.os_nom,
            derniere_vue_le=lue.derniere_vue_le or maintenant,
            disparue_le=None,
            cree_le=maintenant,
        )
        session.add(m)
        nouvelles_objs.append((m, lue))

    for absente in plan.disparues:
        absente.disparue_le = maintenant
        session.add(absente)

    session.flush()

    for machine_obj, lue in plan.mises_a_jour + nouvelles_objs:
        for cve in lue.cves:
            session.add(EdrMachineCve(machine_id=machine_obj.id, cve_id=cve))
        for logi in lue.logiciels:
            session.add(
                EdrMachineLogiciel(
                    machine_id=machine_obj.id,
                    editeur=logi.editeur,
                    produit=logi.produit,
                    version=logi.version,
                )
            )

    reponse = _construire_reponse(lecture, plan, source, nom, empreinte, simulation=False)
    try:
        audit_scelle(
            session,
            acteur,
            action_audit,
            target=f"edr_sources/{source.id}",
            ip=ip,
            detail=detail_trace(reponse["compte"]),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return reponse


def lister_sources(session: Session) -> list[dict]:
    sources = session.exec(select(EdrSource).order_by(func.lower(EdrSource.nom), EdrSource.id)).all()
    if not sources:
        return []
    nb_machines_par_src = {
        sid: (int(total or 0), int(disp or 0))
        for sid, total, disp in session.exec(
            select(EdrMachine.source_id, func.count(EdrMachine.id), func.count(EdrMachine.disparue_le))
            .group_by(EdrMachine.source_id)
        ).all()
    }
    nb_cves_par_src = {
        sid: int(cnt or 0)
        for sid, cnt in session.exec(
            select(EdrMachine.source_id, func.count(EdrMachineCve.id))
            .join(EdrMachineCve, EdrMachineCve.machine_id == EdrMachine.id)
            .group_by(EdrMachine.source_id)
        ).all()
    }
    nb_log_par_src = {
        sid: int(cnt or 0)
        for sid, cnt in session.exec(
            select(EdrMachine.source_id, func.count(EdrMachineLogiciel.id))
            .join(EdrMachineLogiciel, EdrMachineLogiciel.machine_id == EdrMachine.id)
            .group_by(EdrMachine.source_id)
        ).all()
    }
    sortie = []
    for src in sources:
        total, disp = nb_machines_par_src.get(src.id, (0, 0))
        sortie.append(
            {
                **src.model_dump(),
                "nb_machines": total,
                "nb_disparues": disp,
                "nb_cves": nb_cves_par_src.get(src.id, 0),
                "nb_logiciels": nb_log_par_src.get(src.id, 0),
            }
        )
    return sortie


def supprimer_source(
    session: Session,
    source_id: int,
    acteur: str,
    *,
    action_audit: str = "edr_source_suppression",
    ip: Optional[str] = None,
) -> int:
    """Supprime une source EDR et ses donnees en passant d'abord par verrouiller_edr_machines + audit_scelle."""
    _verrouiller_brique(session)
    ids = verrouiller_edr_machines(session, col(EdrMachine.source_id) == source_id)
    source = session.get(EdrSource, source_id, with_for_update=True, populate_existing=True)
    if source is None:
        raise HTTPException(404, SOURCE_INTROUVABLE)

    cves = 0
    logiciels = 0
    effacees = 0
    if ids:
        cves = int(session.exec(delete(EdrMachineCve).where(col(EdrMachineCve.machine_id).in_(ids))).rowcount or 0)
        logiciels = int(
            session.exec(delete(EdrMachineLogiciel).where(col(EdrMachineLogiciel.machine_id).in_(ids))).rowcount or 0
        )
        effacees = int(session.exec(delete(EdrMachine).where(col(EdrMachine.id).in_(ids))).rowcount or 0)
    session.delete(source)
    try:
        audit_scelle(
            session,
            acteur,
            action_audit,
            target=f"edr_sources/{source_id}",
            ip=ip,
            detail=f"machines supprimees : {effacees} ; cves : {cves} ; logiciels : {logiciels}",
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return effacees
