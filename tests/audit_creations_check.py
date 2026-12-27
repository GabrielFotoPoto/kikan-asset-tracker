# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek, Claude).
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

"""Creations, signatures, chartes et deconnexion : la trace part avec l'action, sur une vraie API et un journal PostgreSQL.

Sprint S7. Le journal est libre, puis bloque (la trace est versee une fois ensuite). La mise en file refusee par la
base annule l'action (la trace est dans sa transaction), une signature refusee ne laisse ni signature ni trace. Les
traces ne portent ni nom, ni e-mail, ni matricule.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_creations_check.py

Donnees fictives zz-* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import base64
import contextlib
import datetime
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
import jwt  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.auth import ALGO, SECRET  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, Application, Asset, Assignment, AuditAttente, AuditLog, LoginAttempt, Policy,  # noqa: E402
                        Signature, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-" + secrets.token_urlsafe(16) + "-Aa1"
X = secrets.token_hex(3)
ACTIONS = ("salarie_creation", "materiel_creation", "application_creation", "remise_creation", "remise_signee",
           "charte_deposee", "charte_archivee", "logout")
NOM = f"ZZNOM{X}"
PRENOM = f"ZZPRENOM{X}"
EMAIL_BASE = f"zz-courriel-{X}"
MATRICULE_BASE = f"ZZ-TEST-MAT-{X}"
DONNEES_SENSIBLES = (NOM, PRENOM, EMAIL_BASE, MATRICULE_BASE)
debut = time.monotonic()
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
    except TimeoutError:
        return 0, None
    except urllib.error.HTTPError as e:
        brut = e.read()
        try:
            return e.code, json.loads(brut)
        except ValueError:
            return e.code, brut


def dernier(modele):
    with Session(engine) as s:
        return s.exec(select(func.max(modele.id))).one() or 0


def traces(modele, depuis):
    with Session(engine) as s:
        return list(s.exec(select(modele).where(modele.id > depuis, col(modele.action).in_(ACTIONS))
                           .order_by(col(modele.id))))


def en_file():
    with Session(engine) as s:
        return s.exec(select(AuditAttente.id)).first() is not None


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


def borne():
    if not attendre(lambda: not en_file(), 30):
        sys.exit("file d'audit non vide avant une borne")
    return dernier(AuditLog), dernier(AuditAttente)


def resume(lignes):
    return sorted(t.action for t in lignes)


def cible(lignes, attendue):
    return [t.target for t in lignes] == [attendue]


def compter(modele, *conditions):
    with Session(engine) as s:
        return s.exec(select(func.count()).select_from(modele).where(*conditions)).one()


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
        c.execute(text(f"DROP TRIGGER IF EXISTS zz_refus ON {table}"))
        c.execute(text(f"CREATE CONSTRAINT TRIGGER zz_refus AFTER INSERT OR UPDATE OR DELETE ON {table} "
                       "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION zz_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text(f"DROP TRIGGER IF EXISTS zz_refus ON {table}"))
            c.execute(text("DROP FUNCTION IF EXISTS zz_refus()"))


@contextlib.contextmanager
def trace_refusee(action):
    """La base refuse la mise en file de cette trace : l'action, dans la meme transaction, doit etre annulee avec elle."""
    with engine.begin() as c:
        c.execute(text("CREATE OR REPLACE FUNCTION zz_refus() RETURNS trigger LANGUAGE plpgsql AS "
                       "$$ BEGIN RAISE EXCEPTION 'zz_refus'; END $$"))
        c.execute(text("DROP TRIGGER IF EXISTS zz_refus ON audit_attente"))
        c.execute(text("CREATE TRIGGER zz_refus BEFORE INSERT ON audit_attente FOR EACH ROW "
                       f"WHEN (NEW.action = '{action}') EXECUTE FUNCTION zz_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text("DROP TRIGGER IF EXISTS zz_refus ON audit_attente"))
            c.execute(text("DROP FUNCTION IF EXISTS zz_refus()"))


depart_suite = dernier(AuditLog), dernier(AuditAttente)
with Session(engine) as s:
    s.exec(delete(LoginAttempt))
    s.commit()
statut, corps = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = corps["access_token"] if statut == 200 and isinstance(corps, dict) else sys.exit("Connexion admin impossible")


def creer(chemin, corps, attendu=(200, 201)):
    statut, reponse = j("POST", chemin, corps, ADM)
    return reponse if statut in attendu else sys.exit(f"creation {chemin} : {statut} {reponse}")


ENTITE = creer("/entites", {"code": f"ZZCRE-{X}", "nom": "ZZ Creations"})["id"]
ENTITE_CHARTE = creer("/entites", {"code": f"ZZCH-{X}", "nom": "ZZ Charte"})["id"]


def salarie(suffixe):
    return creer("/users", {"nom": NOM, "prenom": PRENOM,
                            "email": f"{EMAIL_BASE}-{suffixe.lower()}@exemple.test",
                            "matricule": f"{MATRICULE_BASE}-{suffixe}", "statut": "actif",
                            "entite_id": ENTITE})["id"]


def materiel(suffixe):
    return creer("/assets", {"identifiant_interne": f"ZZ-TEST-A-{suffixe}-{X}", "type": "PC", "marque": "ZZ",
                             "modele": "ZZ", "numero_serie": f"ZZ-TEST-SN-{suffixe}-{X}", "statut": "stock",
                             "entite_id": ENTITE})["id"]


def application(suffixe):
    return creer("/applications", {"nom": f"ZZ-TEST-APP-{suffixe}-{X}", "description": "ZZ",
                                   "entite_id": ENTITE})["id"]


def remise(uid, aid):
    return creer("/assignments", {"user_id": uid, "asset_ids": [aid], "sans_charte": True})["id"]


def sign_payload():
    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)],
                             fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return {"consent": True, "signature_image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
            "strokes": 4, "duration_ms": 1800}


SIGN = sign_payload()


def make_pdf():
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(100, 750, "ZZ-TEST charte")
    c.showPage()
    c.save()
    return buf.getvalue()


def upload(titre, entite_id):
    bd = "----kikanCRE"
    parts = [
        f'--{bd}\r\nContent-Disposition: form-data; name="titre"\r\n\r\n{titre}\r\n'.encode(),
        f'--{bd}\r\nContent-Disposition: form-data; name="entite_id"\r\n\r\n{entite_id}\r\n'.encode(),
        (f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="zz-charte.pdf"\r\n'
         "Content-Type: application/pdf\r\n\r\n").encode() + make_pdf() + b"\r\n",
        f"--{bd}--\r\n".encode(),
    ]
    req = urllib.request.Request(B + "/policies", data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=" + bd,
                                          "Authorization": "Bearer " + ADM})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        brut = e.read()
        try:
            return e.code, json.loads(brut)
        except ValueError:
            return e.code, brut


LECT_USER = f"zz-cre-lect-{X}"
statut, corps = j("POST", "/auth/accounts", {"username": LECT_USER, "password": PW, "role": "lecture",
                                             "portee_globale": True}, ADM)
if statut not in (200, 201):
    sys.exit(f"creation compte lecture : {statut} {corps}")
statut, corps = j("POST", "/auth/login", {"username": LECT_USER, "password": PW})
LECT = corps["access_token"] if statut == 200 and isinstance(corps, dict) else sys.exit("Connexion lecture impossible")

print("== Criteres 1 et 2 : creations, journal libre puis journal bloque ==", flush=True)


def geste_salarie(suffixe):
    corps = {"nom": NOM, "prenom": PRENOM, "email": f"{EMAIL_BASE}-{suffixe.lower()}@exemple.test",
             "matricule": f"{MATRICULE_BASE}-{suffixe}", "statut": "actif", "entite_id": ENTITE}

    def appel():
        statut, reponse = j("POST", "/users", corps, ADM)
        return statut, reponse, (reponse or {}).get("id") if isinstance(reponse, dict) else None

    return appel


def geste_materiel(suffixe):
    corps = {"identifiant_interne": f"ZZ-TEST-A-{suffixe}-{X}", "type": "PC", "marque": "ZZ", "modele": "ZZ",
             "numero_serie": f"ZZ-TEST-SN-{suffixe}-{X}", "statut": "stock", "entite_id": ENTITE}

    def appel():
        statut, reponse = j("POST", "/assets", corps, ADM)
        return statut, reponse, (reponse or {}).get("id") if isinstance(reponse, dict) else None

    return appel


def geste_application(suffixe):
    corps = {"nom": f"ZZ-TEST-APP-{suffixe}-{X}", "description": "ZZ", "entite_id": ENTITE}

    def appel():
        statut, reponse = j("POST", "/applications", corps, ADM)
        return statut, reponse, (reponse or {}).get("id") if isinstance(reponse, dict) else None

    return appel


def geste_remise(suffixe):
    uid = salarie(f"U{suffixe}")
    aid = materiel(f"M{suffixe}")

    def appel():
        statut, reponse = j("POST", "/assignments", {"user_id": uid, "asset_ids": [aid], "sans_charte": True}, ADM)
        return statut, reponse, (reponse or {}).get("id") if isinstance(reponse, dict) else None

    return appel


GESTES = [
    ("salarie", "salarie_creation", "users", geste_salarie, User),
    ("materiel", "materiel_creation", "assets", geste_materiel, Asset),
    ("application", "application_creation", "applications", geste_application, Application),
    ("remise", "remise_creation", "remises", geste_remise, Assignment),
]

for idx, (nom, attendu, prefixe, fabrique, modele) in enumerate(GESTES):
    appel_bloque = fabrique(f"B{idx}")
    appel_libre = fabrique(f"F{idx}")
    appel_refuse = fabrique(f"R{idx}")
    calme()
    depart, file_depart = borne()
    statut_libre, reponse_libre, ident_libre = appel_libre()
    attendre(lambda: len(traces(AuditLog, depart)) >= 1, 5)
    ecrites_libre = traces(AuditLog, depart)
    show(f"critere 1 journal libre {nom} : une trace {attendu} avec identifiant",
         statut_libre == 201 and ident_libre is not None
         and compter(modele, modele.id == ident_libre) == 1
         and resume(ecrites_libre) == [attendu] and cible(ecrites_libre, f"{prefixe}/{ident_libre}"),
         (statut_libre, ident_libre, resume(ecrites_libre), reponse_libre if statut_libre >= 400 else ""))
    calme()
    depart, file_depart = borne()
    with journal_bloque():
        statut_bloque, reponse_bloque, ident_bloque = appel_bloque()
    calme()
    ecrites_bloque = traces(AuditLog, depart)
    show(f"critere 2 journal bloque {nom} : action aboutit, trace versee une fois ensuite",
         statut_bloque == 201 and ident_bloque is not None
         and compter(modele, modele.id == ident_bloque) == 1
         and resume(ecrites_bloque) == [attendu] and cible(ecrites_bloque, f"{prefixe}/{ident_bloque}")
         and not traces(AuditAttente, file_depart),
         (statut_bloque, ident_bloque, resume(ecrites_bloque), reponse_bloque if statut_bloque >= 400 else ""))
    calme()
    depart, file_depart = borne()
    avant = compter(modele)
    with trace_refusee(attendu):
        statut_refus, _, _ = appel_refuse()
    show(f"atomicite {nom} : trace refusee par la base, rien n'est cree ni trace",
         statut_refus >= 400 and compter(modele) == avant and not traces(AuditLog, depart),
         (statut_refus, avant, compter(modele), resume(traces(AuditLog, depart))))

print("== Criteres 1 a 4 : signature, refus de validation, chartes, logout ==", flush=True)

uid_sign = salarie("SIGNU")
aid_sign = materiel("SIGNA")
rid_sign = remise(uid_sign, aid_sign)
calme()
depart, file_depart = borne()
statut, reponse = j("POST", f"/assignments/{rid_sign}/sign", SIGN, ADM)
attendre(lambda: any(t.action == "remise_signee" for t in traces(AuditLog, depart)), 5)
ecrites = traces(AuditLog, depart)
sig_id = reponse.get("id") if isinstance(reponse, dict) else None
show("critere 1 extension journal libre remise signee : une trace remise_signee avec identifiant",
     statut == 201 and sig_id is not None and compter(Signature, Signature.id == sig_id) == 1
     and resume(ecrites) == ["remise_signee"] and cible(ecrites, f"remises/{rid_sign}")
     and ecrites[0].detail == f"signature={sig_id}",
     (statut, rid_sign, sig_id, resume(ecrites)))
calme()

uid_ref = salarie("REFU")
aid_ref = materiel("REFA")
rid_ref = remise(uid_ref, aid_ref)
calme()
depart, file_depart = borne()
avant_sig = compter(Signature, Signature.assignment_id == rid_ref)
with validation_refusee("signatures"):
    statut, reponse = j("POST", f"/assignments/{rid_ref}/sign", SIGN, ADM)
apres_sig = compter(Signature, Signature.assignment_id == rid_ref)
trace_ref = [t.action for t in traces(AuditLog, depart) if t.action == "remise_signee"]
file_ref = [t.action for t in traces(AuditAttente, file_depart) if t.action == "remise_signee"]
show("critere 3 validation refusee signature : ni signature ni trace remise_signee",
     statut >= 400 and avant_sig == apres_sig == 0 and not trace_ref and not file_ref,
     (statut, avant_sig, apres_sig, trace_ref, file_ref))
calme()
with trace_refusee("remise_signee"):
    statut, _ = j("POST", f"/assignments/{rid_ref}/sign", SIGN, ADM)
show("atomicite signature : trace refusee par la base, aucune signature",
     statut >= 400 and compter(Signature, Signature.assignment_id == rid_ref) == 0, statut)
calme()

avant = compter(Policy)
with trace_refusee("charte_deposee"):
    statut, _ = upload(f"ZZ-TEST-CHARTE-R-{X}", ENTITE_CHARTE)
show("atomicite depot de charte : trace refusee par la base, aucune charte",
     statut >= 400 and compter(Policy) == avant, (statut, avant, compter(Policy)))
calme()

depart, file_depart = borne()
statut, reponse = upload(f"ZZ-TEST-CHARTE-{X}", ENTITE_CHARTE)
pid = reponse.get("id") if isinstance(reponse, dict) else None
attendre(lambda: any(t.action == "charte_deposee" for t in traces(AuditLog, depart)), 5)
ecrites = traces(AuditLog, depart)
show("table journal libre charte deposee : une trace charte_deposee avec identifiant",
     statut == 201 and pid is not None and compter(Policy, Policy.id == pid) == 1
     and resume(ecrites) == ["charte_deposee"] and cible(ecrites, f"chartes/{pid}"),
     (statut, pid, resume(ecrites)))
calme()
with trace_refusee("charte_archivee"):
    statut, _ = j("POST", f"/policies/{pid}/archiver", None, ADM)
show("atomicite archivage : trace refusee par la base, la charte reste active",
     statut >= 400 and compter(Policy, Policy.id == pid, Policy.statut == "active") == 1, statut)
calme()
depart, file_depart = borne()
statut, reponse = j("POST", f"/policies/{pid}/archiver", None, ADM)
attendre(lambda: any(t.action == "charte_archivee" for t in traces(AuditLog, depart)), 5)
ecrites = traces(AuditLog, depart)
show("table journal libre charte archivee : une trace charte_archivee avec identifiant",
     statut == 200 and resume(ecrites) == ["charte_archivee"] and cible(ecrites, f"chartes/{pid}"),
     (statut, pid, resume(ecrites)))
calme()

def requetes_bloquees(pid_bloquant):
    with engine.connect() as c:
        return c.execute(text(
            "WITH RECURSIVE attentes AS ("
            " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
            " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            "), bloques(pid, bloquant) AS ("
            " SELECT pid, unnest(bloquants) FROM attentes"
            " UNION"
            " SELECT b.pid, unnest(a.bloquants) FROM bloques b"
            " JOIN attentes a ON a.pid = b.bloquant)"
            " SELECT count(DISTINCT pid) FROM bloques WHERE bloquant = :pid_bloquant"
        ), {"pid_bloquant": pid_bloquant}).scalar_one()


statut, reponse = upload(f"ZZ-TEST-CHARTE-C-{X}", ENTITE_CHARTE)
pid_course = reponse["id"] if statut == 201 else sys.exit(f"depot de charte : {statut} {reponse}")
calme()
depart, file_depart = borne()
statuts = []
fils = [threading.Thread(target=lambda: statuts.append(j("POST", f"/policies/{pid_course}/archiver", None, ADM)[0]))
        for _ in range(4)]
# La ligne est tenue ici jusqu'a ce que les quatre requetes attendent : elles se croisent a coup sur.
with engine.connect() as verrou:
    pid_verrou = verrou.execute(text("SELECT pg_backend_pid()")).scalar()
    verrou.execute(text("SELECT id FROM policies WHERE id = :i FOR UPDATE"), {"i": pid_course})
    for fil in fils:
        fil.start()
    ensemble = attendre(lambda: requetes_bloquees(pid_verrou) >= 4, 20)
    verrou.rollback()
for fil in fils:
    fil.join(100)
calme()
ecrites = traces(AuditLog, depart)
show("4 archivages simultanes : un seul 200, trois 409, une seule trace",
     ensemble and sorted(statuts) == [200, 409, 409, 409] and resume(ecrites) == ["charte_archivee"],
     (ensemble, sorted(statuts), resume(ecrites)))

depart, file_depart = borne()
statut, reponse = j("POST", "/applications", {"nom": f"ZZ-TEST-403-{X}", "entite_id": ENTITE}, LECT)
show("critere 6 compte lecture : POST /applications refuse 403, aucune trace application_creation",
     statut == 403 and compter(Application, Application.nom == f"ZZ-TEST-403-{X}") == 0
     and not [t for t in traces(AuditLog, depart) + traces(AuditAttente, file_depart)
              if t.action == "application_creation"],
     (statut, reponse))
calme()

depart, file_depart = borne()
statut, reponse = j("POST", "/auth/logout", None, LECT)
attendre(lambda: any(t.action == "logout" for t in traces(AuditLog, depart)), 5)
ecrites = traces(AuditLog, depart)
show("critere 4 logout avec session : une trace logout avec le compte",
     statut == 204 and resume(ecrites) == ["logout"]
     and any(LECT_USER in f"{t.actor or ''} {t.target or ''} {t.detail or ''}" for t in ecrites),
     (statut, LECT_USER, resume(ecrites)))
calme()
depart, file_depart = borne()
statut_revoque, _ = j("POST", "/auth/logout", None, LECT)
statut_anonyme, _ = j("POST", "/auth/logout", None, None)
show("critere 5 logout sans jeton ou jeton deja revoque : 204 et aucune trace logout",
     statut_revoque == 204 and statut_anonyme == 204
     and not [t for t in traces(AuditLog, depart) + traces(AuditAttente, file_depart)
              if t.action == "logout"],
     (statut_revoque, statut_anonyme))

calme()
statut, corps = j("POST", "/auth/login", {"username": LECT_USER, "password": PW})
LECT = corps["access_token"] if statut == 200 and isinstance(corps, dict) else sys.exit("Reconnexion lecture impossible")
calme()
depart, file_depart = borne()
with journal_bloque():
    statut, _ = j("POST", "/auth/logout", None, LECT)
calme()
ecrites = traces(AuditLog, depart)
show("critere 4 logout journal bloque : 204, trace versee une fois ensuite",
     statut == 204 and resume(ecrites) == ["logout"] and ecrites[0].actor == LECT_USER
     and not traces(AuditAttente, file_depart), (statut, resume(ecrites)))
# La trace HTTP de la meme requete suit celle de logout : si logout avait attendu le journal (1 s au moins), l'ecart le
# montrerait. Les dates sont posees par le serveur : ni le reseau ni le hachage n'entrent dans la mesure.
with Session(engine) as s:
    http = s.exec(select(AuditLog).where(AuditLog.id > depart, AuditLog.action == "POST /auth/logout")).first()
ecart = (http.ts - ecrites[0].ts).total_seconds() if http and ecrites else None
show("logout journal bloque : la trace est rangee sans attendre le journal", ecart is not None and 0 <= ecart < 0.8,
     ecart)

calme()


def jeton_de_lecture(expire_dans_s):
    maintenant = int(time.time())
    return jwt.encode({"sub": LECT_USER, "act": LECT_USER, "role": "lecture", "te": 0, "jti": secrets.token_urlsafe(16),
                       "iat": maintenant - 7200, "oiat": maintenant - 7200, "exp": maintenant + expire_dans_s},
                      SECRET, algorithm=ALGO)


depart, file_depart = borne()
# Temoin : le meme jeton non echu est accepte, donc seul son echeance distingue le suivant.
statut_temoin, _ = j("GET", "/auth/me", None, jeton_de_lecture(3600))
statut, _ = j("POST", "/auth/logout", None, jeton_de_lecture(-3600))
show("logout avec un jeton expire : 204 et aucune trace logout",
     statut_temoin == 200 and statut == 204
     and not [t for t in traces(AuditLog, depart) + traces(AuditAttente, file_depart) if t.action == "logout"],
     (statut_temoin, statut))

email_demandeur = f"{EMAIL_BASE}-dema@exemple.test"
reponse = creer(f"/users/{salarie('DEMA')}/compte-demandeur", {"mode": "mot_de_passe"})
with Session(engine) as s:
    compte_demandeur = s.exec(select(Account.id).where(Account.username == email_demandeur)).one()
statut, corps = j("POST", "/auth/login", {"username": email_demandeur, "password": reponse["mot_de_passe_provisoire"]})
jeton = corps["access_token"] if statut == 200 and isinstance(corps, dict) else sys.exit("Connexion demandeur impossible")
calme()
depart, file_depart = borne()
statut, _ = j("POST", "/auth/logout", None, jeton)
attendre(lambda: any(t.action == "logout" for t in traces(AuditLog, depart)), 5)
ecrites = traces(AuditLog, depart)
show("logout d'un compte demandeur : trace au nom dem-<id>, jamais l'e-mail",
     statut == 204 and [(t.action, t.actor) for t in ecrites] == [("logout", f"dem-{compte_demandeur}")]
     and email_demandeur not in f"{ecrites[0].actor} {ecrites[0].target} {ecrites[0].detail}",
     (statut, len(ecrites), [t.actor.startswith("dem-") for t in ecrites]))


calme()
statut, corps = j("POST", "/auth/login", {"username": LECT_USER, "password": PW})
LECT = corps["access_token"] if statut == 200 and isinstance(corps, dict) else sys.exit("Reconnexion lecture impossible")
calme()
depart, file_depart = borne()
# En-tete Authorization non Bearer (proxy, authentification basique) : le jeton ferme est celui du cookie.
req = urllib.request.Request(B + "/auth/logout", method="POST", headers={
    "Authorization": "Basic zz", "Cookie": f"kikan_session={LECT}", "X-Kikan-Request": "1"})
with urllib.request.urlopen(req, timeout=90) as r:
    statut = r.status
attendre(lambda: any(t.action == "logout" for t in traces(AuditLog, depart)), 5)
ecrites = traces(AuditLog, depart)
statut_apres, _ = j("GET", "/auth/me", None, LECT)
show("logout par cookie avec un Authorization non Bearer : jeton revoque, trace au nom du compte",
     statut == 204 and statut_apres == 401 and [(t.action, t.actor) for t in ecrites] == [("logout", LECT_USER)],
     (statut, statut_apres, [(t.action, t.actor) for t in ecrites]))

calme()
toutes = traces(AuditLog, depart_suite[0]) + traces(AuditAttente, depart_suite[1])
textes = [f"{t.target or ''} {t.detail or ''}".lower() for t in toutes]
show("traces sans nom, e-mail ni matricule dans la cible ni le detail",
     len(textes) >= 8 and all(s.lower() not in t for t in textes for s in DONNEES_SENSIBLES),
     f"{len(textes)} trace(s) examinee(s)")

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec en {time.monotonic() - debut:.1f} s")
sys.exit(1 if fails else 0)
