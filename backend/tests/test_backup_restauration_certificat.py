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
import datetime as dt
import hashlib
import importlib.util
import json
import os
import stat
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
    monkeypatch.setattr(os, "fchown", lambda *a, **kw: None, raising=False)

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

    def refuser_ecriture(dst, data, created):
        raise PermissionError("Permission denied")

    monkeypatch.setattr(kb, "_ecrire_copie_exclusive", refuser_ecriture)

    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out

    assert rc == 1
    assert "ECHEC" in out
    assert "Restauration refusee" in out
    assert (env_restauration.certs / "kikan-cert.pem").read_bytes() == CERT_COURANT
    assert list(env_restauration.certs.glob("*.avant-restauration-*")) == []
    assert not any(c[0] == "pg_restore" for c in env_restauration.calls)


def test_nettoyage_partiel_apres_creation_et_echec_unlink_intercepte(env_restauration, monkeypatch, capsys):
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    def echec_apres_creation(fd, buf):
        raise OSError("Disque plein")

    monkeypatch.setattr(kb.os, "write", echec_apres_creation)

    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out

    assert rc == 1
    assert "Restauration refusee" in out
    assert list(env_restauration.certs.glob("*.avant-restauration-*")) == []
    assert (env_restauration.certs / "kikan-cert.pem").read_bytes() == CERT_COURANT

    def echec_unlink(self, missing_ok=False):
        raise PermissionError("unlink interdit")

    monkeypatch.setattr(Path, "unlink", echec_unlink)
    rc2 = kb.cmd_restore(env_restauration.args)
    out2 = capsys.readouterr().out

    assert rc2 == 1
    assert "Restauration refusee" in out2
    assert "archive illisible" not in out2
    assert "kikan-cert.pem.avant-restauration-" in out2


def test_avertissement_affiche_des_mise_de_cote_meme_si_pg_restore_echoue(env_restauration, monkeypatch, capsys):
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    def fake_run_echec_pg(cmd, label, extra_env=None):
        if cmd[0] == "age":
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_bytes(env_restauration.tar_source.read_bytes())
            return ""
        raise kb.BackupError("pg_restore en echec")

    monkeypatch.setattr(kb, "run", fake_run_echec_pg)

    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out

    assert rc == 1
    assert "AVERTISSEMENT" in out
    assert len(list(env_restauration.certs.glob("kikan-cert.pem.avant-restauration-*"))) == 1


def test_rotation_limite_a_trois_copies_par_fichier(env_restauration, monkeypatch):
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)
    horodatages = [
        dt.datetime(2026, 12, 1, 10, 0, 0),
        dt.datetime(2026, 12, 2, 10, 0, 0),
        dt.datetime(2026, 12, 3, 10, 0, 0),
        dt.datetime(2026, 12, 4, 10, 0, 0),
    ]
    for idx, moment in enumerate(horodatages):
        monkeypatch.setattr(kb, "now_utc", lambda m=moment: m)
        (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT + f"-{idx}".encode())
        rc = kb.cmd_restore(env_restauration.args)
        assert rc == 0

    copies = sorted(p.name for p in env_restauration.certs.glob("kikan-cert.pem.avant-restauration-*"))
    assert copies == [
        "kikan-cert.pem.avant-restauration-20261202-100000",
        "kikan-cert.pem.avant-restauration-20261203-100000",
        "kikan-cert.pem.avant-restauration-20261204-100000",
    ]


def test_rotation_ne_supprime_jamais_la_nouvelle_copie_meme_avec_dates_futures(env_restauration, monkeypatch):
    (env_restauration.certs / "kikan-cert.pem.avant-restauration-20261201-000000").write_bytes(b"ancienne")
    (env_restauration.certs / "kikan-cert.pem.avant-restauration-20991231-000000").write_bytes(b"future-1")
    (env_restauration.certs / "kikan-cert.pem.avant-restauration-20991231-000001").write_bytes(b"future-2")
    monkeypatch.setattr(kb, "now_utc", lambda: dt.datetime(2026, 12, 17, 12, 0, 0))
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    rc = kb.cmd_restore(env_restauration.args)
    assert rc == 0

    copies = sorted(p.name for p in env_restauration.certs.glob("kikan-cert.pem.avant-restauration-*"))
    assert "kikan-cert.pem.avant-restauration-20261217-120000" in copies
    assert len(copies) == 3


def test_droits_copie_conserves_sans_mock_chmod(env_restauration):
    cert_path = env_restauration.certs / "kikan-cert.pem"
    cert_path.write_bytes(CERT_COURANT)
    if os.name == "posix":
        os.chmod(cert_path, 0o4755)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    rc = kb.cmd_restore(env_restauration.args)
    assert rc == 0

    copie = list(env_restauration.certs.glob("kikan-cert.pem.avant-restauration-*"))[0]
    assert copie.read_bytes() == CERT_COURANT
    if os.name == "posix":
        assert stat.S_IMODE(copie.stat().st_mode) == 0o640


def _try_symlink(link_path: Path, target: Path):
    try:
        link_path.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"liens symboliques indisponibles sur cette plateforme : {exc}")


def test_lien_symbolique_exterieur_et_lien_mort_refuses(env_restauration, tmp_path, capsys):
    secret_ext = tmp_path / "identity_secret.txt"
    secret_ext.write_text("AGE-SECRET-KEY-EXFILTREE")
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    # 1. Lien symbolique vers un fichier exterieur
    _try_symlink(env_restauration.certs / "kikan-cert.pem", secret_ext)
    rc = kb.cmd_restore(env_restauration.args)
    out = capsys.readouterr().out
    assert rc == 1
    assert "lien symbolique" in out
    assert list(env_restauration.certs.glob("*.avant-restauration-*")) == []
    assert not any(c[0] == "pg_restore" for c in env_restauration.calls)

    # 2. Lien symbolique mort sur kikan-chain.pem
    (env_restauration.certs / "kikan-cert.pem").unlink()
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT)
    _try_symlink(env_restauration.certs / "kikan-chain.pem", tmp_path / "inexistant.pem")
    rc2 = kb.cmd_restore(env_restauration.args)
    out2 = capsys.readouterr().out
    assert rc2 == 1
    assert "lien symbolique" in out2
    assert list(env_restauration.certs.glob("*.avant-restauration-*")) == []


def test_destination_lien_mort_est_contournee_sans_suivre_le_lien(env_restauration, tmp_path, monkeypatch):
    moment = dt.datetime(2026, 12, 17, 12, 0, 0)
    monkeypatch.setattr(kb, "now_utc", lambda: moment)
    (env_restauration.certs / "kikan-cert.pem").write_bytes(CERT_COURANT)
    _make_archive_tar_gz(env_restauration.tar_source, CERT_ARCHIVE)

    cible_hors_volume = tmp_path / "cible_hors_volume.pem"
    lien_mort = env_restauration.certs / "kikan-cert.pem.avant-restauration-20261217-120000"
    _try_symlink(lien_mort, cible_hors_volume)

    rc = kb.cmd_restore(env_restauration.args)
    assert rc == 0
    assert not cible_hors_volume.exists()
    copie_sure = env_restauration.certs / "kikan-cert.pem.avant-restauration-20261217-120000-1"
    assert copie_sure.is_file() and not copie_sure.is_symlink()
    assert copie_sure.read_bytes() == CERT_COURANT
