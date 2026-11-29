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

"""Mode strict des jetons d'API (lot 0b-1) : une valeur hors referentiel est refusee, la liste ne change pas.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/mode_strict_check.py

Compare un jeton strict (defaut a la creation) et un jeton souple (ancien comportement, conserve). Cree des salaries, du materiel,
des valeurs de listes et des jetons ZZMS (nettoyage : tests/cleanup_test_data.sql). Donnees fictives seulement. Code de sortie 1
si un test echoue. Ce fichier reste en ASCII (independant du lanceur).
"""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
SRC = "zzms"
MSG_SERVICE, MSG_TYPE = "Valeur hors referentiel : service", "Valeur hors referentiel : type"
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
    s, b = call(method, path, payload, token or ADM)
    try:
        return s, json.loads(b) if b else None
    except ValueError:
        return s, b


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = json.loads(b)["access_token"] if s == 200 else None
if not ADM:
    sys.exit("Connexion admin impossible")

DROITS = ["assets_lecture", "assets_ecriture", "users_lecture", "users_ecriture", "referentiels_lecture"]


def jeton(nom, droits=DROITS, **kw):
    s, r = j("POST", "/integrations/tokens", {"nom": nom, "source": SRC, "droits": droits, "portee_globale": True, "jours": 1, **kw})
    return (r["jeton"], r) if s == 201 else (None, r)


def valeur(kind, nom, actif=True):
    s, r = j("POST", "/parametres/" + kind, {"nom": nom, "actif": actif})
    if s == 409:
        r = next(x for x in j("GET", "/parametres/" + kind)[1] if x["nom"] == nom)
    return r["id"]


def liste(kind):
    """Noms de TOUTES les valeurs de la liste (actives ou non), vus par l'interface d'administration."""
    return sorted(x["nom"] for x in j("GET", "/parametres/" + kind)[1])


def referentiel(type_, token):
    s, r = j("GET", "/v1/referentiels/" + type_, token=token)
    return r["version"] if s == 200 else None


def salarie(token, ext, service=None, nom=None, dry_run=False):
    corps = {"nom": nom or "ZZMS Nom " + ext, "prenom": "ZZMS", "email": f"{ext}@exemple.test"}
    if service is not None:
        corps["service"] = service
    return j("PUT", f"/v1/users/{ext}" + ("?dry_run=true" if dry_run else ""), corps, token)


def materiel(token, ext, type_):
    return j("PUT", f"/v1/assets/{ext}", {"type": type_, "marque": "ZZMS marque", "numero_serie": "ZZMS-" + ext}, token)


print("== Preparation (donnees fictives ZZMS) ==")
valeur("services", "ZZMS Compta")
valeur("services", "ZZMS Ancien", actif=False)
valeur("types", "ZZMS portable")
valeur("types", "ZZMS Ancien type", actif=False)
STRICT, vue = jeton("ZZMS jeton strict par defaut")
SOUPLE, vue_souple = jeton("ZZMS jeton souple", mode_strict=False)
SANS, _ = jeton("ZZMS jeton sans ecriture", ["users_lecture", "referentiels_lecture"])
show("jetons de test crees", all((STRICT, SOUPLE, SANS)))

print("== Mode du jeton a la creation ==")
show("sans precision, un jeton neuf est strict", vue.get("mode_strict") is True, vue)
show("mode_strict = false donne un jeton souple", vue_souple.get("mode_strict") is False, vue_souple)
rows = j("GET", "/integrations/tokens")[1]
modes = {x["nom"]: x["mode_strict"] for x in rows if x["nom"].startswith("ZZMS")}
show("la liste des jetons affiche le mode", modes.get("ZZMS jeton strict par defaut") is True and modes.get("ZZMS jeton souple") is False, modes)
s, r = j("POST", "/integrations/tokens", {"nom": "ZZMS mode invalide", "source": SRC, "droits": ["assets_lecture"],
                                          "portee_globale": True, "jours": 1, "mode_strict": "abc"})
show("mode_strict invalide : 422, aucun jeton cree", s == 422 and not [x for x in j("GET", "/integrations/tokens")[1] if x["nom"] == "ZZMS mode invalide"], s)
from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Asset, AuditLog, ExternalLink, User  # noqa: E402
with Session(engine) as session:
    colonne = session.execute(text("SELECT column_default, is_nullable FROM information_schema.columns "
                                   "WHERE table_name = 'api_tokens' AND column_name = 'mode_strict'")).first()
show("colonne api_tokens.mode_strict : NOT NULL, faux par defaut (jetons existants souples)",
     colonne is not None and colonne[1] == "NO" and "false" in str(colonne[0]).lower(), colonne)

print("== Strict : salarie ==")
base = (liste("services"), referentiel("services", STRICT))
s, r = salarie(STRICT, "ms-u1", "ZZMS Inconnu")
show("service inconnu : refuse avec le motif attendu", s == 200 and r.get("resultat") == "refuse" and r.get("message") == MSG_SERVICE and r.get("id") is None, (s, r))
show("la liste des services est inchangee (valeurs et version)", (liste("services"), referentiel("services", STRICT)) == base)
with Session(engine) as session:
    show("aucune fiche creee ni liee", session.exec(select(User).where(User.nom == "ZZMS Nom ms-u1")).first() is None)
s, r = salarie(STRICT, "ms-u2", "zzms compta")
with Session(engine) as session:
    u = session.exec(select(User).where(User.nom == "ZZMS Nom ms-u2")).first()
show("service connu, casse differente : cree avec la graphie du referentiel", s == 200 and r.get("resultat") == "cree" and u is not None and u.service == "ZZMS Compta", (r, u and u.service))
s, r = salarie(STRICT, "ms-u3", "ZZMS Ancien")
show("service desactive : refuse (le referentiel ne liste que les actifs)", r.get("resultat") == "refuse" and r.get("message") == MSG_SERVICE, r)
s, r = salarie(STRICT, "ms-u4")
show("sans service : accepte", r.get("resultat") == "cree", r)
s, r = salarie(STRICT, "ms-u5", "   ")
show("service blanc : traite comme absent, accepte", r.get("resultat") == "cree", r)
s, r = salarie(STRICT, "ms-u6", "ZZMS Inconnu", dry_run=True)
show("simulation (dry_run) : meme refus", r.get("resultat") == "refuse" and r.get("message") == MSG_SERVICE, r)
s, r = salarie(STRICT, "ms-u4", "ZZMS Inconnu")
with Session(engine) as session:
    u = session.exec(select(User).where(User.nom == "ZZMS Nom ms-u4")).first()
show("fiche deja liee : un service inconnu est refuse et la fiche reste inchangee", r.get("resultat") == "refuse" and u is not None and u.service is None, (r, u and u.service))
s, r = j("POST", "/v1/users/_batch", {"items": [
    {"id_externe": "ms-b1", "nom": "ZZMS Nom ms-b1", "prenom": "ZZMS", "service": "ZZMS Compta"},
    {"id_externe": "ms-b2", "nom": "ZZMS Nom ms-b2", "prenom": "ZZMS", "service": "ZZMS Inconnu"},
    {"id_externe": "ms-b3", "nom": "ZZMS Nom ms-b3", "prenom": "ZZMS"}]}, STRICT)
show("lot : seul l'element hors referentiel est refuse", s == 200 and r["resume"] == {"cree": 2, "refuse": 1}
     and [x["resultat"] for x in r["resultats"]] == ["cree", "refuse", "cree"], r)

print("== Strict : materiel ==")
base_types = (liste("types"), referentiel("types-materiel", STRICT))
s, r = materiel(STRICT, "ms-a1", "ZZMS Imprimante")
show("type inconnu : refuse avec le motif attendu", r.get("resultat") == "refuse" and r.get("message") == MSG_TYPE, r)
show("la liste des types est inchangee (valeurs et version)", (liste("types"), referentiel("types-materiel", STRICT)) == base_types)
with Session(engine) as session:
    show("aucun materiel cree", session.exec(select(Asset).where(Asset.numero_serie == "ZZMS-ms-a1")).first() is None)
s, r = materiel(STRICT, "ms-a2", "zzms PORTABLE")
with Session(engine) as session:
    a = session.exec(select(Asset).where(Asset.numero_serie == "ZZMS-ms-a2")).first()
show("type connu, casse differente : cree avec la graphie du referentiel", r.get("resultat") == "cree" and a is not None and a.type == "ZZMS portable", (r, a and a.type))
s, r = materiel(STRICT, "ms-a3", "ZZMS Ancien type")
show("type desactive : refuse", r.get("resultat") == "refuse" and r.get("message") == MSG_TYPE, r)

print("== Strict : injection de valeur (longueur, caracteres de controle) ==")
avant = (liste("services"), liste("types"))
mauvais = {"caractere de controle (BEL)": "ZZMS Compta" + chr(7), "NUL": "ZZMS Compta" + chr(0), "retour a la ligne": "ZZMS" + chr(10) + "Compta",
           "tabulation": "ZZMS" + chr(9) + "Compta", "balise": "<script>alert(1)</script>",
           "SQL": "ZZMS Compta'; DROP TABLE services; --", "joker": "ZZMS%", "unicode bidi": "ZZMS Compta" + chr(0x202E)}
for nom, v in mauvais.items():
    s, r = salarie(STRICT, "ms-i1", v)
    show(f"service avec {nom} : refuse sans erreur serveur", s == 200 and r.get("resultat") == "refuse" and r.get("message") == MSG_SERVICE, (s, r))
    s, r = materiel(STRICT, "ms-i2", v)
    show(f"type avec {nom} : refuse sans erreur serveur", s == 200 and r.get("resultat") == "refuse" and r.get("message") == MSG_TYPE, (s, r))
s, r = salarie(STRICT, "ms-i3", "S" * 101)
show("service de 101 caracteres : 422 (schema), rien d'ecrit", s == 422, s)
s, r = salarie(STRICT, "ms-i3", "S" * 100)
show("service de 100 caracteres inconnu : refuse", r.get("resultat") == "refuse" and r.get("message") == MSG_SERVICE, r)
show("aucune liste n'a change apres toutes les injections", (liste("services"), liste("types")) == avant)

print("== Souple : comportement actuel conserve ==")
s, r = salarie(SOUPLE, "ms-s1", "ZZMS Nouveau service")
show("service inconnu : salarie cree", r.get("resultat") == "cree", r)
show("... et le service est ajoute a la liste, la version du referentiel change",
     "ZZMS Nouveau service" in liste("services") and referentiel("services", SOUPLE) != base[1])
s, r = materiel(SOUPLE, "ms-s2", "ZZMS Nouveau type")
show("type inconnu : materiel cree", r.get("resultat") == "cree", r)
show("... et le type est ajoute a la liste", "ZZMS Nouveau type" in liste("types"))
s, r = salarie(SOUPLE, "ms-s3", "ZZMS Ancien")
with Session(engine) as session:
    u = session.exec(select(User).where(User.nom == "ZZMS Nom ms-s3")).first()
show("service desactive : repris tel quel, sans reactivation", r.get("resultat") == "cree" and u is not None and u.service == "ZZMS Ancien"
     and "ZZMS Ancien" not in [e["code"] for e in j("GET", "/v1/referentiels/services", token=SOUPLE)[1]["elements"]], r)

print("== Droits et journal ==")
s, r = salarie(SANS, "ms-d1", "ZZMS Compta")
show("sans users_ecriture : 403, quel que soit le mode", s == 403, (s, r))
with Session(engine) as session:
    lignes = session.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(600)).all()
    liens = session.exec(select(ExternalLink).where(ExternalLink.systeme == SRC, ExternalLink.externe_id.like("ms-i%"))).all()
texte = " ".join(f"{a.actor} {a.action} {a.target} {a.detail}" for a in lignes)
show("le journal n'enregistre ni jeton ni valeur refusee", not any(t in texte for t in (STRICT, SOUPLE, SANS)) and "DROP TABLE" not in texte
     and "<script>" not in texte)
show("le journal trace les refus du lot (compteur refuse)", any(a.action == "api_users_import" and "refuse=1" in (a.detail or "") for a in lignes))
show("aucun lien externe cree par une valeur refusee", not liens, [x.externe_id for x in liens])

print()
print("ECHECS:", fails)
sys.exit(1 if fails else 0)
