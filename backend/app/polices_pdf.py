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

"""Police embarquee des PDF generes par ReportLab (Liberation Sans, SIL OFL 1.1, fichiers dans app/polices).

Les polices standard (Helvetica, encodage WinAnsi) n'ont que les caracteres de Windows-1252 : un nom polonais ou roumain, une
espace fine ou un symbole sortaient en carre noir. Liberation Sans a les metriques d'Helvetica (mise en page inchangee) et couvre
le latin etendu, le grec et le cyrillique ; ReportLab n'embarque que le sous-ensemble des caracteres utilises."""
import threading
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, TableStyle

from .pdf_balise import TableBalisee

DOSSIER = Path(__file__).resolve().parent / "polices"
POLICE, POLICE_GRAS, POLICE_ITALIQUE, POLICE_GRAS_ITALIQUE = "Kikan", "Kikan-Gras", "Kikan-Italique", "Kikan-GrasItalique"
_FICHIERS = {
    POLICE: "LiberationSans-Regular.ttf",
    POLICE_GRAS: "LiberationSans-Bold.ttf",
    POLICE_ITALIQUE: "LiberationSans-Italic.ttf",
    POLICE_GRAS_ITALIQUE: "LiberationSans-BoldItalic.ttf",
}
# Polices standard de ReportLab remplacees dans les feuilles de styles (getSampleStyleSheet en utilise quatre).
_REMPLACEMENTS = {
    "Helvetica": POLICE, "Helvetica-Bold": POLICE_GRAS, "Helvetica-Oblique": POLICE_ITALIQUE,
    "Helvetica-BoldOblique": POLICE_GRAS_ITALIQUE, "Times-Roman": POLICE, "Times-Bold": POLICE_GRAS,
    "Times-Italic": POLICE_ITALIQUE, "Times-BoldItalic": POLICE_GRAS_ITALIQUE,
}
_VERROU = threading.Lock()
_enregistree = False


def enregistrer() -> None:
    """Declare la famille Kikan aupres de ReportLab (une seule fois par processus ; <b> et <i> choisissent la bonne graisse)."""
    global _enregistree
    with _VERROU:
        if _enregistree:
            return
        for nom, fichier in _FICHIERS.items():
            pdfmetrics.registerFont(TTFont(nom, str(DOSSIER / fichier)))
        pdfmetrics.registerFontFamily(POLICE, normal=POLICE, bold=POLICE_GRAS, italic=POLICE_ITALIQUE, boldItalic=POLICE_GRAS_ITALIQUE)
        _enregistree = True


def feuille_de_styles():
    """getSampleStyleSheet() dont chaque style ecrit avec la police embarquee (meme taille, meme graisse)."""
    enregistrer()
    styles = getSampleStyleSheet()
    for style in styles.byName.values():
        nom = getattr(style, "fontName", None)
        if nom in _REMPLACEMENTS:
            style.fontName = _REMPLACEMENTS[nom]
    return styles


def style_tableau(commandes: list) -> TableStyle:
    """TableStyle dont les cellules ecrites en texte simple (hors Paragraph) utilisent aussi la police embarquee."""
    enregistrer()
    return TableStyle([("FONTNAME", (0, 0), (-1, -1), POLICE)] + list(commandes))


# Longueur affichee d'une cellule de tableau PDF : au-dela, la ligne pourrait depasser la hauteur d'une page (LayoutError).
# La valeur entiere reste dans les exports CSV et Excel.
CELLULE_MAX = 500


def _cellule(valeur, style: ParagraphStyle) -> Paragraph:
    texte = "" if valeur is None else str(valeur)
    if len(texte) > CELLULE_MAX:
        texte = texte[:CELLULE_MAX] + "[...]"
    return Paragraph(escape(texte), style)


def tableau_ajuste(entetes: list[str], lignes: list[list], largeurs: list[float], taille: float = 7) -> TableBalisee:
    """Tableau a colonnes de largeur fixe dont chaque cellule est un Paragraph echappe : le texte passe a la ligne, y
    compris un long mot sans espace (wordWrap CJK, coupure a n'importe quel caractere), au lieu de deborder de la page.
    Une ligne plus haute que la page se coupe entre deux pages (splitInRow) : une valeur historique hors bornes ne fait donc
    pas echouer la mise en page (LayoutError, puis 500)."""
    enregistrer()
    corps = ParagraphStyle("cellule", fontName=POLICE, fontSize=taille, leading=taille * 1.2, wordWrap="CJK")
    tete = ParagraphStyle("entete", parent=corps, textColor=colors.white)
    data = [[_cellule(e, tete) for e in entetes]] + [[_cellule(c, corps) for c in ligne] for ligne in lignes]
    return TableBalisee(data, repeatRows=1, colWidths=largeurs, hAlign="LEFT", splitInRow=1)
