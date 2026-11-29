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

"""Police embarquee des PDF (app/polices_pdf.py) : caracteres francais et d'Europe centrale presents dans la police, police
embarquee dans le PDF, texte extrait identique au texte ecrit. Caracteres non ASCII construits par chr() (fichier ASCII)."""
import io

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

from app.polices_pdf import POLICE, POLICE_GRAS, enregistrer, feuille_de_styles, style_tableau

E_AIGU_MAJ, E_AIGU, OE, APOS, L_BARRE, S_VIRGULE, ESPACE_FINE, EURO = (
    chr(0xC9), chr(0xE9), chr(0x153), chr(0x2019), chr(0x141), chr(0x218), chr(0x202F), chr(0x20AC))
TEXTE = (E_AIGU_MAJ + "valu" + E_AIGU + "e, " + OE + "uvre, l" + APOS + "acc" + chr(0xE8) + "s, " + L_BARRE + "ukasz, "
         + S_VIRGULE + "tefan, 12" + ESPACE_FINE + "h, 30" + ESPACE_FINE + EURO)


def _pdf(flowables) -> bytes:
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, invariant=1).build(flowables)
    return buf.getvalue()


@pytest.mark.parametrize("c", list(TEXTE))
def test_chaque_caractere_a_son_glyphe(c):
    enregistrer()
    assert ord(c) in pdfmetrics.getFont(POLICE).face.charToGlyph


def test_feuille_de_styles_sur_la_police_embarquee():
    styles = feuille_de_styles()
    assert styles["Normal"].fontName == POLICE
    assert styles["Title"].fontName == POLICE_GRAS
    assert all(not s.fontName.startswith(("Helvetica", "Times")) for s in styles.byName.values() if hasattr(s, "fontName"))


def test_pdf_embarque_la_police_et_garde_le_texte():
    styles = feuille_de_styles()
    table = Table([["Mat" + E_AIGU + "riel", TEXTE]])
    table.setStyle(style_tableau([]))
    data = _pdf([Paragraph(TEXTE, styles["Normal"]), Paragraph("<b>" + TEXTE + "</b>", styles["Normal"]), table])
    assert b"/FontFile2" in data          # police TrueType embarquee (sous-ensemble)
    # ReportLab declare toujours Helvetica comme police initiale du canevas (ressource F1), meme sans texte : pas de controle ici.
    texte = "".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)
    sans_espaces = "".join(texte.split())
    assert "".join(TEXTE.split()).replace(ESPACE_FINE, "") in sans_espaces.replace(ESPACE_FINE, "")
    assert "Mat" + E_AIGU + "riel" in texte
