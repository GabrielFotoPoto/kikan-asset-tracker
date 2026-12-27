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

"""Referentiels en lecture sur /v1 (lot 0b-1) : GET /v1/referentiels/{type}, version, ETag et 304, droits, perimetre.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/referentiels_check.py

Cree des entites, des valeurs de listes et des jetons ZZRF (nettoyage : tests/cleanup_test_data.sql). Donnees fictives
seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII (independant du lanceur).
"""
import json
import os
import socket
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TYPES = ("services", "types-materiel", "categories-besoin", "natures-ticket", "entites", "postes")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, token=None, headers=None, base=B):
    """(statut, corps brut, en-tetes en minuscules) ; le jeton est envoye en Bearer (session ou jeton d'API)."""
    h = {"Content-Type": "application/json", **(headers or {})}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, e.read(), {k.lower(): v for k, v in e.headers.items()}


def j(method, path, payload=None, token=None, headers=None):
    s, b, h = call(method, path, payload, token or ADM, headers)
    try:
        return s, json.loads(b) if b else None, h
    except ValueError:
        return s, b, h


s, b, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = json.loads(b)["access_token"] if s == 200 else None
if not ADM:
    sys.exit("Connexion admin impossible")


def ref(type_, token, headers=None):
    return j("GET", "/v1/referentiels/" + type_, token=token, headers=headers)


def codes(corps):
    return [e["code"] for e in corps["elements"]] if isinstance(corps, dict) else []


def entite(code, parent=None, actif=True):
    s, r, _ = j("POST", "/entites", {"code": code, "nom": "Entite fictive " + code, "code_parent": parent, "actif": actif})
    if s == 409:
        r = next(e for e in j("GET", "/entites")[1] if e["code"] == code)
    return r["id"]


def valeur(kind, nom, actif=True):
    s, r, _ = j("POST", "/parametres/" + kind, {"nom": nom, "actif": actif})
    if s == 409:
        r = next(x for x in j("GET", "/parametres/" + kind)[1] if x["nom"] == nom)
    return r["id"]


def jeton(nom, droits, entites=None):
    corps = {"nom": nom, "source": "zzrf", "droits": droits, "jours": 1,
             "portee_globale": entites is None, "entites": entites or []}
    s, r, _ = j("POST", "/integrations/tokens", corps)
    return r.get("jeton") if s == 201 else None


print("== Preparation (donnees fictives ZZRF) ==")
EA = entite("ZZRF-A")
entite("ZZRF-A1", parent="ZZRF-A")
entite("ZZRF-B")
entite("ZZRF-X", actif=False)
valeur("services", "ZZRF Comptabilite")
ANCIEN = valeur("services", "ZZRF Ancien service", actif=False)
valeur("types", "ZZRF portable")
valeur("categories-besoin", "ZZRF PC avec pave numerique")
LOCAL = jeton("ZZRF jeton perimetre A", ["referentiels_lecture"], [EA])
GLOBAL = jeton("ZZRF jeton global", ["referentiels_lecture", "tickets_lecture"])
SANS = jeton("ZZRF jeton sans droit", ["assets_lecture", "users_lecture", "tickets_lecture"])
show("jetons de test crees (le droit referentiels_lecture est accepte)", all((LOCAL, GLOBAL, SANS)))

print("== Authentification et droits ==")
s, r, _ = ref("services", None)
show("sans jeton : 401", s == 401, s)
s, r, _ = ref("services", "kik_jeton-fictif-invalide")
show("jeton invalide : 401", s == 401, s)
s, r, _ = ref("services", ADM)
show("une session de l'interface n'ouvre pas /v1 : 401", s == 401, s)
for type_ in ("services", "entites", "inconnu"):
    s, r, _ = ref(type_, SANS)
    show(f"sans referentiels_lecture : 403 ({type_}, avant tout controle du type)", s == 403 and r == {"detail": "Droit insuffisant pour ce jeton"}, (s, r))
s, me, _ = j("GET", "/v1/me", token=GLOBAL)
show("GET /v1/me annonce le droit referentiels_lecture", s == 200 and "referentiels_lecture" in me.get("droits", []), me)

print("== Types inconnus : 404 ==")
for type_ in ("poste", "POSTES", "SERVICES", "services%00", "services%3Bdrop", "x" * 300, "%2E%2E"):
    s, r, _ = ref(type_, GLOBAL)
    show(f"type inconnu {type_[:20]!r} : 404 sans detail interne", s == 404 and r == {"detail": "Referentiel inconnu"}, (s, r))

print("== Lecture de chaque type ==")
lus = {}
for type_ in TYPES:
    s, r, h = ref(type_, GLOBAL)
    lus[type_] = (r, h)
    forme = (s == 200 and isinstance(r, dict) and set(r) == {"type", "version", "elements"} and r["type"] == type_
             and all(set(e) == {"code", "libelle", "alias", "gammes"} and (type_ == "postes" or e["alias"] == [])
                 and (type_ == "categories-besoin" or e["gammes"] == []) and e["code"]
                     for e in r["elements"]))
    show(f"{type_} : 200, forme {{type, version, elements: [code, libelle, alias]}}", forme, (s, str(r)[:120]))
    show(f"{type_} : ETag = version entre guillemets, jamais en cache partage", h.get("etag") == f'"{r["version"]}"'
         and h.get("cache-control") == "no-store", (h.get("etag"), h.get("cache-control")))
services = codes(lus["services"][0])
show("services : valeur active presente, valeur desactivee absente",
     "ZZRF Comptabilite" in services and "ZZRF Ancien service" not in services, services[:10])
show("types-materiel : valeur de test presente", "ZZRF portable" in codes(lus["types-materiel"][0]))
show("categories-besoin : valeur de test presente", "ZZRF PC avec pave numerique" in codes(lus["categories-besoin"][0]))
s, natures, _ = j("GET", "/v1/tickets/natures", token=GLOBAL)
show("natures-ticket : memes codes, dans le meme ordre, que GET /v1/tickets/natures",
     s == 200 and codes(lus["natures-ticket"][0]) == [n["code"] for n in natures], codes(lus["natures-ticket"][0]))
ents_globales = codes(lus["entites"][0])
show("entites (jeton global) : actives seulement, entite desactivee absente",
     {"ZZRF-A", "ZZRF-A1", "ZZRF-B"} <= set(ents_globales) and "ZZRF-X" not in ents_globales, ents_globales)
s, r, _ = ref("entites", LOCAL)
show("entites (jeton limite a ZZRF-A) : son perimetre seulement, sous-entite comprise", s == 200 and codes(r) == ["ZZRF-A", "ZZRF-A1"], codes(r))
show("entites : version propre au perimetre", s == 200 and r["version"] != lus["entites"][0]["version"])
s, r, _ = ref("services", LOCAL)
show("services : liste globale, identique quel que soit le perimetre du jeton", s == 200 and r == lus["services"][0])
texte = json.dumps([lus[t][0] for t in TYPES])
show("aucune donnee personnelle ni identifiant interne (ni @, ni id, ni compteur d'usage)",
     "@" not in texte and '"id"' not in texte and '"utilise"' not in texte and '"actif"' not in texte)

print("== Version, ETag et 304 ==")
v1, etag1 = lus["services"][0]["version"], lus["services"][1].get("etag")
show("ETag de reference lu dans la reponse (les comparaisons suivantes ne sont pas vides)", bool(etag1) and etag1 == f'"{v1}"', etag1)
s, r, h = ref("services", GLOBAL)
show("version stable tant que la liste ne change pas", r["version"] == v1)
s, r, h = ref("services", GLOBAL, {"If-None-Match": etag1})
show("If-None-Match = ETag courant : 304 sans corps, ETag renvoye", s == 304 and r is None and h.get("etag") == etag1, (s, r, h.get("etag")))
s, r, h = ref("services", GLOBAL, {"If-None-Match": "W/" + etag1})
show("forme faible W/ acceptee : 304", s == 304, s)
s, r, h = ref("services", GLOBAL, {"If-None-Match": '"autre", ' + etag1})
show("liste d'ETags contenant le courant : 304", s == 304, s)
s, r, h = ref("services", GLOBAL, {"If-None-Match": '"0000"'})
show("ETag perime : 200 avec la liste", s == 200 and r["version"] == v1, s)
s, r, h = ref("services", LOCAL, {"If-None-Match": etag1})
show("liste globale : le meme ETag vaut pour un autre jeton qui a le droit (304)", s == 304, s)
show("304 seulement apres le controle du droit : sans droit, 403 meme avec le bon ETag",
     ref("services", SANS, {"If-None-Match": etag1})[0] == 403)
NOUVEAU = valeur("services", "ZZRF Nouveau service")
s, r, h = ref("services", GLOBAL, {"If-None-Match": etag1})
v2 = r["version"] if s == 200 else None
show("ajout d'une valeur : nouvelle version, l'ancien ETag renvoie 200 et la nouvelle liste",
     s == 200 and v2 != v1 and "ZZRF Nouveau service" in codes(r) and h.get("etag") == f'"{v2}"', (s, v2))
j("PUT", f"/parametres/services/{NOUVEAU}", {"nom": "ZZRF Nouveau service", "actif": False})
s, r, _ = ref("services", GLOBAL)
show("desactivation : la valeur disparait et la version revient a l'etat precedent (empreinte du contenu)",
     s == 200 and "ZZRF Nouveau service" not in codes(r) and r["version"] == v1, (r["version"], v1))
j("PUT", f"/parametres/services/{ANCIEN}", {"nom": "ZZRF Ancien service renomme", "actif": True})
s, r, _ = ref("services", GLOBAL)
show("reactivation et renommage : la valeur apparait sous son nouveau nom, nouvelle version",
     s == 200 and "ZZRF Ancien service renomme" in codes(r) and r["version"] not in (v1, v2), codes(r)[:8])

print("== Mode complet (#759 : /v1/referentiels/{type}/complet) ==")
PARAM_GLOBAL = jeton("ZZRF jeton complet global", ["referentiels_lecture", "parametrage_lecture"])
PARAM_LOCAL = jeton("ZZRF jeton complet local", ["referentiels_lecture", "parametrage_lecture"], [EA])
show("jetons complet crees", bool(PARAM_GLOBAL and PARAM_LOCAL))
valeur("types", "ZZRF Type inactif", actif=False)
valeur("categories-besoin", "ZZRF Categorie inactive", actif=False)
s_pa, _ = j("POST", "/parametres/postes", {"libelle": "ZZRF Poste Actif"})[0:2]
s_pi, r_pi, _ = j("POST", "/parametres/postes", {"libelle": "ZZRF Poste Inactif"})
if s_pi == 201:
    j("PUT", f"/parametres/postes/{r_pi['id']}", {"libelle": "ZZRF Poste Inactif", "alias": [], "actif": False})

for t in ("services", "types-materiel", "categories-besoin", "postes"):
    s, r, h = ref(t + "/complet", PARAM_GLOBAL)
    forme_c = (s == 200 and isinstance(r, dict) and set(r) == {"type", "version", "elements"}
               and any(e["actif"] is False for e in r["elements"])
               and all(set(e) == {"id", "code", "libelle", "actif", "utilise", "alias", "gammes"}
                       and isinstance(e["id"], int) and isinstance(e["actif"], bool)
                       and isinstance(e["utilise"], int) and e["utilise"] >= 0
                       for e in r["elements"]))
    show(f"{t}/complet : 200, actifs+inactifs, id/actif/utilise", forme_c, (s, len(r.get("elements", [])) if isinstance(r, dict) else r))
    etag_c = h.get("etag")
    s0, r0, h0 = ref(t, PARAM_GLOBAL)
    show(f"{t} simple : ETag distinct de /complet et corps sans id/actif/utilise",
         s0 == 200 and etag_c and etag_c != h0.get("etag")
         and all(set(e) == {"code", "libelle", "alias", "gammes"} for e in r0["elements"]),
         (etag_c, h0.get("etag")))
    show(f"{t}/complet : 304 avec son propre ETag",
         ref(t + "/complet", PARAM_GLOBAL, {"If-None-Match": etag_c})[0] == 304)
    show(f"{t}/complet : sans parametrage_lecture + bon ETag -> 403 (avant 304)",
         ref(t + "/complet", GLOBAL, {"If-None-Match": etag_c})[0] == 403)
    show(f"{t}/complet : portee limitee + bon ETag -> 403 (avant 304)",
         ref(t + "/complet", PARAM_LOCAL, {"If-None-Match": etag_c})[0] == 403)
    show(f"{t}/complet : sans droit + bon ETag -> 403 (avant 304)",
         ref(t + "/complet", SANS, {"If-None-Match": etag_c})[0] == 403)

for t in TYPES:
    s0, r0, h0 = ref(t, PARAM_GLOBAL)
    forme_defaut = (s0 == 200 and isinstance(r0, dict) and set(r0) == {"type", "version", "elements"}
                    and r0["type"] == t and h0.get("etag") == f'"{r0["version"]}"'
                    and all(set(e) == {"code", "libelle", "alias", "gammes"} for e in r0["elements"]))
    show(f"{t} sans complet : forme par defaut inchangee (6 types)", forme_defaut, (s0, str(r0)[:100]))

for t in ("natures-ticket", "entites"):
    show(f"{t}/complet : 422 pour jeton autorise", ref(t + "/complet", PARAM_GLOBAL)[0] == 422)
    show(f"{t}/complet : 403 sans parametrage_lecture (avant 422)", ref(t + "/complet", GLOBAL)[0] == 403)
    show(f"{t}/complet : 403 en portee limitee (avant 422)", ref(t + "/complet", PARAM_LOCAL)[0] == 403)
show("inconnu/complet : 404 pour jeton autorise", ref("inconnu/complet", PARAM_GLOBAL)[0] == 404)
show("inconnu/complet : 403 sans parametrage_lecture (avant 404)", ref("inconnu/complet", GLOBAL)[0] == 403)
show("pas de conflit avec /v1/referentiels/postes/demandes/{id} (403 sans postes_demande, pas 404)",
     j("GET", "/v1/referentiels/postes/demandes/999999999", token=PARAM_GLOBAL)[0] == 403)

print("== Journal : aucun jeton en clair ==")
# Les refus des jetons d'integration partagent un plafond de journalisation (acteur "api", par adresse) que les suites precedentes
# peuvent avoir epuise : ce refus part de l'adresse reseau du conteneur, et non de localhost, pour avoir son propre plafond.
IP_RESEAU = socket.gethostbyname(socket.gethostname())
s, _, _ = call("GET", "/v1/referentiels/services", token=SANS, base=f"http://{IP_RESEAU}:8000")
show("jeton sans droit depuis l'adresse reseau : 403", s == 403, s)
from sqlmodel import Session, select  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import AuditLog  # noqa: E402
with Session(engine) as session:
    lignes = session.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(500)).all()
texte_audit = " ".join(f"{a.actor} {a.action} {a.target} {a.detail}" for a in lignes)
show("le journal ne contient aucun des jetons de test",
     not any(t and t in texte_audit for t in (LOCAL, GLOBAL, SANS, PARAM_GLOBAL, PARAM_LOCAL)))
refus = [a for a in lignes if a.action.startswith("GET /v1/referentiels") and a.status == 403 and a.ip == IP_RESEAU]
show("le refus 403 sans droit est journalise (action et statut, sans corps)", bool(refus), len(refus))

print()
print("ECHECS:", fails)
sys.exit(1 if fails else 0)
