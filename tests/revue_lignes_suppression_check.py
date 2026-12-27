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

"""Lignes de revue d'un salarie supprime autrement que par la purge : effacees avec lui, sur tous les chemins.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/revue_lignes_suppression_check.py

Chemins : suppression a l'ecran (unitaire, en lot), par /v1 (unitaire, en lot) et annulation d'un import (ecran, /v1). La purge
RGPD efface aussi les lignes dont le salarie n'existe plus. Croisements avec une decision et la confirmation des retraits : une
transaction du test retient une ligne pour forcer l'ordre de depart. Au clic /v1, une ligne tenue ailleurs donne 409 sans attente.
Donnees fictives ZZRL (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (Application, Asset, Assignment, AssignmentAsset, AuditLog, ExternalLink,  # noqa: E402
                        ImportLot, RevueAcces, RevueLigne, Ticket, TicketNature, User, UserApplication)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TEST_PW = "Zz-Revue-Lignes-2026!"
VERROU_JOURNAL = 4_100_841
ORPHELIN = 2_000_000_000   # aucun salarie ne porte cet identifiant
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


def attendre_blocages(pid_bloquant, nombre, delai=20):
    """Vrai des que `nombre` requetes de la base attendent un verrou."""
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            if s.exec(text(
                "WITH RECURSIVE attentes AS ("
                " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                "), bloques(pid, bloquant) AS ("
                " SELECT pid, unnest(bloquants) FROM attentes"
                " UNION"
                " SELECT b.pid, unnest(a.bloquants) FROM bloques b"
                " JOIN attentes a ON a.pid = b.bloquant)"
                " SELECT count(DISTINCT pid) FROM bloques WHERE bloquant = :pid_bloquant"
            ), params={"pid_bloquant": pid_bloquant}).one()[0] >= nombre:
                return True
            s.rollback()
            time.sleep(0.05)
    return False


def preparer(tag, en_cours=False):
    """Salaries A, B (sans historique, donc supprimables) et C ; lignes de revue creees dans l'ordre B, C, A."""
    with Session(engine) as ses:
        salaries = {}
        for lettre in "abc":
            salaries[lettre] = User(matricule=f"ZZ-TEST-RL-{tag}-{lettre}", nom="FICTIF", prenom=f"ZZRL {lettre}")
            ses.add(salaries[lettre])
            ses.flush()
        revue = RevueAcces(titre=f"ZZRL revue {tag}", statut="en_cours" if en_cours else "cloturee", cree_par=ADMIN,
                           cloture_le=None if en_cours else datetime.utcnow(), perimetre={"entites": [], "applications": []})
        ses.add(revue)
        ses.flush()
        lignes = {}
        for lettre in "bca":
            lignes[lettre] = RevueLigne(revue_id=revue.id, user_id=salaries[lettre].id, application=f"ZZRL {tag}",
                                        matricule=salaries[lettre].matricule,
                                        decision="a_traiter" if en_cours else "a_retirer",
                                        retrait=None if en_cours else "a_faire")
            ses.add(lignes[lettre])
            ses.flush()
        ids = ({k: u.id for k, u in salaries.items()}, {k: l.id for k, l in lignes.items()}, revue.id)
        ses.commit()
    return ids


def fermer(revue_id):
    with Session(engine) as ses:
        revue = ses.get(RevueAcces, revue_id)
        revue.statut = "cloturee"
        ses.add(revue)
        ses.commit()


def restantes(lignes):
    with Session(engine) as ses:
        return "".join(sorted(k for k, i in lignes.items() if ses.get(RevueLigne, i) is not None))


def fiches(salaries):
    with Session(engine) as ses:
        return "".join(sorted(k for k, i in salaries.items() if ses.get(User, i) is not None))


def lot_import(salaries, lettres):
    with Session(engine) as ses:
        lot = ImportLot(kind="salaries", cree_par=ADMIN, nb_creees=len(lettres),
                        elements={"ids": {"salarie": [salaries[k] for k in lettres]}})
        ses.add(lot)
        ses.commit()
        return lot.id


def simuler(chemin, salaries, lettres):
    """Confirmation /v1 d'une suppression unitaire, en lot ou d'une annulation d'import."""
    methode, url, corps = {
        "unitaire": lambda: ("DELETE", f"/v1/salaries/{salaries[lettres[0]]}", None),
        "lot": lambda: ("POST", "/v1/salaries/suppression-lot", {"ids": [salaries[k] for k in lettres]}),
        "import": lambda: ("POST", f"/v1/import/lots/{lot_import(salaries, lettres)}/annuler", None),
    }[chemin]()
    s, r = call(methode, url + "?dry_run=true", corps, bearer=JETON, delegation=DELEGATION)
    if s != 200 or not r.get("confirmation"):
        show(f"v1 {chemin} : confirmation proposee", False, (s, r))
        return {"id": "0", "empreinte": "0"}
    return r["confirmation"]


def clic(conf):
    return call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=ADM)


def ecran(chemin, salaries, lettres, jeton=None):
    jeton = jeton or ADM
    if chemin == "unitaire":
        return call("DELETE", f"/users/{salaries[lettres[0]]}", bearer=jeton)
    if chemin == "lot":
        return call("POST", "/users/suppression-lot", {"ids": [salaries[k] for k in lettres], "simulation": False}, bearer=jeton)
    return call("POST", f"/import/lots/{lot_import(salaries, lettres)}/annuler", bearer=jeton)


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = b["access_token"]
s, r = call("POST", "/integrations/tokens", {"nom": "ZZRL Assistant", "source": "zzrl",
                                             "droits": ["salaries_suppression", "import_action", "rgpd_lecture"],
                                             "portee_globale": True, "jours": 1, "usage": "assistant",
                                             "roles_delegants": ["informatique"]}, bearer=ADM)
JETON, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=ADM)
DELEGATION = r["delegation"] if s == 201 else None

CHEMINS = (("unitaire", "a"), ("lot", "ab"), ("import", "ab"))


def attendu_apres(lettres):
    return "".join(k for k in "abc" if k not in lettres)


for chemin, lettres in CHEMINS:
    print(f"== Ecran, {chemin} ==")
    salaries, lignes, _ = preparer(f"e{chemin}")
    s, r = ecran(chemin, salaries, lettres)
    show(f"ecran {chemin} : suppression reussie", s in (200, 204) and fiches(salaries) == attendu_apres(lettres), (s, r))
    show(f"ecran {chemin} : lignes des salaries supprimes effacees, les autres gardees",
         restantes(lignes) == attendu_apres(lettres), restantes(lignes))

    print(f"== /v1, {chemin} ==")
    salaries, lignes, _ = preparer(f"v{chemin}")
    s, r = clic(simuler(chemin, salaries, lettres))
    show(f"v1 {chemin} : suppression reussie", s == 200 and fiches(salaries) == attendu_apres(lettres), (s, r))
    show(f"v1 {chemin} : lignes des salaries supprimes effacees, les autres gardees",
         restantes(lignes) == attendu_apres(lettres), restantes(lignes))

    print(f"== /v1, {chemin} : ligne tenue par une decision ou une confirmation ==")
    salaries, lignes, _ = preparer(f"t{chemin}")
    conf = simuler(chemin, salaries, lettres)
    with Session(engine) as retenue:
        retenue.execute(text("SELECT id FROM revue_lignes WHERE id = :i FOR UPDATE"), {"i": lignes["a"]})
        debut = time.monotonic()
        s, r = clic(conf)
        duree = time.monotonic() - debut
        show(f"v1 {chemin}, ligne tenue : 409 sans attendre", s == 409 and duree < 5, (s, r, duree))
        retenue.rollback()
    show(f"v1 {chemin}, ligne tenue : rien n'est supprime", (fiches(salaries), restantes(lignes)) == ("abc", "abc"),
         (fiches(salaries), restantes(lignes)))

print("== /v1, annulation d'un import d'affectations : le porteur n'est pas supprime ==")
salaries, lignes, _ = preparer("porteur")
with Session(engine) as ses:
    actif = Asset(identifiant_interne="ZZ-TEST-RL-porteur", marque="ZZRL", statut="affecte")
    remise = Assignment(user_id=salaries["b"], cree_par="import")
    ses.add(actif)
    ses.add(remise)
    ses.flush()
    ses.add(AssignmentAsset(assignment_id=remise.id, asset_id=actif.id))
    lot = ImportLot(kind="affectations", cree_par=ADMIN, nb_creees=1,
                    elements={"ids": {"affectation": [remise.id], "affectation_actif": [[remise.id, actif.id]]},
                              "statuts_actifs": {str(actif.id): "stock"}})
    ses.add(lot)
    ses.commit()
    lot_id, remise_id = lot.id, remise.id
s, r = call("POST", f"/v1/import/lots/{lot_id}/annuler?dry_run=true", bearer=JETON, delegation=DELEGATION)
show("porteur : confirmation proposee", s == 200 and bool(r.get("confirmation")), (s, r))
with Session(engine) as retenue:
    retenue.execute(text("SELECT id FROM revue_lignes WHERE id = :i FOR UPDATE"), {"i": lignes["b"]})
    s, r = clic(r["confirmation"])
    retenue.rollback()
with Session(engine) as ses:
    annulee = ses.get(Assignment, remise_id) is None
show("porteur : ligne de B tenue par une decision, l'annulation reussit", s == 200 and annulee, (s, r))
show("porteur : la ligne de B reste, B aussi", (fiches(salaries), restantes(lignes)) == ("abc", "abc"),
     (fiches(salaries), restantes(lignes)))

print("== /v1, annulation d'import : les tickets avant les lignes de revue ==")
salaries, lignes, _ = preparer("ordre")
with Session(engine) as ses:
    ticket = Ticket(reference="ZZRL-ORDRE", user_id=salaries["a"], nature_code=ses.exec(select(TicketNature.code)).first(),
                    titre="ZZRL ticket fictif", description="ZZRL", statut="en_cours")
    ses.add(ticket)
    ses.commit()
    ticket_id = ticket.id
conf = simuler("import", salaries, "a")
resultat = {}
fil = threading.Thread(target=lambda: resultat.update(r=clic(conf)))
with Session(engine) as retenue:
    retenue.execute(text("SELECT id FROM tickets WHERE id = :i FOR UPDATE"), {"i": ticket_id})
    pid_retenue = retenue.execute(text("SELECT pg_backend_pid()")).scalar()
    fil.start()
    bloque = attendre_blocages(pid_retenue, 1)
    libre = True
    with Session(engine) as temoin:
        try:
            temoin.execute(text("SELECT id FROM revue_lignes WHERE id = :i FOR UPDATE NOWAIT"), {"i": lignes["a"]})
        except DBAPIError:
            libre = False
    retenue.rollback()
fil.join(60)
show("ordre : en attente d'un ticket, la ligne de revue n'est pas encore prise", bloque and libre, (bloque, libre))
show("ordre : l'annulation reussit ensuite", resultat.get("r", (0,))[0] == 200 and restantes(lignes) == "bc",
     (resultat.get("r"), restantes(lignes)))

print("== /v1, suppression unitaire : les tickets avant les lignes de revue ==")
salaries, lignes, _ = preparer("ordre-unitaire")
with Session(engine) as ses:
    ticket = Ticket(reference="ZZRL-ORDRE-U", user_id=salaries["a"], nature_code=ses.exec(select(TicketNature.code)).first(),
                    titre="ZZRL ticket fictif", description="ZZRL", statut="en_cours")
    ses.add(ticket)
    ses.commit()
    ticket_id = ticket.id
conf = simuler("unitaire", salaries, "a")
resultat = {}
fil = threading.Thread(target=lambda: resultat.update(r=clic(conf)))
with Session(engine) as retenue:
    retenue.execute(text("SELECT id FROM tickets WHERE id = :i FOR UPDATE"), {"i": ticket_id})
    pid_retenue = retenue.execute(text("SELECT pg_backend_pid()")).scalar()
    fil.start()
    bloque = attendre_blocages(pid_retenue, 1)
    libre = True
    with Session(engine) as temoin:
        try:
            temoin.execute(text("SELECT id FROM revue_lignes WHERE id = :i FOR UPDATE NOWAIT"), {"i": lignes["a"]})
        except DBAPIError:
            libre = False
    retenue.rollback()
fil.join(60)
show("ordre unitaire : en attente d'un ticket, la ligne de revue n'est pas encore prise", bloque and libre, (bloque, libre))
show("ordre unitaire : la suppression reussit ensuite", resultat.get("r", (0,))[0] == 200 and restantes(lignes) == "bc",
     (resultat.get("r"), restantes(lignes)))

print("== Suppression refusee ==")
salaries, lignes, _ = preparer("refus")
with Session(engine) as ses:
    application = Application(nom="ZZRL application")
    ses.add(application)
    ses.flush()
    ses.add(UserApplication(user_id=salaries["b"], application_id=application.id))
    ses.commit()
s, r = ecran("unitaire", salaries, "b")
show("refus unitaire : 409", s == 409, (s, r))
show("refus unitaire : lignes intactes", restantes(lignes) == "abc", restantes(lignes))
s, r = ecran("lot", salaries, "ab")
show("lot avec un refus : seul A est supprime", s == 200 and r["supprimes"] == [salaries["a"]], (s, r))
show("lot avec un refus : les lignes du salarie refuse restent", restantes(lignes) == "bc", restantes(lignes))

print("== Validation en echec (journal occupe) ==")
for chemin, lettres in CHEMINS:
    salaries, lignes, _ = preparer(f"j{chemin}")
    with Session(engine) as journal:
        journal.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU_JOURNAL})
        s, r = ecran(chemin, salaries, lettres)
        journal.rollback()
    show(f"journal occupe, {chemin} : refus", s == 503, (s, r))
    show(f"journal occupe, {chemin} : fiches et lignes intactes", (fiches(salaries), restantes(lignes)) == ("abc", "abc"),
         (fiches(salaries), restantes(lignes)))

print("== Sans droit de suppression ==")
salaries, lignes, _ = preparer("droits")
call("POST", "/auth/accounts", {"username": "zz_revue_lignes", "password": TEST_PW, "role": "rh"}, bearer=ADM)
s, r = call("POST", "/auth/login", {"username": "zz_revue_lignes", "password": TEST_PW})
show("compte RH de test connecte", s == 200, s)
RH = r["access_token"] if s == 200 else None
for chemin, lettres in CHEMINS:
    s, _ = ecran(chemin, salaries, lettres, jeton=RH)
    show(f"compte RH, {chemin} : 403", s == 403, s)
show("compte RH : fiches et lignes intactes", (fiches(salaries), restantes(lignes)) == ("abc", "abc"))


def croiser(table, ligne_retenue, premier, second):
    """Retient une ligne, lance `premier` jusqu'a ce qu'il l'attende, puis `second` jusqu'a ce qu'il attende a son tour."""
    resultats = [None, None]
    fils = [threading.Thread(target=lambda rang=rang, appel=appel: resultats.__setitem__(rang, appel()))
            for rang, appel in enumerate((premier, second))]
    with Session(engine) as retenue:
        retenue.execute(text(f"SELECT id FROM {table} WHERE id = :i FOR UPDATE"), {"i": ligne_retenue})
        pid_retenue = retenue.execute(text("SELECT pg_backend_pid()")).scalar()
        fils[0].start()
        premier_bloque = attendre_blocages(pid_retenue, 1)
        fils[1].start()
        second_bloque = attendre_blocages(pid_retenue, 2)
        retenue.rollback()
    for fil in fils:
        fil.join(60)
    show("les deux appels se sont bien attendus", premier_bloque and second_bloque, (premier_bloque, second_bloque))
    return resultats


def lien_externe(salarie_id):
    with Session(engine) as ses:
        lien = ExternalLink(systeme="zzrl", objet="user", kikan_id=salarie_id, externe_id=f"zzrl-{salarie_id}")
        ses.add(lien)
        ses.commit()
        return lien.id


def confirmation(lignes):
    return call("POST", "/revues/retraits/confirmer", {"ids": list(lignes.values())}, bearer=ADM)


for chemin in ("lot", "import"):
    print(f"== Suppression ({chemin}) croisee avec la confirmation, qui passe d'abord ==")
    salaries, lignes, _ = preparer(f"c{chemin}")
    r_confirmation, r_suppression = croiser("revue_lignes", lignes["c"], lambda: confirmation(lignes),
                                            lambda: ecran(chemin, salaries, "ab"))
    show(f"confirmation puis {chemin} : les trois retraits confirmes", r_confirmation == (200, {"confirmes": 3}), r_confirmation)
    show(f"confirmation puis {chemin} : suppression reussie", r_suppression[0] == 200, r_suppression)
    show(f"confirmation puis {chemin} : seule la ligne de C reste", restantes(lignes) == "c", restantes(lignes))

print("== Suppression en lot, puis confirmation ==")
salaries, lignes, _ = preparer("cpuis")
r_suppression, r_confirmation = croiser("external_links", lien_externe(salaries["b"]),
                                        lambda: ecran("lot", salaries, "ab"), lambda: confirmation(lignes))
show("lot puis confirmation : suppression reussie", r_suppression[0] == 200, r_suppression)
show("lot puis confirmation : seule la ligne restante confirmee", r_confirmation == (200, {"confirmes": 1}), r_confirmation)


def decision(revue_id, lignes):
    return call("POST", f"/revues/{revue_id}/decisions", {"ids": [lignes["c"], lignes["a"]], "decision": "maintenu"},
                bearer=ADM)


print("== Decision, puis suppression ==")
salaries, lignes, revue_id = preparer("dabord", en_cours=True)
r_decision, r_suppression = croiser("revue_lignes", lignes["a"], lambda: decision(revue_id, lignes),
                                    lambda: ecran("unitaire", salaries, "a"))
show("decision puis suppression : les deux reussissent", (r_decision[0], r_suppression[0]) == (200, 204),
     (r_decision, r_suppression))
show("decision puis suppression : ligne de A effacee", restantes(lignes) == "bc", restantes(lignes))
fermer(revue_id)

print("== Suppression, puis decision ==")
salaries, lignes, revue_id = preparer("dapres", en_cours=True)
r_suppression, r_decision = croiser("external_links", lien_externe(salaries["a"]),
                                    lambda: ecran("unitaire", salaries, "a"), lambda: decision(revue_id, lignes))
show("suppression puis decision : suppression reussie", r_suppression[0] == 204, r_suppression)
show("suppression puis decision : 404 neutre", r_decision[0] == 404, r_decision)
fermer(revue_id)

print("== Purge RGPD et lignes deja orphelines ==")
salaries, lignes, revue_id = preparer("orph")
s, avant = call("GET", "/rgpd/purge-preview", bearer=ADM)
with Session(engine) as ses:
    for rang in (1, 2):
        ligne = RevueLigne(revue_id=revue_id, user_id=ORPHELIN + rang, application="ZZRL orpheline",
                           matricule=f"ZZ-TEST-RL-orph-{rang}", decision="a_retirer", retrait="a_faire")
        ses.add(ligne)
        ses.flush()
        lignes[f"o{rang}"] = ligne.id
    purgeable = User(matricule="ZZ-TEST-RL-orph-p", nom="FICTIF", prenom="ZZRL p", statut="sorti", date_sortie=date(2000, 1, 1))
    ses.add(purgeable)
    ses.commit()
    purgeable_id = purgeable.id
s, apres = call("GET", "/rgpd/purge-preview", bearer=ADM)
cle = "lignes_revue_orphelines_count"
show("apercu : les lignes orphelines sont comptees", apres.get(cle, 0) - avant.get(cle, 0) == 2, (avant.get(cle), apres.get(cle)))
s, v1 = call("GET", "/v1/rgpd/purge-preview", bearer=JETON, delegation=DELEGATION)
show("apercu /v1 : contrat inchange", s == 200 and cle not in v1, (s, v1))
s, r = call("POST", "/rgpd/purge", {"ids": []}, bearer=ADM)
show("ids=[] : les orphelines restent", s == 200 and restantes(lignes) == "abco1o2", restantes(lignes))
s, r = call("POST", "/rgpd/purge", {"ids": [purgeable_id]}, bearer=ADM)
show("purge : reussie", s == 200 and r["count"] == 1, (s, r))
show("purge : orphelines effacees, lignes des salaries existants intactes", restantes(lignes) == "abc", restantes(lignes))
with Session(engine) as ses:
    detail = ses.exec(select(AuditLog.detail).where(AuditLog.action == "rgpd_purge").order_by(AuditLog.id.desc())).first()
show("purge : la trace compte les orphelines, sans donnee personnelle",
     bool(re.fullmatch(r".*, [0-9]+ ligne\(s\) de revue orpheline\(s\)", detail or "")) and "ZZ" not in detail, detail)
s, apres = call("GET", "/rgpd/purge-preview", bearer=ADM)
show("apercu apres purge : plus d'orpheline", apres.get(cle) == 0, apres.get(cle))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
