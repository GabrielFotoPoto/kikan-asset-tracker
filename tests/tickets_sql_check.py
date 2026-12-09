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

"""Compteurs et liste des tickets calcules en SQL (lot 1 anti-phishing de masse, A1) : parite avec l'ancien calcul en Python.

Un ticket n'est jamais charge en entier pour compter ; la liste lit une page, pas la table. Les reponses restent identiques
(meme calcul de retard, meme cloisonnement par entite, memes refus 403 par role).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/tickets_sql_check.py

Donnees fictives marquees ZZTS (nettoyees en fin de passage). Code de sortie 1 si un test echoue.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlalchemy import delete, event  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import tickets as svc  # noqa: E402
from app.asset_catalog import fold  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, Entite, Role, Ticket, utcnow  # noqa: E402
from app.routers.tickets import RechercheTicketsIn, _lister_tickets, compter_tickets  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD", "ChangeMoi123!")
PW = "Sec-Test-Passw0rd-2026"
MARQUEUR = "ZZTS"
echecs = 0


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (f" | {str(detail)[:200]}" if detail else ""))


def appel(methode, chemin, corps=None, jeton=None):
    headers = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    donnees = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(BASE + chemin, data=donnees, method=methode, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as rep:
            brut = rep.read()
            return rep.status, (json.loads(brut) if brut else None)
    except urllib.error.HTTPError as err:
        brut = err.read()
        try:
            return err.code, json.loads(brut) if brut else None
        except ValueError:
            return err.code, brut


def connexion(nom, mdp):
    statut, corps = appel("POST", "/auth/login", {"username": nom, "password": mdp})
    assert statut == 200 and corps.get("access_token"), f"connexion {nom} : {statut}"
    return corps["access_token"]


@contextmanager
def capturer_sql():
    """Requetes SQL et nombre de lignes lues par chacune."""
    requetes = []

    def apres(_conn, cursor, statement, _params, _ctx, _many):
        requetes.append((" ".join(statement.split()), cursor.rowcount))

    event.listen(engine, "after_cursor_execute", apres)
    try:
        yield requetes
    finally:
        event.remove(engine, "after_cursor_execute", apres)


def compteurs_python(session, scope):
    """Ancien calcul (charge tous les tickets ouverts, compte en Python) : la reference de parite."""
    delais = svc.delais_cibles(session)
    now = utcnow()
    stmt = select(Ticket).where(Ticket.anonymise_le == None, Ticket.statut.notin_(svc.STATUTS_FINAUX))  # noqa: E711
    rows = session.exec(scope.where(stmt, Ticket.entite_id)).all()

    def n(statut):
        return sum(1 for t in rows if t.statut == statut)

    return {
        "nouveaux": n("nouveau"), "en_cours": n("en_cours"), "en_attente": n("en_attente"), "resolus": n("resolu"),
        "ouverts": n("nouveau") + n("en_cours") + n("en_attente"),
        "securite_a_qualifier": sum(1 for t in rows if t.niveau_securite == "signale"),
        "securite_campagnes": len([t for t in rows if t.niveau_securite == "signale" and t.nb_mails > 1]),
        "securite_campagnes_mails": sum(t.nb_mails for t in rows if t.niveau_securite == "signale" and t.nb_mails > 1),
        "hors_delai": sum(1 for t in rows if svc.est_hors_delai(t, delais, now)),
    }


def nettoyer():
    with Session(engine) as s:
        s.exec(delete(Ticket).where(Ticket.reference.startswith(MARQUEUR)))
        s.exec(delete(Account).where(Account.username.startswith("zzts_")))
        s.exec(delete(Entite).where(Entite.code.startswith(MARQUEUR)))
        s.commit()


def peupler():
    """Tickets aux limites du calcul de retard, dans deux entites, avec des statuts, niveaux et criticites varies."""
    now = utcnow()
    with Session(engine) as s:
        ent_a = Entite(code=MARQUEUR + "-A", nom=MARQUEUR + " Entite A")
        ent_b = Entite(code=MARQUEUR + "-B", nom=MARQUEUR + " Entite B")
        s.add_all([ent_a, ent_b])
        s.flush()
        delais = svc.delais_cibles(s)
        # (statut, criticite, ecart au delai cible en secondes, attente cumulee, niveau de securite, entite, anonymise)
        modeles = [
            ("nouveau", "moyenne", +60, 0, "aucun", ent_a, False),            # 0 : juste hors delai
            ("nouveau", "moyenne", -60, 0, "aucun", ent_a, False),            # 1 : juste dans le delai
            ("en_cours", "critique", +60, 0, "signale", ent_a, False),        # 2 : hors delai, a qualifier
            ("en_cours", "critique", +60, 3600 * 5, "aucun", ent_a, False),   # 3 : l'attente cumulee le remet dans le delai
            ("en_attente", "haute", +100000, 0, "aucun", ent_a, False),       # 4 : en attente, jamais hors delai
            ("resolu", "faible", +100000, 0, "aucun", ent_b, False),          # 5 : resolu, jamais hors delai
            ("nouveau", "haute", +60, 0, "signale", ent_b, False),            # 6 : hors delai, a qualifier
            ("nouveau", "inconnue", +60, 0, "aucun", ent_b, False),           # 7 : criticite hors liste, delai par defaut de 72 h
            ("nouveau", "moyenne", +60, 0, "aucun", ent_b, True),             # 8 : anonymise, ignore
            ("ferme", "moyenne", +100000, 0, "signale", ent_b, False),        # 9 : statut final, ignore
            ("annule", "moyenne", +100000, 0, "aucun", ent_b, False),         # 10 : statut final, ignore
            ("nouveau", "faible", +60, 0, "incident", None, False),           # 11 : sans entite, vu du global seulement
        ]
        for i, (statut, crit, ecart, attente, niveau, ent, anonyme) in enumerate(modeles):
            heures = delais.get(crit, 72)
            cree = now - timedelta(hours=heures, seconds=ecart) + timedelta(seconds=attente)
            s.add(Ticket(
                reference=f"{MARQUEUR}-{i:04d}", entite_id=ent.id if ent else None, nature_code="autre", criticite=crit,
                statut=statut, titre=f"{MARQUEUR} ticket {i}", niveau_securite=niveau, cree_le=cree, duree_attente_sec=attente,
                anonymise_le=now if anonyme else None, nb_mails={2: 4, 6: 3}.get(i, 1),  # 2 et 6 : campagnes a qualifier
            ))
        # Volume pour la pagination : des dates egales, que seul l'identifiant departage.
        for i in range(150):
            s.add(Ticket(reference=f"{MARQUEUR}-V{i:04d}", entite_id=ent_a.id, nature_code="autre", statut="nouveau",
                         titre=f"{MARQUEUR} volume {i}", cree_le=now - timedelta(minutes=i // 3)))
        s.commit()
        return ent_a.id, ent_b.id


def verifier_compteurs_et_page(ent_a, ent_b):
    with Session(engine) as s:
        print("== Compteurs : parite avec l'ancien calcul en Python ==")
        for libelle, scope in (("global", GLOBAL), ("entite A", Scope(False, frozenset({ent_a}))),
                               ("entite B", Scope(False, frozenset({ent_b}))),
                               ("A et B", Scope(False, frozenset({ent_a, ent_b}))), ("vide", Scope(False, frozenset()))):
            attendu = compteurs_python(s, scope)
            obtenu = compter_tickets(s, scope)
            verifier(f"compteurs identiques, portee {libelle}", obtenu == attendu, f"{obtenu} != {attendu}")
        vide = compter_tickets(s, Scope(False, frozenset()))
        verifier("portee vide : tout a zero (jamais le global)", set(vide.values()) == {0}, vide)
        cible_b = compter_tickets(s, Scope(False, frozenset({ent_b})))
        verifier("entite B : 1 securite, 2 hors delai, 1 resolu (anonymise, ferme et annule ignores)",
                 cible_b["securite_a_qualifier"] == 1 and cible_b["hors_delai"] == 2 and cible_b["resolus"] == 1, cible_b)
        verifier("entite B : une campagne a qualifier de 3 mails",
                 cible_b["securite_campagnes"] == 1 and cible_b["securite_campagnes_mails"] == 3, cible_b)
        cible_a = compter_tickets(s, Scope(False, frozenset({ent_a})))
        verifier("entite A : une campagne a qualifier de 4 mails",
                 cible_a["securite_campagnes"] == 1 and cible_a["securite_campagnes_mails"] == 4, cible_a)
        verifier("entite A : 2 hors delai ; l'attente cumulee et le statut en_attente evitent le retard",
                 cible_a["hors_delai"] == 2 and cible_a["en_attente"] == 1, cible_a)

        print("== Compteurs : aucune lecture de ticket entier ==")
        with capturer_sql() as requetes:
            compter_tickets(s, GLOBAL)
        sur_tickets = [r for r in requetes if "FROM tickets" in r[0]]
        verifier("une seule requete sur les tickets, un agregat d'une ligne",
                 len(sur_tickets) == 1 and "count(*)" in sur_tickets[0][0].lower()
                 and "tickets.reference" not in sur_tickets[0][0] and sur_tickets[0][1] == 1, sur_tickets)

        print("== Liste : page lue en SQL ==")
        compte = Account(username="zzts_it", role=Role.informatique)
        with capturer_sql() as requetes:
            page = _lister_tickets(RechercheTicketsIn(limit=20, offset=40), (compte, None), s)
        lectures = [r for r in requetes if "FROM tickets" in r[0]]
        verifier("la page contient 20 tickets sur un total complet", len(page["items"]) == 20 and page["total"] >= 150, page["total"])
        verifier("aucune requete ne lit plus d'une page de tickets", all(r[1] <= 20 for r in lectures), lectures)
        verifier("la page est decoupee en SQL (LIMIT et OFFSET)", any("LIMIT" in r[0] and "OFFSET" in r[0] for r in lectures))


def verifier_api():
    print("== Liste par l'API : pagination, ordre, total, filtres, droits ==")
    adm = connexion(ADMIN_USER, ADMIN_PASS)
    for nom, role in (("zzts_rh", "rh"), ("zzts_lec", "lecture")):
        appel("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, "nom_affiche": nom}, adm)
    with Session(engine) as s:
        attendu = [(t.id, t.reference) for t in s.exec(
            select(Ticket).where(Ticket.reference.startswith(MARQUEUR), Ticket.anonymise_le == None)  # noqa: E711
            .order_by(Ticket.cree_le.desc(), Ticket.id.desc())).all()]
    vus = []
    decalage = 0
    total = 0
    while True:
        statut, rep = appel("GET", f"/tickets?limit=200&offset={decalage}", jeton=adm)
        if statut != 200 or not rep["items"]:
            break
        total = rep["total"]
        vus += [(t["id"], t["reference"]) for t in rep["items"] if t["reference"].startswith(MARQUEUR)]
        decalage += 200
    verifier("toutes les pages : date decroissante puis id, sans doublon ni oubli", vus == attendu, (len(vus), len(attendu)))
    statut, rep = appel("GET", f"/tickets?limit=5&offset={total + 10}", jeton=adm)
    verifier("decalage au-dela du total : liste vide, total conserve", statut == 200 and rep["items"] == [] and rep["total"] == total, rep)
    statut, rep = appel("GET", "/tickets?statut=resolu&criticite=faible", jeton=adm)
    verifier("filtres statut et criticite appliques",
             statut == 200 and any(t["reference"] == MARQUEUR + "-0005" for t in rep["items"])
             and all(t["statut"] == "resolu" and t["criticite"] == "faible" for t in rep["items"]), statut)
    # Valeur attendue calculee avec le meme repli sans accent ni casse que le serveur, sur les tickets de la passe.
    with Session(engine) as s:
        concernes = s.exec(select(Ticket).where(Ticket.reference.startswith(MARQUEUR), Ticket.anonymise_le == None)  # noqa: E711
                           .order_by(Ticket.cree_le.desc(), Ticket.id.desc())).all()
    attendus = [t.id for t in concernes if all(m in fold(f"{t.reference} {t.titre}") for m in ("zzts", "volume", "14"))]
    statut, rep = appel("POST", "/tickets/recherche", {"q": "ZZTS VOLUME 14", "limit": 3, "offset": 1}, adm)
    ids_page = [t["id"] for t in (rep or {}).get("items", [])]
    verifier("recherche par terme : total, ordre et contenu de la page (decalage 1, 3 tickets)",
             statut == 200 and rep["total"] == len(attendus) and len(attendus) > 3 and ids_page == attendus[1:4],
             (statut, rep and rep.get("total"), len(attendus)))
    statut, rep = appel("POST", "/tickets/recherche", {"q": "zzts " + chr(0xC9) + "cran INCONNU", "limit": 5}, adm)
    verifier("recherche sans resultat : total 0, page vide", statut == 200 and rep["total"] == 0 and rep["items"] == [], (statut, rep))
    statut, rep = appel("GET", "/tickets/compteurs", jeton=adm)
    with Session(engine) as s:
        reference = compteurs_python(s, GLOBAL)
    verifier("GET /tickets/compteurs identique au calcul de reference", statut == 200 and rep == reference, (rep, reference))
    for role, nom in (("rh", "zzts_rh"), ("lecture", "zzts_lec")):
        jeton = connexion(nom, PW)
        for chemin in ("/tickets", "/tickets/compteurs"):
            statut, _ = appel("GET", chemin, jeton=jeton)
            verifier(f"{role} : GET {chemin} refuse (403)", statut == 403, statut)
        statut, _ = appel("POST", "/tickets/recherche", {}, jeton=jeton)
        verifier(f"{role} : POST /tickets/recherche refuse (403)", statut == 403, statut)
    statut, _ = appel("GET", "/tickets/compteurs")
    verifier("sans authentification : 401", statut == 401, statut)


def main():
    nettoyer()
    ent_a, ent_b = peupler()
    try:
        verifier_compteurs_et_page(ent_a, ent_b)
        verifier_api()
    finally:
        nettoyer()
    print(f"\n{'ECHEC' if echecs else 'OK'} : {echecs} test(s) en echec")
    sys.exit(1 if echecs else 0)


main()
