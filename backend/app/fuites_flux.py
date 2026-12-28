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

"""Module isole de lecture du flux RSS public FrenchBreaches et correspondance locale (lot FB.1, T2).

Garanties de securite et de sobriete :
- Reutilise le transport durci de `certfr.telecharger_octets` (netguard avec DNS
  epingle, TLS verifie, sans proxy ni redirection, User-Agent "Kikan", delai 10 s,
  plafond 2 Mo applique pendant la lecture par morceaux, sans modifier le plafond
  de 512 Ko du CERT-FR). Hote et chemin fixes (`https://frenchbreaches.com/feed.xml`).
- Analyse XML sure via `defusedxml` (`forbid_dtd=True`, `forbid_entities=True`,
  `forbid_external=True`), controle strict de la racine `rss`, borne a 100 entrees.
- Sobriete : seuls titre nettoye (300 car. max), niveau (4 valeurs autorisees,
  sinon non confirme), date de publication UTC et lien strict `https://frenchbreaches.com/...`
  (ou `None`) sont conserves. Corps, HTML et images ne sont ni lus ni journalises.
- Correspondance locale par decoupage en jetons alphanumeriques (mots entiers,
  sans casse ni accents, parentheses et mentions `(via X)` comprises), sans aucune
  expression reguliere construite depuis la saisie utilisateur.
"""
import asyncio
from collections.abc import Sequence, Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import unicodedata
import urllib.parse
import xml.etree.ElementTree as stdlib_et

from defusedxml import ElementTree as defused_et
from defusedxml.common import DefusedXmlException

from . import accents, certfr

log = logging.getLogger("kikan.fuites_flux")

HOTE_FRENCHBREACHES = "frenchbreaches.com"
CHEMIN_FLUX = "/feed.xml"
URL_FLUX = f"https://{HOTE_FRENCHBREACHES}{CHEMIN_FLUX}"

TYPES_MIME_FLUX = frozenset({"application/xml", "text/xml", "application/rss+xml"})
ACCEPT_FLUX = "application/rss+xml, application/xml, text/xml"

MAX_OCTETS_FLUX = 2 * 1024 * 1024  # 2 Mo (flux glissant ~100 articles)
MAX_ENTREES_FLUX = 100
MAX_TITRE = 300

NIVEAU_CONFIRME = "confirmed"
NIVEAU_CONFIRME_PRESTATAIRE = "confirmed_provider"
NIVEAU_CREDIBLE = "credible"
NIVEAU_PRESTATAIRE_POTENTIEL = "potential_provider"
NIVEAU_NON_CONFIRME = "non_confirme"

NIVEAUX_AUTORISES = frozenset(
    {
        NIVEAU_CONFIRME,
        NIVEAU_CONFIRME_PRESTATAIRE,
        NIVEAU_CREDIBLE,
        NIVEAU_PRESTATAIRE_POTENTIEL,
    }
)
NIVEAUX_CONFIRMES = frozenset({NIVEAU_CONFIRME, NIVEAU_CONFIRME_PRESTATAIRE})

CODE_FORMAT_INATTENDU = "format_inattendu"


class FormatFluxFuitesError(certfr.ErreurCertFr):
    code = CODE_FORMAT_INATTENDU
    message_defaut = "Format de flux fuites fournisseurs inattendu"


@dataclass(frozen=True)
class EntreeFlux:
    titre: str
    niveau: str
    publie_le: datetime
    lien: str | None

    @property
    def est_confirme(self) -> bool:
        return self.niveau in NIVEAUX_CONFIRMES


@dataclass(frozen=True)
class LectureFlux:
    entrees: tuple[EntreeFlux, ...]
    tronque: bool = False
    flux_plein: bool = False
    ignorees: int = 0


@dataclass(frozen=True)
class FournisseurSuivi:
    id: int | str
    nom: str
    alias: tuple[str, ...] = ()


@dataclass(frozen=True)
class Correspondance:
    fournisseur_id: int | str
    nom_fournisseur: str
    terme_trouve: str


def _url_flux_transport() -> str:
    """Point d'indirection interne pour les tests locaux ; en production, toujours URL_FLUX."""
    return URL_FLUX


def _est_content_type_xml(valeur: str | None) -> bool:
    if not valeur:
        return False
    media = valeur.split(";", 1)[0].strip().lower()
    return media in TYPES_MIME_FLUX


async def telecharger_flux_async(
    *,
    timeout_sec: float = certfr.TIMEOUT_SEC,
    max_octets: int = MAX_OCTETS_FLUX,
) -> bytes:
    """Telecharge les octets du flux RSS public FrenchBreaches avec les gardes de certfr.py."""
    if not (1 <= max_octets <= MAX_OCTETS_FLUX):
        raise ValueError("Plafond d'octets invalide")
    url = _url_flux_transport()
    try:
        return await certfr.telecharger_octets(
            url,
            accept=ACCEPT_FLUX,
            est_type_valide=_est_content_type_xml,
            erreur_type=FormatFluxFuitesError,
            timeout_sec=timeout_sec,
            max_octets=max_octets,
        )
    except certfr.ErreurCertFr as exc:
        log.warning("Fuites fournisseurs : %s", exc.code)
        raise


def telecharger_flux(
    *,
    timeout_sec: float = certfr.TIMEOUT_SEC,
    max_octets: int = MAX_OCTETS_FLUX,
) -> bytes:
    """Variante synchrone de telecharger_flux_async."""
    return asyncio.run(telecharger_flux_async(timeout_sec=timeout_sec, max_octets=max_octets))


def _valider_lien(raw_lien: str | None) -> str | None:
    """N'accepte qu'un lien https strict sur frenchbreaches.com ; sinon None."""
    if not isinstance(raw_lien, str):
        return None
    propre = raw_lien.strip(" \t\r\n")
    if not propre or len(propre) > certfr.MAX_URL:
        return None
    if any(
        ord(ch) < 32
        or ord(ch) == 127
        or ch.isspace()
        or unicodedata.category(ch) in {"Cc", "Cf"}
        for ch in propre
    ):
        return None
    try:
        parsed = urllib.parse.urlsplit(propre)
    except ValueError:
        return None
    if parsed.scheme.lower() != "https":
        return None
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None
    if ":" in parsed.netloc or parsed.netloc.lower() != HOTE_FRENCHBREACHES:
        return None
    if not parsed.path.startswith("/"):
        return None
    chemin = parsed.path
    for _ in range(3):
        if ".." in chemin or "\\" in chemin:
            return None
        suivant = urllib.parse.unquote(chemin)
        if suivant == chemin:
            break
        chemin = suivant
    if ".." in chemin or "\\" in chemin:
        return None
    return propre


def _analyser_pubdate(raw_pubdate: str | None) -> datetime | None:
    if not isinstance(raw_pubdate, str):
        return None
    propre = raw_pubdate.strip()
    if not propre:
        return None
    try:
        dt = parsedate_to_datetime(propre)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def _extraire_niveau(item: stdlib_et.Element) -> str:
    reconnus: set[str] = set()
    for cat in item.findall("category"):
        if isinstance(cat.text, str):
            valeur = cat.text.strip().lower()
            if valeur in NIVEAUX_AUTORISES:
                reconnus.add(valeur)
    if len(reconnus) == 1:
        return next(iter(reconnus))
    return NIVEAU_NON_CONFIRME


def _analyser_item(item: stdlib_et.Element) -> EntreeFlux | None:
    el_titre = item.find("title")
    if el_titre is None:
        return None
    raw_titre = "".join(el_titre.itertext())
    titre = " ".join(certfr._nettoyer_texte(raw_titre, len(raw_titre)).split())[:MAX_TITRE]
    if not titre:
        return None

    publie_le = _analyser_pubdate(item.findtext("pubDate"))
    if publie_le is None:
        return None

    niveau = _extraire_niveau(item)
    lien = _valider_lien(item.findtext("link"))
    return EntreeFlux(titre=titre, niveau=niveau, publie_le=publie_le, lien=lien)


def analyser_flux(octets: bytes | str) -> LectureFlux:
    """Analyse un flux RSS 2.0 FrenchBreaches via defusedxml (DTD et entites refusees, 100 entrees max)."""
    if isinstance(octets, bytes):
        try:
            texte_xml = octets.decode("utf-8")
        except UnicodeDecodeError:
            raise FormatFluxFuitesError() from None
    elif isinstance(octets, str):
        texte_xml = octets
    else:
        raise FormatFluxFuitesError()

    try:
        racine = defused_et.fromstring(
            texte_xml,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except (DefusedXmlException, stdlib_et.ParseError, ValueError):
        raise FormatFluxFuitesError() from None

    if racine.tag != "rss":
        raise FormatFluxFuitesError()
    channel = racine.find("channel")
    if channel is None:
        raise FormatFluxFuitesError()

    items = channel.findall("item")
    flux_plein = len(items) >= MAX_ENTREES_FLUX
    tronque = len(items) > MAX_ENTREES_FLUX

    entrees: list[EntreeFlux] = []
    vus: set[tuple] = set()
    ignorees = 0
    for item in items[:MAX_ENTREES_FLUX]:
        entree = _analyser_item(item)
        if entree is None:
            ignorees += 1
            continue
        cle = ("lien", entree.lien) if entree.lien is not None else ("titre", entree.titre, entree.publie_le)
        if cle in vus:
            continue
        vus.add(cle)
        entrees.append(entree)

    if not entrees:
        raise FormatFluxFuitesError()
    return LectureFlux(
        entrees=tuple(entrees),
        tronque=tronque,
        flux_plein=flux_plein,
        ignorees=ignorees,
    )


def _jetons(texte: str) -> tuple[str, ...]:
    """Decoupe un texte en jetons alphanumeriques sans casse ni accents (zero regex)."""
    sans_cf = "".join(ch for ch in texte if unicodedata.category(ch) != "Cf")
    plie = accents.translitterer(sans_cf).casefold()
    return tuple("".join(ch if ch.isalnum() else " " for ch in plie).split())


def _contient_jetons(cible: tuple[str, ...], motif: tuple[str, ...]) -> bool:
    """Teste la presence d'une sous-sequence contigue de jetons (mots entiers)."""
    taille = len(motif)
    if taille == 0 or taille > len(cible):
        return False
    for idx in range(len(cible) - taille + 1):
        if cible[idx : idx + taille] == motif:
            return True
    return False


def correspondances(titre: str, suivis: Sequence[FournisseurSuivi]) -> list[Correspondance]:
    """Retourne les fournisseurs suivis dont le nom ou un alias apparait en mots entiers dans le titre."""
    jetons_titre = _jetons(titre)
    if not jetons_titre:
        return []

    resultat: list[Correspondance] = []
    for suivi in suivis:
        alias_brut = getattr(suivi, "alias", ()) or ()
        alias = (alias_brut,) if isinstance(alias_brut, str) else tuple(alias_brut)
        candidats = (suivi.nom, *alias)
        for terme in candidats:
            if not isinstance(terme, str):
                continue
            motif = _jetons(terme)
            if _contient_jetons(jetons_titre, motif):
                resultat.append(
                    Correspondance(
                        fournisseur_id=suivi.id,
                        nom_fournisseur=suivi.nom,
                        terme_trouve=terme,
                    )
                )
                break
    return resultat


def _normaliser_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def trou_possible(
    lecture: LectureFlux,
    *,
    dernier_succes: datetime | None,
    liens_precedents: AbstractSet[str] = frozenset(),
) -> bool:
    """Indique si des entrees ont pu etre manquees entre deux lectures (hors premiere lecture)."""
    if dernier_succes is None or not lecture.entrees:
        return False

    dernier_utc = _normaliser_utc(dernier_succes)
    plus_ancienne = min(_normaliser_utc(e.publie_le) for e in lecture.entrees)
    if plus_ancienne > dernier_utc:
        return True

    if lecture.flux_plein or len(lecture.entrees) >= MAX_ENTREES_FLUX:
        liens_courants = {e.lien for e in lecture.entrees if e.lien}
        if not liens_courants:
            return True
        if liens_precedents and liens_courants.isdisjoint(liens_precedents):
            return True

    return False
