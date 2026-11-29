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

"""Concurrence sur /v1 : le pool de connexions a la base ne s'interbloque pas, et le journal d'audit reste complet.

Avant le correctif, chaque ecriture empruntait une seconde connexion au pool principal pour l'audit alors qu'elle en tenait
deja une : 15 requetes simultanees (pool 5 + debordement 10) prenaient tout le pool et attendaient toutes la seconde, puis
echouaient en 500 apres 30 s ; et au-dela de 40 requetes, les fils d'execution de FastAPI attendaient tous une connexion
pendant que les requetes qui en tenaient une attendaient un fil. Cette suite lance des rafales de requetes simultanees (30
et 100) avec des jetons outil et verifie :
aucune erreur 5xx, une duree courte, un nombre de connexions borne par la configuration, et une ligne d'audit par requete
pour une ecriture reussie, une simulation (transaction annulee), un refus (403) et une erreur (422).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/pool_check.py

Cree des jetons ZZ pool* (source zzpool) et des salaries de prenom ZZPool (nettoyage : tests/cleanup_test_data.sql).
Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import psycopg2
from sqlalchemy.engine import make_url

sys.path.insert(0, "/app")
from app.config import settings  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
N = 30                    # requetes simultanees par rafale : deux fois la capacite du pool principal par defaut
N_MAX = 100               # au-dela des 40 fils d'execution de FastAPI
DUREE_MAX_SEC = 20        # avant le correctif : 60 s (deux attentes de 30 s du pool)
BUDGET_REFUS = 60         # refus journalises par minute et par couple (IP, appelant) : main._denied
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail != "" else ""), flush=True)


def call(method, path, payload=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def env_int(nom, defaut):
    try:
        return int(os.environ.get(nom, "") or defaut)
    except ValueError:
        return defaut


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = json.loads(b)["access_token"]

url = make_url(settings.database_url)
db = psycopg2.connect(host=url.host, port=url.port or 5432, dbname=url.database, user=url.username, password=url.password)
db.autocommit = True


def sql(requete, *params):
    with db.cursor() as cur:
        cur.execute(requete, params)
        return cur.fetchall()


def connexions():
    """Connexions ouvertes sur la base de Kikan, hors celle de cette suite."""
    return sql("SELECT count(*) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()", url.database)[0][0]


def dernier_audit():
    return sql("SELECT coalesce(max(id), 0) FROM audit_log")[0][0]


def audits(depuis, condition, *params):
    return sql(f"SELECT count(*) FROM audit_log WHERE id > %s AND {condition}", depuis, *params)[0][0]


def jeton(nom, droits):
    s, b = call("POST", "/integrations/tokens", {"nom": nom, "source": "zzpool", "droits": droits, "portee_globale": True,
                                                  "mode_strict": False, "jours": 2}, ADM)
    if s != 201:
        sys.exit(f"Creation du jeton {nom} impossible : {s}")
    return json.loads(b)["jeton"]


def rafale(requete, n=N):
    """n requetes lancees au meme instant. Retourne (codes, duree totale, pic de connexions a la base)."""
    pic, fin = [connexions()], threading.Event()

    def surveiller():
        while not fin.is_set():
            pic[0] = max(pic[0], connexions())
            time.sleep(0.02)

    codes, depart = [None] * n, threading.Barrier(n)

    def une(i):
        depart.wait()
        codes[i] = requete(i)

    veille = threading.Thread(target=surveiller)
    veille.start()
    fils = [threading.Thread(target=une, args=(i,)) for i in range(n)]
    t0 = time.monotonic()
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    duree = time.monotonic() - t0
    fin.set()
    veille.join()
    return codes, duree, pic[0]


CAPACITE = (env_int("KIKAN_DB_POOL_SIZE", 5) + env_int("KIKAN_DB_MAX_OVERFLOW", 10)
            + env_int("KIKAN_DB_ANNEXE_POOL_SIZE", 3))


def verifier_rafale(nom, codes, duree, pic, attendu):
    repartition = {c: codes.count(c) for c in sorted(set(codes), key=str)}
    show(f"{nom} : {len(codes)} requetes simultanees, toutes {attendu}", codes.count(attendu) == len(codes), repartition)
    show(f"{nom} : aucune erreur 5xx (pool interbloque = 500 apres 30 s)", not any(c is None or c >= 500 for c in codes),
         repartition)
    show(f"{nom} : rafale servie en moins de {DUREE_MAX_SEC} s", duree < DUREE_MAX_SEC, f"{duree:.1f} s")
    # +2 : une connexion de debordement rendue se ferme pendant qu'une autre s'ouvre (vue un instant dans pg_stat_activity)
    show(f"{nom} : connexions a la base bornees par la configuration ({CAPACITE})", pic <= CAPACITE + 2, f"pic {pic}")
    print(f"     mesure : {duree:.2f} s, pic de {pic} connexions", flush=True)


print("== Preparation ==")
ECRITURE = jeton("ZZ pool ecriture", ["users_lecture", "users_ecriture"])
SIMULATION = jeton("ZZ pool simulation", ["users_lecture", "users_ecriture"])
LECTURE_SEULE = jeton("ZZ pool lecture seule", ["users_lecture"])
ERREUR = jeton("ZZ pool erreur", ["users_lecture", "users_ecriture"])
MASSE = jeton("ZZ pool masse", ["users_lecture", "users_ecriture"])
LECTURE_MASSE = jeton("ZZ pool lecture masse", ["users_lecture"])
print(f"     connexions au repos : {connexions()}, capacite configuree : {CAPACITE}", flush=True)
show("jetons outil de test crees", True)


def salarie(prefixe, i):
    return {"nom": f"Test{i}", "prenom": "ZZPool", "email": f"{prefixe}{i}@example.invalid"}


print("== Ecritures simultanees : succes ==")
avant = dernier_audit()
codes, duree, pic = rafale(lambda i: call("PUT", f"/v1/users/zzpool-ok-{i}", salarie("zzpool-ok-", i), ECRITURE)[0])
verifier_rafale("ecriture", codes, duree, pic, 200)
n = audits(avant, "actor = 'api' AND action LIKE 'PUT /v1/users/%%' AND status = 200")
show("ecriture : une ligne d'audit de la requete par ecriture", n == N, n)
n = audits(avant, "actor = 'api:ZZ pool ecriture' AND action = 'api_users_import'")
show("ecriture : une ligne d'audit du traitement par ecriture", n == N, n)
crees = sql("SELECT count(*) FROM users WHERE prenom = 'ZZPool' AND email LIKE 'zzpool-ok-%%'")[0][0]
show("ecriture : chaque salarie est bien enregistre", crees == N, crees)

print("== Simulations simultanees : transaction annulee, audit conserve ==")
avant = dernier_audit()
codes, duree, pic = rafale(lambda i: call("POST", "/v1/users/_batch?dry_run=true",
                                          {"items": [{"id_externe": f"zzpool-sim-{i}", **salarie("zzpool-sim-", i)}]},
                                          SIMULATION)[0])
verifier_rafale("simulation", codes, duree, pic, 200)
n = audits(avant, "actor = 'api:ZZ pool simulation' AND action = 'api_users_simulation'")
show("simulation : une ligne d'audit par simulation malgre l'annulation", n == N, n)
simules = sql("SELECT count(*) FROM users WHERE email LIKE 'zzpool-sim-%%'")[0][0]
show("simulation : rien n'est ecrit", simules == 0, simules)

print("== Refus simultanes (403) : journalises ==")
# Les refus sont journalises dans la limite de BUDGET_REFUS par minute et par (IP, appelant) ; tous les jetons sont "api"
# pour le journal de la requete. Attendre, si besoin, que les refus des suites precedentes sortent de la fenetre.
for _ in range(70):
    recents = audits(0, "actor = 'api' AND status IN (401, 403) AND ts > %s", datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=61))
    if BUDGET_REFUS - recents >= N:
        break
    time.sleep(1)
avant = dernier_audit()
codes, duree, pic = rafale(lambda i: call("PUT", f"/v1/users/zzpool-refus-{i}", salarie("zzpool-refus-", i), LECTURE_SEULE)[0])
verifier_rafale("refus", codes, duree, pic, 403)
n = audits(avant, "actor = 'api' AND action LIKE 'PUT /v1/users/%%' AND status = 403")
show("refus : une ligne d'audit par ecriture refusee", n == N, n)

print("== Erreurs simultanees (422) : journalisees ==")
avant = dernier_audit()
codes, duree, pic = rafale(lambda i: call("PUT", f"/v1/users/zzpool-err-{i}", {"nom": "Test", "champ_inconnu": "x"},
                                          ERREUR)[0])
verifier_rafale("erreur", codes, duree, pic, 422)
n = audits(avant, "actor = 'api' AND action LIKE 'PUT /v1/users/%%' AND status = 422")
show("erreur : une ligne d'audit par ecriture en erreur", n == N, n)

print(f"== {N_MAX} ecritures simultanees (plus que de fils d'execution) ==")
# Avant le correctif, meme avec le journal d'audit hors du pool principal : les 40 fils attendaient une connexion pendant que
# les requetes qui en tenaient une attendaient un fil (503 ou 500 apres 30 s).
avant = dernier_audit()
codes, duree, pic = rafale(lambda i: call("PUT", f"/v1/users/zzpool-masse-{i}", salarie("zzpool-masse-", i), MASSE)[0], N_MAX)
verifier_rafale("masse", codes, duree, pic, 200)
n = audits(avant, "actor = 'api:ZZ pool masse' AND action = 'api_users_import'")
show("masse : une ligne d'audit du traitement par ecriture", n == N_MAX, n)
n = audits(avant, "actor = 'api' AND action LIKE 'PUT /v1/users/%%' AND status = 200")
show("masse : une ligne d'audit de la requete par ecriture", n == N_MAX, n)

print(f"== {N_MAX} lectures simultanees ==")
codes, duree, pic = rafale(lambda i: call("GET", "/v1/users?limit=20", token=LECTURE_MASSE)[0], N_MAX)
verifier_rafale("lecture", codes, duree, pic, 200)

print("== Apres les rafales ==")
time.sleep(1)
s, b = call("GET", "/v1/users?limit=1", token=ECRITURE)
show("l'API repond normalement apres les rafales", s == 200, s)
show("les connexions sont rendues (pas de fuite)", connexions() <= CAPACITE, connexions())

db.close()
print(f"\n{'ECHECS : ' + str(fails) if fails else 'Tout est vert'}")
sys.exit(1 if fails else 0)
