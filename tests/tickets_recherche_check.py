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
"""Recherche de tickets hors de l'adresse (RGPD) : POST /tickets/recherche, terme dans le corps ; GET /tickets?q= refuse (400).

Verifie les droits par role (informatique, rh, lecture, demandeur, sans compte), les filtres et la pagination dans le corps,
la validation, la meme serialisation que GET /tickets (tickets de securite compris), l'absence de ligne d'audit pour une
recherche aboutie, et, avec un serveur uvicorn reel, que le terme ne figure ni dans l'adresse ni dans le journal d'acces.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/tickets_recherche_check.py

Cree des donnees fictives marquees ZZTQ / zztq (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/app")

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD", "ChangeMoi123!")
PW = "Sec-Test-Passw0rd-2026"
RECHERCHE = "/tickets/recherche"
NOM = "Tqrecherche"  # nom de famille fictif, le terme nominatif cherche
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, body=None, token=None, base=B):
    h = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw else None
        except ValueError:
            return e.code, raw


def login(user, pw):
    s, d = call("POST", "/auth/login", {"username": user, "password": pw})
    assert s == 200 and d and d.get("access_token"), f"connexion {user} : {s}"
    return d["access_token"]


def ids(reponse):
    return {t["id"] for t in (reponse or {}).get("items", [])}


IT = login(ADMIN_USER, ADMIN_PASS)
TOK = {}
for role in ("rh", "lecture"):
    call("POST", "/auth/accounts", {"username": f"zztq_{role}", "password": PW, "role": role, "nom_affiche": f"zztq_{role}"}, IT)
    TOK[role] = login(f"zztq_{role}", PW)

print("== Donnees fictives ==")
s, ent = call("POST", "/entites", {"code": "ZZTQ", "nom": "ZZTQ Entite fictive"}, IT)
EID = ent["id"] if s in (200, 201) else None
s, u1 = call("POST", "/users", {"matricule": "ZZTQ001", "nom": NOM, "prenom": "Camille", "email": "camille.zztq@exemple.test",
                                "entite_id": EID, "statut": "actif"}, IT)
s2, u2 = call("POST", "/users", {"matricule": "ZZTQ002", "nom": "Tqautre", "prenom": "Alex", "email": "alex.zztq@exemple.test",
                                 "entite_id": EID, "statut": "actif"}, IT)
show("deux salaries fictifs crees", s in (200, 201) and s2 in (200, 201), (s, s2))


def ticket(titre, user_id, **extra):
    s, t = call("POST", "/tickets", {"nature_code": "autre", "titre": titre, "criticite": "moyenne", "user_id": user_id, **extra}, IT)
    assert s == 201, (s, t)
    return t


T1 = ticket("ZZTQ Ecran fictif", u1["id"])
T2 = ticket("ZZTQ Clavier fictif", u2["id"])
T3 = ticket("ZZTQ Message suspect fictif", u1["id"], signaler_securite=True)
show("ticket de securite cree au niveau signale", T3["niveau_securite"] == "signale", T3["niveau_securite"])

# Compte portail du salarie 1 (role demandeur). Son identifiant est l'e-mail : @exemple.test est efface par cleanup_test_data.sql.
s, cpt = call("POST", f"/users/{u1['id']}/compte-demandeur", {"mode": "mot_de_passe"}, IT)
show("compte portail du salarie 1 cree", s == 201 and isinstance(cpt, dict) and cpt.get("username"), s)
if s != 201:
    sys.exit(1)
s, lg = call("POST", "/auth/login", {"username": cpt["username"], "password": cpt["mot_de_passe_provisoire"]})
s, ch = call("POST", "/auth/change-password", {"old_password": cpt["mot_de_passe_provisoire"], "new_password": "Zztq-Portail-2026!"},
             lg["access_token"])
TOK["demandeur"] = ch["access_token"]

print("== Recherche par POST (informatique) ==")
s, r = call("POST", RECHERCHE, {"q": NOM.lower()}, IT)
show("informatique : le nom du salarie trouve ses tickets, securite comprise", s == 200 and ids(r) == {T1["id"], T3["id"]}
     and r["total"] == 2, (s, r and r.get("total")))
s, r = call("POST", RECHERCHE, {"q": "  tqr" + chr(0xC9) + "cherche   CAMILLE "}, IT)
show("plusieurs mots, sans accents ni casse", s == 200 and ids(r) == {T1["id"], T3["id"]}, (s, r and r.get("total")))
s, r = call("POST", RECHERCHE, {"q": T2["reference"]}, IT)
show("recherche par reference", s == 200 and ids(r) == {T2["id"]}, (s, r and r.get("total")))
s, r = call("POST", RECHERCHE, {"q": NOM, "niveau_securite": "signale"}, IT)
show("filtre de securite dans le corps", s == 200 and ids(r) == {T3["id"]}, (s, r and r.get("total")))
s, r = call("POST", RECHERCHE, {"q": NOM, "statut": "nouveau", "nature": "autre", "criticite": "moyenne", "user_id": u1["id"],
                                "limit": 1, "offset": 1}, IT)
show("statut, nature, criticite, salarie et pagination dans le corps", s == 200 and r["total"] == 2 and len(r["items"]) == 1, (s, r))
s, r = call("POST", RECHERCHE, {}, IT)
show("corps vide : la liste sans filtre, 50 par page par defaut", s == 200 and r["total"] >= 3 and len(r["items"]) == min(r["total"], 50),
     (s, r and r.get("total")))
s, r = call("POST", RECHERCHE, {"q": "' OR '1'='1"}, IT)
show("injection SQL dans le terme sans effet (0 ticket)", s == 200 and r["total"] == 0, (s, r and r.get("total")))

s, lg_get = call("GET", "/tickets?niveau_securite=signale&user_id=" + str(u1["id"]), token=IT)
s2, lg_post = call("POST", RECHERCHE, {"q": NOM, "niveau_securite": "signale"}, IT)
par_id = {t["id"]: t for t in lg_get.get("items", [])}
show("meme serialisation qu'un GET /tickets (ticket de securite compris)", s == 200 and s2 == 200
     and lg_post["items"] and all(par_id.get(t["id"]) == t for t in lg_post["items"]), (s, s2))

print("== Droits par role ==")
for role in ("rh", "lecture", "demandeur"):
    s, _ = call("POST", RECHERCHE, {"q": NOM}, TOK[role])
    attendu = 404 if role == "demandeur" else 403  # le portail salarie repond 404 hors de sa liste blanche
    show(f"{role} : POST /tickets/recherche refuse ({attendu})", s == attendu, s)
s, _ = call("POST", RECHERCHE, {"q": NOM})
show("sans authentification : 401", s == 401, s)

print("== Validation du corps ==")
for libelle, corps in (("terme de plus de 80 caracteres", {"q": "x" * 81}), ("champ inconnu", {"q": NOM, "inconnu": 1}),
                       ("limite au-dela de 200", {"limit": 201}), ("decalage negatif", {"offset": -1}),
                       ("identifiant de salarie non entier", {"user_id": "abc"})):
    s, _ = call("POST", RECHERCHE, corps, IT)
    show(f"{libelle} : 422", s == 422, s)

print("== GET /tickets?q= refuse ==")
for libelle, chemin in (("terme", "/tickets?q=" + NOM), ("terme vide", "/tickets?q="), ("terme et filtre", "/tickets?statut=nouveau&q=" + NOM)):
    s, b = call("GET", chemin, token=IT)
    detail = (b or {}).get("detail", "") if isinstance(b, dict) else ""
    show(f"informatique, {libelle} : 400 avec un message neutre (sans le terme)", s == 400 and detail and NOM.lower() not in detail.lower(),
         (s, detail))
s, _ = call("GET", "/tickets?q=" + NOM, token=TOK["demandeur"])
show("demandeur : GET /tickets?q= refuse (400)", s == 400, s)
for role in ("rh", "lecture"):
    s, _ = call("GET", "/tickets?q=" + NOM, token=TOK[role])
    show(f"{role} : GET /tickets?q= toujours 403 (le role passe avant le terme)", s == 403, s)

print("== GET /tickets sans terme inchange ==")
s, r = call("GET", f"/tickets?user_id={u1['id']}", token=IT)
show("informatique : GET /tickets filtre par salarie", s == 200 and ids(r) == {T1["id"], T3["id"]}, (s, r and r.get("total")))
s, r = call("GET", "/tickets", token=TOK["demandeur"])
show("demandeur : ses seuls tickets, vue portail (sans maj_le ni niveau de securite detaille)", s == 200
     and ids(r) == {T1["id"], T3["id"]} and all("maj_le" not in t and "niveau_securite" not in t for t in r["items"]), (s, r and r.get("total")))
for role in ("rh", "lecture"):
    s, _ = call("GET", "/tickets", token=TOK[role])
    show(f"{role} : GET /tickets toujours 403", s == 403, s)

print("== Journal d'audit ==")
s, log = call("GET", "/audit?limit=300", token=IT)
log = log if isinstance(log, list) else (log or {}).get("items", [])
lignes = [x for x in log if x.get("action") == f"POST {RECHERCHE}"]
show("une recherche aboutie, une lecture, n'ajoute aucune ligne au journal d'audit", not [x for x in lignes if x.get("status") == 200], lignes[:3])
show("aucune ligne d'audit ne contient le terme cherche", all(NOM.lower() not in json.dumps(x).lower() for x in log))

print("== Journal d'acces d'uvicorn reel ==")
import uvicorn  # noqa: E402
from app.main import app as _app  # noqa: E402

PORT = 18094
journal = []


class _Capture(logging.Handler):
    def emit(self, record):
        journal.append(record.getMessage())


capture = _Capture()
logging.getLogger("uvicorn.access").addHandler(capture)
srv = uvicorn.Server(uvicorn.Config(_app, host="127.0.0.1", port=PORT, log_level="info", access_log=True, log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(100):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1)
        break
    except Exception:
        time.sleep(0.1)
base_locale = f"http://127.0.0.1:{PORT}"
s, r = call("POST", RECHERCHE, {"q": NOM}, IT, base=base_locale)
srv.should_exit = True
logging.getLogger("uvicorn.access").removeHandler(capture)
lignes_acces = [x for x in journal if RECHERCHE in x]
show("uvicorn : la recherche aboutit (2 tickets)", s == 200 and r["total"] == 2, (s, r and r.get("total")))
show("journal d'acces : la recherche y figure, sans le terme cherche", len(lignes_acces) == 1
     and all(NOM.lower() not in x.lower() for x in journal), journal[-3:])

print(f"\n{'OK' if fails == 0 else 'ECHEC'} : {fails} echec(s)")
sys.exit(1 if fails else 0)
