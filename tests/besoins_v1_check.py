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

"""Besoins de materiel par l'API /v1 (lot 0d-2) : liste (filtres salarie et statut), creation d'un besoin seul, changement de
statut, avec un jeton outil puis des jetons assistant (confirmation prouvee, regles du role de la personne).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/besoins_v1_check.py

Cas fonctionnels (simulation, creation, reprise idempotente, date souhaitee par defaut, transitions), droits (chaque droit seul
n'ouvre pas les autres), perimetre (404 identique a inexistant, aucune fuite dans la liste), refus de statut (409 : satisfait,
clos, deja ce statut ; 403 : regle du role, comme l'ecran), referentiel (gammes, 422), confirmation (carte, clic, situation
changee : statut ou besoin corrige entre la carte et le clic, role change ; cibles separees de la creation et du
statut), purge RGPD (lien externe du besoin supprime), audit sans donnee personnelle. Cree des entites ZZBE*, des comptes
sec_be_*, des jetons ZZBE* (source zzbe), des categories ZZBE et des salaries ZZBE (nettoyage : tests/cleanup_test_data.sql).
Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app import purge as purge_mod  # noqa: E402
from app.arrivees import INTROUVABLE as SALARIE_INTROUVABLE  # noqa: E402
from app.besoins_api import ID_EXTERNE_PRIS, INTROUVABLE  # noqa: E402
from app.besoins_regles import CLOS, DEJA_CE_STATUT, PRIS_EN_CHARGE, RH_ANNULE_SEULEMENT, SATISFAIT_PAR_REMISE  # noqa: E402
from app.confirmation_regles import CHAMPS_CONTEXTE, OPERATIONS  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import Account, ApiToken, AuditLog, Besoin, BesoinCategorie, EmployeeStatus, ExternalLink, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzbe"
DEMAIN = (jour_local() + timedelta(days=10)).isoformat()
PLUS_TARD = (jour_local() + timedelta(days=20)).isoformat()
INEXISTANT = 2_000_000_000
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


def max_audit():
    with Session(engine) as s:
        return max([a.id for a in s.exec(select(AuditLog)).all()] or [0])


def audit_depuis(debut):
    with Session(engine) as s:
        return s.exec(select(AuditLog).where(AuditLog.id > debut).order_by(AuditLog.id)).all()


def besoin(besoin_id):
    with Session(engine) as s:
        return s.get(Besoin, besoin_id)


def besoins_de(user_id):
    with Session(engine) as s:
        return s.exec(select(Besoin).where(Besoin.user_id == user_id).order_by(Besoin.id)).all()


def liens_besoin(ext):
    with Session(engine) as s:
        return s.exec(select(ExternalLink).where(ExternalLink.systeme.like(SRC + "%"), ExternalLink.objet == "besoin",
                                                 ExternalLink.externe_id == ext)).all()


def statut_force(besoin_id, statut):
    with Session(engine) as s:
        b = s.get(Besoin, besoin_id)
        b.statut = statut
        s.add(b)
        s.commit()


def role_force(username, role, globale):
    """Role et portee changes en base sans fermer les sessions (version de session inchangee) : cas d'une synchronisation
    d'annuaire qui ne revoquerait rien. L'ecran des comptes, lui, ferme les sessions et termine les delegations."""
    with Session(engine) as s:
        a = s.exec(select(Account).where(Account.username == username)).one()
        a.role, a.portee_globale = role, globale
        s.add(a)
        s.commit()


def carte(conf_id, compte):
    return call("GET", f"/confirmations/{conf_id}", cookie=JWT[compte])


def cliquer(conf, compte):
    return call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=JWT[compte]) \
        if conf else (0, None)


def statut_lu(conf, bearer, delegation):
    """Statut relu par l'assistant qui a propose la confirmation : (statut HTTP, corps de GET /v1/confirmations/{id})."""
    return call("GET", f"/v1/confirmations/{conf['id']}", bearer=bearer, delegation=delegation) if conf else (0, None)


def relecture_validee(conf, bearer, delegation, resultat):
    """Non-regression : apres un clic reussi, la relecture repondait 500 si le resultat sortait du modele de reponse."""
    s, r = statut_lu(conf, bearer, delegation)
    show(f"relecture /v1 apres validation ({(conf or {}).get('operation')}) : 200, validee, {resultat}", s == 200
         and isinstance(r, dict) and r.get("statut") == "validee" and r.get("resultat") == resultat and r.get("effet") == resultat
         and r.get("reference") is not None, (s, r))


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entites, categories, comptes, jetons, salaries ==")
ENT = {}
for code in ("ZZBEA", "ZZBEB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)
adm("POST", "/parametres/categories-besoin", {"nom": "ZZBE Portable"})
adm("POST", "/parametres/categories-besoin", {"nom": "ZZBE Ecran"})
CAT = next(c for c in adm("GET", "/parametres/categories-besoin")[1] if c["nom"] == "ZZBE Portable")
s, _ = adm("PUT", "/parametres/categories-besoin/%d/gammes" % CAT["id"], {"gammes": ["Standard", "Pro"]})
show("categories de besoin fictives et gammes", s == 200, s)

COMPTES = {"sec_be_rh": ("rh", {"entites": [ENT["ZZBEA"]]}), "sec_be_info": ("informatique", {})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
JWT = {nom: login(nom, PW) for nom in COMPTES}
show("comptes de test connectes (rh limite a ZZBEA, informatique)", all(JWT.values()), list(JWT))

TOUS = ["users_lecture", "arrivees_ecriture", "besoins_lecture", "besoins_ecriture", "besoins_statut", "referentiels_lecture"]


def jeton(nom, droits=TOUS, **kw):
    corps = {"nom": nom, "source": SRC, "droits": droits, "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return r.get("jeton") if s == 201 else None


OUTIL = jeton("ZZBE Outil global")
with Session(engine) as s:
    OUTIL_ID = s.exec(select(ApiToken.id).where(ApiToken.nom == "ZZBE Outil global").order_by(ApiToken.id.desc())).first()
LIMITE = jeton("ZZBE Outil limite A", portee_globale=False, entites=[ENT["ZZBEA"]])
LECTURE = jeton("ZZBE Besoins lecture", droits=["besoins_lecture"])
ECRITURE = jeton("ZZBE Besoins ecriture", droits=["besoins_ecriture"])
STATUT = jeton("ZZBE Besoins statut", droits=["besoins_statut"])
SALARIES = jeton("ZZBE Salaries seulement", droits=["users_lecture", "arrivees_ecriture"])
show("jetons outil crees (global, limite, un droit chacun, salaries seulement)",
     all([OUTIL, LIMITE, LECTURE, ECRITURE, STATUT, SALARIES]))


def arrivee(ext, entite, **champs):
    corps = {"id_externe": ext, "nom": "FICTIF", "prenom": "ZZBE " + ext, "date_arrivee": DEMAIN, "entite_code": entite, **champs}
    return call("POST", "/v1/arrivees", corps, bearer=OUTIL)


s, SA = arrivee("zzbe-sa", "ZZBEA")
s2, SB = arrivee("zzbe-sb", "ZZBEB")
show("salaries fictifs zzbe-sa (ZZBEA) et zzbe-sb (ZZBEB)", s == s2 == 200, (s, SA, s2, SB))
SA_ID, SB_ID = SA.get("id"), SB.get("id")


def creer(ext, salarie="zzbe-sa", token=OUTIL, dry=False, **champs):
    corps = {"id_externe": ext, "salarie_id_externe": salarie, "categorie": "ZZBE Ecran", **champs}
    return call("POST", "/v1/besoins" + ("?dry_run=true" if dry else ""), corps, bearer=token)


def statut(besoin_id, valeur, token=OUTIL, dry=False, delegation=None):
    return call("POST", f"/v1/besoins/{besoin_id}/statut" + ("?dry_run=true" if dry else ""), {"statut": valeur}, bearer=token,
                delegation=delegation)


print("== Referentiel des categories : gammes ==")
s, r = call("GET", "/v1/referentiels/categories-besoin", bearer=OUTIL)
elements = {e["code"]: e for e in r["elements"]} if s == 200 else {}
show("categories-besoin : gammes de la categorie, vides sinon", elements.get("ZZBE Portable", {}).get("gammes") == ["Standard", "Pro"]
     and elements.get("ZZBE Ecran", {}).get("gammes") == [], (s, elements.get("ZZBE Portable")))
s, r = call("GET", "/v1/referentiels/services", bearer=OUTIL)
show("autres referentiels : champ gammes present et vide", s == 200 and all(e["gammes"] == [] for e in r["elements"]), s)

print("== POST /v1/besoins (jeton outil) ==")
debut = max_audit()
s, r = creer("zzbe-b1", dry=True, categorie="zzbe portable", gamme="pro", quantite=2)
show("simulation : 200, cree, id null, date souhaitee = arrivee", s == 200 and r["simulation"] is True and r["resultat"] == "cree"
     and r["id"] is None and r["statut"] == "demande" and r["date_souhaitee"] == DEMAIN, (s, r))
show("simulation : rien ecrit", not liens_besoin("zzbe-b1") and not besoins_de(SA_ID), besoins_de(SA_ID))
s, B1 = creer("zzbe-b1", categorie="zzbe portable", gamme="pro", quantite=2, commentaire="  clavier   numerique ")
B1_ID = B1.get("id") if s == 200 else None
b = besoin(B1_ID) if B1_ID else None
show("creation : besoin en demande, categorie et gamme de la liste, auteur = jeton", s == 200 and B1["resultat"] == "cree"
     and b is not None and b.user_id == SA_ID and b.type == "ZZBE Portable" and b.gamme == "Pro" and b.quantite == 2
     and b.commentaire == "clavier numerique" and b.statut == "demande" and str(b.date_souhaitee) == DEMAIN
     and b.cree_par == "api:ZZBE Outil global", (s, B1, b and (b.type, b.gamme, b.cree_par)))
show("identifiant externe du besoin enregistre une fois", len(liens_besoin("zzbe-b1")) == 1)
s, r = creer("zzbe-b1", categorie="ZZBE Ecran")
show("reprise du meme id_externe : inchange, rien de plus", s == 200 and r["resultat"] == "inchange" and r["id"] == B1_ID
     and len(besoins_de(SA_ID)) == 1, (s, r))
s, r = creer("zzbe-b2", date_souhaitee=PLUS_TARD)
B2_ID = r.get("id") if s == 200 else None
show("date souhaitee fournie : gardee", s == 200 and str(besoin(B2_ID).date_souhaitee) == PLUS_TARD, (s, r))
s, r = creer("zzbe-r1", categorie="ZZBE Inexistante")
show("categorie inconnue -> 422, rien ecrit", s == 422 and "gorie de besoin inconnue" in r["detail"] and not liens_besoin("zzbe-r1"),
     (s, r))
s, r = creer("zzbe-r2", categorie="ZZBE Portable", gamme="XL")
show("gamme hors liste -> 422, rien ecrit", s == 422 and "Gamme" in r["detail"] and not liens_besoin("zzbe-r2"), (s, r))
s, r = creer("zzbe-r3", quantite=0)
show("quantite 0 -> 422", s == 422, s)
s, r = creer("zzbe-r4", statut="satisfait")
show("champ inconnu (statut) -> 422", s == 422, s)
s, r = creer(" zzbe-r5")
show("id_externe avec espace en bordure -> 422 (jamais modifie en silence)", s == 422, (s, r))
s1, r1 = creer("zzbe-r6", salarie="zzbe-inconnu")
s2, r2 = creer("zzbe-r7", salarie="zzbe-sb", token=LIMITE)
show("salarie inconnu ou hors perimetre -> meme 404", s1 == s2 == 404 and r1 == r2 and r1["detail"] == SALARIE_INTROUVABLE,
     (s1, r1, s2, r2))
s, r = creer("zzbe-bb1", salarie="zzbe-sb")
BB1_ID = r.get("id") if s == 200 else None
show("besoin fictif de ZZBEB (jeton global)", s == 200, (s, r))
s, r = creer("zzbe-bb1", token=LIMITE)
show("id_externe deja utilise hors perimetre -> 409 sans detail", s == 409 and r["detail"] == ID_EXTERNE_PRIS, (s, r))
s, r = creer("zzbe-d1", token=LECTURE)
s2, r2 = creer("zzbe-d2", token=STATUT)
s3, r3 = creer("zzbe-d3", token=SALARIES)
show("sans besoins_ecriture -> 403 (lecture, statut, arrivee n'ouvrent pas la creation)", s == s2 == s3 == 403
     and not liens_besoin("zzbe-d1"), (s, s2, s3))
s, r = creer("zzbe-e1", token=ECRITURE)
show("besoins_ecriture seul suffit a creer", s == 200 and r["resultat"] == "cree", (s, r))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_besoin")]
texte = " ".join(f"{a.target} {a.detail}" for a in lignes)
show("audit des besoins : simulation et ecriture, sans nom ni commentaire", any(a.action == "api_besoin" for a in lignes)
     and any(a.action == "api_besoin_simulation" for a in lignes) and "FICTIF" not in texte and "clavier" not in texte, texte[:160])

print("== GET /v1/besoins ==")
s, r = adm("POST", "/besoins", {"user_id": SA_ID, "type": "ZZBE Ecran"})
UI_ID = r.get("id") if s == 201 else None
show("besoin saisi dans l'interface (sans identifiant externe)", s == 201, (s, r))
s, r = call("GET", "/v1/besoins?salarie_id_externe=zzbe-sa", bearer=OUTIL)
par_id = {x["id"]: x for x in r} if s == 200 else {}
x = par_id.get(B1_ID, {})
show("liste d'un salarie : identifiants externes, entite, categorie, statut", s == 200 and x.get("id_externe") == "zzbe-b1"
     and x.get("salarie_id_externe") == "zzbe-sa" and x.get("entite_code") == "ZZBEA"
     and x.get("categorie") == "ZZBE Portable" and x.get("gamme") == "Pro" and x.get("statut") == "demande", (s, x))
show("liste d'un salarie : seulement ses besoins, ordre croissant", s == 200 and BB1_ID not in par_id
     and [y["id"] for y in r] == sorted(y["id"] for y in r) and UI_ID in par_id, list(par_id))
show("besoin saisi ailleurs : id_externe null", par_id.get(UI_ID, {}).get("id_externe", "absent") is None, par_id.get(UI_ID))
show("aucun champ du traitement, ni nom de compte ou de salarie, ni identifiant interne du salarie", s == 200
     and not ({"cree_par", "traite_par", "assignment_id", "salarie", "nom", "prenom", "salarie_id"} & set(x)), sorted(x))
s, r = call("GET", "/v1/besoins?limit=500", bearer=LIMITE)
show("jeton limite : aucun besoin de ZZBEB dans la liste", s == 200 and BB1_ID not in [y["id"] for y in r]
     and all(y["entite_code"] == "ZZBEA" for y in r), (s, len(r or [])))
s1, r1 = call("GET", "/v1/besoins?salarie_id_externe=zzbe-sb", bearer=LIMITE)
s2, r2 = call("GET", "/v1/besoins?salarie_id_externe=zzbe-inconnu", bearer=LIMITE)
show("filtre sur un salarie hors perimetre -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s, r = call("GET", "/v1/besoins?salarie_id_externe=zzbe-sa", bearer=LECTURE)
show("besoins_lecture seul suffit a lire", s == 200 and B1_ID in [y["id"] for y in r], s)
s, r = call("GET", "/v1/besoins", bearer=ECRITURE)
s2, r2 = call("GET", "/v1/besoins", bearer=STATUT)
s3, r3 = call("GET", "/v1/besoins", bearer=SALARIES)
show("sans besoins_lecture -> 403", s == s2 == s3 == 403, (s, s2, s3))
s, r = call("GET", "/v1/besoins?statut=inconnu", bearer=OUTIL)
show("statut de filtre inconnu -> 422", s == 422, s)

print("== POST /v1/besoins/{id}/statut (jeton outil : regles de l'informatique) ==")
debut = max_audit()
s, r = statut(B1_ID, "en_preparation", dry=True)
show("simulation : modifie, rien ecrit", s == 200 and r["simulation"] and r["statut"] == "en_preparation"
     and r["statut_precedent"] == "demande" and besoin(B1_ID).statut == "demande", (s, r))
s, r = statut(B1_ID, "en_preparation")
b = besoin(B1_ID)
show("prise en charge : en_preparation, traite par le jeton", s == 200 and r["resultat"] == "modifie" and b.statut == "en_preparation"
     and b.traite_par == "api:ZZBE Outil global", (s, r))
s, r = statut(B1_ID, "en_preparation")
show("deja ce statut -> 409", s == 409 and r["detail"] == DEJA_CE_STATUT, (s, r))
s, r = statut(B1_ID, "demande")
show("retour en demande", s == 200 and besoin(B1_ID).statut == "demande", (s, r))
s, r = statut(B1_ID, "satisfait")
show("satisfait -> 409 (resulte d'une remise)", s == 409 and r["detail"] == SATISFAIT_PAR_REMISE and besoin(B1_ID).statut == "demande",
     (s, r))
s, r = statut(B2_ID, "annule")
show("annulation", s == 200 and besoin(B2_ID).statut == "annule", (s, r))
s, r = statut(B2_ID, "demande")
show("besoin clos (annule) -> 409", s == 409 and r["detail"] == CLOS, (s, r))
s, r = call("GET", "/v1/besoins?salarie_id_externe=zzbe-sa&statut=annule", bearer=OUTIL)
show("filtre statut annule", s == 200 and [y["id"] for y in r] == [B2_ID], (s, r))
s, r = call("GET", "/v1/besoins?salarie_id_externe=zzbe-sa&statut=ouverts", bearer=OUTIL)
show("filtre ouverts : demande et en_preparation, sans les clos", s == 200 and B1_ID in [y["id"] for y in r]
     and B2_ID not in [y["id"] for y in r], (s, r))
s, r = statut(B1_ID, "termine")
show("statut inconnu -> 422", s == 422, s)
s1, r1 = statut(BB1_ID, "annule", token=LIMITE)
s2, r2 = statut(INEXISTANT, "annule", token=LIMITE)
show("besoin hors perimetre -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2 and r1["detail"] == INTROUVABLE
     and besoin(BB1_ID).statut == "demande", (s1, r1, s2, r2))
s, r = statut(0, "annule")
s2, r2 = statut(2 ** 40, "annule")
show("identifiant 0 ou hors des entiers de la base -> 422", s == s2 == 422, (s, s2))
s, r = statut(B1_ID, "annule", token=ECRITURE)
s2, r2 = statut(B1_ID, "annule", token=LECTURE)
show("sans besoins_statut -> 403", s == s2 == 403 and besoin(B1_ID).statut == "demande", (s, s2))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_besoin_statut")]
show("audit du statut : transition et cible, simulation distinguee", any(a.detail == f"demande -> en_preparation jeton={OUTIL_ID}"
     and a.target == f"besoins/{B1_ID}" and a.action == "api_besoin_statut" for a in lignes)
     and any(a.action == "api_besoin_statut_simulation" for a in lignes), [(a.action, a.detail) for a in lignes][:4])

print("== Interface : regles inchangees (meme fonction que /v1) ==")
s, r = call("POST", f"/besoins/{B1_ID}/statut", {"statut": "en_preparation"}, bearer=JWT["sec_be_rh"])
show("rh : prise en charge refusee (403, comme avant)", s == 403 and besoin(B1_ID).statut == "demande", (s, r))
s, r = call("POST", f"/besoins/{B1_ID}/statut", {"statut": "en_preparation"}, bearer=JWT["sec_be_info"])
show("informatique : prise en charge", s == 200 and besoin(B1_ID).statut == "en_preparation", (s, r))
s, r = call("POST", f"/besoins/{B1_ID}/statut", {"statut": "annule"}, bearer=JWT["sec_be_rh"])
show("rh : annulation d'un besoin pris en charge -> 409", s == 409 and r["detail"] == PRIS_EN_CHARGE, (s, r))
statut_force(B1_ID, "demande")

print("== Jeton assistant RH : regles du role rh, sous confirmation prouvee ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZBE Assistant RH", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["rh"]})
ASSIST, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=JWT["sec_be_rh"])
DEL = r["delegation"] if s == 201 else None
show("assistant RH et delegation du compte rh (ZZBEA)", bool(ASSIST and DEL), (s, r))
s, ME = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL)
show("droits du role rh : lecture, creation et statut des besoins", s == 200
     and {"besoins_lecture", "besoins_ecriture", "besoins_statut"} <= set(ME["droits"]), ME)
s, r = call("GET", "/v1/besoins?limit=500", bearer=ASSIST, delegation=DEL)
show("lecture limitee au perimetre de la personne (ZZBEA)", s == 200 and B1_ID in [y["id"] for y in r]
     and BB1_ID not in [y["id"] for y in r], (s, len(r or [])))
CORPS = {"id_externe": "zzbe-c1", "salarie_id_externe": "zzbe-sa", "categorie": "zzbe portable", "gamme": "standard"}
with Session(engine) as ses:   # la fiche zzbe-sa est liee dans l'espace d'identifiants de cet assistant pour ce compte
    rh = ses.exec(select(Account).where(Account.username == "sec_be_rh")).one()
    RH_ID = rh.id
    ses.add(ExternalLink(systeme=f"{SRC}#{rh.id}", objet="user", externe_id="zzbe-sa", kikan_id=SA_ID))
    ses.add(ExternalLink(systeme=f"{SRC}#{rh.id}", objet="user", externe_id="zzbe-sb", kikan_id=SB_ID))
    ses.commit()
s, r = call("POST", "/v1/besoins", CORPS, bearer=ASSIST, delegation=DEL)
show("ecriture directe -> 403 confirmation_requise", s == 403 and str(r["detail"]).startswith("confirmation_requise"), (s, r))
s, r = call("POST", "/v1/besoins?dry_run=true", {**CORPS, "commentaire": "ecran" + chr(0x202E)}, bearer=ASSIST, delegation=DEL)
show("caractere invisible -> 422, pas de confirmation", s == 422, (s, r))
s1, r1 = call("POST", "/v1/besoins?dry_run=true", {**CORPS, "salarie_id_externe": "zzbe-sb"}, bearer=ASSIST, delegation=DEL)
s2, r2 = call("POST", "/v1/besoins?dry_run=true", {**CORPS, "salarie_id_externe": "zzbe-inconnu"}, bearer=ASSIST, delegation=DEL)
show("salarie lie hors du perimetre de la personne -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s, R = call("POST", "/v1/besoins?dry_run=true", CORPS, bearer=ASSIST, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation besoins.creer, contenu normalise, date souhaitee par defaut visible", CONF is not None
     and CONF["operation"] == "besoins.creer" and recap.get("categorie") == "ZZBE Portable" and recap.get("gamme") == "Standard"
     and recap.get("date_souhaitee") == DEMAIN and "salarie" not in recap, (s, R))
show("rien ecrit avant le clic", not liens_besoin("zzbe-c1"))
s, CARTE = call("GET", f"/confirmations/{CONF['id']}", cookie=JWT["sec_be_rh"]) if CONF else (0, None)
lignes_carte = (CARTE or {}).get("recapitulatif") or []
show("carte : libelle du besoin, salarie nomme en premier (relu par Kikan)", s == 200
     and CARTE["libelle"] == OPERATIONS["besoins.creer"] and lignes_carte[0]["champ"] == "salarie"
     and lignes_carte[0]["libelle"] == CHAMPS_CONTEXTE["salarie"] and lignes_carte[0]["valeur"] == "ZZBE zzbe-sa FICTIF"
     and CARTE["entite"] == "Filiale fictive A", (s, CARTE))
s, r = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_be_info"])
show("clic par un autre compte -> 404", s == 404, s)
debut = max_audit()
s, RECU = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_be_rh"])
show("clic du delegant -> validee, cree", s == 200 and RECU["statut"] == "validee" and RECU["resultat"] == "cree", (s, RECU))
lk = liens_besoin("zzbe-c1")
C1_ID = lk[0].kikan_id if lk else None
c1 = besoin(C1_ID) if C1_ID else None
show("besoin ecrit une fois au clic, dans l'espace d'identifiants de la personne", len(lk) == 1 and lk[0].systeme == f"{SRC}#{RH_ID}"
     and str(C1_ID) == RECU.get("reference") and c1.user_id == SA_ID and c1.gamme == "Standard" and str(c1.date_souhaitee) == DEMAIN
     and c1.cree_par == "api:ZZBE Assistant RH", [(l.systeme, l.kikan_id) for l in lk])
lignes = [a for a in audit_depuis(debut) if a.action == "api_besoins_import"]
show("audit a deux identites (jeton et compte qui a clique)", len(lignes) == 1 and lignes[0].confirme_par == "sec_be_rh"
     and lignes[0].target == f"besoins/{C1_ID}", [(a.target, a.detail) for a in lignes])
relecture_validee(CONF, ASSIST, DEL, "cree")

s, SA2 = arrivee("zzbe-sa2", "ZZBEA")
s1, R = call("POST", "/v1/besoins?dry_run=true", {**CORPS, "id_externe": "zzbe-c2"}, bearer=ASSIST, delegation=DEL)
CONF = R.get("confirmation") if s1 == 200 else None
with Session(engine) as ses:   # le lien zzbe-sa de cet assistant designe desormais une autre fiche
    lien = ses.exec(select(ExternalLink).where(ExternalLink.systeme == f"{SRC}#{RH_ID}", ExternalLink.objet == "user",
                                               ExternalLink.externe_id == "zzbe-sa")).one()
    lien.kikan_id = SA2["id"]
    ses.add(lien)
    ses.commit()
s2, r2 = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_be_rh"]) \
    if CONF else (0, None)
show("salarie designe change entre la carte et le clic -> 409, rien ecrit", s == s1 == 200 and s2 == 409
     and not liens_besoin("zzbe-c2") and not besoins_de(SA2["id"]), (s, s1, s2, r2))
with Session(engine) as ses:
    lien = ses.exec(select(ExternalLink).where(ExternalLink.systeme == f"{SRC}#{RH_ID}", ExternalLink.objet == "user",
                                               ExternalLink.externe_id == "zzbe-sa")).one()
    lien.kikan_id = SA_ID
    ses.add(lien)
    ses.commit()

s, r = statut(C1_ID, "en_preparation", token=ASSIST, dry=True, delegation=DEL)
show("rh : prise en charge refusee (403 comme l'ecran, refus lie au role), pas de confirmation", s == 403
     and r["detail"] == RH_ANNULE_SEULEMENT and "confirmation" not in (r or {}), (s, r))
s, r = statut(C1_ID, "satisfait", token=ASSIST, dry=True, delegation=DEL)
show("rh : satisfait -> 409", s == 409 and r["detail"] == SATISFAIT_PAR_REMISE, (s, r))
s, R = statut(C1_ID, "annule", token=ASSIST, dry=True, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
show("rh : annulation d'un besoin en demande simulee -> confirmation statuts.besoin", CONF is not None
     and CONF["operation"] == "statuts.besoin" and besoin(C1_ID).statut == "demande"
     and [(c["champ"], c["valeur"]) for c in CONF["recapitulatif"]]
     == [("besoin_id", str(C1_ID)), ("statut_precedent", "demande"), ("statut", "annule")], (s, R))
s, CARTE = call("GET", f"/confirmations/{CONF['id']}", cookie=JWT["sec_be_rh"]) if CONF else (0, None)
lignes_carte = {l["champ"]: l["valeur"] for l in (CARTE or {}).get("recapitulatif") or []}
show("carte du statut : salarie, besoin vise, statut de depart fige et nouveau statut", s == 200
     and lignes_carte.get("salarie") == "ZZBE zzbe-sa FICTIF" and lignes_carte.get("statut_precedent") == "demande"
     and lignes_carte.get("statut") == "annule" and str(lignes_carte.get("besoin", "")).startswith("ZZBE Portable, gamme Standard")
     and CARTE["libelle"] == OPERATIONS["statuts.besoin"], (s, lignes_carte))
debut = max_audit()
s, RECU = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_be_rh"])
show("clic : besoin annule", s == 200 and RECU["resultat"] == "modifie" and RECU["reference"] == str(C1_ID)
     and besoin(C1_ID).statut == "annule", (s, RECU))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("audit du clic : meme action que la route directe (api_besoin_statut), confirme par la personne",
     [(a.action, a.target, a.confirme_par) for a in lignes] == [("api_besoin_statut", f"besoins/{C1_ID}", "sec_be_rh")],
     [(a.action, a.target, a.confirme_par) for a in lignes])
relecture_validee(CONF, ASSIST, DEL, "modifie")

s, R = statut(B1_ID, "annule", token=ASSIST, dry=True, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
s0, _ = statut(B1_ID, "en_preparation")   # l'informatique prend le besoin en charge entre la simulation et le clic
s, r = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_be_rh"]) \
    if CONF else (0, None)
show("situation changee avant le clic (pris en charge) -> 409, rien ecrit", s0 == 200 and s == 409
     and besoin(B1_ID).statut == "en_preparation", (s0, s, r))
s, r = statut(B1_ID, "annule", token=ASSIST, dry=True, delegation=DEL)
show("rh : annuler un besoin pris en charge -> 409", s == 409 and r["detail"] == PRIS_EN_CHARGE, (s, r))
s1, r1 = statut(BB1_ID, "annule", token=ASSIST, dry=True, delegation=DEL)
s2, r2 = statut(INEXISTANT, "annule", token=ASSIST, dry=True, delegation=DEL)
show("besoin hors du perimetre de la personne -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2, (s1, s2))
s, r = statut(B1_ID, "annule", token=ASSIST, delegation=DEL)
show("statut sans simulation -> 403 confirmation_requise", s == 403 and str(r["detail"]).startswith("confirmation_requise"), (s, r))

print("== Besoin modifie entre la carte et le clic (statut) ==")
MODIFS = {"quantite": {"quantite": 3}, "commentaire": {"commentaire": "dock usb-c"},
          "date souhaitee": {"date_souhaitee": PLUS_TARD}, "gamme": {"gamme": "Pro"}, "categorie": {"type": "ZZBE Ecran"}}
for n, (champ, corps) in enumerate(MODIFS.items()):
    s0, r0 = creer(f"zzbe-i{n}", categorie="ZZBE Portable", gamme="Standard", commentaire="dock")
    I1_ID = r0.get("id") if s0 == 200 else None
    s1, R = statut(I1_ID, "annule", token=ASSIST, dry=True, delegation=DEL)
    CONF = R.get("confirmation") if s1 == 200 else None
    s2, _ = carte(CONF["id"], "sec_be_rh") if CONF else (0, None)   # la personne lit la carte...
    s3, r3 = adm("PUT", f"/besoins/{I1_ID}", corps)                  # ... pendant que le besoin est modifie a l'ecran
    s4, r4 = cliquer(CONF, "sec_be_rh")
    s5, C = carte(CONF["id"], "sec_be_rh") if CONF else (0, None)
    show(f"{champ} modifie entre la carte et le clic -> 409 situation_modifiee, rien ecrit", s0 == s1 == s2 == s3 == 200
         and s4 == 409 and C["motif"] == "situation_modifiee" and besoin(I1_ID).statut == "demande", (s1, s2, s3, s4, r4))

print("== Cibles separees : creation d'un besoin et statut d'un besoin ==")
s, r = creer("zzbe-m1")
I1_ID = r.get("id") if s == 200 else None
s1, R1 = statut(I1_ID, "annule", token=ASSIST, dry=True, delegation=DEL)
CONF_S = R1.get("confirmation") if s1 == 200 else None
s2, R2 = call("POST", "/v1/besoins?dry_run=true", {**CORPS, "id_externe": f"besoins/{I1_ID}"}, bearer=ASSIST, delegation=DEL)
CONF_B = R2.get("confirmation") if s2 == 200 else None
s3, C = carte(CONF_S["id"], "sec_be_rh") if CONF_S else (0, None)
show("id_externe 'besoins/<id>' : la creation ne remplace pas le statut en attente du besoin <id>", CONF_S is not None
     and CONF_B is not None and s3 == 200 and C["statut"] == "en_attente", (s1, s2, s3, C and (C["statut"], C["motif"])))
s4, R4 = statut(I1_ID, "annule", token=ASSIST, dry=True, delegation=DEL)
s5, C = carte(CONF_B["id"], "sec_be_rh") if CONF_B else (0, None)
s6, C_S = carte(CONF_S["id"], "sec_be_rh") if CONF_S else (0, None)
show("un nouveau statut ne remplace pas la creation, mais remplace le statut precedent du meme besoin", s4 == s5 == s6 == 200
     and C["statut"] == "en_attente" and C_S["statut"] == "annulee" and C_S["motif"] == "remplacee",
     (s4, s5, C and C["statut"], C_S and (C_S["statut"], C_S["motif"])))
for conf in (CONF_B, R4.get("confirmation")):   # la personne refuse les propositions restantes (plafond)
    if conf:
        call("POST", f"/confirmations/{conf['id']}/refuser", {}, cookie=JWT["sec_be_rh"])

print("== Jeton assistant informatique : regles du role informatique ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZBE Assistant info", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["informatique"]})
ASSIST_I, TID_I = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID_I}, cookie=JWT["sec_be_info"])
DEL_I = r["delegation"] if s == 201 else None
show("assistant informatique et delegation", bool(ASSIST_I and DEL_I), (s, r))
s, R = statut(B1_ID, "demande", token=ASSIST_I, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
show("informatique : retour en demande simule -> confirmation", CONF is not None and CONF["operation"] == "statuts.besoin", (s, R))
s, r = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_be_info"]) \
    if CONF else (0, None)
b = besoin(B1_ID)
show("clic : retour en demande, traite par l'assistant", s == 200 and b.statut == "demande" and b.traite_par == "api:ZZBE Assistant info",
     (s, r))
s, R = statut(B1_ID, "annule", token=ASSIST_I, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
s0, _ = statut(B1_ID, "en_preparation")   # un collegue prend le besoin en charge pendant que la carte est ouverte
s, r = call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=JWT["sec_be_info"]) \
    if CONF else (0, None)
show("statut de depart change avant le clic (annuler reste permis) -> 409, rien ecrit", CONF is not None and s0 == 200
     and s == 409 and besoin(B1_ID).statut == "en_preparation", (s0, s, r))
s, r = statut(B1_ID, "satisfait", token=ASSIST_I, dry=True, delegation=DEL_I)
show("informatique : satisfait -> 409 (resulte d'une remise)", s == 409, (s, r))

print("== Role de la personne change entre la simulation et le clic -> droit retire ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZBE Assistant mixte", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["rh", "informatique"]})
ASSIST_M, TID_M = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID_M}, cookie=JWT["sec_be_info"])
DEL_M = r["delegation"] if s == 201 else None
s1, R = statut(B1_ID, "demande", token=ASSIST_M, dry=True, delegation=DEL_M)   # B1 est en preparation
CONF = R.get("confirmation") if s1 == 200 else None
role_force("sec_be_info", "rh", True)
try:
    s2, r2 = cliquer(CONF, "sec_be_info")
    s3, C = carte(CONF["id"], "sec_be_info") if CONF else (0, None)
finally:
    role_force("sec_be_info", "informatique", False)
show("informatique devenue rh avant le clic : 403 droit_retire (pas 'hors perimetre'), rien ecrit", CONF is not None
     and s2 == 403 and C["motif"] == "droit_retire" and besoin(B1_ID).statut == "en_preparation",
     (s1, s2, r2, C and C["motif"], besoin(B1_ID).statut))

print("== Purge RGPD : le lien externe du besoin disparait avec lui ==")
s, P = arrivee("zzbe-purge", "ZZBEA")
s2, r2 = creer("zzbe-bp", salarie="zzbe-purge")
BP_ID = r2.get("id") if s2 == 200 else None
with Session(engine) as ses:
    u = ses.get(User, P["id"])
    u.statut, u.date_sortie = EmployeeStatus.sorti, date(2000, 1, 1)
    ses.add(u)
    ses.commit()
    purge_mod.purger(ses, "test", ids=[P["id"]], today=date(2100, 1, 1))
show("salarie purge : besoin et identifiant externe du besoin supprimes", s == s2 == 200 and besoin(BP_ID) is None
     and not liens_besoin("zzbe-bp"), (s, s2, BP_ID))
s, r = statut(BP_ID, "annule")
show("besoin purge -> 404", s == 404, s)
s, r = creer("zzbe-bp", salarie="zzbe-sa")
show("son identifiant externe est de nouveau libre", s == 200 and r["resultat"] == "cree", (s, r))

print("== Correction d'un besoin (#758) : PUT /v1/besoins/{besoin_id} ==")
def corriger(bid, corps, *, token=OUTIL, dry=False, delegation=None):
    q = "?dry_run=true" if dry else ""
    return call("PUT", f"/v1/besoins/{bid}{q}", corps, bearer=token, delegation=delegation)

s0, r0 = creer("zzbe-cor1", categorie="ZZBE Portable", gamme="Standard", commentaire="Commentaire secret existant", date_souhaitee=DEMAIN)
COR1 = r0.get("id") if s0 == 200 else None
show("jeton outil correction (sans dry_run) -> 403 avant toute recherche",
     corriger(INEXISTANT, {"gamme": "Pro"}, token=OUTIL)[0] == 403)
show("jeton outil correction (avec dry_run) -> 403",
     corriger(COR1, {"gamme": "Pro"}, token=OUTIL, dry=True)[0] == 403)
s_dir, _ = corriger(COR1, {"gamme": "Pro"}, token=ASSIST, delegation=DEL)
show("assistant correction sans simulation -> 403", s_dir == 403, s_dir)
s_inc, r_inc = corriger(COR1, {"gamme": "Standard"}, token=ASSIST, dry=True, delegation=DEL)
show("champ identique : resultat inchange, sans confirmation, sans commentaire secret",
     s_inc == 200 and set(r_inc) == {"simulation", "resultat", "id", "statut", "champs"}
     and r_inc["resultat"] == "inchange" and r_inc["champs"] == []
     and "Commentaire secret existant" not in json.dumps(r_inc), (s_inc, r_inc))
s_sim, r_sim = corriger(COR1, {"gamme": "pro", "quantite": 2, "date_souhaitee": PLUS_TARD},
                        token=ASSIST, dry=True, delegation=DEL)
CONF_COR = r_sim.get("confirmation") if s_sim == 200 else None
b_avant = besoin(COR1)
show("assistant rh simulation sur demande : reponse concise sans commentaire secret, casse canonique Pro",
     s_sim == 200 and set(r_sim) == {"simulation", "resultat", "id", "statut", "champs", "confirmation"}
     and set(r_sim["champs"]) == {"gamme", "quantite", "date_souhaitee"}
     and "Commentaire secret existant" not in json.dumps(r_sim)
     and CONF_COR is not None and CONF_COR["operation"] == "besoins_correction.besoin"
     and {l["champ"]: l["valeur"] for l in CONF_COR["recapitulatif"]}.get("gamme") == "Pro"
     and b_avant.gamme == "Standard" and b_avant.quantite == 1, (s_sim, r_sim))
s_c, C_COR = carte(CONF_COR["id"], "sec_be_rh") if CONF_COR else (0, None)
lignes_cor = {l["champ"]: l for l in (C_COR or {}).get("recapitulatif") or []}
show("carte montre salarie et avant/apres des seuls champs modifies (pas commentaire)",
     s_c == 200 and "commentaire" not in lignes_cor
     and lignes_cor.get("salarie", {}).get("valeur") == "ZZBE zzbe-sa FICTIF"
     and lignes_cor.get("gamme", {}).get("avant") == "Standard" and lignes_cor.get("gamme", {}).get("valeur") == "Pro"
     and lignes_cor.get("quantite", {}).get("avant") == "1" and lignes_cor.get("quantite", {}).get("valeur") == "2",
     (s_c, lignes_cor))
debut = max_audit()
s_ok, r_ok = cliquer(CONF_COR, "sec_be_rh")
b_apres = besoin(COR1)
lignes_audit = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("clic applique la correction et la trace",
     s_ok == 200 and r_ok["resultat"] == "modifie" and b_apres.gamme == "Pro" and b_apres.quantite == 2
     and str(b_apres.date_souhaitee) == PLUS_TARD
     and [(a.action, a.target, a.confirme_par) for a in lignes_audit] == [("api_besoin_correction", f"besoins/{COR1}", "sec_be_rh")],
     (s_ok, r_ok))

s_cat, r_cat = corriger(COR1, {"categorie": "ZZBE Ecran"}, token=ASSIST, dry=True, delegation=DEL)
CONF_CAT = r_cat.get("confirmation") if s_cat == 200 else None
_, C_CAT = carte(CONF_CAT["id"], "sec_be_rh") if CONF_CAT else (0, None)
lignes_cat = {l["champ"]: l for l in (C_CAT or {}).get("recapitulatif") or []}
s_cat_ok, _ = cliquer(CONF_CAT, "sec_be_rh") if CONF_CAT else (0, None)
show("changement categorie efface gamme incompatible sur carte puis au clic",
     s_cat == 200 and CONF_CAT is not None and set(r_cat["champs"]) == {"categorie", "gamme"}
     and lignes_cat.get("categorie", {}).get("avant") == "ZZBE Portable"
     and lignes_cat.get("categorie", {}).get("valeur") == "ZZBE Ecran"
     and lignes_cat.get("gamme", {}).get("avant") == "Pro" and lignes_cat.get("gamme", {}).get("valeur") is None
     and s_cat_ok == 200 and besoin(COR1).type == "ZZBE Ecran" and besoin(COR1).gamme is None,
     (s_cat, lignes_cat, s_cat_ok))

s_com, r_com = corriger(COR1, {"commentaire": "Note secrete ZZBE_COR1"}, token=ASSIST, dry=True, delegation=DEL)
CONF_COM = r_com.get("confirmation") if s_com == 200 else None
debut = max_audit()
s_com_ok, _ = cliquer(CONF_COM, "sec_be_rh") if CONF_COM else (0, None)
texte_audit = " ".join(f"{a.action} {a.target} {a.detail}" for a in audit_depuis(debut))
show("commentaire libre applique au clic et jamais recopie dans les logs",
     s_com_ok == 200 and besoin(COR1).commentaire == "Note secrete ZZBE_COR1"
     and "Note secrete ZZBE_COR1" not in texte_audit, (s_com, s_com_ok, texte_audit))

statut(COR1, "en_preparation")
s_rh_prep, _ = corriger(COR1, {"quantite": 3}, token=ASSIST, dry=True, delegation=DEL)
show("assistant rh sur en_preparation -> 409", s_rh_prep == 409, s_rh_prep)
s_it_prep, r_it_prep = corriger(COR1, {"quantite": 3}, token=ASSIST_I, dry=True, delegation=DEL_I)
CONF_IT = r_it_prep.get("confirmation") if s_it_prep == 200 else None
s_it_ok, _ = cliquer(CONF_IT, "sec_be_info") if CONF_IT else (0, None)
show("assistant informatique sur en_preparation -> 200 + clic applique",
     s_it_prep == 200 and CONF_IT is not None and s_it_ok == 200 and besoin(COR1).quantite == 3, (s_it_prep, s_it_ok))

s0_clos, r0_clos = creer("zzbe-cor-clos", categorie="ZZBE Portable", gamme="Standard")
CLOS_ID = r0_clos.get("id") if s0_clos == 200 else None
statut(CLOS_ID, "annule")
show("besoin clos -> 409", corriger(CLOS_ID, {"quantite": 2}, token=ASSIST_I, dry=True, delegation=DEL_I)[0] == 409)
s_hp, r_hp = corriger(BB1_ID, {"quantite": 2}, token=ASSIST, dry=True, delegation=DEL)
s_nx, r_nx = corriger(INEXISTANT, {"quantite": 2}, token=ASSIST, dry=True, delegation=DEL)
show("besoin hors droits/perimetre -> 404 identique a inexistant", s_hp == s_nx == 404 and r_hp == r_nx, (s_hp, s_nx))

for n, (champ, corps) in enumerate(MODIFS.items()):
    s_m, r_m = creer(f"zzbe-cm{n}", categorie="ZZBE Portable", gamme="Standard", commentaire="dock")
    CM_ID = r_m.get("id") if s_m == 200 else None
    s_sim_m, R_M = corriger(CM_ID, {"quantite": 4}, token=ASSIST, dry=True, delegation=DEL)
    CONF_M = R_M.get("confirmation") if s_sim_m == 200 else None
    adm("PUT", f"/besoins/{CM_ID}", corps)
    s_clk, _ = cliquer(CONF_M, "sec_be_rh") if CONF_M else (0, None)
    attendu_q = 3 if champ == "quantite" else 1
    show(f"correction {champ} modifie a l'ecran avant clic -> 409, quantite non ecrasee",
         s_clk == 409 and besoin(CM_ID).quantite == attendu_q, (s_sim_m, s_clk, besoin(CM_ID).quantite))

s0_dr, r0_dr = creer("zzbe-cor-dr", categorie="ZZBE Portable", gamme="Standard")
DR_ID = r0_dr.get("id") if s0_dr == 200 else None
s1_dr, R_DR = corriger(DR_ID, {"quantite": 5}, token=ASSIST_M, dry=True, delegation=DEL_M)
CONF_DR = R_DR.get("confirmation") if s1_dr == 200 else None
role_force("sec_be_info", "lecture", True)
try:
    s2_dr, _ = cliquer(CONF_DR, "sec_be_info") if CONF_DR else (0, None)
    s3_dr, C_DR = carte(CONF_DR["id"], "sec_be_info") if CONF_DR else (0, None)
finally:
    role_force("sec_be_info", "informatique", False)
show("compte qui perd son droit avant clic -> 403 droit_retire, rien ecrit",
     CONF_DR is not None and s2_dr == 403 and C_DR["motif"] == "droit_retire" and besoin(DR_ID).quantite == 1,
     (s1_dr, s2_dr, C_DR and C_DR["motif"]))

# 1) Gamme non affichee sur la carte devenue incompatible avant le clic -> 409 situation_modifiee, rien ecrit
with Session(engine) as s:
    cat_ec = s.exec(select(BesoinCategorie).where(BesoinCategorie.nom == "ZZBE Ecran")).first()
    anc_gammes_ec = list(cat_ec.gammes or [])
    cat_ec.gammes = ["Standard", "XL"]
    s.add(cat_ec)
    s.commit()
try:
    s0_g1, r0_g1 = creer("zzbe-cor-g1", categorie="ZZBE Portable", gamme="Standard")
    G1_ID = r0_g1.get("id") if s0_g1 == 200 else None
    s1_g1, R_G1 = corriger(G1_ID, {"categorie": "ZZBE Ecran"}, token=ASSIST_M, dry=True, delegation=DEL_M)
    CONF_G1 = R_G1.get("confirmation") if s1_g1 == 200 else None
    with Session(engine) as s:
        cat_ec = s.exec(select(BesoinCategorie).where(BesoinCategorie.nom == "ZZBE Ecran")).first()
        cat_ec.gammes = ["XL"]
        s.add(cat_ec)
        s.commit()
    s2_g1, _ = cliquer(CONF_G1, "sec_be_info") if CONF_G1 else (0, None)
    s3_g1, C_G1 = carte(CONF_G1["id"], "sec_be_info") if CONF_G1 else (0, None)
finally:
    with Session(engine) as s:
        cat_ec = s.exec(select(BesoinCategorie).where(BesoinCategorie.nom == "ZZBE Ecran")).first()
        cat_ec.gammes = anc_gammes_ec
        s.add(cat_ec)
        s.commit()
b_g1 = besoin(G1_ID) if G1_ID else None
show("gamme retiree entre carte et clic (categorie seule sur carte) -> 409 situation_modifiee, rien ecrit",
     s1_g1 == 200 and R_G1.get("champs") == ["categorie"] and s2_g1 == 409
     and C_G1 is not None and C_G1["statut"] == "annulee" and C_G1["motif"] == "situation_modifiee"
     and b_g1 is not None and b_g1.type == "ZZBE Portable" and b_g1.gamme == "Standard",
     (s1_g1, R_G1.get("champs"), s2_g1, C_G1 and (C_G1["statut"], C_G1["motif"]), b_g1 and (b_g1.type, b_g1.gamme)))

# 2) Gamme proposee explicitement puis retiree de la liste avant le clic -> refus, rien ecrit
s0_g2, r0_g2 = creer("zzbe-cor-g2", categorie="ZZBE Portable", gamme="Standard")
G2_ID = r0_g2.get("id") if s0_g2 == 200 else None
s1_g2, R_G2 = corriger(G2_ID, {"gamme": "Pro"}, token=ASSIST_M, dry=True, delegation=DEL_M)
CONF_G2 = R_G2.get("confirmation") if s1_g2 == 200 else None
with Session(engine) as s:
    cat_po = s.exec(select(BesoinCategorie).where(BesoinCategorie.nom == "ZZBE Portable")).first()
    anc_gammes_po = list(cat_po.gammes or [])
    cat_po.gammes = ["Standard"]
    s.add(cat_po)
    s.commit()
try:
    s2_g2, _ = cliquer(CONF_G2, "sec_be_info") if CONF_G2 else (0, None)
    s3_g2, C_G2 = carte(CONF_G2["id"], "sec_be_info") if CONF_G2 else (0, None)
finally:
    with Session(engine) as s:
        cat_po = s.exec(select(BesoinCategorie).where(BesoinCategorie.nom == "ZZBE Portable")).first()
        cat_po.gammes = anc_gammes_po
        s.add(cat_po)
        s.commit()
b_g2 = besoin(G2_ID) if G2_ID else None
show("gamme explicite retiree entre carte et clic -> refus, rien ecrit",
     s1_g2 == 200 and s2_g2 in (409, 422) and C_G2 is not None and C_G2["statut"] == "annulee"
     and b_g2 is not None and b_g2.gamme == "Standard",
     (s1_g2, s2_g2, C_G2 and (C_G2["statut"], C_G2["motif"]), b_g2 and b_g2.gamme))

# 3) {} et categorie: null -> 422 sans carte
s_vide, r_vide = corriger(G1_ID, {}, token=ASSIST_M, dry=True, delegation=DEL_M)
s_cat_nul, r_cat_nul = corriger(G1_ID, {"categorie": None}, token=ASSIST_M, dry=True, delegation=DEL_M)
show("corps vide {} et categorie null -> 422 sans carte",
     s_vide == 422 and isinstance(r_vide, dict) and "confirmation" not in r_vide
     and s_cat_nul == 422 and isinstance(r_cat_nul, dict) and "confirmation" not in r_cat_nul,
     (s_vide, s_cat_nul))

print("== Bilan ==")
print("ECHECS : %d" % fails)
sys.exit(1 if fails else 0)
