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
"""Moteur generique de synchronisation API EDR en lecture seule (lot E4a).

Garde-fous reseau et securite :
- Source desactivee par defaut ; HTTPS seul avec certificat TLS verifie, sans redirection ni proxy.
- Secret lie a l'hote : KIKAN_EDR_HOTE_AUTORISE recontrole avant chaque envoi de secret ou jeton.
- Liste blanche stricte (methode + chemin exact normalise) verifiee avant tout envoi reseau.
- Epinglage DNS via netguard (reseau_prive=False par defaut, KIKAN_EDR_RESEAU_PRIVE=autoriser si interne).
- Accept-Encoding: identity, rejet Content-Encoding, plafond 5 Mo par reponse, 360 req/min, duree 1..15 min.
- Secrets en variables d'environnement uniquement, jamais dans les exceptions, journaux, etat ni audit.
- Verrou hors-pool pg_try_advisory_lock(4_100_882) : zero session SQL ouverte pendant les appels reseau ;
  "en cours" est deduit directement du verrou, jamais d'un drapeau persistant.
"""
from collections import deque
from datetime import datetime, timedelta, timezone
import http.client
import json
import logging
import os
import posixpath
import re
import socket
import ssl
import threading
import time
from typing import Literal, Optional, Protocol

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from sqlalchemy import text
from sqlmodel import Session, select

from . import (
    appsettings,
    edr_connecteur_oauth_curseur as adaptateur_defaut,
    edr_import,
    edr_moteur,
    edr_socle,
    journal_securise,
    netguard,
    webhooks,
)
from .audit import audit_scelle
from .db import engine
from .depot_verrou import _engine_verrou, verrou_unique
from .models import EdrSource, User, utcnow

log = logging.getLogger("kikan.edr_sync")

VERROU_SYNC_API = 4_100_882   # Hors-pool (ordre_verrous.py) : une seule synchro API EDR a la fois
NOM_SOURCE_API = "API EDR"
CLE_API_ETAT = "edr_api_etat"

MAX_OCTETS_REPONSE = 5 * 1024 * 1024
TIMEOUT_REQUETE_SEC = 15.0
MAX_REQ_PAR_MINUTE = 360
FENETRE_DEBIT_SEC = 60.0
TESTS_PAR_HEURE = 12
SYNCHROS_PAR_HEURE = 12
USER_AGENT = "Kikan-EDR/1"
SYNCHRO_EN_COURS_MSG = "Une synchronisation API EDR est déjà en cours : réessayez dans quelques instants."
SYNCHRO_INDISPONIBLE_MSG = "Service de synchronisation API EDR momentanément indisponible : réessayez plus tard."
TROP_DE_SYNCHROS_MSG = "Trop de synchronisations API EDR dans l'heure : réessayez plus tard."
ALERTE_REQUISE_MSG = "L'alerte confirmée (code, disparues et actives) est requise pour confirmer."
ALERTE_CHANGEE_MSG = "L'alerte a changé. Relisez-la avant de confirmer."
MOTIF_ABANDON_REGLAGES = (
    "Lecture abandonnée : les réglages ont changé pendant la lecture. "
    "Relancez la synchronisation."
)


# --- Exceptions (jamais de secret ni de corps d'erreur distant dans leurs messages) ---

class ErreurEdrApi(Exception):
    """Erreur generique du connecteur API EDR (message court et sur)."""


class ConfigurationEdrError(ErreurEdrApi):
    """Configuration ou variables d'environnement API EDR incompletes."""


class HoteNonAutoriseEdrError(ErreurEdrApi):
    """L'hote cible est absent ou ne correspond pas a KIKAN_EDR_HOTE_AUTORISE."""


class CheminInterditEdrError(ErreurEdrApi):
    """Methode ou chemin HTTP hors liste blanche lecture seule."""


class AdresseRefuseeEdrError(ErreurEdrApi):
    """Adresse HTTP non autorisee par netguard ou schema non HTTPS."""


class RedirectionRefuseeEdrError(ErreurEdrApi):
    """Redirection HTTP refusee (0 redirection autorisee)."""


class ReponseInvalideEdrError(ErreurEdrApi):
    """Reponse HTTP invalide (encodage compresse ou type inattendu)."""


class ReponseTropVolumineuseEdrError(ErreurEdrApi):
    """Reponse HTTP depassant le plafond de 5 Mo."""


class StructureInattendueEdrError(ErreurEdrApi):
    """Structure JSON inattendue (jamais de troncature silencieuse)."""


class CurseurInvalideEdrError(ErreurEdrApi):
    """Curseur de pagination invalide ou contenant une adresse."""


class CurseurDejaVuEdrError(ErreurEdrApi):
    """Curseur de pagination deja vu (boucle detectee : echec complet)."""


class PlafondAtteintEdrError(ErreurEdrApi):
    """Plafond de pages ou d'elements atteint (jamais de troncature silencieuse)."""


class LimiteDebitEdrError(ErreurEdrApi):
    """Limite de debit distante atteinte (HTTP 429)."""


class AccesRefusePartieEdrError(ErreurEdrApi):
    """HTTP 403 sur une partie demandee (echec complet nommant la partie)."""

    def __init__(self, partie: str):
        self.partie = partie
        super().__init__(f"Accès refusé par l'API EDR pour la partie {partie} (HTTP 403).")


class ErreurHttpEdrError(ErreurEdrApi):
    """Code HTTP distant non 200 (sans jamais recopier le corps de reponse)."""


class DelaiEdrError(ErreurEdrApi):
    """Delai maximal de requete ou de synchronisation depasse."""


class ReseauEdrError(ErreurEdrApi):
    """Erreur reseau ou TLS lors de la connexion a l'API EDR."""


# --- Contrat abstrait de connecteur ---

class ConnecteurEdrApi(Protocol):
    liste_blanche: frozenset[tuple[str, str]]

    def tester_connexion(
        self,
        client: "ClientHttpEdr",
        *,
        client_id: str,
        client_secret: str,
        account_id: str,
        lire_cves: bool,
        lire_logiciels: bool,
    ) -> dict: ...

    def collecter(
        self,
        client: "ClientHttpEdr",
        *,
        client_id: str,
        client_secret: str,
        account_id: str,
        lire_cves: bool,
        lire_logiciels: bool,
        max_cves_par_machine: int = ...,
        max_cves_total: int = ...,
        max_logiciels_par_machine: int = ...,
        correspondance_ou: list[dict] | None = None,
        suivre_dernier_utilisateur: bool = False,
        comptes_ignores: list[str] | tuple[str, ...] | None = None,
        index_salaries: edr_moteur.IndexSalariesEdr | None = None,
    ) -> adaptateur_defaut.CollecteEdrApi: ...


# --- Modeles Pydantic pour les routes internes et /v1 ---

class AlerteConfirmationEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: edr_import.CodeAlerteReduction
    disparues: StrictInt = Field(ge=0)
    actives: StrictInt = Field(ge=0)
    parties_vides: list[edr_import.PartieVideEdr] = Field(default_factory=list, max_length=2)


class SynchroniserEdrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmer_disparitions: bool = False
    alerte_confirmee: Optional[AlerteConfirmationEdrIn] = None

    @model_validator(mode="after")
    def _verifier_alerte_confirmee(self) -> "SynchroniserEdrIn":
        if self.confirmer_disparitions and self.alerte_confirmee is None:
            raise ValueError(ALERTE_REQUISE_MSG)
        if not self.confirmer_disparitions and self.alerte_confirmee is not None:
            raise ValueError("L'alerte confirmée ne peut être fournie que pour une confirmation.")
        return self


class EtatApiEdrOut(BaseModel):
    en_cours: bool
    mode_actif: str
    source_active: bool
    url_configuree: bool
    hote_autorise_configure: bool
    secrets_configures: bool
    dernier_statut: Optional[Literal["ok", "erreur", "a_confirmer"]] = None
    dernier_motif: Optional[str] = None
    derniere_lecture_le: Optional[str] = None
    dernier_essai_le: Optional[str] = None
    prochain_essai_le: Optional[str] = None
    etat_cves: Literal["lue", "non_lue"] = "non_lue"
    etat_logiciels: Literal["lue", "non_lue"] = "non_lue"
    etat_cves_recue: Optional[Literal["lue", "non_lue"]] = None
    etat_logiciels_recue: Optional[Literal["lue", "non_lue"]] = None
    alerte_reduction: Optional[edr_import.AlerteReductionEdrOut] = None
    compte: Optional[edr_import.CompteImportEdrOut] = None
    cves_machine_inconnue: Optional[int] = None
    logiciels_machine_inconnue: Optional[int] = None
    ou_avec_unite: Optional[int] = None
    ou_reconnues: Optional[int] = None
    ou_sans_unite: Optional[int] = None


class LancementSynchroEdrOut(BaseModel):
    lance: bool
    en_cours: bool
    statut: Literal["lancee"] = "lancee"


class TestConnexionEdrOut(BaseModel):
    ok: bool
    motif: Optional[str] = None
    etat_cves: Literal["lue", "non_lue"]
    etat_logiciels: Literal["lue", "non_lue"]


# --- Lecture securisee des secrets d'environnement ---

def _lire_secrets_env() -> tuple[str, str, str]:
    cid = (os.environ.get("KIKAN_EDR_CLIENT_ID") or "").strip()
    csec = (os.environ.get("KIKAN_EDR_CLIENT_SECRET") or "").strip()
    acc = (os.environ.get("KIKAN_EDR_ACCOUNT_ID") or "").strip()
    return cid, csec, acc


def secrets_configures() -> bool:
    cid, csec, acc = _lire_secrets_env()
    return bool(cid and csec and acc)


def erreur_http_partie(statut: int, partie: str) -> ErreurEdrApi:
    """Traduit un code HTTP distant en exception sure (jamais le corps de reponse)."""
    if statut == 403:
        return AccesRefusePartieEdrError(partie)
    if statut == 429:
        return LimiteDebitEdrError(f"Limite de débit de l'API EDR atteinte sur la partie {partie} (HTTP 429).")
    if statut == 401:
        return ErreurHttpEdrError(f"Authentification refusée par l'API EDR sur la partie {partie} (HTTP 401).")
    return ErreurHttpEdrError(f"Réponse HTTP {statut} de l'API EDR sur la partie {partie}.")


def decoder_json_objet(donnees: bytes, partie: str) -> dict:
    try:
        obj = json.loads(donnees.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise StructureInattendueEdrError(f"Réponse JSON illisible pour la partie {partie}.") from exc
    if not isinstance(obj, dict):
        raise StructureInattendueEdrError(f"Objet JSON attendu pour la partie {partie}.")
    return obj


# --- Client HTTP epingle (HTTPS seul, 0 redirection, 0 proxy, 5 Mo max, 360 req/min) ---

def _normaliser_chemin_strict(chemin: str) -> str:
    """Rejette toute tentative de traversee, encodage %xx, double slash, query ou schema."""
    if not isinstance(chemin, str) or not chemin.startswith("/"):
        raise CheminInterditEdrError("Chemin API EDR interdit.")
    if any(interdit in chemin for interdit in ("..", "%", "?", "#", "//", "\\", "\r", "\n", " ")):
        raise CheminInterditEdrError("Chemin API EDR interdit.")
    norm = posixpath.normpath(chemin)
    if norm != chemin:
        raise CheminInterditEdrError("Chemin API EDR interdit.")
    return norm


def _est_encode(entetes) -> bool:
    valeurs = entetes.get_all("Content-Encoding") or []
    return any(
        partie.strip().lower() not in ("", "identity")
        for valeur in valeurs
        for partie in valeur.split(",")
    )


class ClientHttpEdr:
    """Client HTTP strict pour connecteur API EDR en lecture seule."""

    def __init__(
        self,
        base_url: str,
        *,
        liste_blanche: frozenset[tuple[str, str]] | None = None,
        motifs_liste_blanche: tuple[tuple[str, re.Pattern[str]], ...] | None = None,
        duree_max_sec: float = 300.0,
        max_octets: int = MAX_OCTETS_REPONSE,
        ssl_context: ssl.SSLContext | None = None,
    ):
        try:
            url_canon, hote_port, hote, port = edr_socle.normaliser_url_api(base_url)
        except ValueError as exc:
            raise AdresseRefuseeEdrError(str(exc)) from exc
        self._base_url = url_canon
        self._hote_port = hote_port
        self._hote = hote
        self._port = port
        self._liste_blanche = liste_blanche if liste_blanche is not None else adaptateur_defaut.LISTE_BLANCHE
        if motifs_liste_blanche is not None:
            self._motifs_liste_blanche = motifs_liste_blanche
        elif liste_blanche is None:
            self._motifs_liste_blanche = adaptateur_defaut.MOTIFS_LISTE_BLANCHE
        else:
            self._motifs_liste_blanche = ()
        self._max_octets = max_octets
        self._echeance_mono = time.monotonic() + max(0.05, float(duree_max_sec))
        if ssl_context is not None:
            self._ssl_ctx = ssl_context
        else:
            ctx = ssl.create_default_context()
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            self._ssl_ctx = ctx
        self._instants_req: deque[float] = deque()

    def _verifier_hote_autorise(self) -> None:
        autorise = edr_socle.hote_autorise_normalise()
        if not autorise:
            raise HoteNonAutoriseEdrError("KIKAN_EDR_HOTE_AUTORISE est absent : aucun appel réseau autorisé.")
        if self._hote_port != autorise:
            raise HoteNonAutoriseEdrError("Hôte API EDR différent de KIKAN_EDR_HOTE_AUTORISE : appel refusé.")

    def _temps_restant(self) -> float:
        restant = self._echeance_mono - time.monotonic()
        if restant <= 0:
            raise DelaiEdrError("Durée maximale de synchronisation API EDR dépassée.")
        return min(TIMEOUT_REQUETE_SEC, restant)

    def _temps_restant_socket(self, echeance_req: float) -> float:
        restant = min(self._echeance_mono, echeance_req) - time.monotonic()
        if restant <= 0:
            raise socket.timeout("echeance requete API EDR depassee")
        return restant

    def _respecter_debit(self) -> None:
        maintenant = time.monotonic()
        while self._instants_req and (maintenant - self._instants_req[0]) >= FENETRE_DEBIT_SEC:
            self._instants_req.popleft()
        if len(self._instants_req) >= MAX_REQ_PAR_MINUTE:
            attente = FENETRE_DEBIT_SEC - (maintenant - self._instants_req[0])
            if attente > 0:
                restant = self._echeance_mono - maintenant
                if attente >= restant:
                    raise DelaiEdrError("Durée maximale atteinte en attente de débit API EDR.")
                time.sleep(attente)
        self._instants_req.append(time.monotonic())

    def requete(
        self,
        methode: str,
        chemin: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        partie: str = "api",
    ) -> tuple[int, bytes]:
        # 1. Controle hote autorise juste avant CHAQUE envoi de secret ou de jeton
        self._verifier_hote_autorise()

        # 2. Liste blanche stricte (methode + chemin exact ou motif strict) AVANT toute resolution DNS ou reseau
        meth = (methode or "").upper()
        chemin_propre = _normaliser_chemin_strict(chemin)
        autorise = (meth, chemin_propre) in self._liste_blanche or any(
            m == meth and motif.fullmatch(chemin_propre) is not None
            for m, motif in self._motifs_liste_blanche
        )
        if not autorise:
            raise CheminInterditEdrError(f"Chemin API EDR hors liste blanche : {meth} {chemin_propre}")

        # 3. Delai global + cadence 360 req/min
        self._respecter_debit()
        timeout_req = self._temps_restant()
        echeance_req = time.monotonic() + timeout_req

        def _delai_restant() -> float:
            return self._temps_restant_socket(echeance_req)

        # 4. Garde netguard + resolution epinglee (reseau_prive=False par defaut)
        try:
            cibles = netguard.resoudre_cible(
                self._hote,
                self._port,
                reseau_prive=edr_socle.reseau_prive_autorise(),
            )
        except netguard.AdresseInterditeError as exc:
            raise AdresseRefuseeEdrError(str(exc)) from None
        except OSError:
            raise ReseauEdrError(f"Impossible de résoudre le serveur API EDR ({partie}).") from None

        entetes_req = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        if headers:
            entetes_req.update(headers)

        raw = None
        conn = None
        try:
            raw = netguard.connecter_epingle(cibles, echeance=_delai_restant)
            raw.settimeout(_delai_restant())
            sock = self._ssl_ctx.wrap_socket(raw, server_hostname=self._hote)
            conn = http.client.HTTPSConnection(self._hote, self._port)
            conn.sock = webhooks._SocketEcheance(sock, _delai_restant, max_octets=self._max_octets + 65536)
            conn.request(meth, chemin_propre, body=body, headers=entetes_req)
            rep = conn.getresponse()
            statut = int(rep.status)
            if 300 <= statut < 400:
                raise RedirectionRefuseeEdrError(f"Redirection HTTP {statut} refusée.")
            if statut != 200:
                # Ne jamais lire ni exposer le corps d'erreur distant (peut refleter un secret ou jeton).
                return statut, b""
            if _est_encode(rep.headers):
                raise ReponseInvalideEdrError(f"Réponse compressée refusée pour la partie {partie}.")
            cl = rep.headers.get("Content-Length")
            if cl is not None:
                try:
                    if int(cl) > self._max_octets:
                        raise ReponseTropVolumineuseEdrError(
                            f"Réponse API EDR trop volumineuse pour la partie {partie}."
                        )
                except ValueError:
                    pass
            tampon = bytearray()
            while True:
                _delai_restant()
                morceau = rep.read1(16384)
                if not morceau:
                    break
                tampon.extend(morceau)
                if len(tampon) > self._max_octets:
                    raise ReponseTropVolumineuseEdrError(
                        f"Réponse API EDR trop volumineuse pour la partie {partie}."
                    )
            return statut, bytes(tampon)
        except ErreurEdrApi:
            raise
        except webhooks.ReponseTropGrandeError:
            raise ReponseTropVolumineuseEdrError(
                f"Réponse API EDR trop volumineuse pour la partie {partie}."
            ) from None
        except (TimeoutError, socket.timeout):
            raise DelaiEdrError(f"Délai dépassé lors de l'appel API EDR ({partie}).") from None
        except (ssl.SSLError, http.client.HTTPException, OSError):
            raise ReseauEdrError(f"Erreur réseau ou TLS lors de l'appel API EDR ({partie}).") from None
        except ValueError:
            # Apres ssl.SSLError : ssl.SSLCertVerificationError herite aussi de ValueError.
            raise ReponseInvalideEdrError(
                f"En-tête ou requête API EDR invalide ({partie})."
            ) from None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass
            elif raw is not None:
                try:
                    raw.close()
                except Exception:  # noqa: BLE001
                    pass


# --- Etat persiste (Setting JSON) et detection "en cours" par le verrou 4_100_882 ---

def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=None).isoformat() + "Z"


def _parser_iso_utc(brut: str | None) -> datetime | None:
    if not brut or not isinstance(brut, str):
        return None
    try:
        iso = brut[:-1] + "+00:00" if brut.endswith(("Z", "z")) else brut
        dt = datetime.fromisoformat(iso)
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        return None


def _lire_etat_brut(session: Session) -> dict:
    brut = appsettings.get(session, CLE_API_ETAT)
    if not brut:
        return {}
    try:
        obj = json.loads(brut)
        return obj if isinstance(obj, dict) else {}
    except (TypeError, ValueError):
        return {}


def _ecrire_etat_brut(session: Session, etat: dict) -> None:
    appsettings.put(session, CLE_API_ETAT, json.dumps(etat, separators=(",", ":")))


def synchro_en_cours() -> bool:
    """Deduit l'etat 'en cours' en lisant pg_locks pour VERROU_SYNC_API sans prendre de verrou."""
    try:
        if _engine_verrou.dialect.name != "postgresql":
            return False
        haut = (VERROU_SYNC_API >> 32) & 0xFFFFFFFF
        bas = VERROU_SYNC_API & 0xFFFFFFFF
        with _engine_verrou.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            return bool(
                conn.execute(
                    text(
                        "SELECT EXISTS ("
                        "  SELECT 1 FROM pg_locks"
                        "  WHERE locktype = 'advisory'"
                        "    AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
                        "    AND objsubid = 1"
                        "    AND classid::bigint = :haut"
                        "    AND objid::bigint = :bas"
                        "    AND granted"
                        ")"
                    ),
                    {"haut": haut, "bas": bas},
                ).scalar()
            )
    except Exception:  # noqa: BLE001
        return False


def lire_etats_parties_api(
    session: Session,
    *,
    reglages: dict | None = None,
) -> tuple[Literal["lue", "non_lue"], Literal["lue", "non_lue"]]:
    """Renvoie (etat_cves, etat_logiciels) en lecture seule sans verrou hors-pool."""
    reg = reglages if reglages is not None else edr_socle.lire_reglages(session)
    brut = _lire_etat_brut(session)
    etat_cves: Literal["lue", "non_lue"] = (
        "lue" if reg["lire_cves"] and brut.get("etat_cves") == "lue" else "non_lue"
    )
    etat_log: Literal["lue", "non_lue"] = (
        "lue" if reg["lire_logiciels"] and brut.get("etat_logiciels") == "lue" else "non_lue"
    )
    return etat_cves, etat_log


def lire_etat_api(session: Session) -> dict:
    reglages = edr_socle.lire_reglages(session)
    brut = _lire_etat_brut(session)
    statut = brut.get("dernier_statut")
    if statut not in ("ok", "erreur", "a_confirmer"):
        statut = None
    etat_cves, etat_log = lire_etats_parties_api(session, reglages=reglages)
    etat_cves_recue = brut.get("etat_cves_recue") if statut == "a_confirmer" else None
    if etat_cves_recue not in ("lue", "non_lue"):
        etat_cves_recue = None
    etat_log_recue = brut.get("etat_logiciels_recue") if statut == "a_confirmer" else None
    if etat_log_recue not in ("lue", "non_lue"):
        etat_log_recue = None
    return {
        "en_cours": synchro_en_cours(),
        "mode_actif": reglages["mode"],
        "source_active": bool(reglages["actif"]),
        "url_configuree": bool(reglages["url_api"]),
        "hote_autorise_configure": edr_socle.hote_autorise_normalise() is not None,
        "secrets_configures": secrets_configures(),
        "dernier_statut": statut,
        "dernier_motif": brut.get("dernier_motif"),
        "derniere_lecture_le": brut.get("derniere_lecture_le"),
        "dernier_essai_le": brut.get("dernier_essai_le"),
        "prochain_essai_le": brut.get("prochain_essai_le"),
        "etat_cves": etat_cves,
        "etat_logiciels": etat_log,
        "etat_cves_recue": etat_cves_recue,
        "etat_logiciels_recue": etat_log_recue,
        "alerte_reduction": brut.get("alerte_reduction"),
        "compte": brut.get("compte"),
        "cves_machine_inconnue": brut.get("cves_machine_inconnue"),
        "logiciels_machine_inconnue": brut.get("logiciels_machine_inconnue"),
        "ou_avec_unite": brut.get("ou_avec_unite"),
        "ou_reconnues": brut.get("ou_reconnues"),
        "ou_sans_unite": brut.get("ou_sans_unite"),
    }


def _verifier_prerequis_config(reglages: dict) -> tuple[str, str, str, str]:
    url_api = (reglages.get("url_api") or "").strip()
    if not url_api:
        raise ConfigurationEdrError("Adresse API EDR non configurée.")
    if edr_socle.hote_autorise_normalise() is None:
        raise HoteNonAutoriseEdrError("KIKAN_EDR_HOTE_AUTORISE est absent : aucun appel réseau autorisé.")
    cid, csec, acc = _lire_secrets_env()
    if not (cid and csec and acc):
        raise ConfigurationEdrError("Identifiants API EDR incomplets dans les variables d'environnement.")
    return url_api, cid, csec, acc


def tester_connexion(
    session: Session,
    *,
    acteur: str,
    ip: Optional[str] = None,
    ssl_context: ssl.SSLContext | None = None,
    connecteur: ConnecteurEdrApi | None = None,
) -> dict:
    """Teste la connexion API EDR sans rien ecrire dans les tables machines, avec trace d'audit scellee."""
    reglages = edr_socle.lire_reglages(session)
    url_api, cid, csec, acc = _verifier_prerequis_config(reglages)
    lire_cves = bool(reglages["lire_cves"])
    lire_log = bool(reglages["lire_logiciels"])
    # Fermer la transaction SQL de lecture avant tout appel reseau (jusqu'a 30 s).
    session.rollback()
    conn = connecteur or adaptateur_defaut.ConnecteurOAuthCurseur()
    client = ClientHttpEdr(
        url_api,
        liste_blanche=conn.liste_blanche,
        duree_max_sec=30.0,
        ssl_context=ssl_context,
    )
    try:
        res = conn.tester_connexion(
            client,
            client_id=cid,
            client_secret=csec,
            account_id=acc,
            lire_cves=bool(reglages["lire_cves"]),
            lire_logiciels=bool(reglages["lire_logiciels"]),
        )
        audit_scelle(
            session,
            acteur,
            "edr_api_test",
            target="edr/api",
            ip=ip,
            detail=f"ok=oui cves={res['etat_cves']} logiciels={res['etat_logiciels']}",
        )
        session.commit()
        return {"ok": True, "motif": None, "etat_cves": res["etat_cves"], "etat_logiciels": res["etat_logiciels"]}
    except ErreurEdrApi as exc:
        motif = str(exc)[:200]
        try:
            audit_scelle(
                session,
                acteur,
                "edr_api_test",
                target="edr/api",
                status=502,
                ip=ip,
                detail="ok=non",
            )
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
        return {
            "ok": False,
            "motif": motif,
            "etat_cves": "lue" if lire_cves else "non_lue",
            "etat_logiciels": "lue" if lire_log else "non_lue",
        }


def _collecter_hors_sql(
    reglages: dict,
    *,
    ssl_context: ssl.SSLContext | None = None,
    connecteur: ConnecteurEdrApi | None = None,
    index_salaries: edr_moteur.IndexSalariesEdr | None = None,
) -> adaptateur_defaut.CollecteEdrApi:
    url_api, cid, csec, acc = _verifier_prerequis_config(reglages)
    conn = connecteur or adaptateur_defaut.ConnecteurOAuthCurseur()
    duree_max_sec = float(int(reglages.get("duree_max_minutes", 5)) * 60)
    client = ClientHttpEdr(
        url_api,
        liste_blanche=conn.liste_blanche,
        duree_max_sec=duree_max_sec,
        ssl_context=ssl_context,
    )
    suivre_user = bool(reglages.get("suivre_dernier_utilisateur", False))
    return conn.collecter(
        client,
        client_id=cid,
        client_secret=csec,
        account_id=acc,
        lire_cves=bool(reglages["lire_cves"]),
        lire_logiciels=bool(reglages["lire_logiciels"]),
        max_cves_par_machine=int(reglages.get("max_cves_par_machine", edr_socle.MAX_CVES_PAR_MACHINE_DEFAUT)),
        max_cves_total=int(reglages.get("max_cves_total", edr_socle.MAX_CVES_TOTAL_DEFAUT)),
        max_logiciels_par_machine=int(
            reglages.get("max_logiciels_par_machine", edr_socle.MAX_LOGICIELS_PAR_MACHINE_DEFAUT)
        ),
        correspondance_ou=reglages.get("correspondance_ou"),
        suivre_dernier_utilisateur=suivre_user,
        comptes_ignores=reglages.get("comptes_ignores") if suivre_user else None,
        index_salaries=index_salaries if suivre_user else None,
    )


_CLES_REGLAGES_ET_ETAT: tuple[str, ...] = tuple(sorted((*edr_socle.CLES_REGLAGES, CLE_API_ETAT)))


def _empreinte_reglages_sync(reglages: dict) -> tuple:
    corr = tuple(
        sorted(
            (edr_moteur.cle_normalisee_ou(r["ou"]), int(r["type_id"]))
            for r in (reglages.get("correspondance_ou") or [])
            if isinstance(r, dict) and r.get("ou") and r.get("type_id") is not None
        )
    )
    ignores = tuple(sorted(str(m).strip().casefold() for m in (reglages.get("comptes_ignores") or [])))
    return (
        bool(reglages["actif"]),
        reglages["mode"],
        reglages["url_api"],
        bool(reglages["lire_cves"]),
        bool(reglages["lire_logiciels"]),
        corr,
        bool(reglages.get("suivre_dernier_utilisateur", False)),
        ignores,
    )


def _detecter_abandon(
    session: Session,
    reglages_avant: dict,
    source_api_id_avant: Optional[int],
) -> tuple[Optional[str], dict]:
    """Detecte si la lecture en cours doit etre abandonnee (desactivation, suppression ou changement de reglages)."""
    actuels = edr_socle.lire_reglages(session)
    if not actuels["actif"] or actuels["mode"] != "api":
        return "source_desactivee", actuels
    if source_api_id_avant is not None and session.get(EdrSource, source_api_id_avant) is None:
        return "source_supprimee", actuels
    if _empreinte_reglages_sync(actuels) != _empreinte_reglages_sync(reglages_avant):
        return "reglages_modifies", actuels
    return None, actuels


def _enregistrer_abandon_sync(
    session: Session,
    *,
    raison: str,
    actuels: dict,
    maintenant: datetime,
    acteur: str,
    action_audit: str,
    ip: Optional[str],
) -> dict:
    """Enregistre l'abandon et sa trace d'audit scellee sans toucher aux donnees ni a derniere_lecture_le.

    Si la source a ete desactivee (ou passee en CSV), aucun etat API n'est cree ni modifie
    (rien n'est recree et aucune lecture n'est replanifiee).
    """
    precedent = _lire_etat_brut(session)
    prochain_essai: Optional[str] = None
    if raison != "source_desactivee":
        if raison == "reglages_modifies":
            delai_retry = int(actuels["delai_nouvel_essai_minutes"])
            prochain_essai = _iso_utc(maintenant + timedelta(minutes=delai_retry))
        nouvel_etat = {
            **precedent,
            "dernier_statut": "erreur",
            "dernier_motif": MOTIF_ABANDON_REGLAGES,
            "dernier_essai_le": _iso_utc(maintenant),
            "prochain_essai_le": prochain_essai,
        }
        if raison == "source_supprimee":
            nouvel_etat["replanification_bloquee"] = True
        else:
            nouvel_etat.pop("replanification_bloquee", None)
        _ecrire_etat_brut(session, nouvel_etat)
    audit_scelle(
        session,
        acteur,
        f"{action_audit}_abandon",
        target="edr/api",
        status=409,
        ip=ip,
        detail=f"statut=abandon raison={raison}",
    )
    session.commit()
    return {
        "statut": "abandon",
        "dernier_motif": MOTIF_ABANDON_REGLAGES,
        "prochain_essai_le": prochain_essai,
        "etat_cves": precedent.get("etat_cves", "non_lue"),
        "etat_logiciels": precedent.get("etat_logiciels", "non_lue"),
        "alerte_reduction": precedent.get("alerte_reduction"),
    }


def _enregistrer_resultat_sync(
    session: Session,
    reglages: dict,
    collecte: adaptateur_defaut.CollecteEdrApi | None,
    erreur: ErreurEdrApi | None,
    *,
    acteur: str,
    confirmer_disparitions: bool,
    action_audit: str,
    ip: Optional[str],
    alerte_confirmee: Optional[dict] = None,
    source_api_id_avant: Optional[int] = None,
) -> dict:
    maintenant = utcnow()
    delai_retry = int(reglages["delai_nouvel_essai_minutes"])
    freq_h = int(reglages["frequence_heures"])

    if erreur is not None or collecte is None:
        motif = str(erreur or "Erreur de synchronisation API EDR")[:200]
        prochain = maintenant + timedelta(minutes=delai_retry)
        try:
            # Ordre des verrous : rang 1 (4_100_881 si lecture EdrSource, puis 4_100_891 via appsettings.verrouiller)
            # -> rang 7 (Setting, EdrSource) -> rang 8 (audit_scelle).
            if source_api_id_avant is not None:
                edr_import._verrouiller_brique(session)
            appsettings.verrouiller(session, _CLES_REGLAGES_ET_ETAT)
            raison_abandon, actuels = _detecter_abandon(session, reglages, source_api_id_avant)
            if raison_abandon is not None:
                return _enregistrer_abandon_sync(
                    session,
                    raison=raison_abandon,
                    actuels=actuels,
                    maintenant=maintenant,
                    acteur=acteur,
                    action_audit=action_audit,
                    ip=ip,
                )
            precedent = _lire_etat_brut(session)
            nouvel_etat = {
                **precedent,
                "dernier_statut": "erreur",
                "dernier_motif": motif,
                "dernier_essai_le": _iso_utc(maintenant),
                "prochain_essai_le": _iso_utc(prochain),
            }
            nouvel_etat.pop("replanification_bloquee", None)
            _ecrire_etat_brut(session, nouvel_etat)
            audit_scelle(
                session,
                acteur,
                f"{action_audit}_erreur",
                target="edr/api",
                status=502,
                ip=ip,
                detail="statut=erreur",
            )
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            raise
        return {
            "statut": "erreur",
            "dernier_motif": motif,
            "prochain_essai_le": nouvel_etat["prochain_essai_le"],
            "etat_cves": precedent.get("etat_cves", "non_lue"),
            "etat_logiciels": precedent.get("etat_logiciels", "non_lue"),
            "alerte_reduction": precedent.get("alerte_reduction"),
        }

    try:
        # Ordre des verrous : rang 1 (4_100_881 puis 4_100_891 via appsettings.verrouiller) ->
        # rang 7 (Setting) -> rang 3 (users FOR KEY SHARE par id croissant si suivi dernier utilisateur actif,
        # sans risque car aucun chemin de suppression de salarie n'appelle appsettings.verrouiller) ->
        # rang 7 (edr_machines puis edr_suivi) -> rang 8 (audit_scelle).
        edr_import._verrouiller_brique(session)
        appsettings.verrouiller(session, _CLES_REGLAGES_ET_ETAT)
        raison_abandon, actuels = _detecter_abandon(session, reglages, source_api_id_avant)
        if raison_abandon is not None:
            return _enregistrer_abandon_sync(
                session,
                raison=raison_abandon,
                actuels=actuels,
                maintenant=maintenant,
                acteur=acteur,
                action_audit=action_audit,
                ip=ip,
            )
        precedent = _lire_etat_brut(session)
        statut_ecrit, compte, alerte = edr_import.enregistrer_cliche_api(
            session,
            collecte.machines,
            nom_source=NOM_SOURCE_API,
            cves_total=collecte.cves_total,
            cves_ignorees=collecte.cves_ignorees,
            logiciels_total=collecte.logiciels_total,
            sans_date=collecte.sans_date,
            confirmer_disparitions=confirmer_disparitions,
            acteur=acteur,
            action_audit=action_audit,
            ip=ip,
            cves_machine_inconnue=collecte.cves_machine_inconnue,
            logiciels_machine_inconnue=collecte.logiciels_machine_inconnue,
            lire_cves=bool(reglages["lire_cves"]),
            lire_logiciels=bool(reglages["lire_logiciels"]),
            alerte_confirmee=alerte_confirmee,
            suivre_dernier_utilisateur=bool(actuels.get("suivre_dernier_utilisateur", False)),
        )
        if statut_ecrit == "a_confirmer":
            prochain = maintenant + timedelta(hours=freq_h)
            nouvel_etat = {
                **precedent,
                "dernier_statut": "a_confirmer",
                "dernier_motif": edr_import.CONFIRMATION_REQUISE,
                "dernier_essai_le": _iso_utc(maintenant),
                "prochain_essai_le": _iso_utc(prochain),
                "etat_cves_recue": collecte.etat_cves,
                "etat_logiciels_recue": collecte.etat_logiciels,
                "alerte_reduction": alerte,
                "compte": compte,
                "cves_machine_inconnue": collecte.cves_machine_inconnue,
                "logiciels_machine_inconnue": collecte.logiciels_machine_inconnue,
            }
            nouvel_etat.pop("replanification_bloquee", None)
            _ecrire_etat_brut(session, nouvel_etat)
            audit_scelle(
                session,
                acteur,
                f"{action_audit}_a_confirmer",
                target="edr/api",
                status=409,
                ip=ip,
                detail=edr_import.detail_trace(
                    compte,
                    cves_machine_inconnue=collecte.cves_machine_inconnue,
                    logiciels_machine_inconnue=collecte.logiciels_machine_inconnue,
                ),
            )
            session.commit()
            return {
                "statut": "a_confirmer",
                "dernier_motif": nouvel_etat["dernier_motif"],
                "prochain_essai_le": nouvel_etat["prochain_essai_le"],
                "etat_cves": precedent.get("etat_cves", "non_lue"),
                "etat_logiciels": precedent.get("etat_logiciels", "non_lue"),
                "etat_cves_recue": collecte.etat_cves,
                "etat_logiciels_recue": collecte.etat_logiciels,
                "alerte_reduction": alerte,
                "compte": compte,
                "cves_machine_inconnue": collecte.cves_machine_inconnue,
                "logiciels_machine_inconnue": collecte.logiciels_machine_inconnue,
            }

        prochain = maintenant + timedelta(hours=freq_h)
        nouvel_etat = {
            "dernier_statut": "ok",
            "dernier_motif": None,
            "derniere_lecture_le": _iso_utc(maintenant),
            "dernier_essai_le": _iso_utc(maintenant),
            "prochain_essai_le": _iso_utc(prochain),
            "etat_cves": collecte.etat_cves,
            "etat_logiciels": collecte.etat_logiciels,
            "etat_cves_recue": None,
            "etat_logiciels_recue": None,
            "alerte_reduction": None,
            "compte": compte,
            "cves_machine_inconnue": collecte.cves_machine_inconnue,
            "logiciels_machine_inconnue": collecte.logiciels_machine_inconnue,
            "ou_avec_unite": collecte.ou_avec_unite,
            "ou_reconnues": collecte.ou_reconnues,
            "ou_sans_unite": collecte.ou_sans_unite,
        }
        _ecrire_etat_brut(session, nouvel_etat)
        session.commit()
        return {
            "statut": "ok",
            "dernier_motif": None,
            "prochain_essai_le": nouvel_etat["prochain_essai_le"],
            "etat_cves": collecte.etat_cves,
            "etat_logiciels": collecte.etat_logiciels,
            "alerte_reduction": None,
            "compte": compte,
            "cves_machine_inconnue": collecte.cves_machine_inconnue,
            "logiciels_machine_inconnue": collecte.logiciels_machine_inconnue,
            "ou_avec_unite": collecte.ou_avec_unite,
            "ou_reconnues": collecte.ou_reconnues,
            "ou_sans_unite": collecte.ou_sans_unite,
        }
    except Exception:
        session.rollback()
        raise


def _executer_cycle_sans_session_ouverte(
    *,
    acteur: str,
    confirmer_disparitions: bool,
    action_audit: str,
    ip: Optional[str],
    alerte_confirmee: Optional[dict] = None,
    ssl_context: ssl.SSLContext | None = None,
    connecteur: ConnecteurEdrApi | None = None,
) -> dict:
    """Zero session SQL ouverte pendant les appels reseau : lecture courte -> reseau -> ecriture courte."""
    with Session(engine) as session:
        reglages = edr_socle.lire_reglages(session)
        source_api_id_avant = session.exec(
            select(EdrSource.id).where(EdrSource.mode == "api").order_by(EdrSource.id)
        ).first()
        index_salaries = (
            edr_moteur.construire_index_salaries_actifs(
                session.exec(select(User)).all()
            )
            if reglages.get("suivre_dernier_utilisateur")
            else None
        )
    if not reglages["actif"] or reglages["mode"] != "api":
        return {"statut": "ignore", "dernier_motif": None}

    collecte = None
    erreur: ErreurEdrApi | None = None
    try:
        collecte = _collecter_hors_sql(
            reglages,
            ssl_context=ssl_context,
            connecteur=connecteur,
            index_salaries=index_salaries,
        )
    except ErreurEdrApi as exc:
        erreur = exc
    except Exception as exc:  # noqa: BLE001
        journal_securise.erreur(log, "Erreur inattendue de synchronisation API EDR (%s)", type(exc).__name__, exc=exc)
        erreur = ErreurEdrApi("Erreur interne lors de la synchronisation API EDR.")

    with Session(engine) as session:
        try:
            return _enregistrer_resultat_sync(
                session,
                reglages,
                collecte,
                erreur,
                acteur=acteur,
                confirmer_disparitions=confirmer_disparitions,
                action_audit=action_audit,
                ip=ip,
                alerte_confirmee=alerte_confirmee,
                source_api_id_avant=source_api_id_avant,
            )
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            journal_securise.erreur(
                log, "Echec d'enregistrement du resultat de synchronisation API EDR (%s)", type(exc).__name__, exc=exc
            )

    # Transaction neuve pour persister l'etat 'erreur' et le prochain essai apres echec d'ecriture inattendu.
    erreur_ecriture = ErreurEdrApi("Erreur interne lors de l'enregistrement de la synchronisation API EDR.")
    with Session(engine) as session_err:
        try:
            return _enregistrer_resultat_sync(
                session_err,
                reglages,
                None,
                erreur_ecriture,
                acteur=acteur,
                confirmer_disparitions=confirmer_disparitions,
                action_audit=action_audit,
                ip=ip,
                alerte_confirmee=alerte_confirmee,
                source_api_id_avant=source_api_id_avant,
            )
        except Exception as exc_err:  # noqa: BLE001
            session_err.rollback()
            journal_securise.erreur(
                log, "Echec d'enregistrement de l'etat d'erreur API EDR (%s)", type(exc_err).__name__, exc=exc_err
            )
            return {"statut": "erreur", "dernier_motif": str(erreur_ecriture)}


def demarrer_tache_verrouillee(cible, *, delai_attente_sec: float = 5.0) -> Literal["pris", "occupe", "erreur"]:
    """Acquiert VERROU_SYNC_API (4_100_882) dans un thread d'arriere-plan.

    Attend le resultat immediat de pg_try_advisory_lock (non bloquant) :
    - "pris" : verrou acquis et tache lancee ;
    - "occupe" : verrou deja tenu par une autre synchro (409) ;
    - "erreur" : panne de connexion ou delai depasse (503), sans lancement tardif.
    """
    pret = threading.Event()
    verrou_etat = threading.Lock()
    etat: dict = {"statut": None, "annule": False}

    def _run() -> None:
        try:
            with verrou_unique(VERROU_SYNC_API) as pris:
                with verrou_etat:
                    if etat["annule"]:
                        return
                    etat["statut"] = "pris" if pris else "occupe"
                    pret.set()
                if not pris:
                    return
                cible()
        except Exception as exc:  # noqa: BLE001
            with verrou_etat:
                if not etat["annule"] and etat["statut"] is None:
                    etat["statut"] = "erreur"
                pret.set()
            journal_securise.erreur(log, "Echec du fil de synchronisation API EDR (%s)", type(exc).__name__, exc=exc)

    threading.Thread(target=_run, name="kikan-edr-sync", daemon=True).start()
    pret.wait(timeout=delai_attente_sec)
    with verrou_etat:
        if etat["statut"] is None:
            etat["annule"] = True
            return "erreur"
        return etat["statut"]


def _alertes_reduction_identiques(
    alerte_enregistree: Optional[dict],
    alerte_confirmee: Optional[dict],
) -> bool:
    """Vrai si l'alerte confirmee correspond exactement a l'alerte enregistree en attente."""
    if not isinstance(alerte_enregistree, dict) or not isinstance(alerte_confirmee, dict):
        return False
    code_enr = alerte_enregistree.get("code")
    code_conf = alerte_confirmee.get("code")
    disp_enr = alerte_enregistree.get("disparues")
    disp_conf = alerte_confirmee.get("disparues")
    act_enr = alerte_enregistree.get("actives")
    act_conf = alerte_confirmee.get("actives")
    if (
        not isinstance(code_enr, str)
        or code_enr != code_conf
        or isinstance(disp_enr, bool)
        or isinstance(disp_conf, bool)
        or not isinstance(disp_enr, int)
        or not isinstance(disp_conf, int)
        or disp_enr != disp_conf
        or isinstance(act_enr, bool)
        or isinstance(act_conf, bool)
        or not isinstance(act_enr, int)
        or not isinstance(act_conf, int)
        or act_enr != act_conf
    ):
        return False
    parties_enr = edr_import._parties_vides_valides(alerte_enregistree.get("parties_vides"))
    parties_conf = edr_import._parties_vides_valides(alerte_confirmee.get("parties_vides"))
    return parties_enr is not None and parties_conf is not None and parties_enr == parties_conf


def lancer_synchro_arriere_plan(
    session: Session,
    *,
    acteur: str,
    confirmer_disparitions: bool = False,
    alerte_confirmee: Optional[dict] = None,
    action_audit: str = "edr_api_sync",
    ip: Optional[str] = None,
) -> dict:
    """Valide les prerequis puis lance la synchronisation API EDR en arriere-plan (202, 409, 422 ou 503)."""
    if confirmer_disparitions and alerte_confirmee is None:
        raise HTTPException(422, ALERTE_REQUISE_MSG)
    reglages = edr_socle.lire_reglages(session)
    if not reglages["actif"]:
        raise HTTPException(422, "Source EDR désactivée")
    if reglages["mode"] != "api":
        raise HTTPException(422, "La source EDR n'est pas en mode API.")
    try:
        url_api, _cid, _csec, _acc = _verifier_prerequis_config(reglages)
        _u, hote_port, _h, _p = edr_socle.normaliser_url_api(url_api)
        if hote_port != edr_socle.hote_autorise_normalise():
            raise HoteNonAutoriseEdrError("Hôte API EDR différent de KIKAN_EDR_HOTE_AUTORISE.")
    except HoteNonAutoriseEdrError as exc:
        raise HTTPException(422, "Hôte API EDR absent ou différent de KIKAN_EDR_HOTE_AUTORISE.") from exc
    except (ErreurEdrApi, ValueError) as exc:
        raise HTTPException(
            422,
            "Configuration API EDR incomplète (adresse ou identifiants d'environnement manquants).",
        ) from exc

    if confirmer_disparitions:
        etat_enregistre = _lire_etat_brut(session)
        if etat_enregistre.get("dernier_statut") != "a_confirmer" or not _alertes_reduction_identiques(
            etat_enregistre.get("alerte_reduction"),
            alerte_confirmee,
        ):
            raise HTTPException(409, ALERTE_CHANGEE_MSG)

    statut = demarrer_tache_verrouillee(
        lambda: _executer_cycle_sans_session_ouverte(
            acteur=acteur,
            confirmer_disparitions=confirmer_disparitions,
            alerte_confirmee=alerte_confirmee,
            action_audit=action_audit,
            ip=ip,
        )
    )
    if statut == "occupe":
        raise HTTPException(409, SYNCHRO_EN_COURS_MSG)
    if statut != "pris":
        raise HTTPException(503, SYNCHRO_INDISPONIBLE_MSG)
    return {"lance": True, "en_cours": True, "statut": "lancee"}


# --- Planification (reminders._loop) ---

def est_due(session: Session, *, maintenant: datetime | None = None) -> bool:
    """Vrai si la source API EDR est active et que l'echeance (frequence ou delai_nouvel_essai) est atteinte."""
    reglages = edr_socle.lire_reglages(session)
    if not reglages["actif"] or reglages["mode"] != "api":
        return False
    if not reglages["url_api"] or edr_socle.hote_autorise_normalise() is None or not secrets_configures():
        return False
    now = maintenant or utcnow()
    etat = _lire_etat_brut(session)
    if etat.get("replanification_bloquee"):
        return False
    prochain = _parser_iso_utc(etat.get("prochain_essai_le"))
    if prochain is not None:
        return now >= prochain
    dernier = _parser_iso_utc(etat.get("dernier_essai_le"))
    if dernier is None:
        return True
    if etat.get("dernier_statut") == "erreur":
        return now >= dernier + timedelta(minutes=int(reglages["delai_nouvel_essai_minutes"]))
    return now >= dernier + timedelta(hours=int(reglages["frequence_heures"]))


def passage_planifie(*, delai_attente_sec: float = 5.0) -> None:
    """Passage planifie appele en dernier par reminders._loop (desactive par defaut, zero appel sinon)."""
    with Session(engine) as session:
        if not est_due(session):
            return

    def _executer_si_due() -> None:
        with Session(engine) as session:
            if not est_due(session):
                return
        _executer_cycle_sans_session_ouverte(
            acteur="systeme",
            confirmer_disparitions=False,
            action_audit="edr_api_sync_planifiee",
            ip=None,
        )

    # Ne jamais bloquer reminders._loop si le serveur EDR ne repond pas ; si occupe, sortir sans erreur.
    statut = demarrer_tache_verrouillee(_executer_si_due, delai_attente_sec=delai_attente_sec)
    if statut == "erreur":
        log.warning("Synchronisation planifiee API EDR non demarree (delai de 5 s depasse ou verrou indisponible).")
