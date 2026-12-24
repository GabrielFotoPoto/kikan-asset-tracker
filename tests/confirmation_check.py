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

"""Confirmation prouvee cote serveur (lot 0c-1) : jeton assistant, delegation, simulation, clic, audit a deux identites.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/confirmation_check.py

Parcours nominal (simulation -> carte -> clic -> salarie cree, recu) et cas de securite : ecriture directe, lot, tickets,
delegation absente ou d'un autre jeton, autre compte (404 identique), jeton qui tente de valider, CSRF, session Bearer,
rejeu, double clic simultane, expiration, empreinte modifiee, correction, droit retire, perimetre retire, deconnexion, fin de
delegation, refus et signalement, purge, audit sans donnee de salarie. Cree des entites ZZCF*, des comptes sec_cf_*, des jetons
ZZCF* (source zzcf) et des salaries ZZCF (nettoyage : tests/cleanup_test_data.sql). Donnees fictives seulement. Code de sortie 1
si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (AuditAttente, Account, AccountScope, ApiDelegation, ApiToken, AuditLog, Confirmation, ExternalLink, User,  # noqa: E402
                        utcnow)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzcf"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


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


def maj(modele, ident, **valeurs):
    with Session(engine) as s:
        obj = s.get(modele, ident)
        for k, v in valeurs.items():
            setattr(obj, k, v)
        s.add(obj)
        s.commit()


def salaries(ext):
    """Salaries lies a cet identifiant externe pour la source de test (un assistant a un espace par compte delegant)."""
    with Session(engine) as s:
        return s.exec(select(ExternalLink).where(ExternalLink.systeme.like(SRC + "%"), ExternalLink.objet == "user",
                                                 ExternalLink.externe_id == ext)).all()


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entites, comptes, jetons ==")
ENT = {}
for code in ("ZZCFA", "ZZCFB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)
COMPTES = {"sec_cf_rh": ("rh", {"entites": [ENT["ZZCFA"]]}), "sec_cf_rh2": ("rh", {"portee_globale": True}),
           "sec_cf_info": ("informatique", {}), "sec_cf_lec": ("lecture", {"portee_globale": True})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
JWT = {nom: login(nom, PW) for nom in COMPTES}
show("comptes de test connectes (rh limite a ZZCFA, rh global, informatique, lecture)", all(JWT.values()), list(JWT))
with Session(engine) as s:
    ACC = {a.username: a.id for a in s.exec(select(Account).where(Account.username.in_(list(COMPTES)))).all()}

DROITS = ["assets_lecture", "assets_ecriture", "users_lecture", "users_ecriture", "referentiels_lecture", "tickets_lecture",
          "tickets_ecriture", "postes_demande"]


def jeton(nom, **kw):
    corps = {"nom": nom, "source": SRC, "droits": DROITS, "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return (r.get("jeton"), r) if s == 201 else (None, (s, r))


print("== Parametrage du jeton : usage outil / assistant ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZCF sans role", "source": SRC, "droits": DROITS, "portee_globale": True,
                                            "usage": "assistant"})
show("assistant sans role delegant -> 422", s == 422, (s, r))
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZCF souple", "source": SRC, "droits": DROITS, "portee_globale": True,
                                            "usage": "assistant", "roles_delegants": ["rh"], "mode_strict": False})
show("assistant en mode souple -> 422 (une IA ne cree jamais de valeur de liste)", s == 422 and "souple" in str(r), (s, r))
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZCF outil roles", "source": SRC, "droits": DROITS, "portee_globale": True,
                                            "roles_delegants": ["rh"]})
show("outil avec roles delegants -> 422", s == 422, (s, r))
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZCF role lecture", "source": SRC, "droits": DROITS, "portee_globale": True,
                                            "usage": "assistant", "roles_delegants": ["lecture"]})
show("delegation lecture sans droit complementaire -> 422", s == 422, (s, r))

ASSIST, VUE = jeton("ZZCF Assistant RH", usage="assistant", roles_delegants=["rh"])
TID = VUE["id"] if ASSIST else None
show("jeton assistant RH cree : usage assistant, roles [rh], strict", bool(ASSIST) and VUE["usage"] == "assistant"
     and VUE["roles_delegants"] == ["rh"] and VUE["mode_strict"] is True, VUE)
ASSIST_INFO, VUE_INFO = jeton("ZZCF Assistant DSI", usage="assistant", roles_delegants=["informatique"])
OUTIL, VUE_OUTIL = jeton("ZZCF Outil", mode_strict=False)
show("jeton outil : usage outil par defaut, aucun role", bool(OUTIL) and VUE_OUTIL["usage"] == "outil"
     and VUE_OUTIL["roles_delegants"] == [], VUE_OUTIL)
with Session(engine) as s:
    show("jeton cree : confirmation_requise en base", s.get(ApiToken, TID).confirmation_requise is True)

s, r = adm("PUT", f"/integrations/tokens/{TID}/mode", {"mode_strict": False})
show("assistant : passage en souple refuse (422)", s == 422, (s, r))
s, r = adm("PUT", f"/integrations/tokens/{VUE_OUTIL['id']}/usage", {"usage": "outil", "roles_delegants": ["rh"]})
show("retour a outil impossible (422)", s == 422, (s, r))
s, r = call("PUT", f"/integrations/tokens/{VUE_OUTIL['id']}/usage", {"usage": "assistant", "roles_delegants": ["rh"]},
            bearer=JWT["sec_cf_rh2"])
show("usage modifie par un compte rh -> 403", s == 403, (s, r))
s, r = call("PUT", f"/integrations/tokens/{VUE_OUTIL['id']}/usage", {"usage": "assistant", "roles_delegants": ["rh"]}, bearer=OUTIL)
show("usage modifie avec un jeton d'API -> 401", s == 401, (s, r))
CONVERTI, VUE_CONV = jeton("ZZCF Outil converti", mode_strict=False)
debut = max_audit()
s, r = adm("PUT", f"/integrations/tokens/{VUE_CONV['id']}/usage", {"usage": "assistant", "roles_delegants": ["rh"]})
show("outil -> assistant : 200, mode strict impose", s == 200 and r["usage"] == "assistant" and r["mode_strict"] is True, (s, r))
lignes = [a for a in audit_depuis(debut) if a.action == "jeton_api_usage_modifie"]
show("passage trace (jeton_api_usage_modifie, mode strict impose, jamais le jeton)", len(lignes) == 1
     and "mode strict impose" in lignes[0].detail and CONVERTI not in lignes[0].detail, [a.detail for a in lignes])
s, r = adm("PUT", f"/integrations/tokens/{VUE_CONV['id']}/usage", {"usage": "assistant", "roles_delegants": ["rh"]})
show("meme passage rejoue : 200 sans changement", s == 200, s)
s, r = adm("PUT", f"/integrations/tokens/{VUE_CONV['id']}/usage", {"usage": "assistant", "roles_delegants": ["rh", "informatique"]})
show("assistant : roles elargis refuses (409, creer un nouveau jeton)", s == 409, (s, r))
s, r = adm("PUT", "/integrations/tokens/999999999/usage", {"usage": "assistant", "roles_delegants": ["rh"]})
show("jeton inconnu -> 404", s == 404, s)

print("== Delegation ==")
COOKIE = {nom: JWT[nom] for nom in JWT}
s, r = call("POST", "/delegations", {"token_id": TID}, bearer=JWT["sec_cf_rh"])
show("delegation demandee avec la session en en-tete Bearer -> 401 (navigateur seulement)", s == 401, (s, r))
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh"], csrf=False)
show("delegation sans en-tete anti-CSRF -> 403", s == 403, (s, r))
s, r = call("POST", "/delegations", {"token_id": TID}, bearer=ASSIST)
show("delegation demandee par le jeton lui-meme -> 401", s == 401, (s, r))
s1, r1 = call("POST", "/delegations", {"token_id": VUE_INFO["id"]}, cookie=COOKIE["sec_cf_rh"])
s2, r2 = call("POST", "/delegations", {"token_id": 999999999}, cookie=COOKIE["sec_cf_rh"])
show("rh vers un assistant informatique -> 404 identique a un jeton inconnu", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s, r = call("POST", "/delegations", {"token_id": VUE_OUTIL["id"]}, cookie=COOKIE["sec_cf_rh"])
show("delegation vers un jeton outil -> 404", s == 404, s)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_lec"])
show("compte lecture -> 404 (role non autorise)", s == 404, s)
s, r = call("POST", "/delegations", {"token_id": TID, "confirme_par": "x"}, cookie=COOKIE["sec_cf_rh"])
show("champ inconnu dans la demande de delegation -> 422", s == 422, s)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh"])
DEL, DEL_ID = (r["delegation"], r["id"]) if s == 201 else (None, None)
show("delegation rh -> 201, secret kdg_ montre une fois", s == 201 and DEL.startswith("kdg_"), (s, r))
with Session(engine) as s_:
    d = s_.get(ApiDelegation, DEL_ID)
    show("secret jamais stocke en clair (empreinte), 30 min au plus", d is not None and DEL not in d.secret_hash
         and d.expire_le <= utcnow() + timedelta(minutes=30, seconds=5), d and d.expire_le)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh2"])
DEL2 = r["delegation"] if s == 201 else None
show("delegation du second compte rh (global)", bool(DEL2), (s, r))

print("== /v1 avec un jeton assistant ==")
s, r = call("GET", "/v1/me", bearer=ASSIST)
show("sans delegation -> 401", s == 401 and "Delegation" in str(r), (s, r))
s, r = call("GET", "/v1/me", bearer=ASSIST, delegation="kdg_" + secrets.token_urlsafe(32))
show("delegation inventee -> 401", s == 401, s)
s, r = call("GET", "/v1/me", bearer=ASSIST_INFO, delegation=DEL)
show("delegation d'un autre jeton -> 401", s == 401, s)
s, ME = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL)
show("/v1/me : usage assistant", s == 200 and ME["usage"] == "assistant", (s, ME))
show("droits effectifs = jeton inter role rh (ni assets_ecriture ni tickets)", s == 200 and "users_ecriture" in ME["droits"]
     and "assets_ecriture" not in ME["droits"] and not [d for d in ME["droits"] if d.startswith("tickets")], ME and ME.get("droits"))
show("perimetre effectif = jeton global inter compte limite a ZZCFA", s == 200 and ME["perimetre"] == ["ZZCFA"], ME and ME.get("perimetre"))
s, r = call("GET", "/v1/me", bearer=OUTIL)
show("jeton outil inchange : usage outil, droits du jeton", s == 200 and r["usage"] == "outil" and "assets_ecriture" in r["droits"], r)
s, r = call("GET", "/v1/users?limit=500", bearer=ASSIST, delegation=DEL)
show("lecture des salaries : seulement le perimetre commun", s == 200, s)

CORPS = {"nom": "FICTIF", "prenom": "ZZCF Lea", "email": "zzcf.lea@exemple.test", "entite_code": "ZZCFA"}
s, r = call("PUT", "/v1/users/zzcf-direct", CORPS, bearer=ASSIST, delegation=DEL)
show("ecriture directe -> 403 confirmation_requise", s == 403 and str(r.get("detail", "")).startswith("confirmation_requise"), (s, r))
s, r = call("PUT", "/v1/users/zzcf-direct?dry_run=0", CORPS, bearer=ASSIST, delegation=DEL)
show("dry_run=0 -> 403 confirmation_requise", s == 403, s)
show("rien ecrit par l'ecriture directe", not salaries("zzcf-direct"))
s, r = call("POST", "/v1/users/_batch?dry_run=true", {"items": [{**CORPS, "id_externe": "zzcf-lot"}]}, bearer=ASSIST, delegation=DEL)
show("lot meme simule -> 403 confirmation_requise (une ecriture a la fois)", s == 403, s)
s, r = call("PUT", "/v1/tickets/zzcf-t1?dry_run=true", {"titre": "ZZCF", "nature_code": "x"}, bearer=ASSIST, delegation=DEL)
show("ecriture de ticket -> 403 confirmation_requise (non confirmable)", s == 403, s)
s, r = call("PUT", "/v1/assets/zzcf-a1?dry_run=true", {"type": "Ordinateur", "numero_serie": "ZZCF-A1"}, bearer=ASSIST, delegation=DEL)
show("rh : materiel non ecrivable meme simule -> 403 droit insuffisant", s == 403 and "Droit insuffisant" in str(r), (s, r))
s, r = call("PUT", "/v1/users/zzcf-x?dry_run=true", {**CORPS, "confirme_par": "sec_cf_rh"}, bearer=ASSIST, delegation=DEL)
show("confirme_par envoye par la brique -> 422", s == 422, s)
s, r = call("PUT", "/v1/users/zzcf-horsp?dry_run=true", {**CORPS, "entite_code": "ZZCFB"}, bearer=ASSIST, delegation=DEL)
show("entite hors du perimetre commun -> refuse, aucune confirmation", s == 200 and r["resultat"] == "refuse"
     and "confirmation" not in r, (s, r))

print("== Parcours nominal : simulation -> carte -> clic -> recu ==")
debut = max_audit()
s, SIM = call("PUT", "/v1/users/zzcf-lea?dry_run=true", CORPS, bearer=ASSIST, delegation=DEL)
CONF = SIM.get("confirmation") if s == 200 else None
CID = CONF["id"] if CONF else ""
show("simulation -> 200, resultat cree, id null, confirmation en attente", s == 200 and SIM["resultat"] == "cree"
     and SIM["id"] is None and CONF and CONF["statut"] == "en_attente" and CONF["operation"] == "users.creer", (s, SIM))
show("confirmation : identifiant 128 bits, empreinte SHA-256, recapitulatif complet", len(CID) == 32
     and len(CONF["empreinte"]) == 64 and any(c["champ"] == "nom" and c["valeur"] == "FICTIF" for c in CONF["recapitulatif"])
     and any(c["champ"] == "matricule" and c["valeur"] is None for c in CONF["recapitulatif"]), CONF)
show("rien ecrit par la simulation", not salaries("zzcf-lea"))
s, r = call("GET", f"/v1/confirmations/{CID}", bearer=ASSIST, delegation=DEL)
show("/v1/confirmations : en_attente, sans reference", s == 200 and r["statut"] == "en_attente" and r["reference"] is None, (s, r))
s, r = call("GET", f"/v1/confirmations/{CID}", bearer=ASSIST, delegation=DEL2)
show("/v1/confirmations depuis une autre conversation -> 404", s == 404, s)
s, r = call("GET", f"/v1/confirmations/{CID}", bearer=OUTIL)
show("/v1/confirmations avec un jeton outil -> 404", s == 404, s)

s, LISTE = call("GET", "/confirmations", cookie=COOKIE["sec_cf_rh"])
show("liste A valider : la confirmation y figure", s == 200 and any(x["id"] == CID for x in LISTE), (s, LISTE))
texte_liste = json.dumps(LISTE)
show("liste A valider : aucune donnee du salarie (nom, prenom, e-mail)", "FICTIF" not in texte_liste and "Lea" not in texte_liste
     and "exemple.test" not in texte_liste, texte_liste[:160])
show("liste A valider : entite, assistant, heures", s == 200 and any(x["entite"] == "Filiale fictive A"
     and x["propose_par"] == "ZZCF Assistant RH" for x in LISTE), LISTE)
s, r = call("GET", "/confirmations", cookie=COOKIE["sec_cf_rh2"])
show("liste A valider d'un autre compte : vide de cette confirmation", s == 200 and not any(x["id"] == CID for x in r), r)
s, r = call("GET", "/confirmations/compteur", cookie=COOKIE["sec_cf_rh"])
show("compteur : 1 en attente, 1 delegation active, assistants disponibles comptes", s == 200 and r["en_attente"] == 1
     and r["delegations_actives"] == 1 and r["assistants_disponibles"] >= 1 and set(r) == {"en_attente", "delegations_actives",
                                                                                           "assistants_disponibles"}, r)
s, CARTE = call("GET", f"/confirmations/{CID}", cookie=COOKIE["sec_cf_rh"])
show("carte : recapitulatif stocke par Kikan, empreinte courte, assistant", s == 200 and CARTE["statut"] == "en_attente"
     and any(c["champ"] == "prenom" and c["valeur"] == "ZZCF Lea" for c in CARTE["recapitulatif"])
     and CARTE["empreinte_courte"].startswith(CONF["empreinte"][:4]) and CARTE["propose_par"] == "ZZCF Assistant RH", CARTE)

s1, r1 = call("GET", f"/confirmations/{CID}", cookie=COOKIE["sec_cf_rh2"])
s2, r2 = call("GET", f"/confirmations/{secrets.token_hex(16)}", cookie=COOKIE["sec_cf_rh2"])
show("carte d'un autre compte rh -> 404 identique a un identifiant inconnu", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s, r = call("GET", f"/confirmations/{CID}", cookie=COOKIE["sec_cf_info"])
show("carte ouverte par un compte informatique -> 404", s == 404, s)
s, r = call("GET", f"/confirmations/{CID}", bearer=ASSIST, delegation=DEL)
show("carte lue avec le jeton assistant -> 401", s == 401, s)
s, r = call("GET", "/confirmations/pas-un-identifiant", cookie=COOKIE["sec_cf_rh"])
show("identifiant mal forme -> 422, jamais 500", s == 422, s)

EMP = CONF["empreinte"]
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, bearer=ASSIST, delegation=DEL)
show("le jeton assistant tente de valider -> 401", s == 401, s)
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, bearer=OUTIL)
show("un jeton outil tente de valider -> 401", s == 401, s)
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, cookie=COOKIE["sec_cf_rh"], csrf=False)
show("clic sans en-tete anti-CSRF -> 403", s == 403, s)
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, bearer=JWT["sec_cf_rh"])
show("clic avec la session en Bearer (hors navigateur) -> 401", s == 401, s)
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, cookie=COOKIE["sec_cf_rh2"])
show("clic par un autre compte rh, bon identifiant et bonne empreinte -> 404", s == 404, s)
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, cookie=COOKIE["sec_cf_info"])
show("clic par un compte informatique -> 404", s == 404, s)
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP, "confirme_par": "sec_cf_rh2"}, cookie=COOKIE["sec_cf_rh"])
show("champ confirme_par dans le clic -> 422", s == 422, s)
show("toujours en attente apres ces tentatives, rien ecrit", conf_db(CID).statut == "en_attente" and not salaries("zzcf-lea"))

s, RECU = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, cookie=COOKIE["sec_cf_rh"])
show("clic du delegant -> 200, recu avec reference", s == 200 and RECU["statut"] == "validee" and RECU["resultat"] == "cree"
     and RECU["reference"] and RECU["valide_par"] == "sec_cf_rh", (s, RECU))
liens = salaries("zzcf-lea")
show("salarie cree une seule fois, dans l'entite demandee", len(liens) == 1 and str(liens[0].kikan_id) == (RECU or {}).get("reference"),
     [l.kikan_id for l in liens])
with Session(engine) as s_:
    u = s_.get(User, liens[0].kikan_id) if liens else None
    show("salarie : valeurs de la carte, entite ZZCFA", u is not None and u.nom == "FICTIF" and u.entite_id == ENT["ZZCFA"], u)
s, r = call("POST", f"/confirmations/{CID}/valider", {"empreinte": EMP}, cookie=COOKIE["sec_cf_rh"])
show("rejeu du clic -> 409, aucune seconde ecriture", s == 409 and len(salaries("zzcf-lea")) == 1, (s, r))
s, r = call("GET", f"/v1/confirmations/{CID}", bearer=ASSIST, delegation=DEL)
show("/v1/confirmations : validee, meme reference, jamais le compte qui a clique", s == 200 and r["statut"] == "validee"
     and r["reference"] == RECU["reference"] and "sec_cf_rh" not in json.dumps(r), r)
s, r2 = call("GET", f"/v1/confirmations/{CID}", bearer=ASSIST, delegation=DEL)
show("reprise apres coupure : meme reponse", r2 == r, r2)
s, r = call("GET", f"/confirmations/{CID}", cookie=COOKIE["sec_cf_rh"])
show("carte apres validation : sans le detail des champs", s == 200 and r["recapitulatif"] is None and r["reference"] == RECU["reference"], r)
show("contenu efface en base des la validation", conf_db(CID).contenu is None)
lignes = audit_depuis(debut)
cree = [a for a in lignes if a.action == "confirmation_creee"]
ecrit = [a for a in lignes if a.action == "api_users_import" and a.confirme_par]
valide = [a for a in lignes if a.action == "confirmation_validee"]
show("audit : confirmation_creee par la brique, sans confirme_par", len(cree) == 1 and cree[0].actor == "api:ZZCF Assistant RH"
     and cree[0].confirme_par is None, [(a.actor, a.detail) for a in cree])
show("audit a deux identites : ecriture actor brique + confirme_par rh", len(ecrit) == 1 and ecrit[0].actor == "api:ZZCF Assistant RH"
     and ecrit[0].confirme_par == "sec_cf_rh" and ecrit[0].target == "users/" + RECU["reference"], [(a.actor, a.confirme_par) for a in ecrit])
show("audit : confirmation_validee avec reference et empreinte courte", len(valide) == 1 and valide[0].confirme_par == "sec_cf_rh"
     and RECU["reference"] in valide[0].detail and EMP[:8] in valide[0].detail, [a.detail for a in valide])
texte_audit = " ".join(f"{a.target} {a.detail}" for a in lignes)
show("audit : aucune donnee du salarie (nom, prenom, e-mail)", "FICTIF" not in texte_audit and "Lea" not in texte_audit
     and "exemple.test" not in texte_audit, texte_audit[:200])
s, r = adm("GET", "/audit?confirmees=true&limit=50")
show("journal : filtre des ecritures confirmees", s == 200 and r and all(x["confirme_par"] for x in r), s)
s, r = adm("GET", "/audit?confirme_par=sec_cf_rh&limit=50")
show("journal : filtre confirme_par", s == 200 and {x["action"] for x in r} >= {"api_users_import", "confirmation_validee"}, s)


def simuler(ext, corps=None, deleg=None, token=None):
    corps = {**CORPS, "prenom": "ZZCF " + ext, "email": f"{ext}@exemple.test", **(corps or {})}
    s, r = call("PUT", f"/v1/users/{ext}?dry_run=true", corps, bearer=token or ASSIST,
                delegation=deleg or DEL)
    return r["confirmation"] if s == 200 and r.get("confirmation") else None


def valider(conf, compte="sec_cf_rh", empreinte=None):
    return call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": empreinte or conf["empreinte"]}, cookie=COOKIE[compte])


print("== Empreinte, correction, expiration ==")
c = simuler("zzcf-emp")
s, r = valider(c, empreinte="0" * 64)
show("empreinte differente de celle affichee -> 409, annulee", s == 409 and conf_db(c["id"]).statut == "annulee"
     and conf_db(c["id"]).motif == "empreinte_differente", (s, r))
s, r = valider(c)
show("puis la bonne empreinte -> 409 (deja annulee), rien ecrit", s == 409 and not salaries("zzcf-emp"), s)

c = simuler("zzcf-alt")
with Session(engine) as s_:
    obj = s_.get(Confirmation, c["id"])
    obj.contenu = {**obj.contenu, "nom": "AUTRE"}
    s_.add(obj)
    s_.commit()
s, r = valider(c)
show("contenu stocke modifie apres affichage -> 409 empreinte_differente, rien ecrit", s == 409
     and conf_db(c["id"]).motif == "empreinte_differente" and not salaries("zzcf-alt"), (s, r))

c1 = simuler("zzcf-corr")
c2 = simuler("zzcf-corr", {"matricule": "ZZCF-M1"})
show("correction : nouvelle empreinte", c1 and c2 and c1["empreinte"] != c2["empreinte"], (c1 and c1["empreinte"], c2 and c2["empreinte"]))
show("correction : l'ancienne confirmation est annulee (remplacee)", conf_db(c1["id"]).statut == "annulee"
     and conf_db(c1["id"]).motif == "remplacee" and conf_db(c1["id"]).contenu is None)
s, r = valider(c1)
show("clic sur l'ancienne -> 409", s == 409, s)
s, r = valider(c2)
show("clic sur la correction -> 200, un seul salarie", s == 200 and len(salaries("zzcf-corr")) == 1, (s, r))

c = simuler("zzcf-exp")
maj(Confirmation, c["id"], expire_le=utcnow() - timedelta(seconds=1))
s, r = valider(c)
show("clic apres expiration -> 410, rien ecrit", s == 410 and not salaries("zzcf-exp"), (s, r))
show("expiree : statut en base et contenu efface", conf_db(c["id"]).statut == "expiree" and conf_db(c["id"]).contenu is None)
s, r = call("GET", f"/v1/confirmations/{c['id']}", bearer=ASSIST, delegation=DEL)
show("/v1/confirmations : expiree", s == 200 and r["statut"] == "expiree", r)
s, r = valider(c)
show("clic rejoue sur une expiree -> 410", s == 410, s)

print("== Droits et perimetre relus au clic ==")
c = simuler("zzcf-droit")
maj(ApiToken, TID, droits="users_lecture,referentiels_lecture")
s, r = valider(c)
maj(ApiToken, TID, droits=",".join(sorted(DROITS)))
show("droit retire au jeton entre simulation et clic -> 403, annulee droit_retire, rien ecrit", s == 403
     and conf_db(c["id"]).motif == "droit_retire" and not salaries("zzcf-droit"), (s, r))

c = simuler("zzcf-role")
maj(ApiToken, TID, roles_delegants="informatique")
s, r = valider(c)
maj(ApiToken, TID, roles_delegants="rh")
show("role rh retire des roles delegants -> 403, rien ecrit", s == 403 and not salaries("zzcf-role"), (s, r))

c = simuler("zzcf-revoque")
maj(ApiToken, TID, actif=False)
s, r = valider(c)
s_v1, _ = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL)
maj(ApiToken, TID, actif=True)
show("jeton revoque entre simulation et clic -> 403, rien ecrit ; /v1 -> 401", s == 403 and s_v1 == 401
     and not salaries("zzcf-revoque"), (s, s_v1))

c = simuler("zzcf-perim")
with Session(engine) as s_:
    sc = s_.get(AccountScope, (ACC["sec_cf_rh"], ENT["ZZCFA"]))
    s_.delete(sc)
    s_.add(AccountScope(account_id=ACC["sec_cf_rh"], entite_id=ENT["ZZCFB"]))
    s_.commit()
s, r = valider(c)
show("entite retiree du perimetre du rh entre simulation et clic -> 404, annulee perimetre_retire, rien ecrit", s == 404
     and conf_db(c["id"]).motif == "perimetre_retire" and not salaries("zzcf-perim"), (s, r))
with Session(engine) as s_:
    s_.delete(s_.get(AccountScope, (ACC["sec_cf_rh"], ENT["ZZCFB"])))
    s_.add(AccountScope(account_id=ACC["sec_cf_rh"], entite_id=ENT["ZZCFA"]))
    s_.commit()

c = simuler("zzcf-matricule", {"matricule": "ZZCF-DEJA"})
s, r = call("PUT", "/v1/users/zzcf-autre-source", {"nom": "Autre", "prenom": "ZZCF Max", "matricule": "ZZCF-DEJA",
                                                  "entite_code": "ZZCFA"}, bearer=OUTIL)
s, r = valider(c)
show("situation changee (matricule pris entre-temps) -> 409, annulee situation_modifiee, rien ecrit", s == 409
     and conf_db(c["id"]).motif == "situation_modifiee" and not salaries("zzcf-matricule"), (s, r))

print("== Fiche existante designee par la simulation (lie) ==")
with Session(engine) as s_:
    u1 = User(nom="EXISTANT", prenom="ZZCF Lie", matricule="ZZCF-LIE", entite_id=ENT["ZZCFA"])
    u2 = User(nom="AUTRE", prenom="ZZCF Lie2", matricule="ZZCF-LIE2", entite_id=ENT["ZZCFA"])
    s_.add(u1)
    s_.add(u2)
    s_.commit()
    U1, U2 = u1.id, u2.id
CORPS_LIE = {"matricule": "ZZCF-LIE", "service": None, "entite_code": "ZZCFA"}
s, r = call("PUT", "/v1/users/zzcf-lie?dry_run=true", CORPS_LIE, bearer=ASSIST, delegation=DEL)
cl = r.get("confirmation") if s == 200 else None
show("simulation sur une fiche existante (matricule) -> lie, operation users.lier", cl and r["resultat"] == "lie"
     and cl["operation"] == "users.lier", (s, r))
s, carte = call("GET", f"/confirmations/{cl['id']}", cookie=COOKIE["sec_cf_rh"])
avant = {c["champ"]: c.get("avant") for c in (carte or {}).get("recapitulatif") or []}
show("carte : valeurs actuelles de la fiche designee (avant)", s == 200 and avant.get("nom") == "EXISTANT"
     and avant.get("prenom") == "ZZCF Lie", avant)
maj(User, U1, matricule="ZZCF-LIE-OLD")
maj(User, U2, matricule="ZZCF-LIE")
s, r = valider(cl)
show("au clic, le matricule designe une autre fiche -> 409 situation_modifiee, aucun lien cree", s == 409
     and conf_db(cl["id"]).motif == "situation_modifiee" and not salaries("zzcf-lie"), (s, r))

# E-mail deja porte par une autre fiche (ici hors du perimetre du delegant) : _fill_user ne remplit pas l'e-mail vide (#280),
# la carte le dit avec un motif neutre, sans rien de l'autre fiche.
with Session(engine) as s_:
    u3 = User(nom="SANSMAIL", prenom="ZZCF Pris", matricule="ZZCF-PRIS", entite_id=ENT["ZZCFA"])
    u4 = User(nom="PORTEUR", prenom="ZZCF Porteur", matricule="ZZCF-PORTEUR", email="zzcf.pris@exemple.test",
              entite_id=ENT["ZZCFB"])
    s_.add(u3)
    s_.add(u4)
    s_.commit()
    U3 = u3.id
s, r = call("PUT", "/v1/users/zzcf-pris?dry_run=true", {"matricule": "ZZCF-PRIS", "email": "ZZCF.Pris@exemple.test",
                                                        "entite_code": "ZZCFA"}, bearer=ASSIST, delegation=DEL)
cp = r.get("confirmation") if s == 200 else None
s, carte = call("GET", f"/confirmations/{cp['id']}", cookie=COOKIE["sec_cf_rh"]) if cp else (None, {})
ligne = next((c for c in (carte or {}).get("recapitulatif") or [] if c["champ"] == "email"), {})
show("carte : e-mail pris par une autre fiche -> non ecrit, motif neutre, liaison sans modification", s == 200
     and ligne.get("ignoree") is True and ligne.get("valeur") is None and ligne.get("propose") == "ZZCF.Pris@exemple.test"
     and ligne.get("motif") == "E-mail d\u00e9j\u00e0 utilis\u00e9" and carte["libelle"] == "Lier une fiche salari\u00e9 existante, sans la modifier"
     and "PORTEUR" not in str(carte) and "ZZCFB" not in str(carte), (s, carte))
s, r = valider(cp) if cp else (None, None)
with Session(engine) as s_:
    email_u3 = s_.get(User, U3).email
show("clic : la fiche est liee, son e-mail reste vide (ce que la carte annoncait)", s == 200 and email_u3 is None, (s, r, email_u3))

s, r = call("PUT", "/v1/users/" + "x" * 101 + "?dry_run=true", CORPS, bearer=ASSIST, delegation=DEL)
show("id_externe de plus de 100 caracteres -> refuse, jamais 500", s == 200 and r["resultat"] == "refuse" and "confirmation" not in r, (s, r))

print("== Double clic simultane ==")
c = simuler("zzcf-double")
codes = []


def clic_concurrent():
    codes.append(valider(c)[0])


fils = [threading.Thread(target=clic_concurrent) for _ in range(5)]
for f in fils:
    f.start()
for f in fils:
    f.join()
show("5 clics simultanes : un seul 200, les autres 409", sorted(codes) == [200, 409, 409, 409, 409], codes)
show("une seule ecriture", len(salaries("zzcf-double")) == 1, len(salaries("zzcf-double")))

print("== Refus et signalement ==")
c = simuler("zzcf-refus")
s, r = call("POST", f"/confirmations/{c['id']}/refuser", {}, cookie=COOKIE["sec_cf_rh2"])
show("refus par un autre compte -> 404", s == 404, s)
s, r = call("POST", f"/confirmations/{c['id']}/refuser", {}, cookie=COOKIE["sec_cf_rh"], csrf=False)
show("refus sans en-tete anti-CSRF -> 403", s == 403, s)
debut = max_audit()
s, r = call("POST", f"/confirmations/{c['id']}/refuser", {}, cookie=COOKIE["sec_cf_rh"])
show("refus -> 200, refusee, sans detail des champs", s == 200 and r["statut"] == "refusee" and r["recapitulatif"] is None, (s, r))
show("refus : contenu efface", conf_db(c["id"]).contenu is None)
s, r = call("GET", f"/v1/confirmations/{c['id']}", bearer=ASSIST, delegation=DEL)
show("/v1/confirmations : refusee", r and r["statut"] == "refusee", r)
s, r = call("POST", f"/confirmations/{c['id']}/refuser", {}, cookie=COOKIE["sec_cf_rh"])
show("refus rejoue -> 409", s == 409, s)
s, r = valider(c)
show("clic apres refus -> 409, rien ecrit", s == 409 and not salaries("zzcf-refus"), s)
c = simuler("zzcf-signal")
s, r = call("POST", f"/confirmations/{c['id']}/refuser", {"signaler": True}, cookie=COOKIE["sec_cf_rh"])
lignes = audit_depuis(debut)
signal = [a for a in lignes if a.action == "confirmation_signalee"]
refus = [a for a in lignes if a.action == "confirmation_refusee"]
show("refus simple trace (confirmation_refusee, confirme_par rh)", len(refus) == 1 and refus[0].confirme_par == "sec_cf_rh", refus)
show("je n'ai pas demande cette action : trace confirmation_signalee", s == 200 and len(signal) == 1
     and signal[0].confirme_par == "sec_cf_rh" and "alerte" in signal[0].detail, [a.detail for a in signal])
s, r = call("GET", f"/v1/confirmations/{c['id']}", bearer=ASSIST, delegation=DEL)
show("l'assistant voit refusee, jamais le signalement", r and r["statut"] == "refusee" and "signal" not in json.dumps(r), r)
s, r = call("POST", f"/confirmations/{c['id']}/refuser", {"signaler": "oui"}, cookie=COOKIE["sec_cf_rh"])
show("signaler non booleen -> 422", s == 422, s)

print("== Fin de delegation, deconnexion ==")
c = simuler("zzcf-fin", deleg=DEL2)
s, r = call("POST", f"/delegations/{DEL_ID}/terminer", None, cookie=COOKIE["sec_cf_rh2"])
show("terminer la delegation d'un autre compte -> 404", s == 404, s)
with Session(engine) as s_:
    DEL2_ID = s_.exec(select(ApiDelegation).where(ApiDelegation.account_id == ACC["sec_cf_rh2"],
                                                  ApiDelegation.terminee_le.is_(None))).first().id
s, r = call("POST", f"/delegations/{DEL2_ID}/terminer", None, cookie=COOKIE["sec_cf_rh2"])
show("Mettre fin -> 204", s == 204, (s, r))
show("confirmations en attente annulees (delegation_terminee)", conf_db(c["id"]).statut == "annulee"
     and conf_db(c["id"]).motif == "delegation_terminee")
s, r = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL2)
show("delegation terminee -> /v1 401", s == 401, s)
s, r = valider(c, compte="sec_cf_rh2")
show("clic apres fin de delegation -> 409, rien ecrit", s == 409 and not salaries("zzcf-fin"), s)

c = simuler("zzcf-logout")
s, r = call("POST", "/auth/logout", None, cookie=COOKIE["sec_cf_rh"])
s_v1, _ = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL)
show("deconnexion du rh -> la delegation ne vaut plus (/v1 401)", s_v1 == 401, (s, s_v1))
s, r = valider(c)
show("clic avec la session fermee -> 401", s == 401, s)
COOKIE["sec_cf_rh"] = JWT["sec_cf_rh"] = login("sec_cf_rh", PW)
s, r = valider(c)
show("clic depuis une nouvelle session -> 409 (session_fermee), rien ecrit", s == 409 and conf_db(c["id"]).motif == "session_fermee"
     and not salaries("zzcf-logout"), (s, r))
s, r = call("GET", "/confirmations/compteur", cookie=COOKIE["sec_cf_rh"])
show("compteur apres deconnexion : rien en attente, aucune delegation active", r["en_attente"] == 0
     and r["delegations_actives"] == 0, r)

print("== Assistant informatique : materiel ==")
adm("POST", "/parametres/types", {"nom": "ZZCF Ordinateur", "actif": True})   # mode strict : type du referentiel
COOKIE["sec_cf_info"] = JWT["sec_cf_info"]
s, r = call("POST", "/delegations", {"token_id": VUE_INFO["id"]}, cookie=COOKIE["sec_cf_info"])
DEL_INFO = r.get("delegation") if s == 201 else None
s, r = call("PUT", "/v1/assets/zzcf-pc1?dry_run=true", {"type": "ZZCF Ordinateur", "marque": "ZZCF marque", "numero_serie": "ZZCF-PC1"},
            bearer=ASSIST_INFO, delegation=DEL_INFO)
ca = r.get("confirmation") if s == 200 else None
show("informatique : simulation de materiel -> confirmation assets.creer", ca and ca["operation"] == "assets.creer", (s, r))
s, r = call("POST", f"/confirmations/{ca['id']}/valider", {"empreinte": ca["empreinte"]}, cookie=COOKIE["sec_cf_info"])
with Session(engine) as s_:
    n = len(s_.exec(select(ExternalLink).where(ExternalLink.systeme.like(SRC + "%"), ExternalLink.objet == "asset",
                                               ExternalLink.externe_id == "zzcf-pc1")).all())
show("clic informatique -> materiel cree une fois", s == 200 and n == 1, (s, r, n))
s, r = call("PUT", "/v1/assets/zzcf-pc1?dry_run=true", {"type": "ZZCF Ordinateur", "marque": "ZZCF marque", "numero_serie": "ZZCF-PC1"},
            bearer=ASSIST_INFO, delegation=DEL_INFO)
show("meme materiel resimule : inchange, aucune confirmation", s == 200 and r["resultat"] == "inchange" and "confirmation" not in r, r)
s, r = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZCF poste demande"}, bearer=ASSIST_INFO, delegation=DEL_INFO)
show("demande d'ajout de poste permise sans confirmation (l'informatique la valide ensuite)", s == 202, (s, r))

print("== Lecture personnelle : assistants disponibles et delegations en cours (#486) ==")
from app.auth import create_access_token  # noqa: E402
from app.models import Role  # noqa: E402


def noms_zzcf(liste):
    return sorted(a["nom"] for a in liste if a["nom"].startswith("ZZCF"))


def assistants(compte):
    return call("GET", "/delegations/assistants", cookie=COOKIE[compte])


ASSIST_LEC, VUE_LEC = jeton("ZZCF Assistant lecture", usage="assistant", roles_delegants=["lecture"],
                            droits=["stats_parc_lecture"])
ASSIST_REV, VUE_REV = jeton("ZZCF Assistant revoque", usage="assistant", roles_delegants=["rh"])
ASSIST_EXP, VUE_EXP = jeton("ZZCF Assistant expire", usage="assistant", roles_delegants=["rh"])
s, r = assistants("sec_cf_rh")
show("rh : liste personnelle = ses assistants, seulement id et nom", s == 200 and all(set(a) == {"id", "nom"} for a in r)
     and noms_zzcf(r) == ["ZZCF Assistant RH", "ZZCF Assistant expire", "ZZCF Assistant revoque", "ZZCF Outil converti"], r)
s, r = assistants("sec_cf_info")
show("informatique : seulement les assistants de son role, jamais un jeton outil", s == 200
     and noms_zzcf(r) == ["ZZCF Assistant DSI"], r)
s, r = assistants("sec_cf_lec")
show("lecture : seulement les assistants qui incluent lecture (jamais la liste complete des jetons)", s == 200
     and noms_zzcf(r) == ["ZZCF Assistant lecture"] and all(set(a) == {"id", "nom"} for a in r), r)
s, r = call("GET", "/integrations/tokens", cookie=COOKIE["sec_cf_rh"])
show("la liste complete des jetons reste fermee a rh (403)", s == 403, s)
maj(ApiToken, VUE_REV["id"], actif=False)
maj(ApiToken, VUE_EXP["id"], expire_le=utcnow().date() - timedelta(days=1))
s, r = assistants("sec_cf_rh")
show("jeton revoque ou expire : absent de la liste", s == 200 and "ZZCF Assistant revoque" not in noms_zzcf(r)
     and "ZZCF Assistant expire" not in noms_zzcf(r) and "ZZCF Assistant RH" in noms_zzcf(r), r)
s1, r1 = call("POST", "/delegations", {"token_id": VUE_REV["id"]}, cookie=COOKIE["sec_cf_rh"])
s2, r2 = call("POST", "/delegations", {"token_id": VUE_EXP["id"]}, cookie=COOKIE["sec_cf_rh"])
s3, r3 = call("POST", "/delegations", {"token_id": 999999999}, cookie=COOKIE["sec_cf_rh"])
show("assistant revoque ou expire entre la liste et le clic : 404 identique a un jeton inconnu, sans motif",
     s1 == s2 == s3 == 404 and r1 == r2 == r3 == {"detail": "Assistant introuvable", "code": "assistant_introuvable"},
     (s1, r1, s2, r2, s3, r3))

for chemin in ("/delegations/assistants", "/delegations", "/delegations/terminees"):
    s, r = call("GET", chemin)
    show(f"GET {chemin} sans session -> 401", s == 401, s)
    s, r = call("GET", chemin, bearer=JWT["sec_cf_rh"])
    show(f"GET {chemin} avec la session en en-tete Bearer -> 401 (navigateur seulement)", s == 401, (s, r))
    s, r = call("GET", chemin, bearer=ASSIST)
    show(f"GET {chemin} avec un jeton d'API assistant -> 401", s == 401, (s, r))
    s, r = call("GET", chemin, bearer=OUTIL)
    show(f"GET {chemin} avec un jeton d'API outil -> 401", s == 401, (s, r))

with Session(engine) as s_:
    s_.add(Account(username="sec_cf_dem@exemple.test", role=Role.demandeur, actif=True, hashed_password="x", user_id=None))
    s_.commit()
JETON_DEM = create_access_token("sec_cf_dem@exemple.test", Role.demandeur.value, 0, act="dem-zz")
s_inconnue, r_inconnue = call("GET", "/delegations/zz-inconnue", cookie=JETON_DEM)
for methode, chemin, corps in (("GET", "/delegations/assistants", None), ("GET", "/delegations", None),
                               ("GET", "/delegations/terminees", None), ("POST", "/delegations", {"token_id": TID})):
    s, r = call(methode, chemin, corps, cookie=JETON_DEM)
    show(f"demandeur : {methode} {chemin} -> 404 neutre, comme une route inconnue", s == 404 and s_inconnue == 404
         and r == r_inconnue, (s, r))

s, r = call("GET", "/delegations", cookie=COOKIE["sec_cf_rh"])
AVANT = [d for d in r if d["assistant"]["nom"] == "ZZCF Assistant RH"] if s == 200 else None
show("avant ouverture : aucune delegation en cours pour cet assistant", s == 200 and AVANT == [], r)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh"])
SECRET_1, ID_1 = (r["delegation"], r["id"]) if s == 201 else (None, None)
s, r = call("GET", "/delegations", cookie=COOKIE["sec_cf_rh"])
UNE = [d for d in r if d["assistant"]["nom"] == "ZZCF Assistant RH"] if s == 200 else []
show("delegation en cours : id, assistant (id, nom) et heure de fin, rien d'autre", len(UNE) == 1
     and set(UNE[0]) == {"id", "assistant", "expire_le"} and UNE[0]["id"] == ID_1
     and UNE[0]["assistant"] == {"id": TID, "nom": "ZZCF Assistant RH"}, r)
show("la lecture ne montre jamais le code (ni l'empreinte)", bool(SECRET_1) and SECRET_1 not in json.dumps(r)
     and "kdg_" not in json.dumps(r) and "secret" not in json.dumps(r), r)
s, r = call("GET", "/delegations", cookie=COOKIE["sec_cf_rh2"])
show("la delegation d'un compte n'est jamais vue par un autre", s == 200 and not any(d["id"] == ID_1 for d in r), r)
s, r = call("GET", "/confirmations/compteur", cookie=COOKIE["sec_cf_rh"])
show("le compteur compte les memes delegations que la liste", s == 200 and r["delegations_actives"] == len(
    call("GET", "/delegations", cookie=COOKIE["sec_cf_rh"])[1]), r)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh"])
SECRET_2, ID_2 = (r["delegation"], r["id"]) if s == 201 else (None, None)
s_old, _ = call("GET", "/v1/me", bearer=ASSIST, delegation=SECRET_1)
s_new, _ = call("GET", "/v1/me", bearer=ASSIST, delegation=SECRET_2)
s, r = call("GET", "/delegations", cookie=COOKIE["sec_cf_rh"])
UNE = [d for d in r if d["assistant"]["nom"] == "ZZCF Assistant RH"] if s == 200 else []
show("nouvelle delegation du meme assistant : l'ancienne prend fin, son code est refuse, une seule reste affichee",
     s_old == 401 and s_new == 200 and [d["id"] for d in UNE] == [ID_2], (s_old, s_new, r))
c1, c2 = simuler("zzcf-ecran1", deleg=SECRET_2), simuler("zzcf-ecran2", deleg=SECRET_2)
s, r = call("POST", f"/delegations/{ID_2}/terminer", None, cookie=COOKIE["sec_cf_rh"])
show("Mettre fin : 204 et les 2 demandes en attente sont annulees", s == 204 and c1 and c2
     and conf_db(c1["id"]).statut == "annulee" and conf_db(c2["id"]).statut == "annulee", (s, r))
s, r = call("GET", "/delegations", cookie=COOKIE["sec_cf_rh"])
show("apres Mettre fin : plus de delegation affichee", s == 200 and not any(d["id"] == ID_2 for d in r), r)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh"])
ID_3 = r.get("id") if s == 201 else None
maj(ApiDelegation, ID_3, expire_le=utcnow() - timedelta(seconds=1))
s, r = call("GET", "/delegations", cookie=COOKIE["sec_cf_rh"])
show("delegation echue : plus affichee (meme sans purge)", s == 200 and not any(d["id"] == ID_3 for d in r), r)
# Fins recentes (#546) : de quoi redire apres un rechargement que la delegation a pris fin, avec le motif.
s, r = call("GET", "/delegations/terminees", cookie=COOKIE["sec_cf_rh"])
FINS = {f["id"]: f for f in r} if s == 200 else {}
show("fins recentes : Mettre fin se lit terminee, l'echeance expiree", s == 200 and FINS.get(ID_2, {}).get("motif") == "terminee"
     and FINS.get(ID_3, {}).get("motif") == "expiree", r)
show("fins recentes : id, assistant (id, nom), motif et heure de fin, rien d'autre", s == 200 and FINS.get(ID_2) is not None
     and set(FINS[ID_2]) == {"id", "assistant", "motif", "fin_le"} and FINS[ID_2]["assistant"] == {"id": TID, "nom": "ZZCF Assistant RH"}, r)
show("fins recentes : la delegation remplacee par une nouvelle n'est pas une fin", ID_1 not in FINS, r)
show("fins recentes : jamais le code ni l'empreinte", SECRET_1 not in json.dumps(r) and SECRET_2 not in json.dumps(r)
     and "kdg_" not in json.dumps(r) and "secret" not in json.dumps(r), r)
s, r = call("GET", "/delegations/terminees", cookie=COOKIE["sec_cf_rh2"])
show("les fins d'un compte ne sont jamais lues par un autre", s == 200 and not any(f["id"] in (ID_2, ID_3) for f in r), r)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh"])
ID_4 = r.get("id") if s == 201 else None
s, _ = call("POST", "/auth/logout", None, cookie=COOKIE["sec_cf_rh"])
COOKIE["sec_cf_rh"] = JWT["sec_cf_rh"] = login("sec_cf_rh", PW)
s, r = call("GET", "/delegations", cookie=COOKIE["sec_cf_rh"])
show("deconnexion : la delegation ouverte avant n'est plus affichee", s == 200 and not any(d["id"] == ID_4 for d in r), r)
with Session(engine) as s_:
    fuites = [a.id for a in s_.exec(select(AuditLog)).all() if SECRET_1 in (a.detail or "") or SECRET_2 in (a.detail or "")]
show("les codes n'apparaissent dans aucune ligne d'audit", not fuites, fuites)

print("== Purge ==")
from app import confirmations as service  # noqa: E402
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=COOKIE["sec_cf_rh"])
c = simuler("zzcf-purge", deleg=r.get("delegation") if s == 201 else None)
with Session(engine) as s_:
    bilan = service.purger(s_, utcnow() + timedelta(minutes=6))
show("purge : une confirmation echue passe a expiree, contenu efface", bilan["expirees"] >= 1 and conf_db(c["id"]).statut == "expiree"
     and conf_db(c["id"]).contenu is None, bilan)
with Session(engine) as s_:
    bilan = service.purger(s_, utcnow() + timedelta(hours=25))
show("purge : lignes de plus de 24 h supprimees", bilan["supprimees"] >= 1 and conf_db(CID) is None, bilan)

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
