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

"""Duplication d'un materiel en N exemplaires (issue #554) : ecran (POST /assets/{id}/duplication) et /v1.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/duplication_materiel_check.py

Criteres (GIVEN / WHEN / THEN), un test chacun :
- GIVEN un materiel modele WHEN l'informatique le duplique THEN les exemplaires sont en stock, type, marque, modele, dates et
  entite copies, numero de serie et id interne saisis, rien d'autre (id externe, echeance) ;
- GIVEN les notes du modele WHEN copier_notes est absent THEN elles ne sont pas copiees ; vrai THEN elles le sont ;
- GIVEN un numero deja utilise, une ligne vide ou un doublon dans la saisie WHEN on duplique THEN 422 avec une erreur par ligne et
  RIEN n'est cree (tout ou rien) ;
- GIVEN 0 ou 51 exemplaires, ou un champ inconnu WHEN on duplique THEN 422 ;
- GIVEN les roles rh et lecture, ou aucun jeton WHEN on duplique THEN 404, 404 et 401, et rien n'est cree (droits cote serveur) ;
- GIVEN un jeton /v1 limite a l'entite A WHEN il duplique un materiel de l'entite B THEN 404 ; une valeur prise par un materiel
  hors de son perimetre n'est pas nommee ;
- GIVEN un jeton sans assets_ecriture, ou un jeton assistant (meme avec ?dry_run=true) THEN 403 ;
- GIVEN une duplication reussie THEN le journal porte une entree sans numero de serie ni note.
Donnees ZZDUP* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. ASCII uniquement.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-Dup-Test-" + secrets.token_hex(6) + "!A"
TAG = "ZZDUP" + secrets.token_hex(3).upper()
NOTE = "Note confidentielle " + TAG
DEJA = "D\u00e9j\u00e0 utilis\u00e9"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, body=None, token=None, extra=None, cookie=None):
    h = {"Content-Type": "application/json", **(extra or {})}
    if token:
        h["Authorization"] = "Bearer " + token
    if cookie:   # session du navigateur : requise pour ouvrir une delegation
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw


s, r = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = r["access_token"]


def adm(method, path, body=None):
    return call(method, path, body, ADM)


def compte(role, suffix):
    nom = f"zzdup_{suffix}_{TAG.lower()}"
    s, r = adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, "email": nom + "@exemple.test"})
    assert s == 201, (role, s, r)
    s, r = call("POST", "/auth/login", {"username": nom, "password": PW})
    assert s == 200, (nom, s, r)
    return r["access_token"]


def entite(suffix):
    s, r = adm("POST", "/entites", {"code": f"ZZDUP-{suffix}-{TAG}", "nom": f"ZZDUP {suffix}"})
    assert s in (200, 201), (suffix, s, r)
    return r["id"]


def materiel(suffix, entite_id, **plus):
    corps = {"type": "Portable", "marque": "ZZDUP", "modele": "X1", "numero_serie": f"{TAG}-SN-{suffix}",
             "identifiant_interne": f"{TAG}-PC-{suffix}", "date_achat": "2026-03-02", "fin_garantie": "2029-03-02",
             "entite_id": entite_id, **plus}
    s, r = adm("POST", "/assets", corps)
    assert s == 201, (suffix, s, r)
    return r


def jeton(nom, droits, *, entites=None, assistant=False):
    corps = {"nom": f"ZZDUP {nom} {TAG}", "source": f"zzdup_{nom}", "droits": sorted(droits), "duree_jours": 30,
             "mode_strict": True, "usage": "assistant" if assistant else "outil", "portee_globale": entites is None}
    if assistant:
        corps["roles_delegants"] = ["informatique"]
    if entites is not None:
        corps["entites"] = entites
    s, r = adm("POST", "/integrations/tokens", corps)
    assert s == 201, (nom, s, r)
    return r["id"], r["jeton"]


def actifs():
    s, rows = adm("GET", "/assets")
    return [a for a in rows if (a.get("marque") or "").startswith("ZZDUP")]


def nombre_actifs():
    return len(actifs())


def corps_dup(*series):
    return {"exemplaires": [{"numero_serie": f"{TAG}-{x}"} for x in series]}


print("== Donnees de test ==")
EA, EB = entite("A"), entite("B")
modele = materiel("001", EA, notes=NOTE)
autre_b = materiel("B01", EB)
show("modele et materiel de l'autre entite crees", modele["id"] and autre_b["id"])

print("== Ecran : duplication reussie ==")
avant = nombre_actifs()
s, r = adm("POST", f"/assets/{modele['id']}/duplication", {"exemplaires": [
    {"numero_serie": f"{TAG}-SN-002"}, {"identifiant_interne": f"{TAG}-PC-003"},
    {"numero_serie": f"  {TAG}-SN-004  ", "identifiant_interne": f"{TAG}-PC-004"}]})
show("201 et 3 exemplaires crees", s == 201 and len(r["crees"]) == 3, r)
crees = [adm("GET", f"/assets/{c['id']}")[1] for c in r["crees"]] if s == 201 else []
show("trois materiels de plus", nombre_actifs() == avant + 3)
show("type, marque, modele, dates et entite copies",
     bool(crees) and all((c["type"], c["marque"], c["modele"], c["date_achat"], c["fin_garantie"], c["entite_id"])
                         == ("Portable", "ZZDUP", "X1", "2026-03-02", "2029-03-02", EA) for c in crees), crees[:1])
show("statut en stock, ni id externe ni echeance",
     bool(crees) and all(c["statut"] == "stock" and not c.get("id_externe") and not c.get("echeance_renouvellement") for c in crees))
show("numero de serie et id interne saisis, valeurs rognees",
     [(c["numero_serie"], c["identifiant_interne"]) for c in crees]
     == [(f"{TAG}-SN-002", None), (None, f"{TAG}-PC-003"), (f"{TAG}-SN-004", f"{TAG}-PC-004")])
show("notes non copiees par defaut", bool(crees) and all(not c.get("notes") for c in crees))
show("le modele n'est pas modifie", adm("GET", f"/assets/{modele['id']}")[1]["numero_serie"] == f"{TAG}-SN-001")

print("== Ecran : copie des notes ==")
s, r = adm("POST", f"/assets/{modele['id']}/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-SN-005"}], "copier_notes": True})
show("copier_notes vrai : la note est copiee", s == 201 and adm("GET", f"/assets/{r['crees'][0]['id']}")[1].get("notes") == NOTE, r)

print("== Ecran : tout ou rien ==")
avant = nombre_actifs()
s, r = adm("POST", f"/assets/{modele['id']}/duplication", {"exemplaires": [
    {"numero_serie": f"{TAG}-SN-006"}, {"numero_serie": f"{TAG}-SN-001"}, {}, {"numero_serie": f"{TAG}-sn-006"},
    {"identifiant_interne": f"{TAG}-PC-001"}]})
lignes = {x["ligne"]: x for x in r["lignes"]} if s == 422 and isinstance(r, dict) and "lignes" in r else {}
show("422 avec une erreur par ligne invalide", s == 422 and sorted(lignes) == [2, 3, 4, 5], r)
show("numero deja utilise : nomme son detenteur", lignes.get(2, {}).get("erreur") == f"{DEJA} par {TAG}-PC-001.", lignes.get(2))
show("ligne vide refusee", lignes.get(3, {}).get("erreur") == "Saisissez un n\u00b0 de s\u00e9rie ou un id interne.", lignes.get(3))
show("doublon dans la saisie, casse ignoree", lignes.get(4, {}).get("erreur") == "D\u00e9j\u00e0 saisi \u00e0 la ligne 1.", lignes.get(4))
show("id interne deja utilise", lignes.get(5, {}).get("champ") == "identifiant_interne", lignes.get(5))
show("rien n'est cree (pas meme la ligne valide)", nombre_actifs() == avant)

print("== Ecran : bornes ==")
for nom, corps in (("0 exemplaire", {"exemplaires": []}),
                   ("51 exemplaires", {"exemplaires": [{"numero_serie": f"{TAG}-B{i}"} for i in range(51)]}),
                   ("champ inconnu", {"exemplaires": [{"numero_serie": f"{TAG}-X", "statut": "affecte"}]}),
                   ("id externe refuse", {"exemplaires": [{"numero_serie": f"{TAG}-X", "id_externe": "E"}]}),
                   ("valeur trop longue", {"exemplaires": [{"numero_serie": "x" * 101}]})):
    avant = nombre_actifs()
    s, r = adm("POST", f"/assets/{modele['id']}/duplication", corps)
    show(f"{nom} : 422 et rien de cree", s == 422 and nombre_actifs() == avant, s)
avant = nombre_actifs()
s, r = adm("POST", f"/assets/{modele['id']}/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-M{i}"} for i in range(50)]})
show("50 exemplaires : accepte", s == 201 and len(r["crees"]) == 50 and nombre_actifs() == avant + 50, s)
s, r = adm("POST", "/assets/999999999/duplication", corps_dup("Z1"))
show("modele inconnu : 404", s == 404, s)

print("== Ecran : droits (404 neutre) ==")
RH, LECT = compte("rh", "rh"), compte("lecture", "lec")
for nom, tok in (("rh", RH), ("lecture", LECT)):
    avant = nombre_actifs()
    s, r = call("POST", f"/assets/{modele['id']}/duplication", corps_dup("D1"), tok)
    show(f"{nom} : 404 et rien de cree", s == 404 and nombre_actifs() == avant, s)
    s, r2 = call("POST", "/assets/999999999/duplication", corps_dup("D1"), tok)
    show(f"{nom} : meme 404 pour un modele inconnu (rien de revele)", s == 404 and r2 == r, s)
s, _ = call("POST", f"/assets/{modele['id']}/duplication", corps_dup("D1"))
show("sans jeton : 401", s == 401, s)

print("== /v1 ==")
_, tok_all = jeton("global", ["assets_ecriture", "assets_lecture"])
_, tok_a = jeton("entitea", ["assets_ecriture", "assets_lecture"], entites=[EA])
_, tok_lect = jeton("lecture", ["assets_lecture"])
id_ass, tok_ass = jeton("assistant", ["assets_ecriture"], assistant=True)
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication",
            {"exemplaires": [{"numero_serie": f"{TAG}-V1"}, {"identifiant_interne": f"{TAG}-V2"}]}, tok_all)
show("jeton outil : 201 et 2 exemplaires", s == 201 and len(r["crees"]) == 2, r)
cree = adm("GET", f"/assets/{r['crees'][0]['id']}")[1] if s == 201 else {}
show("exemplaire /v1 : en stock, entite et type copies, source du jeton",
     cree.get("statut") == "stock" and cree.get("entite_id") == EA and cree.get("type") == "Portable" and cree.get("source") == "zzdup_global",
     cree)
avant = nombre_actifs()
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-V3"}, {"numero_serie": f"{TAG}-V1"}]}, tok_all)
show("/v1 : 422 par ligne et tout ou rien", s == 422 and [x["ligne"] for x in r["lignes"]] == [2] and nombre_actifs() == avant, r)
avant = nombre_actifs()
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-V4"}]}, tok_a)
show("jeton limite a A, materiel de A : 201", s == 201, s)
s, r = call("POST", f"/v1/materiel/{autre_b['id']}/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-V5"}]}, tok_a)
show("jeton limite a A, materiel de B : 404 et rien de cree", s == 404 and nombre_actifs() == avant + 1, s)
s, r2 = call("POST", "/v1/materiel/999999999/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-V5"}]}, tok_a)
show("meme 404 qu'un materiel inconnu", s == 404 and r2 == r, r)
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-SN-B01"}]}, tok_a)
show("valeur prise hors perimetre : refusee sans nommer le detenteur",
     s == 422 and r["lignes"][0]["erreur"] == DEJA + "." and (TAG + "-PC-B01") not in json.dumps(r), r)
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication", {"exemplaires": [{"numero_serie": f"{TAG}-SN-B01"}]}, tok_all)
show("meme valeur, jeton global : detenteur nomme", s == 422 and r["lignes"][0]["erreur"] == f"{DEJA} par {TAG}-PC-B01.", r)
s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication", corps_dup("V6"), tok_lect)
show("jeton sans assets_ecriture : 403", s == 403, s)
s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication", corps_dup("V6"))
show("sans jeton : 401", s == 401, s)
s, d = call("POST", "/delegations", {"token_id": id_ass}, cookie=ADM)
deleg = d.get("delegation") if s == 201 else None
show("delegation de test creee", bool(deleg), (s, d))
for libelle, chemin in (("jeton assistant", ""), ("jeton assistant en simulation", "?dry_run=true")):
    avant = nombre_actifs()
    s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication{chemin}", corps_dup("V7"), tok_ass, {"X-Kikan-Delegation": deleg or "x"})
    show(f"{libelle} : 403 et rien de cree", s == 403 and nombre_actifs() == avant, s)

print("== Journal d'audit ==")
s, log = adm("GET", "/audit?limit=300")
rows = log if isinstance(log, list) else (log or {}).get("items", [])
mine = [x for x in rows if x.get("action") in ("duplication_materiel", "api_materiel_duplication") and x.get("target") == f"assets/{modele['id']}"]
show("duplications journalisees (ecran et /v1)", {x["action"] for x in mine} >= {"duplication_materiel", "api_materiel_duplication"}, len(mine))
show("le journal ne contient ni numero de serie ni note",
     bool(mine) and not any(TAG in (x.get("detail") or "") or NOTE in json.dumps(x) for x in mine), [x.get("detail") for x in mine][:2])

print("== Perimetre : lectures ==")
s, rows = call("GET", "/v1/assets?limit=500", None, tok_a)
show("le jeton A ne voit pas les materiels de B", s == 200 and not any(a.get("numero_serie") == f"{TAG}-SN-B01" for a in rows), s)

print(("FAILED: %d" % fails) if fails else "OK")
sys.exit(1 if fails else 0)
