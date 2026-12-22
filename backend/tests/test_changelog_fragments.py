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

"""Tests des fragments de CHANGELOG, du script d'assemblage et des controles."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT_PATH = ROOT / "scripts" / "assembler_changelog.py"
HYGIENE_PATH = ROOT / "tests" / "hygiene_check.py"
REVUE_PATH = ROOT / "scripts" / "revue_mecanique.py"

NON_PUBLIE = "## [Non publi\u00e9]"
H_SECURITE = "### S\u00e9curit\u00e9"
H_CORRIGE = "### Corrig\u00e9"
H_AJOUTE = "### Ajout\u00e9"
H_MODIFIE = "### Modifi\u00e9"

CHANGELOG_BASE = (
    "# Journal des changements\n\n"
    f"{NON_PUBLIE}\n\n"
    "- **Entree existante ZZ-TEST** : conservee telle quelle.\n\n"
    "## [0.20.0] - 2026-12-20\n\n"
    f"{H_AJOUTE}\n"
    "- Ancienne entree ZZ-TEST.\n"
)


def _charger_revue_mecanique():
    spec = importlib.util.spec_from_file_location("kikan_revue_mecanique", REVUE_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _lancer_assembleur(racine: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--racine", str(racine), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _lancer_hygiene_changelog(racine: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(HYGIENE_PATH), "--check-changelog", str(racine)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _diff_fichier(chemin: str, lignes_ajoutees: list[str], *, nouveau: bool = False) -> str:
    entete = [f"diff --git a/{chemin} b/{chemin}"]
    if nouveau:
        entete.append("new file mode 100644")
        entete.append("--- /dev/null")
    else:
        entete.append(f"--- a/{chemin}")
    entete.append(f"+++ b/{chemin}")
    entete.append(f"@@ -0,0 +1,{len(lignes_ajoutees)} @@")
    for ligne in lignes_ajoutees:
        entete.append("+" + ligne)
    return "\n".join(entete) + "\n"


def test_c1_deux_pr_avec_fragments_distincts_fusionnent_sans_conflit(tmp_path: Path) -> None:
    """GIVEN deux PR avec chacune leur fragment WHEN on fusionne THEN aucun conflit git."""
    if shutil.which("git") is None:
        pytest.skip("git absent dans cet environnement minimal")

    def _git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        )

    _git("init", "-b", "main")
    _git("config", "user.name", "Test ZZ")
    _git("config", "user.email", "test@exemple.test")

    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG_BASE, encoding="utf-8")
    non_publie = tmp_path / "changelog" / "non-publie"
    non_publie.mkdir(parents=True)
    (non_publie / ".gitkeep").write_text("", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "base")

    _git("checkout", "-b", "feat/pr-alpha")
    (non_publie / "pr-alpha.md").write_text("- **Alpha ZZ-TEST** : ajout alpha.\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "feat: alpha")

    _git("checkout", "main")
    _git("checkout", "-b", "fix/pr-beta")
    (non_publie / "pr-beta.md").write_text("- **Beta ZZ-TEST** : correctif beta.\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "fix: beta")

    _git("checkout", "main")
    _git("merge", "--no-ff", "feat/pr-alpha", "-m", "merge alpha")
    merge_beta = subprocess.run(
        ["git", "merge", "--no-ff", "fix/pr-beta", "-m", "merge beta"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert merge_beta.returncode == 0, merge_beta.stderr
    assert (non_publie / "pr-alpha.md").is_file()
    assert (non_publie / "pr-beta.md").is_file()


def test_c2_assemblage_ordre_stable_retrait_et_idempotence(tmp_path: Path) -> None:
    """GIVEN des fragments valides WHEN on assemble puis rejoue THEN ordre stable, retrait et idempotence."""
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG_BASE, encoding="utf-8")
    non_publie = tmp_path / "changelog" / "non-publie"
    non_publie.mkdir(parents=True)
    (tmp_path / "changelog" / "README.md").write_text("# Fragments\n", encoding="utf-8")
    (non_publie / ".gitkeep").write_text("", encoding="utf-8")

    (non_publie / "z-direct.md").write_text(
        "- **Zeta ZZ-TEST** : entr\u00e9e directe Z.\n",
        encoding="utf-8",
    )
    (non_publie / "a-direct.md").write_text(
        "- **Alpha ZZ-TEST** : entr\u00e9e directe A.\n  - Sous-puce RGPD ZZ-TEST.\n",
        encoding="utf-8",
    )
    (non_publie / "b-secu.md").write_text(
        f"{H_SECURITE}\n- **Secu ZZ-TEST** : durcissement.\n",
        encoding="utf-8",
    )
    (non_publie / "c-ajoute.md").write_text(
        f"{H_AJOUTE}\n- **Ajout ZZ-TEST** : nouvelle fonction.\n",
        encoding="utf-8",
    )

    res1 = _lancer_assembleur(tmp_path)
    assert res1.returncode == 0, res1.stderr

    apres1 = changelog.read_text(encoding="utf-8")
    assert "- **Entree existante ZZ-TEST** : conservee telle quelle." in apres1
    assert apres1.count("- **Alpha ZZ-TEST**") == 1
    assert apres1.count("- **Zeta ZZ-TEST**") == 1
    assert apres1.count("- **Secu ZZ-TEST**") == 1
    assert apres1.count("- **Ajout ZZ-TEST**") == 1
    assert "  - Sous-puce RGPD ZZ-TEST." in apres1
    # Ordre stable : existant -> alpha -> zeta -> Securite -> Ajoute -> 0.20.0
    pos_existant = apres1.index("Entree existante ZZ-TEST")
    pos_alpha = apres1.index("Alpha ZZ-TEST")
    pos_zeta = apres1.index("Zeta ZZ-TEST")
    pos_secu = apres1.index("Secu ZZ-TEST")
    pos_ajout = apres1.index("Ajout ZZ-TEST")
    pos_v20 = apres1.index("## [0.20.0]")
    assert pos_existant < pos_alpha < pos_zeta < pos_secu < pos_ajout < pos_v20

    # Fragments retires, .gitkeep conserve
    restants = sorted(p.name for p in non_publie.iterdir())
    assert restants == [".gitkeep"]

    # Idempotence : 2e execution ne change rien octet pour octet
    octets_avant = changelog.read_bytes()
    res2 = _lancer_assembleur(tmp_path)
    assert res2.returncode == 0, res2.stderr
    assert "aucun fragment" in res2.stdout.lower()
    assert changelog.read_bytes() == octets_avant


@pytest.mark.parametrize(
    "chemin_rel, contenu",
    [
        ("changelog/non-publie/vide.md", "   \n\n"),
        ("changelog/non-publie/sans-puce.md", "Texte sans puce ZZ-TEST.\n"),
        ("changelog/non-publie/titre-interdit.md", "## Sous-titre interdit\n- Entree\n"),
        ("changelog/non-publie/section-inconnue.md", "### Divers\n- Entree ZZ-TEST\n"),
        ("changelog/non-publie/section-vide.md", f"{H_AJOUTE}\n\n"),
        ("changelog/non-publie/note.txt", "- Mauvaise extension ZZ-TEST\n"),
        ("changelog/non-publie/Majuscule.md", "- Mauvais nom ZZ-TEST\n"),
        ("changelog/intrus.md", "- Mal place a la racine changelog ZZ-TEST\n"),
        ("changelog/autre/sujet.md", "- Mauvais sous-dossier ZZ-TEST\n"),
    ],
)
def test_c3_fragment_invalide_ou_mal_place_refuse(tmp_path: Path, chemin_rel: str, contenu: str) -> None:
    """GIVEN un fragment vide, mal place ou au mauvais format THEN assembleur, hygiene et revue mecanique rouges."""
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG_BASE, encoding="utf-8")
    octets_avant = changelog.read_bytes()

    cible = tmp_path / chemin_rel
    cible.parent.mkdir(parents=True, exist_ok=True)
    cible.write_text(contenu, encoding="utf-8")

    # 1. Assembleur echoue sans rien modifier
    res_ass = _lancer_assembleur(tmp_path)
    assert res_ass.returncode != 0
    assert changelog.read_bytes() == octets_avant
    assert cible.is_file()

    # 2. Hygiene echoue
    res_hyg = _lancer_hygiene_changelog(tmp_path)
    assert res_hyg.returncode != 0, res_hyg.stdout + res_hyg.stderr

    # 3. Revue mecanique bloque
    rm = _charger_revue_mecanique()
    lignes = contenu.splitlines() or [""]
    diff = _diff_fichier(chemin_rel, lignes, nouveau=True)
    rapport = rm.analyser_pr(diff, racine=tmp_path)
    assert len(rapport.blocages) >= 1, f"Blocage attendu pour {chemin_rel}"


def test_c4_aucun_fragment_message_clair_et_rien_modifie(tmp_path: Path) -> None:
    """GIVEN aucun fragment WHEN on lance le script THEN message clair et CHANGELOG.md inchange."""
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG_BASE, encoding="utf-8")
    non_publie = tmp_path / "changelog" / "non-publie"
    non_publie.mkdir(parents=True)
    (non_publie / ".gitkeep").write_text("", encoding="utf-8")
    octets_avant = changelog.read_bytes()

    res = _lancer_assembleur(tmp_path)
    assert res.returncode == 0, res.stderr
    assert "aucun fragment" in res.stdout.lower()
    assert changelog.read_bytes() == octets_avant


def test_c5_pr_avec_fragment_valide_ou_changelog_vert(tmp_path: Path) -> None:
    """GIVEN une PR avec fragment valide ou CHANGELOG.md modifie THEN revue_mecanique et hygiene verts."""
    rm = _charger_revue_mecanique()

    # Cas A : fragment valide dans changelog/non-publie/<sujet>.md
    frag = tmp_path / "changelog" / "non-publie" / "mon-sujet.md"
    frag.parent.mkdir(parents=True)
    frag.write_text(f"{H_MODIFIE}\n- **Mon sujet ZZ-TEST** : detail.\n", encoding="utf-8")

    diff_frag = (
        _diff_fichier("backend/app/rules.py", ["X = 1"])
        + _diff_fichier(
            "changelog/non-publie/mon-sujet.md",
            [H_MODIFIE, "- **Mon sujet ZZ-TEST** : detail."],
            nouveau=True,
        )
    )
    rap_frag = rm.analyser_pr(diff_frag, racine=tmp_path)
    assert rap_frag.blocages == []
    assert [c for c in rap_frag.a_relire if c.controle == "(f) changelog-contrat"] == []

    res_hyg = _lancer_hygiene_changelog(tmp_path)
    assert res_hyg.returncode == 0, res_hyg.stdout + res_hyg.stderr

    # Cas B : PR deja ouverte modifiant CHANGELOG.md directement
    diff_direct = (
        _diff_fichier("backend/app/rules.py", ["X = 1"])
        + _diff_fichier("CHANGELOG.md", ["- **PR ouverte ZZ-TEST** : detail."])
    )
    rap_direct = rm.analyser_pr(diff_direct, racine=tmp_path)
    assert rap_direct.blocages == []
    assert [c for c in rap_direct.a_relire if c.controle == "(f) changelog-contrat"] == []


def test_c6_exiger_vide_refuse_fragment_restant_et_accepte_gitkeep(tmp_path: Path) -> None:
    """GIVEN fragment restant WHEN --exiger-vide THEN code 1 + fichier nomme + rien modifie ; GIVEN .gitkeep seul THEN code 0."""
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG_BASE, encoding="utf-8")
    octets_avant = changelog.read_bytes()

    dossier = tmp_path / "changelog" / "non-publie"
    dossier.mkdir(parents=True)
    (dossier / ".gitkeep").write_text("", encoding="utf-8")

    # Cas 1 : seulement .gitkeep -> code 0, rien modifie
    res_vide = _lancer_assembleur(tmp_path, "--exiger-vide")
    assert res_vide.returncode == 0, res_vide.stdout + res_vide.stderr
    assert changelog.read_bytes() == octets_avant

    # Cas 2 : un fragment valide restant -> code 1, fichier nomme, rien modifie
    frag = dossier / "oublie-avant-tag.md"
    frag.write_text(f"{H_AJOUTE}\n- **Entree ZZ-TEST** : oubliee.\n", encoding="utf-8")
    frag_avant = frag.read_bytes()

    res_restant = _lancer_assembleur(tmp_path, "--exiger-vide")
    assert res_restant.returncode == 1
    sortie = res_restant.stdout + res_restant.stderr
    assert "oublie-avant-tag.md" in sortie
    assert changelog.read_bytes() == octets_avant
    assert frag.is_file() and frag.read_bytes() == frag_avant

    # Cas 3 : un fragment invalide -> code 1, fichier nomme, rien modifie
    frag.unlink()
    invalide = dossier / "fragment-vide.md"
    invalide.write_text("   \n", encoding="utf-8")

    res_invalide = _lancer_assembleur(tmp_path, "--exiger-vide")
    assert res_invalide.returncode == 1
    assert "fragment-vide.md" in (res_invalide.stdout + res_invalide.stderr)
    assert changelog.read_bytes() == octets_avant
    assert invalide.is_file()
