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

"""Perimetre sur le parc : suggestions de marques et de modeles, import CSV (dont celui des entites) et annulation d'un lot,
creation, modification et suppression d'entites a l'ecran, hierarchie des entites importees, refus d'unicite (numero de
serie, identifiant interne).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/perimetre_parc_check.py

Les suggestions sont verifiees par HTTP avec de vrais comptes RH et lecture limites a une entite. L'import est reserve a
l'informatique, dont la portee est toujours globale : le cloisonnement par entite y est une defense en profondeur, verifiee
en appelant les routes dans le processus avec une portee limitee ; le comportement global est verifie par HTTP. Cree des
donnees ZZPP et des comptes sec_pp* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. ASCII.
"""
import asyncio
import inspect
import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/app")
from fastapi import HTTPException, UploadFile  # noqa: E402
from sqlmodel import Session, select  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, AssetBase, Entite, EntiteBase  # noqa: E402
from app.routers.assets import create_asset  # noqa: E402
from app.routers.entites import create_entite, delete_entite, update_entite  # noqa: E402
from app.routers.import_data import import_csv, simulate_undo, undo_import  # noqa: E402
from app.scope import Scope  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
CRLF = chr(13) + chr(10)
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, body=None, token=None, raw=None, ctype="application/json"):
    h = {"Content-Type": ctype}
    if token:
        h["Authorization"] = "Bearer " + token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        status, payload = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, payload = e.code, e.read()
    try:
        return status, json.loads(payload or b"null")
    except ValueError:
        return status, payload


def login(user, pw):
    s, r = call("POST", "/auth/login", {"username": user, "password": pw})
    return r["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")


def j(method, path, body=None, token=None):
    return call(method, path, body, token or ADM)


def entite(code):
    s, r = j("POST", "/entites", {"code": code, "nom": code})
    if s == 409:
        r = next(e for e in j("GET", "/entites")[1] if e["code"] == code)
    return r["id"]


def compte(name, role, **portee):
    body = {"username": name, "password": PW, "role": role, **portee}
    s, r = j("POST", "/auth/accounts", body)
    if s == 409:
        acc = next(a for a in j("GET", "/auth/accounts")[1] if a["username"] == name)
        j("PUT", "/auth/accounts/%d" % acc["id"], {"actif": True, **body})
    return login(name, PW)


def materiel(cle, eid, marque, modele):
    s, r = j("POST", "/assets", {"type": "ZZPP portable", "marque": marque, "modele": modele, "numero_serie": "ZZPP-SN-" + cle,
                                 "identifiant_interne": "ZZPP-ID-" + cle, "entite_id": eid})
    return r if s == 201 else {"erreur": (s, r)}


def tous_les_materiels():
    return j("GET", "/assets")[1]


def existe(identifiant):
    return any(a["identifiant_interne"] == identifiant for a in tous_les_materiels())


def suggestions(chemin, token=None, **params):
    s, r = j("GET", chemin + "?" + urllib.parse.urlencode({"detail": "true", "limit": 50, **params}), token=token)
    return {x["nom"]: x["count"] for x in r} if s == 200 else ("erreur", s, r)


def marques(token=None, **params):
    return suggestions("/assets/catalogue/marques", token, q="zzpp", **params)


def modeles(token=None, **params):
    return suggestions("/assets/catalogue/modeles", token, **params)


def avec_portee(route, kwargs, scope):
    """Passe la portee si la route l'accepte (avant correctif, l'import n'en recoit pas : il se comporte en global)."""
    if "scope" in inspect.signature(route).parameters:
        kwargs["scope"] = scope
    return kwargs


def compte_admin(s):
    return s.exec(select(Account).where(Account.username == ADMIN.lower())).first()


def importer(kind, lignes, scope, dry_run=False, strict=False):
    """Import dans le processus avec la portee choisie : (code, rapport ou detail)."""
    with Session(engine) as s:
        fichier = UploadFile(file=io.BytesIO(CRLF.join(lignes).encode("utf-8")), filename="zzpp.csv")
        kwargs = avec_portee(import_csv, {"kind": kind, "file": fichier, "dry_run": dry_run, "strict": strict, "attendu": None,
                                          "session": s, "account": compte_admin(s)}, scope)
        try:
            return 200, asyncio.run(import_csv(**kwargs))
        except HTTPException as exc:
            s.rollback()
            return exc.status_code, exc.detail


def importer_http(kind, lignes, dry_run=False, token=None):
    bd = "----kikanZZPP"
    corps = ("--" + bd + CRLF + 'Content-Disposition: form-data; name="file"; filename="zzpp.csv"' + CRLF
             + "Content-Type: text/csv" + CRLF + CRLF + CRLF.join(lignes) + CRLF + "--" + bd + "--" + CRLF).encode("utf-8")
    return call("POST", "/import/%s%s" % (kind, "?dry_run=true" if dry_run else ""), token=token or ADM, raw=corps,
                ctype="multipart/form-data; boundary=" + bd)


def route_lot(route, lot_id, scope):
    """Simulation ou annulation d'un lot dans le processus avec la portee choisie : (code, reponse ou detail)."""
    with Session(engine) as s:
        kwargs = {"lot_id": lot_id, "session": s}
        if "account" in inspect.signature(route).parameters:
            kwargs["account"] = compte_admin(s)
        try:
            return 200, route(**avec_portee(route, kwargs, scope))
        except HTTPException as exc:
            s.rollback()
            return exc.status_code, exc.detail


def erreurs(rapport):
    return {e["ligne"]: e["message"] for e in rapport.get("errors", [])} if isinstance(rapport, dict) else rapport


print("== Preparation ==")
EA, EB = entite("ZZPP-A"), entite("ZZPP-B")
PORTEE_A, PORTEE_B = Scope(False, frozenset({EA})), Scope(False, frozenset({EB}))
j("POST", "/parametres/types", {"nom": "ZZPP portable"})
M = {
    "A1": materiel("A1", EA, "ZZPP MarqueA", "ModA"), "A2": materiel("A2", EA, "ZZPP MarqueA", "ModA"),
    "AC": materiel("AC", EA, "ZZPP Commune", "ModC1"),
    "B1": materiel("B1", EB, "ZZPP MarqueB", "ModB"), "B2": materiel("B2", EB, "ZZPP MarqueB", "ModB"),
    "B3": materiel("B3", EB, "ZZPP MarqueB", "ModB"),
    "BC1": materiel("BC1", EB, "ZZPP Commune", "ModC2"), "BC2": materiel("BC2", EB, "ZZPP Commune", "ModC2"),
    "N1": materiel("N1", None, "ZZPP SansEntite", "ModN"),
}
show("materiel de test cree", all("id" in a for a in M.values()), [a for a in M.values() if "id" not in a][:2])
RH_A = compte("sec_pp_rha", "rh", portee_globale=False, entites=[EA])
LEC_A = compte("sec_pp_leca", "lecture", portee_globale=False, entites=[EA])
RH_G = compte("sec_pp_rhg", "rh", portee_globale=True)
RH_0 = compte("sec_pp_rh0", "rh", portee_globale=False, entites=[])
show("comptes RH et lecture prets", all((RH_A, LEC_A, RH_G, RH_0)))

print("== Defaut 1 : suggestions de marques et de modeles ==")
for qui, jeton in (("RH limite", RH_A), ("lecture limitee", LEC_A)):
    r = marques(jeton)
    show("marques %s : seulement celles du perimetre" % qui, r == {"ZZPP MarqueA": 2, "ZZPP Commune": 1}, r)
    r = modeles(jeton, marque="ZZPP MarqueB")
    show("modeles %s : marque d'une autre entite -> aucun" % qui, r == {}, r)
    r = modeles(jeton, marque="ZZPP Commune")
    show("modeles %s : marque partagee, modeles et nombre du perimetre seulement" % qui, r == {"ModC1": 1}, r)
    r = modeles(jeton, q="modb")
    show("modeles %s : recherche sans marque, rien d'une autre entite" % qui, r == {}, r)
s, r = j("GET", "/assets/catalogue/marques?q=zzpp", token=RH_A)
show("format simple (liste de noms) filtre aussi", s == 200 and sorted(r) == ["ZZPP Commune", "ZZPP MarqueA"], (s, r))
s, r = j("GET", "/assets/catalogue/modeles?marque=ZZPP+MarqueB", token=LEC_A)
show("format simple des modeles filtre aussi", s == 200 and r == [], (s, r))
r = marques(RH_0)
show("RH sans perimetre : aucune suggestion", r == {}, r)
TOUT = {"ZZPP MarqueA": 2, "ZZPP Commune": 3, "ZZPP MarqueB": 3, "ZZPP SansEntite": 1}
for qui, jeton in (("informatique", None), ("RH global", RH_G)):
    r = marques(jeton)
    show("marques %s (global) : tout le parc, comportement inchange" % qui, r == TOUT, r)
    r = modeles(jeton, marque="ZZPP Commune")
    show("modeles %s (global) : tous les modeles et tous les usages" % qui, r == {"ModC2": 2, "ModC1": 1}, r)
c = materiel("CANON", EA, "zzpp  MARQUEB", "modb")
show("graphie canonique a l'enregistrement toujours calculee sur tout le parc",
     (c.get("marque"), c.get("modele")) == ("ZZPP MarqueB", "ModB"), c)

print("== Defaut 2 : import CSV du materiel ==")
ENTETE = "identifiant_interne;type;marque;modele;numero_serie;code_entite"
LIGNES = [ENTETE, "ZZPP-IMP-A;ZZPP portable;ZZPP Imp;M;ZZPP-SN-IMPA;ZZPP-A", "ZZPP-IMP-B;ZZPP portable;ZZPP Imp;M;ZZPP-SN-IMPB;ZZPP-B",
          "ZZPP-IMP-N;ZZPP portable;ZZPP Imp;M;ZZPP-SN-IMPN;", "ZZPP-IMP-X;ZZPP portable;ZZPP Imp;M;ZZPP-SN-IMPX;ZZPP-X"]
ATTENDU = {3: "entit\u00e9 hors de votre p\u00e9rim\u00e8tre: ZZPP-B", 4: "code_entite obligatoire: une entit\u00e9 de votre p\u00e9rim\u00e8tre est requise",
           5: "entit\u00e9 inconnue: ZZPP-X"}
s, r = importer("materiel", LIGNES, PORTEE_A, dry_run=True)
show("simulation limitee : seule la ligne du perimetre passe", s == 200 and r["imported"] == 1 and r["errors_total"] == 3, (s, r))
show("simulation limitee : motif clair ligne par ligne", erreurs(r) == ATTENDU, erreurs(r))
s, r = importer("materiel", LIGNES, PORTEE_A, strict=True)
show("import strict limite : refuse en entier (409)", s == 409, (s, r))
show("import strict limite : rien de cree", not any(existe(x) for x in ("ZZPP-IMP-A", "ZZPP-IMP-B", "ZZPP-IMP-N")))
s, r = importer("materiel", LIGNES, PORTEE_A)
LOT_A = r.get("lot_id") if isinstance(r, dict) else None
show("import limite : la ligne du perimetre est creee, les autres refusees",
     s == 200 and r["imported"] == 1 and erreurs(r) == ATTENDU and existe("ZZPP-IMP-A"), (s, r))
show("import limite : rien de cree hors perimetre", not existe("ZZPP-IMP-B") and not existe("ZZPP-IMP-N"))
GLOBAL = [ENTETE] + [x.replace("IMP", "IMG") for x in LIGNES[1:]]
s, r = importer_http("materiel", GLOBAL)
LOT_G = r.get("lot_id") if isinstance(r, dict) else None
show("import par l'informatique (HTTP, global) : comportement inchange",
     s == 200 and r["imported"] == 3 and erreurs(r) == {5: "entit\u00e9 inconnue: ZZPP-X"} and existe("ZZPP-IMG-B") and existe("ZZPP-IMG-N"),
     (s, r))

print("== Defaut 2 : imports voisins (salaries, affectations, acces) ==")
s, r = importer("utilisateurs", ["matricule;nom;prenom;code_entite", "ZZPP-U-A;ZZPPa;Zz;ZZPP-A", "ZZPP-U-B;ZZPPb;Zz;ZZPP-B"], PORTEE_A)
show("salaries, compte limite : ligne hors perimetre refusee avec motif",
     s == 200 and r["imported"] == 1 and erreurs(r) == {3: "entit\u00e9 hors de votre p\u00e9rim\u00e8tre: ZZPP-B"}, (s, r))
s, r = importer_http("utilisateurs", ["matricule;nom;prenom;code_entite", "ZZPP-U-G;ZZPPg;Zz;ZZPP-B"])
show("salaries par l'informatique (HTTP, global) : accepte", s == 200 and r["imported"] == 1, (s, r))
j("POST", "/applications", {"nom": "ZZPP App B", "entite_id": EB})
j("POST", "/applications", {"nom": "ZZPP App commune"})
s, r = importer("affectations", ["matricule_utilisateur;identifiant_interne_actif", "ZZPP-U-G;ZZPP-ID-A1", "ZZPP-U-A;ZZPP-ID-B1",
                                 "ZZPP-U-INCONNU;ZZPP-ID-A1", "ZZPP-U-A;ZZPP-ID-INCONNU"], PORTEE_A, dry_run=True)
e = erreurs(r)
show("affectations, compte limite : salarie et actif hors perimetre 'inconnus', comme l'inexistant",
     e == {2: "salari\u00e9 inconnu: ZZPP-U-G", 3: "actif inconnu: ZZPP-ID-B1", 4: "salari\u00e9 inconnu: ZZPP-U-INCONNU",
           5: "actif inconnu: ZZPP-ID-INCONNU"}, e)
s, r = importer("affectations", ["matricule_utilisateur;identifiant_interne_actif", "ZZPP-U-A;ZZPP-ID-A1"], PORTEE_A, dry_run=True)
show("affectations, compte limite : dans le perimetre, accepte", s == 200 and r["imported"] == 1 and not r["errors"], (s, r))
s, r = importer("acces_applicatifs", ["matricule_utilisateur;application", "ZZPP-U-G;ZZPP App commune", "ZZPP-U-A;ZZPP App B",
                                      "ZZPP-U-A;ZZPP App commune"], PORTEE_A, dry_run=True)
e = erreurs(r)
show("acces, compte limite : salarie et application d'une autre entite 'inconnus', catalogue commun accepte",
     r["imported"] == 1 and e == {2: "salari\u00e9 inconnu: ZZPP-U-G", 3: "application inconnue: ZZPP App B"}, e)
s, r = importer_http("acces_applicatifs", ["matricule_utilisateur;application", "ZZPP-U-G;ZZPP App B"], dry_run=True)
show("acces par l'informatique (HTTP, global) : accepte", s == 200 and r["imported"] == 1 and not r["errors"], (s, r))

print("== Defaut 2 : annulation d'un lot ==")
show("lots crees (limite et global)", bool(LOT_A) and bool(LOT_G), (LOT_A, LOT_G))
s, r = route_lot(simulate_undo, LOT_G, PORTEE_A)
show("simulation limitee d'un lot qui deborde du perimetre : non annulable, sans detail",
     s == 200 and r["annulable"] is False and r["a_supprimer"] == {} and len(r["bloquants"]) == 1 and "p\u00e9rim\u00e8tre" in r["bloquants"][0], (s, r))
s, r = route_lot(undo_import, LOT_G, PORTEE_A)
show("annulation limitee d'un lot qui deborde du perimetre : refusee (409)", s == 409 and "hors de votre p\u00e9rim\u00e8tre" in str(r), (s, r))
show("rien n'est supprime apres le refus (ni dans le perimetre, ni hors)",
     existe("ZZPP-IMG-A") and existe("ZZPP-IMG-B") and existe("ZZPP-IMG-N"))
show("le lot reste actif", any(l["id"] == LOT_G and l["statut"] == "actif" for l in j("GET", "/import/lots")[1]))
s, r = route_lot(undo_import, LOT_A, PORTEE_B)
show("annulation d'un lot entierement hors perimetre : refusee (409)", s == 409 and existe("ZZPP-IMP-A"), (s, r))
s, r = route_lot(simulate_undo, LOT_A, PORTEE_A)
show("simulation limitee d'un lot du perimetre : annulable", s == 200 and r["annulable"] is True and r["a_supprimer"] == {"actif": 1}, (s, r))
s, r = route_lot(undo_import, LOT_A, PORTEE_A)
show("annulation limitee d'un lot du perimetre : acceptee", s == 200 and r.get("supprimes") == 1 and not existe("ZZPP-IMP-A"), (s, r))
s, r = j("GET", "/import/lots/%d/annulation" % LOT_G)
show("simulation par l'informatique (HTTP, global) : inchangee", s == 200 and r["annulable"] is True and r["a_supprimer"] == {"actif": 3}, (s, r))
s, r = j("POST", "/import/lots/%d/annuler" % LOT_G)
show("annulation par l'informatique (HTTP, global) : acceptee",
     s == 200 and r["supprimes"] == 3 and not any(existe(x) for x in ("ZZPP-IMG-A", "ZZPP-IMG-B", "ZZPP-IMG-N")), (s, r))

print("== Defaut 3 : refus d'unicite (numero de serie, identifiant interne) ==")
B1 = M["B1"]
ENTITE_B = {"ZZPP-B", str(EB), str(B1["id"])}


def fiche(sn, ident):
    return AssetBase(type="ZZPP portable", marque="ZZPP MarqueA", modele="ModA", numero_serie=sn, identifiant_interne=ident, entite_id=EA)


def rien_de_b(texte):
    """Le refus ne contient ni l'entite, ni l'id, ni la fiche du materiel existant (seulement la valeur saisie)."""
    t = json.dumps(texte)
    return not any(('"%s"' % x) in t or (" %s" % x) in t for x in ENTITE_B) and "ModB" not in t and "MarqueB" not in t


with Session(engine) as ses:
    for champ, data, attendu in (
        ("numero de serie", fiche("ZZPP-SN-B1", "ZZPP-ID-D3A"), "Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : ZZPP-SN-B1"),
        ("identifiant interne", fiche("ZZPP-SN-D3B", "ZZPP-ID-B1"), "Identifiant interne d\u00e9j\u00e0 utilis\u00e9 : ZZPP-ID-B1"),
    ):
        try:
            res = (200, create_asset(data=data, session=ses, scope=PORTEE_A).id)
        except HTTPException as exc:
            ses.rollback()
            res = (exc.status_code, exc.detail)
        show("creation limitee, %s d'une autre entite : 409 avec la seule valeur saisie" % champ, res == (409, attendu), res)
s, r = j("POST", "/assets", fiche("ZZPP-SN-B1", "ZZPP-ID-D3G").model_dump(mode="json"))
show("creation par l'informatique (HTTP, global) : meme 409, inchange", (s, r.get("detail")) == (409, "Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9 : ZZPP-SN-B1"),
     (s, r))
s, r = importer("materiel", [ENTETE, "ZZPP-ID-D3I;ZZPP portable;;;ZZPP-SN-B1;ZZPP-A", "ZZPP-ID-B1;ZZPP portable;;;ZZPP-SN-D3I;ZZPP-A"],
                PORTEE_A, dry_run=True)
show("import limite : doublon d'une autre entite signale avec la seule valeur saisie",
     erreurs(r) == {2: "num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 pr\u00e9sent: ZZPP-SN-B1", 3: "identifiant interne d\u00e9j\u00e0 pr\u00e9sent: ZZPP-ID-B1"}, erreurs(r))

print("== Import des entites ==")


def entite_existe(code):
    return any(e["code"] == code for e in j("GET", "/entites")[1])


REFUS_ENT = "cr\u00e9ation d'entit\u00e9 r\u00e9serv\u00e9e aux comptes \u00e0 port\u00e9e globale"
ENTITES = ["code;nom;code_parent", "ZZPP-NEW-1;ZZPP sous A;ZZPP-A", "ZZPP-NEW-2;ZZPP racine;", "ZZPP-B;ZZPP B renomme;",
           "ZZPP-A;ZZPP A renomme;"]
for nom, jeton in (("rh limite", RH_A), ("lecture limite", LEC_A), ("rh global", RH_G)):
    s, r = importer_http("entites", ENTITES, dry_run=True, token=jeton)
    show("entites par HTTP, compte %s : import reserve a l'informatique (403)" % nom, s == 403, (s, r))
for nom, portee in (("limite", PORTEE_A), ("sans perimetre", Scope(False))):
    s, r = importer("entites", ENTITES, portee, dry_run=True)
    show("entites, simulation %s : chaque ligne refusee avec le meme motif" % nom,
         s == 200 and r["imported"] == 0 and r["skipped"] == 0 and erreurs(r) == {i: REFUS_ENT for i in (2, 3, 4, 5)}, (s, r))
    show("entites, simulation %s : rien ne dit qu'une entite existe deja (ni ignoree, ni nommee)" % nom,
         isinstance(r, dict) and r["lignes"] == [] and "d\u00e9j\u00e0" not in str(r), r)
s, r = importer("entites", ENTITES, PORTEE_A, strict=True)
show("entites, import strict limite : refuse en entier (409)", s == 409, (s, r))
s, r = importer("entites", ENTITES, PORTEE_A)
show("entites, import limite : aucune ligne creee, aucun lot", s == 200 and r["imported"] == 0 and "lot_id" not in r, (s, r))
show("entites, import limite : rien de cree ni de modifie",
     not entite_existe("ZZPP-NEW-1") and not entite_existe("ZZPP-NEW-2")
     and {e["code"]: e["nom"] for e in j("GET", "/entites")[1]}.get("ZZPP-B") == "ZZPP-B")
s, r = importer_http("entites", ["code;nom;code_parent", "ZZPP-ENT-G;ZZPP globale;ZZPP-A", "ZZPP-B;ZZPP B renomme;"])
LOT_E = r.get("lot_id") if isinstance(r, dict) else None
show("entites par l'informatique (HTTP, global) : creation, entite existante ignoree (inchange)",
     s == 200 and r["imported"] == 1 and r["skipped"] == 1 and not r["errors"] and entite_existe("ZZPP-ENT-G") and LOT_E, (s, r))
s, r = route_lot(undo_import, LOT_E, PORTEE_A)
show("entites, annulation limitee d'un lot d'entites hors perimetre : refusee (409)", s == 409 and entite_existe("ZZPP-ENT-G"), (s, r))
s, r = j("POST", "/import/lots/%d/annuler" % LOT_E) if LOT_E else (None, None)
show("entites, annulation par l'informatique (HTTP, global) : acceptee", s == 200 and not entite_existe("ZZPP-ENT-G"), (s, r))

print("== Entites a l'ecran ==")


def route_entite(route, scope, **kwargs):
    """Creation, modification ou suppression d'entite dans le processus avec la portee choisie : (code, entite ou detail)."""
    with Session(engine) as s:
        kwargs["session"] = s
        if "account" in inspect.signature(route).parameters:
            kwargs["account"] = compte_admin(s)
        try:
            obj = route(**avec_portee(route, kwargs, scope))
            return 200, (obj.model_dump() if obj is not None else None)
        except HTTPException as exc:
            s.rollback()
            return exc.status_code, exc.detail


def sous_entite(code, parent):
    s, r = j("POST", "/entites", {"code": code, "nom": code, "code_parent": parent})
    return r["id"] if s == 201 else next(e["id"] for e in j("GET", "/entites")[1] if e["code"] == code)


def fiche_entite(eid):
    return j("GET", "/entites/%d" % eid)[1]


def corps(code, nom, parent):
    return EntiteBase(code=code, nom=nom, code_parent=parent)


EA1, EA_SUP = sous_entite("ZZPP-A1", "ZZPP-A"), sous_entite("ZZPP-A-SUP", "ZZPP-A")
PORTEE_A_ARBRE = Scope(False, frozenset({EA, EA1, EA_SUP}))
INTROUVABLE = (404, "Entit\u00e9 introuvable")
for nom, portee in (("limite", PORTEE_A_ARBRE), ("sans perimetre", Scope(False))):
    s, r = route_entite(create_entite, portee, data=corps("ZZPP-ECR-1", "ZZPP ecran", "ZZPP-A"))
    show("ecran, creation %s : refusee (403), meme motif que l'import" % nom, (s, r) == (403, REFUS_ENT), (s, r))
    s, r = route_entite(create_entite, portee, data=corps("ZZPP-B", "ZZPP doublon", None))
    show("ecran, creation %s d'un code existant hors perimetre : meme refus, rien ne dit qu'il existe" % nom,
         (s, r) == (403, REFUS_ENT), (s, r))
show("ecran, creation limitee : rien de cree", not entite_existe("ZZPP-ECR-1"))
s, r = route_entite(update_entite, PORTEE_A_ARBRE, entite_id=EB, data=corps("ZZPP-B", "ZZPP B pirate", None))
s2, r2 = route_entite(update_entite, PORTEE_A_ARBRE, entite_id=10 ** 9, data=corps("ZZPP-X", "ZZPP X", None))
show("ecran, modification limitee hors perimetre : 404 identique a une entite inexistante",
     (s, r) == INTROUVABLE and (s2, r2) == INTROUVABLE, ((s, r), (s2, r2)))
show("ecran, modification limitee hors perimetre : entite inchangee", fiche_entite(EB).get("nom") == "ZZPP-B", fiche_entite(EB))
s, r = route_entite(delete_entite, PORTEE_A_ARBRE, entite_id=EB)
s2, r2 = route_entite(delete_entite, PORTEE_A_ARBRE, entite_id=10 ** 9)
show("ecran, suppression limitee hors perimetre : 404 identique a une entite inexistante",
     (s, r) == INTROUVABLE and (s2, r2) == INTROUVABLE and entite_existe("ZZPP-B"), ((s, r), (s2, r2)))
for cible, attendu in (("ZZPP-B", "Entit\u00e9 hors de votre p\u00e9rim\u00e8tre"), ("ZZPP-FANTOME", "Entit\u00e9 hors de votre p\u00e9rim\u00e8tre"),
                       (None, "Une entit\u00e9 de votre p\u00e9rim\u00e8tre est requise")):
    s, r = route_entite(update_entite, PORTEE_A_ARBRE, entite_id=EA1, data=corps("ZZPP-A1", "ZZPP-A1", cible))
    show("ecran, modification limitee vers la parente %s : refusee (403)" % cible, (s, r) == (403, attendu), (s, r))
show("ecran, modification limitee refusee : parente inchangee", fiche_entite(EA1).get("code_parent") == "ZZPP-A", fiche_entite(EA1))
s, r = route_entite(update_entite, PORTEE_A_ARBRE, entite_id=EA1, data=corps("ZZPP-A1", "ZZPP A1 renommee", "ZZPP-A"))
show("ecran, modification limitee dans le perimetre, parente inchangee : acceptee",
     s == 200 and fiche_entite(EA1).get("nom") == "ZZPP A1 renommee", (s, r))
s, r = route_entite(delete_entite, PORTEE_A_ARBRE, entite_id=EA_SUP)
show("ecran, suppression limitee dans le perimetre : acceptee", s == 200 and not entite_existe("ZZPP-A-SUP"), (s, r))

print("== Hierarchie des entites importees ==")
with Session(engine) as ses:
    if not ses.exec(select(Entite).where(Entite.code == "ZZPP-ORPH")).first():
        ses.add(Entite(code="ZZPP-ORPH", nom="ZZPP orpheline", code_parent="ZZPP-BOUCLE"))  # donnee ancienne : parent attendu
        ses.commit()
HIERARCHIE = ["code;nom;code_parent", "ZZPP-H1;ZZPP H1;ZZPP-FANTOME", "ZZPP-H2;ZZPP H2;ZZPP-H2", "ZZPP-H3;ZZPP H3;ZZPP-A",
              "ZZPP-H4;ZZPP H4;ZZPP-H3", "ZZPP-H5;ZZPP H5;ZZPP-H6", "ZZPP-H6;ZZPP H6;", "ZZPP-BOUCLE;ZZPP boucle;ZZPP-ORPH"]
ERREURS_H = {2: "Entit\u00e9 parente inconnue : ZZPP-FANTOME", 3: "Une entit\u00e9 ne peut pas \u00eatre son propre parent",
             6: "Entit\u00e9 parente inconnue : ZZPP-H6",
             8: "Cette parente cr\u00e9erait une boucle dans la hi\u00e9rarchie des entit\u00e9s"}
CODES_H = ("ZZPP-H1", "ZZPP-H2", "ZZPP-H3", "ZZPP-H4", "ZZPP-H5", "ZZPP-H6", "ZZPP-BOUCLE")
s, r = j("POST", "/entites", {"code": "ZZPP-BOUCLE", "nom": "ZZPP boucle", "code_parent": "ZZPP-ORPH"})
show("ecran, creation fermant une boucle avec une donnee ancienne : refusee (400)", s == 400 and "boucle" in str(r), (s, r))
s, r = importer_http("entites", HIERARCHIE, dry_run=True)
show("import, simulation : parente inconnue, propre parente, parente plus bas dans le fichier et boucle refusees",
     s == 200 and erreurs(r) == ERREURS_H and r["imported"] == 3, (s, erreurs(r)))
show("import, simulation : rien de cree", not any(entite_existe(c) for c in CODES_H))
s, r = importer("entites", HIERARCHIE, Scope(True), strict=True)
show("import strict avec une parente invalide : refuse en entier (409), rien de cree",
     s == 409 and not any(entite_existe(c) for c in CODES_H), (s, r))
s, r = importer_http("entites", HIERARCHIE)
LOT_H = r.get("lot_id") if isinstance(r, dict) else None
show("import reel : seules les lignes a parente valide sont creees (dont une parente creee plus haut)",
     s == 200 and erreurs(r) == ERREURS_H and {c for c in CODES_H if entite_existe(c)} == {"ZZPP-H3", "ZZPP-H4", "ZZPP-H6"},
     (s, erreurs(r)))
s, r = j("POST", "/import/lots/%d/annuler" % LOT_H) if LOT_H else (None, None)
show("import reel : annulation du lot", s == 200 and not any(entite_existe(c) for c in CODES_H), (s, r))

s, r = j("POST", "/integrations/tokens", {"nom": "ZZPP jeton A", "source": "zzpp", "droits": ["assets_lecture", "assets_ecriture"],
                                          "portee_globale": False, "entites": [EA], "mode_strict": False, "jours": 30})
JETON_A = r.get("jeton") if isinstance(r, dict) else None
s, r = j("POST", "/integrations/tokens", {"nom": "ZZPP jeton global", "source": "zzpp", "droits": ["assets_lecture", "assets_ecriture"],
                                          "portee_globale": True, "mode_strict": False, "jours": 30})
JETON_G = r.get("jeton") if isinstance(r, dict) else None
show("jetons d'API prets", bool(JETON_A and JETON_G))
SN_PRIS, ID_PRIS = "Num\u00e9ro de s\u00e9rie d\u00e9j\u00e0 utilis\u00e9", "Identifiant interne d\u00e9j\u00e0 utilis\u00e9"


def refus_neutre(r, message):
    """Refus d'unicite : texte neutre identique partout, sans id, entite ni fiche du materiel existant."""
    return (r.get("resultat"), r.get("id"), r.get("message")) == ("refuse", None, message) and rien_de_b(r)         and set(r) <= {"id_externe", "resultat", "id", "message"}


s, r = call("PUT", "/v1/assets/ZZPP-EXT-1", {"type": "ZZPP portable", "numero_serie": "zzpp-sn-b1", "entite_code": "ZZPP-A"}, token=JETON_A)
show("/v1 jeton limite, numero de serie d'une autre entite : message neutre, sans id ni entite", s == 200 and refus_neutre(r, SN_PRIS), (s, r))
s, r = call("PUT", "/v1/assets/ZZPP-EXT-2", {"type": "ZZPP portable", "identifiant_interne": "ZZPP-ID-B1", "entite_code": "ZZPP-A"},
            token=JETON_A)
show("/v1 jeton limite, identifiant interne d'une autre entite : message neutre, sans id ni entite", s == 200 and refus_neutre(r, ID_PRIS), (s, r))
s, r = call("PUT", "/v1/assets/ZZPP-EXT-4", {"type": "ZZPP portable", "identifiant_interne": "ZZPP-ID-A1", "entite_code": "ZZPP-A"},
            token=JETON_A)
show("/v1 jeton limite, identifiant interne de son propre perimetre : meme message", s == 200 and refus_neutre(r, ID_PRIS), (s, r))
s, r = call("PUT", "/v1/assets/ZZPP-EXT-5", {"type": "ZZPP portable", "identifiant_interne": "ZZPP-ID-B1", "entite_code": "ZZPP-B"},
            token=JETON_G)
show("/v1 jeton global, identifiant interne deja pris : meme message", s == 200 and refus_neutre(r, ID_PRIS), (s, r))
s, r = call("PUT", "/v1/assets/ZZPP-EXT-3", {"type": "ZZPP portable", "numero_serie": "zzpp-sn-b1", "entite_code": "ZZPP-B"}, token=JETON_G)
show("/v1 jeton global : lie au materiel existant, inchange", s == 200 and r["resultat"] == "lie" and r["id"] == B1["id"], (s, r))
for nom, jeton, entite_code in (("limite", JETON_A, "ZZPP-A"), ("global", JETON_G, "ZZPP-B")):
    ext = "ZZPP-EXT-MAJ-" + nom
    s, cree = call("PUT", "/v1/assets/" + ext, {"type": "ZZPP portable", "numero_serie": "ZZPP-SN-MAJ-" + nom, "entite_code": entite_code},
                   token=jeton)
    s, r = call("PUT", "/v1/assets/" + ext, {"type": "ZZPP portable", "numero_serie": "zzpp-sn-b1", "entite_code": entite_code}, token=jeton)
    show("/v1 jeton %s, mise a jour vers un numero de serie deja pris : meme message, id du seul materiel modifie" % nom,
         cree.get("resultat") == "cree" and (r.get("resultat"), r.get("message"), r.get("id")) == ("refuse", SN_PRIS, cree.get("id"))
         and r.get("id") != B1["id"], (cree, r))

print()
print("TOTAL FAIL = %d" % fails)
sys.exit(1 if fails else 0)
