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

"""Notes libres d'un materiel (RGPD, minimisation) : seul le role informatique les recoit, sur toutes les lectures internes
(liste /assets, fiche /assets/{id}, materiel detenu /lifecycle/holdings/{id}). Pour rh et lecture, le champ est ABSENT
(ni vide ni null). L'etat des remises (CSV) et le contrat /v1 ne portent jamais la note.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/notes_materiel_check.py

Cree des donnees ZZ (comptes zz_nm_*, materiel ZZ-NM-*, salarie ZZ ; nettoyage : tests/cleanup_test_data.sql).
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
NOTE = "ZZ note fictive : ecran raye, a surveiller"
CHAMPS_ECRITS = ("type", "marque", "modele", "numero_serie", "statut")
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


def jget(path, token):
    s, b = call("GET", path, token=token)
    return s, (json.loads(b) if s == 200 else None)


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return json.loads(b)["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible : definir TEST_ADMIN_USER / TEST_ADMIN_PASSWORD")


def compte(nom, role):
    s, b = call("POST", "/auth/accounts", {"username": nom, "password": TEST_PW, "role": role}, ADM)
    if s == 409:
        acc = next(a for a in json.loads(call("GET", "/auth/accounts", token=ADM)[1]) if a["username"] == nom)
        call("PUT", f"/auth/accounts/{acc['id']}", {"actif": True, "role": role, "password": TEST_PW}, ADM)
        acc_id = acc["id"]
    else:
        acc_id = json.loads(b)["id"]
    if role != "informatique":
        call("PUT", f"/auth/accounts/{acc_id}", {"portee_globale": True}, ADM)
    return login(nom, TEST_PW)


TOK = {"informatique": compte("zz_nm_it", "informatique"), "rh": compte("zz_nm_rh", "rh"),
       "lecture": compte("zz_nm_lecture", "lecture")}
show("comptes de test connectes (informatique, rh, lecture)", all(TOK.values()))

s, b = call("POST", "/assets", {"type": "Portable", "marque": "ZZNM", "modele": "M1", "numero_serie": "ZZ-NM-1",
                                "statut": "stock", "notes": NOTE}, ADM)
show("creation d'un materiel avec note (informatique)", s == 201, f"HTTP {s}")
avec_note = json.loads(b)
s, b = call("POST", "/assets", {"type": "Portable", "marque": "ZZNM", "modele": "M1", "numero_serie": "ZZ-NM-2",
                                "statut": "stock"}, ADM)
sans_note = json.loads(b)
show("la reponse de creation (informatique) porte la note", avec_note.get("notes") == NOTE)

s, b = call("POST", "/users", {"nom": "NotesZZ", "prenom": "ZZNm", "matricule": "ZZNM01", "statut": "actif"}, ADM)
uid = json.loads(b)["id"] if s in (200, 201) else None
show("creation d'un salarie fictif", uid is not None, f"HTTP {s}")
s, _ = call("POST", "/assignments", {"user_id": uid, "asset_ids": [avec_note["id"]]}, ADM)
show("remise du materiel annote au salarie", s in (200, 201), f"HTTP {s}")


def du_lot(liste):
    return {a["id"]: a for a in liste or [] if (a.get("numero_serie") or "").startswith("ZZ-NM-")}


# --- Informatique : la note est recue partout ---
s, liste = jget("/assets", TOK["informatique"])
lus = du_lot(liste)
show("informatique : /assets contient la note", s == 200 and lus.get(avec_note["id"], {}).get("notes") == NOTE)
show("informatique : /assets renvoie notes=null pour un materiel sans note",
     "notes" in lus.get(sans_note["id"], {}) and lus[sans_note["id"]]["notes"] is None)
s, fiche = jget(f"/assets/{avec_note['id']}", TOK["informatique"])
show("informatique : /assets/{id} contient la note", s == 200 and fiche.get("notes") == NOTE)
s, det = jget(f"/lifecycle/holdings/{uid}", TOK["informatique"])
show("informatique : /lifecycle/holdings contient la note", s == 200 and any(a.get("notes") == NOTE for a in det or []))

# --- rh et lecture : le champ est absent (ni vide ni null), le reste de la fiche est la ---
for role in ("rh", "lecture"):
    tok = TOK[role]
    s, liste = jget("/assets", tok)
    lus = du_lot(liste)
    show(f"{role} : /assets lisible", s == 200 and avec_note["id"] in lus and sans_note["id"] in lus, f"HTTP {s}")
    show(f"{role} : /assets sans champ notes", bool(lus) and all("notes" not in a for a in lus.values()))
    show(f"{role} : /assets garde les autres champs", lus.get(avec_note["id"], {}).get("numero_serie") == "ZZ-NM-1"
         and lus[avec_note["id"]].get("statut") == "affecte")
    show(f"{role} : materiel annote et non annote de meme forme",
         set(lus.get(avec_note["id"], {})) == set(lus.get(sans_note["id"], {"?": 1})))
    s, b = call("GET", f"/assets/{avec_note['id']}", token=tok)
    fiche = json.loads(b) if s == 200 else {}
    show(f"{role} : /assets/{{id}} lisible sans champ notes", s == 200 and "notes" not in fiche and fiche.get("id") == avec_note["id"])
    show(f"{role} : le texte de la note n'apparait pas dans la fiche", NOTE.encode() not in b)
    s, det = jget(f"/lifecycle/holdings/{uid}", tok)
    show(f"{role} : /lifecycle/holdings lisible sans champ notes",
         s == 200 and len(det) == 1 and "notes" not in det[0] and det[0]["id"] == avec_note["id"], f"HTTP {s}")
    s, b = call("GET", "/reports/holdings?format=csv", token=tok)
    show(f"{role} : etat des remises (CSV) lisible sans la note", s == 200 and NOTE.encode() not in b, f"HTTP {s}")
    s, _ = call("PUT", f"/assets/{sans_note['id']}", {**{k: sans_note[k] for k in CHAMPS_ECRITS}, "notes": "x"}, tok)
    show(f"{role} : ecriture du materiel toujours refusee (403)", s == 403, f"HTTP {s}")

# Les regles existantes restent : un materiel inconnu est introuvable, quel que soit le role.
for role in ("informatique", "rh", "lecture"):
    s, _ = call("GET", "/assets/2000000000", token=TOK[role])
    show(f"{role} : materiel inconnu -> 404", s == 404, f"HTTP {s}")

# L'informatique modifie toujours la note, et la relit ; la lecture ne la voit pas.
s, b = call("PUT", f"/assets/{sans_note['id']}", {**{k: sans_note[k] for k in CHAMPS_ECRITS}, "notes": "ZZ seconde note"},
            TOK["informatique"])
show("informatique : modification de la note", s == 200 and json.loads(b).get("notes") == "ZZ seconde note", f"HTTP {s}")
s, fiche = jget(f"/assets/{sans_note['id']}", TOK["lecture"])
show("lecture : la note modifiee reste masquee", s == 200 and "notes" not in fiche)

print(f"\n{fails} echec(s)")
sys.exit(1 if fails else 0)
