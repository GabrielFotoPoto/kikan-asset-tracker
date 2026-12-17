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

"""Balisage PDF/UA des accuses de remise, d'echange et de restitution (app/pdf_balise.py, pdfgen.build_receipt).

Controles pypdf sur les cles /StructTreeRoot, /MarkInfo, /Lang, /DisplayDocTitle et sur l'arbre de structure ; puis scellement
PAdES reel (certificat jetable) : signature intacte, structure couverte, rendu et empreintes inchanges. Donnees DEMO-* fictives."""
import io
import types

import pytest
from PIL import Image
from pypdf import PdfReader

from app import signing
from app.pdfgen import build_receipt

E_AIGU = chr(0xE9)


def _png(taille=(120, 40)) -> bytes:
    tampon = io.BytesIO()
    Image.new("RGBA", taille, (0, 0, 0, 255)).save(tampon, "PNG")
    return tampon.getvalue()


PNG_SIGNATURE = _png()
UTILISATEUR = {"nom": "DEMO-NOM", "prenom": "DEMO-PRENOM", "matricule": "DEMO-001"}
MATERIEL = [{"type": "Portable", "marque": "DEMO", "modele": "M1", "numero_serie": "DEMO-SN-1", "identifiant_interne": "DEMO-INT-1"}]
ACCES = [{"application": "DEMO-APP", "niveau": "lecture"}]


def _recu(**extra) -> bytes:
    args = dict(user=UTILISATEUR, entite_nom="DEMO-ENTITE", assets=MATERIEL, acces=ACCES, signature_png=PNG_SIGNATURE,
                signataire="DEMO-PRENOM DEMO-NOM", temoin="demo.informatique")
    args.update(extra)
    return build_receipt(**args)


def _noeuds(pdf: bytes) -> list[tuple[str, dict]]:
    """Parcours en profondeur de l'arbre de structure : liste (role, element) dans l'ordre de lecture."""
    racine = PdfReader(io.BytesIO(pdf)).trailer["/Root"]["/StructTreeRoot"]
    sortie = []

    def descendre(elem):
        elem = elem.get_object()
        if "/S" in elem:
            sortie.append((str(elem["/S"])[1:], elem))
        enfants = elem.get("/K")
        if isinstance(enfants, list) or hasattr(enfants, "__iter__") and not isinstance(enfants, (int, dict)):
            for e in enfants:
                if hasattr(e.get_object(), "get") and "/S" in e.get_object():
                    descendre(e)
        elif enfants is not None and hasattr(enfants.get_object(), "get") and "/S" in enfants.get_object():
            descendre(enfants)

    descendre(racine["/K"])
    return sortie


def _roles(pdf: bytes) -> list[str]:
    roles = [r for r, _ in _noeuds(pdf)]
    assert roles[0] == "Document"
    return roles[1:]


# --- cles de catalogue ---

def test_cles_pdf_ua_presentes():
    racine = PdfReader(io.BytesIO(_recu())).trailer["/Root"]
    assert "/StructTreeRoot" in racine
    assert bool(racine["/MarkInfo"]["/Marked"])
    assert racine["/Lang"] == "fr-FR"
    assert bool(racine["/ViewerPreferences"]["/DisplayDocTitle"])
    assert b"pdfuaid:part" in racine["/Metadata"].get_object().get_data()


@pytest.mark.parametrize("kind,titre", [("remise", "Accus\u00e9 de remise"), ("restitution", "Accus\u00e9 de restitution"),
                                        ("echange", "Accus\u00e9 d'\u00e9change")])
def test_les_trois_gabarits_sont_balises(kind, titre):
    pdf = _recu(kind=kind, title=titre, restitues=MATERIEL if kind == "echange" else None)
    lecteur = PdfReader(io.BytesIO(pdf))
    assert "/StructTreeRoot" in lecteur.trailer["/Root"]
    assert lecteur.metadata.title == titre
    assert _roles(pdf)[0] == "H1"


# --- structure ---

def test_titre_puis_identite_puis_tableaux_puis_declaration():
    roles = _roles(_recu())
    assert roles[0] == "H1"
    assert roles.index("P") < roles.index("Table")
    assert roles.count("Table") == 2 and roles.count("H2") == 1          # materiel + acces ; titre H2 des acces
    assert roles[-1] == "Figure" or "Figure" in roles


def test_en_tete_de_tableau_avant_cellules_avec_portee_colonne():
    noeuds = _noeuds(_recu())
    tables = [e for r, e in noeuds if r == "Table"]
    assert len(tables) == 2
    for table in tables:
        premiere = table["/K"][0].get_object()
        assert str(premiere["/S"]) == "/TR"
        assert all(str(c.get_object()["/S"]) == "/TH" for c in premiere["/K"])
        assert all(str(c.get_object()["/A"]["/Scope"]) == "/Column" for c in premiere["/K"])
        autres = [str(c.get_object()["/S"]) for tr in table["/K"][1:] for c in tr.get_object()["/K"]]
        assert autres and set(autres) == {"/TD"}


def test_signature_manuscrite_est_une_figure_avec_alternative():
    figures = [e for r, e in _noeuds(_recu()) if r == "Figure"]
    assert len(figures) == 1
    assert "signature" in str(figures[0]["/Alt"]).lower()


def test_sans_signature_manuscrite_pas_de_figure():
    assert "Figure" not in _roles(_recu(signature_png=None))


def test_logo_decoratif_n_est_pas_dans_la_structure():
    logo = _png((200, 60))
    pdf = _recu(template={"logo": logo, "organisation": "DEMO-ORG", "mentions": "", "pied": ""}, signature_png=None)
    assert "Figure" not in _roles(pdf)


def test_tableau_long_coupe_sur_plusieurs_pages_garde_une_seule_table_et_un_seul_en_tete():
    materiel = [dict(MATERIEL[0], numero_serie=f"DEMO-SN-{i}") for i in range(90)]
    pdf = _recu(assets=materiel)
    lecteur = PdfReader(io.BytesIO(pdf))
    assert len(lecteur.pages) > 1
    tables = [e for r, e in _noeuds(pdf) if r == "Table"]
    assert len(tables) == 2
    lignes = tables[0]["/K"]
    assert len(lignes) == 91                                       # 1 en-tete + 90 lignes, en-tete repete non duplique
    assert sum(1 for tr in lignes if str(tr.get_object()["/K"][0].get_object()["/S"]) == "/TH") == 1


def test_chaque_contenu_marque_a_un_parent_dans_l_arbre_des_parents():
    lecteur = PdfReader(io.BytesIO(_recu(assets=[dict(MATERIEL[0])] * 60)))
    racine = lecteur.trailer["/Root"]["/StructTreeRoot"]
    nums = racine["/ParentTree"]["/Nums"]
    assert len(nums) % 2 == 0 and racine["/ParentTreeNextKey"] == len(lecteur.pages)
    for i, page in enumerate(lecteur.pages):
        assert page["/StructParents"] == i and page["/Tabs"] == "/S"
    for i in range(0, len(nums), 2):
        assert all(e is not None for e in nums[i + 1].get_object())


def test_texte_reste_extractible_et_accentue():
    texte = PdfReader(io.BytesIO(_recu(title="Accus" + E_AIGU + " de remise"))).pages[0].extract_text()
    assert "DEMO-NOM" in texte and "Accus" + E_AIGU in texte


# --- non-regression visuelle ---

def test_rendu_identique_au_pixel_avec_ou_sans_balisage(monkeypatch):
    import datetime
    from reportlab.platypus import SimpleDocTemplate
    from app import pdfgen
    pdfium = pytest.importorskip("pypdfium2")
    instant = datetime.datetime(2026, 12, 4, 10, 0)
    balise = _recu(signed_at=instant)

    class DocSansStructure(SimpleDocTemplate):
        etat = types.SimpleNamespace(racine=None)
    monkeypatch.setattr(pdfgen, "DocBalise", DocSansStructure)
    monkeypatch.setattr(pdfgen, "ajouter_structure", lambda pdf, *a, **k: pdf)
    brut = _recu(signed_at=instant)
    assert "/StructTreeRoot" not in PdfReader(io.BytesIO(brut)).trailer["/Root"]

    def pixels(pdf):
        return pdfium.PdfDocument(pdf)[0].render(scale=1.5).to_pil().tobytes()
    assert pixels(brut) == pixels(balise)


# --- scellement PAdES : structure couverte, signature et empreinte inchangees ---

@pytest.fixture
def certificats_jetables(monkeypatch, tmp_path):
    dossier = tmp_path / "certs"
    from aide_scellement import preparer_secrets
    cle, phrase = preparer_secrets(tmp_path / "secrets")
    monkeypatch.setattr(signing, "CERT_DIR", str(dossier))
    monkeypatch.setattr(signing, "KEY_PATH", str(cle))
    monkeypatch.setattr(signing, "KEY_PASSPHRASE_FILE", str(phrase))
    monkeypatch.setattr(signing, "CERT_PATH", str(dossier / "kikan-cert.pem"))
    monkeypatch.setattr(signing, "CHAIN_PATH", str(dossier / "kikan-chain.pem"))
    monkeypatch.setattr(signing, "TSA_URL", None)


def _etat_signature(pdf: bytes):
    from pyhanko.keys import load_cert_from_pemder
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    racine = load_cert_from_pemder(signing.CERT_PATH)
    signature = PdfFileReader(io.BytesIO(pdf)).embedded_signatures[0]
    return validate_pdf_signature(signature, ValidationContext(trust_roots=[racine], allow_fetching=False))


def test_scellement_du_pdf_balise_signature_valide_et_structure_couverte(certificats_jetables):
    balise = _recu()
    scelle = signing.seal_pdf(balise, reason="Remise de materiel", name="DEMO-PRENOM DEMO-NOM")
    assert scelle.startswith(balise)                       # mise a jour incrementale : octets balises repris tels quels
    etat = _etat_signature(scelle)
    assert etat.intact and etat.valid and etat.trusted
    assert str(etat.coverage).endswith("ENTIRE_FILE") and str(etat.modification_level).endswith("NONE")
    racine = PdfReader(io.BytesIO(scelle)).trailer["/Root"]
    assert "/StructTreeRoot" in racine and racine["/Lang"] == "fr-FR" and bool(racine["/MarkInfo"]["/Marked"])


def test_alteration_de_la_structure_apres_scellement_est_detectee(certificats_jetables):
    scelle = signing.seal_pdf(_recu(), reason="Remise de materiel")
    assert _etat_signature(scelle).intact
    assert scelle.count(b"/H1") >= 1
    altere = scelle.replace(b"/S /H1", b"/S /H2", 1)
    assert altere != scelle and len(altere) == len(scelle)
    assert not _etat_signature(altere).intact


def test_la_signature_reste_pades_apres_balisage(certificats_jetables):
    scelle = signing.seal_pdf(_recu(), reason="Remise de materiel")
    from pyhanko.pdf_utils.reader import PdfFileReader
    champ = PdfFileReader(io.BytesIO(scelle)).embedded_signatures[0]
    assert champ.sig_field.get("/V").get_object()["/SubFilter"] == "/ETSI.CAdES.detached"          # PAdES inchange


# --- garde de version ReportLab, titre hostile, documents non balises ---

def test_garde_de_version_reportlab_attributs_utilises():
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Table
    canvas = Canvas(io.BytesIO())
    assert isinstance(canvas._code, list)                          # attribut prive utilise pour le marquage BDC/EMC
    assert "renderCB" in Table.__init__.__code__.co_varnames       # rappel officiel de table
    assert hasattr(Table, "_cellvalues") or "_cellvalues" in Table([["x"]]).__dict__


def test_titre_avec_caracteres_xml_ne_casse_ni_le_xmp_ni_le_pdf():
    titre = "Accus<&>\"DEMO\""
    pdf = _recu(title=titre)
    xmp = PdfReader(io.BytesIO(pdf)).trailer["/Root"]["/Metadata"].get_object().get_data()
    assert b"Accus&lt;&amp;&gt;" in xmp and b"Accus<&>" not in xmp
    assert PdfReader(io.BytesIO(pdf)).metadata.title == titre


def test_document_non_balise_garde_son_en_tete_sans_structure():
    from reportlab.platypus import SimpleDocTemplate
    from app.polices_pdf import feuille_de_styles
    from app.pdf_template import header_flowables
    tampon = io.BytesIO()
    SimpleDocTemplate(tampon).build(header_flowables({"logo": _png(), "organisation": "DEMO-ORG"}, feuille_de_styles()))
    racine = PdfReader(io.BytesIO(tampon.getvalue())).trailer["/Root"]
    assert "/StructTreeRoot" not in racine and "DEMO-ORG" in PdfReader(io.BytesIO(tampon.getvalue())).pages[0].extract_text()


# --- entrees hostiles (second avis securite) ---

@pytest.mark.parametrize("titre", ["<b>DEMO</b> <i>&", "A < B & C", "<para><unclosed", "<font size=99999>X</font>"])
def test_titre_avec_markup_est_affiche_tel_quel_sans_planter(titre):
    pdf = _recu(title=titre)
    texte = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert titre.replace("\n", " ")[:6] in texte
    assert PdfReader(io.BytesIO(pdf)).metadata.title == titre


def test_materiel_avec_markup_reste_du_texte():
    hostile = dict(MATERIEL[0], modele="<b>M&1</b> <unclosed", marque="A < B")
    texte = PdfReader(io.BytesIO(_recu(assets=[hostile]))).pages[0].extract_text()
    assert "<b>M&1</b>" in texte and "A < B" in texte


def test_garde_de_version_pypdf_api_privee_utilisee():
    from pypdf import PdfWriter
    ecrivain = PdfWriter()
    ecrivain.add_blank_page(100, 100)
    assert callable(getattr(ecrivain, "_add_object", None))
    assert getattr(ecrivain, "_root_object", None) is not None
    assert ecrivain.pages[0].indirect_reference is not None
