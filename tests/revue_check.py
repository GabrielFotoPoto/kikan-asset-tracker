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

"""Revue des droits d'acces (C2) : rapport, anomalies, campagne, decisions, perimetre par entite, cloture scellee, retraits, rappels,
periode de la revue periodique (#238 : reglage, droits, 409, audit, revue complete ou partielle, echeance, rappels) et periode propre
a une application (#238, etape 2 : droits, 409, audit, echeances par application, sortie du cycle global, cloisonnement, rappels).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/revue_check.py

Cree des donnees marquees ZZRV (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
PW = "Sec-Test-Passw0rd-2026"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def login(user, pw):
    s, b, _ = call("POST", "/auth/login", {"username": user, "password": pw})
    return json.loads(b)["access_token"] if s == 200 else None


ADM = login(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ.get("TEST_ADMIN_PASSWORD", ""))
if not ADM:
    sys.exit("Connexion admin impossible")


def j(method, path, body=None, token=None):
    s, b, _ = call(method, path, body, token or ADM)
    try:
        return s, json.loads(b)
    except ValueError:
        return s, b


def importer_acces(lignes_csv):
    """Import d'un historique d'acces (fichier CSV, ecran Import) : hors de la regle de l'ecran Acces."""
    bd = "----kikanZZRV"
    corps = (f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="acces.csv"\r\nContent-Type: text/csv\r\n\r\n'
             + lignes_csv + f"\r\n--{bd}--\r\n").encode()
    req = urllib.request.Request(B + "/import/acces_applicatifs", data=corps, method="POST",
                                 headers={"Authorization": "Bearer " + ADM, "Content-Type": "multipart/form-data; boundary=" + bd})
    try:
        rep = urllib.request.urlopen(req, timeout=120)
        return rep.status, json.loads(rep.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def account(name, role, **scope):
    s, r = j("POST", "/auth/accounts", {"username": name, "password": PW, "role": role, **scope})
    return login(name, PW)


from sqlmodel import Session, select  # noqa: E402
from app import mailer, reminders, revue_acces, revue_periode  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import ReminderSent, RevueAcces, RevueLigne, Setting  # noqa: E402

with Session(engine) as ss:  # periode par defaut au depart (pile de test reutilisee)
    for cle in (revue_periode.CLE_REGLAGE, revue_periode.CLE_ALLONGEMENT, revue_periode.CLE_ALLONGEMENT_APPLICATION):
        reglage = ss.get(Setting, cle)
        if reglage:
            ss.delete(reglage)
    ss.commit()

print("== Organisation de test ==")
ent = {}
for code in ("ZZRV-A", "ZZRV-B"):
    s, r = j("POST", "/entites", {"code": code, "nom": code})
    ent[code] = r["id"]
EA, EB = ent["ZZRV-A"], ent["ZZRV-B"]
apps = {}
for nom in ("ZZRV-ERP", "ZZRV-Ancien", "ZZRV-GED"):
    s, r = j("POST", "/applications", {"nom": nom, "description": "essai", "actif": True})
    apps[nom] = r
users = {}
for key, (prenom, entite, statut, sortie) in {"a1": ("ZZRVun", EA, "actif", None), "a2": ("ZZRVdeux", EA, "actif", None), "b1": ("ZZRVtrois", EB, "actif", None),
                                               "sortiA": ("ZZRVsorti", EA, "sorti", "2019-01-01")}.items():
    body = {"nom": "Essai", "prenom": prenom, "matricule": "ZZRV-" + key, "entite_id": entite, "statut": statut}
    if sortie:
        body["date_sortie"] = sortie
    s, r = j("POST", "/users", body)
    users[key] = r
for key, nom in (("a1", "ZZRV-ERP"), ("a1", "ZZRV-Ancien"), ("a2", "ZZRV-ERP"), ("b1", "ZZRV-ERP")):
    j("POST", f"/users/{users[key]['id']}/applications", {"application_id": apps[nom]["id"], "acces": True, "note": "profil standard"})
# Aucun acces n'est accorde a un salarie sorti a l'ecran Acces (409) : celui du salarie sorti arrive par l'import d'un historique.
s, r = j("POST", f"/users/{users['sortiA']['id']}/applications", {"application_id": apps["ZZRV-ERP"]["id"], "acces": True})
show("ecran Acces : acces accorde a un salarie sorti -> 409", s == 409, (s, r))
s, r = importer_acces("matricule_utilisateur,application,acces,note\nZZRV-sortiA,ZZRV-ERP,oui,profil standard\n")
show("import d'un historique : acces d'un salarie deja sorti enregistre", s == 200 and isinstance(r, dict) and r.get("imported") == 1, (s, r))
j("PUT", f"/applications/{apps['ZZRV-Ancien']['id']}", {"nom": "ZZRV-Ancien", "description": "essai", "actif": False})
RHA = account("sec_rv_rhA", "rh", portee_globale=False, entites=[EA])
RHB = account("sec_rv_rhB", "rh", portee_globale=False, entites=[EB])
RH0 = account("sec_rv_rh0", "rh", portee_globale=False, entites=[])
LECA = account("sec_rv_lecA", "lecture", portee_globale=False, entites=[EA])
show("comptes de test crees", all((RHA, RHB, RH0, LECA)))
ZZ = lambda rows: [r for r in rows if str(r.get("matricule", "")).startswith("ZZRV-")]

print("== Anomalies ==")
s, an = j("GET", "/revues/anomalies")
mine = ZZ(an["anomalies"])
show("anomalies : salarie sorti et application desactivee", s == 200 and {(x["matricule"], x["anomalie"]) for x in mine}
     == {("ZZRV-sortiA", "salari\u00e9 sorti"), ("ZZRV-a1", "application d\u00e9sactiv\u00e9e")}, [(x["matricule"], x["anomalie"]) for x in mine])
s, an = j("GET", "/revues/anomalies", token=RHA)
show("un RH ne voit que les anomalies de son perimetre", {x["matricule"] for x in ZZ(an["anomalies"])} == {"ZZRV-sortiA", "ZZRV-a1"})
s, an = j("GET", "/revues/anomalies", token=RHB)
show("un RH d'une autre entite n'en voit aucune", ZZ(an["anomalies"]) == [])
s, an = j("GET", "/revues/anomalies", token=RH0)
show("un RH sans perimetre ne voit rien", s == 200 and an["count"] == 0, an)

print("== Rapport : qui a acces a quoi ==")
s, rep = j("GET", "/revues/acces")
rows = ZZ(rep["rows"])
show("rapport complet (5 acces)", s == 200 and len(rows) == 5, len(rows))
s, repA = j("GET", "/revues/acces", token=RHA)
show("rapport d'un RH limite a son entite (4 acces)", len(ZZ(repA["rows"])) == 4 and all(r["entite"] == "ZZRV-A" for r in ZZ(repA["rows"])))
s, repF = j("GET", f"/revues/acces?application_id={apps['ZZRV-ERP']['id']}")
show("filtre par application", len(ZZ(repF["rows"])) == 4 and all(r["application"] == "ZZRV-ERP" for r in ZZ(repF["rows"])))
s, _ = j("GET", f"/revues/acces?entite_id={EB}", token=RHA)
show("filtrer sur une entite hors perimetre -> 404", s == 404, s)
s, b, h = call("GET", "/revues/acces?format=csv", token=ADM)
text = b.decode("utf-8")
show("export CSV (BOM, separateur ;, en-tete)", s == 200 and text.startswith(chr(0xFEFF) + "Matricule;Salari\u00e9") and "ZZRV-a1" in text, text[:60])
s, b, h = call("GET", "/revues/acces?format=xlsx", token=ADM)
show("export Excel", s == 200 and b[:2] == b"PK" and "spreadsheetml" in h.get("Content-Type", ""), h.get("Content-Type"))

print("== Droits ==")
body = {"titre": "ZZRV revue", "echeance": str(jour_local() + timedelta(days=3)), "entite_ids": [], "application_ids": [apps["ZZRV-ERP"]["id"], apps["ZZRV-Ancien"]["id"]]}
for name, tok in (("RH", RHA), ("lecture", LECA)):
    s, _ = j("POST", "/revues", body, tok)
    show(f"{name} ne lance pas de revue (403)", s == 403, s)
s, _ = call("GET", "/revues")[0], None
show("liste des revues sans jeton -> 401", s == 401, s)

print("== Rappel periodique avant toute revue ==")
with Session(engine) as ss:
    st = revue_acces.etat_rappels(ss)
    show("revue periodique a lancer (acces existants, aucune revue complete cloturee)", st["periodique"] is True and st["revue_ouverte"] is False
         and st["echeance_periodique"] is None and st["periode_mois"] == 12, st)

print("== Lancement de la campagne ==")
s, rev = j("POST", "/revues", body)
show("revue lancee : 5 acces a traiter", s == 201 and rev["total"] == 5 and rev["a_traiter"] == 5 and rev["anomalies"] == 2, rev)
RID = rev["id"]
s, _ = j("POST", "/revues", body)
show("une seule revue en cours a la fois (409)", s == 409, s)
s, one = j("GET", f"/revues/{RID}")
show("detail : perimetre, compteurs", s == 200 and one["statut"] == "en_cours" and one["a_traiter"] == 5 and one["perimetre"]["entites"] == [], one)

print("== Cloisonnement des lignes ==")
RECHERCHE = f"/revues/{RID}/lignes/recherche"
s, la = j("POST", RECHERCHE, {}, token=RHA)
show("RH A : 4 lignes, aucune de l'entite B", s == 200 and la["total"] == 4 and all(l["matricule"] != "ZZRV-b1" for l in la["lignes"]), la.get("total"))
s, lb = j("POST", RECHERCHE, {}, token=RHB)
show("RH B : 1 ligne", lb["total"] == 1 and lb["lignes"][0]["matricule"] == "ZZRV-b1", lb.get("total"))
s, _ = j("GET", f"/revues/{RID}", token=RH0)
show("RH sans perimetre : revue introuvable (404)", s == 404, s)
s, li = j("POST", RECHERCHE, {"anomalies": True}, token=RHA)
show("filtre sur les anomalies (2 lignes)", li["total"] == 2, li.get("total"))
s, lq = j("POST", RECHERCHE, {"q": "ZZRVdeux"}, token=RHA)
show("recherche par nom (1 ligne)", lq["total"] == 1, lq.get("total"))
s, lq = j("POST", RECHERCHE, {"q": " zzrvD" + chr(0xC9) + "ux "}, token=RHA)
show("recherche sans tenir compte des accents ni de la casse (1 ligne)", s == 200 and lq["total"] == 1, (s, lq.get("total")))
from sqlalchemy import literal, select as _select  # noqa: E402
from app.accents import replier, sql_replier  # noqa: E402
_ACCENTUE = "ZZRV Op" + chr(0xE9) + "rateur " + chr(0xC7) + "a " + chr(0xEA) + chr(0xEF) + chr(0xF4)
with engine.connect() as _cx:
    _replie = _cx.execute(_select(sql_replier(literal(_ACCENTUE)))).scalar()
show("PostgreSQL replie les accents comme Python (meme table)", _replie == replier(_ACCENTUE) == "zzrv operateur ca eio", _replie)
s, lec = j("POST", RECHERCHE, {}, token=LECA)
show("le role lecture consulte la revue de son perimetre", s == 200 and lec["total"] == 4)
print("== Recherche hors de l'adresse (RGPD) ==")
s, lq = j("POST", RECHERCHE, {"q": "ZZRVtrois"}, token=RHA)
show("recherche : un salarie d'une autre entite reste invisible (0 ligne)", s == 200 and lq["total"] == 0, (s, lq))
s, lq = j("POST", RECHERCHE, {"q": "ZZRVtrois"}, token=RHB)
show("recherche : le meme terme trouve la ligne dans le perimetre de RH B", s == 200 and lq["total"] == 1, (s, lq))
s, lq = j("POST", RECHERCHE, {"q": "ZZRVdeux"}, token=RH0)
show("recherche : RH sans perimetre : revue introuvable (404, #595)", s == 404, (s, lq))
s, lq = j("POST", RECHERCHE, {"q": "ZZRVdeux"}, token=LECA)
show("recherche : le role lecture cherche dans son perimetre (POST de lecture, sans garde d'ecriture)", s == 200 and lq["total"] == 1, (s, lq))
s, lq = j("POST", RECHERCHE, {"q": "ZZRVdeux", "decision": "a_traiter", "limit": 1, "offset": 0}, token=RHA)
show("recherche : decision et pagination dans le corps", s == 200 and lq["total"] == 1 and len(lq["lignes"]) == 1, (s, lq))
s, _, _ = call("POST", RECHERCHE, {"q": "ZZRVdeux"})
show("recherche sans authentification : 401", s == 401, s)
s, _ = j("POST", "/revues/999999999/lignes/recherche", {"q": "ZZRVdeux"}, token=RHA)
show("recherche dans une revue inexistante : 404", s == 404, s)
s, _ = j("POST", RECHERCHE, {"q": "x" * 81}, token=RHA)
show("terme de plus de 80 caracteres : 422", s == 422, s)
s, _ = j("POST", RECHERCHE, {"q": "ZZRVdeux", "inconnu": 1}, token=RHA)
show("champ inconnu dans le corps : 422", s == 422, s)
s, _ = j("POST", RECHERCHE, {"decision": "tout"}, token=RHA)
show("decision hors liste : 422", s == 422, s)
s, lq = j("POST", RECHERCHE, {"q": "' OR '1'='1"}, token=RHA)
show("injection SQL dans le terme sans effet (0 ligne)", s == 200 and lq["total"] == 0, (s, lq))
s, _ = j("GET", f"/revues/{RID}/lignes?q=ZZRVdeux", token=RHA)
show("l'ancienne route GET /revues/{id}/lignes?q= n'existe plus", s in (404, 405), s)
# Le refus journalise est provoque par un jeton revoque : son compte, propre a cet essai, a son propre plafond de refus. Celui des
# refus anonymes (60 par minute et par adresse) peut avoir ete epuise par une suite precedente.
REVOQUE = account("sec_rv_revoque", "lecture", portee_globale=False, entites=[EA])
s, _ = j("POST", "/auth/logout", token=REVOQUE)
show("deconnexion du compte dedie (204)", s == 204, s)
s, _ = j("POST", RECHERCHE, {"q": "ZZRVdeux"}, token=REVOQUE)
show("recherche avec un jeton revoque : 401", s == 401, s)
s, log = j("GET", "/audit?limit=200")
log = log if isinstance(log, list) else log.get("items", [])
_audit_recherche = [x for x in log if x.get("action") == f"POST {RECHERCHE}"]
show("la recherche aboutie, une lecture, n'ajoute aucune ligne au journal d'audit", not [x for x in _audit_recherche if x.get("status") == 200],
     _audit_recherche[:3])
show("le refus 401 reste journalise", any(x.get("status") == 401 and x.get("actor") == "sec_rv_revoque" for x in _audit_recherche),
     _audit_recherche[:3])

# Journal d'acces d'uvicorn reel : un serveur uvicorn de test dans ce conteneur, ses lignes captees au vol.
import logging  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

import uvicorn  # noqa: E402
from app.main import app as _app  # noqa: E402

_PORT_ACCES = 18093
_journal_acces = []


class _Capture(logging.Handler):
    def emit(self, record):
        _journal_acces.append(record.getMessage())


_capture = _Capture()
logging.getLogger("uvicorn.access").addHandler(_capture)
_srv = uvicorn.Server(uvicorn.Config(_app, host="127.0.0.1", port=_PORT_ACCES, log_level="info", access_log=True, log_config=None))
threading.Thread(target=_srv.run, daemon=True).start()
for _ in range(100):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{_PORT_ACCES}/health", timeout=1)
        break
    except Exception:
        time.sleep(0.1)
_TERME = "ZZRVdeux"
_req = urllib.request.Request(f"http://127.0.0.1:{_PORT_ACCES}{RECHERCHE}", data=json.dumps({"q": _TERME}).encode(), method="POST",
                              headers={"Content-Type": "application/json", "Authorization": "Bearer " + RHA})
with urllib.request.urlopen(_req, timeout=30) as _r:
    _statut, _chemin, _rep = _r.status, urllib.parse.urlsplit(_req.full_url), json.loads(_r.read())
_srv.should_exit = True
logging.getLogger("uvicorn.access").removeHandler(_capture)
_lignes_recherche = [x for x in _journal_acces if "/lignes/recherche" in x]
show("uvicorn : la recherche aboutit (1 ligne)", _statut == 200 and _rep["total"] == 1, (_statut, _rep.get("total")))
show("le terme n'est ni dans le chemin ni dans la chaine de requete", _TERME.lower() not in (_chemin.path + "?" + _chemin.query).lower(), _chemin)
show("journal d'acces d'uvicorn : la recherche y figure, sans le terme cherche", len(_lignes_recherche) == 1
     and all(_TERME.lower() not in x.lower() for x in _journal_acces), _journal_acces[-3:])

s, lst = j("GET", "/revues", token=RHB)
show("liste des revues : compteurs limites au perimetre", s == 200 and lst[0]["total"] == 1, lst)

print("== Decisions ==")
byk = {(l["matricule"], l["application"]): l["id"] for l in la["lignes"]}
byb = {(l["matricule"], l["application"]): l["id"] for l in lb["lignes"]}
s, r = j("POST", f"/revues/{RID}/decisions", {"ids": [byk[("ZZRV-a1", "ZZRV-ERP")], byk[("ZZRV-a2", "ZZRV-ERP")]], "decision": "maintenu"}, RHA)
show("RH A maintient 2 acces", s == 200 and r["mises_a_jour"] == 2, r)
s, _ = j("POST", f"/revues/{RID}/decisions", {"ids": [byb[("ZZRV-b1", "ZZRV-ERP")]], "decision": "maintenu"}, RHA)
show("RH A ne decide pas sur l'entite B (404)", s == 404, s)
s, _ = j("POST", f"/revues/{RID}/decisions", {"ids": [byk[("ZZRV-a1", "ZZRV-ERP")]], "decision": "maintenu"}, LECA)
show("le role lecture ne decide pas (403)", s == 403, s)
s, _ = j("POST", f"/revues/{RID}/decisions", {"ids": [byk[("ZZRV-a1", "ZZRV-ERP")]], "decision": "peut-etre"}, RHA)
show("decision inconnue refusee (400)", s == 400, s)
s, _ = j("POST", f"/revues/{RID}/decisions", {"ids": [], "decision": "maintenu"}, RHA)
show("liste vide refusee (422)", s == 422, s)
s, r = j("POST", f"/revues/{RID}/decisions", {"ids": [byk[("ZZRV-sortiA", "ZZRV-ERP")], byk[("ZZRV-a1", "ZZRV-Ancien")]], "decision": "a_retirer",
                                               "commentaire": "Salarie parti / application arretee"}, RHA)
show("RH A marque 2 acces a retirer, avec commentaire", s == 200 and r["mises_a_jour"] == 2, r)
s, one = j("GET", f"/revues/{RID}")
show("compteurs : 2 maintenus, 2 a retirer, 1 a traiter", (one["maintenu"], one["a_retirer"], one["a_traiter"]) == (2, 2, 1), one)
s, r = j("POST", f"/revues/{RID}/cloturer", token=RHA)
show("un RH ne cloture pas (403)", s == 403, s)
s, r = j("POST", f"/revues/{RID}/cloturer")
show("cloture refusee tant qu'une ligne reste a traiter (409)", s == 409 and "1 acc\u00e8s" in str(r), r)
s, _ = j("GET", f"/revues/{RID}/rapport")
show("pas de rapport avant la cloture (404)", s == 404, s)
s, r = j("POST", f"/revues/{RID}/decisions", {"ids": [byb[("ZZRV-b1", "ZZRV-ERP")]], "decision": "maintenu"}, RHB)
show("RH B traite sa ligne", s == 200, r)

print("== Cloture et rapport scelle ==")
s, r = j("POST", f"/revues/{RID}/cloturer")
show("cloture : 2 acces passes a non, empreinte du rapport", s == 200 and r["acces_retires"] == 2 and len(r["empreinte"]) == 64, r)
s, b, h = call("GET", f"/revues/{RID}/rapport", token=ADM)
show("rapport PDF scelle (signature PAdES), empreinte conforme", s == 200 and b[:4] == b"%PDF" and b"/ByteRange" in b and hashlib.sha256(b).hexdigest() == r["empreinte"], (s, len(b)))
s, _, _ = call("GET", f"/revues/{RID}/rapport", token=RHA)
show("le rapport scelle est reserve a l'informatique (403)", s == 403, s)
s, ua = j("GET", f"/users/{users['sortiA']['id']}/applications")
show("l'acces du salarie sorti est passe a non (historique conserve)", any(x.get("application_id") == apps["ZZRV-ERP"]["id"] and x.get("acces") is False for x in ua), ua)
s, ua = j("GET", f"/users/{users['a2']['id']}/applications")
show("un acces maintenu reste actif", any(x.get("acces") is True for x in ua), ua)
s, _ = j("POST", f"/revues/{RID}/decisions", {"ids": [byk[("ZZRV-a2", "ZZRV-ERP")]], "decision": "a_retirer"}, RHA)
show("plus de decision apres la cloture (409)", s == 409, s)
s, _ = j("POST", f"/revues/{RID}/cloturer")
show("double cloture refusee (409)", s == 409, s)
print("== Neutralite 404 : revue cloturee hors perimetre (#595) ==")
ABSENTE = 2147483647
DEC = {"ids": [byk[("ZZRV-a2", "ZZRV-ERP")]], "decision": "a_retirer"}
for libelle, chemin, corps in [("decision", "decisions", DEC), ("recherche des lignes", "lignes/recherche", {})]:
    s1, r1 = j("POST", f"/revues/{RID}/{chemin}", corps, RH0)
    s2, r2 = j("POST", f"/revues/{ABSENTE}/{chemin}", corps, RH0)
    show(f"RH hors perimetre, revue cloturee : {libelle} -> 404 identique a une revue absente", s1 == 404 and (s1, r1) == (s2, r2), (s1, s2, r1, r2))
s, _ = j("POST", f"/revues/{RID}/decisions", DEC, RHB)
show("RH B (une ligne dans la revue), revue cloturee : decision -> 409 inchange", s == 409, s)
s, r = j("POST", f"/revues/{RID}/lignes/recherche", {}, RHA)
show("RH A, revue cloturee : recherche des lignes -> 200 inchange", s == 200 and r["total"] == 4, s)
s, one = j("GET", f"/revues/{RID}")
show("revue cloturee : statut, cloturee par, rapport", one["statut"] == "cloturee" and one["rapport"] is True and one["cloture_par"], one)
s, an = j("GET", "/revues/anomalies")
show("plus d'anomalie sur ces acces apres les retraits", ZZ(an["anomalies"]) == [], [(x["matricule"], x["anomalie"]) for x in ZZ(an["anomalies"])])

print("== Retraits a confirmer dans les applications ==")
s, rt = j("GET", "/revues/retraits")
mine = [x for x in rt if str(x.get("matricule", "")).startswith("ZZRV-")]
show("2 retraits a confirmer", s == 200 and len(mine) == 2 and {x["application"] for x in mine} == {"ZZRV-ERP", "ZZRV-Ancien"}, mine)
s, _ = j("GET", "/revues/retraits", token=RHA)
show("liste des retraits reservee a l'informatique (403)", s == 403, s)
s, r = j("POST", "/revues/retraits/confirmer", {"ids": [x["id"] for x in mine]}, RHA)
show("confirmation par un RH refusee (403)", s == 403, s)
s, r = j("POST", "/revues/retraits/confirmer", {"ids": [x["id"] for x in mine]})
show("retraits confirmes", s == 200 and r["confirmes"] == 2, r)
s, rt = j("GET", "/revues/retraits")
show("plus aucun retrait en attente", [x for x in rt if str(x.get("matricule", "")).startswith("ZZRV-")] == [])

print("== Journal ==")
s, log = j("GET", "/audit?limit=500")
log = log if isinstance(log, list) else log.get("items", [])
acts = {x.get("action") for x in log}
show("lancement, decisions, cloture et retraits sont journalises", {"revue_lancee", "revue_decision", "revue_cloturee", "revue_retrait_confirme"} <= acts, sorted(a for a in acts if str(a).startswith("revue")))
blob = json.dumps([x for x in log if str(x.get("action", "")).startswith("revue")])
show("le journal de revue ne contient ni nom ni commentaire", "ZZRVsorti" not in blob and "Essai" not in blob and "Salarie parti" not in blob)

print("== Rappels par e-mail ==")
with Session(engine) as ss:
    cfg = mailer.load_config(ss)
    show("le rappel de revue est actif par defaut", cfg.revue is True)
    st = revue_acces.etat_rappels(ss)
    show("une revue partielle cloturee ne repousse pas l'echeance (#238)", st["periodique"] is True and st["echeance_periodique"] is None
         and st["retraits_en_attente"] == 0, st)
    items = reminders.collect(ss, cfg, jour_local())["revue"]
    show("seul le rappel periodique est du a ce stade", [x["cle"] for x in items] == ["revue:periodique:aucune"], items)
    show("rappel periodique sans revue complete : texte", "aucune revue compl\u00e8te des droits d'acc\u00e8s cl\u00f4tur\u00e9e (p\u00e9riode : 12 mois)" in items[0]["ligne"], items)
s, rev2 = j("POST", "/revues", {"titre": "ZZRV echeance proche", "echeance": str(jour_local() + timedelta(days=2)), "application_ids": [apps["ZZRV-ERP"]["id"]]})
show("seconde revue lancee (acces maintenus restants)", s == 201 and rev2["total"] >= 3, rev2)
with Session(engine) as ss:
    cfg = mailer.load_config(ss)
    items = reminders.collect(ss, cfg, jour_local())["revue"]
    texte = " | ".join(x["ligne"] for x in items)
    show("rappel : echeance proche avec des acces a traiter", any(x["cle"] == "revue:echeance" for x in items), texte)
    show("le rappel ne contient ni nom ni matricule", "ZZRV" not in texte and "Essai" not in texte)
    cfg.revue = False
    show("rappel desactivable", reminders.collect(ss, cfg, jour_local())["revue"] == [])
    # Retraits non confirmes depuis plus d'une semaine
    first = ss.get(__import__("app.models", fromlist=["RevueAcces"]).RevueAcces, RID)
    ligne = ss.exec(select(RevueLigne).where(RevueLigne.revue_id == RID)).first()
    ligne.retrait = "a_faire"
    first.cloture_le = datetime.utcnow() - timedelta(days=10)
    ss.add(ligne)
    ss.add(first)
    ss.commit()
    st = revue_acces.etat_rappels(ss)
    show("retrait non confirme depuis plus de 7 jours : compte pour le rappel", st["retraits_en_attente"] == 1, st)

print("== Purge RGPD ==")
with Session(engine) as ss:
    avant = len(ss.exec(select(RevueLigne).where(RevueLigne.user_id == users["sortiA"]["id"])).all())
s, pv = j("GET", "/rgpd/purge-preview")
show("le salarie sorti en 2019 est a purger", users["sortiA"]["id"] in {c["id"] for c in pv["candidats"]} and avant >= 1, avant)
s, r = j("POST", "/rgpd/purge", {"ids": [users["sortiA"]["id"]]})
show("la purge ne bute pas sur ses lignes de revue", s == 200 and r["count"] == 1, (s, r))
with Session(engine) as ss:
    apres = len(ss.exec(select(RevueLigne).where(RevueLigne.user_id == users["sortiA"]["id"])).all())
show("les lignes de revue du salarie purge sont supprimees", apres == 0, apres)

print("== Periode de la revue periodique (#238) : lecture et droits ==")
P = "/parametres/revue-acces"
s, reg = j("GET", P)
show("reglage : 12 mois par defaut, liste fermee 1/3/6/12", s == 200 and reg["situation"]["periode_mois"] == 12 and reg["periodes"] == [1, 3, 6, 12], reg)
for name, tok in (("RH", RHA), ("RH sans perimetre", RH0), ("lecture", LECA)):
    s1, r1 = j("GET", P, token=tok)
    s2, r2 = j("PUT", P, {"periode_mois": 1, "periode_actuelle": 12}, tok)
    show(f"{name} : reglage introuvable en lecture et en ecriture (404)", s1 == 404 and s2 == 404 and r1 == {"detail": "Not Found", "code": "introuvable"}, (s1, s2, r1))
s, _, _ = call("GET", P)
show("reglage sans jeton -> 401", s == 401, s)
from app.apitoken import DROITS  # noqa: E402
from app.confirmation_regles import DROITS_RESERVES_OUTIL  # noqa: E402
s, tk = j("POST", "/integrations/tokens", {"nom": "ZZRV jeton complet", "source": "zzrv-test",
                                           "droits": list(set(DROITS) - DROITS_RESERVES_OUTIL),
                                           "usage": "assistant", "roles_delegants": ["informatique"], "portee_globale": True, "jours": 1})
if s in (200, 201) and isinstance(tk, dict) and tk.get("jeton"):
    s1, _ = j("GET", P, token=tk["jeton"])
    s2, _ = j("PUT", P, {"periode_mois": 1, "periode_actuelle": 12}, tk["jeton"])
    show("aucun droit de jeton d'API n'ouvre le reglage (401)", s1 == 401 and s2 == 401, (s1, s2))
    j("POST", f"/integrations/tokens/{tk['id']}/revoquer", {})
else:
    show("jeton d'API de test cree", False, (s, tk))
for name, tok in (("RH", RHA), ("lecture", LECA), ("informatique", ADM)):
    s, per = j("GET", "/revues/periodique", token=tok)
    show(f"{name} : encadre Revue periodique lisible", s == 200 and per["periode_mois"] == 12 and "etat" in per, per)
blob = json.dumps(per)
show("encadre : aucun nom ni matricule", "ZZRVun" not in blob and "ZZRV-a1" not in blob and "Essai" not in blob)

print("== Periode : revue en cours, revue complete, revue partielle ==")
show("revue partielle en cours : etat en_cours, ne repoussera pas l'echeance", per["etat"] == "en_cours" and per["revue_en_cours"]["complete"] is False
     and per["revue_en_cours"]["echeance_si_cloturee_aujourdhui"] is None, per)
with Session(engine) as ss:
    st = revue_acces.etat_rappels(ss)
    show("une revue en cours suspend le rappel periodique", st["periodique"] is False and st["revue_ouverte"] is True, st)
    for l in ss.exec(select(RevueLigne).where(RevueLigne.revue_id == rev2["id"])).all():
        ss.delete(l)
    ss.delete(ss.get(RevueAcces, rev2["id"]))
    ss.commit()
s, per = j("GET", "/revues/periodique")
today = jour_local()
show("aucune revue complete : etat aucune, date limite proposee a J+30", per["etat"] == "aucune" and per["echeance"] is None and per["derniere_complete"] is None
     and per["date_limite_proposee"] == str(today + timedelta(days=30)), per)
now = datetime.utcnow()
cloture_complete = now - timedelta(days=100)
ajout = []
with Session(engine) as ss:
    for titre, perimetre, cloture in (("ZZRV complete", {"entites": [], "applications": []}, cloture_complete),
                                      ("ZZRV partielle recente", {"entites": [EA], "applications": []}, now - timedelta(days=5))):
        r = RevueAcces(titre=titre, cree_par="sec_rv_test", perimetre=perimetre, statut="cloturee", cloture_le=cloture, cloture_par="sec_rv_test")
        ss.add(r)
        ss.commit()
        ajout.append(r.id)
ID_COMPLETE, ID_PARTIELLE = ajout
ech12 = revue_periode.ajouter_mois(jour_local(cloture_complete), 12)
s, per = j("GET", "/revues/periodique")
show("echeance = cloture de la derniere revue COMPLETE + 12 mois (la partielle plus recente ne compte pas)",
     per["derniere_complete"]["id"] == ID_COMPLETE and per["echeance"] == str(ech12) and per["etat"] == "a_jour", per)
show("date limite proposee = l'echeance a venir", per["date_limite_proposee"] == str(ech12), per)
s, lst = j("GET", "/revues")
par_id = {r["id"]: r for r in lst}
show("liste des revues : colonne Complete / Partielle", par_id[ID_COMPLETE]["complete"] is True and par_id[ID_COMPLETE]["perimetre_libelle"] == ""
     and par_id[ID_PARTIELLE]["complete"] is False and par_id[ID_PARTIELLE]["perimetre_libelle"] == "toutes applications, ZZRV-A"
     and par_id[RID]["complete"] is False and "ZZRV-ERP" in par_id[RID]["perimetre_libelle"], [(r["id"], r["complete"], r["perimetre_libelle"]) for r in lst[:4]])
with Session(engine) as ss:
    r = RevueAcces(titre="ZZRV complete en cours", cree_par="sec_rv_test", perimetre={"entites": [], "applications": []})
    ss.add(r)
    ss.commit()
    ID_EN_COURS = r.id
s, per = j("GET", "/revues/periodique")
show("revue complete en cours : sa cloture repousserait l'echeance a aujourd'hui + periode", per["etat"] == "en_cours" and per["revue_en_cours"]["complete"] is True
     and per["revue_en_cours"]["echeance_si_cloturee_aujourdhui"] == str(revue_periode.ajouter_mois(today, 12)), per)
with Session(engine) as ss:
    ss.delete(ss.get(RevueAcces, ID_EN_COURS))
    ss.commit()

print("== Periode : modification, confirmation, conflit, audit ==")
for body, quoi in (({"periode_mois": 2, "periode_actuelle": 12}, "periode hors liste"), ({"periode_mois": 24, "periode_actuelle": 12}, "24 mois"),
                   ({"periode_mois": "abc", "periode_actuelle": 12}, "texte"), ({"periode_mois": 3}, "valeur affichee absente"),
                   ({"periode_mois": 3, "periode_actuelle": 12, "reference": "x" * 101}, "reference de 101 caracteres"),
                   ({"periode_mois": 3, "periode_actuelle": 12, "reference": "PSSI" + chr(10) + "v4"}, "caractere de controle dans la reference")):
    s, r = j("PUT", P, body)
    show(f"refuse (422) : {quoi}", s == 422, (s, r))
s, reg = j("GET", P)
show("rien n'a change apres les refus", reg["situation"]["periode_mois"] == 12, reg["situation"]["periode_mois"])
show("apercu avant enregistrement : echeance et etat pour chaque periode",
     reg["apercu"]["3"]["echeance"] == str(revue_periode.ajouter_mois(jour_local(cloture_complete), 3))
     and reg["apercu"]["3"]["etat"] == "en_retard" and reg["apercu"]["12"]["etat"] == "a_jour", reg["apercu"])
s, log0 = j("GET", "/audit?limit=1")
log0 = log0 if isinstance(log0, list) else log0.get("items", [])
max_id = max([x["id"] for x in log0] or [0])
s, reg = j("PUT", P, {"periode_mois": 3, "periode_actuelle": 12, "reference": "  ZZRV PSSI v4, section 5.18 "})
ech3 = revue_periode.ajouter_mois(jour_local(cloture_complete), 3)
show("12 -> 3 mois : enregistre, echeance recalculee tout de suite (en retard)", s == 200 and reg["situation"]["periode_mois"] == 3
     and reg["situation"]["echeance"] == str(ech3) and reg["situation"]["etat"] == "en_retard", reg.get("situation"))
with Session(engine) as ss:
    show("raccourcir ne prepare aucun signalement d'allongement", ss.get(Setting, revue_periode.CLE_ALLONGEMENT) is None)
s, r = j("PUT", P, {"periode_mois": 6, "periode_actuelle": 12})
show("valeur changee entre-temps : refus 409, valeur intacte", s == 409 and "3 mois" in json.dumps(r) and j("GET", P)[1]["situation"]["periode_mois"] == 3, (s, r))
s, log = j("GET", "/audit?limit=50")
log = log if isinstance(log, list) else log.get("items", [])
mod = sorted([x for x in log if x["id"] > max_id and x.get("action") == "revue_periode_modifiee"], key=lambda x: x["id"])
show("audit : une seule entree, ancienne et nouvelle valeur, reference SMSI", len(mod) == 1
     and mod[0]["detail"] == "12 mois -> 3 mois ; reference : ZZRV PSSI v4, section 5.18" and mod[0]["target"] == "reglage/revue_acces" and mod[0]["actor"], mod)
show("historique de l'ecran : derniere modification en tete", reg["historique"][0]["ancienne"] == 12 and reg["historique"][0]["nouvelle"] == 3
     and reg["historique"][0]["reference"] == "ZZRV PSSI v4, section 5.18", reg["historique"][:1])
s, reg = j("PUT", P, {"periode_mois": 3, "periode_actuelle": 3})
s, log = j("GET", "/audit?limit=50")
log = log if isinstance(log, list) else log.get("items", [])
show("meme valeur : aucune nouvelle entree d'audit", s == 200 and len([x for x in log if x["id"] > max_id and x.get("action") == "revue_periode_modifiee"]) == 1)
INFO1 = account("sec_rv_info1", "informatique", email="sec-rv-info1@example.test")
account("sec_rv_info2", "informatique", email="sec-rv-info2@example.test")
actuelle = 3
for p in (1, 6, 12):
    s, reg = j("PUT", P, {"periode_mois": p, "periode_actuelle": actuelle}, INFO1)
    show(f"periode autorisee : {p} mois (autre compte informatique)", s == 200 and reg["situation"]["periode_mois"] == p
         and reg["situation"]["echeance"] == str(revue_periode.ajouter_mois(jour_local(cloture_complete), p)), reg.get("situation"))
    actuelle = p
h = reg["historique"]
show("historique : 5 dernieres modifications au plus, la plus recente en tete", 4 <= len(h) <= 5 and (h[0]["ancienne"], h[0]["nouvelle"], h[0]["compte"]) == (6, 12, "sec_rv_info1")
     and (h[1]["ancienne"], h[1]["nouvelle"]) == (1, 6), h)

print("== Periode : rappels par e-mail ==")
s, reg = j("PUT", P, {"periode_mois": 3, "periode_actuelle": 12})
with Session(engine) as ss:
    cfg = mailer.load_config(ss)
    cfg.revue = True

    def periodiques(jour):
        return [x for x in reminders.collect(ss, cfg, jour)["revue"] if x["cle"].startswith("revue:periodique:")]

    show("J-8 : pas encore de rappel periodique", periodiques(ech3 - timedelta(days=8)) == [])
    it7 = periodiques(ech3 - timedelta(days=7))
    show("J-7 : revue periodique due le JJ/MM/AAAA (periode : 3 mois)", len(it7) == 1 and ("due le %s (p\u00e9riode : 3 mois)" % ech3.strftime("%d/%m/%Y")) in it7[0]["ligne"]
         and it7[0]["cle"] == "revue:periodique:" + ech3.isoformat(), it7)
    itr = periodiques(ech3 + timedelta(days=3))
    show("apres l'echeance : en retard depuis le JJ/MM/AAAA", len(itr) == 1 and ("en retard depuis le %s" % ech3.strftime("%d/%m/%Y")) in itr[0]["ligne"], itr)
    texte = " | ".join(x["ligne"] for x in reminders.collect(ss, cfg, ech3 + timedelta(days=3))["revue"])
    show("rappels de revue : aucun nom, matricule ni compte", "ZZRV" not in texte and "Essai" not in texte and "sec_rv" not in texte, texte)

s, reg = j("PUT", P, {"periode_mois": 12, "periode_actuelle": 3}, INFO1)
with Session(engine) as ss:
    cfg = mailer.load_config(ss)
    cfg.revue = True
    allong = [x for x in reminders.collect(ss, cfg, jour_local())["revue"] if x["cle"].startswith(reminders.ALLONGEMENT_CLE)]
    show("allongement 3 -> 12 mois : une ligne, sans le nom du compte", len(allong) == 1
         and "allong\u00e9e le %s : 3 mois -> 12 mois" % jour_local().strftime("%d/%m/%Y") in allong[0]["ligne"]
         and "sec_rv" not in allong[0]["ligne"] and allong[0]["exclure"] == "sec-rv-info1@example.test", allong)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    corps = {d.email: d.body for d in reminders.digests(ss, cfg, now_utc)}
    show("allongement signale aux autres comptes informatique, pas a son auteur", "allong\u00e9e" in corps.get("sec-rv-info2@example.test", "")
         and "allong\u00e9e" not in corps.get("sec-rv-info1@example.test", ""), sorted(corps))
    ss.add(ReminderSent(kind="revue", cle=allong[0]["cle"], destinataire="sec-rv-info2@example.test", envoye_le=now_utc - timedelta(days=10)))
    ss.commit()
    corps = {d.email: d.body for d in reminders.digests(ss, cfg, now_utc)}
    show("allongement signale une seule fois (pas de relance hebdomadaire)", "allong\u00e9e" not in corps.get("sec-rv-info2@example.test", ""))
    st = revue_acces.etat_rappels(ss)
    show("12 mois, derniere revue complete il y a 100 jours : pas de rappel periodique", st["periodique"] is False, st)

print("== Etape 2 : periode par application, lecture et droits ==")
ERP, GED, ANCIEN = apps["ZZRV-ERP"]["id"], apps["ZZRV-GED"]["id"], apps["ZZRV-Ancien"]["id"]
PA = lambda aid: f"{P}/applications/{aid}"  # noqa: E731
s, cat = j("GET", "/applications")
show("catalogue : periode de revue vide (globale) par defaut", s == 200 and {a["nom"]: a["revue_periode_mois"] for a in cat if a["nom"].startswith("ZZRV-")}
     == {"ZZRV-ERP": None, "ZZRV-Ancien": None, "ZZRV-GED": None}, [(a["nom"], a.get("revue_periode_mois")) for a in cat])
for name, tok in (("RH", RHA), ("RH sans perimetre", RH0), ("lecture", LECA)):
    s1, r1 = j("GET", PA(ERP), token=tok)
    s2, r2 = j("PUT", PA(ERP), {"periode_mois": 1, "periode_actuelle": None}, tok)
    show(f"{name} : periode d'une application introuvable en lecture et en ecriture (404)", s1 == 404 and s2 == 404 and r1 == {"detail": "Not Found", "code": "introuvable"}, (s1, s2, r1))
s, tk = j("POST", "/integrations/tokens", {"nom": "ZZRV jeton etape 2", "source": "zzrv-test",
                                           "droits": list(set(DROITS) - DROITS_RESERVES_OUTIL),
                                           "usage": "assistant", "roles_delegants": ["informatique"], "portee_globale": True, "jours": 1})
s1, _ = j("GET", PA(ERP), token=tk.get("jeton"))
s2, _ = j("PUT", PA(ERP), {"periode_mois": 1, "periode_actuelle": None}, tk.get("jeton"))
show("aucun droit de jeton d'API n'ouvre la periode d'une application (401)", s1 == 401 and s2 == 401, (s1, s2))
j("POST", f"/integrations/tokens/{tk.get('id')}/revoquer", {})
s, r = j("GET", PA(10 ** 9))
show("informatique : application inconnue -> 404", s == 404, (s, r))
s, vue = j("GET", PA(ERP))
s_per, per = j("GET", "/revues/periodique")
show("apercu : derniere revue couvrant l'ERP pour toutes les entites (la partielle d'une entite ne compte pas)",
     s == 200 and vue["periode_mois"] is None and vue["periode_globale"] == 12 and vue["derniere_revue"]["id"] == RID, vue.get("derniere_revue"))
cloture_rid = jour_local(datetime.fromisoformat(str(vue["derniere_revue"]["cloture_le"]).replace("Z", "+00:00")).replace(tzinfo=None))
show("apercu : echeance pour chaque choix (globale = echeance du cycle global, sinon cloture + N mois)",
     vue["apercu"]["globale"]["echeance"] == per["echeance"] and vue["apercu"]["1"]["echeance"] == str(revue_periode.ajouter_mois(cloture_rid, 1))
     and vue["apercu"]["12"]["echeance"] == str(revue_periode.ajouter_mois(cloture_rid, 12)), vue["apercu"])

print("== Etape 2 : modification, conflit, audit ==")
for body, quoi in (({"periode_mois": 2, "periode_actuelle": None}, "periode hors liste"), ({"periode_mois": 24, "periode_actuelle": None}, "24 mois"),
                   ({"periode_mois": "abc", "periode_actuelle": None}, "texte"), ({"periode_mois": 3}, "valeur affichee absente"),
                   ({"periode_mois": 3, "periode_actuelle": None, "reference": "x" * 101}, "reference de 101 caracteres")):
    s, r = j("PUT", PA(ERP), body)
    show(f"application, refuse (422) : {quoi}", s == 422, (s, r))
s, log0 = j("GET", "/audit?limit=1")
log0 = log0 if isinstance(log0, list) else log0.get("items", [])
max_id = max([x["id"] for x in log0] or [0])
s, vue = j("PUT", PA(ERP), {"periode_mois": 1, "periode_actuelle": None, "reference": " ZZRV PSSI 5.18 critique "})
show("ERP : globale -> 1 mois (plus courte que la globale) enregistree", s == 200 and vue["periode_mois"] == 1, vue)
with Session(engine) as ss:
    show("raccourcir ne prepare aucun signalement d'allongement", ss.get(Setting, revue_periode.CLE_ALLONGEMENT_APPLICATION) is None)
s, r = j("PUT", PA(ERP), {"periode_mois": 6, "periode_actuelle": None})
show("valeur changee entre-temps : 409, valeur intacte", s == 409 and "1 mois" in json.dumps(r) and j("GET", PA(ERP))[1]["periode_mois"] == 1, (s, r))
j("PUT", f"/applications/{ERP}", {"nom": "ZZRV-ERP", "description": "essai", "actif": True, "revue_periode_mois": 12})
show("le formulaire du catalogue ne change pas la periode (champ ignore)", j("GET", PA(ERP))[1]["periode_mois"] == 1)
s, log = j("GET", "/audit?limit=50")
log = log if isinstance(log, list) else log.get("items", [])
mod = [x for x in log if x["id"] > max_id and x.get("action") == "revue_periode_application_modifiee"]
show("audit : une entree, ancienne et nouvelle valeur, reference SMSI, cible application", len(mod) == 1
     and mod[0]["detail"] == "globale -> 1 mois ; reference : ZZRV PSSI 5.18 critique" and mod[0]["target"] == f"applications/{ERP}", mod)
with Session(engine) as ss:
    from sqlalchemy import text as sql  # noqa: E402
    try:
        ss.execute(sql("UPDATE applications SET revue_periode_mois = 5 WHERE id = :i"), {"i": ERP})
        ss.commit()
        show("base : contrainte CHECK refuse 5 mois", False)
    except Exception:  # noqa: BLE001
        ss.rollback()
        show("base : contrainte CHECK refuse 5 mois", True)

print("== Etape 2 : echeances par application ==")
s, per = j("GET", "/revues/periodique")
par_app = {a["nom"]: a for a in per["applications"]}
ech_erp = revue_periode.ajouter_mois(cloture_rid, 1)
show("echeances : seules les applications actives a periode propre", s == 200 and "ZZRV-ERP" in par_app and "ZZRV-GED" not in par_app and "ZZRV-Ancien" not in par_app,
     list(par_app))
show("ERP : derniere revue la couvrant + 1 mois", par_app["ZZRV-ERP"]["periode_mois"] == 1 and par_app["ZZRV-ERP"]["derniere_revue"]["id"] == RID
     and par_app["ZZRV-ERP"]["echeance"] == str(ech_erp) and par_app["ZZRV-ERP"]["acces_actifs"] is True, par_app["ZZRV-ERP"])
with Session(engine) as ss:
    cfg = mailer.load_config(ss)
    cfg.revue = True

    def lignes_apps(jour):
        return [x for x in reminders.collect(ss, cfg, jour)["revue"] if x["cle"].startswith("revue:applications:")]

    show("ERP, J-8 : pas de rappel par application", lignes_apps(ech_erp - timedelta(days=8)) == [])
    l7 = lignes_apps(ech_erp - timedelta(days=7))
    show("ERP, J-7 : rappel avec le nom de l'application et la date", len(l7) == 1 and "due pour 1 application(s) : ZZRV-ERP (due le %s, dans 7 jour(s))"
         % ech_erp.strftime("%d/%m/%Y") in l7[0]["ligne"] and l7[0]["cle"] == "revue:applications:%d@%s" % (ERP, ech_erp.isoformat()), l7)
    lr = lignes_apps(ech_erp + timedelta(days=3))
    show("ERP, apres l'echeance : en retard depuis le JJ/MM/AAAA", len(lr) == 1 and "ZZRV-ERP (en retard depuis le %s)" % ech_erp.strftime("%d/%m/%Y") in lr[0]["ligne"], lr)
    show("rappel par application : aucun nom de salarie, matricule ni compte", "ZZRVun" not in lr[0]["ligne"] and "ZZRV-a1" not in lr[0]["ligne"]
         and "Essai" not in lr[0]["ligne"] and "sec_rv" not in lr[0]["ligne"], lr)
    ouverte = RevueAcces(titre="ZZRV ERP en cours", cree_par="sec_rv_test", perimetre={"entites": [], "applications": [ERP]})
    ss.add(ouverte)
    ss.commit()
    show("revue en cours couvrant l'ERP : rappel de l'ERP suspendu", lignes_apps(ech_erp + timedelta(days=3)) == [])
    ouverte.perimetre = {"entites": [EA], "applications": [ERP]}
    ss.add(ouverte)
    ss.commit()
    show("revue en cours d'une seule entite : ne couvre pas l'ERP, le rappel continue", len(lignes_apps(ech_erp + timedelta(days=3))) == 1)
    ouverte.perimetre = {"entites": [], "applications": []}
    ss.add(ouverte)
    ss.commit()
    ID_OUVERTE = ouverte.id
s, per = j("GET", "/revues/periodique")
show("revue complete en cours : etat en_cours pour l'ERP", {a["nom"]: a["etat"] for a in per["applications"]}.get("ZZRV-ERP") == "en_cours", per["applications"])
with Session(engine) as ss:
    ss.delete(ss.get(RevueAcces, ID_OUVERTE))
    ss.commit()

print("== Etape 2 : sortie du cycle global ==")
with Session(engine) as ss:
    from app.models import Application  # noqa: E402
    tous_sauf_ged = sorted(a for a in ss.exec(select(Application.id)).all() if a != GED)
    cloture_hors_ged = datetime.utcnow() - timedelta(days=2)
    hors_ged = RevueAcces(titre="ZZRV sans GED", cree_par="sec_rv_test", perimetre={"entites": [], "applications": tous_sauf_ged},
                          statut="cloturee", cloture_le=cloture_hors_ged, cloture_par="sec_rv_test")
    ss.add(hors_ged)
    ss.commit()
    ID_HORS_GED = hors_ged.id
s, per = j("GET", "/revues/periodique")
show("GED a periode globale : une revue sans la GED n'est pas complete", per["derniere_complete"]["id"] != ID_HORS_GED, per["derniere_complete"])
s, vue = j("PUT", PA(GED), {"periode_mois": 6, "periode_actuelle": None})
s, per = j("GET", "/revues/periodique")
show("GED a 6 mois : elle sort du cycle global, la meme revue devient complete (echeance globale + 12 mois)", s == 200
     and per["derniere_complete"]["id"] == ID_HORS_GED and per["echeance"] == str(revue_periode.ajouter_mois(jour_local(cloture_hors_ged), 12)), per)
par_app = {a["nom"]: a for a in per["applications"]}
show("GED : couverte par la revue complete d'il y a 100 jours (aucune application cochee = toutes), echeance + 6 mois",
     par_app["ZZRV-GED"]["derniere_revue"]["id"] == ID_COMPLETE and par_app["ZZRV-GED"]["echeance"] == str(revue_periode.ajouter_mois(jour_local(cloture_complete), 6))
     and par_app["ZZRV-GED"]["acces_actifs"] is False, par_app.get("ZZRV-GED"))
show("echeances triees de la plus proche a la plus lointaine", [a["echeance"] for a in per["applications"]] == sorted(a["echeance"] for a in per["applications"]),
     [(a["nom"], a["echeance"]) for a in per["applications"]])
with Session(engine) as ss:
    show("GED sans acces actif : absente des applications dues", all(a["application_id"] != GED for a in revue_acces.applications_dues(ss)))
s, lst = j("GET", "/revues")
show("liste des revues : la revue sans la GED est complete", {r["id"]: r["complete"] for r in lst}.get(ID_HORS_GED) is True)

print("== Etape 2 : cloisonnement et allongement ==")
s, paie = j("POST", "/applications", {"nom": "ZZRV-Paie-A", "description": "essai", "entite_id": EA, "actif": True})
j("PUT", PA(paie["id"]), {"periode_mois": 3, "periode_actuelle": None})
noms = lambda tok: {a["nom"] for a in j("GET", "/revues/periodique", token=tok)[1]["applications"]}  # noqa: E731
show("RH de l'entite A : voit l'application de son entite et le catalogue commun", {"ZZRV-Paie-A", "ZZRV-ERP"} <= noms(RHA))
show("RH de l'entite B : ne voit pas l'application de l'entite A", "ZZRV-Paie-A" not in noms(RHB) and "ZZRV-ERP" in noms(RHB))
show("lecture limitee : echeances lisibles", "ZZRV-ERP" in noms(LECA))
blob = json.dumps(j("GET", "/revues/periodique", token=RHA)[1])
show("echeances : aucun nom ni matricule de salarie", "ZZRVun" not in blob and "ZZRV-a1" not in blob and "Essai" not in blob)
s, vue = j("PUT", PA(ERP), {"periode_mois": None, "periode_actuelle": 1}, INFO1)
show("ERP : 1 mois -> globale (12 mois) par un autre compte informatique", s == 200 and vue["periode_mois"] is None, vue)
with Session(engine) as ss:
    cfg = mailer.load_config(ss)
    cfg.revue = True
    allong = [x for x in reminders.collect(ss, cfg, jour_local())["revue"] if x["cle"].startswith(reminders.ALLONGEMENT_CLE + "application:")]
    show("allongement effectif 1 -> 12 mois : une ligne avec le nom de l'application, sans le nom du compte", len(allong) == 1
         and "de l'application ZZRV-ERP allong\u00e9e le %s : 1 mois -> 12 mois" % jour_local().strftime("%d/%m/%Y") in allong[0]["ligne"]
         and "sec_rv" not in allong[0]["ligne"] and allong[0]["exclure"] == "sec-rv-info1@example.test", allong)
    corps = {d.email: d.body for d in reminders.digests(ss, cfg, datetime.now(timezone.utc).replace(tzinfo=None))}
    show("allongement d'application signale aux autres comptes informatique, pas a son auteur",
         "application ZZRV-ERP allong\u00e9e" in corps.get("sec-rv-info2@example.test", "") and "application ZZRV-ERP allong\u00e9e" not in corps.get("sec-rv-info1@example.test", ""),
         sorted(corps))
s, log = j("GET", "/audit?limit=50")
log = log if isinstance(log, list) else log.get("items", [])
show("audit : retour a la periode globale", any(x.get("action") == "revue_periode_application_modifiee" and x["detail"] == "1 mois -> globale" for x in log))
with Session(engine) as ss:
    ss.delete(ss.get(RevueAcces, ID_HORS_GED))
    ss.commit()

print("== Periode : nettoyage ==")
with Session(engine) as ss:
    for rid in (ID_COMPLETE, ID_PARTIELLE):
        ss.delete(ss.get(RevueAcces, rid))
    for r in ss.exec(select(ReminderSent).where(ReminderSent.destinataire.in_(["sec-rv-info1@example.test", "sec-rv-info2@example.test"]))).all():
        ss.delete(r)
    for cle in (revue_periode.CLE_REGLAGE, revue_periode.CLE_ALLONGEMENT, revue_periode.CLE_ALLONGEMENT_APPLICATION):
        reglage = ss.get(Setting, cle)
        if reglage:
            ss.delete(reglage)
    ss.commit()
s, reg = j("GET", P)
show("periode revenue a la valeur par defaut", reg["situation"]["periode_mois"] == 12)
for compte in j("GET", "/auth/accounts")[1]:  # comptes informatique de test desactives : plus de rappels pour eux dans les autres suites
    if compte["username"] in ("sec_rv_info1", "sec_rv_info2"):
        j("PUT", f"/auth/accounts/{compte['id']}", {"actif": False})

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
