# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Lot 3a : plafond de recherches par compte, sur la pile reelle (instance de TEST) : 429, droits, journal, imports non comptes.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/recherche_plafond_check.py

Plafond par defaut : 300 recherches par minute et par compte. Comptes sec_plaf_* (nettoyage : tests/cleanup_test_data.sql).
Code de sortie 1 si un test echoue."""
import json
import os
import sys
import urllib.error
import urllib.request

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
PLAFOND = 300
TERME = "DEMO-0001"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:150] if detail else ""))


def call(method, path, body=None, token=None, raw=None, ctype="application/json", cookie=None, delegation=None):
    h = {"Content-Type": ctype}
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    if cookie:
        h.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if token:
        h["Authorization"] = "Bearer " + token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def login(user, pw):
    s, b, _ = call("POST", "/auth/login", {"username": user, "password": pw})
    return json.loads(b)["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")


def compte(nom, role):
    s, b, _ = call("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role}, ADM)
    if s == 409:
        accs = json.loads(call("GET", "/auth/accounts", token=ADM)[1])
        acc = next(a for a in accs if a["username"] == nom)
        call("PUT", f"/auth/accounts/{acc['id']}", {"actif": True, "role": role, "password": PW}, ADM)
        ident = acc["id"]
    else:
        ident = json.loads(b)["id"]
    return ident, login(nom, PW)


def palette(token):
    return call("POST", "/palette", {"q": TERME, "limit": 5}, token)


def multipart(nom_fichier, type_mime, contenu):
    bd = "----kikanPL"
    entete = (f"--{bd}\r\nContent-Disposition: form-data; name=" + chr(34) + "file" + chr(34) + f"; filename=" + chr(34) + nom_fichier + chr(34)
              + f"\r\nContent-Type: {type_mime}\r\n\r\n").encode()
    return entete + contenu + f"\r\n--{bd}--\r\n".encode(), "multipart/form-data; boundary=" + bd


def import_reel(token, nom_fichier, type_mime, contenu):
    """Import REEL d'une entite fictive ZZPL* : renvoie (statut, rapport JSON)."""
    corps, ctype = multipart(nom_fichier, type_mime, contenu)
    s, b, _ = call("POST", "/import/entites", token=token, raw=corps, ctype=ctype)
    try:
        return s, json.loads(b)
    except ValueError:
        return s, {}


def csv_entite(code):
    return f"code;nom\n{code};ZZ Plafond {code}\n".encode()


def xlsx_entite(code):
    import io
    import openpyxl
    classeur = openpyxl.Workbook()
    classeur.active.append(["code", "nom"])
    classeur.active.append([code, "ZZ Plafond " + code])
    tampon = io.BytesIO()
    classeur.save(tampon)
    return tampon.getvalue()


XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def import_v1_simulation(jeton, delegation, code):
    import base64
    fichier = base64.b64encode(csv_entite(code)).decode()
    s, b, _ = call("POST", "/v1/import/entites?dry_run=true", {"fichier": fichier}, jeton, delegation=delegation)
    return s, (json.loads(b) if b[:1] == b"{" else {})


def jeton_v1_import():
    s, b, _ = call("POST", "/integrations/tokens", {"nom": "ZZ plafond recherche", "droits": ["import_action"], "usage": "assistant",
                                                    "roles_delegants": ["informatique"], "jours": 1, "portee_globale": True}, cookie=ADM)
    if s != 201:
        return None, None
    r = json.loads(b)
    return r["id"], r["jeton"]


id_it1, it1 = compte("sec_plaf_it1", "informatique")
id_it2, it2 = compte("sec_plaf_it2", "informatique")
_, rh = compte("sec_plaf_rh", "rh")
_, rh_plafond = compte("sec_plaf_rh2", "rh")
for _ in range(PLAFOND):
    palette(rh_plafond)

print("== C1 : 300 recherches passent ==")
statuts = [palette(it1)[0] for _ in range(PLAFOND)]
show("300 recherches /palette en 200", statuts.count(200) == PLAFOND, set(statuts))

print("== C2, C6 : la 301e est refusee sur 4 routes (la 5e, lignes de revue, est testee en backend : une revue exige des acces reels), corps constant ==")
essais = {
    "/palette": lambda t: palette(t),
    "/tickets/recherche": lambda t: call("POST", "/tickets/recherche", {"q": TERME}, t),
    "/assets/catalogue/marques": lambda t: call("GET", "/assets/catalogue/marques?q=" + TERME, token=t),
    "/assets/catalogue/modeles": lambda t: call("GET", "/assets/catalogue/modeles?q=" + TERME, token=t),
}
corps = set()
for chemin, appel in essais.items():
    s, b, h = appel(it1)
    show(f"{chemin} -> 429 avec Retry-After", s == 429 and int(h.get("Retry-After", 0)) > 0, f"HTTP {s}")
    show(f"{chemin} : aucun echo du terme", TERME.encode() not in b)
    corps.add(b)
show("corps du 429 identique sur les 4 routes", len(corps) == 1)
s, b, _ = call("POST", "/palette", {"q": "autre terme", "limit": 5}, it1)
show("corps du 429 identique quel que soit le terme", s == 429 and b in corps)

print("== C5 : au plafond, une revue hors perimetre ou inexistante reste un 404 (jamais 429) ==")
s_abs, _, _ = call("POST", "/revues/999999/lignes/recherche", {"q": TERME}, it1)
show("compte au plafond, revue inexistante -> 404", s_abs == 404, f"HTTP {s_abs}")
s_rh, _, _ = call("POST", "/revues/999999/lignes/recherche", {"q": TERME}, rh_plafond)
show("compte RH au plafond, revue inexistante -> 404", s_rh == 404, f"HTTP {s_rh}")

print("== C3 : un autre compte n'est pas touche ==")
show("rh cherche -> 200", palette(rh)[0] == 200)

print("== C6 : sans session -> 401 ==")
show("sans session -> 401, jamais 429", call("POST", "/palette", {"q": TERME, "limit": 5})[0] == 401)

print("== C7 : une ligne de journal par heure et par compte, sans terme ==")
s, b, _ = call("GET", "/audit?limit=200&action=recherche_plafond", token=ADM)
lignes = [e for e in json.loads(b) if e.get("action") == "recherche_plafond" and e.get("target") == f"compte#{id_it1}"] if s == 200 else []
show("une seule ligne recherche_plafond pour ce compte", len(lignes) == 1, f"HTTP {s}, {len(lignes)} lignes")
show("journal sans terme cherche", TERME not in json.dumps(lignes))

print("== C9 : les imports reussissent vraiment, meme au plafond, et ne sont pas comptes ==")
for _ in range(PLAFOND - 1):
    palette(it2)
palette_refus = palette(it1)[0]
show("precondition : it1 est bien au plafond (429)", palette_refus == 429, f"HTTP {palette_refus}")
id_jeton, jeton = jeton_v1_import()
show("jeton /v1 import_action cree", bool(jeton), f"id={id_jeton}")

for compte_nom, jeton_session, suffixe in (("it1 (au plafond)", it1, "A"), ("it2 (a 299)", it2, "B")):
    s, rapport = import_reel(jeton_session, "x.csv", "text/csv", csv_entite("ZZPL" + suffixe + "C"))
    show(f"import CSV reel {compte_nom} : 200 et 1 ligne creee", s == 200 and rapport.get("imported") == 1, f"HTTP {s} {rapport.get('imported')}")
    s, rapport = import_reel(jeton_session, "x.xlsx", XLSX_TYPE, xlsx_entite("ZZPL" + suffixe + "X"))
    show(f"import XLSX reel {compte_nom} : 200 et 1 ligne creee", s == 200 and rapport.get("imported") == 1, f"HTTP {s} {rapport.get('imported')}")
if jeton:
    sd, bd, _ = call("POST", "/delegations", {"token_id": id_jeton}, cookie=ADM)
    delegation = json.loads(bd)["delegation"] if sd == 201 else None
    s, simulation = import_v1_simulation(jeton, delegation, "ZZPLV1")
    show("import /v1 (simulation, jeton assistant) : 200 avec carte de confirmation", s == 200 and "confirmation" in simulation, f"HTTP {s}")
for chemin in ("/import/specs", "/import/lots?limit=5", "/glpi/historique"):
    show(f"GET {chemin} (it1 au plafond) : pas de 429", call("GET", chemin, token=it1)[0] != 429)
show("it1 toujours au plafond apres les imports (compteur inchange)", palette(it1)[0] == 429)
show("la 300e recherche d'it2 passe (les imports n'ont rien compte)", palette(it2)[0] == 200)
show("la 301e est refusee", palette(it2)[0] == 429)
if id_jeton:
    call("POST", f"/integrations/tokens/{id_jeton}/revoquer", {}, cookie=ADM)

print("NON COUVERT ICI : l'import GLPI (il exige le faux GLPI de tests/glpi_check.py et son override de pile) ;")
print("il n'appelle aucune route plafonnee (test backend qui liste les routes), mais n'est pas rejoue dans ce script.")

print(f"{chr(10)}{'ECHEC' if fails else 'OK'} : {fails} echec(s)")
sys.exit(1 if fails else 0)
