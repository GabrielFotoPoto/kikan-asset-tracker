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

"""Annexe de charte des PDF balises (lot P5-5b-2) : fusion AVANT balisage, pages d'annexe en Figure avec alternative, scellement.

La fusion de pages (pypdf) detruit la structure : l'ordre est recu, fusion, structure, scellement. Charte fictive DEMO, certificat jetable."""
import hashlib
import io

import pytest
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject

from app import charte, signing
from app.pdfgen import build_receipt
from test_pdf_balise import (MATERIEL, PNG_SIGNATURE, UTILISATEUR, _etat_signature, _noeuds, _roles,
                             certificats_jetables)  # noqa: F401  (fixture reutilisee)

TEXTE_CHARTE = "# Charte DEMO\n\n" + "\n\n".join(f"Article {i} : usage du materiel DEMO." for i in range(1, 60))


def _charte_demo() -> tuple[bytes, int]:
    return charte.markdown_to_pdf(TEXTE_CHARTE.encode(), "Charte DEMO")


def _recu_avec_annexe(charte_pdf: bytes, nb_pages: int, **extra) -> bytes:
    info = {"titre": "Charte DEMO", "version": "v3", "sha256": hashlib.sha256(charte_pdf).hexdigest(), "nb_pages": nb_pages}
    args = dict(user=UTILISATEUR, entite_nom="DEMO-ENTITE", assets=MATERIEL, signature_png=PNG_SIGNATURE,
                signataire="DEMO-PRENOM DEMO-NOM", charte_info=info, charte_pdf=charte_pdf)
    args.update(extra)
    return build_receipt(**args)


def test_annexe_fusionnee_puis_balisee_structure_presente():
    pdf_charte, nb = _charte_demo()
    assert nb >= 2
    pdf = _recu_avec_annexe(pdf_charte, nb)
    lecteur = PdfReader(io.BytesIO(pdf))
    racine = lecteur.trailer["/Root"]
    assert "/StructTreeRoot" in racine and racine["/Lang"] == "fr-FR" and bool(racine["/ViewerPreferences"]["/DisplayDocTitle"])
    assert len(lecteur.pages) >= 1 + nb
    figures = [e for r, e in _noeuds(pdf) if r == "Figure"]
    annexes = [f for f in figures if "Charte DEMO" in str(f["/Alt"])]
    assert len(annexes) == nb
    assert all("v3" in str(f["/Alt"]) and "application" in str(f["/Alt"]) for f in annexes)
    assert {int(lecteur.get_page_number(f["/Pg"].get_object())) for f in annexes} == set(range(len(lecteur.pages) - nb, len(lecteur.pages)))


def test_pages_de_la_charte_gardent_leur_texte_et_leur_rendu():
    pdfium = pytest.importorskip("pypdfium2")
    pdf_charte, nb = _charte_demo()
    pdf = _recu_avec_annexe(pdf_charte, nb)
    lecteur, source = PdfReader(io.BytesIO(pdf)), PdfReader(io.BytesIO(pdf_charte))
    premiere = len(lecteur.pages) - nb
    for i in range(nb):
        assert lecteur.pages[premiere + i].extract_text() == source.pages[i].extract_text()
    rendu = pdfium.PdfDocument(pdf)[premiere].render(scale=1.0).to_pil().tobytes()
    assert rendu == pdfium.PdfDocument(pdf_charte)[0].render(scale=1.0).to_pil().tobytes()


def test_la_charte_source_et_son_empreinte_ne_changent_pas():
    pdf_charte, nb = _charte_demo()
    avant = hashlib.sha256(pdf_charte).hexdigest()
    copie = bytes(pdf_charte)
    _recu_avec_annexe(pdf_charte, nb)
    assert pdf_charte == copie and hashlib.sha256(pdf_charte).hexdigest() == avant


def test_sans_annexe_comportement_inchange():
    pdf = build_receipt(user=UTILISATEUR, entite_nom=None, assets=MATERIEL, policy_text="Charte DEMO en texte")
    assert [r for r in _roles(pdf) if r == "Figure"] == []


def test_annexe_sans_annotation_meme_si_la_charte_en_porte(tmp_path):
    """Les liens sont retires au depot (charte.normalize_pdf) ; en defense, la copie annexee n'en garde aucun (PDF/UA l'exige balise)."""
    from pypdf import PdfWriter
    pdf_charte, nb = _charte_demo()
    ecrivain = PdfWriter(clone_from=io.BytesIO(pdf_charte))
    lien = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
                             NameObject("/Rect"): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(10), NumberObject(10)])})
    ecrivain.pages[0][NameObject("/Annots")] = ArrayObject([ecrivain._add_object(lien)])
    tampon = io.BytesIO()
    ecrivain.write(tampon)
    assert "/Annots" in PdfReader(io.BytesIO(tampon.getvalue())).pages[0]
    lecteur = PdfReader(io.BytesIO(_recu_avec_annexe(tampon.getvalue(), nb)))
    assert all("/Annots" not in p for p in lecteur.pages)


def test_scellement_apres_annexe_signature_valide_et_structure_couverte(certificats_jetables):  # noqa: F811
    pdf_charte, nb = _charte_demo()
    balise = _recu_avec_annexe(pdf_charte, nb)
    scelle = signing.seal_pdf(balise, reason="Remise de materiel", name="DEMO-PRENOM DEMO-NOM")
    assert scelle.startswith(balise)
    etat = _etat_signature(scelle)
    assert etat.intact and etat.valid and etat.trusted and str(etat.modification_level).endswith("NONE")
    assert "/StructTreeRoot" in PdfReader(io.BytesIO(scelle)).trailer["/Root"]
    altere = scelle.replace(b"/S /Figure", b"/S /Fig_re", 1)
    assert altere != scelle and not _etat_signature(altere).intact


# --- chartes hostiles (second avis securite) ---

def _charte_de_pages_vides(n: int) -> bytes:
    from pypdf import PdfWriter
    ecrivain = PdfWriter()
    for _ in range(n):
        ecrivain.add_blank_page(595, 842)               # page legale sans flux /Contents
    tampon = io.BytesIO()
    ecrivain.write(tampon)
    return tampon.getvalue()


def test_page_de_charte_sans_contenu_ne_plante_pas(certificats_jetables):  # noqa: F811
    pdf_charte = _charte_de_pages_vides(1)
    assert "/Contents" not in PdfReader(io.BytesIO(pdf_charte)).pages[0]
    balise = _recu_avec_annexe(pdf_charte, 1)
    assert sum(1 for r, _ in _noeuds(balise) if r == "Figure") >= 2
    assert _etat_signature(signing.seal_pdf(balise, reason="Remise DEMO")).intact


def test_charte_de_soixante_pages_toutes_en_figure():
    pdf_charte = _charte_de_pages_vides(60)
    pdf = _recu_avec_annexe(pdf_charte, 60)
    alternatives = [str(e["/Alt"]) for r, e in _noeuds(pdf) if r == "Figure" and "Charte DEMO" in str(e["/Alt"])]
    assert len(alternatives) == 60 and "page 60 sur 60" in alternatives[-1]


def test_charte_dont_le_titre_porte_du_markup_reste_du_texte():
    pdf_charte, nb = _charte_demo()
    info_titre = "<b>DEMO</b> & <unclosed"
    pdf = build_receipt(user=UTILISATEUR, entite_nom=None, assets=MATERIEL, charte_pdf=pdf_charte,
                        charte_info={"titre": info_titre, "version": "v<1>", "sha256": "0" * 64, "nb_pages": nb})
    alts = [str(e["/Alt"]) for r, e in _noeuds(pdf) if r == "Figure"]
    assert any(info_titre in a and "v<1>" in a for a in alts)
    assert "<b>DEMO</b>" in PdfReader(io.BytesIO(pdf)).pages[0].extract_text()


def test_charte_avec_texte_markup_garde_son_texte_dans_l_annexe():
    brut = ("# DEMO <b>gras</b> & <i>\n\nTexte avec <font size=1>balise</font> et & esperluette").encode()
    pdf_charte, nb = charte.markdown_to_pdf(brut, "Charte DEMO")
    pdf = _recu_avec_annexe(pdf_charte, nb)
    lecteur = PdfReader(io.BytesIO(pdf))
    assert lecteur.pages[-1].extract_text() == PdfReader(io.BytesIO(pdf_charte)).pages[-1].extract_text()
