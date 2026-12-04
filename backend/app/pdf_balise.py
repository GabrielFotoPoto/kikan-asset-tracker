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

"""Balisage PDF/UA-1 des PDF ReportLab (lot P5-5b, defaut S05, critere RGAA 13.3).

Deux temps, voir docs/AUDIT-RGAA-ETUDE-PDF-BALISE.md :
1. pendant la mise en page, chaque paragraphe, image et cellule de tableau dessine entre `BDC` et `EMC` avec un MCID, tout le reste
   de la page (fonds, filets, pied de page, logo decoratif) est marque Artifact ; la structure se construit dans `Etat` ;
2. apres la mise en page (et apres toute fusion de pages), `ajouter_structure` ecrit StructTreeRoot, ParentTree, MarkInfo, Lang,
   DisplayDocTitle et le flux XMP. Le PDF balise est ensuite scelle : jamais de retouche apres signature.

Depend d'un attribut prive de ReportLab (`Canvas._code`) : tests/test_pdf_balise.py echoue explicitement si une montee de version le change."""
import io
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject, NameObject, NumberObject, StreamObject,
                           TextStringObject)
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Table

LANGUE = "fr-FR"
_ROLES_PARAGRAPHE = {"Title": "H1", "Heading1": "H1", "Heading2": "H2", "Heading3": "H3"}


@dataclass
class Noeud:
    role: str
    page: int | None = None          # numero de page (1..n) du contenu marque ; None pour un noeud de regroupement
    mcid: int | None = None
    alt: str | None = None
    portee: str | None = None        # "Column" pour une cellule d'en-tete
    enfants: list["Noeud"] = field(default_factory=list)


class Etat:
    """Structure en construction et plages de contenu marque de chaque page."""

    def __init__(self):
        self.racine = Noeud("Document")
        self.pile = [self.racine]
        self.prochain_mcid: dict[int, int] = {}
        self.plages: dict[int, list[tuple[int, int]]] = {}
        self.dans_un_tableau = False
        self.dernier_tableau: tuple[tuple[str, ...], Noeud] | None = None
        self.tableau_en_suite = False
        self.entete_repete = False
        self._debut_cellule = 0

    def ouvrir(self, canvas, role, alt=None, portee=None) -> int:
        page = canvas.getPageNumber()
        mcid = self.prochain_mcid.get(page, 0)
        self.prochain_mcid[page] = mcid + 1
        self.pile[-1].enfants.append(Noeud(role, page, mcid, alt, portee))
        debut = len(canvas._code)
        canvas._code.append(f"/{role} <</MCID {mcid}>> BDC")
        return debut

    def fermer(self, canvas, debut: int) -> None:
        canvas._code.append("EMC")
        self.plages.setdefault(canvas.getPageNumber(), []).append((debut, len(canvas._code)))

    def equiper(self, flowable) -> None:
        """Remplace `drawOn` d'un paragraphe ou d'une image par une version qui marque son contenu."""
        if getattr(flowable, "_balise", False) or isinstance(flowable, Table):
            return
        if isinstance(flowable, Paragraph):
            role = _ROLES_PARAGRAPHE.get(flowable.style.name, "P")
        elif isinstance(flowable, Image) and getattr(flowable, "alt", None):
            role = "Figure"
        else:
            return          # image decorative (logo) ou espaceur : artefact
        original = flowable.drawOn

        def dessiner(canvas, x, y, _sW=0):
            if self.dans_un_tableau:
                return original(canvas, x, y, _sW)
            debut = self.ouvrir(canvas, role, alt=flowable.alt if role == "Figure" else None)
            original(canvas, x, y, _sW)
            self.fermer(canvas, debut)

        flowable.drawOn = dessiner
        flowable._balise = True


class CanvasBalise(Canvas):
    """Marque Artifact tout ce qui n'a pas ete balise (fonds, filets, pied de page)."""
    etat: Etat | None = None

    def showPage(self):
        plages = sorted(self.etat.plages.pop(self.getPageNumber(), []))
        code, curseur, sortie = self._code, 0, []
        for debut, fin in plages:
            if debut > curseur:
                sortie += ["/Artifact BMC", *code[curseur:debut], "EMC"]
            sortie += code[debut:fin]
            curseur = fin
        if curseur < len(code):
            sortie += ["/Artifact BMC", *code[curseur:], "EMC"]
        self._code[:] = sortie
        super().showPage()


def _etat_du_canvas(table) -> Etat | None:
    return getattr(getattr(table, "canv", None), "etat", None)


class TableBalisee(Table):
    """Table qui ecrit sa structure (Table, TR, TH/TD) par le rappel officiel `renderCB`.

    Sans `repeatRows` (mise en page, ex. en-tete logo et nom) elle n'a pas de structure de tableau : ses paragraphes sont balises
    comme le reste. Hors document balise (rapports, statistiques) le rappel ne fait rien."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("renderCB", self._rappel)
        super().__init__(*args, **kwargs)

    def _rappel(self, table, commande, *args):
        etat = _etat_du_canvas(table)
        if etat is None:
            return
        if not table.repeatRows:
            if commande == "startTable":
                for ligne in table._cellvalues:
                    for cellule in ligne:
                        for flowable in (cellule if isinstance(cellule, (list, tuple)) else [cellule]):
                            etat.equiper(flowable)
            return
        traiter = getattr(type(self), "_" + commande, None)          # startBG, endBG : sans effet sur la structure
        if traiter:
            traiter(etat, table.canv, table, *args)

    @staticmethod
    def _startTable(etat, canvas, table):
        entete = tuple(map(str, table._cellvalues[0]))
        suite = etat.dernier_tableau is not None and etat.dernier_tableau[0] == entete
        if suite:
            noeud = etat.dernier_tableau[1]
        else:
            noeud = Noeud("Table")
            etat.pile[-1].enfants.append(noeud)
            etat.dernier_tableau = (entete, noeud)
        etat.pile.append(noeud)
        etat.dans_un_tableau = True
        etat.tableau_en_suite = suite

    @staticmethod
    def _startRow(etat, canvas, table, ligne):
        etat.entete_repete = etat.tableau_en_suite and ligne == 0          # en-tete repete apres une coupure de page : artefact
        if not etat.entete_repete:
            noeud = Noeud("TR")
            etat.pile[-1].enfants.append(noeud)
            etat.pile.append(noeud)

    @staticmethod
    def _startCell(etat, canvas, table, ligne, *_):
        if etat.entete_repete:
            return
        etat.dans_un_tableau = False
        en_tete = ligne == 0
        etat._debut_cellule = etat.ouvrir(canvas, "TH" if en_tete else "TD", portee="Column" if en_tete else None)
        etat.dans_un_tableau = True

    @staticmethod
    def _endCell(etat, canvas, table, *_):
        if not etat.entete_repete:
            etat.fermer(canvas, etat._debut_cellule)

    @staticmethod
    def _endRow(etat, canvas, table, *_):
        if not etat.entete_repete:
            etat.pile.pop()

    @staticmethod
    def _endTable(etat, canvas, table):
        etat.pile.pop()
        etat.dans_un_tableau = False


class DocBalise(SimpleDocTemplate):
    """Document ReportLab en langue fr-FR, titre affiche, dont les flowables ecrivent leur structure."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("lang", LANGUE)
        kwargs.setdefault("displayDocTitle", True)
        super().__init__(*args, **kwargs)
        self.etat = Etat()

    def build(self, flowables, **kwargs):
        class _Canvas(CanvasBalise):
            etat = self.etat

        kwargs["canvasmaker"] = _Canvas
        super().build(flowables, **kwargs)

    def handle_flowable(self, flowables):
        if flowables:
            self.etat.equiper(flowables[0])
        super().handle_flowable(flowables)


def _xmp(titre: str) -> bytes:
    return (
        f'<?xpacket begin="{chr(0xFEFF)}" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:pdfuaid="http://www.aiim.org/pdfua/ns/id/">'
        f'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{escape(titre)}</rdf:li></rdf:Alt></dc:title>'
        f'<dc:language><rdf:Bag><rdf:li>{LANGUE}</rdf:li></rdf:Bag></dc:language>'
        '<pdfuaid:part>1</pdfuaid:part></rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    ).encode("utf-8")


def fusionner(recu: bytes, annexe: bytes) -> tuple[bytes, int]:
    """Recu suivi des pages de l'annexe ; retourne le PDF fusionne et le nombre de pages du recu.

    La fusion detruit toute structure : elle se fait AVANT `ajouter_structure`."""
    ecrivain = PdfWriter()
    ecrivain.append(PdfReader(io.BytesIO(recu)))
    pages_recu = len(ecrivain.pages)
    ecrivain.append(PdfReader(io.BytesIO(annexe)))
    sortie = io.BytesIO()
    ecrivain.write(sortie)
    return sortie.getvalue(), pages_recu


def _envelopper_en_figure(ecrivain: PdfWriter, page) -> None:
    """Le contenu entier de la page devient une Figure (MCID 0) : le texte de la charte n'est pas balisable, son alternative l'est."""
    for cle in ("/Annots", "/AA"):          # deja retirees au depot de la charte (charte.normalize_pdf) ; un lien non balise ferait echouer PDF/UA
        if cle in page:
            del page[cle]
    flux = StreamObject()
    contenu = page.get_contents()          # None pour une page vide (legale, sans /Contents)
    flux.set_data(b"/Figure <</MCID 0>> BDC\nq\n" + (contenu.get_data() if contenu is not None else b"") + b"\nQ\nEMC")
    page[NameObject("/Contents")] = ecrivain._add_object(flux)


def ajouter_structure(pdf: bytes, racine: Noeud, titre: str, annexe: tuple[int, list[str]] | None = None) -> bytes:
    """Ajoute StructTreeRoot, ParentTree, MarkInfo, Lang, DisplayDocTitle et XMP. A appeler AVANT le scellement.

    `annexe` = (nombre de pages du recu, alternative de chaque page d'annexe) : ces pages, non balisees, deviennent des Figure."""
    ecrivain = PdfWriter(clone_from=io.BytesIO(pdf))
    if annexe:
        premiere, alternatives = annexe
        for decalage, alt in enumerate(alternatives):
            _envelopper_en_figure(ecrivain, ecrivain.pages[premiere + decalage])
            racine.enfants.append(Noeud("Figure", premiere + decalage + 1, 0, alt))
    pages = [p.indirect_reference for p in ecrivain.pages]
    parents: dict[int, dict[int, object]] = {}
    racine_struct = DictionaryObject({NameObject("/Type"): NameObject("/StructTreeRoot")})
    ref_racine = ecrivain._add_object(racine_struct)

    def construire(noeud: Noeud, ref_parent):
        elem = DictionaryObject({NameObject("/Type"): NameObject("/StructElem"), NameObject("/S"): NameObject("/" + noeud.role),
                                 NameObject("/P"): ref_parent})
        ref = ecrivain._add_object(elem)
        if noeud.page is not None:
            elem[NameObject("/Pg")] = pages[noeud.page - 1]
            elem[NameObject("/K")] = NumberObject(noeud.mcid)
            parents.setdefault(noeud.page - 1, {})[noeud.mcid] = ref
        else:
            elem[NameObject("/K")] = ArrayObject([construire(e, ref) for e in noeud.enfants])
        if noeud.alt:
            elem[NameObject("/Alt")] = TextStringObject(noeud.alt)
        if noeud.portee:
            elem[NameObject("/A")] = DictionaryObject({NameObject("/O"): NameObject("/Table"),
                                                       NameObject("/Scope"): NameObject("/" + noeud.portee)})
        return ref

    racine_struct[NameObject("/K")] = construire(racine, ref_racine)
    nums = ArrayObject()
    for index in sorted(parents):
        contenus = parents[index]
        nums += [NumberObject(index), ArrayObject([contenus.get(i) for i in range(max(contenus) + 1)])]
        ecrivain.pages[index][NameObject("/StructParents")] = NumberObject(index)
    racine_struct[NameObject("/ParentTree")] = ecrivain._add_object(DictionaryObject({NameObject("/Nums"): nums}))
    racine_struct[NameObject("/ParentTreeNextKey")] = NumberObject(len(pages))
    for page in ecrivain.pages:
        page[NameObject("/Tabs")] = NameObject("/S")

    catalogue = ecrivain._root_object
    catalogue[NameObject("/StructTreeRoot")] = ref_racine
    catalogue[NameObject("/MarkInfo")] = DictionaryObject({NameObject("/Marked"): BooleanObject(True)})
    catalogue[NameObject("/Lang")] = TextStringObject(LANGUE)
    preferences = catalogue["/ViewerPreferences"].get_object() if "/ViewerPreferences" in catalogue else DictionaryObject()
    preferences[NameObject("/DisplayDocTitle")] = BooleanObject(True)
    catalogue[NameObject("/ViewerPreferences")] = preferences
    xmp = StreamObject()
    xmp.set_data(_xmp(titre))
    xmp[NameObject("/Type")] = NameObject("/Metadata")
    xmp[NameObject("/Subtype")] = NameObject("/XML")
    catalogue[NameObject("/Metadata")] = ecrivain._add_object(xmp)
    ecrivain.add_metadata({"/Title": titre})
    sortie = io.BytesIO()
    ecrivain.write(sortie)
    return sortie.getvalue()
