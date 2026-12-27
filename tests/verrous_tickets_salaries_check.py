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

"""Ordre des verrous : la suppression de plusieurs salaries prend leurs tickets par identifiant, comme les traitements de tickets.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/verrous_tickets_salaries_check.py

Cas, pour chaque chemin (suppression en lot a l'ecran et par /v1, purge RGPD, annulation d'import) : le salarie A (identifiant le
plus petit) porte le ticket le plus recent, le salarie B le plus ancien. Une transaction du test tient le ticket de B (le plus
petit), lance la suppression, puis demande celui de A : l'ordre d'un traitement de tickets (ORDER BY id). En verrouillant salarie
par salarie, la suppression tient deja le ticket de A : PostgreSQL annule une des deux transactions (40P01). Avec l'ordre unique,
elle attend le premier ticket sans en tenir aucun.
Donnees fictives ZZVT (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import ImportLot, Ticket, TicketNature, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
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
            time.sleep(0.05)
    return False


def interblocages():
    with Session(engine) as s:
        return s.exec(text("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")).one()[0]


def preparer(tag, **champs):
    """Deux salaries A puis B ; le ticket de B est cree avant celui de A."""
    with Session(engine) as ses:
        nature = ses.exec(select(TicketNature.code)).first()
        salaries = [User(matricule=f"ZZ-TEST-VT-{tag}-{lettre}", nom="FICTIF", prenom=f"ZZVT {lettre}", **champs)
                    for lettre in "ab"]
        for salarie in salaries:
            ses.add(salarie)
            ses.flush()
        tickets = []
        for rang, salarie in enumerate(reversed(salaries)):
            ticket = Ticket(reference=f"ZZVT-{tag}-{rang}", user_id=salarie.id, nature_code=nature, titre="ZZVT ticket fictif",
                            description="ZZVT", statut="en_cours")
            ses.add(ticket)
            ses.flush()
            tickets.append(ticket)
        ids = ([u.id for u in salaries], [t.id for t in tickets])
        ses.commit()
    return ids


def etat(salaries, tickets):
    with Session(engine) as ses:
        restants = [i for i in salaries if ses.get(User, i) is not None]
        lignes = [ses.get(Ticket, i) for i in tickets]
        anonymes = [t for t in lignes if t.anonymise_le is not None and t.user_id is None and t.titre is None
                    and t.description is None and t.reference == f"ANON-{t.id}" and t.statut == "ferme"]
    return len(restants), len(anonymes)


def croiser(chemin, salaries, tickets, supprimer):
    """`supprimer` : appel HTTP de suppression, lance pendant qu'un traitement de tickets tient le plus petit."""
    premier, second = tickets
    avant = interblocages()
    resultat = {}
    fil = threading.Thread(target=lambda: resultat.update(r=supprimer()))
    erreur = None
    with Session(engine) as traitement:
        verrou = text("SELECT id FROM tickets WHERE id = :i FOR UPDATE")
        traitement.execute(verrou, {"i": premier})
        pid_traitement = traitement.execute(text("SELECT pg_backend_pid()")).scalar()
        fil.start()
        bloquee = attendre_blocage(pid_traitement)
        pendant = etat(salaries, tickets)
        try:
            traitement.execute(verrou, {"i": second})
            traitement.execute(text("UPDATE tickets SET criticite = 'haute' WHERE id IN (:a, :b)"), {"a": premier, "b": second})
            traitement.commit()
        except DBAPIError as exc:
            erreur = getattr(getattr(exc, "orig", None), "pgcode", None) or "erreur"
            traitement.rollback()
    fil.join(60)
    statut, corps = resultat.get("r", (0, None))
    time.sleep(1.5)   # pg_stat_database est mis a jour avec un leger retard
    show(f"{chemin} : la suppression attend le ticket verrouille, sans rien avoir valide", bloquee and pendant == (2, 0), pendant)
    show(f"{chemin} : le traitement de tickets obtient le second sans interblocage", erreur is None, erreur)
    show(f"{chemin} : la suppression reussit", statut == 200, (statut, corps))
    show(f"{chemin} : aucun interblocage compte par PostgreSQL", interblocages() == avant, (avant, interblocages()))
    final = etat(salaries, tickets)
    show(f"{chemin} : salaries supprimes et tickets entierement anonymises", final == (0, 2), final)


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = b["access_token"]

print("== Suppression en lot a l'ecran ==")
salaries, tickets = preparer("ecran")
croiser("ecran", salaries, tickets,
        lambda: call("POST", "/users/suppression-lot", {"ids": salaries, "simulation": False}, bearer=ADM))

print("== Suppression en lot par /v1 (clic de la confirmation) ==")
s, r = call("POST", "/integrations/tokens", {"nom": "ZZVT Assistant", "source": "zzvt", "droits": ["salaries_suppression"],
                                             "portee_globale": True, "jours": 1, "usage": "assistant",
                                             "roles_delegants": ["informatique"]}, bearer=ADM)
JETON, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=ADM)
DELEGATION = r["delegation"] if s == 201 else None
salaries, tickets = preparer("v1")
s, r = call("POST", "/v1/salaries/suppression-lot?dry_run=true", {"ids": salaries}, bearer=JETON, delegation=DELEGATION)
CONF = r.get("confirmation") if s == 200 else None
show("v1 : confirmation proposee", CONF is not None, (s, r))
croiser("v1", salaries, tickets,
        lambda: call("POST", f"/confirmations/{CONF['id']}/valider", {"empreinte": CONF["empreinte"]}, cookie=ADM))

print("== Purge RGPD ==")
salaries, tickets = preparer("purge", statut="sorti", date_sortie=date(2000, 1, 1))
croiser("purge", salaries, tickets, lambda: call("POST", "/rgpd/purge", {"ids": salaries}, bearer=ADM))

print("== Annulation d'un import ==")
salaries, tickets = preparer("import")
with Session(engine) as ses:
    lot = ImportLot(kind="salaries", cree_par=ADMIN, nb_creees=2, elements={"ids": {"salarie": salaries}})
    ses.add(lot)
    ses.commit()
    LOT = lot.id
croiser("import", salaries, tickets, lambda: call("POST", f"/import/lots/{LOT}/annuler", bearer=ADM))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
