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
import base64
from datetime import date, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import apitoken, audit as audit_mod, edr_import, edr_socle  # noqa: E402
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


@pytest.fixture()
def env_test(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    monkeypatch.setattr(audit_mod, "engine_annexe", moteur)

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

    client = TestClient(app_test)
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

    # 6. id_edr repete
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
    monkeypatch.setattr(edr_import, "MAX_LIGNES", 3)
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422
    monkeypatch.undo()

    # 10. Fichier trop volumineux (plafond abaisse)
    monkeypatch.setattr(edr_import, "MAX_OCTETS_ECRAN", 50)
    f, d = _multipart_csv(CSV_5_MACHINES_8_CVES, source_id=src_id)
    assert client.post("/edr/import/apercu", files=f, data=d).status_code == 422
    monkeypatch.undo()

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
    assert b4["alerte_reduction"] is not None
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

    # Liste sources + suppression
    r_src = client.get("/v1/edr/sources", headers={"Authorization": f"Bearer {tok_lect}"})
    assert r_src.status_code == 200
    assert len(r_src.json()) == 1

    r_del = client.delete(f"/v1/edr/sources/{src_id}", headers={"Authorization": f"Bearer {tok_complet}"})
    assert r_del.status_code == 204
