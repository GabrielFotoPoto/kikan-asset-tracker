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

"""Hook Claude Code PostToolUse (outils Edit, Write, MultiEdit) : signale les tirets longs.

Apres chaque ecriture d'un fichier, cherche le tiret cadratin (U+2014) et le
demi-cadratin (U+2013) et les signale avec leur numero de ligne (code de sortie 2,
message sur stderr transmis a Claude, qui corrige par le trait d'union U+002D).
Silencieux (code 0) si rien n'est trouve, si le fichier est absent, binaire,
trop gros ou exempte (`LICENSE`, `frontend/package-lock.json`, comme
`scripts/revue_mecanique.py`).

Entree : le JSON du hook sur stdin (`tool_input.file_path`).
Bibliotheque standard Python seule, aucun appel reseau.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import sys

EM_DASH = chr(0x2014)
EN_DASH = chr(0x2013)
TAILLE_MAX_OCTETS = 2_000_000
LIGNES_MAX_AFFICHEES = 10
EXEMPTES_NOM = {"LICENSE"}
EXEMPTES_SUFFIXES = ("frontend/package-lock.json",)


def est_exempte(chemin: Path) -> bool:
    posix = PurePosixPath(chemin.as_posix())
    return chemin.name in EXEMPTES_NOM or any(str(posix).endswith(s) for s in EXEMPTES_SUFFIXES)


def lire_texte(chemin: Path) -> str | None:
    try:
        if not chemin.is_file() or chemin.stat().st_size > TAILLE_MAX_OCTETS:
            return None
        brut = chemin.read_bytes()
    except OSError:
        return None
    if b"\x00" in brut:
        return None
    return brut.decode("utf-8", errors="replace")


def trouver_tirets(texte: str) -> list[tuple[int, str]]:
    """Retourne (numero de ligne, 'U+2014' ou 'U+2013') pour chaque ligne concernee."""
    trouves: list[tuple[int, str]] = []
    for numero, ligne in enumerate(texte.splitlines(), 1):
        if EM_DASH in ligne:
            trouves.append((numero, "U+2014"))
        if EN_DASH in ligne:
            trouves.append((numero, "U+2013"))
    return trouves


def message_pour(chemin: Path, trouves: list[tuple[int, str]]) -> str:
    lignes = [f"Tirets longs dans {chemin.as_posix()} : remplacer par le trait d'union '-' (U+002D)."]
    for numero, code in trouves[:LIGNES_MAX_AFFICHEES]:
        lignes.append(f"  ligne {numero} : {code}")
    if len(trouves) > LIGNES_MAX_AFFICHEES:
        lignes.append(f"  (+{len(trouves) - LIGNES_MAX_AFFICHEES} autre(s))")
    return "\n".join(lignes)


def evaluer(charge: dict) -> str:
    """Retourne le message a signaler, ou '' si le fichier est propre ou hors champ."""
    chemin_brut = str((charge.get("tool_input") or {}).get("file_path") or "")
    if not chemin_brut:
        return ""
    chemin = Path(chemin_brut)
    if not chemin.is_absolute() and charge.get("cwd"):
        chemin = Path(str(charge["cwd"])) / chemin
    if est_exempte(chemin):
        return ""
    texte = lire_texte(chemin)
    if texte is None:
        return ""
    trouves = trouver_tirets(texte)
    return message_pour(chemin, trouves) if trouves else ""


def main() -> int:
    try:
        charge = json.load(sys.stdin)
        message = evaluer(charge if isinstance(charge, dict) else {})
    except (ValueError, OSError):
        return 0
    if message:
        print(message, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
