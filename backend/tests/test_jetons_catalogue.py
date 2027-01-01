# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Parite stricte entre le catalogue des droits de frontend/src/jetons.js et le catalogue serveur (/v1)."""

import ast
import inspect
import os
from pathlib import Path
import re
import textwrap

import pytest
from fastapi import HTTPException

os.environ.setdefault("KIKAN_ENV", "development")

from app import (  # noqa: E402
    acces_regles,
    apitoken,
    apparence_chartes_api,
    arrivees,
    confirmation_regles,
    parametrage_regles,
    remise_regles,
    tickets_securite_api,
)
from app.routers import api_v1, api_v1_correctifs_appareils, integrations  # noqa: E402

RACINE = Path(__file__).resolve().parents[2]
JETONS_JS = RACINE / "frontend" / "src" / "jetons.js"

CONSTANTES_ROLES = {
    "INFO": {"informatique"},
    "RH_INFO": {"rh", "informatique"},
    "TOUS_ROLES": {"rh", "informatique", "lecture"},
}

MODULES_PROFIL_OUTIL = {
    "acces_regles",
    "apparence_chartes_api",
    "parametrage_regles",
    "remise_regles",
    "tickets_securite_api",
}


def _extraire_catalogue_ui() -> dict[str, dict]:
    texte = JETONS_JS.read_text(encoding="utf-8")
    debut = texte.index("export const CATALOGUE_DROITS = [")
    fin = texte.index("];", debut)
    bloc = texte[debut:fin]

    catalogue: dict[str, dict] = {}
    motif_appel = re.compile(
        r'\b(lecture|actionMixte|actionAssistant)\(\s*"([a-z0-9_]+)"\s*,\s*"([a-z_]+)"\s*,\s*(INFO|RH_INFO|TOUS_ROLES)\b'
    )
    for appel, cle, domaine, roles_const in motif_appel.findall(bloc):
        assert cle not in catalogue, f"Doublon UI : {cle}"
        catalogue[cle] = {
            "domaine": domaine,
            "genre": "lecture" if appel == "lecture" else "action",
            "modeAssistant": "lecture" if appel == "lecture" else "confirmation",
            "outilPermis": appel != "actionAssistant",
            "roles": set(CONSTANTES_ROLES[roles_const]),
        }

    motif_objet = re.compile(
        r'\{\s*cle:\s*"([a-z0-9_]+)"\s*,\s*domaine:\s*"([a-z_]+)"\s*,\s*genre:\s*"(lecture|action)"\s*,'
        r'\s*modeAssistant:\s*"([a-z_]+)"\s*,\s*outilPermis:\s*(true|false)\s*,\s*rolesAssistant:\s*(INFO\b|RH_INFO\b|TOUS_ROLES\b|\[\])',
        re.DOTALL,
    )
    for cle, domaine, genre, mode_assistant, outil_permis, roles_const in motif_objet.findall(bloc):
        assert cle not in catalogue, f"Doublon UI : {cle}"
        catalogue[cle] = {
            "domaine": domaine,
            "genre": genre,
            "modeAssistant": mode_assistant,
            "outilPermis": outil_permis == "true",
            "roles": set() if roles_const == "[]" else set(CONSTANTES_ROLES[roles_const]),
        }
    return catalogue


def _noeud_teste_not_auth_assistant(test: ast.AST) -> bool:
    return (
        isinstance(test, ast.UnaryOp)
        and isinstance(test.op, ast.Not)
        and isinstance(test.operand, ast.Attribute)
        and isinstance(test.operand.value, ast.Name)
        and test.operand.value.id == "auth"
        and test.operand.attr == "assistant"
    )


def _bloc_leve_sur_not_auth_assistant(noeud: ast.AST) -> bool:
    for sous_noeud in ast.walk(noeud):
        if isinstance(sous_noeud, ast.If) and _noeud_teste_not_auth_assistant(sous_noeud.test):
            if any(isinstance(instr, ast.Raise) for instr in ast.walk(sous_noeud)):
                return True
    return False


def _aides_assistant_seul_api_v1() -> set[str]:
    """Fonctions internes de api_v1 qui levent 403 des que not auth.assistant (fermeture transitive)."""
    arbre = ast.parse(inspect.getsource(api_v1))
    fonctions = {
        n.name: n for n in arbre.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("_")
    }
    assistant_seul = {nom for nom, fn in fonctions.items() if _bloc_leve_sur_not_auth_assistant(fn)}
    progression = True
    while progression:
        progression = False
        for nom, fn in fonctions.items():
            if nom in assistant_seul:
                continue
            appels = {
                appel.func.id
                for appel in ast.walk(fn)
                if isinstance(appel, ast.Call) and isinstance(appel.func, ast.Name)
            }
            if appels & assistant_seul:
                assistant_seul.add(nom)
                progression = True
    return assistant_seul


def _fonctions_lecture_outil_chartes() -> set[str]:
    """Fonctions de apparence_chartes_api qui autorisent PROFIL_OUTIL en lecture (lecture=True)."""
    arbre = ast.parse(inspect.getsource(apparence_chartes_api))
    autorisees: set[str] = set()
    for fn in arbre.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        for appel in ast.walk(fn):
            if not isinstance(appel, ast.Call):
                continue
            for kw in appel.keywords:
                if kw.arg == "lecture" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    autorisees.add(fn.name)
    return autorisees


def _route_refuse_jeton_outil(endpoint, aides_assistant: set[str], lectures_chartes: set[str]) -> bool:
    """Vrai si l'endpoint /v1 refuse tout jeton outil en 403 (garde not auth.assistant ou garde PROFIL_OUTIL)."""
    arbre = ast.parse(textwrap.dedent(inspect.getsource(endpoint)))
    if _bloc_leve_sur_not_auth_assistant(arbre):
        return True
    for appel in ast.walk(arbre):
        if not isinstance(appel, ast.Call):
            continue
        if isinstance(appel.func, ast.Name) and appel.func.id in aides_assistant:
            return True
        if (
            isinstance(appel.func, ast.Name)
            and appel.func.id == "_profil"
            and len(appel.args) >= 2
            and isinstance(appel.args[1], ast.Attribute)
            and isinstance(appel.args[1].value, ast.Name)
            and appel.args[1].value.id in MODULES_PROFIL_OUTIL
            and appel.args[1].attr == "PROFIL_OUTIL"
        ):
            appels_chartes_lecture = {
                autre.func.attr
                for autre in ast.walk(arbre)
                if isinstance(autre, ast.Call)
                and isinstance(autre.func, ast.Attribute)
                and isinstance(autre.func.value, ast.Name)
                and autre.func.value.id == "apparence_chartes_api"
            }
            if not (appels_chartes_lecture & lectures_chartes):
                return True
    return False


def _droits_refuses_aux_outils_sur_v1() -> set[str]:
    """Derive depuis le code serveur les droits dont 100 % des routes /v1 refusent un jeton outil en 403."""
    aides_assistant = _aides_assistant_seul_api_v1()
    lectures_chartes = _fonctions_lecture_outil_chartes()
    routes_par_droit: dict[str, list] = {}
    for route in api_v1.router.routes:
        droit = (getattr(route, "openapi_extra", None) or {}).get("x-kikan-droit")
        for d in (droit if isinstance(droit, list) else [droit] if droit else []):
            routes_par_droit.setdefault(d, []).append(route.endpoint)
    return {
        droit
        for droit, endpoints in routes_par_droit.items()
        if endpoints and all(_route_refuse_jeton_outil(ep, aides_assistant, lectures_chartes) for ep in endpoints)
    } | _droits_exiges_des_seuls_assistants()


def _appels_nommes(noeud: ast.AST) -> list[ast.Call]:
    return [a for a in ast.walk(noeud) if isinstance(a, ast.Call) and isinstance(a.func, ast.Name)]


def _droits_exiges_des_seuls_assistants() -> set[str]:
    """Route partagee outil et assistant (#743) : un droit exige par une aide d'un module /v1 appelee uniquement sous
    `if auth.assistant:` n'ouvre rien a un jeton outil."""
    return _droits_des_aides(api_v1) | _droits_des_aides(api_v1_correctifs_appareils)


def _droits_des_aides(module) -> set[str]:
    arbre = ast.parse(inspect.getsource(module))
    sous_assistant = {
        id(appel)
        for noeud in ast.walk(arbre)
        if isinstance(noeud, ast.If) and ast.unparse(noeud.test) == "auth.assistant"
        for instr in noeud.body for appel in _appels_nommes(instr)
    }
    appels = _appels_nommes(arbre)
    droits = set()
    for fn in arbre.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith("_"):
            continue
        siens = [a for a in appels if a.func.id == fn.name]
        if siens and all(id(a) in sous_assistant for a in siens):
            droits |= {
                a.args[0].value for a in ast.walk(fn)
                if isinstance(a, ast.Call) and ast.unparse(a.func) == "auth.need" and isinstance(a.args[0], ast.Constant)
            }
    return droits


def test_aucun_droit_affiche_hors_serveur_ni_droit_serveur_omis():
    catalogue = _extraire_catalogue_ui()
    droits_serveur = set(apitoken.DROITS)
    assert set(catalogue.keys()) == droits_serveur

    droits_routes_v1 = set()
    for route in api_v1.router.routes:
        droit = (getattr(route, "openapi_extra", None) or {}).get("x-kikan-droit")
        droits_routes_v1.update(droit if isinstance(droit, list) else [droit] if droit else [])
    # Toutes les routes /v1 portant x-kikan-droit sont couvertes ; tickets_interne complete tickets_lecture/ecriture.
    assert droits_routes_v1 | {"tickets_interne"} == set(catalogue.keys())


def test_parite_modes_confirmation_et_roles_delegants():
    catalogue = _extraire_catalogue_ui()
    droits_confirmables_serveur = set(confirmation_regles.DROIT_ECRITURE.values())
    droits_confirmables_ui = {
        cle for cle, meta in catalogue.items() if meta["modeAssistant"] == "confirmation"
    }
    assert droits_confirmables_ui == droits_confirmables_serveur

    interdits_assistant_ui = {
        cle for cle, meta in catalogue.items() if meta["modeAssistant"] == "interdit"
    }
    assert interdits_assistant_ui == {
        "tickets_ecriture", "tickets_creation", "tickets_proposition",
        "vm_ecriture", "edr_lecture", "edr_ecriture", "edr_changements_lecture",
    }

    demandes_sans_conf_ui = {
        cle for cle, meta in catalogue.items() if meta["modeAssistant"] == "demande"
    }
    assert demandes_sans_conf_ui == {"postes_demande"}

    for cle, meta in catalogue.items():
        roles_attendus = {
            role for role, ensemble in confirmation_regles.ROLE_DROITS.items() if cle in ensemble
        }
        assert meta["roles"] == roles_attendus, f"Roles divergents pour {cle}: UI={meta['roles']} vs serveur={roles_attendus}"


def test_droits_non_proposes_aux_outils_derives_des_gardes_serveur_v1():
    # 1. Verifie que chaque module PROFIL_OUTIL refuse effectivement le profil outil en 403.
    assert parametrage_regles.refus_admin(parametrage_regles.PROFIL_OUTIL)[0] == 403
    assert acces_regles.refus_acces(acces_regles.PROFIL_OUTIL)[0] == 403
    assert remise_regles.refus_remise(None, remise_regles.PROFIL_OUTIL)[0] == 403
    assert remise_regles.refus_non_restitution(None, remise_regles.PROFIL_OUTIL)[0] == 403
    with pytest.raises(arrivees.RefusDeRole) as exc_charte:
        apparence_chartes_api._verifier_ecriture_charte(parametrage_regles.PROFIL_OUTIL)
    assert exc_charte.value.code == 403
    with pytest.raises(arrivees.RefusDeRole) as exc_sec:
        tickets_securite_api._verifier_ecriture(parametrage_regles.PROFIL_OUTIL)
    assert exc_sec.value.code == 403

    # 2. A la creation (POST /integrations/tokens), _verifier_usage refuse (422) tout droit reserve a l'assistant pour
    # usage="outil" (lot S1) : l'interface et la route de creation sont d'accord sur la meme liste.
    catalogue = _extraire_catalogue_ui()
    reserves_assistant_ui = {cle for cle, meta in catalogue.items() if not meta["outilPermis"]}
    with pytest.raises(HTTPException) as exc_creation:
        integrations._verifier_usage("outil", [], True, sorted(reserves_assistant_ui))
    assert exc_creation.value.status_code == 422
    for cle in sorted(reserves_assistant_ui):
        with pytest.raises(HTTPException) as exc_un_droit:
            integrations._verifier_usage("outil", [], True, [cle])
        assert exc_un_droit.value.status_code == 422, cle

    # 2bis. Symetrique (issue #483) : un droit reserve a l'outil (tickets_creation) est refuse en 422 pour un jeton
    # assistant, meme avec un role delegant valide.
    with pytest.raises(HTTPException) as exc_creation_assistant:
        integrations._verifier_usage("assistant", ["informatique"], True, ["tickets_creation"])
    assert exc_creation_assistant.value.status_code == 422

    # 3. Sur /v1, la liste derivee dynamiquement des gardes serveur (not auth.assistant + PROFIL_OUTIL) correspond
    # exactement aux droits non proposes aux jetons outil par jetons.js.
    refuses_outil_v1 = _droits_refuses_aux_outils_sur_v1()
    assert reserves_assistant_ui == refuses_outil_v1
