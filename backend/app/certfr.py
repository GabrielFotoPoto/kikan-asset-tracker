# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Client isole de lecture des avis et alertes publics du CERT-FR (lot T2).

Garanties de securite et de sobriete :
- Analyse stricte d'une reference (CERTFR-AAAA-AVI-NNN ou CERTFR-AAAA-ALE-NNN)
  ou d'une URL https sur un hote autorise a la saisie (cert.cyber.gouv.fr ou
  l'ancien www.cert.ssi.gouv.fr), sans port, sans identifiants, sans traversee
  de chemin ni texte autour.
- L'URL interrogee est toujours construite par Kikan sur l'hote fixe unique
  (https://cert.cyber.gouv.fr/avis/<ref>/json/ ou /alerte/<ref>/json/),
  jamais reprise de la saisie (l'ancien hote n'est jamais appele).
- Appel sortant protege via netguard (epinglage DNS, refus des adresses privees
  et reservees), TLS verifie, sans proxy (trust_env=False), sans redirection
  (allow_redirects=False), User-Agent generique ("Kikan"), delai global unique
  et limite de taille appliquee pendant la lecture par morceaux.
- Normalisation en structure typee de texte simple, listes et longueurs bornees ;
  le champ HTML/Markdown `content` n'est jamais renvoye ; un lien non https est
  conserve en texte simple et marque non cliquable.
- Journalisation minimale : uniquement la reference normalisee et le code
  d'erreur type, sans corps de reponse ni detail interne.
"""
import asyncio
import json
import logging
import re
import socket
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import aiohttp
from aiohttp.abc import AbstractResolver

from . import netguard

log = logging.getLogger("kikan.certfr")

HOTE_CERTFR = "cert.cyber.gouv.fr"
HOTES_SAISIE_CERTFR = frozenset({"cert.cyber.gouv.fr", "www.cert.ssi.gouv.fr"})
USER_AGENT = "Kikan"
TIMEOUT_SEC = 10.0
REPONSE_MAX_OCTETS = 512 * 1024  # 512 Ko : largement au-dessus d'un avis JSON standard

# Bornes de taille sur les champs normalises
MAX_SAISIE = 512
MAX_TITRE = 300
MAX_RESUME = 4000
MAX_ELEMENT_TEXTE = 500
MAX_URL = 2048
MAX_DATE = 64
MAX_CVES = 200
MAX_PRODUITS = 200
MAX_RISQUES = 50
MAX_LIENS = 100
MAX_REVISIONS = 50

# Codes d'erreur types (sans detail interne)
CODE_REFERENCE_INVALIDE = "reference_invalide"
CODE_REDIRECTION = "redirection"
CODE_DELAI_DEPASSE = "delai_depasse"
CODE_TROP_VOLUMINEUX = "trop_volumineux"
CODE_TYPE_NON_JSON = "type_non_json"
CODE_JSON_INVALIDE = "json_invalide"
CODE_INTROUVABLE = "introuvable"
CODE_ERREUR_HTTP = "erreur_http"
CODE_INJOIGNABLE = "injoignable"
CODE_ADRESSE_REFUSEE = "adresse_refusee"
CODE_REFERENCE_INCOHERENTE = "reference_incoherente"

# Toujours False en production (hote public externe uniquement). Modifie uniquement dans les tests locaux.
_RESEAU_PRIVE_AUTORISE = False

# Pool DNS dedie pour que asyncio.timeout puisse interrompre l'attente meme si getaddrinfo bloque.
_POOL_DNS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="kikan-certfr-dns")

_RE_REFERENCE = re.compile(r"CERTFR-(\d{4})-(AVI|ALE)-(\d{3,6})", re.IGNORECASE)
_RE_CHEMIN_URL = re.compile(
    r"/(avis|alerte)/(CERTFR-\d{4}-(AVI|ALE)-\d{3,6})(?:/json)?/?",
    re.IGNORECASE,
)
_TYPE_PAR_CODE = {"AVI": "avis", "ALE": "alerte"}
_CHAMPS_COMPARES = (
    "titre",
    "resume",
    "date_publication",
    "date_revision",
    "cves",
    "produits",
    "risques",
    "liens",
    "revisions",
)


class ErreurCertFr(Exception):
    """Erreur typee du client CERT-FR, sans detail interne."""

    code: str = CODE_INJOIGNABLE
    message_defaut: str = "Erreur lors de la consultation du CERT-FR"

    def __init__(self, message: str | None = None):
        super().__init__(message or self.message_defaut)


class ReferenceCertFrInvalideError(ErreurCertFr):
    code = CODE_REFERENCE_INVALIDE
    message_defaut = "Reference ou lien CERT-FR invalide"


class RedirectionCertFrError(ErreurCertFr):
    code = CODE_REDIRECTION
    message_defaut = "Redirection refusee lors de la consultation du CERT-FR"


class DelaiCertFrError(ErreurCertFr):
    code = CODE_DELAI_DEPASSE
    message_defaut = "Delai depasse lors de la consultation du CERT-FR"


class ReponseTropVolumineuseCertFrError(ErreurCertFr):
    code = CODE_TROP_VOLUMINEUX
    message_defaut = "Reponse du CERT-FR trop volumineuse"


class TypeReponseCertFrError(ErreurCertFr):
    code = CODE_TYPE_NON_JSON
    message_defaut = "Type de reponse inattendu du CERT-FR"


class JsonInvalideCertFrError(ErreurCertFr):
    code = CODE_JSON_INVALIDE
    message_defaut = "Reponse JSON invalide du CERT-FR"


class AvisIntrouvableCertFrError(ErreurCertFr):
    code = CODE_INTROUVABLE
    message_defaut = "Avis ou alerte CERT-FR introuvable"


class ErreurHttpCertFrError(ErreurCertFr):
    code = CODE_ERREUR_HTTP
    message_defaut = "Erreur HTTP lors de la consultation du CERT-FR"


class CertFrInjoignableError(ErreurCertFr):
    code = CODE_INJOIGNABLE
    message_defaut = "Service CERT-FR injoignable"


class AdresseRefuseeCertFrError(ErreurCertFr):
    code = CODE_ADRESSE_REFUSEE
    message_defaut = "Adresse reseau refusee par la politique de securite"


class ReferenceIncoherenteCertFrError(ErreurCertFr):
    code = CODE_REFERENCE_INCOHERENTE
    message_defaut = "La reference renvoyee par le CERT-FR ne correspond pas a celle demandee"


class _AdresseRefusee(OSError):
    """Resolution refusee par netguard, distinguee d'une panne reseau."""


@dataclass(frozen=True)
class ReferenceCertFr:
    reference: str
    type_doc: str  # "avis" ou "alerte"

    @property
    def url_page(self) -> str:
        return f"https://{HOTE_CERTFR}/{self.type_doc}/{self.reference}/"

    @property
    def url_json(self) -> str:
        return construire_url_json(self)


@dataclass(frozen=True)
class LienCertFr:
    titre: str
    url: str
    cliquable: bool


@dataclass(frozen=True)
class RevisionCertFr:
    date: str
    description: str


@dataclass(frozen=True)
class AvisCertFr:
    reference: str
    type_doc: str
    url_source: str
    titre: str
    resume: str
    date_publication: str
    date_revision: str
    cves: tuple[str, ...]
    produits: tuple[str, ...]
    risques: tuple[str, ...]
    liens: tuple[LienCertFr, ...]
    revisions: tuple[RevisionCertFr, ...]
    champs_manquants: tuple[str, ...]


def construire_url_json(ref: ReferenceCertFr) -> str:
    """Construit l'URL JSON sur l'hote fixe, sans jamais reprendre la saisie utilisateur."""
    if ref.type_doc not in ("avis", "alerte") or not _RE_REFERENCE.fullmatch(ref.reference):
        raise ReferenceCertFrInvalideError()
    return f"https://{HOTE_CERTFR}/{ref.type_doc}/{ref.reference}/json/"


def _url_transport(ref: ReferenceCertFr) -> str:
    """Point d'indirection interne pour les tests locaux ; en production, toujours construire_url_json."""
    return construire_url_json(ref)


def analyser_reference(saisie: str) -> ReferenceCertFr:
    """Analyse et normalise une reference CERT-FR ou une URL https sur cert.cyber.gouv.fr ou www.cert.ssi.gouv.fr."""
    if not isinstance(saisie, str):
        raise ReferenceCertFrInvalideError()
    propre = saisie.strip()
    if not propre or len(propre) > MAX_SAISIE:
        raise ReferenceCertFrInvalideError()
    # Aucun caractere de controle ni espace interne autorise
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in propre):
        raise ReferenceCertFrInvalideError()

    if "://" in propre or "/" in propre:
        return _analyser_url(propre)

    m = _RE_REFERENCE.fullmatch(propre)
    if not m:
        raise ReferenceCertFrInvalideError()
    code_type = m.group(2).upper()
    return ReferenceCertFr(reference=propre.upper(), type_doc=_TYPE_PAR_CODE[code_type])


def _analyser_url(brut: str) -> ReferenceCertFr:
    try:
        parsed = urllib.parse.urlsplit(brut)
    except ValueError:
        raise ReferenceCertFrInvalideError() from None

    if parsed.scheme.lower() != "https":
        raise ReferenceCertFrInvalideError()
    # Refus strict des identifiants, ports explicites et hotes differents
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ReferenceCertFrInvalideError()
    if ":" in parsed.netloc or parsed.netloc.lower() not in HOTES_SAISIE_CERTFR:
        raise ReferenceCertFrInvalideError()
    if parsed.query or parsed.fragment:
        raise ReferenceCertFrInvalideError()
    if ".." in parsed.path or "\\" in parsed.path or "%" in parsed.path:
        raise ReferenceCertFrInvalideError()

    m = _RE_CHEMIN_URL.fullmatch(parsed.path)
    if not m:
        raise ReferenceCertFrInvalideError()

    segment_type = m.group(1).lower()
    reference = m.group(2).upper()
    code_type = m.group(3).upper()
    type_attendu = _TYPE_PAR_CODE[code_type]
    if segment_type != type_attendu:
        raise ReferenceCertFrInvalideError()
    return ReferenceCertFr(reference=reference, type_doc=type_attendu)


class _ResolveurCertFr(AbstractResolver):
    """Resolveur aiohttp qui passe par netguard : toutes les adresses sont controlees et epinglees."""

    def __init__(self, *, reseau_prive: bool = False):
        self._reseau_prive = reseau_prive

    async def resolve(self, host, port=0, family=socket.AF_INET):
        try:
            cibles = await asyncio.get_running_loop().run_in_executor(
                _POOL_DNS,
                lambda: netguard.resoudre_cible(host, port, reseau_prive=self._reseau_prive),
            )
        except netguard.AdresseInterditeError as exc:
            raise _AdresseRefusee("adresse refusee") from exc
        return [
            {
                "hostname": host,
                "host": sockaddr[0],
                "port": port,
                "family": fam,
                "proto": 0,
                "flags": socket.AI_NUMERICHOST | socket.AI_NUMERICSERV,
            }
            for fam, _, _, sockaddr in cibles
        ]

    async def close(self):
        return None


def _refusee_par_netguard(exc: BaseException | None) -> bool:
    vus = 0
    while exc is not None and vus < 10:
        if isinstance(exc, _AdresseRefusee):
            return True
        exc, vus = exc.__cause__ or getattr(exc, "os_error", None) or exc.__context__, vus + 1
    return False


def _est_content_type_json(valeur: str | None) -> bool:
    if not valeur:
        return False
    media = valeur.split(";", 1)[0].strip().lower()
    return media == "application/json" or (media.startswith("application/") and media.endswith("+json"))


async def _telecharger_json(
    url: str,
    *,
    timeout_sec: float = TIMEOUT_SEC,
    max_octets: int = REPONSE_MAX_OCTETS,
) -> dict:
    """Telecharge et decode un objet JSON avec garde netguard, TLS verifie, sans redirection ni proxy."""
    hote = urllib.parse.urlsplit(url).hostname or ""
    try:
        async with asyncio.timeout(timeout_sec):
            probleme = await asyncio.get_running_loop().run_in_executor(
                _POOL_DNS,
                lambda: netguard.probleme_hote(hote, reseau_prive=_RESEAU_PRIVE_AUTORISE),
            )
            if probleme:
                raise AdresseRefuseeCertFrError()

            connecteur = aiohttp.TCPConnector(
                resolver=_ResolveurCertFr(reseau_prive=_RESEAU_PRIVE_AUTORISE),
                use_dns_cache=False,
                force_close=True,
            )
            headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
            async with (
                aiohttp.ClientSession(connector=connecteur, trust_env=False) as session,
                session.get(
                    url,
                    headers=headers,
                    allow_redirects=False,
                    timeout=aiohttp.ClientTimeout(total=timeout_sec),
                ) as reponse,
            ):
                if 300 <= reponse.status < 400:
                    raise RedirectionCertFrError()
                if reponse.status == 404:
                    raise AvisIntrouvableCertFrError()
                if reponse.status != 200:
                    raise ErreurHttpCertFrError()
                if not _est_content_type_json(reponse.headers.get("Content-Type")):
                    raise TypeReponseCertFrError()
                if (annonce := reponse.content_length) is not None and annonce > max_octets:
                    raise ReponseTropVolumineuseCertFrError()

                donnees = bytearray()
                async for morceau in reponse.content.iter_chunked(8192):
                    donnees += morceau
                    if len(donnees) > max_octets:
                        raise ReponseTropVolumineuseCertFrError()
    except ErreurCertFr:
        raise
    except TimeoutError:
        raise DelaiCertFrError() from None
    except (aiohttp.ClientError, OSError) as exc:
        if _refusee_par_netguard(exc):
            raise AdresseRefuseeCertFrError() from None
        raise CertFrInjoignableError() from None

    try:
        brut = json.loads(donnees.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise JsonInvalideCertFrError() from None
    if not isinstance(brut, dict):
        raise JsonInvalideCertFrError()
    return brut


def _nettoyer_texte(valeur: str, limite: int) -> str:
    normalise = valeur.replace("\r\n", "\n").replace("\r", "\n")
    propre = "".join(ch for ch in normalise if ch in ("\n", "\t") or (ord(ch) >= 32 and ord(ch) != 127))
    return propre.strip()[:limite]


def _extraire_texte(brut: dict, cle: str, nom_champ: str, limite: int, manquants: list[str]) -> str:
    valeur = brut.get(cle)
    if not isinstance(valeur, str):
        manquants.append(nom_champ)
        return ""
    propre = _nettoyer_texte(valeur, limite)
    if not propre:
        manquants.append(nom_champ)
        return ""
    return propre


def _url_https_sure(url: str) -> bool:
    if not url or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in url):
        return False
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        return False
    return True


def _extraire_cves(brut: dict, manquants: list[str]) -> tuple[str, ...]:
    valeur = brut.get("cves")
    if not isinstance(valeur, list):
        manquants.append("cves")
        return ()
    resultat: list[str] = []
    vus: set[str] = set()
    for element in valeur:
        if len(resultat) >= MAX_CVES:
            break
        nom = element.get("name") if isinstance(element, dict) else element
        if isinstance(nom, str):
            propre = _nettoyer_texte(nom, 64)
            if propre and propre not in vus:
                vus.add(propre)
                resultat.append(propre)
    return tuple(resultat)


def _extraire_produits(brut: dict, manquants: list[str]) -> tuple[str, ...]:
    valeur = brut.get("affected_systems")
    if not isinstance(valeur, list):
        manquants.append("produits")
        return ()
    resultat: list[str] = []
    for element in valeur:
        if len(resultat) >= MAX_PRODUITS:
            break
        desc = element.get("description") if isinstance(element, dict) else element
        if isinstance(desc, str):
            propre = _nettoyer_texte(desc, MAX_ELEMENT_TEXTE)
            if propre:
                resultat.append(propre)
    return tuple(resultat)


def _extraire_risques(brut: dict, manquants: list[str]) -> tuple[str, ...]:
    valeur = brut.get("risks")
    if not isinstance(valeur, list):
        manquants.append("risques")
        return ()
    resultat: list[str] = []
    for element in valeur:
        if len(resultat) >= MAX_RISQUES:
            break
        desc = element.get("description") if isinstance(element, dict) else element
        if isinstance(desc, str):
            propre = _nettoyer_texte(desc, MAX_ELEMENT_TEXTE)
            if propre:
                resultat.append(propre)
    return tuple(resultat)


def _extraire_liens(brut: dict, manquants: list[str]) -> tuple[LienCertFr, ...]:
    valeur = brut.get("links")
    if not isinstance(valeur, list):
        manquants.append("liens")
        return ()
    resultat: list[LienCertFr] = []
    for element in valeur:
        if len(resultat) >= MAX_LIENS:
            break
        if isinstance(element, dict):
            raw_url = element.get("url")
            raw_titre = element.get("title")
        elif isinstance(element, str):
            raw_url = element
            raw_titre = ""
        else:
            continue
        if not isinstance(raw_url, str):
            continue
        url = _nettoyer_texte(raw_url, MAX_URL)
        if not url:
            continue
        titre = _nettoyer_texte(raw_titre, MAX_TITRE) if isinstance(raw_titre, str) else ""
        resultat.append(LienCertFr(titre=titre, url=url, cliquable=_url_https_sure(url)))
    return tuple(resultat)


def _extraire_revisions(brut: dict, manquants: list[str]) -> tuple[RevisionCertFr, ...]:
    valeur = brut.get("revisions")
    if not isinstance(valeur, list):
        manquants.append("revisions")
        return ()
    resultat: list[RevisionCertFr] = []
    for element in valeur:
        if len(resultat) >= MAX_REVISIONS:
            break
        if not isinstance(element, dict):
            continue
        raw_date = element.get("revision_date")
        raw_desc = element.get("description")
        date = _nettoyer_texte(raw_date, MAX_DATE) if isinstance(raw_date, str) else ""
        desc = _nettoyer_texte(raw_desc, MAX_ELEMENT_TEXTE) if isinstance(raw_desc, str) else ""
        if date or desc:
            resultat.append(RevisionCertFr(date=date, description=desc))
    return tuple(resultat)


def normaliser_avis(brut: dict, ref: ReferenceCertFr) -> AvisCertFr:
    """Normalise un objet JSON CERT-FR en structure typee de texte simple, sans `content`."""
    if not isinstance(brut, dict):
        raise JsonInvalideCertFrError()
    ref_recue = brut.get("reference")
    if not isinstance(ref_recue, str) or ref_recue.strip().upper() != ref.reference:
        raise ReferenceIncoherenteCertFrError()

    manquants: list[str] = []
    titre = _extraire_texte(brut, "title", "titre", MAX_TITRE, manquants)
    resume = _extraire_texte(brut, "summary", "resume", MAX_RESUME, manquants)
    date_publication = _extraire_texte(brut, "initial_release_date", "date_publication", MAX_DATE, manquants)
    date_revision = _extraire_texte(brut, "last_revision_date", "date_revision", MAX_DATE, manquants)
    cves = _extraire_cves(brut, manquants)
    produits = _extraire_produits(brut, manquants)
    risques = _extraire_risques(brut, manquants)
    liens = _extraire_liens(brut, manquants)
    revisions = _extraire_revisions(brut, manquants)

    return AvisCertFr(
        reference=ref.reference,
        type_doc=ref.type_doc,
        url_source=ref.url_page,
        titre=titre,
        resume=resume,
        date_publication=date_publication,
        date_revision=date_revision,
        cves=cves,
        produits=produits,
        risques=risques,
        liens=liens,
        revisions=revisions,
        champs_manquants=tuple(manquants),
    )


def comparer_avis(ancien: AvisCertFr, nouveau: AvisCertFr) -> list[str]:
    """Compare deux versions d'un avis (fonction pure) et renvoie les noms des champs modifies."""
    return [champ for champ in _CHAMPS_COMPARES if getattr(ancien, champ) != getattr(nouveau, champ)]


async def recuperer_avis_async(
    saisie: str,
    *,
    timeout_sec: float = TIMEOUT_SEC,
    max_octets: int = REPONSE_MAX_OCTETS,
) -> AvisCertFr:
    """Analyse la saisie, telecharge l'avis JSON depuis l'hote fixe et renvoie sa version normalisee."""
    ref = analyser_reference(saisie)
    url = _url_transport(ref)
    try:
        brut = await _telecharger_json(url, timeout_sec=timeout_sec, max_octets=max_octets)
        return normaliser_avis(brut, ref)
    except ErreurCertFr as exc:
        log.warning("CERT-FR %s : %s", ref.reference, exc.code)
        raise


def recuperer_avis(
    saisie: str,
    *,
    timeout_sec: float = TIMEOUT_SEC,
    max_octets: int = REPONSE_MAX_OCTETS,
) -> AvisCertFr:
    """Variante synchrone de recuperer_avis_async."""
    return asyncio.run(recuperer_avis_async(saisie, timeout_sec=timeout_sec, max_octets=max_octets))
