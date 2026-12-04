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
"""Texte extrait de la charte (RGAA 1.1 et 1.8) : fonction pure `charte.extraire_texte` et route GET /policies/{id}/texte.

Le texte est recalcule a chaque lecture depuis le PDF normalise deja stocke : rien n'est ecrit, l'empreinte et le PDF
scelle restent identiques. Sans base ni stockage reel ; chartes fictives DEMO-*. ASCII uniquement.
"""
import io
import os
import secrets
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException, Response  # noqa: E402
from PIL import Image  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from app import charte, filestore  # noqa: E402
from app.models import Policy  # noqa: E402
from app.routers import policies as route_policies  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402


def _pdf(pages: list[list[str] | None]) -> bytes:
    """PDF fictif : une liste de lignes par page, None pour une page image seule (aucune couche texte)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for lignes in pages:
        if lignes is None:
            c.drawImage(ImageReader(Image.new("RGB", (60, 60), (200, 40, 40))), 72, 600, 120, 120)
        else:
            for i, ligne in enumerate(lignes):
                c.drawString(72, 780 - 16 * i, ligne)
        c.showPage()
    c.save()
    return buf.getvalue()


def _normalise(pdf: bytes) -> bytes:
    return charte.normalize_pdf(pdf, "DEMO charte")[0]


# --- extraire_texte : pages et ordre ---

def test_deux_pages_retrouvees_dans_l_ordre():
    r = charte.extraire_texte(_normalise(_pdf([["DEMO-ALPHA Verrouiller le poste."], ["DEMO-BETA Ranger le materiel."]])))
    assert r["statut"] == "complet" and r["nb_pages"] == 2 and r["tronque"] is False and r["pages_sans_texte"] == []
    assert [p["page"] for p in r["pages"]] == [1, 2]
    assert "DEMO-ALPHA Verrouiller le poste." in r["pages"][0]["texte"]
    assert "DEMO-BETA Ranger le materiel." in r["pages"][1]["texte"]
    assert "DEMO-BETA" not in r["pages"][0]["texte"]


def test_texte_hors_de_la_page_ignore():
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawString(72, 700, "DEMO-VISIBLE dans la page, texte assez long.")
    c.drawString(-400, 700, "DEMO-HORS-PAGE")
    c.showPage()
    c.save()
    texte = charte.extraire_texte(buf.getvalue())["pages"][0]["texte"]
    assert "DEMO-VISIBLE" in texte and "DEMO-HORS-PAGE" not in texte


def test_markdown_converti_titres_et_liste_presents():
    md = b"# DEMO Charte\n\nParagraphe DEMO-MD un.\n\n- DEMO-ITEM-UN\n- DEMO-ITEM-DEUX\n"
    _fmt, pdf, _n = charte.normalize("charte.md", md, "DEMO charte")
    texte = charte.extraire_texte(pdf)["pages"][0]["texte"]
    for attendu in ("DEMO Charte", "DEMO-MD", "DEMO-ITEM-UN", "DEMO-ITEM-DEUX"):
        assert attendu in texte


# --- statuts ---

def test_pdf_sans_couche_texte_est_absent():
    r = charte.extraire_texte(_normalise(_pdf([None, None])))
    assert r["statut"] == "absent" and r["nb_pages"] == 2
    assert all(p["texte"] == "" for p in r["pages"])


def test_pdf_mixte_est_partiel_avec_la_liste_des_pages_vides():
    r = charte.extraire_texte(_normalise(_pdf([["DEMO page une avec assez de texte."], None, ["DEMO page trois avec texte."]])))
    assert r["statut"] == "partiel" and r["pages_sans_texte"] == [2]
    assert r["pages"][1]["texte"] == ""


def test_moins_de_20_caracteres_utiles_est_absent():
    assert charte.analyser_texte(["abc  \n def", ""])["statut"] == "absent"
    assert charte.analyser_texte(["a" * 20])["statut"] == "complet"


def test_caracteres_de_remplacement_ou_zone_privee_sont_illisibles():
    assert charte.analyser_texte(["ab" * 20 + "\ufffd" * 10])["statut"] == "illisible"
    assert charte.analyser_texte(["ab" * 20 + "\ue001" * 10])["statut"] == "illisible"
    assert charte.analyser_texte(["ab" * 50 + "\ufffd"])["statut"] == "complet"


# --- assainissement ---

def test_controles_et_bidirectionnels_retires():
    brut = "a\x00b\x07c\u202ed\u2066e\u2069f\u200bg\tx\r\ny\rz"
    assert charte.assainir_texte(brut) == "abcdef\u200bg\tx\ny\nz"


def test_suites_de_lignes_vides_reduites_et_rien_d_autre_reecrit():
    assert charte.assainir_texte("a\n\n\n\n\n\nb") == "a\n\n\nb"
    assert charte.assainir_texte("  com-\nposant  ") == "com-\nposant"  # pas de cesure recollee


def test_texte_assaini_dans_la_reponse(monkeypatch):
    monkeypatch.setattr(charte, "_textes_pages", lambda _pdf: (["DEMO\x00 texte\u202e long assez ici."], 1))
    assert charte.extraire_texte(b"x")["pages"][0]["texte"] == "DEMO texte long assez ici."


# --- bornes ---

def test_plus_de_60_pages_est_tronque():
    r = charte.extraire_texte(_pdf([["DEMO page %d avec du texte." % i] for i in range(61)]))
    assert r["nb_pages"] == 61 and len(r["pages"]) == charte.MAX_PAGES and r["tronque"] is True


def test_page_de_plus_de_20000_caracteres_est_tronquee():
    r = charte.analyser_texte(["x" * 20_001, "DEMO suite"])
    assert r["tronque"] is True and len(r["pages"][0]["texte"]) == charte.TEXTE_MAX_CARS_PAGE


def test_total_borne_a_400000_caracteres():
    r = charte.analyser_texte(["x" * 20_000] * 21)
    assert r["tronque"] is True
    assert sum(len(p["texte"]) for p in r["pages"]) == charte.TEXTE_MAX_CARS_TOTAL
    assert r["pages"][-1]["texte"] == ""


def test_sous_les_bornes_pas_de_troncature():
    assert charte.analyser_texte(["x" * 20_000] * 2)["tronque"] is False


def test_pdf_illisible_leve_une_erreur_neutre():
    with pytest.raises(charte.CharteError) as e:
        charte.extraire_texte(b"%PDF-1.4 pas un vrai pdf")
    assert str(e.value) == "Texte de la charte indisponible."


# --- route GET /policies/{id}/texte ---

class SessionFactice:
    def __init__(self, *policies):
        self.policies = {p.id: p for p in policies}
        self.ecritures = []

    def get(self, _modele, ident):
        return self.policies.get(ident)

    def add(self, obj):
        self.ecritures.append(obj)

    commit = flush = delete = add


def _policy(pdf: bytes, ident=7, entite_id=None, fichier_ref="local:chartes/7/charte.pdf") -> Policy:
    return Policy(
        id=ident, version="1", titre="DEMO charte", entite_id=entite_id, format_source="pdf", statut="active",
        sha256=filestore.sha256_hex(pdf), source_sha256="0" * 64, source_nom="demo.pdf", nb_pages=2,
        fichier_ref=fichier_ref, source_ref="local:chartes/7/origine.pdf", depose_par="zz_demo",
        depose_le=datetime(2026, 12, 4), date_version=datetime(2026, 12, 4).date())


def _lire(monkeypatch, octets):
    lus = []

    def lecture(ref):
        lus.append(ref)
        return octets
    monkeypatch.setattr(route_policies, "read_document", lecture)
    return lus


def _appel(session, scope=GLOBAL, ident=7):
    reponse = Response()
    corps = route_policies.texte_charte(ident, reponse, session, scope)
    return corps, reponse


def test_route_texte_200_avec_empreinte_de_la_charte(monkeypatch):
    pdf = _normalise(_pdf([["DEMO-ALPHA Verrouiller le poste."], ["DEMO-BETA Ranger le materiel."]]))
    p = _policy(pdf)
    lus = _lire(monkeypatch, pdf)
    corps, reponse = _appel(SessionFactice(p))
    assert list(corps) == ["policy_id", "sha256", "nb_pages", "statut", "pages_sans_texte", "tronque", "pages"]
    assert corps["policy_id"] == 7 and corps["sha256"] == p.sha256 and corps["statut"] == "complet"
    assert "DEMO-BETA" in corps["pages"][1]["texte"]
    assert reponse.headers["cache-control"] == "private, no-store"
    assert lus == [p.fichier_ref]  # jamais source_ref : le fichier d'origine n'est pas lu


def test_route_texte_ne_modifie_ni_empreinte_ni_fichier_ni_base(monkeypatch):
    pdf = _normalise(_pdf([["DEMO-ALPHA Verrouiller le poste."]]))
    p = _policy(pdf)
    avant = (p.sha256, p.source_sha256, p.fichier_ref, p.source_ref, p.nb_pages)
    session = SessionFactice(p)
    _lire(monkeypatch, pdf)
    ecrits = []
    monkeypatch.setattr(route_policies, "store_document", lambda *a, **k: ecrits.append(a))
    monkeypatch.setattr(route_policies, "delete_document", lambda *a, **k: ecrits.append(a))
    _appel(session)
    assert (p.sha256, p.source_sha256, p.fichier_ref, p.source_ref, p.nb_pages) == avant
    assert session.ecritures == [] and ecrits == []
    assert filestore.sha256_hex(pdf) == p.sha256  # les octets lus n'ont pas bouge


def test_route_texte_fichier_altere_donne_500_comme_page_image(monkeypatch):
    pdf = _normalise(_pdf([["DEMO texte de la charte, assez long."]]))
    p = _policy(pdf)
    _lire(monkeypatch, pdf + b"\n%altere")
    with pytest.raises(HTTPException) as e:
        _appel(SessionFactice(p))
    assert e.value.status_code == 500
    with pytest.raises(HTTPException) as e2:
        route_policies.page_image(7, 1, SessionFactice(p), GLOBAL)
    assert (e2.value.status_code, e2.value.detail) == (e.value.status_code, e.value.detail)


def test_route_texte_404_identique_inexistante_hors_perimetre_sans_fichier(monkeypatch):
    pdf = _normalise(_pdf([["DEMO texte de la charte, assez long."]]))
    _lire(monkeypatch, pdf)
    autre_entite = _policy(pdf, ident=8, entite_id=99)
    sans_fichier = _policy(pdf, ident=9, fichier_ref=None)
    session = SessionFactice(autre_entite, sans_fichier)
    restreint = Scope(False, ids=frozenset({1}))
    reponses = []
    for ident, scope in ((404, restreint), (8, restreint), (9, GLOBAL)):
        with pytest.raises(HTTPException) as e:
            _appel(session, scope, ident)
        reponses.append((e.value.status_code, e.value.detail))
    assert reponses == [(404, "Charte introuvable")] * 3


def test_route_texte_charte_globale_et_parente_lisibles(monkeypatch):
    pdf = _normalise(_pdf([["DEMO texte de la charte, assez long."]]))
    _lire(monkeypatch, pdf)
    globale = _policy(pdf, ident=7, entite_id=None)
    parente = _policy(pdf, ident=8, entite_id=5)
    session = SessionFactice(globale, parente)
    scope = Scope(False, ids=frozenset({6}), ancestors=frozenset({5}))
    assert _appel(session, scope, 7)[0]["statut"] == "complet"
    assert _appel(session, scope, 8)[0]["statut"] == "complet"


def test_route_texte_erreur_pdfium_donne_500_neutre(monkeypatch):
    p = _policy(b"%PDF-1.4 vide")
    _lire(monkeypatch, b"%PDF-1.4 vide")
    with pytest.raises(HTTPException) as e:
        _appel(SessionFactice(p))
    assert (e.value.status_code, e.value.detail) == (500, "Texte de la charte indisponible")


# --- le PDF scelle ne change pas ---

def test_pdf_annexe_identique_octet_pour_octet_apres_extraction():
    charte_pdf = _normalise(_pdf([["DEMO-ALPHA Verrouiller le poste."], ["DEMO-BETA Ranger le materiel."]]))
    recu = _pdf([["DEMO recu de remise"]])
    avant_charte = bytes(charte_pdf)
    annexe_avant = charte.append_annex(recu, charte_pdf)
    charte.extraire_texte(charte_pdf)
    assert charte_pdf == avant_charte
    assert charte.append_annex(recu, charte_pdf) == annexe_avant


# --- avertissement de depot ---

def test_avertissement_de_depot_pour_pdf_sans_texte_et_pas_pour_un_pdf_normal():
    assert charte.avertissement_depot(_normalise(_pdf([["DEMO-ALPHA Verrouiller le poste, texte normal."]]))) is None
    msg = charte.avertissement_depot(_normalise(_pdf([None])))
    assert msg.startswith("Ce PDF ne contient pas de texte s\u00e9lectionnable")
    assert "lecteur d'\u00e9cran" in msg and "Markdown" in msg
    assert charte.avertissement_depot(_normalise(_pdf([["DEMO page une avec assez de texte."], None]))) is not None


def test_avertissement_de_depot_ne_bloque_jamais():
    assert charte.avertissement_depot(b"pas un pdf") is None
