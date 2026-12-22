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

"""Role lecture minimise, PR 1 : GET /users et GET /users/{id} sans service, poste ni dates d'arrivee et de sortie.

Champs exacts recus par role :
- informatique : fiche complete (liste et fiche) ;
- rh : liste = id, matricule, nom, prenom, entite_id, service, code_poste, statut, date_arrivee, date_sortie ; fiche complete ;
- lecture : liste ET fiche = id, matricule, nom, prenom, entite_id, statut, rien d'autre (champs ABSENTS, pas vides).
Aussi : la valeur du service, du poste et des dates n'apparait nulle part dans le corps de la reponse de lecture, avec ou
sans filtre (?statut=en_depart sert au tableau de bord et a la page Sorties) ; lecture a portee globale idem ; 404 hors
perimetre et inexistant ; 403 en ecriture ; valeurs historiques hors bornes lisibles sans 500.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/lecture_minimisation_check.py

Cree des donnees ZZ (entites ZZLM*, salaries ZZLM*, comptes zz_lm_* ; nettoyage : tests/cleanup_test_data.sql).
Mot de passe des comptes de test tire au hasard a chaque execution. Code de sortie 1 si un test echoue. ASCII.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from datetime import date, datetime

from sqlmodel import Session, select

from app.db import engine
from app.models import Besoin, Poste, User

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TEST_PW = "Zz-" + secrets.token_urlsafe(18) + "-9a"
LECTURE = {"id", "matricule", "nom", "prenom", "entite_id", "statut"}
RETIRES_LECTURE = {"service", "code_poste", "date_arrivee", "date_sortie"}
LISTE_RH = LECTURE | RETIRES_LECTURE
TECHNIQUES = {"email", "acronyme", "compteur_documents", "cree_le", "maj_le"}
COMPLETE = LISTE_RH | TECHNIQUES
CHAMP_ACTIVITE = "derniere_activite"
ACTIVITE = "2026-03-19"
SERVICE, POSTE = "ZZLM Tresorerie", "ZZLM-POSTE-CAISSE"
ARRIVEE, SORTIE = "2025-02-03", "2026-12-15"
# Marqueurs qui ne doivent jamais partir vers lecture (valeur du service, du poste, des dates, et noms de champs).
FUITES = [SERVICE, POSTE, ARRIVEE, SORTIE, ACTIVITE, '"service"', '"code_poste"', '"date_arrivee"', '"date_sortie"',
          f'"{CHAMP_ACTIVITE}"']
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


def en_base(uid, **valeurs):
    """Ecrit directement en base, hors API : statut de depart, poste, ou valeurs historiques que la saisie refuse."""
    with Session(engine) as session:
        u = session.get(User, uid)
        for k, v in valeurs.items():
            setattr(u, k, v)
        session.add(u)
        session.commit()


def ligne(liste, uid):
    return next((u for u in liste or [] if u.get("id") == uid), None)


def sans_fuite(corps):
    texte = corps.decode("utf-8", "replace")
    return [f for f in FUITES if f in texte]


EA, EB = entite("ZZLMA"), entite("ZZLMB")
TOK = {
    "informatique": compte("zz_lm_it", "informatique"),
    "rh": compte("zz_lm_rh", "rh", portee_globale=False, entites=[EA]),
    "lecture": compte("zz_lm_lecture", "lecture", portee_globale=False, entites=[EA]),
    "lecture_globale": compte("zz_lm_lecture_g", "lecture", portee_globale=True),
}
show("comptes de test connectes (informatique, rh et lecture limites a A, lecture globale)", all(TOK.values()))

s, ua = j("POST", "/users", {"matricule": "ZZLM-A", "nom": "ZZLMMartin", "prenom": "ZZLMElise", "entite_id": EA,
                              "email": "zzlm.fictif@exemple.test", "service": SERVICE, "acronyme": "ZZL",
                              "statut": "actif", "date_arrivee": ARRIVEE}, ADM)
show("salarie fictif de l'entite A (service, date d'arrivee)", s == 201, f"HTTP {s}")
s, p = j("POST", "/parametres/postes", {"libelle": "ZZLM Caissier", "code": POSTE}, ADM)
if s not in (200, 201):
    p = next((x for x in j("GET", "/parametres/postes", token=ADM)[1] if x["code"] == POSTE), None)
show("poste fictif du referentiel", p is not None and p["code"] == POSTE, f"HTTP {s}")
# Depart en cours (tableau de bord, page Sorties) et poste : ecrits en base pour ne pas dependre des rappels de depart.
en_base(ua["id"], statut="en_depart", date_sortie=date.fromisoformat(SORTIE), code_poste=POSTE)
s, ub = j("POST", "/users", {"matricule": "ZZLM-B", "nom": "ZZLMAutre", "prenom": "ZZLMCam", "entite_id": EB,
                              "service": SERVICE, "statut": "actif"}, ADM)
show("salarie fictif de l'entite B", s == 201, f"HTTP {s}")
with Session(engine) as session:
    session.add(Besoin(user_id=ua["id"], type="ZZLM Ecran", cree_le=datetime.fromisoformat(ACTIVITE + "T12:00:00")))
    session.commit()

# --- informatique : liste detaillee avec activite, fiche complete sans activite ---
s, liste = j("GET", "/users", token=TOK["informatique"])
la = ligne(liste, ua["id"])
show("informatique : GET /users exactement les champs de la liste detaillee et la date d'activite",
     s == 200 and la is not None and set(la) == LISTE_RH | {CHAMP_ACTIVITE}, la)
show("informatique : service, poste et dates presents", la and la["service"] == SERVICE and la["code_poste"] == POSTE
     and la["date_arrivee"] == ARRIVEE and la["date_sortie"] == SORTIE, la)
lb = ligne(liste, ub["id"])
show("informatique : une date pour A et null explicite pour B dans la liste",
     la and la.get(CHAMP_ACTIVITE) == ACTIVITE and lb is not None
     and CHAMP_ACTIVITE in lb and lb[CHAMP_ACTIVITE] is None)
s, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("informatique : GET /users/{id} complete, sans activite",
     s == 200 and COMPLETE <= set(f) and f["date_sortie"] == SORTIE and CHAMP_ACTIVITE not in f, f)

# --- rh : liste detaillee avec activite, fiche complete sans activite ---
s, liste = j("GET", "/users", token=TOK["rh"])
la = ligne(liste, ua["id"])
show("rh : GET /users exactement les champs de la liste detaillee et la date d'activite",
     s == 200 and la is not None and set(la) == LISTE_RH | {CHAMP_ACTIVITE} and la[CHAMP_ACTIVITE] == ACTIVITE, la)
show("rh : service, poste et dates presents", la and la["service"] == SERVICE and la["code_poste"] == POSTE
     and la["date_arrivee"] == ARRIVEE and la["date_sortie"] == SORTIE, la)
s, f = j("GET", f"/users/{ua['id']}", token=TOK["rh"])
show("rh : GET /users/{id} complete (formulaire de modification)", s == 200 and COMPLETE <= set(f)
     and f["service"] == SERVICE and f["date_sortie"] == SORTIE and CHAMP_ACTIVITE not in f, f)
s, liste = j("GET", "/users?statut=en_depart", token=TOK["rh"])
la = ligne(liste, ua["id"])
show("rh : GET /users?statut=en_depart garde la date de sortie (Sorties, tableau de bord)",
     s == 200 and la is not None and la.get("date_sortie") == SORTIE and la.get(CHAMP_ACTIVITE) == ACTIVITE, la)

# --- lecture (perimetre A, puis globale) : ni service, ni poste, ni dates ---
for role in ("lecture", "lecture_globale"):
    tok = TOK[role]
    for chemin in ("/users", "/users?statut=en_depart", f"/users?entite_id={EA}", f"/users?entite_id={EA}&statut=en_depart"):
        s, corps = call("GET", chemin, token=tok)
        liste = json.loads(corps or b"null") if s == 200 else None
        la = ligne(liste, ua["id"])
        show(f"{role} : GET {chemin} exactement {sorted(LECTURE)}", s == 200 and la is not None and set(la) == LECTURE, la)
        show(f"{role} : GET {chemin} aucun salarie ne porte service, poste ni dates",
             liste is not None and all(not (RETIRES_LECTURE & set(u)) for u in liste))
        show(f"{role} : GET {chemin} ni valeur ni cle de service, poste ou date dans le corps", not sans_fuite(corps),
             sans_fuite(corps))
    s, corps = call("GET", f"/users/{ua['id']}", token=tok)
    f = json.loads(corps or b"null") if s == 200 else None
    show(f"{role} : GET /users/{{id}} exactement {sorted(LECTURE)}", s == 200 and f is not None and set(f) == LECTURE, f)
    show(f"{role} : GET /users/{{id}} ni valeur ni cle de service, poste ou date", not sans_fuite(corps), sans_fuite(corps))
    show(f"{role} : ce qui reste est juste", f is not None and f["matricule"] == "ZZLM-A" and f["nom"] == "ZZLMMartin"
         and f["prenom"] == "ZZLMElise" and f["entite_id"] == EA and f["statut"] == "en_depart", f)
    s, _ = j("GET", "/users/2000000000", token=tok)
    show(f"{role} : GET /users/{{id}} inexistant -> 404", s == 404, f"HTTP {s}")

# Hors perimetre : 404 identique a inexistant, absent de la liste
s, liste = j("GET", "/users", token=TOK["lecture"])
show("lecture limitee a A : salarie de B absent de la liste", s == 200 and ligne(liste, ub["id"]) is None)
s, corps = call("GET", f"/users/{ub['id']}", token=TOK["lecture"])
s2, corps2 = call("GET", "/users/2000000000", token=TOK["lecture"])
show("lecture limitee a A : GET /users/{id} hors perimetre -> 404, meme corps qu'inexistant", s == 404 and s2 == 404
     and corps == corps2, f"HTTP {s} {corps[:80]!r} / {corps2[:80]!r}")
s, liste = j("GET", "/users", token=TOK["lecture_globale"])
lb = ligne(liste, ub["id"])
show("lecture globale : salarie de B visible, sans service", s == 200 and lb is not None and set(lb) == LECTURE, lb)

# Ecritures toujours refusees a lecture (403), lecture inchangee ensuite
s, _ = j("PUT", f"/users/{ua['id']}", {"service": "ZZLM Autre"}, TOK["lecture"])
show("lecture : PUT /users/{id} -> 403", s == 403, f"HTTP {s}")
s, _ = j("POST", "/users", {"nom": "ZZLMx", "prenom": "ZZLMx", "entite_id": EA}, TOK["lecture"])
show("lecture : POST /users -> 403", s == 403, f"HTTP {s}")
s, f = j("GET", f"/users/{ua['id']}", token=TOK["informatique"])
show("lecture : les refus n'ont rien modifie", f.get("service") == SERVICE and f.get("date_sortie") == SORTIE, f)

# ?q= toujours refuse (#284), y compris pour lecture
s, _ = j("GET", "/users?q=ZZLM", token=TOK["lecture"])
show("lecture : GET /users?q= toujours refuse (400)", s == 400, f"HTTP {s}")

# Valeurs historiques hors bornes de saisie : la lecture reste possible (read-model par model_construct, pas de 500).
# Poste : la colonne users.code_poste est un VARCHAR(30) avec cle etrangere vers postes.code ; un code de plus de 100
# caracteres ne peut donc pas exister en base. Le cas extreme possible est un code de 30 caracteres (la limite de la base),
# hors des regles de saisie actuelles, cree directement en base.
POSTE_LONG = "ZZLM-" + "Q" * 25
with Session(engine) as session:
    if session.exec(select(Poste).where(Poste.code == POSTE_LONG)).first() is None:
        session.add(Poste(code=POSTE_LONG, libelle="ZZLM poste historique", actif=False))
        session.commit()
en_base(ua["id"], nom="ZZLM" + "N" * 246, service="ZZLM" + "S" * 300, acronyme="ZZ", email="zzlm." + "e" * 210 + "@exemple.test",
        code_poste=POSTE_LONG)
for role in ("informatique", "rh", "lecture", "lecture_globale"):
    s, liste = j("GET", "/users", token=TOK[role])
    la = ligne(liste, ua["id"])
    show(f"{role} : GET /users lisible avec des valeurs historiques hors bornes", s == 200 and la is not None, f"HTTP {s}")
    s, f = j("GET", f"/users/{ua['id']}", token=TOK[role])
    show(f"{role} : GET /users/{{id}} lisible avec des valeurs historiques hors bornes", s == 200 and f is not None, f"HTTP {s}")
    if role.startswith("lecture"):
        show(f"{role} : valeur historique du service jamais renvoyee", la is not None and "service" not in la
             and f is not None and "service" not in f)
        s, corps = call("GET", f"/users/{ua['id']}", token=TOK[role])
        show(f"{role} : poste historique de 30 caracteres jamais renvoye", s == 200 and POSTE_LONG.encode() not in corps
             and b'"code_poste"' not in corps, f"HTTP {s}")
    else:
        show(f"{role} : valeur historique du service renvoyee telle quelle", la is not None and la.get("service", "").startswith("ZZLMSSS"))
        show(f"{role} : poste historique de 30 caracteres renvoye tel quel", la is not None and la.get("code_poste") == POSTE_LONG
             and f is not None and f.get("code_poste") == POSTE_LONG, la and la.get("code_poste"))

print(f"\n{fails} echec(s)")
sys.exit(1 if fails else 0)
