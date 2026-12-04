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
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException, Response, UploadFile  # noqa: E402
from PIL import Image  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from app import charte, filestore, pdf_balise  # noqa: E402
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
        self.fermee = False

    def get(self, _modele, ident):
        return self.policies.get(ident)

    def add(self, obj):
        self.ecritures.append(obj)

    commit = flush = delete = add

    def close(self):
        self.fermee = True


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
    annexe_avant = pdf_balise.fusionner(recu, charte_pdf)
    charte.extraire_texte(charte_pdf)
    assert charte_pdf == avant_charte
    assert pdf_balise.fusionner(recu, charte_pdf)[0] == annexe_avant[0]


# --- avertissement de depot ---

def test_avertissement_de_depot_pour_pdf_sans_texte_et_pas_pour_un_pdf_normal():
    assert charte.avertissement_depot(_normalise(_pdf([["DEMO-ALPHA Verrouiller le poste, texte normal."]]))) is None
    msg = charte.avertissement_depot(_normalise(_pdf([None])))
    assert msg.startswith("Ce PDF ne contient pas de texte s\u00e9lectionnable")
    assert "lecteur d'\u00e9cran" in msg and "Markdown" in msg
    assert charte.avertissement_depot(_normalise(_pdf([["DEMO page une avec assez de texte."], None]))) is not None


def test_avertissement_de_depot_ne_bloque_jamais():
    assert charte.avertissement_depot(b"pas un pdf") is None


# --- caracteres directionnels implicites, substituts isoles (U+061C, U+200E, U+200F) ---

def test_marques_directionnelles_implicites_retirees():
    marques = chr(0x061c) + chr(0x200e) + chr(0x200f)
    assert charte.assainir_texte("a" + marques + "b" + marques) == "ab"


def test_substituts_isoles_retires_pour_que_le_json_reste_encodable():
    texte = charte.assainir_texte("a" + chr(0xd800) + "b" + chr(0xdfff))
    assert texte == "ab"
    texte.encode("utf-8")


# --- zone visible : le texte hors du cadre de recadrage est ignore ---

def test_texte_hors_du_cadre_de_recadrage_ignore():
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setCropBox((0, 0, 300, 842))
    c.drawString(72, 700, "DEMO-DANS-LE-CADRE visible.")
    c.drawString(400, 700, "DEMO-HORS-CADRE masque.")
    c.showPage()
    c.save()
    texte = charte.extraire_texte(buf.getvalue())["pages"][0]["texte"]
    assert "DEMO-DANS-LE-CADRE" in texte and "DEMO-HORS-CADRE" not in texte


# --- budget : taille, delai, saturation, environnement, verrou PDFium ---

@pytest.fixture
def dossier():
    """Dossier temporaire du systeme (le dossier temporaire de pytest n'est pas toujours accessible en ecriture)."""
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)


def _script(dossier, code):
    chemin = dossier / "faux_worker.py"
    chemin.write_text(code, encoding="ascii")
    return chemin


def test_pdf_volumineux_refuse_avant_toute_extraction(monkeypatch):
    monkeypatch.setattr(charte, "MAX_PDF_NORMALISE_BYTES", 100)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("sous-processus lance pour un PDF trop gros"))
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]) + b"x" * 200)


def test_delai_depasse_arrete_le_sous_processus(monkeypatch, dossier):
    pidfile = dossier / "pid.txt"
    faux = _script(dossier, "import os, time\nopen(%r, 'w').write(str(os.getpid()))\ntime.sleep(60)\n" % str(pidfile))
    monkeypatch.setattr(charte, "_WORKER", faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 1)
    debut = time.monotonic()
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert time.monotonic() - debut < 15
    if os.name == "posix":   # arret effectif : le processus n'existe plus
        pid = int(pidfile.read_text())
        with pytest.raises(OSError):
            os.kill(pid, 0)


def test_sous_processus_en_echec_ou_sortie_invalide_donne_une_erreur_neutre(monkeypatch, dossier):
    for code in ("import sys\nsys.exit(2)\n", "print('pas du json')\n", "print('{\"nb_pages\": 1, \"textes\": [3]}')\n",
                 "print('{\"nb_pages\": \"x\", \"textes\": []}')\n"):
        monkeypatch.setattr(charte, "_WORKER", _script(dossier, code))
        with pytest.raises(charte.CharteError) as e:
            charte.extraire_texte(_pdf([["DEMO page"]]))
        assert str(e.value) == "Texte de la charte indisponible."


def test_sortie_trop_volumineuse_refusee(monkeypatch, dossier):
    monkeypatch.setattr(charte, "TEXTE_SORTIE_MAX", 10)
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page avec du texte."]]))


def test_saturation_des_places_d_extraction_donne_service_sature(monkeypatch):
    monkeypatch.setattr(charte, "TEXTE_ATTENTE_S", 0.2)
    pris = [charte._PLACES_EXTRACTION.acquire() for _ in range(charte.TEXTE_CONCURRENCE)]
    try:
        debut = time.monotonic()
        with pytest.raises(charte.ServiceSature):
            charte.extraire_texte(_pdf([["DEMO page"]]))
        assert time.monotonic() - debut < 5   # jamais d'attente infinie
        assert charte.avertissement_depot(_pdf([["DEMO page"]])) is None   # le depot n'est jamais bloque
    finally:
        for _ in pris:
            charte._PLACES_EXTRACTION.release()
    assert charte.extraire_texte(_pdf([["DEMO page, texte assez long."]]))["statut"] == "complet"   # places rendues




def test_environnement_du_sous_processus_sans_secret(monkeypatch):
    vus = []
    vrai = subprocess.Popen

    def espion(*args, **kwargs):
        vus.append(kwargs["env"])
        return vrai(*args, **kwargs)
    monkeypatch.setenv("KIKAN_SECRET_KEY", "ZZ-SECRET-DEMO")
    monkeypatch.setenv("POSTGRES_PASSWORD", "ZZ-SECRET-DEMO")
    monkeypatch.setattr(subprocess, "Popen", espion)
    charte.extraire_texte(_pdf([["DEMO page, texte assez long."]]))
    assert vus and not any("SECRET" in k or "PASSWORD" in k or "ZZ-SECRET" in v for k, v in vus[0].items())


def test_rendu_de_page_et_extraction_ne_se_chevauchent_pas_dans_le_processus(monkeypatch):
    pdf = _normalise(_pdf([["DEMO page, texte assez long."]]))
    monkeypatch.setattr(charte, "PDFIUM_ATTENTE_S", 0.2)
    assert charte._VERROU_PDFIUM.acquire(timeout=1)
    try:
        debut = time.monotonic()
        with pytest.raises(charte.ServiceSature):
            charte.render_page_png(pdf, 0)
        assert time.monotonic() - debut < 5
    finally:
        charte._VERROU_PDFIUM.release()
    assert charte.render_page_png(pdf, 0)[:4] == b"\x89PNG"   # verrou rendu : le rendu fonctionne a nouveau




def test_routes_repondent_503_neutre_si_service_sature(monkeypatch):
    pdf = _normalise(_pdf([["DEMO texte de la charte, assez long."]]))
    p = _policy(pdf)
    _lire(monkeypatch, pdf)
    monkeypatch.setattr(charte, "TEXTE_ATTENTE_S", 0.1)
    monkeypatch.setattr(charte, "PDFIUM_ATTENTE_S", 0.1)
    pris = [charte._PLACES_EXTRACTION.acquire() for _ in range(charte.TEXTE_CONCURRENCE)]
    try:
        with pytest.raises(HTTPException) as e:
            _appel(SessionFactice(p))
    finally:
        for _ in pris:
            charte._PLACES_EXTRACTION.release()
    assert e.value.status_code == 503 and e.value.headers == {"Retry-After": "2"}
    assert "Service" in e.value.detail and "pdfium" not in e.value.detail.lower()
    assert charte._VERROU_PDFIUM.acquire(timeout=1)
    try:
        with pytest.raises(HTTPException) as e2:
            route_policies.page_image(7, 1, SessionFactice(p), GLOBAL)
    finally:
        charte._VERROU_PDFIUM.release()
    assert (e2.value.status_code, e2.value.detail) == (503, e.value.detail)


def test_connexion_rendue_au_pool_avant_l_extraction(monkeypatch):
    pdf = _normalise(_pdf([["DEMO texte de la charte, assez long."]]))
    session = SessionFactice(_policy(pdf))
    _lire(monkeypatch, pdf)
    etat = []
    vrai = charte.extraire_texte
    monkeypatch.setattr(route_policies.charte, "extraire_texte", lambda b: (etat.append(session.fermee), vrai(b))[1])
    _appel(session)
    assert etat == [True]


@pytest.mark.skipif(os.name != "posix", reason="limites de processus : Linux")
def test_limites_memoire_et_processeur_du_sous_processus_effectives():
    code = (
        "import sys\n"
        "sys.path.insert(0, %r)\n"
        "import charte_texte_worker as w\n"
        "w._limiter(10, 64 * 1024 * 1024)\n"
        "try:\n"
        "    bytearray(256 * 1024 * 1024)\n"
        "    print('inefficace')\n"
        "except MemoryError:\n"
        "    print('limite')\n"
    ) % str(charte._WORKER.parent)
    sortie = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=30)
    assert sortie.stdout.strip() == "limite"


# --- echeance exacte, lecture bornee, validation de la sortie, concurrence maximale, controle de rendu hors processus ---

def _json_worker(dossier, objet):
    return _script(dossier, "import json\nprint(json.dumps(%r))\n" % (objet,))


def test_delai_dur_aligne_sur_la_constante_sans_marge_cachee(monkeypatch, dossier):
    assert charte.TEXTE_DELAI_S == 10
    monkeypatch.setattr(charte, "_WORKER", _script(dossier, "import time\ntime.sleep(60)\n"))
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 2)
    debut = time.monotonic()
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    ecoule = time.monotonic() - debut
    assert 1.8 <= ecoule < 3.5, ecoule   # l'echeance est TEXTE_DELAI_S (pas TEXTE_DELAI_S + 2)


def test_lecture_bornee_la_sortie_n_est_jamais_lue_en_entier(monkeypatch, dossier):
    fini = dossier / "fini.txt"
    faux = _script(dossier, (
        "import sys, time\nbloc = b'x' * 65536\n"
        "for _ in range(4000):\n    sys.stdout.buffer.write(bloc); sys.stdout.buffer.flush(); time.sleep(0.002)\n"
        "open(%r, 'w').write('fini')\n") % str(fini))
    monkeypatch.setattr(charte, "_WORKER", faux)
    monkeypatch.setattr(charte, "TEXTE_SORTIE_MAX", 200_000)
    debut = time.monotonic()
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert time.monotonic() - debut < 5
    time.sleep(0.5)
    assert not fini.exists()   # le sous-processus est arrete des que la borne est depassee (250 Mo non produits)


def test_sortie_incoherente_refusee_par_le_parent(monkeypatch, dossier):
    max_page = charte.TEXTE_MAX_CARS_PAGE * 2
    cas = {
        "nombre de pages incoherent": {"nb_pages": 5, "textes": ["a"]},
        "page trop longue": {"nb_pages": 1, "textes": ["x" * (max_page + 1)]},
        "total trop long": {"nb_pages": 60, "textes": ["x" * max_page] * 60},
        "plus de pages que le maximum": {"nb_pages": 61, "textes": ["a"] * 61},
        "nb_pages negatif": {"nb_pages": -1, "textes": []},
        "nb_pages booleen": {"nb_pages": True, "textes": ["a"]},
        "racine non objet": ["a"],
    }
    for nom, objet in cas.items():
        monkeypatch.setattr(charte, "_WORKER", _json_worker(dossier, objet))
        with pytest.raises(charte.CharteError, match="indisponible"):
            charte._textes_pages(b"%PDF")
        assert nom


def test_sortie_coherente_acceptee(monkeypatch, dossier):
    monkeypatch.setattr(charte, "_WORKER", _json_worker(dossier, {"nb_pages": 61, "textes": ["a"] * 60}))
    textes, total = charte._textes_pages(b"%PDF")
    assert total == 61 and len(textes) == 60


def test_concurrence_maximale_jamais_depassee(monkeypatch, dossier):
    faux = _script(dossier, (
        "import os, time\nd = %r\nt0 = time.time()\nopen(os.path.join(d, 'deb%%d' %% os.getpid()), 'w').write(repr(t0))\n"
        "time.sleep(0.6)\nopen(os.path.join(d, 'fin%%d' %% os.getpid()), 'w').write(repr(time.time()))\n"
        "print('{\"nb_pages\": 1, \"textes\": [\"a\"]}')\n") % str(dossier))
    monkeypatch.setattr(charte, "_WORKER", faux)
    monkeypatch.setattr(charte, "TEXTE_ATTENTE_S", 30)
    fils = [threading.Thread(target=lambda: charte._textes_pages(b"%PDF")) for _ in range(6)]
    for f in fils:
        f.start()
    for f in fils:
        f.join(60)
    intervalles = []
    for deb in dossier.glob("deb*"):
        fin = dossier / ("fin" + deb.name[3:])
        intervalles.append((float(deb.read_text()), float(fin.read_text())))
    assert len(intervalles) == 6
    plus_grand = max(sum(1 for (a, b) in intervalles if a <= t < b) for (t, _) in intervalles)
    assert plus_grand == charte.TEXTE_CONCURRENCE   # le maximum est atteint et jamais depasse


def test_controle_de_rendu_accepte_un_pdf_sain_et_refuse_les_autres():
    charte.check_renders(_pdf([["DEMO page"], ["DEMO page deux"]]), 2)
    with pytest.raises(charte.CharteError, match="incoh"):
        charte.check_renders(_pdf([["DEMO page"]]), 2)
    with pytest.raises(charte.CharteError, match="illisible"):
        charte.check_renders(b"%PDF-1.4 pas un vrai pdf", 1)


def test_controle_de_rendu_est_hors_processus_et_a_delai_dur(monkeypatch, dossier):
    monkeypatch.setattr(charte, "_WORKER", _script(dossier, "import time\ntime.sleep(60)\n"))
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 1)
    monkeypatch.setattr(charte.pdfium, "PdfDocument", lambda *_a, **_k: pytest.fail("PDFium appele dans le processus de l'API"))
    debut = time.monotonic()
    with pytest.raises(charte.CharteError, match="illisible"):
        charte.check_renders(_pdf([["DEMO page"]]), 1)
    assert time.monotonic() - debut < 4


def test_controle_de_rendu_sature_leve_service_sature_et_pas_une_erreur_de_fichier(monkeypatch):
    monkeypatch.setattr(charte, "TEXTE_ATTENTE_S", 0.2)
    pris = [charte._PLACES_EXTRACTION.acquire() for _ in range(charte.TEXTE_CONCURRENCE)]
    try:
        with pytest.raises(charte.ServiceSature):
            charte.check_renders(_pdf([["DEMO page"]]), 1)
        with pytest.raises(charte.ServiceSature):
            charte.normalize("demo.md", b"# DEMO charte\n\ntexte\n", "DEMO")
    finally:
        for _ in pris:
            charte._PLACES_EXTRACTION.release()


def test_depot_ecran_laisse_passer_la_saturation_sans_la_prendre_pour_un_fichier_invalide(monkeypatch):
    def sature(*_a, **_k):
        raise charte.ServiceSature("saturation de test")
    monkeypatch.setattr(route_policies.charte, "normalize", sature)
    with pytest.raises(charte.ServiceSature):   # le gestionnaire global la transforme en 503, jamais en 400
        route_policies.upload_policy(file=UploadFile(filename="c.md", file=io.BytesIO(b"# DEMO\n")), titre="DEMO",
                                     entite_id=None, session=SessionFactice(), account=SimpleNamespace(username="zz"), scope=GLOBAL)


def test_depot_v1_laisse_passer_la_saturation_sans_la_prendre_pour_un_fichier_invalide(monkeypatch):
    import base64
    from app import apparence_chartes_api, arrivees

    def sature(*_a, **_k):
        raise charte.ServiceSature("saturation de test")
    monkeypatch.setattr(apparence_chartes_api.charte, "normalize", sature)
    item = {"titre": "DEMO", "nom_fichier": "c.md", "contenu_base64": base64.b64encode(b"# DEMO\n").decode()}
    with pytest.raises(charte.ServiceSature) as e:
        apparence_chartes_api.deposer_charte(SessionFactice(), GLOBAL, item, profil="informatique", account=None,
                                             acteur="zz", simulation=True)
    assert not isinstance(e.value, arrivees.Refus)


def test_gestionnaire_global_503_neutre_avec_retry_after():
    import asyncio
    from app import main
    reponse = asyncio.run(main.service_sature_handler(None, charte.ServiceSature("detail interne pdfium")))
    assert reponse.status_code == 503 and reponse.headers["retry-after"] == charte.RETRY_AFTER_S
    corps = reponse.body.decode()
    assert "pdfium" not in corps.lower() and "interne" not in corps and "satur" in corps


@pytest.mark.skipif(os.name != "posix", reason="limites de processus : Linux")
def test_limite_de_temps_processeur_effective():
    code = (
        "import sys\n"
        "sys.path.insert(0, %r)\n"
        "import charte_texte_worker as w\n"
        "w._limiter(1, 1024 * 1024 * 1024)\n"
        "while True:\n"
        "    pass\n"
    ) % str(charte._WORKER.parent)
    debut = time.monotonic()
    sortie = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=30)
    assert sortie.returncode in (-9, -24)   # SIGKILL ou SIGXCPU (RLIMIT_CPU)
    assert time.monotonic() - debut < 10


# --- limite du PDF normalise (celle du convertisseur, 60 Mio), pas celle du fichier source (10 Mio) ---

def _pdf_lourd():
    """PDF valide d'une page de plus de MAX_BYTES (image de bruit, incompressible) : ce que peut produire un petit DOCX."""
    cote = 2200
    image = Image.frombytes("RGB", (cote, cote), os.urandom(cote * cote * 3))
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawString(72, 800, "DEMO-LOURD texte de la page.")
    c.drawImage(ImageReader(image), 72, 100, 400, 400)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_pdf_normalise_plus_gros_que_la_limite_du_fichier_source_est_controle_et_lu(monkeypatch):
    from app import docx_convert
    lourd = _pdf_lourd()
    assert len(lourd) > charte.MAX_BYTES
    assert charte.MAX_PDF_NORMALISE_BYTES == 60 * 1024 * 1024   # limite du convertisseur (docx_convert.py)
    monkeypatch.setattr(docx_convert, "docx_to_pdf", lambda _raw: lourd)
    fmt, pdf, pages = charte.normalize("petit.docx", b"PK" + b"x" * 100, "DEMO charte")   # source de 104 octets
    assert fmt == "docx" and pages == 1 and len(pdf) > charte.MAX_BYTES
    charte.check_renders(pdf, 1)
    assert "DEMO-LOURD" in charte.extraire_texte(pdf)["pages"][0]["texte"]


def test_pdf_au_dela_de_la_limite_du_pdf_normalise_refuse_au_controle_et_a_l_extraction(monkeypatch):
    monkeypatch.setattr(charte, "MAX_PDF_NORMALISE_BYTES", 1000)
    gros = _pdf([["DEMO page"]]) + b"%" + b"x" * 2000
    with pytest.raises(charte.CharteError, match="illisible"):
        charte.check_renders(gros, 1)
    with pytest.raises(charte.CharteError, match="indisponible"):
        charte.extraire_texte(gros)


# --- recolte du processus : aucune attente sans borne apres l'echeance ---

class _FauxProcessus:
    """Processus factice. `mort` : evenement qui le fait mourir (wait() sans delai rend alors la main, la place peut etre rendue).

    mort_a_l_arret : kill() le fait mourir aussitot ; lecteur_bloque : la lecture de la sortie ne rend jamais la main.
    """

    def __init__(self, mort_a_l_arret=False, lecteur_bloque=False, kill_leve=False, mort_au_wait=None, wait_leve=False,
                 poll_leve_n=None, read1_leve=False, close_leve=False):
        self.attentes = []
        self.kill_leve = kill_leve
        self.wait_leve, self.poll_leve_n, self.read1_leve, self.close_leve = wait_leve, poll_leve_n, read1_leve, close_leve
        self.polls = 0
        self.mort_au_wait = mort_au_wait   # numero du wait(timeout) qui trouve enfin le processus mort
        self.libere = threading.Event()
        self.mort = threading.Event()
        self.tue = 0
        self.mort_a_l_arret = mort_a_l_arret
        self.lecteur_bloque = lecteur_bloque
        self.stdin = io.BytesIO()
        self.stdout = self

    def read1(self, _n):
        if self.read1_leve:
            raise OSError("lecture impossible")
        (threading.Event() if self.lecteur_bloque else self.libere).wait(30)
        return b""

    def close(self):
        if self.close_leve:
            raise OSError("fermeture impossible")

    def poll(self):
        self.polls += 1
        if self.poll_leve_n is not None and self.polls <= self.poll_leve_n:
            raise OSError("poll impossible")
        return 0 if self.mort.is_set() else None

    def kill(self):
        self.tue += 1
        self.libere.set()
        if self.kill_leve:
            raise OSError("kill impossible")
        if self.mort_a_l_arret:
            self.mort.set()

    def wait(self, timeout=None):
        if timeout is None:   # seul le fil de recolte (hors requete) peut attendre sans delai
            assert threading.current_thread() is not threading.main_thread(), "wait() sans delai dans la requete"
            self.mort.wait(30)
            return 0
        self.attentes.append(timeout)
        if self.wait_leve:
            raise OSError("wait impossible")
        if self.mort_au_wait is not None and len(self.attentes) >= self.mort_au_wait:
            self.mort.set()
        if self.mort.wait(0 if self.mort_a_l_arret else timeout):
            return 0
        raise subprocess.TimeoutExpired("faux", timeout)


def _places_libres():
    """Nombre de places de traitement obtenables tout de suite (puis rendues)."""
    prises = 0
    while charte._PLACES_EXTRACTION.acquire(timeout=0.05):
        prises += 1
    for _ in range(prises):
        charte._PLACES_EXTRACTION.release()
    return prises


def test_recolte_du_processus_bornee_apres_l_echeance(monkeypatch):
    faux = _FauxProcessus()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 1)
    monkeypatch.setattr(charte, "TEXTE_RECOLTE_S", 0.5)
    debut = time.monotonic()
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    ecoule = time.monotonic() - debut
    assert 0.9 <= ecoule < 3, ecoule   # echeance + recolte bornee, jamais d'attente sans fin
    assert faux.tue >= 1 and faux.attentes and all(t is not None and t <= 1 for t in faux.attentes)
    faux.mort.set()   # nettoyage : le fil de recolte se termine


def test_une_seule_seconde_de_recolte_partagee_entre_wait_et_join(monkeypatch):
    faux = _FauxProcessus(mort_a_l_arret=True, lecteur_bloque=True)   # mort confirmee, mais la lecture ne se termine pas
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 1)
    monkeypatch.setattr(charte, "TEXTE_RECOLTE_S", 0.6)
    debut = time.monotonic()
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    ecoule = time.monotonic() - debut
    assert 1.0 <= ecoule < 1.0 + 0.6 + 0.5, ecoule   # echeance + UNE recolte (pas wait + join)
    assert _places_libres() == charte.TEXTE_CONCURRENCE   # processus mort : la place est rendue


def test_la_seconde_de_recolte_n_est_pas_comptee_deux_fois_si_ni_wait_ni_join_n_aboutissent(monkeypatch):
    faux = _FauxProcessus(lecteur_bloque=True)   # ni la mort ni la fin de la lecture ne sont confirmees
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 1)
    monkeypatch.setattr(charte, "TEXTE_RECOLTE_S", 0.6)
    debut = time.monotonic()
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    ecoule = time.monotonic() - debut
    assert 1.5 <= ecoule < 1.0 + 0.6 + 0.35, ecoule   # une seule recolte de 0,6 s (wait + join : 1,2 s sinon)
    assert _places_libres() == charte.TEXTE_CONCURRENCE - 1   # pas confirme mort : la place reste prise
    faux.mort.set()


def test_place_gardee_tant_que_le_processus_n_est_pas_confirme_mort(monkeypatch):
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 0.3)
    monkeypatch.setattr(charte, "TEXTE_RECOLTE_S", 0.2)
    monkeypatch.setattr(charte, "TEXTE_ATTENTE_S", 0.2)
    zombies = [_FauxProcessus() for _ in range(charte.TEXTE_CONCURRENCE)]
    suite = iter(zombies)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: next(suite))
    for _ in zombies:
        with pytest.raises(charte.CharteError):
            charte.extraire_texte(_pdf([["DEMO page"]]))
    assert _places_libres() == 0   # aucun processus recolte : aucune place rendue
    debut = time.monotonic()
    with pytest.raises(charte.ServiceSature):   # les requetes suivantes recoivent le 503 neutre, sans attente infinie
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert time.monotonic() - debut < 3
    zombies[0].mort.set()   # la recolte de fond aboutit : la place revient
    for _ in range(50):
        if _places_libres() == 1:
            break
        time.sleep(0.1)
    assert _places_libres() == 1
    zombies[1].mort.set()
    for _ in range(50):
        if _places_libres() == charte.TEXTE_CONCURRENCE:
            break
        time.sleep(0.1)
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_aucune_attente_apres_l_echeance_deja_passee(monkeypatch):
    """Le lecteur rend la main apres l'echeance : le parent ne redonne pas de delai minimal avant de tuer."""
    faux = _FauxProcessus()
    faux.libere.set()   # EOF immediat : les threads se terminent, l'echeance est depassee avant wait()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 0)
    monkeypatch.setattr(charte, "TEXTE_RECOLTE_S", 0.2)
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert all(t is not None and t <= 0.2 for t in faux.attentes)   # seule la recolte (bornee) attend
    faux.mort.set()


@pytest.mark.skipif(os.name != "posix", reason="groupes de processus : Linux")
def test_le_groupe_de_processus_est_tue_avec_le_sous_processus(monkeypatch, dossier):
    """Un petit-fils du sous-processus ne survit pas a l'arret (killpg)."""
    pidfile = dossier / "petit_fils.txt"
    faux = _script(dossier, (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "open(%r, 'w').write(str(p.pid))\ntime.sleep(60)\n") % str(pidfile))
    monkeypatch.setattr(charte, "_WORKER", faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 2)
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    pid = int(pidfile.read_text())
    time.sleep(0.5)
    with pytest.raises(OSError):
        os.kill(pid, 0)


# --- recolte : echec du demarrage du fil de recolte, kill qui leve (fail-closed) ---

@pytest.fixture
def fil_de_recolte_impossible(monkeypatch):
    """threading.Thread dont le demarrage echoue pour le seul fil de recolte (plus de fil disponible)."""
    vrai = threading.Thread

    class FilFaillible(vrai):
        def start(self):
            if getattr(self._target, "__name__", "") == "recolter_plus_tard":
                raise RuntimeError("can't start new thread")
            super().start()
    monkeypatch.setattr(threading, "Thread", FilFaillible)


def _extraire_en_echec(monkeypatch, faux):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 0.3)
    monkeypatch.setattr(charte, "TEXTE_RECOLTE_S", 0.3)
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))


def test_fil_de_recolte_impossible_recolte_directe_et_place_rendue_si_le_processus_est_mort(monkeypatch, fil_de_recolte_impossible):
    faux = _FauxProcessus(mort_au_wait=2)   # le premier wait echoue, la recolte directe trouve le processus mort
    _extraire_en_echec(monkeypatch, faux)
    assert len(faux.attentes) == 2 and all(t <= 0.3 for t in faux.attentes)   # une recolte directe bornee de plus
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_fil_de_recolte_impossible_et_processus_vivant_la_place_reste_prise(monkeypatch, fil_de_recolte_impossible):
    faux = _FauxProcessus()   # ne meurt pas
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE - 1   # fail-closed : jamais de place rendue pour un processus vivant
    charte._PLACES_EXTRACTION.release()   # nettoyage du test : personne d'autre ne rendra cette place
    faux.mort.set()


def test_kill_qui_leve_ne_court_pas_circuit_la_recolte_place_rendue_si_mort(monkeypatch):
    faux = _FauxProcessus(kill_leve=True, mort_au_wait=1)   # le kill echoue, mais le processus est bien mort au wait
    _extraire_en_echec(monkeypatch, faux)
    assert faux.tue >= 1 and faux.attentes   # la recolte a bien eu lieu malgre l'exception du kill
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_kill_qui_leve_et_processus_vivant_la_place_reste_prise_puis_revient_a_sa_mort(monkeypatch):
    faux = _FauxProcessus(kill_leve=True)
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE - 1   # pas confirme mort : place gardee
    faux.mort.set()   # le fil de fond le recolte alors et rend la place
    for _ in range(50):
        if _places_libres() == charte.TEXTE_CONCURRENCE:
            break
        time.sleep(0.1)
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_poll_qui_leve_ne_confirme_pas_la_mort_place_gardee_puis_rendue_quand_poll_remarche(monkeypatch):
    faux = _FauxProcessus(mort_au_wait=1, poll_leve_n=12)   # poll leve 12 fois (arret, rendu, puis les essais du fil de fond)
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE - 1   # mort non confirmee par poll() : place gardee
    assert _attendre_places(charte.TEXTE_CONCURRENCE, essais=120)   # le fil de fond reprend et rend a la mort confirmee


# --- audit des chemins de sortie : la place n'est rendue qu'au poll() confirme, en un seul point ---

def _attendre_places(attendu, essais=80):
    for _ in range(essais):
        if _places_libres() == attendu:
            return True
        time.sleep(0.1)
    return _places_libres() == attendu


def test_point_unique_de_liberation_idempotent_et_conditionne_a_poll():
    class Proc:
        etat = None

        def poll(self):
            return self.etat
    proc = Proc()
    assert charte._PLACES_EXTRACTION.acquire(timeout=1)
    place = charte._PlaceTraitement(proc)
    assert place.rendre_si_mort() is False and _places_libres() == charte.TEXTE_CONCURRENCE - 1   # vivant : gardee
    proc.etat = 0
    assert place.rendre_si_mort() is True and _places_libres() == charte.TEXTE_CONCURRENCE
    assert place.rendre_si_mort() is True and _places_libres() == charte.TEXTE_CONCURRENCE   # jamais deux fois (pas de sur-liberation)


def test_chemin_popen_qui_echoue_aucun_processus_la_place_est_rendue(monkeypatch):
    def popen_en_echec(*_a, **_k):
        raise OSError("fork impossible")
    monkeypatch.setattr(subprocess, "Popen", popen_en_echec)
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_chemin_wait_qui_leve_processus_vivant_place_gardee_puis_rendue_a_sa_mort(monkeypatch):
    faux = _FauxProcessus(wait_leve=True)
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE - 1   # wait() leve : la mort n'est pas confirmee
    faux.mort.set()
    assert _attendre_places(charte.TEXTE_CONCURRENCE)   # le fil de fond confirme par poll() puis rend


def test_chemin_wait_qui_leve_mais_poll_confirme_la_mort_place_rendue(monkeypatch):
    faux = _FauxProcessus(wait_leve=True)
    faux.mort.set()   # le processus est mort (poll() le dit) meme si wait() est en panne
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_chemin_lecture_qui_leve_processus_mort_place_rendue(monkeypatch):
    faux = _FauxProcessus(read1_leve=True)
    faux.mort.set()
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_chemin_lecture_qui_leve_processus_vivant_place_gardee(monkeypatch):
    faux = _FauxProcessus(read1_leve=True)
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE - 1
    faux.mort.set()
    assert _attendre_places(charte.TEXTE_CONCURRENCE)


@pytest.mark.parametrize("fil", ["lire", "ecrire"])
def test_chemin_demarrage_d_un_fil_d_entree_sortie_qui_echoue_le_processus_est_arrete_et_la_place_suit_sa_mort(monkeypatch, fil):
    vrai = threading.Thread

    class FilFaillible(vrai):
        def start(self):
            if getattr(self._target, "__name__", "") == fil:
                raise RuntimeError("can't start new thread")
            super().start()
    monkeypatch.setattr(threading, "Thread", FilFaillible)
    faux = _FauxProcessus(mort_a_l_arret=True)
    _extraire_en_echec(monkeypatch, faux)
    assert faux.tue >= 1 and _places_libres() == charte.TEXTE_CONCURRENCE


def test_chemin_fermeture_de_la_sortie_qui_leve_ne_change_pas_la_place(monkeypatch):
    faux = _FauxProcessus(mort_a_l_arret=True, close_leve=True)
    _extraire_en_echec(monkeypatch, faux)
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_chemin_sortie_trop_longue_processus_tue_place_rendue(monkeypatch, dossier):
    monkeypatch.setattr(charte, "TEXTE_SORTIE_MAX", 10)
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page, texte assez long."]]))
    assert _attendre_places(charte.TEXTE_CONCURRENCE)


def test_chemin_normal_et_code_de_sortie_non_nul_place_rendue(monkeypatch, dossier):
    assert charte.extraire_texte(_pdf([["DEMO page, texte assez long."]]))["statut"] == "complet"
    assert _places_libres() == charte.TEXTE_CONCURRENCE
    monkeypatch.setattr(charte, "_WORKER", _script(dossier, "import sys\nsys.exit(3)\n"))
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert _places_libres() == charte.TEXTE_CONCURRENCE


def test_chemin_exception_de_toute_nature_dans_wait_ne_fuit_pas_la_place(monkeypatch):
    class Arret(BaseException):
        pass

    faux = _FauxProcessus()
    vrai_wait = faux.wait

    def wait_qui_arrete(timeout=None):
        if threading.current_thread() is threading.main_thread():
            raise Arret()
        return vrai_wait(timeout)
    faux.wait = wait_qui_arrete
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: faux)
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 0.3)
    monkeypatch.setattr(charte, "TEXTE_RECOLTE_S", 0.3)
    with pytest.raises(Arret):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert _places_libres() == charte.TEXTE_CONCURRENCE - 1   # processus vivant : place gardee, recolte de fond lancee
    faux.mort.set()
    assert _attendre_places(charte.TEXTE_CONCURRENCE)


def test_chemin_delai_depasse_processus_reel_tue_place_rendue(monkeypatch, dossier):
    monkeypatch.setattr(charte, "_WORKER", _script(dossier, "import time\ntime.sleep(60)\n"))
    monkeypatch.setattr(charte, "TEXTE_DELAI_S", 1)
    with pytest.raises(charte.CharteError):
        charte.extraire_texte(_pdf([["DEMO page"]]))
    assert _attendre_places(charte.TEXTE_CONCURRENCE)
