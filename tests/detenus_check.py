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

"""Materiel detenu au depart : une ancienne ligne d'affectation (materiel rendu puis remis a un autre salarie) ne designe plus
ce materiel.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/detenus_check.py

Scenario : un materiel M est remis au salarie A, rendu, puis remis au salarie B (meme entite, ou autre entite hors du perimetre
du compte). Au depart de A, ni l'ecran de depart (holdings, recap, parcours), ni /v1 (materiel-detenu, parcours-depart,
declaration), ni le constat de non-restitution, ni la restitution, ni la cloture ne doivent encore voir M chez A ; la remise
de B reste intacte, et l'ancienne remise de A se solde. Cree des entites ZZDT*, des comptes sec_dt_*, des jetons ZZDT*
(source zzdt), du materiel ZZDT et des salaries ZZDT (nettoyage : tests/cleanup_test_data.sql). Donnees fictives seulement.
Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import base64
import io
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")

from PIL import Image, ImageDraw  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.detentions import detenteur_actuel_actif  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import Asset, Assignment, AssignmentAsset, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzdt"
ARRIVEE = (jour_local() - timedelta(days=60)).isoformat()
SORTIE = (jour_local() + timedelta(days=10)).isoformat()
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, bearer=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")


def adm(method, path, payload=None):
    return call(method, path, payload, bearer=ADM)


def signature_b64():
    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)],
                             fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIGN = {"consent": True, "signature_image": signature_b64(), "strokes": 4, "duration_ms": 1800}

print("== Preparation : entites, comptes, jetons, salaries, materiel ==")
ENT = {}
for code in ("ZZDTA", "ZZDTB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)

# Un compte informatique a toujours une portee globale : le compte limite a ZZDTA est un compte RH.
COMPTES = {"sec_dt_info": ("informatique", {}),
           "sec_dt_rh_a": ("rh", {"portee_globale": False, "entites": [ENT["ZZDTA"]]})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
INFO, RH_A = login("sec_dt_info", PW), login("sec_dt_rh_a", PW)
show("comptes de test connectes (informatique, rh limite a ZZDTA)", bool(INFO and RH_A))


def jeton(nom, **kw):
    corps = {"nom": nom, "source": SRC, "droits": ["users_lecture", "assets_lecture", "arrivees_ecriture", "depart_ecriture"],
             "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return r.get("jeton") if s == 201 else None


OUTIL = jeton("ZZDT Outil global")
LIMITE = jeton("ZZDT Outil limite A", portee_globale=False, entites=[ENT["ZZDTA"]])
show("jetons outil crees (global, limite a ZZDTA)", bool(OUTIL and LIMITE))


def arrivee(ext, entite):
    corps = {"id_externe": ext, "nom": "FICTIF", "prenom": "ZZDT " + ext, "date_arrivee": ARRIVEE, "entite_code": entite}
    s, r = call("POST", "/v1/arrivees", corps, bearer=OUTIL)
    return r.get("id") if s == 200 else None


ID = {ext: arrivee(ext, ent) for ext, ent in (("zzdt-a", "ZZDTA"), ("zzdt-b", "ZZDTA"), ("zzdt-a2", "ZZDTA"),
                                              ("zzdt-a3", "ZZDTA"), ("zzdt-c", "ZZDTB"))}
show("salaries fictifs crees (ZZDTA, et zzdt-c en ZZDTB)", all(ID.values()), ID)


def materiel(cle, entite):
    corps = {"type": "ZZDT portable", "marque": "ZZDT", "modele": "M" + cle, "numero_serie": "ZZDT-SN-" + cle,
             "identifiant_interne": "ZZDT-ID-" + cle, "entite_id": ENT[entite]}
    s, r = adm("POST", "/assets", corps)
    return r["id"] if s in (200, 201) else None


def remettre(user_id, asset_ids):
    s, r = adm("POST", "/assignments", {"user_id": user_id, "asset_ids": asset_ids, "sans_charte": True})
    return r["id"] if s == 201 else None


def restituer(user_id, asset_ids=None):
    corps = {"user_id": user_id, **SIGN}
    if asset_ids is not None:
        corps["asset_ids"] = asset_ids
    return adm("POST", "/lifecycle/restituer", corps)[0]


def ids(liste, cle="id"):
    return sorted(x[cle] for x in liste) if isinstance(liste, list) else liste


def remise(aid):
    with Session(engine) as s:
        return s.get(Assignment, aid)


def ligne(aid, asset_id):
    with Session(engine) as s:
        return s.get(AssignmentAsset, (aid, asset_id))


def statut_actif(asset_id):
    with Session(engine) as s:
        a = s.get(Asset, asset_id)
        return getattr(a.statut, "value", a.statut)


def statut_salarie(user_id):
    with Session(engine) as s:
        u = s.get(User, user_id)
        return getattr(u.statut, "value", u.statut)


def detenteur(asset_id):
    with Session(engine) as s:
        return detenteur_actuel_actif(s, asset_id)


M, N, P, Q, S = (materiel("M", "ZZDTA"), materiel("N", "ZZDTA"), materiel("P", "ZZDTB"), materiel("Q", "ZZDTA"),
                 materiel("S", "ZZDTA"))
show("materiel fictif cree", all([M, N, P, Q, S]), (M, N, P, Q, S))

print("== Meme entite : M remis a A avec N, rendu, puis remis a B ; A part ==")
A, BB = ID["zzdt-a"], ID["zzdt-b"]
R1 = remettre(A, [M, N])
show("remise R1 (M et N) a A", bool(R1))
show("restitution partielle de M par A (201)", restituer(A, [M]) == 201)
R2 = remettre(BB, [M])
show("M remis a B (remise R2)", bool(R2) and detenteur(M) == BB, (R2, detenteur(M)))
s, r = call("POST", "/v1/users/zzdt-a/depart", {"date_sortie": SORTIE}, bearer=OUTIL)
show("/v1 depart de A : un seul materiel detenu (N), pas M", s == 200 and r.get("nb_materiels_detenus") == 1, (s, r))

s, r = call("GET", f"/lifecycle/holdings/{A}", bearer=INFO)
show("holdings de A : N seulement", s == 200 and ids(r) == [N], (s, ids(r)))
s, r = call("GET", f"/lifecycle/recap/{A}", bearer=INFO)
show("recap de restitution de A : N seulement", s == 200 and ids(r["materiel"]) == [N], (s, r))
s, r = call("GET", f"/parcours/depart/{A}", bearer=INFO)
show("parcours de depart de A : N seulement a recuperer", s == 200 and ids(r["materiel_a_recuperer"]) == [N], s)
s, r = call("GET", "/v1/users/zzdt-a/materiel-detenu", bearer=OUTIL)
show("/v1 materiel-detenu de A : N seulement", s == 200 and ids(r) == [N], (s, r))
s, r = call("GET", "/v1/users/zzdt-a/parcours-depart", bearer=OUTIL)
show("/v1 parcours-depart de A : 1 materiel detenu", s == 200 and r.get("nb_materiels_detenus") == 1, (s, r))

s, r = call("POST", "/lifecycle/non-restitue", {"user_id": A, "asset_ids": [M], "motif": "perte"}, bearer=INFO)
lb = ligne(R2, M)
show("constat de non-restitution de M chez A refuse (409), M reste affecte a B, ligne de B intacte",
     s == 409 and statut_actif(M) == "affecte" and detenteur(M) == BB and lb.non_restitue_le is None
     and remise(R2).statut == "en_cours", (s, statut_actif(M), detenteur(M)))
s, r = call("POST", f"/lifecycle/depart/{A}/cloturer", bearer=INFO)
show("cloture de A refusee tant que N est detenu (409)", s == 409, s)
s, r = call("POST", "/lifecycle/non-restitue", {"user_id": A, "asset_ids": [N], "motif": "perte"}, bearer=INFO)
show("constat de N : A passe sorti", s == 200 and r.get("statut_salarie") == "sorti", (s, r))
show("R1 soldee (M rendu puis remis a B ne la retient plus)", remise(R1).statut == "restitue", remise(R1).statut)
s, r = call("GET", f"/lifecycle/holdings/{BB}", bearer=INFO)
show("B detient toujours M", s == 200 and ids(r) == [M] and statut_actif(M) == "affecte", (s, ids(r)))

print("== Autre entite hors perimetre : P rendu par A2, remis a C (ZZDTB) ==")
A2, C = ID["zzdt-a2"], ID["zzdt-c"]
R3 = remettre(A2, [P])
show("P remis a A2, puis rendu (R3 restituee)", bool(R3) and restituer(A2) == 201 and remise(R3).statut == "restitue")
R4 = remettre(C, [P])
show("P remis a C en ZZDTB (remise R4)", bool(R4) and detenteur(P) == C, (R4, detenteur(P)))
s, r = call("POST", "/v1/users/zzdt-a2/depart", {"date_sortie": SORTIE}, bearer=LIMITE)
show("/v1 depart de A2 (jeton limite a ZZDTA) : aucun materiel detenu", s == 200 and r.get("nb_materiels_detenus") == 0,
     (s, r))
s, r = call("GET", f"/lifecycle/holdings/{A2}", bearer=RH_A)
show("holdings de A2 (compte rh limite a ZZDTA) : vide, P de ZZDTB jamais montre", s == 200 and r == [], (s, r))
s, r = call("GET", f"/parcours/depart/{A2}", bearer=RH_A)
show("parcours de depart de A2 : rien a recuperer", s == 200 and r["materiel_a_recuperer"] == [], s)
s, r = call("GET", "/v1/users/zzdt-a2/materiel-detenu", bearer=LIMITE)
show("/v1 materiel-detenu de A2 (jeton limite) : vide", s == 200 and r == [], (s, r))
s, r = call("POST", "/lifecycle/non-restitue", {"user_id": A2, "asset_ids": [P], "motif": "vol"}, bearer=INFO)
show("constat de non-restitution de P chez A2 refuse (409), remise de C intacte",
     s == 409 and statut_actif(P) == "affecte" and detenteur(P) == C and ligne(R4, P).non_restitue_le is None,
     (s, statut_actif(P), detenteur(P)))
s, r = call("POST", f"/lifecycle/depart/{A2}/cloturer", bearer=RH_A)
show("cloture du depart de A2 par le rh limite a ZZDTA acceptee (plus rien de detenu)", s == 200 and statut_salarie(A2) == "sorti", (s, r))
show("C detient toujours P", detenteur(P) == C and remise(R4).statut == "en_cours")

print("== Restitution : Q rendu par A3 puis remis a B ; A3 rend le reste ==")
A3 = ID["zzdt-a3"]
R5 = remettre(A3, [Q, S])
show("remise R5 (Q et S) a A3, Q rendu seul", bool(R5) and restituer(A3, [Q]) == 201)
R6 = remettre(BB, [Q])
show("Q remis a B (remise R6)", bool(R6) and detenteur(Q) == BB)
s, r = call("GET", f"/lifecycle/recap/{A3}", bearer=INFO)
show("recap de A3 : S seulement", s == 200 and ids(r["materiel"]) == [S], (s, r))
show("restitution de tout ce que A3 detient (201)", restituer(A3) == 201)
show("Q reste affecte a B (la restitution de A3 ne l'a pas rendu), S rendu",
     statut_actif(Q) == "affecte" and detenteur(Q) == BB and ligne(R6, Q).date_retour is None and statut_actif(S) == "rendu",
     (statut_actif(Q), detenteur(Q), statut_actif(S)))
show("R5 soldee par la restitution (date de restitution renseignee)",
     remise(R5).statut == "restitue" and remise(R5).date_restitution is not None, remise(R5).statut)

print("\nBILAN : %s" % ("tout est vert" if not fails else "%d echec(s)" % fails))
sys.exit(1 if fails else 0)
