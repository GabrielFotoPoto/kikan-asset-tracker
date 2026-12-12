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
import importlib
import pkgutil
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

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


def _charger_modules_codes() -> list[tuple[str, Mapping[str, str]]]:
    trouves: list[tuple[str, Mapping[str, str]]] = []
    for info in sorted(pkgutil.iter_modules(_paquet_codes.__path__), key=lambda m: m.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{_paquet_codes.__name__}.{info.name}")
        table = getattr(module, "CODES", None)
        if not isinstance(table, Mapping):
            raise ValueError(f"Le module {module.__name__} doit exposer un dictionnaire CODES")
        trouves.append((info.name, table))
    return trouves


REGISTRE: dict[str, str] = assembler_registres(_charger_modules_codes())


def code_pour_message(message: str) -> str | None:
    """Renvoie le code stable associe a un message francais exact, ou None s'il n'est pas enregistre."""
    if not isinstance(message, str):
        return None
    return REGISTRE.get(message)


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
