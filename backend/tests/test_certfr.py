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
"""Tests unitaires du client CERT-FR isole (backend/app/certfr.py).

Couvre les 8 criteres du lot T2 : analyse stricte des references/URL,
refus sans appel sortant, construction d'URL sur l'hote fixe, protections
reseau (redirection, delai, taille coupee pendant la lecture, type MIME,
JSON invalide, 404, netguard), coherence de reference, normalisation en
texte simple sans content, champs manquants et comparaison pure.
Aucun appel reseau reel : serveur HTTP local en boucle locale uniquement.
"""
import asyncio
import gzip
import json
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from aiohttp import compression_utils

from app import certfr, netguard


def _payload_avis_valide(reference: str = "CERTFR-2026-AVI-1746", *, closed_at: str | None = None) -> dict:
    return {
        "reference": reference,
        "title": "Multiples vulnerabilites dans Produit Fictif (< 8.2.30)",
        "summary": "Des failles permettent une execution de code a distance.",
        "content": "<script>alert('xss')</script><p>Contenu HTML complet</p>",
        "closed_at": closed_at,
        "cves": [
            {"name": "CVE-2026-99001", "url": "https://www.cve.org/CVERecord?id=CVE-2026-99001"},
            {"name": "CVE-2026-99002", "url": "https://www.cve.org/CVERecord?id=CVE-2026-99002"},
        ],
        "affected_systems": [
            {
                "description": "Produit Fictif versions < 8.2.30",
                "product": {"name": "Produit Fictif", "vendor": {"name": "Editeur ZZ"}},
            }
        ],
        "risks": [
            {"description": "Execution de code arbitraire a distance"},
            {"description": "Atteinte a la confidentialite des donnees"},
        ],
        "links": [
            {"title": "Bulletin editeur", "url": "https://editeur.exemple.test/avis/1"},
            {"title": "Lien HTTP non securise", "url": "http://editeur.exemple.test/avis/2"},
            {"title": "Lien script", "url": "javascript:alert(1)"},
        ],
        "vendor_advisories": [
            {
                "published_at": "2026-12-17",
                "title": "Avis Editeur ZZ 2026-01",
                "url": "https://editeur.exemple.test/securite/2026-01",
            },
            {
                "published_at": "2026-12-18",
                "title": "Lien HTTP editeur",
                "url": "http://editeur.exemple.test/securite/2026-02",
            },
        ],
        "revisions": [
            {"revision_date": "2026-12-17", "description": "Version initiale"},
            {"revision_date": "2026-12-18", "description": "Ajout CVE-2026-99002"},
        ],
    }


class _FauxServeurCertFr:
    """Serveur HTTP local (127.0.0.1, port ephemere) simulant les reponses CERT-FR."""

    def __init__(
        self,
        *,
        statut: int = 200,
        content_type: str = "application/json; charset=utf-8",
        corps: bytes = b"{}",
        entetes: dict[str, str] | None = None,
        delai: float = 0.0,
        stream_chunks: tuple[bytes, int] | None = None,
        chunk_delai: float = 0.0,
        retenir_apres: int | None = None,
    ):
        self.statut = statut
        self.content_type = content_type
        self.corps = corps
        self.entetes = entetes or {}
        self.delai = delai
        self.stream_chunks = stream_chunks
        self.chunk_delai = chunk_delai
        self.retenir_apres = retenir_apres
        self.coupe_par_le_client = threading.Event()
        self.requetes: list[dict] = []
        self.chunks_envoyes = 0
        parent = self

        class Gestionnaire(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return None

            def _attendre_la_coupure(self):
                """La suite du flux n'est jamais envoyee : seul le client peut mettre fin a l'echange."""
                self.close_connection = True
                self.connection.settimeout(5)
                try:
                    coupe = self.connection.recv(1) == b""
                except TimeoutError:
                    coupe = False
                except OSError:   # fermeture avec des octets non lus : reinitialisation
                    coupe = True
                if coupe:
                    parent.coupe_par_le_client.set()

            def do_GET(self):
                parent.requetes.append(
                    {
                        "path": self.path,
                        "user_agent": self.headers.get("User-Agent"),
                        "accept": self.headers.get("Accept"),
                        "accept_encoding": self.headers.get("Accept-Encoding"),
                    }
                )
                try:
                    if parent.delai > 0:
                        time.sleep(parent.delai)
                    self.send_response(parent.statut)
                    if parent.content_type is not None:
                        self.send_header("Content-Type", parent.content_type)
                    for k, v in parent.entetes.items():
                        self.send_header(k, v)
                    if parent.stream_chunks is not None:
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        morceau, nb = parent.stream_chunks
                        for _ in range(nb):
                            if parent.chunks_envoyes == parent.retenir_apres:
                                self._attendre_la_coupure()
                                return
                            if parent.chunk_delai > 0:
                                time.sleep(parent.chunk_delai)
                            entete_chunk = f"{len(morceau):x}\r\n".encode("ascii")
                            self.wfile.write(entete_chunk + morceau + b"\r\n")
                            self.wfile.flush()
                            parent.chunks_envoyes += 1
                        self.wfile.write(b"0\r\n\r\n")
                        self.wfile.flush()
                    else:
                        self.send_header("Content-Length", str(len(parent.corps)))
                        self.end_headers()
                        self.wfile.write(parent.corps)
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


def _brancher_serveur_local(monkeypatch, serveur: _FauxServeurCertFr) -> list[str]:
    """Redirige uniquement le transport vers le serveur local dans les tests."""
    urls_appelees: list[str] = []

    def _fausse_url(ref: certfr.ReferenceCertFr, hote: str = certfr.HOTE_CERTFR) -> str:
        url_officielle = certfr.construire_url_json(ref, hote=hote)
        urls_appelees.append(url_officielle)
        return serveur.url_pour(f"/{ref.type_doc}/{ref.reference}/json/")

    monkeypatch.setattr(certfr, "_url_transport", _fausse_url)
    monkeypatch.setattr(certfr, "_RESEAU_PRIVE_AUTORISE", True)
    return urls_appelees


# ---------------------------------------------------------------------------
# Critere 1 : analyse et normalisation d'une reference ou URL valide
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("saisie", "ref_attendue", "type_attendu"),
    [
        ("CERTFR-2026-AVI-1746", "CERTFR-2026-AVI-1746", "avis"),
        ("certfr-2026-avi-1746", "CERTFR-2026-AVI-1746", "avis"),
        ("  \tCERTFR-2026-AVI-1746  \n", "CERTFR-2026-AVI-1746", "avis"),
        ("CERTFR-2026-ALE-014", "CERTFR-2026-ALE-014", "alerte"),
        ("  certfr-2026-ale-014 ", "CERTFR-2026-ALE-014", "alerte"),
        ("https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/", "CERTFR-2026-AVI-1746", "avis"),
        ("https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746", "CERTFR-2026-AVI-1746", "avis"),
        ("https://CERT.CYBER.GOUV.FR/avis/certfr-2026-avi-1746/", "CERTFR-2026-AVI-1746", "avis"),
        ("  https://cert.cyber.gouv.fr/alerte/CERTFR-2026-ALE-014/  ", "CERTFR-2026-ALE-014", "alerte"),
        ("https://cert.cyber.gouv.fr/alerte/CERTFR-2026-ALE-014/json/", "CERTFR-2026-ALE-014", "alerte"),
        ("https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/", "CERTFR-2026-AVI-1746", "avis"),
        ("https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746", "CERTFR-2026-AVI-1746", "avis"),
        ("https://WWW.CERT.SSI.GOUV.FR/avis/certfr-2026-avi-1746/", "CERTFR-2026-AVI-1746", "avis"),
        ("  https://www.cert.ssi.gouv.fr/alerte/CERTFR-2026-ALE-014/  ", "CERTFR-2026-ALE-014", "alerte"),
        ("https://www.cert.ssi.gouv.fr/alerte/CERTFR-2026-ALE-014/json/", "CERTFR-2026-ALE-014", "alerte"),
    ],
)
def test_critere_1_analyser_reference_valide(saisie, ref_attendue, type_attendu):
    res = certfr.analyser_reference(saisie)
    assert res.reference == ref_attendue
    assert res.type_doc == type_attendu


# ---------------------------------------------------------------------------
# Critere 2 : refus type et aucun appel sortant sur saisie invalide
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "saisie_invalide",
    [
        "",
        "   ",
        "https://evil.exemple.test/avis/CERTFR-2026-AVI-1746/",
        "https://cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        "https://www.cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        "https://cert.ssi.gouv.fr.exemple.test/avis/CERTFR-2026-AVI-1746/",
        "https://cert.cyber.gouv.fr.exemple.test/avis/CERTFR-2026-AVI-1746/",
        "https://cert.cyber.gouv.fr@exemple.test/avis/CERTFR-2026-AVI-1746/",
        "https://www.cert.ssi.gouv.fr.evil.test/avis/CERTFR-2026-AVI-1746/",
        "http://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        "http://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        "https://cert.cyber.gouv.fr:443/avis/CERTFR-2026-AVI-1746/",
        "https://www.cert.ssi.gouv.fr:443/avis/CERTFR-2026-AVI-1746/",
        "https://www.cert.ssi.gouv.fr:8443/avis/CERTFR-2026-AVI-1746/",
        "https://user:pass@cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        "https://user:pass@www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        "https://user@www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        "https://www.cert.ssi.gouv.fr/avis/../alerte/CERTFR-2026-ALE-014/",
        "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/..",
        "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/?x=1",
        "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/#ancre",
        "CERTFR-2026-ACT-001",
        "CERTFR-2026-CTI-001",
        "CERTFR-2026-IOC-001",
        "https://www.cert.ssi.gouv.fr/actualite/CERTFR-2026-ACT-001/",
        "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-ALE-014/",
        "https://www.cert.ssi.gouv.fr/alerte/CERTFR-2026-AVI-1746/",
        "Voir CERTFR-2026-AVI-1746",
        "CERTFR-2026-AVI-1746 urgent",
        "CERTFR-2026-AVI-1746\nextra",
        "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/ extra",
        "CERTFR-26-AVI-1746",
        "CERTFR-2026-AVI-12",
        "CERTFR-\u0662\u0660\u0662\u0666-AVI-1746",
        "CERTFR-\uff12\uff10\uff12\uff16-AVI-1746",
        "https://cert.cyber.gouv.fr/avis/CERTFR-\u0662\u0660\u0662\u0666-AVI-1746/",
        "https://cert.cyber.gouv.fr/avis/CERTFR-\uff12\uff10\uff12\uff16-AVI-1746/",
    ],
)
def test_critere_2_refus_type_sans_appel_sortant(monkeypatch, saisie_invalide):
    appels = []

    async def _interdit(*args, **kwargs):
        appels.append((args, kwargs))
        raise AssertionError("Aucun appel sortant ne doit avoir lieu")

    monkeypatch.setattr(certfr, "_telecharger_json", _interdit)

    with pytest.raises(certfr.ReferenceCertFrInvalideError) as exc_info:
        certfr.recuperer_avis(saisie_invalide)

    assert exc_info.value.code == certfr.CODE_REFERENCE_INVALIDE
    assert appels == []


# ---------------------------------------------------------------------------
# Critere 3 : URL construite sur l'hote fixe, jamais reprise de la saisie
# ---------------------------------------------------------------------------


def test_critere_3_url_construite_sur_hote_fixe(monkeypatch):
    assert certfr.HOTE_CERTFR == "cert.cyber.gouv.fr"
    assert certfr.HOTES_SAISIE_CERTFR == frozenset({"cert.cyber.gouv.fr", "www.cert.ssi.gouv.fr"})
    payload = _payload_avis_valide("CERTFR-2026-AVI-1746")
    serveur = _FauxServeurCertFr(corps=json.dumps(payload).encode("utf-8"))
    try:
        urls = _brancher_serveur_local(monkeypatch, serveur)
        avis = certfr.recuperer_avis("  https://WWW.CERT.SSI.GOUV.FR/avis/certfr-2026-avi-1746  ")
        assert urls == ["https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/json/"]
        assert serveur.requetes[0]["path"] == "/avis/CERTFR-2026-AVI-1746/json/"
        assert serveur.requetes[0]["user_agent"] == "Kikan"
        assert avis.url_source == "https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/"

        avis2 = certfr.recuperer_avis("  https://CERT.CYBER.GOUV.FR/avis/certfr-2026-avi-1746/  ")
        assert urls == [
            "https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/json/",
            "https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/json/",
        ]
        assert avis2.url_source == "https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/"
    finally:
        serveur.fermer()


def test_critere_3_url_alerte_construite_sur_hote_fixe():
    ref = certfr.analyser_reference("certfr-2026-ale-014")
    assert certfr.construire_url_json(ref) == "https://cert.cyber.gouv.fr/alerte/CERTFR-2026-ALE-014/json/"
    assert ref.url_page == "https://cert.cyber.gouv.fr/alerte/CERTFR-2026-ALE-014/"


# ---------------------------------------------------------------------------
# Critere 4 : erreurs typees distinctes sans detail interne
# ---------------------------------------------------------------------------


def test_critere_4_redirection_refusee(monkeypatch):
    serveur = _FauxServeurCertFr(
        statut=302,
        corps=b"",
        entetes={"Location": "https://autre.exemple.test/secret"},
    )
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.RedirectionCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746")
        assert exc_info.value.code == certfr.CODE_REDIRECTION
        assert "autre.exemple.test" not in str(exc_info.value)
        assert len(serveur.requetes) == 1
    finally:
        serveur.fermer()


def test_critere_4_delai_depasse(monkeypatch):
    serveur = _FauxServeurCertFr(corps=b"{}", delai=0.5)
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.DelaiCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746", timeout_sec=0.1)
        assert exc_info.value.code == certfr.CODE_DELAI_DEPASSE
        assert "127.0.0.1" not in str(exc_info.value)
    finally:
        serveur.fermer()


def test_critere_4_limite_taille_arret_pendant_lecture(monkeypatch):
    # Flux chunked sans Content-Length : 200 morceaux de 4 Ko = 800 Ko > limite de 16 Ko. Le serveur s'arrete apres 5 morceaux
    # (20 Ko) sans terminer le flux : le refus ne peut venir que d'une limite appliquee pendant la lecture. Compter les morceaux
    # ecrits sans cette retenue ne prouvait rien : le noyau peut tous les accepter avant que le client ait lu.
    serveur = _FauxServeurCertFr(stream_chunks=(b"a" * 4096, 200), retenir_apres=5)
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.ReponseTropVolumineuseCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746", max_octets=16384)
        assert exc_info.value.code == certfr.CODE_TROP_VOLUMINEUX
        assert serveur.chunks_envoyes < 200
        assert serveur.coupe_par_le_client.wait(5)
    finally:
        serveur.fermer()


def test_critere_4_type_non_json(monkeypatch):
    serveur = _FauxServeurCertFr(
        statut=200,
        content_type="text/html; charset=utf-8",
        corps=b"<html><body>Page HTML</body></html>",
    )
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.TypeReponseCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746")
        assert exc_info.value.code == certfr.CODE_TYPE_NON_JSON
        assert "Page HTML" not in str(exc_info.value)
    finally:
        serveur.fermer()


def test_critere_4_json_invalide(monkeypatch):
    serveur = _FauxServeurCertFr(statut=200, content_type="application/json", corps=b"{json casse")
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.JsonInvalideCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746")
        assert exc_info.value.code == certfr.CODE_JSON_INVALIDE
        assert "json casse" not in str(exc_info.value)
    finally:
        serveur.fermer()


def test_critere_4_404_introuvable(monkeypatch):
    serveur = _FauxServeurCertFr(statut=404, content_type="text/html", corps=b"Not Found")
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.AvisIntrouvableCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746")
        assert exc_info.value.code == certfr.CODE_INTROUVABLE
        assert "127.0.0.1" not in str(exc_info.value)
    finally:
        serveur.fermer()


def test_critere_4_erreur_http_500_et_journal_minimal(monkeypatch, caplog):
    serveur = _FauxServeurCertFr(statut=500, content_type="text/plain", corps=b"detail interne secret")
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with caplog.at_level("WARNING", logger="kikan.certfr"):
            with pytest.raises(certfr.ErreurHttpCertFrError) as exc_info:
                certfr.recuperer_avis("CERTFR-2026-AVI-1746")
        assert exc_info.value.code == certfr.CODE_ERREUR_HTTP
        assert "detail interne secret" not in str(exc_info.value)
        assert len(caplog.records) == 1
        assert caplog.records[0].getMessage() == "CERT-FR CERTFR-2026-AVI-1746 : erreur_http"
    finally:
        serveur.fermer()


def test_critere_4_json_non_objet_et_non_utf8(monkeypatch):
    for corps in (b"[1, 2, 3]", b"\xff\xfe"):
        serveur = _FauxServeurCertFr(statut=200, content_type="application/json", corps=corps)
        try:
            _brancher_serveur_local(monkeypatch, serveur)
            with pytest.raises(certfr.JsonInvalideCertFrError) as exc_info:
                certfr.recuperer_avis("CERTFR-2026-AVI-1746")
            assert exc_info.value.code == certfr.CODE_JSON_INVALIDE
        finally:
            serveur.fermer()


def test_critere_4_netguard_refuse_adresse_privee(monkeypatch):
    def _resoudre_prive(hote, port, *, reseau_prive=None, socktype=None):
        assert reseau_prive is False
        raise netguard.AdresseInterditeError("Adresse interdite")

    monkeypatch.setattr(netguard, "resoudre_cible", _resoudre_prive)
    resolveur = certfr._ResolveurCertFr(reseau_prive=False)

    with pytest.raises(certfr._AdresseRefusee):
        asyncio.run(resolveur.resolve(certfr.HOTE_CERTFR, 443))


# ---------------------------------------------------------------------------
# Critere 5 : reference dans le JSON differente de celle demandee -> refus
# ---------------------------------------------------------------------------


def test_critere_5_reference_incoherente_refusee(monkeypatch):
    payload = _payload_avis_valide("CERTFR-2026-AVI-9999")
    serveur = _FauxServeurCertFr(corps=json.dumps(payload).encode("utf-8"))
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.ReferenceIncoherenteCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746")
        assert exc_info.value.code == certfr.CODE_REFERENCE_INCOHERENTE
    finally:
        serveur.fermer()


# ---------------------------------------------------------------------------
# Critere 6 : structure typee en texte simple, bornes, sans content, liens
# ---------------------------------------------------------------------------


def test_critere_6_normalisation_sans_content_liens_et_bornes():
    payload = _payload_avis_valide("CERTFR-2026-AVI-1746")
    payload["title"] = "A" * (certfr.MAX_TITRE + 50)
    payload["cves"] = [{"name": f"CVE-2026-{i:05d}"} for i in range(certfr.MAX_CVES + 25)]

    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    avis = certfr.normaliser_avis(payload, ref)

    assert not hasattr(avis, "content")
    assert len(avis.titre) == certfr.MAX_TITRE
    assert len(avis.cves) == certfr.MAX_CVES
    assert avis.produits == ("Produit Fictif versions < 8.2.30",)
    assert len(avis.risques) == 2
    assert len(avis.revisions) == 2
    assert avis.champs_manquants == ()

    # Liens : https cliquable, http et javascript gardes en texte et non cliquables
    assert len(avis.liens) == 3
    assert avis.liens[0].url == "https://editeur.exemple.test/avis/1"
    assert avis.liens[0].cliquable is True
    assert avis.liens[1].url == "http://editeur.exemple.test/avis/2"
    assert avis.liens[1].cliquable is False
    assert avis.liens[2].url == "javascript:alert(1)"
    assert avis.liens[2].cliquable is False


# ---------------------------------------------------------------------------
# Critere 7 : champ absent ou mauvais type -> vide et cite dans manquants
# ---------------------------------------------------------------------------


def test_critere_7_champs_absents_ou_mauvais_type():
    payload = {
        "reference": "CERTFR-2026-AVI-1746",
        "title": 12345,  # mauvais type
        # summary absent
        "closed_at": "pas-une-date",  # format ISO invalide
        "cves": "CVE-2026-99001",  # mauvais type (str au lieu de list)
        "affected_systems": {"description": "bad"},  # mauvais type
        "risks": [{"description": "Risque valide"}, 42],  # un valide + un mauvais element
        "links": [],  # liste vide valide
        # vendor_advisories absent
        # revisions absent
    }
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    avis = certfr.normaliser_avis(payload, ref)

    assert avis.titre == ""
    assert avis.resume == ""
    assert avis.date_publication == ""
    assert avis.date_revision == ""
    assert avis.date_cloture is None
    assert avis.cves == ()
    assert avis.produits == ()
    assert avis.risques == ("Risque valide",)
    assert avis.liens == ()
    assert avis.avis_editeurs == ()
    assert avis.revisions == ()
    assert set(avis.champs_manquants) == {
        "titre",
        "resume",
        "date_publication",
        "date_revision",
        "date_cloture",
        "cves",
        "produits",
        "avis_editeurs",
        "revisions",
    }


# ---------------------------------------------------------------------------
# Critere 8 : comparaison pure de deux versions d'un avis
# ---------------------------------------------------------------------------


def test_critere_8_comparer_avis_fonction_pure():
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    p1 = _payload_avis_valide("CERTFR-2026-AVI-1746")
    p2 = _payload_avis_valide("CERTFR-2026-AVI-1746", closed_at="2026-12-21T12:00:00")
    p2["cves"].append({"name": "CVE-2026-99003", "url": "https://www.cve.org/CVERecord?id=CVE-2026-99003"})
    p2["revisions"].append({"revision_date": "2026-12-20", "description": "Ajout CVE-2026-99003"})
    p2["vendor_advisories"].append(
        {
            "published_at": "2026-12-20",
            "title": "Correctif complementaire",
            "url": "https://editeur.exemple.test/securite/2026-03",
        }
    )

    v1 = certfr.normaliser_avis(p1, ref)
    v2 = certfr.normaliser_avis(p2, ref)

    assert certfr.comparer_avis(v1, v1) == []
    assert certfr.comparer_avis(v1, v2) == ["date_revision", "date_cloture", "cves", "avis_editeurs", "revisions"]
    # Purete : v1 et v2 sont immuables et inchanges
    assert len(v1.cves) == 2
    assert len(v2.cves) == 3


# ---------------------------------------------------------------------------
# Retouches revue securite et structure reelle CERT-FR
# ---------------------------------------------------------------------------


def test_json_tres_imbrique_et_grand_entier_refuses(monkeypatch):
    json_imbrique = b'{"a":' * 2000 + b"1" + b"}" * 2000
    json_champ_imbrique = (
        b'{"reference": "CERTFR-2026-AVI-1746", "extra": ' + b'{"a":' * 64 + b"1" + b"}" * 64 + b"}"
    )
    json_liste_imbriquee = b'{"reference": "CERTFR-2026-AVI-1746", "extra": ' + b"[" * 64 + b"1" + b"]" * 64 + b"}"
    json_grand_entier = b'{"reference": "CERTFR-2026-AVI-1746", "n": ' + (b"9" * 5000) + b"}"
    for corps in (json_imbrique, json_champ_imbrique, json_liste_imbriquee, json_grand_entier):
        serveur = _FauxServeurCertFr(statut=200, content_type="application/json", corps=corps)
        try:
            _brancher_serveur_local(monkeypatch, serveur)
            with pytest.raises(certfr.JsonInvalideCertFrError) as exc_info:
                certfr.recuperer_avis("CERTFR-2026-AVI-1746")
            assert exc_info.value.code == certfr.CODE_JSON_INVALIDE
        finally:
            serveur.fermer()


def test_nettoyer_texte_retire_surrogates_c1_et_bidi():
    brut = (
        "Debut"
        "\u0080\u009f"  # controles C1
        "\ud800\udfff"  # surrogates isoles
        "\u061c\u200e\u200f"  # marques de sens d'ecriture ALM, LRM, RLM
        "\u202a\u202e"  # bidi LRE / RLO
        "\u2066\u2069"  # bidi LRI / PDI
        "Fin"
    )
    assert certfr._nettoyer_texte(brut, 100) == "DebutFin"


def test_lien_trop_long_jamais_tronque_et_cliquable():
    url_longue = "https://editeur.exemple.test/" + ("a" * (certfr.MAX_URL + 50))
    payload = _payload_avis_valide("CERTFR-2026-AVI-1746")
    payload["links"] = [{"title": "Lien trop long", "url": url_longue}]
    payload["vendor_advisories"] = [
        {"published_at": "2026-12-17", "title": "Avis trop long", "url": url_longue}
    ]
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    avis = certfr.normaliser_avis(payload, ref)

    for lien in avis.liens:
        assert not (len(lien.url) <= certfr.MAX_URL and lien.cliquable)
    for ae in avis.avis_editeurs:
        assert not (len(ae.url) <= certfr.MAX_URL and ae.cliquable)


def test_dates_calculees_avant_coupe_50_revisions_et_closed_at():
    payload = _payload_avis_valide("CERTFR-2026-ALE-014", closed_at="2026-12-22T09:30:00Z")
    # 60 revisions (ordre volontairement melange) + une date invalide ignoree
    revisions = [
        {"revision_date": f"2026-01-{jour:02d}", "description": f"Rev jan {jour}"}
        for jour in range(1, 32)
    ] + [
        {"revision_date": f"2026-02-{jour:02d}", "description": f"Rev fev {jour}"}
        for jour in range(1, 29)
    ] + [
        {"revision_date": "2026-03-01", "description": "Rev mars 1"},
        {"revision_date": "pas-une-date", "description": "Date cassee"},
    ]
    revisions.reverse()
    payload["revisions"] = revisions

    ref = certfr.analyser_reference("CERTFR-2026-ALE-014")
    avis = certfr.normaliser_avis(payload, ref)

    assert avis.date_publication == "2026-01-01"
    assert avis.date_revision == "2026-03-01"
    assert avis.date_cloture == "2026-12-22T09:30:00Z"
    assert len(avis.revisions) == certfr.MAX_REVISIONS
    assert avis.revisions[-1].date == "2026-03-01"
    assert avis.revisions[0].date == "2026-01-11"
    assert "date_publication" not in avis.champs_manquants
    assert "date_revision" not in avis.champs_manquants
    assert "date_cloture" not in avis.champs_manquants


def test_vendor_advisories_normalisation_et_bornes():
    payload = _payload_avis_valide("CERTFR-2026-AVI-1746")
    payload["vendor_advisories"].append(
        {
            "published_at": "2026-12-19",
            "title": "Script " + ("X" * certfr.MAX_TITRE),
            "url": "javascript:alert(1)",
        }
    )
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    avis = certfr.normaliser_avis(payload, ref)

    assert len(avis.avis_editeurs) == 3
    assert avis.avis_editeurs[0].cliquable is True
    assert avis.avis_editeurs[0].date_publication == "2026-12-17"
    assert avis.avis_editeurs[1].cliquable is False
    assert avis.avis_editeurs[2].cliquable is False
    assert len(avis.avis_editeurs[2].titre) == certfr.MAX_TITRE


@pytest.mark.parametrize(
    "hote_invalide",
    [
        "",
        "   ",
        "127.0.0.1",
        "192.168.1.10",
        "8.8.8.8",
        "::1",
        "[::1]",
        "2001:db8::1",
        "localhost",
        "test.localhost",
        "cert.local",
        "cert.internal",
        "intranet",
        "cert.cyber.gouv.fr:443",
        "https://cert.cyber.gouv.fr",
        "cert.cyber.gouv.fr/avis",
        "user@cert.cyber.gouv.fr",
        "cert cyber.gouv.fr",
        "cert.cyber.gouv.fr\n",
        "-bad.exemple.org",
        "bad-.exemple.org",
        "a..b.exemple.org",
        "cert.1234",
    ],
)
def test_hote_parametre_invalide_refuse_sans_appel(monkeypatch, hote_invalide):
    appels = []

    async def _interdit(*args, **kwargs):
        appels.append((args, kwargs))
        raise AssertionError("Aucun appel sortant ne doit avoir lieu")

    monkeypatch.setattr(certfr, "_telecharger_json", _interdit)

    with pytest.raises(certfr.HoteCertFrInvalideError) as exc_info:
        certfr.recuperer_avis("CERTFR-2026-AVI-1746", hote=hote_invalide)
    assert exc_info.value.code == certfr.CODE_HOTE_INVALIDE
    assert appels == []


def test_hote_parametre_valide_saisie_et_url_construite(monkeypatch):
    hote_custom = "cert.nouveau.exemple.org"
    payload = _payload_avis_valide("CERTFR-2026-AVI-1746")
    serveur = _FauxServeurCertFr(corps=json.dumps(payload).encode("utf-8"))
    try:
        urls = _brancher_serveur_local(monkeypatch, serveur)
        for saisie in (
            "CERTFR-2026-AVI-1746",
            f"https://{hote_custom}/avis/CERTFR-2026-AVI-1746/",
            "https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/",
            "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-1746/",
        ):
            avis = certfr.recuperer_avis(saisie, hote=hote_custom)
            assert avis.url_source == f"https://{hote_custom}/avis/CERTFR-2026-AVI-1746/"

        assert urls == [f"https://{hote_custom}/avis/CERTFR-2026-AVI-1746/json/"] * 4

        with pytest.raises(certfr.ReferenceCertFrInvalideError):
            certfr.analyser_reference("https://autre.exemple.org/avis/CERTFR-2026-AVI-1746/", hote=hote_custom)
    finally:
        serveur.fermer()


def test_envoi_compte_gouttes_coupe_par_delai(monkeypatch):
    serveur = _FauxServeurCertFr(stream_chunks=(b" ", 30), chunk_delai=0.05)
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.DelaiCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746", timeout_sec=0.15)
        assert exc_info.value.code == certfr.CODE_DELAI_DEPASSE
        assert serveur.chunks_envoyes < 30
    finally:
        serveur.fermer()


def test_netguard_refus_bout_en_bout_ip_privee_dns(monkeypatch):
    def _faux_getaddrinfo(host, port, *args, **kwargs):
        return [(2, 1, 6, "", ("10.0.0.42", port or 443))]

    monkeypatch.setattr(certfr, "_RESEAU_PRIVE_AUTORISE", False)
    monkeypatch.setattr(netguard.socket, "getaddrinfo", _faux_getaddrinfo)

    with pytest.raises(certfr.AdresseRefuseeCertFrError) as exc_info:
        certfr.recuperer_avis("CERTFR-2026-AVI-1746")
    assert exc_info.value.code == certfr.CODE_ADRESSE_REFUSEE


def test_docstring_signale_summary_texte_brut():
    doc = certfr.__doc__ or ""
    assert "summary" in doc
    assert "texte brut" in doc.lower()


@pytest.mark.parametrize(
    "date_borne",
    [
        "0001-01-01T00:00:00+14:00",
        "9999-12-31T23:59:59-14:00",
    ],
)
def test_date_iso_debordement_utc_traitee_comme_manquante(date_borne):
    brut = _payload_avis_valide(closed_at=date_borne)
    brut["revisions"] = [{"revision_date": date_borne, "description": "borne"}]
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    avis = certfr.normaliser_avis(brut, ref)
    assert avis.date_cloture is None
    assert avis.date_publication == ""
    assert avis.date_revision == ""
    assert "date_cloture" in avis.champs_manquants
    assert "date_publication" in avis.champs_manquants
    assert "date_revision" in avis.champs_manquants


@pytest.mark.parametrize(
    "hote_refuse",
    [
        "cert.corp",
        "cert.home",
        "cert.intranet",
        "cert.interne",
        "cert.private",
        "cert.test",
        "cert.onion",
        "cert.\u212aikan.example",
        "cert.cyber.gouv.\u212a",
    ],
)
def test_hote_suffixes_internes_et_non_ascii_kelvin_refuses(hote_refuse):
    with pytest.raises(certfr.HoteCertFrInvalideError):
        certfr.valider_hote_certfr(hote_refuse)


# ---------------------------------------------------------------------------
# Encodage du corps : seul un corps non encode est lu
# ---------------------------------------------------------------------------


def _espionner_decompression(monkeypatch) -> list[int]:
    appels: list[int] = []
    original = compression_utils.ZLibDecompressor.decompress_sync

    def _espion(self, data, *args, **kwargs):
        appels.append(len(data))
        return original(self, data, *args, **kwargs)

    monkeypatch.setattr(compression_utils.ZLibDecompressor, "decompress_sync", _espion)
    return appels


_JSON_QUI_DEPASSE_UNE_FOIS_OUVERT = json.dumps(_payload_avis_valide()).encode("utf-8") + b" " * 200_000
_JSON_COURT = json.dumps(_payload_avis_valide()).encode("utf-8")


@pytest.mark.parametrize(
    ("encodage", "corps"),
    [
        ("gzip", gzip.compress(_JSON_QUI_DEPASSE_UNE_FOIS_OUVERT)),
        ("deflate", zlib.compress(_JSON_QUI_DEPASSE_UNE_FOIS_OUVERT)),
        ("GZIP", gzip.compress(_JSON_COURT)),
        ("identity, gzip", gzip.compress(_JSON_COURT)),
        ("br", _JSON_COURT),
        ("zstd", _JSON_COURT),
        ("compress", _JSON_COURT),
    ],
)
def test_corps_encode_refuse_sans_etre_ouvert(monkeypatch, encodage, corps):
    assert len(corps) < 4096
    serveur = _FauxServeurCertFr(corps=corps, entetes={"Content-Encoding": encodage})
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        ouvertures = _espionner_decompression(monkeypatch)
        with pytest.raises(certfr.TypeReponseCertFrError):
            certfr.recuperer_avis("CERTFR-2026-AVI-1746", max_octets=4096)
        assert ouvertures == []
    finally:
        serveur.fermer()


@pytest.mark.parametrize("entetes", [{}, {"Content-Encoding": "identity"}])
def test_corps_non_encode_demande_et_lu(monkeypatch, entetes):
    serveur = _FauxServeurCertFr(corps=_JSON_COURT, entetes=entetes)
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        assert certfr.recuperer_avis("CERTFR-2026-AVI-1746").reference == "CERTFR-2026-AVI-1746"
        assert serveur.requetes[0]["accept_encoding"] == "identity"
    finally:
        serveur.fermer()


# ---------------------------------------------------------------------------
# Plafond 2000 CVE, totaux distincts (cves_total / produits_total) et avis hostile
# ---------------------------------------------------------------------------


def test_plafond_cves_2000_et_totaux_distincts_sous_et_au_dela():
    assert certfr.MAX_CVES == 2000
    assert certfr.MAX_PRODUITS == 200
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")

    # Sous le plafond (1568 CVE distinctes + doublons + invalides)
    payload_sous = _payload_avis_valide("CERTFR-2026-AVI-1746")
    payload_sous["cves"] = (
        [{"name": f"CVE-2026-{i:05d}"} for i in range(1568)]
        + [{"name": "CVE-2026-00001"}, {"name": "   "}, {"name": None}, 42, "CVE-2026-00002"]
    )
    payload_sous["affected_systems"] = (
        [{"description": f"Produit {i}"} for i in range(12)]
        + [{"description": "Produit 1"}, {"description": ""}, None, 99]
    )
    avis_sous = certfr.normaliser_avis(payload_sous, ref)
    assert len(avis_sous.cves) == 1568
    assert avis_sous.cves_total == 1568
    assert len(avis_sous.produits) == 12
    assert avis_sous.produits_total == 12

    # Au-dela des plafonds (2345 CVE distinctes, 235 produits distincts)
    payload_dessus = _payload_avis_valide("CERTFR-2026-AVI-1746")
    payload_dessus["cves"] = (
        [{"name": f"CVE-2026-{i:05d}"} for i in range(2345)]
        + [{"name": "CVE-2026-02344"}, {"name": ""}]
    )
    payload_dessus["affected_systems"] = (
        [{"description": f"Produit {i}"} for i in range(235)]
        + [{"description": "Produit 234"}, {"description": "  "}]
    )
    avis_dessus = certfr.normaliser_avis(payload_dessus, ref)
    assert len(avis_dessus.cves) == 2000
    assert avis_dessus.cves_total == 2345
    assert len(avis_dessus.produits) == 200
    assert avis_dessus.produits_total == 235

    # Champs absents ou invalides -> totaux a 0
    payload_vide = _payload_avis_valide("CERTFR-2026-AVI-1746")
    payload_vide["cves"] = "invalide"
    payload_vide["affected_systems"] = None
    avis_vide = certfr.normaliser_avis(payload_vide, ref)
    assert avis_vide.cves == ()
    assert avis_vide.cves_total == 0
    assert avis_vide.produits == ()
    assert avis_vide.produits_total == 0


def test_avis_hostile_512_ko_cves_courtes_et_elements_geants():
    import time
    import tracemalloc

    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    # 512 Ko remplis de CVE courtes distinctes (~29 000 entrees)
    payload = _payload_avis_valide("CERTFR-2026-AVI-1746")
    cves = [f"CVE-2026-{i:05d}" for i in range(29000)]
    payload["cves"] = cves
    brut_octets = json.dumps(payload).encode("utf-8")
    while len(brut_octets) > certfr.REPONSE_MAX_OCTETS:
        cves.pop()
        brut_octets = json.dumps(payload).encode("utf-8")
    assert len(brut_octets) <= certfr.REPONSE_MAX_OCTETS
    assert len(cves) > 25000

    tracemalloc.start()
    t0 = time.perf_counter()
    avis = certfr.normaliser_avis(json.loads(brut_octets.decode("utf-8")), ref)
    duree_ms = (time.perf_counter() - t0) * 1000.0
    _, pic_octets = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert len(avis.cves) == 2000
    assert avis.cves_total == len(cves)
    assert duree_ms < 2000.0
    assert pic_octets < 32 * 1024 * 1024

    # Elements geants et repetes sous 512 Ko
    payload_geant = _payload_avis_valide("CERTFR-2026-AVI-1746")
    chaine_geante = "X" * 20000
    payload_geant["cves"] = [chaine_geante] * 10 + [f"CVE-2026-{i:05d}" for i in range(5)]
    payload_geant["affected_systems"] = [chaine_geante] * 10
    avis_geant = certfr.normaliser_avis(payload_geant, ref)
    assert len(avis_geant.cves) == 6
    assert avis_geant.cves_total == 6
    assert len(avis_geant.cves[0]) == 64
    assert len(avis_geant.produits) == 1
    assert avis_geant.produits_total == 1
    assert len(avis_geant.produits[0]) == certfr.MAX_ELEMENT_TEXTE
