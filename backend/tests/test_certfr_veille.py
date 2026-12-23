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
"""Tests unitaires de la veille CERT-FR isolee (backend/app/certfr_veille.py).

Couvre les criteres 9.4, 9.5, 9.13 a 9.16, 9.19 et 9.20 du lot 9a :
selection par date d'activation et fenetre 30 jours, deduplication,
analyse RSS sure via defusedxml (DOCTYPE, entites, XML tronque, HTML,
racine inattendue, bornes, nettoyage texte/bidi), protections reseau
partagees avec certfr.py (taille coupee en lecture, delai, redirection,
netguard, hote invalide, independance des deux flux), reconstruction des
liens sur l'hote regle, et calcul/expiration du trou de numerotation.
Aucun appel reseau reel : serveur HTTP local en boucle locale uniquement.
"""
from datetime import date
from email.utils import format_datetime
import gzip
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import inspect
import threading
import time
import xml.sax.saxutils as saxutils

import pytest

from app import certfr, certfr_veille, netguard


def _rss_item(
    *,
    reference: str = "CERTFR-2026-AVI-9001",
    type_doc: str = "avis",
    hote_lien: str = "www.cert.cyber.gouv.fr",
    titre: str = "Vulnerabilite dans Produit Demo",
    resume: str = "Une faille permet une execution de code.",
    pubdate: str = "Tue, 22 Dec 2026 09:00:00 +0100",
    lien_brut: str | None = None,
) -> str:
    lien = lien_brut if lien_brut is not None else f"https://{hote_lien}/{type_doc}/{reference}/"
    return (
        "<item>"
        f"<title>{saxutils.escape(titre)}</title>"
        f"<link>{saxutils.escape(lien)}</link>"
        f"<description>{saxutils.escape(resume)}</description>"
        f"<pubDate>{saxutils.escape(pubdate)}</pubDate>"
        f"<guid>{saxutils.escape(lien)}</guid>"
        "</item>"
    )


def _rss_xml(*items: str, racine: str = "rss") -> bytes:
    corps = "".join(items)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<{racine} version=\"2.0\">"
        "<channel>"
        "<title>CERT-FR</title>"
        "<link>https://cert.cyber.gouv.fr/avis/</link>"
        "<description>Flux CERT-FR fictif</description>"
        f"{corps}"
        "</channel>"
        f"</{racine}>"
    ).encode("utf-8")


class _FauxServeurFlux:
    """Serveur HTTP local (127.0.0.1, port ephemere) simulant les flux RSS CERT-FR."""

    def __init__(self, routes: dict[str, dict] | None = None):
        self.routes = routes or {}
        self.requetes: list[dict] = []
        self.chunks_envoyes = 0
        self.fin_envoyee = False
        parent = self

        class Gestionnaire(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return None

            def do_GET(self):
                parent.requetes.append(
                    {
                        "path": self.path,
                        "user_agent": self.headers.get("User-Agent"),
                        "accept": self.headers.get("Accept"),
                        "accept_encoding": self.headers.get("Accept-Encoding"),
                    }
                )
                cfg = parent.routes.get(self.path, {"statut": 404, "corps": b"Not Found", "content_type": "text/plain"})
                try:
                    delai = cfg.get("delai", 0.0)
                    if delai > 0:
                        time.sleep(delai)
                    self.send_response(cfg.get("statut", 200))
                    ct = cfg.get("content_type", "application/xml; charset=utf-8")
                    if ct is not None:
                        self.send_header("Content-Type", ct)
                    for k, v in cfg.get("entetes", {}).items():
                        self.send_header(k, v)
                    stream_chunks = cfg.get("stream_chunks")
                    if stream_chunks is not None:
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        morceau, nb = stream_chunks
                        chunk_delai = cfg.get("chunk_delai", 0.0)
                        for _ in range(nb):
                            if chunk_delai > 0:
                                time.sleep(chunk_delai)
                            entete_chunk = f"{len(morceau):x}\r\n".encode("ascii")
                            self.wfile.write(entete_chunk + morceau + b"\r\n")
                            self.wfile.flush()
                            parent.chunks_envoyes += 1
                        if retenue := cfg.get("retenir_fin"):
                            retenue.wait(30)
                        self.wfile.write(b"0\r\n\r\n")
                        self.wfile.flush()
                        parent.fin_envoyee = True
                    else:
                        corps = cfg.get("corps", b"")
                        self.send_header("Content-Length", str(len(corps)))
                        self.end_headers()
                        self.wfile.write(corps)
                        self.wfile.flush()
                except OSError:
                    pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self.serveur.server_address[1]
        self.fil = threading.Thread(target=self.serveur.serve_forever, daemon=True)
        self.fil.start()

    def url_pour(self, chemin: str) -> str:
        return f"http://127.0.0.1:{self.port}{chemin}"

    def fermer(self) -> None:
        self.serveur.shutdown()
        self.serveur.server_close()


def _brancher_serveur_flux(monkeypatch, serveur: _FauxServeurFlux) -> list[str]:
    urls_officielles: list[str] = []

    def _fausse_url(type_doc: str, hote: str = certfr.HOTE_CERTFR) -> str:
        url_officielle = certfr_veille.construire_url_flux(type_doc, hote=hote)
        urls_officielles.append(url_officielle)
        return serveur.url_pour(f"/{type_doc}/feed/")

    monkeypatch.setattr(certfr_veille, "_url_flux_transport", _fausse_url)
    monkeypatch.setattr(certfr, "_RESEAU_PRIVE_AUTORISE", True)
    return urls_officielles


# ---------------------------------------------------------------------------
# Critere 9.4 : date d'activation et fenetre maximale de 30 jours
# ---------------------------------------------------------------------------


def test_critere_9_4_selection_depuis_date_activation():
    flux = _rss_xml(
        _rss_item(
            reference="CERTFR-2026-AVI-8990",
            titre="Avis anterieur a l'activation",
            pubdate="Fri, 18 Dec 2026 10:00:00 +0100",
        ),
        _rss_item(
            reference="CERTFR-2026-AVI-9001",
            titre="Avis du jour d'activation",
            pubdate="Tue, 22 Dec 2026 08:30:00 +0100",
        ),
    )
    entrees = certfr_veille.analyser_flux_rss(flux, type_doc="avis")
    retenues = certfr_veille.selectionner_nouvelles_entrees(
        entrees,
        activee_le=date(2026, 12, 22),
        aujourd_hui=date(2026, 12, 22),
    )
    assert [e.reference for e in retenues] == ["CERTFR-2026-AVI-9001"]


def test_critere_9_4_fenetre_30_jours_exclut_anciens_avis_revises():
    flux = _rss_xml(
        _rss_item(
            reference="CERTFR-2015-ALE-001",
            type_doc="alerte",
            titre="Ancienne alerte revisee",
            pubdate="Thu, 15 Jan 2015 12:00:00 +0100",
        ),
        _rss_item(
            reference="CERTFR-2026-ALE-010",
            type_doc="alerte",
            titre="Alerte hors fenetre 31 jours",
            pubdate="Sat, 21 Nov 2026 12:00:00 +0100",
        ),
        _rss_item(
            reference="CERTFR-2026-ALE-014",
            type_doc="alerte",
            titre="Alerte limite 30 jours",
            pubdate="Sun, 22 Nov 2026 12:00:00 +0100",
        ),
    )
    entrees = certfr_veille.analyser_flux_rss(flux, type_doc="alerte")
    retenues = certfr_veille.selectionner_nouvelles_entrees(
        entrees,
        activee_le=date(2026, 1, 1),
        aujourd_hui=date(2026, 12, 22),
    )
    assert [e.reference for e in retenues] == ["CERTFR-2026-ALE-014"]


# ---------------------------------------------------------------------------
# Critere 9.5 : aucune seconde proposition pour une reference connue
# ---------------------------------------------------------------------------


def test_critere_9_5_ignore_references_deja_connues_et_doublons_flux():
    flux = _rss_xml(
        _rss_item(reference="CERTFR-2026-AVI-9001", pubdate="Tue, 22 Dec 2026 09:00:00 +0100"),
        _rss_item(reference="CERTFR-2026-AVI-9002", pubdate="Tue, 22 Dec 2026 09:30:00 +0100"),
        _rss_item(reference="CERTFR-2026-AVI-9003", pubdate="Tue, 22 Dec 2026 10:00:00 +0100"),
        _rss_item(reference="CERTFR-2026-AVI-9004", pubdate="Tue, 22 Dec 2026 10:30:00 +0100"),
        _rss_item(reference="CERTFR-2026-AVI-9004", pubdate="Tue, 22 Dec 2026 10:30:00 +0100"),
    )
    entrees = certfr_veille.analyser_flux_rss(flux, type_doc="avis")
    retenues = certfr_veille.selectionner_nouvelles_entrees(
        entrees,
        activee_le=date(2026, 12, 22),
        aujourd_hui=date(2026, 12, 22),
        references_connues={"CERTFR-2026-AVI-9001", "CERTFR-2026-AVI-9002", "CERTFR-2026-AVI-9003"},
    )
    assert [e.reference for e in retenues] == ["CERTFR-2026-AVI-9004"]


# ---------------------------------------------------------------------------
# Critere 9.13 : rejet des flux XML pieges ou malformes (un test par cas)
# ---------------------------------------------------------------------------


def test_critere_9_13_doctype_rejete():
    xml_doctype = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<!DOCTYPE rss [<!ELEMENT rss ANY>]>'
        b"<rss version=\"2.0\"><channel>"
        + _rss_item().encode("utf-8")
        + b"</channel></rss>"
    )
    with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
        certfr_veille.analyser_flux_rss(xml_doctype, type_doc="avis")
    assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU


def test_critere_9_13_entites_xml_rejetees():
    xml_entites = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<!DOCTYPE rss [<!ENTITY xxe "boom">]>'
        b"<rss version=\"2.0\"><channel><item><title>&xxe;</title>"
        b"<link>https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-9001/</link>"
        b"<pubDate>Tue, 22 Dec 2026 09:00:00 +0100</pubDate>"
        b"</item></channel></rss>"
    )
    with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
        certfr_veille.analyser_flux_rss(xml_entites, type_doc="avis")
    assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU


def test_critere_9_13_xml_tronque_rejete():
    xml_tronque = b'<?xml version="1.0"?><rss version="2.0"><channel><item><title>Coupe'
    with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
        certfr_veille.analyser_flux_rss(xml_tronque, type_doc="avis")
    assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU


def test_critere_9_13_page_html_rejetee_meme_si_content_type_xml():
    html_bien_forme = b"<html><head><title>Erreur</title></head><body><p>Page HTML</p></body></html>"
    with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
        certfr_veille.analyser_flux_rss(html_bien_forme, type_doc="avis")
    assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU


def test_critere_9_13_page_html_rejetee_par_content_type(monkeypatch):
    serveur = _FauxServeurFlux(
        routes={
            "/avis/feed/": {
                "statut": 200,
                "content_type": "text/html; charset=utf-8",
                "corps": b"<html><body>Page HTML</body></html>",
            }
        }
    )
    try:
        _brancher_serveur_flux(monkeypatch, serveur)
        with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
            certfr_veille.lire_flux("avis")
        assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU
        assert "Page HTML" not in str(exc_info.value)
    finally:
        serveur.fermer()


def test_critere_9_13_racine_inattendue_rejetee():
    xml_atom = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<feed xmlns="http://www.w3.org/2005/Atom">'
        b"<title>Atom</title></feed>"
    )
    with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
        certfr_veille.analyser_flux_rss(xml_atom, type_doc="avis")
    assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU


def test_critere_9_13_aucune_entree_lisible_donne_format_inattendu():
    flux_casse = _rss_xml(
        _rss_item(lien_brut="https://cert.cyber.gouv.fr/actualite/CERTFR-2026-ACT-001/"),
        _rss_item(pubdate="date-invalide"),
    )
    with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
        certfr_veille.analyser_flux_rss(flux_casse, type_doc="avis")
    assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU


def test_critere_9_13_entree_illisible_ignoree_si_autres_valides():
    flux_mixte = _rss_xml(
        _rss_item(reference="CERTFR-2026-AVI-9001", pubdate="date-invalide"),
        _rss_item(reference="CERTFR-2026-AVI-9002"),
        _rss_item(
            reference="CERTFR-2026-ALE-014",
            type_doc="alerte",
        ),  # type alerte dans un flux avis -> ignore
    )
    entrees = certfr_veille.analyser_flux_rss(flux_mixte, type_doc="avis")
    assert [e.reference for e in entrees] == ["CERTFR-2026-AVI-9002"]


def test_critere_9_13_max_100_entrees_et_utf8_invalide():
    with pytest.raises(certfr_veille.FormatFluxCertFrError):
        certfr_veille.analyser_flux_rss(b"\xff\xfe<rss/>", type_doc="avis")

    items = [
        _rss_item(reference=f"CERTFR-2026-AVI-{9000 + i}")
        for i in range(certfr_veille.MAX_ENTREES_FLUX + 25)
    ]
    entrees = certfr_veille.analyser_flux_rss(_rss_xml(*items), type_doc="avis")
    assert len(entrees) == certfr_veille.MAX_ENTREES_FLUX


# ---------------------------------------------------------------------------
# Critere 9.14 : protections reseau partagees (taille, delai, redirection, SSRF)
# ---------------------------------------------------------------------------


def test_critere_9_14_reponse_trop_volumineuse_coupee_en_lecture(monkeypatch):
    # Le serveur envoie un octet de plus que la limite puis retient la fin : seule une coupure en cours de lecture peut aboutir.
    fin_autorisee = threading.Event()
    serveur = _FauxServeurFlux(
        routes={
            "/avis/feed/": {
                "statut": 200,
                "content_type": "application/rss+xml",
                "stream_chunks": (b"a" * 4096, 4),
                "retenir_fin": fin_autorisee,
            }
        }
    )
    try:
        _brancher_serveur_flux(monkeypatch, serveur)
        with pytest.raises(certfr.ReponseTropVolumineuseCertFrError) as exc_info:
            certfr_veille.lire_flux("avis", max_octets=4 * 4096 - 1, timeout_sec=5)
        assert exc_info.value.code == certfr.CODE_TROP_VOLUMINEUX
        assert not serveur.fin_envoyee
    finally:
        fin_autorisee.set()
        serveur.fermer()


def test_critere_9_14_delai_depasse(monkeypatch):
    serveur = _FauxServeurFlux(
        routes={
            "/avis/feed/": {
                "statut": 200,
                "content_type": "application/xml",
                "stream_chunks": (b" ", 30),
                "chunk_delai": 0.05,
            }
        }
    )
    try:
        _brancher_serveur_flux(monkeypatch, serveur)
        with pytest.raises(certfr.DelaiCertFrError) as exc_info:
            certfr_veille.lire_flux("avis", timeout_sec=0.15)
        assert exc_info.value.code == certfr.CODE_DELAI_DEPASSE
        assert serveur.chunks_envoyes < 30
    finally:
        serveur.fermer()


def test_critere_9_14_redirection_non_suivie(monkeypatch):
    serveur = _FauxServeurFlux(
        routes={
            "/avis/feed/": {
                "statut": 302,
                "content_type": "text/html",
                "corps": b"",
                "entetes": {"Location": "https://autre.exemple.test/piege"},
            }
        }
    )
    try:
        _brancher_serveur_flux(monkeypatch, serveur)
        with pytest.raises(certfr.RedirectionCertFrError) as exc_info:
            certfr_veille.lire_flux("avis")
        assert exc_info.value.code == certfr.CODE_REDIRECTION
        assert "autre.exemple.test" not in str(exc_info.value)
        assert len(serveur.requetes) == 1
    finally:
        serveur.fermer()


def test_critere_9_14_netguard_refuse_adresse_privee(monkeypatch):
    def _faux_getaddrinfo(host, port, *args, **kwargs):
        return [(2, 1, 6, "", ("10.0.0.42", port or 443))]

    monkeypatch.setattr(certfr, "_RESEAU_PRIVE_AUTORISE", False)
    monkeypatch.setattr(netguard.socket, "getaddrinfo", _faux_getaddrinfo)

    with pytest.raises(certfr.AdresseRefuseeCertFrError) as exc_info:
        certfr_veille.lire_flux("avis")
    assert exc_info.value.code == certfr.CODE_ADRESSE_REFUSEE


@pytest.mark.parametrize(
    "hote_invalide",
    ["127.0.0.1", "localhost", "cert.local", "cert.cyber.gouv.fr:443", "https://cert.cyber.gouv.fr"],
)
def test_critere_9_14_hote_invalide_refuse_sans_appel(monkeypatch, hote_invalide):
    appels = []

    async def _interdit(*args, **kwargs):
        appels.append((args, kwargs))
        raise AssertionError("Aucun appel sortant ne doit avoir lieu")

    monkeypatch.setattr(certfr, "telecharger_octets", _interdit)
    with pytest.raises(certfr.HoteCertFrInvalideError):
        certfr_veille.lire_flux("avis", hote=hote_invalide)
    assert appels == []


def test_deux_flux_independants_et_barre_finale_url(monkeypatch):
    flux_alerte = _rss_xml(
        _rss_item(
            reference="CERTFR-2026-ALE-014",
            type_doc="alerte",
            titre="Alerte critique DEMO",
        )
    )
    serveur = _FauxServeurFlux(
        routes={
            "/avis/feed/": {"statut": 500, "content_type": "text/plain", "corps": b"erreur interne"},
            "/alerte/feed/": {"statut": 200, "content_type": "application/rss+xml", "corps": flux_alerte},
        }
    )
    try:
        urls = _brancher_serveur_flux(monkeypatch, serveur)
        res = certfr_veille.lire_deux_flux()
        assert urls == [
            "https://cert.cyber.gouv.fr/avis/feed/",
            "https://cert.cyber.gouv.fr/alerte/feed/",
        ]
        assert serveur.requetes[0]["user_agent"] == "Kikan"
        assert res.avis.code_erreur == certfr.CODE_ERREUR_HTTP
        assert res.avis.entrees == ()
        assert res.alertes.code_erreur is None
        assert [e.reference for e in res.alertes.entrees] == ["CERTFR-2026-ALE-014"]
        assert [e.reference for e in res.entrees] == ["CERTFR-2026-ALE-014"]
    finally:
        serveur.fermer()


# ---------------------------------------------------------------------------
# Critere 9.15 : lien reconstruit sur l'hote regle, jamais l'hote du flux
# ---------------------------------------------------------------------------


def test_critere_9_15_lien_reconstruit_sur_hote_regle():
    flux = _rss_xml(
        _rss_item(
            reference="CERTFR-2026-AVI-9001",
            lien_brut="https://autre.exemple.test/avis/CERTFR-2026-AVI-9001/",
        )
    )
    entrees_defaut = certfr_veille.analyser_flux_rss(flux, type_doc="avis")
    assert len(entrees_defaut) == 1
    assert entrees_defaut[0].url_source == "https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-9001/"
    assert "autre.exemple.test" not in entrees_defaut[0].url_source

    entrees_custom = certfr_veille.analyser_flux_rss(
        flux,
        type_doc="avis",
        hote="cert.nouveau.exemple.org",
    )
    assert entrees_custom[0].url_source == "https://cert.nouveau.exemple.org/avis/CERTFR-2026-AVI-9001/"


@pytest.mark.parametrize(
    "lien_suspect",
    [
        "javascript:alert(1)",
        "https://autre.exemple.test/avis/../alerte/CERTFR-2026-ALE-001/",
        "https://autre.exemple.test/avis/CERTFR-2026-AVI-9001/?q=1",
        "https://autre.exemple.test/avis/CERTFR-2026-AVI-9001/#frag",
        "ftp://autre.exemple.test/avis/CERTFR-2026-AVI-9001/",
    ],
)
def test_critere_9_15_liens_suspects_ignores(lien_suspect):
    flux = _rss_xml(
        _rss_item(reference="CERTFR-2026-AVI-9001", lien_brut=lien_suspect),
        _rss_item(reference="CERTFR-2026-AVI-9002"),
    )
    entrees = certfr_veille.analyser_flux_rss(flux, type_doc="avis")
    assert [e.reference for e in entrees] == ["CERTFR-2026-AVI-9002"]


# ---------------------------------------------------------------------------
# Critere 9.16 : texte simple, sans lien Markdown ni bidi, longueurs bornees
# ---------------------------------------------------------------------------


def test_critere_9_16_nettoyage_titre_resume_bidi_et_bornes():
    titre_piege = (
        "<script>alert(1)</script> [Voir ici](https://piege.exemple.test) "
        "\u061c\u200e\u200f\u202e\u2066Produit DEMO\u202c\u2069"
    )
    resume_piege = "Resume \u0080\u009f\u061c\u200e\u200f[lien](https://piege.exemple.test) <b>gras</b> " + ("X" * 600)
    flux = _rss_xml(
        _rss_item(
            reference="CERTFR-2026-AVI-9001",
            titre=titre_piege,
            resume=resume_piege,
        )
    )
    entrees = certfr_veille.analyser_flux_rss(flux, type_doc="avis")
    entree = entrees[0]

    assert "<script>alert(1)</script>" in entree.titre
    assert "[Voir ici](https://piege.exemple.test)" in entree.titre
    for ch in ("\u061c", "\u200e", "\u200f", "\u202e", "\u2066", "\u202c", "\u2069", "\u0080", "\u009f"):
        assert ch not in entree.titre
        assert ch not in entree.resume
    assert len(entree.titre) <= certfr_veille.MAX_TITRE
    assert len(entree.resume) == certfr_veille.MAX_RESUME


# ---------------------------------------------------------------------------
# Criteres 9.19 et 9.20 : calcul du trou de lecture et rattrapage
# ---------------------------------------------------------------------------


def _entree_fictive(reference: str, jour: date = date(2026, 12, 22)) -> certfr_veille.EntreeFluxCertFr:
    type_doc, annee, numero = certfr_veille.analyser_numero_reference(reference)
    return certfr_veille.EntreeFluxCertFr(
        reference=reference,
        type_doc=type_doc,
        annee=annee,
        numero=numero,
        titre=f"Avis {reference}",
        resume="",
        publie_le=jour,
        url_source=f"https://cert.cyber.gouv.fr/{type_doc}/{reference}/",
    )


def test_critere_9_19_et_9_20_detection_trou_et_rattrapage():
    jour = date(2026, 12, 22)
    # 9.19 : derniere lecture a AVI-9001, flux suivant commence a AVI-9005
    etat = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-9005", jour), _entree_fictive("CERTFR-2026-AVI-9006", jour)],
        plus_haute_precedente="CERTFR-2026-AVI-9001",
        trous_precedents=(),
        aujourd_hui=jour,
    )
    assert etat.plus_haute_reference == "CERTFR-2026-AVI-9006"
    assert etat.nombre_non_lus == 3
    assert etat.apercu_references == (
        "CERTFR-2026-AVI-9002",
        "CERTFR-2026-AVI-9003",
        "CERTFR-2026-AVI-9004",
    )

    # 9.20 : AVI-9003 arrive a la lecture suivante -> plus que 2 signales
    etat2 = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-9003", jour), _entree_fictive("CERTFR-2026-AVI-9006", jour)],
        plus_haute_precedente=etat.plus_haute_reference,
        trous_precedents=etat.trous,
        aujourd_hui=jour,
    )
    assert etat2.nombre_non_lus == 2
    assert etat2.apercu_references == ("CERTFR-2026-AVI-9002", "CERTFR-2026-AVI-9004")

    # Et AVI-9003 est bien propose si inconnu
    retenues = certfr_veille.selectionner_nouvelles_entrees(
        [_entree_fictive("CERTFR-2026-AVI-9003", jour), _entree_fictive("CERTFR-2026-AVI-9006", jour)],
        activee_le=jour,
        aujourd_hui=jour,
        references_connues={"CERTFR-2026-AVI-9006"},
    )
    assert [e.reference for e in retenues] == ["CERTFR-2026-AVI-9003"]


def test_trou_lecture_limite_5_affiches_et_expiration_7_jours():
    jour = date(2026, 12, 22)
    etat = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-9010", jour)],
        plus_haute_precedente="CERTFR-2026-AVI-9001",
        aujourd_hui=jour,
    )
    assert etat.nombre_non_lus == 8
    assert len(etat.apercu_references) == 5
    assert etat.apercu_references == (
        "CERTFR-2026-AVI-9002",
        "CERTFR-2026-AVI-9003",
        "CERTFR-2026-AVI-9004",
        "CERTFR-2026-AVI-9005",
        "CERTFR-2026-AVI-9006",
    )

    # Jour + 6 : toujours affiches
    etat_j6 = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-9010", date(2026, 12, 28))],
        plus_haute_precedente=etat.plus_haute_reference,
        trous_precedents=etat.trous,
        aujourd_hui=date(2026, 12, 28),
    )
    assert etat_j6.nombre_non_lus == 8

    # Jour + 7 : expires
    etat_j7 = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-9010", date(2026, 12, 29))],
        plus_haute_precedente=etat.plus_haute_reference,
        trous_precedents=etat.trous,
        aujourd_hui=date(2026, 12, 29),
    )
    assert etat_j7.nombre_non_lus == 0
    assert etat_j7.apercu_references == ()


def test_trou_lecture_changement_annee_reprend_a_1():
    jour = date(2027, 1, 2)
    # Sans saut : 2026-AVI-1746 -> 2027-AVI-0001
    etat_ok = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-1746", date(2026, 12, 31)), _entree_fictive("CERTFR-2027-AVI-0001", jour)],
        plus_haute_precedente="CERTFR-2026-AVI-1746",
        aujourd_hui=jour,
    )
    assert etat_ok.plus_haute_reference == "CERTFR-2027-AVI-0001"
    assert etat_ok.nombre_non_lus == 0

    # Avec saut fin 2026 et debut 2027 : 1745 et 2027-AVI-0001 manquent
    etat_trou = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-1746", date(2026, 12, 31)), _entree_fictive("CERTFR-2027-AVI-0002", jour)],
        plus_haute_precedente="CERTFR-2026-AVI-1744",
        aujourd_hui=jour,
    )
    assert etat_trou.plus_haute_reference == "CERTFR-2027-AVI-0002"
    assert [t.reference for t in etat_trou.trous] == [
        "CERTFR-2026-AVI-1745",
        "CERTFR-2027-AVI-0001",
    ]


def test_premiere_lecture_sans_precedente_aucun_trou():
    jour = date(2026, 12, 22)
    etat = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-9005", jour), _entree_fictive("CERTFR-2026-AVI-9010", jour)],
        plus_haute_precedente=None,
        aujourd_hui=jour,
    )
    assert etat.plus_haute_reference == "CERTFR-2026-AVI-9010"
    assert etat.nombre_non_lus == 0
    assert etat.decompte_incomplet is False


def test_dates_futures_et_annee_future_exclues_puis_reprises():
    jour = date(2026, 12, 22)
    entrees = [
        _entree_fictive("CERTFR-2026-AVI-9001", date(2026, 12, 22)),
        _entree_fictive("CERTFR-2026-AVI-9002", date(2026, 12, 23)),  # J+1 : future (aucune tolerance)
        _entree_fictive("CERTFR-2026-AVI-9005", date(2026, 12, 24)),  # J+2 : future
        _entree_fictive("CERTFR-2027-AVI-0001", date(2026, 12, 22)),   # annee future malgre date normale
    ]

    # Selection le 22/12 : 9002, 9005 et 2027-001 exclues
    retenues_j0 = certfr_veille.selectionner_nouvelles_entrees(
        entrees,
        activee_le=date(2026, 12, 1),
        aujourd_hui=jour,
    )
    assert [e.reference for e in retenues_j0] == ["CERTFR-2026-AVI-9001"]

    # Trou de lecture le 22/12 : 9002, 9005 et 2027-001 n'avancent pas plus_haute_reference
    etat_j0 = certfr_veille.calculer_trou_lecture(
        "avis",
        entrees,
        plus_haute_precedente="CERTFR-2026-AVI-9000",
        aujourd_hui=jour,
    )
    assert etat_j0.plus_haute_reference == "CERTFR-2026-AVI-9001"
    assert etat_j0.nombre_non_lus == 0
    assert etat_j0.trous == ()

    # Reprise le 23/12 : 9002 devient eligible et est comptee dans plus_haute_reference
    connues_j0 = {e.reference for e in retenues_j0}
    retenues_j1 = certfr_veille.selectionner_nouvelles_entrees(
        entrees,
        activee_le=date(2026, 12, 1),
        aujourd_hui=date(2026, 12, 23),
        references_connues=connues_j0,
    )
    assert [e.reference for e in retenues_j1] == ["CERTFR-2026-AVI-9002"]

    etat_j1 = certfr_veille.calculer_trou_lecture(
        "avis",
        entrees,
        plus_haute_precedente=etat_j0.plus_haute_reference,
        trous_precedents=etat_j0.trous,
        aujourd_hui=date(2026, 12, 23),
    )
    assert etat_j1.plus_haute_reference == "CERTFR-2026-AVI-9002"
    assert etat_j1.nombre_non_lus == 0

    # Reprise le 24/12 : 9005 devient eligible et cree le trou 9003..9004 sans avoir ete masquee
    connues_j1 = connues_j0 | {e.reference for e in retenues_j1}
    retenues_j2 = certfr_veille.selectionner_nouvelles_entrees(
        entrees,
        activee_le=date(2026, 12, 1),
        aujourd_hui=date(2026, 12, 24),
        references_connues=connues_j1,
    )
    assert [e.reference for e in retenues_j2] == ["CERTFR-2026-AVI-9005"]

    etat_j2 = certfr_veille.calculer_trou_lecture(
        "avis",
        entrees,
        plus_haute_precedente=etat_j1.plus_haute_reference,
        trous_precedents=etat_j1.trous,
        aujourd_hui=date(2026, 12, 24),
    )
    assert etat_j2.plus_haute_reference == "CERTFR-2026-AVI-9005"
    assert [t.reference for t in etat_j2.trous] == ["CERTFR-2026-AVI-9003", "CERTFR-2026-AVI-9004"]

    # Reprise au 01/01/2027 : 2027-AVI-0001 devient eligible (annee 2027 <= 2027)
    connues_j2 = connues_j1 | {e.reference for e in retenues_j2}
    retenues_2027 = certfr_veille.selectionner_nouvelles_entrees(
        entrees,
        activee_le=date(2026, 12, 1),
        aujourd_hui=date(2027, 1, 1),
        references_connues=connues_j2,
    )
    assert [e.reference for e in retenues_2027] == ["CERTFR-2027-AVI-0001"]

    etat_2027 = certfr_veille.calculer_trou_lecture(
        "avis",
        entrees,
        plus_haute_precedente=etat_j2.plus_haute_reference,
        trous_precedents=etat_j2.trous,
        aujourd_hui=date(2027, 1, 1),
    )
    assert etat_2027.plus_haute_reference == "CERTFR-2027-AVI-0001"


def test_durees_constantes_sans_parametres_optionnels():
    params_sel = inspect.signature(certfr_veille.selectionner_nouvelles_entrees).parameters
    params_trou = inspect.signature(certfr_veille.calculer_trou_lecture).parameters
    assert "fenetre_jours" not in params_sel
    assert "duree_affichage_jours" not in params_trou
    assert certfr_veille.FENETRE_MAX_JOURS == 30
    assert certfr_veille.DUREE_AFFICHAGE_TROU_JOURS == 7


def test_decompte_trou_incomplet_plafonds_et_propagation():
    jour = date(2026, 12, 22)
    # 1. Depassement du plafond memorise (500) mais <= 5000 parcourus
    etat_mem = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-0602", jour)],
        plus_haute_precedente="CERTFR-2026-AVI-0001",
        aujourd_hui=jour,
    )
    assert etat_mem.nombre_non_lus == certfr_veille.MAX_TROUS_MEMORISES
    assert etat_mem.decompte_incomplet is True
    assert etat_mem.decompte_incomplet_le == jour

    # Conservation de l'indicateur tant que la duree d'affichage (7 jours) court, puis extinction a J+7
    etat_j1 = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-0602", date(2026, 12, 23))],
        plus_haute_precedente=etat_mem.plus_haute_reference,
        trous_precedents=etat_mem.trous,
        decompte_incomplet_le_precedent=etat_mem.decompte_incomplet_le,
        aujourd_hui=date(2026, 12, 23),
    )
    assert etat_j1.nombre_non_lus == certfr_veille.MAX_TROUS_MEMORISES
    assert etat_j1.decompte_incomplet is True

    etat_j7 = certfr_veille.calculer_trou_lecture(
        "avis",
        [_entree_fictive("CERTFR-2026-AVI-0602", date(2026, 12, 29))],
        plus_haute_precedente=etat_j1.plus_haute_reference,
        trous_precedents=etat_j1.trous,
        decompte_incomplet_le_precedent=etat_j1.decompte_incomplet_le,
        aujourd_hui=date(2026, 12, 29),
    )
    assert etat_j7.nombre_non_lus == 0
    assert etat_j7.decompte_incomplet is False
    assert etat_j7.decompte_incomplet_le is None

    # 2. Depassement du plafond de scan (5000) sans trou memorise : conservation sur lecture vide pendant 7 jours
    entrees_denses = [_entree_fictive(f"CERTFR-2026-AVI-{n:04d}", jour) for n in range(10, 5201)]
    etat_scan = certfr_veille.calculer_trou_lecture(
        "avis",
        entrees_denses,
        plus_haute_precedente="CERTFR-2026-AVI-0001",
        aujourd_hui=jour,
    )
    assert etat_scan.nombre_non_lus == 0
    assert etat_scan.decompte_incomplet is True
    assert etat_scan.decompte_incomplet_le == jour

    etat_vide_j1 = certfr_veille.calculer_trou_lecture(
        "avis",
        [],
        plus_haute_precedente=etat_scan.plus_haute_reference,
        trous_precedents=etat_scan.trous,
        decompte_incomplet_le_precedent=etat_scan.decompte_incomplet_le,
        aujourd_hui=date(2026, 12, 23),
    )
    assert etat_vide_j1.nombre_non_lus == 0
    assert etat_vide_j1.decompte_incomplet is True
    assert etat_vide_j1.decompte_incomplet_le == jour

    etat_vide_j6 = certfr_veille.calculer_trou_lecture(
        "avis",
        [],
        plus_haute_precedente=etat_vide_j1.plus_haute_reference,
        trous_precedents=etat_vide_j1.trous,
        decompte_incomplet_le_precedent=etat_vide_j1.decompte_incomplet_le,
        aujourd_hui=date(2026, 12, 28),
    )
    assert etat_vide_j6.decompte_incomplet is True

    etat_vide_j7 = certfr_veille.calculer_trou_lecture(
        "avis",
        [],
        plus_haute_precedente=etat_vide_j6.plus_haute_reference,
        trous_precedents=etat_vide_j6.trous,
        decompte_incomplet_le_precedent=etat_vide_j6.decompte_incomplet_le,
        aujourd_hui=date(2026, 12, 29),
    )
    assert etat_vide_j7.decompte_incomplet is False
    assert etat_vide_j7.decompte_incomplet_le is None


def test_xml_tres_imbrique_sous_512_ko_sans_exception_non_gere():
    prof = 25000
    imbrique = ("<a>" * prof) + "x" + ("</a>" * prof)
    flux_profond_racine = ('<?xml version="1.0" encoding="UTF-8"?>' + imbrique).encode("utf-8")
    flux_profond_item = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<rss version=\"2.0\"><channel>"
        + _rss_item(reference="CERTFR-2026-AVI-9001")
        + imbrique
        + "</channel></rss>"
    ).encode("utf-8")
    flux_profond_titre = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<rss version=\"2.0\"><channel><item>"
        f"<title>{imbrique}</title>"
        "<link>https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-9001/</link>"
        "<pubDate>Tue, 22 Dec 2026 09:00:00 +0100</pubDate>"
        "</item></channel></rss>"
    ).encode("utf-8")
    assert len(flux_profond_racine) < certfr.REPONSE_MAX_OCTETS
    assert len(flux_profond_item) < certfr.REPONSE_MAX_OCTETS
    assert len(flux_profond_titre) < certfr.REPONSE_MAX_OCTETS

    with pytest.raises(certfr_veille.FormatFluxCertFrError) as exc_info:
        certfr_veille.analyser_flux_rss(flux_profond_racine, type_doc="avis")
    assert exc_info.value.code == certfr_veille.CODE_FORMAT_INATTENDU

    for flux in (flux_profond_item, flux_profond_titre):
        try:
            entrees = certfr_veille.analyser_flux_rss(flux, type_doc="avis")
            assert [e.reference for e in entrees] == ["CERTFR-2026-AVI-9001"]
        except certfr_veille.FormatFluxCertFrError as exc:
            assert exc.code == certfr_veille.CODE_FORMAT_INATTENDU


def test_flux_encode_refuse_et_demande_sans_encodage(monkeypatch):
    serveur = _FauxServeurFlux({"/avis/feed/": {"corps": gzip.compress(_rss_xml(_rss_item())),
                                                "entetes": {"Content-Encoding": "gzip"}}})
    try:
        _brancher_serveur_flux(monkeypatch, serveur)
        with pytest.raises(certfr_veille.FormatFluxCertFrError):
            certfr_veille.lire_flux("avis")
        assert serveur.requetes[0]["accept_encoding"] == "identity"
    finally:
        serveur.fermer()


# --- Produits suivis (lot 9d) ---

def _entree(titre="Autre produit", resume="", type_doc="avis"):
    return certfr_veille.EntreeFluxCertFr(
        reference="CERTFR-2026-AVI-9001", type_doc=type_doc, annee=2026, numero=9001, titre=titre, resume=resume,
        publie_le=date(2026, 12, 22), url_source="")


def test_9d_1_mot_compare_au_titre_et_au_resume_sans_casse_ni_accents():
    assert certfr_veille.retient_entree(_entree("Produit D\u00c9MO"), ["demo"])
    assert certfr_veille.retient_entree(_entree(resume="faille dans un produit demo"), ["D\u00c9MO"])
    assert certfr_veille.retient_entree(_entree("Vuln\u00e9rabilit\u00e9 dans   Demo\u00a0Serveur"), ["demo serveur"])
    assert not certfr_veille.retient_entree(_entree(), ["demo"])


def test_9d_1_une_alerte_est_toujours_retenue():
    assert certfr_veille.retient_entree(_entree(type_doc="alerte"), ["demo"])


def test_9d_2_liste_vide_tout_est_retenu():
    assert certfr_veille.retient_entree(_entree(), [])


def test_9d_3_liste_de_mots_nettoyee():
    mots = certfr_veille.valider_mots(["  Demo   A ", "demo a", "D\u00c9MO a", "x" * 60, "ab"])
    assert mots == ["Demo A", "x" * 60, "ab"]
    assert len(certfr_veille.valider_mots([f"mot {n}" for n in range(50)])) == 50


@pytest.mark.parametrize("mots", [
    [f"mot {n}" for n in range(51)], ["a"], ["  a  "], [""], ["x" * 61], ["demo, serveur"], ["demo\u202eserveur"],
    ["de\x00mo"],
])
def test_9d_3_liste_de_mots_refusee(mots):
    with pytest.raises(ValueError):
        certfr_veille.valider_mots(mots)


@pytest.mark.parametrize("mot,titre", [
    ("spring boot", "Produit Spring-Boot"),
    ("spring-boot", "Produit Spring Boot"),
    ("spring boot", "Produit Spring\u2011Boot"),
    ("spring boot", "Produit Spring\u2013Boot"),
    ("d'exemple", "Outil d\u2019exemple"),
    ("d\u2019exemple", "Outil d'exemple"),
    ("demo serveur", "Demo\u00adnstration, demo\u2014serveur"),
])
def test_9d_tirets_et_apostrophes_valent_une_espace_des_deux_cotes(mot, titre):
    assert certfr_veille.retient_entree(_entree(titre), [mot])


def test_9d_mot_cherche_dans_le_texte_complet_avant_la_coupe():
    flux = _rss_xml(_rss_item(resume="x " * 400 + "zzproduit lointain"))
    (entree,) = certfr_veille.analyser_flux_rss(flux, type_doc="avis")
    assert len(entree.resume) == certfr_veille.MAX_RESUME and "zzproduit" not in entree.resume
    assert certfr_veille.retient_entree(entree, ["zzproduit"])


@pytest.mark.parametrize("saisie", [["exchange; fortinet"], ["exchange\nfortinet"], ["exchange;\r\nfortinet;"]])
def test_9d_point_virgule_et_retour_a_la_ligne_separent_les_mots(saisie):
    assert certfr_veille.valider_mots(saisie) == ["exchange", "fortinet"]


def test_9d_3_le_nombre_de_mots_se_compte_apres_decoupage():
    with pytest.raises(ValueError):
        certfr_veille.valider_mots([";".join(f"mot {n}" for n in range(51))])


@pytest.mark.parametrize("mots", [["e\u0301"], ["a-"], ["--"], ["''"], [";"]])
def test_9d_3_mot_trop_court_une_fois_normalise_refuse(mots):
    with pytest.raises(ValueError):
        certfr_veille.valider_mots(mots)


def test_9d_mot_decompose_enregistre_compose():
    assert certfr_veille.valider_mots(["de\u0301mo"]) == ["d\u00e9mo"]
