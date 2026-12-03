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

"""Hook Claude Code PreToolUse (outil Bash) : premiere passe mecanique avant un commit ou une PR.

Declenche par `git commit` et `gh pr create` uniquement. Lance
`scripts/revue_mecanique.py` et BLOQUE la commande (code de sortie 2, rapport
sur stderr) si elle retourne 1 (tiret long ou secret evident). Silencieux
(code 0, aucune sortie) dans tous les autres cas, y compris si le controle ne
peut pas s'executer (pas de depot git, `origin/main` absent, delai depasse) :
le filet bloquant reste la CI.

- `git commit` : analyse le contenu qui va etre commite (`git diff --cached`,
  ou `git diff HEAD` avec l'option `-a`/`--all`).
- `gh pr create` : analyse `--base origin/main` (commits de la branche).
- Le texte de la commande (message de commit, titre et corps de PR) ne doit pas
  contenir de tiret cadratin ni demi-cadratin.

Entree : le JSON du hook sur stdin (`tool_name`, `tool_input.command`, `cwd`).
Bibliotheque standard Python seule, aucun appel reseau.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

EM_DASH = chr(0x2014)
EN_DASH = chr(0x2013)
BASE_PAR_DEFAUT = "origin/main"
DELAI_SECONDES = 60
SCRIPT_REVUE = Path(__file__).resolve().parent / "revue_mecanique.py"

_DEBUT_COMMANDE = r"(?:^|[;&|\n(`]|\$\()\s*"
_GIT_OPTIONS = r"(?:\s+(?:-C|-c|--git-dir|--work-tree)(?:\s+|=)\S+|\s+--[a-z-]+)*"
RE_COMMIT = re.compile(_DEBUT_COMMANDE + r"git" + _GIT_OPTIONS + r"\s+commit\b")
RE_PR_CREATE = re.compile(_DEBUT_COMMANDE + r"gh\s+pr\s+create\b")
RE_OPTION_TOUT = re.compile(r"(?:^|\s)(?:-[A-Za-z]*a[A-Za-z]*|--all)(?=\s|$)")


def detecter_action(commande: str) -> str:
    """Retourne 'commit', 'pr' ou '' selon la commande Bash."""
    if RE_PR_CREATE.search(commande):
        return "pr"
    if RE_COMMIT.search(commande):
        return "commit"
    return ""


def _git(racine: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=racine, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=DELAI_SECONDES,
    )


def racine_du_depot(cwd: str) -> Path | None:
    res = _git(Path(cwd), "rev-parse", "--show-toplevel")
    if res.returncode != 0 or not res.stdout.strip():
        return None
    return Path(res.stdout.strip())


def reference_existe(racine: Path, reference: str) -> bool:
    return _git(racine, "rev-parse", "--verify", "--quiet", reference + "^{commit}").returncode == 0


def executer_revue(racine: Path, arguments: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT_REVUE), "--racine", str(racine), *arguments],
        cwd=racine, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=DELAI_SECONDES,
    )


def revue_du_commit(racine: Path, commande: str) -> subprocess.CompletedProcess | None:
    cible = ["HEAD"] if RE_OPTION_TOUT.search(commande) else ["--cached"]
    diff = _git(racine, "diff", "--unified=0", "--no-color", *cible)
    if diff.returncode != 0 or not diff.stdout.strip():
        return None
    with tempfile.TemporaryDirectory() as dossier:
        fichier = Path(dossier) / "commit.diff"
        fichier.write_text(diff.stdout, encoding="utf-8")
        return executer_revue(racine, ["--diff-fichier", str(fichier)])


def revue_de_la_pr(racine: Path) -> subprocess.CompletedProcess | None:
    if not reference_existe(racine, BASE_PAR_DEFAUT):
        return None
    return executer_revue(racine, ["--base", BASE_PAR_DEFAUT])


def verifier_texte_commande(commande: str) -> str:
    if EM_DASH in commande or EN_DASH in commande:
        return (
            "Tiret cadratin ou demi-cadratin dans la commande (message de commit, titre ou corps de PR) : "
            "remplacer par le trait d'union '-' (U+002D)."
        )
    return ""


def evaluer(charge: dict) -> str:
    """Retourne le message de blocage, ou '' si la commande peut continuer."""
    if charge.get("tool_name") != "Bash":
        return ""
    commande = str((charge.get("tool_input") or {}).get("command") or "")
    action = detecter_action(commande)
    if not action:
        return ""
    message = verifier_texte_commande(commande)
    if message:
        return message
    racine = racine_du_depot(str(charge.get("cwd") or "."))
    if racine is None or not SCRIPT_REVUE.is_file():
        return ""
    resultat = revue_du_commit(racine, commande) if action == "commit" else revue_de_la_pr(racine)
    if resultat is None or resultat.returncode != 1:
        return ""
    return "Premiere passe mecanique : blocage (scripts/revue_mecanique.py code 1). Corriger avant de continuer.\n\n" + resultat.stdout


def main() -> int:
    try:
        charge = json.load(sys.stdin)
        message = evaluer(charge if isinstance(charge, dict) else {})
    except (ValueError, OSError, subprocess.SubprocessError):
        return 0
    if message:
        print(message, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
