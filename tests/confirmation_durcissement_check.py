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

"""Durcissement de la confirmation prouvee (lot 0c-1, relecture de securite independante).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/confirmation_durcissement_check.py

Un cas par constat de la relecture : demande de poste par un assistant (delegant trace, pas d'auto-validation, lecture
cloisonnee, plafond, purge des demandes oubliees), chemin /v1 sans donnee personnelle dans le journal, cible effacee apres
l'attente, contenu normalise et canonique avant l'empreinte, operation "lier" distincte, pas d'oracle de perimetre par
id_externe, plafond de confirmations en attente, delegations terminees a la deconnexion, a la revocation du jeton ou des
sessions, une seule delegation active, refus d'ecriture en profondeur, lectures /confirmations en session du navigateur.
Cree des entites ZZGN*, des comptes sec_gn_*, des jetons ZZGN* (source zzgn), des salaries, materiels et demandes de poste
ZZGN (nettoyage : tests/cleanup_test_data.sql). Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier
reste en ASCII : les caracteres invisibles sont construits avec chr().
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (Account, ApiDelegation, ApiToken, AuditLog, Confirmation, PosteDemande, utcnow)  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzgn"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, payload=None, bearer=None, cookie=None, csrf=True, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        if csrf:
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


def conf_db(cid):
    with Session(engine) as s:
        return s.get(Confirmation, cid)


def demande_db(did):
    with Session(engine) as s:
        return s.get(PosteDemande, did)


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entites, comptes, jetons, referentiels ==")
ENT = {}
for code in ("ZZGNA", "ZZGNB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)
COMPTES = {"sec_gn_alice": ("rh", {"entites": [ENT["ZZGNA"]]}), "sec_gn_bob": ("rh", {"entites": [ENT["ZZGNB"]]}),
           "sec_gn_info": ("informatique", {}), "sec_gn_info2": ("informatique", {})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
JWT = {nom: login(nom, PW) for nom in COMPTES}
show("comptes de test connectes", all(JWT.values()), list(JWT))
with Session(engine) as s:
    ACC = {a.username: a.id for a in s.exec(select(Account).where(Account.username.in_(list(COMPTES)))).all()}
adm("POST", "/parametres/services", {"nom": "ZZGN Service Paie", "actif": True})
adm("POST", "/parametres/types", {"nom": "ZZGN Portable", "actif": True})
s, r = adm("POST", "/parametres/postes", {"libelle": "ZZGN Agent de silo", "code": "ZZGN-SILO"})
show("referentiels de test (service, type, poste)", s in (200, 201, 409), (s, r))

DROITS = ["assets_lecture", "assets_ecriture", "users_lecture", "users_ecriture", "referentiels_lecture", "postes_demande"]


def jeton(nom, **kw):
    corps = {"nom": nom, "source": SRC, "droits": DROITS, "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return (r.get("jeton"), r) if s == 201 else (None, (s, r))


ASSIST, VUE = jeton("ZZGN Assistant RH", usage="assistant", roles_delegants=["rh"])
ASSIST_INFO, VUE_INFO = jeton("ZZGN Assistant DSI", usage="assistant", roles_delegants=["informatique"])
OUTIL, VUE_OUTIL = jeton("ZZGN Outil", mode_strict=False)
AUTRE, VUE_AUTRE = jeton("ZZGN Outil autre systeme", mode_strict=False, source="zzgo")
show("jetons de test (assistant rh, assistant informatique, outils)", all((ASSIST, ASSIST_INFO, OUTIL, AUTRE)), (VUE, VUE_INFO))


def deleguer(compte, token_id):
    s, r = call("POST", "/delegations", {"token_id": token_id}, cookie=JWT[compte])
    return (r["delegation"], r["id"]) if s == 201 else (None, (s, r))


DEL_ALICE, DID_ALICE = deleguer("sec_gn_alice", VUE["id"])
DEL_BOB, _ = deleguer("sec_gn_bob", VUE["id"])
DEL_INFO, _ = deleguer("sec_gn_info", VUE_INFO["id"])
show("delegations ouvertes (alice, bob, informatique)", all((DEL_ALICE, DEL_BOB, DEL_INFO)))


def simuler_user(ext, corps, deleg=None, token=None):
    return call("PUT", f"/v1/users/{ext}?dry_run=true", corps, bearer=token or ASSIST, delegation=deleg or DEL_ALICE)


print("== 1. Demande de poste par un jeton assistant ==")
debut = max_audit()   # lecture d'audit bornee : un retour arriere de migration peut recycler les identifiants de demande
s, r = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZGN Poste Alice"}, bearer=ASSIST, delegation=DEL_ALICE)
ID_ALICE = r.get("id") if s == 202 else None
d = demande_db(ID_ALICE) if ID_ALICE else None
show("1a demande d'un assistant : compte delegant enregistre", d is not None and d.demande_par_account_id == ACC["sec_gn_alice"]
     and d.demande_par_token_id == VUE["id"], d and (d.demande_par_account_id, d.demande_par_token_id))
lignes = [a for a in audit_depuis(debut) if a.action == "poste_demande" and a.target == f"poste_demandes/{ID_ALICE}"]
show("1a audit de la demande : delegant trace", len(lignes) == 1 and "sec_gn_alice" in (lignes[0].detail or "")
     and f"delegation {DID_ALICE}" in (lignes[0].detail or ""), [a.detail for a in lignes])

s, r = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZGN Poste DSI"}, bearer=ASSIST_INFO, delegation=DEL_INFO)
ID_INFO = r.get("id") if s == 202 else None
s, r = call("POST", f"/parametres/postes/demandes/{ID_INFO}/accepter", {"libelle": "ZZGN Poste DSI"}, bearer=JWT["sec_gn_info"])
show("1a le delegant informatique ne valide pas la demande de son assistant (403)", s == 403, (s, r))
show("1a demande toujours en attente", demande_db(ID_INFO) is not None and demande_db(ID_INFO).statut == "en_attente",
     demande_db(ID_INFO) and demande_db(ID_INFO).statut)

s, r = call("GET", f"/v1/referentiels/postes/demandes/{ID_ALICE}", bearer=ASSIST, delegation=DEL_BOB)
s_inconnue, r_inconnue = call("GET", "/v1/referentiels/postes/demandes/999999999", bearer=ASSIST, delegation=DEL_BOB)
show("1b l'assistant de bob ne lit pas la demande faite pour alice (404 identique a une inconnue)", s == 404 and s_inconnue == 404
     and r == r_inconnue, (s, r))
s, r = call("GET", f"/v1/referentiels/postes/demandes/{ID_ALICE}", bearer=ASSIST, delegation=DEL_ALICE)
show("1b l'assistant d'alice relit sa demande", s == 200 and r.get("statut") == "en_attente", (s, r))

codes = []
for i in range(12):
    s, r = call("POST", "/v1/referentiels/postes/demandes", {"libelle": f"ZZGN Plafond {i:02d}"}, bearer=ASSIST, delegation=DEL_ALICE)
    codes.append(s)
show("1c plafond des demandes en attente par compte delegant (429 au-dela)", 429 in codes and codes.count(202) <= 10, codes)
s, r = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZGN Plafond Bob"}, bearer=ASSIST, delegation=DEL_BOB)
show("1c le plafond d'alice ne bloque pas bob", s == 202, (s, r))
s, r = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZGN Plafond 99"}, bearer=ASSIST, delegation=DEL_ALICE)
show("1c refus du plafond : message neutre (ni libelle ni compte)", s == 429 and "ZZGN" not in str(r) and "alice" not in str(r), (s, r))
codes = [call("POST", "/v1/referentiels/postes/demandes", {"libelle": f"ZZGN Outil {i:02d}"}, bearer=OUTIL)[0] for i in range(12)]
show("1c plafond des demandes en attente d'un jeton outil", 429 in codes and codes.count(202) <= 10, codes)

from app import postes_demandes  # noqa: E402
with Session(engine) as s_:
    vieille = PosteDemande(libelle_propose="ZZGN Oubliee", statut="en_attente", demande_par_token_id=VUE_OUTIL["id"],
                           cree_le=utcnow() - timedelta(days=400))
    s_.add(vieille)
    s_.commit()
    VIEILLE = vieille.id
purge = getattr(postes_demandes, "purger", None) or postes_demandes.purger_traitees
with Session(engine) as s_:
    purge(s_)
show("1c purge : demande en attente depuis plus de 12 mois supprimee", demande_db(VIEILLE) is None)
show("1c purge : demande en attente recente conservee", demande_db(ID_ALICE) is not None)

print("== 2. Chemin /v1 sans donnee personnelle ==")
debut = max_audit()
s, r = call("PUT", "/v1/users/zzgn.jean.fictif@exemple.test?dry_run=true",
            {"nom": "FICTIF", "prenom": "ZZGN Jean", "entite_code": "ZZGNA"}, bearer=OUTIL)
actions = [a.action for a in audit_depuis(debut)]
show("2 journal : gabarit de route au lieu du chemin reel", s == 200 and "PUT /v1/users/{id_externe}" in actions
     and not any("zzgn.jean" in (a or "") for a in actions), actions)
debut = max_audit()
call("PUT", "/v1/users/zzgn.refuse.fictif@exemple.test", {"nom": "x"}, bearer=OUTIL, csrf=False)
call("PUT", "/v1/inconnue/zzgn.marie.fictif@exemple.test", {}, bearer=OUTIL)
lignes = audit_depuis(debut)
show("2 journal : ni id_externe ni chemin inconnu en clair", not any("fictif@" in ((a.action or "") + (a.target or ""))
                                                                    for a in lignes), [a.action for a in lignes])
import logging  # noqa: E402
from app import main as _main  # noqa: E402  (installe le filtre du journal d'acces d'uvicorn)
assert _main.chemin_journalise
acces = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                          ("192.0.2.1:5000", "PUT", "/v1/users/zzgn.jean.fictif@exemple.test?dry_run=true", "1.1", 200), None)
for filtre in logging.getLogger("uvicorn.access").filters:
    filtre.filter(acces)
show("2 journal d'acces d'uvicorn : gabarit /v1 sans identifiant ni chaine de requete", "fictif" not in acces.getMessage()
     and "PUT /v1/users/{id_externe} HTTP" in acces.getMessage(), acces.getMessage())
autre = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                          ("192.0.2.1:5000", "GET", "/users/12", "1.1", 200), None)
for filtre in logging.getLogger("uvicorn.access").filters:
    filtre.filter(autre)
show("2 journal d'acces d'uvicorn : routes internes inchangees", "GET /users/12 HTTP" in autre.getMessage(), autre.getMessage())

s, r = simuler_user("zzgn.paul.fictif@exemple.test", {"nom": "FICTIF", "prenom": "ZZGN Paul", "entite_code": "ZZGNA"})
c = r.get("confirmation") if s == 200 else None
show("2 simulation d'un assistant : confirmation", bool(c), (s, r))
if c:
    s, r = call("POST", f"/confirmations/{c['id']}/refuser", {"signaler": False}, cookie=JWT["sec_gn_alice"])
    show("2 cible effacee des que la confirmation n'est plus en attente", s == 200 and "fictif" not in (conf_db(c["id"]).cible or ""),
         conf_db(c["id"]).cible)

print("== 3a. Contenu normalise et canonique ==")
RLO = chr(0x202E)
s, r = simuler_user("zzgn-bidi", {"nom": "FICTIF" + RLO + "lmth.exe", "prenom": "ZZGN Bidi", "entite_code": "ZZGNA"})
show("3a caractere BiDi (U+202E) refuse, aucune confirmation", s == 200 and r["resultat"] == "refuse" and "confirmation" not in r,
     (s, r))
for nom_car, car in (("isolat U+2066", chr(0x2066)), ("espace sans chasse U+200B", chr(0x200B)), ("C1 U+009B", chr(0x9B)),
                     ("U+FEFF", chr(0xFEFF))):
    s, r = simuler_user("zzgn-inv", {"nom": "FICTIF", "prenom": "ZZGN" + car + "Inv", "email": "zzgn.inv@exemple.test",
                                     "entite_code": "ZZGNA"})
    show(f"3a caractere invisible ({nom_car}) refuse", s == 200 and r["resultat"] == "refuse" and "confirmation" not in r, (s, r))
s, r = simuler_user("zzgn-ligne", {"nom": "FICTIF", "prenom": "ZZGN\nLigne\tDouble", "email": " zzgn.ligne@exemple.test ",
                                   "service": "zzgn service paie", "code_poste": "zzgn agent de silo", "entite_code": "ZZGNA"})
c = r.get("confirmation") if s == 200 else None
recap = {l["champ"]: l["valeur"] for l in (c or {}).get("recapitulatif", [])}
show("3a saut de ligne et tabulation normalises dans le recapitulatif", recap.get("prenom") == "ZZGN Ligne Double", recap)
show("3a e-mail sans espace en bordure", recap.get("email") == "zzgn.ligne@exemple.test", recap.get("email"))
show("3a service canonique (graphie du referentiel)", recap.get("service") == "ZZGN Service Paie", recap.get("service"))
show("3a poste canonique (code du referentiel)", recap.get("code_poste") == "ZZGN-SILO", recap.get("code_poste"))
if c:
    stocke = conf_db(c["id"]).contenu or {}
    show("3a contenu stocke = recapitulatif (canonique)", stocke.get("prenom") == "ZZGN Ligne Double"
         and stocke.get("service") == "ZZGN Service Paie" and stocke.get("code_poste") == "ZZGN-SILO", stocke)
    s, carte = call("GET", f"/confirmations/{c['id']}", cookie=JWT["sec_gn_alice"])
    recap_carte = {l["champ"]: l["valeur"] for l in (carte or {}).get("recapitulatif") or []}
    show("3a carte = recapitulatif de l'assistant", s == 200 and recap_carte == recap, (s, recap_carte))
    s, r = call("POST", f"/confirmations/{c['id']}/valider", {"empreinte": c["empreinte"]}, cookie=JWT["sec_gn_alice"])
    show("3a clic : salarie cree avec les valeurs affichees", s == 200, (s, r))
    show("2 cible effacee aussi apres validation", conf_db(c["id"]).cible == "" and conf_db(c["id"]).contenu is None,
         conf_db(c["id"]).cible)
    with Session(engine) as s_:
        from app.models import User  # noqa: E402
        u = s_.get(User, int(r["reference"])) if s == 200 else None
    show("3a fiche ecrite = recapitulatif valide (prenom, service, poste)", u is not None and u.prenom == "ZZGN Ligne Double"
         and u.service == "ZZGN Service Paie" and u.code_poste == "ZZGN-SILO" and u.email == "zzgn.ligne@exemple.test",
         u and (u.prenom, u.service, u.code_poste, u.email))

s, r = call("PUT", "/v1/assets/zzgn-pc1?dry_run=true", {"type": "zzgn portable", "numero_serie": "ZZGN-PC-1", "entite_code": "ZZGNA"},
            bearer=ASSIST_INFO, delegation=DEL_INFO)
c = r.get("confirmation") if s == 200 else None
recap = {l["champ"]: l["valeur"] for l in (c or {}).get("recapitulatif", [])}
show("3a type de materiel canonique", recap.get("type") == "ZZGN Portable", (s, recap))

print("== 3b. Liaison a une fiche existante : operation distincte ==")
s, r = call("PUT", "/v1/assets/zzgn-outil-pc2", {"type": "ZZGN Portable", "numero_serie": "ZZGN-PC-2", "entite_code": "ZZGNB"},
            bearer=AUTRE)
show("3b materiel cree par un outil d'un autre systeme", r.get("resultat") == "cree", (s, r))
s, r = call("PUT", "/v1/assets/zzgn-dsi-pc2?dry_run=true", {"type": "ZZGN Portable", "numero_serie": "ZZGN-PC-2"},
            bearer=ASSIST_INFO, delegation=DEL_INFO)
c = r.get("confirmation") if s == 200 else None
show("3b materiel retrouve par numero de serie : resultat lie, operation assets.lier", r.get("resultat") == "lie" and c
     and c["operation"] == "assets.lier", (s, r))
if c:
    show("3b entite de la liste A valider = entite de l'element designe", conf_db(c["id"]).entite_id == ENT["ZZGNB"],
         conf_db(c["id"]).entite_id)
    s, carte = call("GET", f"/confirmations/{c['id']}", cookie=JWT["sec_gn_info"])
    avant = {l["champ"]: l.get("avant") for l in (carte or {}).get("recapitulatif") or []}
    show("3b carte : libelle de liaison", s == 200 and carte["libelle"].lower().startswith("lier"), carte and carte.get("libelle"))
    show("3b carte : identifiant externe actuel lu dans le lien reel (aucun)", s == 200 and avant.get("id_externe") is None, avant)
s, r = call("PUT", "/v1/users/zzgn-outil-u1", {"nom": "FICTIF", "prenom": "ZZGN Lien", "matricule": "ZZGN-M1", "entite_code": "ZZGNA"},
            bearer=AUTRE)
s, r = simuler_user("zzgn-lien-u1", {"nom": "FICTIF", "prenom": "ZZGN Lien", "matricule": "ZZGN-M1", "entite_code": "ZZGNA"})
c = r.get("confirmation") if s == 200 else None
show("3b salarie retrouve par matricule : operation users.lier", r.get("resultat") == "lie" and c and c["operation"] == "users.lier",
     (s, r))

print("== 4. Pas d'oracle de perimetre par id_externe ==")
s, r = simuler_user("zzgn-oracle", {"nom": "FICTIF", "prenom": "ZZGN Oracle", "entite_code": "ZZGNA"})
c = r.get("confirmation") if s == 200 else None
if c:
    call("POST", f"/confirmations/{c['id']}/valider", {"empreinte": c["empreinte"]}, cookie=JWT["sec_gn_alice"])
corps_b = {"nom": "FICTIF", "prenom": "ZZGN Autre", "entite_code": "ZZGNB"}
s1, r1 = simuler_user("zzgn-oracle", corps_b, deleg=DEL_BOB)
s2, r2 = simuler_user("zzgn-jamais-vu", corps_b, deleg=DEL_BOB)
show("4 id_externe existant dans l'entite d'alice : meme reponse qu'un id inconnu pour bob", s1 == s2 == 200
     and r1["resultat"] == r2["resultat"] and r1.get("message") == r2.get("message"), (r1, r2))

print("== 5. Plafond de confirmations en attente ==")
DEL_INFO2, _ = deleguer("sec_gn_info2", VUE_INFO["id"])
codes = []
for i in range(22):
    s, r = call("PUT", f"/v1/assets/zzgn-cap-{i:02d}?dry_run=true", {"type": "ZZGN Portable", "numero_serie": f"ZZGN-CAP-{i:02d}"},
                bearer=ASSIST_INFO, delegation=DEL_INFO2)
    codes.append(s)
show("5 au-dela de 20 confirmations en attente : 429", codes.count(200) == 20 and codes[-1] == 429, codes)
s, r = call("PUT", "/v1/assets/zzgn-cap-00?dry_run=true", {"type": "ZZGN Portable", "numero_serie": "ZZGN-CAP-00", "notes": "ZZGN"},
            bearer=ASSIST_INFO, delegation=DEL_INFO2)
show("5 une correction (meme cible) reste possible au plafond", s == 200 and "confirmation" in r, (s, r))
s, liste = call("GET", "/confirmations", cookie=JWT["sec_gn_info2"])
s2, cpt = call("GET", "/confirmations/compteur", cookie=JWT["sec_gn_info2"])
show("5 liste et compteur coherents", s == s2 == 200 and len(liste) == cpt["en_attente"] == 20, (s, s2, cpt))

print("== 6. Delegations terminees a la deconnexion, a la revocation du jeton ou des sessions ==")
JWT["sec_gn_bob"] = login("sec_gn_bob", PW)
DEL_BOB, _ = deleguer("sec_gn_bob", VUE["id"])
s, r = simuler_user("zzgn-logout", {"nom": "FICTIF", "prenom": "ZZGN Logout", "entite_code": "ZZGNB"}, deleg=DEL_BOB)
c = r.get("confirmation") if s == 200 else None
debut = max_audit()
call("POST", "/auth/logout", None, cookie=JWT["sec_gn_bob"])
cf = conf_db(c["id"]) if c else None
show("6 deconnexion : confirmation annulee et contenu efface tout de suite", cf is not None and cf.statut == "annulee"
     and cf.contenu is None and cf.motif == "session_fermee", cf and (cf.statut, cf.motif, cf.contenu is None))
lignes = [a for a in audit_depuis(debut) if a.action in ("delegation_terminee", "confirmation_annulee")]
show("6 fin automatique tracee, sans donnee du salarie", {a.action for a in lignes} == {"delegation_terminee", "confirmation_annulee"}
     and not any("ZZGN" in (a.detail or "") or "logout" in (a.detail or "") for a in lignes), [(a.action, a.detail) for a in lignes])
JWT["sec_gn_bob"] = login("sec_gn_bob", PW)
DEL_BOB, DID_BOB = deleguer("sec_gn_bob", VUE["id"])
s, r = simuler_user("zzgn-epoch", {"nom": "FICTIF", "prenom": "ZZGN Epoch", "entite_code": "ZZGNB"}, deleg=DEL_BOB)
c = r.get("confirmation") if s == 200 else None
adm("POST", f"/auth/accounts/{ACC['sec_gn_bob']}/reset-password")
cf = conf_db(c["id"]) if c else None
with Session(engine) as s_:
    d = s_.get(ApiDelegation, DID_BOB) if isinstance(DID_BOB, int) else None
show("6 sessions revoquees (reinitialisation du mot de passe) : delegation terminee, contenu efface", cf is not None
     and cf.statut == "annulee" and cf.contenu is None and d is not None and d.terminee_le is not None,
     cf and (cf.statut, cf.contenu is None, d and d.terminee_le))

REVOC, VUE_REVOC = jeton("ZZGN Assistant revoque", usage="assistant", roles_delegants=["rh"])
JWT["sec_gn_alice"] = login("sec_gn_alice", PW)
DEL_REVOC, _ = deleguer("sec_gn_alice", VUE_REVOC["id"])
s, r = simuler_user("zzgn-revoc", {"nom": "FICTIF", "prenom": "ZZGN Revoc", "entite_code": "ZZGNA"}, deleg=DEL_REVOC, token=REVOC)
c = r.get("confirmation") if s == 200 else None
adm("POST", f"/integrations/tokens/{VUE_REVOC['id']}/revoquer")
cf = conf_db(c["id"]) if c else None
show("6 jeton revoque : confirmation annulee et contenu efface tout de suite", cf is not None and cf.statut == "annulee"
     and cf.contenu is None, cf and (cf.statut, cf.contenu is None))

PARALLELE, VUE_PAR = jeton("ZZGN Assistant parallele", usage="assistant", roles_delegants=["rh"])
codes = []


def ouvrir():
    codes.append(call("POST", "/delegations", {"token_id": VUE_PAR["id"]}, cookie=JWT["sec_gn_alice"])[0])


fils = [threading.Thread(target=ouvrir) for _ in range(6)]
for f in fils:
    f.start()
for f in fils:
    f.join()
with Session(engine) as s_:
    actives = s_.exec(select(ApiDelegation).where(ApiDelegation.account_id == ACC["sec_gn_alice"], ApiDelegation.token_id == VUE_PAR["id"],
                                                  ApiDelegation.terminee_le.is_(None))).all()
show("6 six ouvertures simultanees : une seule delegation active", len(actives) == 1, (codes, len(actives)))

print("== 7. Defense en profondeur ==")
from fastapi import HTTPException  # noqa: E402
from app.apitoken import ApiAuth  # noqa: E402
from app.routers import api_v1  # noqa: E402
from app.scope import GLOBAL  # noqa: E402
with Session(engine) as s_:
    tok = s_.get(ApiToken, VUE["id"])
    acc = s_.get(Account, ACC["sec_gn_alice"])
    d = s_.exec(select(ApiDelegation).where(ApiDelegation.account_id == acc.id)).first()
    faux = ApiAuth(tok, GLOBAL, frozenset(DROITS), d, acc)
    for nom_f, appel in (("_ecrire_unitaire", lambda: api_v1._ecrire_unitaire(s_, faux, "users", {"id_externe": "zzgn-prof", "nom": "FICTIF",
                                                                                                     "prenom": "ZZGN Prof"}, False)),
                         ("_run", lambda: api_v1._run(s_, faux, "user", [{"id_externe": "zzgn-prof", "nom": "FICTIF", "prenom": "ZZGN Prof"}],
                                                      False))):
        try:
            appel()
            code = None
        except HTTPException as exc:
            code = exc.status_code
        except Exception as exc:  # noqa: BLE001  (sans controle, la fonction echoue plus loin : a signaler)
            code = type(exc).__name__
        s_.rollback()
        show(f"7 {nom_f} : un assistant hors simulation est refuse meme sans le controle d'apitoken (403)", code == 403, code)

for chemin in ("/confirmations", "/confirmations/compteur", "/confirmations/" + "0" * 32):
    s, r = call("GET", chemin, bearer=JWT["sec_gn_alice"])
    show(f"7 GET {chemin} avec la session en en-tete Bearer -> 401 (navigateur seulement)", s == 401, (s, r))
s, r = call("GET", "/confirmations/compteur", cookie=JWT["sec_gn_alice"])
show("7 GET /confirmations/compteur avec le cookie de session -> 200", s == 200, (s, r))

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
