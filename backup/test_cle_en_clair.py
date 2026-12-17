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

"""Ancienne cle de scellement en clair (issue #163, lot 1, suite) : exclue de la sauvegarde, jamais reinstallee.

Les outils externes (pg_dump, psql, age) sont remplaces par des doublures : l'archive produite reste un vrai tar.gz.

  docker run --rm --entrypoint python kikan-backup -m unittest test_cle_en_clair -v
"""
import contextlib
import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import kikan_backup as kb

MARQUEUR = "ZZ-TEST-CLE-EN-CLAIR-NE-DOIT-JAMAIS-SORTIR"
RECIPIENT = "age1" + "q" * 58
ENV = ("KIKAN_BACKUP_DATA_ROOT", "KIKAN_BACKUP_STATUS_DIR", "KIKAN_BACKUP_DEST_DIR", "KIKAN_BACKUP_WORK",
       "KIKAN_BACKUP_RECIPIENT", "KIKAN_BACKUP_ENV_FILE", "KIKAN_BACKUP_OUT", "KIKAN_BACKUP_SMB_SERVER")


def doublure_run(cmd, what, env_vars=None):
    """pg_dump, psql et age simules : le " chiffrement " est une copie, donc l'archive reste lisible par tarfile."""
    prog = cmd[0]
    if prog == "pg_dump":
        Path(cmd[cmd.index("-f") + 1]).write_bytes(b"ZZ-TEST-DUMP")
    elif prog == "age":
        source, cible = (cmd[-1], cmd[cmd.index("-o") + 1])
        Path(cible).write_bytes(Path(source).read_bytes())
    elif prog == "psql":
        return "0\n" if "count(*)" in cmd[-1] else "16.0\n"
    return ""


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        for nom in ("source", "dest", "statut", "work", "restaure", "out"):
            (self.tmp / nom).mkdir()
        self.certs = self.tmp / "source" / "certs"
        self.certs.mkdir()
        (self.certs / "kikan-cert.pem").write_text("ZZ-TEST-CERTIFICAT")
        (self.certs / "kikan-chain.pem").write_text("ZZ-TEST-CHAINE")
        (self.tmp / "source" / "archive").mkdir()
        (self.tmp / "source" / "archive" / "ZZ-TEST-DEMO-001.pdf").write_text("ZZ-TEST-PDF")
        self.env = {"KIKAN_BACKUP_DATA_ROOT": str(self.tmp / "source"), "KIKAN_BACKUP_STATUS_DIR": str(self.tmp / "statut"),
                    "KIKAN_BACKUP_DEST_DIR": str(self.tmp / "dest"), "KIKAN_BACKUP_WORK": str(self.tmp / "work"),
                    "KIKAN_BACKUP_RECIPIENT": RECIPIENT, "KIKAN_BACKUP_ENV_FILE": str(self.tmp / "absent.env"),
                    "KIKAN_BACKUP_OUT": str(self.tmp / "out")}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for nom in ("KIKAN_BACKUP_SMB_SERVER",):
            os.environ.pop(nom, None)
        mock.patch.object(kb, "run", doublure_run).start()
        self.addCleanup(mock.patch.stopall)

    def poser_cle(self):
        (self.certs / "kikan-key.pem").write_text(MARQUEUR)

    def sauvegarder(self):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            rc = kb.cmd_backup(SimpleNamespace())
        self.assertEqual(rc, 0, sortie.getvalue())
        archives = sorted(p for p in (self.tmp / "dest").iterdir() if kb.NAME_RE.match(p.name))
        return archives[-1], sortie.getvalue()

    @staticmethod
    def contenu(archive):
        with tarfile.open(archive, "r:gz") as tar:
            noms = tar.getnames()
            manifeste = json.loads(tar.extractfile("manifest.json").read())
            octets = b"".join(tar.extractfile(m).read() for m in tar.getmembers() if m.isfile())
        return noms, manifeste, octets

    def statut(self):
        return json.loads((self.tmp / "statut" / "status.json").read_text())

    def restaurer(self, archive, force=True):
        self.env2 = {"KIKAN_BACKUP_DATA_ROOT": str(self.tmp / "restaure")}
        sortie = io.StringIO()
        identite = self.tmp / "identity.txt"
        identite.write_text("ZZ-TEST-IDENTITE")
        with mock.patch.dict(os.environ, self.env2), mock.patch.object(kb, "cmd_verify", lambda a: 0), \
                mock.patch.object(kb.os, "chown", lambda *a, **k: None, create=True), contextlib.redirect_stdout(sortie):
            rc = kb.cmd_restore(SimpleNamespace(archive=str(archive), identity=str(identite), force=force))
        return rc, sortie.getvalue()


class TestSauvegarde(Base):
    def test_8_archive_et_manifeste_sans_la_cle_mais_avec_certificat_et_chaine(self):
        self.poser_cle()
        archive, _ = self.sauvegarder()
        noms, manifeste, octets = self.contenu(archive)
        self.assertNotIn("certs/kikan-key.pem", noms)
        self.assertNotIn("certs/kikan-key.pem", manifeste["fichiers"])
        self.assertNotIn(MARQUEUR.encode(), octets)
        for attendu in ("certs/kikan-cert.pem", "certs/kikan-chain.pem", "archive/ZZ-TEST-DEMO-001.pdf"):
            self.assertIn(attendu, noms)
            self.assertIn(attendu, manifeste["fichiers"])

    def test_8_empreintes_coherentes_a_la_restauration(self):
        self.poser_cle()
        archive, _ = self.sauvegarder()
        rc, sortie = self.restaurer(archive)
        self.assertEqual(rc, 0, sortie)
        restaure = self.tmp / "restaure" / "certs"
        self.assertEqual((restaure / "kikan-cert.pem").read_text(), "ZZ-TEST-CERTIFICAT")
        self.assertEqual((restaure / "kikan-chain.pem").read_text(), "ZZ-TEST-CHAINE")
        self.assertFalse((restaure / "kikan-key.pem").exists())
        self.assertNotIn("altere", sortie)

    def test_9_avertissement_sans_secret_dans_le_journal_et_le_statut(self):
        self.poser_cle()
        _, sortie = self.sauvegarder()
        self.assertIn("AVERTISSEMENT", sortie)
        self.assertIn("supprimer-clair", sortie)
        self.assertNotIn(MARQUEUR, sortie)
        statut = self.statut()
        self.assertEqual(statut["avertissement"], "cle_en_clair")
        self.assertNotIn(MARQUEUR, json.dumps(statut))
        self.assertIsNotNone(statut["dernier_succes"])

    def test_10_aucune_cle_aucun_avertissement(self):
        archive, sortie = self.sauvegarder()
        self.assertNotIn("AVERTISSEMENT", sortie)
        self.assertIsNone(self.statut()["avertissement"])
        noms, _, _ = self.contenu(archive)
        self.assertIn("certs/kikan-cert.pem", noms)

    def test_l_avertissement_disparait_apres_suppression_de_la_cle(self):
        self.poser_cle()
        self.sauvegarder()
        (self.certs / "kikan-key.pem").unlink()
        with mock.patch.object(kb, "now_utc", lambda: kb.dt.datetime(2030, 1, 1, 0, 0, 1)):
            self.sauvegarder()
        self.assertIsNone(self.statut()["avertissement"])

    def test_avertissement_ecrit_aussi_quand_la_sauvegarde_echoue(self):
        self.poser_cle()
        with mock.patch.dict(os.environ, {"KIKAN_BACKUP_RECIPIENT": "invalide"}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(kb.cmd_backup(SimpleNamespace()), 1)
        statut = self.statut()
        self.assertEqual(statut["avertissement"], "cle_en_clair")
        self.assertIsNotNone(statut["dernier_echec"])

    def test_un_avertissement_perime_est_efface_par_un_echec_sans_cle_en_clair(self):
        self.poser_cle()
        self.sauvegarder()
        self.assertEqual(self.statut()["avertissement"], "cle_en_clair")
        (self.certs / "kikan-key.pem").unlink()
        with mock.patch.dict(os.environ, {"KIKAN_BACKUP_RECIPIENT": "invalide"}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(kb.cmd_backup(SimpleNamespace()), 1)
        self.assertIsNone(self.statut()["avertissement"])

    def test_la_sauvegarde_ne_supprime_jamais_la_cle(self):
        self.poser_cle()
        self.sauvegarder()
        self.assertEqual((self.certs / "kikan-key.pem").read_text(), MARQUEUR)

    def test_un_autre_pem_est_toujours_archive(self):
        self.poser_cle()
        (self.certs / "autre.pem").write_text("ZZ-TEST-AUTRE")
        archive, _ = self.sauvegarder()
        noms, _, _ = self.contenu(archive)
        self.assertIn("certs/autre.pem", noms)

    def test_un_lien_symbolique_nomme_kikan_key_est_aussi_exclu_et_signale(self):
        cible = self.tmp / "ailleurs.pem"
        cible.write_text(MARQUEUR)
        try:
            os.symlink(cible, self.certs / "kikan-key.pem")
        except (OSError, NotImplementedError):
            self.skipTest("liens symboliques indisponibles")
        archive, sortie = self.sauvegarder()
        noms, manifeste, octets = self.contenu(archive)
        self.assertNotIn("certs/kikan-key.pem", noms)
        self.assertNotIn(MARQUEUR.encode(), octets)
        self.assertIn("AVERTISSEMENT", sortie)


class TestRestauration(Base):
    def archive_ancienne(self):
        """Archive d'avant l'issue #163 : la cle en clair est dans le manifeste et dans le tar."""
        src = self.tmp / "ancienne"
        (src / "certs").mkdir(parents=True)
        (src / "certs" / "kikan-cert.pem").write_text("ZZ-TEST-CERTIFICAT")
        (src / "certs" / "kikan-key.pem").write_text(MARQUEUR)
        (src / "db.dump").write_bytes(b"ZZ-TEST-DUMP")
        fichiers = {str(p.relative_to(src).as_posix()): {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "taille": p.stat().st_size}
                    for p in sorted(src.rglob("*")) if p.is_file()}
        (src / "manifest.json").write_text(json.dumps({"format": kb.VERSION, "cree_le": "2026-01-01T00:00:00", "postgresql": "16.0",
                                                       "fichiers": fichiers}))
        archive = self.tmp / "kikan-20260101-000000.tar.gz.age"
        with tarfile.open(archive, "w:gz") as tar:
            for p in sorted(src.iterdir()):
                tar.add(p, arcname=p.name)
        return archive

    def test_11_une_archive_ancienne_ne_reinstalle_pas_la_cle_en_clair(self):
        archive = self.archive_ancienne()
        # age -d simule : copie
        def run(cmd, what, env_vars=None):
            if cmd[0] == "age":
                Path(cmd[cmd.index("-o") + 1]).write_bytes(Path(cmd[-1]).read_bytes())
                return ""
            return doublure_run(cmd, what, env_vars)
        with mock.patch.object(kb, "run", run):
            rc, sortie = self.restaurer(archive)
        self.assertEqual(rc, 0, sortie)
        self.assertIn("AVERTISSEMENT", sortie)
        self.assertNotIn(MARQUEUR, sortie)
        restaure = self.tmp / "restaure" / "certs"
        self.assertTrue((restaure / "kikan-cert.pem").is_file())
        self.assertFalse(os.path.lexists(restaure / "kikan-key.pem"))
        self.assertFalse(any(MARQUEUR in p.read_text() for p in (self.tmp / "restaure").rglob("*") if p.is_file()))


if __name__ == "__main__":
    unittest.main()
