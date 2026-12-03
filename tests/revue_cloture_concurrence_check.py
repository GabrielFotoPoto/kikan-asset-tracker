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

"""Revue des droits d'acces : decisions et cloture ne s'executent jamais ensemble (verrou de la ligne de la revue).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/revue_cloture_concurrence_check.py

Deterministe : le test tient lui-meme le verrou de la revue dans une transaction qui la clot, lance la requete concurrente, attend
qu'elle soit bloquee (pg_stat_activity), puis valide. Cas : une decision arrivee pendant la cloture est refusee (409), jamais
enregistree dans une revue scellee ; une seconde cloture simultanee est refusee (409), sans second audit.
Cree une entite, une application, un salarie et des revues marques ZZRC (nettoyage : tests/cleanup_test_data.sql). Donnees
fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import AuditLog, RevueAcces, RevueLigne  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None):
    h = {"Content-Type": "application/json", "Authorization": "Bearer " + ADM}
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
    req = urllib.request.Request(B + "/auth/login", data=json.dumps({"username": user, "password": pw}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=30).read())["access_token"]
    except urllib.error.HTTPError:
        return None


def en_arriere_plan(method, path, payload=None):
    resultat = {}

    def go():
        resultat["r"] = call(method, path, payload)

    fil = threading.Thread(target=go)
    fil.start()
    return fil, resultat


def attendre_blocage(delai=20):
    """Vrai des qu'une requete de la base attend un verrou (la requete concurrente est arretee au point voulu)."""
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            if s.exec(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                           "AND datname = current_database()")).one()[0] >= 1:
                return True
            s.rollback()
            time.sleep(0.1)
    return False


def nb_audits(revue_id):
    with Session(engine) as s:
        return len(s.exec(select(AuditLog).where(AuditLog.action == "revue_cloturee", AuditLog.target == f"revue/{revue_id}")).all())


def clore_sous_verrou(revue_id, requete):
    """Une transaction ferme la revue sans valider ; la requete concurrente part ; la transaction valide."""
    with Session(engine) as verrou:
        r = verrou.exec(select(RevueAcces).where(RevueAcces.id == revue_id).with_for_update()).one()
        r.statut, r.cloture_par, r.cloture_le = "cloturee", "zzrc", datetime.utcnow()
        verrou.add(r)
        verrou.flush()
        fil, res = en_arriere_plan(*requete)
        bloquee = attendre_blocage()
        verrou.commit()
    fil.join(60)
    return bloquee, res.get("r", (0, None))


def nouvelle_revue(app_id):
    with Session(engine) as s:   # une seule revue en cours a la fois : on referme les revues restees ouvertes
        for r in s.exec(select(RevueAcces).where(RevueAcces.statut == "en_cours")).all():
            r.statut = "cloturee"
            s.add(r)
        s.commit()
    s, rev = call("POST", "/revues", {"titre": "ZZRC revue", "echeance": str(jour_local() + timedelta(days=3)),
                                      "entite_ids": [], "application_ids": [app_id]})
    if s != 201:
        return None, []
    with Session(engine) as s:
        return rev["id"], [l.id for l in s.exec(select(RevueLigne).where(RevueLigne.revue_id == rev["id"])).all()]


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entite, application, salarie, acces ==")
s, e = call("POST", "/entites", {"code": "ZZRC", "nom": "Filiale fictive ZZRC"})
ENT = e["id"] if s == 201 else next(x["id"] for x in call("GET", "/entites")[1] if x["code"] == "ZZRC")
s, a = call("POST", "/applications", {"nom": "ZZRC-ERP", "description": "essai", "actif": True})
APP = a["id"] if s in (200, 201) else next(x["id"] for x in call("GET", "/applications")[1] if x["nom"] == "ZZRC-ERP")
s, u = call("POST", "/users", {"matricule": "ZZRC-1", "nom": "FICTIF", "prenom": "ZZRC", "entite_id": ENT, "statut": "actif"})
UID = u.get("id") if s in (200, 201) else None
s, _ = call("POST", f"/users/{UID}/applications", {"application_id": APP, "acces": True, "note": "essai"})
show("acces fictif ZZRC", UID is not None and s in (200, 201), (UID, s))

print("== Decision pendant la cloture ==")
RID, IDS = nouvelle_revue(APP)
show("revue lancee avec une ligne a traiter", RID is not None and len(IDS) == 1, (RID, IDS))
bloquee, (st, rep) = clore_sous_verrou(RID, ("POST", f"/revues/{RID}/decisions", {"ids": IDS, "decision": "a_retirer"}))
with Session(engine) as s:
    decision = s.get(RevueLigne, IDS[0]).decision
show("la decision attend la fin de la cloture", bloquee, bloquee)
show("la decision voit la revue close : 409, la ligne reste a traiter dans une revue scellee",
     st == 409 and decision == "a_traiter", (st, rep, decision))

print("== Deux clotures simultanees ==")
RID, IDS = nouvelle_revue(APP)
s, _ = call("POST", f"/revues/{RID}/decisions", {"ids": IDS, "decision": "maintenu"})
show("ligne decidee", s == 200, s)
avant = nb_audits(RID)
bloquee, (st, rep) = clore_sous_verrou(RID, ("POST", f"/revues/{RID}/cloturer"))
show("la seconde cloture attend la premiere", bloquee, bloquee)
show("la seconde cloture est refusee (409), sans second audit", st == 409 and nb_audits(RID) == avant,
     (st, rep, avant, nb_audits(RID)))

print("== Cloture normale ==")
RID, IDS = nouvelle_revue(APP)
call("POST", f"/revues/{RID}/decisions", {"ids": IDS, "decision": "a_retirer"})
s, r = call("POST", f"/revues/{RID}/cloturer")
show("cloture normale : 200, un acces retire", s == 200 and r.get("acces_retires") == 1, (s, r))
s, r = call("POST", f"/revues/{RID}/cloturer")
show("seconde cloture sequentielle : 409", s == 409, (s, r))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
