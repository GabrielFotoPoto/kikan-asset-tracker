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

"""Chartes informatiques deposees : validation, normalisation en PDF, rendu des pages, annexe.

Le fichier depose est une donnee NON FIABLE. Il est toujours reconstruit en un PDF propre (pages seules,
sans annotations ni actions) avant d'etre stocke ; seul ce PDF normalise est annexe aux documents signes.
Le fichier d'origine est conserve tel quel pour archivage mais n'est jamais interprete ailleurs que
dans la normalisation.
"""
import io
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from xml.sax.saxutils import escape

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate
from sqlmodel import Session, select

from .models import Entite, Policy
from .polices_pdf import feuille_de_styles

MAX_BYTES = int(os.environ.get("KIKAN_MAX_CHARTE_MB", "10")) * 1024 * 1024
MAX_PAGES = 60
# PDF normalise : jusqu'a la limite du convertisseur (docx_convert.py), pas celle du fichier source (MAX_BYTES) : un petit DOCX
# peut donner un PDF bien plus gros.
MAX_PDF_NORMALISE_BYTES = 60 * 1024 * 1024
MAX_MARKDOWN_CHARS = 200_000
# Texte extrait pour la lecture assistee (RGAA 1.1 et 1.8) : bornes de volume de la reponse.
TEXTE_MAX_CARS_PAGE = 20_000
TEXTE_MAX_CARS_TOTAL = 400_000
TEXTE_SEUIL_ABSENT = 20          # moins de 20 caracteres non blancs sur tout le document : pas de couche texte utile
TEXTE_SEUIL_ILLISIBLE = 0.10     # plus de 10 % de U+FFFD ou de zone d'usage prive : police mal encodee
# Budget de PDFium sur un PDF depose : l'extraction du texte et le controle de rendu au depot tournent dans un sous-processus
# a delai dur (horloge) et a limites de processus, deux a la fois au plus, attente bornee (503 sinon). Le seul usage de PDFium
# qui reste dans le processus de l'API (rendu des pages en image) passe par un verrou unique : PDFium n'est pas thread-safe.
TEXTE_DELAI_S = 10               # delai dur de bout en bout du sous-processus (demarrage compris), puis arret effectif ; meme limite de temps processeur
TEXTE_MEMOIRE_MO = 1024          # espace d'adressage maximal du sous-processus (Linux)
TEXTE_CONCURRENCE = 2            # extractions simultanees
TEXTE_RECOLTE_S = 1              # une seule seconde, apres l'arret du processus, pour le recolter et fermer sa sortie (en plus de TEXTE_DELAI_S)
TEXTE_ATTENTE_S = 2              # attente d'une place de traitement (texte ou controle de rendu) avant de repondre 503
TEXTE_SORTIE_MAX = 16 * 1024 * 1024  # octets de sortie du sous-processus acceptes au plus
PDFIUM_ATTENTE_S = 5             # attente du verrou PDFium pour un rendu de page avant de repondre 503
_WORKER = Path(__file__).with_name("charte_texte_worker.py")
_ENV_WORKER = ("PATH", "SYSTEMROOT", "LANG", "LC_ALL")   # rien d'autre : jamais les secrets de l'API
_PLACES_EXTRACTION = threading.BoundedSemaphore(TEXTE_CONCURRENCE)
_VERROU_PDFIUM = threading.Lock()
FORMAT_HELP = "déposez un PDF, un document Word (.docx) ou un fichier Markdown (.md)."


MESSAGE_SATURATION = "Service momentanément saturé, réessayez dans un instant."
RETRY_AFTER_S = "2"


class ServiceSature(Exception):
    """PDFium est occupe (verrou ou places de traitement) : repondre 503 avec Retry-After, jamais attendre sans fin.

    Le gestionnaire global (main.py) la transforme en 503 neutre ; elle n'est jamais un refus de fichier (400 ou 422).
    """


class CharteError(ValueError):
    """Fichier de charte refuse (message affichable)."""


def nom_fichier_propre(nom: str | None) -> str:
    """Garde le seul nom de fichier (coupe sur '/' et '\\', meme sous Linux) et retire les caracteres de controle."""
    brut = "".join(c for c in (nom or "") if c >= " ").strip()
    base = brut.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return base[:200]


def detect_format(filename: str, raw: bytes) -> str:
    """Format deduit du CONTENU (l'extension ne sert qu'a reconnaitre le texte Markdown)."""
    if raw[:5] == b"%PDF-":
        return "pdf"
    if raw[:4] == b"PK\x03\x04":
        return "docx"
    if raw[:2] == b"MZ" or raw[:4] == b"\x7fELF" or b"\x00" in raw[:4096]:
        raise CharteError("Format non pris en charge : " + FORMAT_HELP)
    if (filename or "").lower().endswith((".md", ".markdown", ".txt")):
        return "markdown"
    raise CharteError("Format non reconnu : " + FORMAT_HELP)


# --- PDF ---

def normalize_pdf(raw: bytes, title: str) -> tuple[bytes, int]:
    """Reconstruit un PDF propre : pages seules, sans annotations, liens ni actions."""
    try:
        reader = PdfReader(io.BytesIO(raw), strict=False)
        if reader.is_encrypted:
            raise CharteError("Le PDF est protégé par mot de passe : déposez une version non chiffrée.")
        n = len(reader.pages)
        if n < 1:
            raise CharteError("Le PDF ne contient aucune page.")
        if n > MAX_PAGES:
            raise CharteError(f"Le PDF compte trop de pages (maximum {MAX_PAGES}).")
        writer = PdfWriter()
        for page in reader.pages:
            for key in ("/Annots", "/AA", "/B"):
                if key in page:
                    del page[key]
            writer.add_page(page)
        writer.add_metadata({"/Title": title})
        out = io.BytesIO()
        writer.write(out)
    except CharteError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError, OSError) as exc:
        raise CharteError("PDF illisible ou corrompu.") from exc
    data = out.getvalue()
    check_renders(data, n)
    return data, n


@contextmanager
def _pdfium_exclusif(attente_s: float):
    """Un seul usage de PDFium a la fois dans ce processus (il n'est pas thread-safe) ; attente bornee."""
    if not _VERROU_PDFIUM.acquire(timeout=attente_s):
        raise ServiceSature("PDFium occupe")
    try:
        yield
    finally:
        _VERROU_PDFIUM.release()


def check_renders(pdf: bytes, expected_pages: int) -> None:
    """Controle independant : un second moteur doit ouvrir le PDF et en dessiner la premiere page.

    Il tourne dans le sous-processus a delai dur (comme l'extraction du texte), pas dans le processus de l'API.
    ServiceSature si aucune place ne se libere dans TEXTE_ATTENTE_S.
    """
    try:
        sortie = _executer_worker("controle", pdf)
        nb_pages = json.loads(sortie)["nb_pages"]
    except (CharteError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise CharteError("PDF illisible ou corrompu.") from exc
    if nb_pages != expected_pages:
        raise CharteError("PDF incohérent (nombre de pages).")


def render_page_png(pdf: bytes, index: int, max_side: int = 1100) -> bytes:
    """Page rendue en PNG (taille bornee), pour l'apercu a l'ecran. ServiceSature si PDFium reste occupe."""
    with _pdfium_exclusif(PDFIUM_ATTENTE_S):
        doc = pdfium.PdfDocument(pdf)
        try:
            if index < 0 or index >= len(doc):
                raise IndexError(index)
            page = doc[index]
            w, h = page.get_size()
            scale = min(max_side / max(w, h), 3.0)
            img = page.render(scale=scale).to_pil().convert("RGB")
            page.close()
        finally:
            doc.close()
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# --- Texte extrait (aide a la lecture, jamais le document signe) ---

_CONTROLES = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_LIGNES_VIDES = re.compile(r"\n{4,}")
_ILLISIBLE = re.compile("[\ufffd\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd]")
_BLANCS = re.compile(r"\s")


def assainir_texte(texte: str) -> str:
    """Retire les controles (sauf retour a la ligne et tabulation), les marques et controles bidirectionnels (explicites
    ou implicites : U+061C, U+200E, U+200F) et les substituts UTF-16 isoles."""
    texte = texte.replace("\r\n", "\n").replace("\r", "\n")
    texte = _CONTROLES.sub("", texte)
    return _LIGNES_VIDES.sub("\n\n\n", texte).strip()


class _PlaceTraitement:
    """Une place de traitement PDFium, rendue en UN SEUL point : `rendre_si_mort`.

    Elle n'est rendue que si le processus est confirme mort (`poll()` non nul a cet instant, ou aucun processus n'existe), et
    une seule fois. Toute autre sortie (normale, delai, echec de kill, wait, poll, lecture ou de fil) passe par la : tant que la
    mort n'est pas confirmee la place reste prise (fail-closed) et le fil de fond ou l'essai suivant reprend.
    """

    def __init__(self, processus=None):
        self._processus = processus
        self._rendue = False
        self._verrou = threading.Lock()

    def rendre_si_mort(self) -> bool:
        with self._verrou:
            if self._rendue:
                return True
            if self._processus is not None:
                try:
                    if self._processus.poll() is None:
                        return False
                except Exception:  # noqa: BLE001  (poll en echec : mort non confirmee)
                    return False
            self._rendue = True
        _PLACES_EXTRACTION.release()
        return True


def _executer_worker(mode: str, pdf: bytes) -> bytes:
    """Sortie du sous-processus PDFium (`texte` ou `controle`) : une place de traitement, delai dur de bout en bout, lecture bornee.

    Le PDF part sur l'entree standard, la sortie est lue par blocs et refusee (processus tue) au-dela de TEXTE_SORTIE_MAX,
    la sortie d'erreur est jetee (jamais lue en memoire). A l'echeance TEXTE_DELAI_S le processus est tue puis recolte (au plus TEXTE_RECOLTE_S).
    ServiceSature si aucune place ne se libere dans TEXTE_ATTENTE_S ; CharteError si le PDF depasse la taille maximale du PDF normalise, si
    l'echeance est depassee, si la sortie est trop longue ou si le processus echoue.
    La place n'est rendue que par `_PlaceTraitement.rendre_si_mort` (voir _recolter).
    """
    if len(pdf) > MAX_PDF_NORMALISE_BYTES:
        raise CharteError("Texte de la charte indisponible.")
    if not _PLACES_EXTRACTION.acquire(timeout=TEXTE_ATTENTE_S):
        raise ServiceSature("places de traitement PDFium saturees")
    try:
        commande = [sys.executable, "-I", str(_WORKER), mode, str(MAX_PAGES), str(TEXTE_MAX_CARS_PAGE * 2),
                    str(TEXTE_MAX_CARS_TOTAL * 2), str(TEXTE_DELAI_S), str(TEXTE_MEMOIRE_MO * 1024 * 1024)]
        env = {k: v for k, v in os.environ.items() if k in _ENV_WORKER}
        echeance = time.monotonic() + TEXTE_DELAI_S
        groupe = {"start_new_session": True} if os.name == "posix" else {}   # son propre groupe : tue avec ses eventuels fils
        processus = subprocess.Popen(commande, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     env=env, **groupe)
    except BaseException:
        _PlaceTraitement().rendre_si_mort()   # aucun processus n'a ete cree : la place peut revenir
        raise
    place = _PlaceTraitement(processus)
    sortie, trop_long, fils = bytearray(), [], []
    code = None
    try:
        def ecrire():
            try:
                processus.stdin.write(pdf)
            except (OSError, ValueError):   # processus deja arrete
                pass
            finally:
                try:
                    processus.stdin.close()
                except (OSError, ValueError):
                    pass

        def lire():
            while True:
                bloc = processus.stdout.read1(65536)
                if not bloc:
                    return
                sortie.extend(bloc)
                if len(sortie) > TEXTE_SORTIE_MAX:
                    trop_long.append(True)
                    _tuer(processus)
                    return

        fils.extend([threading.Thread(target=ecrire, daemon=True), threading.Thread(target=lire, daemon=True)])
        for fil in fils:
            fil.start()
        for fil in fils:
            fil.join(max(echeance - time.monotonic(), 0))
        restant = echeance - time.monotonic()
        if any(fil.is_alive() for fil in fils) or restant <= 0:
            raise CharteError("Texte de la charte indisponible.")
        try:
            code = processus.wait(timeout=restant)
        except subprocess.TimeoutExpired as exc:
            raise CharteError("Texte de la charte indisponible.") from exc
    finally:
        _recolter(processus, fils[1] if len(fils) > 1 else None, place)
    if trop_long or code != 0:
        raise CharteError("Texte de la charte indisponible.")
    return bytes(sortie)


def _tuer(processus) -> None:
    """SIGKILL au groupe de processus du sous-processus (Linux : ses fils meurent avec lui), sinon au processus seul."""
    pid = getattr(processus, "pid", None)
    if os.name == "posix" and pid:
        try:
            os.killpg(pid, signal.SIGKILL)
            return
        except OSError:   # groupe deja disparu ou non autorise : repli sur le processus
            pass
    processus.kill()


def _attendre(processus, delai_s: float) -> None:
    """wait borne dont toute exception (delai compris) est ignoree : seul `poll()` confirme la mort (voir _PlaceTraitement)."""
    try:
        processus.wait(timeout=delai_s)
    except Exception:  # noqa: BLE001
        pass


def _recolte_de_fond(processus, place: _PlaceTraitement) -> None:
    """Fil de fond : attend la mort (wait borne puis rendre_si_mort) jusqu'a ce que la place soit rendue.

    Si ce fil ne peut pas demarrer : une derniere recolte directe bornee, a defaut la place reste prise (fail-closed).
    """
    def recolter_plus_tard():
        while not place.rendre_si_mort():
            _attendre(processus, TEXTE_RECOLTE_S)
            time.sleep(0.1)   # pas d'attente active si wait() rend la main sans que poll() confirme la mort
    try:
        threading.Thread(target=recolter_plus_tard, daemon=True).start()
    except Exception:  # noqa: BLE001  (plus de fil disponible)
        _attendre(processus, TEXTE_RECOLTE_S)
        place.rendre_si_mort()


def _recolter(processus, lecteur, place: _PlaceTraitement) -> None:
    """Arrete le processus et le recolte en TEXTE_RECOLTE_S au plus (une seule seconde pour wait et la fermeture).

    Aucun chemin ne rend la place autrement que par `place.rendre_si_mort()` : un echec de l'arret (poll ou kill qui levent), de
    wait, de la lecture ou d'un fil ne rend rien tant que la mort n'est pas confirmee, et toute sortie (exception de toute nature
    comprise) lance la recolte de fond si la mort n'est pas confirmee (voir _recolte_de_fond).
    """
    fin = time.monotonic() + TEXTE_RECOLTE_S
    try:
        try:
            if processus.poll() is None:
                _tuer(processus)
        except Exception:  # noqa: BLE001  (l'arret a echoue : on tente quand meme la recolte)
            pass
        _attendre(processus, TEXTE_RECOLTE_S)
    finally:
        if not place.rendre_si_mort():
            _recolte_de_fond(processus, place)
    try:
        if lecteur is not None:
            lecteur.join(max(fin - time.monotonic(), 0))
            if not lecteur.is_alive():   # fermer pendant une lecture en cours bloquerait
                processus.stdout.close()
    except Exception:  # noqa: BLE001  (lecteur jamais demarre, sortie deja fermee)
        pass


def _textes_pages(pdf: bytes) -> tuple[list[str], int]:
    """Texte brut des pages (zone visible de la page, cadre de recadrage), au plus MAX_PAGES, et nombre de pages.

    La sortie du sous-processus est une entree non fiable : nombre de pages, pages (une par page, au plus MAX_PAGES) et
    longueurs (par page et au total) sont revalides ici.
    """
    erreur = CharteError("Texte de la charte indisponible.")
    try:
        donnees = json.loads(_executer_worker("texte", pdf))
        textes, total = donnees["textes"], donnees["nb_pages"]
    except CharteError:
        raise
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise erreur from exc
    borne_page, borne_total = TEXTE_MAX_CARS_PAGE * 2, TEXTE_MAX_CARS_TOTAL * 2
    if (not isinstance(total, int) or isinstance(total, bool) or total < 0 or not isinstance(textes, list)
            or len(textes) != min(total, MAX_PAGES) or any(not isinstance(t, str) or len(t) > borne_page for t in textes)
            or sum(len(t) for t in textes) > borne_total):
        raise erreur
    return textes, total


def analyser_texte(textes: list[str], nb_pages: int | None = None) -> dict:
    """Statut et pages bornees a partir du texte brut de chaque page (fonction pure).

    absent : moins de TEXTE_SEUIL_ABSENT caracteres non blancs sur l'ensemble ; illisible : plus de 10 % de caracteres
    de remplacement ou d'usage prive ; partiel : certaines pages seulement sont vides ; complet sinon.
    """
    propres = [assainir_texte(t) for t in textes]
    utiles = sum(len(_BLANCS.sub("", t)) for t in propres)
    illisibles = sum(len(_ILLISIBLE.findall(t)) for t in propres)
    sans_texte = [i + 1 for i, t in enumerate(propres) if not _BLANCS.sub("", t)]
    if utiles < TEXTE_SEUIL_ABSENT:
        statut = "absent"
    elif illisibles / utiles > TEXTE_SEUIL_ILLISIBLE:
        statut = "illisible"
    elif sans_texte:
        statut = "partiel"
    else:
        statut = "complet"
    total = nb_pages if nb_pages is not None else len(propres)
    tronque = total > len(propres)
    pages, reste = [], TEXTE_MAX_CARS_TOTAL
    for i, texte in enumerate(propres):
        if len(texte) > TEXTE_MAX_CARS_PAGE:
            texte, tronque = texte[:TEXTE_MAX_CARS_PAGE], True
        if len(texte) > reste:
            texte, tronque = texte[:reste], True
        reste -= len(texte)
        pages.append({"page": i + 1, "texte": texte})
    return {"nb_pages": total, "statut": statut, "pages_sans_texte": sans_texte if statut != "absent" else [],
            "tronque": tronque, "pages": pages}


def extraire_texte(pdf: bytes) -> dict:
    """Texte du PDF normalise de la charte (meme moteur que l'image des pages), recalcule a chaque lecture.

    Ne lit jamais le fichier d'origine et ne modifie rien : le PDF signe reste celui dont l'empreinte est enregistree.
    """
    try:
        textes, total = _textes_pages(pdf)
        return analyser_texte(textes, total)
    except ServiceSature:
        raise
    except Exception as exc:  # noqa: BLE001  (pdfium leve plusieurs types d'erreurs)
        raise CharteError("Texte de la charte indisponible.") from exc


AVERTISSEMENT_SANS_TEXTE = (
    "Ce PDF ne contient pas de texte sélectionnable : une personne qui utilise un lecteur d'écran ne pourra pas le lire. "
    "Déposez de préférence un export PDF depuis Word, ou un fichier Markdown.")


def avertissement_depot(pdf: bytes) -> str | None:
    """Message a montrer a la personne qui depose une charte dont le texte n'est pas (tout) lisible ; None sinon.

    Ne bloque jamais le depot : toute erreur d'extraction donne None.
    """
    try:
        resultat = extraire_texte(pdf)
    except (CharteError, ServiceSature):
        return None
    return None if resultat["statut"] == "complet" else AVERTISSEMENT_SANS_TEXTE


# --- Markdown ---

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![\*\w])\*(?!\s)(.+?)(?<!\s)\*(?![\*\w])")


def _inline(text: str) -> str:
    """Echappe tout le texte, puis n'autorise que gras et italique (aucune balise deposee n'est conservee)."""
    t = escape(text)
    t = _BOLD.sub(r"<b>\1</b>", t)
    return _ITALIC.sub(r"<i>\1</i>", t)


def markdown_to_pdf(raw: bytes, title: str) -> tuple[bytes, int]:
    """Markdown restreint : titres (#), listes (- ou 1.), paragraphes, **gras**, *italique*."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CharteError("Le fichier Markdown doit être encodé en UTF-8.") from exc
    if len(text) > MAX_MARKDOWN_CHARS:
        raise CharteError("Le fichier Markdown est trop volumineux.")
    if not text.strip():
        raise CharteError("Le fichier est vide.")

    styles = feuille_de_styles()
    body = ParagraphStyle("body", parent=styles["Normal"], fontSize=10, leading=14, spaceAfter=4)
    heads = {1: styles["Heading1"], 2: styles["Heading2"], 3: styles["Heading3"]}
    story = []
    para: list[str] = []
    items: list[str] = []
    ordered = False

    def flush_para():
        if para:
            story.append(Paragraph(_inline(" ".join(para)), body))
            para.clear()

    def flush_list():
        nonlocal ordered
        if items:
            story.append(ListFlowable([ListItem(Paragraph(_inline(i), body)) for i in items],
                                      bulletType="1" if ordered else "bullet", leftIndent=14))
            items.clear()
        ordered = False

    for line in text.splitlines():
        s = line.strip()
        m_h = re.match(r"^(#{1,6})\s+(.*)$", s)
        m_b = re.match(r"^[-*+]\s+(.*)$", s)
        m_n = re.match(r"^\d+[.)]\s+(.*)$", s)
        if not s:
            flush_para()
            flush_list()
        elif m_h:
            flush_para()
            flush_list()
            story.append(Paragraph(_inline(m_h.group(2)), heads[min(len(m_h.group(1)), 3)]))
        elif m_b or m_n:
            flush_para()
            if items and ordered != bool(m_n):
                flush_list()
            ordered = bool(m_n)
            items.append((m_b or m_n).group(1))
        else:
            flush_list()
            para.append(s)
    flush_para()
    flush_list()

    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, title=title, leftMargin=22 * mm, rightMargin=22 * mm,
                      topMargin=20 * mm, bottomMargin=20 * mm).build(story)
    return normalize_pdf(out.getvalue(), title)


def normalize(filename: str, raw: bytes, title: str) -> tuple[str, bytes, int]:
    """(format_source, pdf_normalise, nb_pages), ou CharteError."""
    if not raw:
        raise CharteError("Le fichier est vide.")
    if len(raw) > MAX_BYTES:
        raise CharteError(f"Fichier trop volumineux (maximum {MAX_BYTES // 1024 // 1024} Mo).")
    fmt = detect_format(filename, raw)
    if fmt == "pdf":
        pdf, n = normalize_pdf(raw, title)
    elif fmt == "markdown":
        pdf, n = markdown_to_pdf(raw, title)
    else:
        from .docx_convert import docx_to_pdf  # service isole : le document Word n'est jamais lu par l'API
        pdf, n = normalize_pdf(docx_to_pdf(raw), title)
    return fmt, pdf, n


# --- Portee et annexe ---

def _scope(stmt, entite_id: int | None):
    if entite_id is not None:
        return stmt.where(Policy.entite_id == entite_id)
    return stmt.where(Policy.entite_id.is_(None))


def _active(session: Session, entite_id: int | None) -> Policy | None:
    stmt = select(Policy).where(Policy.statut == "active", Policy.fichier_ref.is_not(None))
    return session.exec(_scope(stmt, entite_id)).first()


def resolve_policy(session: Session, entite_id: int | None) -> Policy | None:
    """Charte applicable : celle de l'entite, sinon celle de ses entites parentes, sinon la charte globale."""
    seen: set[int] = set()
    current = entite_id
    while current is not None and current not in seen:
        seen.add(current)
        policy = _active(session, current)
        if policy:
            return policy
        ent = session.get(Entite, current)
        parent = None
        if ent and ent.code_parent:
            parent = session.exec(select(Entite).where(Entite.code == ent.code_parent)).first()
        current = parent.id if parent else None
    return _active(session, None)


def append_annex(receipt_pdf: bytes, charte_pdf: bytes) -> bytes:
    """Accuse de remise suivi des pages de la charte (avant scellement)."""
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(receipt_pdf)))
    writer.append(PdfReader(io.BytesIO(charte_pdf)))
    writer.add_metadata({"/Title": "Accusé de remise de matériel et charte informatique"})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def next_version(session: Session, entite_id: int | None) -> str:
    nums = []
    for p in session.exec(_scope(select(Policy), entite_id)).all():
        m = re.fullmatch(r"v(\d+)", p.version or "")
        if m:
            nums.append(int(m.group(1)))
    return f"v{(max(nums) if nums else 0) + 1}"
