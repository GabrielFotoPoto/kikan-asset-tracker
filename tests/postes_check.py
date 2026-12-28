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

"""Postes (lot 0b-2) : Parametrage > Postes, changement de code, referentiel /v1, droits.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/postes_check.py

Cree des postes ZZPO-*, des salaries ZZPO-*, des comptes sec_po_* et des jetons ZZPO (nettoyage : tests/cleanup_test_data.sql).
Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII (accents ecrits avec chr()).
"""
import base64
import codecs
import contextlib
import email
import email.policy
import json
import os
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app import reminders  # noqa: E402
from app.db import engine  # noqa: E402


@contextlib.contextmanager
def planificateur_en_pause():
    """Tient le verrou consultatif de `reminders.single_runner` pour empecher la boucle de fond de l'API d'intervenir."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
        try:
            yield verrou
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
E_AIGU = chr(0xE9)
fails = 0

# Faux serveur SMTP dans le conteneur de l'API (meme principe que tests/mail_check.py) : recoit l'e-mail de traitement d'une demande.
BOITE = []


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        def w(texte):
            self.wfile.write((texte + "\r\n").encode())
        w("220 faux ESMTP")
        while True:
            ligne = self.rfile.readline()
            if not ligne:
                break
            cmd = ligne.decode(errors="replace").strip().upper()
            if cmd == "DATA":
                w("354 go")
                brut = []
                while True:
                    row = self.rfile.readline()
                    if row in (b".\r\n", b""):
                        break
                    brut.append(row)
                BOITE.append(email.message_from_bytes(b"".join(brut), policy=email.policy.default))
                w("250 queued")
            elif cmd == "QUIT":
                w("221 bye")
                break
            else:
                w("250 ok")


class SmtpServeur(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def j(method, path, payload=None, token=None):
    s, b = call(method, path, payload, token)
    try:
        return s, json.loads(b) if b else None
    except ValueError:
        return s, b


def login(user, pw):
    s, r = j("POST", "/auth/login", {"username": user, "password": pw})
    return r["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")


def compte(name, role):
    s, r = j("POST", "/auth/accounts", {"username": name, "password": PW, "role": role, "portee_globale": True}, ADM)
    if s == 409:
        acc = next(a for a in j("GET", "/auth/accounts", token=ADM)[1] if a["username"] == name)
        j("PUT", f"/auth/accounts/{acc['id']}", {"actif": True, "role": role, "password": PW, "portee_globale": True}, ADM)
    return login(name, PW)


def jeton(nom, droits):
    corps = {"nom": nom, "source": "zzpo", "droits": droits, "jours": 1, "portee_globale": True, "entites": []}
    s, r = j("POST", "/integrations/tokens", corps, ADM)
    return r.get("jeton") if s == 201 else None


def sql(requete, **params):
    with Session(engine) as session:
        res = session.execute(text(requete), params)
        lignes = res.fetchall() if res.returns_rows else None
        session.commit()
        return lignes


def max_audit():
    return sql("SELECT COALESCE(MAX(id), 0) FROM audit_log")[0][0]


def audits(depuis, action):
    return sql("SELECT actor, target, detail FROM audit_log WHERE id > :d AND action = :a ORDER BY id", d=depuis, a=action)


def poste(code):
    return next((p for p in j("GET", "/parametres/postes", token=ADM)[1] if p["code"] == code), None)


def detail(r):
    return r.get("detail") if isinstance(r, dict) else str(r)


print("== Preparation (donnees fictives ZZPO) ==")
RH = compte("sec_po_rh", "rh")
INFO2 = compte("sec_po_info", "informatique")
LECT = compte("sec_po_lecture", "lecture")
REF = jeton("ZZPO jeton referentiels", ["referentiels_lecture"])
show("comptes et jeton de test crees", all((RH, INFO2, LECT, REF)))

print("== Droits : gestion reservee au role informatique ==")
s, _ = j("GET", "/parametres/postes")
show("sans session : 401", s == 401, s)
for nom, tok in (("rh", RH), ("lecture", LECT)):
    show(f"{nom} : liste refusee (403)", j("GET", "/parametres/postes", token=tok)[0] == 403)
    show(f"{nom} : creation refusee (403)", j("POST", "/parametres/postes", {"libelle": "ZZPO interdit"}, tok)[0] == 403)
show("un jeton d'API n'ouvre pas le parametrage (401)", j("GET", "/parametres/postes", token=REF)[0] == 401)

print("== Creation ==")
s, silo = j("POST", "/parametres/postes", {"libelle": "  ZZPO Agent   de silo ", "alias": ["ZZPO Operateur silo", " "]}, ADM)
show("creation : 201, libelle nettoye, code propose depuis le libelle", s == 201 and silo["code"] == "ZZPO-AGENT-DE-SILO"
     and silo["libelle"] == "ZZPO Agent de silo" and silo["alias"] == ["ZZPO Operateur silo"] and silo["actif"] is True
     and silo["salaries"] == 0, (s, silo))
s, cond = j("POST", "/parametres/postes", {"libelle": "ZZPO Conducteur d'engins", "code": "zzpo-conducteur",
                                            "alias": ["ZZPO Cariste"]}, INFO2)
show("creation par un autre compte informatique, code saisi mis en majuscules", s == 201 and cond["code"] == "ZZPO-CONDUCTEUR", (s, cond))
s, r = j("POST", "/parametres/postes", {"libelle": "zzpo agent de SILO"}, ADM)
show("libelle deja porte (sans accents ni casse) : 409", s == 409, (s, r))
s, r = j("POST", "/parametres/postes", {"libelle": "ZZPO Chauffeur", "alias": ["zzpo cariste"]}, ADM)
show("alias deja porte par un autre poste actif : 409", s == 409 and "ZZPO-CONDUCTEUR" in detail(r), (s, r))
s, r = j("POST", "/parametres/postes", {"libelle": "ZZPO Autre", "code": "ZZPO-CONDUCTEUR"}, ADM)
show("code deja utilise : 409", s == 409, (s, r))
s, r = j("POST", "/parametres/postes", {"libelle": "ZZPO Cariste"}, ADM)
show("libelle egal a l'alias d'un autre poste : 409", s == 409, (s, r))

print("== Injection et validation ==")
cas = {
    "libelle de 101 caracteres": {"libelle": "Z" * 101},
    "libelle vide": {"libelle": "   "},
    "libelle avec NUL": {"libelle": "ZZPO a" + chr(0) + "b"},
    "libelle avec retour a la ligne": {"libelle": "ZZPO a" + chr(10) + "b"},
    "libelle avec echappement ANSI": {"libelle": "ZZPO " + chr(27) + "[31mrouge"},
    "code invalide (espace)": {"libelle": "ZZPO Chef", "code": "chef equipe"},
    "code accentue": {"libelle": "ZZPO Chef", "code": "CAF" + E_AIGU},
    "code de 31 caracteres": {"libelle": "ZZPO Chef", "code": "Z" * 31},
    "alias de 51 caracteres": {"libelle": "ZZPO Chef", "alias": ["a" * 51]},
    "alias avec tabulation": {"libelle": "ZZPO Chef", "alias": ["a" + chr(9) + "b"]},
    "21 alias": {"libelle": "ZZPO Chef", "alias": [f"ZZPO a{i}" for i in range(21)]},
    "champ inconnu": {"libelle": "ZZPO Chef", "salarie": "x"},
}
for nom, corps in cas.items():
    s, r = j("POST", "/parametres/postes", corps, ADM)
    show(f"refuse (422) : {nom}", s == 422, (s, r))
show("aucun poste cree par les tentatives refusees", not any(p["libelle"].startswith("ZZPO Chef") or "rouge" in p["libelle"]
                                                         for p in j("GET", "/parametres/postes", token=ADM)[1]))

print("== Modification, desactivation, reactivation ==")
depuis = max_audit()
s, r = j("PUT", f"/parametres/postes/{silo['id']}", {"libelle": "ZZPO Agent de silo", "alias": ["ZZPO Operateur silo", "ZZPO Silotier"],
                                                      "actif": True}, ADM)
show("modification des alias : 200", s == 200 and r["alias"] == ["ZZPO Operateur silo", "ZZPO Silotier"] and r["code"] == silo["code"], (s, r))
show("audit : champ alias, sans valeur", [a[2] for a in audits(depuis, "modification")] == ["champs : alias"], audits(depuis, "modification"))
s, r = j("PUT", f"/parametres/postes/{silo['id']}", {"libelle": "ZZPO Agent de silo", "code": "AUTRE", "actif": True}, ADM)
show("le code ne se change pas par la modification (champ refuse, 422)", s == 422, (s, r))
s, r = j("PUT", "/parametres/postes/999999999", {"libelle": "ZZPO x", "actif": True}, ADM)
show("poste inconnu : 404", s == 404, (s, r))
depuis = max_audit()
s, r = j("PUT", f"/parametres/postes/{cond['id']}", {"libelle": cond["libelle"], "alias": cond["alias"], "actif": False}, ADM)
show("desactivation : 200, poste garde en liste", s == 200 and r["actif"] is False and poste("ZZPO-CONDUCTEUR") is not None, (s, r))
show("audit : desactivation avec le code", [a[2] for a in audits(depuis, "parametrage")] == ["desactivation : ZZPO-CONDUCTEUR"],
     audits(depuis, "parametrage"))
s, cariste = j("POST", "/parametres/postes", {"libelle": "ZZPO Cariste"}, ADM)
show("un nom porte seulement par un poste desactive redevient libre", s == 201, (s, cariste))
s, r = j("PUT", f"/parametres/postes/{cond['id']}", {"libelle": cond["libelle"], "alias": cond["alias"], "actif": True}, ADM)
show("reactivation refusee si un poste actif porte desormais un de ses noms (409)", s == 409, (s, r))
s, r = j("PUT", f"/parametres/postes/{cond['id']}", {"libelle": cond["libelle"], "alias": [], "actif": True}, ADM)
show("reactivation sans l'alias en conflit : 200", s == 200 and r["actif"] is True, (s, r))
show("aucune route de suppression (405)", j("DELETE", f"/parametres/postes/{silo['id']}", token=ADM)[0] == 405)

print("== Changement de code (role informatique seulement) ==")
for i in (1, 2, 3):
    s, u = j("POST", "/users", {"nom": f"Fictif{i}", "prenom": "ZZPO", "matricule": f"ZZPO-{i}"}, ADM)
    if s == 201 and i < 3:
        sql("UPDATE users SET code_poste = :c WHERE id = :i", c=silo["code"], i=u["id"])
show("salaries fictifs rattaches au poste (compteur)", poste(silo["code"])["salaries"] == 2, poste(silo["code"]))
URL = f"/parametres/postes/{silo['id']}/code"
s, r = j("PUT", URL, {"code": "ZZPO-SILO", "apercu": True}, RH)
show("rh : changement de code refuse (403)", s == 403, (s, r))
s, r = j("PUT", URL, {"code": "ZZPO-SILO", "apercu": True}, REF)
show("jeton d'API : changement de code refuse (401)", s == 401, (s, r))
depuis = max_audit()
s, r = j("PUT", URL, {"code": "zzpo-silo", "apercu": True}, ADM)
show("apercu : nombre de salaries concernes, rien n'est modifie", s == 200 and r == {"apercu": True, "ancien": "ZZPO-AGENT-DE-SILO",
     "nouveau": "ZZPO-SILO", "salaries": 2} and poste("ZZPO-AGENT-DE-SILO") is not None, (s, r))
s, r = j("PUT", URL, {"code": "ZZPO-SILO"}, ADM)
show("sans le nombre annonce (pas de confirmation) : 422", s == 422, (s, r))
s, r = j("PUT", URL, {"code": "ZZPO-SILO", "salaries": 5}, ADM)
show("nombre annonce perime : 409, rien n'est modifie", s == 409 and poste("ZZPO-AGENT-DE-SILO") is not None, (s, r))
s, r = j("PUT", URL, {"code": "ZZPO-CONDUCTEUR", "salaries": 2}, ADM)
show("code deja utilise : 409", s == 409, (s, r))
s, r = j("PUT", URL, {"code": "zzpo cariste", "salaries": 2}, ADM)
show("code invalide : 422", s == 422, (s, r))
s, r = j("PUT", URL, {"code": "ZZPO-AGENT-DE-SILO", "salaries": 2}, ADM)
show("code identique : 422", s == 422, (s, r))
show("aucun audit de changement pour les tentatives refusees", not audits(depuis, "poste_code_change"))
s, r = j("PUT", URL, {"code": "ZZPO-SILO", "salaries": 2}, INFO2)
show("confirmation : 200, 2 salaries mis a jour", s == 200 and r["nouveau"] == "ZZPO-SILO" and r["salaries"] == 2, (s, r))
show("ancien code garde en alias", (r.get("poste") or {}).get("alias") == ["ZZPO Operateur silo", "ZZPO Silotier", "ZZPO-AGENT-DE-SILO"], r)
lignes = sql("SELECT code_poste FROM users WHERE matricule LIKE 'ZZPO-%' ORDER BY matricule")
show("salaries rattaches : nouveau code ; salarie sans poste inchange", [x[0] for x in lignes] == ["ZZPO-SILO", "ZZPO-SILO", None], lignes)
lignes = audits(depuis, "poste_code_change")
show("audit : ancien et nouveau code, nombre de salaries, auteur", len(lignes) == 1 and lignes[0][0] == "sec_po_info"
     and lignes[0][2].startswith("ZZPO-AGENT-DE-SILO -> ZZPO-SILO ; 2 salarie(s)"), lignes)
show("audit : aucun nom de salarie", "Fictif" not in json.dumps([list(x) for x in lignes]))
s, r = j("POST", "/parametres/postes", {"libelle": "ZZPO Nouveau", "code": "ZZPO-AGENT-DE-SILO"}, ADM)
show("l'ancien code (alias d'un poste actif) ne peut pas etre repris par un autre poste (409)", s == 409, (s, r))
s, r = j("PUT", URL, {"code": "ZZPO-AGENT-DE-SILO", "salaries": 2}, ADM)
show("retour a l'ancien code : il sort des alias, le code quitte devient alias", s == 200
     and r["poste"]["alias"] == ["ZZPO Operateur silo", "ZZPO Silotier", "ZZPO-SILO"], (s, r))
show("salaries suivis au retour", [x[0] for x in sql("SELECT code_poste FROM users WHERE matricule LIKE 'ZZPO-%' ORDER BY matricule")]
     == ["ZZPO-AGENT-DE-SILO", "ZZPO-AGENT-DE-SILO", None])

print("== Base : liste fermee ==")
try:
    sql("UPDATE users SET code_poste = 'ZZPO-INCONNU' WHERE matricule = 'ZZPO-3'")
    refus = False
except Exception:  # noqa: BLE001
    refus = True
show("la base refuse un code de poste inconnu sur une fiche (cle etrangere)", refus)

print("== Referentiel /v1/referentiels/postes ==")
s, r = j("GET", "/v1/referentiels/postes", token=REF)
els = {e["code"]: e for e in (r or {}).get("elements", [])} if s == 200 else {}
show("200 avec referentiels_lecture", s == 200 and r.get("type") == "postes", (s, r))
show("postes actifs avec libelle et alias (anciens codes compris)", els.get("ZZPO-AGENT-DE-SILO", {}).get("alias")
     == ["ZZPO Operateur silo", "ZZPO Silotier", "ZZPO-SILO"] and "ZZPO-CONDUCTEUR" in els, els.get("ZZPO-AGENT-DE-SILO"))
show("aucun nombre de salaries ni identifiant interne expose", bool(els) and all(set(e) == {"code", "libelle", "alias", "gammes"} for e in els.values()))
j("PUT", f"/parametres/postes/{cariste['id']}", {"libelle": "ZZPO Cariste", "alias": [], "actif": False}, ADM)
s, r = j("GET", "/v1/referentiels/postes", token=REF)
show("poste desactive absent du referentiel", s == 200 and "ZZPO-CARISTE" not in [e["code"] for e in r["elements"]], r)
SANS = jeton("ZZPO jeton sans droit", ["users_lecture"])
show("sans referentiels_lecture : 403", call("GET", "/v1/referentiels/postes", token=SANS)[0] == 403)

print("== Fiche salarie (interface) : liste fermee ==")
s, liste = j("GET", "/postes", token=RH)
show("rh : liste des postes pour la fiche (code, libelle, alias, actif ; sans nombre de salaries)", s == 200 and liste
     and all(set(x) == {"code", "libelle", "alias", "actif"} for x in liste), (s, liste[:1] if isinstance(liste, list) else liste))
show("lecture : liste des postes refusee (403, il ne recoit plus le poste)", j("GET", "/postes", token=LECT)[0] == 403)
show("sans session : 401", j("GET", "/postes")[0] == 401)
s, u4 = j("POST", "/users", {"nom": "Fictif4", "prenom": "ZZPO", "matricule": "ZZPO-4", "code_poste": "ZZPO-AGENT-DE-SILO"}, RH)
show("rh : creation avec un poste actif (201)", s == 201 and u4.get("code_poste") == "ZZPO-AGENT-DE-SILO", (s, u4))
s, r = j("POST", "/users", {"nom": "Fictif5", "prenom": "ZZPO", "matricule": "ZZPO-5", "code_poste": "zzpo-silo"}, RH)
show("ancien code (alias) accepte et enregistre sous le code actuel", s == 201 and r.get("code_poste") == "ZZPO-AGENT-DE-SILO", (s, r))
s, r = j("POST", "/users", {"nom": "Fictif6", "prenom": "ZZPO", "matricule": "ZZPO-6", "code_poste": "ZZPO-INCONNU"}, RH)
show("code inconnu : 422, aucune fiche creee", s == 422 and not sql("SELECT 1 FROM users WHERE matricule = 'ZZPO-6'"), (s, r))
s, r = j("POST", "/users", {"nom": "Fictif6", "prenom": "ZZPO", "matricule": "ZZPO-6", "code_poste": "ZZPO-CARISTE"}, RH)
show("poste desactive : 422 pour une nouvelle fiche", s == 422, (s, r))
s, r = j("POST", "/users", {"nom": "Fictif6", "prenom": "ZZPO", "matricule": "ZZPO-6", "code_poste": "ZZPO" + chr(0) + "X"}, RH)
show("code avec caractere de controle : 422", s == 422, (s, r))
s, r = j("POST", "/users", {"nom": "Fictif6", "prenom": "ZZPO", "matricule": "ZZPO-6", "code_poste": "Z" * 101}, RH)
show("code de 101 caracteres : 422", s == 422, (s, r))
s, r = j("POST", "/users", {"nom": "Fictif7", "prenom": "ZZPO", "matricule": "ZZPO-7", "code_poste": "ZZPO-AGENT-DE-SILO"}, LECT)
show("lecture : ecriture refusee (403)", s == 403, (s, r))
base = {k: u4[k] for k in ("matricule", "nom", "prenom", "entite_id", "email", "service", "statut", "date_arrivee", "date_sortie", "acronyme")}
s, r = j("PUT", f"/users/{u4['id']}", {**base, "code_poste": None}, RH)
show("modification : retrait du poste (aucun poste)", s == 200 and r.get("code_poste") is None, (s, r))
s, r = j("PUT", f"/users/{u4['id']}", {**base, "code_poste": "ZZPO-CONDUCTEUR"}, RH)
show("modification : nouveau poste actif", s == 200 and r.get("code_poste") == "ZZPO-CONDUCTEUR", (s, r))
j("PUT", f"/parametres/postes/{cond['id']}", {"libelle": cond["libelle"], "alias": [], "actif": False}, ADM)
s, r = j("PUT", f"/users/{u4['id']}", {**base, "nom": "Fictif4b", "code_poste": "ZZPO-CONDUCTEUR"}, RH)
show("poste desactive depuis : la fiche le garde quand on l'enregistre (200)", s == 200 and r.get("code_poste") == "ZZPO-CONDUCTEUR", (s, r))
s, r = j("GET", f"/users/{u4['id']}", token=RH)
show("rh : poste visible sur la fiche", s == 200 and r.get("code_poste") == "ZZPO-CONDUCTEUR", (s, r))
s, r = j("GET", f"/users/{u4['id']}", token=LECT)
show("lecture : poste absent de la fiche (role lecture minimise)", s == 200 and "code_poste" not in r, (s, r))
j("PUT", f"/parametres/postes/{cond['id']}", {"libelle": cond["libelle"], "alias": [], "actif": True}, ADM)

print("== /v1 : code_poste en ecriture et en lecture ==")
STRICT = jeton("ZZPO jeton strict", ["users_ecriture", "users_lecture"])
SOUPLE = jeton("ZZPO jeton souple", ["users_ecriture", "users_lecture"])
sql("UPDATE api_tokens SET mode_strict = (nom = 'ZZPO jeton strict') WHERE nom LIKE 'ZZPO jeton s%'")


def salarie_v1(tok, ext, code_poste, dry_run=False, **kw):
    corps = {"nom": "Fictif" + ext[-2:], "prenom": "ZZPO", "matricule": "ZZPO-" + ext, "code_poste": code_poste, **kw}
    return j("PUT", f"/v1/users/{ext}" + ("?dry_run=true" if dry_run else ""), corps, tok)


s, r = salarie_v1(STRICT, "V1-01", "ZZPO-INCONNU")
show("strict : code_poste inconnu -> resultat refuse, message hors referentiel", s == 200 and r.get("resultat") == "refuse"
     and r.get("message") == "Valeur hors referentiel : code_poste", (s, r))
show("strict : rien n'est cree", not sql("SELECT 1 FROM users WHERE matricule = 'ZZPO-V1-01'"))
j("PUT", f"/parametres/postes/{cariste['id']}", {"libelle": "ZZPO Cariste", "alias": [], "actif": False}, ADM)
s, r = salarie_v1(STRICT, "V1-02", "ZZPO-CARISTE")
show("strict : poste desactive -> refuse", s == 200 and r.get("resultat") == "refuse", (s, r))
s, r = salarie_v1(STRICT, "V1-03", "ZZPO-SILO", dry_run=True)
show("strict : simulation avec un ancien code -> cree (simule)", s == 200 and r.get("resultat") == "cree" and r.get("id") is None, (s, r))
s, r = salarie_v1(STRICT, "V1-03", "zzpo-silo")
code = sql("SELECT code_poste FROM users WHERE matricule = 'ZZPO-V1-03'")
show("strict : ancien code accepte, enregistre sous le code actuel", s == 200 and r.get("resultat") == "cree"
     and code == [("ZZPO-AGENT-DE-SILO",)], (s, r, code))
s, r = salarie_v1(STRICT, "V1-04", "ZZPO Operateur silo")
code = sql("SELECT code_poste FROM users WHERE matricule = 'ZZPO-V1-04'")
show("strict : alias (autre nom) accepte", s == 200 and r.get("resultat") == "cree" and code == [("ZZPO-AGENT-DE-SILO",)], (s, r, code))
s, r = salarie_v1(SOUPLE, "V1-05", "ZZPO-INCONNU")
code = sql("SELECT code_poste FROM users WHERE matricule = 'ZZPO-V1-05'")
show("souple : code_poste inconnu ignore (champs_ignores), salarie cree sans poste", s == 200 and r.get("resultat") == "cree"
     and r.get("champs_ignores") == ["code_poste"] and code == [(None,)], (s, r, code))
show("souple : aucun poste cree par l'API", not sql("SELECT 1 FROM postes WHERE code = 'ZZPO-INCONNU'"))
s, r = salarie_v1(SOUPLE, "V1-05", "ZZPO-AGENT-DE-SILO")
code = sql("SELECT code_poste FROM users WHERE matricule = 'ZZPO-V1-05'")
show("fiche existante sans poste : le poste est complete (modifie)", s == 200 and r.get("resultat") == "modifie"
     and code == [("ZZPO-AGENT-DE-SILO",)], (s, r, code))
s, r = salarie_v1(SOUPLE, "V1-05", "ZZPO-CONDUCTEUR")
code = sql("SELECT code_poste FROM users WHERE matricule = 'ZZPO-V1-05'")
show("fiche existante avec un autre poste : jamais d'ecrasement (champs_ignores)", s == 200 and "code_poste" in (r.get("champs_ignores") or [])
     and code == [("ZZPO-AGENT-DE-SILO",)], (s, r, code))
s, r = j("POST", "/v1/users/_batch", {"items": [
    {"id_externe": "V1-06", "nom": "Fictif06", "prenom": "ZZPO", "code_poste": "ZZPO-CONDUCTEUR"},
    {"id_externe": "V1-07", "nom": "Fictif07", "prenom": "ZZPO", "code_poste": "ZZPO-INCONNU"}]}, STRICT)
show("lot strict : un element accepte, un refuse", s == 200 and [x["resultat"] for x in r.get("resultats", [])] == ["cree", "refuse"], (s, r))
s, r = j("PUT", "/v1/users/V1-08", {"nom": "Fictif08", "prenom": "ZZPO", "code_poste": "Z" * 101}, STRICT)
show("/v1 : code_poste de 101 caracteres -> 422", s == 422, (s, r))
s, r = j("GET", "/v1/users?limit=500", token=STRICT)
lus = {u["id_externe"]: u.get("code_poste") for u in (r or []) if u.get("id_externe")} if s == 200 else {}
show("GET /v1/users expose code_poste", lus.get("V1-03") == "ZZPO-AGENT-DE-SILO" and lus.get("V1-06") == "ZZPO-CONDUCTEUR", lus)
show("GET /v1/users : champ code_poste present pour chaque salarie", s == 200 and all("code_poste" in u for u in r), s)

print("== RGPD : la purge efface la fiche et son poste ==")
s, u8 = j("POST", "/users", {"nom": "Fictif8", "prenom": "ZZPO", "matricule": "ZZPO-8", "code_poste": "ZZPO-AGENT-DE-SILO"}, ADM)
sql("UPDATE users SET statut = 'sorti', date_sortie = CURRENT_DATE - 2000 WHERE id = :i", i=u8["id"])
avant = poste("ZZPO-AGENT-DE-SILO")["salaries"]
s, r = j("POST", "/rgpd/purge", {"ids": [u8["id"]]}, ADM)
show("purge du salarie sorti : 200, 1 salarie", s == 200 and r.get("count") == 1, (s, r))
show("fiche et poste du salarie effaces (plus aucune ligne)", not sql("SELECT 1 FROM users WHERE id = :i", i=u8["id"]))
show("le poste reste dans la liste, un salarie de moins", poste("ZZPO-AGENT-DE-SILO")["salaries"] == avant - 1)

print("== Demandes d'ajout : creation ==")
INFO3 = compte("sec_po_info3", "informatique")
sql("UPDATE accounts SET email = 'sec.po.rh@exemple.test' WHERE username = 'sec_po_rh'")
SMTP = SmtpServeur(("127.0.0.1", 0), Smtp)
threading.Thread(target=SMTP.serve_forever, daemon=True).start()
s, r = j("PUT", "/mail/config", {"actif": True, "hote": "127.0.0.1", "port": SMTP.server_address[1], "securite": "aucune",
                                 "utilisateur": "", "expediteur": "kikan@exemple.test", "verifier_cert": True,
                                 "liste": "liste@exemple.test", "heure": 23, "renouv": False, "renouv_jours": 30, "depart": False,
                                 "depart_jours": 14, "nonrestit": False, "nonrestit_sem": 2, "rapport": False, "rapport_jour": 1,
                                 "rapport_pj": "aucune"}, ADM)
show("envoi d'e-mails configure vers un faux serveur SMTP (donnees fictives)", s == 200, (s, r))
DEMJ = jeton("ZZPO jeton demandes", ["postes_demande"])
DEMJ2 = jeton("ZZPO jeton demandes 2", ["postes_demande"])
show("jetons avec le droit postes_demande crees (droit accepte)", bool(DEMJ and DEMJ2))
s, r = j("POST", "/postes/demandes", {"libelle": "ZZPO Chauffeur poids lourd", "motif": "Nouveau site de stockage"}, RH)
show("rh : demande d'ajout -> 202 {id, statut en_attente}", s == 202 and set(r) == {"id", "statut"} and r["statut"] == "en_attente", (s, r))
D_RH = r.get("id") if isinstance(r, dict) else None
show("la demande n'ajoute rien a la liste", poste("ZZPO-CHAUFFEUR-POIDS-LOURD") is None)
s, r = j("POST", "/postes/demandes", {"libelle": "zzpo chauffeur  POIDS lourd"}, INFO2)
show("doublon d'une demande en attente (sans accents ni casse) : 409", s == 409 and "en attente" in detail(r), (s, r))
s, r = j("POST", "/postes/demandes", {"libelle": "ZZPO Operateur silo"}, RH)
show("libelle deja porte par un poste actif (alias) : 409", s == 409 and "existe d\u00e9j\u00e0" in detail(r), (s, r))
for nom, corps in {
    "libelle vide": {"libelle": "  "},
    "libelle de 101 caracteres": {"libelle": "Z" * 101},
    "libelle avec NUL": {"libelle": "ZZPO a" + chr(0) + "b"},
    "libelle avec retour a la ligne": {"libelle": "ZZPO a" + chr(10) + "b"},
    "motif de 201 caracteres": {"libelle": "ZZPO Motif long", "motif": "m" * 201},
    "motif avec echappement ANSI": {"libelle": "ZZPO Motif ansi", "motif": chr(27) + "[2J"},
    "champ salarie refuse (minimisation)": {"libelle": "ZZPO Avec salarie", "salarie_id": 1},
}.items():
    s, r = j("POST", "/postes/demandes", corps, RH)
    show(f"demande refusee (422) : {nom}", s == 422, (s, r))
show("lecture : pas de demande (403)", j("POST", "/postes/demandes", {"libelle": "ZZPO Lecture"}, LECT)[0] == 403)
show("sans session : 401", j("POST", "/postes/demandes", {"libelle": "ZZPO Anonyme"})[0] == 401)
s, r = j("POST", "/postes/demandes", {"libelle": "ZZPO Technicien N2", "motif": "Support de niveau 2"}, INFO2)
D_INFO2 = r.get("id") if isinstance(r, dict) else None
show("informatique : demande -> 202", s == 202, (s, r))

print("== Demandes par jeton (/v1) ==")
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO Agent de quai", "motif": "Outil de recrutement"}, DEMJ)
D_JETON = r.get("id") if isinstance(r, dict) else None
show("jeton postes_demande : 202 {id, statut}", s == 202 and r.get("statut") == "en_attente" and set(r) == {"id", "statut"}, (s, r))
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO agent de QUAI"}, DEMJ2)
show("/v1 : doublon en attente -> 409", s == 409, (s, r))
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO-CONDUCTEUR"}, DEMJ)
show("/v1 : poste actif (code) -> 409", s == 409, (s, r))
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO x" + chr(1)}, DEMJ)
show("/v1 : caractere de controle -> 422", s == 422, (s, r))
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "Z" * 101}, DEMJ)
show("/v1 : libelle trop long -> 422", s == 422, (s, r))
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO x", "motif": "m" * 201}, DEMJ)
show("/v1 : motif trop long -> 422", s == 422, (s, r))
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO Sans droit"}, REF)
show("/v1 : sans le droit postes_demande -> 403", s == 403, (s, r))
show("/v1 : sans jeton -> 401", j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO x"})[0] == 401)
s, r = j("GET", f"/v1/referentiels/postes/demandes/{D_JETON}", token=DEMJ)
show("/v1 : le jeton lit sa demande (en_attente, sans motif ni demandeur)", s == 200 and r.get("statut") == "en_attente"
     and set(r) == {"id", "libelle_propose", "statut", "cree_le", "traite_le", "code_poste", "commentaire"}, (s, r))
s, r = j("GET", f"/v1/referentiels/postes/demandes/{D_JETON}", token=DEMJ2)
show("/v1 : un autre jeton ne lit pas cette demande -> 404", s == 404, (s, r))
s, r = j("GET", f"/v1/referentiels/postes/demandes/{D_RH}", token=DEMJ)
show("/v1 : la demande d'un compte n'est pas lisible par un jeton -> 404", s == 404, (s, r))
show("/v1 : demande inexistante -> 404 (meme reponse)", j("GET", "/v1/referentiels/postes/demandes/999999999", token=DEMJ)[0] == 404)
show("/v1 : lecture sans le droit -> 403", j("GET", f"/v1/referentiels/postes/demandes/{D_JETON}", token=REF)[0] == 403)

print("== Demande par jeton outil : rattachee a son createur, plafond par jeton (confirme par l'utilisateur le 30/11/2026) ==")
rattache = sql("SELECT a.username FROM poste_demandes d JOIN accounts a ON a.id = d.demande_par_account_id WHERE d.id = :i",
               i=D_JETON)
show("/v1 : la demande du jeton outil est rattachee au compte qui a cree le jeton", [tuple(x) for x in rattache] == [(ADMIN,)],
     rattache)
from app.postes_demandes import MAX_EN_ATTENTE  # noqa: E402
plafond = [j("POST", "/v1/referentiels/postes/demandes", {"libelle": f"ZZPO Plafond {i}"}, DEMJ2)[0] for i in range(MAX_EN_ATTENTE + 1)]
show("/v1 : plafond compte par jeton outil (429 a la demande de trop)", plafond == [202] * MAX_EN_ATTENTE + [429], plafond)
s, r = j("POST", "/postes/demandes", {"libelle": "ZZPO Plafond createur"}, ADM)
show("le createur garde son propre plafond (les demandes de ses jetons outil n'y comptent pas)", s == 202, (s, r))
sql("DELETE FROM poste_demandes WHERE libelle_propose LIKE 'ZZPO Plafond%'")

print("== Traitement : informatique seulement, jamais sa propre demande ==")
s, r = j("GET", "/parametres/postes/demandes", token=ADM)
attente = {d["id"]: d for d in r.get("en_attente", [])} if s == 200 else {}
show("liste des demandes en attente (informatique)", s == 200 and {D_RH, D_INFO2, D_JETON} <= set(attente), (s, str(r)[:150]))
show("demandeur affiche : compte, ou nom du jeton (jamais sa valeur)", attente.get(D_RH, {}).get("demande_par") == "sec_po_rh"
     and attente.get(D_JETON, {}).get("demande_par") == "jeton : ZZPO jeton demandes pour " + ADMIN and "kik_" not in json.dumps(r),
     attente.get(D_JETON))
show("rh : liste des demandes a traiter refusee (403)", j("GET", "/parametres/postes/demandes", token=RH)[0] == 403)
s, r = j("POST", f"/parametres/postes/demandes/{D_RH}/accepter", {"libelle": "ZZPO Chauffeur poids lourd"}, RH)
show("un RH ne valide pas (403)", s == 403, (s, r))
s, r = j("POST", f"/parametres/postes/demandes/{D_RH}/refuser", {}, RH)
show("un RH ne refuse pas (403)", s == 403, (s, r))
s, r = j("POST", f"/parametres/postes/demandes/{D_JETON}/accepter", {"libelle": "ZZPO Agent de quai"}, DEMJ)
show("un jeton ne valide pas (401)", s == 401, (s, r))
s, r = j("GET", "/parametres/postes/demandes", token=INFO2)
show("sa propre demande est signalee (la_mienne)", s == 200 and any(d["id"] == D_INFO2 and d["la_mienne"] for d in r["en_attente"]), r)
s, r = j("POST", f"/parametres/postes/demandes/{D_INFO2}/accepter", {"libelle": "ZZPO Technicien N2"}, INFO2)
show("personne ne valide sa propre demande (403)", s == 403 and "propre demande" in detail(r), (s, r))
s, r = j("POST", f"/parametres/postes/demandes/{D_INFO2}/refuser", {}, INFO2)
show("personne ne refuse sa propre demande (403)", s == 403, (s, r))
show("rien n'a ete cree", poste("ZZPO-TECHNICIEN-N2") is None)
s, r = j("POST", "/parametres/postes/demandes/999999999/refuser", {}, ADM)
show("demande inconnue : 404", s == 404, (s, r))
s, r = j("POST", f"/parametres/postes/demandes/{D_RH}/refuser", {"commentaire": "c" * 201}, ADM)
show("commentaire de 201 caracteres : 422, demande toujours en attente", s == 422, (s, r))
s, r = j("POST", f"/parametres/postes/demandes/{D_RH}/accepter", {"libelle": "ZZPO Operateur silo"}, ADM)
show("acceptation avec un libelle deja porte : 409, rien n'est ecrit", s == 409, (s, r))
depuis = max_audit()
s, r = j("POST", f"/parametres/postes/demandes/{D_RH}/accepter", {"libelle": "ZZPO Chauffeur poids lourd", "code": "ZZPO-CHAUFFEUR-PL",
                                                                  "alias": ["ZZPO Conducteur PL"]}, INFO2)
show("acceptation par un autre compte informatique : poste cree, demande acceptee", s == 200 and r.get("statut") == "acceptee"
     and r.get("code_poste") == "ZZPO-CHAUFFEUR-PL" and r.get("traite_par") == "sec_po_info", (s, r))
show("poste cree actif avec son alias", (poste("ZZPO-CHAUFFEUR-PL") or {}).get("alias") == ["ZZPO Conducteur PL"])
for _ in range(20):
    if BOITE:
        break
    time.sleep(0.5)
mail = BOITE[0] if BOITE else None
corps = mail.get_body(preferencelist=("plain",)).get_content() if mail else ""
show("e-mail au compte demandeur : sujet et decision", mail is not None and mail["To"] == "sec.po.rh@exemple.test"
     and mail["Subject"] == "[Kikan] Demande de poste accept\u00e9e" and "ZZPO-CHAUFFEUR-PL" in corps, (mail and mail["Subject"], corps[:120]))
show("e-mail minimal : ni motif ni nom de salarie", "stockage" not in corps and "Fictif" not in corps, corps[:200])
lignes = audits(depuis, "poste_demande_acceptee")
show("audit : acceptation avec le code cree, sans motif", len(lignes) == 1 and "ZZPO-CHAUFFEUR-PL" in lignes[0][2]
     and "stockage" not in json.dumps([list(x) for x in lignes]), lignes)
s, r = j("POST", f"/parametres/postes/demandes/{D_RH}/refuser", {}, ADM)
show("demande deja traitee : 409", s == 409, (s, r))
s, r = j("POST", f"/parametres/postes/demandes/{D_JETON}/refuser", {}, ADM)
show("le createur du jeton ne traite pas la demande de son jeton (403)", s == 403 and "propre demande" in detail(r), (s, r))
EMAIL_ADMIN = sql("SELECT email FROM accounts WHERE username = :u", u=ADMIN)[0][0]
sql("UPDATE accounts SET email = 'zz.createur.jeton@exemple.test' WHERE username = :u", u=ADMIN)
s, r = j("POST", f"/parametres/postes/demandes/{D_JETON}/refuser", {"commentaire": "Utiliser ZZPO Conducteur d'engins"}, INFO3)
show("refus avec commentaire par un autre compte informatique : 200", s == 200 and r.get("statut") == "refusee", (s, r))
s, r = j("POST", f"/parametres/postes/demandes/{D_INFO2}/refuser", {"commentaire": "Pas de niveau 2 pour l'instant"}, INFO3)
show("la demande d'un compte informatique est traitee par un autre", s == 200, (s, r))
s, r = j("GET", f"/v1/referentiels/postes/demandes/{D_JETON}", token=DEMJ)
for _ in range(20):
    if len(BOITE) >= 2:
        break
    time.sleep(0.5)
time.sleep(1)
sql("UPDATE accounts SET email = :e WHERE username = :u", e=EMAIL_ADMIN, u=ADMIN)
show("e-mail au createur du jeton (compte rattache), aucun pour un compte sans adresse",
     len(BOITE) == 2 and BOITE[1]["To"] == "zz.createur.jeton@exemple.test", [m["To"] for m in BOITE])
show("/v1 : le jeton lit le refus et le commentaire", s == 200 and r.get("statut") == "refusee"
     and r.get("commentaire") == "Utiliser ZZPO Conducteur d'engins" and r.get("traite_le"), (s, r))

print("== Profils de jetons : un LLM par profil (RH, DSI), validation toujours humaine ==")
from app.apitoken import DROITS  # noqa: E402
from app import confirmation_regles as _cr  # noqa: E402
from app.openapi_v1 import texte_v1  # noqa: E402
show("postes_validation reserve a l'informatique (jamais rh) et sous confirmation 0c",
     "postes_demande" in DROITS and "postes_validation" in DROITS
     and "postes_validation" in _cr.ROLE_DROITS["informatique"]
     and "postes_validation" not in _cr.ROLE_DROITS["rh"], DROITS)
chemins_v1 = json.loads(texte_v1())["paths"]
show("contrat /v1 : acceptation et refus de demande declares dans CONFIRMABLES (0c obligatoire)",
     ("POST", "/v1/parametres/postes/demandes/{demande_id}/accepter") in _cr.CONFIRMABLES
     and ("POST", "/v1/parametres/postes/demandes/{demande_id}/refuser") in _cr.CONFIRMABLES
     and "/v1/parametres/postes/demandes/{demande_id}/accepter" in chemins_v1
     and "/v1/parametres/postes/demandes/{demande_id}/refuser" in chemins_v1,
     sorted(c for c in chemins_v1 if "postes" in c))
PROFIL_RH = jeton("ZZPO profil RH", ["postes_demande", "referentiels_lecture"])
PROFIL_DSI = jeton("ZZPO profil DSI", sorted(set(DROITS) - _cr.DROITS_RESERVES_ASSISTANT))
show("jetons de profil crees (RH : 2 droits ; DSI : tous les droits outil)", bool(PROFIL_RH and PROFIL_DSI))
show("creation jeton outil avec postes_validation refusee (422)", jeton("ZZPO outil postes_validation", ["postes_validation"]) is None)
s, r = j("GET", "/v1/me", token=PROFIL_RH)
show("profil RH : exactement postes_demande et referentiels_lecture", s == 200 and sorted(r.get("droits", [])) == ["postes_demande", "referentiels_lecture"], r)
s, r = j("GET", "/v1/referentiels/postes", token=PROFIL_RH)
show("profil RH : lit le referentiel des postes (200)", s == 200, s)
s, r = j("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZPO Profil RH", "motif": "Nouvelle activite"}, PROFIL_RH)
D_PROFIL = r.get("id") if isinstance(r, dict) else None
show("profil RH : demande un poste (202)", s == 202 and D_PROFIL, (s, r))
show("profil RH : relit sa demande (200)", j("GET", f"/v1/referentiels/postes/demandes/{D_PROFIL}", token=PROFIL_RH)[0] == 200)
for methode, chemin, corps in (("GET", "/v1/users", None), ("PUT", "/v1/users/ZZPO-PROFIL", {"nom": "Fictif", "prenom": "ZZPO"}),
                               ("POST", "/v1/users/_batch", {"items": [{"id_externe": "ZZPO-P2", "nom": "F", "prenom": "ZZPO"}]}),
                               ("GET", "/v1/assets", None), ("PUT", "/v1/assets/ZZPO-PROFIL", {"type": "ZZPO portable"}),
                               ("GET", "/v1/tickets", None)):
    s, r = j(methode, chemin, corps, PROFIL_RH)
    show(f"profil RH : {methode} {chemin} refuse (403), rien d'autre que demander et lire", s == 403, (s, r))
show("profil RH : aucune ecriture de salarie", not sql("SELECT 1 FROM users WHERE matricule LIKE 'ZZPO-P%'"))
for nom, tok in (("profil RH", PROFIL_RH), ("profil DSI (tous les droits)", PROFIL_DSI)):
    for action, corps in (("accepter", {"libelle": "ZZPO Profil RH"}), ("refuser", {"commentaire": "non"})):
        s, r = j("POST", f"/parametres/postes/demandes/{D_PROFIL}/{action}", corps, tok)
        show(f"{nom} : jamais de validation ({action} refuse, 401)", s == 401, (s, r))
        s, r = j("POST", f"/v1/parametres/postes/demandes/{D_PROFIL}/{action}?dry_run=true", corps, tok)
        show(f"{nom} : jeton outil refuse sur /v1/parametres/postes/demandes/{{id}}/{action} (403)", s == 403, (s, r))
    show(f"{nom} : liste des demandes a traiter refusee (401)", j("GET", "/parametres/postes/demandes", token=tok)[0] == 401)
    show(f"{nom} : GET /v1/parametres/postes/demandes refuse au jeton outil (403)",
         j("GET", "/v1/parametres/postes/demandes", token=tok)[0] == 403)
statut = sql("SELECT statut, traite_par_account_id FROM poste_demandes WHERE id = :i", i=D_PROFIL)
show("la demande reste en attente, sans validateur, apres toutes les tentatives des jetons", statut == [("en_attente", None)], statut)
show("aucun poste cree par un jeton", poste("ZZPO-PROFIL-RH") is None)
# Le jeton a ete cree par l'admin, a qui la demande est rattachee : un autre compte informatique la traite.
s, r = j("POST", f"/parametres/postes/demandes/{D_PROFIL}/refuser", {"commentaire": "Validation humaine"}, INFO3)
show("un humain du role informatique (autre que le createur du jeton) la traite (200)", s == 200 and r.get("statut") == "refusee",
     (s, r))

print("== Prevenir le demandeur ==")
s, r = j("GET", "/postes/demandes/miennes", token=RH)
mienne = next((d for d in r if d["id"] == D_RH), {}) if s == 200 else {}
show("rh : ses demandes seulement", s == 200 and all(d["id"] != D_JETON and d["id"] != D_INFO2 for d in r), r)
show("demande traitee a signaler, message minimal (libelle, decision, code)", mienne.get("a_signaler") is True
     and mienne.get("message") == 'Votre demande de poste "ZZPO Chauffeur poids lourd" a \u00e9t\u00e9 accept\u00e9e : poste ZZPO-CHAUFFEUR-PL disponible dans la fiche salari\u00e9.',
     mienne)
show("aucune donnee de salarie ni motif dans ce que voit le demandeur", "motif" not in mienne and "Fictif" not in json.dumps(r))
s, r = j("POST", "/postes/demandes/vues", {}, RH)
show("notification affichee : marquee vue", s == 200 and r.get("vues") == 1, (s, r))
s, r = j("GET", "/postes/demandes/miennes", token=RH)
show("plus rien a signaler ensuite", s == 200 and not any(d["a_signaler"] for d in r), r)
s, r = j("GET", "/postes/demandes/miennes", token=INFO2)
show("refus signale avec son commentaire", any(d["a_signaler"] and d["message"].endswith("Commentaire : Pas de niveau 2 pour l'instant")
                                             for d in r), r)
show("lecture : pas d'acces a ses demandes (403)", j("GET", "/postes/demandes/miennes", token=LECT)[0] == 403)
sql("UPDATE accounts SET email = NULL WHERE username = 'sec_po_rh'")
j("PUT", "/mail/config", {"actif": False, "hote": "127.0.0.1", "port": 25, "securite": "aucune", "utilisateur": "",
                          "expediteur": "kikan@exemple.test", "verifier_cert": True, "liste": "", "heure": 23, "renouv": False,
                          "renouv_jours": 30, "depart": False, "depart_jours": 14, "nonrestit": False, "nonrestit_sem": 2,
                          "rapport": False, "rapport_jour": 1, "rapport_pj": "aucune"}, ADM)
SMTP.shutdown()

print("== Purge automatique 12 mois apres traitement, ou apres creation si jamais traitee ==")
with planificateur_en_pause() as verrou_planif:
    sql("UPDATE poste_demandes SET traite_le = now() - interval '13 months' WHERE id = :i", i=D_JETON)
    sql("UPDATE poste_demandes SET traite_le = now() - interval '11 months' WHERE id = :i", i=D_INFO2)
    s, r = j("POST", "/postes/demandes", {"libelle": "ZZPO Demande ancienne"}, RH)
    sql("UPDATE poste_demandes SET cree_le = now() - interval '24 months' WHERE id = :i", i=r["id"])
    s, r2 = j("POST", "/postes/demandes", {"libelle": "ZZPO Demande recente"}, RH)
    sql("UPDATE poste_demandes SET cree_le = now() - interval '11 months' WHERE id = :i", i=r2["id"])
    verrou_planif.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})
    try:
        reminders.tick()
    finally:
        verrou_planif.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
    restantes = {x[0] for x in sql("SELECT id FROM poste_demandes WHERE id IN (:a, :b, :c, :d)", a=D_JETON, b=D_INFO2, c=r["id"],
                                    d=r2["id"])}
    show("le planificateur efface la demande traitee depuis 13 mois", D_JETON not in restantes, restantes)
    show("il efface la demande restee en attente plus de 12 mois apres sa creation", r["id"] not in restantes, restantes)
    show("il garde celle traitee depuis 11 mois et celle en attente depuis 11 mois", {D_INFO2, r2["id"]} <= restantes, restantes)
    show("/v1 : demande purgee -> 404", j("GET", f"/v1/referentiels/postes/demandes/{D_JETON}", token=DEMJ)[0] == 404)

print("== Import CSV (creation seulement, simulation d'abord) ==")
NL = chr(10)
CSV = NL.join([
    "code;libelle;alias",
    "ZZPO-CONDUCTEUR;ZZPO Libelle modifie par le fichier;",
    "ZZPO-CARISTE;ZZPO Cariste;",
    "ZZPO-IMP-A;ZZPO Import A;ZZPO Alias A, ZZPO Alias B",
    ";ZZPO Import sans code;",
    "zzpo chef equipe;ZZPO Chef d'equipe;",
    "ZZPO-IMP-B;zzpo import a;",
    "ZZPO-IMP-C;ZZPO Import C;ZZPO Operateur silo",
    "ZZPO-IMP-D;ZZPO Import D;x;y",
    "ZZPO-IMP-E;ZZPO Import E" + chr(1) + ";",
    "",
]) + NL
show("rh : import refuse (403)", j("POST", "/parametres/postes/import", {"contenu": CSV}, RH)[0] == 403)
show("jeton : import refuse (401)", j("POST", "/parametres/postes/import", {"contenu": CSV}, DEMJ)[0] == 401)
s, sim = j("POST", "/parametres/postes/import", {"contenu": CSV, "simulation": True}, ADM)
res = {x["ligne"]: x for x in sim.get("lignes", [])} if s == 200 else {}
show("simulation : 200, une ligne de rapport par ligne non vide", s == 200 and sorted(res) == [2, 3, 4, 5, 6, 7, 8, 9, 10], (s, str(sim)[:200]))
show("code existant (actif) : ignore, jamais modifie", res.get(2, {}).get("resultat") == "ignore")
show("code existant (poste desactive) : ignore, jamais reactive", res.get(3, {}).get("resultat") == "ignore")
show("nouveau poste : a creer", res.get(4, {}).get("resultat") == "a_creer", res.get(4))
show("code vide : propose depuis le libelle", res.get(5, {}).get("resultat") == "a_creer" and res.get(5, {}).get("code") == "ZZPO-IMPORT-SANS-CODE", res.get(5))
show("code invalide : refuse avec le motif", res.get(6, {}).get("resultat") == "refuse" and "Code invalide" in res.get(6, {}).get("message", ""), res.get(6))
show("libelle deja pris par une ligne precedente du fichier : refuse", res.get(7, {}).get("resultat") == "refuse", res.get(7))
show("alias deja porte par un poste actif : refuse", res.get(8, {}).get("resultat") == "refuse", res.get(8))
show("ligne a 4 colonnes : refusee", res.get(9, {}).get("resultat") == "refuse", res.get(9))
show("caractere de controle : refuse", res.get(10, {}).get("resultat") == "refuse", res.get(10))
show("resume de la simulation", sim.get("resume") == {"ignore": 2, "a_creer": 2, "refuse": 5}, sim.get("resume"))
show("la simulation n'ecrit rien", poste("ZZPO-IMP-A") is None and poste("ZZPO-IMPORT-SANS-CODE") is None)
s, r = j("POST", "/parametres/postes/import", {"contenu": CSV + "ZZPO-IMP-F;ZZPO Import F;" + NL, "simulation": False,
                                               "empreinte": sim.get("empreinte")}, ADM)
show("import reel d'un fichier change depuis la simulation : 409, rien n'est ecrit", s == 409 and poste("ZZPO-IMP-A") is None, (s, r))
s, r = j("POST", "/parametres/postes/import", {"contenu": CSV, "simulation": False}, ADM)
show("import reel sans empreinte de simulation : 409", s == 409, (s, r))
depuis = max_audit()
s, r = j("POST", "/parametres/postes/import", {"contenu": CSV, "simulation": False, "empreinte": sim.get("empreinte")}, ADM)
show("import reel : 200, 2 postes crees", s == 200 and r.get("resume") == {"ignore": 2, "cree": 2, "refuse": 5}, (s, r.get("resume") if isinstance(r, dict) else r))
show("postes crees actifs avec leurs alias", (poste("ZZPO-IMP-A") or {}).get("alias") == ["ZZPO Alias A", "ZZPO Alias B"]
     and (poste("ZZPO-IMPORT-SANS-CODE") or {}).get("actif") is True)
show("poste existant inchange (libelle du fichier non applique)", (poste("ZZPO-CONDUCTEUR") or {}).get("libelle") == "ZZPO Conducteur d'engins")
show("poste desactive reste desactive", (poste("ZZPO-CARISTE") or {}).get("actif") is False)
lignes = audits(depuis, "postes_import")
show("audit : compteurs seulement", len(lignes) == 1 and lignes[0][2] == "2 cree(s), 2 ignore(s), 5 refuse(s)", lignes)
s, r = j("POST", "/parametres/postes/import", {"contenu": CSV, "simulation": False, "empreinte": sim.get("empreinte")}, ADM)
show("import rejoue : tout est ignore ou refuse, rien de cree en double", s == 200 and r["resume"].get("cree", 0) == 0, r.get("resume"))
for nom, contenu in {"en-tete inattendue": "nom;libelle" + NL + "A;B" + NL, "fichier vide": "  ",
                     "1001 lignes": "code;libelle;alias" + NL + "".join(f"ZZPO-L{i};ZZPO L{i};" + NL for i in range(1001))}.items():
    s, r = j("POST", "/parametres/postes/import", {"contenu": contenu}, ADM)
    show(f"fichier refuse (422) : {nom}", s == 422, (s, str(r)[:120]))
s, r = j("POST", "/parametres/postes/import", {"contenu": "x" * 200_001}, ADM)
show("fichier trop gros : 422", s == 422, s)

print("== Import du fichier tel quel (octets en base64, decodes par le serveur : encodages d'Excel) ==")
OPERATEUR = "ZZPO Op" + E_AIGU + "rateur"
FICHIER = "code;libelle;alias" + chr(13) + NL + "ZZPO-OPERATEUR;" + OPERATEUR + ";" + chr(13) + NL


def b64(brut):
    return base64.b64encode(brut).decode("ascii")


for nom, brut, encodage in [("UTF-8 sans BOM", FICHIER.encode("utf-8"), "UTF-8"),
                            ("UTF-8 avec BOM", codecs.BOM_UTF8 + FICHIER.encode("utf-8"), "UTF-8"),
                            ("Windows-1252", FICHIER.encode("cp1252"), "Windows-1252")]:
    s, r = j("POST", "/parametres/postes/import", {"fichier": b64(brut)}, ADM)
    ligne = (r.get("lignes") or [{}])[0] if s == 200 else {}
    show(f"simulation {nom} : accents intacts, encodage annonce", s == 200 and ligne.get("libelle") == OPERATEUR
         and ligne.get("resultat") == "a_creer" and r.get("encodage") == encodage, (s, str(r)[:160]))
    show(f"simulation {nom} : mention seulement pour Windows-1252",
         bool(r.get("mention_encodage")) == (encodage == "Windows-1252"), r.get("mention_encodage"))
s, sim = j("POST", "/parametres/postes/import", {"fichier": b64(FICHIER.encode("cp1252"))}, ADM)
s, r = j("POST", "/parametres/postes/import", {"fichier": b64(FICHIER.encode("cp1252")), "simulation": False,
                                               "empreinte": sim.get("empreinte")}, ADM)
show("import reel Windows-1252 : poste cree avec ses accents", s == 200 and (poste("ZZPO-OPERATEUR") or {}).get("libelle") == OPERATEUR,
     (s, poste("ZZPO-OPERATEUR")))
for nom, corps in {"octet non defini en Windows-1252": {"fichier": b64(b"code;libelle;alias" + bytes([13, 10]) + b"ZZPO-X;Op" + bytes([0xE9]) + b"rateur " + bytes([0x81, 59, 13, 10]))},
                   "BOM UTF-8 suivi de Windows-1252": {"fichier": b64(codecs.BOM_UTF8 + FICHIER.encode("cp1252"))},
                   "base64 invalide": {"fichier": "pas du base64 !"},
                   "fichier et contenu ensemble": {"fichier": b64(FICHIER.encode("utf-8")), "contenu": FICHIER},
                   "ni fichier ni contenu": {"simulation": True}}.items():
    s, r = j("POST", "/parametres/postes/import", corps, ADM)
    show(f"fichier refuse (422), jamais de caractere remplace : {nom}", s == 422 and chr(0xFFFD) not in json.dumps(r), (s, str(r)[:120]))

print("== Jamais le texte brut d'une exception inattendue dans une reponse (CodeQL py/stack-trace-exposure) ==")
import logging  # noqa: E402

from app import postes as postes_mod, postes_demandes as demandes_mod  # noqa: E402
from app.routers import postes as postes_routeur  # noqa: E402

DETAIL_INTERNE = "ZZPO_DETAIL_INTERNE /app/secret.py ligne 42"


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lignes = []

    def emit(self, record):
        self.lignes.append(record.getMessage())


capture = Capture()
logging.getLogger("kikan.postes").addHandler(capture)
try:
    for exc, attendu in [(postes_mod.PosteInvalide("ZZPO motif invalide"), "ZZPO motif invalide"),
                         (postes_mod.PosteConflit("ZZPO motif conflit"), "ZZPO motif conflit"),
                         (demandes_mod.DemandeInterdite("ZZPO motif interdit"), "ZZPO motif interdit"),
                         (demandes_mod.TropDeDemandes(demandes_mod.TROP_DE_DEMANDES), demandes_mod.TROP_DE_DEMANDES)]:
        show(f"refus prevu ({type(exc).__name__}) : motif renvoye tel quel", postes_mod.motif_affichable(exc) == attendu
             and str(exc) == attendu, postes_mod.motif_affichable(exc))
    show("les refus prevus gardent leur famille d'exception",
         isinstance(demandes_mod.DemandeInterdite("x"), PermissionError) and not isinstance(demandes_mod.DemandeInterdite("x"), ValueError)
         and isinstance(demandes_mod.TropDeDemandes("x"), ValueError) and isinstance(postes_mod.PosteConflit("x"), ValueError))
    for exc in (ValueError(DETAIL_INTERNE), RuntimeError(DETAIL_INTERNE)):
        del capture.lignes[:]
        motif = postes_mod.motif_affichable(exc)
        show(f"exception inattendue ({type(exc).__name__}) : message neutre", motif == postes_mod.MOTIF_INATTENDU, motif)
        show(f"exception inattendue ({type(exc).__name__}) : type au journal, sans le texte de l'exception dans le message",
             any(type(exc).__name__ in ligne and DETAIL_INTERNE not in ligne for ligne in capture.lignes), capture.lignes)

    MOTIF_INTERDIT = ("Vous ne pouvez pas traiter votre propre demande (y compris celle d'un jeton que vous avez "
                      "cr\u00e9\u00e9 ou d\u00e9l\u00e9gu\u00e9) : un autre compte informatique doit le faire")
    MOTIF_CONFLIT = "Demande d\u00e9j\u00e0 trait\u00e9e"
    MOTIF_INVALIDE = "Libell\u00e9 : obligatoire"
    codes = [(postes_routeur._erreur(exc).status_code, postes_routeur._erreur(exc).detail) for exc in (
        demandes_mod.DemandeInterdite(MOTIF_INTERDIT), demandes_mod.TropDeDemandes(demandes_mod.TROP_DE_DEMANDES),
        postes_mod.PosteConflit(MOTIF_CONFLIT), postes_mod.PosteInvalide(MOTIF_INVALIDE), ValueError(DETAIL_INTERNE))]
    show("routeur : codes HTTP inchanges (403, 429, 409, 422, 422) et motifs reels relayes tels quels",
         codes == [(403, MOTIF_INTERDIT), (429, demandes_mod.TROP_DE_DEMANDES), (409, MOTIF_CONFLIT),
                   (422, MOTIF_INVALIDE), (422, postes_mod.MOTIF_INATTENDU)], codes)
    hors_liste = postes_routeur._erreur(postes_mod.PosteInvalide("ZZPO motif hors liste"))
    show("routeur : un motif absent de la liste du relais devient le message neutre, meme statut",
         (hors_liste.status_code, hors_liste.detail) == (422, postes_mod.MOTIF_INATTENDU),
         (hors_liste.status_code, hors_liste.detail))

    creer_reel = postes_mod.creer

    def creer_qui_echoue(session, libelle, code=None, alias=None):
        if libelle == "ZZPO Panne":
            raise ValueError(DETAIL_INTERNE)
        return creer_reel(session, libelle, code, alias)

    postes_mod.creer = creer_qui_echoue
    try:
        with Session(engine) as session:
            rapport = postes_mod.importer(session, NL.join(["code;libelle;alias", "ZZPO-PANNE;ZZPO Panne;",
                                                            "zzpo invalide;ZZPO Invalide;", "ZZPO-SAIN;ZZPO Sain;"]) + NL, True)
            session.rollback()
    finally:
        postes_mod.creer = creer_reel
    par_ligne = {x["ligne"]: x for x in rapport["lignes"]}
    show("import : ligne en erreur inattendue refusee avec un message neutre",
         par_ligne[2]["resultat"] == "refuse" and par_ligne[2]["message"] == postes_mod.MOTIF_INATTENDU, par_ligne[2])
    show("import : refus prevu toujours explique", par_ligne[3]["resultat"] == "refuse" and "Code invalide" in par_ligne[3]["message"],
         par_ligne[3])
    show("import : les autres lignes continuent", par_ligne[4]["resultat"] == "a_creer", par_ligne[4])
    show("import : le texte de l'exception n'apparait nulle part dans le rapport", DETAIL_INTERNE not in json.dumps(rapport))
    show("import : la simulation n'a rien ecrit", poste("ZZPO-SAIN") is None)
finally:
    logging.getLogger("kikan.postes").removeHandler(capture)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
