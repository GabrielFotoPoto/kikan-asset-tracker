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

"""Tests de l'exception datee pillow (GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940) et de la garde ImageMath."""
from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
AUDIT_DEPS_PATH = ROOT / "tests" / "audit_deps.py"
HYGIENE_CHECK_PATH = ROOT / "tests" / "hygiene_check.py"


def _charger_audit_deps():
    spec = importlib.util.spec_from_file_location("kikan_audit_deps", AUDIT_DEPS_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rapport(nom: str, version: str, vuln_id: str, aliases: list[str] | None = None) -> dict:
    return {
        "dependencies": [
            {
                "name": nom,
                "version": version,
                "vulns": [
                    {
                        "id": vuln_id,
                        "fix_versions": [],
                        "aliases": aliases or [],
                    }
                ],
            }
        ]
    }


@pytest.mark.parametrize("paquet", ["pillow", "Pillow", "PILLOW"])
@pytest.mark.parametrize(
    "vuln_id, aliases",
    [
        ("CVE-2026-137940", ["GHSA-rr9w-vmjp-9cg9"]),
        ("GHSA-rr9w-vmjp-9cg9", []),
        ("CVE-2026-137940", []),
    ],
)
@pytest.mark.parametrize("jour", [date(2026, 12, 22), date(2027, 1, 15)])
def test_exception_pillow_active_avant_ou_a_lecheance(paquet, vuln_id, aliases, jour):
    """C1 : GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940 sur pillow <= 2027-01-15 = vert et tracee."""
    mod = _charger_audit_deps()
    found, lignes = mod.analyser_rapport(_rapport(paquet, "13.0.0", vuln_id, aliases), aujourd_hui=jour)
    sortie = "\n".join(lignes)
    assert found == 0
    assert "EXCEPTION DATEE ACTIVE" in sortie
    assert vuln_id in sortie
    assert "2027-01-15" in sortie
    assert "https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9" in sortie


@pytest.mark.parametrize(
    "vuln_id, aliases",
    [
        ("CVE-2026-137940", ["GHSA-rr9w-vmjp-9cg9"]),
        ("GHSA-rr9w-vmjp-9cg9", []),
    ],
)
def test_exception_pillow_expiree_le_lendemain(vuln_id, aliases):
    """C2 : le 2027-01-16, l'exception est expiree et la faille devient bloquante (rouge)."""
    mod = _charger_audit_deps()
    found, lignes = mod.analyser_rapport(
        _rapport("pillow", "13.0.0", vuln_id, aliases),
        aujourd_hui=date(2027, 1, 16),
    )
    sortie = "\n".join(lignes)
    assert found == 1
    assert "EXCEPTION DATEE ACTIVE" not in sortie
    assert "pillow==13.0.0" in sortie


@pytest.mark.parametrize(
    "paquet, version, vuln_id",
    [
        ("pillow", "13.0.0", "GHSA-0000-0000-0000"),
        ("pillow", "13.0.0", "CVE-2026-999999"),
        ("fastapi", "0.168.0", "CVE-2026-888888"),
    ],
)
def test_autre_faille_sur_pillow_ou_autre_paquet_reste_bloquante(paquet, version, vuln_id):
    """C3 : toute autre faille sur pillow ou un autre paquet reste rouge."""
    mod = _charger_audit_deps()
    found, lignes = mod.analyser_rapport(
        _rapport(paquet, version, vuln_id, []),
        aujourd_hui=date(2026, 12, 22),
    )
    assert found == 1
    assert "EXCEPTION DATEE ACTIVE" not in "\n".join(lignes)


@pytest.mark.parametrize("vuln_id", ["GHSA-rr9w-vmjp-9cg9", "CVE-2026-137940"])
def test_meme_identifiant_sur_autre_paquet_reste_bloquant(vuln_id):
    """C4 : le meme identifiant sur un paquet autre que pillow reste rouge."""
    mod = _charger_audit_deps()
    found, lignes = mod.analyser_rapport(
        _rapport("pypdf", "7.3.1", vuln_id, []),
        aujourd_hui=date(2026, 12, 22),
    )
    assert found == 1
    assert "EXCEPTION DATEE ACTIVE" not in "\n".join(lignes)


@pytest.mark.parametrize(
    "chemin_relatif, contenu",
    [
        ("backend/app/faux_image.py", "from PIL import ImageMath\n"),
        ("converter/server.py", "import PIL.ImageMath\n"),
    ],
)
def test_garde_imagemath_echoue_si_present_dans_le_code(tmp_path, chemin_relatif, contenu):
    """C5 : ImageMath dans le code source applicatif fait echouer hygiene_check.py."""
    cible = tmp_path / chemin_relatif
    cible.parent.mkdir(parents=True, exist_ok=True)
    cible.write_text(contenu, encoding="utf-8")

    res = subprocess.run(
        [sys.executable, str(HYGIENE_CHECK_PATH), "--check-imagemath", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 1
    assert chemin_relatif in res.stdout


def test_garde_imagemath_ignore_tests_et_hygiene_check(tmp_path):
    """C5 (non-faux-positif) : les tests et hygiene_check.py ne declenchent pas la garde."""
    for rel in ("tests/hygiene_check.py", "backend/tests/test_ex.py", "backend/app/ok.py"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        contenu = "from PIL import ImageMath\n" if rel != "backend/app/ok.py" else "from PIL import Image\n"
        p.write_text(contenu, encoding="utf-8")

    res = subprocess.run(
        [sys.executable, str(HYGIENE_CHECK_PATH), "--check-imagemath", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert "PASS" in res.stdout


def test_json_sans_cle_dependencies_echoue():
    mod = _charger_audit_deps()
    with pytest.raises((KeyError, ValueError)):
        mod.analyser_rapport({}, aujourd_hui=date(2026, 12, 22))
    with pytest.raises((KeyError, ValueError)):
        mod.analyser_rapport({"dependencies": None}, aujourd_hui=date(2026, 12, 22))
