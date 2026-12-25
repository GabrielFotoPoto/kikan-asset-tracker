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

"""Depart d'un salarie par l'API /v1 (lot 0d-3) : declaration, materiel detenu, parcours, cloture, avec un jeton outil puis
des jetons assistant (confirmation prouvee, regles du role de la personne).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/depart_v1_check.py

Cas fonctionnels (simulation, declaration, reprise inchange, correction de date, materiel detenu, parcours), droits (chaque
droit seul n'ouvre pas les autres ; cloture refusee a un jeton outil, 403), perimetre (404 identique a inexistant sur les
quatre routes), etat (409 : salarie deja sorti, cloture avec materiel ou hors depart), interface inchangee (meme fonction que
/v1), confirmation (carte, clic, situation changee entre la carte et le clic : date corrigee, materiel remis ; remplacement par
objet metier ; droit retire), purge RGPD (404), audit sans donnee personnelle. Cree des entites ZZDE*, des comptes sec_de_*, des
jetons ZZDE* (source zzde), du materiel ZZDE et des salaries ZZDE (nettoyage : tests/cleanup_test_data.sql). Donnees fictives
seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app import purge as purge_mod  # noqa: E402
from app.arrivees import INTROUVABLE  # noqa: E402
from app.confirmation_regles import CHAMPS_CONTEXTE, OPERATIONS  # noqa: E402
from app.db import engine  # noqa: E402
from app.depart_regles import CLOTURE_HUMAINE, DEJA_SORTI, PAS_EN_DEPART, materiel_restant  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import Account, AuditAttente, AuditLog, EmployeeStatus, ExternalLink, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzde"
ARRIVEE = (jour_local() - timedelta(days=60)).isoformat()
SORTIE = (jour_local() + timedelta(days=10)).isoformat()
SORTIE_2 = (jour_local() + timedelta(days=20)).isoformat()
SORTIE_3 = (jour_local() + timedelta(days=30)).isoformat()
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
    attendre_file_vide()   # une trace encore en file passerait la borne
    with Session(engine) as s:
        return max([a.id for a in s.exec(select(AuditLog)).all()] or [0])


def attendre_file_vide(delai=30):
    """Les traces de depart passent par la file : elles arrivent au journal environ une seconde plus tard."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        with Session(engine) as s:
            if not s.exec(select(AuditAttente.id).limit(1)).first():
                return
        time.sleep(0.5)


def audit_depuis(debut):
    attendre_file_vide()
    with Session(engine) as s:
        return s.exec(select(AuditLog).where(AuditLog.id > debut).order_by(AuditLog.id)).all()


def fiche(user_id):
    with Session(engine) as s:
        return s.get(User, user_id)


def statut(user_id):
    u = fiche(user_id)
    return getattr(u.statut, "value", u.statut) if u else None


def sortie(user_id):
    u = fiche(user_id)
    return str(u.date_sortie) if u and u.date_sortie else None


def role_force(username, role, globale):
    """Role et portee changes en base sans fermer les sessions (cas d'une synchronisation d'annuaire qui ne revoquerait rien)."""
    with Session(engine) as s:
        a = s.exec(select(Account).where(Account.username == username)).one()
        a.role, a.portee_globale = role, globale
        s.add(a)
        s.commit()


def carte(conf, compte):
    return call("GET", f"/confirmations/{conf['id']}", cookie=JWT[compte]) if conf else (0, None)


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


def refuser(conf, compte):
    if conf:
        call("POST", f"/confirmations/{conf['id']}/refuser", {}, cookie=JWT[compte])


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entites, comptes, jetons, salaries, materiel ==")
ENT = {}
for code in ("ZZDEA", "ZZDEB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)

COMPTES = {"sec_de_rh": ("rh", {"entites": [ENT["ZZDEA"]]}), "sec_de_info": ("informatique", {}),
           "sec_de_lect": ("lecture", {"portee_globale": True})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
JWT = {nom: login(nom, PW) for nom in COMPTES}
show("comptes de test connectes (rh limite a ZZDEA, informatique, lecture)", all(JWT.values()), list(JWT))

TOUS = ["users_lecture", "assets_lecture", "assets_ecriture", "arrivees_ecriture", "users_correction", "depart_ecriture"]


def jeton(nom, droits=TOUS, **kw):
    corps = {"nom": nom, "source": SRC, "droits": droits, "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return r.get("jeton") if s == 201 else None


OUTIL = jeton("ZZDE Outil global")
LIMITE = jeton("ZZDE Outil limite A", portee_globale=False, entites=[ENT["ZZDEA"]])
DEPART = jeton("ZZDE Depart seulement", droits=["depart_ecriture"])
LECT_U = jeton("ZZDE Salaries lecture", droits=["users_lecture"])
LECT_A = jeton("ZZDE Materiel lecture", droits=["assets_lecture"])
show("jetons outil crees (global, limite, un droit chacun)", all([OUTIL, LIMITE, DEPART, LECT_U, LECT_A]))


def arrivee(ext, entite):
    corps = {"id_externe": ext, "nom": "FICTIF", "prenom": "ZZDE " + ext, "date_arrivee": ARRIVEE, "entite_code": entite}
    s, r = call("POST", "/v1/arrivees", corps, bearer=OUTIL)
    return r.get("id") if s == 200 else None


ID = {ext: arrivee(ext, ent) for ext, ent in (("zzde-a1", "ZZDEA"), ("zzde-a2", "ZZDEA"), ("zzde-a3", "ZZDEA"),
                                              ("zzde-a4", "ZZDEA"), ("zzde-a5", "ZZDEA"), ("zzde-mat", "ZZDEA"),
                                              ("zzde-ui", "ZZDEA"),
                                              ("zzde-b1", "ZZDEB"), ("zzde-purge", "ZZDEA"))}
show("salaries fictifs actifs (ZZDEA, et zzde-b1 en ZZDEB)", all(ID.values()) and statut(ID["zzde-a1"]) == "actif", ID)


def materiel(ext, cle):
    """Materiel saisi a l'ecran, puis lie a l'id_externe ext dans l'espace du jeton outil (source zzde)."""
    corps = {"type": "ZZDE portable", "marque": "ZZDE", "modele": "M" + cle, "numero_serie": "ZZDE-SN-" + cle,
             "identifiant_interne": "ZZDE-ID-" + cle, "entite_id": ENT["ZZDEA"]}
    s, r = adm("POST", "/assets", corps)
    if s not in (200, 201):
        return None
    with Session(engine) as ses:
        ses.add(ExternalLink(systeme=SRC, objet="asset", externe_id=ext, kikan_id=r["id"]))
        ses.commit()
    return r["id"]


def remettre(user_id, asset_id):
    return adm("POST", "/assignments", {"user_id": user_id, "asset_ids": [asset_id], "sans_charte": True})[0]


AS1, AS2, AS3 = materiel("zzde-as1", "1"), materiel("zzde-as2", "2"), materiel("zzde-as3", "3")
show("materiel fictif remis a zzde-mat", bool(AS1 and AS2 and AS3) and remettre(ID["zzde-mat"], AS1) == 201, (AS1, AS2, AS3))


def declarer(ext, date_sortie=SORTIE, token=OUTIL, dry=False, delegation=None, corps=None):
    return call("POST", f"/v1/users/{ext}/depart" + ("?dry_run=true" if dry else ""),
                corps if corps is not None else {"date_sortie": date_sortie}, bearer=token, delegation=delegation)


def cloturer(ext, token=OUTIL, dry=False, delegation=None):
    return call("POST", f"/v1/users/{ext}/depart/cloture" + ("?dry_run=true" if dry else ""), bearer=token,
                delegation=delegation)


def detenu(ext, token=OUTIL, delegation=None):
    return call("GET", f"/v1/users/{ext}/materiel-detenu", bearer=token, delegation=delegation)


def parcours(ext, token=OUTIL, delegation=None):
    return call("GET", f"/v1/users/{ext}/parcours-depart", bearer=token, delegation=delegation)


print("== Droits : chaque droit seul n'ouvre que lui-meme ==")
s1, _ = declarer("zzde-a1", token=LECT_U, dry=True)
s2, _ = declarer("zzde-a1", token=LECT_A, dry=True)
s3, _ = cloturer("zzde-a1", token=LECT_U, dry=True)
show("sans depart_ecriture -> 403 (declaration et cloture)", s1 == s2 == s3 == 403, (s1, s2, s3))
s1, _ = detenu("zzde-mat", token=LECT_U)
s2, _ = detenu("zzde-mat", token=DEPART)
show("materiel detenu sans assets_lecture -> 403", s1 == s2 == 403, (s1, s2))
s1, _ = parcours("zzde-mat", token=LECT_A)
s2, _ = parcours("zzde-mat", token=DEPART)
show("parcours de depart sans users_lecture -> 403", s1 == s2 == 403, (s1, s2))
s, r = declarer("zzde-a1", token=DEPART, dry=True)
show("depart_ecriture seul suffit a declarer (simulation)", s == 200 and r["resultat"] == "modifie", (s, r))
s1, _ = detenu("zzde-mat", token=LECT_A)
s2, _ = parcours("zzde-mat", token=LECT_U)
show("assets_lecture seul lit le materiel, users_lecture seul le parcours", s1 == s2 == 200, (s1, s2))

print("== POST /v1/users/{id_externe}/depart (jeton outil) ==")
debut = max_audit()
s, r = declarer("zzde-a1", dry=True)
show("simulation : modifie, en_depart annonce, rien ecrit", s == 200 and r["simulation"] is True and r["resultat"] == "modifie"
     and r["statut"] == "en_depart" and r["statut_precedent"] == "actif" and r["date_sortie"] == SORTIE
     and statut(ID["zzde-a1"]) == "actif" and sortie(ID["zzde-a1"]) is None, (s, r))
s, r = declarer("zzde-a1")
show("declaration : salarie en_depart, date de sortie, aucun materiel", s == 200 and r["simulation"] is False
     and r["resultat"] == "modifie" and statut(ID["zzde-a1"]) == "en_depart" and sortie(ID["zzde-a1"]) == SORTIE
     and r["nb_materiels_detenus"] == 0 and "confirmation" not in r, (s, r))
show("reponse minimisee : ni nom, ni identifiant interne du salarie", s == 200
     and not ({"nom", "prenom", "id", "user_id", "matricule", "email"} & set(r)), sorted(r))
s, r = declarer("zzde-a1")
show("meme date : inchange, rien ecrit", s == 200 and r["resultat"] == "inchange" and r["statut_precedent"] == "en_depart", (s, r))
s, r = declarer("zzde-a1", SORTIE_2)
show("autre date : correction de la date de sortie", s == 200 and r["resultat"] == "modifie" and sortie(ID["zzde-a1"]) == SORTIE_2,
     (s, r))
s, r = declarer("zzde-a1", corps={"date_sortie": SORTIE, "statut": "sorti"})
s2, r2 = declarer("zzde-a1", corps={})
s3, r3 = declarer("zzde-a1", corps={"date_sortie": "31/12/2026"})
show("champ inconnu, date absente ou mal formee -> 422", s == s2 == s3 == 422 and sortie(ID["zzde-a1"]) == SORTIE_2, (s, s2, s3))
s, r = declarer("%20zzde-a1")
show("id_externe avec espace en bordure -> 422 (jamais modifie en silence)", s == 422, (s, r))
s, r = declarer("zzde-mat")
show("salarie qui detient du materiel : nb_materiels_detenus", s == 200 and r["nb_materiels_detenus"] == 1, (s, r))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_depart")]
texte = " ".join(f"{a.target} {a.detail}" for a in lignes)
show("audit : simulation et ecriture distinguees, cible technique, sans nom", any(a.action == "api_depart" for a in lignes)
     and any(a.action == "api_depart_simulation" for a in lignes)
     and any(a.target == f"users/{ID['zzde-a1']}" for a in lignes) and "FICTIF" not in texte and "ZZDE " not in texte, texte[:160])

print("== Perimetre : 404 identique a inexistant, sur les quatre routes ==")
for nom, appel in (("declaration", lambda ext: declarer(ext, token=LIMITE)), ("cloture", lambda ext: cloturer(ext, token=LIMITE)),
                   ("materiel detenu", lambda ext: detenu(ext, token=LIMITE)),
                   ("parcours", lambda ext: parcours(ext, token=LIMITE))):
    s1, r1 = appel("zzde-b1")
    s2, r2 = appel("zzde-inconnu")
    show(f"{nom} : salarie hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and r1 == r2 and r1["detail"] == INTROUVABLE,
         (s1, r1, s2, r2))
show("salarie hors perimetre inchange", statut(ID["zzde-b1"]) == "actif")
s, r = declarer("zzde-a3", token=LIMITE, dry=True)
show("jeton limite : salarie de son perimetre -> 200", s == 200, (s, r))

print("== GET /v1/users/{id_externe}/materiel-detenu ==")
s, r = detenu("zzde-mat")
x = (r or [{}])[0] if s == 200 else {}
show("materiel affecte : identifiants, type, marque, modele, numero de serie", s == 200 and len(r) == 1 and x.get("id") == AS1
     and x.get("id_externe") == "zzde-as1" and x.get("numero_serie") == "ZZDE-SN-1" and x.get("type") == "ZZDE portable", (s, r))
show("aucun champ du salarie ni de l'affectation", s == 200 and set(x) == {"id", "id_externe", "type", "marque", "modele",
                                                                        "numero_serie", "identifiant_interne"}, sorted(x))
s, r = detenu("zzde-a1")
show("salarie sans materiel : liste vide", s == 200 and r == [], (s, r))

print("== GET /v1/users/{id_externe}/parcours-depart ==")
s, P = parcours("zzde-mat")
cles = [e["cle"] for e in (P or {}).get("etapes", [])] if s == 200 else []
show("parcours en cours : restitution courante, materiel a recuperer, date de sortie", s == 200 and P["statut"] == "en_depart"
     and P["date_sortie"] == SORTIE and P["etape_courante"] == "restitution" and P["nb_materiels_detenus"] == 1
     and P["prochaine_action"]["etape"] == "restitution" and cles == ["depart", "materiel", "restitution", "acces", "sorti"],
     (s, P))
show("parcours /v1 : ni etape de purge, ni motif, ni nom du salarie", s == 200 and "purge" not in cles
     and not ({"salarie", "materiels_non_restitues", "materiel_a_recuperer", "nom", "prenom"} & set(P))
     and all(set(e) == {"cle", "titre", "qui", "etat", "detail", "retard_jours"} for e in P["etapes"]), sorted(P or {}))
s, P = parcours("zzde-a2")
show("salarie sans depart : etape courante depart, action a faire", s == 200 and P["etape_courante"] == "depart"
     and P["statut"] == "actif" and P["date_sortie"] is None and P["prochaine_action"]["etape"] == "depart", (s, P))
s, P = parcours("zzde-a1")
show("depart sans materiel : prochaine action = cloturer", s == 200 and P["prochaine_action"]["etape"] == "sorti"
     and P["nb_materiels_detenus"] == 0, (s, P))

print("== POST /v1/users/{id_externe}/depart/cloture (jeton outil : refuse, 403) ==")
s1, r1 = cloturer("zzde-a1")
s2, r2 = cloturer("zzde-a1", dry=True)
show("jeton outil : cloture refusee (403, geste humain), simulation comprise", s1 == s2 == 403 and r1["detail"] == CLOTURE_HUMAINE
     and statut(ID["zzde-a1"]) == "en_depart", (s1, r1, s2))

print("== Interface : regles inchangees (meme fonction que /v1) ==")
UI = ID["zzde-ui"]
s, r = call("POST", f"/lifecycle/depart/{UI}", {"date_sortie": SORTIE}, bearer=JWT["sec_de_lect"])
show("compte lecture : declaration refusee (403)", s == 403 and statut(UI) == "actif", (s, r))
s, r = call("POST", f"/lifecycle/depart/{UI}", {"date_sortie": SORTIE}, bearer=JWT["sec_de_rh"])
show("rh : declaration a l'ecran", s == 200 and r["statut"] == "en_depart" and statut(UI) == "en_depart", (s, r))
s, r = call("POST", f"/lifecycle/depart/{ID['zzde-mat']}/cloturer", bearer=JWT["sec_de_rh"])
show("ecran : cloture avec materiel affecte -> 409", s == 409 and r["detail"] == materiel_restant(1)
     and statut(ID["zzde-mat"]) == "en_depart", (s, r))
s, r = call("POST", f"/lifecycle/depart/{ID['zzde-a2']}/cloturer", bearer=JWT["sec_de_rh"])
show("ecran : cloture d'un salarie pas en depart -> 409", s == 409 and r["detail"] == PAS_EN_DEPART, (s, r))
s, r = call("POST", f"/lifecycle/depart/{UI}/cloturer", bearer=JWT["sec_de_rh"])
show("rh : cloture a l'ecran, salarie sorti", s == 200 and r["statut"] == "sorti" and statut(UI) == "sorti", (s, r))
s, r = call("POST", f"/lifecycle/depart/{UI}", {"date_sortie": SORTIE}, bearer=JWT["sec_de_rh"])
show("ecran : depart d'un salarie deja sorti -> 409", s == 409 and r["detail"] == DEJA_SORTI and statut(UI) == "sorti", (s, r))
s, r = call("GET", f"/lifecycle/holdings/{ID['zzde-mat']}", bearer=JWT["sec_de_info"])
show("ecran : materiel detenu (meme fonction que /v1)", s == 200 and [a["id"] for a in r] == [AS1], (s, r))

print("== Salarie deja sorti : depart refuse par /v1 ==")
s1, r1 = declarer("zzde-ui", dry=True)
s2, r2 = declarer("zzde-ui", SORTIE_2)
show("declaration d'un salarie sorti -> 409, simulation comprise, il reste sorti", s1 == s2 == 409 and r1["detail"] == DEJA_SORTI
     and statut(UI) == "sorti" and sortie(UI) == SORTIE, (s1, r1, s2))

print("== Jeton assistant RH : regles du role rh, sous confirmation prouvee ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZDE Assistant RH", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["rh"]})
ASSIST, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=JWT["sec_de_rh"])
DEL = r["delegation"] if s == 201 else None
show("assistant RH et delegation du compte rh (ZZDEA)", bool(ASSIST and DEL), (s, r))
with Session(engine) as ses:   # fiches liees dans l'espace d'identifiants de cet assistant pour ce compte
    RH_ID = ses.exec(select(Account).where(Account.username == "sec_de_rh")).one().id
    for ext in ("zzde-a1", "zzde-a2", "zzde-a3", "zzde-a4", "zzde-a5", "zzde-mat", "zzde-ui", "zzde-b1"):
        ses.add(ExternalLink(systeme=f"{SRC}#{RH_ID}", objet="user", externe_id=ext, kikan_id=ID[ext]))
    ses.commit()
s, ME = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL)
show("droits du role rh : depart_ecriture", s == 200 and "depart_ecriture" in ME["droits"], ME)
s, r = declarer("zzde-a2", token=ASSIST, delegation=DEL)
show("ecriture directe -> 403 confirmation_requise", s == 403 and str(r["detail"]).startswith("confirmation_requise")
     and statut(ID["zzde-a2"]) == "actif", (s, r))
s, r = cloturer("zzde-a1", token=ASSIST, delegation=DEL)
show("cloture directe -> 403 confirmation_requise", s == 403 and str(r["detail"]).startswith("confirmation_requise"), (s, r))
s1, r1 = declarer("zzde-b1", token=ASSIST, dry=True, delegation=DEL)
s2, r2 = declarer("zzde-inconnu", token=ASSIST, dry=True, delegation=DEL)
show("salarie lie hors du perimetre de la personne -> 404 identique a inexistant", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s1, r1 = detenu("zzde-b1", token=ASSIST, delegation=DEL)
s2, r2 = parcours("zzde-b1", token=ASSIST, delegation=DEL)
show("lectures hors du perimetre de la personne -> 404", s1 == s2 == 404, (s1, s2))
s, r = declarer("zzde-ui", token=ASSIST, dry=True, delegation=DEL)
show("salarie deja sorti -> 409, pas de confirmation", s == 409 and r["detail"] == DEJA_SORTI and "confirmation" not in r, (s, r))

s, R = declarer("zzde-a2", token=ASSIST, dry=True, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation departs.declarer, statut et date actuels, nouvelle date", CONF is not None
     and CONF["operation"] == "departs.declarer" and recap == {"id_externe": "zzde-a2", "statut_precedent": "actif",
                                                                "date_sortie_precedente": None, "date_sortie": SORTIE}, (s, R))
show("rien ecrit avant le clic", statut(ID["zzde-a2"]) == "actif" and sortie(ID["zzde-a2"]) is None)
s, C = carte(CONF, "sec_de_rh")
lignes_carte = (C or {}).get("recapitulatif") or []
show("carte : libelle du depart, salarie nomme en premier (relu par Kikan), entite", s == 200
     and C["libelle"] == OPERATIONS["departs.declarer"] and lignes_carte[0]["champ"] == "salarie"
     and lignes_carte[0]["libelle"] == CHAMPS_CONTEXTE["salarie"] and lignes_carte[0]["valeur"] == "ZZDE zzde-a2 FICTIF"
     and C["entite"] == "Filiale fictive A", (s, C))
s, r = cliquer(CONF, "sec_de_info")
show("clic par un autre compte -> 404, rien ecrit", s == 404 and statut(ID["zzde-a2"]) == "actif", s)
debut = max_audit()
s, RECU = cliquer(CONF, "sec_de_rh")
show("clic du delegant -> validee, depart declare", s == 200 and RECU["statut"] == "validee" and RECU["resultat"] == "modifie"
     and RECU["reference"] == str(ID["zzde-a2"]) and statut(ID["zzde-a2"]) == "en_depart" and sortie(ID["zzde-a2"]) == SORTIE,
     (s, RECU))
s, r = cliquer(CONF, "sec_de_rh")
show("second clic -> 409, rien de plus", s == 409, s)
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("audit a deux identites (jeton et compte qui a clique), sans nom", [(a.action, a.target, a.confirme_par) for a in lignes]
     == [("api_depart", f"users/{ID['zzde-a2']}", "sec_de_rh")] and "FICTIF" not in " ".join(a.detail or "" for a in lignes),
     [(a.action, a.target, a.confirme_par, a.detail) for a in lignes])
relecture_validee(CONF, ASSIST, DEL, "modifie")

print("== Situation changee entre la carte et le clic ==")
s1, R = declarer("zzde-a2", SORTIE_2, token=ASSIST, dry=True, delegation=DEL)
CONF = R.get("confirmation") if s1 == 200 else None
s0, _ = declarer("zzde-a2", SORTIE_3)   # un outil corrige la date pendant que la carte est ouverte
s2, r2 = cliquer(CONF, "sec_de_rh")
s3, C = carte(CONF, "sec_de_rh")
show("date corrigee par ailleurs avant le clic -> 409 situation_modifiee, rien ecrit", CONF is not None and s0 == 200
     and s2 == 409 and C["motif"] == "situation_modifiee" and sortie(ID["zzde-a2"]) == SORTIE_3, (s1, s0, s2, r2))

s1, R = cloturer("zzde-a1", token=ASSIST, dry=True, delegation=DEL)
CONF = R.get("confirmation") if s1 == 200 else None
s0 = remettre(ID["zzde-a1"], AS2)   # du materiel lui est remis pendant que la carte est ouverte
s2, r2 = cliquer(CONF, "sec_de_rh")
s3, C = carte(CONF, "sec_de_rh")
show("materiel remis avant le clic de la cloture -> 409 situation_modifiee, toujours en depart", CONF is not None and s0 == 201
     and s2 == 409 and C["motif"] == "situation_modifiee" and statut(ID["zzde-a1"]) == "en_depart", (s1, s0, s2, r2))
s1, R = declarer("zzde-a5", SORTIE, token=ASSIST, dry=True, delegation=DEL)
CONF = R.get("confirmation") if s1 == 200 else None
s0 = remettre(ID["zzde-a5"], AS3)   # materiel remis apres la simulation (la carte annoncait 0 materiel detenu)
s2, r2 = cliquer(CONF, "sec_de_rh")
s3, C = carte(CONF, "sec_de_rh")
show("materiel remis avant le clic de la declaration -> 409 situation_modifiee, toujours actif", CONF is not None
     and R.get("nb_materiels_detenus") == 0 and s0 == 201 and s2 == 409 and C["motif"] == "situation_modifiee"
     and statut(ID["zzde-a5"]) == "actif" and sortie(ID["zzde-a5"]) is None, (s1, R, s0, s2, r2))
s, r = cloturer("zzde-a1", token=ASSIST, dry=True, delegation=DEL)
show("cloture avec materiel affecte -> 409, pas de confirmation", s == 409 and r["detail"] == materiel_restant(1)
     and "confirmation" not in r, (s, r))
s, r = cloturer("zzde-a3", token=ASSIST, dry=True, delegation=DEL)
show("cloture d'un salarie pas en depart -> 409", s == 409 and r["detail"] == PAS_EN_DEPART, (s, r))

print("== Cloture par l'assistant RH ==")
s1, R = cloturer("zzde-a2", token=ASSIST, dry=True, delegation=DEL)
CONF = R.get("confirmation") if s1 == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation clotures.depart, rien ecrit", CONF is not None and CONF["operation"] == "clotures.depart"
     and R["statut"] == "sorti" and R["statut_precedent"] == "en_depart" and recap.get("statut") == "sorti"
     and recap.get("date_sortie") == SORTIE_3 and statut(ID["zzde-a2"]) == "en_depart", (s1, R))
s, C = carte(CONF, "sec_de_rh")
show("carte de la cloture : libelle explicite, salarie nomme", s == 200 and C["libelle"] == OPERATIONS["clotures.depart"]
     and C["recapitulatif"][0]["valeur"] == "ZZDE zzde-a2 FICTIF", (s, C and C["libelle"]))
debut = max_audit()
s, RECU = cliquer(CONF, "sec_de_rh")
show("clic : salarie sorti", s == 200 and RECU["statut"] == "validee" and statut(ID["zzde-a2"]) == "sorti", (s, RECU))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("audit du clic : api_depart_cloture, confirme par la personne", [(a.action, a.target, a.confirme_par) for a in lignes]
     == [("api_depart_cloture", f"users/{ID['zzde-a2']}", "sec_de_rh")], [(a.action, a.target, a.confirme_par) for a in lignes])
relecture_validee(CONF, ASSIST, DEL, "modifie")
s, r = declarer("zzde-a2", token=ASSIST, dry=True, delegation=DEL)
show("apres la cloture : depart redeclare -> 409", s == 409 and r["detail"] == DEJA_SORTI, (s, r))

print("== Remplacement par objet metier (le depart, distinct de la fiche) ==")
s1, R1 = call("PATCH", "/v1/users/zzde-a3?dry_run=true", {"nom": "FICTIF BIS"}, bearer=ASSIST, delegation=DEL)
CONF_F = R1.get("confirmation") if s1 == 200 else None
s2, R2 = declarer("zzde-a3", SORTIE, token=ASSIST, dry=True, delegation=DEL)
CONF_1 = R2.get("confirmation") if s2 == 200 else None
s3, R3 = declarer("zzde-a3", SORTIE_2, token=ASSIST, dry=True, delegation=DEL)
CONF_2 = R3.get("confirmation") if s3 == 200 else None
s4, C1 = carte(CONF_1, "sec_de_rh")
s5, CF = carte(CONF_F, "sec_de_rh")
show("une nouvelle date remplace la precedente ; la correction de la fiche reste en attente", CONF_F and CONF_1 and CONF_2
     and C1["statut"] == "annulee" and C1["motif"] == "remplacee" and CF["statut"] == "en_attente",
     (s1, s2, s3, C1 and (C1["statut"], C1["motif"]), CF and CF["statut"]))
refuser(CONF_F, "sec_de_rh")
refuser(CONF_2, "sec_de_rh")

print("== Jeton assistant informatique : perimetre global, droit retire avant le clic ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZDE Assistant mixte", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["rh", "informatique"]})
ASSIST_M, TID_M = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID_M}, cookie=JWT["sec_de_info"])
DEL_M = r["delegation"] if s == 201 else None
with Session(engine) as ses:
    INFO_ID = ses.exec(select(Account).where(Account.username == "sec_de_info")).one().id
    for ext in ("zzde-a4", "zzde-b1"):
        ses.add(ExternalLink(systeme=f"{SRC}#{INFO_ID}", objet="user", externe_id=ext, kikan_id=ID[ext]))
    ses.commit()
s, R = declarer("zzde-b1", token=ASSIST_M, dry=True, delegation=DEL_M)
CONF = R.get("confirmation") if s == 200 else None
s2, r2 = cliquer(CONF, "sec_de_info")
show("informatique (portee globale) : depart de ZZDEB declare au clic", CONF is not None and s2 == 200
     and statut(ID["zzde-b1"]) == "en_depart", (s, s2, r2))
s, R = declarer("zzde-a4", token=ASSIST_M, dry=True, delegation=DEL_M)
CONF = R.get("confirmation") if s == 200 else None
role_force("sec_de_info", "lecture", True)
try:
    s2, r2 = cliquer(CONF, "sec_de_info")
    s3, C = carte(CONF, "sec_de_info")
finally:
    role_force("sec_de_info", "informatique", False)
show("role passe a lecture avant le clic : 403 droit_retire, rien ecrit", CONF is not None and s2 == 403
     and C["motif"] == "droit_retire" and statut(ID["zzde-a4"]) == "actif", (s, s2, r2, C and C["motif"]))

print("== Purge RGPD : une fiche purgee repond 404 ==")
P_ID = ID["zzde-purge"]
with Session(engine) as ses:
    u = ses.get(User, P_ID)
    u.statut, u.date_sortie = EmployeeStatus.sorti, date(2000, 1, 1)
    ses.add(u)
    ses.commit()
    purge_mod.purger(ses, "test", ids=[P_ID], today=date(2100, 1, 1))
s1, _ = parcours("zzde-purge")
s2, _ = detenu("zzde-purge")
s3, _ = declarer("zzde-purge", dry=True)
s4, _ = cloturer("zzde-purge", dry=True)
show("salarie purge : les quatre routes repondent 404", s1 == s2 == s3 == s4 == 404, (s1, s2, s3, s4))

print("== Bilan ==")
print("ECHECS : %d" % fails)
sys.exit(1 if fails else 0)
