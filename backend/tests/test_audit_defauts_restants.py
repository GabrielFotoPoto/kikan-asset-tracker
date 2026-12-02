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

"""Tests de non-regression pour les defauts faibles restants de l'audit de code (F5, F6, F7, F9, F10)."""
import asyncio
import http.server
import io
import ipaddress
import json
import socket
import ssl
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql
from sqlmodel import Session, SQLModel, create_engine, select

from app import docx_convert, mailer, netguard, xlsx_io
from app.charte import CharteError
from app.models import Account, Asset, AssetStatus, Assignment, AssignmentAsset, Role, User


@pytest.fixture
def mods(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import auth, glpi, main as app_main
    from app.routers import assignments as assignments_router
    from app.scope import Scope
    return SimpleNamespace(auth=auth, glpi=glpi, main=app_main, assignments=assignments_router, Scope=Scope)


def _make_xlsx(extra: dict[str, bytes] | None = None) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["code", "nom"])
    ws.append(["ZZ1", "Entite test"])
    buf = io.BytesIO()
    wb.save(buf)
    if not extra:
        return buf.getvalue()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue()), "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        for name, data in extra.items():
            zout.writestr(name, data)
    return out.getvalue()


def _make_docx(extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


# --- F5 : plafond de taille de corps cote backend et limites de decompression XLSX/DOCX ---

def _asgi_post(app, path: str, body: bytes = b"", headers: list[tuple[bytes, bytes]] | None = None,
               chunk_size: int | None = None) -> tuple[int, dict]:
    """Appelle directement l'application ASGI sans passer par nginx."""
    raw_headers = list(headers or [])
    sent: list[dict] = []
    chunks = [body] if not chunk_size else [body[i:i + chunk_size] for i in range(0, len(body), chunk_size)] or [b""]
    idx = 0

    async def receive():
        nonlocal idx
        if idx < len(chunks):
            part = chunks[idx]
            idx += 1
            return {"type": "http.request", "body": part, "more_body": idx < len(chunks)}
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        sent.append(msg)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": raw_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }
    asyncio.run(app(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(payload.decode("utf-8")) if payload else {}


@pytest.mark.parametrize("path,declared_size", [
    ("/import/entites", 7 * 1024 * 1024),
    ("/policies", 12 * 1024 * 1024),
    ("/parametres/pdf/logo", 2 * 1024 * 1024),
    ("/parametres/icone", 2 * 1024 * 1024),
    ("/tickets/1/pieces-jointes", 12 * 1024 * 1024),
    ("/v1/tickets/TK-0001/pieces-jointes", 12 * 1024 * 1024),
    ("/v1/import/entites", 5 * 1024 * 1024),
    ("/v1/chartes", 16 * 1024 * 1024),
    ("/v1/parametres/pdf/logo", 2 * 1024 * 1024),
])
def test_f5_plafond_corps_backend_content_length(mods, path, declared_size):
    status, body = _asgi_post(
        mods.main.app,
        path,
        body=b"",
        headers=[(b"content-length", str(declared_size).encode())],
    )
    assert status == 413
    assert body.get("detail") == "Fichier trop volumineux"


def test_f5_plafond_corps_backend_streaming_sans_content_length(mods):
    status, body = _asgi_post(
        mods.main.app,
        "/parametres/pdf/logo",
        body=b"A" * (1200 * 1024),
        headers=[(b"content-type", b"application/json")],
        chunk_size=64 * 1024,
    )
    assert status == 413
    assert body.get("detail") == "Fichier trop volumineux"


def test_f5_xlsx_plafond_decompresse_et_ratio(monkeypatch):
    # 50 Mo decompresses : sous l'ancien plafond de 150 Mo, mais au-dessus du nouveau plafond par defaut (40 Mo).
    gros = _make_xlsx({"xl/media/pad.bin": b"\x00" * (50 * 1024 * 1024)})
    with pytest.raises(xlsx_io.XlsxError, match="volumineuse"):
        xlsx_io.check_archive(gros)

    # Bombe a fort ratio : 4 Mo de zeros (< 40 Mo total) comprimes en quelques kilo-octets (ratio > 100).
    bombe_ratio = _make_xlsx({"xl/media/ratio.bin": b"\x00" * (4 * 1024 * 1024)})
    with pytest.raises(xlsx_io.XlsxError, match="volumineuse"):
        xlsx_io.check_archive(bombe_ratio)

    # Classeur normal : accepte.
    xlsx_io.check_archive(_make_xlsx())

    # Configurable par variable d'environnement.
    monkeypatch.setenv("KIKAN_MAX_XLSX_DECOMPRESSE_MO", "60")
    monkeypatch.setenv("KIKAN_MAX_ZIP_RATIO", "2000")
    xlsx_io.check_archive(bombe_ratio)


def test_f5_docx_plafond_decompresse_et_ratio(monkeypatch):
    # 60 Mo decompresses : sous l'ancien plafond de 150 Mo, mais au-dessus du nouveau plafond par defaut (50 Mo).
    gros = _make_docx({"word/media/pad.bin": b"\x00" * (60 * 1024 * 1024)})
    with pytest.raises(CharteError, match="volumineuse"):
        docx_convert.check_docx(gros)

    # Bombe a fort ratio : 4 Mo de zeros (< 50 Mo total, ratio > 100).
    bombe_ratio = _make_docx({"word/media/ratio.bin": b"\x00" * (4 * 1024 * 1024)})
    with pytest.raises(CharteError, match="volumineuse"):
        docx_convert.check_docx(bombe_ratio)

    # Document normal : accepte.
    docx_convert.check_docx(_make_docx())

    # Configurable par variable d'environnement.
    monkeypatch.setenv("KIKAN_MAX_DOCX_DECOMPRESSE_MO", "70")
    monkeypatch.setenv("KIKAN_MAX_ZIP_RATIO", "2000")
    docx_convert.check_docx(bombe_ratio)


# --- F6 : limiteur de connexion partage en base et plafond global par compte ---

def test_f6_limiteur_partage_deux_instances_et_plafond_global_compte(mods):
    from app.models import LoginAttempt

    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    lim1 = mods.auth.LoginLimiter(max_per_account=5, max_per_ip=30, max_global_account=20,
                                  window=900, global_window=300, partage=True, portee="login", db_engine=eng)
    lim2 = mods.auth.LoginLimiter(max_per_account=5, max_per_ip=30, max_global_account=20,
                                  window=900, global_window=300, partage=True, portee="login", db_engine=eng)

    t0 = 1_700_000_000.0
    # 1. Partage entre deux instances (3 echecs sur api1 + 2 sur api2 = 5 -> verrouille sur les deux)
    for _ in range(3):
        lim1.fail("10.0.0.1", "alice", now=t0)
    assert lim2.retry_after("10.0.0.1", "alice", now=t0 + 1) == 0
    for _ in range(2):
        lim2.fail("10.0.0.1", "alice", now=t0 + 2)
    assert lim1.retry_after("10.0.0.1", "alice", now=t0 + 3) > 0
    assert lim2.retry_after("10.0.0.1", "alice", now=t0 + 3) > 0

    # 2. Pas de DoS trivial depuis une seule IP : alice peut toujours se connecter depuis une autre IP (5 < 20)
    assert lim1.retry_after("10.0.0.2", "alice", now=t0 + 3) == 0

    # 3. Attaque distribuee sur 4 IP (4 x 5 = 20 echecs) -> plafond global par compte atteint meme pour une 5e IP
    for ip in ("10.0.0.2", "10.0.0.3", "10.0.0.4"):
        for _ in range(5):
            lim2.fail(ip, "alice", now=t0 + 10)
    assert lim1.retry_after("10.0.0.5", "alice", now=t0 + 11) > 0

    # 4. Uniforme pour un compte inexistant (aucune enumeration)
    for idx in range(4):
        for _ in range(5):
            lim1.fail(f"10.1.0.{idx + 1}", "compte_inconnu_zz", now=t0 + 10)
    assert lim2.retry_after("10.1.0.99", "compte_inconnu_zz", now=t0 + 11) > 0

    # 5. Verrouillage temporaire : passe la fenetre globale (300 s), une nouvelle IP est de nouveau autorisee
    assert lim1.retry_after("10.0.0.5", "alice", now=t0 + 320) == 0

    # 6. Aucune donnee personnelle (identifiant ni IP) stockee en clair en base (HMAC-SHA256)
    with Session(eng) as ses:
        lignes = ses.exec(select(LoginAttempt)).all()
        assert lignes
        for ligne in lignes:
            assert "alice" not in ligne.cle
            assert "10.0.0.1" not in ligne.cle
            assert len(ligne.cle) == 64

    # 7. Un succes reinitialise le compteur compte+IP et le compteur global du compte
    lim1.fail("10.2.0.1", "bob", now=t0 + 400)
    lim1.success("10.2.0.1", "bob")
    assert lim2.retry_after("10.2.0.1", "bob", now=t0 + 401) == 0

    # 8. Purge des lignes expirees
    supprimees = mods.auth.purger_tentatives_connexion(
        now=datetime.fromtimestamp(t0 + 2000, tz=timezone.utc).replace(tzinfo=None), db_engine=eng
    )
    assert supprimees > 0
    with Session(eng) as ses:
        assert ses.exec(select(LoginAttempt)).all() == []


# --- F7 : ordre canonique des verrous et recontrole d'etat dans POST /assignments/{id}/sign ---

def _sql_pg(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


class _Res:
    def __init__(self, items):
        self._items = list(items)

    def all(self):
        return list(self._items)

    def first(self):
        return self._items[0] if self._items else None


class _SessionSignSpy:
    def __init__(self, user: User, assignment: Assignment, liens: list[AssignmentAsset], assets: list[Asset]):
        self.user = user
        self.assignment = assignment
        self.liens = liens
        self.assets = assets
        self.verrous: list[tuple[str, bool, bool]] = []  # (table, has_order_by, populate_existing)

    def get(self, model, pk):
        if model is User and pk == self.user.id:
            return self.user
        if model is Assignment and pk == self.assignment.id:
            return self.assignment
        return None

    def exec(self, stmt):
        sql = _sql_pg(stmt)
        if "FOR UPDATE" in sql:
            pop = bool(getattr(stmt, "_execution_options", {}).get("populate_existing"))
            table = "autre"
            for nom in ("users", "assets", "assignment_assets", "assignments"):
                if f"FROM {nom}" in sql:
                    table = nom
                    break
            self.verrous.append((table, "ORDER BY" in sql, pop))
        if "FROM users" in sql:
            return _Res([self.user])
        if "FROM assignments" in sql:
            return _Res([self.assignment])
        if "FROM assignment_assets" in sql:
            if "SELECT assignment_assets.asset_id" in sql:
                return _Res([l.asset_id for l in self.liens])
            return _Res(self.liens)
        if "FROM assets" in sql:
            return _Res(self.assets)
        if "FROM signatures" in sql:
            return _Res([])
        return _Res([])


def test_f7_signature_verrouille_ordre_canonique_et_refuse_restitue(mods, monkeypatch):
    maintenant = datetime.now(timezone.utc).replace(tzinfo=None)
    user = User(id=7, nom="Durand", prenom="Lea", matricule="ZZF7-1", entite_id=None)
    asg = Assignment(id=42, user_id=7, statut="restitue")
    a1 = Asset(id=10, type="PC", marque="Test", modele="M1", numero_serie="S1", statut=AssetStatus.rendu)
    a2 = Asset(id=20, type="PC", marque="Test", modele="M2", numero_serie="S2", statut=AssetStatus.rendu)
    liens = [
        AssignmentAsset(assignment_id=42, asset_id=10, date_retour=maintenant),
        AssignmentAsset(assignment_id=42, asset_id=20, date_retour=maintenant),
    ]
    spy = _SessionSignSpy(user, asg, liens, [a1, a2])
    monkeypatch.setattr(mods.assignments, "visible_assignment", lambda s, sc, aid: asg)

    req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    acc = Account(id=1, username="admin", role=Role.informatique, hashed_password="x", portee_globale=True)
    data = mods.assignments.SignRequest(consent=True, signature_image=None)

    with pytest.raises(HTTPException) as exc:
        mods.assignments.sign_assignment(42, data, req, session=spy, account=acc, scope=mods.Scope(globale=True))
    assert exc.value.status_code == 409

    tables = [t for t, _, _ in spy.verrous]
    assert tables == ["users", "assets", "assignment_assets", "assignments"], spy.verrous
    # Tous les verrous doivent relire l'etat courant en base (populate_existing=True).
    assert all(pop for _, _, pop in spy.verrous), spy.verrous
    # Les actifs et lignes d'affectation sont tries par identifiant.
    assert spy.verrous[1][1] is True  # assets ORDER BY
    assert spy.verrous[2][1] is True  # assignment_assets ORDER BY


def test_f7_signature_refusee_si_un_actif_deja_rendu_meme_si_affectation_en_cours(mods, monkeypatch):
    maintenant = datetime.now(timezone.utc).replace(tzinfo=None)
    user = User(id=8, nom="Martin", prenom="Paul", matricule="ZZF7-2", entite_id=None)
    asg = Assignment(id=43, user_id=8, statut="en_cours")
    a1 = Asset(id=11, type="PC", marque="Test", modele="M1", numero_serie="S11", statut=AssetStatus.affecte)
    a2 = Asset(id=21, type="PC", marque="Test", modele="M2", numero_serie="S21", statut=AssetStatus.rendu)
    liens = [
        AssignmentAsset(assignment_id=43, asset_id=11, date_retour=None),
        AssignmentAsset(assignment_id=43, asset_id=21, date_retour=maintenant),
    ]
    spy = _SessionSignSpy(user, asg, liens, [a1, a2])
    monkeypatch.setattr(mods.assignments, "visible_assignment", lambda s, sc, aid: asg)

    req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    acc = Account(id=1, username="admin", role=Role.informatique, hashed_password="x", portee_globale=True)
    data = mods.assignments.SignRequest(consent=True, signature_image=None)

    with pytest.raises(HTTPException) as exc:
        mods.assignments.sign_assignment(43, data, req, session=spy, account=acc, scope=mods.Scope(globale=True))
    assert exc.value.status_code == 409


# --- F9 : GLPI et SMTP - option reseau prive et epinglage DNS ---

def test_f9_option_reseau_prive(monkeypatch):
    # Par defaut : autoriser (ne casse pas les installations existantes)
    monkeypatch.delenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", raising=False)
    assert netguard.reseau_prive_autorise() is True
    assert netguard.probleme_hote("127.0.0.1") is None
    assert netguard.probleme_hote("10.0.0.5") is None

    # Mode refuser : bouclage, privees, CGNAT, lien-local et metadonnees cloud rejetees
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "refuser")
    assert netguard.reseau_prive_autorise() is False
    for ip_str in ("127.0.0.1", "::1", "10.0.0.5", "172.16.0.1", "192.168.1.10",
                   "100.64.0.1", "fc00::1", "fd12:3456::1", "169.254.169.254",
                   "::ffff:127.0.0.1", "::ffff:10.0.0.5"):
        assert netguard.adresse_interdite(ipaddress.ip_address(ip_str)) is True, ip_str
        assert netguard.probleme_hote(ip_str) is not None, ip_str

    # Adresse publique autorisee en mode refuser
    assert netguard.adresse_interdite(ipaddress.ip_address("93.184.216.34")) is False
    assert netguard.probleme_hote("93.184.216.34") is None

    # Resolution de nom vers reseau prive rejetee en mode refuser
    monkeypatch.setattr(netguard.socket, "getaddrinfo",
                        lambda h, p, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.20", p or 0))])
    assert netguard.probleme_hote("interne.exemple.test") is not None

    # Valeur invalide -> refus par defaut (sur)
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "valeur_inconnue")
    assert netguard.reseau_prive_autorise() is False


def test_f9_epinglage_dns_glpi_une_seule_resolution(mods, monkeypatch):
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "refuser")
    monkeypatch.setenv("KIKAN_GLPI_USER_TOKEN", "tok-test")
    monkeypatch.delenv("KIKAN_GLPI_PROXY", raising=False)

    appels_dns = []

    def faux_getaddrinfo(hote, port, *args, **kwargs):
        appels_dns.append((hote, port))
        if len(appels_dns) == 1:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]
        # Une seconde resolution renverrait les metadonnees cloud (DNS rebinding) !
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port or 443))]

    connectes = []
    sni_vus = []

    class _FakeSock:
        def __init__(self, *args, **kwargs):
            self._buf = io.BytesIO(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 23\r\n\r\n"
                b'{"session_token":"ok1"}'
            )

        def settimeout(self, t):
            pass

        def connect(self, addr):
            connectes.append(addr)

        def sendall(self, data):
            pass

        def makefile(self, mode, *args, **kwargs):
            return self._buf

        def close(self):
            pass

    def faux_wrap(self, sock, server_hostname=None, **kwargs):
        sni_vus.append(server_hostname)
        return sock

    monkeypatch.setattr(netguard.socket, "getaddrinfo", faux_getaddrinfo)
    monkeypatch.setattr(netguard.socket, "socket", _FakeSock)
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", faux_wrap)

    cfg = mods.glpi.GlpiConfig(
        actif=True, url="https://glpi.exemple.test", verifier_cert=True,
        types_computer=[], types_phone=[], entites={}, entite_kikan=None,
        entite_glpi=0, champs="nom", profil="",
    )
    client = mods.glpi.GlpiClient(cfg)
    status, body = client._call("GET", "/initSession", auth="user_token tok-test")
    assert status == 200 and body == {"session_token": "ok1"}
    # Une seule resolution DNS, connexion directe sur l'IP epinglee, SNI preserve sur le nom d'hote.
    assert len(appels_dns) == 1
    assert connectes == [("93.184.216.34", 443)]
    assert sni_vus == ["glpi.exemple.test"]


def test_f9_epinglage_dns_smtp_une_seule_resolution(monkeypatch):
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "refuser")
    appels_dns = []

    def faux_getaddrinfo(hote, port, *args, **kwargs):
        appels_dns.append((hote, port))
        if len(appels_dns) == 1:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 465))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port or 465))]

    connectes = []
    sni_vus = []

    class _FakeSmtpSock:
        def __init__(self, *args, **kwargs):
            self._lines = iter([
                b"220 smtp.exemple.test ESMTP\r\n",
                b"250-smtp.exemple.test\r\n",
                b"250 OK\r\n",
                b"250 OK\r\n",
                b"250 OK\r\n",
                b"354 End data\r\n",
                b"250 Queued\r\n",
                b"221 Bye\r\n",
            ])

        def settimeout(self, t):
            pass

        def connect(self, addr):
            connectes.append(addr)

        def sendall(self, data):
            pass

        def makefile(self, mode, *args, **kwargs):
            parent = self

            class _F:
                def readline(self, *a):
                    return next(parent._lines, b"")

                def close(self):
                    pass

            return _F()

        def close(self):
            pass

    def faux_wrap(self, sock, server_hostname=None, **kwargs):
        sni_vus.append(server_hostname)
        return sock

    monkeypatch.setattr(netguard.socket, "getaddrinfo", faux_getaddrinfo)
    monkeypatch.setattr(netguard.socket, "socket", _FakeSmtpSock)
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", faux_wrap)

    cfg = SimpleNamespace(
        pret=True, actif=True, hote="smtp.exemple.test", port=465, securite="ssl",
        utilisateur="", expediteur="kikan@exemple.test", verifier_cert=True,
    )
    mailer.send(cfg, ["dest@exemple.test"], "Objet", "Corps")
    assert len(appels_dns) == 1
    assert connectes == [("93.184.216.34", 465)]
    assert sni_vus == ["smtp.exemple.test"]


# --- F10 : CORS vide par defaut en production + CONVERTER_URL sans redirections ---

def test_f10_cors_vide_en_production_par_defaut(mods):
    assert mods.main.origines_cors(None, is_prod=True) == []
    assert mods.main.origines_cors("", is_prod=True) == []
    assert mods.main.origines_cors("   ", is_prod=True) == []
    assert mods.main.origines_cors("*", is_prod=True) == []
    assert mods.main.origines_cors("https://kikan.exemple.org", is_prod=True) == ["https://kikan.exemple.org"]
    assert mods.main.origines_cors(None, is_prod=False) == ["http://localhost:3000", "https://localhost:3443"]

    compose = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    if compose.is_file():
        texte = compose.read_text(encoding="utf-8")
        assert "KIKAN_CORS_ORIGINS: ${KIKAN_CORS_ORIGINS:-http://localhost:3000" not in texte


def test_f10_converter_ne_suit_pas_redirections(monkeypatch):
    cible_suivie = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0"))
            if ln:
                self.rfile.read(ln)
            if self.path == "/convert":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/secret")
                self.end_headers()
            else:
                cible_suivie.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"%PDF-1.4\nfake")

        def do_GET(self):
            cible_suivie.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"%PDF-1.4\nfake")

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        monkeypatch.setattr(docx_convert, "CONVERTER_URL", f"http://127.0.0.1:{srv.server_port}")
        with pytest.raises(CharteError):
            docx_convert.docx_to_pdf(_make_docx())
        assert cible_suivie == [], f"redirection suivie vers {cible_suivie}"
    finally:
        srv.shutdown()
        srv.server_close()
