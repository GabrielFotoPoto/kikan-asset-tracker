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
from pydantic import ValidationError  # noqa: E402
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
from test_edr_import import _creer_jeton, env_test  # noqa: F401, E402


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
    ctx_srv.minimum_version = ssl.TLSVersion.TLSv1_2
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


def _executer_cycle(
    session: Session,
    monkeypatch,
    *,
    acteur: str = "admin-test",
    confirmer_disparitions: bool = False,
    alerte_confirmee: dict | None = None,
    action_audit: str = "edr_api_sync",
    ip: str | None = None,
    ssl_context: ssl.SSLContext | None = None,
    connecteur=None,
) -> dict:
    """Appelle le vrai chemin _executer_cycle_sans_session_ouverte sur le moteur de test."""
    monkeypatch.setattr(edr_sync, "engine", session.get_bind())
    res = edr_sync._executer_cycle_sans_session_ouverte(
        acteur=acteur,
        confirmer_disparitions=confirmer_disparitions,
        alerte_confirmee=alerte_confirmee,
        action_audit=action_audit,
        ip=ip,
        ssl_context=ssl_context,
        connecteur=connecteur,
    )
    session.expire_all()
    return res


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
            res = _executer_cycle(
                session_memoire,
                monkeypatch,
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


def _corps_token_valide(entetes: dict, corps: bytes) -> None:
    """Verifie Authorization: Basic base64(id:secret) et corps grant_type/scope sans secrets."""
    import base64

    attendu = base64.b64encode(f"{SECRET_CLIENT_ID}:{SECRET_CLIENT_SECRET}".encode("utf-8")).decode("ascii")
    assert entetes.get("authorization") == f"Basic {attendu}"
    champs = dict(part.split("=", 1) for part in corps.decode("utf-8").split("&") if "=" in part)
    assert champs == {"grant_type": "client_credentials", "scope": "read"}
    assert "client_id" not in champs and "client_secret" not in champs


def _machine_spec(
    machine_id: str,
    host_name: str,
    *,
    fqdn: str | None = None,
    serial: str | None = None,
    os_release: str | None = None,
    os_platform: str | None = None,
    last_day_seen: str | None = None,
    agent_at: str | None = None,
    use_machine_id_fallback: bool = False,
) -> dict:
    agent: dict = {}
    if not use_machine_id_fallback:
        agent["machine_id"] = machine_id
    if fqdn is not None:
        agent["fully_qualified_host_name"] = fqdn
    agent["host_name"] = host_name
    if serial is not None:
        agent["serial_number"] = serial
    if os_release is not None or os_platform is not None:
        agent["os_info"] = {}
        if os_release is not None:
            agent["os_info"]["os_release_name"] = os_release
        if os_platform is not None:
            agent["os_info"]["os_platform"] = os_platform
    if agent_at is not None:
        agent["at"] = agent_at
    machine: dict = {}
    if use_machine_id_fallback:
        machine["id"] = machine_id
    if last_day_seen is not None:
        machine["last_day_seen"] = last_day_seen
    return {"agent": agent, "machine": machine}


# --- E4-04 : pagination 2 pages, liste blanche seule, ecriture atomique ---

def test_e4_04_pagination_2_pages_et_ecriture_atomique(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def handler(methode, path, entetes, corps):
        if path == adaptateur.CHEMIN_TOKEN:
            _corps_token_valide(entetes, corps)
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN, "expires_in": 3600})
        assert entetes.get("authorization") == f"Bearer {SECRET_ACCESS_TOKEN}"
        assert entetes.get(adaptateur.ENTETE_COMPTE) == SECRET_ACCOUNT_ID
        data = json.loads(corps.decode("utf-8"))
        if path == adaptateur.CHEMIN_ENDPOINTS:
            assert data["page_size"] == adaptateur.PAGE_MACHINES
            assert data["is_deleted"] is False
            if not data.get("next_cursor"):
                return _json_rep({
                    "endpoints": [
                        _machine_spec(
                            "ZZ-TEST-E1",
                            "ZZ-TEST-PC-01",
                            fqdn="zz-test-pc-01.exemple.test",
                            serial="ZZ-TEST-SN-01",
                            os_release="Ubuntu 24.04",
                            os_platform="Linux",
                            last_day_seen="2026-12-30T10:00:00Z",
                        ),
                    ],
                    "total_count": 2,
                    "next_cursor": "cur/page+2==",
                })
            assert data["next_cursor"] == "cur/page+2=="
            return _json_rep({
                "endpoints": [
                    _machine_spec(
                        "ZZ-TEST-E2",
                        "ZZ-TEST-PC-02",
                        serial="ZZ-TEST-SN-02",
                        agent_at="2026-12-30T10:05:00Z",
                        use_machine_id_fallback=True,
                    ),
                ],
                "total_count": 2,
                "next_cursor": None,
            })
        if path == adaptateur.CHEMIN_CVES:
            assert data["page_size"] == adaptateur.PAGE_CVES
            return _json_rep({
                "results": [{"machine_id": "ZZ-TEST-E1", "cve_id": "CVE-2026-90010"}],
                "total_count": 1,
                "next_cursor": None,
            })
        if path == adaptateur.CHEMIN_LOGICIELS:
            assert data["page_size"] == adaptateur.PAGE_LOGICIELS
            return _json_rep({
                "assets": [
                    {
                        "machine_id": "ZZ-TEST-E2",
                        "normalized_product": "Navigateur Demo",
                        "normalized_installed_version": "12.0",
                        "normalized_vendor": "Demo",
                    },
                    {
                        "machine_id": "ZZ-TEST-E1",
                        "product": "Editeur Demo",
                        "installed_version": "3.1",
                        "vendor": "Editeur SA",
                    },
                ],
                "total_count": 2,
                "next_cursor": None,
            })
        return 404, {}, b""

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "ok"
        assert res["etat_cves"] == "lue"
        assert res["etat_logiciels"] == "lue"
        chemins_appeles = {(m, p) for m, p, _e, _c in srv.appels}
        assert chemins_appeles <= adaptateur.LISTE_BLANCHE
        machines = sorted(session_memoire.exec(select(EdrMachine)).all(), key=lambda m: m.id_edr)
        assert len(machines) == 2
        assert machines[0].nom_hote == "zz-test-pc-01.exemple.test"
        assert machines[0].uuid_materiel is None
        assert machines[1].nom_hote == "ZZ-TEST-PC-02"
        assert machines[1].uuid_materiel is None
        cves = session_memoire.exec(select(EdrMachineCve)).all()
        assert len(cves) == 1 and cves[0].cve_id == "CVE-2026-90010"
        logiciels = sorted(session_memoire.exec(select(EdrMachineLogiciel)).all(), key=lambda x: x.produit)
        assert len(logiciels) == 2
        assert logiciels[0].produit == "Editeur Demo" and logiciels[0].version == "3.1"
        assert logiciels[1].produit == "Navigateur Demo" and logiciels[1].version == "12.0"


# --- Point 2 : curseur deja vu, curseur vers autre hote, structure inattendue, plafond atteint ---

def test_point2_curseur_deja_vu_et_lien_autre_hote_conservent_cliche(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)

    # 1. Curseur boucle
    def handler_boucle(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({
            "endpoints": [_machine_spec("ZZ-TEST-X1", "ZZ-TEST-PC-X1")],
            "next_cursor": "cur-meme",
        })

    with _FauxServeurEdr(handler_boucle, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2

    # 2. Curseur contenant une URL vers un autre hote -> jamais suivi
    for mauvais_curseur in ("https://attaquant.exemple.test/nebula/v1/endpoints?page=2", "//attaquant.exemple.test/x"):
        def handler_autre_hote(m, path, e, c, cur=mauvais_curseur):
            if path == adaptateur.CHEMIN_TOKEN:
                return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
            return _json_rep({
                "endpoints": [_machine_spec("ZZ-TEST-X1", "ZZ-TEST-PC-X1")],
                "next_cursor": cur,
            })

        with _FauxServeurEdr(handler_autre_hote, ctx_srv) as srv:
            monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
            _configurer_mode_api(session_memoire, srv.url)
            res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
            assert res["statut"] == "erreur"
            assert len(srv.appels) == 2  # token + page 1 uniquement, jamais de suite
            assert len(session_memoire.exec(select(EdrMachine)).all()) == 2


def test_point2_structure_inattendue_et_plafond_pages(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)

    # Structure inattendue (cle endpoints absente ou variante non documentee items)
    def handler_bad_struct(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({"items": [_machine_spec("ZZ-TEST-X1", "ZZ-TEST-PC-X1")]})

    with _FauxServeurEdr(handler_bad_struct, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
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
            "endpoints": [_machine_spec(f"ZZ-TEST-P{compteur['n']}", f"ZZ-TEST-PC-{compteur['n']}")],
            "next_cursor": f"cur-{compteur['n']}",
        })

    with _FauxServeurEdr(handler_plafond, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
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
            return _json_rep({"endpoints": [], "total_count": 0, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": [], "total_count": 0, "next_cursor": None})
        return _json_rep({"assets": [], "total_count": 0, "next_cursor": None})

    with _FauxServeurEdr(handler_vide, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        # Sans confirmation -> rien ecrit, etat a_confirmer
        res = _executer_cycle(
            session_memoire, monkeypatch, acteur="systeme", confirmer_disparitions=False, ssl_context=ctx_cli
        )
        assert res["statut"] == "a_confirmer"
        assert res["alerte_reduction"] is not None
        actives = session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()
        assert len(actives) == 2

        # Synchronisation manuelle confirmee -> remplace le cliche
        res_ok = _executer_cycle(
            session_memoire,
            monkeypatch,
            acteur="admin-test",
            confirmer_disparitions=True,
            alerte_confirmee={"code": "fichier_vide", "disparues": 2, "actives": 2},
            ssl_context=ctx_cli,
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
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return 403, {"Content-Type": "application/json"}, b'{"error":"forbidden"}'
        return _json_rep({"assets": [], "total_count": 0, "next_cursor": None})

    with _FauxServeurEdr(handler_403_cve, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert "CVE" in (res["dernier_motif"] or "")
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 0

    # 2. lire_cves=False -> chemin CVE jamais appele, etat_cves == "non_lue"
    def handler_soft_only(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1, "next_cursor": None})
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({"assets": [], "total_count": 0, "next_cursor": None})
        raise AssertionError(f"Chemin non attendu : {path}")

    with _FauxServeurEdr(handler_soft_only, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=False, lire_logiciels=True)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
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
        res = _executer_cycle(session_memoire, monkeypatch, acteur="systeme", ssl_context=ctx_cli)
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
    assert edr_sync.demarrer_tache_verrouillee(travail_lent) == "pris"
    assert edr_sync.synchro_en_cours() is True
    # Deuxieme lancement concurrent -> refuse ("occupe" -> route renvoie 409)
    assert edr_sync.demarrer_tache_verrouillee(travail_lent) == "occupe"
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


# --- Relecture T2 : Points 1 a 8 (rouge puis vert) ---

def test_relecture_p1_variantes_non_documentees_refusees(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    # Champs a la racine (id/host_name) refuses : la spec impose agent/machine
    def handler_racine(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({"endpoints": [{"id": "ZZ-TEST-1", "host_name": "ZZ-TEST-PC-1"}], "total_count": 1})

    with _FauxServeurEdr(handler_racine, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"

    # Cle cves refusee (results attendu)
    def handler_cves_cle(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"cves": [{"machine_id": "ZZ-TEST-1", "cve_id": "CVE-2026-90010"}]})
        return _json_rep({"assets": [], "total_count": 0})

    with _FauxServeurEdr(handler_cves_cle, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"


def test_relecture_p3_cves_et_logiciels_orphelins_echouent(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)

    def handler_cve_orphelines(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({
                "results": [{"machine_id": "INCONNUE-99", "cve_id": "CVE-2026-90099"}],
                "total_count": 1,
            })
        return _json_rep({"assets": [], "total_count": 0})

    with _FauxServeurEdr(handler_cve_orphelines, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2

    def handler_log_orphelins(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1})
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({
                "assets": [{"machine_id": "INCONNUE-99", "normalized_product": "Produit Demo"}],
                "total_count": 1,
            })
        return _json_rep({"results": [], "total_count": 0})

    with _FauxServeurEdr(handler_log_orphelins, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=False, lire_logiciels=True)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2


def test_relecture_p4_total_count_incomplet_echoue_avec_deux_nombres(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)

    def handler_incomplet(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({
                "endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")],
                "total_count": 5,
                "next_cursor": None,
            })
        return _json_rep({"results": [], "assets": [], "total_count": 0})

    with _FauxServeurEdr(handler_incomplet, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        assert res["statut"] == "erreur"
        motif = res["dernier_motif"] or ""
        assert "1" in motif and "5" in motif
        assert len(session_memoire.exec(select(EdrMachine)).all()) == 2


def test_relecture_p5_compte_gouttes_entetes_et_corps(tmp_path, env_edr, monkeypatch):
    import socket as _socket

    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def _lancer_serveur_lent(octets_a_distiller: bytes, *, avant_corps: bytes = b""):
        srv_sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(1)
        port = srv_sock.getsockname()[1]
        arret = threading.Event()

        def _worker():
            try:
                srv_sock.settimeout(3.0)
                conn, _ = srv_sock.accept()
                with ctx_srv.wrap_socket(conn, server_side=True) as tls:
                    tls.settimeout(2.0)
                    try:
                        tls.recv(4096)
                    except OSError:
                        return
                    if avant_corps:
                        tls.sendall(avant_corps)
                    for b in octets_a_distiller:
                        if arret.is_set():
                            break
                        try:
                            tls.sendall(bytes([b]))
                        except OSError:
                            break
                        time.sleep(0.06)
            except OSError:
                pass
            finally:
                srv_sock.close()

        th = threading.Thread(target=_worker, daemon=True)
        th.start()
        return port, arret, th

    # 1. En-tetes au compte-gouttes
    entetes_lents = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"
    port1, arret1, th1 = _lancer_serveur_lent(entetes_lents)
    try:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", f"127.0.0.1:{port1}")
        client = edr_sync.ClientHttpEdr(f"https://127.0.0.1:{port1}", duree_max_sec=0.3, ssl_context=ctx_cli)
        t0 = time.monotonic()
        with pytest.raises(edr_sync.DelaiEdrError):
            client.requete("POST", adaptateur.CHEMIN_TOKEN, body=b"grant_type=client_credentials&scope=read")
        assert (time.monotonic() - t0) < 2.0
    finally:
        arret1.set()
        th1.join(timeout=2)

    # 2. Corps au compte-gouttes
    corps_lent = b'{"access_token":"' + (b"a" * 80) + b'"}'
    entetes_ok = (
        f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(corps_lent)}\r\n\r\n"
    ).encode("ascii")
    port2, arret2, th2 = _lancer_serveur_lent(corps_lent, avant_corps=entetes_ok)
    try:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", f"127.0.0.1:{port2}")
        client = edr_sync.ClientHttpEdr(f"https://127.0.0.1:{port2}", duree_max_sec=0.3, ssl_context=ctx_cli)
        t0 = time.monotonic()
        with pytest.raises(edr_sync.DelaiEdrError):
            client.requete("POST", adaptateur.CHEMIN_TOKEN, body=b"grant_type=client_credentials&scope=read")
        assert (time.monotonic() - t0) < 2.0
    finally:
        arret2.set()
        th2.join(timeout=2)


def test_relecture_p6_synchro_en_cours_lit_pg_locks_sans_verrou(monkeypatch):
    requetes: list[str] = []

    class _FakeResult:
        def scalar(self):
            return True

    class _FakeConn:
        def execution_options(self, **_kw):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, stmt, params=None):
            requetes.append(str(stmt))
            return _FakeResult()

    class _FakeEngine:
        class dialect:
            name = "postgresql"

        def connect(self):
            return _FakeConn()

    monkeypatch.setattr(edr_sync, "_engine_verrou", _FakeEngine())
    assert edr_sync.synchro_en_cours() is True
    assert len(requetes) == 1
    sql_bas = requetes[0].lower()
    assert "pg_locks" in sql_bas
    assert "current_database()" in sql_bas
    assert "pg_try_advisory_lock" not in sql_bas


def test_relecture_p7_reglages_changes_pendant_reseau_ne_rien_ecrire(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api(session_memoire, nb_machines=2)

    def handler_desactive_pendant_appel(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            # Simule un changement de reglage pendant l'appel reseau
            edr_socle.enregistrer_reglages(session_memoire, {"actif": False})
            session_memoire.commit()
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-NEW", "ZZ-TEST-PC-NEW")], "total_count": 1})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": [], "total_count": 0})
        return _json_rep({"assets": [], "total_count": 0})

    with _FauxServeurEdr(handler_desactive_pendant_appel, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        etat_avant = appsettings.get(session_memoire, edr_sync.CLE_API_ETAT)
        _executer_cycle(session_memoire, monkeypatch, acteur="admin-test", ssl_context=ctx_cli)
        # Rien ecrit : l'ancien cliche (2 machines) et l'etat sont inchanges
        machines = session_memoire.exec(select(EdrMachine)).all()
        assert len(machines) == 2
        assert appsettings.get(session_memoire, edr_sync.CLE_API_ETAT) == etat_avant


def test_relecture_p8_source_desactivee_refuse_synchro_422_mais_autorise_test(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def handler_ok(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            _corps_token_valide(e, c)
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [], "total_count": 0})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": [], "total_count": 0})
        return _json_rep({"assets": [], "total_count": 0})

    with _FauxServeurEdr(handler_ok, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        edr_socle.enregistrer_reglages(
            session_memoire,
            {"actif": False, "mode": "api", "url_api": srv.url, "lire_cves": True, "lire_logiciels": True},
        )
        session_memoire.commit()
        with pytest.raises(HTTPException) as exc:
            edr_sync.lancer_synchro_arriere_plan(session_memoire, acteur="admin-test")
        assert exc.value.status_code == 422

        # Le test de connexion reste possible avant activation
        res = edr_sync.tester_connexion(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["ok"] is True


# --- Relecture T2 : Points 9 a 15 (rouge puis vert) ---

def test_relecture_p9_regles_csv_sur_donnees_api(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def _collecter(endpoints_list):
        def handler(m, path, e, c):
            if path == adaptateur.CHEMIN_TOKEN:
                return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
            if path == adaptateur.CHEMIN_ENDPOINTS:
                return _json_rep({"endpoints": endpoints_list, "total_count": len(endpoints_list)})
            return _json_rep({"results": [], "assets": [], "total_count": 0})

        with _FauxServeurEdr(handler, ctx_srv) as srv:
            monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
            client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
            return adaptateur.ConnecteurOAuthCurseur().collecter(
                client,
                client_id=SECRET_CLIENT_ID,
                client_secret=SECRET_CLIENT_SECRET,
                account_id=SECRET_ACCOUNT_ID,
                lire_cves=False,
                lire_logiciels=True,
            )

    # 1. Caracteres de controle / NUL dans id_edr ou nom_hote -> erreur
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([_machine_spec("ZZ-TEST\x001", "ZZ-TEST-PC-1")])
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([_machine_spec("ZZ-TEST-1", "ZZ-TEST\nPC-1")])

    # 2. Trop long = erreur et non coupure
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([_machine_spec("X" * (edr_import.MAX_LONGUEUR_ID_EDR + 1), "ZZ-TEST-PC-1")])
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([_machine_spec("ZZ-TEST-1", "H" * (edr_import.MAX_LONGUEUR_NOM_HOTE + 1))])

    # 3. normaliser_numero_serie (generique ignore -> None, valide normalise en majuscules)
    col_ok = _collecter([
        _machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1", serial="To be filled by O.E.M."),
        _machine_spec("ZZ-TEST-2", "ZZ-TEST-PC-2", serial="  zz-test-sn-02  "),
    ])
    par_id = {m.id_edr: m for m in col_ok.machines}
    assert par_id["ZZ-TEST-1"].numero_serie is None
    assert par_id["ZZ-TEST-2"].numero_serie == "ZZ-TEST-SN-02"

    # 4. Date illisible ou future -> erreur
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1", last_day_seen="pas-une-date")])
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1", last_day_seen="2099-01-01T00:00:00Z")])

    # 5. Meme identifiant en double avec champs differents -> erreur
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([
            _machine_spec("ZZ-TEST-DUP", "ZZ-TEST-PC-1", serial="ZZ-TEST-SN-01"),
            _machine_spec("zz-test-dup", "ZZ-TEST-PC-2", serial="ZZ-TEST-SN-01"),
        ])
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([
            _machine_spec("ZZ-TEST-DUP", "ZZ-TEST-PC-1", serial="ZZ-TEST-SN-01"),
            _machine_spec("ZZ-TEST-DUP", "ZZ-TEST-PC-1", serial="ZZ-TEST-SN-02"),
        ])


def test_relecture_p10_echec_ecriture_inattendu_enregistre_erreur(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())

    def handler_ok(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1})
        return _json_rep({"results": [], "assets": [], "total_count": 0})

    def panne_ecriture(*a, **kw):
        raise RuntimeError("panne sql simulee")

    monkeypatch.setattr(edr_import, "enregistrer_cliche_api", panne_ecriture)

    with _FauxServeurEdr(handler_ok, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )
        session_memoire.expire_all()
        etat = edr_sync.lire_etat_api(session_memoire)
        assert etat["dernier_statut"] == "erreur"
        assert etat["prochain_essai_le"] is not None


def test_relecture_p11_tester_connexion_ferme_transaction_avant_reseau(session_memoire, env_edr, monkeypatch):
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    edr_socle.enregistrer_reglages(session_memoire, {"url_api": "https://api.exemple.test"})
    session_memoire.commit()

    etat_tx = {"en_tx_pendant_reseau": None}

    class _FauxConnecteur:
        liste_blanche = adaptateur.LISTE_BLANCHE

        def tester_connexion(self, client, **kw):
            etat_tx["en_tx_pendant_reseau"] = session_memoire.in_transaction()
            return {"ok": True, "etat_cves": "lue", "etat_logiciels": "lue"}

    res = edr_sync.tester_connexion(session_memoire, acteur="admin-test", connecteur=_FauxConnecteur())
    assert res["ok"] is True
    assert etat_tx["en_tx_pendant_reseau"] is False


def test_relecture_p12_demarrer_tache_panne_ou_delai_repond_503_sans_lancement_tardif(
    session_memoire, env_edr, monkeypatch
):
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    _configurer_mode_api(session_memoire, "https://api.exemple.test")

    # 1. Panne de connexion DB dans verrou_unique -> 503 (pas 409)
    @contextmanager
    def verrou_en_panne(_cle):
        raise RuntimeError("connexion pg perdue")
        yield False

    monkeypatch.setattr(edr_sync, "verrou_unique", verrou_en_panne)
    with pytest.raises(HTTPException) as exc_panne:
        edr_sync.lancer_synchro_arriere_plan(session_memoire, acteur="admin-test")
    assert exc_panne.value.status_code == 503

    # 2. Delai depasse -> 503 et aucun lancement tardif quand le verrou finit par repondre
    debloquer = threading.Event()
    cible_appelee = threading.Event()

    @contextmanager
    def verrou_lent(_cle):
        debloquer.wait(timeout=2.0)
        yield True

    monkeypatch.setattr(edr_sync, "verrou_unique", verrou_lent)
    statut = edr_sync.demarrer_tache_verrouillee(lambda: cible_appelee.set(), delai_attente_sec=0.08)
    assert statut == "erreur"
    debloquer.set()
    time.sleep(0.1)
    assert not cible_appelee.is_set()


def test_relecture_p13_v1_synchroniser_limite_12_par_heure(session_memoire, env_edr, monkeypatch):
    from types import SimpleNamespace
    from app.routers import api_v1

    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    _configurer_mode_api(session_memoire, "https://api.exemple.test")
    monkeypatch.setattr(
        edr_sync,
        "lancer_synchro_arriere_plan",
        lambda *a, **kw: {"lance": True, "en_cours": True, "statut": "lancee"},
    )
    appels = {"n": 0}

    def faux_consommer(cle, limite):
        assert cle == "edr_api_sync:token:42"
        assert limite == edr_sync.SYNCHROS_PAR_HEURE
        appels["n"] += 1
        return appels["n"] <= limite

    monkeypatch.setattr(api_v1.anti_flood, "consommer", faux_consommer)

    class _FakeAuth:
        actor = "token-test"
        token = SimpleNamespace(id=42)
        scope = GLOBAL

        def need(self, _droit):
            return None

    req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    for _ in range(edr_sync.SYNCHROS_PAR_HEURE):
        rep = api_v1.synchroniser_api_edr_v1(req, None, auth=_FakeAuth(), session=session_memoire)
        assert rep["lance"] is True
    with pytest.raises(HTTPException) as exc_429:
        api_v1.synchroniser_api_edr_v1(req, None, auth=_FakeAuth(), session=session_memoire)
    assert exc_429.value.status_code == 429


def test_relecture_p14_executer_synchronisation_retiree():
    assert not hasattr(edr_sync, "executer_synchronisation")


def test_relecture_p15_decoder_json_objet_attrape_recursion_error():
    profond = (b'{"a":' * 12000) + b"1" + (b"}" * 12000)
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        edr_sync.decoder_json_objet(profond, "machines")


def test_relecture_r2_p1_chaine_vide_repli_host_name_et_machine_id(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    endpoints = [
        {
            "agent": {
                "machine_id": "",
                "fully_qualified_host_name": "",
                "host_name": "ZZ-TEST-HORS-DOMAINE",
            },
            "machine": {"id": "ZZ-TEST-FB-1", "last_day_seen": "2026-12-20T10:00:00Z"},
        },
        {
            "agent": {
                "machine_id": "   ",
                "fully_qualified_host_name": "   ",
                "host_name": "ZZ-TEST-ESPACES",
            },
            "machine": {"id": "ZZ-TEST-FB-2", "last_day_seen": "2026-12-20T10:00:00Z"},
        },
    ]

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": endpoints, "total_count": len(endpoints)})
        return _json_rep({"results": [], "assets": [], "total_count": 0})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
        col = adaptateur.ConnecteurOAuthCurseur().collecter(
            client,
            client_id=SECRET_CLIENT_ID,
            client_secret=SECRET_CLIENT_SECRET,
            account_id=SECRET_ACCOUNT_ID,
            lire_cves=False,
            lire_logiciels=False,
        )
        par_id = {m.id_edr: m.nom_hote for m in col.machines}
        assert par_id == {
            "ZZ-TEST-FB-1": "ZZ-TEST-HORS-DOMAINE",
            "ZZ-TEST-FB-2": "ZZ-TEST-ESPACES",
        }

    # Les deux vides restent une erreur
    endpoints_vides = [
        {
            "agent": {"machine_id": "", "fully_qualified_host_name": "", "host_name": "   "},
            "machine": {"id": ""},
        }
    ]

    def handler_vide(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({"endpoints": endpoints_vides, "total_count": 1})

    with _FauxServeurEdr(handler_vide, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
        with pytest.raises(edr_sync.StructureInattendueEdrError):
            adaptateur.ConnecteurOAuthCurseur().collecter(
                client,
                client_id=SECRET_CLIENT_ID,
                client_secret=SECRET_CLIENT_SECRET,
                account_id=SECRET_ACCOUNT_ID,
                lire_cves=False,
                lire_logiciels=False,
            )


def test_relecture_r2_p2_date_differente_meme_machine_garde_la_plus_recente(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    def _collecter(endpoints):
        def handler(m, path, e, c):
            if path == adaptateur.CHEMIN_TOKEN:
                return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
            return _json_rep({"endpoints": endpoints, "total_count": len(endpoints)})

        with _FauxServeurEdr(handler, ctx_srv) as srv:
            monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
            client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
            return adaptateur.ConnecteurOAuthCurseur().collecter(
                client,
                client_id=SECRET_CLIENT_ID,
                client_secret=SECRET_CLIENT_SECRET,
                account_id=SECRET_ACCOUNT_ID,
                lire_cves=False,
                lire_logiciels=False,
            )

    col_croissant = _collecter([
        _machine_spec("ZZ-TEST-D1", "ZZ-TEST-PC-D1", serial="ZZ-SN-1", last_day_seen="2026-12-20T10:00:00Z"),
        _machine_spec("ZZ-TEST-D1", "ZZ-TEST-PC-D1", serial="ZZ-SN-1", last_day_seen="2026-12-25T15:30:00Z"),
    ])
    assert len(col_croissant.machines) == 1
    assert col_croissant.machines[0].derniere_vue_le == datetime(2026, 12, 25, 15, 30, 0)

    col_decroissant = _collecter([
        _machine_spec("ZZ-TEST-D2", "ZZ-TEST-PC-D2", serial="ZZ-SN-2", last_day_seen="2026-12-25T15:30:00Z"),
        _machine_spec("ZZ-TEST-D2", "ZZ-TEST-PC-D2", serial="ZZ-SN-2", last_day_seen="2026-12-20T10:00:00Z"),
    ])
    assert col_decroissant.machines[0].derniere_vue_le == datetime(2026, 12, 25, 15, 30, 0)

    # OS different reste strict
    m_os1 = _machine_spec("ZZ-TEST-OS", "ZZ-TEST-PC-OS")
    m_os1["agent"]["os_info"] = {"os_release_name": "Windows 11"}
    m_os2 = _machine_spec("ZZ-TEST-OS", "ZZ-TEST-PC-OS")
    m_os2["agent"]["os_info"] = {"os_release_name": "Debian 12"}
    with pytest.raises(edr_sync.StructureInattendueEdrError):
        _collecter([m_os1, m_os2])


def test_relecture_r2_p3_liste_non_vide_rien_retenu_echoue(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)

    # 1. CVE non vide mais toutes illisibles (cves_ignorees > 0, cves_total == 0) -> echec
    def handler_cves_illisibles(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": [{"machine_id": "ZZ-TEST-1", "cve_id": "PAS-UNE-CVE"}], "total_count": 1})
        return _json_rep({"assets": [], "total_count": 0})

    with _FauxServeurEdr(handler_cves_illisibles, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
        with pytest.raises(edr_sync.StructureInattendueEdrError):
            adaptateur.ConnecteurOAuthCurseur().collecter(
                client,
                client_id=SECRET_CLIENT_ID,
                client_secret=SECRET_CLIENT_SECRET,
                account_id=SECRET_ACCOUNT_ID,
                lire_cves=True,
                lire_logiciels=False,
            )

    # 2. Logiciels non vide mais tous avec produit vide -> echec
    def handler_log_vides(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1})
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({"assets": [{"machine_id": "ZZ-TEST-1", "normalized_product": "", "product": "   "}], "total_count": 1})
        return _json_rep({"results": [], "total_count": 0})

    with _FauxServeurEdr(handler_log_vides, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
        with pytest.raises(edr_sync.StructureInattendueEdrError):
            adaptateur.ConnecteurOAuthCurseur().collecter(
                client,
                client_id=SECRET_CLIENT_ID,
                client_secret=SECRET_CLIENT_SECRET,
                account_id=SECRET_ACCOUNT_ID,
                lire_cves=False,
                lire_logiciels=True,
            )


def test_relecture_r2_p4_orphelins_partiels_exposes_etat_et_audit(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())

    def handler_partiel(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-1", "ZZ-TEST-PC-1")], "total_count": 1})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({
                "results": [
                    {"machine_id": "ZZ-TEST-1", "cve_id": "CVE-2026-90001"},
                    {"machine_id": "ZZ-INCONNUE-99", "cve_id": "CVE-2026-90002"},
                ],
                "total_count": 2,
            })
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({
                "assets": [
                    {"machine_id": "ZZ-TEST-1", "normalized_product": "Navigateur Demo"},
                    {"machine_id": "ZZ-INCONNUE-99", "normalized_product": "Outil Orphelin"},
                ],
                "total_count": 2,
            })
        return _json_rep({})

    with _FauxServeurEdr(handler_partiel, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )
        assert res["statut"] == "ok"
        session_memoire.expire_all()
        etat = edr_sync.lire_etat_api(session_memoire)
        modele = edr_sync.EtatApiEdrOut(**etat)
        assert modele.cves_machine_inconnue == 1
        assert modele.logiciels_machine_inconnue == 1

        trace = session_memoire.exec(
            select(AuditLog).where(AuditLog.action == "edr_api_sync").order_by(AuditLog.id.desc())
        ).first()
        assert trace is not None
        assert "cves_machine_inconnue : 1" in (trace.detail or "")
        assert "logiciels_machine_inconnue : 1" in (trace.detail or "")
        assert "ZZ-INCONNUE-99" not in (trace.detail or "")


def test_relecture_r2_p5_value_error_entete_sans_fuite_secret(tmp_path, session_memoire, env_edr, monkeypatch, caplog):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    jeton_piege = "abc\ndef-secret-top-999"

    def handler_jeton_crlf(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": jeton_piege})
        return _json_rep({"endpoints": [], "total_count": 0})

    with _FauxServeurEdr(handler_jeton_crlf, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url)
        with caplog.at_level(logging.DEBUG):
            res = edr_sync.tester_connexion(session_memoire, acteur="admin-test", ssl_context=ctx_cli)
        assert res["ok"] is False
        assert res["motif"] is not None
        assert "abc" not in res["motif"]
        assert "secret-top-999" not in res["motif"]
        assert "abc\ndef" not in caplog.text
        assert "secret-top-999" not in caplog.text

        # Verification directe sur ClientHttpEdr.requete : cause masquee (from None)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
        with pytest.raises(edr_sync.ReponseInvalideEdrError) as exc_info:
            client.requete(
                "POST",
                adaptateur.CHEMIN_ENDPOINTS,
                headers={"Authorization": f"Bearer {jeton_piege}"},
                body=b"{}",
                partie="machines",
            )
        assert exc_info.value.__cause__ is None
        assert "secret-top-999" not in str(exc_info.value)


def test_relecture_r2_p6_source_desactivee_ou_mode_change_avant_fil_sort_ignore(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())

    def handler_jamais_appele(m, path, e, c):
        return _json_rep({"access_token": SECRET_ACCESS_TOKEN})

    with _FauxServeurEdr(handler_jamais_appele, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        # Cas 1 : actif=False
        _configurer_mode_api(session_memoire, srv.url)
        edr_socle.enregistrer_reglages(session_memoire, {"actif": False})
        session_memoire.commit()
        res1 = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )
        assert res1 == {"statut": "ignore", "dernier_motif": None}
        assert len(srv.appels) == 0

        # Cas 2 : actif=True mais mode="csv"
        edr_socle.enregistrer_reglages(session_memoire, {"actif": True, "mode": "csv"})
        session_memoire.commit()
        res2 = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )
        assert res2 == {"statut": "ignore", "dernier_motif": None}
        assert len(srv.appels) == 0


def test_relecture_r2_p7_date_zero_repli_agent_at(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    m1 = _machine_spec("ZZ-TEST-Z1", "ZZ-TEST-PC-Z1", last_day_seen="0001-01-01T00:00:00Z")
    m1["agent"]["at"] = "2026-12-18T08:15:00Z"
    m2 = _machine_spec("ZZ-TEST-Z2", "ZZ-TEST-PC-Z2", last_day_seen="0001-01-01T00:00:00Z")

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        return _json_rep({"endpoints": [m1, m2], "total_count": 2})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
        col = adaptateur.ConnecteurOAuthCurseur().collecter(
            client,
            client_id=SECRET_CLIENT_ID,
            client_secret=SECRET_CLIENT_SECRET,
            account_id=SECRET_ACCOUNT_ID,
            lire_cves=False,
            lire_logiciels=False,
        )
        par_id = {m.id_edr: m.derniere_vue_le for m in col.machines}
        assert par_id["ZZ-TEST-Z1"] == datetime(2026, 12, 18, 8, 15, 0)
        assert par_id["ZZ-TEST-Z2"] is None
        assert col.sans_date == 1


def test_tls_certificat_non_approuve_leve_reseau_sans_envoi_identifiants(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, _ = _generer_certificat_local(tmp_path)
    autre_ca_dir = tmp_path / "autre_ca"
    autre_ca_dir.mkdir()
    _, ctx_cli_non_fiable = _generer_certificat_local(autre_ca_dir)

    def handler_jamais_atteint(m, path, e, c):
        return _json_rep({"access_token": SECRET_ACCESS_TOKEN})

    with _FauxServeurEdr(handler_jamais_atteint, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli_non_fiable)
        with pytest.raises(edr_sync.ReseauEdrError) as exc_info:
            client.requete(
                "POST",
                adaptateur.CHEMIN_TOKEN,
                headers={"Authorization": f"Bearer {SECRET_ACCESS_TOKEN}"},
                body=b"grant_type=client_credentials&scope=read",
                partie="jeton",
            )
        assert "TLS" in str(exc_info.value)
        assert exc_info.value.__cause__ is None
        assert len(srv.appels) == 0

        _configurer_mode_api(session_memoire, srv.url)
        res = edr_sync.tester_connexion(
            session_memoire,
            acteur="admin-test",
            ssl_context=ctx_cli_non_fiable,
        )
        assert res["ok"] is False
        assert "TLS" in (res["motif"] or "")
        assert len(srv.appels) == 0


# --- Second avis T2 (Helium-High-1) : 6 points ---


def _peupler_cliche_api_complet(session: Session, nb: int = 6) -> EdrSource:
    src = EdrSource(
        nom=edr_sync.NOM_SOURCE_API,
        mode="api",
        derniere_lecture_le=datetime(2026, 12, 29, 8, 0, 0),
        dernier_statut="ok",
    )
    session.add(src)
    session.flush()
    for i in range(1, nb + 1):
        m = EdrMachine(
            source_id=src.id,
            id_edr=f"ZZ-TEST-H1-{i:03d}",
            nom_hote=f"ZZ-TEST-H1-PC-{i:03d}",
            derniere_vue_le=datetime(2026, 12, 29, 8, 0, 0),
        )
        session.add(m)
        session.flush()
        session.add(EdrMachineCve(machine_id=m.id, cve_id=f"CVE-2026-91{i:03d}"))
        session.add(EdrMachineLogiciel(machine_id=m.id, produit=f"Prod-{i}", version="1.0", editeur="Demo"))
    session.commit()
    return src


def test_h1_p1_cves_ou_logiciels_a_zero_passe_a_confirmer_avec_code_distinct(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api_complet(session_memoire, nb=6)

    machines_6 = [_machine_spec(f"ZZ-TEST-H1-{i:03d}", f"ZZ-TEST-H1-PC-{i:03d}") for i in range(1, 7)]
    cves_6 = [{"machine_id": f"ZZ-TEST-H1-{i:03d}", "cve_id": f"CVE-2026-91{i:03d}"} for i in range(1, 7)]
    logs_6 = [
        {"machine_id": f"ZZ-TEST-H1-{i:03d}", "normalized_product": f"Prod-{i}", "normalized_installed_version": "1.0"}
        for i in range(1, 7)
    ]

    scenario = {"cves": [], "logs": logs_6}

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": machines_6, "total_count": 6, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": scenario["cves"], "total_count": len(scenario["cves"]), "next_cursor": None})
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({"assets": scenario["logs"], "total_count": len(scenario["logs"]), "next_cursor": None})
        return 404, {}, b""

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)

        # 1. CVE tombent a 0 (> MIN_DISPARUES) -> a_confirmer, code distinct, rien ecrit
        res_cve = _executer_cycle(session_memoire, monkeypatch, confirmer_disparitions=False, ssl_context=ctx_cli)
        assert res_cve["statut"] == "a_confirmer"
        assert res_cve["alerte_reduction"]["code"] == "cves_vides"
        assert res_cve["alerte_reduction"]["actives"] == 6
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 6

        # 2. Logiciels tombent a 0 (> MIN_DISPARUES) -> a_confirmer, code distinct, rien ecrit
        scenario["cves"] = cves_6
        scenario["logs"] = []
        res_log = _executer_cycle(session_memoire, monkeypatch, confirmer_disparitions=False, ssl_context=ctx_cli)
        assert res_log["statut"] == "a_confirmer"
        assert res_log["alerte_reduction"]["code"] == "logiciels_vides"
        assert res_log["alerte_reduction"]["actives"] == 6
        assert len(session_memoire.exec(select(EdrMachineLogiciel)).all()) == 6

        # 3. Forte baisse sans arriver a 0 (1 sur 6) -> acceptee sans confirmation
        scenario["cves"] = cves_6[:1]
        scenario["logs"] = logs_6[:1]
        res_baisse = _executer_cycle(session_memoire, monkeypatch, confirmer_disparitions=False, ssl_context=ctx_cli)
        assert res_baisse["statut"] == "ok"
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 1
        assert len(session_memoire.exec(select(EdrMachineLogiciel)).all()) == 1

        # 4. Repeupler 6 CVE, puis confirmer manuellement un retour a 0 -> accepte
        scenario["cves"] = cves_6
        scenario["logs"] = logs_6
        assert _executer_cycle(session_memoire, monkeypatch, ssl_context=ctx_cli)["statut"] == "ok"
        scenario["cves"] = []
        res_conf = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "cves_vides", "disparues": 6, "actives": 6},
            ssl_context=ctx_cli,
        )
        assert res_conf["statut"] == "ok"
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 0


def test_h1_p2_propositions_expose_etat_cves_et_etat_logiciels(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    compte = Account(username="admin-h1", password_hash="x", role=Role.informatique, active=True)
    session_memoire.add(compte)
    ticket = Ticket(
        reference="TKT-H1-001",
        nature_code="correctif",
        titre="Correctif test",
        statut="ouvert",
        cree_par="admin-h1",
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
        avis_copie=json.dumps({"cves": ["CVE-2026-99999"], "produits": []}),
    )
    session_memoire.add(cor)
    session_memoire.commit()
    monkeypatch.setattr(edr_propositions, "_sceller_lecture_ou_503", lambda *a, **kw: None)

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec("ZZ-TEST-P2", "ZZ-TEST-PC-P2")], "total_count": 1})
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({"assets": [], "total_count": 0})
        return 404, {}, b""

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=False, lire_logiciels=True)
        res = _executer_cycle(session_memoire, monkeypatch, ssl_context=ctx_cli)
        assert res["statut"] == "ok"

        out_api = edr_propositions.lister_propositions(session_memoire, compte, ticket.id, scope=GLOBAL)
        assert out_api.etat_cves == "non_lue"
        assert out_api.etat_logiciels == "lue"

        edr_socle.enregistrer_reglages(session_memoire, {"mode": "csv"})
        session_memoire.commit()
        out_csv = edr_propositions.lister_propositions(session_memoire, compte, ticket.id, scope=GLOBAL)
        assert out_csv.etat_cves is None
        assert out_csv.etat_logiciels is None


def test_h1_p3_passage_planifie_non_bloquant_et_une_seule_lecture(session_memoire, env_edr, monkeypatch):
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "127.0.0.1:8443")
    _configurer_mode_api(session_memoire, "https://127.0.0.1:8443")
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())

    verrou_pris = threading.Event()
    debut_cycle = threading.Event()
    debloquer = threading.Event()
    appels_cycle = {"n": 0}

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

    def faux_cycle(**kwargs):
        appels_cycle["n"] += 1
        debut_cycle.set()
        debloquer.wait(timeout=5)
        return {"statut": "ok"}

    monkeypatch.setattr(edr_sync, "verrou_unique", faux_verrou)
    monkeypatch.setattr(edr_sync, "_executer_cycle_sans_session_ouverte", faux_cycle)

    t0 = time.monotonic()
    edr_sync.passage_planifie()
    duree = time.monotonic() - t0
    assert duree < 2.0
    assert debut_cycle.wait(timeout=2.0)

    # Second passage rapproche pendant que le premier tourne : sort sans erreur, pas de seconde lecture
    edr_sync.passage_planifie()
    time.sleep(0.1)
    assert appels_cycle["n"] == 1

    debloquer.set()
    for _ in range(50):
        if not verrou_pris.is_set():
            break
        time.sleep(0.02)
    assert appels_cycle["n"] == 1


def test_h1_p4_url_api_et_hote_port_refusent_arobase_sans_id_et_port_zero():
    for mauvaise in (
        "https://@api.exemple.test",
        "https://:@api.exemple.test",
        "https://api.exemple.test:0",
    ):
        with pytest.raises(ValueError):
            edr_socle.normaliser_url_api(mauvaise)

    for mauvais_hote in (
        "api.exemple.test:0",
        "@api.exemple.test",
        ":@api.exemple.test",
    ):
        assert edr_socle.normaliser_hote_port_spec(mauvais_hote) is None


def test_h1_p5_machine_id_trop_long_cves_et_logiciels_non_tronque_compte_inconnu(tmp_path, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    id_120 = "M" * edr_import.MAX_LONGUEUR_ID_EDR
    id_126 = id_120 + "-EXCES"

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [_machine_spec(id_120, "ZZ-TEST-PC-120")], "total_count": 1})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({
                "results": [
                    {"machine_id": id_120, "cve_id": "CVE-2026-92001"},
                    {"machine_id": id_126, "cve_id": "CVE-2026-92002"},
                ],
                "total_count": 2,
            })
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({
                "assets": [
                    {"machine_id": id_120, "normalized_product": "ProdValide", "normalized_installed_version": "1.0"},
                    {"machine_id": id_126, "normalized_product": "ProdTropLong", "normalized_installed_version": "2.0"},
                ],
                "total_count": 2,
            })
        return 404, {}, b""

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        client = edr_sync.ClientHttpEdr(srv.url, ssl_context=ctx_cli)
        col = adaptateur.ConnecteurOAuthCurseur().collecter(
            client,
            client_id=SECRET_CLIENT_ID,
            client_secret=SECRET_CLIENT_SECRET,
            account_id=SECRET_ACCOUNT_ID,
            lire_cves=True,
            lire_logiciels=True,
        )
        assert col.cves_total == 1
        assert col.cves_machine_inconnue == 1
        assert col.logiciels_total == 1
        assert col.logiciels_machine_inconnue == 1
        assert col.machines[0].cves == ("CVE-2026-92001",)
        assert [l.produit for l in col.machines[0].logiciels] == ["ProdValide"]


def test_e4b_cves_et_logiciels_a_zero_nomme_les_deux(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api_complet(session_memoire, nb=6)

    machines_6 = [_machine_spec(f"ZZ-TEST-H1-{i:03d}", f"ZZ-TEST-H1-PC-{i:03d}") for i in range(1, 7)]

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": machines_6, "total_count": 6, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": [], "total_count": 0, "next_cursor": None})
        if path == adaptateur.CHEMIN_LOGICIELS:
            return _json_rep({"assets": [], "total_count": 0, "next_cursor": None})
        return 404, {}, b""

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)
        res = _executer_cycle(session_memoire, monkeypatch, confirmer_disparitions=False, ssl_context=ctx_cli)
        assert res["statut"] == "a_confirmer"
        assert res["alerte_reduction"] == {
            "code": "cves_et_logiciels_vides",
            "disparues": 12,
            "actives": 12,
        }
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 6
        assert len(session_memoire.exec(select(EdrMachineLogiciel)).all()) == 6


def test_e4b_passage_planifie_delai_depasse_journalise_sans_secret(session_memoire, env_edr, monkeypatch, caplog):
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "127.0.0.1:8443")
    _configurer_mode_api(session_memoire, "https://127.0.0.1:8443")
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())

    debloquer = threading.Event()

    @contextmanager
    def faux_verrou_lent(cle):
        assert cle == edr_sync.VERROU_SYNC_API
        debloquer.wait(timeout=2.0)
        yield True

    monkeypatch.setattr(edr_sync, "verrou_unique", faux_verrou_lent)

    with caplog.at_level("WARNING", logger="kikan.edr_sync"):
        edr_sync.passage_planifie(delai_attente_sec=0.05)

    debloquer.set()
    messages = [r.getMessage() for r in caplog.records if r.name == "kikan.edr_sync"]
    assert len(messages) == 1
    assert "5 s" in messages[0] or "demarre" in messages[0].lower() or "delai" in messages[0].lower()
    for secret in (SECRET_CLIENT_ID, SECRET_CLIENT_SECRET, SECRET_ACCOUNT_ID, SECRET_ACCESS_TOKEN):
        assert secret not in messages[0]


def test_lot_a_p1_confirmation_sans_alerte_jointe_422(session_memoire, env_edr, monkeypatch):
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api-edr.exemple.test:443")
    _configurer_mode_api(session_memoire, "https://api-edr.exemple.test")

    # Modele d'entree (routes interne et /v1) : confirmer_disparitions=True sans alerte -> 422 (ValidationError)
    with pytest.raises(ValidationError):
        edr_sync.SynchroniserEdrIn(confirmer_disparitions=True)

    # Garde directe sur lancer_synchro_arriere_plan -> HTTPException 422
    with pytest.raises(HTTPException) as exc:
        edr_sync.lancer_synchro_arriere_plan(
            session_memoire,
            acteur="admin-test",
            confirmer_disparitions=True,
            alerte_confirmee=None,
        )
    assert exc.value.status_code == 422

    # Cas valide : alerte jointe avec code, disparues >= 0 et actives >= 0
    valide = edr_sync.SynchroniserEdrIn(
        confirmer_disparitions=True,
        alerte_confirmee={"code": "cves_vides", "disparues": 6, "actives": 6},
    )
    assert valide.alerte_confirmee is not None
    assert valide.alerte_confirmee.code == "cves_vides"
    assert valide.alerte_confirmee.disparues == 6
    assert valide.alerte_confirmee.actives == 6


def test_lot_a_p1_confirmation_cves_vides_refuse_zero_machine(tmp_path, session_memoire, env_edr, monkeypatch):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api_complet(session_memoire, nb=6)

    def handler_zero_machine(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": [], "total_count": 0, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": [], "total_count": 0, "next_cursor": None})
        return _json_rep({"assets": [], "total_count": 0, "next_cursor": None})

    with _FauxServeurEdr(handler_zero_machine, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)

        res = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "cves_vides", "disparues": 6, "actives": 6},
            ssl_context=ctx_cli,
        )
        assert res["statut"] == "a_confirmer"
        assert res["alerte_reduction"] == {"code": "fichier_vide", "disparues": 6, "actives": 6}
        actives = session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()
        assert len(actives) == 6
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 6


def test_lot_a_p1_meme_code_disparues_superieur_refuse_inferieur_ou_egal_accepte(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api_complet(session_memoire, nb=6)

    machines_6 = [_machine_spec(f"ZZ-TEST-H1-{i:03d}", f"ZZ-TEST-H1-PC-{i:03d}") for i in range(1, 7)]
    cves_6 = [{"machine_id": f"ZZ-TEST-H1-{i:03d}", "cve_id": f"CVE-2026-91{i:03d}"} for i in range(1, 7)]
    logs_6 = [
        {"machine_id": f"ZZ-TEST-H1-{i:03d}", "normalized_product": f"Prod-{i}", "normalized_installed_version": "1.0"}
        for i in range(1, 7)
    ]

    scenario = {"nb": 2}  # 4 disparues sur 6 -> chute_importante (disparues=4)

    def handler(m, path, e, c):
        nb = scenario["nb"]
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": machines_6[:nb], "total_count": nb, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": cves_6[:nb], "total_count": nb, "next_cursor": None})
        return _json_rep({"assets": logs_6[:nb], "total_count": nb, "next_cursor": None})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)

        # Meme code mais disparues strictement superieur (4 > 3) -> refusee, nouveaux chiffres renvoyes
        res_refus = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 3, "actives": 6},
            ssl_context=ctx_cli,
        )
        assert res_refus["statut"] == "a_confirmer"
        assert res_refus["alerte_reduction"] == {"code": "chute_importante", "disparues": 4, "actives": 6}
        assert len(session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()) == 6

        # Meme code avec disparues inferieur (3 <= 4) -> acceptee
        scenario["nb"] = 3
        res_inf = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6},
            ssl_context=ctx_cli,
        )
        assert res_inf["statut"] == "ok"
        assert len(session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()) == 3

        # Repeupler 6 machines puis confirmer exactement disparues == 4 -> acceptee
        scenario["nb"] = 6
        assert _executer_cycle(session_memoire, monkeypatch, ssl_context=ctx_cli)["statut"] == "ok"
        scenario["nb"] = 2
        res_egal = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6},
            ssl_context=ctx_cli,
        )
        assert res_egal["statut"] == "ok"
        assert len(session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()) == 2


def test_lot_a_p2_lecture_refusee_lire_cves_desactive_puis_reactive_garde_non_lue(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    machines_6 = [_machine_spec(f"ZZ-TEST-H1-{i:03d}", f"ZZ-TEST-H1-PC-{i:03d}") for i in range(1, 7)]
    cves_6 = [{"machine_id": f"ZZ-TEST-H1-{i:03d}", "cve_id": f"CVE-2026-91{i:03d}"} for i in range(1, 7)]
    logs_6 = [
        {"machine_id": f"ZZ-TEST-H1-{i:03d}", "normalized_product": f"Prod-{i}", "normalized_installed_version": "1.0"}
        for i in range(1, 7)
    ]

    scenario = {"logs": logs_6}

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": machines_6, "total_count": 6, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": cves_6, "total_count": 6, "next_cursor": None})
        return _json_rep({"assets": scenario["logs"], "total_count": len(scenario["logs"]), "next_cursor": None})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        # 1. Copie conservee avec CVE et logiciels lus
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)
        res_ok = _executer_cycle(session_memoire, monkeypatch, ssl_context=ctx_cli)
        assert res_ok["statut"] == "ok"

        # 2. Desactiver lire_cves, puis lecture refusee (logiciels_vides) -> compte.cves == 0 mais CVE non lue
        edr_socle.enregistrer_reglages(session_memoire, {"lire_cves": False})
        session_memoire.commit()
        scenario["logs"] = []
        res_refus = _executer_cycle(session_memoire, monkeypatch, ssl_context=ctx_cli)
        assert res_refus["statut"] == "a_confirmer"
        assert res_refus["alerte_reduction"]["code"] == "logiciels_vides"
        assert res_refus["etat_cves_recue"] == "non_lue"
        assert res_refus["etat_logiciels_recue"] == "lue"

        # 3. Reactiver lire_cves : la lecture refusee reste non_lue pour les badges,
        # tandis que la copie conservee reste lue pour les tuiles et PropositionsEdr.
        edr_socle.enregistrer_reglages(session_memoire, {"lire_cves": True})
        session_memoire.commit()
        etat = edr_sync.lire_etat_api(session_memoire)
        assert etat["dernier_statut"] == "a_confirmer"
        assert etat["compte"]["cves"] == 0
        assert etat["etat_cves_recue"] == "non_lue"
        assert etat["etat_logiciels_recue"] == "lue"
        assert etat["etat_cves"] == "lue"
        assert etat["etat_logiciels"] == "lue"


def test_lot_a_p1_chute_importante_sans_parties_vides_refuse_chute_avec_cves_vides(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    _peupler_cliche_api_complet(session_memoire, nb=6)

    machines_2 = [_machine_spec(f"ZZ-TEST-H1-{i:03d}", f"ZZ-TEST-H1-PC-{i:03d}") for i in range(1, 3)]
    logs_2 = [
        {"machine_id": f"ZZ-TEST-H1-{i:03d}", "normalized_product": f"Prod-{i}", "normalized_installed_version": "1.0"}
        for i in range(1, 3)
    ]

    scenario = {"logs": logs_2}

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            return _json_rep({"endpoints": machines_2, "total_count": 2, "next_cursor": None})
        if path == adaptateur.CHEMIN_CVES:
            return _json_rep({"results": [], "total_count": 0, "next_cursor": None})
        return _json_rep({"assets": scenario["logs"], "total_count": len(scenario["logs"]), "next_cursor": None})

    # Validation d'entree : partie inconnue refusee (422)
    with pytest.raises(ValidationError):
        edr_sync.SynchroniserEdrIn(
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6, "parties_vides": ["autre"]},
        )

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=True)

        # GIVEN chute_importante (4) confirmee sans partie vide
        # WHEN la lecture perd 4 machines ET toutes les CVE
        # THEN rien n'est ecrit et l'etat repasse a_confirmer en nommant cves
        res_refus = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6},
            ssl_context=ctx_cli,
        )
        assert res_refus["statut"] == "a_confirmer"
        assert res_refus["alerte_reduction"] == {
            "code": "chute_importante",
            "disparues": 4,
            "actives": 6,
            "parties_vides": ["cves"],
        }
        assert len(session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()) == 6
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 6

        # Si les logiciels tombent aussi a zero, confirmer seulement ["cves"] ne suffit pas
        scenario["logs"] = []
        res_refus_2 = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6, "parties_vides": ["cves"]},
            ssl_context=ctx_cli,
        )
        assert res_refus_2["statut"] == "a_confirmer"
        assert res_refus_2["alerte_reduction"] == {
            "code": "chute_importante",
            "disparues": 4,
            "actives": 6,
            "parties_vides": ["cves", "logiciels"],
        }
        assert len(session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()) == 6

        # Confirmer ["cves"] quand seules les CVE sont vides -> accepte
        scenario["logs"] = logs_2
        res_ok = _executer_cycle(
            session_memoire,
            monkeypatch,
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6, "parties_vides": ["cves"]},
            ssl_context=ctx_cli,
        )
        assert res_ok["statut"] == "ok"
        assert len(session_memoire.exec(select(EdrMachine).where(EdrMachine.disparue_le.is_(None))).all()) == 2
        cves_actives_apres = session_memoire.exec(
            select(EdrMachineCve)
            .join(EdrMachine, EdrMachineCve.machine_id == EdrMachine.id)
            .where(EdrMachine.disparue_le.is_(None))
        ).all()
        assert len(cves_actives_apres) == 0


def test_lot_a_p3_lancer_synchro_refuse_409_si_alerte_differente_ou_absente(
    session_memoire, env_edr, monkeypatch
):
    from fastapi import HTTPException
    from pydantic import ValidationError

    # actives obligatoire (>= 0) dans AlerteConfirmationEdrIn
    with pytest.raises(ValidationError):
        edr_sync.SynchroniserEdrIn(
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4},
        )
    with pytest.raises(ValidationError):
        edr_sync.SynchroniserEdrIn(
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": -1},
        )

    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "edr.exemple.test:443")
    _configurer_mode_api(session_memoire, "https://edr.exemple.test", lire_cves=True, lire_logiciels=True)

    appels_tache = []
    monkeypatch.setattr(edr_sync, "demarrer_tache_verrouillee", lambda fn: (appels_tache.append(fn), "pris")[1])

    # 1. Aucune alerte enregistree -> 409 avant tout appel EDR
    with pytest.raises(HTTPException) as exc_abs:
        edr_sync.lancer_synchro_arriere_plan(
            session_memoire,
            acteur="admin-test",
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6, "parties_vides": []},
        )
    assert exc_abs.value.status_code == 409
    assert exc_abs.value.detail == edr_sync.ALERTE_CHANGEE_MSG
    assert appels_tache == []

    # 2. Alerte enregistree (4 sur 6) ; confirmation 999999 sur 6 -> 409, aucun appel EDR
    edr_sync._ecrire_etat_brut(
        session_memoire,
        {
            "dernier_statut": "a_confirmer",
            "alerte_reduction": {"code": "chute_importante", "disparues": 4, "actives": 6, "parties_vides": []},
        },
    )
    session_memoire.commit()

    with pytest.raises(HTTPException) as exc_gonfle:
        edr_sync.lancer_synchro_arriere_plan(
            session_memoire,
            acteur="admin-test",
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 999999, "actives": 6, "parties_vides": []},
        )
    assert exc_gonfle.value.status_code == 409
    assert exc_gonfle.value.detail == edr_sync.ALERTE_CHANGEE_MSG
    assert appels_tache == []

    # 3. Alerte remplacee par une autre lecture (5 sur 6) ; confirmation ancienne (4 sur 6) -> 409
    edr_sync._ecrire_etat_brut(
        session_memoire,
        {
            "dernier_statut": "a_confirmer",
            "alerte_reduction": {"code": "chute_importante", "disparues": 5, "actives": 6, "parties_vides": []},
        },
    )
    session_memoire.commit()

    with pytest.raises(HTTPException) as exc_remp:
        edr_sync.lancer_synchro_arriere_plan(
            session_memoire,
            acteur="admin-test",
            confirmer_disparitions=True,
            alerte_confirmee={"code": "chute_importante", "disparues": 4, "actives": 6, "parties_vides": []},
        )
    assert exc_remp.value.status_code == 409
    assert exc_remp.value.detail == edr_sync.ALERTE_CHANGEE_MSG
    assert appels_tache == []

    # 4. Alerte confirmee identique a l'alerte enregistree -> lance la tache (202)
    res_ok = edr_sync.lancer_synchro_arriere_plan(
        session_memoire,
        acteur="admin-test",
        confirmer_disparitions=True,
        alerte_confirmee={"code": "chute_importante", "disparues": 5, "actives": 6, "parties_vides": []},
    )
    assert res_ok == {"lance": True, "en_cours": True, "statut": "lancee"}
    assert len(appels_tache) == 1


def test_lot_a_p3_alerte_couverte_exige_actives_egal():
    alerte = {"code": "chute_importante", "disparues": 3, "actives": 6, "parties_vides": ["cves"]}
    assert edr_import._alerte_couverte_par_confirmation(
        alerte, {"code": "chute_importante", "disparues": 4, "actives": 6, "parties_vides": ["cves", "logiciels"]}
    ) is True
    assert edr_import._alerte_couverte_par_confirmation(
        alerte, {"code": "chute_importante", "disparues": 4, "actives": 7, "parties_vides": ["cves"]}
    ) is False
    assert edr_import._alerte_couverte_par_confirmation(
        alerte, {"code": "chute_importante", "disparues": 4, "parties_vides": ["cves"]}
    ) is False


def test_pages_logiciels_500_et_plus_de_100000_logiciels_aboutit():
    """GIVEN > 100 000 logiciels sur des pages de 500 WHEN la lecture tourne THEN elle aboutit."""
    assert adaptateur.PAGE_LOGICIELS == 500
    assert adaptateur.MAX_PAGES_PAR_CHEMIN == 400
    assert adaptateur.PAGE_LOGICIELS * adaptateur.MAX_PAGES_PAR_CHEMIN == edr_import.MAX_LOGICIELS_TOTAL

    nb_machines = 100
    nb_pages_logiciels = 201  # 201 * 500 = 100 500 > 100 000 (et 1 005 logiciels/machine < 2 000)
    machines_payload = json.dumps({
        "endpoints": [
            {
                "agent": {
                    "machine_id": f"ZZ-TEST-M{i:03d}",
                    "host_name": f"ZZ-TEST-PC-{i:03d}",
                },
                "machine": {"last_day_seen": "2026-12-30T10:00:00Z"},
            }
            for i in range(nb_machines)
        ],
        "next_cursor": None,
    }).encode("utf-8")

    pages_vues = {"logiciels": 0}

    class _ClientMemoire:
        def requete(self, methode, chemin, *, headers=None, body=None, partie="api"):
            if chemin == adaptateur.CHEMIN_TOKEN:
                return 200, json.dumps({"access_token": SECRET_ACCESS_TOKEN}).encode("utf-8")
            if chemin == adaptateur.CHEMIN_ENDPOINTS:
                return 200, machines_payload
            if chemin == adaptateur.CHEMIN_LOGICIELS:
                corps = json.loads(body.decode("utf-8"))
                assert corps["page_size"] == 500
                page = pages_vues["logiciels"]
                pages_vues["logiciels"] += 1
                base = page * 500
                assets = [
                    {
                        "machine_id": f"ZZ-TEST-M{(base + j) % nb_machines:03d}",
                        "normalized_product": f"ZZ-TEST-APP-{base + j}",
                        "normalized_installed_version": "1.0",
                        "normalized_vendor": "ZZ-TEST-ED",
                    }
                    for j in range(500)
                ]
                suivant = f"cur-{page + 1}" if page + 1 < nb_pages_logiciels else None
                return 200, json.dumps({"assets": assets, "next_cursor": suivant}).encode("utf-8")
            raise AssertionError(f"Chemin inattendu: {chemin}")

    collecte = adaptateur.ConnecteurOAuthCurseur().collecter(
        _ClientMemoire(),
        client_id=SECRET_CLIENT_ID,
        client_secret=SECRET_CLIENT_SECRET,
        account_id=SECRET_ACCOUNT_ID,
        lire_cves=False,
        lire_logiciels=True,
    )
    assert pages_vues["logiciels"] == nb_pages_logiciels
    assert len(collecte.machines) == nb_machines
    assert collecte.logiciels_total == nb_pages_logiciels * 500
    assert collecte.logiciels_total > 100_000


def test_curseur_sans_fin_s_arrete_au_plafond_sans_rien_ecrire(session_memoire, env_edr, monkeypatch):
    """GIVEN un curseur sans fin WHEN la lecture tourne THEN elle s'arrete au plafond, sans rien ecrire."""
    _peupler_cliche_api(session_memoire, nb_machines=2)
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test:443")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    _configurer_mode_api(session_memoire, "https://api.exemple.test", lire_cves=False, lire_logiciels=True)

    compteur = {"logiciels": 0}

    class _ClientCurseurInfini:
        def __init__(self, *args, **kwargs):
            pass

        def requete(self, methode, chemin, *, headers=None, body=None, partie="api"):
            if chemin == adaptateur.CHEMIN_TOKEN:
                return 200, json.dumps({"access_token": SECRET_ACCESS_TOKEN}).encode("utf-8")
            if chemin == adaptateur.CHEMIN_ENDPOINTS:
                return 200, json.dumps({
                    "endpoints": [
                        {
                            "agent": {"machine_id": "ZZ-TEST-NEW-1", "host_name": "ZZ-TEST-PC-NEW-1"},
                            "machine": {"last_day_seen": "2026-12-30T10:00:00Z"},
                        }
                    ],
                    "next_cursor": None,
                }).encode("utf-8")
            if chemin == adaptateur.CHEMIN_LOGICIELS:
                compteur["logiciels"] += 1
                n = compteur["logiciels"]
                return 200, json.dumps({
                    "assets": [
                        {
                            "machine_id": "ZZ-TEST-NEW-1",
                            "normalized_product": f"ZZ-TEST-APP-{n}",
                            "normalized_installed_version": "1.0",
                            "normalized_vendor": "ZZ-TEST-ED",
                        }
                    ],
                    "next_cursor": f"cur-infini-{n}",
                }).encode("utf-8")
            raise AssertionError(f"Chemin inattendu: {chemin}")

    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _ClientCurseurInfini)

    res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res["statut"] == "erreur"
    assert "Plafond de pages" in (res["dernier_motif"] or "")
    assert compteur["logiciels"] == 400

    # Aucune ecriture en base : les 2 machines initiales restent intactes, 0 logiciel ecrit
    machines_en_base = session_memoire.exec(select(EdrMachine).order_by(EdrMachine.id_edr)).all()
    assert [m.id_edr for m in machines_en_base] == ["ZZ-TEST-API-001", "ZZ-TEST-API-002"]
    assert session_memoire.exec(select(EdrMachineLogiciel)).all() == []


def test_plafonds_par_machine_defaut_023_et_bornes(session_memoire):
    """GIVEN une installation 0.23.0 sans ces reglages WHEN elle demarre THEN 10 000 s'applique ; hors bornes -> 422."""
    reg = edr_socle.lire_reglages(session_memoire)
    assert reg["max_cves_par_machine"] == 10_000
    assert reg["max_logiciels_par_machine"] == 10_000

    edr_socle.enregistrer_reglages(
        session_memoire,
        {"max_cves_par_machine": 12_500, "max_logiciels_par_machine": 15_000},
    )
    session_memoire.commit()
    assert edr_socle.lire_reglages(session_memoire)["max_cves_par_machine"] == 12_500
    assert edr_socle.lire_reglages(session_memoire)["max_logiciels_par_machine"] == 15_000

    for champ in ("max_cves_par_machine", "max_logiciels_par_machine"):
        for invalide in (0, 1_999, 50_001, True, "5000"):
            with pytest.raises(HTTPException) as exc:
                edr_socle.enregistrer_reglages(session_memoire, {champ: invalide})
            assert exc.value.status_code == 422

    # Les anciens reglages restent inchanges apres les refus 422
    apres = edr_socle.lire_reglages(session_memoire)
    assert apres["max_cves_par_machine"] == 12_500
    assert apres["max_logiciels_par_machine"] == 15_000

    # Validation Pydantic sur ReglagesEdrIn (utilisee par /edr/reglages et /v1/edr/reglages)
    assert edr_import.ReglagesEdrIn(max_cves_par_machine=2_000, max_logiciels_par_machine=50_000)
    with pytest.raises(ValidationError):
        edr_import.ReglagesEdrIn(max_cves_par_machine=1_999)
    with pytest.raises(ValidationError):
        edr_import.ReglagesEdrIn(max_logiciels_par_machine=50_001)


@pytest.mark.parametrize("type_element", ["cves", "logiciels"])
def test_plafonds_par_machine_api_2500_ok_et_2001_echoue_sans_ecrire(
    session_memoire, env_edr, monkeypatch, type_element
):
    """GIVEN 2 500 elements par defaut -> ok ; GIVEN plafond 2 000 et 2 001 elements -> erreur utile sans nom/id, rien ecrit."""
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test:443")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    _configurer_mode_api(
        session_memoire,
        "https://api.exemple.test",
        lire_cves=(type_element == "cves"),
        lire_logiciels=(type_element == "logiciels"),
    )

    id_machine = "ZZ-TEST-SECRET-MACHINE-ID"
    nom_hote = "ZZ-TEST-SECRET-HOST-NAME"

    def _client_pour(nb_elements: int):
        class _ClientLot:
            def __init__(self, *args, **kwargs):
                pass

            def requete(self, methode, chemin, *, headers=None, body=None, partie="api"):
                if chemin == adaptateur.CHEMIN_TOKEN:
                    return 200, json.dumps({"access_token": SECRET_ACCESS_TOKEN}).encode("utf-8")
                if chemin == adaptateur.CHEMIN_ENDPOINTS:
                    return 200, json.dumps({
                        "endpoints": [
                            {
                                "agent": {"machine_id": id_machine, "host_name": nom_hote},
                                "machine": {"last_day_seen": "2026-12-30T10:00:00Z"},
                            }
                        ],
                        "next_cursor": None,
                    }).encode("utf-8")
                if chemin == adaptateur.CHEMIN_CVES:
                    items = [
                        {"machine_id": id_machine, "cve_id": f"CVE-2026-{i:05d}"}
                        for i in range(1, nb_elements + 1)
                    ]
                    return 200, json.dumps({"results": items, "next_cursor": None}).encode("utf-8")
                if chemin == adaptateur.CHEMIN_LOGICIELS:
                    items = [
                        {
                            "machine_id": id_machine,
                            "normalized_product": f"ZZ-TEST-LOG-{i:05d}",
                            "normalized_installed_version": "1.0",
                            "normalized_vendor": "ZZ-TEST-ED",
                        }
                        for i in range(1, nb_elements + 1)
                    ]
                    return 200, json.dumps({"assets": items, "next_cursor": None}).encode("utf-8")
                raise AssertionError(f"Chemin inattendu: {chemin}")

        return _ClientLot

    # 1. Reglages par defaut (10 000) + 2 500 elements -> aboutit et 2 500 enregistres
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_pour(2_500))
    res_ok = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_ok["statut"] == "ok"
    if type_element == "cves":
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 2_500
    else:
        assert len(session_memoire.exec(select(EdrMachineLogiciel)).all()) == 2_500

    # 2. Plafond regle a 2 000 + 2 001 elements -> echoue avec message utile sans nom ni id machine, rien ecrit
    champ_reglage = "max_cves_par_machine" if type_element == "cves" else "max_logiciels_par_machine"
    edr_socle.enregistrer_reglages(session_memoire, {champ_reglage: 2_000})
    session_memoire.commit()
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_pour(2_001))
    res_ko = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_ko["statut"] == "erreur"
    motif = res_ko["dernier_motif"] or ""
    assert "2000" in motif
    assert ("CVE" if type_element == "cves" else "logiciels") in motif
    assert "Source EDR" in motif
    assert id_machine not in motif
    assert nom_hote not in motif

    # Le cliche precedent (2 500 elements) reste intact : rien n'a ete ecrit
    if type_element == "cves":
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 2_500
    else:
        assert len(session_memoire.exec(select(EdrMachineLogiciel)).all()) == 2_500


@pytest.mark.parametrize("type_element", ["cves", "logiciels"])
def test_plafonds_par_machine_csv_applique_reglage(session_memoire, type_element):
    """Meme plafond reglable applique a l'import CSV (2 500 par defaut OK, 2 001 sur plafond 2 000 refuse sans ecrire)."""
    id_machine = "ZZ-TEST-CSV-SECRET-ID"
    nom_hote = "ZZ-TEST-CSV-SECRET-HOST"

    def _csv_pour(nb_elements: int) -> bytes:
        if type_element == "cves":
            lignes = ["id_edr;nom_hote;cves"] + [
                f"{id_machine};{nom_hote};CVE-2026-{i:05d}" for i in range(1, nb_elements + 1)
            ]
        else:
            lignes = ["id_edr;nom_hote;produit;version;editeur"] + [
                f"{id_machine};{nom_hote};ZZ-TEST-LOG-{i:05d};1.0;ZZ-TEST-ED" for i in range(1, nb_elements + 1)
            ]
        return ("\n".join(lignes) + "\n").encode("utf-8")

    # 1. Defaut (10 000) + 2 500 -> apercu et import OK
    raw_2500 = _csv_pour(2_500)
    demande = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-CSV-PLAFOND")
    ap = edr_import.apercu(session_memoire, raw_2500, demande)
    assert ap["compte"][type_element] == 2_500
    demande_val = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-CSV-PLAFOND", attendu=ap["empreinte"])
    edr_import.importer(session_memoire, raw_2500, demande_val, acteur="admin-test")
    if type_element == "cves":
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 2_500
    else:
        assert len(session_memoire.exec(select(EdrMachineLogiciel)).all()) == 2_500

    # 2. Plafond regle a 2 000 + 2 001 -> 422 avec message utile sans nom ni id, rien ecrit
    champ_reglage = "max_cves_par_machine" if type_element == "cves" else "max_logiciels_par_machine"
    edr_socle.enregistrer_reglages(session_memoire, {champ_reglage: 2_000})
    session_memoire.commit()
    raw_2001 = _csv_pour(2_001)
    with pytest.raises(HTTPException) as exc:
        edr_import.apercu(session_memoire, raw_2001, edr_import.DemandeImportEdr(source_nom="ZZ-TEST-CSV-2"))
    assert exc.value.status_code == 422
    detail = str(exc.value.detail)
    assert "2000" in detail
    assert ("CVE" if type_element == "cves" else "logiciels") in detail
    assert "Source EDR" in detail
    assert id_machine not in detail
    assert nom_hote not in detail
    if type_element == "cves":
        assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 2_500
    else:
        assert len(session_memoire.exec(select(EdrMachineLogiciel)).all()) == 2_500


@pytest.mark.parametrize("role_refuse", [Role.rh, Role.lecture, Role.demandeur])
def test_plafonds_par_machine_refus_sans_role_informatique(role_refuse):
    """GIVEN un compte sans le role informatique WHEN il lit ou change ces reglages THEN meme refus (404 neutre)."""
    from app.routers import edr as edr_router

    compte = Account(username="zz-test-non-it", password_hash="x", role=role_refuse, actif=True)
    with pytest.raises(HTTPException) as exc:
        edr_router.INFORMATIQUE(account=compte)
    assert exc.value.status_code == 404


# --- Lot T2 : abandon si reglages modifies ou source desactivee/supprimee pendant la lecture ---

MOTIF_ABANDON_ATTENDU = (
    "Lecture abandonn\u00e9e : les r\u00e9glages ont chang\u00e9 pendant la lecture. "
    "Relancez la synchronisation."
)


def _verifier_audit_abandon(session: Session, *, raison_attendue: str, interdits: list[str]) -> AuditLog:
    entrees = session.exec(
        select(AuditLog).where(AuditLog.action == "edr_api_sync_abandon").order_by(AuditLog.id.desc())
    ).all()
    assert len(entrees) >= 1
    trace = entrees[0]
    assert trace.target == "edr/api"
    assert trace.status == 409
    detail = trace.detail or ""
    assert "statut=abandon" in detail
    assert f"raison={raison_attendue}" in detail
    for texte_interdit in [SECRET_CLIENT_ID, SECRET_CLIENT_SECRET, SECRET_ACCOUNT_ID, SECRET_ACCESS_TOKEN, *interdits]:
        assert texte_interdit not in detail
    return trace


def test_abandon_reglages_modifies_pendant_lecture_succes_jette_resultat_ecrit_etat_et_audit(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())
    _peupler_cliche_api_complet(session_memoire, nb=2)
    date_reussie_avant = "2026-12-29T08:00:00Z"
    edr_sync._ecrire_etat_brut(
        session_memoire,
        {
            "dernier_statut": "ok",
            "dernier_motif": None,
            "derniere_lecture_le": date_reussie_avant,
            "dernier_essai_le": date_reussie_avant,
            "prochain_essai_le": "2026-12-29T14:00:00Z",
            "etat_cves": "lue",
            "etat_logiciels": "lue",
        },
    )
    session_memoire.commit()

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            # Les reglages changent pendant la lecture en cours
            with Session(session_memoire.get_bind()) as s_modif:
                edr_socle.enregistrer_reglages(s_modif, {"lire_logiciels": True})
                s_modif.commit()
            return _json_rep(
                {
                    "endpoints": [_machine_spec("ZZ-TEST-ABANDON-999", "ZZ-TEST-PC-ABANDON-999")],
                    "total_count": 1,
                }
            )
        return _json_rep({"results": [], "total_count": 0, "next_cursor": None})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=False)
        res = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )

    assert res["statut"] == "abandon"
    assert res["dernier_motif"] == MOTIF_ABANDON_ATTENDU

    session_memoire.expire_all()
    etat = edr_sync.lire_etat_api(session_memoire)
    assert etat["dernier_statut"] == "erreur"
    assert etat["dernier_motif"] == MOTIF_ABANDON_ATTENDU
    assert etat["derniere_lecture_le"] == date_reussie_avant
    assert etat["dernier_essai_le"] is not None
    assert etat["dernier_essai_le"] != date_reussie_avant

    # Les donnees enregistrees avant la lecture sont intactes et le resultat recu a ete jete
    ids_machines = set(session_memoire.exec(select(EdrMachine.id_edr)).all())
    assert ids_machines == {"ZZ-TEST-H1-001", "ZZ-TEST-H1-002"}
    source = session_memoire.exec(select(EdrSource).where(EdrSource.mode == "api")).first()
    assert source is not None
    assert source.derniere_lecture_le == datetime(2026, 12, 29, 8, 0, 0)

    _verifier_audit_abandon(
        session_memoire,
        raison_attendue="reglages_modifies",
        interdits=["ZZ-TEST-ABANDON-999", "ZZ-TEST-PC-ABANDON-999", "ZZ-TEST-H1-001"],
    )


def test_abandon_reglages_modifies_pendant_lecture_en_erreur_ecrit_etat_et_audit(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())
    date_reussie_avant = "2026-12-29T08:00:00Z"
    edr_sync._ecrire_etat_brut(
        session_memoire,
        {
            "dernier_statut": "ok",
            "dernier_motif": None,
            "derniere_lecture_le": date_reussie_avant,
            "dernier_essai_le": date_reussie_avant,
            "etat_cves": "lue",
            "etat_logiciels": "non_lue",
        },
    )
    session_memoire.commit()

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            with Session(session_memoire.get_bind()) as s_modif:
                edr_socle.enregistrer_reglages(s_modif, {"lire_logiciels": True})
                s_modif.commit()
            return 500, {"Content-Type": "application/json"}, b'{"error":"boom"}'
        return _json_rep({})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=False)
        res = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )

    assert res["statut"] == "abandon"
    assert res["dernier_motif"] == MOTIF_ABANDON_ATTENDU
    session_memoire.expire_all()
    etat = edr_sync.lire_etat_api(session_memoire)
    assert etat["dernier_statut"] == "erreur"
    assert etat["dernier_motif"] == MOTIF_ABANDON_ATTENDU
    assert etat["derniere_lecture_le"] == date_reussie_avant
    _verifier_audit_abandon(session_memoire, raison_attendue="reglages_modifies", interdits=["boom"])


def test_abandon_source_desactivee_pendant_lecture_ne_recree_rien_et_ne_replanifie_pas(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            with Session(session_memoire.get_bind()) as s_modif:
                edr_socle.enregistrer_reglages(s_modif, {"actif": False})
                s_modif.commit()
            return _json_rep(
                {
                    "endpoints": [_machine_spec("ZZ-TEST-DESACT-001", "ZZ-TEST-PC-DESACT-001")],
                    "total_count": 1,
                }
            )
        return _json_rep({"results": [], "total_count": 0, "next_cursor": None})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=False)
        res = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )

    assert res["statut"] == "abandon"
    assert res["dernier_motif"] == MOTIF_ABANDON_ATTENDU
    assert res["prochain_essai_le"] is None

    session_memoire.expire_all()
    assert session_memoire.exec(select(EdrSource)).all() == []
    assert session_memoire.exec(select(EdrMachine)).all() == []
    assert appsettings.get(session_memoire, edr_sync.CLE_API_ETAT) is None
    etat = edr_sync.lire_etat_api(session_memoire)
    assert etat["dernier_statut"] is None
    assert etat["prochain_essai_le"] is None
    assert etat["derniere_lecture_le"] is None
    futur = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=2)
    assert edr_sync.est_due(session_memoire, maintenant=futur) is False
    _verifier_audit_abandon(
        session_memoire,
        raison_attendue="source_desactivee",
        interdits=["ZZ-TEST-DESACT-001", "ZZ-TEST-PC-DESACT-001"],
    )


def test_abandon_source_supprimee_pendant_lecture_ne_recree_rien_et_ne_replanifie_pas(
    tmp_path, session_memoire, env_edr, monkeypatch
):
    ctx_srv, ctx_cli = _generer_certificat_local(tmp_path)
    monkeypatch.setattr(edr_sync, "engine", session_memoire.get_bind())
    src = _peupler_cliche_api_complet(session_memoire, nb=2)
    src_id = src.id
    date_reussie_avant = "2026-12-29T08:00:00Z"
    edr_sync._ecrire_etat_brut(
        session_memoire,
        {
            "dernier_statut": "ok",
            "dernier_motif": None,
            "derniere_lecture_le": date_reussie_avant,
            "dernier_essai_le": date_reussie_avant,
            "prochain_essai_le": "2026-12-29T14:00:00Z",
            "etat_cves": "non_lue",
            "etat_logiciels": "non_lue",
        },
    )
    session_memoire.commit()

    def handler(m, path, e, c):
        if path == adaptateur.CHEMIN_TOKEN:
            return _json_rep({"access_token": SECRET_ACCESS_TOKEN})
        if path == adaptateur.CHEMIN_ENDPOINTS:
            with Session(session_memoire.get_bind()) as s_suppr:
                if s_suppr.get(EdrSource, src_id) is not None:
                    edr_import.supprimer_source(s_suppr, src_id, "admin-test")
            return _json_rep(
                {
                    "endpoints": [_machine_spec("ZZ-TEST-SUPPR-001", "ZZ-TEST-PC-SUPPR-001")],
                    "total_count": 1,
                }
            )
        return _json_rep({"results": [], "total_count": 0, "next_cursor": None})

    with _FauxServeurEdr(handler, ctx_srv) as srv:
        monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", srv.hote_port)
        _configurer_mode_api(session_memoire, srv.url, lire_cves=True, lire_logiciels=False)
        res = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )

        assert res["statut"] == "abandon"
        assert res["dernier_motif"] == MOTIF_ABANDON_ATTENDU
        assert res["prochain_essai_le"] is None

        session_memoire.expire_all()
        assert session_memoire.exec(select(EdrSource).where(EdrSource.mode == "api")).all() == []
        assert session_memoire.exec(select(EdrMachine)).all() == []
        etat = edr_sync.lire_etat_api(session_memoire)
        assert etat["dernier_statut"] == "erreur"
        assert etat["dernier_motif"] == MOTIF_ABANDON_ATTENDU
        assert etat["derniere_lecture_le"] == date_reussie_avant
        assert etat["prochain_essai_le"] is None

        # Aucune lecture n'est replanifiee meme loin dans le futur
        futur = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=2)
        assert edr_sync.est_due(session_memoire, maintenant=futur) is False
        _verifier_audit_abandon(
            session_memoire,
            raison_attendue="source_supprimee",
            interdits=["ZZ-TEST-SUPPR-001", "ZZ-TEST-PC-SUPPR-001"],
        )

        # Une relance manuelle ulterieure recree proprement la source et reactive la planification
        res_relance = edr_sync._executer_cycle_sans_session_ouverte(
            acteur="admin-test",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
            ssl_context=ctx_cli,
        )
        assert res_relance["statut"] == "ok"
        assert res_relance["prochain_essai_le"] is not None
        session_memoire.expire_all()
        assert len(session_memoire.exec(select(EdrSource).where(EdrSource.mode == "api")).all()) == 1
        assert edr_sync.est_due(session_memoire, maintenant=futur) is True


# --- Lot T2 : reduction memoire de la lecture API EDR (projection page par page + liberation CVE) ---


def test_lecture_memoire_gros_champs_inutiles_non_gardes_et_cves_liberees_avant_logiciels():
    """GIVEN des elements avec de gros champs inutiles WHEN la lecture tourne THEN resultat identique et champs non retenus."""
    import gc
    import tracemalloc

    nb_machines = 10
    nb_pages = 10
    par_page = 300
    bourrage = "Z" * 8_000  # ~8 Ko par element -> ~24 Mo pour les CVE + ~24 Mo pour les logiciels
    courant_debut_logiciels: list[int] = []

    class ClientGrosChamps:
        def requete(self, methode, chemin, *, headers, body, partie):
            if chemin == adaptateur.CHEMIN_TOKEN:
                return 200, b'{"access_token":"tok-mem"}'
            req = json.loads(body.decode("utf-8"))
            curseur = req.get("next_cursor")
            page = int(curseur.split("-")[1]) if curseur else 0

            if chemin == adaptateur.CHEMIN_ENDPOINTS:
                payload = {
                    "endpoints": [
                        {
                            "agent": {
                                "machine_id": f"ZZ-TEST-MEM-{i:02d}",
                                "host_name": f"ZZ-TEST-PC-MEM-{i:02d}",
                                "serial_number": f"SN-MEM-{i:02d}",
                                "os_info": {"os_release_name": "Linux"},
                            },
                            "machine": {"last_day_seen": "2026-12-30T10:00:00Z"},
                            "champ_inutile": f"m-{i}-{bourrage}",
                        }
                        for i in range(nb_machines)
                    ],
                    "next_cursor": None,
                }
                return 200, json.dumps(payload).encode("utf-8")

            if chemin == adaptateur.CHEMIN_CVES:
                base = page * par_page
                suivant = f"c-{page + 1}" if page + 1 < nb_pages else None
                payload = {
                    "results": [
                        {
                            "machine_id": f"ZZ-TEST-MEM-{(base + j) % nb_machines:02d}",
                            "cve_id": f"CVE-2026-{1000 + (base + j) // nb_machines:05d}",
                            "description_inutile": f"cve-{base + j}-{bourrage}",
                        }
                        for j in range(par_page)
                    ],
                    "next_cursor": suivant,
                }
                return 200, json.dumps(payload).encode("utf-8")

            if chemin == adaptateur.CHEMIN_LOGICIELS:
                if page == 0:
                    gc.collect()
                    courant_debut_logiciels.append(tracemalloc.get_traced_memory()[0])
                base = page * par_page
                suivant = f"l-{page + 1}" if page + 1 < nb_pages else None
                payload = {
                    "assets": [
                        {
                            "machine_id": f"ZZ-TEST-MEM-{(base + j) % nb_machines:02d}",
                            "normalized_product": f"Outil-{(base + j) // nb_machines:04d}",
                            "normalized_installed_version": "2.0",
                            "normalized_vendor": "EditeurTest",
                            "description_inutile": f"log-{base + j}-{bourrage}",
                        }
                        for j in range(par_page)
                    ],
                    "next_cursor": suivant,
                }
                return 200, json.dumps(payload).encode("utf-8")

            raise AssertionError(f"Chemin inattendu: {chemin}")

    gc.collect()
    tracemalloc.start()
    try:
        collecte = adaptateur.ConnecteurOAuthCurseur().collecter(
            ClientGrosChamps(),
            client_id="cid",
            client_secret="csec",
            account_id="acc",
            lire_cves=True,
            lire_logiciels=True,
        )
        _, pic_octets = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(collecte.machines) == nb_machines
    assert collecte.cves_total == nb_pages * par_page
    assert collecte.logiciels_total == nb_pages * par_page
    assert collecte.etat_cves == "lue"
    assert collecte.etat_logiciels == "lue"
    for m in collecte.machines:
        assert len(m.cves) == (nb_pages * par_page) // nb_machines
        assert len(m.logiciels) == (nb_pages * par_page) // nb_machines
        assert m.os_nom == "Linux"

    # 3000 CVE * 8 Ko = ~24 Mo brut, + 3000 logiciels * 8 Ko = ~24 Mo brut (~48 Mo cumules).
    # En ne gardant que les champs utiles page par page et en liberant les CVE brutes avant les logiciels,
    # le pic et la memoire au debut des logiciels restent tres loin de 24 Mo.
    assert len(courant_debut_logiciels) == 1
    assert courant_debut_logiciels[0] < 6 * 1024 * 1024
    assert pic_octets < 15 * 1024 * 1024


def test_lecture_memoire_reponse_invalide_derniere_page_n_ecrit_rien(session_memoire, env_edr, monkeypatch):
    """GIVEN une reponse invalide en derniere page WHEN la lecture tourne THEN rien n'est ecrit en base."""
    phase = {"etat": "initial"}

    class _ClientDernierePageInvalide:
        def __init__(self, *args, **kwargs):
            pass

        def requete(self, methode, chemin, *, headers=None, body=None, partie="api"):
            if chemin == adaptateur.CHEMIN_TOKEN:
                return 200, json.dumps({"access_token": SECRET_ACCESS_TOKEN}).encode("utf-8")
            req = json.loads((body or b"{}").decode("utf-8"))
            curseur = req.get("next_cursor")
            if chemin == adaptateur.CHEMIN_ENDPOINTS:
                return 200, json.dumps({
                    "endpoints": [{
                        "agent": {"machine_id": "ZZ-TEST-T2M-1", "host_name": "ZZ-TEST-PC-T2M-1"},
                        "machine": {"last_day_seen": "2026-12-30T10:00:00Z"},
                    }],
                    "next_cursor": None,
                }).encode("utf-8")
            if chemin == adaptateur.CHEMIN_CVES:
                cve_id = "CVE-2026-11111" if phase["etat"] == "initial" else "CVE-2026-22222"
                return 200, json.dumps({
                    "results": [{"machine_id": "ZZ-TEST-T2M-1", "cve_id": cve_id}],
                    "next_cursor": None,
                }).encode("utf-8")
            if chemin == adaptateur.CHEMIN_LOGICIELS:
                if phase["etat"] == "initial":
                    return 200, json.dumps({
                        "assets": [{
                            "machine_id": "ZZ-TEST-T2M-1",
                            "normalized_product": "OutilInitial",
                            "normalized_installed_version": "1.0",
                            "normalized_vendor": "EditeurInitial",
                        }],
                        "next_cursor": None,
                    }).encode("utf-8")
                if curseur is None:
                    return 200, json.dumps({
                        "assets": [{
                            "machine_id": "ZZ-TEST-T2M-1",
                            "normalized_product": "OutilNouveau",
                            "normalized_installed_version": "2.0",
                            "normalized_vendor": "EditeurNouveau",
                        }],
                        "next_cursor": "page-finale",
                    }).encode("utf-8")
                # Derniere page invalide (element non-dict dans assets)
                return 200, json.dumps({"assets": ["element-invalide"], "next_cursor": None}).encode("utf-8")
            raise AssertionError(f"Chemin inattendu: {chemin}")

    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test:443")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    _configurer_mode_api(
        session_memoire,
        "https://api.exemple.test",
        lire_cves=True,
        lire_logiciels=True,
    )
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _ClientDernierePageInvalide)

    res_init = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_init["statut"] == "ok"

    # Seconde lecture : CVE nouvelles valides, page 1 logiciels valide, derniere page logiciels invalide
    phase["etat"] = "echec_derniere_page"
    res_echec = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_echec["statut"] == "erreur"

    session_memoire.expire_all()
    cves = [c.cve_id for c in session_memoire.exec(select(EdrMachineCve)).all()]
    logiciels = [l.produit for l in session_memoire.exec(select(EdrMachineLogiciel)).all()]
    assert cves == ["CVE-2026-11111"]
    assert logiciels == ["OutilInitial"]


# --- Lot T2 : plafond total de CVE reglable (sans migration) ---


def test_plafond_cves_total_defaut_et_illisible(session_memoire):
    """GIVEN aucun reglage ou une valeur illisible en base WHEN on lit les reglages THEN 200 000 s'applique."""
    from app import appsettings

    assert edr_socle.lire_reglages(session_memoire)["max_cves_total"] == 200_000
    assert edr_socle.max_cves_total(session_memoire) == 200_000

    for valeur_corrompue in ("abc", "", "0", "9999", "1000001", "-5"):
        appsettings.put(session_memoire, edr_socle.CLE_MAX_CVES_TOTAL, valeur_corrompue)
        session_memoire.commit()
        assert edr_socle.max_cves_total(session_memoire) == 200_000
        assert edr_socle.lire_reglages(session_memoire)["max_cves_total"] == 200_000


def test_plafond_cves_total_bornes_et_compatibilite_put(session_memoire):
    """GIVEN valeur hors bornes/non entiere -> 422 et ancienne valeur gardee ; PUT sans ce champ garde la valeur."""
    edr_socle.enregistrer_reglages(session_memoire, {"max_cves_total": 350_000})
    session_memoire.commit()
    assert edr_socle.lire_reglages(session_memoire)["max_cves_total"] == 350_000

    for invalide in (0, 9_999, 1_000_001, True, False, "250000", 250_000.5):
        with pytest.raises(HTTPException) as exc:
            edr_socle.enregistrer_reglages(session_memoire, {"max_cves_total": invalide})
        assert exc.value.status_code == 422

    # L'ancienne valeur est gardee apres les refus 422
    assert edr_socle.lire_reglages(session_memoire)["max_cves_total"] == 350_000

    # Compatibilite /v1 : un PUT sans max_cves_total conserve la valeur en place
    payload_sans_plafond = edr_import.ReglagesEdrIn(seuil_alerte_heures=24)
    donnees = payload_sans_plafond.model_dump(exclude_none=True)
    assert "max_cves_total" not in donnees
    edr_socle.enregistrer_reglages(session_memoire, donnees)
    session_memoire.commit()
    assert edr_socle.lire_reglages(session_memoire)["max_cves_total"] == 350_000

    # Validation Pydantic aux bornes exactes
    assert edr_import.ReglagesEdrIn(max_cves_total=10_000).max_cves_total == 10_000
    assert edr_import.ReglagesEdrIn(max_cves_total=1_000_000).max_cves_total == 1_000_000
    for hors in (9_999, 1_000_001, True, "300000", 250_000.5):
        with pytest.raises(ValidationError):
            edr_import.ReglagesEdrIn(max_cves_total=hors)


@pytest.mark.parametrize("role_refuse", [Role.rh, Role.lecture, Role.demandeur])
def test_plafond_cves_total_refus_sans_role_informatique(role_refuse):
    """GIVEN un compte sans le role informatique WHEN il modifie le plafond THEN meme refus (404 neutre)."""
    from app.routers import edr as edr_router

    compte = Account(username="zz-test-non-it-total", password_hash="x", role=role_refuse, actif=True)
    with pytest.raises(HTTPException) as exc:
        edr_router.INFORMATIQUE(account=compte)
    assert exc.value.status_code == 404


def _client_cves_paginees(
    nb_machines: int,
    nb_cves: int,
    *,
    id_prefix: str = "ZZ-TEST-TOT",
    taille_page_cves: int | None = None,
):
    """Client HTTP fictif servant nb_machines et nb_cves par pages de PAGE_CVES (ou taille_page_cves)."""
    class _ClientPagine:
        def __init__(self, *args, **kwargs):
            pass

        def requete(self, methode, chemin, *, headers=None, body=None, partie="api"):
            if chemin == adaptateur.CHEMIN_TOKEN:
                return 200, json.dumps({"access_token": SECRET_ACCESS_TOKEN}).encode("utf-8")
            req = json.loads((body or b"{}").decode("utf-8"))
            page_size = int(req.get("page_size", 1000))
            offset = int(req.get("next_cursor") or 0)
            if chemin == adaptateur.CHEMIN_ENDPOINTS:
                fin = min(offset + page_size, nb_machines)
                items = [
                    {
                        "agent": {
                            "machine_id": f"{id_prefix}-{i:04d}",
                            "host_name": f"ZZ-HOST-TOT-{i:04d}",
                        },
                        "machine": {"last_day_seen": "2026-12-30T10:00:00Z"},
                    }
                    for i in range(offset, fin)
                ]
                nxt = str(fin) if fin < nb_machines else None
                return 200, json.dumps({"endpoints": items, "total_count": nb_machines, "next_cursor": nxt}).encode("utf-8")
            if chemin == adaptateur.CHEMIN_CVES:
                pas = taille_page_cves if taille_page_cves is not None else page_size
                fin = min(offset + pas, nb_cves)
                items = [
                    {
                        "machine_id": f"{id_prefix}-{i % nb_machines:04d}",
                        "cve_id": f"CVE-2026-{100000 + (i // nb_machines):06d}",
                    }
                    for i in range(offset, fin)
                ]
                nxt = str(fin) if fin < nb_cves else None
                return 200, json.dumps({"results": items, "total_count": nb_cves, "next_cursor": nxt}).encode("utf-8")
            raise AssertionError(f"Chemin inattendu: {chemin}")

    return _ClientPagine


def test_plafond_cves_total_api_releve_depasse_200000_et_ecrit_tout(session_memoire, env_edr, monkeypatch):
    """GIVEN un plafond releve WHEN une lecture depasse 200 000 CVE sans l'atteindre THEN tout est ecrit."""
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test:443")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    _configurer_mode_api(session_memoire, "https://api.exemple.test", lire_cves=True, lire_logiciels=False)
    edr_socle.enregistrer_reglages(session_memoire, {"max_cves_total": 250_000})
    session_memoire.commit()

    # 25 machines x 8 002 = 200 050 CVE (> 200 000 par defaut, <= 250 000 regle, <= 10 000 par machine)
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_cves_paginees(25, 200_050))
    res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res["statut"] == "ok", res
    assert res["compte"]["cves"] == 200_050
    assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 200_050


def test_plafond_cves_total_api_depasse_et_defaut_200000(session_memoire, env_edr, monkeypatch):
    """GIVEN plafond depasse (regle ou defaut 200 000) WHEN lecture THEN rien n'est ecrit et message utile."""
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test:443")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    _configurer_mode_api(session_memoire, "https://api.exemple.test", lire_cves=True, lire_logiciels=False)

    # Lecture initiale valide (50 CVE) pour verifier qu'un depassement ulterieur n'ecrit rien
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_cves_paginees(5, 50))
    res_init = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_init["statut"] == "ok"
    assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 50

    # 1. Aucun reglage enregistre -> la limite par defaut reste 200 000 (200 001 echoue sans rien ecrire)
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_cves_paginees(25, 200_001))
    res_defaut = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_defaut["statut"] == "erreur"
    motif_defaut = res_defaut["dernier_motif"] or ""
    assert "Plafond total de CVE atteint (200000)" in motif_defaut
    assert "Source EDR" in motif_defaut
    assert "PUT /v1/edr/reglages" in motif_defaut
    assert "ZZ-TEST-TOT" not in motif_defaut
    assert "ZZ-HOST-TOT" not in motif_defaut
    assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 50

    # 2. Plafond regle a 10 000 -> 10 001 CVE echoue sans rien ecrire
    edr_socle.enregistrer_reglages(session_memoire, {"max_cves_total": 10_000})
    session_memoire.commit()
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_cves_paginees(5, 10_001))
    res_bas = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_bas["statut"] == "erreur"
    motif_bas = res_bas["dernier_motif"] or ""
    assert "Plafond total de CVE atteint (10000)" in motif_bas
    assert "Source EDR" in motif_bas
    assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 50


def test_plafond_cves_total_csv_applique_reglage(session_memoire):
    """L'import CSV suit le meme reglage max_cves_total (refus 422 sans rien ecrire si depasse)."""
    edr_socle.enregistrer_reglages(session_memoire, {"max_cves_total": 10_000})
    session_memoire.commit()

    # 2 machines avec 5 001 et 5 000 CVE -> sous max_cves_par_machine (10 000) mais total = 10 001 > 10 000
    lignes = ["id_edr;nom_hote;cves"]
    for i in range(1, 5_002):
        lignes.append(f"ZZ-TEST-CSV-T1;ZZ-HOST-CSV-T1;CVE-2026-{i:05d}")
    for i in range(1, 5_001):
        lignes.append(f"ZZ-TEST-CSV-T2;ZZ-HOST-CSV-T2;CVE-2026-{i:05d}")
    raw = ("\n".join(lignes) + "\n").encode("utf-8")

    with pytest.raises(HTTPException) as exc:
        edr_import.apercu(session_memoire, raw, edr_import.DemandeImportEdr(source_nom="ZZ-TEST-CSV-TOT"))
    assert exc.value.status_code == 422
    detail = str(exc.value.detail)
    assert "Plafond total de CVE atteint (10000)" in detail
    assert "Source EDR" in detail
    assert "ZZ-TEST-CSV-T1" not in detail
    assert "ZZ-HOST-CSV-T1" not in detail
    assert session_memoire.exec(select(EdrMachineCve)).all() == []


def test_plafond_cves_total_marge_pages_depasse_apres_page_pleine(session_memoire, env_edr, monkeypatch):
    """GIVEN plafond depasse d'une CVE juste apres une page pleine WHEN lecture THEN message plafond CVE et rien ecrit."""
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test:443")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    monkeypatch.setattr(adaptateur, "PAGE_CVES", 2_000)
    monkeypatch.setattr(adaptateur, "MAX_PAGES_PAR_CHEMIN", 4)
    _configurer_mode_api(session_memoire, "https://api.exemple.test", lire_cves=True, lire_logiciels=False)
    edr_socle.enregistrer_reglages(session_memoire, {"max_cves_total": 10_000})
    session_memoire.commit()

    # Lecture initiale valide (10 CVE) pour verifier que l'echec ulterieur n'ecrit rien en base
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_cves_paginees(2, 10))
    res_init = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res_init["statut"] == "ok"
    assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 10

    # 10 001 CVE par pages pleines de 2 000 (5 pages pleines + 1 CVE sur la 6e page)
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_cves_paginees(2, 10_001))
    res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res["statut"] == "erreur"
    motif = res["dernier_motif"] or ""
    assert "Plafond total de CVE atteint (10000)" in motif
    assert "Source EDR" in motif
    assert "PUT /v1/edr/reglages" in motif
    assert "Plafond de pages atteint pour la partie CVE" not in motif
    assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 10


def test_plafond_cves_total_marge_pages_demi_remplies_sous_plafond(session_memoire, env_edr, monkeypatch):
    """GIVEN pages CVE a moitie remplies et total sous le plafond WHEN lecture THEN tout est ecrit."""
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "api.exemple.test:443")
    monkeypatch.setattr(edr_socle.netguard, "probleme_hote", lambda h, reseau_prive=None: None)
    monkeypatch.setattr(adaptateur, "PAGE_CVES", 2_000)
    monkeypatch.setattr(adaptateur, "MAX_PAGES_PAR_CHEMIN", 4)
    _configurer_mode_api(session_memoire, "https://api.exemple.test", lire_cves=True, lire_logiciels=False)
    edr_socle.enregistrer_reglages(session_memoire, {"max_cves_total": 10_000})
    session_memoire.commit()

    # 9 000 CVE (< 10 000) servies par pages a moitie remplies de 1 000 (9 pages)
    monkeypatch.setattr(edr_sync, "ClientHttpEdr", _client_cves_paginees(2, 9_000, taille_page_cves=1_000))
    res = _executer_cycle(session_memoire, monkeypatch, acteur="admin-test")
    assert res["statut"] == "ok", res
    assert res["compte"]["cves"] == 9_000
    assert len(session_memoire.exec(select(EdrMachineCve)).all()) == 9_000


def test_plafond_cves_total_put_edr_reglages_droits_et_bornes(env_test):
    """GIVEN la vraie route PUT /edr/reglages WHEN sans droit -> meme refus que max_cves_par_machine ; hors bornes -> 422."""
    client = env_test["client"]
    engine = env_test["engine"]
    compte_it = env_test["compte_courant"]["compte"]

    # Mise en place d'une valeur initiale connue par un compte autorise
    rep_init = client.put("/edr/reglages", json={"max_cves_total": 350_000})
    assert rep_init.status_code == 200
    assert rep_init.json()["max_cves_total"] == 350_000
    with Session(engine) as s:
        assert edr_socle.max_cves_total(s) == 350_000

    # Compte sans le droit sur ces reglages : meme refus que pour max_cves_par_machine, base inchangee
    for role_refuse in (Role.rh, Role.lecture, Role.demandeur):
        env_test["compte_courant"]["compte"] = Account(
            id=2,
            username=f"zz-test-{role_refuse.value}",
            role=role_refuse,
            active=True,
        )
        ref_machine = client.put("/edr/reglages", json={"max_cves_par_machine": 5_000})
        rep_total = client.put("/edr/reglages", json={"max_cves_total": 500_000})
        assert rep_total.status_code == ref_machine.status_code == 404
        assert rep_total.json() == ref_machine.json()
        with Session(engine) as s:
            assert edr_socle.max_cves_total(s) == 350_000

    # Compte autorise mais valeur hors bornes : 422, valeur en base inchangee
    env_test["compte_courant"]["compte"] = compte_it
    for hors_bornes in (9_999, 1_000_001):
        rep_invalide = client.put("/edr/reglages", json={"max_cves_total": hors_bornes})
        assert rep_invalide.status_code == 422
        with Session(engine) as s:
            assert edr_socle.max_cves_total(s) == 350_000


def test_plafond_cves_total_put_v1_edr_reglages_droits_et_bornes(env_test):
    """GIVEN la vraie route PUT /v1/edr/reglages WHEN valeur valide -> persistee ; hors bornes -> 422 ; sans portee/droit -> refusee."""
    client = env_test["client"]
    engine = env_test["engine"]
    tok_complet = _creer_jeton(engine, ["edr_lecture", "edr_ecriture"], globale=True)
    tok_lecture = _creer_jeton(engine, ["edr_lecture"], globale=True)
    tok_restreint = _creer_jeton(engine, ["edr_lecture", "edr_ecriture"], globale=False)

    # Valeur valide acceptee et persistee
    rep_ok = client.put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok_complet}"},
        json={"max_cves_total": 450_000},
    )
    assert rep_ok.status_code == 200
    assert rep_ok.json()["simulation"] is False
    assert rep_ok.json()["max_cves_total"] == 450_000
    with Session(engine) as s:
        assert edr_socle.max_cves_total(s) == 450_000
    rep_get = client.get(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok_lecture}"},
    )
    assert rep_get.status_code == 200
    assert rep_get.json()["max_cves_total"] == 450_000

    # Valeurs hors bornes refusees en 422, valeur precedente conservee
    for hors_bornes in (9_999, 1_000_001):
        rep_invalide = client.put(
            "/v1/edr/reglages",
            headers={"Authorization": f"Bearer {tok_complet}"},
            json={"max_cves_total": hors_bornes},
        )
        assert rep_invalide.status_code == 422
        with Session(engine) as s:
            assert edr_socle.max_cves_total(s) == 450_000

    # Jeton sans droit edr_ecriture ou sans portee globale : 403, valeur precedente conservee
    for tok_refuse in (tok_lecture, tok_restreint):
        rep_refus = client.put(
            "/v1/edr/reglages",
            headers={"Authorization": f"Bearer {tok_refuse}"},
            json={"max_cves_total": 500_000},
        )
        assert rep_refus.status_code == 403
        with Session(engine) as s:
            assert edr_socle.max_cves_total(s) == 450_000

    # Appel sans jeton : 401, valeur precedente conservee
    rep_anon = client.put("/v1/edr/reglages", json={"max_cves_total": 500_000})
    assert rep_anon.status_code == 401
    with Session(engine) as s:
        assert edr_socle.max_cves_total(s) == 450_000



