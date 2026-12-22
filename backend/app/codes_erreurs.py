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
FICHIERS_EXCLUS_AST = frozenset({"routers/api_v1.py", "nul_v1.py"})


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
_PROFONDEUR_MAX_SUIVI_RETOURS = 6


class OccurrenceMessage(NamedTuple):
    """Un appel HTTPException(...)/Refus(...)/RefusDeRole(...) hors /v1, et ce que le test AST en sait."""

    chemin: str
    ligne: int
    message: str | None
    est_fstring_non_couverte: bool
    raison_non_resolu: str | None
    squelette_fstring: str | None
    relais_couvert: bool = False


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


def _alias_fonctions_importees(arbre: ast.AST, fichier: Path) -> dict[str, Path]:
    """Associe chaque alias local de `from .module import fonction [as alias]` au fichier .py qui definit la
    fonction. Limite assumee (aucune occurrence actuelle ne la viole) : la fonction garde son nom d'origine dans
    le fichier cible, meme si elle est importee sous un alias local different."""
    alias: dict[str, Path] = {}
    for noeud in ast.iter_child_nodes(arbre):
        if not isinstance(noeud, ast.ImportFrom) or noeud.module is None or not noeud.level:
            continue
        base = fichier.parent
        for _ in range(noeud.level - 1):
            base = base.parent
        chemin_module = base / f"{noeud.module.replace('.', '/')}.py"
        for alias_import in noeud.names:
            alias[alias_import.asname or alias_import.name] = chemin_module
    return alias


def _noms_type_exception(type_noeud: ast.AST | None) -> set[str]:
    """Noms d'exception references par le type d'un `except` (Name, Attribute du type module.Exc, ou Tuple)."""
    if isinstance(type_noeud, ast.Name):
        return {type_noeud.id}
    if isinstance(type_noeud, ast.Attribute):
        return {type_noeud.attr}
    if isinstance(type_noeud, ast.Tuple):
        noms: set[str] = set()
        for elt in type_noeud.elts:
            noms |= _noms_type_exception(elt)
        return noms
    return set()


def _est_relais_pur(detail: ast.AST, relais_actifs: frozenset[str]) -> bool:
    """M1 : vrai si `detail` relaie directement un attribut (ou `str(...)` d'un attribut) de la variable d'une
    exception capturee par un `except Refus/RefusDeRole/HTTPException as <variable>` englobant. Un relais pur
    n'introduit aucun nouveau message : la source (tout `Refus(...)`/`HTTPException(...)`/`RefusDeRole(...)`
    litteral du depot) est deja controlee ailleurs par ce meme test AST."""
    cible = detail
    if (
        isinstance(cible, ast.Call)
        and isinstance(cible.func, ast.Name)
        and cible.func.id == "str"
        and len(cible.args) == 1
        and not cible.keywords
    ):
        cible = cible.args[0]
    return isinstance(cible, ast.Attribute) and isinstance(cible.value, ast.Name) and cible.value.id in relais_actifs


def _parcourir_sans_imbrication(noeud: ast.AST):
    """Descendants de `noeud`, sans entrer dans une fonction, une lambda ou une classe imbriquee (portee propre,
    non melangee avec celle de l'appelant)."""
    for enfant in ast.iter_child_nodes(noeud):
        if isinstance(enfant, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        yield enfant
        yield from _parcourir_sans_imbrication(enfant)


def _dicts_chaines_de_module(
    arbre: ast.AST, constantes: dict[str, str], alias_modules: dict[str, Path]
) -> dict[str, list[str]]:
    """Dictionnaires de module (NOM = {cle: chaine_resolvable, ...}) dont toutes les valeurs sont resolubles."""
    dicts: dict[str, list[str]] = {}
    for noeud in ast.iter_child_nodes(arbre):
        if not (isinstance(noeud, ast.Assign) and len(noeud.targets) == 1 and isinstance(noeud.targets[0], ast.Name)):
            continue
        if not isinstance(noeud.value, ast.Dict) or not noeud.value.values or any(k is None for k in noeud.value.keys):
            continue
        valeurs: list[str] = []
        complet = True
        for val_noeud in noeud.value.values:
            resolue = _resoudre_valeur_chaine(val_noeud, constantes, alias_modules)
            if resolue is None:
                complet = False
                break
            valeurs.append(resolue)
        if complet:
            dicts[noeud.targets[0].id] = valeurs
    return dicts


def _noms_locaux_fonction(fonction: ast.FunctionDef | ast.AsyncFunctionDef) -> frozenset[str]:
    """Parametres et variables locales assignees dans la fonction (masquent un dict de module homonyme)."""
    args = fonction.args
    noms = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    if args.vararg:
        noms.add(args.vararg.arg)
    if args.kwarg:
        noms.add(args.kwarg.arg)
    for noeud in _parcourir_sans_imbrication(fonction):
        if isinstance(noeud, ast.Name) and isinstance(noeud.ctx, ast.Store):
            noms.add(noeud.id)
    return frozenset(noms)


def _resoudre_candidats(
    noeud: ast.AST,
    constantes: dict[str, str],
    alias_modules: dict[str, Path],
    alias_fonctions: dict[str, Path],
    locales: dict[str, ast.AST],
    dicts: dict[str, list[str]],
    noms_locaux: frozenset[str],
    profondeur: int,
    visites: frozenset[tuple[Path, str]],
) -> list[str | None] | None:
    """M2 : resout une expression en la liste de TOUS ses messages candidats (None si la branche ne produit pas
    de message), en suivant en plus de `_resoudre_valeur_chaine` : une variable locale affectee une seule fois
    dans la fonction (`locales`), un `if/else` (les deux branches), un `or`, une f-string couverte par MOTIFS,
    un dict de module (`DICT.get(...)`) et un appel a une fonction du depot (tous ses `return`, recursivement).
    None si une partie de l'expression reste dynamique a l'execution."""
    if profondeur > _PROFONDEUR_MAX_SUIVI_RETOURS:
        return None
    if isinstance(noeud, ast.JoinedStr):
        resolu = _resoudre_fstring(noeud)
        return [resolu] if resolu is not None else None
    if isinstance(noeud, ast.Constant):
        if noeud.value is None:
            return [None]
        return [noeud.value] if isinstance(noeud.value, str) else None
    if isinstance(noeud, ast.Name):
        if noeud.id in locales:
            return _resoudre_candidats(
                locales[noeud.id],
                constantes,
                alias_modules,
                alias_fonctions,
                locales,
                dicts,
                noms_locaux,
                profondeur + 1,
                visites,
            )
        valeur = constantes.get(noeud.id)
        return [valeur] if valeur is not None else None
    if isinstance(noeud, ast.Attribute) and isinstance(noeud.value, ast.Name):
        chemin_module = alias_modules.get(noeud.value.id)
        if chemin_module is None:
            return None
        valeur = _charger_constantes_module(chemin_module).get(noeud.attr)
        return [valeur] if valeur is not None else None
    if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Add):
        gauche = _resoudre_candidats(
            noeud.left, constantes, alias_modules, alias_fonctions, locales, dicts, noms_locaux, profondeur + 1, visites
        )
        droite = _resoudre_candidats(
            noeud.right, constantes, alias_modules, alias_fonctions, locales, dicts, noms_locaux, profondeur + 1, visites
        )
        if gauche is None or droite is None:
            return None
        resultats: list[str | None] = []
        for g in gauche:
            for d in droite:
                if g is None or d is None:
                    return None
                resultats.append(g + d)
        return resultats
    if isinstance(noeud, ast.BoolOp) and isinstance(noeud.op, ast.Or):
        combines: list[str | None] = []
        for idx, terme in enumerate(noeud.values):
            sous = _resoudre_candidats(
                terme, constantes, alias_modules, alias_fonctions, locales, dicts, noms_locaux, profondeur + 1, visites
            )
            if sous is None:
                return None
            if idx < len(noeud.values) - 1:
                combines.extend(c for c in sous if c is not None)
            else:
                combines.extend(sous)
        return combines
    if isinstance(noeud, ast.IfExp):
        corps = _resoudre_candidats(
            noeud.body, constantes, alias_modules, alias_fonctions, locales, dicts, noms_locaux, profondeur + 1, visites
        )
        sinon = _resoudre_candidats(
            noeud.orelse, constantes, alias_modules, alias_fonctions, locales, dicts, noms_locaux, profondeur + 1, visites
        )
        if corps is None or sinon is None:
            return None
        return corps + sinon
    if isinstance(noeud, ast.Call):
        fn = noeud.func
        if (
            isinstance(fn, ast.Attribute)
            and fn.attr == "get"
            and isinstance(fn.value, ast.Name)
            and fn.value.id in dicts
            and fn.value.id not in locales
            and fn.value.id not in noms_locaux
        ):
            defaut_noeud: ast.AST | None = noeud.args[1] if len(noeud.args) >= 2 else None
            if defaut_noeud is None:
                for kw in noeud.keywords:
                    if kw.arg == "default":
                        defaut_noeud = kw.value
                        break
            if defaut_noeud is None:
                return [*dicts[fn.value.id], None]
            defaut_candidats = _resoudre_candidats(
                defaut_noeud,
                constantes,
                alias_modules,
                alias_fonctions,
                locales,
                dicts,
                noms_locaux,
                profondeur + 1,
                visites,
            )
            if defaut_candidats is None:
                return None
            return [*dicts[fn.value.id], *defaut_candidats]
        chemin_cible: Path | None = None
        nom_cible: str | None = None
        if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
            chemin_cible = alias_modules.get(fn.value.id)
            nom_cible = fn.attr
        elif isinstance(fn, ast.Name) and fn.id in alias_fonctions:
            chemin_cible = alias_fonctions[fn.id]
            nom_cible = fn.id
        if chemin_cible is None or nom_cible is None:
            return None
        cle_visite = (chemin_cible, nom_cible)
        if cle_visite in visites:
            return None
        return _candidats_retours_fonction(chemin_cible, nom_cible, profondeur + 1, visites | {cle_visite})
    return None


def _candidats_retours_fonction(
    chemin_module: Path, nom_fonction: str, profondeur: int, visites: frozenset[tuple[Path, str]]
) -> list[str | None] | None:
    """Tous les messages candidats des `return` d'une fonction du depot (None si un seul `return` reste
    dynamique : la fonction entiere n'est alors pas prouvee, par prudence)."""
    if not chemin_module.is_file():
        return None
    arbre = ast.parse(chemin_module.read_text(encoding="utf-8"))
    fonction = next(
        (
            n
            for n in ast.iter_child_nodes(arbre)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == nom_fonction
        ),
        None,
    )
    if fonction is None:
        return None
    constantes = _constantes_chaines_de_module(arbre, chemin_module, _constantes_importees_par_nom(arbre, chemin_module))
    alias_modules = _alias_modules_importes(arbre, chemin_module)
    alias_fonctions = _alias_fonctions_importees(arbre, chemin_module)
    dicts = _dicts_chaines_de_module(arbre, constantes, alias_modules)
    noms_locaux = _noms_locaux_fonction(fonction)
    locales: dict[str, ast.AST] = {}
    for stmt in fonction.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            locales[stmt.targets[0].id] = stmt.value
    candidats: list[str | None] = []
    for noeud in _parcourir_sans_imbrication(fonction):
        if not isinstance(noeud, ast.Return):
            continue
        if noeud.value is None:
            candidats.append(None)
            continue
        sous = _resoudre_candidats(
            noeud.value, constantes, alias_modules, alias_fonctions, locales, dicts, noms_locaux, profondeur, visites
        )
        if sous is None:
            return None
        candidats.extend(sous)
    return candidats or None


def extraire_appels_a_message(
    source: str, fichier: Path
) -> list[tuple[int, str | None, bool, str | None, str | None, bool]]:
    """Extrait (ligne, message_resolu, est_fstring_non_couverte, raison_non_resolu, squelette_fstring,
    relais_couvert) de chaque HTTPException(...)/Refus(...)/RefusDeRole(...) d'un code source Python.

    Le message est resolu s'il est litteral, une constante de module (locale ou importee), une variable locale
    affectee une seule fois, une concatenation ou un if/else de valeurs resolvables, un appel a une fonction du
    depot dont tous les `return` sont resolvables (M2), ou une f-string dont un echantillon correspond a un
    MOTIFS. `relais_couvert` est vrai pour un relais structurel (M1, `except ... as exc: raise ...(exc.attribut)`)
    ou pour un appel dont tous les messages candidats (M2) sont deja enregistres : le test n'a alors rien de plus
    a verifier pour cette occurrence. `raison_non_resolu` documente pourquoi une expression dynamique (str(exc),
    exc.attribut, %, .format, variable non resolue) n'a pas pu etre resolue du tout."""
    arbre = ast.parse(source)
    alias_modules = _alias_modules_importes(arbre, fichier)
    alias_fonctions = _alias_fonctions_importees(arbre, fichier)
    constantes = _constantes_chaines_de_module(arbre, fichier, _constantes_importees_par_nom(arbre, fichier))
    dicts = _dicts_chaines_de_module(arbre, constantes, alias_modules)
    resultats: list[tuple[int, str | None, bool, str | None, str | None, bool]] = []

    def traiter(
        noeud: ast.AST,
        locales: dict[str, ast.AST],
        relais_actifs: frozenset[str],
        noms_locaux: frozenset[str],
    ) -> None:
        if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef)):
            nouvelles_locales = dict(locales)
            nouveaux_noms_locaux = noms_locaux | _noms_locaux_fonction(noeud)
            for stmt in noeud.body:
                if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    nouvelles_locales[stmt.targets[0].id] = stmt.value
            for enfant in noeud.body:
                traiter(enfant, nouvelles_locales, relais_actifs, nouveaux_noms_locaux)
            return
        if isinstance(noeud, ast.ExceptHandler):
            relais_etendus = relais_actifs
            if noeud.name and (_noms_type_exception(noeud.type) & NOMS_EXCEPTIONS_A_MESSAGE):
                relais_etendus = relais_actifs | {noeud.name}
            for enfant in noeud.body:
                traiter(enfant, locales, relais_etendus, noms_locaux)
            return
        if isinstance(noeud, ast.Call):
            fn = noeud.func
            nom = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
            if nom in NOMS_EXCEPTIONS_A_MESSAGE:
                detail = None
                if len(noeud.args) >= 2:
                    detail = noeud.args[1]
                else:
                    cle = "detail" if nom == "HTTPException" else "message"
                    for kw in noeud.keywords:
                        if kw.arg == cle:
                            detail = kw.value
                            break
                if detail is not None:
                    _traiter_detail(noeud.lineno, detail, locales, relais_actifs, noms_locaux, resultats)
        for enfant in ast.iter_child_nodes(noeud):
            traiter(enfant, locales, relais_actifs, noms_locaux)

    def _traiter_detail(ligne: int, detail: ast.AST, locales, relais_actifs, noms_locaux, resultats) -> None:
        if isinstance(detail, ast.JoinedStr):
            squelette = _squelette_fstring(detail)
            resolu = _resoudre_fstring(detail)
            resultats.append((ligne, resolu, resolu is None, None, squelette, False))
            return
        if _est_relais_pur(detail, relais_actifs):
            resultats.append((ligne, None, False, None, None, True))
            return
        candidats = _resoudre_candidats(
            detail, constantes, alias_modules, alias_fonctions, locales, dicts, noms_locaux, 0, frozenset()
        )
        if candidats is None:
            resultats.append((ligne, None, False, _raison_non_resolu(detail), None, False))
            return
        non_vides = [c for c in candidats if c is not None]
        if len(candidats) == 1 and len(non_vides) == 1:
            resultats.append((ligne, non_vides[0], False, None, None, False))
            return
        manquants = [c for c in non_vides if code_pour_message(c) is None]
        if manquants:
            resultats.append((ligne, manquants[0], False, None, None, False))
        else:
            resultats.append((ligne, None, False, None, None, True))

    traiter(arbre, {}, frozenset(), frozenset())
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
        for ligne, message, est_fstring, raison, squelette, relais_couvert in extraire_appels_a_message(
            fichier.read_text(encoding="utf-8"), fichier
        ):
            resultats.append(
                OccurrenceMessage(relatif, ligne, message, est_fstring, raison, squelette, relais_couvert)
            )
    return resultats
