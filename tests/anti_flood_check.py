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

"""Lot 3 phishing de masse : plafond de creations de tickets par expediteur (canal e-mail), 429 Retry-After, audit horaire.

Plafond par defaut : 20 tickets par heure et par expediteur (KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE). Les quotas de notification
(accuses, alertes), persistes en base depuis le lot 3 bis, sont testes avec une base sqlite partagee (y compris survie a un
redemarrage simule et exactitude sous concurrence) dans backend/tests/test_anti_flood.py, et sur PostgreSQL reel avec un vrai
redemarrage du conteneur API dans tests/anti_flood_concurrence_postgresql_check.py."""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import timedelta

BASE = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8000")
ADMIN_USER = os.environ["TEST_ADMIN_USER"]
ADMIN_PASS = os.environ["TEST_ADMIN_PASSWORD"]
PLAFOND = 20

ok_count = 0
fail_count = 0


def show(label, cond, detail=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"PASS  {label}")
    else:
        fail_count += 1
        print(f"FAIL  {label} -- {detail}")


def j(method, path, body=None, token=None):
    """Renvoie (statut, corps, en-tetes)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw else None), resp.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            corps = json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            corps = raw.decode("utf-8", "replace")
        return e.code, corps, e.headers


def mail_ticket(token, ext, email, dry_run=False, canal="email"):
    corps = {"nature_code": "autre", "titre": f"ZZ Flood {ext}", "canal": canal}
    corps["demandeur_email" if canal == "email" else "demandeur_matricule"] = email
    return j("PUT", f"/v1/tickets/{ext}" + ("?dry_run=1" if dry_run else ""), corps, token)


s, r, _ = j("POST", "/auth/login", {"username": ADMIN_USER, "password": ADMIN_PASS})
assert s == 200, (s, r)
tok_it = r["access_token"]


def make_token(nom, droits, entite):
    s, r, _ = j("POST", "/integrations/tokens", {
        "nom": nom, "source": "zz_flood", "droits": droits, "portee_globale": False, "entites": [entite], "jours": 30,
    }, tok_it)
    assert s in (200, 201), (s, r)
    return r["jeton"]


print("== 1. Setup ==")
s, ent, _ = j("POST", "/entites", {"code": "ZZFLD", "nom": "ZZ Flood"}, tok_it)
assert s in (200, 201), ent
ids = {}
for cle, matricule in (("alice", "ZZFLD-A"), ("bob", "ZZFLD-B"), ("carol", "ZZFLD-C"), ("dora", "ZZFLD-D")):
    s, u, _ = j("POST", "/users", {
        "matricule": matricule, "nom": f"ZZFLD_{cle.upper()}", "prenom": f"ZZ_{cle}",
        "email": f"zzfld.{cle}@exemple.test", "entite_id": ent["id"],
    }, tok_it)
    assert s in (200, 201), u
    ids[cle] = u["id"]
tok_rw = make_token("ZZ Flood RW", ["tickets_lecture", "tickets_ecriture"], ent["id"])
tok_ro = make_token("ZZ Flood RO", ["tickets_lecture"], ent["id"])

from sqlmodel import Session, func, select  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import AuditLog, Ticket  # noqa: E402


def nb_tickets_email(user_id):
    with Session(engine) as ses:
        return ses.exec(select(func.count()).select_from(Ticket).where(Ticket.user_id == user_id, Ticket.canal == "email")).one()


def audit_depuis(id_avant):
    with Session(engine) as ses:
        return list(ses.exec(select(AuditLog).where(AuditLog.id > id_avant, AuditLog.action == "ticket_plafond_email")).all())


with Session(engine) as ses:
    id_audit_avant = ses.exec(select(func.max(AuditLog.id))).one() or 0

print(f"== 2. Plafond de {PLAFOND} creations par heure pour un expediteur ==")
statuts = [mail_ticket(tok_rw, f"ZZ-FLD-A-{i}", "zzfld.alice@exemple.test")[0] for i in range(PLAFOND)]
show(f"les {PLAFOND} premiers mails d'Alice creent un ticket", statuts == [200] * PLAFOND, statuts)
s, corps, h = mail_ticket(tok_rw, "ZZ-FLD-A-trop", "zzfld.alice@exemple.test")
retry = h.get("Retry-After")
show("le mail suivant d'Alice est refuse en 429", s == 429, (s, corps))
show("429 avec Retry-After en secondes (1 a 3600)", retry is not None and retry.isdigit() and 1 <= int(retry) <= 3600, retry)
show("le message du 429 ne cite ni adresse ni titre", "zzfld" not in json.dumps(corps).lower() and "@" not in json.dumps(corps), corps)
show("aucun ticket cree par le mail refuse", nb_tickets_email(ids["alice"]) == PLAFOND, nb_tickets_email(ids["alice"]))
s, corps, _ = mail_ticket(tok_rw, "ZZ-FLD-A-trop", "zzfld.alice@exemple.test", dry_run=True)
show("la simulation (dry_run) applique aussi le plafond", s == 429, s)
s, corps, _ = mail_ticket(tok_rw, "ZZ-FLD-A-0", "zzfld.alice@exemple.test")
show("rejouer un mail deja traite reste idempotent (inchange), meme au plafond", s == 200 and corps["resultat"] == "inchange", (s, corps))

print("== 3. Un autre expediteur et un autre canal ne sont pas impactes ==")
s, corps, _ = mail_ticket(tok_rw, "ZZ-FLD-B-0", "zzfld.bob@exemple.test")
show("Bob peut creer un ticket par e-mail pendant que le plafond d'Alice est atteint", s == 200 and corps["resultat"] == "cree", (s, corps))
s, corps, _ = mail_ticket(tok_rw, "ZZ-FLD-A-api", "ZZFLD-A", canal="api")
show("Alice garde l'API (canal api) : le plafond ne vise que le canal e-mail", s == 200 and corps["resultat"] == "cree", (s, corps))
s, corps, _ = mail_ticket(tok_rw, "ZZ-FLD-X", "zzfld.inconnu@exemple.test")
show("expediteur inconnu : non touche par le plafond d'Alice (ticket sans demandeur)", s == 200 and corps["resultat"] == "cree", (s, corps))

print("== 4. Droits : la garde passe avant le plafond ==")
s, corps, _ = mail_ticket(tok_ro, "ZZ-FLD-RO", "zzfld.alice@exemple.test")
show("jeton sans tickets_ecriture : 403, pas 429", s == 403, s)
s, corps, _ = j("PUT", "/v1/tickets/ZZ-FLD-NOAUTH", {"nature_code": "autre", "titre": "ZZ", "canal": "email",
                                                     "demandeur_email": "zzfld.alice@exemple.test"})
show("sans jeton : 401", s == 401, s)

print("== 5. Audit : au plus une fois par heure, sans adresse ni contenu ==")
for i in range(3):
    mail_ticket(tok_rw, f"ZZ-FLD-A-bis-{i}", "zzfld.alice@exemple.test")
traces = audit_depuis(id_audit_avant)
show("un seul evenement ticket_plafond_email malgre plusieurs refus", len(traces) == 1, len(traces))
if traces:
    brut = json.dumps([traces[0].actor, traces[0].target, traces[0].detail])
    show("l'evenement cite l'identifiant interne, jamais l'adresse ni le titre", "@" not in brut and "zzfld" not in brut.lower()
         and traces[0].target == f"salarie#{ids['alice']}", brut)
    show("l'evenement est attribue au jeton (api:<nom>)", str(traces[0].actor).startswith("api:"), traces[0].actor)

print("== 6. Fenetre glissante : un ticket de plus de 1 h ne compte plus ==")
with Session(engine) as ses:
    plus_ancien = ses.exec(select(Ticket).where(Ticket.user_id == ids["alice"], Ticket.canal == "email")
                           .order_by(Ticket.cree_le).limit(1)).one()
    plus_ancien.cree_le = plus_ancien.cree_le - timedelta(hours=2)
    ses.add(plus_ancien)
    ses.commit()
s, corps, _ = mail_ticket(tok_rw, "ZZ-FLD-A-apres", "zzfld.alice@exemple.test")
show("une place se libere quand un ticket sort de la fenetre", s == 200 and corps["resultat"] == "cree", (s, corps))
s, corps, _ = mail_ticket(tok_rw, "ZZ-FLD-A-apres2", "zzfld.alice@exemple.test")
show("et le plafond se referme aussitot", s == 429, s)

print("== 7. Requetes simultanees d'un meme expediteur : le plafond tient ==")
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
with ThreadPoolExecutor(max_workers=30) as pool:
    resultats = list(pool.map(lambda i: mail_ticket(tok_rw, f"ZZ-FLD-C-{i}", "zzfld.carol@exemple.test")[0], range(40)))
cree = resultats.count(200)
show(f"40 mails simultanes de Carol : exactement {PLAFOND} tickets crees", cree == PLAFOND and nb_tickets_email(ids["carol"]) == PLAFOND,
     (cree, nb_tickets_email(ids["carol"])))
show("les autres sont refuses en 429 (aucune autre erreur)", resultats.count(429) == 40 - PLAFOND, sorted(set(resultats)))

print("== 8. Campagne de mails identiques (regroupement du lot 2) : un ticket, aucun 429 ==")
_, reglage_init, _ = j("GET", "/parametres/tickets", token=tok_it)
fenetre_init = reglage_init.get("campagne_fenetre_heures", 48)
seuil_init = reglage_init.get("campagne_seuil", 5)
# Seuil de 1 : le deuxieme mail identique est deja regroupe (le seuil de 5 par defaut est teste dans tests/campagne_check.py).
j("PUT", "/parametres/tickets", {"cloture_auto_jours": reglage_init["cloture_auto_jours"], "campagne_fenetre_heures": 24, "campagne_seuil": 1}, tok_it)
try:
    sorties = []
    for i in range(PLAFOND + 5):
        corps = {"nature_code": "autre", "titre": "ZZ Campagne identique de test", "canal": "email",
                 "demandeur_email": "zzfld.dora@exemple.test"}
        sorties.append(j("PUT", f"/v1/tickets/ZZ-FLD-D-{i}", corps, tok_rw))
    statuts = [r[0] for r in sorties]
    show(f"{PLAFOND + 5} mails identiques de Dora : aucun refus (le regroupement ne cree pas de ticket)",
         statuts == [200] * (PLAFOND + 5), sorted(set(statuts)))
    show("un seul ticket cree, les autres regroupes dans le parent", nb_tickets_email(ids["dora"]) == 1
         and sum(1 for r in sorties if r[1] and r[1].get("regroupe")) == PLAFOND + 4, nb_tickets_email(ids["dora"]))
finally:
    j("PUT", "/parametres/tickets", {"cloture_auto_jours": reglage_init["cloture_auto_jours"], "campagne_fenetre_heures": fenetre_init,
                                      "campagne_seuil": seuil_init}, tok_it)

print(f"\nResultat : {ok_count} OK, {fail_count} FAIL")
sys.exit(1 if fail_count else 0)
