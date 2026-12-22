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

"""Audit des dependances Python (vulnerabilites connues) via pip-audit.

Usage, depuis la racine du projet :
  docker run --rm -v "$PWD/backend/requirements.txt:/r.txt:ro" \
    -v "$PWD/tests/audit_deps.py:/a.py:ro" python:3.12-slim python /a.py
Code de sortie 1 si au moins une vulnerabilite bloquante est trouvee.
"""
from datetime import date
import json
import subprocess
import sys

REQ = "/r.txt"

# Exceptions temporaires datees : chaque entree doit porter un motif, un lien vers l'avis
# et une condition de retrait explicite.
EXCEPTIONS_DATEES = (
    {
        "paquet": "pillow",
        "identifiants": frozenset({"GHSA-rr9w-vmjp-9cg9", "CVE-2026-137940"}),
        "expiration": date(2027, 1, 15),
        "avis": "https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9",
        "motif": (
            "Faille CWE-190/SIGFPE limitee a PIL.ImageMath (division/modulo sur image mode I) : "
            "Kikan n'utilise pas ImageMath (controle bloquant dans tests/hygiene_check.py) "
            "et pillow >= 13.1.0 n'est pas encore publie sur PyPI."
        ),
        "retrait": "Des la sortie et la montee vers pillow >= 13.1.0.",
    },
)


def trouver_exception_active(nom_paquet: str, vuln: dict, aujourd_hui: date | None = None) -> dict | None:
    """Retourne l'exception datee applicable a cette vulnerabilite si elle est encore active, sinon None."""
    jour = aujourd_hui or date.today()
    paquet_norm = (nom_paquet or "").strip().lower()
    identifiants = {i for i in (vuln.get("id"), *(vuln.get("aliases") or ())) if isinstance(i, str) and i}
    for exc in EXCEPTIONS_DATEES:
        if paquet_norm != exc["paquet"].lower():
            continue
        if jour > exc["expiration"]:
            continue
        if identifiants & exc["identifiants"]:
            return exc
    return None


def analyser_rapport(data: dict, aujourd_hui: date | None = None) -> tuple[int, list[str]]:
    """Analyse le JSON de pip-audit et retourne (nb_vulnerabilites_bloquantes, lignes_journal)."""
    lignes: list[str] = []
    found = 0
    ignorees = 0
    deps = data["dependencies"]
    if not isinstance(deps, list):
        raise ValueError("format pip-audit inattendu : 'dependencies' doit etre une liste")
    for dep in deps:
        vulns = dep.get("vulns") or []
        if not vulns:
            continue
        bloquantes = []
        for v in vulns:
            exc = trouver_exception_active(dep.get("name", ""), v, aujourd_hui=aujourd_hui)
            if exc is not None:
                ignorees += 1
                lignes.append(
                    f"EXCEPTION DATEE ACTIVE ({dep['name']}=={dep['version']}, {v.get('id')}, "
                    f"jusqu'au {exc['expiration'].isoformat()}): {exc['motif']} "
                    f"({exc['avis']}) [retrait: {exc['retrait']}]"
                )
            else:
                bloquantes.append(v)
        if bloquantes:
            found += len(bloquantes)
            fixes = sorted({f for v in bloquantes for f in v.get("fix_versions", [])})
            ids = ", ".join(v.get("id", "?") for v in bloquantes)
            lignes.append(
                f"{dep['name']}=={dep['version']}: {len(bloquantes)} vulnerabilite(s) ({ids}), "
                f"versions corrigees: {fixes}"
            )
    if found:
        lignes.append(f"\n{found} vulnerabilite(s) au total.")
    elif ignorees:
        lignes.append(f"Aucune vulnerabilite bloquante ({ignorees} exception(s) datee(s) active(s)).")
    else:
        lignes.append("Aucune vulnerabilite connue.")
    return found, lignes


def main() -> int:
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "--root-user-action=ignore", "pip-audit"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [sys.executable, "-m", "pip_audit", "-r", REQ, "--progress-spinner", "off", "--format", "json"],
        capture_output=True,
        text=True,
    )
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError:
        sys.exit("pip-audit n'a pas produit de JSON :\n" + res.stdout + res.stderr)

    found, lignes = analyser_rapport(data)
    for ligne in lignes:
        print(ligne)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
