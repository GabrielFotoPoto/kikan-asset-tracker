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

"""Une action, une trace : deux confirmations simultanees des memes retraits d'acces.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/audit_doublons_check.py

Deterministe : le test tient lui-meme les lignes dans une transaction, lance les deux confirmations (la seconde avec les numeros
dans l'ordre inverse), attend qu'elles soient toutes deux bloquees, puis libere. Cree une application, des salaries et une revue
marques ZZAD (nettoyage : tests/cleanup_test_data.sql). Donnees fictives seulement. Code de sortie 1 si un test echoue.
Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, func, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import Application, AuditLog, RevueAcces, RevueLigne, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
MDP = "Sec-Test-Passw0rd-2026"
ACTION = "revue_retrait_confirme"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, jeton=None):
    h = {"Content-Type": "application/json"}
    if jeton:
        h["Authorization"] = "Bearer " + jeton
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw


def login(user, pw):
    return (call("POST", "/auth/login", {"username": user, "password": pw})[1] or {}).get("access_token")


def confirmer(ids, jeton):
    return call("POST", "/revues/retraits/confirmer", {"ids": ids}, jeton)


def preparer(nom, nb):
    """`nb` lignes au retrait a faire, dans une revue close."""
    with Session(engine) as s:
        app = Application(nom=f"ZZAD-{nom}")
        revue = RevueAcces(titre=f"ZZAD {nom}", statut="cloturee", cree_par="zzad", perimetre={"entites": [], "applications": []})
        salaries = [User(matricule=f"ZZ-TEST-AD-{nom}-{i}", nom="FICTIF", prenom="ZZAD") for i in range(nb)]
        s.add_all([app, revue, *salaries])
        s.flush()
        lignes = [RevueLigne(revue_id=revue.id, user_id=u.id, matricule=u.matricule, application=app.nom,
                             decision="a_retirer", retrait="a_faire", decide_par="zzad", decide_le=datetime.utcnow())
                  for u in salaries]
        s.add_all(lignes)
        s.flush()
        ids = [l.id for l in lignes]
        s.commit()
    return ids


def etat(ids):
    with Session(engine) as s:
        return [(l.retrait, l.retrait_par) for l in (s.get(RevueLigne, i) for i in ids)]


def borne():
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def traces(depuis):
    with Session(engine) as s:
        return [a.detail for a in s.exec(select(AuditLog).where(AuditLog.id > depuis, AuditLog.action == ACTION)).all()]


def attendre_blocages(nb, delai=20):
    """Vrai des que `nb` requetes de la base attendent un verrou."""
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            if s.exec(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                           "AND datname = current_database()")).one()[0] >= nb:
                return True
            s.rollback()
            time.sleep(0.1)
    return False


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Deux confirmations simultanees des memes retraits ==")
IDS = preparer("double", 3)
avant = borne()
reponses = []
fils = [threading.Thread(target=lambda ordre=ordre: reponses.append(confirmer(ordre, ADM))) for ordre in (IDS, IDS[::-1])]
with Session(engine) as verrou:
    verrou.exec(select(RevueLigne).where(RevueLigne.id.in_(IDS)).with_for_update()).all()
    for fil in fils:
        fil.start()
    bloquees = attendre_blocages(2)
    verrou.commit()
for fil in fils:
    fil.join(60)
statuts = [s for s, _ in reponses]
confirmes = [r.get("confirmes") for s, r in reponses if s == 200]
show("les deux confirmations attendaient les lignes", bloquees, bloquees)
show("les deux repondent 200", statuts == [200, 200], reponses)
show("la somme des confirmes vaut le nombre de lignes", sum(confirmes) == len(IDS), confirmes)
show("une seule trace revue_retrait_confirme", len(traces(avant)) == 1, traces(avant))
show("toutes les lignes sont faites", etat(IDS) == [("fait", ADMIN)] * len(IDS), etat(IDS))

print("== Reconfirmation ==")
avant = borne()
s, r = confirmer(IDS, ADM)
show("lignes deja confirmees : 200, confirmes a 0", s == 200 and r == {"confirmes": 0}, (s, r))
show("aucune trace", traces(avant) == [], traces(avant))

print("== Droits ==")
IDS = preparer("droits", 2)
call("POST", "/auth/accounts", {"username": "sec_ad_lecture", "password": MDP, "role": "lecture", "portee_globale": True}, ADM)
jeton = login("sec_ad_lecture", MDP)
show("compte lecture connecte", bool(jeton))
avant = borne()
s, r = confirmer(IDS, jeton)
show("role lecture : 403", s == 403, (s, r))
show("role lecture : lignes inchangees, aucune trace", etat(IDS) == [("a_faire", None)] * len(IDS) and traces(avant) == [],
     (etat(IDS), traces(avant)))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
