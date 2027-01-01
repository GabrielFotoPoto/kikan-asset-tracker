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
from collections.abc import Iterable
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import re
from typing import Annotated, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy import delete, func, insert, text, update
from sqlmodel import Session, col, select

from . import edr_moteur, edr_socle
from .accents import replier
from .audit import audit_scelle
from .csv_io import EncodageIllisible, decoder_csv, sans_protection
from .models import (
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    EdrDecision,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    EdrSuivi,
    HorodatageUTC,
    User,
    utcnow,
)
from .ordre_verrous import verrouiller_edr_machines

VERROU = edr_socle.VERROU_BRIQUE  # Rang 1 (ordre_verrous.py) : un import ou une suppression de source EDR a la fois
MAX_OCTETS_ECRAN = 5 * 1024 * 1024
MAX_OCTETS_API = 2 * 1024 * 1024
MAX_LIGNES = 200_000
MAX_MACHINES = 20_000
MAX_COLONNES = 100
MAX_CARACTERES_CELLULE = 8_192
MAX_CARACTERES_CELLULE_CVES = 65_536
MAX_CARACTERES_CELLULE_LOGICIELS = 128_000
MAX_LONGUEUR_ID_EDR = 120
MAX_LONGUEUR_NOM_HOTE = 200
MAX_CVES_PAR_MACHINE = edr_socle.MAX_CVES_PAR_MACHINE_DEFAUT
MAX_LOGICIELS_PAR_MACHINE = edr_socle.MAX_LOGICIELS_PAR_MACHINE_DEFAUT
MAX_CVES_TOTAL = edr_socle.MAX_CVES_TOTAL_DEFAUT
MAX_LOGICIELS_TOTAL = 200_000
LOT_SUPPRESSION = 500
LOT_INSERTION = 5_000
LOT_LECTURE = 5_000
IMPORTS_PAR_HEURE = 30
PART_DISPARUES = 0.2
MIN_DISPARUES = 5

FICHIER_VIDE = "Le fichier CSV EDR est vide."
FICHIER_TROP_VOLUMINEUX = "Fichier CSV EDR trop volumineux."
CARACTERE_NUL = "Le fichier CSV EDR contient un caractère nul interdit."
ENCODAGE_INVALIDE = "Encodage du fichier CSV EDR invalide (UTF-8 ou Windows-1252 attendu)."
CSV_MAL_FORME = "Fichier CSV EDR illisible ou mal formé."
TROP_DE_COLONNES = "Trop de colonnes dans le fichier CSV EDR."
COLONNES_OBLIGATOIRES = "Colonnes obligatoires manquantes dans le fichier CSV EDR (id_edr et nom_hote requises)."
APERCU_PERIME = "Le fichier ou les machines EDR ont changé depuis l'aperçu : refaites l'aperçu."
CONFIRMATION_REQUISE = "Le fichier réduit fortement le cliché EDR : confirmez explicitement les disparitions."
SOURCE_A_CHOISIR = "Choisissez une source EDR existante ou donnez un nom de source."
SOURCE_INTROUVABLE = "Source EDR introuvable."
SOURCE_NOM_PRIS = "Ce nom de source EDR est déjà utilisé."
SOURCE_MODE_NON_CSV = "Cette source EDR n'est pas en mode CSV."
BASE64_INVALIDE = "Fichier EDR : encodage base64 invalide."
BAISSE_CONSERVATION_A_L_ECRAN = "Une baisse de la conservation des machines EDR disparues se fait à l'écran."
TROP_D_IMPORTS = "Trop d'imports CSV EDR dans l'heure : réessayez plus tard."

_FORMULE_CELLULE = re.compile(r"^[\s\ufeff]*[=+\-@]")
_CARACTERE_CONTROLE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_SEP_CVES = re.compile(r"[\s,;|]+")
_FORMATS_DATE_FR = ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y")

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
    "os_type": "os_type",
    "os_version": "os_version",
    "version_os": "os_version",
    "derniere_vue_le": "derniere_vue_le",
    "cves": "cves",
    "cve": "cves",
    "cve_id": "cves",
    "logiciels": "logiciels",
    "editeur": "editeur",
    "produit": "produit",
    "version": "version",
}


def message_plafond_par_machine(type_element: Literal["cves", "logiciels"], limite: int) -> str:
    """Message d'erreur utile sans jamais nommer ni identifier de machine."""
    libelle = "CVE" if type_element == "cves" else "logiciels"
    return (
        f"Plafond de {libelle} par machine atteint ({limite}) : "
        "augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages)."
    )


def message_plafond_total_cves(limite: int) -> str:
    """Message d'erreur utile pour le plafond global de CVE sans nommer ni identifier de machine."""
    return (
        f"Plafond total de CVE atteint ({limite}) : "
        "augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages)."
    )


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
    os_type: Optional[str] = None
    os_version: Optional[str] = None
    type_propose_id: Optional[int] = None
    dernier_utilisateur_id: Optional[int] = None


@dataclass
class LectureCsv:
    machines: list[MachineLue]
    cves_total: int
    cves_ignorees: int
    logiciels_total: int
    colonnes_ignorees: int
    sans_date: int


@dataclass
class PlanImport:
    nouvelles: list[MachineLue]
    mises_a_jour: list[tuple[EdrMachine, MachineLue]]
    reapparues: list[tuple[EdrMachine, MachineLue]]
    disparues: list[EdrMachine]
    confirmation_requise: bool
    alerte_reduction: Optional[dict]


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


CodeAlerteReduction = Literal[
    "fichier_vide",
    "chute_importante",
    "cves_vides",
    "logiciels_vides",
    "cves_et_logiciels_vides",
]

PartieVideEdr = Literal["cves", "logiciels"]


class AlerteReductionEdrOut(BaseModel):
    code: str
    disparues: int
    actives: int
    parties_vides: list[PartieVideEdr] = Field(default_factory=list)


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
    sans_date: int


class ImportEdrOut(BaseModel):
    simulation: bool
    empreinte: str = Field(description="A renvoyer dans attendu pour valider exactement cet apercu")
    confirmation_requise: bool
    alerte_reduction: Optional[AlerteReductionEdrOut] = None
    source: SourceEdrRefOut
    compte: CompteImportEdrOut


class RegleCorrespondanceOu(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ou: str = Field(min_length=1, max_length=edr_moteur.MAX_LONGUEUR_MOTIF_OU)
    type_id: StrictInt = Field(ge=1, le=2_147_483_647)


class ReglagesEdrOut(BaseModel):
    actif: bool
    mode: str
    url_api: str = ""
    lire_cves: bool = True
    lire_logiciels: bool = True
    frequence_heures: int
    delai_nouvel_essai_minutes: int
    duree_max_minutes: int = 5
    seuil_obsolescence_jours: int
    seuil_alerte_heures: int
    conservation_jours: int
    conservation_sans_lecture_jours: int
    max_cves_par_machine: int = edr_socle.MAX_CVES_PAR_MACHINE_DEFAUT
    max_cves_total: int = edr_socle.MAX_CVES_TOTAL_DEFAUT
    max_logiciels_par_machine: int = edr_socle.MAX_LOGICIELS_PAR_MACHINE_DEFAUT
    types_materiel_suivis_ids: list[int] = Field(default_factory=list)
    correspondance_ou: list[RegleCorrespondanceOu] = Field(default_factory=list)
    suivre_dernier_utilisateur: bool = False
    seuil_dernier_utilisateur_jours: int = edr_socle.SEUIL_DERNIER_UTILISATEUR_DEFAUT
    conservation_dernier_utilisateur_jours: int = edr_socle.CONSERVATION_DERNIER_UTILISATEUR_DEFAUT
    comptes_ignores: list[str] = Field(default_factory=lambda: list(edr_moteur.COMPTES_IGNORES_DEFAUT))


class ReglagesEdrV1Out(ReglagesEdrOut):
    simulation: bool = False


def _bornes_reglage(champ: str) -> tuple[int, int]:
    _cle, _defaut, minimum, maximum, _illisible = edr_socle.REGLAGES_ENTIERS[champ]
    return minimum, maximum


class ReglagesEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actif: Optional[StrictBool] = None
    mode: Optional[Literal["csv", "api"]] = None
    lire_cves: Optional[StrictBool] = None
    lire_logiciels: Optional[StrictBool] = None
    frequence_heures: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("frequence_heures")[0],
        le=_bornes_reglage("frequence_heures")[1],
    )
    delai_nouvel_essai_minutes: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("delai_nouvel_essai_minutes")[0],
        le=_bornes_reglage("delai_nouvel_essai_minutes")[1],
    )
    duree_max_minutes: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("duree_max_minutes")[0],
        le=_bornes_reglage("duree_max_minutes")[1],
    )
    seuil_obsolescence_jours: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("seuil_obsolescence_jours")[0],
        le=_bornes_reglage("seuil_obsolescence_jours")[1],
    )
    seuil_alerte_heures: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("seuil_alerte_heures")[0],
        le=_bornes_reglage("seuil_alerte_heures")[1],
    )
    conservation_jours: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("conservation_jours")[0],
        le=_bornes_reglage("conservation_jours")[1],
    )
    conservation_sans_lecture_jours: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("conservation_sans_lecture_jours")[0],
        le=_bornes_reglage("conservation_sans_lecture_jours")[1],
    )
    max_cves_par_machine: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("max_cves_par_machine")[0],
        le=_bornes_reglage("max_cves_par_machine")[1],
    )
    max_cves_total: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("max_cves_total")[0],
        le=_bornes_reglage("max_cves_total")[1],
    )
    max_logiciels_par_machine: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("max_logiciels_par_machine")[0],
        le=_bornes_reglage("max_logiciels_par_machine")[1],
    )
    types_materiel_suivis_ids: Optional[list[Annotated[StrictInt, Field(ge=1, le=2_147_483_647)]]] = Field(
        default=None,
        max_length=edr_socle.MAX_TYPES_SUIVIS,
    )
    correspondance_ou: Optional[list[RegleCorrespondanceOu]] = Field(
        default=None,
        max_length=edr_moteur.MAX_REGLES_CORRESPONDANCE_OU,
    )
    suivre_dernier_utilisateur: Optional[StrictBool] = None
    seuil_dernier_utilisateur_jours: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("seuil_dernier_utilisateur_jours")[0],
        le=_bornes_reglage("seuil_dernier_utilisateur_jours")[1],
    )
    conservation_dernier_utilisateur_jours: Optional[StrictInt] = Field(
        default=None,
        ge=_bornes_reglage("conservation_dernier_utilisateur_jours")[0],
        le=_bornes_reglage("conservation_dernier_utilisateur_jours")[1],
    )
    comptes_ignores: Optional[list[str]] = Field(
        default=None,
        max_length=edr_moteur.MAX_COMPTES_IGNORES,
    )


# --- Lecture et validation stricte du CSV ---

def _nettoyer_cellule(
    valeur: Optional[str],
    num_ligne: int,
    *,
    verifier_formule: bool = True,
    max_caracteres: int = MAX_CARACTERES_CELLULE,
) -> str:
    if valeur is None:
        return ""
    if len(valeur) > max_caracteres:
        raise HTTPException(
            422,
            f"Une cellule du fichier CSV EDR dépasse la taille maximale autorisée (ligne {num_ligne}).",
        )
    propre = sans_protection(valeur.strip())
    if propre == "-":
        return ""
    if propre and verifier_formule and _FORMULE_CELLULE.match(propre):
        raise HTTPException(
            422,
            f"Cellule commençant par une formule interdite (=, +, - ou @) dans le fichier CSV EDR (ligne {num_ligne}).",
        )
    return propre


def _parser_date(valeur: str, num_ligne: int, limite_futur: datetime) -> Optional[datetime]:
    if not valeur:
        return None
    brut = valeur.strip()
    iso = brut[:-1] + "+00:00" if brut.endswith(("Z", "z")) else brut
    dt: Optional[datetime] = None
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        for fmt in _FORMATS_DATE_FR:
            try:
                dt = datetime.strptime(brut, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        raise HTTPException(422, f"Date derniere_vue_le illisible dans le fichier CSV EDR (ligne {num_ligne}).")
    if dt.tzinfo is not None:
        try:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        except (OverflowError, ValueError) as exc:
            raise HTTPException(
                422, f"Date derniere_vue_le illisible dans le fichier CSV EDR (ligne {num_ligne})."
            ) from exc
    if dt > limite_futur:
        raise HTTPException(
            422, f"Date derniere_vue_le dans le futur dans le fichier CSV EDR (ligne {num_ligne})."
        )
    return dt


def _parser_cves(
    valeur: str,
    num_ligne: int,
    *,
    max_cves_par_machine: int = MAX_CVES_PAR_MACHINE,
) -> tuple[tuple[str, ...], int]:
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
    if len(valides) > max_cves_par_machine:
        raise HTTPException(
            422,
            f"Plafond de CVE par machine atteint ({max_cves_par_machine}) : "
            "augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
        )
    return tuple(valides), ignorees


def _nettoyer_sous_champ_logiciel(brut: str, num_ligne: int, limite: int) -> str:
    propre = sans_protection(brut.strip())
    if propre == "-":
        return ""
    if propre and _FORMULE_CELLULE.match(propre):
        raise HTTPException(
            422,
            f"Cellule commençant par une formule interdite (=, +, - ou @) dans le fichier CSV EDR (ligne {num_ligne}).",
        )
    return propre[:limite]


def _parser_logiciels(
    valeur: str,
    editeur_col: str,
    produit_col: str,
    version_col: str,
    num_ligne: int,
    *,
    max_logiciels_par_machine: int = MAX_LOGICIELS_PAR_MACHINE,
) -> tuple[LogicielLu, ...]:
    resultat: list[LogicielLu] = []
    if valeur:
        for entree in re.split(r"[;\n]+", valeur):
            bloc = entree.strip()
            if not bloc:
                continue
            parts = [p.strip() for p in bloc.split("|")]
            produit = _nettoyer_sous_champ_logiciel(parts[0], num_ligne, 200) if parts else ""
            if not produit:
                continue
            version = _nettoyer_sous_champ_logiciel(parts[1], num_ligne, 100) if len(parts) > 1 else ""
            editeur = _nettoyer_sous_champ_logiciel(parts[2], num_ligne, 160) if len(parts) > 2 else ""
            resultat.append(LogicielLu(produit=produit, version=version or None, editeur=editeur or None))
    if produit_col:
        resultat.append(
            LogicielLu(
                produit=produit_col[:200],
                version=version_col[:100] or None,
                editeur=editeur_col[:160] or None,
            )
        )
    if len(resultat) > max_logiciels_par_machine:
        raise HTTPException(
            422,
            f"Plafond de logiciels par machine atteint ({max_logiciels_par_machine}) : "
            "augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
        )
    return tuple(resultat)


@dataclass
class _MachineAccumulee:
    id_edr: str
    nom_hote: str
    numero_serie: Optional[str]
    uuid_materiel: Optional[str]
    os_nom: Optional[str]
    os_type: Optional[str]
    os_version: Optional[str]
    derniere_vue_le: Optional[datetime]
    cves: list[str]
    cves_vues: set[str]
    logiciels: list[LogicielLu]
    logiciels_vus: set[LogicielLu]


def _fusionner_champ(actuel, nouveau, num_ligne: int):
    if nouveau is None:
        return actuel
    if actuel is None:
        return nouveau
    if actuel != nouveau:
        raise HTTPException(
            422,
            f"Champs machine incohérents pour un même id_edr dans le fichier CSV EDR (ligne {num_ligne}).",
        )
    return actuel


def lire(
    raw: bytes,
    *,
    max_octets: int = MAX_OCTETS_ECRAN,
    max_cves_par_machine: int = MAX_CVES_PAR_MACHINE,
    max_cves_total: int = MAX_CVES_TOTAL,
    max_logiciels_par_machine: int = MAX_LOGICIELS_PAR_MACHINE,
) -> LectureCsv:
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

    limite_futur = utcnow() + timedelta(days=1)
    par_cle: dict[str, _MachineAccumulee] = {}
    cves_total = 0
    cves_ignorees = 0
    logiciels_total = 0
    nb_lignes = 0

    try:
        for ligne in lecteur:
            num_ligne = lecteur.line_num
            if not any(cell.strip() for cell in ligne):
                continue
            nb_lignes += 1
            if nb_lignes > MAX_LIGNES:
                raise HTTPException(422, f"Trop de lignes dans le fichier CSV EDR (ligne {num_ligne}).")
            if len(ligne) > MAX_COLONNES:
                raise HTTPException(422, f"Trop de colonnes dans le fichier CSV EDR (ligne {num_ligne}).")

            def _val(
                champ: str,
                *,
                verifier_formule: bool = True,
                max_caracteres: int = MAX_CARACTERES_CELLULE,
            ) -> str:
                pos = correspondance.get(champ)
                if pos is None or pos >= len(ligne):
                    return ""
                return _nettoyer_cellule(
                    ligne[pos],
                    num_ligne,
                    verifier_formule=verifier_formule,
                    max_caracteres=max_caracteres,
                )

            def _brut(champ: str) -> str:
                pos = correspondance.get(champ)
                if pos is None or pos >= len(ligne):
                    return ""
                return ligne[pos] or ""

            id_edr = _val("id_edr")
            nom_hote = _val("nom_hote")
            if not id_edr or not nom_hote:
                raise HTTPException(
                    422,
                    f"Identifiant id_edr ou nom_hote manquant dans le fichier CSV EDR (ligne {num_ligne}).",
                )
            if _CARACTERE_CONTROLE.search(_brut("id_edr")) or _CARACTERE_CONTROLE.search(_brut("nom_hote")):
                raise HTTPException(
                    422,
                    f"Caractère de contrôle interdit dans id_edr ou nom_hote dans le fichier CSV EDR (ligne {num_ligne}).",
                )
            if len(id_edr) > MAX_LONGUEUR_ID_EDR:
                raise HTTPException(
                    422,
                    f"Identifiant id_edr trop long dans le fichier CSV EDR (ligne {num_ligne}).",
                )
            if len(nom_hote) > MAX_LONGUEUR_NOM_HOTE:
                raise HTTPException(
                    422,
                    f"Nom d'hôte trop long dans le fichier CSV EDR (ligne {num_ligne}).",
                )

            numero_serie = edr_moteur.normaliser_numero_serie(_val("numero_serie"))
            if numero_serie:
                numero_serie = numero_serie[:120]
            uuid_materiel = edr_moteur.normaliser_uuid(_val("uuid_materiel"))
            if uuid_materiel:
                uuid_materiel = uuid_materiel[:64]
            os_nom = _val("os_nom")[:200] or None
            os_type = _val("os_type")[:64] or None
            os_version = _val("os_version")[:120] or None
            derniere_vue = _parser_date(_val("derniere_vue_le"), num_ligne, limite_futur)

            cves_ligne, ign = _parser_cves(
                _val("cves", max_caracteres=MAX_CARACTERES_CELLULE_CVES),
                num_ligne,
                max_cves_par_machine=max_cves_par_machine,
            )
            cves_ignorees += ign

            logiciels_ligne = _parser_logiciels(
                _val("logiciels", max_caracteres=MAX_CARACTERES_CELLULE_LOGICIELS),
                _val("editeur"),
                _val("produit"),
                _val("version"),
                num_ligne,
                max_logiciels_par_machine=max_logiciels_par_machine,
            )

            cle_id = id_edr.casefold()
            acc = par_cle.get(cle_id)
            if acc is None:
                if len(par_cle) >= MAX_MACHINES:
                    raise HTTPException(422, f"Trop de machines dans le fichier CSV EDR (ligne {num_ligne}).")
                acc = _MachineAccumulee(
                    id_edr=id_edr,
                    nom_hote=nom_hote,
                    numero_serie=numero_serie,
                    uuid_materiel=uuid_materiel,
                    os_nom=os_nom,
                    os_type=os_type,
                    os_version=os_version,
                    derniere_vue_le=derniere_vue,
                    cves=[],
                    cves_vues=set(),
                    logiciels=[],
                    logiciels_vus=set(),
                )
                par_cle[cle_id] = acc
            else:
                if acc.nom_hote != nom_hote:
                    raise HTTPException(
                        422,
                        f"Champs machine incohérents pour un même id_edr dans le fichier CSV EDR (ligne {num_ligne}).",
                    )
                acc.numero_serie = _fusionner_champ(acc.numero_serie, numero_serie, num_ligne)
                acc.uuid_materiel = _fusionner_champ(acc.uuid_materiel, uuid_materiel, num_ligne)
                acc.os_nom = _fusionner_champ(acc.os_nom, os_nom, num_ligne)
                acc.os_type = _fusionner_champ(acc.os_type, os_type, num_ligne)
                acc.os_version = _fusionner_champ(acc.os_version, os_version, num_ligne)
                acc.derniere_vue_le = _fusionner_champ(acc.derniere_vue_le, derniere_vue, num_ligne)

            for cve in cves_ligne:
                if cve not in acc.cves_vues:
                    acc.cves_vues.add(cve)
                    acc.cves.append(cve)
                    cves_total += 1
                    if len(acc.cves) > max_cves_par_machine:
                        raise HTTPException(
                            422,
                            f"Plafond de CVE par machine atteint ({max_cves_par_machine}) : "
                            "augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
                        )
                    if cves_total > max_cves_total:
                        raise HTTPException(
                            422,
                            f"Plafond total de CVE atteint ({max_cves_total}) : "
                            "augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
                        )

            for logi in logiciels_ligne:
                if logi not in acc.logiciels_vus:
                    acc.logiciels_vus.add(logi)
                    acc.logiciels.append(logi)
                    logiciels_total += 1
                    if len(acc.logiciels) > max_logiciels_par_machine:
                        raise HTTPException(
                            422,
                            f"Plafond de logiciels par machine atteint ({max_logiciels_par_machine}) : "
                            "augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
                        )
                    if logiciels_total > MAX_LOGICIELS_TOTAL:
                        raise HTTPException(422, f"Trop de logiciels dans le fichier CSV EDR (ligne {num_ligne}).")
    except csv.Error as exc:
        raise HTTPException(422, CSV_MAL_FORME) from exc

    machines = [
        MachineLue(
            id_edr=acc.id_edr,
            nom_hote=acc.nom_hote,
            numero_serie=acc.numero_serie,
            uuid_materiel=acc.uuid_materiel,
            os_nom=acc.os_nom,
            os_type=acc.os_type,
            os_version=acc.os_version,
            derniere_vue_le=acc.derniere_vue_le,
            cves=tuple(acc.cves),
            logiciels=tuple(acc.logiciels),
        )
        for acc in par_cle.values()
    ]
    sans_date = sum(1 for m in machines if m.derniere_vue_le is None)

    return LectureCsv(
        machines=machines,
        cves_total=cves_total,
        cves_ignorees=cves_ignorees,
        logiciels_total=logiciels_total,
        colonnes_ignorees=colonnes_ignorees,
        sans_date=sans_date,
    )


# --- Comparaison, empreinte et persistance ---

def _verrouiller_brique(session: Session) -> None:
    edr_socle.verrouiller_brique(session)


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
        if source.mode != "csv":
            raise HTTPException(409, SOURCE_MODE_NON_CSV)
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


def _empreinte(
    session: Session,
    raw: bytes,
    source: Optional[EdrSource],
    nom: str,
    connues: list[EdrMachine],
) -> str:
    h = hashlib.sha256()
    entete = [
        hashlib.sha256(raw).hexdigest(),
        source.id if source else 0,
        nom.casefold(),
        source.derniere_lecture_le.isoformat() if (source and source.derniere_lecture_le) else None,
    ]
    h.update(json.dumps(entete).encode("utf-8"))
    for m in connues:
        ligne_m = [
            m.id,
            m.id_edr,
            m.nom_hote,
            m.numero_serie,
            m.uuid_materiel,
            m.os_nom,
            m.os_type,
            m.os_version,
            str(m.disparue_le),
            str(m.derniere_vue_le),
        ]
        h.update(b"\nM:")
        h.update(json.dumps(ligne_m).encode("utf-8"))
    if source is not None and source.id is not None and connues:
        for mid, cve_id in session.exec(
            select(EdrMachineCve.machine_id, EdrMachineCve.cve_id)
            .join(EdrMachine, EdrMachine.id == EdrMachineCve.machine_id)
            .where(EdrMachine.source_id == source.id)
            .order_by(EdrMachineCve.machine_id, EdrMachineCve.cve_id)
            .execution_options(yield_per=LOT_LECTURE)
        ):
            h.update(f"\nC:{mid}:{cve_id}".encode("utf-8"))
        for mid, editeur, produit, version in session.exec(
            select(
                EdrMachineLogiciel.machine_id,
                EdrMachineLogiciel.editeur,
                EdrMachineLogiciel.produit,
                EdrMachineLogiciel.version,
            )
            .join(EdrMachine, EdrMachine.id == EdrMachineLogiciel.machine_id)
            .where(EdrMachine.source_id == source.id)
            .order_by(
                EdrMachineLogiciel.machine_id,
                EdrMachineLogiciel.produit,
                EdrMachineLogiciel.version,
                EdrMachineLogiciel.editeur,
            )
            .execution_options(yield_per=LOT_LECTURE)
        ):
            h.update(b"\nL:")
            h.update(json.dumps([mid, editeur, produit, version]).encode("utf-8"))
    return h.hexdigest()


def detail_reglages(avant: dict, apres: dict) -> Optional[str]:
    """Trace ancienne -> nouvelle valeur pour les seuls champs modifies ; None si rien ne change."""
    changements: list[str] = []
    for champ in sorted(apres.keys()):
        if avant.get(champ) == apres[champ]:
            continue
        if champ == "correspondance_ou":
            nb_avant = len(avant.get(champ) or [])
            nb_apres = len(apres[champ] or [])
            mot = "règle" if nb_apres <= 1 else "règles"
            changements.append(f"correspondance_ou : {nb_avant} -> {nb_apres} {mot}")
        elif champ == "comptes_ignores":
            nb_avant = len(avant.get(champ) or [])
            nb_apres = len(apres[champ] or [])
            mot = "motif" if nb_apres <= 1 else "motifs"
            changements.append(f"comptes_ignores : {nb_avant} -> {nb_apres} {mot}")
        else:
            changements.append(f"{champ} : {avant.get(champ)} -> {apres[champ]}")
    return " ; ".join(changements) if changements else None


def _comparer(
    connues: list[EdrMachine],
    lecture: LectureCsv,
    *,
    cves_actives: int = 0,
    logiciels_actifs: int = 0,
    verifier_cves_vide: bool = False,
    verifier_logiciels_vide: bool = False,
) -> PlanImport:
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
    cves_vides = verifier_cves_vide and lecture.cves_total == 0 and cves_actives > MIN_DISPARUES
    logiciels_vides = verifier_logiciels_vide and lecture.logiciels_total == 0 and logiciels_actifs > MIN_DISPARUES
    parties_vides = [
        nom
        for nom, vide in (("cves", cves_vides), ("logiciels", logiciels_vides))
        if vide
    ]
    alerte: Optional[dict] = None
    confirmation = False
    if nb_actives > 0:
        if len(lecture.machines) == 0:
            confirmation = True
            alerte = {"code": "fichier_vide", "disparues": nb_disp, "actives": nb_actives}
        elif nb_disp > max(MIN_DISPARUES, PART_DISPARUES * nb_actives) or (nb_actives >= 2 and nb_disp * 2 >= nb_actives):
            confirmation = True
            alerte = {"code": "chute_importante", "disparues": nb_disp, "actives": nb_actives}
            if parties_vides:
                alerte["parties_vides"] = parties_vides
    if not confirmation:
        if cves_vides and logiciels_vides:
            confirmation = True
            alerte = {
                "code": "cves_et_logiciels_vides",
                "disparues": cves_actives + logiciels_actifs,
                "actives": cves_actives + logiciels_actifs,
            }
        elif cves_vides:
            confirmation = True
            alerte = {"code": "cves_vides", "disparues": cves_actives, "actives": cves_actives}
        elif logiciels_vides:
            confirmation = True
            alerte = {"code": "logiciels_vides", "disparues": logiciels_actifs, "actives": logiciels_actifs}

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
            "sans_date": lecture.sans_date,
        },
    }


def detail_trace(
    compte: dict,
    *,
    cves_machine_inconnue: Optional[int] = None,
    logiciels_machine_inconnue: Optional[int] = None,
) -> str:
    """Trace d'audit minimale : des nombres uniquement, aucun nom de machine, CVE ou fichier."""
    trace = (
        f"lues : {compte['lues']} ; nouvelles : {compte['nouvelles']} ; "
        f"mises_a_jour : {compte['mises_a_jour']} ; disparues : {compte['disparues']} ; "
        f"reapparues : {compte['reapparues']} ; cves : {compte['cves']} ; "
        f"cves_ignorees : {compte['cves_ignorees']} ; logiciels : {compte['logiciels']}"
    )
    if cves_machine_inconnue is not None:
        trace += f" ; cves_machine_inconnue : {cves_machine_inconnue}"
    if logiciels_machine_inconnue is not None:
        trace += f" ; logiciels_machine_inconnue : {logiciels_machine_inconnue}"
    return trace


def apercu(
    session: Session,
    raw: bytes,
    demande: DemandeImportEdr,
    *,
    max_octets: int = MAX_OCTETS_ECRAN,
) -> dict:
    """Apercu d'un import CSV EDR : valide, calcule les compteurs et l'empreinte, n'ecrit rien en base."""
    lecture = lire(
        raw,
        max_octets=max_octets,
        max_cves_par_machine=edr_socle.max_cves_par_machine(session),
        max_cves_total=edr_socle.max_cves_total(session),
        max_logiciels_par_machine=edr_socle.max_logiciels_par_machine(session),
    )
    source, nom = _resoudre_source(session, demande, ecriture=False)
    connues = _connues_source(session, source)
    if not lecture.machines and not connues:
        raise HTTPException(422, FICHIER_VIDE)
    plan = _comparer(connues, lecture)
    empreinte = _empreinte(session, raw, source, nom, connues)
    return _construire_reponse(lecture, plan, source, nom, empreinte, simulation=True)


def _inserer_lot(session: Session, table, lot: list[dict]) -> None:
    """Insere un lot de dictionnaires en SQLAlchemy Core dans la transaction courante."""
    if lot:
        session.execute(insert(table), lot)


def _ecrire_filles_par_lots(session: Session, paires: list[tuple[int, MachineLue]]) -> None:
    """Produit et insere les CVE et logiciels par lots Core bornes sans construire tous les dictionnaires en memoire."""
    table_cves = EdrMachineCve.__table__
    table_logiciels = EdrMachineLogiciel.__table__
    lot_cves: list[dict] = []
    lot_logiciels: list[dict] = []

    for machine_id, lue in paires:
        for cve in lue.cves:
            lot_cves.append({"machine_id": machine_id, "cve_id": cve})
            if len(lot_cves) >= LOT_INSERTION:
                _inserer_lot(session, table_cves, lot_cves)
                lot_cves.clear()
        for logi in lue.logiciels:
            lot_logiciels.append(
                {
                    "machine_id": machine_id,
                    "editeur": logi.editeur,
                    "produit": logi.produit,
                    "version": logi.version,
                }
            )
            if len(lot_logiciels) >= LOT_INSERTION:
                _inserer_lot(session, table_logiciels, lot_logiciels)
                lot_logiciels.clear()

    if lot_cves:
        _inserer_lot(session, table_cves, lot_cves)
    if lot_logiciels:
        _inserer_lot(session, table_logiciels, lot_logiciels)


def _synchroniser_suivis_par_serie(session: Session, source_id: int, maintenant: datetime) -> None:
    """Ecrit ou met a jour edr_suivi au rattachement par serie unique sans modifier aucune fiche Asset (C4).

    Un nom_reference deja enregistre n'est jamais ecrase, sinon 'Nom change' n'apparaitrait jamais.
    Ne rattache rien en cas de doublon de serie (cote EDR ou cote fiches).
    """
    machines = list(
        session.exec(
            select(EdrMachine)
            .where(EdrMachine.source_id == source_id, col(EdrMachine.disparue_le).is_(None))
            .order_by(EdrMachine.id)
        ).all()
    )
    if not machines:
        return

    suivis_par_cle: dict[str, EdrSuivi] = {
        sv.id_edr.casefold(): sv
        for sv in session.exec(select(EdrSuivi).where(EdrSuivi.source_id == source_id)).all()
    }

    edr_par_serie: dict[str, list[EdrMachine]] = {}
    for m in machines:
        sn = edr_moteur.normaliser_numero_serie(m.numero_serie)
        if sn:
            edr_par_serie.setdefault(sn, []).append(m)

    assets_par_serie: dict[str, list[int]] = {}
    for aid, sn_brut in session.exec(
        select(Asset.id, Asset.numero_serie).where(col(Asset.numero_serie).is_not(None))
    ).all():
        if aid is None:
            continue
        sn = edr_moteur.normaliser_numero_serie(sn_brut)
        if sn:
            assets_par_serie.setdefault(sn, []).append(int(aid))

    from . import edr_changements

    for m in machines:
        cle = m.id_edr.casefold()
        sv = suivis_par_cle.get(cle)
        if sv is not None:
            sv.derniere_vue_edr_le = m.derniere_vue_le
            sv.maj_le = maintenant

        sn = edr_moteur.normaliser_numero_serie(m.numero_serie)
        if not sn:
            continue
        if len(edr_par_serie.get(sn, ())) != 1:
            continue
        cands = assets_par_serie.get(sn, ())
        if len(cands) != 1:
            continue
        asset_id = cands[0]
        est_mobile = edr_changements.determiner_categorie(m.os_type, m.os_nom) == "mobile"
        nom_ref = None if est_mobile else m.nom_hote

        if sv is None:
            sv = EdrSuivi(
                source_id=source_id,
                id_edr=m.id_edr,
                asset_id=asset_id,
                nom_reference=nom_ref,
                serie_reference=m.numero_serie,
                rattache_le=maintenant,
                derniere_vue_edr_le=m.derniere_vue_le,
                cree_le=maintenant,
                maj_le=maintenant,
            )
            session.add(sv)
            suivis_par_cle[cle] = sv
        else:
            if sv.asset_id is None:
                sv.asset_id = asset_id
                sv.nom_reference = nom_ref
                sv.serie_reference = m.numero_serie
                sv.rattache_le = maintenant
            else:
                if not est_mobile and not sv.nom_reference:
                    sv.nom_reference = nom_ref
                if not sv.serie_reference:
                    sv.serie_reference = m.numero_serie
            session.add(sv)


def _requete_verrou_salaries_edr(salaries_ids: Iterable[int]):
    """Rang 3 (ordre_verrous.py) : verrouille en FOR KEY SHARE, par identifiant croissant, les seuls
    salaries reconnus dans une lecture API EDR avant verrouiller_edr_machines (rang 7)."""
    ids = sorted({int(i) for i in salaries_ids if i is not None})
    return (
        select(User.id, User.statut)
        .where(col(User.id).in_(ids))
        .order_by(User.id)
        .with_for_update(read=True, key_share=True)
    )


def _statut_materiel_admissible_dernier_utilisateur(
    statut: AssetStatus | None,
    attr_id: int | None,
) -> bool:
    """Vrai si le statut du materiel est accepte par la remise (stock, rendu) ou l'echange (affecte detenu)."""
    if statut in (AssetStatus.stock, AssetStatus.rendu):
        return attr_id is None
    if statut == AssetStatus.affecte:
        return attr_id is not None
    return False


def _mettre_a_jour_dernier_utilisateur_suivis(
    session: Session,
    source_id: int,
    machines: list[MachineLue],
    maintenant: datetime,
    *,
    actifs_ids: Optional[set[int]] = None,
) -> None:
    """Met a jour les 3 champs dernier utilisateur sur edr_suivi sans historique (C20, C22, C24, C35)."""
    suivis_par_cle: dict[str, EdrSuivi] = {
        sv.id_edr.casefold(): sv
        for sv in session.exec(select(EdrSuivi).where(EdrSuivi.source_id == source_id)).all()
    }
    if not suivis_par_cle:
        return
    asset_ids = sorted({int(sv.asset_id) for sv in suivis_par_cle.values() if sv.asset_id is not None})
    statut_par_asset: dict[int, AssetStatus] = {}
    attributaire_par_asset: dict[int, int] = {}
    if asset_ids:
        for aid, st in session.exec(
            select(Asset.id, Asset.statut).where(col(Asset.id).in_(asset_ids))
        ).all():
            if aid is not None:
                statut_par_asset[int(aid)] = st
        lignes_det = session.exec(
            select(AssignmentAsset.asset_id, Assignment.user_id)
            .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
            .join(Asset, Asset.id == AssignmentAsset.asset_id)
            .where(
                col(AssignmentAsset.asset_id).in_(asset_ids),
                Assignment.statut == "en_cours",
                Asset.statut == AssetStatus.affecte,
                col(AssignmentAsset.date_retour).is_(None),
            )
        ).all()
        for aid, uid in lignes_det:
            if aid is not None and uid is not None:
                attributaire_par_asset[int(aid)] = int(uid)

    if actifs_ids is None:
        ids_reconnus = sorted(
            {int(m.dernier_utilisateur_id) for m in machines if m.dernier_utilisateur_id is not None}
        )
        actifs_ids = (
            {
                int(uid)
                for uid, st in session.exec(
                    select(User.id, User.statut).where(col(User.id).in_(ids_reconnus))
                ).all()
                if uid is not None and st == "actif"
            }
            if ids_reconnus
            else set()
        )

    limite_conservation = maintenant - timedelta(
        days=edr_socle.conservation_dernier_utilisateur_jours(session)
    )
    decisions_a_supprimer: list[tuple[int, str]] = []

    def _effacer_observation(sv: EdrSuivi) -> None:
        if (
            sv.dernier_utilisateur_id is not None
            or sv.dernier_utilisateur_premiere_vue_le is not None
            or sv.dernier_utilisateur_derniere_vue_le is not None
        ):
            sv.dernier_utilisateur_id = None
            sv.dernier_utilisateur_premiere_vue_le = None
            sv.dernier_utilisateur_derniere_vue_le = None
            session.add(sv)
        decisions_a_supprimer.append((source_id, sv.id_edr))

    for lue in machines:
        sv = suivis_par_cle.get(lue.id_edr.casefold())
        if sv is None:
            continue
        if sv.asset_id is None:
            _effacer_observation(sv)
            continue
        aid = int(sv.asset_id)
        attr_id = attributaire_par_asset.get(aid)
        if not _statut_materiel_admissible_dernier_utilisateur(statut_par_asset.get(aid), attr_id):
            _effacer_observation(sv)
            continue
        vue = lue.derniere_vue_le
        if vue is not None and vue.tzinfo is not None:
            vue = vue.astimezone(timezone.utc).replace(tzinfo=None)
        if vue is None or vue < limite_conservation:
            _effacer_observation(sv)
            continue
        uid = lue.dernier_utilisateur_id
        if uid is not None and uid not in actifs_ids:
            uid = None
        if uid is None or uid == attr_id:
            _effacer_observation(sv)
            continue
        if sv.dernier_utilisateur_id == uid and sv.dernier_utilisateur_premiere_vue_le is not None:
            if (
                sv.dernier_utilisateur_derniere_vue_le is None
                or vue > sv.dernier_utilisateur_derniere_vue_le
            ):
                sv.dernier_utilisateur_derniere_vue_le = vue
                session.add(sv)
        else:
            if sv.dernier_utilisateur_id is not None and sv.dernier_utilisateur_id != uid:
                decisions_a_supprimer.append((source_id, sv.id_edr))
            sv.dernier_utilisateur_id = uid
            sv.dernier_utilisateur_premiere_vue_le = vue
            sv.dernier_utilisateur_derniere_vue_le = vue
            session.add(sv)

    if decisions_a_supprimer:
        edr_socle.supprimer_decisions_utilisateur_different(session, decisions_a_supprimer)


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
    lecture = lire(
        raw,
        max_octets=max_octets,
        max_cves_par_machine=edr_socle.max_cves_par_machine(session),
        max_cves_total=edr_socle.max_cves_total(session),
        max_logiciels_par_machine=edr_socle.max_logiciels_par_machine(session),
    )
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
        if source.mode != "csv":
            raise HTTPException(409, SOURCE_MODE_NON_CSV)

    connues = _connues_source(session, source)
    if not lecture.machines and not connues:
        raise HTTPException(422, FICHIER_VIDE)

    empreinte = _empreinte(session, raw, source, nom, connues)
    if demande.attendu != empreinte:
        raise HTTPException(409, APERCU_PERIME)

    plan = _comparer(connues, lecture)
    if plan.confirmation_requise and not demande.confirmer_disparitions:
        raise HTTPException(409, CONFIRMATION_REQUISE)

    maintenant = utcnow()
    try:
        if source is None:
            source = EdrSource(nom=nom, mode="csv")
        source.derniere_lecture_le = maintenant
        source.dernier_statut = "ok"
        source.dernier_motif = None
        session.add(source)
        session.flush()

        ids_maj = [m.id for m, _ in plan.mises_a_jour if m.id is not None]
        for i in range(0, len(ids_maj), LOT_SUPPRESSION):
            lot = ids_maj[i : i + LOT_SUPPRESSION]
            session.exec(delete(EdrMachineCve).where(col(EdrMachineCve.machine_id).in_(lot)))
            session.exec(delete(EdrMachineLogiciel).where(col(EdrMachineLogiciel.machine_id).in_(lot)))

        for i in range(0, len(plan.mises_a_jour), LOT_INSERTION):
            lot_maj = [
                {
                    "id": existante.id,
                    "nom_hote": lue.nom_hote,
                    "numero_serie": lue.numero_serie,
                    "uuid_materiel": lue.uuid_materiel,
                    "os_nom": lue.os_nom,
                    "os_type": lue.os_type,
                    "os_version": lue.os_version,
                    "derniere_vue_le": lue.derniere_vue_le or maintenant,
                    "disparue_le": None,
                }
                for existante, lue in plan.mises_a_jour[i : i + LOT_INSERTION]
            ]
            if lot_maj:
                session.execute(update(EdrMachine), lot_maj)

        nouvelles_ids: list[tuple[int, MachineLue]] = []
        table_machines = EdrMachine.__table__
        for i in range(0, len(plan.nouvelles), LOT_INSERTION):
            tranche = plan.nouvelles[i : i + LOT_INSERTION]
            lot_nouvelles = [
                {
                    "source_id": source.id,
                    "id_edr": lue.id_edr,
                    "nom_hote": lue.nom_hote,
                    "numero_serie": lue.numero_serie,
                    "uuid_materiel": lue.uuid_materiel,
                    "os_nom": lue.os_nom,
                    "os_type": lue.os_type,
                    "os_version": lue.os_version,
                    "derniere_vue_le": lue.derniere_vue_le or maintenant,
                    "disparue_le": None,
                    "cree_le": maintenant,
                }
                for lue in tranche
            ]
            ids_inseres = list(
                session.execute(
                    insert(table_machines).returning(table_machines.c.id, sort_by_parameter_order=True),
                    lot_nouvelles,
                ).scalars().all()
            )
            nouvelles_ids.extend(zip(ids_inseres, tranche, strict=True))

        ids_disparues = [absente.id for absente in plan.disparues if absente.id is not None]
        for i in range(0, len(ids_disparues), LOT_SUPPRESSION):
            lot_disp = ids_disparues[i : i + LOT_SUPPRESSION]
            session.execute(
                update(table_machines).where(table_machines.c.id.in_(lot_disp)).values(disparue_le=maintenant)
            )

        paires_filles = [(m.id, lue) for m, lue in plan.mises_a_jour if m.id is not None] + nouvelles_ids
        _ecrire_filles_par_lots(session, paires_filles)
        _synchroniser_suivis_par_serie(session, int(source.id), maintenant)

        reponse = _construire_reponse(lecture, plan, source, nom, empreinte, simulation=False)
        session.flush()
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
    for i in range(0, len(ids), LOT_SUPPRESSION):
        lot_effacees, lot_cves, lot_logiciels = edr_socle.effacer_machines(session, ids[i : i + LOT_SUPPRESSION])
        effacees += lot_effacees
        cves += lot_cves
        logiciels += lot_logiciels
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


def purger_sources_non_lues(session: Session, maintenant: datetime) -> int:
    """Efface les machines des sources coupees (EDR desactive ou autre mode), le delai regle apres la plus recente des
    deux dates : derniere lecture reussie, coupure.

    Une source active dont les lectures echouent garde ses machines : son etat en erreur le signale. Une source jamais
    lue n'est pas visee. Le verrou de brique exclut un import ou une synchronisation concurrente ; au-dela de
    PURGE_LOT_MAX, le passage suivant prend la suite. Ferme sa transaction meme quand rien n'est efface.
    """
    _verrouiller_brique(session)
    limite = maintenant - timedelta(days=edr_socle.conservation_sans_lecture_jours(session))
    non_lues = select(EdrSource.id).where(col(EdrSource.derniere_lecture_le) < limite)
    if edr_socle.source_active(session):
        non_lues = non_lues.where(EdrSource.mode != edr_socle.mode_source(session))
    # Lue apres actif et mode : une coupure validee entre-temps arrive avec sa date.
    coupure = edr_socle.coupure_le(session)
    if coupure is not None and coupure >= limite:
        session.rollback()
        return 0
    source_ids = list(session.exec(non_lues).all())
    if not source_ids:
        session.rollback()
        return 0
    ids = verrouiller_edr_machines(
        session,
        col(EdrMachine.source_id).in_(source_ids),
        limite=edr_socle.PURGE_LOT_MAX,
        sans_attente=True,
    )
    effacees, cves, logiciels = (0, 0, 0)
    if ids:
        effacees, cves, logiciels = edr_socle.effacer_machines(session, ids)
    suivi_ids = list(
        session.exec(
            select(EdrSuivi.id)
            .where(col(EdrSuivi.source_id).in_(source_ids))
            .order_by(EdrSuivi.id)
            .limit(edr_socle.PURGE_LOT_MAX)
            .with_for_update(skip_locked=True)
        ).all()
    )
    suivis = int(session.exec(delete(EdrSuivi).where(col(EdrSuivi.id).in_(suivi_ids))).rowcount or 0) if suivi_ids else 0
    dec_ids = list(
        session.exec(
            select(EdrDecision.id)
            .where(col(EdrDecision.source_id).in_(source_ids))
            .order_by(EdrDecision.id)
            .limit(edr_socle.PURGE_LOT_MAX)
            .with_for_update(skip_locked=True)
        ).all()
    )
    decisions = int(session.exec(delete(EdrDecision).where(col(EdrDecision.id).in_(dec_ids))).rowcount or 0) if dec_ids else 0
    if effacees == 0 and suivis == 0 and decisions == 0:
        session.rollback()
        return 0
    detail = f"source non lue ; machines supprimees : {effacees} ; cves : {cves} ; logiciels : {logiciels}"
    if suivis or decisions:
        detail += f" ; suivis : {suivis} ; decisions : {decisions}"
    audit_scelle(
        session,
        "systeme",
        "edr_purge",
        detail=detail,
    )
    session.commit()
    return effacees + suivis + decisions


def _parties_vides_valides(valeur: object) -> Optional[set[str]]:
    if valeur is None:
        return set()
    if not isinstance(valeur, (list, tuple, set)):
        return None
    ensemble: set[str] = set()
    for item in valeur:
        if item not in ("cves", "logiciels"):
            return None
        ensemble.add(item)
    return ensemble


def _alerte_couverte_par_confirmation(
    alerte: Optional[dict],
    alerte_confirmee: Optional[dict],
) -> bool:
    """Vrai si aucune alerte n'est active ou si l'alerte confirmee couvre exactement celle-ci."""
    if alerte is None:
        return True
    if not isinstance(alerte_confirmee, dict):
        return False
    code_actuel = alerte.get("code")
    code_confirme = alerte_confirmee.get("code")
    disp_actuel = alerte.get("disparues")
    disp_confirme = alerte_confirmee.get("disparues")
    actives_actuel = alerte.get("actives")
    actives_confirme = alerte_confirmee.get("actives")
    if (
        not isinstance(code_actuel, str)
        or code_actuel != code_confirme
        or isinstance(disp_actuel, bool)
        or isinstance(disp_confirme, bool)
        or not isinstance(disp_actuel, int)
        or not isinstance(disp_confirme, int)
        or disp_confirme < 0
        or isinstance(actives_actuel, bool)
        or isinstance(actives_confirme, bool)
        or not isinstance(actives_actuel, int)
        or not isinstance(actives_confirme, int)
        or actives_confirme < 0
        or actives_actuel != actives_confirme
    ):
        return False
    if disp_actuel > disp_confirme:
        return False
    parties_actuelles = _parties_vides_valides(alerte.get("parties_vides"))
    parties_confirmees = _parties_vides_valides(alerte_confirmee.get("parties_vides"))
    if parties_actuelles is None or parties_confirmees is None:
        return False
    return parties_actuelles.issubset(parties_confirmees)


def enregistrer_cliche_api(
    session: Session,
    machines: list[MachineLue],
    *,
    nom_source: str,
    cves_total: int,
    cves_ignorees: int,
    logiciels_total: int,
    sans_date: int,
    confirmer_disparitions: bool,
    acteur: str,
    action_audit: str = "edr_api_sync",
    ip: Optional[str] = None,
    cves_machine_inconnue: int = 0,
    logiciels_machine_inconnue: int = 0,
    lire_cves: bool = False,
    lire_logiciels: bool = False,
    alerte_confirmee: Optional[dict] = None,
    suivre_dernier_utilisateur: bool = False,
    maintenant: Optional[datetime] = None,
) -> tuple[str, dict, Optional[dict]]:
    """Ecrit atomiquement un cliche EDR issu de l'API dans la source unique en mode 'api'.

    Respecte ordre_verrous.py : rang 1 (4_100_881) -> rang 3 (users FOR KEY SHARE par id croissant
    si suivi du dernier utilisateur actif) -> rang 7 (verrouiller_edr_machines) ->
    ligne EdrSource -> tables filles -> rang 8 (audit_scelle) dans la meme transaction.
    Si une chute importante ou un cliche vide survient sans confirmation explicite, rien n'est
    ecrit dans edr_machines et la fonction renvoie ("a_confirmer", compte, alerte_reduction).
    """
    lecture = LectureCsv(
        machines=machines,
        cves_total=cves_total,
        cves_ignorees=cves_ignorees,
        logiciels_total=logiciels_total,
        colonnes_ignorees=0,
        sans_date=sans_date,
    )
    _verrouiller_brique(session)

    actifs_ids_verrouilles: set[int] = set()
    if suivre_dernier_utilisateur:
        ids_reconnus = sorted(
            {int(m.dernier_utilisateur_id) for m in lecture.machines if m.dernier_utilisateur_id is not None}
        )
        if ids_reconnus:
            lignes_users = session.exec(_requete_verrou_salaries_edr(ids_reconnus)).all()
            actifs_ids_verrouilles = {
                int(uid) for uid, statut_u in lignes_users if uid is not None and statut_u == "actif"
            }

    source = session.exec(
        select(EdrSource).where(EdrSource.mode == "api").order_by(EdrSource.id)
    ).first()
    cible_source_id = source.id if (source is not None and source.id is not None) else -1
    verrouiller_edr_machines(session, col(EdrMachine.source_id) == cible_source_id)
    if source is not None and source.id is not None:
        source = session.get(EdrSource, source.id, with_for_update=True, populate_existing=True)

    connues = _connues_source(session, source)
    cves_actives = 0
    logiciels_actifs = 0
    if source is not None and source.id is not None:
        if lire_cves:
            cves_actives = int(
                session.exec(
                    select(func.count())
                    .select_from(EdrMachineCve)
                    .join(EdrMachine, EdrMachineCve.machine_id == EdrMachine.id)
                    .where(EdrMachine.source_id == source.id, col(EdrMachine.disparue_le).is_(None))
                ).one()
            )
        if lire_logiciels:
            logiciels_actifs = int(
                session.exec(
                    select(func.count())
                    .select_from(EdrMachineLogiciel)
                    .join(EdrMachine, EdrMachineLogiciel.machine_id == EdrMachine.id)
                    .where(EdrMachine.source_id == source.id, col(EdrMachine.disparue_le).is_(None))
                ).one()
            )
    plan = _comparer(
        connues,
        lecture,
        cves_actives=cves_actives,
        logiciels_actifs=logiciels_actifs,
        verifier_cves_vide=lire_cves,
        verifier_logiciels_vide=lire_logiciels,
    )
    compte = {
        "lues": len(lecture.machines),
        "nouvelles": len(plan.nouvelles),
        "mises_a_jour": len(plan.mises_a_jour),
        "disparues": len(plan.disparues),
        "reapparues": len(plan.reapparues),
        "cves": lecture.cves_total,
        "cves_ignorees": lecture.cves_ignorees,
        "logiciels": lecture.logiciels_total,
        "colonnes_ignorees": 0,
        "sans_date": lecture.sans_date,
    }
    if plan.confirmation_requise and (
        not confirmer_disparitions
        or not _alerte_couverte_par_confirmation(plan.alerte_reduction, alerte_confirmee)
    ):
        return "a_confirmer", compte, plan.alerte_reduction

    maintenant = maintenant or utcnow()
    if source is None:
        source = EdrSource(nom=nom_source, mode="api")
    source.derniere_lecture_le = maintenant
    source.dernier_statut = "ok"
    source.dernier_motif = None
    session.add(source)
    session.flush()

    ids_maj = [m.id for m, _ in plan.mises_a_jour if m.id is not None]
    for i in range(0, len(ids_maj), LOT_SUPPRESSION):
        lot = ids_maj[i : i + LOT_SUPPRESSION]
        session.exec(delete(EdrMachineCve).where(col(EdrMachineCve.machine_id).in_(lot)))
        session.exec(delete(EdrMachineLogiciel).where(col(EdrMachineLogiciel.machine_id).in_(lot)))

    for i in range(0, len(plan.mises_a_jour), LOT_INSERTION):
        lot_maj = [
            {
                "id": existante.id,
                "nom_hote": lue.nom_hote,
                "numero_serie": lue.numero_serie,
                "uuid_materiel": lue.uuid_materiel,
                "os_nom": lue.os_nom,
                "os_type": lue.os_type,
                "os_version": lue.os_version,
                "type_propose_id": lue.type_propose_id,
                "derniere_vue_le": lue.derniere_vue_le or maintenant,
                "disparue_le": None,
            }
            for existante, lue in plan.mises_a_jour[i : i + LOT_INSERTION]
        ]
        if lot_maj:
            session.execute(update(EdrMachine), lot_maj)

    nouvelles_ids: list[tuple[int, MachineLue]] = []
    table_machines = EdrMachine.__table__
    for i in range(0, len(plan.nouvelles), LOT_INSERTION):
        tranche = plan.nouvelles[i : i + LOT_INSERTION]
        lot_nouvelles = [
            {
                "source_id": source.id,
                "id_edr": lue.id_edr,
                "nom_hote": lue.nom_hote,
                "numero_serie": lue.numero_serie,
                "uuid_materiel": lue.uuid_materiel,
                "os_nom": lue.os_nom,
                "os_type": lue.os_type,
                "os_version": lue.os_version,
                "type_propose_id": lue.type_propose_id,
                "derniere_vue_le": lue.derniere_vue_le or maintenant,
                "disparue_le": None,
                "cree_le": maintenant,
            }
            for lue in tranche
        ]
        ids_inseres = list(
            session.execute(
                insert(table_machines).returning(table_machines.c.id, sort_by_parameter_order=True),
                lot_nouvelles,
            ).scalars().all()
        )
        nouvelles_ids.extend(zip(ids_inseres, tranche, strict=True))

    ids_disparues = [absente.id for absente in plan.disparues if absente.id is not None]
    for i in range(0, len(ids_disparues), LOT_SUPPRESSION):
        lot_disp = ids_disparues[i : i + LOT_SUPPRESSION]
        session.execute(
            update(table_machines).where(table_machines.c.id.in_(lot_disp)).values(disparue_le=maintenant)
        )

    paires_filles = [(m.id, lue) for m, lue in plan.mises_a_jour if m.id is not None] + nouvelles_ids
    _ecrire_filles_par_lots(session, paires_filles)
    _synchroniser_suivis_par_serie(session, int(source.id), maintenant)
    if suivre_dernier_utilisateur:
        _mettre_a_jour_dernier_utilisateur_suivis(
            session,
            int(source.id),
            lecture.machines,
            maintenant,
            actifs_ids=actifs_ids_verrouilles,
        )

    session.flush()
    audit_scelle(
        session,
        acteur,
        action_audit,
        target=f"edr_sources/{source.id}",
        ip=ip,
        detail=detail_trace(
            compte,
            cves_machine_inconnue=cves_machine_inconnue,
            logiciels_machine_inconnue=logiciels_machine_inconnue,
        ),
    )
    return "ok", compte, None
