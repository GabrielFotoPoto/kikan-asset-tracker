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

"""Couverture de l'API /v1 (lot 0a-1) : chaque route interne est declaree dans docs/api/couverture-v1.yml.

Lance par tests/run_all.sh dans le conteneur API (tests/run_all.sh y ecrit le fichier de couverture dans le /tmp prive du conteneur). Echoue si :
- une route de l'application n'est pas declaree ;
- une entree vise une route disparue (entree orpheline) ;
- une cible v1 n'existe pas ;
- le nombre d'entrees a_couvrir depasse le seuil commite ;
- une entree est mal formee (statut absent ou multiple, categorie inconnue, motif vide, lot non declare, cle en double).
Objectif : un LLM doit pouvoir piloter tout Kikan par /v1 ; seules sont exclues les categories ou une machine n'a rien a faire
(authentification humaine, signature du salarie ou attestation humaine, libre-service du salarie, technique, creation d'un
acces machine). L'administration n'est plus une exclusion.
Controle aussi que chaque lecture /v1 (GET, et POST classe lecture) est declaree dans app/lectures_regles.py : tracee, sans
trace par choix, ou en attente de son lot (L2, L3, L4).
Le verificateur est d'abord teste sur une application et un fichier de couverture fictifs, en memoire.
"""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, "/app")

import yaml

# acces-machine : creation d'un jeton d'API ou changement de son mode, exclus dans tous les cas (une IA ne fabrique jamais de
# nouvel acces machine et n'elargit pas celui d'un jeton).
CATEGORIES = {"authentification", "signature-humaine", "portail-salarie", "technique", "acces-machine", "suppression-ecran",
              "decision-ecran"}
# suppression-ecran n'est pas une categorie fourre-tout : elle ne vaut que pour ces suppressions irreversibles (VM et sources EDR).
ROUTES_SUPPRESSION_ECRAN = {"DELETE /vm/{vm_id}", "DELETE /vm/sources/{source_id}", "DELETE /edr/sources/{source_id}"}
# decision-ecran : liste fermee des decisions laissees a une personne (2026-12-23 et 2026-12-24). Aucune autre route ne prend cette
# categorie, et aucune de celles-ci ne redevient une dette ou une route /v1 sans modifier cette liste.
ROUTES_DECISION_ECRAN = {
    "POST /users/comptes-demandeurs-lot",
    "POST /users/{user_id}/compte-demandeur",
    "POST /auth/accounts",
    "POST /auth/accounts/{account_id}/reset-password",
    "PUT /auth/sso/admin/reglages",
    "GET /parametres/durees-connexion",
    "PUT /parametres/durees-connexion",
    "GET /parametres/durees-jetons-assistant",
    "PUT /parametres/durees-jetons-assistant",
    "POST /auth/sso/admin/activer",
    "POST /auth/sso/admin/desactiver",
    "PUT /admin/ldap",
    "POST /rgpd/purge",
    "POST /rgpd/purge-audit",
    "POST /rgpd/purge-tickets",
    "POST /rgpd/purge-stats-tickets",
    "POST /revues/{revue_id}/cloturer",
    "POST /storage/migrer",
    "POST /auth/accounts/{account_id}/lier-sso",
    "POST /auth/accounts/{account_id}/delier-sso",
    "DELETE /entites/{entite_id}",
    "POST /rgpd/ged/confirmer",
    "POST /rgpd/quarantaine/restaurer",
    "POST /rgpd/quarantaine/supprimer",
    "POST /revues/retraits/confirmer",
}
STATUTS = ("v1", "exclusion", "a_couvrir")
# Sous-lots du lot 0 ("0d-3") ou lots ulterieurs nommes ("1b-suppressions-et-reforme"), declares dans la cle "lots".
CODE_LOT = re.compile(r"^(0[a-e]-[1-9]|[1-9][a-z]-[a-z0-9]+(-[a-z0-9]+)*)$")
ROUTE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE) /\S*$")
METHODES_IGNOREES = {"HEAD", "OPTIONS"}
MOTIF_MIN = 10
# /tmp : tmpfs prive du conteneur API de test, seul emplacement inscriptible (systeme de fichiers en lecture seule).
FICHIERS_CANDIDATS = (os.environ.get("KIKAN_COUVERTURE_V1", ""), "/tmp/kikan-couverture-v1.yml",  # nosec B108
                      "docs/api/couverture-v1.yml")

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


class _ChargeurStrict(yaml.SafeLoader):
    """SafeLoader qui refuse les cles en double (PyYAML garderait silencieusement la derniere)."""


def _mapping_sans_doublon(loader, node, deep=False):
    vues = set()
    for cle_node, _ in node.value:
        cle = loader.construct_object(cle_node, deep=deep)
        if cle in vues:
            raise yaml.constructor.ConstructorError(None, None, f"cle en double : {cle}", cle_node.start_mark)
        vues.add(cle)
    return loader.construct_mapping(node, deep=deep)


_ChargeurStrict.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping_sans_doublon)


def charger_couverture(texte: str):
    return yaml.load(texte, Loader=_ChargeurStrict)  # nosec B506 - chargeur derive de SafeLoader


def est_v1(route: str) -> bool:
    chemin = route.split(" ", 1)[1]
    return chemin == "/v1" or chemin.startswith("/v1/")


def routes_de(application) -> set:
    """Couples "METHODE /chemin" de l'application, routes des routeurs inclus et routes generees comprises.

    Depuis FastAPI 0.16x, app.routes contient des routeurs inclus (_IncludedRouter) : iter_route_contexts les deplie.
    Les routes de documentation de FastAPI (/docs, /redoc, /openapi.json), absentes en production, sont ignorees.
    """
    try:
        from fastapi.routing import iter_route_contexts
        candidates = list(iter_route_contexts(application.routes))
    except ImportError:
        candidates = list(application.routes)
    documentation = {application.openapi_url, application.docs_url, application.redoc_url}
    if application.docs_url:
        documentation.add(application.swagger_ui_oauth2_redirect_url)
    routes = set()
    for route in candidates:
        chemin = getattr(route, "path", None)
        if not chemin or chemin in documentation:
            continue
        for methode in sorted(set(getattr(route, "methods", None) or ()) - METHODES_IGNOREES):
            routes.add(f"{methode} {chemin}")
    return routes


def _verifier_entree(route, entree, routes_v1, lots):
    """Erreurs de forme et de cible d'une entree ; renvoie (statut ou None, erreurs)."""
    if not isinstance(route, str) or not ROUTE.match(route):
        return None, [("format", f"cle invalide (attendu 'METHODE /chemin') : {route!r}")]
    if est_v1(route):
        return None, [("format", f"{route} : une route /v1 ne se declare pas dans la couverture")]
    if not isinstance(entree, dict):
        return None, [("format", f"{route} : entree vide ou mal formee")]
    inconnues = set(entree) - set(STATUTS) - {"note"}
    statuts = [s for s in STATUTS if s in entree]
    erreurs = [("format", f"{route} : cle inconnue {sorted(inconnues)}")] if inconnues else []
    if len(statuts) != 1:
        return None, erreurs + [("format", f"{route} : exactement un statut attendu parmi {STATUTS}, trouve {statuts}")]
    if "note" in entree and (not isinstance(entree["note"], str) or not entree["note"].strip()):
        erreurs.append(("format", f"{route} : note vide"))
    statut = statuts[0]
    valeur = entree[statut]
    if statut == "v1":
        if not isinstance(valeur, str) or not ROUTE.match(valeur) or not est_v1(valeur):
            erreurs.append(("format", f"{route} : cible v1 invalide {valeur!r} (attendu 'METHODE /v1/...')"))
        elif valeur not in routes_v1:
            erreurs.append(("cible_v1", f"{route} : la cible {valeur} n'existe pas"))
    elif statut == "exclusion":
        if not isinstance(valeur, dict) or set(valeur) != {"categorie", "motif"}:
            erreurs.append(("format", f"{route} : exclusion attendue sous la forme {{categorie, motif}}"))
        else:
            if valeur["categorie"] not in CATEGORIES:
                erreurs.append(("format", f"{route} : categorie inconnue {valeur['categorie']!r}"))
            elif valeur["categorie"] == "suppression-ecran" and route not in ROUTES_SUPPRESSION_ECRAN:
                erreurs.append(("format", f"{route} : suppression-ecran est reservee aux suppressions VM et sources EDR"))
            elif valeur["categorie"] == "decision-ecran" and route not in ROUTES_DECISION_ECRAN:
                erreurs.append(("format", f"{route} : decision-ecran est reservee aux decisions listees"))
            if not isinstance(valeur["motif"], str) or len(valeur["motif"].strip()) < MOTIF_MIN:
                erreurs.append(("format", f"{route} : motif absent ou trop court"))
    else:
        if not isinstance(valeur, dict) or set(valeur) != {"lot"}:
            erreurs.append(("format", f"{route} : a_couvrir attendu sous la forme {{lot: '0d-3'}}"))
        elif valeur["lot"] not in lots:
            erreurs.append(("format", f"{route} : lot {valeur['lot']!r} absent de la cle lots"))
    return statut, erreurs


def verifier(routes: set, couverture) -> tuple:
    """Confronte les routes de l'application au fichier de couverture. Renvoie (erreurs [(nature, message)], totaux)."""
    totaux = {statut: 0 for statut in STATUTS}
    if not isinstance(couverture, dict) or couverture.get("version") != 1 or not isinstance(couverture.get("routes"), dict):
        return [("format", "fichier attendu : version: 1 et un dictionnaire routes")], totaux
    seuil = couverture.get("seuil_a_couvrir")
    if not isinstance(seuil, int) or isinstance(seuil, bool) or seuil < 0:
        return [("format", "seuil_a_couvrir doit etre un entier positif ou nul")], totaux
    lots = couverture.get("lots")
    if not isinstance(lots, dict) or not all(isinstance(code, str) and CODE_LOT.match(code) and isinstance(objet, str)
                                             and objet.strip() for code, objet in lots.items()):
        return [("format", "lots doit associer des codes ('0d-3', '1b-suppressions') a leur objet")], totaux
    routes_v1 = {r for r in routes if est_v1(r)}
    internes = routes - routes_v1
    declarees = couverture["routes"]
    erreurs = []
    for route, entree in declarees.items():
        statut, erreurs_entree = _verifier_entree(route, entree, routes_v1, lots)
        erreurs.extend(erreurs_entree)
        if statut:
            totaux[statut] += 1
    erreurs.extend(("non_declaree", f"{r} n'est pas declaree dans la couverture") for r in sorted(internes - set(declarees)))
    erreurs.extend(("orpheline", f"{r} est declaree mais n'existe plus") for r in sorted(set(declarees) - internes)
                   if isinstance(r, str) and ROUTE.match(r) and not est_v1(r))
    if totaux["a_couvrir"] > seuil:
        erreurs.append(("seuil", f"{totaux['a_couvrir']} entrees a_couvrir pour un seuil de {seuil} : couvrir ou exclure, ne pas monter le seuil"))
    return erreurs, totaux


LOTS_LECTURES = {"L2", "L3", "L4"}


def verifier_lectures(routes: set, par_post: set, tracees, sans_trace, a_tracer: dict) -> list:
    """Lectures /v1 de l'application face aux trois listes : une liste et une seule, aucune entree orpheline, lot connu."""
    lectures = {r for r in routes if est_v1(r) and r.startswith("GET ")} | {f"POST {p}" for p in par_post if f"POST {p}" in routes
                                                                          and p.startswith("/v1/")}
    declarees = [*tracees, *sans_trace, *a_tracer]
    return ([f"{r} : lecture ni tracee, ni declaree sans trace, ni inscrite a un lot" for r in sorted(lectures - set(declarees))]
            + [f"{r} : declaree deux fois" for r in sorted({r for r in declarees if declarees.count(r) > 1})]
            + [f"{r} : declaree mais absente des lectures /v1" for r in sorted(set(declarees) - lectures)]
            + [f"{r} : lot {lot} inconnu" for r, lot in sorted(a_tracer.items()) if lot not in LOTS_LECTURES])


def natures(erreurs) -> set:
    return {nature for nature, _ in erreurs}


# ---------------------------------------------------------------------------------------------------------------------
# 1. Le verificateur lui-meme, sur une application et une couverture fictives en memoire
# ---------------------------------------------------------------------------------------------------------------------
print("== Verificateur (application et couverture fictives) ==")
from fastapi import APIRouter, FastAPI

fictive = FastAPI()
zz = APIRouter(prefix="/zz")


def _register_fictif(kind):
    """Comme parametres._register : routes creees dans une fonction, pour plusieurs types."""
    @zz.get(f"/{kind}")
    def lister():
        return []

    @zz.delete(f"/{kind}/{{item_id}}")
    def supprimer(item_id: int):
        return None


for _kind in ("types", "services"):
    _register_fictif(_kind)
v1_fictif = APIRouter(prefix="/v1")


@v1_fictif.get("/zz")
def _v1_lister():
    return []


fictive.include_router(zz)
fictive.include_router(v1_fictif)
routes_fictives = routes_de(fictive)
attendues = {"GET /zz/types", "DELETE /zz/types/{item_id}", "GET /zz/services", "DELETE /zz/services/{item_id}", "GET /v1/zz"}
show("routes des routeurs inclus et routes generees dans une fonction relevees, documentation ignoree",
     routes_fictives == attendues, sorted(routes_fictives ^ attendues))

COUVERTURE_FICTIVE = """
version: 1
seuil_a_couvrir: 1
lots:
  "0b-1": "Lot fictif."
  "0d-1": "Lot fictif."
  "1a-fictif": "Lot fictif."
routes:
  "GET /zz/types":
    v1: "GET /v1/zz"
  "DELETE /zz/types/{item_id}":
    exclusion: {categorie: technique, motif: "Gestion du referentiel fictif."}
  "GET /zz/services":
    a_couvrir: {lot: "0b-1"}
  "DELETE /zz/services/{item_id}":
    exclusion: {categorie: technique, motif: "Gestion du referentiel fictif."}
    note: "Entree fictive."
"""


def cas(texte_modifie=None, routes=None):
    texte = COUVERTURE_FICTIVE if texte_modifie is None else texte_modifie
    return verifier(routes_fictives if routes is None else routes, charger_couverture(texte))


err, tot = cas()
show("couverture fictive complete : aucune erreur, totaux justes", not err and tot == {"v1": 1, "exclusion": 2, "a_couvrir": 1},
     f"{err} {tot}")

fictive.get("/zz/nouvelle")(lambda: None)
err, _ = cas(routes=routes_de(fictive))
show("route fictive ajoutee sans entree -> echec 'non declaree'",
     natures(err) == {"non_declaree"} and any("GET /zz/nouvelle" in m for _, m in err), err)

err, _ = cas(COUVERTURE_FICTIVE + '  "GET /zz/disparue":\n    a_couvrir: {lot: "0d-1"}\n')
show("entree orpheline -> echec 'orpheline' (et le seuil compte l'entree)",
     "orpheline" in natures(err) and any("GET /zz/disparue" in m for _, m in err), err)

err, _ = cas(COUVERTURE_FICTIVE.replace('v1: "GET /v1/zz"', 'v1: "GET /v1/zz-inexistante"'))
show("cible v1 inexistante -> echec 'cible_v1'", natures(err) == {"cible_v1"}, err)

err, _ = cas(COUVERTURE_FICTIVE.replace('v1: "GET /v1/zz"', 'v1: "POST /v1/zz"'))
show("cible v1 avec une methode qui n'existe pas -> echec 'cible_v1'", natures(err) == {"cible_v1"}, err)

err, _ = cas(COUVERTURE_FICTIVE.replace("seuil_a_couvrir: 1", "seuil_a_couvrir: 0"))
show("seuil a_couvrir depasse -> echec 'seuil'", natures(err) == {"seuil"}, err)

# Derniere exclusion du fichier fictif (celle qui porte une note) et cle lots, cibles des modifications ci-dessous.
EXCLUSION_NOTEE = 'categorie: technique, motif: "Gestion du referentiel fictif."}\n    note'
LOTS_FICTIFS = 'lots:\n  "0b-1": "Lot fictif."\n  "0d-1": "Lot fictif."\n  "1a-fictif": "Lot fictif."\n'
MAL_FORMES = {
    "categorie hors liste fermee": COUVERTURE_FICTIVE.replace(EXCLUSION_NOTEE, EXCLUSION_NOTEE.replace("technique", "confort")),
    "categorie administration, retiree de la liste fermee":
        COUVERTURE_FICTIVE.replace(EXCLUSION_NOTEE, EXCLUSION_NOTEE.replace("technique", "administration")),
    "motif vide": COUVERTURE_FICTIVE.replace('motif: "Gestion du referentiel fictif."}\n    note', 'motif: ""}\n    note'),
    "deux statuts sur une entree": COUVERTURE_FICTIVE.replace('v1: "GET /v1/zz"', 'v1: "GET /v1/zz"\n    a_couvrir: {lot: "0d-1"}'),
    "aucun statut": COUVERTURE_FICTIVE.replace('v1: "GET /v1/zz"', 'note: "sans statut"'),
    "lot absent de la cle lots": COUVERTURE_FICTIVE.replace('lot: "0b-1"', 'lot: "1z-inconnu"'),
    "ancien lot fourre-tout 'ulterieur'": COUVERTURE_FICTIVE.replace('lot: "0b-1"', 'lot: "ulterieur"'),
    "code de lot mal forme dans la cle lots": COUVERTURE_FICTIVE.replace('"1a-fictif": "Lot fictif."', '"un jour": "Lot fictif."'),
    "lot sans objet dans la cle lots": COUVERTURE_FICTIVE.replace('"1a-fictif": "Lot fictif."', '"1a-fictif": ""'),
    "cle lots absente": COUVERTURE_FICTIVE.replace(LOTS_FICTIFS, ""),
    "cible v1 hors /v1": COUVERTURE_FICTIVE.replace('v1: "GET /v1/zz"', 'v1: "GET /zz/types"'),
    "route /v1 declaree comme route interne": COUVERTURE_FICTIVE + '  "GET /v1/zz":\n    v1: "GET /v1/zz"\n',
    "seuil negatif": COUVERTURE_FICTIVE.replace("seuil_a_couvrir: 1", "seuil_a_couvrir: -1"),
}
for libelle, texte in MAL_FORMES.items():
    # Un remplacement sans effet laisserait passer le cas a vide : on exige que le texte ait change.
    err, _ = cas(texte) if texte != COUVERTURE_FICTIVE else ([], None)
    show(f"entree mal formee ({libelle}) -> echec 'format'", "format" in natures(err), err or "cas de test sans effet")

# Categorie ajoutee le 2026-11-28 pour la creation d'un jeton d'API : acceptee comme les autres categories fermees.
ACCES_MACHINE = COUVERTURE_FICTIVE.replace(EXCLUSION_NOTEE, EXCLUSION_NOTEE.replace("technique", "acces-machine"))
err, tot = cas(ACCES_MACHINE) if ACCES_MACHINE != COUVERTURE_FICTIVE else (["cas de test sans effet"], None)
show("categorie acces-machine acceptee (creation d'un jeton d'API)",
     not err and tot == {"v1": 1, "exclusion": 2, "a_couvrir": 1}, f"{err} {tot}")

def nature_suppression_ecran(route):
    entree = {"exclusion": {"categorie": "suppression-ecran", "motif": "Suppression a l'ecran seulement."}}
    return natures(_verifier_entree(route, entree, set(), {})[1])


show("suppression-ecran acceptee sur les seules suppressions VM",
     all(not nature_suppression_ecran(r) for r in ROUTES_SUPPRESSION_ECRAN))
refusees = ("DELETE /assets/{asset_id}", "DELETE /vm/{vm_id}/note", "PUT /vm/{vm_id}", "POST /vm/sources/{source_id}", "GET /vm/{vm_id}")
show("suppression-ecran refusee ailleurs (autre route ou autre methode)",
     all("format" in nature_suppression_ecran(r) for r in refusees))

def nature_decision_ecran(route):
    entree = {"exclusion": {"categorie": "decision-ecran", "motif": "Decision prise a l'ecran."}}
    return natures(_verifier_entree(route, entree, set(), {})[1])


show("decision-ecran acceptee sur les seules decisions listees",
     all(not nature_decision_ecran(r) for r in ROUTES_DECISION_ECRAN))
refusees = ("DELETE /assets/{asset_id}", "GET /entites/{entite_id}", "GET /rgpd/purge-preview", "GET /admin/ldap")
show("decision-ecran refusee ailleurs (autre route ou autre methode)",
     all("format" in nature_decision_ecran(r) for r in refusees))

try:
    charger_couverture(COUVERTURE_FICTIVE + '  "GET /zz/types":\n    a_couvrir: {lot: "0d-1"}\n')
    doublon_refuse = False
except yaml.YAMLError:
    doublon_refuse = True
show("cle en double dans le fichier -> refusee a la lecture", doublon_refuse)

ROUTES_LECTURES = {"GET /v1/zz", "POST /v1/zz/recherche", "POST /v1/zz", "GET /zz/interne"}
for libelle, routes, listes, attendu in (
        ("listes completes : aucune erreur", ROUTES_LECTURES, (["GET /v1/zz"], [], {"POST /v1/zz/recherche": "L2"}), []),
        ("nouvelle lecture GET non declaree -> echec", ROUTES_LECTURES | {"GET /v1/zz/nouvelle"},
         (["GET /v1/zz"], ["POST /v1/zz/recherche"], {}), ["GET /v1/zz/nouvelle"]),
        ("POST de lecture non declare -> echec", ROUTES_LECTURES, (["GET /v1/zz"], [], {}), ["POST /v1/zz/recherche"]),
        ("lecture declaree deux fois -> echec", ROUTES_LECTURES,
         (["GET /v1/zz"], ["GET /v1/zz", "POST /v1/zz/recherche"], {}), ["GET /v1/zz : declaree deux fois"]),
        ("entree orpheline et lot inconnu -> echec", ROUTES_LECTURES,
         (["GET /v1/zz", "POST /v1/zz/recherche"], [], {"GET /v1/zz/disparue": "L9"}), ["absente", "lot L9 inconnu"])):
    erreurs = verifier_lectures(routes, {"/v1/zz/recherche", "/zz/interne"}, *listes)
    show(libelle, len(erreurs) == len(attendu) and all(any(a in e for e in erreurs) for a in attendu), erreurs)

# ---------------------------------------------------------------------------------------------------------------------
# 2. L'application reelle face a docs/api/couverture-v1.yml
# ---------------------------------------------------------------------------------------------------------------------
print("== Couverture reelle (docs/api/couverture-v1.yml) ==")
fichier = next((Path(p) for p in FICHIERS_CANDIDATS if p and Path(p).is_file()), None)
show("fichier de couverture trouve", fichier is not None, f"cherche dans {[p for p in FICHIERS_CANDIDATS if p]}")
if fichier is not None:
    from app.main import app

    try:
        couverture = charger_couverture(fichier.read_text(encoding="utf-8"))
        lecture = None
    except yaml.YAMLError as exc:
        couverture, lecture = None, str(exc).splitlines()[0]
    show("fichier de couverture lisible (YAML valide, sans cle en double)", lecture is None, lecture or "")
    routes_app = routes_de(app)
    erreurs, totaux = verifier(routes_app, couverture)
    internes = len([r for r in routes_app if not est_v1(r)])
    print(f"INFO routes : {len(routes_app)} dont {internes} internes et {len(routes_app) - internes} en /v1 ; "
          f"v1={totaux['v1']} exclusion={totaux['exclusion']} a_couvrir={totaux['a_couvrir']} "
          f"(seuil {couverture.get('seuil_a_couvrir') if isinstance(couverture, dict) else '?'})")
    controles = {
        "format": "toutes les entrees sont bien formees",
        "non_declaree": "toute route interne est declaree",
        "orpheline": "aucune entree orpheline",
        "cible_v1": "toute cible v1 existe",
        "seuil": "le nombre d'entrees a_couvrir ne depasse pas le seuil",
    }
    for nature, libelle in controles.items():
        messages = [m for n, m in erreurs if n == nature]
        show(libelle, not messages, "; ".join(messages[:8]) + (f" ... (+{len(messages) - 8})" if len(messages) > 8 else ""))
    from app import lectures_regles
    from app.main import LECTURES_PAR_POST

    erreurs_lectures = verifier_lectures(routes_app, LECTURES_PAR_POST, lectures_regles.LECTURES_TRACEES,
                                         lectures_regles.LECTURES_SANS_TRACE, lectures_regles.LECTURES_A_TRACER)
    show("toute lecture /v1 est tracee, declaree sans trace (aucun lot en attente)", not erreurs_lectures,
         "; ".join(erreurs_lectures[:8]))
    show("aucune lecture /v1 en attente de trace (LECTURES_A_TRACER vide)", not lectures_regles.LECTURES_A_TRACER,
         ", ".join(sorted(lectures_regles.LECTURES_A_TRACER)[:8]))
    declarees = couverture.get("routes", {}) if isinstance(couverture, dict) else {}
    reclassees = sorted(r for r in ROUTES_DECISION_ECRAN
                        if declarees.get(r, {}).get("exclusion", {}).get("categorie") != "decision-ecran")
    show("chaque decision laissee a l'ecran est une exclusion decision-ecran", not reclassees, "; ".join(reclassees))
    from app import confirmation_regles

    deploiement = declarees.get("POST /tickets/{ticket_id}/correctif/deploiement", {})
    confirmable = ("POST", "/v1/tickets/{reference}/correctif/deploiement") in confirmation_regles.CONFIRMABLES
    show("deploiement general : la note dit le refus de l'assistant tant que la route n'est pas confirmable",
         confirmable or "jeton assistant refuse" in deploiement.get("note", ""), deploiement.get("note", ""))
    seuil = couverture.get("seuil_a_couvrir") if isinstance(couverture, dict) else None
    if isinstance(seuil, int) and totaux["a_couvrir"] < seuil:
        print(f"INFO le seuil peut baisser a {totaux['a_couvrir']} (seuil_a_couvrir dans docs/api/couverture-v1.yml)")

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
