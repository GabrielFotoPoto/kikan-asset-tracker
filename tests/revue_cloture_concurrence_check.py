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

"""Revue des droits d'acces : la cloture face aux decisions, aux acces et aux salaries modifies en meme temps.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/revue_cloture_concurrence_check.py

Deterministe : le test tient lui-meme le verrou de la revue dans une transaction qui la clot, lance la requete concurrente, attend
qu'elle soit bloquee (pg_stat_activity), puis valide. Cas : une decision arrivee pendant la cloture est refusee (409), jamais
enregistree dans une revue scellee ; une seconde cloture simultanee est refusee (409), sans second audit.
Ensuite la cloture tourne dans ce processus, avec un depot du PDF que le test ralentit ou fait echouer, face aux requetes de l'API :
acces, decision, salarie (acces maintenu compris), auteur, entite ou modele de PDF modifies pendant la cloture, deux clotures
simultanees, stockage lent ou en panne, compte sans droit. Le nombre de requetes sous verrou ne depend pas du nombre de lignes.
Cree une entite, une application, un salarie et des revues marques ZZRC (nettoyage : tests/cleanup_test_data.sql). Donnees
fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, "/app")

from fastapi import HTTPException, Request  # noqa: E402
from fastapi.security import HTTPAuthorizationCredentials  # noqa: E402
from sqlalchemy import event, text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import acces_service, appsettings, auth, filestore, pdf_template, revue_acces  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import (  # noqa: E402
    Account, Application, AuditLog, Entite, PurgeDocument, RevueAcces, RevueLigne, Role, User, UserApplication,
)
from app.routers import revues  # noqa: E402
from app.scope import GLOBAL  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, jeton=None):
    h = {"Content-Type": "application/json", "Authorization": "Bearer " + (jeton or ADM)}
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


def en_arriere_plan(method, path, payload=None, jeton=None):
    resultat = {}

    def go():
        resultat["r"] = call(method, path, payload, jeton)

    fil = threading.Thread(target=go)
    fil.start()
    return fil, resultat


def attendre_blocage(pid_bloquant, delai=20):
    """Vrai des qu'une requete de la base attend un verrou (la requete concurrente est arretee au point voulu)."""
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
        pid_verrou = verrou.execute(text("SELECT pg_backend_pid()")).scalar()
        fil, res = en_arriere_plan(*requete)
        bloquee = attendre_blocage(pid_verrou)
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


DEPOSER = revue_acces.store_document


def preparer(nom, nb=1, decision="a_retirer", **champs):
    """Une application, `nb` salaries qui y ont acces, et une revue dont toutes les lignes ont la meme `decision`. Les acces sont crees dans
    l'ordre inverse des salaries : parcourir les salaries ou les acces par identifiant donne deux ordres opposes."""
    with Session(engine) as s:
        app = Application(nom=f"ZZRC-{nom}")
        revue = RevueAcces(titre=f"ZZRC {nom}", cree_par="zzrc", perimetre={"entites": [], "applications": []})
        salaries = [User(matricule=f"ZZ-TEST-RC-{nom}-{i}", nom="FICTIF", prenom="ZZRC", **champs) for i in range(nb)]
        s.add_all([app, revue])
        for u in salaries:
            s.add(u)
            s.flush()
        acces, lignes = {}, []
        for u in reversed(salaries):
            ua = UserApplication(user_id=u.id, application_id=app.id, acces=True, note="essai")
            s.add(ua)
            s.flush()
            acces[u.id] = ua.id
            ligne = RevueLigne(revue_id=revue.id, user_id=u.id, user_application_id=ua.id, matricule=u.matricule, application=app.nom,
                               entite_id=u.entite_id, decision=decision, decide_par="zzrc", decide_le=datetime.utcnow())
            s.add(ligne)
            s.flush()
            lignes.append(ligne.id)
        cas = SimpleNamespace(app=app.id, revue=revue.id, salaries=[u.id for u in salaries], acces=[acces[u.id] for u in salaries],
                              lignes=lignes)
        s.commit()
    return cas


def appeler_la_route(session, revue_id, jeton):
    """La route de cloture avec ses vraies dependances, dans ce processus : le compte et sa revalidation viennent du jeton."""
    cred = HTTPAuthorizationCredentials(scheme="Bearer", credentials=jeton)
    requete = Request({"type": "http", "method": "POST", "path": f"/revues/{revue_id}/cloturer", "query_string": b"", "headers": []})
    compte = auth.get_current_account(requete, cred, session)
    return revues.post_cloturer(revue_id, session, compte, auth.revalidation(revues.PEUT_CLOTURER)(requete, cred, session))


def cloturer(cas, deposer=DEPOSER, commit=None, jeton=None):
    """Cloture dans ce processus (statut lu comme une reponse HTTP). `deposer` remplace le depot du PDF, `commit` la validation."""
    depots = []

    def depot(key, data, meta=None):
        depots.append(deposer(key, data, meta))
        return depots[-1]

    revue_acces.store_document = depot
    with Session(engine) as s:
        if commit:
            s.commit = lambda: commit(s)
        try:
            statut, corps = 200, appeler_la_route(s, cas.revue, jeton or ADM)
        except HTTPException as exc:
            statut, corps = exc.status_code, exc.detail
        except Exception as exc:  # noqa: BLE001 - l'API repondrait 500
            statut, corps = 500, f"{type(exc).__name__} {getattr(getattr(exc, 'orig', None), 'pgcode', '')}"
        finally:
            revue_acces.store_document = DEPOSER
    return SimpleNamespace(statut=statut, corps=corps, depots=depots)


def cloturer_pendant(cas, action, deposer=DEPOSER, jeton=None):
    """Lance `action` pendant le depot du PDF. `libre` : elle a abouti avant la fin du depot, donc sans attendre la cloture."""
    fait = {}

    def depot(key, data, meta=None):
        fil = threading.Thread(target=lambda: fait.update(r=action()))
        fil.start()
        fil.join(8)
        fait.update(libre=not fil.is_alive(), fil=fil)
        return deposer(key, data, meta)

    res = cloturer(cas, depot, jeton=jeton)
    if "fil" in fait:
        fait["fil"].join(60)
    res.libre, res.action = fait.get("libre"), fait.get("r")
    return res


def cloturer_en_attente(cas, transaction):
    """`transaction` ecrit sans valider ; la cloture part et attend ; `transaction` se termine (suite facultative), puis valide."""
    res, erreur = {}, None
    fil = threading.Thread(target=lambda: res.update(r=cloturer(cas)))
    with Session(engine) as s:
        suite = transaction(s)
        s.flush()
        pid_bloquant = s.execute(text("SELECT pg_backend_pid()")).scalar()
        fil.start()
        bloquee = attendre_blocage(pid_bloquant)
        try:
            if suite:
                suite()
            s.commit()
        except DBAPIError as exc:
            erreur = getattr(exc.orig, "pgcode", None) or "erreur"
            s.rollback()
    fil.join(60)
    r = res["r"]
    r.bloquee, r.erreur = bloquee, erreur
    return r


def cloturer_puis(cas, action):
    """`action` arrive quand la cloture tient tous ses verrous, juste avant de valider : elle doit attendre, puis aboutir."""
    fait = {}

    def valider_plus_tard(session):
        del session.commit
        pid_bloquant = session.execute(text("SELECT pg_backend_pid()")).scalar()
        fait["fil"] = threading.Thread(target=lambda: fait.update(r=action()))
        fait["fil"].start()
        fait["bloquee"] = attendre_blocage(pid_bloquant, 6)
        session.commit()

    res = cloturer(cas, commit=valider_plus_tard)
    fait["fil"].join(60)
    res.bloquee, res.action = fait["bloquee"], fait["r"]
    return res


def existe(reference):
    try:
        return bool(filestore.read_document(reference))
    except filestore.StorageError:
        return False


def etat(cas):
    """Ce que la base dit de la revue et des acces vises (None : ligne supprimee)."""
    with Session(engine) as s:
        r = s.get(RevueAcces, cas.revue)
        acces = [s.get(UserApplication, i) for i in cas.acces]
        lignes = [s.get(RevueLigne, i) for i in cas.lignes]
        return SimpleNamespace(statut=r.statut, ref=r.rapport_ref, empreinte=r.rapport_empreinte,
                               acces=[a and (a.acces, a.note) for a in acces], lignes=[l and (l.decision, l.retrait) for l in lignes])


def rien_ecrit(cas, res):
    """Revue toujours ouverte, sans rapport, sans retrait a faire, et le PDF de la tentative retire du stockage."""
    e = etat(cas)
    return (e.statut == "en_cours" and e.ref is None and e.empreinte is None and all(l is None or l[1] is None for l in e.lignes)
            and not any(existe(ref) for ref in res.depots))


def rapport_conforme(cas):
    e = etat(cas)
    return e.statut == "cloturee" and existe(e.ref) and filestore.sha256_hex(filestore.read_document(e.ref)) == e.empreinte


def interblocages():
    with Session(engine) as s:
        return s.exec(text("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")).one()[0]


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")
INTERBLOCAGES_AVANT = interblocages()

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

print("== Acces modifie ou retire en meme temps ==")


def ecrire_acces(cas, **voulu):
    def transaction(s):
        acces_service.attribuer(s, GLOBAL, s.get(User, cas.salaries[0]), cas.app, voulu["acces"], voulu["note"],
                                profil="informatique", par="zzrc")
    return transaction


def retirer_acces(cas):
    def transaction(s):
        acces_service.retirer(s, GLOBAL, cas.acces[0], profil="informatique")
    return transaction


CAS = preparer("modifie")
r = cloturer_en_attente(CAS, ecrire_acces(CAS, acces=True, note="note modifiee"))
show("acces modifie, pas encore valide : la cloture attend puis refuse (409)", r.bloquee and r.statut == 409, (r.bloquee, r.statut, r.corps))
show("acces modifie : la modification est gardee, rien n'est ecrit", etat(CAS).acces == [(True, "note modifiee")] and rien_ecrit(CAS, r),
     etat(CAS))
r = cloturer(CAS)
show("cloture relancee : 200, acces retire, note gardee, rapport conforme",
     r.statut == 200 and etat(CAS).acces == [(False, "note modifiee")] and rapport_conforme(CAS), (r.statut, r.corps, etat(CAS)))

CAS = preparer("retire")
r = cloturer_en_attente(CAS, retirer_acces(CAS))
show("acces supprime, pas encore valide : la cloture attend puis refuse (409), sans erreur 500", r.bloquee and r.statut == 409,
     (r.bloquee, r.statut, r.corps))
show("acces supprime : rien n'est ecrit", etat(CAS).acces == [None] and rien_ecrit(CAS, r), etat(CAS))
r = cloturer(CAS)
show("cloture relancee sans l'acces : 200, retrait a faire", r.statut == 200 and etat(CAS).lignes == [("a_retirer", "a_faire")]
     and rapport_conforme(CAS), (r.statut, r.corps))

CAS = preparer("depot")
r = cloturer_pendant(CAS, lambda: call("POST", f"/users/{CAS.salaries[0]}/applications",
                                       {"application_id": CAS.app, "acces": True, "note": "pendant le depot"}))
show("acces modifie pendant le depot du PDF : modification 201, cloture 409", r.libre and r.action[0] == 201 and r.statut == 409,
     (r.libre, r.action, r.statut, r.corps))
show("acces modifie pendant le depot : modification gardee, rien n'est ecrit",
     etat(CAS).acces == [(True, "pendant le depot")] and rien_ecrit(CAS, r), etat(CAS))

print("== Salarie supprime ou en depart en meme temps ==")
CAS = preparer("croise", 2)
avant = interblocages()


def supprimer_les_deux(s):
    """L'ordre d'une suppression en lot : les salaries, puis leurs acces et leurs lignes, salarie par salarie."""
    s.exec(select(User.id).where(User.id.in_(CAS.salaries)).order_by(User.id).with_for_update()).all()

    def supprimer(uid):
        s.execute(text("DELETE FROM user_applications WHERE user_id = :u"), {"u": uid})
        s.execute(text("DELETE FROM revue_lignes WHERE user_id = :u"), {"u": uid})
        s.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})

    supprimer(CAS.salaries[0])
    return lambda: supprimer(CAS.salaries[1])


r = cloturer_en_attente(CAS, supprimer_les_deux)
time.sleep(1.5)   # pg_stat_database est mis a jour avec un leger retard
show("deux salaries supprimes : aucun interblocage", r.erreur is None and interblocages() == avant, (r.erreur, avant, interblocages()))
show("deux salaries supprimes : la cloture attend puis refuse (409)", r.bloquee and r.statut == 409, (r.bloquee, r.statut, r.corps))
show("deux salaries supprimes : suppression faite, aucun rapport a leur matricule", etat(CAS).acces == [None, None] and rien_ecrit(CAS, r),
     etat(CAS))

CAS = preparer("sans-acces", statut="sorti", date_sortie=date(2000, 1, 1))
with Session(engine) as s:   # acces deja retire avant la cloture : seule la ligne de revue designe encore le salarie
    s.delete(s.get(UserApplication, CAS.acces[0]))
    s.commit()


def supprimer_ligne(s):
    s.exec(select(User.id).where(User.id == CAS.salaries[0]).with_for_update()).all()
    s.delete(s.get(RevueLigne, CAS.lignes[0]))


r = cloturer_en_attente(CAS, supprimer_ligne)
show("salarie sans acces supprime : la cloture attend puis refuse (409), sans erreur 500", r.bloquee and r.statut == 409
     and rien_ecrit(CAS, r), (r.bloquee, r.statut, r.corps))

CAS = preparer("purge", 2, statut="sorti", date_sortie=date(2000, 1, 1))
r = cloturer_pendant(CAS, lambda: call("POST", "/rgpd/purge", {"ids": CAS.salaries}))
show("purge RGPD pendant le depot : purge 200, cloture 409", r.libre and r.action[0] == 200 and r.action[1]["count"] == 2
     and r.statut == 409, (r.libre, r.action, r.statut, r.corps))
show("purge RGPD pendant le depot : aucun rapport avec le matricule d'une personne purgee", rien_ecrit(CAS, r), etat(CAS))

CAS = preparer("depart")
r = cloturer_pendant(CAS, lambda: call("POST", f"/lifecycle/depart/{CAS.salaries[0]}",
                                       {"date_sortie": str(jour_local() + timedelta(days=10))}))
show("depart declare pendant le depot : les deux aboutissent", r.libre and r.action[0] == 200 and r.statut == 200
     and etat(CAS).acces == [(False, "essai")] and rapport_conforme(CAS), (r.libre, r.action, r.statut, r.corps))

print("== Salarie dont l'acces est maintenu ==")
SORTI = {"statut": "sorti", "date_sortie": date(2000, 1, 1)}
CAS = preparer("maintenu-croise", 2, "maintenu")
r = cloturer_en_attente(CAS, supprimer_les_deux)
show("deux salaries maintenus supprimes : la cloture attend puis refuse (409), aucun rapport a leur matricule",
     r.erreur is None and r.bloquee and r.statut == 409 and rien_ecrit(CAS, r), (r.erreur, r.bloquee, r.statut, r.corps))

CAS = preparer("maintenu-purge", 1, "maintenu", **SORTI)
r = cloturer_pendant(CAS, lambda: call("POST", "/rgpd/purge", {"ids": CAS.salaries}))
show("purge d'un salarie maintenu pendant le depot : purge 200, cloture 409, rien n'est ecrit", r.libre and r.action[0] == 200
     and r.action[1]["count"] == 1 and r.statut == 409 and rien_ecrit(CAS, r), (r.libre, r.action, r.statut, r.corps))

CAS = preparer("maintenu-purge-apres", 1, "maintenu", **SORTI)
r = cloturer_puis(CAS, lambda: call("POST", "/rgpd/purge", {"ids": CAS.salaries}))
show("purge arrivee sous les verrous de la cloture : elle attend, puis les deux aboutissent", r.bloquee and r.statut == 200
     and r.action[0] == 200 and r.action[1]["count"] == 1 and etat(CAS).lignes == [None] and rapport_conforme(CAS),
     (r.bloquee, r.statut, r.corps, r.action))

CAS = preparer("maintenu-depart", 1, "maintenu")
r = cloturer_puis(CAS, lambda: call("POST", f"/lifecycle/depart/{CAS.salaries[0]}", {"date_sortie": str(jour_local() + timedelta(days=9))}))
show("depart d'un salarie maintenu : il attend, puis les deux aboutissent", r.bloquee and r.statut == 200 and r.action[0] == 200
     and rapport_conforme(CAS), (r.bloquee, r.statut, r.corps, r.action))

CAS = preparer("maintenu-acces", 1, "maintenu")
r = cloturer_puis(CAS, lambda: call("POST", f"/users/{CAS.salaries[0]}/applications",
                                    {"application_id": CAS.app, "acces": True, "note": "apres les verrous"}))
show("acces modifie d'un salarie maintenu : il attend, puis les deux aboutissent", r.bloquee and r.statut == 200 and r.action[0] == 201
     and etat(CAS).acces == [(True, "apres les verrous")] and rapport_conforme(CAS), (r.bloquee, r.statut, r.corps, r.action))

CAS = preparer("maintenu-suppression", 1, "maintenu")
with Session(engine) as s:   # un salarie ne se supprime qu'une fois sans acces
    s.delete(s.get(UserApplication, CAS.acces[0]))
    s.commit()
r = cloturer_puis(CAS, lambda: call("DELETE", f"/users/{CAS.salaries[0]}"))
show("suppression d'un salarie maintenu : elle attend, puis les deux aboutissent", r.bloquee and r.statut == 200 and r.action[0] == 204
     and rapport_conforme(CAS), (r.bloquee, r.statut, r.corps, r.action))

print("== Auteur de la cloture desactive, retrograde ou supprime en meme temps ==")


def creer_auteur(nom):
    with Session(engine) as s:
        compte = Account(username=f"sec_rc_{nom}", role=Role.informatique, hashed_password="x")
        s.add(compte)
        s.commit()
        return SimpleNamespace(id=compte.id, jeton=auth.create_access_token(compte.username, compte.role.value, compte.token_epoch))


def pdf_de(revue_id):
    return [f.name for f in Path(filestore.LOCAL_ROOT).rglob(f"*_REVUE-ACCES_{revue_id:03d}_*.pdf")]


def refuse_a_l_auteur(cas, statut, attendu):
    e = etat(cas)
    return (statut == attendu and e.statut == "en_cours" and e.ref is None and e.acces == [(True, "essai")]
            and e.lignes == [("a_retirer", None)] and not pdf_de(cas.revue) and nb_audits(cas.revue) == 0)


for nom, requete, attendu in (
        ("desactive", "UPDATE accounts SET actif = false WHERE id = :i", 401),
        ("retrograde", "UPDATE accounts SET role = 'rh' WHERE id = :i", 403),
        ("revoque", "UPDATE accounts SET token_epoch = token_epoch + 1 WHERE id = :i", 401),
        ("supprime", "DELETE FROM accounts WHERE id = :i", 401)):
    CAS, AUTEUR = preparer(f"auteur-{nom}"), creer_auteur(nom)
    with Session(engine) as s:
        s.execute(text(requete), {"i": AUTEUR.id})
        pid_bloquant = s.execute(text("SELECT pg_backend_pid()")).scalar()
        fil, res = en_arriere_plan("POST", f"/revues/{CAS.revue}/cloturer", jeton=AUTEUR.jeton)
        bloquee = attendre_blocage(pid_bloquant, 6)
        s.commit()
    fil.join(60)
    show(f"auteur {nom} pendant la cloture (HTTP) : elle attend le compte puis refuse ({attendu}), rien n'est ecrit, PDF retire",
         bloquee and refuse_a_l_auteur(CAS, res["r"][0], attendu), (bloquee, res["r"], etat(CAS), pdf_de(CAS.revue)))

for nom, chemin, corps in (("desactive-ecran", "/auth/accounts/{i}", {"actif": False}), ("retrograde-ecran", "/auth/accounts/{i}", {"role": "rh"}),
                           ("deconnecte", None, None)):
    CAS, AUTEUR = preparer(f"auteur-{nom}"), creer_auteur(nom)
    action = ((lambda: call("PUT", chemin.format(i=AUTEUR.id), corps)) if chemin
              else (lambda: call("POST", "/auth/logout", jeton=AUTEUR.jeton)))
    r = cloturer_pendant(CAS, action, jeton=AUTEUR.jeton)
    show(f"auteur {nom} pendant le depot : modification faite, cloture 401, rien n'est ecrit", r.libre and r.action[0] in (200, 204)
         and refuse_a_l_auteur(CAS, r.statut, 401), (r.libre, r.action and r.action[0], r.statut, r.corps))

print("== Entite ou modele de PDF modifies pendant le depot ==")
with Session(engine) as s:
    ENTITES = [Entite(code=f"ZZRC-{n}", nom=f"ZZRC entite {n}") for n in "AB"]
    s.add_all(ENTITES)
    s.commit()
    ENTITE, AUTRE_ENTITE = (e.id for e in ENTITES)


def renommer(entite_id):
    with Session(engine) as s:
        s.get(Entite, entite_id).nom = "ZZRC renommee"
        s.commit()


CAS = preparer("entite", 1, "maintenu", entite_id=ENTITE)
r = cloturer_pendant(CAS, lambda: renommer(ENTITE))
show("entite du rapport renommee : 409, rien n'est ecrit", r.libre and r.statut == 409 and rien_ecrit(CAS, r), (r.libre, r.statut, r.corps))
r = cloturer_pendant(CAS, lambda: renommer(AUTRE_ENTITE))
show("entite absente du rapport renommee : la cloture aboutit", r.libre and r.statut == 200 and rapport_conforme(CAS), (r.libre, r.statut, r.corps))

CLE_MODELE = next(iter(pdf_template.TEXT_KEYS.values()))
with Session(engine) as s:
    MODELE_AVANT = pdf_template.load_template(s)[next(iter(pdf_template.TEXT_KEYS))]


def ecrire_modele(valeur):
    with Session(engine) as s:
        appsettings.put(s, CLE_MODELE, valeur)
        s.commit()


CAS = preparer("modele")
try:
    r = cloturer_pendant(CAS, lambda: ecrire_modele("ZZRC autre texte"))
finally:
    ecrire_modele(MODELE_AVANT)
show("modele de PDF modifie : 409, rien n'est ecrit", r.libre and r.statut == 409 and rien_ecrit(CAS, r), (r.libre, r.statut, r.corps))

print("== Requetes sous verrou ==")


def requetes_sous_verrou(nb):
    """Requetes envoyees par la cloture entre son premier verrou et sa validation (une par ligne d'un envoi groupe)."""
    cas, vues, moi = preparer(f"grande-{nb}", nb), [], threading.get_ident()

    def noter(_conn, _curseur, requete, parametres, _contexte, groupe):
        if threading.get_ident() == moi and (vues or "FOR UPDATE" in requete):
            vues.extend([requete] * (len(parametres) if groupe else 1))

    def valider(session):
        del session.commit
        session.flush()
        event.remove(engine, "before_cursor_execute", noter)
        session.commit()

    event.listen(engine, "before_cursor_execute", noter)
    res = cloturer(cas, commit=valider)
    return res.statut, len(vues)


PETITE, GRANDE = requetes_sous_verrou(2), requetes_sous_verrou(60)
show("autant de requetes sous verrou pour 2 lignes que pour 60", PETITE[0] == GRANDE[0] == 200 and PETITE[1] == GRANDE[1], (PETITE, GRANDE))

print("== Decision modifiee pendant la cloture ==")
CAS = preparer("decision")
r = cloturer_pendant(CAS, lambda: call("POST", f"/revues/{CAS.revue}/decisions", {"ids": CAS.lignes, "decision": "maintenu"}))
show("decision modifiee pendant le depot : decision 200, cloture 409", r.libre and r.action[0] == 200 and r.statut == 409,
     (r.libre, r.action, r.statut, r.corps))
show("decision modifiee pendant le depot : decision gardee, rien n'est ecrit", etat(CAS).lignes == [("maintenu", None)]
     and etat(CAS).acces == [(True, "essai")] and rien_ecrit(CAS, r), etat(CAS))
r = cloturer(CAS)
show("cloture relancee : 200, acces maintenu", r.statut == 200 and r.corps["acces_retires"] == 0 and etat(CAS).acces == [(True, "essai")]
     and rapport_conforme(CAS), (r.statut, r.corps))

print("== Deux clotures en meme temps, PDF deposes tous les deux ==")
CAS = preparer("double")
depose, finie = threading.Event(), threading.Event()
seconde = {}


def deposer_en_premier(key, data, meta=None):
    ref = DEPOSER(key, data, meta)
    fil.start()
    depose.wait(8)
    return ref


def deposer_en_second(key, data, meta=None):
    ref = DEPOSER(key, data, meta)
    depose.set()
    finie.wait(30)
    return ref


def seconde_cloture():
    with Session(engine) as s:
        try:
            seconde["r"] = 200, appeler_la_route(s, CAS.revue, ADM)
        except HTTPException as exc:
            seconde["r"] = exc.status_code, exc.detail


def aiguiller(key, data, meta=None):
    """La premiere cloture depose, la seconde depose ensuite, puis la premiere se termine avant la seconde."""
    if threading.current_thread() is fil:
        seconde["ref"] = deposer_en_second(key, data, meta)
        return seconde["ref"]
    return deposer_en_premier(key, data, meta)


fil = threading.Thread(target=seconde_cloture)
avant = nb_audits(CAS.revue)
r = cloturer(CAS, aiguiller)
finie.set()
fil.join(60)
show("une seule cloture reussit, l'autre est refusee (409)", r.statut == 200 and seconde["r"][0] == 409, (r.statut, r.corps, seconde))
show("un seul audit, et l'empreinte en base est celle du fichier depose", nb_audits(CAS.revue) == avant + 1 and rapport_conforme(CAS),
     (nb_audits(CAS.revue), etat(CAS)))
show("le PDF de la cloture refusee ne reste pas", "ref" not in seconde or not existe(seconde["ref"]), seconde)

print("== Stockage lent, en panne, ou base en panne apres le depot ==")
CAS = preparer("lent")


def verrouiller_tout():
    """Une autre transaction prend sans attendre chaque ligne que la cloture va ecrire ou relire."""
    pris = []
    with Session(engine) as s:
        for table, ids in (("users", CAS.salaries), ("revues_acces", [CAS.revue]), ("revue_lignes", CAS.lignes),
                           ("user_applications", CAS.acces)):
            try:
                s.execute(text(f"SELECT id FROM {table} WHERE id = ANY(:ids) FOR UPDATE NOWAIT"), {"ids": ids})
                pris.append(table)
            except DBAPIError:
                s.rollback()
    return pris


r = cloturer_pendant(CAS, verrouiller_tout)
show("depot lent : aucune ligne n'est verrouillee", r.action == ["users", "revues_acces", "revue_lignes", "user_applications"], r.action)
show("depot lent : la cloture aboutit", r.statut == 200 and rapport_conforme(CAS), (r.statut, r.corps))

CAS = preparer("panne")


def en_panne(key, data, meta=None):
    raise filestore.StorageError("ZZRC stockage en panne")


r = cloturer(CAS, en_panne)
show("stockage en panne : erreur, rien n'a change en base", r.corps.startswith("StorageError") and rien_ecrit(CAS, r)
     and etat(CAS).acces == [(True, "essai")] and etat(CAS).lignes == [("a_retirer", None)], (r.statut, r.corps, etat(CAS)))


def base_en_panne(_session):
    raise RuntimeError("ZZRC base en panne")


r = cloturer(CAS, commit=base_en_panne)
show("base en panne apres le depot : rien n'a change et le PDF est retire", len(r.depots) == 1 and rien_ecrit(CAS, r)
     and etat(CAS).acces == [(True, "essai")], (r.statut, r.corps, etat(CAS)))



class PartageFictif:
    """Stockage distant en memoire, dont la relecture (verification du depot) ou la suppression peut echouer."""

    def __init__(self, lisible=True, supprimable=True):
        self.fichiers, self.lisible, self.supprimable = {}, lisible, supprimable

    def write(self, key, data, meta=None):
        self.fichiers[key] = data

    def read(self, key):
        if not self.lisible:
            raise filestore.StorageError("ZZRC relecture impossible")
        return self.fichiers[key]

    def delete(self, key):
        if not self.supprimable:
            raise filestore.StorageError("ZZRC suppression impossible")
        self.fichiers.pop(key, None)


def refuser_sur(partage, nom):
    """Cloture refusee (acces retire pendant le depot) avec `partage` comme stockage actif ; rend les suivis de purge crees."""
    cas = preparer(nom)
    obtenir, actif = filestore.get_backend, filestore.ACTIVE
    filestore.get_backend = lambda name, profile="default": partage if name == "webdav" else obtenir(name, profile)
    filestore.ACTIVE = "webdav"
    try:
        res = cloturer_pendant(cas, lambda: call("DELETE", f"/user-applications/{cas.acces[0]}"))
        tampon = any(existe("local:" + ref.partition(":")[2]) for ref in res.depots)
    finally:
        filestore.get_backend, filestore.ACTIVE = obtenir, actif
    with Session(engine) as s:
        suivis = [d for d in s.exec(select(PurgeDocument)).all() if f"_REVUE-ACCES_{cas.revue:03d}_" in d.reference]
        statuts = [(d.reference.partition(":")[0], d.statut) for d in suivis]
        for d in suivis:
            s.delete(d)
        s.commit()
    return res, tampon, statuts


partage = PartageFictif()
r, tampon, statuts = refuser_sur(partage, "partage")
show("PDF refuse, sur un partage : retire", r.statut == 409 and r.depots[0].startswith("webdav:") and not partage.fichiers and not tampon
     and not statuts, (r.statut, r.depots, len(partage.fichiers), tampon, statuts))
partage = PartageFictif(lisible=False)
r, tampon, statuts = refuser_sur(partage, "differe")
show("PDF refuse, depot non verifie : retire du tampon et du partage", r.statut == 409 and r.depots[0].startswith("local:")
     and not partage.fichiers and not tampon and not statuts, (r.statut, r.depots, len(partage.fichiers), tampon, statuts))
partage = PartageFictif(supprimable=False)
r, tampon, statuts = refuser_sur(partage, "suivi")
show("PDF refuse, suppression impossible : suivi pour etre purge", r.statut == 409 and not tampon
     and statuts == [("webdav", "a_deplacer")], (r.statut, r.depots, tampon, statuts))


class Journal(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lignes = []

    def emit(self, record):
        self.lignes.append(self.format(record))


def ecart_en_panne(*_a):
    ECARTS.append(_a[3])
    raise RuntimeError(f"ZZRC base injoignable pour {MATRICULE}")


ECARTS, MATRICULE, JOURNAL = [], "ZZ-TEST-RC-ecart-0", Journal()
logging.getLogger("kikan").addHandler(JOURNAL)
ECARTER, revue_acces.ecarter_copie_inutile = revue_acces.ecarter_copie_inutile, ecart_en_panne
try:
    r, tampon, statuts = refuser_sur(PartageFictif(lisible=False), "ecart")
finally:
    revue_acces.ecarter_copie_inutile = ECARTER
    logging.getLogger("kikan").removeHandler(JOURNAL)
traces = [ligne for ligne in JOURNAL.lignes if "RuntimeError" in ligne]
show("retrait du PDF impossible (base injoignable) : le 409 sort tel quel, les deux copies sont tentees", r.statut == 409 and len(ECARTS) == 2,
     (r.statut, r.corps, ECARTS))
show("retrait impossible : chaque copie est journalisee par la revue et une empreinte, sans matricule ni message d'exception",
     len(traces) == 2 and all("revue#" in t and MATRICULE not in t and "injoignable" not in t for t in traces), traces)
show("retrait impossible : le PDF reste dans le tampon, sans suivi de purge", tampon and not statuts, (tampon, statuts))
for ref in r.depots:
    filestore.delete_document(ref)

CAS = preparer("ged")
GED = f"docuware:{CAS.revue}/2026/ZZRC.pdf"
r = cloturer_pendant(CAS, lambda: call("DELETE", f"/user-applications/{CAS.acces[0]}"), lambda *_a: GED)
with Session(engine) as s:
    suivis = s.exec(select(PurgeDocument).where(PurgeDocument.reference == GED)).all()
    show("PDF refuse deja dans la GED : suivi comme document a y supprimer", r.statut == 409
         and [d.statut for d in suivis] == ["ged_a_supprimer"], (r.statut, r.corps, suivis))
    for d in suivis:
        s.delete(d)
    s.commit()

print("== Droits inchanges ==")
CAS = preparer("droits")
MDP = "Sec-Test-Passw0rd-2026"
for role in ("rh", "lecture"):
    call("POST", "/auth/accounts", {"username": f"sec_rc_{role}", "password": MDP, "role": role, "portee_globale": True})
    s, r = call("POST", f"/revues/{CAS.revue}/cloturer", jeton=login(f"sec_rc_{role}", MDP))
    show(f"role {role} : cloture refusee (403), revue inchangee", s == 403 and etat(CAS).statut == "en_cours", (s, r))
s, r = call("POST", "/revues/999999999/cloturer")
show("revue inconnue : 404", s == 404, (s, r))
time.sleep(1.5)
show("aucun interblocage pendant tout l'essai", interblocages() == INTERBLOCAGES_AVANT, (INTERBLOCAGES_AVANT, interblocages()))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
