# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Essais unitaires et d'integration locale du lot E4a : connecteur API EDR en lecture seule.

Couvre E4-01 a E4-04 et les 8 exigences de conception (hote lie au secret, curseur deja vu,
chute/vide a confirmer, modules CVE/logiciels et 403, pages/plafonds/5 Mo/429/duree,
synchro 202 en arriere-plan et verrou 4_100_882, isolation CSV vs API dans edr_propositions,
et rejet avant reseau des chemins interdits).
Faux serveur HTTPS local uniquement, donnees fictives ZZ-TEST-*, ASCII strict.
"""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import logging
import os
import secrets
import ssl
import tempfile
import threading
import time

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import (  # noqa: E402
    appsettings,
    edr_connecteur_oauth_curseur as adaptateur,
    edr_import,
    edr_propositions,
    edr_socle,
    edr_sync,
    reminders,
)
from app.models import (  # noqa: E402
    Account,
    Asset,
    AssetStatus,
    AuditLog,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    Role,
    Ticket,
    TicketCorrectif,
)
from app.scope import GLOBAL  # noqa: E402


SECRET_CLIENT_ID = "zz-test-client-id-secret-999"
SECRET_CLIENT_SECRET = "zz-test-client-secret-top-secret-888"
SECRET_ACCOUNT_ID = "zz-test-account-id-777"
SECRET_ACCESS_TOKEN = "zz-test-bearer-token-666"


def _generer_certificat_local(tmp_path):
    """Genere une paire cle/certificat auto-signee pour 127.0.0.1."""
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sujet = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    maintenant = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(sujet)
        .issuer_name(sujet)
        .public_key(cle.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(maintenant - timedelta(minutes=5))
        .not_valid_after(maintenant + timedelta(hours=2))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(cle, hashes.SHA256())
    )
    cert_path = tmp_path / "srv.pem"
    key_path = tmp_path / "srv.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        cle.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    ctx_srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx_srv.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    ctx_cli = ssl.create_default_context(cafile=str(cert_path))
    return ctx_srv, ctx_cli


class _FauxServeurEdr:
    """Serveur HTTPS local configurable pour simuler l'API EDR sans aucun appel externe."""

    def __init__(self, handler_fn, ctx_srv):
        self.appels: list[tuple[str, str, dict, bytes]] = []
        self._handler_fn = handler_fn
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self._traiter("POST")

            def do_GET(self):
                self._traiter("GET")

            def _traiter(self, methode):
                longueur = int(self.headers.get("Content-Length") or "0")
                corps = self.rfile.read(longueur) if longueur > 0 else b""
                entetes = {k.lower(): v for k, v in self.headers.items()}
                parent.appels.append((methode, self.path, entetes, corps))
                statut, rep_headers, rep_body = parent._handler_fn(methode, self.path, entetes, corps)
                self.send_response(statut)
                for k, v in rep_headers.items():
                    self.send_header(k, v)
                if "Content-Length" not in rep_headers and "content-length" not in {k.lower() for k in rep_headers}:
                    self.send_header("Content-Length", str(len(rep_body)))
                self.end_headers()
                if rep_body:
                    self.wfile.write(rep_body)

            def log_message(self, format, *args):  # noqa: A002
                return

        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.server.socket = ctx_srv.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        self.url = f"https://127.0.0.1:{self.port}"
        self.hote_port = f"127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=3)


def _json_rep(payload: dict, statut: int = 200, extra_headers: dict | None = None):
    corps = json.dumps(payload).encode("utf-8")
    entetes = {"Content-Type": "application/json"}
    if extra_headers:
        entetes.update(extra_headers)
    return statut, entetes, corps


@pytest.fixture()
def session_memoire():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as session:
        yield session


@pytest.fixture()
def env_edr(monkeypatch):
    monkeypatch.setenv("KIKAN_EDR_CLIENT_ID", SECRET_CLIENT_ID)
    monkeypatch.setenv("KIKAN_EDR_CLIENT_SECRET", SECRET_CLIENT_SECRET)
    monkeypatch.setenv("KIKAN_EDR_ACCOUNT_ID", SECRET_ACCOUNT_ID)
    monkeypatch.setenv("KIKAN_EDR_RESEAU_PRIVE", "autoriser")
    monkeypatch.delenv("KIKAN_EDR_HOTE_AUTORISE", raising=False)


def _configurer_mode_api(session: Session, url: str, *, lire_cves: bool = True, lire_logiciels: bool = True):
    edr_socle.enregistrer_reglages(
        session,
        {
            "actif": True,
            "mode": "api",
            "url_api": url,
            "lire_cves": lire_cves,
            "lire_logiciels": lire_logiciels,
        },
    )
    session.commit()


def _peupler_cliche_api(session: Session, nb_machines: int = 6) -> EdrSource:
    src = EdrSource(
        nom=edr_sync.NOM_SOURCE_API,
        mode="api",
        derniere_lecture_le=datetime(2026, 12, 29, 8, 0, 0),
        dernier_statut="ok",
    )
    session.add(src)
    session.flush()
    for i in range(1, nb_machines + 1):
        m = EdrMachine(
            source_id=src.id,
            id_edr=f"ZZ-TEST-API-{i:03d}",
            nom_hote=f"ZZ-TEST-PC-{i:03d}",
            derniere_vue_le=datetime(2026, 12, 29, 8, 0, 0),
        )
        session.add(m)
        session.flush()
        session.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session.commit()
    return src


# --- Point 1 : secret lie a l'hote (KIKAN_EDR_HOTE_AUTORISE) ---

def test_point1_hote_autorise_obligatoire_et_normalisation_443(session_memoire, monkeypatch):
    monkeypatch.setenv("KIKAN_EDR_RESEAU_PRIVE", "autoriser")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    monkeypatch.delenv("KIKAN_EDR_HOTE_AUTORISE", raising=False)
    with pytest.raises(HTTPException) as exc:
        edr_socle.enregistrer_reglages(session_memoire, {"url_api": "https://api.exemple.test"})
    assert exc.value.status_code == 422

    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test")
    reg = edr_socle.enregistrer_reglages(session_memoire, {"url_api": "https://api.exemple.test:443/"})
    assert reg["url_api"] == "https://api.exemple.test"

    with pytest.raises(HTTPException) as exc_diff:
        edr_socle.enregistrer_reglages(session_memoire, {"url_api": "https://autre.exemple.test"})
    assert exc_diff.value.status_code == 422

    with pytest.raises(HTTPException) as exc_http:
        edr_socle.enregistrer_reglages(session_memoire, {"url_api": "http://api.exemple.test"})
    assert exc_http.value.status_code == 422


def test_point1_url_api_non_modifiable_par_v1():
    with pytest.raises(Exception):
        edr_import.ReglagesEdrIn(url_api="https://api.exemple.test")


def test_point1_hote_recontrole_avant_chaque_envoi_zero_appel(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def handler(methode, path, entetes, corps):
        return _json_rep({"access_token": SECRET_ACCESS_TOKEN})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "autre.exemple.test:443")
        with pytest.raises(edr_sync.HoteNonAutoriseEdrError):
            client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
            client.requete("POST", adaptateur.CHEMIN_TOKEN, body=b"{}")
        assert len(srv.appels) == 0


# --- Chemins interdits rejetes avant tout envoi reseau ---

@pytest.mark.parametrize(
    "methode,chemin",
    [
        ("POST", "/nebula/v1/users"),
        ("GET", "/nebula/v1/users"),
        ("GET", "/nebula/v1/policies/42/secret"),
        ("POST", "/nebula/v1/policies/42/secret"),
        ("POST", "/nebula/v1/drive-encryption/export/recovery-keys"),
        ("POST", "/nebula/v1/jobs"),
        ("POST", "/nebula/v1/license/amend"),
        ("GET", "/nebula/v1/endpoints"),
        ("POST", "/nebula/v1/endpoints/../users"),
        ("POST", "/nebula/v1/autre"),
    ],
)
def test_chemins_interdits_rejetes_avant_reseau(tmp_path, env_edr, monkeypatch, methode, chemin):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def handler(m, p, e, c):
        return _json_rep({})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli, liste_blanche=adaptateur.LISTE_BLANCHE)
        with pytest.raises(edr_sync.CheminInterditEdrError):
            client.requete(methode, chemin, body=b"{}")
        assert len(srv.appels) == 0


# --- E4-01 : http://, IP interdite, redirection 302 ---

def test_e4_01_refus_http_ip_interdite_et_redirection_302(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    # 1. http:// refuse
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "127.0.0.1:8443")
    with pytest.raises(edr_sync.AdresseRefuseeEdrError):
        edr_sync.ClientHttpEdr("http://127.0.0.1:8443", ssl_context=ctx_cli)

    # 2. IP privee refusee par defaut (sans KIKAN_EDR_RESEAU_PRIVE=autoriser)
    monkeypatch.delenv("KIKAN_EDR_RESEAU_PRIVE", raising=False)
    def handler_ok(m, p, e, c):
        return _json_rep({"access_token": SECRET_ACCESS_TOKEN})

    with _FauxServeurEdr(handler_ok, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli, liste_blanche=adaptateur.LISTE_BLANCHE)
        with pytest.raises(edr_sync.AdresseRefuseeEdrError):
            client.requete("POST", adaptateur.CHEMIN_TOKEN, body=b"{}")
        assert len(srv.appels) == 0

    # 3. Redirection 302 refusee
    monkeypatch.setenv("KIKAN_EDR_RESEAU_PRIVE", "autoriser")
    def handler_302(m, p, e, c):
        return 302, {"Location": "https://malveillant.exemple.test/vol"}, b""

    with _FauxServeurEdr(handler_302, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli, liste_blanche=adaptateur.LISTE_BLANCHE)
        with pytest.raises(edr_sync.RedirectionRefuseeEdrError):
            client.requete("POST", adaptateur.CHEMIN_TOKEN, body=b"{}")


# --- E4-02 : Content-Encoding gzip et reponse > 5 Mo ---

def test_e4_02_refus_gzip_et_reponse_trop_volumineuse(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def handler_gzip(m, p, e, c):
        return 200, {"Content-Type": "application/json", "Content-Encoding": "gzip"}, b'{"access_token":"x"}'

    with _FauxServeurEdr(handler_gzip, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli, liste_blanche=adaptateur.LISTE_BLANCHE)
        with pytest.raises(edr_sync.ReponseInvalideEdrError):
            client.requete("POST", adaptateur.CHEMIN_TOKEN, body=b"{}")

    def handler_gros(m, p, e, c):
        corps = b"{" + (b" " * (edr_sync.MAX_OCTETS_REPONSE + 64)) + b"}"
        return 200, {"Content-Type": "application/json"}, corps

    with _FauxServeurEdr(handler_gros, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli, liste_blanche=adaptateur.LISTE_BLANCHE)
        with pytest.raises(edr_sync.ReponseTropVolumineuseEdrError):
            client.requete("POST", adaptateur.CHEMIN_TOKEN, body=b"{}")


# --- E4-03 : secret absent des exceptions, journaux, etat et audit meme si renvoye par le serveur ---

def test_e4_03_secrets_absents_exceptions_journaux_et_etat(tmp_path, session_memoire, env_edr, monkeypatch, caplog):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def handler_fuite(m, p, e, c):
        corps_erreur = (
            f"Erreur auth client={SECRET_CLIENT_ID} secret={SECRET_CLIENT_SECRET} "
            f"account={SECRET_ACCOUNT_ID} token={SECRET_ACCESS_TOKEN}"
        ).encode("utf-8")
        return 401, {"Content-Type": "text/plain"}, corps_erreur

    with _FauxServeurEdr(handler_fuite, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        with caplog.at_level(logging.DEBUG):
            res = edr_sync.executer_synchronisation(
                session_memoire,
                acteur="admin-test",
                ssl_context=ctx_cli,
            )
        assert res["statut"] == "erreur"
        textes = [
            json.dumps(res),
            json.dumps(edr_socle.lire_reglages(session_memoire)),
            caplog.text,
            appsettings.get(session_memoire, edr_sync.CLE_API_ETAT) or "",
        ]
        for a in session_memoire.exec(select(AuditLog)).all():
            textes.append(a.detail or "")
        tout = "\n".join(textes)
        for secret in (SECRET_CLIENT_ID, SECRET_CLIENT_SECRET, SECRET_ACCOUNT_ID, SECRET_ACCESS_TOKEN):
            assert secret not in tout


# --- E4-04 : pagination 2 pages, liste blanche seule, ecriture atomique ---

def test_e4_04_pagination_2_pages_et_ecriture_atomique(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def handler(methode, path, entetes, corps):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN, "expires_in": 3600})
        assert entetes.get("authorization") == f"Bearer {SECRET_ACCESS_TOKEN}"
        assert entetes.get(adaptateur.ENTETE_COMPTE) == SECRET_ACCOUNT_ID
        data = json.loads(corps.decode("utf-8"))
        if path == adaptateur.CHEMIN_ENDPOINTS:
            assert data["page_size"] == adaptateur.PAGE_MACHINES
            if not data.get("next_cursor"):
                return _json_rep({
                    "endpoints": [
                        {"id": "ZZ-TEST-E1", "host_name": "ZZ-TEST-PC-01", "serial_number": "ZZ-TEST-SN-01",
                         "os_info": {"os_platform": "Linux"}, "last_seen_at": "2026-12-30T10:00:00Z"},
                    ],
                    "next_cursor": "cur-page-2",
                })
            assert data["next_cursor"] == "cur-page-2"
            return _json_rep({
                "endpoints": [
                    {"id": "ZZ-TEST-E2", "host_name": "ZZ-TEST-PC-02", "serial_number": "ZZ-TEST-SN-02",
                     "last_seen_at": "2026-12-30T10:05:00Z"},
                ],
                "next_cursor": None,
            })
        if path == adaptateur.CHEMIN_CVES:
            assert data["page_size"] == adaptateur.PAGE_CVES
            return _json_rep({
                "cves": [{"endpoint_id": "ZZ-TEST-E1", "cve_id": "CVE-2026-90010"}],
                "next_cursor": None,
            })
        if path == adaptateur.CHEMIN_LOGICIELS:
            assert data["page_size"] == adaptateur.PAGE_LOGICIELS
            return _json_rep({
                "software": [{"endpoint_id": "ZZ-TEST-E2", "name": "Navigateur Demo", "version": "12.0", "vendor": "Demo"}],
                "next_cursor": None,
            })
        return 404, {}, b""

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "ok"
        assert res["etat_cves"] == "lue"
        assert res["etat_logiciels"] == "lue"
        chemins_appeles = {(m, p) for m, p, _e, _c in srv.appels}
        assert chemins_appeles <= adaptateur.LISTE_BLANCHE
        machines = session_memoire.exec(select(EdrMachine)).all()
        assert len(machines) == 2
        cves = session_memoire.exec(select(EdrMachineCve)).all()
        assert len(cves) == 1 and cves[0].cve_id == "CVE-2026-90010"
        logiciels = session_memoire.exec(select(EdrMachineLogiciel)).all()
        assert len(logiciels) == 1 and logiciels[0].produit == "Navigateur Demo"


# --- Point 2 : curseur deja vu, curseur vers autre hote, structure inattendue, plafond atteint ---

def test_point2_curseur_deja_vu_et_lien_autre_hote_conservent_cliche(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)

    # 1. Curseur boucle
    def handler_boucle(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({
            "endpoints": [{"id": "ZZ-TEST-X1", "host_name": "ZZ-TEST-PC-X1"}],
            "next_cursor": "cur-meme",
        })

    with _FauxServeurEdr(handler_boucle, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2

    # 2. Curseur contenant une URL vers un autre hote -> jamais suivi
    def handler_autre_hote(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({
            "endpoints": [{"id": "ZZ-TEST-X1", "host_name": "ZZ-TEST-PC-X1"}],
            "next_cursor": "https://attaquant.exemple.test/nebula/v1/endpoints?page=2",
        })

    with _FauxServeurEdr(handler_autre_hote, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert len(srv.appels) == 2  # token + page 1 uniquement, jamais de suite
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2


def test_point2_structure_inattendue_et_plafond_pages(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)

    # Structure inattendue (cle endpoints absente)
    def handler_bad_struct(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({"inattendu": 123})

    with _FauxServeurEdr(handler_bad_struct, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2

    # Plafond de pages atteint avec curseur restant -> erreur, jamais de troncature silencieuse
    monkeypatch.setattr(adaptateur, "MAX_PAGES_PAR_CHEMIN", 2)
    compteur = {"n": 0}

    def handler_plafond(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        compteur["n"] += 1
        return _json_rep({
            "endpoints": [{"id": f"ZZ-TEST-P{compteur['n']}", "host_name": f"ZZ-TEST-PC-{compteur['n']}"}],
            "next_cursor": f"cur-{compteur['n']}",
        })

    with _FauxServeurEdr(handler_plafond, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2


# --- Point 3 : reponse 200 vide ou tres reduite -> a_confirmer, confirmation manuelle requise ---

def test_point3_reponse_vide_ou_chute_passe_a_confirmer_puis_confirmee(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)  # meme < MIN_DISPARUES, 0 machine = a_confirmer

    def handler_vide(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [], "next_cursor": None})
        return _json_rep({"cves": [], "software": [], "next_cursor": None})

    with _FauxServeurEdr(handler_vide, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        # Sans confirmation -> rien ecrit, etat a_confirmer
        res = edr_sync.executer_synchronisation(
            session_memoire, acteur="systeme", confirmer_disparitions=False, ssl_context=ctx_cli
        )
        assert res["statut"] == "a_confirmer"
        assert res["alerte_reduction"] is not None
        actives = session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()
        assert len(actives) == 2

        # Synchronisation manuelle confirmee -> remplace le cliche
        res_ok = edr_sync.executer_synchronisation(
            session_memoire, acteur="admin-test", confirmer_disparitions=True, ssl_context=ctx_cli
        )
        assert res_ok["statut"] == "ok"
        actives_apres = session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()
        assert len(actives_apres) == 0


# --- Point 4 : lire_cves / lire_logiciels, 422 si les deux faux, 403 nomme la partie, non_lue ---

def test_point4_modules_reglages_403_et_non_lue(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    # Les deux a False -> 422
    with pytest.raises(HTTPException) as exc:
        edr_socle.enregistrer_reglages(session_memoire, {"lire_cves": False, "lire_logiciels": False})
    assert exc.value.status_code == 422

    # 1. 403 sur CVE -> echec complet avec motif qui nomme CVE
    def handler_403_cve(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [{"id": "ZZ-TEST-1", "host_name": "ZZ-TEST-PC-1"}], "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return 403, {"Content-Type": "application/json"}, b'{"error":"forbidden"}'
        return _json_rep({"software": [], "next_cursor": None})

    with _FauxServeurEdr(handler_403_cve, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert "CVE" in (res["dernier_motif"] or "")
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 0

    # 2. lire_cves=False -> chemin CVE jamais appele, etat_cves == "non_lue"
    def handler_soft_only(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [{"id": "ZZ-TEST-1", "host_name": "ZZ-TEST-PC-1"}], "next_cursor": None})
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({"software": [], "next_cursor": None})
        raise AssertionError(f"Chemin non attendu : {path}")

    with _FauxServeurEdr(handler_soft_only, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=False, lire_logiciels=True)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "ok"
        assert res["etat_cves"] == "non_lue"
        assert res["etat_logiciels"] == "lue"


# --- Point 5 : duree_max_minutes 1..15 et HTTP 429 -> arret + delai_nouvel_essai ---

def test_point5_duree_max_bornes_et_429_respecte_delai_nouvel_essai(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    assert edr_socle.lire_reglages(session_memoire)["duree_max_minutes"] == 5
    with pytest.raises(HTTPException) as exc_bas:
        edr_socle.enregistrer_reglages(session_memoire, {"duree_max_minutes": 0})
    assert exc_bas.value.status_code == 422
    with pytest.raises(HTTPException) as exc_haut:
        edr_socle.enregistrer_reglages(session_memoire, {"duree_max_minutes": 16})
    assert exc_haut.value.status_code == 422
    edr_socle.enregistrer_reglages(session_memoire, {"duree_max_minutes": 10})
    assert edr_socle.lire_reglages(session_memoire)["duree_max_minutes"] == 10

    def handler_429(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return 429, {"Content-Type": "application/json", "Retry-After": "120"}, b'{"error":"rate"}'

    with _FauxServeurEdr(handler_429, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync.executer_synchronisation(session_memoire, acteur="systeme", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert "429" in (res["dernier_motif"] or "")
        assert res["prochain_essai_le"] is not None
        # Juste apres un 429, le passage planifie ne doit pas relancer avant delai_nouvel_essai_minutes
        assert edr_sync.est_due(session_memoire, maintenant=datetime.now(timezone.utc).replace(tzinfo=None)) is False


# --- Point 6 : verrou 4_100_882 (409 si concurrence, en_cours deduit du verrou) et reminders._loop ---

def test_point6_verrou_concurrence_et_etat_en_cours(monkeypatch):
    verrou_pris = threading.Event()
    liberer = threading.Event()

    @contextmanager
    def faux_verrou(cle):
        assert cle == edr_sync.VERROU_SYNC_API
        if verrou_pris.is_set():
            yield False
        else:
            verrou_pris.set()
            try:
                yield True
            finally:
                verrou_pris.clear()

    monkeypatch.setattr(edr_sync, "verrou_unique", faux_verrou)
    monkeypatch.setattr(edr_sync, "synchro_en_cours", lambda: verrou_pris.is_set())

    def travail_lent():
        liberer.wait(timeout=3)

    assert edr_sync.synchro_en_cours() is False
    assert edr_sync.demarrer_tache_verrouillee(travail_lent) is True
    assert edr_sync.synchro_en_cours() is True
    # Deuxieme lancement concurrent -> refuse (False -> route renvoie 409)
    assert edr_sync.demarrer_tache_verrouillee(travail_lent) is False
    liberer.set()
    for _ in range(50):
        if not edr_sync.synchro_en_cours():
            break
        time.sleep(0.02)
    assert edr_sync.synchro_en_cours() is False


def test_point6_reminders_loop_appelle_edr_en_dernier_avec_son_try(monkeypatch):
    ordre: list[str] = []
    appels_wait = {"n": 0}

    def faux_wait(sec):
        appels_wait["n"] += 1
        return appels_wait["n"] > 1

    monkeypatch.setattr(reminders._stop, "wait", faux_wait)
    monkeypatch.setattr(reminders, "tick", lambda: ordre.append("tick"))
    monkeypatch.setattr(reminders.certfr_veille_service, "passage_planifie", lambda: ordre.append("certfr"))
    monkeypatch.setattr(reminders.fuites_fournisseurs_service, "passage_planifie", lambda: ordre.append("fuites"))
    monkeypatch.setattr(reminders.edr_sync, "passage_planifie", lambda: ordre.append("edr"))

    reminders._loop()
    assert ordre == ["tick", "certfr", "fuites", "edr"]


# --- Point 7 : CSV et API ensemble, isolation par mode actif dans edr_propositions ---

def test_point7_propositions_lisent_seulement_le_mode_actif_sans_suppression(session_memoire, monkeypatch):
    # Creer un compte informatique, un actif, un ticket correctif avec CVE-2026-90001
    compte = Account(username="it-test", password_hash="x", role=Role.informatique, actif=True)
    session_memoire.add(compte)
    actif = Asset(
        identifiant_interne="ZZ-TEST-PC-01",
        numero_serie="ZZ-TEST-SN-01",
        type="PC",
        statut=AssetStatus.affecte,
    )
    session_memoire.add(actif)
    session_memoire.flush()
    ticket = Ticket(
        reference="TKT-ZZ-001",
        nature_code="correctif",
        titre="Correctif",
        statut="ouvert",
        cree_par="it-test",
    )
    session_memoire.add(ticket)
    session_memoire.flush()
    cor = TicketCorrectif(
        ticket_id=ticket.id,
        actif=True,
        delai_court_jours=7,
        delai_long_jours=30,
        alerte_avant_jours=3,
        echeance_le=date(2027, 1, 15),
        avis_copie=json.dumps({"cves": ["CVE-2026-90001"], "produits": []}),
    )
    session_memoire.add(cor)

    maintenant = datetime(2026, 12, 30, 12, 0, 0)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: maintenant)
    monkeypatch.setattr(edr_propositions, "_sceller_lecture_ou_503", lambda *a, **kw: None)

    # Source CSV avec CVE-2026-90001 encore presente
    src_csv = EdrSource(nom="CSV Test", mode="csv", derniere_lecture_le=maintenant, dernier_statut="ok")
    session_memoire.add(src_csv)
    session_memoire.flush()
    m_csv = EdrMachine(
        source_id=src_csv.id, id_edr="CSV-1", nom_hote="ZZ-TEST-PC-01",
        numero_serie="ZZ-TEST-SN-01", derniere_vue_le=maintenant,
    )
    session_memoire.add(m_csv)
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m_csv.id, cve_id="CVE-2026-90001"))

    # Source API ou la CVE a ete corrigee (0 CVE)
    src_api = EdrSource(nom=edr_sync.NOM_SOURCE_API, mode="api", derniere_lecture_le=maintenant, dernier_statut="ok")
    session_memoire.add(src_api)
    session_memoire.flush()
    m_api = EdrMachine(
        source_id=src_api.id, id_edr="API-1", nom_hote="ZZ-TEST-PC-01",
        numero_serie="ZZ-TEST-SN-01", derniere_vue_le=maintenant,
    )
    session_memoire.add(m_api)
    session_memoire.commit()

    # Mode CSV actif -> la CVE du CSV est proposee
    edr_socle.enregistrer_reglages(session_memoire, {"actif": True, "mode": "csv"})
    session_memoire.commit()
    res_csv = edr_propositions.lister_propositions(session_memoire, compte, ticket.id, scope=GLOBAL)
    assert res_csv.nb_concerne_cve == 1

    # Bascule en mode API -> aucune source supprimee, la CVE corrigee en API n'est plus signalee par le vieux CSV
    edr_socle.enregistrer_reglages(session_memoire, {"mode": "api"})
    session_memoire.commit()
    assert len(session_memoire.exec(select(EdrSource)).all()) == 2
    res_api = edr_propositions.lister_propositions(session_memoire, compte, ticket.id, scope=GLOBAL)
    assert res_api.nb_concerne_cve == 0
    assert res_api.nb_sans_correspondance == 1
