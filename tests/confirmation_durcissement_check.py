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
import time
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (AuditAttente, Account, ApiDelegation, ApiToken, AuditLog, Confirmation, PosteDemande, utcnow)  # noqa: E402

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


def attendre_file():
    """Les traces passees par la file d'attente arrivent au journal environ une seconde plus tard."""
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        with Session(engine) as s:
            if s.exec(select(AuditAttente.id)).first() is None:
                return
        time.sleep(0.3)


def max_audit():
    attendre_file()
    with Session(engine) as s:
        return max([a.id for a in s.exec(select(AuditLog)).all()] or [0])


def audit_depuis(debut):
    attendre_file()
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
           "sec_gn_info": ("informatique", {}), "sec_gn_info2": ("informatique", {}),
           "sec_gn_carol": ("rh", {"entites": [ENT["ZZGNA"]]}), "sec_gn_info3": ("informatique", {}),
           "sec_gn_info4": ("informatique", {}), "sec_gn_dave": ("rh", {"entites": [ENT["ZZGNA"]]})}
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
    vieille_traitee = PosteDemande(libelle_propose="ZZGN Traitee Ancienne", statut="refusee",
                                   demande_par_token_id=VUE_OUTIL["id"],
                                   cree_le=utcnow() - timedelta(days=410),
                                   traite_le=utcnow() - timedelta(days=400))
    s_.add(vieille)
    s_.add(vieille_traitee)
    s_.commit()
    VIEILLE, VIEILLE_TRAITEE = vieille.id, vieille_traitee.id
purge = getattr(postes_demandes, "purger", None) or postes_demandes.purger_traitees
with Session(engine) as s_:
    purge(s_)
show("1c purge : demande en attente ancienne conservee (jamais purgee)", demande_db(VIEILLE) is not None)
show("1c purge : demande traitee depuis plus de 12 mois supprimee", demande_db(VIEILLE_TRAITEE) is None)
show("1c purge : demande en attente recente conservee", demande_db(ID_ALICE) is not None)
with Session(engine) as s_:
    row_v = s_.get(PosteDemande, VIEILLE)
    if row_v is not None:
        s_.delete(row_v)
        s_.commit()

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
                          ("192.0.2.1:5000", "GET", "/users/12?q=zzgn.fictif", "1.1", 200), None)
for filtre in logging.getLogger("uvicorn.access").filters:
    filtre.filter(autre)
show("2 journal d'acces d'uvicorn : routes internes, chemin garde sans chaine de requete",
     '"GET /users/12 HTTP/1.1" 200' in autre.getMessage(), autre.getMessage())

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
    changes = [l["champ"] for l in (carte or {}).get("recapitulatif") or [] if l.get("avant") != l["valeur"]]
    show("3b carte de liaison d'un materiel : seul l'identifiant externe change (rien d'autre n'est ecrit)",
         s == 200 and changes == ["id_externe"], changes)
    show("3b carte de liaison d'un materiel : libelle explicite", s == 200
         and carte["libelle"] == "Lier un mat\u00e9riel existant, sans le modifier", carte and carte.get("libelle"))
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

print("== 8. Contre-verification : course a la proposition, plafonds, demandes de poste, journal /v1 ==")
from app import confirmations as _conf  # noqa: E402

CORPS_COURSE = {"id_externe": "zzgn-course", "nom": "FICTIF", "prenom": "ZZGN Course", "entite_code": "ZZGNA"}


def proposer_apres(revoquer, compte, nom):
    """api_auth a deja valide la delegation (meme session SQL que la requete) ; elle est revoquee avant proposer()."""
    _, vue = jeton(nom, usage="assistant", roles_delegants=["rh"])
    deleg, did = deleguer(compte, vue["id"])
    if not deleg:
        return "delegation impossible", None
    with Session(engine) as s1:
        tok = s1.get(ApiToken, vue["id"])
        trouvee = _conf.delegation_valide(s1, tok, deleg)
        if trouvee is None:
            return "delegation refusee avant la course", did
        d, acc = trouvee
        revoquer(vue, did)
        try:
            _conf.proposer(s1, token=tok, delegation=d, account=acc, genre="users", contenu=dict(CORPS_COURSE),
                           resultat_simule="cree", objet_id=None, version_contrat="1.6.0")
            code = 200
        except HTTPException as exc:
            code = exc.status_code
    return code, did


def confirmations_de(did):
    with Session(engine) as s_:
        return s_.exec(select(Confirmation).where(Confirmation.delegation_id == did)).all()


code, did = proposer_apres(lambda vue, did: call("POST", f"/delegations/{did}/terminer", None, cookie=JWT["sec_gn_alice"]),
                           "sec_gn_alice", "ZZGN Assistant course 1")
show("8a delegation terminee entre api_auth et proposer : 401, aucune confirmation", code == 401 and not confirmations_de(did),
     (code, len(confirmations_de(did))))
code, did = proposer_apres(lambda vue, did: adm("POST", f"/integrations/tokens/{vue['id']}/revoquer"),
                           "sec_gn_alice", "ZZGN Assistant course 2")
show("8a jeton revoque entre api_auth et proposer : 401, aucune confirmation", code == 401 and not confirmations_de(did),
     (code, len(confirmations_de(did))))
code, did = proposer_apres(lambda vue, did: adm("POST", f"/auth/accounts/{ACC['sec_gn_dave']}/reset-password"),
                           "sec_gn_dave", "ZZGN Assistant course 3")
show("8a sessions du compte revoquees entre api_auth et proposer : 401, aucune confirmation",
     code == 401 and not confirmations_de(did), (code, len(confirmations_de(did))))

ASSIST_INFO2, VUE_INFO2 = jeton("ZZGN Assistant DSI bis", usage="assistant", roles_delegants=["informatique"])
DEL_I3, DID_I3 = deleguer("sec_gn_info3", VUE_INFO["id"])
for i in range(20):
    call("PUT", f"/v1/assets/zzgn-exp-{i:02d}?dry_run=true", {"type": "ZZGN Portable", "numero_serie": f"ZZGN-EXP-{i:02d}"},
         bearer=ASSIST_INFO, delegation=DEL_I3)
with Session(engine) as s_:   # la conversation arrive a son terme (30 min) : ses confirmations ne sont plus validables
    d = s_.get(ApiDelegation, DID_I3)
    d.expire_le = utcnow() - timedelta(seconds=1)
    s_.add(d)
    s_.commit()
DEL_I3B, _ = deleguer("sec_gn_info3", VUE_INFO2["id"])
s, r = call("PUT", "/v1/assets/zzgn-exp-new?dry_run=true", {"type": "ZZGN Portable", "numero_serie": "ZZGN-EXP-NEW"},
            bearer=ASSIST_INFO2, delegation=DEL_I3B)
show("8b plafond : les confirmations d'une delegation expiree ne comptent plus", s == 200 and "confirmation" in r, (s, r))

DEL_I4, _ = deleguer("sec_gn_info4", VUE_INFO["id"])
s, r = call("PUT", "/v1/assets/zzgn-rem-x?dry_run=true", {"type": "ZZGN Portable", "numero_serie": "ZZGN-REM-X"},
            bearer=ASSIST_INFO, delegation=DEL_I4)
cx = r.get("confirmation") if s == 200 else None
if cx:
    with Session(engine) as s_:   # echue mais pas encore passee par la purge (toutes les 5 minutes)
        c_ = s_.get(Confirmation, cx["id"])
        c_.expire_le = utcnow() - timedelta(seconds=1)
        s_.add(c_)
        s_.commit()
for i in range(20):
    call("PUT", f"/v1/assets/zzgn-rem-{i:02d}?dry_run=true", {"type": "ZZGN Portable", "numero_serie": f"ZZGN-REM-{i:02d}"},
         bearer=ASSIST_INFO, delegation=DEL_I4)
s, r = call("PUT", "/v1/assets/zzgn-rem-x?dry_run=true", {"type": "ZZGN Portable", "numero_serie": "ZZGN-REM-X", "notes": "ZZGN"},
            bearer=ASSIST_INFO, delegation=DEL_I4)
show("8b plafond : remplacer une confirmation deja echue ne libere pas de place (429)", s == 429, (s, r))

# 8c. Deux simulations en meme temps : le compte est tenu jusqu'a ce que les deux attendent leur confirmation.
ASSIST_JUM, VUE_JUM = jeton("ZZGN Assistant jumelles", usage="assistant", roles_delegants=["informatique"])
DEL_JUM, DID_JUM = deleguer("sec_gn_info", VUE_JUM["id"])
CORPS_JUM = {"type": "ZZGN Portable", "numero_serie": "ZZGN-JUMELLE"}
reponses = []


def simuler_jumelle():
    reponses.append(call("PUT", "/v1/assets/zzgn-jumelle?dry_run=true", CORPS_JUM, bearer=ASSIST_JUM, delegation=DEL_JUM))


with engine.connect() as tenue:
    transaction = tenue.begin()
    tenue.execute(text("SELECT id FROM accounts WHERE id = :i FOR UPDATE"), {"i": ACC["sec_gn_info"]})
    fils = [threading.Thread(target=simuler_jumelle) for _ in range(2)]
    for f in fils:
        f.start()
    time.sleep(4)
    transaction.commit()
for f in fils:
    f.join()
ids = [r.get("confirmation", {}).get("id") if isinstance(r, dict) else None for _, r in reponses]
show("8c deux simulations identiques en meme temps : 200 et la meme confirmation, une seule creee",
     [c for c, _ in reponses] == [200, 200] and len(set(ids)) == 1 and len(confirmations_de(DID_JUM)) == 1,
     ([c for c, _ in reponses], ids, len(confirmations_de(DID_JUM))))
s, r = call("PUT", "/v1/assets/zzgn-jumelle?dry_run=true", CORPS_JUM, bearer=ASSIST_JUM, delegation=DEL_JUM)
show("8c la meme simulation refaite ensuite remplace toujours la precedente",
     s == 200 and r["confirmation"]["id"] != ids[0] and conf_db(ids[0]).motif == "remplacee", (s, r, ids))

# Depart decale : la seconde arrive pendant que la premiere attend encore le verrou du compte.
CORPS_DEC = {"type": "ZZGN Portable", "numero_serie": "ZZGN-DECALEE"}
reponses = []


def simuler_decalee():
    reponses.append(call("PUT", "/v1/assets/zzgn-decalee?dry_run=true", CORPS_DEC, bearer=ASSIST_JUM, delegation=DEL_JUM))


with engine.connect() as tenue:
    transaction = tenue.begin()
    tenue.execute(text("SELECT id FROM accounts WHERE id = :i FOR UPDATE"), {"i": ACC["sec_gn_info"]})
    fils = [threading.Thread(target=simuler_decalee) for _ in range(2)]
    fils[0].start()
    time.sleep(2)   # la premiere attend le verrou
    fils[1].start()
    time.sleep(2)
    transaction.commit()
for f in fils:
    f.join()
ids = [r.get("confirmation", {}).get("id") if isinstance(r, dict) else None for _, r in reponses]
etats = [conf_db(i).statut if i else None for i in ids]
show("8c seconde simulation identique recue pendant l'attente de la premiere : une seule confirmation, en attente",
     [c for c, _ in reponses] == [200, 200] and len(set(ids)) == 1 and etats == ["en_attente", "en_attente"],
     ([c for c, _ in reponses], ids, etats))


def remplacee_avant_de_repondre(genre, premier, second):
    """La seconde proposition passe entre l'enregistrement de la premiere et sa reponse."""
    with Session(engine) as s1, Session(engine) as s2:
        jeton_ = s1.get(ApiToken, VUE_JUM["id"])
        d, acc = _conf.delegation_valide(s1, jeton_, DEL_JUM)
        communs = {"genre": genre, "resultat_simule": "modifie", "objet_id": None, "version_contrat": "1.6.0"}
        valider_en_base = s1.commit

        def entre_deux():
            valider_en_base()
            s1.commit = valider_en_base
            autre = s2.get(ApiToken, VUE_JUM["id"])
            d2, acc2 = _conf.delegation_valide(s2, autre, DEL_JUM)
            _conf.proposer(s2, token=autre, delegation=d2, account=acc2, contenu=dict(second), **communs)

        s1.commit = entre_deux
        try:
            return _conf.proposer(s1, token=jeton_, delegation=d, account=acc, contenu=dict(premier), **communs).statut
        except Exception as exc:  # noqa: BLE001
            return type(exc).__name__

s, t = adm("POST", "/tickets", {"titre": "ZZGN jumelles", "nature_code": "autre", "criticite": "faible"})
obtenu = remplacee_avant_de_repondre("users", {"id_externe": "zzgn-jum", "nom": "FICTIF"},
                                     {"id_externe": "zzgn-jum", "nom": "FICTIF DEUX"})
show("8c proposition remplacee avant sa reponse : rendue telle qu'enregistree", obtenu == "en_attente", obtenu)
obtenu = remplacee_avant_de_repondre("ticket_securite_niveau", {"reference": t["reference"], "niveau_securite": "signale"},
                                     {"reference": t["reference"], "niveau_securite": "incident"})
show("8c proposition sur un ticket remplacee avant sa reponse : aucune erreur", obtenu == "en_attente", obtenu)


from app.models import Ticket  # noqa: E402
from app.tickets import anonymiser_ticket  # noqa: E402


def jumelle_sur_ticket_anonymise():
    """Le ticket est anonymise pendant que la jumelle tient la confirmation : l'anonymisation la saute (SKIP LOCKED)."""
    s_, tk = adm("POST", "/tickets", {"titre": "ZZGN jumelle anonymisee", "nature_code": "autre", "criticite": "faible"})
    with Session(engine) as s1, Session(engine) as s2, Session(engine) as s3:
        jeton_ = s1.get(ApiToken, VUE_JUM["id"])
        d, acc = _conf.delegation_valide(s1, jeton_, DEL_JUM)
        communs = {"genre": "ticket_securite_niveau", "resultat_simule": "modifie", "objet_id": None,
                   "version_contrat": "1.6.0", "contenu": {"reference": tk["reference"], "niveau_securite": "signale"}}
        avant = utcnow()
        premiere = _conf.proposer(s2, token=jeton_, delegation=d, account=acc, **communs)
        valider_en_base = s1.commit

        def anonymiser_puis_valider():
            s1.commit = valider_en_base
            anonymiser_ticket(s3, s3.exec(select(Ticket).where(Ticket.reference == tk["reference"])).one())
            s3.commit()
            valider_en_base()

        s1.commit = anonymiser_puis_valider
        try:
            _conf.proposer(s1, token=jeton_, delegation=d, account=acc, recue_le=avant, **communs)
            code = 200
        except HTTPException as exc:
            code = exc.status_code
    return code, conf_db(premiere.id).statut


obtenu = jumelle_sur_ticket_anonymise()
show("8c jumelle d'un ticket anonymise pendant l'attente : 404 et confirmation annulee", obtenu == (404, "annulee"), obtenu)

OUTIL2, VUE_OUTIL2 = jeton("ZZGN Outil course", mode_strict=False)
codes = []


def demander_en_parallele(i):
    codes.append(call("POST", "/v1/referentiels/postes/demandes", {"libelle": f"ZZGN Course {i:02d}"}, bearer=OUTIL2)[0])


for i in range(4):   # 4 demandes, puis 8 simultanees pour les 6 places restantes (8 et non plus : chaque requete prend une
    demander_en_parallele(i)   # seconde connexion pour l'audit, le pool de 15 connexions s'epuiserait)
fils = [threading.Thread(target=demander_en_parallele, args=(i,)) for i in range(4, 12)]
for f in fils:
    f.start()
for f in fils:
    f.join()
show("8c demandes de poste simultanees d'un meme jeton : plafond tenu (10 au plus)", codes.count(202) == 10
     and codes.count(429) == 2, sorted(codes))

s, r = call("POST", "/postes/demandes", {"libelle": "ZZGN Annulable"}, cookie=JWT["sec_gn_carol"])
ID_ANN = r.get("id") if s == 202 else None
s_b, r_b = call("POST", f"/postes/demandes/{ID_ANN}/annuler", None, cookie=JWT["sec_gn_info2"])
s_i, r_i = call("POST", "/postes/demandes/999999999/annuler", None, cookie=JWT["sec_gn_info2"])
show("8d un autre compte n'annule pas la demande (404 identique a une inconnue)", s_b == 404 and s_i == 404 and r_b == r_i,
     (s_b, r_b, s_i))
s, r = call("POST", f"/postes/demandes/{ID_ANN}/annuler", None, cookie=JWT["sec_gn_carol"])
show("8d le demandeur annule sa demande en attente", s == 200 and r.get("statut") == "annulee"
     and demande_db(ID_ANN).statut == "annulee", (s, r))
s, r = call("POST", f"/postes/demandes/{ID_ANN}/annuler", None, cookie=JWT["sec_gn_carol"])
show("8d deuxieme annulation : 409", s == 409, (s, r))
s, r = call("POST", f"/parametres/postes/demandes/{ID_ANN}/accepter", {"libelle": "ZZGN Annulable"}, bearer=JWT["sec_gn_info"])
show("8d une demande annulee ne peut plus etre acceptee", s == 409, (s, r))
s, mes = call("GET", "/postes/demandes/miennes", cookie=JWT["sec_gn_carol"])
ligne = next((d for d in (mes if isinstance(mes, list) else []) if d["id"] == ID_ANN), {})
show("8d annulation par soi-meme : jamais signalee comme une decision de l'informatique", ligne.get("statut") == "annulee"
     and ligne.get("a_signaler") is False, ligne)
JWT["sec_gn_alice"] = login("sec_gn_alice", PW)
DEL_ALICE, _ = deleguer("sec_gn_alice", VUE["id"])
s0, _ = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZGN Plafond libere"}, bearer=ASSIST, delegation=DEL_ALICE)
debut = max_audit()
s, r = call("POST", f"/postes/demandes/{ID_ALICE}/annuler", None, cookie=JWT["sec_gn_alice"])
lignes = [a for a in audit_depuis(debut) if a.action == "poste_demande_annulee"]
s1, _ = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZGN Plafond libere"}, bearer=ASSIST, delegation=DEL_ALICE)
show("8d le delegant annule une demande faite par son assistant : le plafond se libere", s0 == 429 and s == 200 and s1 == 202,
     (s0, s, s1))
show("8d annulation tracee une fois, sans libelle", len(lignes) == 1 and lignes[0].target == f"poste_demandes/{ID_ALICE}"
     and "ZZGN" not in (lignes[0].detail or ""), [(a.target, a.detail) for a in lignes])

debut = max_audit()
s, r = call("PUT", "//v1/users/zzgn.double.fictif@exemple.test", {"nom": "x"}, bearer=OUTIL)
s2, r2 = call("PUT", "///v1/assets/zzgn.triple.fictif@exemple.test", {"type": "x"}, bearer=OUTIL)
lignes = audit_depuis(debut)
show("8e journal : chemin //v1 ou ///v1 sans identifiant externe en clair", not any(
    "fictif@" in ((a.action or "") + (a.target or "") + (a.detail or "")) for a in lignes), [(s, s2)] + [a.action for a in lignes])
acces = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                          ("192.0.2.1:5000", "PUT", "//v1/users/zzgn.jean.fictif@exemple.test?dry_run=true", "1.1", 404), None)
for filtre in logging.getLogger("uvicorn.access").filters:
    filtre.filter(acces)
show("8e journal d'acces d'uvicorn : chemin //v1 sans identifiant", "fictif" not in acces.getMessage(), acces.getMessage())
try:
    g_put = _main.gabarit_v1("/v1/tickets/zzgn.fictif@exemple.test", "PUT")
    g_get = _main.gabarit_v1("/v1/tickets/zzgn.fictif@exemple.test", "GET")
except TypeError as exc:
    g_put = g_get = repr(exc)
show("8e gabarit choisi selon la methode HTTP (PUT : id_externe, GET : reference)", g_put == "/v1/tickets/{id_externe}"
     and g_get == "/v1/tickets/{reference}", (g_put, g_get))

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
