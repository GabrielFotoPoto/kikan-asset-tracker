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
  ou d'une URL https sur un hote autorise a la saisie (l'hote regle, par
  defaut cert.cyber.gouv.fr, ainsi que les hotes connus cert.cyber.gouv.fr et
  www.cert.ssi.gouv.fr), sans port, sans identifiants, sans traversee de chemin
  ni texte autour.
- L'URL interrogee est toujours construite par Kikan sur l'hote regle valide
  (https://<hote>/avis/<ref>/json/ ou /alerte/<ref>/json/), jamais reprise de
  la saisie. L'hote est valide strictement (nom de domaine public RFC, ni IP,
  ni port, ni chemin, ni identifiant, ni nom local/interne).
- Appel sortant protege via netguard (epinglage DNS, refus des adresses privees
  et reservees), TLS verifie, sans proxy (trust_env=False), sans redirection
  (allow_redirects=False), User-Agent generique ("Kikan"), delai global unique
  et limite de taille appliquee pendant la lecture par morceaux. Seul un corps
  non encode est lu, pour que la limite porte sur les octets reellement traites.
- Normalisation en structure typee de texte simple, listes et longueurs bornees ;
  le champ HTML/Markdown `content` n'est jamais renvoye ; attention : `summary`
  peut contenir du HTML ou du Markdown et doit etre affiche en texte brut.
  Un lien non https ou depassant 2 048 caracteres est conserve en texte simple
  et marque non cliquable (jamais tronque et cliquable).
- Journalisation minimale : uniquement la reference normalisee et le code
  d'erreur type, sans corps de reponse ni detail interne.
"""
import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import ipaddress
import json
import logging
import re
import socket
import urllib.parse

import aiohttp
from aiohttp.abc import AbstractResolver

from . import netguard

log = logging.getLogger("kikan.certfr")

HOTE_CERTFR = "cert.cyber.gouv.fr"
HOTES_SAISIE_CERTFR = frozenset({"cert.cyber.gouv.fr", "www.cert.ssi.gouv.fr"})
USER_AGENT = "Kikan"
TIMEOUT_SEC = 10.0
REPONSE_MAX_OCTETS = 512 * 1024  # 512 Ko : largement au-dessus d'un avis JSON standard
MAX_PROFONDEUR_JSON = 32

# Bornes de taille sur les champs normalises
MAX_SAISIE = 512
MAX_TITRE = 300
MAX_RESUME = 4000
MAX_ELEMENT_TEXTE = 500
MAX_URL = 2048
MAX_DATE = 64
MAX_CVES = 2000
MAX_PRODUITS = 200
MAX_RISQUES = 50
MAX_LIENS = 100
MAX_AVIS_EDITEURS = 100
MAX_REVISIONS = 50

# Codes d'erreur types (sans detail interne)
CODE_REFERENCE_INVALIDE = "reference_invalide"
CODE_HOTE_INVALIDE = "hote_invalide"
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

_TLDS_LOCAUX = frozenset(
    {
        "localhost",
        "local",
        "internal",
        "localdomain",
        "lan",
        "arpa",
        "corp",
        "home",
        "intranet",
        "interne",
        "private",
        "test",
        "onion",
    }
)
_RE_LABEL_HOTE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_RE_TLD_PUBLIC = re.compile(r"(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59}[a-z0-9])", re.ASCII)
_RE_REFERENCE = re.compile(r"CERTFR-([0-9]{4})-(AVI|ALE)-([0-9]{3,6})", re.IGNORECASE | re.ASCII)
_RE_CHEMIN_URL = re.compile(
    r"/(avis|alerte)/(CERTFR-[0-9]{4}-(AVI|ALE)-[0-9]{3,6})(?:/json)?/?",
    re.IGNORECASE | re.ASCII,
)
_RE_DATE_ISO = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?",
    re.ASCII,
)
_DT_MIN_UTC = datetime.min.replace(tzinfo=timezone.utc)
_TYPE_PAR_CODE = {"AVI": "avis", "ALE": "alerte"}
CHAMPS_COMPARES = (
    "titre",
    "resume",
    "date_publication",
    "date_revision",
    "date_cloture",
    "cves",
    "produits",
    "risques",
    "liens",
    "avis_editeurs",
    "revisions",
    "champs_manquants",
)
CHAMPS_TOTAUX = ("cves_total", "produits_total")


class ErreurCertFr(Exception):
    """Erreur typee du client CERT-FR, sans detail interne."""

    code: str = CODE_INJOIGNABLE
    message_defaut: str = "Erreur lors de la consultation du CERT-FR"

    def __init__(self, message: str | None = None):
        super().__init__(message or self.message_defaut)


class ReferenceCertFrInvalideError(ErreurCertFr):
    code = CODE_REFERENCE_INVALIDE
    message_defaut = "Reference ou lien CERT-FR invalide"


class HoteCertFrInvalideError(ErreurCertFr):
    code = CODE_HOTE_INVALIDE
    message_defaut = "Nom d'hote CERT-FR invalide"


class RedirectionCertFrError(ErreurCertFr):
    code = CODE_REDIRECTION
    message_defaut = "Redirection refusee lors de la consultation du CERT-FR"

    def __init__(self, message: str | None = None, *, autre_hote: bool = False):
        super().__init__(message)
        self.autre_hote = autre_hote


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
class AvisEditeurCertFr:
    titre: str
    url: str
    date_publication: str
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
    date_cloture: str | None
    cves: tuple[str, ...]
    produits: tuple[str, ...]
    risques: tuple[str, ...]
    liens: tuple[LienCertFr, ...]
    avis_editeurs: tuple[AvisEditeurCertFr, ...]
    revisions: tuple[RevisionCertFr, ...]
    champs_manquants: tuple[str, ...]
    cves_total: int | None = None
    produits_total: int | None = None


def valider_hote_certfr(hote: str) -> str:
    """Valide strictement un nom de domaine public CERT-FR (RFC, ni IP, ni port, ni chemin, ni local)."""
    if not isinstance(hote, str) or not hote or len(hote) > 253 or not hote.isascii():
        raise HoteCertFrInvalideError()
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in hote):
        raise HoteCertFrInvalideError()
    normalise = hote.lower()
    if any(ch in normalise for ch in ":/?#\\@%[]"):
        raise HoteCertFrInvalideError()
    try:
        ipaddress.ip_address(normalise)
    except ValueError:
        pass
    else:
        raise HoteCertFrInvalideError()
    labels = normalise.split(".")
    if len(labels) < 2 or any(not _RE_LABEL_HOTE.fullmatch(label) for label in labels):
        raise HoteCertFrInvalideError()
    tld = labels[-1]
    if tld in _TLDS_LOCAUX or not _RE_TLD_PUBLIC.fullmatch(tld):
        raise HoteCertFrInvalideError()
    return normalise


def construire_url_page(ref: ReferenceCertFr, hote: str = HOTE_CERTFR) -> str:
    """Construit l'URL de page publique sur l'hote regle valide."""
    hote_valide = valider_hote_certfr(hote)
    if ref.type_doc not in ("avis", "alerte") or not _RE_REFERENCE.fullmatch(ref.reference):
        raise ReferenceCertFrInvalideError()
    return f"https://{hote_valide}/{ref.type_doc}/{ref.reference}/"


def construire_url_json(ref: ReferenceCertFr, hote: str = HOTE_CERTFR) -> str:
    """Construit l'URL JSON sur l'hote regle valide, sans jamais reprendre la saisie utilisateur."""
    hote_valide = valider_hote_certfr(hote)
    if ref.type_doc not in ("avis", "alerte") or not _RE_REFERENCE.fullmatch(ref.reference):
        raise ReferenceCertFrInvalideError()
    return f"https://{hote_valide}/{ref.type_doc}/{ref.reference}/json/"


def _url_transport(ref: ReferenceCertFr, hote: str = HOTE_CERTFR) -> str:
    """Point d'indirection interne pour les tests locaux ; en production, toujours construire_url_json."""
    return construire_url_json(ref, hote=hote)


def analyser_reference(saisie: str, *, hote: str = HOTE_CERTFR) -> ReferenceCertFr:
    """Analyse et normalise une reference CERT-FR ou une URL https sur l'hote regle ou un hote connu."""
    hote_valide = valider_hote_certfr(hote)
    if not isinstance(saisie, str):
        raise ReferenceCertFrInvalideError()
    propre = saisie.strip()
    if not propre or len(propre) > MAX_SAISIE:
        raise ReferenceCertFrInvalideError()
    # Aucun caractere de controle ni espace interne autorise
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in propre):
        raise ReferenceCertFrInvalideError()

    if "://" in propre or "/" in propre:
        return _analyser_url(propre, HOTES_SAISIE_CERTFR | {hote_valide})

    m = _RE_REFERENCE.fullmatch(propre)
    if not m:
        raise ReferenceCertFrInvalideError()
    code_type = m.group(2).upper()
    return ReferenceCertFr(reference=propre.upper(), type_doc=_TYPE_PAR_CODE[code_type])


def _analyser_url(brut: str, hotes_autorises: frozenset[str]) -> ReferenceCertFr:
    try:
        parsed = urllib.parse.urlsplit(brut)
    except ValueError:
        raise ReferenceCertFrInvalideError() from None

    if parsed.scheme.lower() != "https":
        raise ReferenceCertFrInvalideError()
    # Refus strict des identifiants, ports explicites et hotes differents
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ReferenceCertFrInvalideError()
    if ":" in parsed.netloc or parsed.netloc.lower() not in hotes_autorises:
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


def _est_encode(valeurs: list[str]) -> bool:
    return any(partie.strip().lower() not in ("", "identity") for valeur in valeurs for partie in valeur.split(","))


def _vise_un_autre_hote(location: str | None, hote: str) -> bool:
    """La cible n'est jamais suivie : seul son nom d'hote est compare, pour signaler une adresse qui a change."""
    try:
        cible = urllib.parse.urlsplit(location or "").hostname
    except ValueError:
        return False
    return bool(cible) and cible != hote


async def telecharger_octets(
    url: str,
    *,
    accept: str,
    est_type_valide: Callable[[str | None], bool],
    erreur_type: type[ErreurCertFr] = TypeReponseCertFrError,
    timeout_sec: float = TIMEOUT_SEC,
    max_octets: int = REPONSE_MAX_OCTETS,
) -> bytes:
    """Telecharge un corps borne avec garde netguard, TLS verifie, sans redirection ni proxy."""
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
            headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Encoding": "identity"}
            async with (
                aiohttp.ClientSession(connector=connecteur, trust_env=False, auto_decompress=False) as session,
                session.get(
                    url,
                    headers=headers,
                    allow_redirects=False,
                    timeout=aiohttp.ClientTimeout(total=timeout_sec),
                ) as reponse,
            ):
                if 300 <= reponse.status < 400:
                    raise RedirectionCertFrError(autre_hote=_vise_un_autre_hote(reponse.headers.get("Location"), hote))
                if reponse.status in (404, 410):
                    raise AvisIntrouvableCertFrError()
                if reponse.status != 200:
                    raise ErreurHttpCertFrError()
                encodages = reponse.headers.getall("Content-Encoding", [])
                if _est_encode(encodages) or not est_type_valide(reponse.headers.get("Content-Type")):
                    raise erreur_type()
                if (annonce := reponse.content_length) is not None and annonce > max_octets:
                    raise ReponseTropVolumineuseCertFrError()

                donnees = bytearray()
                async for morceau in reponse.content.iter_chunked(8192):
                    donnees += morceau
                    if len(donnees) > max_octets:
                        raise ReponseTropVolumineuseCertFrError()
                return bytes(donnees)
    except ErreurCertFr:
        raise
    except TimeoutError:
        raise DelaiCertFrError() from None
    except (aiohttp.ClientError, OSError) as exc:
        if _refusee_par_netguard(exc):
            raise AdresseRefuseeCertFrError() from None
        raise CertFrInjoignableError() from None


async def _telecharger_json(
    url: str,
    *,
    timeout_sec: float = TIMEOUT_SEC,
    max_octets: int = REPONSE_MAX_OCTETS,
) -> dict:
    """Telecharge et decode un objet JSON avec garde netguard, TLS verifie, sans redirection ni proxy."""
    donnees = await telecharger_octets(
        url,
        accept="application/json",
        est_type_valide=_est_content_type_json,
        erreur_type=TypeReponseCertFrError,
        timeout_sec=timeout_sec,
        max_octets=max_octets,
    )
    try:
        brut = json.loads(donnees.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
        raise JsonInvalideCertFrError() from None
    if not isinstance(brut, dict) or not _profondeur_json_ok(brut):
        raise JsonInvalideCertFrError()
    return brut


def _profondeur_json_ok(racine: object, limite: int = MAX_PROFONDEUR_JSON) -> bool:
    """Verifie iterativement que la profondeur d'imbrication JSON ne depasse pas limite."""
    pile: list[tuple[object, int]] = [(racine, 0)]
    while pile:
        noeud, prof = pile.pop()
        if prof > limite:
            return False
        if isinstance(noeud, dict):
            pile.extend((v, prof + 1) for v in noeud.values())
        elif isinstance(noeud, list):
            pile.extend((v, prof + 1) for v in noeud)
    return True


def _caractere_texte_autorise(ch: str) -> bool:
    if ch in ("\n", "\t"):
        return True
    code = ord(ch)
    if code < 32 or code == 127:
        return False
    if 0x80 <= code <= 0x9F:  # controles C1
        return False
    if 0xD800 <= code <= 0xDFFF:  # surrogates isoles
        return False
    if code in (0x061C, 0x200E, 0x200F):  # marques de sens d'ecriture ALM, LRM, RLM
        return False
    if 0x202A <= code <= 0x202E or 0x2066 <= code <= 0x2069:  # inversion de sens bidi
        return False
    return True


def _nettoyer_texte(valeur: str, limite: int) -> str:
    normalise = valeur.replace("\r\n", "\n").replace("\r", "\n")
    propre = "".join(ch for ch in normalise if _caractere_texte_autorise(ch))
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


def _extraire_cves(brut: dict, manquants: list[str]) -> tuple[tuple[str, ...], int]:
    valeur = brut.get("cves")
    if not isinstance(valeur, list):
        manquants.append("cves")
        return (), 0
    resultat: list[str] = []
    vus: set[str] = set()
    for element in valeur:
        nom = element.get("name") if isinstance(element, dict) else element
        if isinstance(nom, str):
            propre = _nettoyer_texte(nom, 64)
            if propre and propre not in vus:
                vus.add(propre)
                if len(resultat) < MAX_CVES:
                    resultat.append(propre)
    return tuple(resultat), len(vus)


def _extraire_produits(brut: dict, manquants: list[str]) -> tuple[tuple[str, ...], int]:
    valeur = brut.get("affected_systems")
    if not isinstance(valeur, list):
        manquants.append("produits")
        return (), 0
    resultat: list[str] = []
    vus: set[str] = set()
    for element in valeur:
        desc = element.get("description") if isinstance(element, dict) else element
        if isinstance(desc, str):
            propre = _nettoyer_texte(desc, MAX_ELEMENT_TEXTE)
            if propre and propre not in vus:
                vus.add(propre)
                if len(resultat) < MAX_PRODUITS:
                    resultat.append(propre)
    return tuple(resultat), len(vus)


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


def _nettoyer_url_et_cliquable(raw_url: str) -> tuple[str, bool]:
    """Nettoie une URL et refuse de rendre cliquable un lien tronque ou non https."""
    url_brute = _nettoyer_texte(raw_url, MAX_URL + 1)
    if not url_brute:
        return "", False
    trop_long = len(url_brute) > MAX_URL
    url = url_brute[:MAX_URL]
    return url, (not trop_long) and _url_https_sure(url)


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
        url, cliquable = _nettoyer_url_et_cliquable(raw_url)
        if not url:
            continue
        titre = _nettoyer_texte(raw_titre, MAX_TITRE) if isinstance(raw_titre, str) else ""
        resultat.append(LienCertFr(titre=titre, url=url, cliquable=cliquable))
    return tuple(resultat)


def _extraire_avis_editeurs(brut: dict, manquants: list[str]) -> tuple[AvisEditeurCertFr, ...]:
    valeur = brut.get("vendor_advisories")
    if not isinstance(valeur, list):
        manquants.append("avis_editeurs")
        return ()
    resultat: list[AvisEditeurCertFr] = []
    for element in valeur:
        if len(resultat) >= MAX_AVIS_EDITEURS:
            break
        if not isinstance(element, dict):
            continue
        raw_url = element.get("url")
        raw_titre = element.get("title")
        raw_date = element.get("published_at")
        url, cliquable = _nettoyer_url_et_cliquable(raw_url) if isinstance(raw_url, str) else ("", False)
        titre = _nettoyer_texte(raw_titre, MAX_TITRE) if isinstance(raw_titre, str) else ""
        date_pub = _nettoyer_texte(raw_date, MAX_DATE) if isinstance(raw_date, str) else ""
        if url or titre:
            resultat.append(
                AvisEditeurCertFr(titre=titre, url=url, date_publication=date_pub, cliquable=cliquable)
            )
    return tuple(resultat)


def _valider_date_iso(valeur: object) -> tuple[str, datetime | None]:
    if not isinstance(valeur, str):
        return "", None
    propre = _nettoyer_texte(valeur, MAX_DATE)
    if not propre or not _RE_DATE_ISO.fullmatch(propre):
        return "", None
    try:
        dt = datetime.fromisoformat(propre)
        dt_utc = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return "", None
    return propre, dt_utc


def _extraire_revisions_et_dates(
    brut: dict,
    manquants: list[str],
) -> tuple[str, str, tuple[RevisionCertFr, ...]]:
    valeur = brut.get("revisions")
    if not isinstance(valeur, list):
        manquants.append("date_publication")
        manquants.append("date_revision")
        manquants.append("revisions")
        return "", "", ()

    entrees: list[tuple[datetime | None, int, RevisionCertFr]] = []
    valides: list[tuple[datetime, int, str]] = []
    for idx, element in enumerate(valeur):
        if not isinstance(element, dict):
            continue
        date_iso, dt_utc = _valider_date_iso(element.get("revision_date"))
        raw_desc = element.get("description")
        desc = _nettoyer_texte(raw_desc, MAX_ELEMENT_TEXTE) if isinstance(raw_desc, str) else ""
        if dt_utc is not None:
            valides.append((dt_utc, idx, date_iso))
        if date_iso or desc:
            entrees.append((dt_utc, idx, RevisionCertFr(date=date_iso, description=desc)))

    if valides:
        date_publication = min(valides, key=lambda item: (item[0], item[1]))[2]
        date_revision = max(valides, key=lambda item: (item[0], item[1]))[2]
    else:
        date_publication = ""
        date_revision = ""
        manquants.append("date_publication")
        manquants.append("date_revision")

    # Conserver les MAX_REVISIONS les plus recentes dans l'ordre chronologique
    entrees.sort(key=lambda item: (item[0] is not None, item[0] or _DT_MIN_UTC, item[1]))
    recentes = tuple(item[2] for item in entrees[-MAX_REVISIONS:])
    return date_publication, date_revision, recentes


def _extraire_date_cloture(brut: dict, manquants: list[str]) -> str | None:
    raw = brut.get("closed_at")
    if raw is None:
        return None
    date_iso, dt_utc = _valider_date_iso(raw)
    if dt_utc is None:
        manquants.append("date_cloture")
        return None
    return date_iso


def normaliser_avis(brut: dict, ref: ReferenceCertFr, *, hote: str = HOTE_CERTFR) -> AvisCertFr:
    """Normalise un objet JSON CERT-FR en structure typee de texte simple, sans `content`."""
    hote_valide = valider_hote_certfr(hote)
    if not isinstance(brut, dict):
        raise JsonInvalideCertFrError()
    ref_recue = brut.get("reference")
    if not isinstance(ref_recue, str) or ref_recue.strip().upper() != ref.reference:
        raise ReferenceIncoherenteCertFrError()

    manquants: list[str] = []
    titre = _extraire_texte(brut, "title", "titre", MAX_TITRE, manquants)
    resume = _extraire_texte(brut, "summary", "resume", MAX_RESUME, manquants)
    date_publication, date_revision, revisions = _extraire_revisions_et_dates(brut, manquants)
    date_cloture = _extraire_date_cloture(brut, manquants)
    cves, cves_total = _extraire_cves(brut, manquants)
    produits, produits_total = _extraire_produits(brut, manquants)
    risques = _extraire_risques(brut, manquants)
    liens = _extraire_liens(brut, manquants)
    avis_editeurs = _extraire_avis_editeurs(brut, manquants)

    return AvisCertFr(
        reference=ref.reference,
        type_doc=ref.type_doc,
        url_source=construire_url_page(ref, hote=hote_valide),
        titre=titre,
        resume=resume,
        date_publication=date_publication,
        date_revision=date_revision,
        date_cloture=date_cloture,
        cves=cves,
        produits=produits,
        risques=risques,
        liens=liens,
        avis_editeurs=avis_editeurs,
        revisions=revisions,
        champs_manquants=tuple(manquants),
        cves_total=cves_total,
        produits_total=produits_total,
    )


def comparer_avis(ancien: AvisCertFr, nouveau: AvisCertFr) -> list[str]:
    """Compare deux versions d'un avis (fonction pure) et renvoie les noms des champs modifies."""
    return [champ for champ in CHAMPS_COMPARES if getattr(ancien, champ) != getattr(nouveau, champ)]


async def recuperer_avis_async(
    saisie: str,
    *,
    hote: str = HOTE_CERTFR,
    timeout_sec: float = TIMEOUT_SEC,
    max_octets: int = REPONSE_MAX_OCTETS,
) -> AvisCertFr:
    """Analyse la saisie, telecharge l'avis JSON depuis l'hote regle valide et renvoie sa version normalisee."""
    hote_valide = valider_hote_certfr(hote)
    ref = analyser_reference(saisie, hote=hote_valide)
    url = _url_transport(ref, hote=hote_valide)
    try:
        brut = await _telecharger_json(url, timeout_sec=timeout_sec, max_octets=max_octets)
        return normaliser_avis(brut, ref, hote=hote_valide)
    except ErreurCertFr as exc:
        log.warning("CERT-FR %s : %s", ref.reference, exc.code)
        raise


def recuperer_avis(
    saisie: str,
    *,
    hote: str = HOTE_CERTFR,
    timeout_sec: float = TIMEOUT_SEC,
    max_octets: int = REPONSE_MAX_OCTETS,
) -> AvisCertFr:
    """Variante synchrone de recuperer_avis_async."""
    return asyncio.run(
        recuperer_avis_async(saisie, hote=hote, timeout_sec=timeout_sec, max_octets=max_octets)
    )
