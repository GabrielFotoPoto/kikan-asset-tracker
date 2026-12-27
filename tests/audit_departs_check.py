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

"""Departs et suppressions : la trace part avec l'action, sur une vraie API et un vrai journal PostgreSQL.

Journal bloque : un depart, sa cloture, un constat aboutissent et leur trace rejoint le journal ensuite, a sa date ; la
suppression d'un salarie, d'un materiel ou d'une application repond 503 sans rien supprimer. Ecriture metier refusee : aucune
trace.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_departs_check.py

Donnees fictives zz-* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
from datetime import timedelta
import base64
import contextlib
import io
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")
from PIL import Image, ImageDraw  # noqa: E402
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, Application, AssignmentAsset, Asset, AuditAttente, AuditLog, LoginAttempt, PasswordResetToken,  # noqa: E402
                        Role, User, utcnow)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-" + secrets.token_urlsafe(16) + "-Aa1"
X = secrets.token_hex(3)
ACTIONS = ("depart_declare", "depart_cloture", "constat_non_restitution", "compte_portail_desactive", "api_depart",
           "suppression", "application_suppression")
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
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.loads(r.read() or b"null")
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


def resume(lignes):
    return sorted((t.action, t.actor, t.target) for t in lignes)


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
def file_refusee():
    """La base refuse toute insertion dans la file d'attente du journal."""
    with engine.begin() as c:
        c.execute(text("CREATE OR REPLACE FUNCTION zz_refus() RETURNS trigger LANGUAGE plpgsql AS "
                       "$$ BEGIN RAISE EXCEPTION 'zz_refus'; END $$"))
        c.execute(text("CREATE TRIGGER zz_refus BEFORE INSERT ON audit_attente FOR EACH ROW EXECUTE FUNCTION zz_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text("DROP TRIGGER zz_refus ON audit_attente"))


def pendant_une_autre_transaction(ordres, appel):
    """`appel` part pendant qu'une autre transaction a ecrit `ordres` sans avoir valide ; rend (a attendu, reponse)."""
    attente = text("SELECT 1 FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database() "
                   "AND :pid_bloquant = ANY(pg_blocking_pids(pid))")
    issue = {}
    with engine.connect() as autre:
        pid_autre = autre.execute(text("SELECT pg_backend_pid()")).scalar()
        for sql, valeurs in ordres:
            autre.execute(text(sql), valeurs)
        fil = threading.Thread(target=lambda: issue.update(r=appel()))
        fil.start()

        def en_attente():
            with engine.connect() as c:
                return c.execute(attente, {"pid_bloquant": pid_autre}).first() is not None

        attendre(lambda: en_attente() or not fil.is_alive(), 20)
        attendu = fil.is_alive()
        autre.commit()
    fil.join(60)
    return attendu, issue.get("r", (0, None))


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


with Session(engine) as s:
    s.exec(delete(LoginAttempt))
    s.commit()
statut, corps = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = corps["access_token"] if statut == 200 else sys.exit("Connexion admin impossible")


def creer(chemin, corps, token=None, attendu=201):
    statut, reponse = j("POST", chemin, corps, token or ADM)
    return reponse if statut == attendu else sys.exit(f"creation {chemin} : {statut} {reponse}")


def salarie(suffixe, **champs):
    corps = {"nom": "ZZ", "prenom": "Depart", "matricule": f"ZZ-TEST-{suffixe}-{X}", "statut": "actif", **champs}
    return creer("/users", corps)["id"]


def materiel(suffixe, **champs):
    return creer("/assets", {"identifiant_interne": f"ZZ-{suffixe}-{X}", "type": "PC", "marque": "ZZ", "statut": "stock",
                             **champs})["id"]


def compte(uid, role=Role.demandeur, lie=True):
    with Session(engine) as s:
        fiche = s.get(User, uid)
        nom = f"zz-compte-{uid}-{role.value}-{X}"
        acc = Account(username=nom, nom_affiche="ZZ", password_hash="x", role=role, actif=True,
                      user_id=uid if lie else None, email=None if lie else fiche.email)
        s.add(acc)
        s.commit()
        return acc.id


def actif(aid):
    with Session(engine) as s:
        acc = s.get(Account, aid)
        return (acc.actif, acc.token_epoch)


def statut_salarie(uid):
    with Session(engine) as s:
        u = s.get(User, uid)
        return None if u is None else u.statut.value


def existe(modele, ident):
    with Session(engine) as s:
        return s.get(modele, ident) is not None


def signature_b64():
    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)],
                             fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIGN = {"consent": True, "signature_image": signature_b64(), "strokes": 4, "duration_ms": 1800}
HIER = "2026-01-15"


def remettre(uid, *actifs):
    remise = creer("/assignments", {"user_id": uid, "asset_ids": list(actifs), "sans_charte": True})
    statut, reponse = j("POST", f"/assignments/{remise['id']}/sign", SIGN, ADM)
    return remise["id"] if statut in (200, 201) else sys.exit(f"signature : {statut} {reponse}")


def declarer(uid, token=None):
    return j("POST", f"/lifecycle/depart/{uid}", {"date_sortie": HIER}, token or ADM)


print("== Preparation ==")
ENTITE_A = creer("/entites", {"code": f"ZZ-A-{X}", "nom": "ZZ A"})["id"]
ENTITE_B = creer("/entites", {"code": f"ZZ-B-{X}", "nom": "ZZ B"})["id"]
creer("/auth/accounts", {"username": f"zz-rh-{X}", "role": "rh", "password": PW, "portee_globale": False,
                         "entite_ids": [ENTITE_A]})
RH = j("POST", "/auth/login", {"username": f"zz-rh-{X}", "password": PW})[1]["access_token"]
JETON = creer("/integrations/tokens", {"nom": f"zz-outil-{X}", "droits": ["depart_ecriture", "users_ecriture"],
                                       "portee_globale": True, "source": f"zz-{X}"})["jeton"]
statut, corps = j("PUT", f"/v1/users/zz-ext-{X}", {"nom": "ZZ", "prenom": "Outil"}, JETON)
EXT = corps["id"] if statut == 200 and corps.get("id") else sys.exit(f"fiche /v1 : {statut} {corps}")

DECLARE, CLOTURE = salarie("DECL"), salarie("CLOT", email=f"zz-clot-{X}@exemple.test")
PORTAIL, ROLE = compte(CLOTURE), compte(CLOTURE, role=Role.lecture, lie=False)
CONSTAT, RETOUR = salarie("CONS"), salarie("RETO")
PC_CONSTAT, PC_RETOUR = materiel("CONS"), materiel("RETO")
remettre(CONSTAT, PC_CONSTAT)
remettre(RETOUR, PC_RETOUR)
PORTAIL_RETOUR = compte(RETOUR)
statut, _r = declarer(RETOUR)
show("jeu de depart pret", statut == 200, statut)
statut, _r = declarer(CONSTAT)
show("jeu de constat pret", statut == 200, statut)
HORS = salarie("HORS", entite_id=ENTITE_B)
PC_HORS = materiel("HORS", entite_id=ENTITE_B)

SALARIE, SALARIES = salarie("SUPP"), [salarie("LOT1"), salarie("LOT2")]
ACTIF, ACTIFS = materiel("SUPP"), [materiel("LOT1"), materiel("LOT2")]
APPLI = creer("/applications", {"nom": f"ZZ Appli {X}"})["id"]

print("== 1. Journal bloque : les departs aboutissent ==")
calme()
debut, avant_blocage = dernier(AuditLog), utcnow()
monotone_avant = time.monotonic()
with journal_bloque():
    (statut, _r), duree = chrono(lambda: declarer(DECLARE))
    show("depart declare a l'ecran : aboutit sans attendre", statut == 200 and duree < 3
         and statut_salarie(DECLARE) == "en_depart", (statut, duree))
    declarer(CLOTURE)
    (statut, _r), duree = chrono(lambda: j("POST", f"/lifecycle/depart/{CLOTURE}/cloturer", None, ADM))
    show("cloture : aboutit sans attendre, compte portail coupe", statut == 200 and duree < 3
         and statut_salarie(CLOTURE) == "sorti" and actif(PORTAIL)[0] is False, (statut, duree, actif(PORTAIL)))
    show("un compte a role n'est ni desactive ni modifie", actif(ROLE) == (True, 0), actif(ROLE))
    (statut, _r), duree = chrono(lambda: j("POST", "/lifecycle/non-restitue",
                                           {"user_id": CONSTAT, "asset_ids": [PC_CONSTAT], "motif": "perte"}, ADM))
    show("constat de non-restitution : aboutit sans attendre", statut == 200 and duree < 3 and statut_salarie(CONSTAT) == "sorti",
         (statut, duree, _r))
    (statut, _r), duree = chrono(lambda: j("POST", "/lifecycle/restituer", {"user_id": RETOUR, **SIGN}, ADM))
    show("derniere restitution : cloture automatique, compte portail coupe", statut == 201 and statut_salarie(RETOUR) == "sorti"
         and actif(PORTAIL_RETOUR)[0] is False, (statut, duree))
    (statut, _r), duree = chrono(lambda: j("POST", f"/v1/users/zz-ext-{X}/depart", {"date_sortie": HIER}, JETON))
    show("depart declare par /v1 : aboutit sans attendre", statut == 200 and duree < 3 and statut_salarie(EXT) == "en_depart",
         (statut, duree, _r))
    monotone_fin = time.monotonic()
    fin_blocage = utcnow()
    time.sleep(3)

attendu = sorted([
    ("depart_declare", ADMIN, f"user:{DECLARE}"), ("depart_declare", ADMIN, f"user:{CLOTURE}"),
    ("depart_cloture", ADMIN, f"user:{CLOTURE}"), ("compte_portail_desactive", "systeme", f"user:{CLOTURE}"),
    ("constat_non_restitution", ADMIN, f"user:{CONSTAT}"), ("depart_cloture", "systeme", f"user:{CONSTAT}"),
    ("depart_cloture", "systeme", f"user:{RETOUR}"), ("compte_portail_desactive", "systeme", f"user:{RETOUR}"),
    ("api_depart", f"api:zz-outil-{X}", f"users/{EXT}")])
show("chaque trace au journal apres coup, une seule fois", attendre(lambda: resume(traces(AuditLog, debut)) == attendu),
     [x for x in attendu if x not in resume(traces(AuditLog, debut))] or resume(traces(AuditLog, debut)))
# Ecart net entre l'horloge murale et time.monotonic() sur la duree du blocage : un recul de l'horloge
# n'elargit les deux bornes que de cet ecart mesure ; sans ecart, les bornes restent celles d'origine.
ecart_horaire = max(0.0, (monotone_fin - monotone_avant) - (fin_blocage - avant_blocage).total_seconds())
marge = timedelta(seconds=ecart_horaire)
borne_avant = avant_blocage - marge
borne_apres = fin_blocage + marge
show("chaque trace garde sa date", all(borne_avant <= t.ts <= borne_apres for t in traces(AuditLog, debut)),
     (borne_avant, borne_apres, [t.ts for t in traces(AuditLog, debut)][:3]))

print("== 2. Journal bloque : les suppressions sont refusees ==")


def suppressions():
    return [
        ("salarie", "DELETE", f"/users/{SALARIE}", None, lambda: existe(User, SALARIE)),
        ("salaries en lot", "POST", "/users/suppression-lot", {"ids": SALARIES, "simulation": False},
         lambda: all(existe(User, i) for i in SALARIES)),
        ("materiel", "DELETE", f"/assets/{ACTIF}", None, lambda: existe(Asset, ACTIF)),
        ("materiels en lot", "POST", "/assets/suppression-lot", {"ids": ACTIFS, "simulation": False},
         lambda: all(existe(Asset, i) for i in ACTIFS)),
        ("application", "DELETE", f"/applications/{APPLI}", None, lambda: existe(Application, APPLI)),
    ]


for nom, methode, chemin, corps, present in suppressions():
    calme()
    depart, file_depart = dernier(AuditLog), dernier(AuditAttente)
    with journal_bloque():
        (statut, reponse), duree = chrono(lambda: j(methode, chemin, corps, ADM))
    show(f"suppression {nom} : 503 journal_occupe, rien supprime", statut == 503 and duree < 5 and present()
         and reponse.get("code") == "journal_occupe", (statut, duree))
    time.sleep(2)
    show(f"suppression {nom} refusee : aucune trace d'action", not traces(AuditLog, depart)
         and not traces(AuditAttente, file_depart), resume(traces(AuditLog, depart)))

print("== 3. Compte limite a l'entite A : meme refus qu'aujourd'hui, sans attente ni trace ==")
HORS_PORTEE = [
    ("depart", "POST", f"/lifecycle/depart/{HORS}", {"date_sortie": HIER}),
    ("cloture", "POST", f"/lifecycle/depart/{HORS}/cloturer", None),
    ("suppression salarie", "DELETE", f"/users/{HORS}", None),
    ("suppression salaries en lot", "POST", "/users/suppression-lot", {"ids": [HORS], "simulation": False}),
    ("suppression materiel", "DELETE", f"/assets/{PC_HORS}", None),
    ("suppression materiels en lot", "POST", "/assets/suppression-lot", {"ids": [PC_HORS], "simulation": False}),
    ("suppression application", "DELETE", f"/applications/{APPLI}", None),
]
calme()
libre = {nom: j(methode, chemin, corps, RH)[0] for nom, methode, chemin, corps in HORS_PORTEE}
show("departs hors portee : 404", libre["depart"] == libre["cloture"] == 404, libre)
depart, file_depart = dernier(AuditLog), dernier(AuditAttente)
with journal_bloque():
    bloque = {}
    for nom, methode, chemin, corps in HORS_PORTEE:
        (statut, _r), duree = chrono(lambda: j(methode, chemin, corps, RH))
        bloque[nom] = (statut, duree < 3)
show("journal bloque : memes refus, sans attendre", bloque == {nom: (s, True) for nom, s in libre.items()}, bloque)
time.sleep(2)
show("aucune trace d'action, objets intacts", not traces(AuditLog, depart) and not traces(AuditAttente, file_depart)
     and statut_salarie(HORS) == "actif" and existe(Asset, PC_HORS), resume(traces(AuditLog, depart)))

print("== 4. Ecriture metier refusee a la validation : aucune trace ==")
calme()
AUTRE = salarie("REFU")
for nom, table, methode, chemin, corps, inchange in [
        ("depart", "users", "POST", f"/lifecycle/depart/{AUTRE}", {"date_sortie": HIER},
         lambda: statut_salarie(AUTRE) == "actif")] + [(f"suppression {n}", {"salarie": "users", "salaries en lot": "users",
         "materiel": "assets", "materiels en lot": "assets", "application": "applications"}[n], m, c, b, p)
         for n, m, c, b, p in suppressions()]:
    depart, file_depart = dernier(AuditLog), dernier(AuditAttente)
    with validation_refusee(table):
        statut, _r = j(methode, chemin, corps, ADM)
    show(f"{nom} refusee : ni action ni trace", statut >= 500 and inchange() and not traces(AuditLog, depart)
         and not traces(AuditAttente, file_depart), statut)

print("== 5. Journal libre : une entree par objet ==")
calme()
for nom, methode, chemin, corps, present in suppressions():
    depart = dernier(AuditLog)
    statut, _r = j(methode, chemin, corps, ADM)
    action = "application_suppression" if nom == "application" else "suppression"
    cibles = {"salarie": [f"users/{SALARIE}"], "salaries en lot": [f"users/{i}" for i in SALARIES],
              "materiel": [f"assets/{ACTIF}"], "materiels en lot": [f"assets/{i}" for i in ACTIFS],
              "application": [f"applications/{APPLI}"]}[nom]
    show(f"suppression {nom} : faite, tracee dans la reponse", statut in (200, 204) and not present()
         and resume(traces(AuditLog, depart)) == sorted((action, ADMIN, c) for c in cibles),
         (statut, resume(traces(AuditLog, depart))))
print("== 6. Trace de depart impossible a mettre en file : rien n'est fait ==")
calme()
DECL2, CLOT2, CONS2, AUTO2 = salarie("DEC2"), salarie("CLO2"), salarie("CON2"), salarie("AUT2")
PC_CONS2, PC_GARDE, PC_AUTO2 = materiel("CON2"), materiel("GAR2"), materiel("AUT2")
# Une seule trace par geste : pas de compte portail a la cloture, un materiel sur deux au constat (sans cloture automatique).
remettre(CONS2, PC_CONS2, PC_GARDE)
remettre(AUTO2, PC_AUTO2)
for uid in (CLOT2, CONS2, AUTO2):
    declarer(uid)
attendre(lambda: not en_file())   # ces declarations au journal avant de prendre la borne
statut, corps = j("PUT", f"/v1/users/zz-ext2-{X}", {"nom": "ZZ", "prenom": "Second"}, JETON)
EXT2 = corps["id"] if statut == 200 and corps.get("id") else sys.exit(f"fiche /v1 : {statut} {corps}")
for nom, methode, chemin, corps, token, inchange in [
        ("depart a l'ecran", "POST", f"/lifecycle/depart/{DECL2}", {"date_sortie": HIER}, ADM,
         lambda: statut_salarie(DECL2) == "actif"),
        ("depart par /v1", "POST", f"/v1/users/zz-ext2-{X}/depart", {"date_sortie": HIER}, JETON,
         lambda: statut_salarie(EXT2) == "actif"),
        ("cloture", "POST", f"/lifecycle/depart/{CLOT2}/cloturer", None, ADM,
         lambda: statut_salarie(CLOT2) == "en_depart"),
        ("constat de non-restitution", "POST", "/lifecycle/non-restitue",
         {"user_id": CONS2, "asset_ids": [PC_CONS2], "motif": "perte"}, ADM, lambda: statut_salarie(CONS2) == "en_depart"),
        ("derniere restitution", "POST", "/lifecycle/restituer", {"user_id": AUTO2, **SIGN}, ADM,
         lambda: statut_salarie(AUTO2) == "en_depart")]:
    depart = dernier(AuditLog)
    with file_refusee():
        statut, _r = j(methode, chemin, corps, token)
    show(f"{nom}, file refusee : 500 et rien de change", statut == 500 and inchange() and not traces(AuditLog, depart),
         (statut, resume(traces(AuditLog, depart))))

print("== 7. Compte portail deja inactif : sessions et liens coupes quand meme au depart ==")
calme()
INACTIF = salarie("INAC")
PORTAIL3 = compte(INACTIF)
with Session(engine) as s:
    s.get(Account, PORTAIL3).actif = False
    s.add(PasswordResetToken(account_id=PORTAIL3, token_hash=f"zz-{X}-{secrets.token_hex(16)}", expire_le=utcnow()))
    s.commit()
declarer(INACTIF)
depart = dernier(AuditLog)
statut, _r = j("POST", f"/lifecycle/depart/{INACTIF}/cloturer", None, ADM)
with Session(engine) as s:
    liens = s.exec(select(PasswordResetToken.id).where(PasswordResetToken.account_id == PORTAIL3)).all()
show("cloture : sessions revoquees et liens supprimes", statut == 200 and actif(PORTAIL3) == (False, 1) and not liens,
     (statut, actif(PORTAIL3), len(liens)))
show("... sans annoncer une desactivation qui n'a pas eu lieu",
     attendre(lambda: any(t.action == "depart_cloture" for t in traces(AuditLog, depart)))
     and not any(t.action == "compte_portail_desactive" for t in traces(AuditLog, depart)), resume(traces(AuditLog, depart)))

print("== 8. Deux suppressions du meme objet : une seule, une seule trace ==")
calme()
PC_DOUBLE, PC_REMIS, APPLI_DOUBLE, APPLI_ACCES = materiel("DBL"), materiel("REM"), None, None
APPLI_DOUBLE = creer("/applications", {"nom": f"ZZ Double {X}"})["id"]
APPLI_ACCES = creer("/applications", {"nom": f"ZZ Acces {X}"})["id"]
AFFECTE = salarie("AFFE")
with Session(engine) as s:
    REMISE = s.exec(select(AssignmentAsset.assignment_id).where(AssignmentAsset.asset_id == PC_AUTO2)).first()
for nom, chemin, ordres, attendu, present in [
        ("materiel supprime entre-temps", f"/assets/{PC_DOUBLE}", [("DELETE FROM assets WHERE id = :i", {"i": PC_DOUBLE})],
         404, lambda: not existe(Asset, PC_DOUBLE)),
        ("application supprimee entre-temps", f"/applications/{APPLI_DOUBLE}",
         [("DELETE FROM applications WHERE id = :i", {"i": APPLI_DOUBLE})], 404, lambda: not existe(Application, APPLI_DOUBLE)),
        ("materiel remis entre-temps", f"/assets/{PC_REMIS}",
         [("SELECT id FROM assets WHERE id = :i FOR UPDATE", {"i": PC_REMIS}),
          ("INSERT INTO assignment_assets (assignment_id, asset_id) VALUES (:a, :i)", {"a": REMISE, "i": PC_REMIS})],
         409, lambda: existe(Asset, PC_REMIS)),
        ("acces attribue entre-temps", f"/applications/{APPLI_ACCES}",
         [("INSERT INTO user_applications (user_id, application_id, acces, date_maj) VALUES (:u, :a, true, now())",
           {"u": AFFECTE, "a": APPLI_ACCES})], 409, lambda: existe(Application, APPLI_ACCES))]:
    depart = dernier(AuditLog)
    attendu_verrou, (statut, _r) = pendant_une_autre_transaction(ordres, lambda: j("DELETE", chemin, None, ADM))
    time.sleep(2)
    show(f"{nom} : {attendu}, aucune trace de suppression",
         attendu_verrou and statut == attendu and present() and not traces(AuditLog, depart),
         (attendu_verrou, statut, resume(traces(AuditLog, depart))))

show("chaine du journal intacte", j("GET", "/audit/integrite", token=ADM)[1].get("statut") == "ok")

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
