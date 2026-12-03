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

"""Perimetre et statut du salarie sur la remise, la signature, l'echange, le depart et la recherche du detenteur ;
perimetre sur la creation, la modification et la suppression d'un materiel.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/perimetre_salarie_check.py

Les routes /assignments et les ecritures /assets sont reservees a l'informatique, dont la portee est toujours globale : le cloisonnement par entite y est
une defense en profondeur, verifiee ici en appelant les routes dans le processus avec une portee limitee. Les statuts sont
verifies par HTTP. Cree des donnees ZZPS (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. ASCII.
"""
import base64
import inspect
import io
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")
from fastapi import HTTPException  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from sqlmodel import Session, select  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import Account, AssetBase  # noqa: E402
from app.routers.assignments import (  # noqa: E402
    AncienIn, AssignmentCreate, EchangeRequest, SignRequest, create_assignment, detenteur, echange, sign_assignment,
)
from app.routers.assets import create_asset, delete_asset, update_asset  # noqa: E402
from app.scope import Scope  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
INCONNU = 2_000_000_000
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:160] if detail else ""))


def call(method, path, body=None):
    h = {"Content-Type": "application/json", "Authorization": "Bearer " + ADM}
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def login(user, pw):
    req = urllib.request.Request(B + "/auth/login", data=json.dumps({"username": user, "password": pw}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())["access_token"]
    except urllib.error.HTTPError:
        return None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")


def sig_image():
    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290)], fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIG = sig_image()


def appel_direct(route, **kwargs):
    """Appelle une route dans le processus (portee choisie par le test) ; renvoie (code, detail) ou (200, id cree ou reponse)."""
    with Session(engine) as s:
        if "account" in inspect.signature(route).parameters:
            kwargs["account"] = s.exec(select(Account).where(Account.username == ADMIN.lower())).first()
        try:
            r = route(session=s, **kwargs)
            return 200, getattr(r, "id", r)
        except HTTPException as exc:
            s.rollback()
            return exc.status_code, exc.detail
        except Exception as exc:  # avant correctif, une route sans controle peut aller jusqu'a un autre echec
            s.rollback()
            return "exception", repr(exc)


def entite(code):
    s, r = call("POST", "/entites", {"code": code, "nom": code})
    if s == 409:
        r = next(e for e in call("GET", "/entites")[1] if e["code"] == code)
    return r["id"]


def salarie(cle, eid, statut="actif"):
    return call("POST", "/users", {"matricule": "ZZPS-" + cle, "nom": "ZZPS" + cle, "prenom": "Zz" + cle, "entite_id": eid,
                                   "statut": statut})[1]


def materiel(cle, eid):
    return call("POST", "/assets", {"type": "ZZPS portable", "marque": "ZZPS", "modele": "M" + cle, "numero_serie": "ZZPS-SN-" + cle,
                                    "identifiant_interne": "ZZPS-ID-" + cle, "entite_id": eid})[1]


def remise(user, asset):
    return call("POST", "/assignments", {"user_id": user["id"], "asset_ids": [asset["id"]], "sans_charte": True})


def statut_salarie(user):
    return call("GET", "/users/%d" % user["id"])[1]["statut"]


def statut_materiel(asset):
    return call("GET", "/assets/%d" % asset["id"])[1]["statut"]


print("== Preparation ==")
EA, EB = entite("ZZPS-A"), entite("ZZPS-B")
PORTEE_A, PORTEE_B = Scope(False, frozenset({EA})), Scope(False, frozenset({EB}))
call("POST", "/parametres/types", {"nom": "ZZPS portable"})
UA, UB, UP, US = salarie("A", EA), salarie("B", EB), salarie("P", EA, "prevu"), salarie("S", EA)
show("salaries crees", all("id" in u for u in (UA, UB, UP, US)), (UA, UB, UP, US))
M = {k: materiel(k, eid) for k, eid in [("A1", EA), ("A2", EA), ("A3", EA), ("P1", EA), ("S1", EA), ("X1", EA),
                                        ("B1", EB), ("B2", EB), ("B3", EB), ("B4", EB), ("Y1", EB)]}
show("materiel cree", all("id" in a for a in M.values()), M)

print("== Defaut 1 : depart d'un salarie deja sorti ==")
sortie = str(jour_local() + timedelta(days=10))
s, r = call("POST", "/lifecycle/depart/%d" % US["id"], {"date_sortie": sortie})
show("depart d'un salarie actif accepte (cas nominal)", s == 200 and r["statut"] == "en_depart", (s, r))
s, r = call("POST", "/lifecycle/depart/%d" % US["id"], {"date_sortie": sortie})
show("depart redeclare pendant le depart accepte (correction de date)", s == 200, (s, r))
s, r = call("POST", "/lifecycle/depart/%d/cloturer" % US["id"])
show("cloture sans materiel : salarie sorti", s == 200 and statut_salarie(US) == "sorti", (s, r))
s, r = call("POST", "/lifecycle/depart/%d" % US["id"], {"date_sortie": sortie})
show("depart d'un salarie deja sorti refuse (409)", s == 409, (s, r))
show("le salarie reste sorti", statut_salarie(US) == "sorti")

print("== Defaut 2 : remise de materiel ==")
s, r = remise(US, M["S1"])
show("remise a un salarie sorti refusee (409)", s == 409, (s, r))
show("materiel inchange apres refus", statut_materiel(M["S1"]) == "stock")
s, r = remise(UP, M["P1"])
show("remise a un salarie prevu acceptee (arrivee)", s == 201, (s, r))
s, ASG_A = remise(UA, M["A1"])
show("remise a un salarie actif acceptee (cas nominal)", s == 201, (s, ASG_A))
inconnu = appel_direct(create_assignment, data=AssignmentCreate(user_id=INCONNU, asset_ids=[M["B1"]["id"]], sans_charte=True),
                       scope=PORTEE_A)
hors = appel_direct(create_assignment, data=AssignmentCreate(user_id=UB["id"], asset_ids=[M["B1"]["id"]], sans_charte=True),
                    scope=PORTEE_A)
show("remise hors perimetre : 404 identique au salarie inexistant", hors[0] == 404 and hors == inconnu, (hors, inconnu))
show("materiel inchange apres refus hors perimetre", statut_materiel(M["B1"]) == "stock")
dans = appel_direct(create_assignment, data=AssignmentCreate(user_id=UB["id"], asset_ids=[M["B2"]["id"]], sans_charte=True),
                    scope=PORTEE_B)
show("remise dans le perimetre d'un compte limite acceptee", dans[0] == 200 and isinstance(dans[1], int), dans)

print("== Defaut 3 : signature de la remise ==")
s, ASG_B = remise(UB, M["B3"])
signer = SignRequest(consent=True, signature_image=SIG)
inconnu = appel_direct(sign_assignment, assignment_id=INCONNU, data=signer, request=None, scope=PORTEE_A)
hors = appel_direct(sign_assignment, assignment_id=ASG_B["id"], data=signer, request=None, scope=PORTEE_A)
show("signature hors perimetre : 404 identique a l'affectation inexistante", hors[0] == 404 and hors == inconnu, (hors, inconnu))
s, r = call("GET", "/assignments/%d/recap" % ASG_B["id"])
show("remise hors perimetre toujours non signee", s == 200 and r["deja_signe"] is False, r)
s, r = call("POST", "/assignments/%d/sign" % ASG_A["id"], {"consent": True, "signature_image": SIG})
show("signature dans le perimetre acceptee (cas nominal)", s == 201, (s, r))

print("== Defaut 4 : echange de materiel ==")
call("POST", "/assignments/%d/sign" % ASG_B["id"], {"consent": True, "signature_image": SIG})
demande = EchangeRequest(user_id=UB["id"], nouveaux_ids=[M["B4"]["id"]], anciens=[AncienIn(asset_id=M["B3"]["id"])],
                         consent=True, signature_image=SIG)
inconnu = appel_direct(echange, data=demande.model_copy(update={"user_id": INCONNU}), request=None, scope=PORTEE_A)
hors = appel_direct(echange, data=demande, request=None, scope=PORTEE_A)
show("echange hors perimetre : 404 identique au salarie inexistant", hors[0] == 404 and hors == inconnu, (hors, inconnu))
show("materiel inchange apres refus hors perimetre", statut_materiel(M["B4"]) == "stock" and statut_materiel(M["B3"]) == "affecte")
s, r = call("POST", "/assignments/echange", {"user_id": UA["id"], "nouveaux_ids": [M["A2"]["id"]],
                                            "anciens": [{"asset_id": M["A1"]["id"], "destination": "stock"}],
                                            "consent": True, "signature_image": SIG})
show("echange dans le perimetre accepte (cas nominal)", s == 201, (s, r))

print("== Defaut 5 : detenteur d'un materiel ==")
s, r = call("GET", "/assignments/detenteur/%d" % M["A2"]["id"])
show("detenteur d'un materiel affecte (cas nominal)", s == 200 and r["user_id"] == UA["id"], (s, r))
s, r = remise(UB, M["X1"])
show("materiel de A remis a un salarie de B", s == 201, (s, r))
s, r = remise(UA, M["Y1"])
show("materiel de B remis a un salarie de A", s == 201, (s, r))
inconnu = appel_direct(detenteur, asset_id=INCONNU, scope=PORTEE_A)
show("materiel inexistant : 404", inconnu[0] == 404, inconnu)
hors = appel_direct(detenteur, asset_id=M["B3"]["id"], scope=PORTEE_A)
show("materiel et detenteur hors perimetre : 404 identique au materiel inexistant", hors[0] == 404 and hors == inconnu, (hors, inconnu))
hors = appel_direct(detenteur, asset_id=M["X1"]["id"], scope=PORTEE_A)
show("detenteur hors perimetre : 404 identique au materiel inexistant", hors[0] == 404 and hors == inconnu, (hors, inconnu))
hors = appel_direct(detenteur, asset_id=M["Y1"]["id"], scope=PORTEE_A)
show("materiel hors perimetre : 404 identique au materiel inexistant", hors[0] == 404 and hors == inconnu, (hors, inconnu))
dans = appel_direct(detenteur, asset_id=M["B3"]["id"], scope=PORTEE_B)
show("detenteur dans le perimetre d'un compte limite", dans[0] == 200 and dans[1]["user_id"] == UB["id"], dans)

print("== Defaut 6 : creation, modification et suppression d'un materiel ==")


def fiche(cle, eid):
    return AssetBase(type="ZZPS portable", marque="ZZPS", modele="M" + cle, numero_serie="ZZPS-SN-" + cle,
                     identifiant_interne="ZZPS-ID-" + cle, entite_id=eid)


def existe(cle):
    return any(a["numero_serie"] == "ZZPS-SN-" + cle for a in call("GET", "/assets")[1])


def entite_de(asset):
    return call("GET", "/assets/%d" % asset["id"])[1]["entite_id"]


hors = appel_direct(create_asset, data=fiche("CB", EB), scope=PORTEE_A)
show("creation dans une entite hors perimetre refusee (403)", hors[0] == 403, hors)
show("aucun materiel cree apres refus", not existe("CB"))
sans = appel_direct(create_asset, data=fiche("CN", None), scope=PORTEE_A)
show("creation sans entite par un compte limite refusee (403)", sans[0] == 403 and not existe("CN"), sans)
dans = appel_direct(create_asset, data=fiche("CA", EA), scope=PORTEE_A)
show("creation dans le perimetre d'un compte limite acceptee", dans[0] == 200 and existe("CA"), dans)
s, r = call("POST", "/assets", fiche("CG", EB).model_dump(mode="json"))
show("creation par l'informatique (portee globale) acceptee", s == 201 and r["entite_id"] == EB, (s, r))

MA, MB = materiel("MA", EA), materiel("MB", EB)
inconnu = appel_direct(update_asset, asset_id=INCONNU, data=fiche("MA", EA), scope=PORTEE_A)
show("modification d'un materiel inexistant : 404", inconnu[0] == 404, inconnu)
hors = appel_direct(update_asset, asset_id=MB["id"], data=fiche("MB", EB), scope=PORTEE_A)
show("modification hors perimetre : 404 identique au materiel inexistant", hors[0] == 404 and hors == inconnu, (hors, inconnu))
hors = appel_direct(update_asset, asset_id=MB["id"], data=fiche("MB", EA), scope=PORTEE_A)
show("rapatriement d'un materiel hors perimetre : 404 identique", hors[0] == 404 and hors == inconnu, (hors, inconnu))
show("materiel hors perimetre inchange", entite_de(MB) == EB)
sortie = appel_direct(update_asset, asset_id=MA["id"], data=fiche("MA", EB), scope=PORTEE_A)
show("deplacement vers une entite hors perimetre refuse (403)", sortie[0] == 403, sortie)
show("materiel reste dans son entite", entite_de(MA) == EA)
dans = appel_direct(update_asset, asset_id=MA["id"], data=fiche("MA", EA).model_copy(update={"notes": "ZZPS note"}),
                    scope=PORTEE_A)
show("modification dans le perimetre d'un compte limite acceptee", dans[0] == 200 and dans[1] == MA["id"], dans)
s, r = call("PUT", "/assets/%d" % MA["id"], fiche("MA", EB).model_dump(mode="json"))
show("changement d'entite par l'informatique (portee globale) accepte", s == 200 and r["entite_id"] == EB, (s, r))

DA, DB, DG = materiel("DA", EA), materiel("DB", EB), materiel("DG", EB)
inconnu = appel_direct(delete_asset, asset_id=INCONNU, scope=PORTEE_A)
show("suppression d'un materiel inexistant : 404", inconnu[0] == 404, inconnu)
hors = appel_direct(delete_asset, asset_id=DB["id"], scope=PORTEE_A)
show("suppression hors perimetre : 404 identique au materiel inexistant", hors[0] == 404 and hors == inconnu, (hors, inconnu))
show("materiel hors perimetre conserve", existe("DB"))
dans = appel_direct(delete_asset, asset_id=DA["id"], scope=PORTEE_A)
show("suppression dans le perimetre d'un compte limite acceptee", dans[0] == 200 and not existe("DA"), dans)
s, r = call("DELETE", "/assets/%d" % DG["id"])
show("suppression par l'informatique (portee globale) acceptee", s == 204 and not existe("DG"), (s, r))

print()
print("TOTAL FAIL = %d" % fails)
sys.exit(1 if fails else 0)
