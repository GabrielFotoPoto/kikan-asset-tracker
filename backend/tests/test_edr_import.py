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
"""Essais unitaires du lot E2a : import CSV EDR, reglages, droits, fichiers hostiles, 409/503 et /v1.

Couvre E2-01 a E2-04, fichiers hostiles, cycle de vie (disparition/retour/reduction brutale),
empreinte 409, journal occupe 503, verrouillage verrouiller_edr_machines et routes /v1.
SQLite memoire, donnees fictives ZZ-TEST-*, aucun appel reseau. ASCII strict.
"""
import asyncio
import base64
from datetime import date, timedelta
import json as json_mod
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import FastAPI  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import anti_flood as anti_flood_mod, apitoken, audit as audit_mod, edr_import, edr_socle  # noqa: E402
from app.codes_erreurs import code_pour_message  # noqa: E402
from app.auth import get_current_account  # noqa: E402
from app.db import get_session  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    ApiToken,
    AuditLog,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    utcnow,
)
from app.routers import api_v1, edr as edr_router  # noqa: E402


CSV_5_MACHINES_8_CVES = (
    "id_edr;nom_hote;numero_serie;uuid_materiel;os_nom;cves;logiciels;ip;last_user;alertes\n"
    "ZZ-TEST-EDR-01;ZZ-TEST-PC-01.exemple.test;ZZ-TEST-SN-01;11111111-1111-1111-1111-111111111111;"
    "Linux Demo 12;CVE-2026-90001,CVE-2026-90002;Navigateur Demo|12.0|Editeur Demo;192.0.2.10;zz.user1;alerte-1\n"
    "ZZ-TEST-EDR-02;ZZ-TEST-PC-02;ZZ-TEST-SN-02;22222222-2222-2222-2222-222222222222;"
    "Linux Demo 12;CVE-2026-90002,CVE-2026-90003;Suite Bureau|3.1|Editeur Demo;192.0.2.11;zz.user2;alerte-2\n"
    "ZZ-TEST-EDR-03;ZZ-TEST-PC-03;ZZ-TEST-SN-03;;Linux Demo 12;CVE-2026-90004,CVE-2026-90005;;192.0.2.12;zz.user3;\n"
    "ZZ-TEST-EDR-04;ZZ-TEST-PC-04;ZZ-TEST-SN-04;;Linux Demo 12;CVE-2026-90006,CVE-2026-90007;;192.0.2.13;zz.user4;\n"
    "ZZ-TEST-EDR-05;ZZ-TEST-PC-05;ZZ-TEST-SN-05;;Linux Demo 12;;Outil Demo|1.0|;192.0.2.14;zz.user5;\n"
).encode("utf-8")


class _ClientASGI:
    """Client HTTP minimal appelant l'application ASGI directement (sans httpx ni TestClient)."""

    def __init__(self, app):
        self.app = app

    def request(self, methode, chemin, *, json=None, files=None, data=None, headers=None):
        if "?" in chemin:
            path_part, qs = chemin.split("?", 1)
        else:
            path_part, qs = chemin, ""
        hdrs = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()]
        corps = b""
        if json is not None:
            corps = json_mod.dumps(json).encode("utf-8")
            hdrs.append((b"content-type", b"application/json"))
        elif files is not None or data is not None:
            boundary = "----kikan-test-boundary-7f3a"
            morceaux = []
            for k, v in (data or {}).items():
                morceaux.append(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
                )
            for k, (nom_fichier, contenu, ctype) in (files or {}).items():
                morceaux.append(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{nom_fichier}"\r\n'
                    f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
                    + contenu
                    + b"\r\n"
                )
            morceaux.append(f"--{boundary}--\r\n".encode("utf-8"))
            corps = b"".join(morceaux)
            hdrs.append((b"content-type", f"multipart/form-data; boundary={boundary}".encode("ascii")))
        if corps:
            hdrs.append((b"content-length", str(len(corps)).encode("ascii")))

        envoyes = []
        livre = False

        async def receive():
            nonlocal livre
            if livre:
                return {"type": "http.disconnect"}
            livre = True
            return {"type": "http.request", "body": corps, "more_body": False}

        async def send(message):
            envoyes.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": methode.upper(),
            "scheme": "http",
            "path": path_part,
            "raw_path": path_part.encode("ascii"),
            "query_string": qs.encode("ascii"),
            "headers": hdrs,
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }
        asyncio.run(self.app(scope, receive, send))
        statut = next(m["status"] for m in envoyes if m["type"] == "http.response.start")
        brut = b"".join(m.get("body", b"") for m in envoyes if m["type"] == "http.response.body")
        return SimpleNamespace(
            status_code=statut,
            text=brut.decode("utf-8", errors="replace"),
            json=lambda: json_mod.loads(brut),
        )

    def get(self, chemin, **kwargs):
        return self.request("GET", chemin, **kwargs)

    def post(self, chemin, **kwargs):
        return self.request("POST", chemin, **kwargs)

    def put(self, chemin, **kwargs):
        return self.request("PUT", chemin, **kwargs)

    def delete(self, chemin, **kwargs):
        return self.request("DELETE", chemin, **kwargs)


@pytest.fixture()
def env_test(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    monkeypatch.setattr(audit_mod, "engine_annexe", moteur)
    monkeypatch.setattr(anti_flood_mod, "engine_annexe", moteur)

    compte_courant = {"compte": Account(id=1, username="zz-test-it", role="informatique", active=True)}

    app_test = FastAPI()
    app_test.include_router(edr_router.router)
    app_test.include_router(api_v1.router)

    def _session_override():
        with Session(moteur) as s:
            yield s

    def _account_override():
        return compte_courant["compte"]

    app_test.dependency_overrides[get_session] = _session_override
    app_test.dependency_overrides[get_current_account] = _account_override

    client = _ClientASGI(app_test)
    return {
        "engine": moteur,
        "client": client,
        "app": app_test,
        "compte_courant": compte_courant,
    }


def _creer_jeton(engine, droits: list[str], *, globale: bool = True, assistant: bool = False) -> str:
    brut = apitoken.new_token()
    with Session(engine) as s:
        s.add(
            ApiToken(
                nom=f"zz-test-tok-{secrets.token_hex(4)}",
                source="zz-test",
                token_hash=apitoken.digest(brut),
                prefixe=brut[:12],
                droits=",".join(droits),
                portee_globale=globale,
                confirmation_requise=assistant,
                active=True,
                expire_le=date.today() + timedelta(days=7),
            )
        )
        s.commit()
    return brut


def _multipart_csv(contenu: bytes, nom: str = "zz-test-export.csv", **champs):
    data = {k: str(v) for k, v in champs.items() if v is not None}
    files = {"file": (nom, contenu, "text/csv")}
    return files, data


# --- E2-01 : apercu sans ecriture ---

def test_e2_01_apercu_valide_sans_ecriture(env_test):
    client = env_test["client"]
    files, data = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-01")
    r = client.post("/edr/import/apercu", files=files, data=data)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["simulation"] is True
    assert len(body["empreinte"]) == 64
    assert body["compte"]["lues"] == 5
    assert body["compte"]["nouvelles"] == 5
    assert body["compte"]["cves"] == 8
    assert body["compte"]["logiciels"] == 3
    assert body["compte"]["cves_ignorees"] == 0

    with Session(env_test["engine"]) as s:
        assert s.exec(select(EdrSource)).all() == []
        assert s.exec(select(EdrMachine)).all() == []
        assert s.exec(select(EdrMachineCve)).all() == []
        assert s.exec(select(EdrMachineLogiciel)).all() == []


# --- E2-02 : validation avec empreinte, colonnes interdites ignorees, audit nombres seuls ---

def test_e2_02_validation_cliche_et_audit_minimal(env_test):
    client = env_test["client"]
    files, data = _multipart_csv(CSV_5_MACHINES_8_CVES, nom="ZZ-TEST-FICHIER-SECRET.csv", source_nom="ZZ-TEST-SRC-01")
    ap = client.post("/edr/import/apercu", files=files, data=data)
    assert ap.status_code == 200
    empreinte = ap.json()["empreinte"]

    files2, data2 = _multipart_csv(
        CSV_5_MACHINES_8_CVES,
        nom="ZZ-TEST-FICHIER-SECRET.csv",
        source_nom="ZZ-TEST-SRC-01",
        attendu=empreinte,
    )
    res = client.post("/edr/import", files=files2, data=data2)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["simulation"] is False
    assert body["source"]["id"] >= 1
    assert body["compte"]["nouvelles"] == 5
    assert body["compte"]["cves"] == 8

    with Session(env_test["engine"]) as s:
        machines = s.exec(select(EdrMachine)).all()
        cves = s.exec(select(EdrMachineCve)).all()
        logiciels = s.exec(select(EdrMachineLogiciel)).all()
        assert len(machines) == 5
        assert len(cves) == 8
        assert len(logiciels) == 3

        traces = s.exec(select(AuditLog).where(AuditLog.action == "edr_import")).all()
        assert len(traces) == 1
        detail = traces[0].detail or ""
        assert "5" in detail
        assert "8" in detail
        for interdit in (
            "ZZ-TEST-PC-01",
            "ZZ-TEST-EDR-01",
            "CVE-2026-90001",
            "ZZ-TEST-FICHIER-SECRET.csv",
            "192.0.2.10",
            "zz.user1",
            "alerte-1",
        ):
            assert interdit not in detail
            assert interdit not in (traces[0].target or "")


# --- E2-03 : droits serveur (RH, lecture, demandeur -> 404 neutre) ---

@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_e2_03_roles_non_informatique_404_neutre(env_test, role):
    client = env_test["client"]
    env_test["compte_courant"]["compte"] = Account(id=2, username=f"zz-test-{role}", role=role, active=True)

    appels = [
        ("GET", "/edr/reglages", {}),
        ("PUT", "/edr/reglages", {"json": {"actif": True}}),
        ("GET", "/edr/sources", {}),
        ("DELETE", "/edr/sources/1", {}),
    ]
    for methode, chemin, kwargs in appels:
        r = client.request(methode, chemin, **kwargs)
        assert r.status_code == 404, f"{role} {methode} {chemin} -> {r.status_code}"
        assert r.json() == {"detail": "Not Found"}

    files, data = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-404")
    for chemin in ("/edr/import/apercu", "/edr/import"):
        r = client.post(chemin, files=files, data=data)
        assert r.status_code == 404
        assert r.json() == {"detail": "Not Found"}


# --- E2-04 & fichiers hostiles ---

def test_e2_04_fichiers_hostiles_422_et_cliche_intact(env_test, monkeypatch):
    client = env_test["client"]
    # Charger un premier cliche valide pour verifier qu'il reste intact.
    files, data = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-INTACT")
    ap = client.post("/edr/import/apercu", files=files, data=data).json()
    src_id = client.post(
        "/edr/import",
        files=_multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-INTACT", attendu=ap["empreinte"])[0],
        data=_multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-INTACT", attendu=ap["empreinte"])[1],
    ).json()["source"]["id"]

    # 1. Vide (0 octet)
    f, d = _multipart_csv(b"", source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 2. Sans colonne obligatoire
    f, d = _multipart_csv(b"nom_hote;os_nom\nZZ-TEST-PC-01;Linux\n", source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 3. Caractere nul
    f, d = _multipart_csv(b"id_edr;nom_hote\nZZ-TEST-1;ZZ\x00PC\n", source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 4. Encodage invalide (BOM UTF-8 suivi d'octets invalides)
    f, d = _multipart_csv(b"\xef\xbb\xbfid_edr;nom_hote\nZZ-1;\xff\xfe\n", source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 5. Cellules commencant par =, +, -, @
    for prefixe in ("=CMD|'/C calc'!A0", "+2+2", "-2+3", "@SUM(1+1)"):
        contenu = f"id_edr;nom_hote\nZZ-TEST-1;{prefixe}\n".encode("utf-8")
        f, d = _multipart_csv(contenu, source_id=src_id)
        r = client.post("/edr/import/apercu", files=f, data=d)
        assert r.status_code == 422, f"prefixe {prefixe!r} -> {r.status_code}"

    # 6. id_edr repete avec champs machine differents -> 422
    dup = b"id_edr;nom_hote\nZZ-DUP-1;ZZ-PC-1\nZZ-DUP-1;ZZ-PC-2\n"
    f, d = _multipart_csv(dup, source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 7. Trop de colonnes
    entete_large = ";".join(["id_edr", "nom_hote"] + [f"c{i}" for i in range(110)])
    f, d = _multipart_csv(f"{entete_large}\nZZ-1;ZZ-PC\n".encode("utf-8"), source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 8. Cellule trop longue
    cellule_longue = "A" * (edr_import.MAX_CARACTERES_CELLULE + 5)
    f, d = _multipart_csv(f"id_edr;nom_hote\nZZ-1;{cellule_longue}\n".encode("utf-8"), source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 9. Trop de lignes (plafond abaisse pour le test)
    with monkeypatch.context() as mp:
        mp.setattr(edr_import, "MAX_LIGNES", 3)
        f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_id=src_id)
        assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # 10. Fichier trop volumineux (plafond abaisse)
    with monkeypatch.context() as mp:
        mp.setattr(edr_import, "MAX_OCTETS_ECRAN", 50)
        f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_id=src_id)
        assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422

    # Ancien cliche strictement intact
    with Session(env_test["engine"]) as s:
        assert len(s.exec(select(EdrMachine).where(EdrMachine.source_id == src_id)).all()) == 5
        assert len(s.exec(select(EdrMachineCve)).all()) == 8


def test_cve_mal_formee_ignoree_et_comptee(env_test):
    client = env_test["client"]
    contenu = (
        "id_edr;nom_hote;cves\n"
        "ZZ-TEST-EDR-10;ZZ-TEST-PC-10;CVE-2026-90010,PAS-UNE-CVE,CVE-20-1,cve-2026-90011\n"
    ).encode("utf-8")
    f, d = _multipart_csv(contenu, source_nom="ZZ-TEST-SRC-CVE")
    ap = client.post("/edr/import/apercu", files=f, data=d)
    assert ap.status_code == 200
    body = ap.json()
    assert body["compte"]["cves"] == 2
    assert body["compte"]["cves_ignorees"] == 2


# --- Cycle de vie : disparition, retour, fichier vide ou tres reduit ---

def test_cycle_de_vie_disparition_retour_et_alerte_reduction(env_test):
    client = env_test["client"]
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-VIE")
    ap1 = client.post("/edr/import/apercu", files=f, data=d).json()
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-VIE", attendu=ap1["empreinte"])
    src_id = client.post("/edr/import", files=f, data=d).json()["source"]["id"]

    # Retirer 1 machine (ZZ-TEST-EDR-05) sur 5 : pas de chute brutale
    csv_4 = (
        "id_edr;nom_hote;cves\n"
        "ZZ-TEST-EDR-01;ZZ-TEST-PC-01;CVE-2026-90001\n"
        "ZZ-TEST-EDR-02;ZZ-TEST-PC-02;\n"
        "ZZ-TEST-EDR-03;ZZ-TEST-PC-03;\n"
        "ZZ-TEST-EDR-04;ZZ-TEST-PC-04;\n"
    ).encode("utf-8")
    f, d = _multipart_csv(csv_4, source_id=src_id)
    ap2 = client.post("/edr/import/apercu", files=f, data=d).json()
    assert ap2["compte"]["disparues"] == 1
    assert ap2["confirmation_requise"] is False

    f, d = _multipart_csv(csv_4, source_id=src_id, attendu=ap2["empreinte"])
    assert client.post("/edr/import", files=f, data=d).status_code == 200

    with Session(env_test["engine"]) as s:
        m5 = s.exec(select(EdrMachine).where(EdrMachine.id_edr == "ZZ-TEST-EDR-05")).one()
        assert m5.disparue_le is not None

    # La machine revient : disparue_le retiree
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_id=src_id)
    ap3 = client.post("/edr/import/apercu", files=f, data=d).json()
    assert ap3["compte"]["reapparues"] == 1
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_id=src_id, attendu=ap3["empreinte"])
    assert client.post("/edr/import", files=f, data=d).status_code == 200
    with Session(env_test["engine"]) as s:
        m5 = s.exec(select(EdrMachine).where(EdrMachine.id_edr == "ZZ-TEST-EDR-05")).one()
        assert m5.disparue_le is None

    # Fichier vide (en-tete seul) par rapport au cliche de 5 machines : apercu le signale et bloque sans confirmation
    csv_vide = b"id_edr;nom_hote\n"
    f, d = _multipart_csv(csv_vide, source_id=src_id)
    ap4 = client.post("/edr/import/apercu", files=f, data=d)
    assert ap4.status_code == 200
    b4 = ap4.json()
    assert b4["confirmation_requise"] is True
    assert b4["alerte_reduction"] == {"code": "fichier_vide", "disparues": 5, "actives": 5, "parties_vides": []}
    assert b4["compte"]["disparues"] == 5

    f, d = _multipart_csv(csv_vide, source_id=src_id, attendu=b4["empreinte"])
    assert client.post("/edr/import", files=f, data=d).status_code == 409

    # Avec confirmer_disparitions=true : passe
    f, d = _multipart_csv(csv_vide, source_id=src_id, attendu=b4["empreinte"], confirmer_disparitions="true")
    assert client.post("/edr/import", files=f, data=d).status_code == 200
    with Session(env_test["engine"]) as s:
        toutes = s.exec(select(EdrMachine).where(EdrMachine.source_id == src_id)).all()
        assert len(toutes) == 5
        assert all(m.disparue_le is not None for m in toutes)


# --- 409 empreinte perimee ---

def test_409_empreinte_differente_rien_ecrit(env_test):
    client = env_test["client"]
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-409")
    ap = client.post("/edr/import/apercu", files=f, data=d).json()

    # Envoyer un fichier modifie avec l'ancienne empreinte -> 409
    csv_modifie = CSV_5_MACHINES_8_CVES + b"ZZ-TEST-EDR-06;ZZ-TEST-PC-06;;;;;;;\n"
    f, d = _multipart_csv(csv_modifie, source_nom="ZZ-TEST-SRC-409", attendu=ap["empreinte"])
    r = client.post("/edr/import", files=f, data=d)
    assert r.status_code == 409

    with Session(env_test["engine"]) as s:
        assert s.exec(select(EdrSource)).all() == []
        assert s.exec(select(EdrMachine)).all() == []


# --- 503 journal occupe (fail-closed) ---

def test_503_journal_occupe_annule_import_et_reglages(env_test, monkeypatch):
    client = env_test["client"]
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-503")
    ap = client.post("/edr/import/apercu", files=f, data=d).json()

    def _refus(*args, **kwargs):
        raise audit_mod.JournalOccupe()

    monkeypatch.setattr(edr_import, "audit_scelle", _refus)
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-503", attendu=ap["empreinte"])
    r = client.post("/edr/import", files=f, data=d)
    assert r.status_code == 503

    with Session(env_test["engine"]) as s:
        assert s.exec(select(EdrSource)).all() == []
        assert s.exec(select(EdrMachine)).all() == []

    monkeypatch.setattr(edr_router, "audit_scelle", _refus)
    r2 = client.put("/edr/reglages", json={"actif": True, "conservation_jours": 45})
    assert r2.status_code == 503

    with Session(env_test["engine"]) as s:
        assert edr_socle.source_active(s) is False
        assert edr_socle.conservation_jours(s) == 30


# --- Reglages et suppression de source ---

def test_reglages_lecture_ecriture_bornes_et_suppression_source(env_test):
    client = env_test["client"]
    r_get = client.get("/edr/reglages")
    assert r_get.status_code == 200
    assert r_get.json()["actif"] is False
    assert r_get.json()["seuil_obsolescence_jours"] == 7

    r_bad = client.put("/edr/reglages", json={"conservation_jours": 999})
    assert r_bad.status_code == 422

    r_ok = client.put("/edr/reglages", json={"actif": True, "seuil_alerte_heures": 24, "conservation_jours": 60})
    assert r_ok.status_code == 200
    assert r_ok.json()["actif"] is True
    assert r_ok.json()["seuil_alerte_heures"] == 24
    assert r_ok.json()["conservation_jours"] == 60

    # Import puis liste puis suppression de source
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-DEL")
    ap = client.post("/edr/import/apercu", files=f, data=d).json()
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-DEL", attendu=ap["empreinte"])
    src_id = client.post("/edr/import", files=f, data=d).json()["source"]["id"]

    sources = client.get("/edr/sources").json()
    assert len(sources) == 1
    assert sources[0]["nb_machines"] == 5
    assert sources[0]["nb_cves"] == 8

    r_del = client.delete(f"/edr/sources/{src_id}")
    assert r_del.status_code == 204
    assert client.delete(f"/edr/sources/{src_id}").status_code == 404

    with Session(env_test["engine"]) as s:
        assert s.exec(select(EdrSource)).all() == []
        assert s.exec(select(EdrMachine)).all() == []
        assert s.exec(select(EdrMachineCve)).all() == []
        assert s.exec(select(EdrMachineLogiciel)).all() == []
        traces = s.exec(select(AuditLog).where(AuditLog.action == "edr_source_suppression")).all()
        assert len(traces) == 1
        assert "5" in (traces[0].detail or "")


# --- Verrouillage obligatoire via verrouiller_edr_machines ---

def test_verrouiller_edr_machines_appele_sur_import_et_suppression(env_test, monkeypatch):
    client = env_test["client"]
    appels = []
    original = edr_import.verrouiller_edr_machines

    def _espion(*args, **kwargs):
        appels.append("verrouiller")
        return original(*args, **kwargs)

    monkeypatch.setattr(edr_import, "verrouiller_edr_machines", _espion)

    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-LOCK")
    ap = client.post("/edr/import/apercu", files=f, data=d).json()
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SRC-LOCK", attendu=ap["empreinte"])
    src_id = client.post("/edr/import", files=f, data=d).json()["source"]["id"]
    assert len(appels) >= 1

    appels.clear()
    assert client.delete(f"/edr/sources/{src_id}").status_code == 204
    assert len(appels) >= 1


# --- Equivalents /v1 ---

def test_v1_droits_et_flux_complet(env_test):
    client = env_test["client"]
    eng = env_test["engine"]

    tok_aucun = _creer_jeton(eng, ["assets_lecture"])
    tok_lect = _creer_jeton(eng, ["edr_lecture"])
    tok_ecrit_seul = _creer_jeton(eng, ["edr_ecriture"])
    tok_complet = _creer_jeton(eng, ["edr_lecture", "edr_ecriture"])
    tok_restreint = _creer_jeton(eng, ["edr_lecture", "edr_ecriture"], globale=False)

    # 403 sans droit ou portee restreinte
    assert client.get("/v1/edr/reglages", headers={"Authorization": f"Bearer {tok_aucun}"}).status_code == 403
    assert client.get("/v1/edr/reglages", headers={"Authorization": f"Bearer {tok_restreint}"}).status_code == 403
    assert client.put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok_lect}"},
        json={"actif": True},
    ).status_code == 403

    # Lecture reglages + dry_run + ecriture
    assert client.get("/v1/edr/reglages", headers={"Authorization": f"Bearer {tok_lect}"}).status_code == 200
    r_dry = client.put(
        "/v1/edr/reglages?dry_run=true",
        headers={"Authorization": f"Bearer {tok_complet}"},
        json={"actif": True, "conservation_jours": 45},
    )
    assert r_dry.status_code == 200
    assert r_dry.json()["simulation"] is True
    assert client.get("/v1/edr/reglages", headers={"Authorization": f"Bearer {tok_lect}"}).json()["actif"] is False

    r_put = client.put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok_complet}"},
        json={"actif": True, "conservation_jours": 45},
    )
    assert r_put.status_code == 200
    assert r_put.json()["simulation"] is False
    assert r_put.json()["conservation_jours"] == 45

    # Import /v1 : exige edr_ecriture ET edr_lecture
    b64 = base64.b64encode(CSV_5_MACHINES_8_CVES).decode("ascii")
    assert client.post(
        "/v1/edr/import/apercu",
        headers={"Authorization": f"Bearer {tok_ecrit_seul}"},
        json={"fichier": b64, "source_nom": "ZZ-TEST-V1"},
    ).status_code == 403

    # Base64 invalide -> 422
    assert client.post(
        "/v1/edr/import/apercu",
        headers={"Authorization": f"Bearer {tok_complet}"},
        json={"fichier": "!!!non-base64!!!", "source_nom": "ZZ-TEST-V1"},
    ).status_code == 422

    # Apercu puis import /v1
    ap = client.post(
        "/v1/edr/import/apercu",
        headers={"Authorization": f"Bearer {tok_complet}"},
        json={"fichier": b64, "source_nom": "ZZ-TEST-V1"},
    )
    assert ap.status_code == 200
    empreinte = ap.json()["empreinte"]

    imp = client.post(
        "/v1/edr/import",
        headers={"Authorization": f"Bearer {tok_complet}"},
        json={"fichier": b64, "source_nom": "ZZ-TEST-V1", "attendu": empreinte},
    )
    assert imp.status_code == 200
    src_id = imp.json()["source"]["id"]

    # Liste sources + suppression retiree de /v1 (ecran seulement)
    r_src = client.get("/v1/edr/sources", headers={"Authorization": f"Bearer {tok_lect}"})
    assert r_src.status_code == 200
    assert len(r_src.json()) == 1

    r_del = client.delete(f"/v1/edr/sources/{src_id}", headers={"Authorization": f"Bearer {tok_complet}"})
    assert r_del.status_code in (404, 405)


# --- Corrections de revue (points 1 a 15) ---

def test_01_date_limite_overflow_422(env_test):
    client = env_test["client"]
    for dt_str in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"):
        csv_data = f"id_edr;nom_hote;derniere_vue_le\nZZ-TEST-1;ZZ-PC-1;{dt_str}\n".encode("utf-8")
        f, d = _multipart_csv(csv_data, source_nom="ZZ-TEST-OVF")
        r = client.post("/edr/import/apercu", files=f, data=d)
        assert r.status_code == 422
        assert "ligne 2" in r.json()["detail"]
        assert dt_str not in r.json()["detail"]


def test_02_dates_illisibles_futur_fr_et_sans_date(env_test):
    client = env_test["client"]
    # Date illisible -> 422 avec ligne, sans recopier la cellule
    f, d = _multipart_csv(
        b"id_edr;nom_hote;derniere_vue_le\nZZ-TEST-1;ZZ-PC-1;VALEUR-SECRETE-99\n",
        source_nom="ZZ-TEST-DT",
    )
    r = client.post("/edr/import/apercu", files=f, data=d)
    assert r.status_code == 422
    assert "ligne 2" in r.json()["detail"]
    assert "VALEUR-SECRETE-99" not in r.json()["detail"]

    # Date dans le futur au-dela d'un jour -> 422
    futur = (utcnow() + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%S")
    f, d = _multipart_csv(
        f"id_edr;nom_hote;derniere_vue_le\nZZ-TEST-1;ZZ-PC-1;{futur}\n".encode("utf-8"),
        source_nom="ZZ-TEST-DT",
    )
    r_fut = client.post("/edr/import/apercu", files=f, data=d)
    assert r_fut.status_code == 422
    assert "ligne 2" in r_fut.json()["detail"]

    # Formats JJ/MM/AAAA (avec et sans heure) + vide -> sans_date=1
    csv_fr = (
        "id_edr;nom_hote;derniere_vue_le\n"
        "ZZ-TEST-1;ZZ-PC-1;15/06/2026\n"
        "ZZ-TEST-2;ZZ-PC-2;15/06/2026 10:30\n"
        "ZZ-TEST-3;ZZ-PC-3;15/06/2026 10:30:45\n"
        "ZZ-TEST-4;ZZ-PC-4;\n"
    ).encode("utf-8")
    f, d = _multipart_csv(csv_fr, source_nom="ZZ-TEST-DT-OK")
    ap = client.post("/edr/import/apercu", files=f, data=d)
    assert ap.status_code == 200, ap.text
    assert ap.json()["compte"]["sans_date"] == 1
    f, d = _multipart_csv(csv_fr, source_nom="ZZ-TEST-DT-OK", attendu=ap.json()["empreinte"])
    imp = client.post("/edr/import", files=f, data=d)
    assert imp.status_code == 200
    with Session(env_test["engine"]) as s:
        m3 = s.exec(select(EdrMachine).where(EdrMachine.id_edr == "ZZ-TEST-3")).one()
        assert m3.derniere_vue_le.year == 2026 and m3.derniere_vue_le.month == 6 and m3.derniere_vue_le.day == 15
        assert m3.derniere_vue_le.hour == 10 and m3.derniere_vue_le.minute == 30 and m3.derniere_vue_le.second == 45
        m4 = s.exec(select(EdrMachine).where(EdrMachine.id_edr == "ZZ-TEST-4")).one()
        assert m4.derniere_vue_le is not None


def test_03_apercu_perime_cve_logiciels_et_nom_source(env_test):
    client = env_test["client"]
    csv_a = (
        "id_edr;nom_hote;derniere_vue_le;cves\n"
        "ZZ-TEST-1;ZZ-PC-1;2026-06-01T10:00:00Z;CVE-2026-10001\n"
    ).encode("utf-8")
    csv_b = (
        "id_edr;nom_hote;derniere_vue_le;cves\n"
        "ZZ-TEST-1;ZZ-PC-1;2026-06-01T10:00:00Z;CVE-2026-10002\n"
    ).encode("utf-8")

    # Empreinte liee au nom normalise d'une source a creer
    ap_nom = client.post("/edr/import/apercu", **_multipart_dict(csv_a, source_nom="ZZ-TEST-NOM-A")).json()
    r_autre_nom = client.post(
        "/edr/import",
        **_multipart_dict(csv_a, source_nom="ZZ-TEST-NOM-B", attendu=ap_nom["empreinte"]),
    )
    assert r_autre_nom.status_code == 409

    # Import initial A
    src_id = client.post(
        "/edr/import",
        **_multipart_dict(csv_a, source_nom="ZZ-TEST-NOM-A", attendu=ap_nom["empreinte"]),
    ).json()["source"]["id"]

    # Apercu A2 (sur etat actuel), puis import B qui ne change que les CVE (date fixe) -> valider A2 renvoie 409
    ap_a2 = client.post("/edr/import/apercu", **_multipart_dict(csv_a, source_id=src_id)).json()
    ap_b = client.post("/edr/import/apercu", **_multipart_dict(csv_b, source_id=src_id)).json()
    assert client.post("/edr/import", **_multipart_dict(csv_b, source_id=src_id, attendu=ap_b["empreinte"])).status_code == 200
    r_perime = client.post("/edr/import", **_multipart_dict(csv_a, source_id=src_id, attendu=ap_a2["empreinte"]))
    assert r_perime.status_code == 409


def _multipart_dict(contenu: bytes, **champs):
    f, d = _multipart_csv(contenu, **champs)
    return {"files": f, "data": d}


def test_04_baisse_conservation_refusee_v1_autorisee_ecran(env_test):
    client = env_test["client"]
    tok = _creer_jeton(env_test["engine"], ["edr_lecture", "edr_ecriture"])
    headers = {"Authorization": f"Bearer {tok}"}

    # Par defaut conservation_jours = 30 : baisse par /v1 refusee (422), dry_run compris
    r_dry = client.put("/v1/edr/reglages?dry_run=true", headers=headers, json={"conservation_jours": 15})
    assert r_dry.status_code == 422
    r_v1 = client.put("/v1/edr/reglages", headers=headers, json={"conservation_jours": 15})
    assert r_v1.status_code == 422

    # Allongement par /v1 autorise
    r_up = client.put("/v1/edr/reglages", headers=headers, json={"conservation_jours": 60})
    assert r_up.status_code == 200
    assert r_up.json()["conservation_jours"] == 60

    # Baisse a l'ecran : refusee en 409 sans conservation_jours_actuelle, autorisee avec la valeur actuelle
    r_ecran_refus = client.put("/edr/reglages", json={"conservation_jours": 15})
    assert r_ecran_refus.status_code == 409
    r_ecran = client.put("/edr/reglages", json={"conservation_jours": 15, "conservation_jours_actuelle": 60})
    assert r_ecran.status_code == 200
    assert r_ecran.json()["conservation_jours"] == 15


def test_06_multi_lignes_par_vulnerabilite_et_plafond_machines(env_test, monkeypatch):
    client = env_test["client"]
    csv_multi = (
        "id_edr;nom_hote;os_nom;cves;produit;version;editeur\n"
        "ZZ-TEST-M1;ZZ-PC-M1;Linux Demo;CVE-2026-20001;Outil A;1.0;Editeur X\n"
        "ZZ-TEST-M1;ZZ-PC-M1;;CVE-2026-20002;Outil A;1.0;Editeur X\n"
        "ZZ-TEST-M1;ZZ-PC-M1;Linux Demo;CVE-2026-20001;Outil B;2.0;Editeur Y\n"
    ).encode("utf-8")
    ap = client.post("/edr/import/apercu", **_multipart_dict(csv_multi, source_nom="ZZ-TEST-MULTI"))
    assert ap.status_code == 200, ap.text
    c = ap.json()["compte"]
    assert c["lues"] == 1
    assert c["cves"] == 2
    assert c["logiciels"] == 2

    # Champ machine different pour meme id_edr -> 422 avec ligne
    csv_conflit = (
        "id_edr;nom_hote;os_nom;cves\n"
        "ZZ-TEST-M1;ZZ-PC-M1;Linux Demo;CVE-2026-20001\n"
        "ZZ-TEST-M1;ZZ-PC-M1;Windows Demo;CVE-2026-20002\n"
    ).encode("utf-8")
    r_conf = client.post("/edr/import/apercu", **_multipart_dict(csv_conflit, source_nom="ZZ-TEST-MULTI"))
    assert r_conf.status_code == 422
    assert "ligne 3" in r_conf.json()["detail"]

    # Plafond distinct MAX_MACHINES < MAX_LIGNES
    assert edr_import.MAX_LIGNES > edr_import.MAX_MACHINES
    monkeypatch.setattr(edr_import, "MAX_MACHINES", 2)
    r_max = client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-MAX"))
    assert r_max.status_code == 422
    assert "ligne 4" in r_max.json()["detail"]


def test_07_cellule_cves_et_logiciels_plafond_propre(env_test):
    client = env_test["client"]
    cves_600 = ",".join(f"CVE-2026-{30000 + i}" for i in range(600))
    assert len(cves_600) > edr_import.MAX_CARACTERES_CELLULE
    logiciels_long = ";".join(f"LogicielDemo{i}|1.0.{i}|EditeurDemo{i}" for i in range(300))
    assert len(logiciels_long) > edr_import.MAX_CARACTERES_CELLULE
    csv_data = f'id_edr;nom_hote;cves;logiciels\nZZ-TEST-BIG;ZZ-PC-BIG;{cves_600};"{logiciels_long}"\n'.encode("utf-8")
    ap = client.post("/edr/import/apercu", **_multipart_dict(csv_data, source_nom="ZZ-TEST-BIG"))
    assert ap.status_code == 200, ap.text
    assert ap.json()["compte"]["cves"] == 600
    assert ap.json()["compte"]["logiciels"] == 300


def test_08_cellule_tiret_seul_vide_autres_formules_refusees(env_test):
    client = env_test["client"]
    csv_ok = (
        "id_edr;nom_hote;numero_serie;os_nom;derniere_vue_le;cves;logiciels\n"
        "ZZ-TEST-T1;ZZ-PC-T1;-; - ;-;-;-\n"
    ).encode("utf-8")
    ap = client.post("/edr/import/apercu", **_multipart_dict(csv_ok, source_nom="ZZ-TEST-TIRET"))
    assert ap.status_code == 200, ap.text
    assert ap.json()["compte"]["sans_date"] == 1

    for formule in ("-1+1", "-cmd", "--", "=1", "+1", "@SUM"):
        csv_bad = f"id_edr;nom_hote;os_nom\nZZ-TEST-T1;ZZ-PC-T1;{formule}\n".encode("utf-8")
        r = client.post("/edr/import/apercu", **_multipart_dict(csv_bad, source_nom="ZZ-TEST-TIRET"))
        assert r.status_code == 422, f"{formule!r} -> {r.status_code}"
        assert "ligne 2" in r.json()["detail"]
        assert formule not in r.json()["detail"]


def test_09_code_erreur_sur_messages_avec_ligne(env_test):
    client = env_test["client"]
    csv_bad = b"id_edr;nom_hote\nZZ-TEST-1;ZZ-PC-1\nZZ-TEST-2;=CMD\n"
    r = client.post("/edr/import/apercu", **_multipart_dict(csv_bad, source_nom="ZZ-TEST-CODE"))
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "ligne 3" in detail
    assert "=CMD" not in detail
    assert code_pour_message(detail) == "edr_import_formule_interdite"


def test_10_import_source_mode_non_csv_409(env_test):
    client = env_test["client"]
    with Session(env_test["engine"]) as s:
        src = EdrSource(nom="ZZ-TEST-API-SRC", mode="api")
        s.add(src)
        s.commit()
        s.refresh(src)
        src_id = src.id

    r_ap = client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_id=src_id))
    assert r_ap.status_code == 409
    r_imp = client.post("/edr/import", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_id=src_id, attendu="0" * 64))
    assert r_imp.status_code == 409
    with Session(env_test["engine"]) as s:
        assert s.exec(select(EdrMachine)).all() == []


def test_11_trace_reglages_ancienne_nouvelle_et_aucune_si_inchange(env_test):
    client = env_test["client"]
    r1 = client.put("/edr/reglages", json={"actif": True, "conservation_jours": 45})
    assert r1.status_code == 200
    with Session(env_test["engine"]) as s:
        traces = s.exec(select(AuditLog).where(AuditLog.action == "edr_reglages")).all()
        assert len(traces) == 1
        assert "actif : False -> True" in (traces[0].detail or "")
        assert "conservation_jours : 30 -> 45" in (traces[0].detail or "")
        assert "mode" not in (traces[0].detail or "")

    # Re-envoyer les memes valeurs -> aucune nouvelle trace
    r2 = client.put("/edr/reglages", json={"actif": True, "conservation_jours": 45})
    assert r2.status_code == 200
    with Session(env_test["engine"]) as s:
        traces = s.exec(select(AuditLog).where(AuditLog.action == "edr_reglages")).all()
        assert len(traces) == 1

    # Meme comportement sur /v1
    tok = _creer_jeton(env_test["engine"], ["edr_lecture", "edr_ecriture"])
    r3 = client.put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok}"},
        json={"actif": True, "conservation_jours": 45},
    )
    assert r3.status_code == 200
    with Session(env_test["engine"]) as s:
        traces_v1 = s.exec(select(AuditLog).where(AuditLog.action == "api_edr_reglages")).all()
        assert len(traces_v1) == 0


def test_12_id_edr_et_nom_hote_trop_long_422(env_test):
    client = env_test["client"]
    id_long = "Z" * 121
    r1 = client.post(
        "/edr/import/apercu",
        **_multipart_dict(f"id_edr;nom_hote\n{id_long};ZZ-PC-1\n".encode("utf-8"), source_nom="ZZ-TEST-LEN"),
    )
    assert r1.status_code == 422
    assert "ligne 2" in r1.json()["detail"]
    assert id_long not in r1.json()["detail"]

    hote_long = "H" * 201
    r2 = client.post(
        "/edr/import/apercu",
        **_multipart_dict(f"id_edr;nom_hote\nZZ-1;{hote_long}\n".encode("utf-8"), source_nom="ZZ-TEST-LEN"),
    )
    assert r2.status_code == 422
    assert "ligne 2" in r2.json()["detail"]
    assert hote_long not in r2.json()["detail"]


def test_14_supprimer_source_par_lots_bornes(env_test, monkeypatch):
    client = env_test["client"]
    ap = client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-LOT")).json()
    src_id = client.post(
        "/edr/import",
        **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-LOT", attendu=ap["empreinte"]),
    ).json()["source"]["id"]

    monkeypatch.setattr(edr_import, "LOT_SUPPRESSION", 2)
    r_del = client.delete(f"/edr/sources/{src_id}")
    assert r_del.status_code == 204
    with Session(env_test["engine"]) as s:
        assert s.exec(select(EdrSource)).all() == []
        assert s.exec(select(EdrMachine)).all() == []
        assert s.exec(select(EdrMachineCve)).all() == []
        assert s.exec(select(EdrMachineLogiciel)).all() == []


def test_15_anti_flood_imports_manuels(env_test, monkeypatch):
    client = env_test["client"]
    monkeypatch.setattr(edr_import, "IMPORTS_PAR_HEURE", 2)
    assert client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-AF-1")).status_code == 200
    assert client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-AF-2")).status_code == 200
    r3 = client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-AF-3"))
    assert r3.status_code == 429


# --- Lot E2a perf + 4 retouches (TDD) ---

def test_e2a_echec_au_dernier_lot_rollback_complet(env_test, monkeypatch):
    client = env_test["client"]
    # Charger un premier cliche valide (5 machines, 8 CVE, 3 logiciels)
    ap1 = client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-ROLLBACK")).json()
    imp1 = client.post(
        "/edr/import",
        **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-ROLLBACK", attendu=ap1["empreinte"]),
    )
    assert imp1.status_code == 200
    src_id = imp1.json()["source"]["id"]

    # Nouveau cliche different avec 6 machines et 6 CVE
    csv_v2 = (
        "id_edr;nom_hote;cves;logiciels\n"
        + "\n".join(
            f"ZZ-TEST-EDR-0{i};ZZ-TEST-PC-0{i}-V2;CVE-2026-9900{i};Outil V2|{i}.0|Ed"
            for i in range(1, 7)
        )
        + "\n"
    ).encode("utf-8")
    ap2 = client.post("/edr/import/apercu", **_multipart_dict(csv_v2, source_id=src_id)).json()

    # Forcer de petits lots (2) et echouer au dernier lot d'insertion Core
    monkeypatch.setattr(edr_import, "LOT_INSERTION", 2)
    orig_inserer = edr_import._inserer_lot
    appels = [0]

    def _echouer_dernier_lot(session, table, lot):
        appels[0] += 1
        if table.name == "edr_machine_logiciels" and appels[0] >= 5:
            raise RuntimeError("panne simulee au dernier lot")
        return orig_inserer(session, table, lot)

    monkeypatch.setattr(edr_import, "_inserer_lot", _echouer_dernier_lot)

    with pytest.raises(RuntimeError, match="panne simulee au dernier lot"):
        with Session(env_test["engine"]) as s:
            dem = edr_import.DemandeImportEdr(source_id=src_id, attendu=ap2["empreinte"])
            edr_import.importer(s, csv_v2, dem, "zz-test-it")

    # Ancien cliche strictement intact et aucune nouvelle trace d'audit
    with Session(env_test["engine"]) as s:
        machines = s.exec(select(EdrMachine).where(EdrMachine.source_id == src_id)).all()
        cves = s.exec(select(EdrMachineCve)).all()
        logiciels = s.exec(select(EdrMachineLogiciel)).all()
        traces = s.exec(select(AuditLog).where(AuditLog.action == "edr_import")).all()
        assert len(machines) == 5
        assert all("-V2" not in m.nom_hote for m in machines)
        assert len(cves) == 8
        assert len(logiciels) == 3
        assert len(traces) == 1


def test_e2a_messages_accents_francais_et_codes(env_test):
    client = env_test["client"]
    # Verifier quelques messages accentues cles en francais + correspondance dans le registre
    f, d = _multipart_csv(b"id_edr;nom_hote\nZZ-1;=CMD\n", source_nom="ZZ-TEST-ACC")
    r_formule = client.post("/edr/import/apercu", files=f, data=d)
    assert r_formule.status_code == 422
    assert "commen\u00e7ant" in r_formule.json()["detail"]
    assert code_pour_message(r_formule.json()["detail"]) == "edr_import_formule_interdite"

    f, d = _multipart_csv(b"id_edr;nom_hote\nZZ-1;ZZ\x00PC\n", source_nom="ZZ-TEST-ACC")
    r_nul = client.post("/edr/import/apercu", files=f, data=d)
    assert r_nul.status_code == 422
    assert "caract\u00e8re" in r_nul.json()["detail"]
    assert code_pour_message(r_nul.json()["detail"]) == "edr_import_caractere_nul"

    tok = _creer_jeton(env_test["engine"], ["edr_lecture", "edr_ecriture"])
    r_baisse = client.put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok}"},
        json={"conservation_jours": 10},
    )
    assert r_baisse.status_code == 422
    assert "\u00e0 l'\u00e9cran" in r_baisse.json()["detail"]
    assert code_pour_message(r_baisse.json()["detail"]) == "edr_conservation_baisse_ecran"


@pytest.mark.parametrize(
    "payload",
    [
        {"conservation_jours": True},
        {"conservation_jours": "30"},
        {"conservation_jours": 6},
        {"conservation_jours": 366},
        {"frequence_heures": True},
        {"frequence_heures": "6"},
        {"frequence_heures": 0},
        {"frequence_heures": 25},
        {"delai_nouvel_essai_minutes": 14},
        {"delai_nouvel_essai_minutes": 361},
        {"seuil_obsolescence_jours": 0},
        {"seuil_obsolescence_jours": 91},
        {"seuil_alerte_heures": 5},
        {"seuil_alerte_heures": 169},
        {"actif": "true"},
        {"actif": 1},
        {"mode": "autre"},
    ],
)
def test_e2a_reglages_types_stricts_et_bornes_422_ecran_et_v1(env_test, payload):
    client = env_test["client"]
    tok = _creer_jeton(env_test["engine"], ["edr_lecture", "edr_ecriture"])
    r_ecran = client.put("/edr/reglages", json=payload)
    assert r_ecran.status_code == 422, f"ecran {payload!r} -> {r_ecran.status_code}"
    r_v1 = client.put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok}"},
        json=payload,
    )
    assert r_v1.status_code == 422, f"v1 {payload!r} -> {r_v1.status_code}"


def test_e2a_reglages_verrouiller_avant_lire_ecran_et_v1(env_test, monkeypatch):
    from app import appsettings

    client = env_test["client"]
    tok = _creer_jeton(env_test["engine"], ["edr_lecture", "edr_ecriture"])
    ordre = []

    orig_verrou = appsettings.verrouiller
    orig_lire = edr_socle.lire_reglages

    def _spy_verrou(session, cles):
        ordre.append(("verrouiller", tuple(cles)))
        return orig_verrou(session, cles)

    def _spy_lire(session):
        ordre.append(("lire",))
        return orig_lire(session)

    monkeypatch.setattr(appsettings, "verrouiller", _spy_verrou)
    monkeypatch.setattr(edr_socle, "lire_reglages", _spy_lire)

    r1 = client.put("/edr/reglages", json={"conservation_jours": 45})
    assert r1.status_code == 200
    assert ordre[0][0] == "verrouiller"
    assert ordre[1] == ("lire",)
    assert set(ordre[0][1]) == set(edr_socle.CLES_REGLAGES)

    ordre.clear()
    r2 = client.put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok}"},
        json={"conservation_jours": 60},
    )
    assert r2.status_code == 200
    assert ordre[0][0] == "verrouiller"
    assert ordre[1] == ("lire",)
    assert set(ordre[0][1]) == set(edr_socle.CLES_REGLAGES)


def test_e2a_insert_nouvelles_machines_sort_by_parameter_order(env_test, monkeypatch):
    from sqlalchemy.sql.dml import Insert

    client = env_test["client"]
    ap = client.post("/edr/import/apercu", **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SORT")).json()

    inserts_machines = []
    orig_execute = Session.execute

    def _spy_execute(self, statement, *args, **kwargs):
        if isinstance(statement, Insert) and statement.table.name == EdrMachine.__tablename__:
            inserts_machines.append(statement)
        return orig_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(Session, "execute", _spy_execute)

    imp = client.post(
        "/edr/import",
        **_multipart_dict(CSV_5_MACHINES_8_CVES, source_nom="ZZ-TEST-SORT", attendu=ap["empreinte"]),
    )
    assert imp.status_code == 200, imp.text
    assert len(inserts_machines) >= 1
    assert all(getattr(stmt, "_sort_by_parameter_order", False) is True for stmt in inserts_machines)


def test_e2a_sous_champ_logiciel_deprotection_comme_produit(env_test):
    from app import codes_erreurs

    client = env_test["client"]
    csv_produit = (
        "id_edr;nom_hote;produit\n"
        "ZZ-TEST-FORM-01;ZZ-TEST-PC-01;'-outil\n"
    ).encode("utf-8")
    r_prod = client.post("/edr/import/apercu", **_multipart_dict(csv_produit, source_nom="ZZ-TEST-FORM"))
    assert r_prod.status_code == 422, r_prod.text
    detail_prod = r_prod.json()["detail"]
    assert "(ligne 2)" in detail_prod
    assert codes_erreurs.code_pour_message(detail_prod) == "edr_import_formule_interdite"

    # Meme resultat dans logiciels (en 1ere entree, en 2e entree apres ';', et dans un sous-champ version/editeur).
    cas_logiciels = [
        "id_edr;nom_hote;logiciels\nZZ-TEST-FORM-02;ZZ-TEST-PC-02;'-outil|1.0|Ed\n",
        "id_edr;nom_hote;logiciels\nZZ-TEST-FORM-03;ZZ-TEST-PC-03;\"App|1.0|Ed;'-outil|1.0|Ed\"\n",
        "id_edr;nom_hote;logiciels\nZZ-TEST-FORM-04;ZZ-TEST-PC-04;App|'-1.0|Ed\n",
        "id_edr;nom_hote;logiciels\nZZ-TEST-FORM-05;ZZ-TEST-PC-05;App|1.0|'=Ed\n",
    ]
    for brut in cas_logiciels:
        r_log = client.post("/edr/import/apercu", **_multipart_dict(brut.encode("utf-8"), source_nom="ZZ-TEST-FORM"))
        assert r_log.status_code == 422, f"{brut!r} -> {r_log.status_code} {r_log.text}"
        assert r_log.json()["detail"] == detail_prod
        assert codes_erreurs.code_pour_message(r_log.json()["detail"]) == "edr_import_formule_interdite"


@pytest.mark.parametrize(
    "id_edr_val,nom_hote_val,ligne_attendue",
    [
        ('"ZZ-TEST-CTRL\n01"', "ZZ-TEST-PC-01", 3),
        ('"ZZ-TEST-CTRL\r01"', "ZZ-TEST-PC-01", 2),
        ('"ZZ-TEST-CTRL\t01"', "ZZ-TEST-PC-01", 2),
        ('"ZZ-TEST-CTRL\x1b01"', "ZZ-TEST-PC-01", 2),
        ('"ZZ-TEST-CTRL\x7f01"', "ZZ-TEST-PC-01", 2),
        ('"ZZ-TEST-CTRL-01\n"', "ZZ-TEST-PC-01", 3),
        ("ZZ-TEST-CTRL-02", '"ZZ-TEST-PC\n02"', 3),
        ("ZZ-TEST-CTRL-03", '"ZZ-TEST-PC\r\n03"', 3),
        ("ZZ-TEST-CTRL-04", '"ZZ-TEST-PC\x1b[31m"', 2),
        ("ZZ-TEST-CTRL-05", '"ZZ-TEST-PC-05\t"', 2),
        ("ZZ-TEST-CTRL-06", '"ZZ-TEST-PC\u202806"', 2),
    ],
)
def test_e2a_caracteres_controle_id_edr_et_nom_hote(env_test, id_edr_val, nom_hote_val, ligne_attendue):
    from app import codes_erreurs

    client = env_test["client"]
    contenu = f"id_edr;nom_hote\n{id_edr_val};{nom_hote_val}\n".encode("utf-8")
    r = client.post("/edr/import/apercu", **_multipart_dict(contenu, source_nom="ZZ-TEST-CTRL"))
    assert r.status_code == 422, f"{id_edr_val!r} / {nom_hote_val!r} -> {r.status_code} {r.text}"
    detail = r.json()["detail"]
    assert f"(ligne {ligne_attendue})" in detail
    assert "ZZ-TEST" not in detail
    assert codes_erreurs.code_pour_message(detail) == "edr_import_caractere_controle"


def test_plafond_par_machine_cves_et_logiciels_codes_et_valeur(env_test, monkeypatch):
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from app.main import http_exception_handler

    client = env_test["client"]
    env_test["app"].add_exception_handler(StarletteHTTPException, http_exception_handler)

    # Abaisser les plafonds par machine dans la lecture des reglages pour tester vite les 4 chemins.
    monkeypatch.setattr(edr_socle, "max_cves_par_machine", lambda _session: 50)
    monkeypatch.setattr(edr_socle, "max_logiciels_par_machine", lambda _session: 50)

    # 1) Depassement CVE en une cellule (> 50)
    cves_51 = ",".join(f"CVE-2026-{40000 + i}" for i in range(51))
    csv_cves_cell = f"id_edr;nom_hote;cves\nZZ-TEST-PLAF-1;ZZ-PC-PLAF-1;{cves_51}\n".encode("utf-8")
    r_cve_1 = client.post("/edr/import/apercu", **_multipart_dict(csv_cves_cell, source_nom="ZZ-TEST-PLAF"))
    assert r_cve_1.status_code == 422, r_cve_1.text
    corps_cve_1 = r_cve_1.json()
    assert corps_cve_1["code"] == "edr_import_plafond_cves_par_machine"
    assert "(50)" in corps_cve_1["detail"]
    assert "ZZ-TEST-PLAF-1" not in corps_cve_1["detail"]
    assert "ZZ-PC-PLAF-1" not in corps_cve_1["detail"]

    # 2) Depassement CVE sur plusieurs lignes pour la meme machine (> 50)
    lignes_cve = "\n".join(f"ZZ-TEST-PLAF-2;ZZ-PC-PLAF-2;CVE-2026-{41000 + i}" for i in range(51))
    csv_cves_multi = f"id_edr;nom_hote;cves\n{lignes_cve}\n".encode("utf-8")
    r_cve_2 = client.post("/edr/import/apercu", **_multipart_dict(csv_cves_multi, source_nom="ZZ-TEST-PLAF"))
    assert r_cve_2.status_code == 422, r_cve_2.text
    corps_cve_2 = r_cve_2.json()
    assert corps_cve_2["code"] == "edr_import_plafond_cves_par_machine"
    assert "(50)" in corps_cve_2["detail"]
    assert "ZZ-TEST-PLAF-2" not in corps_cve_2["detail"]

    # 3) Depassement logiciels en une cellule (> 50)
    logis_51 = ";".join(f"Outil{i}|1.0|Ed" for i in range(51))
    csv_log_cell = f'id_edr;nom_hote;logiciels\nZZ-TEST-PLAF-3;ZZ-PC-PLAF-3;"{logis_51}"\n'.encode("utf-8")
    r_log_1 = client.post("/edr/import/apercu", **_multipart_dict(csv_log_cell, source_nom="ZZ-TEST-PLAF"))
    assert r_log_1.status_code == 422, r_log_1.text
    corps_log_1 = r_log_1.json()
    assert corps_log_1["code"] == "edr_import_plafond_logiciels_par_machine"
    assert "(50)" in corps_log_1["detail"]
    assert "ZZ-TEST-PLAF-3" not in corps_log_1["detail"]

    # 4) Depassement logiciels sur plusieurs lignes pour la meme machine (> 50)
    lignes_log = "\n".join(f"ZZ-TEST-PLAF-4;ZZ-PC-PLAF-4;Outil{i};1.0;Ed" for i in range(51))
    csv_log_multi = f"id_edr;nom_hote;produit;version;editeur\n{lignes_log}\n".encode("utf-8")
    r_log_2 = client.post("/edr/import/apercu", **_multipart_dict(csv_log_multi, source_nom="ZZ-TEST-PLAF"))
    assert r_log_2.status_code == 422, r_log_2.text
    corps_log_2 = r_log_2.json()
    assert corps_log_2["code"] == "edr_import_plafond_logiciels_par_machine"
    assert "(50)" in corps_log_2["detail"]
    assert "ZZ-TEST-PLAF-4" not in corps_log_2["detail"]

    # 5) Les anciens codes globaux restent intacts pour la retrocompatibilite
    assert code_pour_message("Trop de CVE dans le fichier CSV EDR (ligne 11).") == "edr_import_trop_de_cves"
    assert code_pour_message("Trop de logiciels dans le fichier CSV EDR (ligne 13).") == "edr_import_trop_de_logiciels"

    # 6) Depassement du plafond global reglable (max_cves_total) renvoie edr_import_plafond_cves_total
    monkeypatch.setattr(edr_socle, "max_cves_total", lambda _session: 3)
    csv_global = (
        "id_edr;nom_hote;cves\n"
        "ZZ-TEST-G1;ZZ-PC-G1;CVE-2026-50001,CVE-2026-50002\n"
        "ZZ-TEST-G2;ZZ-PC-G2;CVE-2026-50003,CVE-2026-50004\n"
    ).encode("utf-8")
    r_glob = client.post("/edr/import/apercu", **_multipart_dict(csv_global, source_nom="ZZ-TEST-PLAF"))
    assert r_glob.status_code == 422, r_glob.text
    corps_glob = r_glob.json()
    assert corps_glob["code"] == "edr_import_plafond_cves_total"
    assert "(3)" in corps_glob["detail"]
    assert "ZZ-TEST-G1" not in corps_glob["detail"]
    assert "ZZ-PC-G1" not in corps_glob["detail"]



