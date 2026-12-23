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

"""Module isole de veille automatique des flux RSS du CERT-FR (lot 9a, T2).

Garanties de securite et de sobriete :
- Reutilise le transport protege de `certfr.py` (netguard avec DNS epingle,
  TLS verifie, sans proxy ni redirection, User-Agent "Kikan", delai 10 s,
  limite de taille 512 Ko appliquee pendant la lecture).
- Les flux `/avis/feed/` et `/alerte/feed/` sont lus independamment : un echec
  sur l'un n'empeche pas la lecture de l'autre.
- Analyse XML sure via `defusedxml` (`forbid_dtd=True`, entites et externes
  interdits) et controle strict de la racine `rss`, borne a 100 entrees.
- L'hote des liens du flux est ignore : seule la reference est extraite du
  chemin et l'URL officielle est reconstruite sur l'hote regle. Titre et resume
  sont nettoyes en texte brut borne, sans caracteres bidirectionnels ni controles.
- Journalisation minimale : type de flux et code d'erreur uniquement.
"""
import asyncio
from collections.abc import Sequence, Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime
import logging
import re
import unicodedata
import urllib.parse
import xml.etree.ElementTree as stdlib_et

from defusedxml import ElementTree as defused_et
from defusedxml.common import DefusedXmlException

from . import accents, certfr, docname

log = logging.getLogger("kikan.certfr_veille")

TYPES_FLUX = frozenset({"avis", "alerte"})
TYPES_MIME_FLUX = frozenset({"application/xml", "text/xml", "application/rss+xml"})
ACCEPT_FLUX = "application/rss+xml, application/xml, text/xml"

MAX_ENTREES_FLUX = 100
MAX_TITRE = 300
MAX_RESUME = 500
FENETRE_MAX_JOURS = 30
DUREE_AFFICHAGE_TROU_JOURS = 7
MAX_TROUS_AFFICHES = 5
MAX_TROU_SCAN = 5000
MAX_TROUS_MEMORISES = 500
MOTS_MAX = 50
MOT_LONGUEUR_MIN = 2
MOT_LONGUEUR_MAX = 60
# Apostrophes et signe moins ; les tirets sont reconnus par leur categorie Unicode.
_SEPARATEURS_DE_MOTS = frozenset("'`\u2018\u2019\u02bc\u2032\u2212")

CODE_FORMAT_INATTENDU = "format_inattendu"

# Etats d'un avis propose (table certfr_avis_proposes).
A_VALIDER = "a_valider"
ECARTE = "ecarte"
TICKET_CREE = "ticket_cree"

_CODE_PAR_TYPE = {"avis": "AVI", "alerte": "ALE"}
_CHIFFRES_PAR_TYPE = {"avis": 4, "alerte": 3}   # CERTFR-2026-AVI-0005, CERTFR-2026-ALE-009
_TYPE_PAR_CODE = {"AVI": "avis", "ALE": "alerte"}
_RE_REF_NUM = re.compile(r"CERTFR-([0-9]{4})-(AVI|ALE)-([0-9]{3,6})", re.ASCII)
_RE_CHEMIN_LIEN_FLUX = re.compile(
    r"/(avis|alerte)/(CERTFR-([0-9]{4})-(AVI|ALE)-([0-9]{3,6}))/?",
    re.IGNORECASE | re.ASCII,
)


class FormatFluxCertFrError(certfr.ErreurCertFr):
    code = CODE_FORMAT_INATTENDU
    message_defaut = "Format de flux CERT-FR inattendu"


@dataclass(frozen=True)
class EntreeFluxCertFr:
    reference: str
    type_doc: str
    annee: int
    numero: int
    titre: str
    resume: str
    publie_le: date
    url_source: str
    texte_filtre: str = ""   # titre et resume entiers, pour les produits suivis ; jamais enregistre ni affiche


@dataclass(frozen=True)
class ResultatFluxCertFr:
    type_doc: str
    entrees: tuple[EntreeFluxCertFr, ...]
    code_erreur: str | None = None


@dataclass(frozen=True)
class ResultatLectureFlux:
    avis: ResultatFluxCertFr
    alertes: ResultatFluxCertFr

    @property
    def entrees(self) -> tuple[EntreeFluxCertFr, ...]:
        return _trier_entrees((*self.alertes.entrees, *self.avis.entrees))


@dataclass(frozen=True)
class TrouLectureCertFr:
    reference: str
    type_doc: str
    detecte_le: date


@dataclass(frozen=True)
class EtatTrouTypeCertFr:
    plus_haute_reference: str | None
    trous: tuple[TrouLectureCertFr, ...]
    decompte_incomplet_le: date | None = None

    @property
    def decompte_incomplet(self) -> bool:
        return self.decompte_incomplet_le is not None

    @property
    def nombre_non_lus(self) -> int:
        return len(self.trous)

    @property
    def apercu_references(self) -> tuple[str, ...]:
        return tuple(t.reference for t in self.trous[:MAX_TROUS_AFFICHES])


def _valider_type_doc(type_doc: str) -> str:
    if type_doc not in TYPES_FLUX:
        raise certfr.ReferenceCertFrInvalideError()
    return type_doc


def _est_content_type_xml(valeur: str | None) -> bool:
    if not valeur:
        return False
    media = valeur.split(";", 1)[0].strip().lower()
    return media in TYPES_MIME_FLUX


def construire_url_flux(type_doc: str, hote: str = certfr.HOTE_CERTFR) -> str:
    """Construit l'URL de flux RSS avec barre finale obligatoire sur l'hote regle valide."""
    type_valide = _valider_type_doc(type_doc)
    hote_valide = certfr.valider_hote_certfr(hote)
    return f"https://{hote_valide}/{type_valide}/feed/"


def _url_flux_transport(type_doc: str, hote: str = certfr.HOTE_CERTFR) -> str:
    """Point d'indirection interne pour les tests locaux ; en production, construire_url_flux."""
    return construire_url_flux(type_doc, hote=hote)


def analyser_numero_reference(reference: str) -> tuple[str, int, int]:
    """Extrait (type_doc, annee, numero) depuis une reference CERT-FR normalisee."""
    if not isinstance(reference, str):
        raise certfr.ReferenceCertFrInvalideError()
    m = _RE_REF_NUM.fullmatch(reference.strip().upper())
    if not m:
        raise certfr.ReferenceCertFrInvalideError()
    return _TYPE_PAR_CODE[m.group(2)], int(m.group(1)), int(m.group(3))


def formater_reference(type_doc: str, annee: int, numero: int) -> str:
    """Recompose une reference CERT-FR canonique."""
    type_valide = _valider_type_doc(type_doc)
    return f"CERTFR-{annee:04d}-{_CODE_PAR_TYPE[type_valide]}-{numero:0{_CHIFFRES_PAR_TYPE[type_valide]}d}"


def _trier_entrees(entrees: Sequence[EntreeFluxCertFr]) -> tuple[EntreeFluxCertFr, ...]:
    """Place les alertes d'abord, puis les entrees les plus recentes."""
    return tuple(
        sorted(
            entrees,
            key=lambda e: (0 if e.type_doc == "alerte" else 1, -e.publie_le.toordinal(), -e.annee, -e.numero),
        )
    )


def _extraire_reference_lien(
    raw_lien: str | None,
    *,
    type_attendu: str | None,
) -> tuple[certfr.ReferenceCertFr, int, int] | None:
    if not isinstance(raw_lien, str):
        return None
    propre = raw_lien.strip()
    if not propre or len(propre) > certfr.MAX_URL:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in propre):
        return None
    try:
        parsed = urllib.parse.urlsplit(propre)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    if parsed.query or parsed.fragment:
        return None
    if ".." in parsed.path or "\\" in parsed.path or "%" in parsed.path:
        return None

    m = _RE_CHEMIN_LIEN_FLUX.fullmatch(parsed.path)
    if not m:
        return None
    segment_type = m.group(1).lower()
    reference = m.group(2).upper()
    annee = int(m.group(3))
    code_type = m.group(4).upper()
    numero = int(m.group(5))
    type_doc = _TYPE_PAR_CODE[code_type]
    if segment_type != type_doc:
        return None
    if type_attendu is not None and type_doc != type_attendu:
        return None
    return certfr.ReferenceCertFr(reference=reference, type_doc=type_doc), annee, numero


def _analyser_pubdate(raw_pubdate: str | None) -> date | None:
    if not isinstance(raw_pubdate, str):
        return None
    propre = raw_pubdate.strip()
    if not propre:
        return None
    try:
        dt = parsedate_to_datetime(propre)
        dt_utc = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        return docname.jour_local(dt_utc.replace(tzinfo=None))
    except (ValueError, TypeError, OverflowError):
        return None


def _analyser_item(
    item: stdlib_et.Element,
    *,
    type_attendu: str | None,
    hote_valide: str,
) -> EntreeFluxCertFr | None:
    extrait = _extraire_reference_lien(item.findtext("link"), type_attendu=type_attendu)
    if extrait is None:
        return None
    ref, annee, numero = extrait

    raw_titre = item.findtext("title")
    if not isinstance(raw_titre, str):
        return None
    titre_entier = certfr._nettoyer_texte(raw_titre, len(raw_titre))
    titre = titre_entier[:MAX_TITRE]
    if not titre:
        return None

    publie_le = _analyser_pubdate(item.findtext("pubDate"))
    if publie_le is None:
        return None

    raw_resume = item.findtext("description")
    resume_entier = certfr._nettoyer_texte(raw_resume, len(raw_resume)) if isinstance(raw_resume, str) else ""
    resume = resume_entier[:MAX_RESUME]

    return EntreeFluxCertFr(
        reference=ref.reference,
        type_doc=ref.type_doc,
        annee=annee,
        numero=numero,
        titre=titre,
        resume=resume,
        publie_le=publie_le,
        url_source=certfr.construire_url_page(ref, hote=hote_valide),
        texte_filtre=f"{titre_entier}\n{resume_entier}",
    )


def analyser_flux_rss(
    donnees: bytes | str,
    *,
    type_doc: str | None = None,
    hote: str = certfr.HOTE_CERTFR,
) -> tuple[EntreeFluxCertFr, ...]:
    """Analyse un flux RSS 2.0 CERT-FR via defusedxml et renvoie des entrees nettoyees."""
    hote_valide = certfr.valider_hote_certfr(hote)
    type_attendu = _valider_type_doc(type_doc) if type_doc is not None else None
    if isinstance(donnees, bytes):
        try:
            texte_xml = donnees.decode("utf-8")
        except UnicodeDecodeError:
            raise FormatFluxCertFrError() from None
    elif isinstance(donnees, str):
        texte_xml = donnees
    else:
        raise FormatFluxCertFrError()

    try:
        racine = defused_et.fromstring(
            texte_xml,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except (DefusedXmlException, stdlib_et.ParseError, ValueError):
        raise FormatFluxCertFrError() from None

    if racine.tag != "rss":
        raise FormatFluxCertFrError()
    channel = racine.find("channel")
    if channel is None:
        raise FormatFluxCertFrError()

    entrees: list[EntreeFluxCertFr] = []
    vus: set[str] = set()
    for item in channel.findall("item")[:MAX_ENTREES_FLUX]:
        entree = _analyser_item(item, type_attendu=type_attendu, hote_valide=hote_valide)
        if entree is None or entree.reference in vus:
            continue
        vus.add(entree.reference)
        entrees.append(entree)

    if not entrees:
        raise FormatFluxCertFrError()
    return tuple(entrees)


def _est_entree_future(entree: EntreeFluxCertFr, ref_jour: date) -> bool:
    """Indique si une entree est future (date locale > aujourd'hui ou annee > annee en cours)."""
    return entree.publie_le > ref_jour or entree.annee > ref_jour.year


def selectionner_nouvelles_entrees(
    entrees: Sequence[EntreeFluxCertFr],
    *,
    activee_le: date,
    aujourd_hui: date | None = None,
    references_connues: AbstractSet[str] = frozenset(),
) -> tuple[EntreeFluxCertFr, ...]:
    """Retient les entrees publiees depuis l'activation (30 jours au plus, hors futures) et encore inconnues."""
    ref_jour = aujourd_hui or docname.jour_local()
    limite_fenetre = ref_jour - timedelta(days=FENETRE_MAX_JOURS)
    date_min = max(activee_le, limite_fenetre)

    retenues: list[EntreeFluxCertFr] = []
    vus: set[str] = set()
    for entree in entrees:
        if entree.reference in references_connues or entree.reference in vus:
            continue
        if _est_entree_future(entree, ref_jour) or entree.publie_le < date_min:
            continue
        vus.add(entree.reference)
        retenues.append(entree)
    return _trier_entrees(retenues)


def _cle_de_comparaison(texte: str) -> str:
    """Sans casse ni accents ; tirets et apostrophes, quelle que soit leur forme, valent une espace."""
    plie = accents.translitterer(texte).casefold().replace("\u00ad", "")
    return " ".join("".join(
        " " if c in _SEPARATEURS_DE_MOTS or unicodedata.category(c) == "Pd" else c for c in plie
    ).split())


def valider_mots(mots: Sequence[str]) -> list[str]:
    """Produits suivis, decoupes aussi aux points-virgules et retours a la ligne, espaces reduits, doublons retires ;
    ValueError hors bornes. La virgule est refusee : l'ecran separe deja les mots par des virgules."""
    retenus: dict[str, str] = {}
    saisis = 0
    for element in mots:
        parties = [p for p in re.split(r"[;\r\n]", element) if p.strip()]
        if not parties:
            raise ValueError("mot vide")
        saisis += len(parties)
        if saisis > MOTS_MAX:
            raise ValueError("trop de mots")
        for partie in parties:
            mot = " ".join(unicodedata.normalize("NFC", partie).split())
            cle = _cle_de_comparaison(mot)
            # La cle aussi est bornee : "a-" trouverait presque tout.
            if not (MOT_LONGUEUR_MIN <= len(mot) <= MOT_LONGUEUR_MAX) or len(cle) < MOT_LONGUEUR_MIN \
                    or "," in mot or not mot.isprintable():
                raise ValueError("mot refuse")
            retenus.setdefault(cle, mot)
    return list(retenus.values())


def retient_entree(entree: EntreeFluxCertFr, mots: Sequence[str]) -> bool:
    """Une alerte est toujours retenue ; un avis l'est sans mot suivi, ou si l'un d'eux figure au titre ou au resume,
    cherche avant la coupe."""
    if entree.type_doc == "alerte" or not mots:
        return True
    textes = [_cle_de_comparaison(t) for t in (entree.titre, entree.resume, entree.texte_filtre)]
    return any(_cle_de_comparaison(mot) in texte for mot in mots for texte in textes)


def _generer_trous_plage(
    type_doc: str,
    annee: int,
    debut_inclus: int,
    fin_exclue: int,
    presents_annee: AbstractSet[int],
    detecte_le: date,
) -> tuple[list[TrouLectureCertFr], bool]:
    if fin_exclue <= debut_inclus:
        return [], False
    borne_debut = max(debut_inclus, fin_exclue - MAX_TROU_SCAN)
    scan_tronque = borne_debut > debut_inclus
    trous: list[TrouLectureCertFr] = []
    for num in range(borne_debut, fin_exclue):
        if num not in presents_annee:
            trous.append(
                TrouLectureCertFr(
                    reference=formater_reference(type_doc, annee, num),
                    type_doc=type_doc,
                    detecte_le=detecte_le,
                )
            )
    return trous, scan_tronque


def _est_dans_duree_affichage(detecte_le: date, ref_jour: date) -> bool:
    return 0 <= (ref_jour - detecte_le).days < DUREE_AFFICHAGE_TROU_JOURS


def _resoudre_decompte_incomplet_le(
    tronque: bool,
    precedent: date | None,
    ref_jour: date,
) -> date | None:
    if tronque:
        return ref_jour
    if precedent is not None and _est_dans_duree_affichage(precedent, ref_jour):
        return precedent
    return None


def calculer_trou_lecture(
    type_doc: str,
    entrees: Sequence[EntreeFluxCertFr],
    *,
    plus_haute_precedente: str | None = None,
    trous_precedents: Sequence[TrouLectureCertFr] = (),
    decompte_incomplet_le_precedent: date | None = None,
    aujourd_hui: date | None = None,
) -> EtatTrouTypeCertFr:
    """Met a jour la plus haute reference lue et la liste des numeros possiblement manques."""
    type_valide = _valider_type_doc(type_doc)
    ref_jour = aujourd_hui or docname.jour_local()

    derniere_cle: tuple[int, int] | None = None
    if plus_haute_precedente is not None:
        t_prev, annee_prev, num_prev = analyser_numero_reference(plus_haute_precedente)
        if t_prev != type_valide:
            raise certfr.ReferenceCertFrInvalideError()
        derniere_cle = (annee_prev, num_prev)

    entrees_type = [
        e for e in entrees if e.type_doc == type_valide and not _est_entree_future(e, ref_jour)
    ]
    refs_lues = {e.reference for e in entrees_type}

    par_ref: dict[str, TrouLectureCertFr] = {}
    for trou in trous_precedents:
        if trou.type_doc != type_valide or trou.reference in refs_lues:
            continue
        if _est_dans_duree_affichage(trou.detecte_le, ref_jour):
            par_ref.setdefault(trou.reference, trou)

    if not entrees_type:
        trous_tries, mem_tronque = _trier_trous(par_ref.values())
        return EtatTrouTypeCertFr(
            plus_haute_reference=plus_haute_precedente,
            trous=trous_tries,
            decompte_incomplet_le=_resoudre_decompte_incomplet_le(
                mem_tronque, decompte_incomplet_le_precedent, ref_jour
            ),
        )

    par_annee: dict[int, set[int]] = {}
    for e in entrees_type:
        par_annee.setdefault(e.annee, set()).add(e.numero)

    max_flux = max((e.annee, e.numero) for e in entrees_type)
    nouvelle_cle = max(derniere_cle, max_flux) if derniere_cle is not None else max_flux

    nouveaux_trous: list[TrouLectureCertFr] = []
    scan_tronque = False
    if derniere_cle is not None and max_flux > derniere_cle:
        annee_prev, num_prev = derniere_cle
        annee_max, num_max = max_flux
        if annee_max == annee_prev:
            trous_plage, tronque = _generer_trous_plage(
                type_valide,
                annee_max,
                num_prev + 1,
                num_max,
                par_annee.get(annee_max, set()),
                ref_jour,
            )
            nouveaux_trous.extend(trous_plage)
            scan_tronque = scan_tronque or tronque
        else:
            presents_prev = par_annee.get(annee_prev, set())
            if presents_prev:
                max_prev_flux = max(presents_prev)
                trous_plage, tronque = _generer_trous_plage(
                    type_valide,
                    annee_prev,
                    num_prev + 1,
                    max_prev_flux,
                    presents_prev,
                    ref_jour,
                )
                nouveaux_trous.extend(trous_plage)
                scan_tronque = scan_tronque or tronque
            # Au changement d'annee, le compteur CERT-FR repart a 1
            trous_plage, tronque = _generer_trous_plage(
                type_valide,
                annee_max,
                1,
                num_max,
                par_annee.get(annee_max, set()),
                ref_jour,
            )
            nouveaux_trous.extend(trous_plage)
            scan_tronque = scan_tronque or tronque

    for trou in nouveaux_trous:
        par_ref.setdefault(trou.reference, trou)

    trous_tries, mem_tronque = _trier_trous(par_ref.values())
    return EtatTrouTypeCertFr(
        plus_haute_reference=formater_reference(type_valide, nouvelle_cle[0], nouvelle_cle[1]),
        trous=trous_tries,
        decompte_incomplet_le=_resoudre_decompte_incomplet_le(
            scan_tronque or mem_tronque, decompte_incomplet_le_precedent, ref_jour
        ),
    )


def _trier_trous(trous) -> tuple[tuple[TrouLectureCertFr, ...], bool]:
    elements = sorted(
        trous,
        key=lambda t: analyser_numero_reference(t.reference)[1:],
    )
    tronque = len(elements) > MAX_TROUS_MEMORISES
    if tronque:
        elements = elements[-MAX_TROUS_MEMORISES:]
    return tuple(elements), tronque


async def lire_flux_async(
    type_doc: str,
    *,
    hote: str = certfr.HOTE_CERTFR,
    timeout_sec: float = certfr.TIMEOUT_SEC,
    max_octets: int = certfr.REPONSE_MAX_OCTETS,
) -> tuple[EntreeFluxCertFr, ...]:
    """Telecharge et analyse l'un des deux flux RSS CERT-FR avec les gardes de certfr.py."""
    type_valide = _valider_type_doc(type_doc)
    hote_valide = certfr.valider_hote_certfr(hote)
    url = _url_flux_transport(type_valide, hote=hote_valide)
    try:
        donnees = await certfr.telecharger_octets(
            url,
            accept=ACCEPT_FLUX,
            est_type_valide=_est_content_type_xml,
            erreur_type=FormatFluxCertFrError,
            timeout_sec=timeout_sec,
            max_octets=max_octets,
        )
        return analyser_flux_rss(donnees, type_doc=type_valide, hote=hote_valide)
    except certfr.ErreurCertFr as exc:
        log.warning("CERT-FR veille %s : %s", type_valide, exc.code)
        raise


def lire_flux(
    type_doc: str,
    *,
    hote: str = certfr.HOTE_CERTFR,
    timeout_sec: float = certfr.TIMEOUT_SEC,
    max_octets: int = certfr.REPONSE_MAX_OCTETS,
) -> tuple[EntreeFluxCertFr, ...]:
    """Variante synchrone de lire_flux_async."""
    return asyncio.run(
        lire_flux_async(type_doc, hote=hote, timeout_sec=timeout_sec, max_octets=max_octets)
    )


async def lire_deux_flux_async(
    *,
    hote: str = certfr.HOTE_CERTFR,
    timeout_sec: float = certfr.TIMEOUT_SEC,
    max_octets: int = certfr.REPONSE_MAX_OCTETS,
) -> ResultatLectureFlux:
    """Lit les flux avis et alerte independamment : l'un en echec n'empeche pas l'autre."""
    hote_valide = certfr.valider_hote_certfr(hote)

    async def _lire_un(type_doc: str) -> ResultatFluxCertFr:
        try:
            entrees = await lire_flux_async(
                type_doc,
                hote=hote_valide,
                timeout_sec=timeout_sec,
                max_octets=max_octets,
            )
            return ResultatFluxCertFr(type_doc=type_doc, entrees=entrees)
        except certfr.ErreurCertFr as exc:
            return ResultatFluxCertFr(type_doc=type_doc, entrees=(), code_erreur=exc.code)

    res_avis, res_alertes = await asyncio.gather(_lire_un("avis"), _lire_un("alerte"))
    return ResultatLectureFlux(avis=res_avis, alertes=res_alertes)


def lire_deux_flux(
    *,
    hote: str = certfr.HOTE_CERTFR,
    timeout_sec: float = certfr.TIMEOUT_SEC,
    max_octets: int = certfr.REPONSE_MAX_OCTETS,
) -> ResultatLectureFlux:
    """Variante synchrone de lire_deux_flux_async."""
    return asyncio.run(
        lire_deux_flux_async(hote=hote, timeout_sec=timeout_sec, max_octets=max_octets)
    )
