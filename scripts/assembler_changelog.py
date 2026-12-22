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

"""Assemble les fragments de changelog/non-publie/*.md dans CHANGELOG.md.

Usage :
  python3 scripts/assembler_changelog.py [--racine <dossier>] [--verifier]

Bibliotheque standard Python uniquement, aucun appel reseau.
Tous les fragments sont valides avant toute ecriture : en cas d'erreur,
CHANGELOG.md et les fragments restent inchanges. Sans fragment, CHANGELOG.md
n'est pas modifie (execution idempotente).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import sys

RE_NOM_FRAGMENT = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
RE_TITRE_MD = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")

H_SECURITE = "### S\u00e9curit\u00e9"
H_CORRIGE = "### Corrig\u00e9"
H_AJOUTE = "### Ajout\u00e9"
H_MODIFIE = "### Modifi\u00e9"
H_DEPRECIE = "### D\u00e9pr\u00e9ci\u00e9"
H_RETIRE = "### Retir\u00e9"

ORDRE_SECTIONS: tuple[str | None, ...] = (
    None,
    H_SECURITE,
    H_CORRIGE,
    H_AJOUTE,
    H_MODIFIE,
    H_DEPRECIE,
    H_RETIRE,
)

RANG_SECTIONS: dict[str | None, int] = {sec: idx for idx, sec in enumerate(ORDRE_SECTIONS)}

ALIAS_SECTIONS: dict[str, str] = {
    "securite": H_SECURITE,
    "s\u00e9curit\u00e9": H_SECURITE,
    "corrige": H_CORRIGE,
    "corrig\u00e9": H_CORRIGE,
    "ajoute": H_AJOUTE,
    "ajout\u00e9": H_AJOUTE,
    "modifie": H_MODIFIE,
    "modifi\u00e9": H_MODIFIE,
    "deprecie": H_DEPRECIE,
    "d\u00e9pr\u00e9ci\u00e9": H_DEPRECIE,
    "retire": H_RETIRE,
    "retir\u00e9": H_RETIRE,
}

NON_PUBLIE_TITRES: tuple[str, ...] = (
    "## [Non publi\u00e9]",
    "## Non publi\u00e9",
)


@dataclass(frozen=True)
class Fragment:
    """Un fragment de changelog valide."""

    nom: str
    chemin: Path | None
    section: str | None
    lignes: tuple[str, ...]


def valider_chemin_changelog(chemin_relatif: str) -> str | None:
    """Valide l'emplacement et le nom d'un chemin relatif sous changelog/."""
    normalise = chemin_relatif.replace("\\", "/")
    if not normalise.startswith("changelog/"):
        return None
    reste = normalise[len("changelog/") :]
    if not reste:
        return "Chemin changelog/ vide."
    if reste == "README.md":
        return None
    if reste.startswith("non-publie/"):
        sous = reste[len("non-publie/") :]
        if not sous:
            return "Chemin changelog/non-publie/ vide."
        if "/" in sous:
            return f"Sous-dossier interdit dans changelog/non-publie/ : '{sous}'."
        if sous.startswith("."):
            return None
        if not RE_NOM_FRAGMENT.match(sous):
            return (
                f"Nom ou extension de fragment invalide : '{sous}' "
                "(attendu : <sujet>.md en minuscules ASCII avec tirets)."
            )
        return None
    if "/" not in reste and reste.startswith("."):
        return None
    return (
        f"Fichier mal place dans changelog/ : '{normalise}' "
        "(attendu : changelog/non-publie/<sujet>.md ou changelog/README.md)."
    )


def valider_contenu_fragment(
    nom: str,
    texte: str,
    chemin: Path | None = None,
) -> tuple[Fragment | None, list[str]]:
    """Valide le contenu d'un fragment Markdown."""
    if texte.startswith("\ufeff"):
        texte = texte[1:]
    normalise = texte.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalise:
        return None, [f"Fragment vide : '{nom}'."]

    lignes = normalise.split("\n")
    section: str | None = None
    index = 0

    if lignes[0].startswith("### "):
        cle = lignes[0][4:].strip().lower()
        if cle not in ALIAS_SECTIONS:
            return None, [
                f"Section inconnue dans '{nom}' : '{lignes[0]}' "
                "(sections autorisees : Securite, Corrige, Ajoute, Modifie, Deprecie, Retire)."
            ]
        section = ALIAS_SECTIONS[cle]
        index = 1
        while index < len(lignes) and not lignes[index].strip():
            index += 1
    elif RE_TITRE_MD.match(lignes[0]):
        return None, [f"Titre Markdown interdit dans '{nom}' : '{lignes[0]}'."]

    entrees = lignes[index:]
    if not entrees:
        return None, [f"Fragment sans entree : '{nom}' doit contenir au moins une puce '- '."]
    if not entrees[0].startswith("- "):
        return None, [f"Format de fragment invalide : '{nom}' doit commencer par '- '."]

    for ligne in entrees:
        if RE_TITRE_MD.match(ligne):
            return None, [f"Titre Markdown interdit dans '{nom}' : '{ligne}'."]

    return Fragment(nom=nom, chemin=chemin, section=section, lignes=tuple(entrees)), []


def valider_dossier_changelog(racine: Path) -> tuple[list[Fragment], list[str]]:
    """Valide l'ensemble du dossier changelog/ et retourne les fragments tries."""
    dossier = racine / "changelog"
    if not dossier.exists():
        return [], []
    if not dossier.is_dir():
        return [], [f"Le chemin changelog n'est pas un dossier : {dossier}"]

    erreurs: list[str] = []
    fragments: list[Fragment] = []

    for entree in sorted(dossier.iterdir(), key=lambda p: p.name):
        if entree.name.startswith("."):
            continue
        if entree.is_dir():
            if entree.name != "non-publie":
                erreurs.append(
                    f"Sous-dossier inconnu dans changelog/ : '{entree.name}' "
                    "(seul 'non-publie' est autorise)."
                )
        elif entree.name != "README.md":
            erreurs.append(
                f"Fichier mal place dans changelog/ : '{entree.name}' "
                "(attendu : changelog/non-publie/<sujet>.md ou changelog/README.md)."
            )

    non_publie = dossier / "non-publie"
    if non_publie.exists():
        if not non_publie.is_dir():
            erreurs.append(f"Le chemin changelog/non-publie n'est pas un dossier : {non_publie}")
        else:
            for entree in sorted(non_publie.iterdir(), key=lambda p: p.name):
                if entree.name.startswith("."):
                    continue
                if entree.is_dir():
                    erreurs.append(f"Sous-dossier interdit dans changelog/non-publie/ : '{entree.name}'.")
                    continue
                if not RE_NOM_FRAGMENT.match(entree.name):
                    erreurs.append(
                        f"Nom ou extension de fragment invalide dans changelog/non-publie/ : '{entree.name}' "
                        "(attendu : <sujet>.md en minuscules ASCII avec tirets)."
                    )
                    continue
                try:
                    brut = entree.read_bytes().decode("utf-8")
                except (OSError, UnicodeDecodeError) as exc:
                    erreurs.append(f"Fragment '{entree.name}' illisible ou UTF-8 invalide : {exc}")
                    continue
                frag, errs = valider_contenu_fragment(entree.name, brut, chemin=entree)
                if errs:
                    erreurs.extend(errs)
                elif frag is not None:
                    fragments.append(frag)

    fragments.sort(key=lambda f: (RANG_SECTIONS[f.section], f.nom))
    return fragments, erreurs


def _fin_non_publie(lignes: list[str], debut: int) -> int:
    for i in range(debut + 1, len(lignes)):
        if lignes[i].startswith("## "):
            return i
    return len(lignes)


def _inserer_dans_lignes(lignes: list[str], debut_non_publie: int, fragments: list[Fragment]) -> None:
    par_section: dict[str | None, list[Fragment]] = {}
    for frag in fragments:
        par_section.setdefault(frag.section, []).append(frag)

    for section in ORDRE_SECTIONS:
        liste = par_section.get(section)
        if not liste:
            continue
        entrees: list[str] = []
        for frag in liste:
            entrees.extend(frag.lignes)

        fin_non_publie = _fin_non_publie(lignes, debut_non_publie)

        if section is None:
            # Inserer a la fin des puces directes sous ## [Non publie] (avant le premier ### ).
            fin_direct = fin_non_publie
            for i in range(debut_non_publie + 1, fin_non_publie):
                if lignes[i].startswith("### "):
                    fin_direct = i
                    break
            dernier_contenu = debut_non_publie
            for i in range(debut_non_publie + 1, fin_direct):
                if lignes[i].strip():
                    dernier_contenu = i
            bloc: list[str] = []
            insert_at = dernier_contenu + 1
            if dernier_contenu == debut_non_publie:
                bloc.append("")
            bloc.extend(entrees)
            lignes[insert_at:insert_at] = bloc
            apres = insert_at + len(bloc)
            if apres < len(lignes) and re.match(r"^#{2,3}\s", lignes[apres]):
                lignes.insert(apres, "")
            continue

        idx_titre = -1
        for i in range(debut_non_publie + 1, fin_non_publie):
            if lignes[i].rstrip() == section:
                idx_titre = i
        if idx_titre < 0:
            bloc = []
            if fin_non_publie > 0 and lignes[fin_non_publie - 1].strip():
                bloc.append("")
            bloc.append(section)
            bloc.append("")
            bloc.extend(entrees)
            if fin_non_publie < len(lignes):
                bloc.append("")
            lignes[fin_non_publie:fin_non_publie] = bloc
        else:
            fin_section = fin_non_publie
            for i in range(idx_titre + 1, fin_non_publie):
                if lignes[i].startswith("### "):
                    fin_section = i
                    break
            dernier_contenu = idx_titre
            for i in range(idx_titre + 1, fin_section):
                if lignes[i].strip():
                    dernier_contenu = i
            bloc = []
            insert_at = dernier_contenu + 1
            if dernier_contenu == idx_titre:
                bloc.append("")
            bloc.extend(entrees)
            lignes[insert_at:insert_at] = bloc
            apres = insert_at + len(bloc)
            if apres < len(lignes) and re.match(r"^#{2,3}\s", lignes[apres]):
                lignes.insert(apres, "")


def assembler_changelog(
    racine: Path,
    *,
    verifier_seulement: bool = False,
    exiger_vide: bool = False,
) -> tuple[int, str]:
    """Valide puis assemble les fragments de changelog/non-publie/ dans CHANGELOG.md."""
    fragments, erreurs = valider_dossier_changelog(racine)
    if erreurs:
        return 1, "\n".join(erreurs)

    if exiger_vide:
        if fragments:
            liste = "\n".join(f"- changelog/non-publie/{frag.nom}" for frag in fragments)
            return (
                1,
                "Fragments non assembles dans changelog/non-publie/ "
                "(lancer python3 scripts/assembler_changelog.py avant publication) :\n"
                + liste,
            )
        return 0, "changelog/non-publie/ est vide : pret pour la publication."

    if verifier_seulement:
        return 0, f"Fragments valides : {len(fragments)}"

    if not fragments:
        return 0, "Aucun fragment dans changelog/non-publie/ : CHANGELOG.md inchange."

    changelog = racine / "CHANGELOG.md"
    if not changelog.is_file():
        return 1, f"CHANGELOG.md introuvable : {changelog}"

    try:
        brut = changelog.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return 1, f"CHANGELOG.md illisible ou UTF-8 invalide : {exc}"

    if brut.startswith("\ufeff"):
        brut = brut[1:]
    fin_ligne = "\r\n" if "\r\n" in brut else "\n"
    normalise = brut.replace("\r\n", "\n").replace("\r", "\n")
    finit_par_nl = normalise.endswith("\n")
    lignes = normalise[:-1].split("\n") if finit_par_nl else normalise.split("\n")

    debut_non_publie = -1
    for i, ligne in enumerate(lignes):
        if ligne.rstrip() in NON_PUBLIE_TITRES:
            debut_non_publie = i
            break
    if debut_non_publie < 0:
        return 1, "Section '## [Non publie]' introuvable dans CHANGELOG.md."

    _inserer_dans_lignes(lignes, debut_non_publie, fragments)

    sortie = fin_ligne.join(lignes) + (fin_ligne if finit_par_nl else "")
    changelog.write_bytes(sortie.encode("utf-8"))

    for frag in fragments:
        if frag.chemin is not None and frag.chemin.is_file():
            frag.chemin.unlink()

    return 0, f"Fragments assembles : {len(fragments)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Assemble les fragments de changelog/non-publie/*.md dans CHANGELOG.md."
    )
    parser.add_argument(
        "--racine",
        default=str(Path(__file__).resolve().parent.parent),
        help="Racine du depot (defaut : racine du projet)",
    )
    parser.add_argument(
        "--verifier",
        action="store_true",
        help="Verifier les fragments sans modifier CHANGELOG.md ni supprimer de fichier",
    )
    parser.add_argument(
        "--exiger-vide",
        action="store_true",
        help="Echouer (code 1) s'il reste un fragment dans changelog/non-publie/ (controle pre-publication)",
    )
    args = parser.parse_args(argv)

    racine = Path(args.racine).resolve()
    if not racine.is_dir():
        print(f"Dossier introuvable : {racine}", file=sys.stderr)
        return 1

    code, message = assembler_changelog(
        racine,
        verifier_seulement=args.verifier,
        exiger_vide=args.exiger_vide,
    )
    flux = sys.stdout if code == 0 else sys.stderr
    print(message, file=flux)
    return code


if __name__ == "__main__":
    sys.exit(main())
