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

"""Minimisation de /users selon le role (RGPD) : quels champs chaque role recoit, et ne recoit pas.

- GET /users : informatique = fiche complete ; rh et lecture = CHAMPS_LISTE seulement (ni e-mail, ni acronyme, ni
  compteur de documents, ni dates techniques : champs ABSENTS, pas vides).
- GET /users/{id} : complete pour informatique et rh (formulaire de modification), reduite pour lecture.
- Regles existantes inchangees : 404 hors perimetre (identique a inexistant), 403 pour une ecriture refusee au role,
  PUT d'une fiche complete par rh conserve l'e-mail. Le refus du demandeur (403) est couvert par portail_demandeur_check.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/users_minimisation_check.py

Cree des donnees ZZ (entites ZZUM*, salaries ZZUM*, comptes zz_um_* ; nettoyage : tests/cleanup_test_data.sql).
Mot de passe des comptes de test tire au hasard a chaque execution. Code de sortie 1 si un test echoue. ASCII.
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
TEST_PW = "Zz-" + secrets.token_urlsafe(18) + "-9a"
LISTE = {"id", "matricule", "nom", "prenom", "entite_id", "service", "code_poste", "statut", "date_arrivee", "date_sortie"}
RETIRES = {"email", "acronyme", "compteur_documents", "cree_le", "maj_le"}
COMPLETE = LISTE | RETIRES
EMAIL = "zzum.fictif@exemple.test"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:160] if detail else ""))


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def j(method, path, body=None, token=None):
    s, b = call(method, path, body, token)
    try:
        return s, json.loads(b or b"null")
    except ValueError:
        return s, None


def login(user, pw):
    s, r = j("POST", "/auth/login", {"username": user, "password": pw})
    return r["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible : definir TEST_ADMIN_USER / TEST_ADMIN_PASSWORD")


def entite(code):
    s, r = j("POST", "/entites", {"code": code, "nom": code}, ADM)
    if s not in (200, 201):
        r = next(e for e in j("GET", "/entites", token=ADM)[1] if e["code"] == code)
    return r["id"]


def compte(nom, role, **portee):
    s, r = j("POST", "/auth/accounts", {"username": nom, "password": TEST_PW, "role": role, **portee}, ADM)
    if s == 409:
        acc = next(a for a in j("GET", "/auth/accounts", token=ADM)[1] if a["username"] == nom)
        j("PUT", f"/auth/accounts/{acc['id']}", {"actif": True, "role": role, "password": TEST_PW, **portee}, ADM)
    return login(nom, TEST_PW)


EA, EB = entite("ZZUMA"), entite("ZZUMB")
TOK = {
    "informatique": compte("zz_um_it", "informatique"),
    "rh": compte("zz_um_rh", "rh", portee_globale=False, entites=[EA]),
    "lecture": compte("zz_um_lecture", "lecture", portee_globale=False, entites=[EA]),
}
show("comptes de test connectes (informatique, rh limite a A, lecture limite a A)", all(TOK.values()))

s, ua = j("POST", "/users", {"matricule": "ZZUM-A", "nom": "ZZUMFictif", "prenom": "ZZUMAlex", "entite_id": EA,
                              "email": EMAIL, "service": "ZZUM Compta", "acronyme": "ZZU", "statut": "actif",
                              "date_arrivee": "2026-01-05"}, ADM)
show("salarie fictif de l'entite A (avec e-mail et acronyme)", s == 201, f"HTTP {s}")
s, ub = j("POST", "/users", {"matricule": "ZZUM-B", "nom": "ZZUMAutre", "prenom": "ZZUMCam", "entite_id": EB,
                              "email": "zzum.autre@exemple.test", "statut": "actif"}, ADM)
show("salarie fictif de l'entite B", s == 201, f"HTTP {s}")


def ligne(liste, uid):
    return next((u for u in liste or [] if u.get("id") == uid), None)


# --- Informatique : fiche complete partout ---
s, liste = j("GET", "/users", token=TOK["informatique"])
la = ligne(liste, ua["id"])
show("informatique : GET /users renvoie la fiche complete", s == 200 and la is not None and COMPLETE <= set(la), la)
show("informatique : GET /users porte l'e-mail et l'acronyme", la and la.get("email") == EMAIL and la.get("acronyme") == "ZZU")
s, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("informatique : GET /users/{id} complete", s == 200 and COMPLETE <= set(f) and f["email"] == EMAIL)

# --- rh et lecture : liste reduite ---
for role in ("rh", "lecture"):
    tok = TOK[role]
    s, liste = j("GET", "/users", token=tok)
    la = ligne(liste, ua["id"])
    show(f"{role} : GET /users lisible dans son perimetre", s == 200 and la is not None, f"HTTP {s}")
    show(f"{role} : GET /users renvoie exactement les champs de la liste", la is not None and set(la) == LISTE, la)
    show(f"{role} : GET /users sans e-mail, acronyme ni champs techniques (champs absents)",
         la is not None and not (RETIRES & set(la)))
    s, b = call("GET", "/users", token=tok)
    show(f"{role} : l'e-mail n'apparait nulle part dans la reponse", EMAIL.encode() not in b and b"exemple.test" not in b)
    show(f"{role} : les champs affiches restent la", la is not None and la["matricule"] == "ZZUM-A" and la["service"] == "ZZUM Compta"
         and la["entite_id"] == EA and la["statut"] == "actif" and la["date_arrivee"] == "2026-01-05")
    show(f"{role} : salarie hors perimetre absent de la liste", ligne(liste, ub["id"]) is None)
    s, liste = j("GET", "/users?statut=actif", token=tok)
    la = ligne(liste, ua["id"])
    show(f"{role} : filtre statut, meme minimisation", s == 200 and la is not None and set(la) == LISTE)
    s, _ = j("GET", f"/users/{ub['id']}", token=tok)
    show(f"{role} : GET /users/{{id}} hors perimetre -> 404", s == 404, f"HTTP {s}")
    s, _ = j("GET", "/users/2000000000", token=tok)
    show(f"{role} : GET /users/{{id}} inexistant -> 404", s == 404, f"HTTP {s}")

# --- Fiche : complete pour rh (formulaire de modification), reduite pour lecture ---
s, f = j("GET", f"/users/{ua['id']}", token=TOK["rh"])
show("rh : GET /users/{id} complete (dans son perimetre)", s == 200 and COMPLETE <= set(f) and f["email"] == EMAIL, f)
s, f = j("GET", f"/users/{ua['id']}", token=TOK["lecture"])
show("lecture : GET /users/{id} reduite aux champs de la liste", s == 200 and set(f) == LISTE, f)

# --- Ecritures : regles inchangees ---
s, _ = j("PUT", f"/users/{ua['id']}", {"nom": "ZZUMFictif", "prenom": "ZZUMAlex"}, TOK["lecture"])
show("lecture : PUT /users/{id} -> 403", s == 403, f"HTTP {s}")
s, _ = j("POST", "/users", {"nom": "ZZUMx", "prenom": "ZZUMx"}, TOK["lecture"])
show("lecture : POST /users -> 403", s == 403, f"HTTP {s}")
s, f = j("GET", f"/users/{ua['id']}", token=TOK["rh"])
corps = {k: f[k] for k in ("matricule", "nom", "prenom", "entite_id", "email", "service", "statut", "date_arrivee",
                           "date_sortie", "acronyme", "code_poste")}
corps["service"] = "ZZUM Paie"
s, r = j("PUT", f"/users/{ua['id']}", corps, TOK["rh"])
show("rh : modification depuis la fiche complete", s == 200 and r.get("service") == "ZZUM Paie", f"HTTP {s}")
s, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("rh : la modification conserve l'e-mail et l'acronyme", f.get("email") == EMAIL and f.get("acronyme") == "ZZU", f)
s, _ = j("PUT", f"/users/{ub['id']}", {"nom": "ZZUMAutre", "prenom": "ZZUMCam", "entite_id": EB}, TOK["rh"])
show("rh : PUT d'un salarie hors perimetre -> 404", s == 404, f"HTTP {s}")

# --- Q toujours refuse dans l'adresse (#284) ---
s, _ = j("GET", "/users?q=ZZUM", token=TOK["lecture"])
show("lecture : GET /users?q= toujours refuse (400)", s == 400, f"HTTP {s}")

print(f"\n{fails} echec(s)")
sys.exit(1 if fails else 0)
