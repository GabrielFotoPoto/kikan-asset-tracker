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

"""Salaries et arrivee par l'API /v1 (lot 0d-1) : lecture unitaire, recherche, parcours d'arrivee, arrivee (fiche et besoins en
une operation), correction explicite (PATCH), avec un jeton outil puis un jeton assistant (confirmation prouvee).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/arrivees_v1_check.py

Cas fonctionnels (simulation, creation, reprise idempotente, statut prevu ou actif, besoins), droits (chaque droit seul n'ouvre
pas l'autre), perimetre (404 identique a inexistant, entite nommee hors perimetre 403, homonyme hors perimetre ignore), refus de
statut (409), referentiels (422), ecritures simultanees (unicite de l'e-mail et du matricule), confirmation (carte, clic,
situation changee entre la carte et le clic, remplacement par fiche), audit sans donnee personnelle. Cree des entites
ZZAV*, des comptes sec_av_*, des jetons ZZAV* (source zzav), des categories ZZAV et des salaries ZZAV (nettoyage :
tests/cleanup_test_data.sql). Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlalchemy import func  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.arrivees import ID_EXTERNE_PRIS, IDENTIFIANT_DE_COMPTE  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.integration import DEJA_UTILISE  # noqa: E402
from app.models import Account, AuditLog, Besoin, EmployeeStatus, ExternalLink, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzav"
E_AIGU = chr(233)
DEMAIN = (jour_local() + timedelta(days=10)).isoformat()
AUJOURDHUI = jour_local().isoformat()
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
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


def adm(method, path, payload=None):
    return call(method, path, payload, bearer=ADM)


def statut_lu(conf, bearer, delegation):
    """Statut relu par l'assistant qui a propose la confirmation : (statut HTTP, corps de GET /v1/confirmations/{id})."""
    return call("GET", f"/v1/confirmations/{conf['id']}", bearer=bearer, delegation=delegation) if conf else (0, None)


def relecture_validee(conf, bearer, delegation, resultat):
    """Non-regression : apres un clic reussi, la relecture repondait 500 si le resultat sortait du modele de reponse."""
    s, r = statut_lu(conf, bearer, delegation)
    show(f"relecture /v1 apres validation ({(conf or {}).get('operation')}) : 200, validee, {resultat}", s == 200
         and isinstance(r, dict) and r.get("statut") == "validee" and r.get("resultat") == resultat and r.get("effet") == resultat
         and r.get("reference") is not None, (s, r))


def max_audit():
    with Session(engine) as s:
        return max([a.id for a in s.exec(select(AuditLog)).all()] or [0])


def audit_depuis(debut):
    with Session(engine) as s:
        return s.exec(select(AuditLog).where(AuditLog.id > debut).order_by(AuditLog.id)).all()


def fiche(user_id):
    with Session(engine) as s:
        return s.get(User, user_id)


def besoins_de(user_id):
    with Session(engine) as s:
        return s.exec(select(Besoin).where(Besoin.user_id == user_id).order_by(Besoin.id)).all()


def liens(ext):
    with Session(engine) as s:
        return s.exec(select(ExternalLink).where(ExternalLink.systeme.like(SRC + "%"), ExternalLink.objet == "user",
                                                 ExternalLink.externe_id == ext)).all()


def statut_force(user_id, statut):
    with Session(engine) as s:
        u = s.get(User, user_id)
        u.statut = statut
        s.add(u)
        s.commit()


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entites, categories, comptes, jetons ==")
ENT = {}
for code in ("ZZAVA", "ZZAVB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)
adm("POST", "/parametres/categories-besoin", {"nom": "ZZAV Portable"})
adm("POST", "/parametres/categories-besoin", {"nom": "ZZAV Ecran"})
CAT = next(c for c in adm("GET", "/parametres/categories-besoin")[1] if c["nom"] == "ZZAV Portable")
s, _ = adm("PUT", "/parametres/categories-besoin/%d/gammes" % CAT["id"], {"gammes": ["Standard", "Pro"]})
show("categories de besoin fictives et gammes", s == 200, s)
adm("POST", "/parametres/services", {"nom": "ZZAV Compta", "actif": True})

COMPTES = {"sec_av_rh": ("rh", {"entites": [ENT["ZZAVA"]]}), "sec_av_info": ("informatique", {})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
JWT = {nom: login(nom, PW) for nom in COMPTES}
show("comptes de test connectes (rh limite a ZZAVA, informatique)", all(JWT.values()), list(JWT))

TOUS = ["users_lecture", "users_ecriture", "arrivees_ecriture", "users_correction", "referentiels_lecture"]


def jeton(nom, droits=TOUS, **kw):
    corps = {"nom": nom, "source": SRC, "droits": droits, "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return r.get("jeton") if s == 201 else None


OUTIL = jeton("ZZAV Outil global")
LIMITE = jeton("ZZAV Outil limite A", portee_globale=False, entites=[ENT["ZZAVA"]])
SOUPLE = jeton("ZZAV Outil souple", mode_strict=False)
LECTURE = jeton("ZZAV Lecture seule", droits=["users_lecture"])
ARRIVEE_SEULE = jeton("ZZAV Arrivee seule", droits=["arrivees_ecriture"])
COMPLETER = jeton("ZZAV Completer seulement", droits=["users_lecture", "users_ecriture"])
show("jetons outil crees (global, limite, souple, lecture, arrivee seule, completer)",
     all([OUTIL, LIMITE, SOUPLE, LECTURE, ARRIVEE_SEULE, COMPLETER]))
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZAV Droit inconnu", "source": SRC, "droits": ["arrivees_tout"],
                                            "portee_globale": True})
show("droit inconnu refuse a la creation du jeton (400)", s in (400, 422), (s, r))


def arrivee(ext, token=OUTIL, dry=False, **champs):
    corps = {"id_externe": ext, "nom": "FICTIF", "prenom": "ZZAV " + ext, "date_arrivee": DEMAIN, "entite_code": "ZZAVA", **champs}
    return call("POST", "/v1/arrivees" + ("?dry_run=true" if dry else ""), corps, bearer=token)


print("== POST /v1/arrivees (jeton outil) ==")
BESOINS = [{"categorie": "zzav portable", "gamme": "pro", "quantite": 2, "commentaire": "  clavier   numerique "},
           {"categorie": "ZZAV Ecran"}]
debut = max_audit()
s, r = arrivee("zzav-a1", dry=True, besoins=BESOINS, email="zzav.a1@exemple.test", matricule="ZZAV001")
show("simulation : 200, cree, id null, aucun besoin", s == 200 and r["simulation"] is True and r["resultat"] == "cree"
     and r["id"] is None and r["besoins"] == [] and r["statut"] == "prevu", (s, r))
show("simulation : rien ecrit", not liens("zzav-a1"))
s, A1 = arrivee("zzav-a1", besoins=BESOINS, email="zzav.a1@exemple.test", matricule="ZZAV001", service="zzav compta")
show("arrivee future : cree, statut prevu, 2 besoins", s == 200 and A1["resultat"] == "cree" and A1["statut"] == "prevu"
     and len(A1["besoins"]) == 2 and A1["id"], (s, A1))
A1_ID = A1["id"] if s == 200 else None
u = fiche(A1_ID) if A1_ID else None
show("fiche : entite, service sous la graphie de la liste, acronyme par defaut, date d'arrivee",
     u is not None and u.entite_id == ENT["ZZAVA"] and u.service == "ZZAV Compta" and u.acronyme == "ZFI"
     and str(u.date_arrivee) == DEMAIN and u.statut == EmployeeStatus.prevu, u and (u.service, u.acronyme, u.entite_id))
bs = besoins_de(A1_ID) if A1_ID else []
show("besoins : categorie et gamme de la liste, en demande, date souhaitee = arrivee, auteur = jeton",
     len(bs) == 2 and bs[0].type == "ZZAV Portable" and bs[0].gamme == "Pro" and bs[0].quantite == 2
     and bs[0].commentaire == "clavier numerique" and bs[0].statut == "demande" and str(bs[0].date_souhaitee) == DEMAIN
     and bs[0].cree_par == "api:ZZAV Outil global" and bs[1].type == "ZZAV Ecran", [(b.type, b.gamme, b.cree_par) for b in bs])
s, r = arrivee("zzav-a1", besoins=BESOINS, email="zzav.a1@exemple.test", matricule="ZZAV001")
show("reprise du meme id_externe : inchange, aucun besoin de plus", s == 200 and r["resultat"] == "inchange"
     and r["id"] == A1_ID and r["besoins"] == [] and len(besoins_de(A1_ID)) == 2, (s, r))
s, r = arrivee("zzav-a2", date_arrivee=AUJOURDHUI, prenom="ZZAV Actif")
show("arrivee du jour : statut actif", s == 200 and r["statut"] == "actif", (s, r))
s, r = arrivee("zzav-a3", acronyme="z-a-q", prenom="ZZAV Acro")
show("acronyme fourni : normalise (3 lettres majuscules)", s == 200 and fiche(r["id"]).acronyme == "ZAQ", (s, r))
s, r = arrivee("zzav-a4", acronyme="ab", prenom="ZZAV Acro2")
show("acronyme invalide -> 422", s == 422, (s, r))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_arrivee")]
texte = " ".join(f"{a.target} {a.detail}" for a in lignes)
show("audit des arrivees : simulation et ecriture, sans nom, e-mail ni matricule",
     any(a.action == "api_arrivee" for a in lignes) and any(a.action == "api_arrivee_simulation" for a in lignes)
     and "FICTIF" not in texte and "exemple.test" not in texte and "ZZAV001" not in texte, texte[:160])

print("== Arrivee : refus ==")
s, r = arrivee("zzav-r1", matricule="zzav001", prenom="ZZAV Autre")
show("matricule deja pris (casse ignoree) -> 409 neutre", s == 409 and r["detail"] == DEJA_UTILISE["matricule"], (s, r))
s, r = arrivee("zzav-r2", email="ZZAV.A1@exemple.test", prenom="ZZAV Autre")
show("e-mail deja pris -> 409 neutre", s == 409 and r["detail"] == DEJA_UTILISE["email"], (s, r))
s, r = arrivee("zzav-r3", prenom="ZZAV zzav-a1")
show("meme nom et prenom dans le perimetre -> 409 (homonyme)", s == 409 and "homonyme" in r["detail"], (s, r))
s, r = arrivee("zzav-r3", prenom="ZZAV zzav-a1", homonyme="creer")
show("homonyme = creer : seconde fiche creee", s == 200 and r["resultat"] == "cree" and r["id"] != A1_ID, (s, r))
s, r = arrivee("zzav-r4", homonyme="lier", prenom="ZZAV Lier")
show("homonyme = lier refuse ici (422 : lier par PUT /v1/users)", s == 422, s)
s, r = arrivee("zzav-r5", besoins=[{"categorie": "ZZAV Inexistante"}], prenom="ZZAV Cat")
show("categorie de besoin inconnue -> 422, rien ecrit", s == 422 and "gorie de besoin inconnue" in r["detail"] and not liens("zzav-r5"), (s, r))
s, r = arrivee("zzav-r5b", besoins=[{"categorie": "   "}], prenom="ZZAV Cat2")
show("categorie de besoin faite d'espaces -> 422, rien ecrit", s == 422 and not liens("zzav-r5b"), (s, r))
s, r = arrivee("zzav-r5c", besoins=[{"categorie": "  ZZAV Ecran ", "gamme": "  "}], prenom="ZZAV Cat3")
bs = besoins_de(r["id"]) if s == 200 else []
show("categorie et gamme entourees d'espaces : nettoyees (gamme vide = aucune)", len(bs) == 1 and bs[0].type == "ZZAV Ecran"
     and bs[0].gamme is None, (s, r))
s, r = arrivee("zzav-r6", besoins=[{"categorie": "ZZAV Portable", "gamme": "XL"}], prenom="ZZAV Gamme")
show("gamme hors liste -> 422, rien ecrit", s == 422 and "Gamme" in r["detail"] and not liens("zzav-r6"), (s, r))
s, r = arrivee("zzav-r7", besoins=[{"categorie": "ZZAV Ecran"}] * 21, prenom="ZZAV Trop")
show("plus de 20 besoins -> 422", s == 422, s)
s, r = arrivee("zzav-r8", besoins=[{"categorie": "ZZAV Ecran", "quantite": 0}], prenom="ZZAV Zero")
show("quantite 0 -> 422", s == 422, s)
s, r = arrivee("zzav-r9", service="ZZAV Service inconnu", prenom="ZZAV Strict")
show("jeton strict : service hors referentiel -> 422, rien ecrit", s == 422 and "service" in r["detail"] and not liens("zzav-r9"),
     (s, r))
s, r = arrivee("zzav-r10", token=SOUPLE, code_poste="ZZAV-POSTE-INCONNU", prenom="ZZAV Souple")
show("jeton souple : poste inconnu ignore (champs_ignores)", s == 200 and r.get("champs_ignores") == ["code_poste"], (s, r))
s, r = arrivee("zzav-r11", token=OUTIL, code_poste="ZZAV-POSTE-INCONNU", prenom="ZZAV Strict2")
show("jeton strict : poste inconnu -> 422", s == 422, (s, r))
s, r = arrivee("zzav-r12", date_arrivee=None, prenom="ZZAV Sans date")
show("date d'arrivee absente -> 422", s == 422, s)
s, r = arrivee("zzav-r13", statut="actif", prenom="ZZAV Champ")
show("champ inconnu (statut) -> 422", s == 422, s)
s, r = arrivee(" zzav-r14", prenom="ZZAV Espace")
show("id_externe avec espace en bordure -> 422 (jamais modifie en silence)", s == 422, (s, r))
s, r = arrivee("zzav-r15", nom=" ", prenom="ZZAV Vide")
show("nom vide apres nettoyage -> 422", s == 422, (s, r))

print("== Ecritures simultanees : unicite de l'e-mail et du matricule ==")


def simultanees(appels):
    """Lance les appels au meme instant (barriere) ; retourne [(statut, corps)] dans l'ordre des appels."""
    barriere, sorties = threading.Barrier(len(appels)), [None] * len(appels)

    def lancer(rang):
        barriere.wait()
        sorties[rang] = appels[rang]()

    fils = [threading.Thread(target=lancer, args=(rang,)) for rang in range(len(appels))]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    return sorties


def fiches_avec(colonne, valeur):
    with Session(engine) as ses:
        return len(ses.exec(select(User.id).where(func.lower(colonne) == valeur.lower())).all())


ecarts = []
for tour in range(4):
    email = "zzav.simul%d@exemple.test" % tour
    sorties = simultanees([lambda i=i, t=tour, e=email: arrivee("zzav-s%d-%d" % (t, i), email=e, prenom="ZZAV Simul %d %d" % (t, i))
                           for i in range(6)])
    statuts = [st for st, _ in sorties]
    if fiches_avec(User.email, email) != 1 or statuts.count(200) != 1 or set(statuts) - {200, 409}:
        ecarts.append((tour, statuts, fiches_avec(User.email, email)))
show("arrivees simultanees avec le meme e-mail : une seule fiche, les autres 409", not ecarts, ecarts)
ecarts = []
for tour in range(3):
    matricule = "ZZAVSIM%d" % tour
    sorties = simultanees([lambda i=i, t=tour, m=matricule: arrivee("zzav-m%d-%d" % (t, i), matricule=m, prenom="ZZAV Mat %d %d" % (t, i))
                           for i in range(6)])
    refus = {str(r.get("detail")) for st, r in sorties if st != 200}
    if fiches_avec(User.matricule, matricule) != 1 or refus != {DEJA_UTILISE["matricule"]}:
        ecarts.append((tour, [st for st, _ in sorties], refus))
show("arrivees simultanees avec le meme matricule : une seule fiche, meme refus neutre pour toutes les autres", not ecarts, ecarts)
ecarts = []
for tour in range(3):
    exts = ["zzav-pc%d-%d" % (tour, i) for i in range(5)]
    for ext in exts:
        arrivee(ext, prenom="ZZAV Corr " + ext)
    email = "zzav.corr%d@exemple.test" % tour
    sorties = simultanees([lambda x=x, e=email: call("PATCH", "/v1/users/" + x, {"email": e}, bearer=OUTIL) for x in exts])
    if fiches_avec(User.email, email) != 1 or [st for st, _ in sorties].count(200) != 1:
        ecarts.append((tour, [st for st, _ in sorties], fiches_avec(User.email, email)))
show("corrections simultanees vers le meme e-mail : une seule fiche le recoit", not ecarts, ecarts)

print("== Arrivee : droits et perimetre ==")
s, r = arrivee("zzav-d1", token=LECTURE, prenom="ZZAV Lecture")
show("sans arrivees_ecriture -> 403", s == 403 and not liens("zzav-d1"), s)
s, r = arrivee("zzav-d2", token=COMPLETER, prenom="ZZAV Completer")
show("users_ecriture n'ouvre pas l'arrivee -> 403", s == 403, s)
s, r = arrivee("zzav-p1", token=LIMITE, entite_code="ZZAVB", prenom="ZZAV HorsP")
s2, r2 = arrivee("zzav-p2", token=LIMITE, entite_code="ZZAV-INCONNUE", prenom="ZZAV Inconnue")
show("entite nommee hors perimetre ou inconnue -> meme 403", s == s2 == 403 and r == r2, (s, r, s2, r2))
s, r = arrivee("zzav-p3", token=LIMITE, entite_code=None, prenom="ZZAV SansEnt")
show("jeton limite sans entite -> 403", s == 403, (s, r))
s, B1 = arrivee("zzav-b1", entite_code="ZZAVB", prenom="ZZAV Homonyme", matricule="ZZAV0B1")
show("salarie fictif de ZZAVB (jeton global)", s == 200, (s, B1))
s, r = arrivee("zzav-p4", token=LIMITE, prenom="ZZAV Homonyme")
show("homonyme hors perimetre ignore : fiche creee dans ZZAVA (aucune fuite)", s == 200 and r["resultat"] == "cree", (s, r))
s, r = arrivee("zzav-p5", token=LIMITE, matricule="ZZAV0B1", prenom="ZZAV Mat")
show("matricule pris hors perimetre -> meme 409 neutre", s == 409 and r["detail"] == DEJA_UTILISE["matricule"], (s, r))
s, r = arrivee("zzav-b1", token=LIMITE, prenom="ZZAV Reprise")
show("id_externe deja utilise hors perimetre -> 409 sans detail", s == 409 and r["detail"] == ID_EXTERNE_PRIS,
     (s, r))

print("== GET /v1/users/{id_externe}, recherche, parcours ==")
s, r = call("GET", "/v1/users/zzav-a1", bearer=OUTIL)
show("lecture unitaire : fiche, dates, acronyme, entite", s == 200 and r["id"] == A1_ID and r["id_externe"] == "zzav-a1"
     and r["date_arrivee"] == DEMAIN and r["acronyme"] == "ZFI" and r["entite_code"] == "ZZAVA" and r["statut"] == "prevu", (s, r))
s1, r1 = call("GET", "/v1/users/zzav-b1", bearer=LIMITE)
s2, r2 = call("GET", "/v1/users/zzav-nexiste-pas", bearer=LIMITE)
show("hors perimetre -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s, r = call("GET", "/v1/users/zzav-a1", bearer=ARRIVEE_SEULE)
show("lecture sans users_lecture -> 403", s == 403, s)
s, r = call("GET", "/v1/users?recherche=zzav%20zzav-a1&limit=500", bearer=OUTIL)
ids = [x["id"] for x in r] if s == 200 else []
show("recherche par prenom : homonymes retrouves (2 fiches)", s == 200 and A1_ID in ids and len(ids) == 2, (s, ids))
s, r = call("GET", "/v1/users?recherche=fictif%20zzav%20zzav-a1", bearer=OUTIL)
show("recherche par nom complet (nom prenom)", s == 200 and A1_ID in [x["id"] for x in r], s)
s, r = call("GET", "/v1/users?recherche=zzav001", bearer=OUTIL)
show("recherche par matricule (casse ignoree)", s == 200 and [x["id"] for x in r] == [A1_ID], (s, r))
s2, r2 = call("GET", "/v1/users?recherche=f%C3%8Dctif&limit=500", bearer=OUTIL)
show("recherche sans accents ni casse (fictif ecrit avec un i accentue)", s2 == 200 and A1_ID in [x["id"] for x in r2], s2)
s, r = call("GET", "/v1/users?recherche=%25%25&limit=500", bearer=OUTIL)
show("recherche '%%' : caractere ordinaire, pas un joker", s == 200 and not any(x["id"] == A1_ID for x in r), (s, len(r or [])))
s, r = call("GET", "/v1/users?recherche=zzav%20homonyme&limit=500", bearer=LIMITE)
show("recherche limitee au perimetre du jeton (homonyme de ZZAVB absent)", s == 200
     and all(x["entite_code"] == "ZZAVA" for x in r) and len(r) == 1, (s, r))
s, r = call("GET", "/v1/users?recherche=z", bearer=OUTIL)
show("recherche d'un seul caractere -> 422", s == 422, s)
s, r = call("GET", "/v1/users/zzav-a1/arrivee", bearer=OUTIL)
show("parcours d'arrivee : 5 etapes, besoins saisis, preparation a faire", s == 200 and [e["cle"] for e in r["etapes"]]
     == ["fiche", "besoins", "preparation", "remise", "acces"] and r["etapes"][1]["etat"] == "fait"
     and r["etape_courante"] == "preparation" and len(r["besoins"]) == 2 and r["besoins"][0]["categorie"] == "ZZAV Portable", (s, r))
show("parcours : prochaine action sans lien d'interface", s == 200 and set(r["prochaine_action"]) == {"etape", "qui", "texte"}, r)
s1, r1 = call("GET", "/v1/users/zzav-b1/arrivee", bearer=LIMITE)
s2, r2 = call("GET", "/v1/users/zzav-inconnu/arrivee", bearer=LIMITE)
show("parcours hors perimetre -> 404 identique", s1 == s2 == 404 and r1 == r2, (s1, s2))

print("== PATCH /v1/users/{id_externe} (correction explicite) ==")
debut = max_audit()
s, r = call("PATCH", "/v1/users/zzav-a1?dry_run=true", {"nom": "FICTIF CORRIGE"}, bearer=OUTIL)
show("simulation : modifie, rien ecrit", s == 200 and r["simulation"] and r["champs"] == ["nom"]
     and fiche(A1_ID).nom == "FICTIF", (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {"nom": "FICTIF CORRIGE", "email": "zzav.a1b@exemple.test", "statut": "actif"},
            bearer=OUTIL)
u = fiche(A1_ID)
show("correction : valeurs deja renseignees remplacees (nom, e-mail), prevu -> actif", s == 200 and r["resultat"] == "modifie"
     and r["champs"] == ["email", "nom", "statut"] and u.nom == "FICTIF CORRIGE" and u.email == "zzav.a1b@exemple.test"
     and u.statut == EmployeeStatus.actif and u.matricule == "ZZAV001", (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {"nom": "FICTIF CORRIGE"}, bearer=OUTIL)
show("meme correction : inchange", s == 200 and r["resultat"] == "inchange" and r["champs"] == [], (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {"email": None, "service": None}, bearer=OUTIL)
u = fiche(A1_ID)
show("null efface un champ facultatif", s == 200 and u.email is None and u.service is None, (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {"nom": None}, bearer=OUTIL)
show("nom null -> 422", s == 422, (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {}, bearer=OUTIL)
show("aucun champ -> 422", s == 422, (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {"matricule": "ZZAV0B1"}, bearer=OUTIL)
show("matricule d'une autre fiche -> 409 neutre", s == 409 and r["detail"] == DEJA_UTILISE["matricule"], (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {"statut": "sorti"}, bearer=OUTIL)
show("statut sorti -> 422 (prevu ou actif seulement)", s == 422, s)
statut_force(A1_ID, EmployeeStatus.en_depart)
s, r = call("PATCH", "/v1/users/zzav-a1", {"statut": "actif"}, bearer=OUTIL)
show("salarie en depart : retour a actif refuse (409)", s == 409, (s, r))
s, r = call("PATCH", "/v1/users/zzav-a1", {"prenom": "ZZAV zzav-a1"}, bearer=OUTIL)
show("salarie en depart : correction d'un autre champ acceptee (statut absent)", s == 200, (s, r))
statut_force(A1_ID, EmployeeStatus.sorti)
s, r = call("PATCH", "/v1/users/zzav-a1", {"statut": "prevu"}, bearer=OUTIL)
show("salarie sorti : jamais reactive (409)", s == 409 and fiche(A1_ID).statut == EmployeeStatus.sorti, (s, r))
statut_force(A1_ID, EmployeeStatus.actif)
s, r = call("PATCH", "/v1/users/zzav-a1", {"entite_code": "ZZAVB"}, bearer=LIMITE)
show("jeton limite : deplacer vers une entite hors perimetre -> 403", s == 403 and fiche(A1_ID).entite_id == ENT["ZZAVA"], (s, r))
s1, r1 = call("PATCH", "/v1/users/zzav-b1", {"nom": "X"}, bearer=LIMITE)
s2, r2 = call("PATCH", "/v1/users/zzav-inconnu", {"nom": "X"}, bearer=LIMITE)
show("fiche hors perimetre -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2, (s1, s2))
s, r = call("PATCH", "/v1/users/zzav-a1", {"nom": "X"}, bearer=COMPLETER)
show("users_ecriture n'ouvre pas la correction -> 403", s == 403, s)
s, r = call("PATCH", "/v1/users/zzav-a1", {"nom": "X"}, bearer=ARRIVEE_SEULE)
show("arrivees_ecriture n'ouvre pas la correction -> 403", s == 403, s)
s, r = call("PUT", "/v1/users/zzav-a1", {"nom": "AUTRE"}, bearer=COMPLETER)
show("PUT reste sans ecrasement (nom deja renseigne inchange)", s == 200 and fiche(A1_ID).nom == "FICTIF CORRIGE", (s, r))
s, r = arrivee("zzav-m1", email="zzav.m1@exemple.test", prenom="ZZAV Pris")
show("fiche fictive portant un e-mail (pour le controle d'unicite)", s == 200, (s, r))
with Session(engine) as ses:   # la fiche est rattachee a un compte Kikan (SSO, LDAP, portail)
    compte = ses.exec(select(Account).where(Account.username == "sec_av_info")).one()
    compte.user_id = A1_ID
    ses.add(compte)
    ses.commit()
s1, r1 = call("PATCH", "/v1/users/zzav-a1", {"email": "zzav.autre@exemple.test"}, bearer=OUTIL)
s2, r2 = call("PATCH", "/v1/users/zzav-a1", {"matricule": "ZZAV009"}, bearer=OUTIL)
show("fiche rattachee a un compte : e-mail ou matricule non modifiables par l'API (409)", s1 == s2 == 409
     and fiche(A1_ID).matricule == "ZZAV001" and fiche(A1_ID).email is None, (s1, r1, s2, r2))
s3, r3 = call("PATCH", "/v1/users/zzav-a1", {"email": "ZZAV.M1@exemple.test"}, bearer=OUTIL)
show("fiche rattachee a un compte : e-mail deja pris = meme refus qu'un e-mail libre (aucun oracle d'unicite)",
     s3 == s1 == 409 and r3 == r1 and r3["detail"] == IDENTIFIANT_DE_COMPTE, (s3, r3, r1))
s, r = call("PATCH", "/v1/users/zzav-a1", {"matricule": "ZZAV001", "date_arrivee": AUJOURDHUI}, bearer=OUTIL)
show("fiche rattachee a un compte : matricule inchange et autres champs acceptes", s == 200 and r["champs"] == ["date_arrivee"],
     (s, r))
with Session(engine) as ses:
    compte = ses.exec(select(Account).where(Account.username == "sec_av_info")).one()
    compte.user_id = None
    ses.add(compte)
    ses.commit()
s, r = call("PATCH", "/v1/users/zzav-a1", {"acronyme": None}, bearer=OUTIL)
show("acronyme null -> 422 (jamais vide)", s == 422, (s, r))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_user_correction")]
texte = " ".join(f"{a.target} {a.detail}" for a in lignes)
show("audit des corrections : noms des champs, jamais les valeurs", lignes and "nom" in texte and "CORRIGE" not in texte
     and "exemple.test" not in texte, texte[:160])

print("== Jeton assistant : arrivee et correction sous confirmation prouvee ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZAV Assistant RH", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["rh"]})
ASSIST, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=JWT["sec_av_rh"])
DEL = r["delegation"] if s == 201 else None
show("assistant RH et delegation du compte rh (ZZAVA)", bool(ASSIST and DEL), (s, r))
s, ME = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL)
show("droits du role rh : arrivees_ecriture et users_correction", s == 200 and "arrivees_ecriture" in ME["droits"]
     and "users_correction" in ME["droits"], ME)
CORPS = {"id_externe": "zzav-c1", "nom": "FICTIF", "prenom": "ZZAV  Lea", "date_arrivee": DEMAIN, "entite_code": "ZZAVA",
         "besoins": [{"categorie": "zzav portable", "gamme": "standard"}]}
s, r = call("POST", "/v1/arrivees", CORPS, bearer=ASSIST, delegation=DEL)
show("ecriture directe -> 403 confirmation_requise", s == 403 and str(r["detail"]).startswith("confirmation_requise"), (s, r))
s, r = call("POST", "/v1/arrivees?dry_run=true", {**CORPS, "besoins": [{"categorie": "ZZAV Inexistante"}]}, bearer=ASSIST,
            delegation=DEL)
show("simulation avec categorie inconnue -> 422, pas de confirmation", s == 422, (s, r))
s, r = call("POST", "/v1/arrivees?dry_run=true", {**CORPS, "prenom": "ZZAV Lea" + chr(0x202E)}, bearer=ASSIST, delegation=DEL)
show("caractere invisible -> 422", s == 422, (s, r))
s, r = call("POST", "/v1/arrivees?dry_run=true", {**CORPS, "besoins": [{"categorie": "   "}]}, bearer=ASSIST, delegation=DEL)
show("simulation avec une categorie faite d'espaces -> 422 (jamais 500), pas de confirmation", s == 422, (s, r))
s, R = call("POST", "/v1/arrivees?dry_run=true", CORPS, bearer=ASSIST, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation arrivees.creer, recapitulatif normalise avec une ligne par besoin", CONF is not None
     and CONF["operation"] == "arrivees.creer" and recap.get("prenom") == "ZZAV Lea"
     and recap.get("besoins.0") == "ZZAV Portable, gamme Standard, quantit" + E_AIGU + " 1, souhait" + E_AIGU + " le " + DEMAIN,
     (s, R))
show("carte de l'arrivee : valeurs par defaut visibles (acronyme calcule, statut a la creation)",
     recap.get("acronyme") == "ZFI" and recap.get("statut") == "prevu", recap)
show("rien ecrit avant le clic", not liens("zzav-c1"))
s, CARTE = call("GET", f"/confirmations/{CONF['id']}", cookie=JWT["sec_av_rh"]) if CONF else (0, None)
show("carte : libelle de l'arrivee, besoin visible", s == 200 and CARTE["libelle"] == "Arriv" + E_AIGU + "e d'un salari" + E_AIGU
     + " et besoins de mat" + E_AIGU + "riel" and any(l["libelle"] == "Besoin 1" for l in CARTE["recapitulatif"]), (s, CARTE))
s, r = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_av_info"])
show("clic par un autre compte -> 404", s == 404, s)
debut = max_audit()
s, RECU = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_av_rh"])
show("clic du delegant -> validee, cree", s == 200 and RECU["statut"] == "validee" and RECU["resultat"] == "cree", (s, RECU))
lk = liens("zzav-c1")
C1_ID = lk[0].kikan_id if lk else None
show("arrivee ecrite une fois au clic : fiche et besoin", len(lk) == 1 and str(C1_ID) == RECU.get("reference")
     and len(besoins_de(C1_ID)) == 1 and besoins_de(C1_ID)[0].gamme == "Standard", [l.kikan_id for l in lk])
lignes = [a for a in audit_depuis(debut) if a.action == "api_arrivees_import"]
show("audit a deux identites (jeton et compte qui a clique), sans donnee du salarie", len(lignes) == 1
     and lignes[0].confirme_par == "sec_av_rh" and "FICTIF" not in (lignes[0].detail or "")
     and lignes[0].target == f"users/{C1_ID}", [(a.target, a.detail) for a in lignes])
relecture_validee(CONF, ASSIST, DEL, "cree")

s, R = call("PATCH", "/v1/users/zzav-c1?dry_run=true", {"nom": "FICTIF NOUVEAU", "statut": "actif"}, bearer=ASSIST, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
show("correction simulee : confirmation corrections.salarie, seulement les champs envoyes",
     CONF is not None and CONF["operation"] == "corrections.salarie"
     and sorted(c["champ"] for c in CONF["recapitulatif"]) == ["id_externe", "nom", "statut"], (s, R))
s, CARTE = call("GET", f"/confirmations/{CONF['id']}", cookie=JWT["sec_av_rh"]) if CONF else (0, None)
ligne_nom = next((l for l in (CARTE or {}).get("recapitulatif") or [] if l["champ"] == "nom"), {})
show("carte : valeur actuelle et nouvelle valeur", s == 200 and ligne_nom.get("avant") == "FICTIF"
     and ligne_nom.get("valeur") == "FICTIF NOUVEAU", (s, ligne_nom))
s, r = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_av_rh"])
u = fiche(C1_ID)
show("clic : fiche corrigee (nom remplace, statut actif)", s == 200 and r["resultat"] == "modifie" and u.nom == "FICTIF NOUVEAU"
     and u.statut == EmployeeStatus.actif, (s, r))
relecture_validee(CONF, ASSIST, DEL, "modifie")
s, R = call("PATCH", "/v1/users/zzav-c1?dry_run=true", {"nom": "FICTIF TROISIEME"}, bearer=ASSIST, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
with Session(engine) as ses:
    x = ses.get(User, C1_ID)
    x.nom = "FICTIF TROISIEME"
    ses.add(x)
    ses.commit()
s, r = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_av_rh"])
show("situation changee avant le clic (deja corrige) -> 409, annulee", s == 409, (s, r))


def fiche_changee_avant_le_clic(champs, champ_change, valeur):
    """Simule une correction, change la fiche dans l'interface avant le clic, clique : (statut, carte apres le clic)."""
    s, R = call("PATCH", "/v1/users/zzav-c1?dry_run=true", champs, bearer=ASSIST, delegation=DEL)
    conf = R.get("confirmation") if s == 200 else None
    if conf is None:
        return s, R
    with Session(engine) as ses:
        x = ses.get(User, C1_ID)
        setattr(x, champ_change, valeur)
        ses.add(x)
        ses.commit()
    s, _ = call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=JWT["sec_av_rh"])
    return s, call("GET", f"/confirmations/{conf['id']}", cookie=JWT["sec_av_rh"])[1]


s, carte = fiche_changee_avant_le_clic({"nom": "FICTIF QUATRE"}, "nom", "FICTIF AUTRE")
show("meme champ change entre la carte et le clic -> 409 situation_modifiee, la nouvelle valeur n'est pas ecrasee",
     s == 409 and fiche(C1_ID).nom == "FICTIF AUTRE" and carte["statut"] == "annulee" and carte["motif"] == "situation_modifiee",
     (s, carte, fiche(C1_ID).nom))
s, carte = fiche_changee_avant_le_clic({"prenom": "ZZAV Lea Bis"}, "service", "ZZAV Compta")
show("autre champ de la carte change avant le clic -> 409 situation_modifiee, rien ecrit",
     s == 409 and fiche(C1_ID).prenom != "ZZAV Lea Bis" and carte["motif"] == "situation_modifiee", (s, carte))
s, R1 = call("PUT", "/v1/users/zzav-c1?dry_run=true", {"email": "zzav.c1@exemple.test", "entite_code": "ZZAVA"}, bearer=ASSIST,
                 delegation=DEL)
s2, R2 = call("PATCH", "/v1/users/zzav-c1?dry_run=true", {"nom": "FICTIF CINQ"}, bearer=ASSIST, delegation=DEL)
c1 = call("GET", f"/confirmations/{R1['confirmation']['id']}", cookie=JWT["sec_av_rh"])[1] if R1.get("confirmation") else {}
c2 = call("GET", f"/confirmations/{R2['confirmation']['id']}", cookie=JWT["sec_av_rh"])[1] if R2.get("confirmation") else {}
show("PUT puis PATCH de la meme fiche : la premiere confirmation est remplacee, une seule reste en attente",
     c1.get("statut") == "annulee" and c1.get("motif") == "remplacee" and c2.get("statut") == "en_attente", (s, R1, s2, c1, c2))
s3, R3 = call("PUT", "/v1/users/zzav-c1?dry_run=true", {"email": "zzav.c1@exemple.test", "entite_code": "ZZAVA"}, bearer=ASSIST,
                 delegation=DEL)
c2 = call("GET", f"/confirmations/{R2['confirmation']['id']}", cookie=JWT["sec_av_rh"])[1] if R2.get("confirmation") else {}
show("PATCH puis PUT de la meme fiche : le PATCH est remplace", s3 == 200 and c2.get("motif") == "remplacee", (s3, c2))
with Session(engine) as ses:   # lien vers la fiche de ZZAVB dans l'espace d'identifiants de cet assistant pour ce compte
    rh = ses.exec(select(Account).where(Account.username == "sec_av_rh")).one()
    ses.add(ExternalLink(systeme=f"{SRC}#{rh.id}", objet="user", externe_id="zzav-bx", kikan_id=B1["id"]))
    ses.commit()
s1, r1 = call("PATCH", "/v1/users/zzav-bx?dry_run=true", {"nom": "X"}, bearer=ASSIST, delegation=DEL)
s2, r2 = call("PATCH", "/v1/users/zzav-inconnu?dry_run=true", {"nom": "X"}, bearer=ASSIST, delegation=DEL)
show("assistant d'un compte rh limite a ZZAVA : fiche liee de ZZAVB -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2,
     (s1, r1, s2, r2))
s, r = call("GET", "/v1/users/zzav-bx", bearer=ASSIST, delegation=DEL)
show("assistant : lecture de cette fiche de ZZAVB -> 404", s == 404, s)
s, R = call("PATCH", "/v1/users/zzav-c1?dry_run=true", {"statut": "actif"}, bearer=ASSIST, delegation=DEL)
show("correction sans effet : inchange, pas de confirmation", s == 200 and R["resultat"] == "inchange"
     and "confirmation" not in R, (s, R))

print("== Autorisation de premiere connexion : e-mail ou matricule change, par chaque chemin ==")
from app import glpi  # noqa: E402


def autorisee(n, **champs):
    """Fiche active autorisee pour 7 jours, liee a l'outil et a l'assistant du compte rh ; rend son identifiant."""
    corps = {"matricule": f"ZZAVLP{n}", "nom": "FICTIF", "prenom": f"ZZAV LP{n}", "entite_code": "ZZAVA", "email": f"zzav.lp{n}@exemple.test",
             "date_arrivee": AUJOURDHUI, **champs}
    st, rep = call("POST", "/v1/arrivees", {"id_externe": f"zzav-lp{n}", **{c: v for c, v in corps.items() if v}}, bearer=OUTIL)
    assert st in (200, 201), (st, rep)
    uid = liens(f"zzav-lp{n}")[0].kikan_id
    with Session(engine) as ses:
        rh = ses.exec(select(Account).where(Account.username == "sec_av_rh")).one()
        ses.add(ExternalLink(systeme=f"{SRC}#{rh.id}", objet="user", externe_id=f"zzav-lp{n}", kikan_id=uid))
        sal = ses.get(User, uid)
        # Sans e-mail, l'autorisation n'est donnee qu'avec un rapprochement par matricule : posee ici en base
        sans_email = not corps["email"]
        sal.premiere_liaison_jusqu_au = jour_local() + timedelta(days=7) if sans_email else None
        sal.premiere_liaison_autorisee = sans_email
        ses.add(sal)
        ses.commit()
    if not sans_email:
        st, rep = adm("POST", "/users/premiere-liaison", {"ids": [uid]})
        assert rep["autorises"] == [uid], (st, rep)
    return uid


def ecran(uid, n, **champs):
    lue = adm("GET", f"/users/{uid}")[1]
    return adm("PUT", f"/users/{uid}", {**{c: lue[c] for c in ("matricule", "nom", "prenom", "email", "entite_id", "date_arrivee")}, **champs})


def assistant(methode, n, champs):
    st, rep = call(methode, f"/v1/users/zzav-lp{n}?dry_run=true", champs, bearer=ASSIST, delegation=DEL)
    conf = rep.get("confirmation") if st == 200 else None
    if not conf:
        return st, rep
    return call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=JWT["sec_av_rh"])


def connecteur_glpi(n, **champs):
    config = glpi.GlpiConfig(True, "", True, [], [], {}, None, 0, {}, "")
    f = {"externe_id": f"zzav-lp{n}", "matricule": f"ZZAVLP{n}", "nom": "FICTIF", "prenom": f"ZZAV LP{n}", "entite_id": None,
         "date_arrivee": None, "email": None, "service": None, **champs}
    with Session(engine) as ses:
        return 200, glpi.import_apply(ses, config, glpi.Snapshot(users={f["externe_id"]: f}), [], [{"externe_id": f["externe_id"]}])


NEUF = "zzav.neuf{}@exemple.test"
CHEMINS = [
    ("ecran, e-mail", {}, lambda uid, n: ecran(uid, n, email=NEUF.format(n))),
    ("ecran, matricule", {}, lambda uid, n: ecran(uid, n, matricule=f"ZZAVLP{n}B")),
    ("PATCH /v1, e-mail", {}, lambda uid, n: call("PATCH", f"/v1/users/zzav-lp{n}", {"email": NEUF.format(n)}, bearer=OUTIL)),
    ("PATCH /v1, matricule efface", {}, lambda uid, n: call("PATCH", f"/v1/users/zzav-lp{n}", {"matricule": None}, bearer=OUTIL)),
    ("PUT /v1, e-mail complete", {"email": None}, lambda uid, n: call("PUT", f"/v1/users/zzav-lp{n}", {"email": NEUF.format(n)}, bearer=OUTIL)),
    ("lot /v1, matricule complete", {"matricule": None}, lambda uid, n: call(
        "POST", "/v1/users/_batch", {"items": [{"id_externe": f"zzav-lp{n}", "matricule": f"ZZAVLP{n}"}]}, bearer=OUTIL)),
    ("connecteur GLPI, e-mail complete", {"email": None}, lambda uid, n: connecteur_glpi(n, email=NEUF.format(n))),
    ("assistant, correction confirmee", {}, lambda uid, n: assistant("PATCH", n, {"email": NEUF.format(n)})),
    ("assistant, fiche completee", {"email": None}, lambda uid, n: assistant("PUT", n, {"email": NEUF.format(n), "entite_code": "ZZAVA"})),
]
for n, (chemin, champs, ecrire) in enumerate(CHEMINS):
    uid = autorisee(n, **champs)
    avant, debut = fiche(uid), max_audit()
    s, r = ecrire(uid, n)
    u, lignes = fiche(uid), [a for a in audit_depuis(debut) if a.action == "premiere_liaison_annulee"]
    show(f"{chemin} : autorisation annulee, une trace sans valeur", s == 200 and avant.premiere_liaison_autorisee
         and (u.email, u.matricule) != (avant.email, avant.matricule) and (u.premiere_liaison_jusqu_au, u.premiere_liaison_autorisee) == (None, False)
         and [(a.target, a.detail) for a in lignes] == [(f"users/{uid}", "e-mail ou matricule modifie")],
         (s, u.premiere_liaison_jusqu_au, len(lignes), r))
uid = autorisee(20)
debut = max_audit()
statuts = [ecran(uid, 20, email="ZZAV.LP20@Exemple.test ", matricule="zzavlp20")[0], ecran(uid, 20, nom="FICTIF BIS")[0],
           call("PATCH", "/v1/users/zzav-lp20", {"email": "zzav.lp20@exemple.test"}, bearer=OUTIL)[0],
           call("PATCH", "/v1/users/zzav-lp20?dry_run=true", {"email": NEUF.format(20)}, bearer=OUTIL)[0]]
u = fiche(uid)
show("casse, espaces, autre champ ou simulation : l'autorisation reste, aucune trace", statuts == [200] * 4 and u.premiere_liaison_autorisee
     and u.premiere_liaison_jusqu_au == jour_local() + timedelta(days=7)
     and not [a for a in audit_depuis(debut) if a.action == "premiere_liaison_annulee"], (statuts, u.premiere_liaison_jusqu_au))
s, r = call("POST", "/v1/arrivees", {"id_externe": "zzav-lp21", "nom": "FICTIF", "prenom": "ZZAV LP21", "entite_code": "ZZAVA",
                                     "date_arrivee": AUJOURDHUI}, bearer=OUTIL)
uid = liens("zzav-lp21")[0].kikan_id
rh_put = {"nom": "FICTIF", "prenom": "ZZAV LP21", "entite_id": fiche(uid).entite_id, "date_arrivee": AUJOURDHUI}
def rh_ecrit(email):
    s, _ = call("PUT", f"/users/{uid}", {**rh_put, "email": email, "matricule": "ZZAVLP21"}, bearer=JWT["sec_av_rh"])
    u = fiche(uid)
    return s, u.email, (u.premiere_liaison_jusqu_au, u.premiere_liaison_autorisee)


complete = rh_ecrit("zzav.lp21@exemple.test")
show("delai normal : la RH complete un champ vide, le delai reste", complete[:2] == (200, "zzav.lp21@exemple.test")
     and complete[2] == (jour_local() + timedelta(days=90), False), complete)
corrige = rh_ecrit(NEUF.format(21))
show("delai normal : la RH corrige un e-mail deja rempli, la fiche passe a valider",
     corrige == (200, NEUF.format(21), (None, False)), corrige)

print("== Fiche avec un compte du portail : champ vide rempli, par chaque chemin ==")


def avec_compte(n, **champs):
    """Fiche jamais liee, dans son delai automatique, qui a un compte du portail ; rend son identifiant."""
    corps = {"matricule": f"ZZAVLP{n}", "nom": "FICTIF", "prenom": f"ZZAV LP{n}", "entite_code": "ZZAVA",
             "email": f"zzav.lp{n}@exemple.test", "date_arrivee": AUJOURDHUI, **champs}
    st, rep = call("POST", "/v1/arrivees", {"id_externe": f"zzav-lp{n}", **{c: v for c, v in corps.items() if v}}, bearer=OUTIL)
    assert st in (200, 201), (st, rep)
    uid = liens(f"zzav-lp{n}")[0].kikan_id
    with Session(engine) as ses:
        rh = ses.exec(select(Account).where(Account.username == "sec_av_rh")).one()
        ses.add(ExternalLink(systeme=f"{SRC}#{rh.id}", objet="user", externe_id=f"zzav-lp{n}", kikan_id=uid))
        ses.commit()
    st, rep = adm("POST", f"/users/{uid}/compte-demandeur", {"mode": "mot_de_passe"})
    assert st == 201, (st, rep)
    return uid


def rh_complete(uid, n):
    lue = call("GET", f"/users/{uid}", cookie=JWT["sec_av_rh"])[1]
    corps = {c: lue[c] for c in ("matricule", "nom", "prenom", "entite_id", "date_arrivee")}
    return call("PUT", f"/users/{uid}", {**corps, "email": NEUF.format(n)}, bearer=JWT["sec_av_rh"])


REMPLIR = [("ecran RH, e-mail", {"email": None}, rh_complete),
           ("ecran informatique, matricule", {"matricule": None}, lambda uid, n: ecran(uid, n, matricule=f"ZZAVLP{n}"))]
REMPLIR += [(c, champs, ecrire) for c, champs, ecrire in CHEMINS
            if c in ("PUT /v1, e-mail complete", "lot /v1, matricule complete", "connecteur GLPI, e-mail complete",
                     "assistant, fiche completee")]
for n, (chemin, champs, ecrire) in enumerate(REMPLIR, 40):
    uid = avec_compte(n, **champs)
    avant, debut = fiche(uid), max_audit()
    s, r = ecrire(uid, n)
    u, lignes = fiche(uid), [a for a in audit_depuis(debut) if a.action == "premiere_liaison_annulee"]
    show(f"{chemin}, fiche avec compte : a valider, une trace sans valeur", s == 200
         and avant.premiere_liaison_jusqu_au is not None and (u.email, u.matricule) != (avant.email, avant.matricule)
         and u.premiere_liaison_jusqu_au is None
         and [(a.target, a.detail) for a in lignes] == [(f"users/{uid}", "e-mail ou matricule modifie")],
         (s, u.premiere_liaison_jusqu_au, len(lignes), r))

uid = avec_compte(49, email=None)
avant = fiche(uid)
s, r = call("PATCH", "/v1/users/zzav-lp49", {"email": NEUF.format(49)}, bearer=OUTIL)
u = fiche(uid)
show("PATCH /v1, fiche avec compte : ecriture refusee (409), fiche et delai inchanges",
     s == 409 and (u.email, u.premiere_liaison_jusqu_au) == (None, avant.premiere_liaison_jusqu_au), (s, r))

print("== Bilan ==")
print("ECHECS : %d" % fails)
sys.exit(1 if fails else 0)
