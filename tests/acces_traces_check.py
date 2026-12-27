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
"""Journal des acces applicatifs changes en masse : import, annulation d'import, cloture de revue, retrait depuis Anomalies.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/acces_traces_check.py

Cas, a l'ecran et par /v1 : chaque changement est trace (salaries, application, acces avant et apres), en entrees de 200 salaries au
plus, une par etat precedent ; une operation simulee, refusee ou en echec ne laisse ni acces ni trace. Puis concurrence sur
PostgreSQL : l'etat trace est celui de la base au moment du changement, et ces operations ne s'interbloquent pas avec une
modification a l'ecran ni avec une suppression de salaries en lot.
Donnees fictives ZZTA (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import base64
import json
import os
import re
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

from app import acces_service, glpi, import_undo, revue_acces  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, Application, AuditLog, ImportLot, RevueAcces, RevueLigne, User,  # noqa: E402
                        UserApplication)
from app.routers import import_data  # noqa: E402
from app.scope import GLOBAL  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
NOTE = "zzta note confidentielle"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail else ""), flush=True)


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None, raw=None, ctype="application/json"):
    h = {"Content-Type": ctype}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    data = raw if raw is not None else json.dumps(payload).encode() if payload is not None else None
    try:
        r = urllib.request.urlopen(urllib.request.Request(B + path, data=data, method=method, headers=h), timeout=90)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def adm(method, path, payload=None):
    return call(method, path, payload, bearer=ADM)


def csv_acces(lignes):
    return ("matricule_utilisateur,application,acces,note\n"
            + "".join(f"{mat},{app},{acces},{NOTE}\n" for mat, app, acces in lignes)).encode()


def importer(lignes, options=""):
    bd = "----kikanZZTA"
    corps = (f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="acces.csv"\r\nContent-Type: text/csv\r\n\r\n'
             ).encode() + csv_acces(lignes) + f"\r\n--{bd}--\r\n".encode()
    return call("POST", "/import/acces_applicatifs" + options, raw=corps, bearer=ADM, ctype="multipart/form-data; boundary=" + bd)


def salaries(tag, nombre, **champs):
    """Salaries fictifs, par identifiant croissant : [(identifiant, matricule)]."""
    with Session(engine) as ses:
        lignes = []
        for i in range(nombre):
            u = User(matricule=f"ZZTA-{tag}-{i}", nom="FICTIF", prenom=f"ZZTA {i}", **champs)
            ses.add(u)
            ses.flush()
            lignes.append((u.id, u.matricule))
        ses.commit()
    return lignes


def application(tag):
    with Session(engine) as ses:
        app = Application(nom=f"ZZTA-{tag}")
        ses.add(app)
        ses.commit()
        return app.id, app.nom


def acces(user_id, app_id, accorde=True, note=None):
    with Session(engine) as ses:
        ligne = UserApplication(user_id=user_id, application_id=app_id, acces=accorde, note=note)
        ses.add(ligne)
        ses.commit()
        return ligne.id


def lus(ids):
    with Session(engine) as ses:
        return [getattr(ses.get(UserApplication, i), "acces", None) for i in ids]


def nb_acces(app_id):
    with Session(engine) as ses:
        return len(ses.exec(select(UserApplication.id).where(UserApplication.application_id == app_id)).all())


def max_audit():
    with Session(engine) as ses:
        return ses.exec(text("SELECT coalesce(max(id), 0) FROM audit_log")).one()[0]


def traces(debut, prefixe="acces_applicatif"):
    with Session(engine) as ses:
        return [a for a in ses.exec(select(AuditLog).where(AuditLog.id > debut).order_by(AuditLog.id)).all()
                if a.action.startswith(prefixe)]


def vues(debut):
    return [(a.action, a.target, a.detail) for a in traces(debut)]


def bloque(pid_bloquant, delai=20):
    """Vrai des qu'une requete de la base attend un verrou."""
    fin = time.monotonic() + delai
    with Session(engine) as ses:
        while time.monotonic() < fin:
            if ses.exec(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                             "AND datname = current_database() "
                             "AND :pid_bloquant = ANY(pg_blocking_pids(pid))"),
                             params={"pid_bloquant": pid_bloquant}).one()[0]:
                return True
            ses.rollback()
            time.sleep(0.05)
    return False


def interblocages():
    time.sleep(1.5)   # pg_stat_database est mis a jour avec un leger retard
    with Session(engine) as ses:
        return ses.exec(text("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")).one()[0]


def en_fond(fonction):
    resultat = {}
    fil = threading.Thread(target=lambda: resultat.update(r=fonction()))
    fil.start()
    return fil, resultat


def nouvelle_revue(app_id, decision="a_retirer"):
    """Revue en cours sur une application, toutes ses lignes decidees."""
    with Session(engine) as ses:
        for r in ses.exec(select(RevueAcces).where(RevueAcces.statut == "en_cours")).all():
            r.statut = "cloturee"
            ses.add(r)
        ses.commit()
    s, rev = adm("POST", "/revues", {"titre": "ZZTA revue", "entite_ids": [], "application_ids": [app_id]})
    if s != 201:
        return None
    with Session(engine) as ses:
        ids = ses.exec(select(RevueLigne.id).where(RevueLigne.revue_id == rev["id"])).all()
    if decision:
        adm("POST", f"/revues/{rev['id']}/decisions", {"ids": list(ids), "decision": decision})
    return rev["id"]


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = b["access_token"]

print("== Import : resume par application, 200 salaries au plus ==")
GENS = salaries("lot", 201)
A1, N1 = application("App-1")
A2, N2 = application("App-2")
LIGNES = [(mat, N1, "oui") for _, mat in reversed(GENS)] + [(GENS[0][1], N2, "non")]
debut = max_audit()
s, r = importer(LIGNES, "?dry_run=true")
show("simulation d'import : ni acces ni trace", s == 200 and nb_acces(A1) == 0 and vues(debut) == [], s)
s, r = importer(LIGNES + [("ZZTA-inconnu", N1, "oui")], "?strict=true")
show("import refuse (strict) : ni acces ni trace", s == 409 and nb_acces(A1) == 0 and vues(debut) == [], s)
s, r = importer(LIGNES)
LOT = r.get("lot_id") if s == 200 else None
lignes = traces(debut)
IDS = [i for i, _ in GENS]
attendu = [("acces_applicatif", f"imports/lot/{LOT}", f"cree, application {A1}, acces oui, salaries {' '.join(map(str, IDS[:200]))}, "
            "acces precedent aucun"),
           ("acces_applicatif", f"imports/lot/{LOT}", f"cree, application {A1}, acces oui, salarie {IDS[200]}, acces precedent aucun"),
           ("acces_applicatif", f"imports/lot/{LOT}", f"cree, application {A2}, acces non, salarie {IDS[0]}, acces precedent aucun")]
show("import de 201 salaries : 200 puis 1, et l'autre application a part, detail entier en base", vues(debut) == attendu,
     [len(d or "") for _, _, d in vues(debut)])
show("import : compte auteur, ni note ni matricule", lignes and all(a.actor == ADMIN and "confidentielle" not in a.detail
                                                                    and "ZZTA" not in a.detail for a in lignes))
s, journal = adm("GET", "/audit?action=acces_applicatif&limit=20")
show("journal lu par l'ecran : detail entier", s == 200 and attendu[0][2] in [x["detail"] for x in journal], s)

print("== Annulation d'import : etat reel avant suppression ==")
with Session(engine) as ses:
    par_salarie = {u.user_id: u.id for u in ses.exec(select(UserApplication).where(UserApplication.application_id == A1)).all()}
adm("POST", f"/users/{IDS[1]}/applications", {"application_id": A1, "acces": False, "note": NOTE})
adm("DELETE", f"/user-applications/{par_salarie.get(IDS[2], 0)}")
debut = max_audit()
s, r = adm("POST", f"/import/lots/{LOT}/annuler")
restants = [i for i in IDS if i not in (IDS[1], IDS[2])]
attendu = [("acces_applicatif_retrait", f"imports/lot/{LOT}", d) for d in (
    f"supprime, application {A1}, acces aucun, salarie {IDS[1]}, acces precedent non",
    f"supprime, application {A1}, acces aucun, salaries {' '.join(map(str, restants))}, acces precedent oui",
    f"supprime, application {A2}, acces aucun, salarie {IDS[0]}, acces precedent non")]
show("annulation : une entree par etat precedent, l'acces deja retire n'y est pas", s == 200 and vues(debut) == attendu
     and nb_acces(A1) == 0, (s, r, [d[:90] for _, _, d in vues(debut)]))
debut = max_audit()
s, r = adm("POST", f"/import/lots/{LOT}/annuler")
show("seconde annulation refusee : aucune trace", s == 409 and vues(debut) == [], s)

print("== Cloture de revue ==")
A3, N3 = application("App-3")
U = salaries("rev", 3)
L3 = [acces(i, A3, note=NOTE) for i, _ in U]
RID = nouvelle_revue(A3, None)
debut = max_audit()
s, _ = adm("POST", f"/revues/{RID}/cloturer")
show("cloture refusee (lignes a traiter) : aucune trace", s == 409 and vues(debut) == [] and lus(L3) == [True] * 3, s)
RID = nouvelle_revue(A3)
adm("POST", f"/users/{U[0][0]}/applications", {"application_id": A3, "acces": False, "note": NOTE})   # deja retire a l'ecran
debut = max_audit()
s, r = adm("POST", f"/revues/{RID}/cloturer")
show("cloture : seuls les acces reellement passes a non sont traces", s == 200 and r["acces_retires"] == 2 and vues(debut) == [
    ("acces_applicatif", f"revue/{RID}", f"modifie, application {A3}, acces non, salaries {U[1][0]} {U[2][0]}, acces precedent oui")],
     (s, r, vues(debut)))

print("== Retrait depuis Anomalies ==")
A4, N4 = application("App-4")
S = salaries("ano", 3, statut="sorti", date_sortie=date(2020, 1, 1))
L4 = [acces(i, A4) for i, _ in S]
debut = max_audit()
s, _ = adm("POST", "/revues/anomalies/retirer", {"ids": [*L4, 99999999]})
show("retrait refuse (acces inconnu) : aucune trace", s == 404 and vues(debut) == [] and lus(L4) == [True] * 3, s)
s, r = adm("POST", "/revues/anomalies/retirer", {"ids": L4[:2]})
show("retrait a l'ecran : trace groupee", s == 200 and vues(debut) == [
    ("acces_applicatif", "revues/anomalies", f"modifie, application {A4}, acces non, salaries {S[0][0]} {S[1][0]}, acces precedent oui")],
     (s, r, vues(debut)))
debut = max_audit()
s, r = adm("POST", "/revues/anomalies/retirer", {"ids": L4[:1]})
show("acces deja retire : rien ecrit, aucune trace", s == 200 and r["retires"] == [] and vues(debut) == [], (s, r))

print("== Par /v1 (clic de la confirmation) ==")
s, r = call("POST", "/integrations/tokens", {"nom": "ZZTA Assistant", "source": "zzta", "portee_globale": True, "jours": 1,
                                             "droits": ["import_action", "revues_action", "parametrage_ecriture"], "usage": "assistant",
                                             "roles_delegants": ["informatique"]}, bearer=ADM)
JETON, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=ADM)
DELEGATION = r["delegation"] if s == 201 else None


def simuler(chemin, corps=None):
    s, r = call("POST", chemin + "?dry_run=true", corps, bearer=JETON, delegation=DELEGATION)
    conf = r.get("confirmation") if s == 200 else None
    if conf is None:
        show(f"v1 : confirmation proposee ({chemin})", False, (s, r))
    return conf


def cliquer(conf, geste="valider"):
    if conf is None:
        return 0, None
    return call("POST", f"/confirmations/{conf['id']}/{geste}", {"empreinte": conf["empreinte"]} if geste == "valider" else {},
                cookie=ADM)


def identites(debut):
    return {(a.actor, a.confirme_par) for a in traces(debut)}


A5, N5 = application("App-5")
V = salaries("v1", 3)
FICHIER = {"fichier": base64.b64encode(csv_acces([(mat, N5, "oui") for _, mat in V])).decode(), "strict": False}
debut = max_audit()
conf = simuler("/v1/import/acces_applicatifs", FICHIER)
s, _ = cliquer(conf, "refuser")
show("v1 : import simule puis refuse par la personne : ni acces ni trace", s == 200 and nb_acces(A5) == 0 and vues(debut) == [], s)
conf = simuler("/v1/import/acces_applicatifs", FICHIER)
if conf:
    with Session(engine) as ses:
        ses.execute(text("UPDATE confirmations SET expire_le = now() - interval '1 day' WHERE id = :i"), {"i": conf["id"]})
        ses.commit()
s, _ = cliquer(conf)
show("v1 : confirmation expiree : ni acces ni trace", s == 410 and nb_acces(A5) == 0 and vues(debut) == [], s)
conf = simuler("/v1/import/acces_applicatifs", FICHIER)
CONCURRENT = acces(V[0][0], A5)
s, _ = cliquer(conf)
show("v1 : situation changee avant le clic (409) : aucun acces importe, aucune trace", s == 409 and nb_acces(A5) == 1
     and vues(debut) == [], (s, vues(debut)))
adm("DELETE", f"/user-applications/{CONCURRENT}")
conf = simuler("/v1/import/acces_applicatifs", FICHIER)
debut = max_audit()
s, r = cliquer(conf)
LOT = r["reference"] if s == 200 else None
show("v1 : import au clic, trace au nom du jeton et de la personne", s == 200 and vues(debut) == [
    ("acces_applicatif", f"imports/lot/{LOT}", f"cree, application {A5}, acces oui, salaries {' '.join(str(i) for i, _ in V)}, "
     f"acces precedent aucun jeton={TID}")] and identites(debut) == {("api:ZZTA Assistant", ADMIN)}, (s, vues(debut), identites(debut)))
conf = simuler(f"/v1/import/lots/{LOT}/annuler")
debut = max_audit()
s, r = cliquer(conf)
show("v1 : annulation au clic tracee de meme", s == 200 and [d for _, _, d in vues(debut)] == [
    f"supprime, application {A5}, acces aucun, salaries {' '.join(str(i) for i, _ in V)}, acces precedent oui jeton={TID}"]
     and identites(debut) == {("api:ZZTA Assistant", ADMIN)}, (s, vues(debut), identites(debut)))
conf = simuler("/v1/revues/anomalies/retirer", {"acces_ids": L4[2:]})
debut = max_audit()
s, r = cliquer(conf)
show("v1 : retrait d'anomalie au clic trace de meme", s == 200 and vues(debut) == [
    ("acces_applicatif", "revues/anomalies", f"modifie, application {A4}, acces non, salarie {S[2][0]}, acces precedent oui jeton={TID}")]
     and identites(debut) == {("api:ZZTA Assistant", ADMIN)}, (s, vues(debut), identites(debut)))

print("== Journal indisponible : ni changement ni trace ==")


def journal_en_panne(nom, operation, etat):
    """Chaque ecriture est dans la transaction de sa trace : si la trace echoue, rien ne change."""
    def panne(*_args, **_kw):
        raise RuntimeError("panne simulee du journal")

    avant, debut = etat(), max_audit()
    reelle, acces_service.ecrire_lot_dans_session = acces_service.ecrire_lot_dans_session, panne
    leve = False
    try:
        with Session(engine) as ses:
            compte = ses.exec(select(Account).where(Account.username == ADMIN)).one()
            operation(ses, compte)
    except RuntimeError:
        leve = True
    finally:
        acces_service.ecrire_lot_dans_session = reelle
    show(f"{nom} : panne du journal -> rien ne change", leve and etat() == avant and vues(debut) == [], (leve, avant, etat()))


A6, N6 = application("App-6")
P = salaries("pan", 2, statut="sorti", date_sortie=date(2020, 1, 1))
CONTENU = csv_acces([(mat, N6, "oui") for _, mat in P])
journal_en_panne("import", lambda ses, c: import_data._importer("acces_applicatifs", CONTENU, False, False, None, ses, c, GLOBAL),
                 lambda: nb_acces(A6))
s, r = importer([(mat, N6, "oui") for _, mat in P])
LOT = r["lot_id"] if s == 200 else 0
with Session(engine) as ses:
    L6 = list(ses.exec(select(UserApplication.id).where(UserApplication.application_id == A6)).all())
journal_en_panne("annulation d'import", lambda ses, c: import_undo.annuler(ses, ses.get(ImportLot, LOT), c.username), lambda: lus(L6))
journal_en_panne("retrait depuis Anomalies", lambda ses, c: revue_acces.retirer_anomalies(ses, c, L6), lambda: lus(L6))
RID = nouvelle_revue(A6)
journal_en_panne("cloture de revue", lambda ses, c: revue_acces.cloturer(ses, c, ses.get(RevueAcces, RID), lambda: None), lambda: lus(L6))

print("== Concurrence : l'etat trace est celui de la base au moment du changement ==")
A7, N7 = application("App-7")
C = salaries("con", 2)
FIN = "UPDATE user_applications SET acces = false WHERE id = :i"


def pendant_une_modification(nom, acces_id, operation, attendu, statut=200):
    """Une modification a l'ecran, pas encore validee, tient l'acces : l'operation l'attend, puis trace l'etat reel ou refuse."""
    debut = max_audit()
    with Session(engine) as ecran:
        ecran.execute(text(FIN), {"i": acces_id})
        pid_ecran = ecran.execute(text("SELECT pg_backend_pid()")).scalar()
        fil, res = en_fond(operation)
        attend = bloque(pid_ecran)
        ecran.commit()
    fil.join(60)
    s, r = res.get("r", (0, None))
    show(f"{nom} : attend la modification en cours, puis {'trace l etat reel' if attendu else 'refuse sans trace'}", attend and s == statut
         and [d for _, _, d in vues(debut)] == attendu, (attend, s, r, vues(debut)))


s, r = importer([(mat, N7, "oui") for _, mat in C])
LOT = r["lot_id"] if s == 200 else 0
with Session(engine) as ses:
    L7 = [ses.exec(select(UserApplication.id).where(UserApplication.user_id == i, UserApplication.application_id == A7)).one()
          for i, _ in C]
RID = nouvelle_revue(A7)
pendant_une_modification("cloture", L7[0], lambda: adm("POST", f"/revues/{RID}/cloturer"), [], statut=409)
show("cloture refusee (409) : l'autre acces n'est pas retire", lus(L7) == [False, True], lus(L7))
debut = max_audit()
s, r = adm("POST", f"/revues/{RID}/cloturer")
show("cloture relancee : seul l'acces encore actif est retire et trace", s == 200 and [d for _, _, d in vues(debut)] == [
    f"modifie, application {A7}, acces non, salarie {C[1][0]}, acces precedent oui"], (s, r, vues(debut)))
with Session(engine) as ses:
    ses.execute(text("UPDATE user_applications SET acces = true WHERE application_id = :a"), {"a": A7})
    ses.commit()
pendant_une_modification("annulation d'import", L7[0], lambda: adm("POST", f"/import/lots/{LOT}/annuler"),
                         [f"supprime, application {A7}, acces aucun, salarie {C[0][0]}, acces precedent non",
                          f"supprime, application {A7}, acces aucun, salarie {C[1][0]}, acces precedent oui"])

debut = max_audit()
with Session(engine) as ecran:   # attribution a l'ecran : le salarie d'abord, puis son acces
    ecran.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": C[0][0]})
    ecran.add(UserApplication(user_id=C[0][0], application_id=A7))
    ecran.flush()
    pid_ecran = ecran.execute(text("SELECT pg_backend_pid()")).scalar()
    fil, res = en_fond(lambda: importer([(mat, N7, "oui") for _, mat in C]))
    attend = bloque(pid_ecran)
    ecran.commit()
fil.join(60)
s, r = res.get("r", (0, None))
show("import : attend l'attribution en cours, ne la double pas et ne la trace pas", attend and s == 200 and r["imported"] == 1
     and nb_acces(A7) == 2 and [d for _, _, d in vues(debut)] == [
         f"cree, application {A7}, acces oui, salarie {C[1][0]}, acces precedent aucun"], (attend, s, nb_acces(A7), vues(debut)))

print("== Interblocages ==")
D = salaries("ver", 2)
A8, N8 = application("App-8")
with Session(engine) as ticket:   # cle etrangere d'un ticket en cours de creation : l'import ne l'attend pas
    ticket.execute(text("SELECT id FROM users WHERE id = :i FOR KEY SHARE"), {"i": D[0][0]})
    fil, res = en_fond(lambda: importer([(D[0][1], N8, "oui")]))
    fil.join(15)
    libre = not fil.is_alive()
    ticket.commit()
fil.join(60)
show("import : une creation de ticket en cours ne le bloque pas", libre and res.get("r", (0,))[0] == 200, (libre, res))
conf = simuler("/v1/import/acces_applicatifs", {"strict": False, "fichier": base64.b64encode(
    csv_acces([(D[1][1], N8, "oui")])).decode()})
debut = max_audit()
with Session(engine) as ecran:   # la ligne Confirmation est deja tenue par le clic : il refuse au lieu d'attendre le salarie
    ecran.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": D[1][0]})
    fil, res = en_fond(lambda: cliquer(conf))
    fil.join(15)
    libre = not fil.is_alive()
    ecran.commit()
fil.join(60)
show("v1 : import au clic pendant une modification du salarie : refus 409 immediat, ni acces ni trace",
     libre and res.get("r", (0,))[0] == 409 and nb_acces(A8) == 1 and vues(debut) == [], (libre, res))
avant = interblocages()
erreur = None
with Session(engine) as lot:   # ordre d'une suppression en lot : salaries par identifiant ; le fichier importe est en sens inverse
    lot.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": D[0][0]})
    pid_lot = lot.execute(text("SELECT pg_backend_pid()")).scalar()
    fil, res = en_fond(lambda: importer([(mat, N8, "oui") for _, mat in reversed(D)]))
    attend = bloque(pid_lot)
    try:
        lot.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": D[1][0]})
        lot.commit()
    except DBAPIError as exc:
        erreur = getattr(exc.orig, "pgcode", None) or "erreur"
        lot.rollback()
fil.join(60)
show("import contre suppression en lot : l'import attend sans tenir de salarie", attend and erreur is None
     and res.get("r", (0,))[0] == 200, (attend, erreur, res.get("r", (0,))[0]))


def ordre_physique_inverse(gens):
    """Le premier salarie est range apres le second : une mise a jour en masse sans ordre prendrait le second d'abord.
    La table (et ses index) est reecrite par identifiant decroissant : la place ne depend plus de l'espace libre."""
    with engine.begin() as c:
        c.execute(text("CREATE INDEX zz_ordre_inverse ON users (id DESC)"))
        c.execute(text("CLUSTER users USING zz_ordre_inverse"))
        c.execute(text("DROP INDEX zz_ordre_inverse"))
    with Session(engine) as ses:
        if not ses.execute(text("SELECT a.ctid > b.ctid FROM users a, users b WHERE a.id = :a AND b.id = :b"),
                           {"a": gens[0][0], "b": gens[1][0]}).scalar_one():
            show("preparation : ordre physique inverse", False)


def pendant_un_import(nom, gens, operation, reussie=lambda r: r[0] == 200):
    """L'import prend ses salaries par identifiant : une operation qui en change plusieurs doit suivre le meme ordre."""
    avant, erreur = interblocages(), None
    with Session(engine) as imp:
        verrou = text("SELECT id FROM users WHERE id = :i FOR NO KEY UPDATE")
        imp.execute(verrou, {"i": gens[0][0]})
        pid_imp = imp.execute(text("SELECT pg_backend_pid()")).scalar()
        fil, res = en_fond(operation)
        attend = bloque(pid_imp)
        try:
            imp.execute(verrou, {"i": gens[1][0]})
            imp.commit()
        except DBAPIError as exc:
            erreur = getattr(exc.orig, "pgcode", None) or "erreur"
            imp.rollback()
    fil.join(60)
    show(f"import contre {nom} : l'un attend l'autre, aucun interblocage", attend and erreur is None
         and reussie(res.get("r", (0, None))) and interblocages() == avant, (attend, erreur, res))


s, r = adm("POST", "/parametres/services", {"nom": "ZZTA-srv", "actif": True})
SID = r["id"]
G = salaries("srv", 2, service="ZZTA-srv")
ordre_physique_inverse(G)
pendant_un_import("renommage d'un service a l'ecran", G,
                  lambda: adm("PUT", f"/parametres/services/{SID}", {"nom": "ZZTA-srv-bis", "actif": True}))
s, conf = call("PUT", f"/v1/parametres/services/{SID}?dry_run=true", {"nom": "ZZTA-srv-ter", "actif": True}, bearer=JETON,
               delegation=DELEGATION)
ordre_physique_inverse(G)
pendant_un_import("renommage d'un service par /v1", G, lambda: cliquer(conf["confirmation"]) if s == 200 else (s, conf))
with Session(engine) as ses:
    noms = {ses.get(User, i).service for i, _ in G}
show("renommages : les deux salaries suivent", noms == {"ZZTA-srv-ter"}, noms)

s, poste = adm("POST", "/parametres/postes", {"code": "ZZTA-P1", "libelle": "ZZTA poste"})
G = salaries("pos", 2, code_poste="ZZTA-P1")
ordre_physique_inverse(G)
pendant_un_import("changement du code d'un poste a l'ecran", G,
                  lambda: adm("PUT", f"/parametres/postes/{poste['id']}/code", {"code": "ZZTA-P2", "salaries": 2}))

s, r = call("POST", "/integrations/tokens", {"nom": "ZZTA Outil", "source": "zztaoutil", "portee_globale": True, "jours": 1,
                                             "droits": ["users_ecriture"], "usage": "outil"}, bearer=ADM)
OUTIL = r["jeton"] if s == 201 else None
G = salaries("lot-v1", 2)
FICHES = [{"id_externe": mat, "matricule": mat, "email": f"{mat.lower()}@exemple.test"} for _, mat in reversed(G)]
pendant_un_import("lot de salaries /v1", G, lambda: call("POST", "/v1/users/_batch", {"items": FICHES}, bearer=OUTIL),
                  lambda r: r[0] == 200 and [x["resultat"] for x in r[1]["resultats"]] == ["lie", "lie"])
G = salaries("glpi", 2)


def importer_glpi():
    fiches = {mat: {"externe_id": mat, "matricule": mat, "email": f"{mat.lower()}@exemple.test", "entite_id": None}
              for _, mat in reversed(G)}
    config = glpi.GlpiConfig(True, "", True, [], [], {}, None, 0, {}, "")
    with Session(engine) as ses:
        return glpi.import_apply(ses, config, glpi.Snapshot(users=fiches), [], [{"externe_id": mat} for mat in fiches])


pendant_un_import("import GLPI", G, importer_glpi,
                  lambda r: isinstance(r, dict) and [x["resultat"] for x in r["resultats"]] == ["lie", "lie"])


def pendant_une_suppression(nom, user_id, operation):
    """Le salarie (et ses acces) disparait pendant que l'ecran attend son verrou."""
    debut = max_audit()
    with Session(engine) as ses:
        ses.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": user_id})
        pid_ses = ses.execute(text("SELECT pg_backend_pid()")).scalar()
        fil, res = en_fond(operation)
        attend = bloque(pid_ses)
        ses.execute(text("DELETE FROM user_applications WHERE user_id = :i"), {"i": user_id})
        ses.execute(text("DELETE FROM users WHERE id = :i"), {"i": user_id})
        ses.commit()
    fil.join(60)
    show(f"ecran : {nom} d'un salarie supprime pendant l'attente -> 404, aucune trace",
         attend and res.get("r", (0,))[0] == 404 and vues(debut) == [], (attend, res))


F = salaries("dis", 2)
RETRAIT = acces(F[1][0], A8)
pendant_une_suppression("attribution", F[0][0],
                        lambda: adm("POST", f"/users/{F[0][0]}/applications", {"application_id": A8, "acces": True}))
pendant_une_suppression("retrait", F[1][0], lambda: adm("DELETE", f"/user-applications/{RETRAIT}"))
s, r = importer([("ZZTA-inconnu", N8, "oui")] * 200 + [("ZZTA-\x00nul", N8, "oui")])
show("import : caractere nul loin dans le fichier -> fichier refuse, pas d'erreur 500", s == 400, (s, r))
A9, N9 = application("App-9")
E = salaries("mel", 30)
STATUTS, ARRET = {}, threading.Event()


def noter(nom, statut):
    compte = STATUTS.setdefault(nom, {})   # un seul fil par nom
    compte[statut] = compte.get(statut, 0) + 1
    return statut


def boucle(operation):
    def tourner():
        while not ARRET.is_set():
            operation()
    return tourner


def cycle_import():
    s, r = importer([(mat, N9, "oui") for _, mat in reversed(E)])
    if noter("import", s) == 200 and r.get("lot_id"):
        noter("annulation", adm("POST", f"/import/lots/{r['lot_id']}/annuler")[0])


def cycle_revue():
    rid = nouvelle_revue(A9)
    if rid:
        noter("cloture", adm("POST", f"/revues/{rid}/cloturer")[0])


rang = iter(range(10 ** 9))
FILS = [threading.Thread(target=boucle(f)) for f in (
    cycle_import, cycle_revue,
    lambda: noter("ecran", adm("POST", f"/users/{E[next(rang) % 30][0]}/applications",
                               {"application_id": A9, "acces": next(rang) % 3 > 0})[0]),
    lambda: noter("suppression", adm("POST", "/users/suppression-lot", {"ids": [i for i, _ in E[::3]], "simulation": False})[0]))]
for f in FILS:
    f.start()
time.sleep(20)
ARRET.set()
for f in FILS:
    f.join(90)
print("     statuts :", STATUTS)
show("import, annulation, cloture, ecran et suppression en lot ensemble : chacun aboutit, aucune erreur 500",
     len(STATUTS) == 5 and all(200 in c or 201 in c for c in STATUTS.values())
     and not [s for c in STATUTS.values() for s in c if s == 0 or s >= 500], STATUTS)
show("aucun interblocage compte par PostgreSQL", interblocages() == avant, (avant, interblocages()))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
