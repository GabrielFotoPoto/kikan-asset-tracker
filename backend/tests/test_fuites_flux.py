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
"""Tests unitaires du module isole de veille fuites fournisseurs (lot FB.1).

Couvre les criteres 1, 2 et la detection de trou du critere 5 du cadrage :
- correspondance locale par mots entiers sans regex (casse, accents, (via X), alias),
- analyse RSS sure via defusedxml (DOCTYPE, entites, bornes, nettoyage texte/BiDi,
  niveaux, liens stricts https://frenchbreaches.com/..., absence de corps/HTML/images),
- transport durci via certfr.telecharger_octets (plafond 2 Mo sans toucher aux 512 Ko
  CERT-FR, redirection 302, delai, netguard, Content-Type/Encoding),
- detection de trou de lecture.
Donnees ZZ-TEST uniquement, aucun appel reseau externe.
"""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import threading
import time
import xml.sax.saxutils as saxutils

import pytest

from app import certfr, fuites_flux


def _item_rss(
    *,
    titre: str = "Incident ZZ-TEST",
    niveau: str | None = "confirmed",
    pubdate: str = "Mon, 28 Dec 2026 08:00:00 +0100",
    lien: str | None = "https://frenchbreaches.com/alertes/zz-test-1/",
    description: str = "<p>Corps HTML sensible ZZ-TEST-SECRET-BODY</p>",
    content_encoded: str = "<div>Article complet ZZ-TEST-SECRET-CONTENT</div>",
    enclosure_url: str = "https://frenchbreaches.com/img/zz-test.png",
) -> str:
    cat = f"<category>{saxutils.escape(niveau)}</category>" if niveau is not None else ""
    lk = f"<link>{saxutils.escape(lien)}</link>" if lien is not None else ""
    return (
        "<item>"
        f"<title>{saxutils.escape(titre)}</title>"
        f"{lk}"
        f"<pubDate>{saxutils.escape(pubdate)}</pubDate>"
        f"{cat}"
        f"<description>{saxutils.escape(description)}</description>"
        f"<content:encoded>{saxutils.escape(content_encoded)}</content:encoded>"
        f'<enclosure url="{saxutils.escape(enclosure_url)}" type="image/png" length="1234" />'
        "</item>"
    )


def _flux_xml(*items: str, racine: str = "rss", avec_channel: bool = True) -> bytes:
    corps = "".join(items)
    inner = f"<channel><title>Flux ZZ-TEST</title>{corps}</channel>" if avec_channel else corps
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<{racine} version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
        f"{inner}"
        f"</{racine}>"
    ).encode("utf-8")


class _FauxServeurRss:
    """Serveur HTTP local (127.0.0.1, port ephemere) simulant le flux RSS."""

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
                cfg = parent.routes.get(
                    self.path,
                    {"statut": 404, "corps": b"Not Found", "content_type": "text/plain"},
                )
                try:
                    delai = cfg.get("delai", 0.0)
                    if delai > 0:
                        time.sleep(delai)
                    self.send_response(cfg.get("statut", 200))
                    ct = cfg.get("content_type", "application/rss+xml; charset=utf-8")
                    if ct is not None:
                        self.send_header("Content-Type", ct)
                    for k, v in cfg.get("entetes", {}).items():
                        self.send_header(k, v)
                    stream_chunks = cfg.get("stream_chunks")
                    if stream_chunks is not None:
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        morceau, nb = stream_chunks
                        for _ in range(nb):
                            self.wfile.write(f"{len(morceau):x}\r\n".encode("ascii"))
                            self.wfile.write(morceau)
                            self.wfile.write(b"\r\n")
                            self.wfile.flush()
                            parent.chunks_envoyes += 1
                        self.wfile.write(b"0\r\n\r\n")
                        self.wfile.flush()
                        parent.fin_envoyee = True
                        return
                    corps = cfg.get("corps", b"")
                    self.send_header("Content-Length", str(len(corps)))
                    self.end_headers()
                    self.wfile.write(corps)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *args):
        self._srv.shutdown()
        self._srv.server_close()
        self._thread.join(timeout=2)


def _brancher_serveur(monkeypatch, srv: _FauxServeurRss, chemin: str = "/feed.xml") -> None:
    monkeypatch.setattr(certfr, "_RESEAU_PRIVE_AUTORISE", True)
    monkeypatch.setattr(fuites_flux, "_url_flux_transport", lambda: f"http://127.0.0.1:{srv.port}{chemin}")


# --- Critere 1 : correspondance locale mots entiers, alias et (via X) ---


def test_critere1_correspondance_mots_entiers_via_et_niveau():
    flux = _flux_xml(
        _item_rss(
            titre="Mairie ZZ-TEST",
            niveau="confirmed",
            lien="https://frenchbreaches.com/alertes/zz-test-mairie/",
        ),
        _item_rss(
            titre="Client ZZ-TEST (via Beta ZZ-TEST)",
            niveau="credible",
            lien="https://frenchbreaches.com/alertes/zz-test-client/",
        ),
    )
    lecture = fuites_flux.analyser_flux(flux)
    assert len(lecture.entrees) == 2

    suivis = [
        fuites_flux.FournisseurSuivi(id=1, nom="Alpha ZZ-TEST", alias=("Beta ZZ-TEST",)),
        fuites_flux.FournisseurSuivi(id=2, nom="Air ZZ-TEST"),
    ]

    # "Air ZZ-TEST" ne doit pas matcher "Mairie ZZ-TEST" (pas de sous-chaine)
    assert fuites_flux.correspondances(lecture.entrees[0].titre, suivis) == []

    # "(via Beta ZZ-TEST)" matche l'alias de "Alpha ZZ-TEST"
    res = fuites_flux.correspondances(lecture.entrees[1].titre, suivis)
    assert len(res) == 1
    assert res[0].fournisseur_id == 1
    assert res[0].nom_fournisseur == "Alpha ZZ-TEST"
    assert res[0].terme_trouve == "Beta ZZ-TEST"
    assert lecture.entrees[1].niveau == "credible"
    assert lecture.entrees[1].est_confirme is False


def test_correspondance_mot_entier_air_ne_matche_pas_mairie():
    suivis = [fuites_flux.FournisseurSuivi(id=1, nom="Air")]
    assert fuites_flux.correspondances("Mairie ZZ-TEST", suivis) == []


def test_correspondance_supprime_caracteres_invisibles_cf_sans_couper_mot():
    suivis = [fuites_flux.FournisseurSuivi(id=1, nom="Alpha ZZ-TEST")]
    res = fuites_flux.correspondances("Incident Al\u200bpha ZZ\u200e-TEST", suivis)
    assert [c.fournisseur_id for c in res] == [1]


def test_correspondance_sans_casse_accents_ligatures_et_ponctuation():
    suivis = [
        fuites_flux.FournisseurSuivi(
            id=10,
            nom="\u00c9nergie \u0152uvre ZZ-TEST",
            alias=("Soci\u00e9t\u00e9-Gamma ZZ-TEST",),
        ),
    ]
    res1 = fuites_flux.correspondances("Incident chez ENERGIE OEUVRE ZZ-TEST (France)", suivis)
    assert [c.fournisseur_id for c in res1] == [10]

    res2 = fuites_flux.correspondances("Portail client (via Societe Gamma ZZ-TEST)", suivis)
    assert [c.fournisseur_id for c in res2] == [10]
    assert res2[0].terme_trouve == "Soci\u00e9t\u00e9-Gamma ZZ-TEST"


def test_correspondance_deduplique_meme_fournisseur_et_ignore_termes_vides():
    suivis = [
        fuites_flux.FournisseurSuivi(id=1, nom="Delta ZZ-TEST", alias=("Delta-ZZ-TEST", "   ", "---")),
        fuites_flux.FournisseurSuivi(id=2, nom="---", alias=("",)),
    ]
    res = fuites_flux.correspondances("Delta ZZ-TEST et Delta-ZZ-TEST", suivis)
    assert len(res) == 1
    assert res[0].fournisseur_id == 1


def test_correspondance_sans_regex_aucun_redos_ni_erreur():
    # Caracteres metaregex qui feraient echouer ou exploser une regex naive
    suivis = [
        fuites_flux.FournisseurSuivi(
            id=1,
            nom="(a+)+$ [invalide ZZ-TEST",
            alias=(".*ZZ-TEST.*",),
        ),
    ]
    titre = "a" * 80 + " ZZ-TEST"
    debut = time.monotonic()
    res = fuites_flux.correspondances(titre, suivis)
    duree = time.monotonic() - debut
    assert duree < 0.2
    assert len(res) == 1


# --- Critere 2 : securite XML, nettoyage, niveaux, liens et sobriete ---


def test_analyser_flux_refuse_doctype_et_entites():
    xml_dtd = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b'<rss version="2.0"><channel><item><title>&xxe;</title></item></channel></rss>'
    )
    with pytest.raises(fuites_flux.FormatFluxFuitesError) as exc_info:
        fuites_flux.analyser_flux(xml_dtd)
    assert exc_info.value.code == "format_inattendu"

    xml_billion = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
        b'<rss version="2.0"><channel><item><title>&lol2;</title></item></channel></rss>'
    )
    with pytest.raises(fuites_flux.FormatFluxFuitesError) as exc_info2:
        fuites_flux.analyser_flux(xml_billion)
    assert exc_info2.value.code == "format_inattendu"


def test_analyser_flux_refuse_doctype_sans_entite():
    xml_dtd_seule = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b"<!DOCTYPE rss>"
        b'<rss version="2.0"><channel><item>'
        b"<title>Incident ZZ-TEST</title>"
        b"<pubDate>Mon, 28 Dec 2026 08:00:00 +0100</pubDate>"
        b"</item></channel></rss>"
    )
    with pytest.raises(fuites_flux.FormatFluxFuitesError) as exc_info:
        fuites_flux.analyser_flux(xml_dtd_seule)
    assert exc_info.value.code == "format_inattendu"


@pytest.mark.parametrize(
    "payload",
    [
        b"\xff\xfe\x00",
        b"<html><body>pas un rss</body></html>",
        b'<?xml version="1.0"?><feed><entry><title>Atom</title></entry></feed>',
        b'<?xml version="1.0"?><rss version="2.0"></rss>',
        b'<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>',
        b'<?xml version="1.0"?><rss version="2.0"><channel><item><title>tronque',
    ],
)
def test_analyser_flux_refuse_formats_inattendus(payload):
    with pytest.raises(fuites_flux.FormatFluxFuitesError) as exc_info:
        fuites_flux.analyser_flux(payload)
    assert exc_info.value.code == "format_inattendu"


def test_analyser_flux_plafond_100_entrees():
    items = [
        _item_rss(
            titre=f"Fournisseur ZZ-TEST-{i}",
            lien=f"https://frenchbreaches.com/alertes/zz-test-{i}/",
        )
        for i in range(120)
    ]
    lecture = fuites_flux.analyser_flux(_flux_xml(*items))
    assert len(lecture.entrees) == 100
    assert lecture.tronque is True
    assert lecture.flux_plein is True


def test_analyser_flux_niveaux_liste_blanche_et_nettoyage_titre():
    titre_sale = "  Societe\u202e \u0085ZZ-TEST  " + ("X" * 350)
    flux = _flux_xml(
        _item_rss(titre=titre_sale, niveau="confirmed", lien="https://frenchbreaches.com/alertes/zz-1/"),
        _item_rss(titre="ZZ-TEST 2", niveau="confirmed_provider", lien="https://frenchbreaches.com/alertes/zz-2/"),
        _item_rss(titre="ZZ-TEST 3", niveau="credible", lien="https://frenchbreaches.com/alertes/zz-3/"),
        _item_rss(titre="ZZ-TEST 4", niveau="potential_provider", lien="https://frenchbreaches.com/alertes/zz-4/"),
        _item_rss(titre="ZZ-TEST 5", niveau="niveau_inconnu", lien="https://frenchbreaches.com/alertes/zz-5/"),
        _item_rss(titre="ZZ-TEST 6", niveau=None, lien="https://frenchbreaches.com/alertes/zz-6/"),
    )
    lecture = fuites_flux.analyser_flux(flux)
    assert len(lecture.entrees) == 6

    e0 = lecture.entrees[0]
    assert "\u202e" not in e0.titre
    assert "\u0085" not in e0.titre
    assert len(e0.titre) == 300
    assert e0.niveau == "confirmed"
    assert e0.est_confirme is True

    assert lecture.entrees[1].niveau == "confirmed_provider"
    assert lecture.entrees[1].est_confirme is True
    assert lecture.entrees[2].niveau == "credible"
    assert lecture.entrees[2].est_confirme is False
    assert lecture.entrees[3].niveau == "potential_provider"
    assert lecture.entrees[3].est_confirme is False
    assert lecture.entrees[4].niveau == fuites_flux.NIVEAU_NON_CONFIRME
    assert lecture.entrees[4].est_confirme is False
    assert lecture.entrees[5].niveau == fuites_flux.NIVEAU_NON_CONFIRME
    assert lecture.entrees[5].est_confirme is False


def test_analyser_flux_plusieurs_niveaux_differents_donne_non_confirme():
    flux = _flux_xml(
        (
            "<item>"
            "<title>Conflit niveaux ZZ-TEST</title>"
            "<pubDate>Mon, 28 Dec 2026 08:00:00 +0100</pubDate>"
            "<category>confirmed</category>"
            "<category>credible</category>"
            "</item>"
        ),
        (
            "<item>"
            "<title>Niveau unique avec bruit ZZ-TEST</title>"
            "<pubDate>Mon, 28 Dec 2026 08:05:00 +0100</pubDate>"
            "<category>credible</category>"
            "<category>autre_etiquette</category>"
            "</item>"
        ),
    )
    lecture = fuites_flux.analyser_flux(flux)
    assert len(lecture.entrees) == 2
    assert lecture.entrees[0].niveau == fuites_flux.NIVEAU_NON_CONFIRME
    assert lecture.entrees[1].niveau == "credible"


def test_analyser_flux_titre_avec_element_imbrique():
    flux = _flux_xml(
        (
            "<item>"
            "<title>Incident <b>Beta</b> ZZ-TEST</title>"
            "<pubDate>Mon, 28 Dec 2026 08:00:00 +0100</pubDate>"
            "</item>"
        )
    )
    lecture = fuites_flux.analyser_flux(flux)
    assert len(lecture.entrees) == 1
    assert lecture.entrees[0].titre == "Incident Beta ZZ-TEST"


def test_analyser_flux_valide_liens_et_ignore_corps_html_et_images(caplog):
    flux = _flux_xml(
        _item_rss(titre="ZZ-TEST ok", lien="https://frenchbreaches.com/alertes/zz-ok/"),
        _item_rss(titre="ZZ-TEST autre hote", lien="https://evil.exemple.test/alertes/zz/"),
        _item_rss(titre="ZZ-TEST http", lien="http://frenchbreaches.com/alertes/zz/"),
        _item_rss(titre="ZZ-TEST port", lien="https://frenchbreaches.com:8443/alertes/zz/"),
        _item_rss(titre="ZZ-TEST userinfo", lien="https://u:p@frenchbreaches.com/alertes/zz/"),
        _item_rss(titre="ZZ-TEST traversal", lien="https://frenchbreaches.com/alertes/../secret"),
        _item_rss(titre="ZZ-TEST javascript", lien="javascript:alert(1)"),
    )
    with caplog.at_level(logging.DEBUG, logger="kikan.fuites_flux"):
        lecture = fuites_flux.analyser_flux(flux)

    assert lecture.entrees[0].lien == "https://frenchbreaches.com/alertes/zz-ok/"
    for entree in lecture.entrees[1:]:
        assert entree.lien is None

    # Aucun champ de corps HTML ou image conserve ni journalise
    for entree in lecture.entrees:
        assert not hasattr(entree, "description")
        assert not hasattr(entree, "content")
        assert not hasattr(entree, "enclosure")
        assert "ZZ-TEST-SECRET" not in repr(entree)
    assert "ZZ-TEST-SECRET" not in caplog.text


def test_analyser_flux_refuse_liens_encodes_et_caracteres_controle_ou_bidi():
    flux = _flux_xml(
        _item_rss(titre="ZZ-TEST enc-dots-min", lien="https://frenchbreaches.com/alertes/%2e%2e/secret"),
        _item_rss(titre="ZZ-TEST enc-dots-maj", lien="https://frenchbreaches.com/alertes/%2E%2e/secret"),
        _item_rss(titre="ZZ-TEST enc-bs-min", lien="https://frenchbreaches.com/alertes/%5csecret"),
        _item_rss(titre="ZZ-TEST enc-bs-maj", lien="https://frenchbreaches.com/alertes/%5Csecret"),
        _item_rss(titre="ZZ-TEST ctrl-c1", lien="https://frenchbreaches.com/alertes/zz\u0085test/"),
        _item_rss(titre="ZZ-TEST bidi", lien="https://frenchbreaches.com/alertes/zz\u202etest/"),
    )
    lecture = fuites_flux.analyser_flux(flux)
    assert len(lecture.entrees) == 6
    for entree in lecture.entrees:
        assert entree.lien is None


def test_analyser_flux_compte_entrees_ignorees_sans_titre_ou_date():
    flux = _flux_xml(
        _item_rss(
            titre="Fournisseur ZZ-TEST valide",
            lien="https://frenchbreaches.com/alertes/zz-valide/",
        ),
        (
            "<item>"
            "<title>Sans date ZZ-TEST</title>"
            "<link>https://frenchbreaches.com/alertes/zz-sans-date/</link>"
            "</item>"
        ),
        (
            "<item>"
            "<pubDate>Mon, 28 Dec 2026 08:00:00 +0100</pubDate>"
            "<link>https://frenchbreaches.com/alertes/zz-sans-titre/</link>"
            "</item>"
        ),
    )
    lecture = fuites_flux.analyser_flux(flux)
    assert len(lecture.entrees) == 1
    assert lecture.entrees[0].titre == "Fournisseur ZZ-TEST valide"
    assert lecture.ignorees == 2


def test_analyser_flux_doublon_seul_ne_compte_pas_comme_ignoree():
    item = _item_rss(
        titre="Doublon ZZ-TEST",
        lien="https://frenchbreaches.com/alertes/zz-doublon/",
    )
    lecture = fuites_flux.analyser_flux(_flux_xml(item, item))
    assert len(lecture.entrees) == 1
    assert lecture.ignorees == 0


# --- Critere 2 : transport durci via certfr.telecharger_octets ---


def test_telecharger_flux_reussit_et_accepte_corps_entre_512ko_et_2mo(monkeypatch):
    # Verifie que le plafond CERT-FR 512 Ko reste inchange
    assert certfr.REPONSE_MAX_OCTETS == 512 * 1024
    assert fuites_flux.MAX_OCTETS_FLUX == 2 * 1024 * 1024

    # Flux valide de ~700 Ko (> 512 Ko CERT-FR, < 2 Mo FrenchBreaches)
    rembourrage = "A" * 10000
    items = [
        _item_rss(
            titre=f"Fournisseur ZZ-TEST-{i}",
            lien=f"https://frenchbreaches.com/alertes/zz-big-{i}/",
            description=rembourrage,
        )
        for i in range(70)
    ]
    corps = _flux_xml(*items)
    assert 512 * 1024 < len(corps) < 2 * 1024 * 1024

    with _FauxServeurRss({"/feed.xml": {"corps": corps}}) as srv:
        _brancher_serveur(monkeypatch, srv)
        octets = fuites_flux.telecharger_flux()
        assert octets == corps
        assert len(srv.requetes) == 1
        req = srv.requetes[0]
        assert req["path"] == "/feed.xml"
        assert req["user_agent"] == "Kikan"
        assert req["accept_encoding"] == "identity"
        assert "ZZ-TEST" not in req["path"]


def test_telecharger_flux_refuse_redirection_302(monkeypatch):
    with _FauxServeurRss(
        {
            "/feed.xml": {
                "statut": 302,
                "corps": b"",
                "entetes": {"Location": "https://autre.exemple.test/feed.xml"},
            }
        }
    ) as srv:
        _brancher_serveur(monkeypatch, srv)
        with pytest.raises(certfr.RedirectionCertFrError) as exc_info:
            fuites_flux.telecharger_flux()
        assert exc_info.value.code == "redirection"


def test_telecharger_flux_refuse_corps_superieur_a_2mo_en_streaming(monkeypatch):
    morceau = b"x" * 65536  # 64 Ko
    # 40 morceaux = 2,5 Mo > 2 Mo
    with _FauxServeurRss({"/feed.xml": {"stream_chunks": (morceau, 40)}}) as srv:
        _brancher_serveur(monkeypatch, srv)
        with pytest.raises(certfr.ReponseTropVolumineuseCertFrError) as exc_info:
            fuites_flux.telecharger_flux()
        assert exc_info.value.code == "trop_volumineux"
        assert srv.fin_envoyee is False


def test_telecharger_flux_refuse_type_non_xml_et_gzip(monkeypatch):
    corps = _flux_xml(_item_rss())
    with _FauxServeurRss(
        {
            "/html": {"corps": b"<html>nope</html>", "content_type": "text/html; charset=utf-8"},
            "/gzip": {
                "corps": gzip.compress(corps),
                "content_type": "application/rss+xml",
                "entetes": {"Content-Encoding": "gzip"},
            },
        }
    ) as srv:
        _brancher_serveur(monkeypatch, srv, chemin="/html")
        with pytest.raises(fuites_flux.FormatFluxFuitesError) as exc_html:
            fuites_flux.telecharger_flux()
        assert exc_html.value.code == "format_inattendu"

        _brancher_serveur(monkeypatch, srv, chemin="/gzip")
        with pytest.raises(fuites_flux.FormatFluxFuitesError) as exc_gzip:
            fuites_flux.telecharger_flux()
        assert exc_gzip.value.code == "format_inattendu"


def test_telecharger_flux_refuse_adresse_privee_sans_flag_test(monkeypatch):
    monkeypatch.setattr(certfr, "_RESEAU_PRIVE_AUTORISE", False)
    monkeypatch.setattr(fuites_flux, "_url_flux_transport", lambda: "http://127.0.0.1:9/feed.xml")
    with pytest.raises(certfr.AdresseRefuseeCertFrError) as exc_info:
        fuites_flux.telecharger_flux()
    assert exc_info.value.code == "adresse_refusee"


# --- Critere 5 : detection de trou de lecture ---


def _lecture_fictive(nb: int, *, debut: datetime, pas_heures: int = 1, prefixe: str = "a") -> fuites_flux.LectureFlux:
    entrees = tuple(
        fuites_flux.EntreeFlux(
            titre=f"ZZ-TEST-{prefixe}-{i}",
            niveau="confirmed",
            publie_le=debut + timedelta(hours=i * pas_heures),
            lien=f"https://frenchbreaches.com/alertes/zz-{prefixe}-{i}/",
        )
        for i in range(nb)
    )
    return fuites_flux.LectureFlux(entrees=entrees, tronque=False, flux_plein=(nb >= 100))


def test_trou_possible_premiere_lecture_jamais_en_trou():
    base = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    lecture = _lecture_fictive(100, debut=base - timedelta(days=5))
    assert fuites_flux.trou_possible(lecture, dernier_succes=None) is False


def test_trou_possible_apres_7_jours_arret():
    maintenant = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    dernier_succes = maintenant - timedelta(days=7)
    # Flux glissant sur 5 jours : la plus ancienne entree est posterieure au dernier succes
    lecture = _lecture_fictive(50, debut=maintenant - timedelta(days=5))
    assert fuites_flux.trou_possible(lecture, dernier_succes=dernier_succes) is True


def test_trou_possible_zero_chevauchement_sur_flux_plein():
    maintenant = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    dernier_succes = maintenant - timedelta(hours=6)
    # Date plus ancienne <= dernier_succes, mais flux plein (100) et aucun lien en commun
    lecture = _lecture_fictive(100, debut=maintenant - timedelta(hours=8), pas_heures=0, prefixe="nouveau")
    liens_precedents = {f"https://frenchbreaches.com/alertes/zz-ancien-{i}/" for i in range(100)}
    assert (
        fuites_flux.trou_possible(
            lecture,
            dernier_succes=dernier_succes,
            liens_precedents=liens_precedents,
        )
        is True
    )


def test_trou_possible_faux_si_chevauchement_normal():
    maintenant = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    dernier_succes = maintenant - timedelta(hours=6)
    lecture = _lecture_fictive(100, debut=maintenant - timedelta(days=2), prefixe="commun")
    liens_precedents = {"https://frenchbreaches.com/alertes/zz-commun-0/"}
    assert (
        fuites_flux.trou_possible(
            lecture,
            dernier_succes=dernier_succes,
            liens_precedents=liens_precedents,
        )
        is False
    )


def test_trou_possible_faux_si_flux_non_plein_sans_chevauchement_et_date_ok():
    maintenant = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    dernier_succes = maintenant - timedelta(hours=6)
    lecture = _lecture_fictive(20, debut=maintenant - timedelta(hours=10), prefixe="b")
    liens_precedents = {"https://frenchbreaches.com/alertes/zz-a-0/"}
    assert (
        fuites_flux.trou_possible(
            lecture,
            dernier_succes=dernier_succes,
            liens_precedents=liens_precedents,
        )
        is False
    )


def test_trou_possible_flux_plein_sans_aucun_lien_valide_renvoie_vrai():
    maintenant = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    dernier_succes = maintenant - timedelta(hours=6)
    entrees = tuple(
        fuites_flux.EntreeFlux(
            titre=f"ZZ-TEST-sans-lien-{i}",
            niveau="confirmed",
            publie_le=maintenant - timedelta(hours=8),
            lien=None,
        )
        for i in range(100)
    )
    lecture = fuites_flux.LectureFlux(entrees=entrees, tronque=False, flux_plein=True)
    liens_precedents = {"https://frenchbreaches.com/alertes/zz-ancien-0/"}
    assert (
        fuites_flux.trou_possible(
            lecture,
            dernier_succes=dernier_succes,
            liens_precedents=liens_precedents,
        )
        is True
    )
    assert (
        fuites_flux.trou_possible(
            lecture,
            dernier_succes=dernier_succes,
            liens_precedents=frozenset(),
        )
        is True
    )
