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

"""Horodatage RFC 3161 facultatif du scellement : garde reseau, validation du jeton, repli propre et etat (lot P12).

Desactive par defaut : sans KIKAN_TSA_URL, rien ne part. Active, chaque PDF scelle envoie a l'autorite d'horodatage
l'EMPREINTE SHA-256 de la signature CMS du document (jamais le document : l'horodatage porte sur la valeur de signature, comme
l'attribut signature-time-stamp de PAdES-B-T) ; l'autorite voit aussi l'adresse IP du serveur Kikan.

- Garde reseau : la connexion passe par netguard (anti-SSRF, epinglage DNS : l'adresse validee est celle utilisee, TLS verifie
  sur le nom), sans proxy ni redirection suivie ; reponse lue jusqu'a sa fin et bornee en taille ; une seule echeance
  (TIMEOUT_SEC) couvre la resolution, la connexion et la lecture ; BUDGET_TOTAL_SEC borne l'ensemble d'un scellement ou d'un essai
  (pyHanko fait une requete de dimensionnement puis la requete reelle).
- Validation du jeton AVANT incorporation (RFC 3161, 2.2 et 2.3 ; RFC 5035). Verifie : statut accorde et nonce (pyHanko) ; puis,
  dans le TSTInfo SIGNE, decode strictement (aucun octet en trop, aucun champ inconnu : le re-encodage DER doit etre identique a
  l'encodage recu) : version, algorithme ET valeur de l'empreinte, nonce, numero de serie, heure presente (texte GeneralizedTime en
  UTC avec Z, sans decalage, RFC 3161 2.4.2) et a moins d'un jour de celle du serveur ; un seul signataire, dont le certificat est
  DESIGNE par le jeton (UN SEUL attribut signing-certificate v1 ou v2 : prudence propre a Kikan, le RFC 5035 admet leur coexistence ; absence ou pluralite = rejet) avec une empreinte et un emetteur/serie qui
  correspondent ; signature du jeton par le certificat qu'il embarque ; usage etendu « horodatage » (critique). Verifie SEULEMENT
  si KIKAN_TSA_CA_BUNDLE est renseigne : chaine de ce certificat vers ces ancres de confiance. NON verifie : revocation (CRL,
  OCSP), politique de l'autorite, ecart fin entre l'heure du jeton et celle du serveur. LIMITES CONNUES du controle structurel,
  acceptees (decision du 2026-12-04, aucun changement de comportement) : (1) le re-encodage DER du TSTInfo ne detecte pas du BER
  imbrique dans les champs de type ANY, dont asn1crypto conserve le contenu tel quel ; (2) la precision accuracy (secondes, millis,
  micros) n'est pas controlee, millis et micros ne sont pas verifies dans 1..999 ; (3) le champ facultatif tsa n'est pas compare au
  nom du certificat signataire. Sans ancres, un jeton bien forme mais emis
  par n'importe quel certificat « horodatage » est accepte : la confiance dans l'autorite reste a la charge du lecteur du PDF. La
  validation, la lecture des ancres et l'attente de leur verrou sont sous l'echeance du scellement ou de l'essai ; une partie du
  calcul, sans reseau, n'est pas interruptible : l'echeance est donc aussi controlee a la fin (jeton valide trop tard = rejet). Les
  ancres sont lues une fois par version du fichier.
- Repli propre : si l'autorite est injoignable, repond mal ou emet un jeton invalide, le PDF est scelle SANS horodatage (jamais de
  remise bloquee) ; le repli est signale (etat) et une pause de PAUSE_APRES_ECHEC_SEC suit un echec.
- Concurrence : tant que l'etat de l'autorite n'est pas connu comme bon, un seul scellement la sollicite a la fois ; un succes
  parti avant un echec ne leve pas la pause (scellement ou essai) ; les essais a la demande sont espaces (ESSAI_INTERVALLE_SEC) et uniques.
- Etat en memoire seulement (aucune table) : derniere tentative, motif court, nombre de PDF scelles sans horodatage.
- Ne remplace pas le controle de derive de l'horloge (horloge.py) : le controle detecte une horloge fausse, l'horodatage
  tiers atteste une date a un tiers.
"""
import asyncio
import contextvars
import hashlib
import hmac
import logging
import os
import re
import socket
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

import aiohttp
from aiohttp.abc import AbstractResolver
from asn1crypto import core as asn1_core, pem, tsp
from asn1crypto import x509 as asn1_x509
from pyhanko.sign.timestamps import HTTPTimeStamper, TimestampRequestError
from pyhanko.sign.timestamps.api import handle_tsp_response

from . import netguard

log = logging.getLogger("kikan.horodatage")

TIMEOUT_SEC = 5            # une requete, de la resolution au dernier octet lu
BUDGET_TOTAL_SEC = 8.0     # toutes les requetes d'un meme scellement ou essai
PAUSE_APRES_ECHEC_SEC = 60
ESSAI_INTERVALLE_SEC = 10.0
ECART_MAX_JETON_SEC = 86_400  # heure du jeton : au-dela d'un jour d'ecart avec le serveur, le jeton n'est pas plausible
REPONSE_MAX_OCTETS = 262_144  # un jeton RFC 3161 avec ses certificats tient en quelques Ko
_URL_MAX = 2048

MOTIF_ADRESSE_REFUSEE = "adresse refusee par la politique reseau"
MOTIF_ADRESSE_INVALIDE = "adresse de l'autorite invalide"
MOTIF_INJOIGNABLE = "autorite injoignable"
MOTIF_DELAI = "delai depasse"
MOTIF_ERREUR_AUTORITE = "erreur de l'autorite"
MOTIF_REPONSE_INVALIDE = "reponse invalide"
MOTIF_JETON_INVALIDE = "jeton d'horodatage invalide"
MOTIF_ANCRES_ILLISIBLES = "ancres de confiance illisibles"

# Resolutions DNS hors du pool par defaut de asyncio : asyncio.run n'attend pas un getaddrinfo bloque apres l'echeance.
_POOL_DNS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="kikan-tsa-dns")
# Lecture des ancres (fichier, verrou) : hors de la boucle, pour que l'echeance puisse la couper (le fil, lui, finit sa lecture).
_POOL_ANCRES = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kikan-tsa-ancres")
# RFC 3161, 2.4.2 : genTime en GeneralizedTime UTC (suffixe Z, aucun decalage), fraction de seconde sans zero final.
_GEN_TIME_UTC = re.compile(rb"\d{14}(\.\d*[1-9])?Z")
_echeance: contextvars.ContextVar[float | None] = contextvars.ContextVar("kikan_horodatage_echeance", default=None)


class EchecHorodatage(TimestampRequestError):
    """Echec de l'horodatage, avec un motif court et sans detail reseau."""

    def __init__(self, motif: str):
        super().__init__("Echec de l'horodatage : " + motif)
        self.motif = motif


class EssaiTropRapproche(Exception):
    """Un essai a deja eu lieu depuis moins de ESSAI_INTERVALLE_SEC, ou un autre est en cours."""


class _AdresseRefusee(OSError):
    """Resolution refusee par netguard (distinguee d'une panne reseau pour le motif affiche)."""


def probleme_url(url: str) -> str | None:
    """Motif de refus syntaxique de l'adresse de l'autorite (None si acceptable). Aucun acces reseau."""
    texte = (url or "").strip()
    if not texte or len(texte) > _URL_MAX or any(ord(c) < 33 or ord(c) == 127 for c in texte):
        return MOTIF_ADRESSE_INVALIDE
    try:
        analyse = urllib.parse.urlparse(texte)
        port = analyse.port
    except ValueError:
        return MOTIF_ADRESSE_INVALIDE
    if analyse.scheme not in ("http", "https") or not analyse.hostname or analyse.username or analyse.password:
        return MOTIF_ADRESSE_INVALIDE
    if port is not None and not 1 <= port <= 65535:
        return MOTIF_ADRESSE_INVALIDE
    return None


@contextmanager
def budget():
    """Echeance commune aux requetes d'un meme scellement ou essai (la requete de dimensionnement de pyHanko et la reelle)."""
    jeton = _echeance.set(time.monotonic() + BUDGET_TOTAL_SEC)
    try:
        yield
    finally:
        _echeance.reset(jeton)


def _temps_alloue() -> float:
    echeance = _echeance.get()
    return TIMEOUT_SEC if echeance is None else min(TIMEOUT_SEC, echeance - time.monotonic())


class _ResolveurEpingle(AbstractResolver):
    """Resolveur aiohttp qui passe par netguard : toutes les adresses sont controlees, la connexion utilise celles-la."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        try:
            cibles = await asyncio.get_running_loop().run_in_executor(_POOL_DNS, lambda: netguard.resoudre_cible(host, port))
        except netguard.AdresseInterditeError as exc:
            raise _AdresseRefusee("adresse refusee") from exc
        return [{"hostname": host, "host": sockaddr[0], "port": port, "family": fam, "proto": 0,
                 "flags": socket.AI_NUMERICHOST | socket.AI_NUMERICSERV}
                for fam, _, _, sockaddr in cibles]

    async def close(self):
        return None


class AutoriteTemps(HTTPTimeStamper):
    """Client RFC 3161 de pyHanko, avec la garde reseau de Kikan et la validation du jeton avant son incorporation."""

    def __init__(self, url: str):
        super().__init__(url, timeout=TIMEOUT_SEC)

    async def async_timestamp(self, message_digest, md_algorithm):
        nonce, requete = self.request_cms(message_digest, md_algorithm)
        reponse = await self.async_request_tsa_response(requete)
        jeton = handle_tsp_response(reponse, nonce)       # statut accorde et nonce de la reponse (pyHanko)
        await _verifier_jeton(jeton, message_digest, md_algorithm, nonce)
        return jeton

    async def async_request_tsa_response(self, req):
        alloue = _temps_alloue()
        if alloue <= 0:
            raise EchecHorodatage(MOTIF_DELAI)
        try:
            async with asyncio.timeout(alloue):    # resolution, connexion et lecture sous la meme echeance
                await self._controler_adresse()
                donnees = await self._echanger(req, alloue)
        except EchecHorodatage:
            raise
        except TimeoutError:
            raise EchecHorodatage(MOTIF_DELAI) from None
        except (aiohttp.ClientError, OSError) as exc:
            raise EchecHorodatage(MOTIF_ADRESSE_REFUSEE if _refusee_par_netguard(exc) else MOTIF_INJOIGNABLE) from exc
        try:
            return tsp.TimeStampResp.load(donnees, strict=True)    # aucun octet apres la reponse
        except ValueError:
            raise EchecHorodatage(MOTIF_REPONSE_INVALIDE) from None

    async def _controler_adresse(self) -> None:
        """aiohttp ne passe pas par le resolveur pour une adresse IP litterale : elle est controlee ici (sans DNS)."""
        hote = urllib.parse.urlparse(self.url).hostname or ""
        if await asyncio.get_running_loop().run_in_executor(_POOL_DNS, netguard.probleme_hote, hote):
            raise EchecHorodatage(MOTIF_ADRESSE_REFUSEE)

    async def _echanger(self, req, alloue: float) -> bytes:
        connecteur = aiohttp.TCPConnector(resolver=_ResolveurEpingle(), use_dns_cache=False, force_close=True)
        async with aiohttp.ClientSession(connector=connecteur, trust_env=False) as session, session.post(
                self.url, headers=await self.async_request_headers(), data=req.dump(), allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=alloue)) as reponse:
            if reponse.status != 200:
                raise EchecHorodatage(MOTIF_ERREUR_AUTORITE)
            if reponse.headers.get("Content-Type") != "application/timestamp-reply":
                raise EchecHorodatage(MOTIF_REPONSE_INVALIDE)
            if (annonce := reponse.content_length) is not None and annonce > REPONSE_MAX_OCTETS:
                raise EchecHorodatage(MOTIF_REPONSE_INVALIDE)
            donnees = bytearray()
            async for morceau in reponse.content.iter_chunked(8192):    # jusqu'a la fin du corps, octets comptes
                donnees += morceau
                if len(donnees) > REPONSE_MAX_OCTETS:
                    raise EchecHorodatage(MOTIF_REPONSE_INVALIDE)
            return bytes(donnees)


def _refusee_par_netguard(exc: BaseException | None) -> bool:
    vus = 0
    while exc is not None and vus < 10:
        if isinstance(exc, _AdresseRefusee):
            return True
        exc, vus = exc.__cause__ or getattr(exc, "os_error", None) or exc.__context__, vus + 1
    return False


def _motif_de(exc: BaseException | None) -> str:
    """Motif court d'un echec d'horodatage, cherche dans la chaine des causes."""
    vus = 0
    while exc is not None and vus < 10:
        if isinstance(exc, EchecHorodatage):
            return exc.motif
        exc, vus = exc.__cause__ or exc.__context__, vus + 1
    return MOTIF_REPONSE_INVALIDE


# --- Validation du jeton (RFC 3161, 2.2 et 2.3 ; RFC 5035) ---

_verrou_ancres = threading.Lock()
_cache_ancres: tuple | None = None   # ((chemin, date de modification, taille), certificats) : une lecture par version du fichier


def _charger_ancres(chemin: str) -> list[asn1_x509.Certificate]:
    try:
        with open(chemin, "rb") as f:
            ancres = [asn1_x509.Certificate.load(der) for type_, _, der in pem.unarmor(f.read(), multiple=True)
                      if type_ == "CERTIFICATE"]
    except (OSError, ValueError):
        raise EchecHorodatage(MOTIF_ANCRES_ILLISIBLES) from None
    if not ancres:
        raise EchecHorodatage(MOTIF_ANCRES_ILLISIBLES)
    return ancres


def _ancres_de_confiance() -> list[asn1_x509.Certificate] | None:
    """Certificats de KIKAN_TSA_CA_BUNDLE (PEM), ou None si la variable est absente. Illisible : echec (porte fermee).

    Le fichier n'est lu qu'une fois par version (date de modification et taille) : un remplacement est pris en compte sans
    redemarrer, et la validation d'un jeton ne fait que consulter ses metadonnees (aucune lecture dans l'echeance).
    """
    global _cache_ancres
    chemin = (os.environ.get("KIKAN_TSA_CA_BUNDLE") or "").strip()
    if not chemin:
        return None
    try:
        info = os.stat(chemin)
    except OSError:
        raise EchecHorodatage(MOTIF_ANCRES_ILLISIBLES) from None
    cle = (chemin, info.st_mtime_ns, info.st_size)
    with _verrou_ancres:
        if _cache_ancres is None or _cache_ancres[0] != cle:
            _cache_ancres = (cle, _charger_ancres(chemin))
        return _cache_ancres[1]


def _tst_info_strict(contenu) -> tsp.TSTInfo:
    """TSTInfo encapsule, decode strictement : aucun octet apres la structure ni champ en trop dans la sequence signee.

    asn1crypto charge sans protester une sequence qui porte des champs inconnus : la structure re-encodee en DER doit donc etre
    identique, octet pour octet, a celle recue (RFC 3161 impose le DER).
    """
    if not isinstance(contenu, asn1_core.ParsableOctetString):
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)
    try:
        info = tsp.TSTInfo.load(contenu.contents, strict=True)
        identique = info.dump(force=True) == contenu.contents
    except ValueError:
        raise EchecHorodatage(MOTIF_JETON_INVALIDE) from None
    if not identique:
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)
    return info


def _verifier_tst_info(info: tsp.TSTInfo, message_digest: bytes, md_algorithm: str, nonce: int | None) -> None:
    """Champs du TSTInfo SIGNE (et non de la reponse qui l'enveloppe) : version, empreinte, nonce, numero de serie, heure."""
    imprint = info["message_imprint"]
    numero = info["serial_number"].native
    if not _GEN_TIME_UTC.fullmatch(info["gen_time"].contents):    # le texte, avant toute conversion en date
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)
    ecart = abs((datetime.now(timezone.utc) - info["gen_time"].native).total_seconds())
    valide = (info["version"].native == "v1"
              and imprint["hash_algorithm"]["algorithm"].native == md_algorithm
              and imprint["hashed_message"].native == message_digest
              and nonce is not None and info["nonce"].native == nonce
              and isinstance(numero, int) and 0 <= numero < 2 ** 160
              and ecart <= ECART_MAX_JETON_SEC)
    if not valide:
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)


def _verifier_identifiant_certificat(signer_info, certificat: asn1_x509.Certificate) -> None:
    """Le jeton doit designer son certificat de signature (ESSCertID, RFC 2634 / RFC 5035) et cet identifiant doit lui correspondre.

    Sans lui, rien ne lie la signature au certificat embarque. pyHanko accepte son absence : Kikan l'exige.
    """
    trouves = [a for a in (signer_info["signed_attrs"] or []) if a["type"].native in ("signing_certificate", "signing_certificate_v2")]
    if len(trouves) != 1:       # un seul attribut, v1 OU v2 : choix de prudence de Kikan (le RFC 5035 admet leur coexistence ; pyHanko prefere la v2 et ignore la v1)
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)
    attribut = trouves[0]
    if len(attribut["values"]) != 1 or not len(attribut["values"][0]["certs"]):
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)
    identifiant = attribut["values"][0]["certs"][0]           # le premier identifie le certificat de signature
    algorithme = "sha1" if attribut["type"].native == "signing_certificate" else identifiant["hash_algorithm"]["algorithm"].native
    if algorithme not in ("sha1", "sha256", "sha384", "sha512"):
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)
    if not hmac.compare_digest(hashlib.new(algorithme, certificat.dump()).digest(), identifiant["cert_hash"].native):
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)
    emetteur_serie = identifiant["issuer_serial"]
    if emetteur_serie.native is not None and (
            emetteur_serie["serial_number"].native != certificat.serial_number
            or not any(g.name == "directory_name" and g.chosen == certificat.issuer for g in emetteur_serie["issuer"])):
        raise EchecHorodatage(MOTIF_JETON_INVALIDE)


async def _verifier_jeton(jeton, message_digest: bytes, md_algorithm: str, nonce: int | None) -> None:
    """Refuse un jeton qui n'est pas celui de l'empreinte envoyee, a signature alteree ou a certificat inapte.

    Le TSTInfo est lu strictement et controle dans le jeton signe ; la validation est sous l'echeance du scellement ou de l'essai ;
    les ancres de confiance viennent d'un cache. Sans KIKAN_TSA_CA_BUNDLE, la chaine du certificat n'est PAS verifiee.
    """
    from pyhanko.sign.validation.generic_cms import validate_tst_signed_data
    from pyhanko_certvalidator import ValidationContext

    alloue = _temps_alloue()
    if alloue <= 0:
        raise EchecHorodatage(MOTIF_DELAI)
    echeance = time.monotonic() + alloue
    try:
        async with asyncio.timeout(alloue):
            ancres = await asyncio.get_running_loop().run_in_executor(_POOL_ANCRES, _ancres_de_confiance)   # fichier et verrou
            signed_data = jeton["content"]
            encapsule = signed_data["encap_content_info"]
            if jeton["content_type"].native != "signed_data" or encapsule["content_type"].native != "tst_info" \
                    or len(signed_data["signer_infos"]) != 1:
                raise EchecHorodatage(MOTIF_JETON_INVALIDE)
            _verifier_tst_info(_tst_info_strict(encapsule["content"]), message_digest, md_algorithm, nonce)
            contexte = ValidationContext(trust_roots=ancres, allow_fetching=False, revocation_mode="soft-fail") if ancres else None
            statut = await validate_tst_signed_data(signed_data, contexte, lambda _algorithme: message_digest)
            certificat = statut["signing_cert"]
            usage_horodatage = ("time_stamping" in (certificat.extended_key_usage_value.native or [])
                                and "extended_key_usage" in certificat.critical_extensions)
            if not (statut["intact"] and statut["valid"] and usage_horodatage) or (ancres and statut["trust_problem_indic"] is not None):
                raise EchecHorodatage(MOTIF_JETON_INVALIDE)
            _verifier_identifiant_certificat(signed_data["signer_infos"][0], certificat)
        if time.monotonic() > echeance:     # un calcul sans point d'attente n'est pas interrompu par l'echeance : controle final
            raise EchecHorodatage(MOTIF_DELAI)
    except EchecHorodatage:
        raise
    except TimeoutError:
        raise EchecHorodatage(MOTIF_DELAI) from None
    except Exception as exc:  # noqa: BLE001  (jeton mal forme, signature illisible, certificat absent : meme refus, sans detail)
        log.debug("Jeton d'horodatage refuse : %s : %s", type(exc).__name__, exc)
        raise EchecHorodatage(MOTIF_JETON_INVALIDE) from exc


# --- Etat en memoire, repli et concurrence ---

_verrou = threading.Lock()
_derniere_tentative: datetime | None = None
_derniere_reussie: bool | None = None
_dernier_motif: str | None = None
_sans_horodatage = 0
_pause_jusqua = 0.0
_generation = 0            # augmente a chaque echec : un succes parti avant ne dit plus rien de l'etat actuel
_en_cours = 0
_dernier_essai: float | None = None
_essai_en_cours = False
_autorite: AutoriteTemps | None = None


@dataclass
class Tentative:
    """Un scellement qui sollicite l'autorite : a terminer (ou abandonner) exactement une fois."""
    autorite: AutoriteTemps
    generation: int
    terminee: bool = False


def reinitialiser() -> None:
    """Remet l'etat a zero (tests, ou changement d'adresse)."""
    global _derniere_tentative, _derniere_reussie, _dernier_motif, _sans_horodatage, _pause_jusqua, _autorite
    global _generation, _en_cours, _dernier_essai, _essai_en_cours, _cache_ancres
    _cache_ancres = None
    with _verrou:
        _derniere_tentative = _derniere_reussie = _dernier_motif = _autorite = _dernier_essai = None
        _sans_horodatage, _pause_jusqua, _generation, _en_cours, _essai_en_cours = 0, 0.0, 0, 0, False


def _maintenant() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _noter_sous_verrou(reussie: bool, motif: str | None) -> None:
    global _derniere_tentative, _derniere_reussie, _dernier_motif, _pause_jusqua, _generation
    _derniere_tentative, _derniere_reussie, _dernier_motif = _maintenant(), reussie, motif
    if reussie:
        _pause_jusqua = 0.0
    else:
        _generation += 1
        _pause_jusqua = time.monotonic() + PAUSE_APRES_ECHEC_SEC


def _signaler_echec(motif: str | None) -> None:
    log.warning("Horodatage RFC 3161 : %s (PDF scelles sans horodatage pendant %d s)", motif, PAUSE_APRES_ECHEC_SEC)


def etat(url: str | None) -> dict:
    """Etat pour l'ecran et /v1 : desactive, invalide (adresse), non_verifie, ok ou repli. Jamais l'adresse de l'autorite."""
    sortie = {"statut": "desactive", "derniere_tentative": None, "motif": None, "scelles_sans_horodatage": 0}
    with _verrou:
        sortie["scelles_sans_horodatage"] = _sans_horodatage
        if not (url or "").strip():
            return sortie
        invalide = probleme_url(url)
        if invalide:
            return {**sortie, "statut": "invalide", "motif": invalide}
        if _derniere_reussie is None:
            return {**sortie, "statut": "non_verifie"}
        tentative = _derniere_tentative.isoformat() if _derniere_tentative else None
        if _derniere_reussie:
            return {**sortie, "statut": "ok", "derniere_tentative": tentative}
        return {**sortie, "statut": "repli", "derniere_tentative": tentative, "motif": _dernier_motif}


def demarrer_tentative(url: str | None) -> Tentative | None:
    """Tentative d'horodatage pour ce scellement, ou None (le PDF sera scelle sans, et compte comme tel) : desactive, adresse
    invalide, pause apres un echec, ou etat de l'autorite inconnu / en repli avec une autre tentative deja en cours."""
    global _autorite, _en_cours, _sans_horodatage
    if not (url or "").strip():
        return None
    with _verrou:
        if (probleme_url(url) or time.monotonic() < _pause_jusqua or (_derniere_reussie is not True and _en_cours > 0)):
            _sans_horodatage += 1
            return None
        if _autorite is None or _autorite.url != url:
            _autorite = AutoriteTemps(url)
        _en_cours += 1
        return Tentative(_autorite, _generation)


def terminer_tentative(tentative: Tentative, reussie: bool, exc: BaseException | None = None) -> None:
    """Fin d'une tentative. Echec : pause, motif, PDF compte sans horodatage. Succes : n'efface ni la pause ni le repli posés par un
    echec survenu depuis le depart de cette tentative."""
    global _en_cours, _sans_horodatage
    motif = None
    with _verrou:
        if tentative.terminee:
            return
        tentative.terminee = True
        _en_cours = max(0, _en_cours - 1)
        if reussie:
            if tentative.generation == _generation:
                _noter_sous_verrou(True, None)
            return
        motif = _motif_de(exc)
        _noter_sous_verrou(False, motif)
        _sans_horodatage += 1
    _signaler_echec(motif)


def abandonner_tentative(tentative: Tentative) -> None:
    """Libere la place d'une tentative interrompue par une erreur etrangere a l'autorite (aucun effet sur l'etat)."""
    global _en_cours
    with _verrou:
        if not tentative.terminee:
            tentative.terminee = True
            _en_cours = max(0, _en_cours - 1)


def essayer(url: str) -> dict:
    """Essai a la demande de l'informatique : une empreinte ALEATOIRE (aucun document) est horodatee ; l'etat est mis a jour.

    Un essai a la fois et un tous les ESSAI_INTERVALLE_SEC (quota commun a l'ecran et a /v1) : EssaiTropRapproche sinon. Il ignore
    la pause des scellements, et un essai reussi la leve (decision explicite de l'informatique), sauf si un echec est survenu
    depuis son depart (meme regle que pour un scellement).
    """
    global _dernier_essai, _essai_en_cours
    motif = probleme_url(url)
    if motif:
        with _verrou:
            _noter_sous_verrou(False, motif)
        return etat(url)
    with _verrou:
        maintenant = time.monotonic()
        if _essai_en_cours or (_dernier_essai and maintenant - _dernier_essai < ESSAI_INTERVALLE_SEC):
            raise EssaiTropRapproche()
        _essai_en_cours, _dernier_essai = True, maintenant
        generation = _generation
    try:
        with budget():
            asyncio.run(AutoriteTemps(url).async_timestamp(hashlib.sha256(os.urandom(32)).digest(), "sha256"))
    except Exception as exc:  # noqa: BLE001  (toute cause est ramenee a un motif court ; l'exception brute n'est jamais exposee)
        motif = _motif_de(exc)
        with _verrou:
            _noter_sous_verrou(False, motif)
        _signaler_echec(motif)
    else:
        with _verrou:
            if generation == _generation:       # un echec survenu depuis le depart de cet essai garde sa pause
                _noter_sous_verrou(True, None)
    finally:
        with _verrou:
            _essai_en_cours = False
    return etat(url)
