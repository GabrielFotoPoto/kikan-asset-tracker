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

"""Ordre des verrous : le clic d'une confirmation de depart (cloture) prend le compte AVANT la ligne Confirmation.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/verrous_departs_check.py

Cas : le compte de connexion d'un salarie est celui qui a delegue la confirmation de cloture de son propre depart (un compte RH
lie a sa fiche). Le clic desactive ce compte, dont le crochet de session annule les confirmations en attente du compte. Une
transaction du test tient le verrou du compte, puis demande celui de la confirmation : l'ordre de l'ecran (compte, puis
confirmations). Avec l'ancien ordre du clic (confirmation, puis compte), les deux transactions s'attendent : PostgreSQL en annule
une (40P01, donc une erreur 500 pour le clic ou une erreur pour le test). Avec l'ordre unique, le clic attend le compte sans
rien tenir : aucun interblocage, le compte desactive et la confirmation annulee de facon coherente.
Cree une entite ZZVD, un compte sec_vd_rh, un jeton ZZVD et un salarie ZZVD (nettoyage : tests/cleanup_test_data.sql).
Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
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
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import Account, Confirmation, ExternalLink, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzvd"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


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


def en_arriere_plan(fonction):
    resultat = {}

    def go():
        resultat["r"] = fonction()

    fil = threading.Thread(target=go)
    fil.start()
    return fil, resultat


def attendre_blocage(pid_bloquant, delai=20):
    """Vrai des qu'une requete de la base attend un verrou."""
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            if s.exec(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                           "AND datname = current_database() "
                           "AND :pid_bloquant = ANY(pg_blocking_pids(pid))"),
                           params={"pid_bloquant": pid_bloquant}).one()[0] >= 1:
                return True
            s.rollback()
            time.sleep(0.1)
    return False


def interblocages():
    with Session(engine) as s:
        return s.exec(text("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")).one()[0]


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entite, compte RH, jeton, salarie en depart sans materiel ==")
s, e = call("POST", "/entites", {"code": "ZZVD", "nom": "Filiale fictive ZZVD"}, bearer=ADM)
ENT = e["id"] if s == 201 else next(x["id"] for x in call("GET", "/entites", bearer=ADM)[1] if x["code"] == "ZZVD")
call("POST", "/auth/accounts", {"username": "sec_vd_rh", "password": PW, "role": "rh", "entites": [ENT]}, bearer=ADM)
RH = login("sec_vd_rh", PW)
TOUS = ["users_lecture", "assets_lecture", "assets_ecriture", "arrivees_ecriture", "users_correction", "depart_ecriture"]
s, r = call("POST", "/integrations/tokens", {"nom": "ZZVD Outil", "source": SRC, "droits": TOUS, "portee_globale": True,
                                              "jours": 1}, bearer=ADM)
OUTIL = r.get("jeton") if s == 201 else None
s, r = call("POST", "/integrations/tokens", {"nom": "ZZVD Assistant RH", "source": SRC, "droits": TOUS, "portee_globale": True,
                                              "jours": 1, "usage": "assistant", "roles_delegants": ["rh"]}, bearer=ADM)
ASSIST, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=RH)
DEL = r["delegation"] if s == 201 else None
show("compte RH, jeton outil, assistant et delegation", all([RH, OUTIL, ASSIST, DEL]), (RH is not None, OUTIL is not None))

ARRIVEE = (jour_local() - timedelta(days=60)).isoformat()
SORTIE = (jour_local() + timedelta(days=10)).isoformat()
s, r = call("POST", "/v1/arrivees", {"id_externe": "zzvd-1", "nom": "FICTIF", "prenom": "ZZVD un", "date_arrivee": ARRIVEE,
                                       "entite_code": "ZZVD"}, bearer=OUTIL)
SAL = r.get("id") if s == 200 else None
s, r = call("POST", "/v1/users/zzvd-1/depart", {"date_sortie": SORTIE}, bearer=OUTIL)
show("salarie fictif en depart, sans materiel", SAL is not None and s == 200, (s, r))
with Session(engine) as ses:
    rh_id = ses.exec(select(Account).where(Account.username == "sec_vd_rh")).one().id
    ses.add(ExternalLink(systeme=f"{SRC}#{rh_id}", objet="user", externe_id="zzvd-1", kikan_id=SAL))
    compte = ses.get(Account, rh_id)
    compte.user_id = SAL   # le compte RH est le compte de connexion du salarie : le clic desactive son propre delegant
    ses.add(compte)
    ses.commit()
s, R = call("POST", "/v1/users/zzvd-1/depart/cloture?dry_run=true", bearer=ASSIST, delegation=DEL)
CONF = R.get("confirmation") if s == 200 else None
show("confirmation de cloture proposee par l'assistant", CONF is not None, (s, R))

print("== Clic de la cloture contre une transaction a l'ordre de l'ecran (compte, puis confirmation) ==")
avant = interblocages()
erreur_test = None
with Session(engine) as ecran:
    ecran.execute(text("SELECT id FROM accounts WHERE id = :i FOR UPDATE"), {"i": rh_id})   # l'ecran verrouille le compte
    pid_ecran = ecran.execute(text("SELECT pg_backend_pid()")).scalar()
    fil, res = en_arriere_plan(lambda: call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]},
                                            cookie=RH))
    bloquee = attendre_blocage(pid_ecran)
    try:   # puis ses confirmations en attente (crochet de session)
        ecran.execute(text("SELECT id FROM confirmations WHERE id = :i FOR UPDATE"), {"i": CONF["id"]})
        ecran.commit()
    except DBAPIError as exc:
        erreur_test = getattr(getattr(exc, "orig", None), "pgcode", None) or "erreur"
        ecran.rollback()
fil.join(60)
statut, corps = res.get("r", (0, None))
time.sleep(1.5)   # pg_stat_database est mis a jour avec un leger retard
show("le clic attend le compte pris par l'ecran", bloquee, bloquee)
show("l'ecran obtient la confirmation sans interblocage (pas de 40P01)", erreur_test is None, erreur_test)
show("le clic ne repond pas 500", statut != 500 and statut != 0, (statut, corps))
show("aucun interblocage compte par PostgreSQL", interblocages() == avant, (avant, interblocages()))
with Session(engine) as ses:
    compte = ses.get(Account, rh_id)
    conf = ses.get(Confirmation, CONF["id"])
    sal = ses.get(User, SAL)
show("etat final coherent : le salarie est sorti et son compte desactive, ou rien n'a ete ecrit",
     (getattr(sal.statut, "value", sal.statut) == "sorti" and not compte.actif)
     or (getattr(sal.statut, "value", sal.statut) == "en_depart" and compte.actif),
     (getattr(sal.statut, "value", sal.statut), compte.actif, conf.statut if conf else None))

with Session(engine) as ses:   # le compte n'est plus lie a la fiche : nettoyage
    compte = ses.get(Account, rh_id)
    compte.user_id = None
    ses.add(compte)
    ses.commit()

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
