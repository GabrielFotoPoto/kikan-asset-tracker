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

"""Refus au demarrage sans secret de scellement valide (PR A, issue #163, lot T2).

Chaque critere GIVEN/WHEN/THEN est un test du lifespan de app.main, avec des secrets fictifs ZZ-TEST.
"""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app import signing
from aide_scellement import PHRASE_TEST, preparer_secrets

MESSAGE_CLE_ABSENTE = "secret de scellement absent : voir docs/INSTALLATION.md"
MESSAGE_CERTIFICAT = "certificat de scellement illisible ou ne correspond pas a la cle du secret : voir docs/INSTALLATION.md"


@pytest.fixture
def main_mod(monkeypatch):
    """app.main exige une cle de session en production : mode developpement le temps de l'import."""
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import main
    return main


@pytest.fixture
def env_scellement(tmp_path, monkeypatch, main_mod):
    certs = tmp_path / "ZZ-TEST-certs"
    secrets = tmp_path / "ZZ-TEST-secrets"
    cle, phrase = preparer_secrets(secrets)
    phrase_val = phrase.read_bytes().rstrip(b"\r\n")
    monkeypatch.setattr(signing, "CERT_DIR", str(certs))
    monkeypatch.setattr(signing, "KEY_PATH", str(cle))
    monkeypatch.setattr(signing, "KEY_PASSPHRASE_FILE", str(phrase))
    monkeypatch.setattr(signing, "CERT_PATH", str(certs / "kikan-cert.pem"))
    monkeypatch.setattr(signing, "CHAIN_PATH", str(certs / "kikan-chain.pem"))
    monkeypatch.setattr(signing, "TSA_URL", None)
    return {"certs": certs, "secrets": secrets, "key": cle, "passphrase": phrase, "phrase_val": phrase_val,
            "racine": tmp_path}


@pytest.fixture
def lifespan_isole(main_mod, monkeypatch):
    appels = []

    class FauxThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            appels.append("thread")

    monkeypatch.setattr(main_mod, "init_db", lambda: appels.append("init_db"))
    monkeypatch.setattr(main_mod, "ensure_bootstrap_account", lambda: appels.append("bootstrap"))
    monkeypatch.setattr(main_mod, "threading", type("FauxThreading", (), {"Thread": FauxThread}))
    monkeypatch.setattr(main_mod.proxies_confiance, "signaler_au_demarrage", lambda *args, **kwargs: None)
    monkeypatch.setattr(main_mod.siem, "demarrer", lambda: appels.append("siem"))
    monkeypatch.setattr(main_mod.siem, "arreter", lambda: appels.append("siem_stop"))
    monkeypatch.setattr(main_mod.horloge, "demarrer", lambda: appels.append("horloge"))
    monkeypatch.setattr(main_mod.horloge, "arreter", lambda: appels.append("horloge_stop"))
    monkeypatch.setattr(main_mod.webhooks, "demarrer", lambda: appels.append("webhooks"))
    monkeypatch.setattr(main_mod.webhooks, "arreter", lambda: appels.append("webhooks_stop"))
    monkeypatch.setattr(main_mod.reminders, "start_scheduler", lambda: appels.append("scheduler"))
    monkeypatch.setenv("KIKAN_SCHEDULER", "0")
    return appels


def _demarrer_lifespan(main_mod):
    async def run():
        async with main_mod.lifespan(main_mod.app):
            return "ok"
    return asyncio.run(run())


def _instantane(racine: Path):
    return {str(p.relative_to(racine)): p.read_bytes() for p in sorted(racine.rglob("*")) if p.is_file()}


async def _health(app):
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
        "scheme": "http", "path": "/health", "raw_path": b"/health", "query_string": b"",
        "headers": [], "server": ("testserver", 80), "client": ("127.0.0.1", 12345),
    }
    recu = {"status": None, "body": b""}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            recu["status"] = message["status"]
        elif message["type"] == "http.response.body":
            recu["body"] += message.get("body", b"")

    await app(scope, receive, send)
    return recu["status"], json.loads(recu["body"])


def test_critere_1_secrets_valides_demarre_et_health_repond(main_mod, env_scellement, lifespan_isole):
    async def run():
        async with main_mod.lifespan(main_mod.app):
            return await _health(main_mod.app)

    statut, corps = asyncio.run(run())
    assert statut == 200 and corps.get("status") == "ok"
    assert "init_db" in lifespan_isole and "siem_stop" in lifespan_isole
    assert not os.path.exists(signing.CERT_PATH)


def _lancer_uvicorn(env_scellement, *, env_sup=None, timeout=30):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "KIKAN_ENV": "development", "KIKAN_CERT_DIR": str(env_scellement["certs"]),
           "KIKAN_SIGN_KEY_PATH": str(env_scellement["key"]),
           "KIKAN_SIGN_KEY_PASSPHRASE_FILE": str(env_scellement["passphrase"]),
           "KIKAN_SCHEDULER": "0", "KIKAN_UPDATE_CHECK": "false"}
    env.pop("KIKAN_SECRET_KEY", None)
    if env_sup:
        env.update(env_sup)
    backend = Path(__file__).resolve().parents[1]
    return subprocess.run([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                           "--port", str(port)], cwd=str(backend), env=env, capture_output=True, text=True,
                          timeout=timeout)


def test_critere_2_cle_absente_arrete_le_processus_avec_message_sans_secret(env_scellement):
    env_scellement["key"].chmod(0o600)
    env_scellement["key"].unlink()
    r = _lancer_uvicorn(env_scellement, env_sup={"KIKAN_ENV": "production",
                                                 "KIKAN_SECRET_KEY": "ZZ-TEST-session-key-0123456789abcdef"})
    sortie = (r.stdout or "") + (r.stderr or "")
    assert r.returncode != 0
    assert MESSAGE_CLE_ABSENTE in sortie
    assert str(env_scellement["secrets"]) not in sortie
    assert "kikan-sign-key" not in sortie and env_scellement["phrase_val"].decode() not in sortie
    assert PHRASE_TEST.decode() not in sortie and "BEGIN" not in sortie
    assert not env_scellement["certs"].exists()


def _message_demarrage(main_mod):
    with pytest.raises(signing.ErreurDemarrageScellement) as exc:
        _demarrer_lifespan(main_mod)
    return str(exc.value)


@pytest.mark.parametrize("cas,attendu", [
    ("phrase_fausse", "phrase de passe du scellement incorrecte : voir docs/INSTALLATION.md"),
    ("phrase_vide", "phrase de passe du scellement vide : voir docs/INSTALLATION.md"),
    ("phrase_absente", "phrase de passe du scellement absente : voir docs/INSTALLATION.md"),
    ("cle_non_chiffree", "cle de scellement non chiffree : voir docs/INSTALLATION.md"),
    ("cle_corrompue", "cle de scellement illisible ou corrompue : voir docs/INSTALLATION.md"),
    ("cle_illisible", "cle de scellement illisible (droits ou proprietaire) : voir docs/INSTALLATION.md"),
    ("phrase_illisible", "phrase de passe du scellement illisible (droits ou proprietaire) : voir docs/INSTALLATION.md"),
])
def test_critere_3_motif_fixe_distinct_et_aucune_ecriture(cas, attendu, main_mod, env_scellement, lifespan_isole, caplog):
    if cas == "phrase_fausse":
        env_scellement["passphrase"].chmod(0o600)
        env_scellement["passphrase"].write_bytes(b"ZZ-TEST-phrase-fausse-2026\n")
    elif cas == "phrase_vide":
        env_scellement["passphrase"].chmod(0o600)
        env_scellement["passphrase"].write_bytes(b"\n")
    elif cas == "phrase_absente":
        env_scellement["passphrase"].chmod(0o600)
        env_scellement["passphrase"].unlink()
    elif cas == "cle_corrompue":
        env_scellement["key"].chmod(0o600)
        env_scellement["key"].write_bytes(b"ZZ-TEST-cle-corrompue")
    elif cas == "cle_illisible":
        env_scellement["key"].chmod(0o600)
        env_scellement["key"].unlink()
        env_scellement["key"].mkdir()
    elif cas == "phrase_illisible":
        env_scellement["passphrase"].chmod(0o600)
        env_scellement["passphrase"].unlink()
        env_scellement["passphrase"].mkdir()
    else:
        cle = serialization.load_pem_private_key(env_scellement["key"].read_bytes(), password=env_scellement["phrase_val"])
        env_scellement["key"].chmod(0o600)
        env_scellement["key"].write_bytes(cle.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    avant = _instantane(env_scellement["racine"])
    message = _message_demarrage(main_mod)
    assert message == attendu
    assert lifespan_isole == []
    assert "kikan-sign-key" not in message and env_scellement["phrase_val"].decode() not in message
    assert "BEGIN" not in message and "ZZ-TEST-phrase-fausse-2026" not in message
    assert env_scellement["phrase_val"].decode() not in caplog.text and "ZZ-TEST-phrase-fausse-2026" not in caplog.text
    assert _instantane(env_scellement["racine"]) == avant
    assert not env_scellement["certs"].exists()


def test_critere_4_certificat_d_une_autre_cle_refuse_sans_ecraser(main_mod, env_scellement, lifespan_isole):
    certs = env_scellement["certs"]
    certs.mkdir(parents=True)
    autre = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signing._ecrire_certificat_auto_signe(autre, org="ZZ-TEST autre")
    cert_path = Path(signing.CERT_PATH)
    avant = cert_path.read_bytes()
    message = _message_demarrage(main_mod)
    assert message == MESSAGE_CERTIFICAT
    assert lifespan_isole == []
    assert str(env_scellement["secrets"]) not in message and env_scellement["phrase_val"].decode() not in message
    assert cert_path.read_bytes() == avant
    assert sorted(p.name for p in certs.iterdir()) == ["kikan-cert.pem"]


def test_critere_5_certificat_absent_demarre_sans_creer(main_mod, env_scellement, lifespan_isole):
    assert not os.path.exists(signing.CERT_PATH)
    assert _demarrer_lifespan(main_mod) == "ok"
    assert not os.path.exists(signing.CERT_PATH)
    assert not env_scellement["certs"].exists()


def _env_outils(tmp_path):
    return {**os.environ, "KIKAN_ENV": "development",
            "KIKAN_SIGN_KEY_PATH": str(tmp_path / "ZZ-TEST-secret-absent.pem"),
            "KIKAN_SIGN_KEY_PASSPHRASE_FILE": str(tmp_path / "ZZ-TEST-phrase-absente"),
            "KIKAN_SCHEDULER": "0"}


def test_critere_6_outils_fonctionnent_et_import_main_sans_validation(tmp_path, monkeypatch):
    backend = Path(__file__).resolve().parents[1]
    env = _env_outils(tmp_path)
    r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=str(backend), env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    cle_gen = tmp_path / "ZZ-TEST-gen-key.pem"
    phrase_gen = tmp_path / "ZZ-TEST-gen-phrase"
    r = subprocess.run([sys.executable, "-m", "app.cle_scellement", "generer", "--cle-chiffree", str(cle_gen),
                        "--phrase-fichier", str(phrase_gen)], cwd=str(backend), env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and cle_gen.is_file() and phrase_gen.is_file(), r.stderr[-400:]
    cle = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    source = tmp_path / "ZZ-TEST-clear-key.pem"
    source.write_bytes(cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    monkeypatch.setattr(signing, "CERT_DIR", str(tmp_path / "ZZ-TEST-certs"))
    monkeypatch.setattr(signing, "CERT_PATH", str(tmp_path / "ZZ-TEST-certs" / "kikan-cert.pem"))
    signing._ecrire_certificat_auto_signe(cle, org="ZZ-TEST outils")
    cert_path = Path(signing.CERT_PATH)
    phrase = tmp_path / "ZZ-TEST-phrase"
    phrase.write_bytes(PHRASE_TEST + b"\n")
    dest = tmp_path / "ZZ-TEST-chiffree.pem"
    r = subprocess.run([sys.executable, "-m", "app.cle_scellement", "chiffrer", "--cle-source", str(source),
                        "--certificat", str(cert_path), "--phrase-fichier", str(phrase), "--cle-chiffree", str(dest)],
                       cwd=str(backend), env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and source.is_file() and dest.is_file(), r.stderr[-400:]
    r = subprocess.run([sys.executable, "-m", "app.cle_scellement", "supprimer-clair", "--cle-source", str(source),
                        "--cle-chiffree", str(dest), "--phrase-fichier", str(phrase), "--certificat", str(cert_path)],
                       cwd=str(backend), env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not source.exists(), r.stderr[-400:]
    assert PHRASE_TEST.decode() not in (r.stdout or "") and "BEGIN" not in (r.stdout or "")


def test_critere_7_secret_absent_refuse_en_developpement_reel(main_mod, env_scellement, lifespan_isole, monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    env_scellement["key"].chmod(0o600)
    env_scellement["key"].unlink()
    assert _message_demarrage(main_mod) == MESSAGE_CLE_ABSENTE
    assert lifespan_isole == []
    r = _lancer_uvicorn(env_scellement, env_sup={"KIKAN_ENV": "development"})
    sortie = (r.stdout or "") + (r.stderr or "")
    assert r.returncode != 0
    assert MESSAGE_CLE_ABSENTE in sortie
    assert str(env_scellement["secrets"]) not in sortie and "BEGIN" not in sortie
