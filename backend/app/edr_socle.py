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
"""Socle de la source d'inventaire et de vulnerabilites (lot E1) : reglages bornes et purge planifiee.

Desactive par defaut. Aucune donnee nominative ni CVE dans les traces d'audit.
"""
from datetime import datetime, timedelta
import json

from fastapi import HTTPException
from sqlalchemy import and_, delete
from sqlmodel import Session, col, select

from . import appsettings
from .audit import audit_scelle
from .models import AssetType, EdrMachine, EdrMachineCve, EdrMachineLogiciel
from .ordre_verrous import verrouiller_edr_machines

CLE_ACTIF = "edr_actif"
CLE_MODE = "edr_mode"
CLE_FREQUENCE_HEURES = "edr_frequence_heures"
CLE_DELAI_NOUVEL_ESSAI_MIN = "edr_delai_nouvel_essai_minutes"
CLE_SEUIL_OBSOLESCENCE_JOURS = "edr_seuil_obsolescence_jours"
CLE_SEUIL_ALERTE_HEURES = "edr_seuil_alerte_heures"
CLE_CONSERVATION_JOURS = "edr_conservation_jours"
CLE_TYPES_SUIVIS = "edr_types_materiel_suivis"

MODES_AUTORISES = frozenset({"csv", "api"})
MODE_DEFAUT = "csv"

CONSERVATION_DEFAUT = 30
CONSERVATION_MIN = 7
CONSERVATION_MAX = 365
PURGE_LOT_MAX = 1000
MAX_TYPES_SUIVIS = 500

# champ -> (cle_setting, defaut, minimum, maximum, illisible)
REGLAGES_ENTIERS: dict[str, tuple[str, int, int, int, int]] = {
    "frequence_heures": (CLE_FREQUENCE_HEURES, 6, 1, 24, 24),
    "delai_nouvel_essai_minutes": (CLE_DELAI_NOUVEL_ESSAI_MIN, 60, 15, 360, 360),
    "seuil_obsolescence_jours": (CLE_SEUIL_OBSOLESCENCE_JOURS, 7, 1, 90, 7),
    "seuil_alerte_heures": (CLE_SEUIL_ALERTE_HEURES, 48, 6, 168, 48),
    "conservation_jours": (CLE_CONSERVATION_JOURS, CONSERVATION_DEFAUT, CONSERVATION_MIN, CONSERVATION_MAX, CONSERVATION_MAX),
}
CHAMPS_AUTORISES = frozenset({"actif", "mode", "types_materiel_suivis_ids", *REGLAGES_ENTIERS.keys()})
CLES_REGLAGES: tuple[str, ...] = tuple(
    sorted((CLE_ACTIF, CLE_MODE, CLE_TYPES_SUIVIS, *(spec[0] for spec in REGLAGES_ENTIERS.values())))
)


def source_active(session: Session) -> bool:
    """Source EDR activee ? Desactivee par defaut (absente ou 0)."""
    return (appsettings.get(session, CLE_ACTIF) or "0").strip().lower() in ("1", "true", "oui", "on")


def mode_source(session: Session) -> str:
    brut = (appsettings.get(session, CLE_MODE) or MODE_DEFAUT).strip().lower()
    return brut if brut in MODES_AUTORISES else MODE_DEFAUT


def _lire_entier_reglage(session: Session, champ: str) -> int:
    cle, defaut, minimum, maximum, illisible = REGLAGES_ENTIERS[champ]
    return appsettings.lire_entier(appsettings.get(session, cle), defaut, minimum, maximum, illisible=illisible)


def conservation_jours(session: Session) -> int:
    """Conservation d'une machine EDR absente avant purge ; valeur illisible = conservation maximale."""
    return _lire_entier_reglage(session, "conservation_jours")


def _lire_ids_types_bruts(session: Session) -> list[int]:
    brut = appsettings.get(session, CLE_TYPES_SUIVIS)
    if not brut:
        return []
    try:
        donnees = json.loads(brut)
    except (TypeError, ValueError):
        return []
    if not isinstance(donnees, list):
        return []
    ids: list[int] = []
    for item in donnees:
        if isinstance(item, bool) or not isinstance(item, int) or item < 1 or item > 2_147_483_647:
            continue
        ids.append(item)
    return sorted(set(ids))[:MAX_TYPES_SUIVIS]


def types_materiel_suivis_ids(session: Session) -> list[int]:
    """Identifiants AssetType existants suivis par l'EDR (ignores silencieusement si supprimes)."""
    ids = _lire_ids_types_bruts(session)
    if not ids:
        return []
    existants = session.exec(select(AssetType.id).where(col(AssetType.id).in_(ids))).all()
    return sorted(int(i) for i in existants if i is not None)


def types_materiel_suivis_noms(session: Session) -> set[str]:
    """Noms (en minuscules) des types de materiel suivis (inclut les types desactives pour les actifs existants)."""
    ids = _lire_ids_types_bruts(session)
    if not ids:
        return set()
    noms = session.exec(select(AssetType.nom).where(col(AssetType.id).in_(ids))).all()
    return {n.strip().lower() for n in noms if n and n.strip()}


def lire_reglages(session: Session) -> dict:
    """Renvoie l'ensemble des reglages globaux de la source EDR."""
    resultat: dict = {
        "actif": source_active(session),
        "mode": mode_source(session),
        "types_materiel_suivis_ids": types_materiel_suivis_ids(session),
    }
    for champ in REGLAGES_ENTIERS:
        resultat[champ] = _lire_entier_reglage(session, champ)
    return resultat


def enregistrer_reglages(session: Session, valeurs: dict) -> dict:
    """Valide toutes les bornes avant toute ecriture (422 si invalide, rien n'est modifie).

    Ne controle aucun droit, n'ecrit aucune trace d'audit et ne fait pas de commit :
    l'appelant (route HTTP /v1 en E2) assure le controle de role, la trace scellee et le commit
    dans la meme transaction.
    """
    if not isinstance(valeurs, dict):
        raise HTTPException(422, "Format de réglages invalide")
    inconnus = set(valeurs.keys()) - CHAMPS_AUTORISES
    if inconnus:
        raise HTTPException(422, f"Réglage non pris en charge : {', '.join(sorted(inconnus))}")

    ecritures: list[tuple[str, str]] = []
    if "actif" in valeurs:
        if not isinstance(valeurs["actif"], bool):
            raise HTTPException(422, "actif doit être un booléen")
        ecritures.append((CLE_ACTIF, "1" if valeurs["actif"] else "0"))

    if "mode" in valeurs:
        mode = valeurs["mode"]
        if not isinstance(mode, str) or mode not in MODES_AUTORISES:
            raise HTTPException(422, "mode doit valoir 'csv' ou 'api'")
        ecritures.append((CLE_MODE, mode))

    for champ, (cle, _defaut, minimum, maximum, _illisible) in REGLAGES_ENTIERS.items():
        if champ not in valeurs:
            continue
        val = valeurs[champ]
        if isinstance(val, bool) or not isinstance(val, int) or not (minimum <= val <= maximum):
            raise HTTPException(422, f"{champ} doit être un entier entre {minimum} et {maximum}")
        ecritures.append((cle, str(val)))

    if "types_materiel_suivis_ids" in valeurs:
        brut_ids = valeurs["types_materiel_suivis_ids"]
        if not isinstance(brut_ids, list) or len(brut_ids) > MAX_TYPES_SUIVIS:
            raise HTTPException(422, "types_materiel_suivis_ids doit être une liste d'identifiants entiers positifs")
        ids_propres: set[int] = set()
        for item in brut_ids:
            if isinstance(item, bool) or not isinstance(item, int) or not (1 <= item <= 2_147_483_647):
                raise HTTPException(422, "types_materiel_suivis_ids doit être une liste d'identifiants entiers positifs")
            ids_propres.add(item)
        ids_tries = sorted(ids_propres)
        if ids_tries:
            existants = {
                int(i)
                for i in session.exec(select(AssetType.id).where(col(AssetType.id).in_(ids_tries))).all()
                if i is not None
            }
            if len(existants) != len(ids_tries):
                raise HTTPException(422, "Un ou plusieurs types de matériel choisis sont introuvables")
        ecritures.append((CLE_TYPES_SUIVIS, json.dumps(ids_tries, separators=(",", ":"))))

    for cle, texte in ecritures:
        appsettings.put(session, cle, texte)
    return lire_reglages(session)


def purger_disparues(session: Session, maintenant: datetime) -> int:
    """Efface les machines EDR disparues au-dela de la conservation, par lot borne, et scelle la trace dans la meme transaction.

    Passe par ordre_verrous.verrouiller_edr_machines (rang 7, par identifiant croissant, FOR UPDATE SKIP LOCKED)
    avec la condition disparue_le dans la meme requete, avant toute suppression dans les tables filles et avant
    audit_scelle (rang 8). Une ligne tenue par une transaction concurrente est ignoree sans attente ; au-dela du
    plafond PURGE_LOT_MAX, le cycle suivant prend la suite. Ferme sa transaction meme quand 0 ligne est purgee.
    """
    limite = maintenant - timedelta(days=conservation_jours(session))
    ids = verrouiller_edr_machines(
        session,
        and_(col(EdrMachine.disparue_le).is_not(None), col(EdrMachine.disparue_le) < limite),
        limite=PURGE_LOT_MAX,
        sans_attente=True,
    )
    if not ids:
        session.rollback()
        return 0
    cves = int(session.exec(delete(EdrMachineCve).where(col(EdrMachineCve.machine_id).in_(ids))).rowcount or 0)
    logiciels = int(session.exec(delete(EdrMachineLogiciel).where(col(EdrMachineLogiciel.machine_id).in_(ids))).rowcount or 0)
    effacees = int(session.exec(delete(EdrMachine).where(col(EdrMachine.id).in_(ids))).rowcount or 0)
    audit_scelle(
        session,
        "systeme",
        "edr_purge",
        detail=f"machines supprimees : {effacees} ; cves : {cves} ; logiciels : {logiciels}",
    )
    session.commit()
    return effacees
