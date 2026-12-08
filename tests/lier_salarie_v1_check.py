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

"""Liaison d'une fiche salarie sans id_externe par PUT /v1/users/{id_externe} (issue #482, etape 1) : la fiche existante est
liee sans doublon, puis les routes par salarie repondent ; aucun droit ni aucune lecture nouvelle (404 identique).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/lier_salarie_v1_check.py

Cree des entites DEMO-482-*, des jetons DEMO-482 (source demo482), des salaries et du materiel DEMO-482-*. La suite supprime
elle-meme ses donnees au debut et a la fin (tests/cleanup_test_data.sql ne vise que les prefixes ZZ). Donnees fictives seulement.
Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (ApiToken, ApiTokenScope, Asset, AssetStatus, Assignment, AssignmentAsset, Entite,  # noqa: E402
                        ExternalLink, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
SRC = "demo482"
P = "DEMO-482-"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, bearer=None, brut=False):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    if brut:
        return status, body
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def nettoyer():
    """Toutes les donnees de cette suite (prefixe DEMO-482-, source demo482), dans l'ordre des cles etrangeres."""
    with Session(engine) as s:
        users = s.exec(select(User).where(User.matricule.like(P + "%") | User.prenom.like(P + "%"))).all()
        ids = [u.id for u in users]
        for r in (s.exec(select(Assignment).where(Assignment.user_id.in_(ids))).all() if ids else []):
            for ligne in s.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == r.id)).all():
                s.delete(ligne)
            s.commit()   # la ligne d'abord : la cle etrangere interdit de supprimer l'affectation avant
            s.delete(r)
            s.commit()
        for lien in s.exec(select(ExternalLink).where(ExternalLink.systeme == SRC)).all():
            s.delete(lien)
        for a in s.exec(select(Asset).where(Asset.numero_serie.like(P + "%"))).all():
            s.delete(a)
        for u in users:
            s.delete(u)
        s.commit()
        for t in s.exec(select(ApiToken).where(ApiToken.nom.like(P + "%"))).all():
            for sc in s.exec(select(ApiTokenScope).where(ApiTokenScope.token_id == t.id)).all():
                s.delete(sc)
            s.commit()
            s.delete(t)
            s.commit()
        for e in s.exec(select(Entite).where(Entite.code.like(P + "%"))).all():
            s.delete(e)
        s.commit()


def liens(kikan_id):
    with Session(engine) as s:
        return sorted(l.externe_id for l in s.exec(select(ExternalLink).where(ExternalLink.systeme == SRC,
                                                                      ExternalLink.objet == "user",
                                                                      ExternalLink.kikan_id == kikan_id)).all())


def fiches(matricule):
    with Session(engine) as s:
        return len(s.exec(select(User.id).where(User.matricule == matricule)).all())


nettoyer()
ADM = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})[1]
if not ADM or not ADM.get("access_token"):
    sys.exit("Connexion admin impossible")
ADM = ADM["access_token"]


def adm(method, path, payload=None):
    return call(method, path, payload, bearer=ADM)


print("== Preparation : entites, fiches creees hors API (ni id_externe ni lien), materiel, jetons ==")
ENT = {}
for code in (P + "A", P + "B"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Fictif " + code})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)
EA, EB = ENT[P + "A"], ENT[P + "B"]

with Session(engine) as s:
    U1 = User(nom="FICTIF", prenom=P + "Un", matricule=P + "M1", email="demo-482-m1@exemple.test", entite_id=EA)
    U2 = User(nom="FICTIF", prenom=P + "Deux", matricule=P + "M2", email="demo-482-m2@exemple.test", entite_id=EA)
    U3 = User(nom="FICTIF", prenom=P + "Trois", matricule=P + "M3", entite_id=EB)
    U4 = User(nom=P + "Nom", prenom=P + "Prenom", entite_id=EA)
    A1 = Asset(type=P + "portable", marque=P + "marque", modele="M1", numero_serie=P + "SN1", entite_id=EA,
               statut=AssetStatus.affecte)
    A2 = Asset(type=P + "portable", marque=P + "marque", modele="M2", numero_serie=P + "SN2", entite_id=EA,
               statut=AssetStatus.affecte)
    A3 = Asset(type=P + "portable", marque=P + "marque", modele="M3", numero_serie=P + "SN3", entite_id=EB,
               statut=AssetStatus.affecte)
    s.add_all([U1, U2, U3, U4, A1, A2, A3])
    s.commit()
    ID1, ID2, ID3, ID4, A1, A2, A3 = U1.id, U2.id, U3.id, U4.id, A1.id, A2.id, A3.id
    REMISES = {}
    for cle, uid, aid in (("R1", ID1, A1), ("R2", ID2, A2), ("R3", ID3, A3)):
        r = Assignment(user_id=uid, statut="en_cours")
        s.add(r)
        s.commit()
        s.add(AssignmentAsset(assignment_id=r.id, asset_id=aid))
        s.commit()
        REMISES[cle] = r.id


def jeton(nom, droits, entite):
    s, r = adm("POST", "/integrations/tokens", {"nom": P + nom, "source": SRC, "droits": droits, "portee_globale": False,
                                               "entites": [entite], "mode_strict": False, "jours": 1})
    return r.get("jeton") if s == 201 else None


LECTURE = ["users_lecture", "assets_lecture", "remises_lecture"]
LEC = jeton("lecture A", LECTURE, EA)
ECR = jeton("ecriture A", LECTURE + ["users_ecriture"], EA)
ECRB = jeton("ecriture B", LECTURE + ["users_ecriture"], EB)
USR = jeton("users seuls A", ["users_lecture"], EA)
SANS = jeton("sans remises A", ["users_lecture", "assets_lecture"], EA)
show("jetons crees (lecture, ecriture A, ecriture B, users seuls, sans remises)", all([LEC, ECR, ECRB, USR, SANS]))

EXT1, EXT2, EXT3, EXT4, EXTB, INCONNU = (P + "EXT-1", P + "EXT-2", P + "EXT-3", P + "EXT-4", P + "EXT-B", P + "INCONNU")

print("== Fiche non liee : introuvable par les routes par salarie ==")
s, r = call("GET", "/v1/users?recherche=" + P + "M1", bearer=ECR)
show("recherche : la fiche existe, id_externe null", s == 200 and len(r) == 1 and r[0]["id"] == ID1 and r[0]["id_externe"] is None,
     (s, r))
s, r = call("GET", f"/v1/users/{EXT1}/materiel-detenu", bearer=ECR)
show("materiel-detenu avant liaison : 404", s == 404, (s, r))
s, r = call("GET", f"/v1/remises?salarie_id_externe={EXT1}", bearer=ECR)
show("filtre salarie_id_externe des remises avant liaison : 404", s == 404, (s, r))
s, r = call("GET", "/v1/remises", bearer=ECR)
show("RemiseOut.salarie_id_externe : null pour une fiche non liee", s == 200 and len(r) == 2
     and all(x["salarie_id_externe"] is None for x in r), (s, r))

print("== Droits : PUT sans users_ecriture, lectures reservees ==")
s, r = call("PUT", f"/v1/users/{EXT1}", {"matricule": P + "M1", "entite_code": P + "A"}, bearer=LEC)
show("PUT sans users_ecriture : 403", s == 403, (s, r))
s, r = call("PUT", f"/v1/users/{EXT1}", {"matricule": P + "M1", "entite_code": P + "A"}, bearer=SANS)
show("PUT avec assets_lecture et users_lecture seulement : 403", s == 403, (s, r))
s, r = call("GET", f"/v1/users/{EXT1}/materiel-detenu", bearer=USR)
show("materiel-detenu sans assets_lecture : 403", s == 403, (s, r))
s, r = call("GET", "/v1/remises", bearer=SANS)
show("remises sans remises_lecture : 403", s == 403, (s, r))

print("== Liaison d'une fiche existante : simulation puis ecriture, sans doublon ==")
s, r = call("PUT", f"/v1/users/{EXT1}?dry_run=1", {"matricule": P + "M1", "entite_code": P + "A"}, bearer=ECR)
show("simulation : resultat lie, id null, rien ecrit", s == 200 and r["resultat"] == "lie" and r["id"] is None
     and liens(ID1) == [] and fiches(P + "M1") == 1, (s, r))
s, r = call("PUT", f"/v1/users/{EXT1}", {"matricule": P + "M1", "entite_code": P + "A"}, bearer=ECR)
show("PUT par matricule : la fiche existante est liee (resultat lie, meme id)", s == 200 and r["resultat"] == "lie"
     and r["id"] == ID1, (s, r))
show("aucun doublon : une seule fiche, un seul lien", fiches(P + "M1") == 1 and liens(ID1) == [EXT1],
     (fiches(P + "M1"), liens(ID1)))
s, r = call("GET", f"/v1/users/{EXT1}/materiel-detenu", bearer=ECR)
show("materiel-detenu apres liaison : le materiel de la fiche", s == 200 and [x["id"] for x in r] == [A1], (s, r))
s, r = call("GET", f"/v1/remises?salarie_id_externe={EXT1}", bearer=ECR)
show("filtre des remises apres liaison : la remise de la fiche", s == 200 and [x["id"] for x in r] == [REMISES["R1"]]
     and r[0]["salarie_id_externe"] == EXT1, (s, r))

s, r = call("PUT", f"/v1/users/{EXT2}", {"email": "DEMO-482-M2@EXEMPLE.TEST", "entite_code": P + "A"}, bearer=ECR)
show("PUT par e-mail (casse differente) : fiche liee, sans doublon", s == 200 and r["resultat"] == "lie" and r["id"] == ID2
     and fiches(P + "M2") == 1 and liens(ID2) == [EXT2], (s, r))
s, r = call("GET", "/v1/remises", bearer=ECR)
show("RemiseOut.salarie_id_externe : rempli des que la fiche est liee",
     s == 200 and next(x["salarie_id_externe"] for x in r if x["id"] == REMISES["R2"]) == EXT2, (s, r))

s, r = call("PUT", f"/v1/users/{EXT4}", {"nom": P + "Nom", "prenom": P + "Prenom", "entite_code": P + "A"}, bearer=ECR)
show("meme nom et prenom sans decision : conflit, aucune fiche creee", s == 200 and r["resultat"] == "conflit"
     and liens(ID4) == [], (s, r))
s, r = call("PUT", f"/v1/users/{EXT4}", {"nom": P + "Nom", "prenom": P + "Prenom", "entite_code": P + "A",
                                        "homonyme": "lier"}, bearer=ECR)
show("homonyme = lier : la fiche existante est liee", s == 200 and r["resultat"] == "lie" and r["id"] == ID4
     and liens(ID4) == [EXT4], (s, r))

s, r = call("PUT", f"/v1/users/{EXT3}", {"matricule": P + "M1", "entite_code": P + "A"}, bearer=ECR)
show("fiche deja liee a un autre id_externe de ce systeme : conflit", s == 200 and r["resultat"] == "conflit", (s, r))

print("== Perimetre : 404 identique (inconnu, non lie, hors perimetre), aucune lecture hors perimetre ==")
s, r = call("PUT", f"/v1/users/{EXTB}", {"matricule": P + "M3", "entite_code": P + "B"}, bearer=ECRB)
show("fiche de l'entite B liee par le jeton de l'entite B", s == 200 and r["resultat"] == "lie" and r["id"] == ID3, (s, r))
for route in (f"/v1/users/{{ext}}/materiel-detenu", "/v1/remises?salarie_id_externe={ext}"):
    reponses = [call("GET", route.format(ext=ext), bearer=ECR, brut=True) for ext in (INCONNU, EXT3, EXTB)]
    show(route + " : meme 404 pour inconnu, non lie et hors perimetre",
         all(st == 404 for st, _ in reponses) and len({corps for _, corps in reponses}) == 1, reponses)
s, r = call("GET", "/v1/remises", bearer=ECR)
show("les remises du jeton A ne contiennent pas la remise de l'entite B", s == 200
     and REMISES["R3"] not in [x["id"] for x in r], (s, [x["id"] for x in r]))
s, r = call("GET", "/v1/remises", bearer=ECRB)
show("le jeton B ne voit que la remise de l'entite B", s == 200 and [x["id"] for x in r] == [REMISES["R3"]], (s, r))
s, r = call("GET", f"/v1/users/{EXTB}/materiel-detenu", bearer=ECR)
show("materiel-detenu hors perimetre : 404, jamais 403", s == 404, (s, r))

print("== Contrat publie : la liaison d'une fiche existante est ecrite (issue #482, etape 1) ==")
from app.openapi_v1 import document_v1  # noqa: E402

DOC = document_v1()


def texte(operation):
    return (operation.get("summary", "") + " " + operation.get("description", "")).lower()


def rappel(operation):
    """Le contrat renvoie vers PUT /v1/users/{id_externe} quand la fiche n'est pas liee."""
    return "put /v1/users/{id_externe}" in texte(operation) and "users_ecriture" in texte(operation)


show("PUT /v1/users/{id_externe} : lie une fiche existante sans doublon, par matricule, e-mail ou nom et prenom",
     all(mot in texte(DOC["paths"]["/v1/users/{id_externe}"]["put"])
         for mot in ("sans creer de doublon", "matricule", "e-mail", "nom et prenom", "homonyme = lier")),
     texte(DOC["paths"]["/v1/users/{id_externe}"]["put"])[:170])
show("materiel-detenu : quoi faire quand la fiche n'est pas liee",
     rappel(DOC["paths"]["/v1/users/{id_externe}/materiel-detenu"]["get"]))
show("filtre salarie_id_externe des remises : quoi faire quand la fiche n'est pas liee",
     rappel(DOC["paths"]["/v1/remises"]["get"]))
show("RemiseOut.salarie_id_externe : quoi faire quand la fiche n'est pas liee",
     rappel({"description": DOC["components"]["schemas"]["RemiseOut"]["properties"]["salarie_id_externe"]["description"]}))

nettoyer()
print("BILAN : %d echec(s)" % fails)
sys.exit(1 if fails else 0)
