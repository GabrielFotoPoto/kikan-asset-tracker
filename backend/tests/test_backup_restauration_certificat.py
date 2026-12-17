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

"""Restauration --force : conservation du certificat de scellement courant s'il differe de l'archive."""
import hashlib
import importlib.util
import json
import os
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest


def _load_backup_module():
    path = Path(__file__).resolve().parents[2] / "backup" / "kikan_backup.py"
    spec = importlib.util.spec_from_file_location("kikan_backup", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


kb = _load_backup_module()

CERT_COURANT = b"-----BEGIN CERTIFICATE-----\nCOURANT-FICTIF-2026\n-----END CERTIFICATE-----\n"
CERT_ARCHIVE = b"-----BEGIN CERTIFICATE-----\nARCHIVE-FICTIF-2025\n-----END CERTIFICATE-----\n"
CHAIN_COURANT = b"-----BEGIN CERTIFICATE-----\nCHAIN-COURANT-FICTIF\n-----END CERTIFICATE-----\n"
CHAIN_ARCHIVE = b"-----BEGIN CERTIFICATE-----\nCHAIN-ARCHIVE-FICTIF\n-----END CERTIFICATE-----\n"


def _make_archive_tar_gz(dest_tar: Path, cert_bytes: bytes | None, chain_bytes: bytes | None = None) -> None:
    staging = dest_tar.parent / "staging_arc"
    staging.mkdir(parents=True, exist_ok=True)
    (staging / "db.dump").write_bytes(b"PGDMP-FICTIF")
    certs_dir = staging / "certs"
    certs_dir.mkdir()
    if cert_bytes is not None:
        (certs_dir / "kikan-cert.pem").write_bytes(cert_bytes)
    if chain_bytes is not None:
        (certs_dir / "kikan-chain.pem").write_bytes(chain_bytes)
    fichiers = {}
    for p in sorted(staging.rglob("*")):
        if p.is_file():
            rel = p.relative_to(staging).as_posix()
            fichiers[rel] = {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "taille": p.stat().st_size}
    manifest = {"format": 1, "cree_le": "2026-12-01T00:00:00Z", "postgresql": "19", "fichiers": fichiers}
    (staging / "manifest.json").write_text(json.dumps(manifest))
    with tarfile.open(dest_tar, "w:gz") as tar:
        for p in sorted(staging.iterdir()):
            tar.add(p, arcname=p.name)


@pytest.fixture
def env_restauration(tmp_path, monkeypatch):
    data_root = tmp_path / "data"
    for sub in ("archive", "certs", "webcerts"):
        (data_root / sub).mkdir(parents=True)
    work_root = tmp_path / "work"
    work_root.mkdir()
    out_root = tmp_path / "out"
    out_root.mkdir()
    identity = tmp_path / "identity.txt"
    identity.write_text("AGE-SECRET-KEY-1FICTIF")
    archive = tmp_path / "kikan-20261201-000000.tar.gz.age"
    archive.write_bytes(b"age-fictif")
    tar_source = tmp_path / "source.tar.gz"

    monkeypatch.setenv("KIKAN_BACKUP_DATA_ROOT", str(data_root))
    monkeypatch.setenv("KIKAN_BACKUP_WORK", str(work_root))
    monkeypatch.setenv("KIKAN_BACKUP_OUT", str(out_root))
    monkeypatch.setattr(kb, "db_has_tables", lambda: True)
    monkeypatch.setattr(kb, "cmd_verify", lambda args: 0)
    monkeypatch.setattr(os, "chown", lambda *a, **kw: None, raising=False)

    calls = []

    def fake_run(cmd, label, extra_env=None):
        calls.append(cmd)
        if cmd[0] == "age":
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_bytes(tar_source.read_bytes())
        return ""

    monkeypatch.setattr(kb, "run", fake_run)
    args = SimpleNamespace(archive=str(archive), identity=str(identity), force=True)
    return SimpleNamespace(data_root=data_root, certs=data_root / "certs", tar_source=tar_source, args=args, calls=calls)


def test_certificat_different_est_conserve_et_avertit(env_restauration, capsys):
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT)
    (env_restauration.certs / "kikan-chain.pem").write_bytes(CHAIN_COURANT)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE, CHAIN_ARCHIVE)

    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out

    assert rc == 0
    assert (env_restauration.certs / "kikan-cert.pem").read_bytes() == CERT_ARCHIVE
    assert (env_restauration.certs / "kikan-chain.pem").read_bytes() == CHAIN_ARCHIVE
    sauvegardes_cert = list(env_restauration.certs.glob("kikan-cert.pem.avant-restauration-*"))
    sauvegardes_chain = list(env_restauration.certs.glob("kikan-chain.pem.avant-restauration-*"))
    assert len(sauvegardes_cert) == 1
    assert sauvegardes_cert[0].read_bytes() == CERT_COURANT
    assert len(sauvegardes_chain) == 1
    assert sauvegardes_chain[0].read_bytes() == CHAIN_COURANT
    assert "AVERTISSEMENT" in out
    assert sauvegardes_cert[0].name in out


def test_certificat_identique_comportement_inchange_sans_avertissement(env_restauration, capsys):
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_ARCHIVE)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out

    assert rc == 0
    assert (env_restauration.certs / "kikan-cert.pem").read_bytes() == CERT_ARCHIVE
    assert list(env_restauration.certs.glob("*.avant-restauration-*")) == []
    assert "AVERTISSEMENT" not in out


def test_aucun_certificat_courant_comportement_inchange(env_restauration, capsys):
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out

    assert rc == 0
    assert (env_restauration.certs / "kikan-cert.pem").read_bytes() == CERT_ARCHIVE
    assert list(env_restauration.certs.glob("*.avant-restauration-*")) == []
    assert "AVERTISSEMENT" not in out


def test_mise_de_cote_impossible_arrete_restauration_sans_vider_certs(env_restauration, monkeypatch, capsys):
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    def refuser_copie(src, dst, *a, **kw):
        if "avant-restauration-" in str(dst):
            raise PermissionError("Permission denied")
        raise AssertionError("Ne devrait pas copier autre chose avant la mise de cote")

    monkeypatch.setattr(kb.shutil, "copy2", refuser_copie)

    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out

    assert rc == 1
    assert "ECHEC" in out
    assert (env_restauration.certs / "kikan-cert.pem").read_bytes() == CERT_COURANT
    assert not any(c[0] == "pg_restore" for c in env_restauration.calls)
