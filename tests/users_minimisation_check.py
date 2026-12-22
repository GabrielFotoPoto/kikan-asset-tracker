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

- GET /users : informatique et rh = CHAMPS_LISTE seulement (ni e-mail, ni acronyme, ni compteur de documents, ni dates
  techniques : champs ABSENTS, pas vides) ; lecture = CHAMPS_LECTURE (sans service, poste ni dates,
  detail dans tests/lecture_minimisation_check.py).
- GET /users/{id} : complete pour informatique et rh (formulaire de modification), minimale pour lecture.
- Regles existantes inchangees : 404 hors perimetre (identique a inexistant), 403 pour une ecriture refusee au role,
  PUT d'une fiche complete par rh conserve l'e-mail. Le refus du demandeur (403) est couvert par portail_demandeur_check.
- PUT partiel : un champ absent garde sa valeur en base (une ligne de liste renvoyee telle quelle n'efface ni e-mail ni
  acronyme), un "email": null explicite l'efface.
- Fiche rh sans e-mail ni acronyme : cles presentes a null. Valeurs historiques hors bornes de saisie : lecture sans 500.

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
LECTURE = {"id", "matricule", "nom", "prenom", "entite_id", "statut"}
ATTENDUS = {"informatique": LISTE | {"derniere_activite"}, "rh": LISTE | {"derniere_activite"}, "lecture": LECTURE}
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


# --- Informatique : liste sans contact ni champs techniques, fiche complete ---
s, liste = j("GET", "/users", token=TOK["informatique"])
la = ligne(liste, ua["id"])
show("informatique : GET /users renvoie exactement les champs de la liste",
     s == 200 and la is not None and set(la) == ATTENDUS["informatique"], la)
s, b = call("GET", "/users", token=TOK["informatique"])
show("informatique : l'e-mail n'apparait nulle part dans la liste", s == 200 and b"exemple.test" not in b)
s, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("informatique : GET /users/{id} complete", s == 200 and COMPLETE <= set(f) and f["email"] == EMAIL)

# --- rh et lecture : liste reduite (lecture : encore plus courte) ---
for role in ("rh", "lecture"):
    tok = TOK[role]
    s, liste = j("GET", "/users", token=tok)
    la = ligne(liste, ua["id"])
    show(f"{role} : GET /users lisible dans son perimetre", s == 200 and la is not None, f"HTTP {s}")
    show(f"{role} : GET /users renvoie exactement les champs de son role", la is not None and set(la) == ATTENDUS[role], la)
    show(f"{role} : GET /users sans e-mail, acronyme ni champs techniques (champs absents)",
         la is not None and not (RETIRES & set(la)))
    s, b = call("GET", "/users", token=tok)
    show(f"{role} : l'e-mail n'apparait nulle part dans la reponse", EMAIL.encode() not in b and b"exemple.test" not in b)
    show(f"{role} : les champs affiches restent la", la is not None and la["matricule"] == "ZZUM-A" and la["entite_id"] == EA
         and la["statut"] == "actif" and (role == "lecture" or (la["service"] == "ZZUM Compta" and la["date_arrivee"] == "2026-01-05")))
    show(f"{role} : salarie hors perimetre absent de la liste", ligne(liste, ub["id"]) is None)
    s, liste = j("GET", "/users?statut=actif", token=tok)
    la = ligne(liste, ua["id"])
    show(f"{role} : filtre statut, meme minimisation", s == 200 and la is not None and set(la) == ATTENDUS[role])
    s, _ = j("GET", f"/users/{ub['id']}", token=tok)
    show(f"{role} : GET /users/{{id}} hors perimetre -> 404", s == 404, f"HTTP {s}")
    s, _ = j("GET", "/users/2000000000", token=tok)
    show(f"{role} : GET /users/{{id}} inexistant -> 404", s == 404, f"HTTP {s}")

# --- Fiche : complete pour rh (formulaire de modification), reduite pour lecture ---
s, f = j("GET", f"/users/{ua['id']}", token=TOK["rh"])
show("rh : GET /users/{id} complete (dans son perimetre)", s == 200 and COMPLETE <= set(f) and f["email"] == EMAIL, f)
s, f = j("GET", f"/users/{ua['id']}", token=TOK["lecture"])
show("lecture : GET /users/{id} reduite aux champs du role lecture", s == 200 and set(f) == LECTURE, f)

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

# --- PUT partiel (relecture Gemini-Neon) : un champ absent garde sa valeur en base, un null explicite l'efface ---
s, liste = j("GET", "/users", token=TOK["rh"])
corps = {k: v for k, v in (ligne(liste, ua["id"]) or {}).items() if k != "id"}  # ligne de liste : ni e-mail ni acronyme
corps["service"] = "ZZUM Achats"
s, r = j("PUT", f"/users/{ua['id']}", corps, TOK["rh"])
show("rh : PUT d'une ligne de GET /users renvoyee telle quelle", s == 200 and r.get("service") == "ZZUM Achats", f"HTTP {s}")
s, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("rh : PUT sans cle email ni acronyme conserve l'e-mail et l'acronyme",
     f.get("email") == EMAIL and f.get("acronyme") == "ZZU" and f.get("service") == "ZZUM Achats", f)
s, r = j("PUT", f"/users/{ua['id']}", {"nom": "ZZUMFictif", "prenom": "ZZUMAlex"}, TOK["rh"])
s2, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("rh : PUT reduit a nom et prenom ne vide aucun autre champ (entite comprise)",
     s == 200 and f.get("entite_id") == EA and f.get("matricule") == "ZZUM-A" and f.get("email") == EMAIL
     and f.get("service") == "ZZUM Achats" and f.get("date_arrivee") == "2026-01-05", f"HTTP {s}")
s, r = j("PUT", f"/users/{ua['id']}", {"nom": "ZZUMFictif", "prenom": "ZZUMAlex", "email": None, "acronyme": None}, TOK["rh"])
s2, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("rh : PUT avec \"email\": null efface l'e-mail", s == 200 and "email" in f and f["email"] is None, f"HTTP {s}")
show("rh : \"acronyme\": null garde l'acronyme (toujours un acronyme pour nommer les PDF)", f.get("acronyme") == "ZZU", f)

# --- Fiche complete pour rh : cles email et acronyme presentes meme a null (ficheComplete() de l'interface en depend) ---
from sqlmodel import Session  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import User  # noqa: E402


def en_base(uid, **valeurs):
    """Ecrit directement en base, hors API : valeurs vides ou historiques que la saisie n'accepte plus."""
    with Session(engine) as session:
        u = session.get(User, uid)
        for k, v in valeurs.items():
            setattr(u, k, v)
        session.add(u)
        session.commit()


s, uc = j("POST", "/users", {"matricule": "ZZUM-C", "nom": "ZZUMVide", "prenom": "ZZUMSans", "entite_id": EA,
                              "statut": "actif"}, ADM)
show("salarie fictif de l'entite A sans e-mail", s == 201, f"HTTP {s}")
en_base(uc["id"], email=None, acronyme=None)
s, f = j("GET", f"/users/{uc['id']}", token=TOK["rh"])
show("rh : GET /users/{id} porte \"email\": null et \"acronyme\": null",
     s == 200 and "email" in f and f["email"] is None and "acronyme" in f and f["acronyme"] is None, f)
CHAMPS_FORMULAIRE = {"matricule", "acronyme", "nom", "prenom", "entite_id", "service", "code_poste", "email", "statut",
                     "date_arrivee", "date_sortie"}
show("rh : la fiche sans e-mail reste complete pour le formulaire", s == 200 and CHAMPS_FORMULAIRE <= set(f))

# --- Valeurs historiques hors des bornes de saisie : la lecture reste possible (pas de 500) ---
NOM_LONG = "ZZUM" + "N" * 246  # borne de saisie : 200
en_base(uc["id"], nom=NOM_LONG, acronyme="ZZ", email="zzum." + "e" * 200 + "@exemple.test")  # acronyme : 3 lettres
for role in ("informatique", "rh", "lecture"):
    s, liste = j("GET", "/users", token=TOK[role])
    lc = ligne(liste, uc["id"])
    show(f"{role} : GET /users lisible avec des valeurs historiques hors bornes", s == 200 and lc and lc["nom"] == NOM_LONG,
         f"HTTP {s}")
    s, f = j("GET", f"/users/{uc['id']}", token=TOK[role])
    show(f"{role} : GET /users/{{id}} lisible avec des valeurs historiques hors bornes", s == 200 and f["nom"] == NOM_LONG,
         f"HTTP {s}")

# --- Q toujours refuse dans l'adresse (#284) ---
s, _ = j("GET", "/users?q=ZZUM", token=TOK["lecture"])
show("lecture : GET /users?q= toujours refuse (400)", s == 400, f"HTTP {s}")

print(f"\n{fails} echec(s)")
sys.exit(1 if fails else 0)
