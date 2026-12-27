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

print("== Assistant sous carte (#758-1, criteres 1 a 7) ==")


def compter_cartes(cookie_tok):
    st, r = call("GET", "/confirmations", cookie=cookie_tok)
    assert st == 200, (st, r)
    return len(r if isinstance(r, list) else r.get("items", []))


def lire_carte(conf_id, cookie_tok):
    return call("GET", f"/confirmations/{conf_id}", cookie=cookie_tok)


def valider_carte(conf_id, empreinte, cookie_tok):
    return call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": empreinte}, cookie=cookie_tok)


def deleguer(token_id, cookie_tok):
    st, r = call("POST", "/delegations", {"token_id": token_id}, cookie=cookie_tok)
    assert st == 201 and r.get("delegation"), (st, r)
    return r["delegation"]


def creer_jeton_brut(nom, droits, *, entites=None, assistant=False, roles=None):
    corps = {"nom": f"ZZDUP {nom} {TAG}", "source": f"zzdup_{nom}", "droits": sorted(droits), "duree_jours": 30,
             "mode_strict": True, "usage": "assistant" if assistant else "outil", "portee_globale": entites is None}
    if assistant:
        corps["roles_delegants"] = roles or ["informatique"]
    if entites is not None:
        corps["entites"] = entites
    return adm("POST", "/integrations/tokens", corps)


# Critere 3 : un jeton outil ne peut pas recevoir materiel_duplication (422 a la creation)
s_out_ref, _ = creer_jeton_brut("outil_dup", ["materiel_duplication"], assistant=False)
show("C3 jeton outil avec materiel_duplication refuse 422 a la creation", s_out_ref == 422, s_out_ref)

# Jeton assistant IT avec materiel_duplication seul (sans assets_lecture), portee entite A
s_j1, r_j1 = creer_jeton_brut("ass_dup_a", ["materiel_duplication"], entites=[EA], assistant=True)
assert s_j1 == 201, (s_j1, r_j1)
id_ass_dup_a, tok_ass_dup_a = r_j1["id"], r_j1["jeton"]
deleg_dup_a = deleguer(id_ass_dup_a, ADM)

# Jeton assistant IT avec materiel_duplication + assets_lecture, portee globale
s_j2, r_j2 = creer_jeton_brut("ass_dup_all", ["materiel_duplication", "assets_lecture"], assistant=True)
assert s_j2 == 201, (s_j2, r_j2)
id_ass_dup_all, tok_ass_dup_all = r_j2["id"], r_j2["jeton"]
deleg_dup_all = deleguer(id_ass_dup_all, ADM)

# Critere 3 : delegation RH et lecture -> 403, 0 carte
s_jrh, r_jrh = creer_jeton_brut("ass_dup_rh", ["materiel_duplication", "assets_lecture"], assistant=True, roles=["rh", "informatique"])
assert s_jrh == 201, (s_jrh, r_jrh)
deleg_rh = deleguer(r_jrh["id"], RH)
avant_c = compter_cartes(RH)
s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
            {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-RH1"}]}, r_jrh["jeton"], {"X-Kikan-Delegation": deleg_rh})
show("C3 delegation RH : 403 et 0 carte", s == 403 and compter_cartes(RH) == avant_c, s)

s_jlec, r_jlec = creer_jeton_brut("ass_dup_lec", ["materiel_duplication", "retours_stock_lecture"], assistant=True, roles=["lecture", "informatique"])
assert s_jlec == 201, (s_jlec, r_jlec)
deleg_lec = deleguer(r_jlec["id"], LECT)
avant_c = compter_cartes(LECT)
s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
            {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-LEC1"}]}, r_jlec["jeton"], {"X-Kikan-Delegation": deleg_lec})
show("C3 delegation lecture : 403 et 0 carte", s == 403 and compter_cartes(LECT) == avant_c, s)

# Critere 3 : sans ?dry_run=true -> 403, 0 carte
avant_c = compter_cartes(ADM)
s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication",
            {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-NODRY"}]}, tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
show("C3 assistant sans ?dry_run=true : 403 et 0 carte", s == 403 and compter_cartes(ADM) == avant_c, s)

# Critere 2 : copier_notes=true -> 403, 0 carte, 0 actif
avant_c = compter_cartes(ADM)
avant_a = nombre_actifs()
s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
            {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-NOTES"}], "copier_notes": True},
            tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
show("C2 copier_notes=true par assistant : 403, 0 carte, 0 actif",
     s == 403 and compter_cartes(ADM) == avant_c and nombre_actifs() == avant_a, s)

# Critere 4 : portee 404 uniforme (modele inexistant vs hors entite)
s_hors, r_hors = call("POST", f"/v1/materiel/{autre_b['id']}/duplication?dry_run=true",
                      {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-HB"}]}, tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
s_inc, r_inc = call("POST", "/v1/materiel/999999999/duplication?dry_run=true",
                    {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-HB"}]}, tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
show("C4 404 uniforme hors entite vs inexistant", s_hors == 404 and s_inc == 404 and r_hors == r_inc, (s_hors, r_hors, r_inc))

# Caracteres invisibles refuses a la simulation (422, 0 carte)
avant_c = compter_cartes(ADM)
s, _ = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
            {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-INV\u202e1"}]}, tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
show("caracteres invisibles refuses 422 a la simulation, 0 carte", s == 422 and compter_cartes(ADM) == avant_c, s)

# Critere 5 (simulation) : numero de serie deja pris -> 422 sans nommer le detenteur si sans assets_lecture ni hors perimetre
avant_c = compter_cartes(ADM)
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
            {"exemplaires": [{"numero_serie": modele["numero_serie"]}]}, tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
show("C5 sans assets_lecture : 422 sans nommer un actif meme dans le perimetre, 0 carte",
     s == 422 and r["lignes"][0]["erreur"] == DEJA + "." and (modele["identifiant_interne"] not in json.dumps(r))
     and compter_cartes(ADM) == avant_c, r)

# Meme avec assets_lecture, un actif hors perimetre (entite B) n'est jamais nomme
s_ja_lec, r_ja_lec = creer_jeton_brut("ass_dup_alec", ["materiel_duplication", "assets_lecture"], entites=[EA], assistant=True)
assert s_ja_lec == 201, (s_ja_lec, r_ja_lec)
deleg_alec = deleguer(r_ja_lec["id"], ADM)
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
            {"exemplaires": [{"numero_serie": f"{TAG}-SN-B01"}]}, r_ja_lec["jeton"], {"X-Kikan-Delegation": deleg_alec})
show("C5 avec assets_lecture mais hors perimetre : 422 sans rien reveler",
     s == 422 and r["lignes"][0]["erreur"] == DEJA + "." and (TAG + "-PC-B01") not in json.dumps(r), r)

# Critere 1 (Nominal en lot : 15 exemplaires, notes=None, trace + confirme_par) + Critere 4 (autre compte IT -> 404)
IT2 = compte("informatique", "it2")
avant_a = nombre_actifs()
RUN = secrets.token_hex(3).upper()
lot15 = [{"numero_serie": f"ZZ-TEST-{RUN}-{i:03d}", "identifiant_interne": f"ZZ-TEST-PC-{RUN}-{i:03d}"} for i in range(1, 16)]
s, r = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
            {"exemplaires": lot15, "copier_notes": False}, tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
conf_id = (r.get("confirmation") or {}).get("id") if isinstance(r, dict) else None
show("C1 simulation 15 exemplaires : 202 avec 1 carte, rien ecrit",
     s == 202 and r.get("simulation") is True and r.get("resultat") == "cree"
     and r.get("asset_id") == modele["id"] and r.get("nb_exemplaires") == 15
     and bool(conf_id) and nombre_actifs() == avant_a, (s, r))

# Point 1a : reponse 202 sans assets_lecture ne revele aucun champ du modele ni son entite
recap_202 = {l["champ"]: l for l in ((r.get("confirmation") or {}).get("recapitulatif") or [])} if isinstance(r, dict) else {}
corps_202_txt = json.dumps(r)
fuites_champs = [c for c in ("modele_resume", "type", "marque", "modele", "date_achat", "fin_garantie", "entite_code")
                 if c in recap_202]
fuites_valeurs = [v for v in (modele["marque"], modele["modele"], modele["type"], modele["date_achat"],
                              modele["fin_garantie"], modele["identifiant_interne"], f"ZZDUP-A-{TAG}")
                  if v and v in corps_202_txt]
show("P1a reponse 202 sans assets_lecture : aucune fuite des champs/valeurs du modele ni entite",
     not fuites_champs and not fuites_valeurs, (fuites_champs, fuites_valeurs))

# Point 1c : entite toujours presente dans la liste "A valider" (GET /confirmations)
s_av, liste_av = call("GET", "/confirmations", cookie=ADM)
items_av = liste_av if isinstance(liste_av, list) else (liste_av or {}).get("items", [])
ligne_av = next((x for x in items_av if x.get("id") == conf_id), None)
show("P1c entite presente dans la liste A valider (GET /confirmations)",
     s_av == 200 and ligne_av is not None and ligne_av.get("entite") == "ZZDUP A", ligne_av)

# Autre compte IT ne peut ni lire ni valider la carte (404)
s_it2_get, _ = lire_carte(conf_id, IT2)
s_it2_val, _ = valider_carte(conf_id, (r.get("confirmation") or {}).get("empreinte", ""), IT2)
show("C4 autre compte IT sur la carte : 404 lecture et validation", s_it2_get == 404 and s_it2_val == 404, (s_it2_get, s_it2_val))

# Lecture carte par le compte delegant (Point 1b : tous les champs du modele presents sur la carte)
s_get, carte = lire_carte(conf_id, ADM)
recap_map = {l["champ"]: l for l in (carte.get("recapitulatif") or [])} if isinstance(carte, dict) else {}
show("P1b+C1 carte affiche modele (contexte), entite, 15 exemplaires, Notes copiees : non, statut stock",
     s_get == 200
     and carte.get("entite") == "ZZDUP A"
     and recap_map.get("modele_resume", {}).get("valeur") == f"#{modele['id']} - {modele['identifiant_interne']}"
     and recap_map.get("type", {}).get("valeur") == "Portable"
     and recap_map.get("marque", {}).get("valeur") == "ZZDUP"
     and recap_map.get("modele", {}).get("valeur") == "X1"
     and recap_map.get("date_achat", {}).get("valeur") == "2026-03-02"
     and recap_map.get("fin_garantie", {}).get("valeur") == "2029-03-02"
     and recap_map.get("entite_code", {}).get("valeur") == f"ZZDUP-A-{TAG}"
     and recap_map.get("notes_copiees", {}).get("valeur") == "non"
     and recap_map.get("nb_exemplaires", {}).get("valeur") == "15"
     and recap_map.get("statut", {}).get("valeur") == "stock"
     and "exemplaires.0" in recap_map and "exemplaires.14" in recap_map, (s_get, list(recap_map.keys())[:12]))

# Point 2 : carte a 50 exemplaires affiche toutes les lignes sans troncature (aucun "et N autres")
lot50 = [{"numero_serie": f"ZZ-TEST-{TAG}-50-{i:02d}", "identifiant_interne": f"ZZ-TEST-PC-{TAG}-50-{i:02d}"}
         for i in range(1, 51)]
s_50, r_50 = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
                  {"exemplaires": lot50, "copier_notes": False}, tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
cid_50 = (r_50.get("confirmation") or {}).get("id") if isinstance(r_50, dict) else None
s_g50, carte_50 = lire_carte(cid_50, ADM) if cid_50 else (0, {})
recap_50 = {l["champ"]: l for l in (carte_50.get("recapitulatif") or [])} if isinstance(carte_50, dict) else {}
show("P2 carte 50 exemplaires : 50 lignes affichees sans troncature ni exemplaires.suite",
     s_50 == 202 and s_g50 == 200
     and all(f"exemplaires.{i}" in recap_50 for i in range(50))
     and "exemplaires.suite" not in recap_50
     and not any("autres" in str(l.get("valeur") or "") for l in (carte_50.get("recapitulatif") or [])),
     (s_50, s_g50, len([k for k in recap_50 if k.startswith("exemplaires.")])))
# Refuser la carte 50 pour liberer la place avant la suite
if cid_50:
    call("POST", f"/confirmations/{cid_50}/refuser", {"signaler": False}, cookie=ADM)

# Validation par le compte delegant
s_val, r_val = valider_carte(conf_id, carte["empreinte"], ADM)
show("C1 clic validation : 200 et 15 actifs crees en stock",
     s_val == 200 and nombre_actifs() == avant_a + 15, (s_val, r_val))

# Verifier que les 15 actifs sont en stock et ont notes=None
s_list, tous = adm("GET", "/assets?limit=2000")
crees_15 = [a for a in (tous if isinstance(tous, list) else tous.get("items", []))
            if (a.get("numero_serie") or "").startswith(f"ZZ-TEST-{RUN}-")]
show("C1 15 actifs en stock avec notes=None et champs du modele copies",
     len(crees_15) == 15
     and all(a["statut"] == "stock" and a.get("notes") is None and a["entite_id"] == EA and a["type"] == "Portable" for a in crees_15),
     len(crees_15))

# Verifier la trace api_materiel_duplication avec confirme_par et sans numero de serie ni note
s_log, log_rows = adm("GET", "/audit?limit=100")
rows_log = log_rows if isinstance(log_rows, list) else (log_rows or {}).get("items", [])
dup_ass_logs = [x for x in rows_log if x.get("action") == "api_materiel_duplication"
                and x.get("target") == f"assets/{modele['id']}" and x.get("confirme_par") == ADMIN]
show("C1 trace api_materiel_duplication avec confirme_par, IDs techniques seulement",
     bool(dup_ass_logs) and not any(f"ZZ-TEST-{RUN}" in (x.get("detail") or "") or NOTE in json.dumps(x) for x in dup_ass_logs),
     dup_ass_logs[:1])

# Critere 6 (double clic) : second clic sur la carte deja validee -> 409 sans doublon
avant_a = nombre_actifs()
s_dbl, _ = valider_carte(conf_id, carte["empreinte"], ADM)
show("C6 double clic : 409 et 0 doublon", s_dbl == 409 and nombre_actifs() == avant_a, s_dbl)

# Critere 5 (concurrence serial pris entre simulation et clic) : rollback complet (tout ou rien)
avant_a = nombre_actifs()
sn_libre = f"ZZ-TEST-{TAG}-OK1"
sn_course = f"ZZ-TEST-{TAG}-RACE"
s, r_race = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
                 {"exemplaires": [{"numero_serie": sn_libre}, {"numero_serie": sn_course}]},
                 tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
assert s == 202, (s, r_race)
cid_race = r_race["confirmation"]["id"]
emp_race = r_race["confirmation"]["empreinte"]
# Un tiers prend sn_course avant le clic
materiel("RACE-PRIS", EA, numero_serie=sn_course, identifiant_interne=f"ZZ-TEST-RACE-{TAG}")
avant_clic = nombre_actifs()
s_val_race, _ = valider_carte(cid_race, emp_race, ADM)
_, carte_race = lire_carte(cid_race, ADM)
show("C5 serial pris entre simulation et clic : 409, rollback total (0 cree), carte annulee",
     s_val_race == 409 and nombre_actifs() == avant_clic
     and carte_race.get("statut") == "annulee" and carte_race.get("motif") == "situation_modifiee",
     (s_val_race, carte_race.get("statut"), carte_race.get("motif")))

# Critere 6 : modele modifie entre simulation et clic -> 409, carte annulee, 0 cree
mod_chg = materiel("CHG", EA)
s, r_chg = call("POST", f"/v1/materiel/{mod_chg['id']}/duplication?dry_run=true",
                {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-CHG1"}]},
                tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
assert s == 202, (s, r_chg)
cid_chg, emp_chg = r_chg["confirmation"]["id"], r_chg["confirmation"]["empreinte"]
s_put, _ = adm("PUT", f"/assets/{mod_chg['id']}", {
    "type": mod_chg["type"], "marque": mod_chg["marque"], "modele": "X2-MODIFIE",
    "numero_serie": mod_chg["numero_serie"], "identifiant_interne": mod_chg["identifiant_interne"],
    "entite_id": mod_chg["entite_id"],
})
assert s_put == 200, s_put
avant_clic = nombre_actifs()
s_val_chg, _ = valider_carte(cid_chg, emp_chg, ADM)
_, carte_chg = lire_carte(cid_chg, ADM)
show("C6 modele modifie entre simulation et clic : 409, carte annulee, 0 cree",
     s_val_chg == 409 and nombre_actifs() == avant_clic and carte_chg.get("statut") == "annulee",
     (s_val_chg, carte_chg.get("statut")))

# Critere 6 : modele supprime entre simulation et clic -> 404, carte annulee, 0 cree
mod_del = materiel("DEL", EA)
s, r_del = call("POST", f"/v1/materiel/{mod_del['id']}/duplication?dry_run=true",
                {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-DEL1"}]},
                tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
assert s == 202, (s, r_del)
cid_del, emp_del = r_del["confirmation"]["id"], r_del["confirmation"]["empreinte"]
s_rm, _ = adm("DELETE", f"/assets/{mod_del['id']}")
assert s_rm in (200, 204), s_rm
avant_clic = nombre_actifs()
s_val_del, _ = valider_carte(cid_del, emp_del, ADM)
_, carte_del = lire_carte(cid_del, ADM)
show("C6 modele supprime entre simulation et clic : 404, carte annulee, 0 cree",
     s_val_del == 404 and nombre_actifs() == avant_clic and carte_del.get("statut") == "annulee",
     (s_val_del, carte_del.get("statut")))

# Critere 6 : modele sorti du perimetre (deplace vers entite B) -> 404, carte annulee, 0 cree
mod_out = materiel("OUT", EA)
s, r_out = call("POST", f"/v1/materiel/{mod_out['id']}/duplication?dry_run=true",
                {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-OUT1"}]},
                tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
assert s == 202, (s, r_out)
cid_out, emp_out = r_out["confirmation"]["id"], r_out["confirmation"]["empreinte"]
s_mv, _ = adm("PUT", f"/assets/{mod_out['id']}", {
    "type": mod_out["type"], "marque": mod_out["marque"], "modele": mod_out["modele"],
    "numero_serie": mod_out["numero_serie"], "identifiant_interne": mod_out["identifiant_interne"],
    "entite_id": EB,
})
assert s_mv == 200, s_mv
avant_clic = nombre_actifs()
s_val_out, _ = valider_carte(cid_out, emp_out, ADM)
_, carte_out = lire_carte(cid_out, ADM)
show("C6 modele sorti du perimetre : 404, carte annulee, 0 cree",
     s_val_out == 404 and nombre_actifs() == avant_clic and carte_out.get("statut") == "annulee",
     (s_val_out, carte_out.get("statut")))

# Critere 6 : journal d'audit occupe (verrou 4_100_841) -> 503, rollback complet, carte reste en_attente
sys.path.insert(0, "/app")
from sqlalchemy import text as sql_text
from app.db import engine as db_engine

s, r_503 = call("POST", f"/v1/materiel/{modele['id']}/duplication?dry_run=true",
                {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-503A"}, {"numero_serie": f"ZZ-TEST-{TAG}-503B"}]},
                tok_ass_dup_a, {"X-Kikan-Delegation": deleg_dup_a})
assert s == 202, (s, r_503)
cid_503, emp_503 = r_503["confirmation"]["id"], r_503["confirmation"]["empreinte"]
avant_503 = nombre_actifs()
with db_engine.connect() as conn_lock:
    conn_lock.execute(sql_text("SELECT pg_advisory_xact_lock(4100841)"))
    s_val_503, r_val_503 = valider_carte(cid_503, emp_503, ADM)
    conn_lock.rollback()
_, carte_503 = lire_carte(cid_503, ADM)
show("C6 journal occupe : 503, rollback complet (0 cree), carte reste en_attente",
     s_val_503 == 503 and nombre_actifs() == avant_503 and carte_503.get("statut") == "en_attente",
     (s_val_503, carte_503.get("statut"), r_val_503))

# Critere 7 : jeton outil inchange avec copier_notes=true (201 DuplicationOut, notes copiees)
s_out_ok, r_out_ok = call("POST", f"/v1/materiel/{modele['id']}/duplication",
                          {"exemplaires": [{"numero_serie": f"ZZ-TEST-{TAG}-OUTIL-N"}], "copier_notes": True}, tok_all)
cree_outil = adm("GET", f"/assets/{r_out_ok['crees'][0]['id']}")[1] if s_out_ok == 201 else {}
show("C7 jeton outil inchange avec copier_notes=true : 201 et notes copiees",
     s_out_ok == 201 and len(r_out_ok.get("crees", [])) == 1 and cree_outil.get("notes") == NOTE,
     (s_out_ok, cree_outil.get("notes")))

print(("FAILED: %d" % fails) if fails else "OK")
sys.exit(1 if fails else 0)
