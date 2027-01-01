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
from collections.abc import Iterable
from datetime import datetime, timedelta
import json
import os
import urllib.parse
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import and_, delete, exists, func, or_, text, update
from sqlmodel import Session, col, select

from . import appsettings, edr_moteur, netguard
from .audit import audit_scelle
from .models import AssetType, EdrDecision, EdrMachine, EdrMachineCve, EdrMachineLogiciel, EdrSuivi, User, utcnow
from .ordre_verrous import verrouiller_edr_machines

CLE_ACTIF = "edr_actif"
CLE_MODE = "edr_mode"
CLE_URL_API = "edr_url_api"
CLE_LIRE_CVES = "edr_lire_cves"
CLE_LIRE_LOGICIELS = "edr_lire_logiciels"
CLE_DUREE_MAX_MINUTES = "edr_duree_max_minutes"
CLE_FREQUENCE_HEURES = "edr_frequence_heures"
CLE_DELAI_NOUVEL_ESSAI_MIN = "edr_delai_nouvel_essai_minutes"
CLE_SEUIL_OBSOLESCENCE_JOURS = "edr_seuil_obsolescence_jours"
CLE_SEUIL_ALERTE_HEURES = "edr_seuil_alerte_heures"
CLE_CONSERVATION_JOURS = "edr_conservation_jours"
CLE_CONSERVATION_SANS_LECTURE_JOURS = "edr_conservation_sans_lecture_jours"
CLE_CONSERVATION_SUIVI_JOURS = "edr_conservation_suivi_jours"
CLE_DELAI_PLUS_TARD_JOURS = "edr_delai_plus_tard_jours"
CLE_MAX_CVES_PAR_MACHINE = "edr_max_cves_par_machine"
CLE_MAX_CVES_TOTAL = "edr_max_cves_total"
CLE_MAX_LOGICIELS_PAR_MACHINE = "edr_max_logiciels_par_machine"
CLE_TYPES_SUIVIS = "edr_types_materiel_suivis"
CLE_CORRESPONDANCE_OU = "edr_correspondance_ou"
CLE_SUIVRE_DERNIER_UTILISATEUR = "edr_suivre_dernier_utilisateur"
CLE_SEUIL_DERNIER_UTILISATEUR_JOURS = "edr_seuil_dernier_utilisateur_jours"
CLE_CONSERVATION_DERNIER_UTILISATEUR_JOURS = "edr_conservation_dernier_utilisateur_jours"
CLE_COMPTES_IGNORES = "edr_comptes_ignores"
# Date (UTC) de la derniere coupure de l'EDR ou d'un mode ; ecrite par le serveur, hors CHAMPS_AUTORISES.
CLE_COUPURE_LE = "edr_coupure_le"

MODES_AUTORISES = frozenset({"csv", "api"})
MODE_DEFAUT = "csv"

CONSERVATION_DEFAUT = 30
CONSERVATION_MIN = 7
CONSERVATION_MAX = 365
CONSERVATION_SUIVI_DEFAUT = 90
DELAI_PLUS_TARD_DEFAUT = 7
DELAI_PLUS_TARD_MIN = 1
DELAI_PLUS_TARD_MAX = 90
SEUIL_DERNIER_UTILISATEUR_DEFAUT = 7
SEUIL_DERNIER_UTILISATEUR_MIN = 1
SEUIL_DERNIER_UTILISATEUR_MAX = 90
CONSERVATION_DERNIER_UTILISATEUR_DEFAUT = 30
CONSERVATION_DERNIER_UTILISATEUR_MIN = 1
CONSERVATION_DERNIER_UTILISATEUR_MAX = 30
# Durees dont une baisse accelere un effacement definitif : confirmee a l'ecran, refusee par /v1.
DUREES_CONSERVATION = ("conservation_jours", "conservation_sans_lecture_jours", "conservation_suivi_jours")
MAX_CVES_PAR_MACHINE_DEFAUT = 10_000
MAX_CVES_PAR_MACHINE_MIN = 2_000
MAX_CVES_PAR_MACHINE_MAX = 50_000
MAX_CVES_TOTAL_DEFAUT = 200_000
MAX_CVES_TOTAL_MIN = 10_000
MAX_CVES_TOTAL_MAX = 1_000_000
MAX_LOGICIELS_PAR_MACHINE_DEFAUT = 10_000
MAX_LOGICIELS_PAR_MACHINE_MIN = 2_000
MAX_LOGICIELS_PAR_MACHINE_MAX = 50_000
PURGE_LOT_MAX = 1000
VERROU_BRIQUE = 4_100_881  # Rang 1 (ordre_verrous.py) : meme verrou consultatif que edr_import.VERROU


def verrouiller_brique(session: Session) -> None:
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU_BRIQUE})
MAX_TYPES_SUIVIS = 500
MAX_LONGUEUR_URL_API = 255

# champ -> (cle_setting, defaut, minimum, maximum, illisible)
REGLAGES_ENTIERS: dict[str, tuple[str, int, int, int, int]] = {
    "frequence_heures": (CLE_FREQUENCE_HEURES, 6, 1, 24, 24),
    "delai_nouvel_essai_minutes": (CLE_DELAI_NOUVEL_ESSAI_MIN, 60, 15, 360, 360),
    "duree_max_minutes": (CLE_DUREE_MAX_MINUTES, 5, 1, 15, 5),
    "seuil_obsolescence_jours": (CLE_SEUIL_OBSOLESCENCE_JOURS, 7, 1, 90, 7),
    "seuil_alerte_heures": (CLE_SEUIL_ALERTE_HEURES, 48, 6, 168, 48),
    "conservation_jours": (CLE_CONSERVATION_JOURS, CONSERVATION_DEFAUT, CONSERVATION_MIN, CONSERVATION_MAX, CONSERVATION_MAX),
    "conservation_sans_lecture_jours": (CLE_CONSERVATION_SANS_LECTURE_JOURS, CONSERVATION_DEFAUT, CONSERVATION_MIN, CONSERVATION_MAX, CONSERVATION_MAX),
    "conservation_suivi_jours": (
        CLE_CONSERVATION_SUIVI_JOURS,
        CONSERVATION_SUIVI_DEFAUT,
        CONSERVATION_MIN,
        CONSERVATION_MAX,
        CONSERVATION_MAX,
    ),
    "delai_plus_tard_jours": (
        CLE_DELAI_PLUS_TARD_JOURS,
        DELAI_PLUS_TARD_DEFAUT,
        DELAI_PLUS_TARD_MIN,
        DELAI_PLUS_TARD_MAX,
        DELAI_PLUS_TARD_DEFAUT,
    ),
    "max_cves_par_machine": (
        CLE_MAX_CVES_PAR_MACHINE,
        MAX_CVES_PAR_MACHINE_DEFAUT,
        MAX_CVES_PAR_MACHINE_MIN,
        MAX_CVES_PAR_MACHINE_MAX,
        MAX_CVES_PAR_MACHINE_DEFAUT,
    ),
    "max_cves_total": (
        CLE_MAX_CVES_TOTAL,
        MAX_CVES_TOTAL_DEFAUT,
        MAX_CVES_TOTAL_MIN,
        MAX_CVES_TOTAL_MAX,
        MAX_CVES_TOTAL_DEFAUT,
    ),
    "max_logiciels_par_machine": (
        CLE_MAX_LOGICIELS_PAR_MACHINE,
        MAX_LOGICIELS_PAR_MACHINE_DEFAUT,
        MAX_LOGICIELS_PAR_MACHINE_MIN,
        MAX_LOGICIELS_PAR_MACHINE_MAX,
        MAX_LOGICIELS_PAR_MACHINE_DEFAUT,
    ),
    "seuil_dernier_utilisateur_jours": (
        CLE_SEUIL_DERNIER_UTILISATEUR_JOURS,
        SEUIL_DERNIER_UTILISATEUR_DEFAUT,
        SEUIL_DERNIER_UTILISATEUR_MIN,
        SEUIL_DERNIER_UTILISATEUR_MAX,
        SEUIL_DERNIER_UTILISATEUR_DEFAUT,
    ),
    "conservation_dernier_utilisateur_jours": (
        CLE_CONSERVATION_DERNIER_UTILISATEUR_JOURS,
        CONSERVATION_DERNIER_UTILISATEUR_DEFAUT,
        CONSERVATION_DERNIER_UTILISATEUR_MIN,
        CONSERVATION_DERNIER_UTILISATEUR_MAX,
        CONSERVATION_DERNIER_UTILISATEUR_MAX,
    ),
}
CHAMPS_AUTORISES = frozenset(
    {
        "actif",
        "mode",
        "url_api",
        "lire_cves",
        "lire_logiciels",
        "types_materiel_suivis_ids",
        "correspondance_ou",
        "suivre_dernier_utilisateur",
        "comptes_ignores",
        *REGLAGES_ENTIERS.keys(),
    }
)
CLES_REGLAGES: tuple[str, ...] = tuple(
    sorted(
        (
            CLE_ACTIF,
            CLE_MODE,
            CLE_URL_API,
            CLE_LIRE_CVES,
            CLE_LIRE_LOGICIELS,
            CLE_TYPES_SUIVIS,
            CLE_CORRESPONDANCE_OU,
            CLE_SUIVRE_DERNIER_UTILISATEUR,
            CLE_COMPTES_IGNORES,
            CLE_COUPURE_LE,
            *(spec[0] for spec in REGLAGES_ENTIERS.values()),
        )
    )
)


def source_active(session: Session) -> bool:
    """Source EDR activee ? Desactivee par defaut (absente ou 0)."""
    return (appsettings.get(session, CLE_ACTIF) or "0").strip().lower() in ("1", "true", "oui", "on")


def mode_source(session: Session) -> str:
    brut = (appsettings.get(session, CLE_MODE) or MODE_DEFAUT).strip().lower()
    return brut if brut in MODES_AUTORISES else MODE_DEFAUT


def reseau_prive_autorise() -> bool:
    """Adresses privees refusees par defaut pour l'API EDR ; autorisees uniquement avec KIKAN_EDR_RESEAU_PRIVE=autoriser."""
    return (os.environ.get("KIKAN_EDR_RESEAU_PRIVE") or "").strip().lower() == "autoriser"


def _formater_hote_port(hote: str, port: int) -> str:
    h = hote.lower()
    return f"[{h}]:{port}" if ":" in h else f"{h}:{port}"


def normaliser_hote_port_spec(brut: str | None) -> str | None:
    """Normalise une specification d'hote autorise (hote ou hote:port, IPv6 entre crochets) en hote:port canonique."""
    texte = (brut or "").strip()
    if not texte or "://" in texte or "/" in texte or "?" in texte or "#" in texte or "@" in texte:
        return None
    try:
        parsed = urllib.parse.urlsplit(f"https://{texte}")
        port = 443 if parsed.port is None else parsed.port
    except ValueError:
        return None
    if (
        not parsed.hostname
        or "@" in parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return None
    if not (1 <= port <= 65535):
        return None
    return _formater_hote_port(parsed.hostname, port)


def hote_autorise_normalise() -> str | None:
    """Hote autorise par KIKAN_EDR_HOTE_AUTORISE sous forme canonique hote:port (port 443 par defaut), ou None."""
    return normaliser_hote_port_spec(os.environ.get("KIKAN_EDR_HOTE_AUTORISE"))


def normaliser_url_api(url: str) -> tuple[str, str, str, int]:
    """Valide une adresse HTTPS stricte et renvoie (url_canonique, hote_port_canonique, hote, port).

    Leve ValueError si le schema n'est pas https, si des identifiants/parametres/chemins sont presents
    ou si l'hote ou le port est invalide.
    """
    brut = (url or "").strip()
    if not brut or len(brut) > MAX_LONGUEUR_URL_API:
        raise ValueError("Adresse API EDR invalide (https://serveur attendu)")
    try:
        parsed = urllib.parse.urlsplit(brut)
        port = 443 if parsed.port is None else parsed.port
    except ValueError as exc:
        raise ValueError("Adresse API EDR invalide (port illisible)") from exc
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Adresse API EDR invalide : HTTPS obligatoire (https://serveur)")
    if (
        "@" in parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("L'adresse API EDR ne doit contenir ni identifiants ni paramètres")
    if parsed.path not in ("", "/"):
        raise ValueError("L'adresse API EDR doit désigner la racine du serveur (sans chemin)")
    if not (1 <= port <= 65535):
        raise ValueError("Port de l'adresse API EDR hors bornes")
    hote = parsed.hostname.lower()
    hote_port = _formater_hote_port(hote, port)
    hote_url = f"[{hote}]" if ":" in hote else hote
    url_canonique = f"https://{hote_url}" if port == 443 else f"https://{hote_url}:{port}"
    return url_canonique, hote_port, hote, port


def lire_url_api(session: Session) -> str:
    return (appsettings.get(session, CLE_URL_API) or "").strip()


def _lire_booleen_defaut_vrai(session: Session, cle: str) -> bool:
    brut = appsettings.get(session, cle)
    if brut is None or brut == "":
        return True
    return brut.strip().lower() in ("1", "true", "oui", "on")


def lire_cves_actif(session: Session) -> bool:
    return _lire_booleen_defaut_vrai(session, CLE_LIRE_CVES)


def lire_logiciels_actif(session: Session) -> bool:
    return _lire_booleen_defaut_vrai(session, CLE_LIRE_LOGICIELS)


def suivre_dernier_utilisateur_actif(session: Session) -> bool:
    """Option dernier utilisateur coupee par defaut (absente ou 0)."""
    return (appsettings.get(session, CLE_SUIVRE_DERNIER_UTILISATEUR) or "0").strip().lower() in (
        "1",
        "true",
        "oui",
        "on",
    )


def seuil_dernier_utilisateur_jours(session: Session) -> int:
    return _lire_entier_reglage(session, "seuil_dernier_utilisateur_jours")


def conservation_dernier_utilisateur_jours(session: Session) -> int:
    return _lire_entier_reglage(session, "conservation_dernier_utilisateur_jours")


def comptes_ignores(session: Session) -> list[str]:
    """Liste des motifs de comptes techniques ignores (defaut : admin, administrateur, adm-*, adm_*, svc*)."""
    brut = appsettings.get(session, CLE_COMPTES_IGNORES)
    if brut is None:
        return list(edr_moteur.COMPTES_IGNORES_DEFAUT)
    try:
        donnees = json.loads(brut)
    except (TypeError, ValueError):
        return list(edr_moteur.COMPTES_IGNORES_DEFAUT)
    if not isinstance(donnees, list):
        return list(edr_moteur.COMPTES_IGNORES_DEFAUT)
    propres: list[str] = []
    vus: set[str] = set()
    for item in donnees[: edr_moteur.MAX_COMPTES_IGNORES]:
        val = edr_moteur.valider_motif_compte_ignore(item)
        if val is None:
            continue
        cle = val.casefold()
        if cle not in vus:
            vus.add(cle)
            propres.append(val)
    return propres


def _lire_entier_reglage(session: Session, champ: str) -> int:
    cle, defaut, minimum, maximum, illisible = REGLAGES_ENTIERS[champ]
    return appsettings.lire_entier(appsettings.get(session, cle), defaut, minimum, maximum, illisible=illisible)


def conservation_jours(session: Session) -> int:
    """Conservation d'une machine EDR absente avant purge ; valeur illisible = conservation maximale."""
    return _lire_entier_reglage(session, "conservation_jours")


def conservation_sans_lecture_jours(session: Session) -> int:
    """Delai avant purge d'une source coupee (depuis sa derniere lecture reussie ou la coupure) ; illisible = delai maximal."""
    return _lire_entier_reglage(session, "conservation_sans_lecture_jours")


def conservation_suivi_jours(session: Session) -> int:
    """Conservation de edr_suivi et edr_decisions apres purge d'edr_machines ; jamais moins que conservation_jours."""
    return max(_lire_entier_reglage(session, "conservation_suivi_jours"), conservation_jours(session))


def delai_plus_tard_jours(session: Session) -> int:
    """Delai (en jours) de masquage d'une proposition mise en 'Plus tard' (7 jours par defaut)."""
    return _lire_entier_reglage(session, "delai_plus_tard_jours")


def coupure_le(session: Session) -> Optional[datetime]:
    """Date de la derniere coupure ; None si absente (coupure anterieure a la mise a jour) ou illisible."""
    try:
        date = datetime.fromisoformat(appsettings.get(session, CLE_COUPURE_LE) or "")
    except ValueError:
        return None
    return date if date.tzinfo is None else None


def max_cves_par_machine(session: Session) -> int:
    """Plafond reglable de CVE distinctes retenues pour une meme machine."""
    return _lire_entier_reglage(session, "max_cves_par_machine")


def max_cves_total(session: Session) -> int:
    """Plafond reglable de CVE retenues sur l'ensemble d'une lecture (API ou CSV)."""
    return _lire_entier_reglage(session, "max_cves_total")


def max_logiciels_par_machine(session: Session) -> int:
    """Plafond reglable de logiciels distincts retenus pour une meme machine."""
    return _lire_entier_reglage(session, "max_logiciels_par_machine")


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


def correspondance_ou(session: Session) -> list[dict]:
    """Liste des regles {ou, type_id} dont le type existe encore (y compris desactive)."""
    brut = appsettings.get(session, CLE_CORRESPONDANCE_OU)
    if not brut:
        return []
    try:
        donnees = json.loads(brut)
    except (TypeError, ValueError):
        return []
    if not isinstance(donnees, list):
        return []
    propres: list[dict] = []
    ids: set[int] = set()
    for item in donnees[: edr_moteur.MAX_REGLES_CORRESPONDANCE_OU]:
        if not isinstance(item, dict):
            continue
        ou = item.get("ou")
        tid = item.get("type_id")
        if (
            not isinstance(ou, str)
            or not ou.strip()
            or isinstance(tid, bool)
            or not isinstance(tid, int)
            or not (1 <= tid <= 2_147_483_647)
        ):
            continue
        propres.append({"ou": ou.strip(), "type_id": tid})
        ids.add(tid)
    if not ids:
        return []
    existants = {
        int(i)
        for i in session.exec(select(AssetType.id).where(col(AssetType.id).in_(ids))).all()
        if i is not None
    }
    return [r for r in propres if r["type_id"] in existants]


def lire_reglages(session: Session) -> dict:
    """Renvoie l'ensemble des reglages globaux de la source EDR."""
    resultat: dict = {
        "actif": source_active(session),
        "mode": mode_source(session),
        "url_api": lire_url_api(session),
        "lire_cves": lire_cves_actif(session),
        "lire_logiciels": lire_logiciels_actif(session),
        "types_materiel_suivis_ids": types_materiel_suivis_ids(session),
        "correspondance_ou": correspondance_ou(session),
        "suivre_dernier_utilisateur": suivre_dernier_utilisateur_actif(session),
        "comptes_ignores": comptes_ignores(session),
    }
    for champ in REGLAGES_ENTIERS:
        resultat[champ] = _lire_entier_reglage(session, champ)
    resultat["conservation_suivi_jours"] = max(
        resultat["conservation_suivi_jours"],
        resultat["conservation_jours"],
    )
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

    if "url_api" in valeurs:
        brut_url = valeurs["url_api"]
        if not isinstance(brut_url, str):
            raise HTTPException(422, "url_api doit être une chaîne de caractères")
        brut_url = brut_url.strip()
        if not brut_url:
            ecritures.append((CLE_URL_API, ""))
        else:
            try:
                url_canonique, hote_port, hote, _port = normaliser_url_api(brut_url)
            except ValueError as exc:
                raise HTTPException(422, "Adresse API EDR invalide : HTTPS obligatoire (https://serveur)") from exc
            hote_autorise = hote_autorise_normalise()
            if not hote_autorise:
                raise HTTPException(
                    422,
                    "KIKAN_EDR_HOTE_AUTORISE doit être configuré pour enregistrer une adresse API EDR",
                )
            if hote_port != hote_autorise:
                raise HTTPException(
                    422,
                    "L'adresse API EDR ne correspond pas à l'hôte autorisé (KIKAN_EDR_HOTE_AUTORISE)",
                )
            refus = netguard.probleme_hote(hote, reseau_prive=reseau_prive_autorise())
            if refus:
                raise HTTPException(422, "Adresse de serveur API EDR non autorisée")
            ecritures.append((CLE_URL_API, url_canonique))

    final_cves = lire_cves_actif(session)
    final_logiciels = lire_logiciels_actif(session)
    if "lire_cves" in valeurs:
        if not isinstance(valeurs["lire_cves"], bool):
            raise HTTPException(422, "lire_cves doit être un booléen")
        final_cves = valeurs["lire_cves"]
        ecritures.append((CLE_LIRE_CVES, "1" if final_cves else "0"))
    if "lire_logiciels" in valeurs:
        if not isinstance(valeurs["lire_logiciels"], bool):
            raise HTTPException(422, "lire_logiciels doit être un booléen")
        final_logiciels = valeurs["lire_logiciels"]
        ecritures.append((CLE_LIRE_LOGICIELS, "1" if final_logiciels else "0"))
    if not (final_cves or final_logiciels):
        raise HTTPException(422, "Au moins une partie (CVE ou logiciels) doit rester active")

    for champ, (cle, _defaut, minimum, maximum, _illisible) in REGLAGES_ENTIERS.items():
        if champ not in valeurs:
            continue
        val = valeurs[champ]
        if isinstance(val, bool) or not isinstance(val, int) or not (minimum <= val <= maximum):
            raise HTTPException(422, f"{champ} doit être un entier entre {minimum} et {maximum}")
        ecritures.append((cle, str(val)))

    final_cons = valeurs.get("conservation_jours", conservation_jours(session))
    if "conservation_suivi_jours" in valeurs and valeurs["conservation_suivi_jours"] < final_cons:
        raise HTTPException(
            422,
            "La conservation du suivi et des décisions EDR ne peut pas être inférieure à la conservation des machines disparues.",
        )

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

    effacer_types_proposes = False
    if "correspondance_ou" in valeurs:
        brut_corr = valeurs["correspondance_ou"]
        if not isinstance(brut_corr, list) or len(brut_corr) > edr_moteur.MAX_REGLES_CORRESPONDANCE_OU:
            raise HTTPException(
                422,
                "correspondance_ou doit contenir au plus 100 règles",
            )
        regles_propres: list[dict] = []
        cles_vues: set[str] = set()
        ids_corr: set[int] = set()
        for item in brut_corr:
            if not isinstance(item, dict):
                raise HTTPException(422, "Règle de correspondance OU invalide")
            ou_brut = item.get("ou")
            tid = item.get("type_id")
            if not isinstance(ou_brut, str) or edr_moteur.contient_caracteres_interdits_ou(ou_brut):
                raise HTTPException(422, "Motif d'unité d'organisation invalide")
            ou_propre = ou_brut.strip()
            if not ou_propre or len(ou_propre) > edr_moteur.MAX_LONGUEUR_MOTIF_OU:
                raise HTTPException(422, "Motif d'unité d'organisation vide ou trop long (255 caractères maximum)")
            cle_norm = edr_moteur.cle_normalisee_ou(ou_propre)
            if not cle_norm:
                raise HTTPException(422, "Motif d'unité d'organisation invalide")
            if cle_norm in cles_vues:
                raise HTTPException(422, "Doublon d'unité d'organisation dans la correspondance")
            cles_vues.add(cle_norm)
            if isinstance(tid, bool) or not isinstance(tid, int) or not (1 <= tid <= 2_147_483_647):
                raise HTTPException(422, "Un ou plusieurs types de matériel choisis sont introuvables")
            ids_corr.add(tid)
            regles_propres.append({"ou": ou_propre, "type_id": tid})
        if ids_corr:
            existants_corr = {
                int(i)
                for i in session.exec(select(AssetType.id).where(col(AssetType.id).in_(ids_corr))).all()
                if i is not None
            }
            if len(existants_corr) != len(ids_corr):
                raise HTTPException(422, "Un ou plusieurs types de matériel choisis sont introuvables")
        avant_corr = correspondance_ou(session)
        if regles_propres != avant_corr:
            effacer_types_proposes = True
        ecritures.append((CLE_CORRESPONDANCE_OU, json.dumps(regles_propres, separators=(",", ":"))))

    effacer_dernier_utilisateur = False
    if "suivre_dernier_utilisateur" in valeurs:
        if not isinstance(valeurs["suivre_dernier_utilisateur"], bool):
            raise HTTPException(422, "suivre_dernier_utilisateur doit être un booléen")
        ecritures.append((CLE_SUIVRE_DERNIER_UTILISATEUR, "1" if valeurs["suivre_dernier_utilisateur"] else "0"))
        if valeurs["suivre_dernier_utilisateur"] is False:
            effacer_dernier_utilisateur = True

    if "comptes_ignores" in valeurs:
        brut_ignores = valeurs["comptes_ignores"]
        if not isinstance(brut_ignores, list) or len(brut_ignores) > edr_moteur.MAX_COMPTES_IGNORES:
            raise HTTPException(422, "Au plus 50 motifs de comptes ignorés sont autorisés")
        motifs_propres: list[str] = []
        vus_ignores: set[str] = set()
        for item in brut_ignores:
            val = edr_moteur.valider_motif_compte_ignore(item)
            if val is None:
                raise HTTPException(
                    422,
                    "Motif de compte ignoré invalide (64 caractères max, exact ou préfixe terminé par *, sans expression régulière)",
                )
            cle = val.casefold()
            if cle not in vus_ignores:
                vus_ignores.add(cle)
                motifs_propres.append(val)
        ecritures.append((CLE_COMPTES_IGNORES, json.dumps(motifs_propres, separators=(",", ":"))))

    coupe_l_edr = valeurs.get("actif") is False and source_active(session)
    change_de_mode = "mode" in valeurs and valeurs["mode"] != mode_source(session)
    if coupe_l_edr or change_de_mode:
        ecritures.append((CLE_COUPURE_LE, utcnow().isoformat()))

    for cle, texte in ecritures:
        appsettings.put(session, cle, texte)

    if effacer_types_proposes:
        ids_a_raz = verrouiller_edr_machines(session, col(EdrMachine.type_propose_id).is_not(None))
        if ids_a_raz:
            session.execute(
                update(EdrMachine)
                .where(col(EdrMachine.type_propose_id).is_not(None))
                .values(type_propose_id=None)
            )
    if effacer_dernier_utilisateur:
        effacer_observations_dernier_utilisateur(session)
    return lire_reglages(session)


def effacer_observations_dernier_utilisateur(session: Session) -> tuple[int, int]:
    """Efface immediatement toutes les observations de dernier utilisateur et decisions associees (dans la transaction courante)."""
    cond = or_(
        col(EdrSuivi.dernier_utilisateur_id).is_not(None),
        col(EdrSuivi.dernier_utilisateur_premiere_vue_le).is_not(None),
        col(EdrSuivi.dernier_utilisateur_derniere_vue_le).is_not(None),
    )
    nb = int(
        session.execute(
            update(EdrSuivi)
            .where(cond)
            .values(
                dernier_utilisateur_id=None,
                dernier_utilisateur_premiere_vue_le=None,
                dernier_utilisateur_derniere_vue_le=None,
            )
        ).rowcount
        or 0
    )
    nb_dec = int(
        session.exec(delete(EdrDecision).where(EdrDecision.genre == "utilisateur_different")).rowcount
        or 0
    )
    return nb, nb_dec


LOT_SUPPRESSION_DECISIONS = 500


def supprimer_decisions_utilisateur_different(
    session: Session,
    paires: Iterable[tuple[int, str]],
) -> int:
    """Supprime les decisions 'utilisateur_different' des machines (source_id, id_edr) donnees, par lots bornes."""
    normalisees = sorted({(int(sid), id_edr.casefold()) for sid, id_edr in paires if id_edr})
    if not normalisees:
        return 0
    par_source: dict[int, list[str]] = {}
    for sid, id_lower in normalisees:
        par_source.setdefault(sid, []).append(id_lower)
    total = 0
    for sid, ids_lower in par_source.items():
        for i in range(0, len(ids_lower), LOT_SUPPRESSION_DECISIONS):
            lot = ids_lower[i : i + LOT_SUPPRESSION_DECISIONS]
            res = session.exec(
                delete(EdrDecision).where(
                    EdrDecision.source_id == sid,
                    EdrDecision.genre == "utilisateur_different",
                    func.lower(EdrDecision.id_edr).in_(lot),
                )
            )
            total += int(res.rowcount or 0)
    return total


def effacer_dernier_utilisateur_salaries(session: Session, salaries_ids: list[int]) -> int:
    """Efface les observations de dernier utilisateur et decisions associees liees aux salaries supprimes/purges."""
    if not salaries_ids:
        return 0
    paires = list(
        session.exec(
            select(EdrSuivi.source_id, EdrSuivi.id_edr).where(
                col(EdrSuivi.dernier_utilisateur_id).in_(salaries_ids)
            )
        ).all()
    )
    nb = int(
        session.execute(
            update(EdrSuivi)
            .where(col(EdrSuivi.dernier_utilisateur_id).in_(salaries_ids))
            .values(
                dernier_utilisateur_id=None,
                dernier_utilisateur_premiere_vue_le=None,
                dernier_utilisateur_derniere_vue_le=None,
            )
        ).rowcount
        or 0
    )
    if paires:
        supprimer_decisions_utilisateur_different(session, paires)
    return nb


def purger_dernier_utilisateur_expire(session: Session, maintenant: datetime) -> int:
    """Efface les observations de dernier utilisateur depassant la conservation, coupees ou sur salarie non actif."""
    verrouiller_brique(session)
    option_active = suivre_dernier_utilisateur_actif(session)
    if not option_active:
        nb_obs, nb_dec = effacer_observations_dernier_utilisateur(session)
        if nb_obs == 0 and nb_dec == 0:
            session.rollback()
            return 0
        audit_scelle(
            session,
            "systeme",
            "edr_purge",
            detail=f"observations dernier utilisateur effacees : {nb_obs}, decisions : {nb_dec}",
        )
        session.commit()
        return nb_obs + nb_dec

    limite = maintenant - timedelta(days=conservation_dernier_utilisateur_jours(session))
    salarie_actif = exists(
        select(1).where(User.id == EdrSuivi.dernier_utilisateur_id, User.statut == "actif")
    )
    lignes_a_effacer = list(
        session.exec(
            select(EdrSuivi.id, EdrSuivi.source_id, EdrSuivi.id_edr)
            .where(
                or_(
                    col(EdrSuivi.dernier_utilisateur_id).is_not(None),
                    col(EdrSuivi.dernier_utilisateur_premiere_vue_le).is_not(None),
                    col(EdrSuivi.dernier_utilisateur_derniere_vue_le).is_not(None),
                ),
                or_(
                    col(EdrSuivi.dernier_utilisateur_derniere_vue_le).is_(None),
                    col(EdrSuivi.dernier_utilisateur_derniere_vue_le) < limite,
                    col(EdrSuivi.dernier_utilisateur_id).is_(None),
                    ~salarie_actif,
                ),
            )
            .order_by(EdrSuivi.id)
            .limit(PURGE_LOT_MAX)
            .with_for_update(skip_locked=True)
        ).all()
    )
    if not lignes_a_effacer:
        session.rollback()
        return 0
    ids_a_effacer = [int(rid) for rid, _sid, _iedr in lignes_a_effacer if rid is not None]
    paires_a_effacer = [(int(sid), iedr) for _rid, sid, iedr in lignes_a_effacer]
    nb = int(
        session.execute(
            update(EdrSuivi)
            .where(col(EdrSuivi.id).in_(ids_a_effacer))
            .values(
                dernier_utilisateur_id=None,
                dernier_utilisateur_premiere_vue_le=None,
                dernier_utilisateur_derniere_vue_le=None,
            )
        ).rowcount
        or 0
    )
    supprimer_decisions_utilisateur_different(session, paires_a_effacer)
    audit_scelle(
        session,
        "systeme",
        "edr_purge",
        detail=f"observations dernier utilisateur expirees effacees : {nb}",
    )
    session.commit()
    return nb


def effacer_machines(session: Session, ids: list[int]) -> tuple[int, int, int]:
    """Efface des machines deja verrouillees et leurs tables filles ; renvoie (machines, cves, logiciels)."""
    cves = int(session.exec(delete(EdrMachineCve).where(col(EdrMachineCve.machine_id).in_(ids))).rowcount or 0)
    logiciels = int(session.exec(delete(EdrMachineLogiciel).where(col(EdrMachineLogiciel.machine_id).in_(ids))).rowcount or 0)
    effacees = int(session.exec(delete(EdrMachine).where(col(EdrMachine.id).in_(ids))).rowcount or 0)
    return effacees, cves, logiciels


def purger_disparues(session: Session, maintenant: datetime) -> int:
    """Efface les machines EDR disparues au-dela de la conservation, par lot borne, et scelle la trace dans la meme transaction.

    Prend le verrou de brique EDR (4_100_881), puis passe par ordre_verrous.verrouiller_edr_machines (rang 7,
    par identifiant croissant, FOR UPDATE SKIP LOCKED) avec la condition disparue_le dans la meme requete,
    avant toute suppression dans les tables filles et avant audit_scelle (rang 8). Une ligne tenue par une
    transaction concurrente est ignoree sans attente ; au-dela du plafond PURGE_LOT_MAX, le cycle suivant
    prend la suite. Ferme sa transaction meme quand 0 ligne est purgee.
    """
    verrouiller_brique(session)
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
    vues = session.execute(
        delete(EdrMachine)
        .where(col(EdrMachine.id).in_(ids))
        .returning(EdrMachine.source_id, EdrMachine.id_edr, EdrMachine.derniere_vue_le)
    ).all()
    effacees = len(vues)
    # Reporter la derniere vue EDR sur edr_suivi et edr_decisions afin que leur conservation (90 j par defaut)
    # parte bien de la derniere vue par l'EDR apres la purge d'edr_machines.
    for src_id, id_edr, vue_le in vues:
        if vue_le is None:
            continue
        session.execute(
            update(EdrSuivi)
            .where(EdrSuivi.source_id == src_id, func.lower(EdrSuivi.id_edr) == id_edr.casefold())
            .values(derniere_vue_edr_le=vue_le)
        )
        session.execute(
            update(EdrDecision)
            .where(EdrDecision.source_id == src_id, func.lower(EdrDecision.id_edr) == id_edr.casefold())
            .values(derniere_vue_edr_le=vue_le)
        )
    audit_scelle(
        session,
        "systeme",
        "edr_purge",
        detail=f"machines supprimees : {effacees} ; cves : {cves} ; logiciels : {logiciels}",
    )
    session.commit()
    return effacees


def purger_suivi_et_decisions(session: Session, maintenant: datetime) -> int:
    """Efface les lignes edr_suivi et edr_decisions dont la machine n'est plus dans edr_machines
    au-dela de conservation_suivi_jours apres la plus recente des dates :
    - edr_suivi : derniere_vue_edr_le ou maj_le ;
    - edr_decisions : derniere_vue_edr_le ou decide_le.

    Tant que la ligne existe dans edr_machines (meme avec disparue_le renseigne), suivi et decisions sont gardes.
    Prend le verrou de brique EDR (4_100_881), selectionne en SQL les seules lignes a effacer par lot borne
    a PURGE_LOT_MAX (FOR UPDATE SKIP LOCKED), scelle la trace d'audit avec des nombres uniquement.
    Ferme sa transaction meme a 0.
    """
    verrouiller_brique(session)
    limite = maintenant - timedelta(days=conservation_suivi_jours(session))

    machine_existe_suivi = exists(
        select(1).where(
            EdrMachine.source_id == EdrSuivi.source_id,
            func.lower(EdrMachine.id_edr) == func.lower(EdrSuivi.id_edr),
        )
    )
    suivi_ids_a_purger = list(
        session.exec(
            select(EdrSuivi.id)
            .where(
                ~machine_existe_suivi,
                col(EdrSuivi.maj_le) < limite,
                or_(
                    col(EdrSuivi.derniere_vue_edr_le).is_(None),
                    col(EdrSuivi.derniere_vue_edr_le) < limite,
                ),
            )
            .order_by(EdrSuivi.id)
            .limit(PURGE_LOT_MAX)
            .with_for_update(skip_locked=True)
        ).all()
    )

    machine_existe_decision = exists(
        select(1).where(
            EdrMachine.source_id == EdrDecision.source_id,
            func.lower(EdrMachine.id_edr) == func.lower(EdrDecision.id_edr),
        )
    )
    decision_ids_a_purger = list(
        session.exec(
            select(EdrDecision.id)
            .where(
                ~machine_existe_decision,
                col(EdrDecision.decide_le) < limite,
                or_(
                    col(EdrDecision.derniere_vue_edr_le).is_(None),
                    col(EdrDecision.derniere_vue_edr_le) < limite,
                ),
            )
            .order_by(EdrDecision.id)
            .limit(PURGE_LOT_MAX)
            .with_for_update(skip_locked=True)
        ).all()
    )

    if not suivi_ids_a_purger and not decision_ids_a_purger:
        session.rollback()
        return 0

    suivis_sup = 0
    decisions_sup = 0
    if suivi_ids_a_purger:
        suivis_sup = int(
            session.exec(delete(EdrSuivi).where(col(EdrSuivi.id).in_(suivi_ids_a_purger))).rowcount or 0
        )
    if decision_ids_a_purger:
        decisions_sup = int(
            session.exec(delete(EdrDecision).where(col(EdrDecision.id).in_(decision_ids_a_purger))).rowcount or 0
        )
    audit_scelle(
        session,
        "systeme",
        "edr_purge",
        detail=f"suivis supprimes : {suivis_sup} ; decisions supprimees : {decisions_sup}",
    )
    session.commit()
    return suivis_sup + decisions_sup
