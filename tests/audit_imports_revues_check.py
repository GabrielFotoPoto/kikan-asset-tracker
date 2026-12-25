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

"""Imports, revues d'acces et acces a l'ecran : la trace part avec l'action, sur une vraie API et un vrai journal PostgreSQL.

Chaque geste est joue trois fois : journal bloque (503 journal_occupe, rien de change, aucune trace), validation refusee par la
base (ni action ni trace), puis journal libre (fait, trace dans la reponse, une seule fois). Le meme import rejoue apres un 503
ne cree rien en double.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_imports_revues_check.py

Donnees fictives zz-* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import contextlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app import revue_acces  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Application, Asset, AuditAttente, AuditLog, EmployeeStatus, ImportLot, LoginAttempt,  # noqa: E402
                        RevueAcces, RevueLigne, User, UserApplication)
from app.revue_periode import ACTION_AUDIT, ACTION_AUDIT_APPLICATION  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
X = secrets.token_hex(3)
ACTIONS = ("import_reel", "import_annule", "api_users_import", "api_assets_import", "acces_applicatif",
           "acces_applicatif_retrait", "revue_lancee", "revue_decision", "revue_cloturee", "revue_retrait_confirme",
           "revue_retrait_anomalie", ACTION_AUDIT, ACTION_AUDIT_APPLICATION)
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail != "" else ""), flush=True)


def j(method, path, body=None, token=None):
    entetes = {"Content-Type": "application/json"} | ({"Authorization": "Bearer " + token} if token else {})
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers=entetes)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except TimeoutError:
        return 0, None  # la requete attend toujours le journal
    except urllib.error.HTTPError as e:
        brut = e.read()
        try:
            return e.code, json.loads(brut)
        except ValueError:
            return e.code, brut


def chrono(appel):
    debut = time.monotonic()
    resultat = appel()
    return resultat, round(time.monotonic() - debut, 2)


def dernier(modele):
    with Session(engine) as s:
        return s.exec(select(func.max(modele.id))).one() or 0


def traces(modele, depuis):
    with Session(engine) as s:
        return list(s.exec(select(modele).where(modele.id > depuis, col(modele.action).in_(ACTIONS)).order_by(col(modele.id))))


def attendre(condition, secondes=30):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.5)
    return False


def calme():
    """File versee et passage direct referme : le refus precedent ne raccourcit plus l'attente du suivant."""
    time.sleep(6)
    attendre(lambda: not en_file())


def en_file():
    with Session(engine) as s:
        return s.exec(select(AuditAttente.id)).first() is not None


@contextlib.contextmanager
def journal_bloque():
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


@contextlib.contextmanager
def validation_refusee(table):
    """La base refuse au moment de valider l'ecriture metier (declencheur differe sur `table`)."""
    with engine.begin() as c:
        c.execute(text("CREATE OR REPLACE FUNCTION zz_refus() RETURNS trigger LANGUAGE plpgsql AS "
                       "$$ BEGIN RAISE EXCEPTION 'zz_refus'; END $$"))
        c.execute(text(f"CREATE CONSTRAINT TRIGGER zz_refus AFTER INSERT OR UPDATE OR DELETE ON {table} "
                       "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION zz_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text(f"DROP TRIGGER zz_refus ON {table}"))


def resume(lignes):
    return sorted(t.action for t in lignes)


def importer(kind, csv):
    borne = "----zzimp"
    corps = (f'--{borne}\r\nContent-Disposition: form-data; name="file"; filename="zz.csv"\r\n'
             f"Content-Type: text/csv\r\n\r\n{csv}\r\n--{borne}--\r\n").encode()
    req = urllib.request.Request(B + f"/import/{kind}?dry_run=false", data=corps, method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=" + borne,
                                          "Authorization": "Bearer " + ADM})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except TimeoutError:
        return 0, None
    except urllib.error.HTTPError as e:
        brut = e.read()
        try:
            return e.code, json.loads(brut)
        except ValueError:
            return e.code, brut


def compter(modele, *conditions):
    with Session(engine) as s:
        return s.exec(select(func.count()).select_from(modele).where(*conditions)).one()


def lire(modele, ident, champ):
    with Session(engine) as s:
        return getattr(s.get(modele, ident), champ)


with Session(engine) as s:
    s.exec(delete(LoginAttempt))
    s.commit()
statut, corps = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = corps["access_token"] if statut == 200 else sys.exit("Connexion admin impossible")


def creer(chemin, corps, attendu=(200, 201)):
    statut, reponse = j("POST", chemin, corps, ADM)
    return reponse if statut in attendu else sys.exit(f"creation {chemin} : {statut} {reponse}")


ENTITE = creer("/entites", {"code": f"ZZ-IR-{X}", "nom": "ZZ Imports"})["id"]


def salarie(suffixe):
    return creer("/users", {"nom": "ZZ", "prenom": "Revue", "matricule": f"ZZ-TEST-{suffixe}-{X}", "statut": "actif",
                            "entite_id": ENTITE})["id"]


def application(suffixe):
    return creer("/applications", {"nom": f"ZZ {suffixe} {X}"})["id"]


def acces(uid, app):
    return creer(f"/users/{uid}/applications", {"application_id": app, "acces": True})["id"]


def lignes_revue():
    with Session(engine) as s:
        rid = s.exec(select(func.max(RevueAcces.id)).where(RevueAcces.titre == f"ZZ Lancee {X}")).one()
        return rid, list(s.exec(select(RevueLigne.id).where(RevueLigne.revue_id == rid).order_by(col(RevueLigne.id))))


def periode_courante():
    with Session(engine) as s:
        return revue_acces.periode_mois(s)


def champ_lignes(champ):
    return [lire(RevueLigne, i, champ) for i in lignes_revue()[1]]


print("== Preparation ==")
JETON = creer("/integrations/tokens", {"nom": f"zz-connecteur-{X}", "droits": ["users_ecriture", "assets_ecriture"],
                                       "portee_globale": True, "source": f"zz-{X}"})["jeton"]
_s, lot = importer("utilisateurs", f"matricule,nom,prenom\nZZ-TEST-ANNU-{X},ZZ,Annule")
LOT = lot.get("lot_id") or sys.exit(f"import prepare : {_s} {lot}")
IMPORTE, APPLI_IMPORT = salarie("IMPA"), application("Importee")
APPLI_REVUE = application("Revue")
acces(salarie("REV1"), APPLI_REVUE)
acces(salarie("REV2"), APPLI_REVUE)
SORTI, APPLI_SORTI = salarie("SORT"), application("Sortie")
UA_SORTI = acces(SORTI, APPLI_SORTI)
with Session(engine) as s:
    fiche = s.get(User, SORTI)
    fiche.statut = EmployeeStatus.sorti
    s.add(fiche)
    s.commit()
AJOUT, APPLI_AJOUT = salarie("AJOU"), application("Ajoutee")
RETIRE = salarie("RETI")
UA_RETIRE = acces(RETIRE, application("Retiree"))
APPLI_PERIODE = application("Periode")
TYPE = f"ZZ type {X}"
creer("/parametres/types", {"nom": TYPE})
periode = periode_courante()
NOUVELLE = 3 if periode != 3 else 6
LOT_V1 = {"items": [{"id_externe": f"zz-imp-{X}", "nom": "ZZ", "prenom": "Connecteur"}]}

# (nom, traces attendues, table refusee a la validation, appel, etat observable)
GESTES = [
    ("import de salaries", ["import_reel"], "users",
     lambda: importer("utilisateurs", f"matricule,nom,prenom\nZZ-TEST-CSV-{X},ZZ,Fichier"),
     lambda: compter(User, User.matricule == f"ZZ-TEST-CSV-{X}")),
    ("import d'acces", ["acces_applicatif", "import_reel"], "user_applications",
     lambda: importer("acces_applicatifs", f"matricule_utilisateur,application\nZZ-TEST-IMPA-{X},ZZ Importee {X}"),
     lambda: compter(UserApplication, UserApplication.user_id == IMPORTE)),
    ("annulation d'un import", ["import_annule"], "users",
     lambda: j("POST", f"/import/lots/{LOT}/annuler", None, ADM), lambda: lire(ImportLot, LOT, "statut")),
    ("lot /v1 de salaries", ["api_users_import"], "users",
     lambda: j("POST", "/v1/users/_batch", LOT_V1, JETON), lambda: compter(User, User.prenom == "Connecteur")),
    ("materiel /v1", ["api_assets_import"], "assets",
     lambda: j("PUT", f"/v1/assets/zz-pc-{X}", {"type": TYPE, "marque": "ZZ", "identifiant_interne": f"ZZ-V1-{X}"}, JETON),
     lambda: compter(Asset, Asset.identifiant_interne == f"ZZ-V1-{X}")),
    ("lancement d'une revue", ["revue_lancee"], "revues_acces",
     lambda: j("POST", "/revues", {"titre": f"ZZ Lancee {X}", "entite_ids": [ENTITE], "application_ids": [APPLI_REVUE]}, ADM),
     lambda: compter(RevueAcces, RevueAcces.titre == f"ZZ Lancee {X}")),
    ("decision de revue", ["revue_decision"], "revue_lignes",
     lambda: j("POST", f"/revues/{lignes_revue()[0]}/decisions", {"ids": lignes_revue()[1], "decision": "a_retirer"}, ADM),
     lambda: champ_lignes("decision")),
    ("cloture de revue", ["acces_applicatif", "revue_cloturee"], "revues_acces",
     lambda: j("POST", f"/revues/{lignes_revue()[0]}/cloturer", None, ADM),
     lambda: lire(RevueAcces, lignes_revue()[0], "statut")),
    ("retrait confirme", ["revue_retrait_confirme"], "revue_lignes",
     lambda: j("POST", "/revues/retraits/confirmer", {"ids": lignes_revue()[1]}, ADM), lambda: champ_lignes("retrait")),
    ("retrait d'anomalie", ["acces_applicatif", "revue_retrait_anomalie"], "user_applications",
     lambda: j("POST", "/revues/anomalies/retirer", {"ids": [UA_SORTI]}, ADM), lambda: lire(UserApplication, UA_SORTI, "acces")),
    ("periode globale", [ACTION_AUDIT], "settings",
     lambda: j("PUT", "/parametres/revue-acces", {"periode_mois": NOUVELLE, "periode_actuelle": periode}, ADM),
     lambda: periode_courante()),
    ("periode d'une application", [ACTION_AUDIT_APPLICATION], "applications",
     lambda: j("PUT", f"/parametres/revue-acces/applications/{APPLI_PERIODE}", {"periode_mois": 1, "periode_actuelle": None}, ADM),
     lambda: lire(Application, APPLI_PERIODE, "revue_periode_mois")),
    ("acces attribue a l'ecran", ["acces_applicatif"], "user_applications",
     lambda: j("POST", f"/users/{AJOUT}/applications", {"application_id": APPLI_AJOUT, "acces": True}, ADM),
     lambda: compter(UserApplication, UserApplication.user_id == AJOUT)),
    ("acces retire a l'ecran", ["acces_applicatif_retrait"], "user_applications",
     lambda: j("DELETE", f"/user-applications/{UA_RETIRE}", None, ADM),
     lambda: compter(UserApplication, UserApplication.user_id == RETIRE)),
]

for nom, attendues, table, appel, etat in GESTES:
    print(f"== {nom} ==")
    calme()
    avant, depart, file_depart = etat(), dernier(AuditLog), dernier(AuditAttente)
    with journal_bloque():
        (statut, reponse), duree = chrono(appel)
        inchange = etat() == avant
    show(f"{nom}, journal bloque : 503 journal_occupe, rien de change", statut == 503 and duree < (5 if "/v1" in nom else 15) and inchange
         and isinstance(reponse, dict) and str(reponse.get("detail", "")).startswith("Journal d'audit occup"), (statut, duree, inchange, reponse))
    calme()
    show(f"{nom}, journal bloque : aucune trace d'action", not traces(AuditLog, depart)
         and not traces(AuditAttente, file_depart), resume(traces(AuditLog, depart)))
    avant, depart, file_depart = etat(), dernier(AuditLog), dernier(AuditAttente)
    with validation_refusee(table):
        statut, _r = appel()
    show(f"{nom}, validation refusee : ni action ni trace", statut >= 400 and etat() == avant
         and not traces(AuditLog, depart) and not traces(AuditAttente, file_depart), (statut, resume(traces(AuditLog, depart)), _r))
    avant, depart = etat(), dernier(AuditLog)
    statut, reponse = appel()
    ecrites = resume(traces(AuditLog, depart))
    show(f"{nom}, journal libre : fait, trace dans la reponse", statut in (200, 201, 204) and etat() != avant
         and sorted(set(ecrites)) == attendues and ecrites.count(attendues[-1]) == 1,
         (statut, ecrites, reponse if statut >= 400 else ""))

print("== Rejeu et chaine ==")
show("meme lot /v1 rejoue : aucun salarie en double",
     j("POST", "/v1/users/_batch", LOT_V1, JETON)[0] == 200 and compter(User, User.prenom == "Connecteur") == 1)
show("chaine du journal intacte", j("GET", "/audit/integrite", token=ADM)[1].get("statut") == "ok")

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
