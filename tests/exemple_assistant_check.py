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

"""Exemple de connecteur pour assistant (scripts/exemple_assistant.py), execute contre l'API de test.

Usage (run_all.sh copie d'abord le script dans le conteneur) :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/exemple_assistant_check.py

Cree l'entite ZZEXA, le compte sec_ex_rh, des jetons ZZEX* (source zzex) et des salaries ZZEX (nettoyage :
tests/cleanup_test_data.sql). Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import Confirmation, ExternalLink, utcnow  # noqa: E402

SCRIPT = os.environ.get("KIKAN_EXEMPLE_SCRIPT", "/tmp/kikan-exemple-assistant.py")
B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
fails = 0
SORTIES = []   # tout ce que le script a affiche : aucun secret ne doit s'y trouver


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail else ""))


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
    return status, json.loads(body) if body else None


def environnement(jeton, delegation, url=B):
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"}
    for nom, valeur in (("KIKAN_API_URL", url), ("KIKAN_API_TOKEN", jeton), ("KIKAN_DELEGATION", delegation)):
        if valeur is not None:
            env[nom] = valeur
    return env


def lancer(args, env, pendant=None):
    """Execute le script ; `pendant(identifiant)` joue le clic de la personne des que la carte est annoncee."""
    p = subprocess.Popen([sys.executable, "-u", SCRIPT, *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8")
    garde = threading.Timer(90, p.kill)
    garde.start()
    lignes = []
    try:
        for ligne in p.stdout:
            lignes.append(ligne)
            carte = re.search(r"Carte ([0-9a-f]{16,32}) ", ligne)
            if carte and pendant:
                pendant(carte.group(1))
        p.wait()
    finally:
        garde.cancel()
    sortie = "".join(lignes)
    SORTIES.append(sortie)
    return p.returncode, sortie


def proposer(ext, *extra):
    return ["proposer", "--id-externe", ext, "--nom", "EXEMPLE", "--prenom", "ZZEX " + ext, "--matricule", ext.upper(), "--entite", "ZZEXA", *extra]


def lies(ext):
    with Session(engine) as s:
        return s.exec(select(ExternalLink).where(ExternalLink.systeme.like("zzex%"), ExternalLink.objet == "user",
                                                 ExternalLink.externe_id == ext)).all()


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = b["access_token"]
s, e = call("POST", "/entites", {"code": "ZZEXA", "nom": "Filiale fictive A"}, bearer=ADM)
ENT = e["id"] if s == 201 else next(x["id"] for x in call("GET", "/entites", bearer=ADM)[1] if x["code"] == "ZZEXA")
call("POST", "/auth/accounts", {"username": "sec_ex_rh", "password": PW, "role": "rh", "entites": [ENT]}, bearer=ADM)
RH = call("POST", "/auth/login", {"username": "sec_ex_rh", "password": PW})[1]["access_token"]


def assistant(nom, droits):
    s, r = call("POST", "/integrations/tokens",
                {"nom": nom, "source": "zzex", "droits": droits, "portee_globale": True, "jours": 1, "usage": "assistant",
                 "roles_delegants": ["rh"]}, bearer=ADM)
    jeton, ident = r["jeton"], r["id"]
    s, d = call("POST", "/delegations", {"token_id": ident}, cookie=RH)
    return jeton, d["delegation"]


JETON, DELEG = assistant("ZZEX Assistant", ["users_lecture", "users_ecriture", "referentiels_lecture"])
LECTEUR, DELEG_L = assistant("ZZEX Lecteur", ["users_lecture", "referentiels_lecture"])
ENV = environnement(JETON, DELEG)


def cliquer(action):
    def clic(carte):
        corps = {}
        if action == "valider":
            corps = {"empreinte": call("GET", f"/confirmations/{carte}", cookie=RH)[1]["empreinte"]}
        s, r = call("POST", f"/confirmations/{carte}/{action}", corps, cookie=RH)
        show(f"clic {action} de la personne : accepte", s == 200, (s, r))
    return clic


def expirer(carte):
    with Session(engine) as s:
        conf = s.get(Confirmation, carte)
        conf.expire_le = utcnow() - timedelta(seconds=1)
        s.add(conf)
        s.commit()


print("== Lecture ==")
code, out = lancer(["lire"], ENV)
show("lire : code 0, droits et nombre de fiches annonces", code == 0 and "users_ecriture" in out and "fiche(s)" in out, (code, out))

print("== Proposition, carte, clic ==")
code, out = lancer(proposer("zzex-001"), ENV, cliquer("valider"))
show("carte validee : code 0, statut et reference affiches", code == 0 and "validee" in out and "reference" in out, (code, out))
show("la fiche existe apres le clic, et une seule", len(lies("zzex-001")) == 1, len(lies("zzex-001")))
code, out = lancer(proposer("zzex-001"), ENV)
show("meme proposition rejouee : inchange, aucune carte, code 0", code == 0 and "inchange" in out and "Carte " not in out,
     (code, out))
code, out = lancer(proposer("zzex-002"), ENV, cliquer("refuser"))
show("carte refusee : code 3, rien d'ecrit", code == 3 and "refusee" in out and not lies("zzex-002"), (code, out))
code, out = lancer(proposer("zzex-003"), ENV, expirer)
show("carte expiree : code 3, rien d'ecrit", code == 3 and "expiree" in out and not lies("zzex-003"), (code, out))
code, out = lancer(proposer("zzex-004", "--sans-attendre"), ENV)
carte = re.search(r"Carte ([0-9a-f]{16,32}) ", out)
show("--sans-attendre : code 0, carte annoncee", code == 0 and bool(carte), (code, out))
call("POST", f"/confirmations/{carte.group(1)}/refuser", {}, cookie=RH)
code, out = lancer(["suivre", carte.group(1)], ENV)
show("suivre : relit le statut final de la carte", code == 3 and "refusee" in out, (code, out))
code, out = lancer(["suivre", "0" * 32], ENV)
show("suivre une carte inconnue : 404, code 1", code == 1 and "404" in out, (code, out))

code, out = lancer(["proposer", "--id-externe", "zzex-005", "--nom", "EXEMPLE", "--prenom", "ZZEX zzex-001", "--entite", "ZZEXA"], ENV)
show("homonyme : conflit annonce, code 1, aucune carte", code == 1 and "conflit" in out and "Carte " not in out, (code, out))

print("== Droits et erreurs ==")
code, out = lancer(proposer("zzex-010"), environnement(LECTEUR, DELEG_L))
show("jeton sans le droit d'ecrire : 403, code 1, rien d'ecrit", code == 1 and "403" in out and not lies("zzex-010"),
     (code, out))
code, out = lancer(["lire"], environnement(JETON, "kdg_" + "0" * 40))
show("delegation invalide : 401, code 1, invite a redemander un code", code == 1 and "401" in out and "code de delegation" in out,
     (code, out))
for variable, env in (("KIKAN_API_URL", environnement(JETON, DELEG, None)), ("KIKAN_API_TOKEN", environnement(None, DELEG)),
                      ("KIKAN_DELEGATION", environnement(JETON, None))):
    code, out = lancer(["lire"], env)
    show(f"{variable} absent : code 1, variable nommee", code == 1 and variable in out, (code, out))
code, out = lancer(["lire"], environnement(JETON + "\nX: 1", DELEG))
show("jeton mal forme : code 1 sans le recopier", code == 1 and "KIKAN_API_TOKEN" in out and JETON not in out, (code, out))
code, out = lancer(["lire"], environnement(JETON, DELEG, "http://kikan.exemple.test/api"))
show("http vers une autre machine : refuse avant tout envoi", code == 1 and "https" in out, (code, out))


class Faux(BaseHTTPRequestHandler):
    """Repond dans l'ordre aux reponses preparees, et compte les appels recus."""
    reponses, recus = [], []

    def do_GET(self):
        type(self).recus.append(self.path)
        status, entetes, corps = type(self).reponses.pop(0) if type(self).reponses else (500, {}, {})
        self.send_response(status)
        for k, v in entetes.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(json.dumps(corps).encode())

    def log_message(self, *args):
        pass


serveur = ThreadingHTTPServer(("127.0.0.1", 0), Faux)
threading.Thread(target=serveur.serve_forever, daemon=True).start()
FAUX = environnement(JETON, DELEG, f"http://127.0.0.1:{serveur.server_port}")


def rejouer(reponses):
    Faux.reponses, Faux.recus = list(reponses), []
    return lancer(["suivre", "a" * 32], FAUX)


VALIDEE = (200, {}, {"id": "a" * 32, "statut": "validee", "reference": "1", "motif": None})
code, out = rejouer([(429, {"Retry-After": "1"}, {"detail": "Trop de requetes"}), VALIDEE])
show("429 avec Retry-After : attend puis reessaie", code == 0 and len(Faux.recus) == 2, (code, len(Faux.recus), out))
code, out = rejouer([(503, {"Retry-After": "1"}, {"detail": "Surcharge"}), VALIDEE])
show("503 avec Retry-After : attend puis reessaie", code == 0 and len(Faux.recus) == 2, (code, len(Faux.recus), out))
code, out = rejouer([(429, {"Retry-After": "1"}, {"detail": "Trop de requetes"})] * 5)
show("429 repete : abandon apres trois essais", code == 1 and len(Faux.recus) == 3, (code, len(Faux.recus), out))
code, out = rejouer([(429, {}, {"detail": "Trop de demandes en attente"})])
show("429 sans Retry-After (cartes en attente) : pas de reessai", code == 1 and len(Faux.recus) == 1 and "20" in out,
     (code, len(Faux.recus), out))
code, out = rejouer([(302, {"Location": "/ailleurs"}, {}), VALIDEE])
show("redirection jamais suivie (le jeton ne part pas ailleurs)", code == 1 and len(Faux.recus) == 1, (code, Faux.recus, out))
serveur.shutdown()

print("== Secrets ==")
tout = "".join(SORTIES)
show("aucun jeton ni code de delegation dans les sorties du script",
     not any(secret in tout for secret in (JETON, DELEG, LECTEUR, DELEG_L)), len(SORTIES))

print(f"\n{fails} echec(s)")
sys.exit(1 if fails else 0)
