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
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import certfr, netguard


def _payload_avis_valide(reference: str = "CERTFR-2026-AVI-1746") -> dict:
    return {
        "reference": reference,
        "title": "Multiples vulnerabilites dans Produit Fictif (< 8.2.30)",
        "summary": "Des failles permettent une execution de code a distance.",
        "content": "<script>alert('xss')</script><p>Contenu HTML complet</p>",
        "initial_release_date": "2026-12-17T00:00:00",
        "last_revision_date": "2026-12-18T00:00:00",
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
    ):
        self.statut = statut
        self.content_type = content_type
        self.corps = corps
        self.entetes = entetes or {}
        self.delai = delai
        self.stream_chunks = stream_chunks
        self.requetes: list[dict] = []
        self.chunks_envoyes = 0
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

    def _fausse_url(ref: certfr.ReferenceCertFr) -> str:
        url_officielle = certfr.construire_url_json(ref)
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
    # Flux chunked sans Content-Length : 200 morceaux de 4 Ko = 800 Ko > limite de 16 Ko
    serveur = _FauxServeurCertFr(stream_chunks=(b"a" * 4096, 200))
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        with pytest.raises(certfr.ReponseTropVolumineuseCertFrError) as exc_info:
            certfr.recuperer_avis("CERTFR-2026-AVI-1746", max_octets=16384)
        assert exc_info.value.code == certfr.CODE_TROP_VOLUMINEUX
        assert serveur.chunks_envoyes < 200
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
        "initial_release_date": "",  # vide
        "last_revision_date": None,  # absent
        "cves": "CVE-2026-99001",  # mauvais type (str au lieu de list)
        "affected_systems": {"description": "bad"},  # mauvais type
        "risks": [{"description": "Risque valide"}, 42],  # un valide + un mauvais element
        "links": [],  # liste vide valide
        # revisions absent
    }
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    avis = certfr.normaliser_avis(payload, ref)

    assert avis.titre == ""
    assert avis.resume == ""
    assert avis.date_publication == ""
    assert avis.date_revision == ""
    assert avis.cves == ()
    assert avis.produits == ()
    assert avis.risques == ("Risque valide",)
    assert avis.liens == ()
    assert avis.revisions == ()
    assert set(avis.champs_manquants) == {
        "titre",
        "resume",
        "date_publication",
        "date_revision",
        "cves",
        "produits",
        "revisions",
    }


# ---------------------------------------------------------------------------
# Critere 8 : comparaison pure de deux versions d'un avis
# ---------------------------------------------------------------------------


def test_critere_8_comparer_avis_fonction_pure():
    ref = certfr.analyser_reference("CERTFR-2026-AVI-1746")
    p1 = _payload_avis_valide("CERTFR-2026-AVI-1746")
    p2 = _payload_avis_valide("CERTFR-2026-AVI-1746")
    p2["last_revision_date"] = "2026-12-20T00:00:00"
    p2["cves"].append({"name": "CVE-2026-99003", "url": "https://www.cve.org/CVERecord?id=CVE-2026-99003"})
    p2["revisions"].append({"revision_date": "2026-12-20", "description": "Ajout CVE-2026-99003"})

    v1 = certfr.normaliser_avis(p1, ref)
    v2 = certfr.normaliser_avis(p2, ref)

    assert certfr.comparer_avis(v1, v1) == []
    assert certfr.comparer_avis(v1, v2) == ["date_revision", "cves", "revisions"]
    # Purete : v1 et v2 sont immuables et inchanges
    assert len(v1.cves) == 2
    assert len(v2.cves) == 3
