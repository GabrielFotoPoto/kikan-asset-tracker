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
(ni vide ni null). L'etat des remises (CSV) et le contrat /v1 ne portent jamais la note. Couvre aussi : 404 hors portee pour
des comptes rh et lecture restreints a une entite, 404 pour le demandeur (portail), aucune note dans la palette ni dans le parcours de
depart, et la lecture de valeurs historiques au-dela des bornes d'ecriture (pas de 500).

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
show("informatique : /assets sans dates techniques (champs absents)",
     bool(lus) and all("cree_le" not in a and "maj_le" not in a for a in lus.values()))

# Une ligne de la liste enregistree sans modification garde l'origine externe et la note.
s, b = call("POST", "/assets", {"type": "Portable", "marque": "ZZNM", "modele": "M1", "numero_serie": "ZZ-NM-EXT",
                                "statut": "stock", "notes": NOTE, "source": "zz-outil", "id_externe": "ZZ-EXT-1"}, ADM)
externe = json.loads(b) if s == 201 else {}
s, liste = jget("/assets", TOK["informatique"])
ligne_externe = du_lot(liste).get(externe.get("id"), {})
s, b = call("PUT", f"/assets/{externe.get('id')}", {k: v for k, v in ligne_externe.items() if k != "id"},
            TOK["informatique"])
s2, relu = jget(f"/assets/{externe.get('id')}", TOK["informatique"])
show("informatique : ligne de liste reenregistree, source, id_externe et notes conserves",
     s == 200 and s2 == 200 and (relu.get("source"), relu.get("id_externe"), relu.get("notes")) == ("zz-outil", "ZZ-EXT-1", NOTE),
     f"HTTP {s}")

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

# --- Comptes rh et lecture restreints a une entite : hors portee, 404 (le materiel et le salarie n'existent pas pour eux) ---
SUFFIXE = secrets.token_hex(3).upper()


def entite(code):
    s, b = call("POST", "/entites", {"code": code, "nom": code}, ADM)
    return json.loads(b)["id"] if s in (200, 201) else None


def compte_restreint(nom, role, eid):
    corps = {"username": nom, "password": TEST_PW, "role": role, "portee_globale": False, "entites": [eid]}
    s, _ = call("POST", "/auth/accounts", corps, ADM)
    if s == 409:
        acc = next(a for a in json.loads(call("GET", "/auth/accounts", token=ADM)[1]) if a["username"] == nom)
        call("PUT", f"/auth/accounts/{acc['id']}", {"actif": True, **corps}, ADM)
    return login(nom, TEST_PW)


EA, EB = entite("ZZNM-A-" + SUFFIXE), entite("ZZNM-B-" + SUFFIXE)
show("entites de test creees", EA is not None and EB is not None)
NOTE_B = "ZZ note fictive zznmsecret : clavier abime"
s, b = call("POST", "/assets", {"type": "Portable", "marque": "ZZNM", "modele": "M1", "numero_serie": "ZZ-NM-B-" + SUFFIXE,
                                "statut": "stock", "notes": NOTE_B, "entite_id": EB}, ADM)
actif_b = json.loads(b) if s == 201 else {}
s, b = call("POST", "/assets", {"type": "Portable", "marque": "ZZNM", "modele": "M1", "numero_serie": "ZZ-NM-A-" + SUFFIXE,
                                "statut": "stock", "notes": NOTE_B, "entite_id": EA}, ADM)
actif_a = json.loads(b) if s == 201 else {}
s, b = call("POST", "/users", {"nom": "NotesBZZ", "prenom": "ZZNm", "matricule": "ZZNMB" + SUFFIXE, "statut": "actif",
                               "email": f"zz.nm.{SUFFIXE.lower()}@exemple.test", "entite_id": EB}, ADM)
uid_b = json.loads(b)["id"] if s in (200, 201) else None
s, _ = call("POST", "/assignments", {"user_id": uid_b, "asset_ids": [actif_b.get("id")]}, ADM)
show("materiel annote remis a un salarie de l'entite B", actif_b and actif_a and uid_b and s in (200, 201), f"HTTP {s}")

for role in ("rh", "lecture"):
    tok = compte_restreint(f"zz_nm_{role}_a", role, EA)
    show(f"{role} restreint a A : connecte", bool(tok))
    s, _ = call("GET", f"/assets/{actif_b.get('id')}", token=tok)
    show(f"{role} restreint a A : /assets/{{id}} hors portee -> 404", s == 404, f"HTTP {s}")
    s, liste = jget("/assets", tok)
    vus = {a["id"] for a in liste or []}
    show(f"{role} restreint a A : /assets sans aucune fiche d'une autre filiale",
         s == 200 and actif_a.get("id") in vus and actif_b.get("id") not in vus
         and all(a["entite_id"] == EA for a in liste), f"HTTP {s}")
    s, _ = call("GET", f"/lifecycle/holdings/{uid_b}", token=tok)
    show(f"{role} restreint a A : /lifecycle/holdings hors portee -> 404", s == 404, f"HTTP {s}")
    s, liste = jget("/assets", tok)
    ids = {a["id"] for a in liste or []}
    show(f"{role} restreint a A : /assets ne liste pas le materiel de B", s == 200 and actif_b.get("id") not in ids, f"HTTP {s}")
    s, fiche = jget(f"/assets/{actif_a.get('id')}", tok)
    show(f"{role} restreint a A : materiel de A lisible sans champ notes", s == 200 and "notes" not in fiche, f"HTTP {s}")

# --- Demandeur (portail salarie) : les lectures internes du parc lui sont refusees (404) ---
s, b = call("POST", f"/users/{uid_b}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)
prov = json.loads(b) if s == 201 else {}
s, b = call("POST", "/auth/login", {"username": prov.get("username"), "password": prov.get("mot_de_passe_provisoire")})
provisoire = json.loads(b).get("access_token") if s == 200 else None
s, b = call("POST", "/auth/change-password", {"old_password": prov.get("mot_de_passe_provisoire"), "new_password": TEST_PW},
            provisoire)
TOK_DEM = json.loads(b).get("access_token") if s == 200 else None
show("demandeur de test connecte", bool(TOK_DEM), f"HTTP {s}")
for chemin in ("/assets", f"/assets/{actif_b.get('id')}", f"/lifecycle/holdings/{uid_b}"):
    s, b = call("GET", chemin, token=TOK_DEM)
    show(f"demandeur : {chemin.split('/')[1]} -> 404 sans la note", s == 404 and NOTE_B.encode() not in b, f"HTTP {s}")

# --- Autres lectures qui affichent un materiel : la palette et le parcours de depart ne portent jamais la note ---
for role in ("informatique", "rh", "lecture"):
    s, b = call("POST", "/palette", {"q": "ZZ-NM-B-" + SUFFIXE, "limit": 10}, TOK[role])
    show(f"{role} : palette trouve le materiel annote, sans la note",
         s == 200 and ("ZZ-NM-B-" + SUFFIXE).encode() in b and NOTE_B.encode() not in b and b'"notes"' not in b, f"HTTP {s}")
    s, b = call("POST", "/palette", {"q": "zznmsecret", "limit": 10}, TOK[role])
    show(f"{role} : la palette ne cherche pas dans les notes",
         s == 200 and ("ZZ-NM-B-" + SUFFIXE).encode() not in b and NOTE_B.encode() not in b)
for role in ("rh", "lecture"):
    s, b = call("GET", f"/parcours/depart/{uid_b}", token=TOK[role])
    show(f"{role} : parcours de depart sans la note", s == 200 and NOTE_B.encode() not in b and b'"notes"' not in b, f"HTTP {s}")

# --- Valeurs historiques au-dela des bornes d'ecriture (ecrites avant la borne ou hors API) : la lecture reste possible ---
from sqlmodel import Session  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Asset  # noqa: E402

NOTE_LONGUE, MARQUE_LONGUE = "ZZ " + "n" * 2497, "ZZNM" + "m" * 120  # bornes d'ecriture : 2000 et 100
with Session(engine) as session:
    historique = session.get(Asset, sans_note["id"])
    historique.notes, historique.marque = NOTE_LONGUE, MARQUE_LONGUE
    session.add(historique)
    session.commit()
s, liste = jget("/assets", TOK["informatique"])
lu = du_lot(liste).get(sans_note["id"], {})
show("informatique : /assets lisible avec une note historique trop longue", s == 200 and lu.get("notes") == NOTE_LONGUE, f"HTTP {s}")
s, fiche = jget(f"/assets/{sans_note['id']}", TOK["informatique"])
show("informatique : /assets/{id} lisible avec une marque historique trop longue",
     s == 200 and fiche.get("marque") == MARQUE_LONGUE, f"HTTP {s}")
for role in ("rh", "lecture"):
    s, liste = jget("/assets", TOK[role])
    lu = du_lot(liste).get(sans_note["id"], {})
    show(f"{role} : /assets lisible avec des valeurs historiques trop longues, sans note",
         s == 200 and lu.get("marque") == MARQUE_LONGUE and "notes" not in lu, f"HTTP {s}")

print(f"\n{fails} echec(s)")
sys.exit(1 if fails else 0)
