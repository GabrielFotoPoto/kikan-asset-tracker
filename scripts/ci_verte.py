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

"""Refuse une publication tant que la CI (ci.yml) du commit etiquete n'est pas verte (.github/workflows/release.yml).

Fait foi : le dernier passage declenche par un envoi sur main pour ce commit, termine avec succes, tous ses jobs compris.
Absent, en cours, rouge, annule, ignore ou illisible : refus (code 1). Lecture seule, par l'API GitHub (gh).
"""
import json
import os
import subprocess
import sys


def _lire_par_gh(chemin):
    sortie = subprocess.run(["gh", "api", chemin], capture_output=True, text=True, check=True).stdout
    return json.loads(sortie)


def _commit_extrait():
    return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def motif_de_refus(depot, commit, lire):
    """Retourne pourquoi la CI du commit n'autorise pas la publication, ou None si elle est verte."""
    reponse = lire(f"repos/{depot}/actions/workflows/ci.yml/runs?head_sha={commit}&event=push&branch=main&per_page=100")
    passages = [p for p in reponse["workflow_runs"]
                if (p["head_sha"], p["head_branch"], p["event"]) == (commit, "main", "push")]
    if not passages:
        return "aucun passage de la CI sur main pour ce commit"
    dernier = max(passages, key=lambda p: p["run_number"])
    if (dernier["status"], dernier["conclusion"]) != ("completed", "success"):
        return f"CI non verte : {dernier['status']} / {dernier['conclusion']}"
    detail = lire(f"repos/{depot}/actions/runs/{dernier['id']}/jobs?filter=latest&per_page=100")
    jobs = detail["jobs"]
    if not jobs or detail["total_count"] != len(jobs):
        return "liste des jobs de la CI vide ou incomplete"
    non_verts = sorted(j["name"] for j in jobs if j["conclusion"] != "success")
    if non_verts:
        return f"jobs de la CI non verts : {', '.join(non_verts)}"
    return None


def main(env=os.environ, lire=_lire_par_gh, commit=_commit_extrait):
    try:
        sha = commit()
        motif = motif_de_refus(env["GITHUB_REPOSITORY"], sha, lire)
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError) as erreur:
        motif = f"etat de la CI illisible ({type(erreur).__name__})"
    if motif:
        print(f"::error::Publication refusee : {motif}. Attendre ou relancer la CI du commit sur main, puis relancer ce workflow.")
        return 1
    print(f"CI verte pour {sha} : publication autorisee.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
