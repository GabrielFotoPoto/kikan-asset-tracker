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

"""Ordre des verrous : la purge RGPD prend les lignes de revue de tous les salaries purges par identifiant, comme la confirmation
des retraits. Une decision de revue croisee avec la purge ne repond jamais 500.
Un lancement de revue (ecran et clic /v1) croise avec la purge n'ecrit aucune ligne sur un salarie purge.
Au clic /v1, un acces ajoute pendant le clic n'est ni attendu ni ecrit : la revue ne porte que les acces valides.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/verrous_purge_retraits_check.py

Le salarie A (identifiant le plus petit) porte la ligne de revue la plus recente, le salarie B la plus ancienne ; la ligne du
salarie C, qui n'est pas purge, est entre les deux. Une transaction du test retient une ligne pour forcer chaque ordre de depart,
puis les deux vrais appels HTTP se croisent. Sans l'ordre unique, chacun tient une ligne que l'autre attend (40P01, rendu en 409).
Donnees fictives ZZPR (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, func, select  # noqa: E402

from app import confirmations, revues_rgpd_actions  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, Application, AuditLog, Confirmation, RevueAcces, RevueLigne, User,  # noqa: E402
                        UserApplication)
from app.revues_rgpd_actions_regles import DROITS  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TEST_PW = "Zz-Verrous-Purge-2026!"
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


def attendre_blocages(nombre, pid_bloquant, delai=20):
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


def preparer(tag):
    """Salaries A et B (purgeables) et C ; lignes de revue creees dans l'ordre B, C, A, toutes a retirer."""
    with Session(engine) as ses:
        salaries = {}
        for lettre, champs in (("a", {"statut": "sorti", "date_sortie": date(2000, 1, 1)}),
                               ("b", {"statut": "sorti", "date_sortie": date(2000, 1, 1)}), ("c", {})):
            salaries[lettre] = User(matricule=f"ZZ-TEST-PR-{tag}-{lettre}", nom="FICTIF", prenom=f"ZZPR {lettre}", **champs)
            ses.add(salaries[lettre])
            ses.flush()
        application = Application(nom=f"ZZPR application {tag}")
        revue = RevueAcces(titre=f"ZZPR revue {tag}", statut="cloturee", cree_par=ADMIN, cloture_par=ADMIN,
                           cloture_le=datetime.utcnow(), perimetre={"entites": [], "applications": []})
        ses.add(application)
        ses.add(revue)
        ses.flush()
        acces = UserApplication(user_id=salaries["b"].id, application_id=application.id)
        ses.add(acces)
        lignes = {}
        for lettre in ("b", "c", "a"):
            lignes[lettre] = RevueLigne(revue_id=revue.id, user_id=salaries[lettre].id, application=application.nom,
                                        matricule=salaries[lettre].matricule, decision="a_retirer", retrait="a_faire")
            ses.add(lignes[lettre])
            ses.flush()
        ids = ({k: u.id for k, u in salaries.items()}, {k: l.id for k, l in lignes.items()}, acces.id)
        ses.commit()
    return ids


def lignes_restantes(lignes):
    """Lettres des lignes encore presentes, avec leur etat de retrait."""
    with Session(engine) as ses:
        trouvees = {k: ses.get(RevueLigne, i) for k, i in lignes.items()}
        return {k: l.retrait for k, l in trouvees.items() if l is not None}


def traces():
    """Details des traces de confirmation de retraits, la plus ancienne d'abord."""
    with Session(engine) as ses:
        return list(ses.exec(select(AuditLog.detail).where(AuditLog.action == "revue_retrait_confirme")
                             .order_by(AuditLog.id)).all())


def nouvelles_traces(avant):
    return traces()[len(avant):]


def purge(salaries):
    return call("POST", "/rgpd/purge", {"ids": [salaries["a"], salaries["b"]]}, bearer=ADM)


def confirmation(lignes):
    return call("POST", "/revues/retraits/confirmer", {"ids": list(lignes.values())}, bearer=ADM)


def remettre_en_cours(lignes):
    """La revue preparee redevient en cours, ses lignes a traiter."""
    with Session(engine) as ses:
        for identifiant in lignes.values():
            ligne = ses.get(RevueLigne, identifiant)
            ligne.retrait, ligne.decision = None, "a_traiter"
            ses.add(ligne)
        revue = ses.get(RevueAcces, ligne.revue_id)
        revue.statut, revue.cloture_le, revue.cloture_par = "en_cours", None, None
        ses.add(revue)
        ses.commit()
        return revue.id


def decisions(lignes):
    with Session(engine) as ses:
        return {k: l.decision for k, i in lignes.items() if (l := ses.get(RevueLigne, i)) is not None}


def compter_traces_decision():
    with Session(engine) as ses:
        return ses.exec(select(func.count(AuditLog.id)).where(AuditLog.action == "revue_decision")).one()


def fermer_revue(revue_id):
    with Session(engine) as ses:
        revue = ses.get(RevueAcces, revue_id)
        revue.statut = "cloturee"
        ses.add(revue)
        ses.commit()


def croiser(table, ligne_retenue, premier, second):
    """Retient une ligne, lance `premier` jusqu'a ce qu'il l'attende, puis `second` jusqu'a ce qu'il attende a son tour, et relache."""
    resultats = [None, None]
    fils = [threading.Thread(target=lambda rang=rang, appel=appel: resultats.__setitem__(rang, appel()))
            for rang, appel in enumerate((premier, second))]
    with Session(engine) as retenue:
        retenue.execute(text(f"SELECT id FROM {table} WHERE id = :i FOR UPDATE"), {"i": ligne_retenue})
        pid_retenue = retenue.execute(text("SELECT pg_backend_pid()")).scalar()
        fils[0].start()
        premier_bloque = attendre_blocages(1, pid_retenue)
        fils[1].start()
        second_bloque = attendre_blocages(2, pid_retenue)
        retenue.rollback()
    for fil in fils:
        fil.join(60)
    show("les deux appels se sont bien attendus", premier_bloque and second_bloque, (premier_bloque, second_bloque))
    return resultats


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = b["access_token"]

print("== La confirmation passe d'abord ==")
salaries, lignes, _ = preparer("conf")
avant = traces()
r_confirmation, r_purge = croiser("revue_lignes", lignes["c"], lambda: confirmation(lignes), lambda: purge(salaries))
show("confirmation d'abord : la confirmation reussit et confirme les trois lignes",
     r_confirmation == (200, {"confirmes": 3}), r_confirmation)
show("confirmation d'abord : la purge reussit", r_purge[0] == 200 and r_purge[1]["count"] == 2, r_purge)
show("confirmation d'abord : le retrait est trace une fois",
     nouvelles_traces(avant) == ["3 retrait(s) confirme(s) dans les systemes"], nouvelles_traces(avant))
show("confirmation d'abord : lignes des salaries purges effacees", lignes_restantes(lignes) == {"c": "fait"},
     lignes_restantes(lignes))

print("== La purge passe d'abord ==")
salaries, lignes, acces_b = preparer("purge")
avant = traces()
# L'acces de B retient la purge apres qu'elle a traite A, avant les lignes de revue de B.
r_purge, r_confirmation = croiser("user_applications", acces_b, lambda: purge(salaries), lambda: confirmation(lignes))
show("purge d'abord : la purge reussit", r_purge[0] == 200 and r_purge[1]["count"] == 2, r_purge)
show("purge d'abord : la confirmation ne confirme que la ligne restante",
     r_confirmation == (200, {"confirmes": 1}), r_confirmation)
show("purge d'abord : une seule trace, pour la seule ligne restante",
     nouvelles_traces(avant) == ["1 retrait(s) confirme(s) dans les systemes"], nouvelles_traces(avant))
show("purge d'abord : lignes des salaries purges effacees", lignes_restantes(lignes) == {"c": "fait"},
     lignes_restantes(lignes))

def decision(revue_id, lignes):
    return call("POST", f"/revues/{revue_id}/decisions", {"ids": list(lignes.values()), "decision": "maintenu"}, bearer=ADM)


print("== Decision : la purge passe d'abord ==")
salaries, lignes, acces_b = preparer("dpurge")
revue_id = remettre_en_cours(lignes)
avant = compter_traces_decision()
r_purge, r_decision = croiser("user_applications", acces_b, lambda: purge(salaries), lambda: decision(revue_id, lignes))
show("decision apres la purge : la purge reussit", r_purge[0] == 200 and r_purge[1]["count"] == 2, r_purge)
show("decision apres la purge : 404 neutre", r_decision == (404, {"detail": "Ligne de revue introuvable",
     "code": "revue_ligne_introuvable"}), r_decision)
show("decision apres la purge : rien d'ecrit et aucune trace",
     decisions(lignes) == {"c": "a_traiter"} and compter_traces_decision() == avant, decisions(lignes))
fermer_revue(revue_id)

print("== Decision : la decision passe d'abord ==")
salaries, lignes, _ = preparer("dabord")
revue_id = remettre_en_cours(lignes)
r_decision, r_purge = croiser("revue_lignes", lignes["c"], lambda: decision(revue_id, lignes), lambda: purge(salaries))
show("decision d'abord : la decision reussit", r_decision == (200, {"mises_a_jour": 3}), r_decision)
show("decision d'abord : la purge reussit", r_purge[0] == 200 and r_purge[1]["count"] == 2, r_purge)
show("decision d'abord : lignes des salaries purges effacees", decisions(lignes) == {"c": "maintenu"}, decisions(lignes))
fermer_revue(revue_id)

def preparer_acces(tag):
    """Salaries A et B (purgeables) et C, chacun avec un acces actif a une application propre au cas ; aucune revue."""
    with Session(engine) as ses:
        application = Application(nom=f"ZZPR application {tag}")
        ses.add(application)
        ses.flush()
        salaries, acces = {}, {}
        for lettre, champs in (("a", {"statut": "sorti", "date_sortie": date(2000, 1, 1)}),
                               ("b", {"statut": "sorti", "date_sortie": date(2000, 1, 1)}), ("c", {})):
            salaries[lettre] = User(matricule=f"ZZ-TEST-PR-{tag}-{lettre}", nom="FICTIF", prenom=f"ZZPR {lettre}", **champs)
            ses.add(salaries[lettre])
            ses.flush()
            acces[lettre] = UserApplication(user_id=salaries[lettre].id, application_id=application.id)
            ses.add(acces[lettre])
            ses.flush()
        ids = ({k: u.id for k, u in salaries.items()}, {k: a.id for k, a in acces.items()}, application.id)
        ses.commit()
    return ids


def porteurs_de_lignes(salaries, application_id):
    """Lettres des salaries qui ont une ligne de revue pour cette application."""
    with Session(engine) as ses:
        nom = ses.get(Application, application_id).nom
        vises = set(ses.exec(select(RevueLigne.user_id).where(RevueLigne.application == nom)).all())
    return sorted(k for k, i in salaries.items() if i in vises)


def fermer_revues():
    with Session(engine) as ses:
        for revue in ses.exec(select(RevueAcces).where(RevueAcces.statut == "en_cours")).all():
            revue.statut = "cloturee"
            ses.add(revue)
        ses.commit()


def pendant_le_lancement(lancement, salaries):
    """La revue ne peut pas s'inserer (table retenue) : le lancement a lu les acces et n'a pas ecrit ses lignes. La purge passe
    alors, ou attend les salaries que le lancement tient."""
    resultats = [None, None]
    fils = [threading.Thread(target=lambda rang=rang, appel=appel: resultats.__setitem__(rang, appel()))
            for rang, appel in enumerate((lancement, lambda: purge(salaries)))]
    with Session(engine) as retenue:
        retenue.execute(text("LOCK TABLE revues_acces IN EXCLUSIVE MODE"))
        pid_retenue = retenue.execute(text("SELECT pg_backend_pid()")).scalar()
        fils[0].start()
        show("le lancement attend avant d'ecrire", attendre_blocages(1, pid_retenue))
        fils[1].start()
        attendre_fin_ou_blocages(fils[1], 2, pid_retenue)
        retenue.rollback()
    for fil in fils:
        fil.join(60)
    return resultats


def pendant_la_purge(lancement, salaries, acces_b):
    """La purge tient ses salaries et s'arrete sur l'acces de B : le lancement lit des acces pas encore effaces."""
    resultats = [None, None]
    fils = [threading.Thread(target=lambda rang=rang, appel=appel: resultats.__setitem__(rang, appel()))
            for rang, appel in enumerate((lambda: purge(salaries), lancement))]
    with Session(engine) as retenue:
        retenue.execute(text("SELECT id FROM user_applications WHERE id = :i FOR UPDATE"), {"i": acces_b})
        pid_retenue = retenue.execute(text("SELECT pg_backend_pid()")).scalar()
        fils[0].start()
        show("la purge attend apres avoir verrouille ses salaries", attendre_blocages(1, pid_retenue))
        fils[1].start()
        attendre_fin_ou_blocages(fils[1], 2, pid_retenue)
        retenue.rollback()
    for fil in fils:
        fil.join(60)
    return resultats


def attendre_fin_ou_blocages(fil, nombre, pid_bloquant, delai=20):
    fin = time.monotonic() + delai
    while fil.is_alive() and time.monotonic() < fin and not attendre_blocages(nombre, pid_bloquant, 0.1):
        pass


def lancement_ecran(application_id):
    return call("POST", "/revues", {"titre": "ZZPR lancement", "entite_ids": [], "application_ids": [application_id]}, bearer=ADM)


def confirmation_de_lancement(application_id):
    s, r = call("POST", "/v1/revues?dry_run=true", {"entite_ids": [], "application_ids": [application_id]}, bearer=JETON,
                delegation=DELEGATION)
    show("v1 : confirmation de lancement proposee", s == 200, (s, r))
    return r["confirmation"]


def clic(conf):
    return call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=ADM)


fermer_revues()
s, r = call("POST", "/integrations/tokens", {"nom": "ZZPR Assistant", "source": "zzpr", "droits": sorted(DROITS),
                                             "portee_globale": True, "jours": 1, "usage": "assistant",
                                             "roles_delegants": ["informatique"]}, bearer=ADM)
JETON, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=ADM)
DELEGATION = r["delegation"] if s == 201 else None

print("== Lancement a l'ecran : la purge arrive pendant le lancement ==")
salaries, _, application_id = preparer_acces("lecran")
r_lancement, r_purge = pendant_le_lancement(lambda: lancement_ecran(application_id), salaries)
show("lancement ecran : le lancement et la purge reussissent", (r_lancement[0], r_purge[0]) == (201, 200), (r_lancement, r_purge))
show("lancement ecran : aucune ligne sur un salarie purge", porteurs_de_lignes(salaries, application_id) == ["c"],
     porteurs_de_lignes(salaries, application_id))
fermer_revues()

print("== Lancement a l'ecran : la purge passe d'abord ==")
salaries, acces, application_id = preparer_acces("lpurge")
r_purge, r_lancement = pendant_la_purge(lambda: lancement_ecran(application_id), salaries, acces["b"])
show("purge puis lancement : les deux reussissent", (r_lancement[0], r_purge[0]) == (201, 200), (r_lancement, r_purge))
show("purge puis lancement : aucune ligne sur un salarie purge", porteurs_de_lignes(salaries, application_id) == ["c"],
     porteurs_de_lignes(salaries, application_id))
fermer_revues()

print("== Lancement par /v1 : la purge arrive pendant le clic ==")
salaries, _, application_id = preparer_acces("lclic")
conf = confirmation_de_lancement(application_id)
r_clic, r_purge = pendant_le_lancement(lambda: clic(conf), salaries)
show("clic /v1 : le lancement et la purge reussissent", (r_clic[0], r_purge[0]) == (200, 200), (r_clic, r_purge))
show("clic /v1 : aucune ligne sur un salarie purge", porteurs_de_lignes(salaries, application_id) == ["c"],
     porteurs_de_lignes(salaries, application_id))
fermer_revues()

def clic_refuse_sans_ecriture(nom, conf, salaries, application_id, attendues):
    debut = time.monotonic()
    s, r = clic(conf)
    duree = time.monotonic() - debut
    show(f"{nom} : 409 sans attendre", s == 409 and duree < 5, (s, r, duree))
    show(f"{nom} : aucune ligne ecrite", porteurs_de_lignes(salaries, application_id) == attendues,
         porteurs_de_lignes(salaries, application_id))


print("== Lancement par /v1 : un salarie vise est tenu ailleurs ==")
salaries, _, application_id = preparer_acces("ltenu")
conf = confirmation_de_lancement(application_id)
with Session(engine) as retenue:
    retenue.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": salaries["a"]})
    clic_refuse_sans_ecriture("clic /v1, salarie tenu", conf, salaries, application_id, [])
    retenue.rollback()

print("== Lancement par /v1 : la purge est en cours au clic ==")
salaries, acces, application_id = preparer_acces("lencours")
conf = confirmation_de_lancement(application_id)
resultat = {}
fil = threading.Thread(target=lambda: resultat.update(r=purge(salaries)))
with Session(engine) as retenue:
    retenue.execute(text("SELECT id FROM user_applications WHERE id = :i FOR UPDATE"), {"i": acces["b"]})
    pid_retenue = retenue.execute(text("SELECT pg_backend_pid()")).scalar()
    fil.start()
    show("la purge attend apres avoir verrouille ses salaries", attendre_blocages(1, pid_retenue))
    clic_refuse_sans_ecriture("clic /v1 pendant la purge", conf, salaries, application_id, [])
    retenue.rollback()
fil.join(60)
show("clic /v1 pendant la purge : la purge reussit", resultat.get("r", (0,))[0] == 200, resultat.get("r"))
fermer_revues()

def clic_avec_ajout(conf_id, ajout):
    """Clic joue dans ce processus : `ajout` s'execute entre le controle de la situation et l'ecriture de la revue."""
    origine = revues_rgpd_actions._situation_revue

    def situation_puis_ajout(*args, **kwargs):
        resultat = origine(*args, **kwargs)
        ajout()
        return resultat

    with Session(engine) as ses:
        conf = ses.get(Confirmation, conf_id)
        compte = ses.exec(select(Account).where(Account.username == ADMIN)).one()
        clic_admin = confirmations.Clic(account=compte, jti=conf.jti, empreinte=conf.empreinte, ip="127.0.0.1")
        revues_rgpd_actions._situation_revue = situation_puis_ajout
        debut = time.monotonic()
        try:
            recu = confirmations.valider(ses, conf_id, clic_admin)
        finally:
            revues_rgpd_actions._situation_revue = origine
        return recu["statut"], time.monotonic() - debut


def ajouter_acces(salarie_id, application_id):
    """Acces ajoute par une autre transaction ; elle n'attend aucun verrou plus de 2 s."""
    with Session(engine) as ses:
        ses.execute(text("SET LOCAL lock_timeout = '2s'"))
        ses.add(UserApplication(user_id=salarie_id, application_id=application_id))
        ses.commit()


def lignes_ecrites(application_ids):
    with Session(engine) as ses:
        noms = [ses.get(Application, i).nom for i in application_ids]
        return sorted(ses.exec(select(RevueLigne.user_id, RevueLigne.application).where(RevueLigne.application.in_(noms))).all())


def derniere_trace_lancement():
    with Session(engine) as ses:
        return ses.exec(select(AuditLog.detail).where(AuditLog.action == "revue_lancee").order_by(AuditLog.id.desc())).first()


print("== Lancement par /v1 : acces ajoute a un autre salarie pendant le clic ==")
salaries, _, application_id = preparer_acces("lajout")
conf = confirmation_de_lancement(application_id)
with Session(engine) as ses:
    nouveau = User(matricule="ZZ-TEST-PR-lajout-d", nom="FICTIF", prenom="ZZPR d")
    ses.add(nouveau)
    ses.commit()
    nouveau_id = nouveau.id
tenue = Session(engine)
liberation = threading.Timer(4, tenue.rollback)


def ajout_puis_fiche_tenue():
    ajouter_acces(nouveau_id, application_id)
    tenue.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": nouveau_id})
    liberation.start()


statut, duree = clic_avec_ajout(conf["id"], ajout_puis_fiche_tenue)
liberation.join()
tenue.close()
show("ajout sur un autre salarie : le clic reussit sans attendre sa fiche", statut == "validee" and duree < 3, (statut, duree))
ecrites = sorted(u for u, _ in lignes_ecrites([application_id]))
show("ajout sur un autre salarie : seuls les acces valides sont ecrits", ecrites == sorted(salaries.values()), ecrites)
show("ajout sur un autre salarie : la trace compte les lignes ecrites",
     derniere_trace_lancement() == "3 acces a revoir", derniere_trace_lancement())
fermer_revues()

print("== Lancement par /v1 : acces ajoute a un salarie deja verrouille ==")
salaries, _, application_id = preparer_acces("lverrou")
with Session(engine) as ses:
    autre = Application(nom="ZZPR application lverrou 2")
    ses.add(autre)
    ses.commit()
    autre_id = autre.id
s, r = call("POST", "/v1/revues?dry_run=true", {"entite_ids": [], "application_ids": [application_id, autre_id]},
            bearer=JETON, delegation=DELEGATION)
show("v1 : confirmation sur deux applications proposee", s == 200, (s, r))
ajout_passe = []


def ajout_sur_fiche_verrouillee():
    ajouter_acces(salaries["c"], autre_id)
    ajout_passe.append(True)


statut, _ = clic_avec_ajout(r["confirmation"]["id"], ajout_sur_fiche_verrouillee)
show("salarie deja verrouille : la creation de l'acces n'attend pas le clic", ajout_passe == [True], ajout_passe)
ecrites = lignes_ecrites([application_id, autre_id])
show("salarie deja verrouille : seuls les acces valides sont ecrits", statut == "validee" and len(ecrites) == 3, (statut, ecrites))
show("salarie deja verrouille : la trace compte les lignes ecrites",
     derniere_trace_lancement() == "3 acces a revoir", derniere_trace_lancement())
fermer_revues()

print("== Purge sans ligne de revue, ou sans salarie ==")
salaries, lignes, _ = preparer("vide")
s, r = call("POST", "/rgpd/purge", {"ids": []}, bearer=ADM)
show("ids=[] : personne n'est purge", s == 200 and r["count"] == 0, (s, r))
show("ids=[] : les lignes de revue restent", len(lignes_restantes(lignes)) == 3, lignes_restantes(lignes))
with Session(engine) as ses:
    for identifiant in lignes.values():
        ses.delete(ses.get(RevueLigne, identifiant))
    ses.commit()
s, r = purge(salaries)
show("sans ligne de revue : la purge reussit", s == 200 and r["count"] == 2, (s, r))
with Session(engine) as ses:
    restants = ses.exec(select(func.count(User.id)).where(User.id.in_([salaries["a"], salaries["b"]]))).one()
show("sans ligne de revue : salaries purges", restants == 0, restants)

print("== Refus sans droit ==")
salaries, lignes, _ = preparer("droits")
avant = traces()
call("POST", "/auth/accounts", {"username": "zz_purge_retraits", "password": TEST_PW, "role": "rh"}, bearer=ADM)
s, r = call("POST", "/auth/login", {"username": "zz_purge_retraits", "password": TEST_PW})
show("compte RH de test connecte", s == 200, s)
RH = r["access_token"] if s == 200 else None
for nom, jeton, attendu in (("sans authentification", None, 401), ("compte RH", RH, 403)):
    s_purge, _ = call("POST", "/rgpd/purge", {"ids": [salaries["a"]]}, bearer=jeton)
    s_conf, _ = call("POST", "/revues/retraits/confirmer", {"ids": list(lignes.values())}, bearer=jeton)
    show(f"{nom} : purge et confirmation refusees ({attendu})", (s_purge, s_conf) == (attendu, attendu), (s_purge, s_conf))
show("refus : lignes intactes et aucune trace",
     lignes_restantes(lignes) == {"a": "a_faire", "b": "a_faire", "c": "a_faire"} and not nouvelles_traces(avant),
     lignes_restantes(lignes))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
