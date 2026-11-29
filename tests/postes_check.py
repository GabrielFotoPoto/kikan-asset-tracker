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
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.db import engine  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
E_AIGU = chr(0xE9)
fails = 0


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
show("aucun nombre de salaries ni identifiant interne expose", bool(els) and all(set(e) == {"code", "libelle", "alias"} for e in els.values()))
j("PUT", f"/parametres/postes/{cariste['id']}", {"libelle": "ZZPO Cariste", "alias": [], "actif": False}, ADM)
s, r = j("GET", "/v1/referentiels/postes", token=REF)
show("poste desactive absent du referentiel", s == 200 and "ZZPO-CARISTE" not in [e["code"] for e in r["elements"]], r)
SANS = jeton("ZZPO jeton sans droit", ["users_lecture"])
show("sans referentiels_lecture : 403", call("GET", "/v1/referentiels/postes", token=SANS)[0] == 403)

print("== Fiche salarie (interface) : liste fermee ==")
s, liste = j("GET", "/postes", token=RH)
show("rh : liste des postes pour la fiche (code, libelle, alias, actif ; sans nombre de salaries)", s == 200 and liste
     and all(set(x) == {"code", "libelle", "alias", "actif"} for x in liste), (s, liste[:1] if isinstance(liste, list) else liste))
show("lecture : liste des postes lisible (200)", j("GET", "/postes", token=LECT)[0] == 200)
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
s, r = j("GET", f"/users/{u4['id']}", token=LECT)
show("lecture : poste visible sur la fiche", s == 200 and r.get("code_poste") == "ZZPO-CONDUCTEUR", (s, r))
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

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
