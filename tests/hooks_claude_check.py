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

"""Tests des hooks Claude Code (scripts/hook_claude_*.py), stdlib seule, ASCII strict.

Chaque hook est lance comme par Claude Code : un processus, le JSON de l'appel
sur stdin, le code de sortie et stderr observes. Les depots git sont crees dans
un dossier temporaire (donnees fictives, aucun reseau, aucun acces a la pile Docker).

  python3 tests/hooks_claude_check.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
HOOK_COMMIT = ROOT / "scripts" / "hook_claude_avant_commit.py"
HOOK_TIRETS = ROOT / "scripts" / "hook_claude_tirets_longs.py"

EM = chr(0x2014)
EN = chr(0x2013)
# Cle AWS fictive de la documentation AWS, assemblee pour ne pas figurer en clair dans le depot.
FAUSSE_CLE_AWS = "AKIA" + "IOSFODNN7EXAMPLE"


def lancer(script: Path, charge: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script)], input=json.dumps(charge), capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=120,
    )


def git(cwd: Path, *args: str) -> None:
    env = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@exemple.test",
               GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@exemple.test")
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=env)


def bash(commande: str, cwd: Path) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": commande}, "cwd": str(cwd)}


class HookAvantCommit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.depot = Path(self._tmp.name)
        git(self.depot, "init", "-q")
        (self.depot / "base.txt").write_text("base\n", encoding="utf-8")
        git(self.depot, "add", "base.txt")
        git(self.depot, "commit", "-q", "-m", "base")
        git(self.depot, "update-ref", "refs/remotes/origin/main", "HEAD")

    def tearDown(self):
        self._tmp.cleanup()

    def stage(self, nom: str, contenu: str) -> None:
        (self.depot / nom).write_text(contenu, encoding="utf-8")
        git(self.depot, "add", nom)

    def test_commit_propre_silencieux(self):
        self.stage("note.md", "Un texte avec un trait d'union - simple.\n")
        res = lancer(HOOK_COMMIT, bash('git commit -m "docs: note"', self.depot))
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, "", ""))

    def test_commit_avec_tiret_long_bloque_avec_ligne(self):
        self.stage("note.md", "ligne 1\nligne 2 " + EM + " tiret\n")
        res = lancer(HOOK_COMMIT, bash('git commit -m "docs: note"', self.depot))
        self.assertEqual(res.returncode, 2)
        self.assertIn("note.md:2", res.stderr)

    def test_commit_avec_secret_evident_bloque(self):
        self.stage("config.txt", "cle = " + FAUSSE_CLE_AWS + "\n")
        res = lancer(HOOK_COMMIT, bash("git commit -m ajout", self.depot))
        self.assertEqual(res.returncode, 2)
        self.assertIn("config.txt", res.stderr)

    def test_commande_hors_perimetre_ignoree_meme_avec_diff_fautif(self):
        self.stage("note.md", "ligne " + EM + "\n")
        for commande in ("git status", "git add -A", "git log --oneline", "ls"):
            res = lancer(HOOK_COMMIT, bash(commande, self.depot))
            self.assertEqual((res.returncode, res.stderr), (0, ""), commande)

    def test_commit_option_a_analyse_les_modifications_non_indexees(self):
        (self.depot / "base.txt").write_text("base " + EN + " modifie\n", encoding="utf-8")
        res = lancer(HOOK_COMMIT, bash('git commit -am "fix"', self.depot))
        self.assertEqual(res.returncode, 2)
        res = lancer(HOOK_COMMIT, bash('git commit -m "fix"', self.depot))
        self.assertEqual(res.returncode, 0)

    def test_commit_enchaine_apres_add(self):
        self.stage("note.md", "ligne " + EM + "\n")
        res = lancer(HOOK_COMMIT, bash('git add note.md && git commit -m "x"', self.depot))
        self.assertEqual(res.returncode, 2)

    def test_tiret_long_dans_le_message_de_commit(self):
        self.stage("note.md", "propre\n")
        res = lancer(HOOK_COMMIT, bash('git commit -m "docs ' + EM + ' note"', self.depot))
        self.assertEqual(res.returncode, 2)
        self.assertIn("message de commit", res.stderr)

    def test_pr_create_analyse_les_commits_de_la_branche(self):
        git(self.depot, "checkout", "-q", "-b", "feat/x")
        self.stage("note.md", "ligne " + EM + "\n")
        git(self.depot, "commit", "-q", "-m", "docs: note")
        res = lancer(HOOK_COMMIT, bash('gh pr create --title "docs" --body "ok"', self.depot))
        self.assertEqual(res.returncode, 2)
        self.assertIn("note.md", res.stderr)

    def test_pr_create_propre_silencieux(self):
        git(self.depot, "checkout", "-q", "-b", "feat/x")
        self.stage("note.md", "propre\n")
        git(self.depot, "commit", "-q", "-m", "docs: note")
        res = lancer(HOOK_COMMIT, bash('gh pr create --title "docs" --body "ok"', self.depot))
        self.assertEqual((res.returncode, res.stderr), (0, ""))

    def test_pr_create_sans_origin_main_silencieux(self):
        git(self.depot, "update-ref", "-d", "refs/remotes/origin/main")
        res = lancer(HOOK_COMMIT, bash('gh pr create --title "docs"', self.depot))
        self.assertEqual((res.returncode, res.stderr), (0, ""))

    def test_hors_depot_git_silencieux(self):
        with tempfile.TemporaryDirectory() as autre:
            res = lancer(HOOK_COMMIT, bash("git commit -m x", Path(autre)))
        self.assertEqual((res.returncode, res.stderr), (0, ""))

    def test_autres_outils_et_entrees_invalides_silencieux(self):
        res = lancer(HOOK_COMMIT, {"tool_name": "Edit", "tool_input": {"file_path": "x"}})
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        res = subprocess.run([sys.executable, str(HOOK_COMMIT)], input="pas du json", capture_output=True, text=True)
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        res = subprocess.run([sys.executable, str(HOOK_COMMIT)], input="", capture_output=True, text=True)
        self.assertEqual((res.returncode, res.stderr), (0, ""))


class HookTiretsLongs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dossier = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def ecrire(self, nom: str, contenu: bytes | str) -> Path:
        chemin = self.dossier / nom
        chemin.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(contenu, str):
            contenu = contenu.encode("utf-8")
        chemin.write_bytes(contenu)
        return chemin

    def appel(self, chemin: Path, outil: str = "Write") -> subprocess.CompletedProcess:
        return lancer(HOOK_TIRETS, {"tool_name": outil, "tool_input": {"file_path": str(chemin)}})

    def test_fichier_propre_silencieux(self):
        res = self.appel(self.ecrire("a.md", "rien a signaler - ici\n"))
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, "", ""))

    def test_signale_cadratin_et_demi_cadratin_avec_numero_de_ligne(self):
        chemin = self.ecrire("a.md", "ok\nun " + EM + " cadratin\nok\nun " + EN + " demi\n")
        res = self.appel(chemin, "Edit")
        self.assertEqual(res.returncode, 2)
        self.assertIn("ligne 2 : U+2014", res.stderr)
        self.assertIn("ligne 4 : U+2013", res.stderr)
        self.assertNotIn("ligne 1", res.stderr)

    def test_ligne_avec_les_deux_signalee_deux_fois(self):
        res = self.appel(self.ecrire("a.md", EM + EN + "\n"))
        self.assertIn("ligne 1 : U+2014", res.stderr)
        self.assertIn("ligne 1 : U+2013", res.stderr)

    def test_affichage_borne_a_dix_lignes(self):
        res = self.appel(self.ecrire("a.md", (EM + "\n") * 25))
        self.assertEqual(res.returncode, 2)
        self.assertIn("ligne 10 :", res.stderr)
        self.assertNotIn("ligne 11 :", res.stderr)
        self.assertIn("+15 autre(s)", res.stderr)

    def test_fichiers_exemptes_ignores(self):
        for nom in ("LICENSE", "frontend/package-lock.json"):
            res = self.appel(self.ecrire(nom, "texte " + EM + "\n"))
            self.assertEqual((res.returncode, res.stderr), (0, ""), nom)

    def test_fichier_binaire_ou_absent_ou_dossier_ignores(self):
        res = self.appel(self.ecrire("a.bin", b"\x00\x01" + EM.encode("utf-8")))
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        res = self.appel(self.dossier / "absent.md")
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        res = self.appel(self.dossier)
        self.assertEqual((res.returncode, res.stderr), (0, ""))

    def test_chemin_relatif_resolu_depuis_cwd(self):
        self.ecrire("sous/a.md", "x " + EM + "\n")
        res = lancer(HOOK_TIRETS, {"tool_input": {"file_path": "sous/a.md"}, "cwd": str(self.dossier)})
        self.assertEqual(res.returncode, 2)

    def test_entrees_invalides_silencieuses(self):
        for entree in ("pas du json", "", "[]", json.dumps({"tool_input": {}}), json.dumps({})):
            res = subprocess.run([sys.executable, str(HOOK_TIRETS)], input=entree, capture_output=True, text=True)
            self.assertEqual((res.returncode, res.stderr), (0, ""), entree)


class HooksSource(unittest.TestCase):
    def test_scripts_en_ascii_strict(self):
        for script in (HOOK_COMMIT, HOOK_TIRETS):
            self.assertTrue(script.read_text(encoding="utf-8").isascii(), script.name)


if __name__ == "__main__":
    unittest.main(verbosity=1)
