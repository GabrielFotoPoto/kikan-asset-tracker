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

"""Extraction du texte d'une charte depuis son PDF normalise (lot P5-1, #166) : fonction pure, sans base.

Fichier ASCII strict : les caracteres non ASCII sont construits par chr()."""
import io

from reportlab.pdfgen import canvas

from app import charte

REMPLACEMENT = chr(0xFFFD)
PRIVE = chr(0xE000)
BIDI = chr(0x202A)
NUL = chr(0x00)


def _pdf_pages(textes):
    """PDF d'une page par element de `textes` (None = page dessinee sans texte)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for t in textes:
        if t is None:
            c.rect(100, 700, 50, 50)
        else:
            c.drawString(100, 750, t)
        c.showPage()
    c.save()
    return buf.getvalue()


def test_pdf_deux_pages_texte_complet_dans_l_ordre():
    r = charte.extraire_texte(_pdf_pages(["DEMO-ALPHA Verrouiller le poste.", "DEMO-BETA Ranger le materiel."]))
    assert r["statut"] == "complet"
    assert r["nb_pages"] == 2
    assert r["pages_sans_texte"] == []
    assert r["tronque"] is False
    assert [p["page"] for p in r["pages"]] == [1, 2]
    assert "DEMO-ALPHA" in r["pages"][0]["texte"]
    assert "DEMO-BETA" in r["pages"][1]["texte"]


def test_markdown_converti_texte_present():
    md = b"# Charte DEMO-TITRE\n\n- poste de travail\n- messagerie\n\n1. Premier\n2. Second\n"
    pdf, n = charte.markdown_to_pdf(md, "DEMO")
    r = charte.extraire_texte(pdf)
    assert r["statut"] == "complet" and r["nb_pages"] == n >= 1
    tout = "\n".join(p["texte"] for p in r["pages"])
    assert "DEMO-TITRE" in tout and "poste de travail" in tout and "Premier" in tout


def test_pdf_sans_couche_texte_statut_absent():
    r = charte.extraire_texte(_pdf_pages([None, None]))
    assert r["statut"] == "absent"
    assert charte.avertissement_sans_texte(r) is not None


def test_pdf_mixte_statut_partiel():
    r = charte.extraire_texte(_pdf_pages(["DEMO-ALPHA texte de la page 1", None]))
    assert r["statut"] == "partiel"
    assert r["pages_sans_texte"] == [2]
    assert charte.avertissement_sans_texte(r) is None


def test_pdf_illisible_trop_de_remplacements():
    r = charte._resultat_depuis_pages([REMPLACEMENT * 50 + "abc"])
    assert r["statut"] == "illisible"
    assert charte.avertissement_sans_texte(r) is not None
    r2 = charte._resultat_depuis_pages([PRIVE * 50 + "abc"])
    assert r2["statut"] == "illisible"
    r3 = charte._resultat_depuis_pages([REMPLACEMENT * 5 + "a" * 100])
    assert r3["statut"] == "complet"


def test_assainissement_controles_bidi_et_lignes():
    brut = "a" + NUL + BIDI + "b\r\nc\r\n\n\n\nd"
    r = charte._resultat_depuis_pages([brut])
    t = r["pages"][0]["texte"]
    assert NUL not in t and BIDI not in t
    assert "\r" not in t
    assert "a" in t and "b" in t and "d" in t
    assert "\n\n\n" not in t


def test_bornes_troncature():
    r = charte._resultat_depuis_pages(["x" * (charte.MAX_CHARS_PAGE + 5)])
    assert r["tronque"] is True
    assert len(r["pages"][0]["texte"]) <= charte.MAX_CHARS_PAGE
    r = charte._resultat_depuis_pages(["x" * 300_000, "y" * 300_000])
    assert r["tronque"] is True
    assert sum(len(p["texte"]) for p in r["pages"]) <= charte.MAX_CHARS_TOTAL
    r = charte._resultat_depuis_pages(["page %d" % i for i in range(charte.MAX_PAGES + 1)])
    assert r["tronque"] is True
    assert r["nb_pages"] == charte.MAX_PAGES
    assert len(r["pages"]) == charte.MAX_PAGES


def test_avertissement_seulement_sans_texte_utile():
    assert charte.avertissement_sans_texte(charte._resultat_depuis_pages(["ok " * 10])) is None
    assert charte.avertissement_sans_texte(charte._resultat_depuis_pages(["   "])) is not None


def test_pdf_reel_bornes_ne_changent_pas_les_octets():
    pdf = _pdf_pages(["DEMO-ALPHA", "DEMO-BETA"])
    avant = bytes(pdf)
    charte.extraire_texte(pdf)
    assert pdf == avant
