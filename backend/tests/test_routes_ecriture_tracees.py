# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek, DeepSeek).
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

"""Controle automatique : toute route d'ecriture (POST, PUT, PATCH, DELETE) atteint une primitive de trace
(audit.py et ses relais), directement ou par les fonctions appelees, ou figure dans une exception motivee.

Les routes viennent de app.routes (contextes effectifs des routeurs inclus). Les appels sont suivis par analyse
syntaxique (ast) des modules de backend/app, resolution par module (imports relatifs et alias de fonctions) ; les
fonctions passees a run_in_threadpool/add_task sont suivies. Limites : une trace conditionnelle compte comme presente ;
les fonctions imbriquees locales et les appels dynamiques (getattr, variables non affectees a une fonction) ne sont pas
suivis ; les dependances FastAPI (Depends) ne sont pas comptees comme appels du corps de la route.
"""
import ast
import inspect
import os
import secrets
from collections import deque
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

METHODES_ECRITURE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PRIMITIVES_DEFINIES = {
    ("audit.py", "audit"), ("audit.py", "audit_scelle"), ("audit.py", "audit_en_file"),
    ("audit.py", "sceller"), ("audit.py", "ecrire_dans_session"),
    ("audit.py", "ecrire_lot_dans_session"), ("audit.py", "ranger_dans_la_transaction"),
    ("audit.py", "audit_obligatoire"), ("audit.py", "audit_lecture"),
    ("rules.py", "audit_change"), ("acces_service.py", "tracer_en_masse"),
    ("audit_chaine.py", "ecrire_lot"),
}
EXECUTEURS_CALLBACK = frozenset({"run_in_threadpool", "add_task", "create_task", "submit"})


@dataclass(frozen=True)
class Route:
    methode: str
    chemin: str
    module: str
    fonction: str
    ligne: int = 0

    @property
    def cle(self):
        return (self.methode, self.chemin)

    def libelle(self):
        return f"{self.methode} {self.chemin} ({self.module}:{self.ligne} {self.fonction})"


def _cibles(parts, arbres):
    if not parts:
        return None
    for fichier in ("/".join(parts) + ".py", "/".join(parts) + "/__init__.py"):
        if fichier in arbres:
            return fichier
    return None


def _parcourir(noeud):
    """Parcourt un corps sans entrer dans les fonctions ou classes imbriquees."""
    yield noeud
    for enfant in ast.iter_child_nodes(noeud):
        if isinstance(enfant, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        yield from _parcourir(enfant)


class _Module:
    def __init__(self, rel, arbre, arbres, tops):
        self.rel = rel
        self.arbre = arbre
        self.arbres = arbres
        self.tops = tops
        self.fonctions = []
        self.top = {}
        for noeud in ast.walk(arbre):
            if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef)):
                debut = min([noeud.lineno] + [d.lineno for d in noeud.decorator_list])
                cle = (rel, noeud.name, debut)
                self.fonctions.append((noeud, cle))
        for noeud in arbre.body:
            if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.top[noeud.name] = (rel, noeud.name, min([noeud.lineno] + [d.lineno for d in noeud.decorator_list]))
        self.imports = {}
        self._charger_imports()

    def _charger_imports(self):
        paquet = self.rel.split("/")[:-1]
        for noeud in ast.walk(self.arbre):
            if isinstance(noeud, ast.Import):
                for alias in noeud.names:
                    if alias.name == "app" or alias.name.startswith("app."):
                        parts = [] if alias.name == "app" else alias.name[4:].split(".")
                        fichier = _cibles(parts, self.arbres)
                        if fichier:
                            nom = alias.asname or (parts[-1] if parts else "app")
                            self.imports[nom] = ("module", fichier)
            elif isinstance(noeud, ast.ImportFrom):
                if noeud.level:
                    base = paquet[: len(paquet) - (noeud.level - 1)] if noeud.level > 1 else list(paquet)
                    parts = base + (noeud.module.split(".") if noeud.module else [])
                    if noeud.module:
                        fichier = _cibles(parts, self.arbres)
                        if fichier:
                            self._enregistrer(noeud, fichier, parts)
                    else:
                        for alias in noeud.names:
                            enfant = _cibles(base + [alias.name], self.arbres)
                            if enfant:
                                self.imports[alias.asname or alias.name] = ("module", enfant)
                else:
                    nom_mod = noeud.module or ""
                    if nom_mod == "app":
                        parts = []
                    elif nom_mod.startswith("app."):
                        parts = nom_mod[4:].split(".")
                    else:
                        parts = nom_mod.split(".") if nom_mod else []
                    fichier = _cibles(parts, self.arbres) if nom_mod else None
                    if fichier:
                        self._enregistrer(noeud, fichier, parts)
                    elif nom_mod:
                        for alias in noeud.names:
                            enfant = _cibles(parts + [alias.name], self.arbres)
                            if enfant:
                                self.imports[alias.asname or alias.name] = ("module", enfant)

    def _enregistrer(self, noeud, fichier, parts):
        for alias in noeud.names:
            nom = alias.asname or alias.name
            top = self.tops.get(fichier, {})
            if alias.name in top:
                self.imports[nom] = ("fonction", top[alias.name])
            else:
                enfant = _cibles(parts + [alias.name], self.arbres)
                if enfant:
                    self.imports[nom] = ("module", enfant)


def _cibles_de(expr, module, alias, modules):
    if isinstance(expr, ast.Name):
        if expr.id in alias:
            return set(alias[expr.id])
        if expr.id in module.imports:
            genre, valeur = module.imports[expr.id]
            return {valeur} if genre == "fonction" else set()
        if expr.id in module.top:
            return {module.top[expr.id]}
        return set()
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        base = expr.value.id
        if base in module.imports:
            genre, valeur = module.imports[base]
            if genre == "module" and expr.attr in modules[valeur].top:
                return {modules[valeur].top[expr.attr]}
        return set()
    if isinstance(expr, ast.IfExp):
        return _cibles_de(expr.body, module, alias, modules) | _cibles_de(expr.orelse, module, alias, modules)
    return set()


def analyser(sources, routes):
    """Renvoie les routes d'ecriture dont le graphe d'appels n'atteint aucune primitive de trace."""
    arbres = {rel: ast.parse(texte, filename=rel) for rel, texte in sources.items()}
    tops = {}
    for rel, arbre in arbres.items():
        tops[rel] = {
            noeud.name: (rel, noeud.name, min([noeud.lineno] + [d.lineno for d in noeud.decorator_list]))
            for noeud in arbre.body if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
    modules = {rel: _Module(rel, arbre, arbres, tops) for rel, arbre in arbres.items()}
    cles = {cle for module in modules.values() for _, cle in module.fonctions}
    primitives = {cle for cle in cles if (cle[0], cle[1]) in PRIMITIVES_DEFINIES}
    directs = {cle: set() for cle in cles}
    aretes = {cle: set() for cle in cles}
    for rel, module in modules.items():
        for noeud, cle in module.fonctions:
            alias = {}
            appels = [n for n in _parcourir(noeud) if isinstance(n, ast.Call)]
            for _ in range(2):
                for sous in _parcourir(noeud):
                    if isinstance(sous, (ast.Assign, ast.AnnAssign)):
                        valeur = sous.value
                        cibles = sous.targets if isinstance(sous, ast.Assign) else [sous.target]
                        trouvees = _cibles_de(valeur, module, alias, modules)
                        if trouvees:
                            for cible in cibles:
                                if isinstance(cible, ast.Name):
                                    alias.setdefault(cible.id, set()).update(trouvees)
            for appel in appels:
                nom_appel = appel.func.id if isinstance(appel.func, ast.Name) else (
                    appel.func.attr if isinstance(appel.func, ast.Attribute) else "")
                cibles = list(_cibles_de(appel.func, module, alias, modules))
                if nom_appel in EXECUTEURS_CALLBACK:
                    for arg in list(appel.args) + [kw.value for kw in appel.keywords]:
                        cibles.extend(_cibles_de(arg, module, alias, modules))
                for cible in cibles:
                    if cible in primitives:
                        directs[cle].add(cible)
                    elif cible in cles:
                        aretes[cle].add(cible)

    def tracee(depart):
        vus = set()
        file = deque([depart])
        while file:
            ici = file.popleft()
            if ici in vus:
                continue
            vus.add(ici)
            if directs.get(ici):
                return True
            file.extend(aretes.get(ici, ()))
        return False

    def trouver(module, nom, ligne):
        candidats = []
        for noeud, cle in modules[module].fonctions:
            if noeud.name != nom:
                continue
            debut = cle[2]
            if not ligne or debut == ligne or noeud.lineno == ligne or debut <= ligne <= (noeud.end_lineno or noeud.lineno):
                candidats.append((0 if debut == ligne else 1, cle))
        if not candidats:
            raise AssertionError(f"fonction de route introuvable : {module}:{ligne} {nom}")
        return sorted(candidats)[0][1]

    non_tracees = []
    for route in routes:
        if not tracee(trouver(route.module, route.fonction, route.ligne)):
            non_tracees.append(route)
    return non_tracees


EXCEPTIONS = {
    # Liste initiale du brief (quick read) : a traiter en S7.
    ("POST", "/users"): ("a_traiter", "users.py:116 cree un compte sans primitive de trace (a traiter en S7)."),
    ("POST", "/assets"): ("a_traiter", "assets.py:129 cree un actif sans primitive de trace (a traiter en S7)."),
    ("POST", "/applications"): ("a_traiter", "applications.py:60 cree une application sans primitive de trace (a traiter en S7)."),
    ("POST", "/policies/{policy_id}/archiver"): ("a_traiter", "policies.py:264 archive une charte sans primitive de trace (a traiter en S7)."),
    # Confirmation par l'analyse : assignments.py:428 et policies.py:158 atteignent audit via filestore.store_document
    # (audit sur echec de depot) ; auth.py:319 atteint audit_en_file via revoquer_jeton -> fermer_delegations_pour_jti.
    # Trace conditionnelle comptee comme presente : pas d'exception, sinon elle serait inutile.
    # Ecritures sans trace hors de la liste initiale : meme traitement, signalees dans la PR.
    ("POST", "/postes/demandes/vues"): ("a_traiter", "postes.py:266 ecrit vu_le sur PosteDemande et commit sans primitive (hors liste initiale, a traiter en S7)."),
    ("POST", "/storage/sync"): ("a_traiter", "storage_admin.py:185 -> filestore.sync_pending/_redeposer modifie les references et commit sans primitive (hors liste initiale, a traiter en S7)."),
    ("POST", "/storage/pieces-jointes/sync"): ("a_traiter", "storage_admin.py:197 -> filestore.sync_pending_attachments/_redeposer modifie les references et commit sans primitive (hors liste initiale, a traiter en S7)."),
    # Previews : aucune ecriture.
    ("POST", "/correctifs/apercu"): ("apercu", "correctifs.py:58 -> correctifs_import.apercu : lecture/simulation, aucune ecriture."),
    ("POST", "/v1/correctifs/apercu"): ("apercu", "api_v1.py:4295 -> correctifs_import.apercu : lecture/simulation, aucune ecriture."),
    ("POST", "/vm/import/apercu"): ("apercu", "vm.py:70 -> vm_import.apercu : rien n'est ecrit."),
    # Essais de connexion ou de configuration : aucune donnee metier persistante.
    ("POST", "/admin/ldap/test"): ("essai", "ldap_admin.py:81 -> ldap_auth.test_connection : essai de connexion, aucune ecriture."),
    ("POST", "/auth/sso/admin/test-start"): ("essai", "sso.py:442 : demarre un essai SSO (etat en memoire et cookie), aucune ecriture en base."),
    ("POST", "/auth/sso/admin/tester-config"): ("essai", "sso.py:428 : verifie la decouverte et les cles Microsoft, aucune ecriture."),
    ("POST", "/correctifs/certfr/tester"): ("essai", "correctifs.py:77 -> correctifs_import.tester_hote : lit un avis sans rien enregistrer."),
    ("POST", "/storage/test"): ("essai", "storage_admin.py:160 -> filestore.check_active : ecrit puis supprime un fichier de test, rien de persistant."),
    ("POST", "/storage/pieces-jointes/test"): ("essai", "storage_admin.py:191 -> filestore.check_attachments : ecrit puis supprime un fichier de test, rien de persistant."),
    # Recherches en lecture via POST (terme dans le corps, LECTURES_PAR_POST) : aucune ecriture metier.
    ("POST", "/palette"): ("recherche", "palette.py:51 : recherche en lecture (LECTURES_PAR_POST), aucune ecriture metier."),
    ("POST", "/tickets/recherche"): ("recherche", "tickets.py:467 : recherche en lecture (LECTURES_PAR_POST), aucune ecriture metier."),
    # Session SSO : jeton et cookie, aucune ecriture en base.
    ("POST", "/auth/sso/exchange"): ("session", "sso.py:334 : echange de ticket contre jeton et cookie de session, aucune ecriture en base."),
}


def verifier_exceptions(routes, non_tracees, exceptions):
    """Erreurs de couverture : route non tracee sans exception, exception inutile ou route disparue."""
    erreurs = []
    cles_routes = {r.cle for r in routes}
    cles_non = {r.cle for r in non_tracees}
    for route in non_tracees:
        if route.cle not in exceptions:
            erreurs.append(f"route d'ecriture sans trace ni exception : {route.libelle()}")
    for cle in sorted(set(exceptions) - cles_routes):
        erreurs.append(f"exception pour une route disparue : {cle[0]} {cle[1]}")
    for cle in sorted((set(exceptions) & cles_routes) - cles_non):
        erreurs.append(f"exception devenue inutile (route tracee) : {cle[0]} {cle[1]}")
    for cle, valeur in sorted(exceptions.items()):
        if not isinstance(valeur, tuple) or len(valeur) != 2 or not all(isinstance(v, str) and v.strip() for v in valeur):
            erreurs.append(f"exception sans categorie ou raison : {cle[0]} {cle[1]}")
    return erreurs


def routes_ecriture():
    """Routes d'ecriture effectives de app.routes, avec module et fonction de l'endpoint."""
    from app.main import app
    racine = racine_app()
    try:
        from fastapi.routing import iter_route_contexts
        contextes = list(iter_route_contexts(app.routes))
    except ImportError:
        contextes = list(app.routes)
    resultat = []
    for ctx in contextes:
        methodes = set(getattr(ctx, "methods", None) or ()) & METHODES_ECRITURE
        if not methodes:
            continue
        endpoint = getattr(ctx, "endpoint", None)
        chemin = getattr(ctx, "path", None)
        if endpoint is None:
            orig = getattr(ctx, "original_route", None)
            endpoint = getattr(orig, "endpoint", None)
            chemin = chemin or getattr(orig, "path", None)
        fonction = inspect.unwrap(endpoint)
        nom_module = fonction.__module__
        assert nom_module.startswith("app."), f"endpoint hors application : {nom_module}"
        module = nom_module[4:].replace(".", "/") + ".py"
        if not (racine / module).is_file():
            module = nom_module[4:].replace(".", "/") + "/__init__.py"
        for methode in sorted(methodes):
            resultat.append(Route(methode, chemin, module, fonction.__name__, fonction.__code__.co_firstlineno))
    return resultat


def racine_app():
    import app as paquet
    return Path(paquet.__file__).resolve().parent


def sources_app():
    racine = racine_app()
    return {
        p.relative_to(racine).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(racine.rglob("*.py"))
    }


def test_routes_ecriture_traces_et_exceptions_motivees():
    routes = routes_ecriture()
    assert routes, "aucune route d'ecriture trouvee"
    non_tracees = analyser(sources_app(), routes)
    erreurs = verifier_exceptions(routes, non_tracees, EXCEPTIONS)
    assert erreurs == [], "\n".join(erreurs)


def test_analyse_nomme_une_route_sans_trace():
    sources = {
        "audit.py": "def audit(*args, **kwargs):\n    pass\n",
        "routers/exemple.py": "def creer():\n    return 1\n",
    }
    routes = [Route("POST", "/fictif/sans", "routers/exemple.py", "creer")]
    manquantes = analyser(sources, routes)
    assert [r.cle for r in manquantes] == [("POST", "/fictif/sans")]
    assert "routers/exemple.py" in manquantes[0].libelle() and "creer" in manquantes[0].libelle()


def test_analyse_suit_deux_appels_et_resout_par_module():
    sources = {
        "audit.py": "def audit(*args, **kwargs):\n    pass\n",
        "routers/service.py": (
            "from ..audit import audit\n\n"
            "def niveau1(condition):\n"
            "    if condition:\n"
            "        audit('acteur', 'action')\n\n"
            "def niveau2(condition):\n"
            "    niveau1(condition)\n"
        ),
        "routers/exemple.py": (
            "from .service import niveau2\n\n"
            "def tracer(condition):\n"
            "    niveau2(condition)\n"
        ),
        "routers/autre.py": "def audit(*args, **kwargs):\n    pass\n",
        "routers/homonyme.py": (
            "from .autre import audit\n\n"
            "def route():\n"
            "    audit()\n"
        ),
    }
    routes = [
        Route("PUT", "/fictif/trace", "routers/exemple.py", "tracer"),
        Route("POST", "/fictif/homonyme", "routers/homonyme.py", "route"),
    ]
    manquantes = analyser(sources, routes)
    assert [r.cle for r in manquantes] == [("POST", "/fictif/homonyme")]


def test_exception_inutile_ou_route_disparue_echoue():
    routes = [Route("POST", "/fictif/a", "routers/exemple.py", "a")]
    raison = ("apercu", "aucune ecriture, apercu en lecture seule.")
    assert verifier_exceptions(routes, [], {("POST", "/fictif/a"): raison}) == [
        "exception devenue inutile (route tracee) : POST /fictif/a"
    ]
    assert verifier_exceptions(routes, [], {("POST", "/fictif/disparue"): raison}) == [
        "exception pour une route disparue : POST /fictif/disparue"
    ]
    assert verifier_exceptions(routes, routes, {}) == [
        "route d'ecriture sans trace ni exception : POST /fictif/a (routers/exemple.py:0 a)"
    ]
