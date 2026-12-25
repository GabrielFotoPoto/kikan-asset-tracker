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

from app.db import engine  # noqa: E402
from app.models import Application, AuditLog, RevueAcces, RevueLigne, User, UserApplication  # noqa: E402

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


def call(method, path, payload=None, bearer=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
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


def attendre_blocages(nombre, delai=20):
    """Vrai des que `nombre` requetes de la base attendent un verrou."""
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            if s.exec(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                           "AND datname = current_database()")).one()[0] >= nombre:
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
        fils[0].start()
        premier_bloque = attendre_blocages(1)
        fils[1].start()
        second_bloque = attendre_blocages(2)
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
