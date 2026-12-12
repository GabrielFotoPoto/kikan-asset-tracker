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

"""Registre des codes d'erreur stables (issue #539, lot L14).

Chaque routeur ou domaine declare son dictionnaire CODES (message francais -> code) dans son
propre module sous app/codes/ afin que les lots L15 a L17 avancent sans conflit.
Le code est ajoute a la reponse JSON hors /v1 seulement ; le detail francais reste inchange.
Un code ne contient jamais de valeur saisie ni d'identifiant (format strict snake_case ASCII).
"""
import ast
import functools
import importlib
import itertools
import pkgutil
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import NamedTuple

from . import codes as _paquet_codes

FORMAT_CODE = re.compile(r"^[a-z][a-z0-9_]*$")
FICHIERS_EXCLUS_AST = frozenset({"routers/api_v1.py"})


def assembler_registres(modules: Iterable[tuple[str, Mapping[str, str]]]) -> dict[str, str]:
    """Fusionne les dictionnaires CODES des modules en refusant tout conflit ou code mal forme."""
    registre: dict[str, str] = {}
    provenance: dict[str, str] = {}
    for nom_module, table in modules:
        for message, code in table.items():
            if not isinstance(message, str) or not message:
                raise ValueError(f"Message vide ou invalide dans {nom_module}")
            if not isinstance(code, str) or not FORMAT_CODE.match(code):
                raise ValueError(f"Code d'erreur invalide dans {nom_module} : {code!r}")
            existant = registre.get(message)
            if existant is not None and existant != code:
                raise ValueError(
                    f"Conflit de code pour {message!r} : {existant!r} ({provenance[message]}) vs {code!r} ({nom_module})"
                )
            registre[message] = code
            provenance[message] = nom_module
    return registre


def assembler_motifs(
    modules: Iterable[tuple[str, Iterable[tuple[re.Pattern[str], str]]]],
) -> tuple[tuple[re.Pattern[str], str], ...]:
    """Assemble et valide les couples (expression reguliere, code) optionnels des modules."""
    motifs: list[tuple[re.Pattern[str], str]] = []
    for nom_module, entrees in modules:
        for patron, code in entrees:
            if not isinstance(patron, re.Pattern):
                raise ValueError(f"Motif non compile dans {nom_module} : {patron!r}")
            if not isinstance(code, str) or not FORMAT_CODE.match(code):
                raise ValueError(f"Code d'erreur invalide dans {nom_module} : {code!r}")
            motifs.append((patron, code))
    return tuple(motifs)


def _charger_modules_codes() -> tuple[
    list[tuple[str, Mapping[str, str]]],
    list[tuple[str, Iterable[tuple[re.Pattern[str], str]]]],
]:
    trouves: list[tuple[str, Mapping[str, str]]] = []
    motifs_trouves: list[tuple[str, Iterable[tuple[re.Pattern[str], str]]]] = []
    for info in sorted(pkgutil.iter_modules(_paquet_codes.__path__), key=lambda m: m.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{_paquet_codes.__name__}.{info.name}")
        table = getattr(module, "CODES", None)
        if not isinstance(table, Mapping):
            raise ValueError(f"Le module {module.__name__} doit exposer un dictionnaire CODES")
        trouves.append((info.name, table))
        motifs_mod = getattr(module, "MOTIFS", ())
        if motifs_mod:
            motifs_trouves.append((info.name, motifs_mod))
    return trouves, motifs_trouves


_MODULES_CODES, _MODULES_MOTIFS = _charger_modules_codes()
REGISTRE: dict[str, str] = assembler_registres(_MODULES_CODES)
MOTIFS_REGISTRE: tuple[tuple[re.Pattern[str], str], ...] = assembler_motifs(_MODULES_MOTIFS)
TOUS_LES_CODES: frozenset[str] = frozenset(REGISTRE.values()) | frozenset(c for _, c in MOTIFS_REGISTRE)


def code_pour_message(message: str) -> str | None:
    """Renvoie le code stable associe a un message francais (exact ou motif), ou None s'il n'est pas enregistre."""
    if not isinstance(message, str):
        return None
    exact = REGISTRE.get(message)
    if exact is not None:
        return exact
    for patron, code in MOTIFS_REGISTRE:
        if patron.fullmatch(message):
            return code
    return None


def extraire_http_exceptions_code(source: str) -> list[tuple[int, str]]:
    """Extrait (ligne, detail) de chaque appel HTTPException(..., 'litteral') d'un code source Python."""
    arbre = ast.parse(source)
    resultats: list[tuple[int, str]] = []
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, ast.Call):
            continue
        fn = noeud.func
        nom = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
        if nom != "HTTPException":
            continue
        detail = None
        if len(noeud.args) >= 2:
            detail = noeud.args[1]
        else:
            for kw in noeud.keywords:
                if kw.arg == "detail":
                    detail = kw.value
                    break
        if isinstance(detail, ast.Constant) and isinstance(detail.value, str):
            resultats.append((noeud.lineno, detail.value))
    return sorted(resultats)


def extraire_http_exceptions_litterales(dossier_app: Path) -> list[tuple[str, int, str]]:
    """Parcourt backend/app (hors routers/api_v1.py) et liste (chemin_relatif, ligne, message)."""
    resultats: list[tuple[str, int, str]] = []
    for fichier in sorted(dossier_app.rglob("*.py")):
        relatif = fichier.relative_to(dossier_app).as_posix()
        if relatif in FICHIERS_EXCLUS_AST:
            continue
        for ligne, message in extraire_http_exceptions_code(fichier.read_text(encoding="utf-8")):
            resultats.append((relatif, ligne, message))
    return resultats


NOMS_EXCEPTIONS_A_MESSAGE = frozenset({"HTTPException", "Refus", "RefusDeRole"})

_ECHANTILLONS_FSTRING: tuple[str, ...] = ("0", "x")
_MAX_CHAMPS_FSTRING_COMBINES = 4


class OccurrenceMessage(NamedTuple):
    """Un appel HTTPException(...)/Refus(...)/RefusDeRole(...) hors /v1, et ce que le test AST en sait."""

    chemin: str
    ligne: int
    message: str | None
    est_fstring_non_couverte: bool
    raison_non_resolu: str | None
    squelette_fstring: str | None


def _alias_modules_importes(arbre: ast.AST, fichier: Path) -> dict[str, Path]:
    """Associe chaque alias local de `from . import module [as alias]` au fichier .py qu'il designe."""
    alias_modules: dict[str, Path] = {}
    for noeud in ast.iter_child_nodes(arbre):
        if not isinstance(noeud, ast.ImportFrom) or noeud.module is not None or not noeud.level:
            continue
        base = fichier.parent
        for _ in range(noeud.level - 1):
            base = base.parent
        for alias in noeud.names:
            alias_modules[alias.asname or alias.name] = base / f"{alias.name}.py"
    return alias_modules


def _resoudre_valeur_chaine(noeud: ast.AST, constantes: dict[str, str], alias_modules: dict[str, Path]) -> str | None:
    """Resout statiquement une valeur en chaine : litteral, constante de module (locale ou importee), attribut
    d'un module importe (module.CONSTANTE) ou concatenation (+) de deux valeurs elles-memes resolvables.
    None si l'expression depend d'une valeur connue seulement a l'execution."""
    if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
        return noeud.value
    if isinstance(noeud, ast.Name):
        return constantes.get(noeud.id)
    if isinstance(noeud, ast.Attribute) and isinstance(noeud.value, ast.Name):
        chemin_module = alias_modules.get(noeud.value.id)
        if chemin_module is not None:
            return _charger_constantes_module(chemin_module).get(noeud.attr)
        return None
    if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Add):
        gauche = _resoudre_valeur_chaine(noeud.left, constantes, alias_modules)
        droite = _resoudre_valeur_chaine(noeud.right, constantes, alias_modules)
        if gauche is not None and droite is not None:
            return gauche + droite
        return None
    return None


def _constantes_importees_par_nom(arbre: ast.AST, fichier: Path) -> dict[str, str]:
    """Resout les constantes importees par `from .module import NOM [as alias]`."""
    constantes: dict[str, str] = {}
    for noeud in ast.iter_child_nodes(arbre):
        if not isinstance(noeud, ast.ImportFrom) or noeud.module is None or not noeud.level:
            continue
        base = fichier.parent
        for _ in range(noeud.level - 1):
            base = base.parent
        chemin_module = base / f"{noeud.module.replace('.', '/')}.py"
        constantes_module = _charger_constantes_module(chemin_module)
        for alias in noeud.names:
            valeur = constantes_module.get(alias.name)
            if valeur is not None:
                constantes[alias.asname or alias.name] = valeur
    return constantes


def _constantes_chaines_de_module(
    arbre: ast.AST, fichier: Path, constantes_initiales: dict[str, str] | None = None
) -> dict[str, str]:
    """Constantes de module (NOM = litteral, constante importee ou concatenation resolvable), dans l'ordre du
    fichier, utilisees pour resoudre un message passe par son nom ou une concatenation."""
    constantes: dict[str, str] = dict(constantes_initiales or {})
    alias_modules = _alias_modules_importes(arbre, fichier)
    for noeud in ast.iter_child_nodes(arbre):
        if isinstance(noeud, ast.Assign) and len(noeud.targets) == 1 and isinstance(noeud.targets[0], ast.Name):
            valeur = _resoudre_valeur_chaine(noeud.value, constantes, alias_modules)
            if valeur is not None:
                constantes[noeud.targets[0].id] = valeur
    return constantes


@functools.lru_cache(maxsize=None)
def _charger_constantes_module(chemin_module: Path) -> dict[str, str]:
    """Charge (et met en cache) les constantes chaine d'un module de app/, pour resoudre module.CONSTANTE."""
    if not chemin_module.is_file():
        return {}
    arbre = ast.parse(chemin_module.read_text(encoding="utf-8"))
    constantes_importees = _constantes_importees_par_nom(arbre, chemin_module)
    return _constantes_chaines_de_module(arbre, chemin_module, constantes_importees)


def _squelette_fstring(noeud: ast.JoinedStr) -> str:
    """Squelette textuel d'une f-string : parties litterales conservees, chaque valeur dynamique remplacee par
    "{}". Stable tant que le texte autour des valeurs ne change pas ; insensible au numero de ligne."""
    morceaux: list[str] = []
    for valeur in noeud.values:
        if isinstance(valeur, ast.Constant):
            morceaux.append(valeur.value)
        elif isinstance(valeur, ast.FormattedValue):
            morceaux.append("{}")
    return "".join(morceaux)


def _candidats_fstring(noeud: ast.JoinedStr) -> list[str]:
    """Rend la f-string en remplacant chaque valeur dynamique par un echantillon ("0" ou "x"), pour toutes les
    combinaisons (bornees), afin de confronter le resultat a un MOTIFS existant sans executer le code."""
    champs = [v for v in noeud.values if isinstance(v, ast.FormattedValue)]
    if not champs:
        return [_squelette_fstring(noeud)]
    echantillons = _ECHANTILLONS_FSTRING if len(champs) <= _MAX_CHAMPS_FSTRING_COMBINES else _ECHANTILLONS_FSTRING[:1]
    candidats: list[str] = []
    for combinaison in itertools.product(echantillons, repeat=len(champs)):
        it = iter(combinaison)
        morceaux = [next(it) if isinstance(v, ast.FormattedValue) else v.value for v in noeud.values]
        candidats.append("".join(morceaux))
    return candidats


def _resoudre_fstring(noeud: ast.JoinedStr) -> str | None:
    """Renvoie un exemple rendu de la f-string reconnu par le registre (CODES ou MOTIFS), ou None si aucun
    echantillon ne correspond : la f-string reste alors signalee comme non couverte (critere 1 du lot L16b2)."""
    for candidat in _candidats_fstring(noeud):
        if code_pour_message(candidat) is not None:
            return candidat
    return None


def _raison_non_resolu(noeud: ast.AST) -> str:
    """Decrit pourquoi un message dynamique ne peut pas etre resolu statiquement, pour la liste d'attente
    nominative (critere 2 du lot L16b2) plutot que de l'ignorer silencieusement."""
    if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Mod):
        return "formatage %"
    if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Add):
        return "concatenation partielle (valeur dynamique)"
    if isinstance(noeud, ast.Call):
        fn = noeud.func
        if isinstance(fn, ast.Attribute) and fn.attr == "format":
            return "methode .format"
        if isinstance(fn, ast.Name) and fn.id == "str":
            return "conversion str(...)"
        return "appel de fonction"
    if isinstance(noeud, ast.Attribute):
        return "attribut dynamique (ex. exc.motif)"
    if isinstance(noeud, ast.Name):
        return "variable non resolue"
    return "expression non litterale"


def extraire_appels_a_message(
    source: str, fichier: Path
) -> list[tuple[int, str | None, bool, str | None, str | None]]:
    """Extrait (ligne, message_resolu, est_fstring_non_couverte, raison_non_resolu, squelette_fstring) de chaque
    HTTPException(...)/Refus(...)/RefusDeRole(...) d'un code source Python. Le message est resolu s'il est
    litteral, une constante de module (locale ou importee), une concatenation de valeurs resolvables, ou une
    f-string dont un echantillon correspond a un MOTIFS. `raison_non_resolu` documente pourquoi une expression
    dynamique (str(exc), exc.attribut, %, .format, variable non resolue) n'a pas pu etre resolue."""
    arbre = ast.parse(source)
    alias_modules = _alias_modules_importes(arbre, fichier)
    constantes = _constantes_chaines_de_module(arbre, fichier, _constantes_importees_par_nom(arbre, fichier))
    resultats: list[tuple[int, str | None, bool, str | None, str | None]] = []
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, ast.Call):
            continue
        fn = noeud.func
        nom = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
        if nom not in NOMS_EXCEPTIONS_A_MESSAGE:
            continue
        detail = None
        if len(noeud.args) >= 2:
            detail = noeud.args[1]
        else:
            cle = "detail" if nom == "HTTPException" else "message"
            for kw in noeud.keywords:
                if kw.arg == cle:
                    detail = kw.value
                    break
        if detail is None:
            continue
        if isinstance(detail, ast.JoinedStr):
            squelette = _squelette_fstring(detail)
            resolu = _resoudre_fstring(detail)
            resultats.append((noeud.lineno, resolu, resolu is None, None, squelette))
            continue
        valeur = _resoudre_valeur_chaine(detail, constantes, alias_modules)
        if valeur is not None:
            resultats.append((noeud.lineno, valeur, False, None, None))
        else:
            resultats.append((noeud.lineno, None, False, _raison_non_resolu(detail), None))
    resultats.sort(key=lambda t: t[0])
    return resultats


def extraire_appels_a_message_hors_v1(dossier_app: Path) -> list[OccurrenceMessage]:
    """Parcourt backend/app (hors routers/api_v1.py) et liste une OccurrenceMessage par HTTPException(...)/
    Refus(...)/RefusDeRole(...)."""
    resultats: list[OccurrenceMessage] = []
    for fichier in sorted(dossier_app.rglob("*.py")):
        relatif = fichier.relative_to(dossier_app).as_posix()
        if relatif in FICHIERS_EXCLUS_AST:
            continue
        for ligne, message, est_fstring, raison, squelette in extraire_appels_a_message(
            fichier.read_text(encoding="utf-8"), fichier
        ):
            resultats.append(OccurrenceMessage(relatif, ligne, message, est_fstring, raison, squelette))
    return resultats
