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

"""Besoins : ecritures concurrentes d'une remise et de l'ecran Besoins (statut, correction), sans perte d'ecriture.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/besoins_concurrence_check.py

Deterministe : le test tient lui-meme un verrou de ligne en base pour arreter une requete au point voulu, attend qu'elle soit
bloquee (pg_stat_activity), fait l'ecriture concurrente, puis relache le verrou. Cas : une remise qui solde un besoin annule
entre-temps a l'ecran ne l'ecrase pas en "satisfait" ; l'ecran ne rouvre (statut) ni ne corrige un besoin solde entre-temps par
une remise. Cree une entite ZZBC, un salarie, du materiel et une categorie ZZBC (nettoyage : tests/cleanup_test_data.sql).
Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import Asset, Besoin  # noqa: E402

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
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    req = urllib.request.Request(B + "/auth/login", data=json.dumps({"username": user, "password": pw}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=30).read())["access_token"]
    except urllib.error.HTTPError:
        return None


def en_arriere_plan(method, path, payload=None):
    """Requete lancee dans un fil : (fil, resultat) ; resultat["r"] = (statut, corps) une fois terminee."""
    resultat = {}

    def go():
        resultat["r"] = call(method, path, payload)

    fil = threading.Thread(target=go)
    fil.start()
    return fil, resultat


def attendre_blocage(pid_bloquant, n=1, delai=20):
    """Vrai des qu'au moins n requetes de la base attendent un verrou (la requete concurrente est arretee au point voulu)."""
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            bloquees = s.exec(text(
                "WITH RECURSIVE attentes AS ("
                " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                "), bloques(pid, bloquant) AS ("
                " SELECT pid, unnest(bloquants) FROM attentes"
                " UNION"
                " SELECT b.pid, unnest(a.bloquants) FROM bloques b"
                " JOIN attentes a ON a.pid = b.bloquant)"
                " SELECT count(DISTINCT pid) FROM bloques WHERE bloquant = :pid_bloquant"
            ), params={"pid_bloquant": pid_bloquant}).one()[0]
            if bloquees >= n:
                return True
            s.rollback()
            time.sleep(0.1)
    return False


def besoin(besoin_id):
    with Session(engine) as s:
        return s.get(Besoin, besoin_id)


def asset_statut(asset_id):
    with Session(engine) as s:
        return getattr(s.get(Asset, asset_id).statut, "value", None)


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entite, categorie, salarie, materiel ==")
s, e = call("POST", "/entites", {"code": "ZZBC", "nom": "Filiale fictive ZZBC"})
ENT = e["id"] if s == 201 else next(x["id"] for x in call("GET", "/entites")[1] if x["code"] == "ZZBC")
call("POST", "/parametres/categories-besoin", {"nom": "ZZBC Portable"})
s, U = call("POST", "/users", {"matricule": "ZZBC-1", "nom": "FICTIF", "prenom": "ZZBC", "entite_id": ENT, "statut": "actif",
                                "date_arrivee": jour_local().isoformat()})
UID = U.get("id") if s in (200, 201) else None
show("salarie fictif ZZBC", UID is not None, (s, U))


def nouveau_besoin():
    s, r = call("POST", "/besoins", {"user_id": UID, "type": "ZZBC Portable", "quantite": 1})
    return r.get("id") if s == 201 else None


def nouveau_materiel(n):
    s, r = call("POST", "/assets", {"type": "ZZBC portable", "marque": "ZZBC", "modele": "P", "numero_serie": f"ZZBC-SN-{n}",
                                    "entite_id": ENT})
    return r.get("id") if s in (200, 201) else None


print("== Remise contre annulation a l'ecran ==")
B1, A1 = nouveau_besoin(), nouveau_materiel(1)
with Session(engine) as verrou:   # la remise lit le besoin, puis attend ce verrou sur le materiel
    verrou.exec(select(Asset).where(Asset.id == A1).with_for_update()).one()
    pid_verrou = verrou.execute(text("SELECT pg_backend_pid()")).scalar()
    fil, res = en_arriere_plan("POST", "/assignments", {"user_id": UID, "asset_ids": [A1], "besoin_ids": [B1]})
    bloquee = attendre_blocage(pid_verrou)
    s_ecran, r_ecran = call("POST", f"/besoins/{B1}/statut", {"statut": "annule"})   # pendant ce temps, l'ecran annule
    verrou.rollback()
fil.join(60)
s_remise, r_remise = res.get("r", (0, None))
b = besoin(B1)
show("remise arretee sur le materiel, annulation a l'ecran pendant ce temps", bloquee and s_ecran == 200, (bloquee, s_ecran, r_ecran))
show("la remise voit le besoin annule : 409, rien ecrit (pas de 'satisfait' sur un besoin annule)", s_remise == 409
     and b.statut == "annule" and b.assignment_id is None and asset_statut(A1) == "stock", (s_remise, r_remise, b.statut))

print("== Statut a l'ecran contre remise ==")
B2 = nouveau_besoin()
with Session(engine) as remise:   # une remise solde le besoin, sans avoir encore valide sa transaction
    b = remise.exec(select(Besoin).where(Besoin.id == B2).with_for_update()).one()
    b.statut, b.traite_par = "satisfait", "zzbc-remise"
    remise.add(b)
    remise.flush()
    pid_remise = remise.execute(text("SELECT pg_backend_pid()")).scalar()
    fil, res = en_arriere_plan("POST", f"/besoins/{B2}/statut", {"statut": "annule"})
    bloquee = attendre_blocage(pid_remise)
    remise.commit()
fil.join(60)
s_ecran, r_ecran = res.get("r", (0, None))
b = besoin(B2)
show("l'ecran attend la remise", bloquee, bloquee)
show("l'ecran voit le besoin solde : 409 clos, le besoin reste satisfait (jamais rouvert)", s_ecran == 409
     and b.statut == "satisfait" and b.traite_par == "zzbc-remise", (s_ecran, r_ecran, b.statut, b.traite_par))

print("== Correction a l'ecran contre remise ==")
B3 = nouveau_besoin()
with Session(engine) as remise:
    b = remise.exec(select(Besoin).where(Besoin.id == B3).with_for_update()).one()
    b.statut = "satisfait"
    remise.add(b)
    remise.flush()
    pid_remise = remise.execute(text("SELECT pg_backend_pid()")).scalar()
    fil, res = en_arriere_plan("PUT", f"/besoins/{B3}", {"quantite": 5})
    bloquee = attendre_blocage(pid_remise)
    remise.commit()
fil.join(60)
s_ecran, r_ecran = res.get("r", (0, None))
b = besoin(B3)
show("l'ecran voit le besoin solde : 409, le besoin solde n'est pas corrige", bloquee and s_ecran == 409 and b.statut == "satisfait"
     and b.quantite == 1, (bloquee, s_ecran, r_ecran, b.statut, b.quantite))

print("== Deux remises du meme besoin, materiel different ==")
B4, A2, A3 = nouveau_besoin(), nouveau_materiel(2), nouveau_materiel(3)
with Session(engine) as verrou:   # les deux remises lisent le besoin ouvert, puis attendent chacune son materiel
    verrou.exec(select(Asset).where(Asset.id.in_([A2, A3])).order_by(Asset.id).with_for_update()).all()
    pid_verrou = verrou.execute(text("SELECT pg_backend_pid()")).scalar()
    fil1, res1 = en_arriere_plan("POST", "/assignments", {"user_id": UID, "asset_ids": [A2], "besoin_ids": [B4]})
    fil2, res2 = en_arriere_plan("POST", "/assignments", {"user_id": UID, "asset_ids": [A3], "besoin_ids": [B4]})
    bloquee = attendre_blocage(pid_verrou, 2)
    verrou.rollback()
fil1.join(60)
fil2.join(60)
codes = sorted([res1.get("r", (0, None))[0], res2.get("r", (0, None))[0]])
b = besoin(B4)
show("un besoin n'est solde qu'une fois : une remise 201, l'autre 409", bloquee and codes == [201, 409] and b.statut == "satisfait"
     and sorted([asset_statut(A2), asset_statut(A3)]) == ["affecte", "stock"], (bloquee, codes, b.statut))

print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
