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

"""Contrat OpenAPI de l'API /v1 (lot 0a-2) : docs/api/openapi-v1.json a jour, complet et sans donnee sensible ;
guide compact pour LLM (docs/api/guide-llm-v1.md) a jour, complet et bien plus court que le contrat.

Lance par tests/run_all.sh dans le conteneur API, deux fois :
- en developpement (configuration normale) : le fichier commite (copie par run_all.sh dans le /tmp prive du conteneur)
  est identique a l'export, sinon "relancez l'export" ; le document decrit les 15 operations /v1 avec leurs reponses,
  leur droit et leurs erreurs ; il ne contient ni serveur, ni exemple, ni URL, ni adresse e-mail, ni adresse IP ;
  la reponse reelle de GET /v1/me porte la version du contrat ;
- en production (KIKAN_ENV=production, tests/production.override.yml) : /openapi.json, /docs et /redoc repondent 404,
  l'API /v1 reste en service.
"""
import ast
import inspect
import json
import os
import re
import sys
import textwrap
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, "/app")

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
EXPORT = "docker exec -i kikan-api python - < scripts/export_openapi_v1.py > docs/api/openapi-v1.json"
# /tmp : tmpfs prive du conteneur API de test, seul emplacement inscriptible (systeme de fichiers en lecture seule).
FICHIERS_CANDIDATS = (os.environ.get("KIKAN_OPENAPI_V1", ""), "/tmp/kikan-openapi-v1.json",  # nosec B108
                      "docs/api/openapi-v1.json")
GUIDES_CANDIDATS = (os.environ.get("KIKAN_GUIDE_LLM_V1", ""), "/tmp/kikan-guide-llm-v1.md",  # nosec B108
                    "docs/api/guide-llm-v1.md")
EXPORT_GUIDE = "docker exec -i kikan-api python - --guide < scripts/export_openapi_v1.py > docs/api/guide-llm-v1.md"
# Le guide doit rester bien plus court que le contrat complet (taille en tokens estimee : caracteres / 4).
GUIDE_PART_MAX = 0.2
REGLES_ATTENDUES = ("Authorization: Bearer", "404", "dry_run", "id_externe", "Confirmation humaine", "Hors API", "429",
                    "If-None-Match")
ECRITURES_TICKET_REFUSEES_SI_SECURITE = (("post", "/v1/tickets/{reference}/statut"),
                                         ("post", "/v1/tickets/{reference}/commentaires"),
                                         ("post", "/v1/tickets/{reference}/pieces-jointes"))
URL = re.compile(r"https?://|localhost|\b(?:\d{1,3}\.){3}\d{1,3}\b", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
CLES_EXEMPLE = {"example", "examples", "servers"}

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def call(method, path, payload=None, token=None):
    h = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        # B310 : adresse fixe de la pile de test locale (http), jamais une URL fournie par l'utilisateur.
        with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def anomalies_de_contenu(noeud, chemin="$"):
    """Cles d'exemple ou de serveur, URL, adresses e-mail ou IP trouvees dans le document (liste vide = sain)."""
    trouvees = []
    if isinstance(noeud, dict):
        for cle, valeur in noeud.items():
            if cle in CLES_EXEMPLE:
                trouvees.append(f"{chemin}.{cle} : cle interdite")
            trouvees += anomalies_de_contenu(cle, f"{chemin}[cle]") + anomalies_de_contenu(valeur, f"{chemin}.{cle}")
    elif isinstance(noeud, list):
        for i, valeur in enumerate(noeud):
            trouvees += anomalies_de_contenu(valeur, f"{chemin}[{i}]")
    elif isinstance(noeud, str) and (URL.search(noeud) or EMAIL.search(noeud)):
        trouvees.append(f"{chemin} : {noeud[:60]}")
    return trouvees


def verifier_production():
    print("== Production : documentation de l'API masquee et CORS vide par defaut (F10) ==")
    for chemin in ("/openapi.json", "/docs", "/redoc"):
        statut, _ = call("GET", chemin)
        show(f"production : GET {chemin} -> 404", statut == 404, statut)
    statut, _ = call("GET", "/health")
    show("production : l'API repond (GET /health -> 200)", statut == 200, statut)
    statut, _ = call("GET", "/v1/me")
    show("production : /v1 reste en service (GET /v1/me sans jeton -> 401)", statut == 401, statut)
    for origine in ("http://localhost:3000", "https://localhost:3443"):
        req = urllib.request.Request(B + "/health", method="GET", headers={"Origin": origine})
        with urllib.request.urlopen(req, timeout=30) as rep:  # nosec B310
            acao = rep.headers.get("Access-Control-Allow-Origin")
        show(f"production (F10) : origine {origine} sans Access-Control-Allow-Origin", acao is None, acao)


def verifier_scanner():
    print("== Detection des donnees interdites (cas fabriques) ==")
    for nom, doc in (("URL interne", {"info": {"description": "voir https://kikan.interne"}}),
                     ("adresse IP", {"x": ["serveur 10.0.0.12"]}),
                     ("adresse e-mail", {"x": {"y": "contact jean.martin@societe.fr"}}),
                     ("exemple", {"schema": {"example": "valeur"}}),
                     ("serveur", {"servers": []})):
        show(f"detection : {nom}", bool(anomalies_de_contenu(doc)))
    show("detection : document neutre accepte", not anomalies_de_contenu({"info": {"description": "Jeton kik_..."}}))


def operations_de(doc):
    return {(methode, chemin): op for chemin, ops in doc["paths"].items() for methode, op in ops.items()}


def verifier_document(doc, texte_commite, texte_exporte):
    from fastapi.routing import iter_route_contexts

    from app.apitoken import DROITS
    from app.main import app
    from app.routers.api_v1 import API_V1_VERSION

    print("== Fichier commite (docs/api/openapi-v1.json) ==")
    if texte_commite == texte_exporte:
        show("fichier commite identique a l'export", True)
    else:
        show("fichier commite identique a l'export", False,
             f"relancez l'export : {EXPORT} ; premiere difference ligne {premiere_difference(texte_commite, texte_exporte)}")

    print("== Contenu du contrat ==")
    show("version du contrat = API_V1_VERSION (MAJEUR.MINEUR.CORRECTIF)",
         doc["info"]["version"] == API_V1_VERSION and bool(re.fullmatch(r"\d+\.\d+\.\d+", API_V1_VERSION)),
         doc["info"]["version"])
    show("seuls les chemins /v1 sont decrits", all(c.startswith("/v1/") for c in doc["paths"]), sorted(doc["paths"]))
    routes_v1 = {}
    for contexte in iter_route_contexts(app.routes):
        if contexte.path.startswith("/v1/"):
            for methode in set(contexte.methods or ()) - {"HEAD", "OPTIONS"}:
                routes_v1[(methode.lower(), contexte.path)] = contexte.endpoint
    operations = operations_de(doc)
    show(f"chaque route /v1 de l'application est decrite ({len(routes_v1)} routes, {len(operations)} operations)",
         set(routes_v1) == set(operations) and len(operations) >= 15, sorted(set(routes_v1) ^ set(operations)))
    sans_sortie, sans_erreurs, droits_faux = [], [], []
    for (methode, chemin), op in sorted(operations.items()):
        succes = [r for code, r in op["responses"].items() if code.startswith("2")]
        # JSON decrit par son schema, ou binaire (PDF scelle, icone, logo, apercu, charte PDF ou source, piece jointe).
        binaires = ("application/pdf", "image/png", "text/markdown", "text/csv; charset=utf-8",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/octet-stream")
        if not succes or not all(
            r.get("content", {}).get("application/json", {}).get("schema")
            or any(r.get("content", {}).get(m, {}).get("schema", {}).get("format") == "binary" for m in binaires)
            for r in succes
        ):
            sans_sortie.append(f"{methode} {chemin}")
        if not {"401", "429"} <= set(op["responses"]):
            sans_erreurs.append(f"{methode} {chemin}")
        source = inspect.getsource(routes_v1[(methode, chemin)]) if (methode, chemin) in routes_v1 else ""
        # Premiere garde de la route (la plus a gauche) : auth.need("x") ou auth.need_un("x", "y", ...) (l'un ou l'autre
        # droit ouvre la route, issue #483), ou refus neutre 404 explicite (if not auth.has("x") ... raise HTTPException(404),
        # ex. etat de purge RGPD reserve a rgpd_lecture et portee globale) ; une garde plus loin dans le corps
        # (ex. tickets_interne, modification d'un ticket existant) n'est pas le droit declare par la route.
        exige = re.search(r'auth\.need(?:_un)?\(([^)]*)\)', source)
        if exige:
            exige_set = set(re.findall(r'"(\w+)"', exige.group(1)))
        else:
            garde_404 = re.search(
                r'if\s+not\s+auth\.has\(\s*"(\w+)"\s*\)(?:\s+or\s+not\s+auth\.scope\.globale)?'
                r'\s*:\s*\n\s*raise HTTPException\(404',
                source,
            )
            exige_set = {garde_404.group(1)} if garde_404 else set()
        declare = op.get("x-kikan-droit")
        declare_set = set(declare) if isinstance(declare, list) else ({declare} if declare else set())
        if exige_set != declare_set or not declare_set <= set(DROITS):
            droits_faux.append(f"{methode} {chemin} : declare {declare}, exige {sorted(exige_set) or None}")
        needs_incond = []
        if source:
            fn = ast.parse(textwrap.dedent(source)).body[0]
            for stmt in fn.body:
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    appel_ast = stmt.value
                    if (isinstance(appel_ast.func, ast.Attribute) and isinstance(appel_ast.func.value, ast.Name)
                            and appel_ast.func.value.id == "auth"):
                        if appel_ast.func.attr == "need":
                            needs_incond.extend(
                                a.value for a in appel_ast.args
                                if isinstance(a, ast.Constant) and isinstance(a.value, str)
                            )
                            continue
                        if appel_ast.func.attr == "need_un":
                            continue
                if isinstance(stmt, (ast.If, ast.Try, ast.For, ast.While, ast.With, ast.Return)):
                    break
        if len(needs_incond) >= 2 and "x-kikan-droits-cumules" not in op:
            droits_faux.append(f"{methode} {chemin} : x-kikan-droits-cumules manquant (exige {needs_incond})")
        if "x-kikan-droits-cumules" in op:
            cumules = op["x-kikan-droits-cumules"]
            if (not isinstance(cumules, list) or len(cumules) < 2
                    or len(cumules) != len(set(cumules))
                    or set(cumules) != set(needs_incond) or not set(cumules) <= set(DROITS)):
                droits_faux.append(f"{methode} {chemin} : cumules {cumules}, exige {needs_incond or None}")
    show("chaque operation decrit sa reponse (modele de sortie)", not sans_sortie, sans_sortie)
    show("chaque operation documente 401 et 429", not sans_erreurs, sans_erreurs)
    show("x-kikan-droit = droit(s) exige(s) par le code (auth.need ou auth.need_un), pour chaque operation",
         not droits_faux, droits_faux)
    manquants = [f"{m} {c}" for m, c in ECRITURES_TICKET_REFUSEES_SI_SECURITE
                 if "securite" not in operations.get((m, c), {}).get("responses", {}).get("403", {}).get("description", "")]
    show("403 des ecritures sur un ticket de securite documente (statut, commentaires, pieces jointes)", not manquants, manquants)
    anomalies = anomalies_de_contenu(doc)
    show("ni serveur, ni exemple, ni URL, ni adresse e-mail ou IP dans le document", not anomalies, anomalies[:5])
    return API_V1_VERSION


def premiere_difference(a, b):
    lignes_a, lignes_b = a.splitlines(), b.splitlines()
    return next((i for i, (x, y) in enumerate(zip(lignes_a, lignes_b)) if x != y), min(len(lignes_a), len(lignes_b))) + 1


def verifier_guide(doc, texte_contrat):
    from app.openapi_v1 import guide_llm_v1

    print("== Guide compact pour LLM (docs/api/guide-llm-v1.md) ==")
    fichier = next((Path(p) for p in GUIDES_CANDIDATS if p and Path(p).is_file()), None)
    show("fichier docs/api/guide-llm-v1.md trouve", fichier is not None, f"cherche dans {[p for p in GUIDES_CANDIDATS if p]}")
    guide = guide_llm_v1()  # comme l'export : document en memoire, champs dans l'ordre des modeles
    if fichier is not None:
        commite = fichier.read_text(encoding="utf-8")
        show("guide commite identique a l'export", commite == guide,
             "" if commite == guide else f"relancez l'export : {EXPORT_GUIDE} ; premiere difference ligne "
                                         f"{premiere_difference(commite, guide)}")
    absentes = [f"{m.upper()} {c}" for (m, c) in operations_de(doc) if f"- {m.upper()} {c} |" not in guide]
    show("chaque operation /v1 a sa ligne dans le guide", not absentes, absentes)
    manquantes = [r for r in REGLES_ATTENDUES if r not in guide]
    show("regles transverses presentes (jeton, perimetre 404, dry_run, id_externe, referentiels, confirmation, exclusions, debit)",
         not manquantes, manquantes)
    def _droit_txt(op):
        if op.get("x-kikan-droits-cumules"):
            return "+".join(op["x-kikan-droits-cumules"])   # tous requis (ET)
        d = op["x-kikan-droit"]
        return "/".join(d) if isinstance(d, list) else d  # l'un OU l'autre droit (issue #483)

    droits = [f"{m} {c}" for (m, c), op in operations_de(doc).items()
              if (op.get("x-kikan-droit") or op.get("x-kikan-droits-cumules"))
              and f"- {m.upper()} {c} | {_droit_txt(op)} |" not in guide]
    show("droit de chaque route repris dans le guide", not droits, droits)
    show("guide sans URL, adresse e-mail ou IP", not anomalies_de_contenu(guide), anomalies_de_contenu(guide)[:3])
    tokens_guide, tokens_contrat = len(guide) // 4, len(texte_contrat) // 4
    print(f"INFO taille estimee (caracteres / 4) : guide {tokens_guide} tokens, contrat OpenAPI {tokens_contrat} tokens "
          f"(rapport {tokens_contrat / max(tokens_guide, 1):.1f})")
    show(f"guide au plus {int(GUIDE_PART_MAX * 100)} % du contrat en tokens", tokens_guide <= GUIDE_PART_MAX * tokens_contrat,
         f"{tokens_guide} / {tokens_contrat}")


def verifier_reponse_reelle(doc, version):
    print("== Reponse reelle de GET /v1/me ==")
    statut, corps = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
    adm = json.loads(corps)["access_token"] if statut == 200 else None
    statut, corps = call("POST", "/integrations/tokens", {"nom": "ZZOA contrat", "source": "zzoa", "droits": ["tickets_lecture"],
                                                          "portee_globale": True, "jours": 1}, adm)
    jeton = json.loads(corps).get("jeton") if statut in (200, 201) else None
    show("jeton de test cree", bool(jeton), statut)
    statut, corps = call("GET", "/v1/me", token=jeton)
    me = json.loads(corps) if statut == 200 else {}
    show("GET /v1/me renvoie api_version = version du contrat", me.get("api_version") == version, me.get("api_version"))
    attendues = set(doc["components"]["schemas"]["MeOut"]["properties"])
    show("champs reels de GET /v1/me = champs du contrat", set(me) == attendues, sorted(set(me) ^ attendues))
    statut, corps = call("GET", "/v1/tickets/natures", token=jeton)
    natures = json.loads(corps) if statut == 200 else []
    attendues = set(doc["components"]["schemas"]["NatureOut"]["properties"])
    show("champs reels de GET /v1/tickets/natures = champs du contrat",
         bool(natures) and all(set(n) == attendues for n in natures), statut)
    statut, corps = call("GET", "/openapi.json")
    show("developpement : /openapi.json servi (200), masque seulement en production", statut == 200, statut)


if (os.environ.get("KIKAN_ENV") or "production").strip().lower() == "production":
    verifier_production()
else:
    verifier_scanner()
    from app.openapi_v1 import texte_v1

    fichier = next((Path(p) for p in FICHIERS_CANDIDATS if p and Path(p).is_file()), None)
    show("fichier docs/api/openapi-v1.json trouve", fichier is not None, f"cherche dans {[p for p in FICHIERS_CANDIDATS if p]}")
    if fichier is not None:
        texte_commite = fichier.read_text(encoding="utf-8")
        texte_exporte = texte_v1()
        document = json.loads(texte_exporte)
        version_contrat = verifier_document(document, texte_commite, texte_exporte)
        verifier_guide(document, texte_exporte)
        verifier_reponse_reelle(document, version_contrat)

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
