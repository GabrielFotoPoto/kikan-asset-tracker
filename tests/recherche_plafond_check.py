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


def call(method, path, body=None, token=None, raw=None, ctype="application/json"):
    h = {"Content-Type": ctype}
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


def import_csv(token):
    bd = "----kikanPL"
    corps = (f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="x.csv"\r\n'
             "Content-Type: text/csv\r\n\r\n").encode() + b"code;nom\r\nZZPL;ZZ Plafond\r\n" + f"\r\n--{bd}--\r\n".encode()
    return call("POST", "/import/entites?dry_run=true", token=token, raw=corps, ctype="multipart/form-data; boundary=" + bd)


id_it1, it1 = compte("sec_plaf_it1", "informatique")
id_it2, it2 = compte("sec_plaf_it2", "informatique")
_, rh = compte("sec_plaf_rh", "rh")

print("== C1 : 300 recherches passent ==")
statuts = [palette(it1)[0] for _ in range(PLAFOND)]
show("300 recherches /palette en 200", statuts.count(200) == PLAFOND, set(statuts))

print("== C2, C6 : la 301e est refusee sur les 5 routes, corps constant ==")
essais = {
    "/palette": lambda t: palette(t),
    "/tickets/recherche": lambda t: call("POST", "/tickets/recherche", {"q": TERME}, t),
    "/revues/1/lignes/recherche": lambda t: call("POST", "/revues/1/lignes/recherche", {"q": TERME}, t),
    "/assets/catalogue/marques": lambda t: call("GET", "/assets/catalogue/marques?q=" + TERME, token=t),
    "/assets/catalogue/modeles": lambda t: call("GET", "/assets/catalogue/modeles?q=" + TERME, token=t),
}
corps = set()
for chemin, appel in essais.items():
    s, b, h = appel(it1)
    show(f"{chemin} -> 429 avec Retry-After", s == 429 and int(h.get("Retry-After", 0)) > 0, f"HTTP {s}")
    show(f"{chemin} : aucun echo du terme", TERME.encode() not in b)
    corps.add(b)
show("corps du 429 identique sur les 5 routes", len(corps) == 1)
s, b, _ = call("POST", "/palette", {"q": "autre terme", "limit": 5}, it1)
show("corps du 429 identique quel que soit le terme", s == 429 and b in corps)

print("== C3 : un autre compte n'est pas touche ==")
show("rh cherche -> 200", palette(rh)[0] == 200)

print("== C6 : sans session -> 401 ==")
show("sans session -> 401, jamais 429", call("POST", "/palette", {"q": TERME, "limit": 5})[0] == 401)

print("== C7 : une ligne de journal par heure et par compte, sans terme ==")
s, b, _ = call("GET", "/audit?limit=200&action=recherche_plafond", token=ADM)
lignes = [e for e in json.loads(b) if e.get("action") == "recherche_plafond" and e.get("target") == f"compte#{id_it1}"] if s == 200 else []
show("une seule ligne recherche_plafond pour ce compte", len(lignes) == 1, f"HTTP {s}, {len(lignes)} lignes")
show("journal sans terme cherche", TERME not in json.dumps(lignes))

print("== C9 : les imports ne sont ni refuses ni comptes ==")
for _ in range(PLAFOND - 1):
    palette(it2)
s, _, _ = import_csv(it2)
show("import CSV (simulation) au bord du plafond : pas de 429", s != 429, f"HTTP {s}")
for chemin in ("/import/specs", "/import/lots?limit=5", "/glpi/historique"):
    show(f"GET {chemin} : pas de 429", call("GET", chemin, token=it1)[0] != 429)
show("import CSV compte it1 (plafond atteint) : pas de 429", import_csv(it1)[0] != 429)
show("la 300e recherche d'it2 passe (l'import n'a rien compte)", palette(it2)[0] == 200)
show("la 301e est refusee", palette(it2)[0] == 429)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} echec(s)")
sys.exit(1 if fails else 0)
