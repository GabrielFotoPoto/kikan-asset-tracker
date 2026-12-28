# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Securite des tickets, purges en base et suppression de piece jointe : une action = sa trace, jamais l'une sans l'autre.

Couvre les 8 criteres du sprint S4 sur une vraie API et un vrai journal PostgreSQL :
1. Qualification incident a l'ecran journal bloque -> 503, niveau inchange, aucune trace, aucun e-mail d'alerte (+ dossier).
2. Demande assistant de qualification + validation refusee par la base -> ni changement ni trace ; clic suivant -> 1 trace.
3. Suspicion effacee (ecran, nature, qualification) -> 1 seule trace ticket_suspicion_effacee (et 503 journal bloque).
4. Signalement /v1 journal bloque -> ticket cree, trace en file puis versee une seule fois (+ suspicion effacee par PUT /v1).
5. Purge tickets clos journal bloque -> 503, rien d'anonymise, aucun fichier deplace (+ violations et stats tickets).
6. Suppression piece jointe a l'ecran journal bloque -> 503, ligne et fichier conserves.
7. Tache periodique journal bloque -> demandes de poste et VM conservees, suite du cycle (chartes orphelines) executee.
8. Droits : compte rh sur POST /tickets/{id}/securite/niveau -> 403, niveau inchange, aucune trace ticket_securite_niveau.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_tickets_purges_check.py

Donnees fictives ZZ-* / zz-* (nettoyage en fin de script). Code de sortie 1 si un test echoue.
"""
import contextlib
from datetime import datetime, timedelta
import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app import filestore, purge, reminders, tickets  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, ApiDelegation, ApiToken, Attachment, AuditAttente, AuditLog, Confirmation, Entite,  # noqa: E402
                        ExternalLink, LoginAttempt, MachineVirtuelle, PosteDemande, PurgeDocument, Setting, Ticket,
                        TicketSecurityDetail, User, VmSource, utcnow)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
X = secrets.token_hex(3).upper()
PW = "Zz-" + secrets.token_urlsafe(14) + "-Aa1"
ACTIONS = (
    "ticket_securite_niveau", "ticket_securite_maj", "ticket_suspicion_effacee",
    "api_ticket_securite_niveau", "api_ticket_securite_maj", "confirmation_validee",
    "ticket_creation", "rgpd_purge_tickets", "rgpd_purge_violations", "rgpd_purge_stats_tickets",
    "pj_suppression", "vm_purge", "postes_demandes_purge",
)
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:260] if detail != "" else ""), flush=True)


def call(method, path, body=None, *, bearer=None, cookie=None, delegation=None):
    entetes = {"Content-Type": "application/json"}
    if bearer:
        entetes["Authorization"] = "Bearer " + bearer
    if cookie:
        entetes["Cookie"] = "kikan_session=" + cookie
        entetes["X-Kikan-Request"] = "1"
    if delegation:
        entetes["X-Kikan-Delegation"] = delegation
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(B + path, data=data, method=method, headers=entetes)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            brut = r.read()
            return r.status, (json.loads(brut) if brut else None)
    except TimeoutError:
        return 0, None
    except urllib.error.HTTPError as e:
        brut = e.read()
        try:
            return e.code, (json.loads(brut) if brut else None)
        except ValueError:
            return e.code, brut.decode("utf-8", errors="replace")


def upload_txt(path, filename, content, token):
    borne = "----zzs4pj" + X
    corps = (
        f"--{borne}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: text/plain\r\n\r\n"
    ).encode("ascii") + content + f"\r\n--{borne}--\r\n".encode("ascii")
    req = urllib.request.Request(
        B + path, data=corps, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={borne}", "Authorization": "Bearer " + token},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def dernier(modele):
    with Session(engine) as s:
        return s.exec(select(func.max(modele.id))).one() or 0


def en_file():
    with Session(engine) as s:
        return s.exec(select(AuditAttente.id)).first() is not None


def attendre(condition, secondes=30):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.4)
    return False


def attendre_verrous(nb_attentes, pids_bloquants, secondes=5):
    if isinstance(pids_bloquants, int):
        pids_bloquants = [pids_bloquants]
    pids_bloquants = [int(p) for p in pids_bloquants]
    params = {f"p{i}": pid for i, pid in enumerate(pids_bloquants)}
    filtre = " OR ".join(f"bloquant = :p{i}" for i in range(len(pids_bloquants)))
    requete = (
        "WITH RECURSIVE attentes AS ("
        " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
        " WHERE datname = current_database() AND pid <> pg_backend_pid() AND wait_event_type = 'Lock'"
        "), bloques(pid, bloquant) AS ("
        " SELECT pid, unnest(bloquants) FROM attentes"
        " UNION"
        " SELECT b.pid, unnest(a.bloquants) FROM bloques b JOIN attentes a ON a.pid = b.bloquant)"
        f" SELECT count(DISTINCT pid) FROM bloques WHERE {filtre}"
    )
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        with engine.connect() as c:
            n = c.execute(text(requete), params).scalar() or 0
        if n >= nb_attentes:
            return True
        time.sleep(0.05)
    return False


def calme():
    time.sleep(6)
    attendre(lambda: not en_file())


def traces_depuis(depuis, *, action=None, cible=None):
    with Session(engine) as s:
        lignes = list(s.exec(select(AuditLog).where(AuditLog.id > depuis, col(AuditLog.action).in_(ACTIONS)).order_by(col(AuditLog.id))))
    return [t for t in lignes if (action is None or t.action == action) and (cible is None or t.target == cible)]


def file_depuis(depuis, *, action=None, cible=None):
    with Session(engine) as s:
        lignes = list(s.exec(select(AuditAttente).where(AuditAttente.id > depuis, col(AuditAttente.action).in_(ACTIONS)).order_by(col(AuditAttente.id))))
    return [t for t in lignes if (action is None or t.action == action) and (cible is None or t.target == cible)]


@contextlib.contextmanager
def planificateur_en_pause():
    """Tient le verrou consultatif de `reminders.single_runner` pour empecher la boucle de fond de l'API d'intervenir."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
        try:
            yield verrou
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})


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
    with engine.begin() as c:
        c.execute(text("CREATE OR REPLACE FUNCTION zz_s4_refus() RETURNS trigger LANGUAGE plpgsql AS "
                       "$$ BEGIN RAISE EXCEPTION 'zz_s4_refus'; END $$"))
        c.execute(text(f"CREATE CONSTRAINT TRIGGER zz_s4_refus AFTER INSERT OR UPDATE OR DELETE ON {table} "
                       "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION zz_s4_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text(f"DROP TRIGGER IF EXISTS zz_s4_refus ON {table}"))


@contextlib.contextmanager
def refus_trace_action(action_refusee):
    with engine.begin() as c:
        c.execute(text(
            "CREATE OR REPLACE FUNCTION zz_s4_refus_audit() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN IF NEW.action = TG_ARGV[0] THEN "
            "RAISE EXCEPTION 'zz_s4_refus_audit' USING ERRCODE = '55P03'; END IF; RETURN NEW; END $$"
        ))
        c.execute(text(
            f"CREATE TRIGGER zz_s4_refus_audit BEFORE INSERT ON audit_log "
            f"FOR EACH ROW EXECUTE FUNCTION zz_s4_refus_audit('{action_refusee}')"
        ))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text("DROP TRIGGER IF EXISTS zz_s4_refus_audit ON audit_log"))
            c.execute(text("DROP FUNCTION IF EXISTS zz_s4_refus_audit()"))


@contextlib.contextmanager
def refus_audit_attente(action_refusee):
    with engine.begin() as c:
        c.execute(text(
            "CREATE OR REPLACE FUNCTION zz_s4_refus_attente() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN IF NEW.action = TG_ARGV[0] THEN "
            "RAISE EXCEPTION 'zz_s4_refus_attente' USING ERRCODE = '55P03'; END IF; RETURN NEW; END $$"
        ))
        c.execute(text(
            f"CREATE TRIGGER zz_s4_refus_attente BEFORE INSERT ON audit_attente "
            f"FOR EACH ROW EXECUTE FUNCTION zz_s4_refus_attente('{action_refusee}')"
        ))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text("DROP TRIGGER IF EXISTS zz_s4_refus_attente ON audit_attente"))
            c.execute(text("DROP FUNCTION IF EXISTS zz_s4_refus_attente()"))


@contextlib.contextmanager
def sonde_smtp():
    """Serveur TCP local minimal : enregistre toute tentative de connexion SMTP (critere 1)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.listen(5)
    srv.settimeout(0.5)
    hits = []
    stop = threading.Event()

    def boucle():
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            hits.append(time.monotonic())
            try:
                conn.sendall(b"220 zz.exemple.test ESMTP\r\n")
                conn.close()
            except OSError:
                pass

    th = threading.Thread(target=boucle, daemon=True)
    th.start()
    cles = ("mail_hote", "mail_port", "mail_expediteur", "mail_securite", "mail_actif")
    avant = {}
    with Session(engine) as s:
        for k in cles:
            row = s.get(Setting, k)
            avant[k] = row.value if row else None
        for k, v in (("mail_hote", "127.0.0.1"), ("mail_port", str(port)), ("mail_expediteur", "kikan@exemple.test"),
                     ("mail_securite", "aucune"), ("mail_actif", "1")):
            row = s.get(Setting, k)
            if row:
                row.value = v
            else:
                s.add(Setting(key=k, value=v))
        s.commit()
    try:
        yield hits
    finally:
        stop.set()
        srv.close()
        th.join(timeout=2)
        with Session(engine) as s:
            for k, val in avant.items():
                row = s.get(Setting, k)
                if val is None and row:
                    s.delete(row)
                elif val is not None:
                    if row:
                        row.value = val
                    else:
                        s.add(Setting(key=k, value=val))
            s.commit()


def fichier_existe(storage_ref):
    try:
        filestore.read_attachment(storage_ref)
        return True
    except Exception:
        return False


def main():
    with Session(engine) as s:
        s.exec(delete(LoginAttempt))
        s.commit()

    st, body = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
    if st != 200:
        sys.exit(f"Connexion admin impossible : {st} {body}")
    adm = body["access_token"]

    # S'assurer qu'un compte IT a une adresse e-mail fictive pour l'alerte securite (critere 1)
    it_user = f"zz_s4_it_{X.lower()}"
    rh_user = f"zz_s4_rh_{X.lower()}"
    crees_accounts = []
    crees_tickets = []
    crees_users = []
    crees_entites = []
    crees_tokens = []
    crees_vm_sources = []
    crees_postes_demandes = []

    try:
        for uname, role, email in ((it_user, "informatique", f"zz-it-{X.lower()}@exemple.test"),
                                   (rh_user, "rh", f"zz-rh-{X.lower()}@exemple.test")):
            st, acc = call("POST", "/auth/accounts", {"username": uname, "password": PW, "role": role, "email": email}, bearer=adm)
            assert st in (200, 201), (uname, st, acc)
            crees_accounts.append(acc["id"])

        st, b_rh = call("POST", "/auth/login", {"username": rh_user, "password": PW})
        assert st == 200, (st, b_rh)
        rh_tok = b_rh["access_token"]

        st, ent = call("POST", "/entites", {"code": f"ZZ-S4-{X}", "nom": f"ZZ S4 {X}"}, bearer=adm)
        assert st in (200, 201), (st, ent)
        ent_id = ent["id"]
        crees_entites.append(ent_id)

        def creer_ticket(titre, nature="panne_materiel", signaler_securite=False):
            st, t = call("POST", "/tickets", {"nature_code": nature, "titre": titre, "signaler_securite": signaler_securite}, bearer=adm)
            assert st in (200, 201), (st, t)
            crees_tickets.append(t["id"])
            return t

        # ------------------------------------------------------------------
        # Critere 1 : qualification incident a l'ecran journal bloque + dossier
        # ------------------------------------------------------------------
        print("== Critere 1 : niveau et dossier securite a l'ecran ==")
        t1 = creer_ticket(f"ZZ S4 C1 {X}", signaler_securite=True)
        calme()
        depuis = dernier(AuditLog)
        with sonde_smtp() as smtp_hits, journal_bloque():
            st, resp = call("POST", f"/tickets/{t1['id']}/securite/niveau",
                            {"niveau_securite": "incident", "sous_categorie": "phishing"}, bearer=adm)
            time.sleep(0.8)
        with Session(engine) as s:
            niv_apres = s.get(Ticket, t1["id"]).niveau_securite
        attendre(lambda: not en_file())
        tr_c1 = traces_depuis(depuis, cible=t1["reference"])
        show("C1 niveau journal bloque -> 503", st == 503 and isinstance(resp, dict) and resp.get("code") == "journal_occupe", f"{st} {resp}")
        show("C1 niveau inchange", niv_apres == "signale", niv_apres)
        show("C1 aucune trace", len(tr_c1) == 0, [t.action for t in tr_c1])
        show("C1 aucun e-mail d'alerte", len(smtp_hits) == 0, smtp_hits)

        calme()
        depuis = dernier(AuditLog)
        st, resp = call("POST", f"/tickets/{t1['id']}/securite/niveau",
                        {"niveau_securite": "incident", "sous_categorie": "phishing"}, bearer=adm)
        tr_c1_ok = traces_depuis(depuis, action="ticket_securite_niveau", cible=t1["reference"])
        show("C1 niveau journal libre -> 200 et 1 trace", st == 200 and len(tr_c1_ok) == 1, f"{st} traces={len(tr_c1_ok)}")

        # Dossier securite journal bloque -> 503, inchange, aucune trace ; libre -> 200, 1 trace
        calme()
        depuis = dernier(AuditLog)
        with journal_bloque():
            st, resp = call("PUT", f"/tickets/{t1['id']}/securite", {"cause_racine": "ZZ bloque"}, bearer=adm)
        with Session(engine) as s:
            cause_apres = s.get(TicketSecurityDetail, t1["id"]).cause_racine
        attendre(lambda: not en_file())
        tr_dos_b = traces_depuis(depuis, action="ticket_securite_maj", cible=t1["reference"])
        show("C1 dossier journal bloque -> 503, inchange, 0 trace", st == 503 and cause_apres is None and len(tr_dos_b) == 0,
             f"{st} cause={cause_apres} traces={len(tr_dos_b)}")

        calme()
        depuis = dernier(AuditLog)
        st, _ = call("PUT", f"/tickets/{t1['id']}/securite", {"cause_racine": "ZZ libre"}, bearer=adm)
        tr_dos_ok = traces_depuis(depuis, action="ticket_securite_maj", cible=t1["reference"])
        show("C1 dossier journal libre -> 200 et 1 trace", st == 200 and len(tr_dos_ok) == 1, f"{st} traces={len(tr_dos_ok)}")

        # ------------------------------------------------------------------
        # Critere 8 : droits RH sur POST /tickets/{id}/securite/niveau
        # ------------------------------------------------------------------
        print("== Critere 8 : droits RH ==")
        t8 = creer_ticket(f"ZZ S4 C8 {X}", signaler_securite=True)
        calme()
        depuis = dernier(AuditLog)
        st, _ = call("POST", f"/tickets/{t8['id']}/securite/niveau",
                     {"niveau_securite": "incident", "sous_categorie": "phishing"}, bearer=rh_tok)
        with Session(engine) as s:
            niv8 = s.get(Ticket, t8["id"]).niveau_securite
        tr_c8 = traces_depuis(depuis, action="ticket_securite_niveau", cible=t8["reference"])
        show("C8 RH -> 403, niveau inchange, 0 trace ticket_securite_niveau",
             st == 403 and niv8 == "signale" and len(tr_c8) == 0, f"{st} niv={niv8} traces={len(tr_c8)}")

        # ------------------------------------------------------------------
        # Critere 2 : demande assistant + validation refusee par la base
        # ------------------------------------------------------------------
        print("== Critere 2 : demande assistant et validation refusee ==")
        st, tok_asst = call("POST", "/integrations/tokens", {
            "nom": f"zz-s4-asst-{X.lower()}", "source": f"zz-s4-{X.lower()}",
            "droits": ["tickets_lecture", "tickets_securite_lecture", "tickets_securite_ecriture"],
            "duree_jours": 30, "mode_strict": True, "usage": "assistant",
            "portee_globale": True, "roles_delegants": ["informatique"],
        }, cookie=adm)
        assert st == 201, (st, tok_asst)
        crees_tokens.append(tok_asst["id"])
        st, deleg = call("POST", "/delegations", {"token_id": tok_asst["id"]}, cookie=adm)
        assert st == 201, (st, deleg)
        deleg_tok = deleg["delegation"]

        t2 = creer_ticket(f"ZZ S4 C2 {X}", signaler_securite=True)
        st, prop = call("POST", f"/v1/tickets/{t2['reference']}/securite/niveau?dry_run=true",
                        {"niveau_securite": "incident", "sous_categorie": "phishing"},
                        bearer=tok_asst["jeton"], delegation=deleg_tok)
        assert st == 200, (st, prop)
        conf_id = prop["confirmation"]["id"]
        st, carte = call("GET", f"/confirmations/{conf_id}", cookie=adm)
        assert st == 200, (st, carte)

        calme()
        depuis = dernier(AuditLog)
        with validation_refusee("tickets"):
            st_refus, _ = call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=adm)
        with Session(engine) as s:
            niv2_refus = s.get(Ticket, t2["id"]).niveau_securite
        attendre(lambda: not en_file())
        tr_c2_refus = traces_depuis(depuis, cible=t2["reference"])
        show("C2 validation refusee -> erreur, niveau inchange, aucune trace",
             st_refus >= 500 and niv2_refus == "signale" and len(tr_c2_refus) == 0,
             f"st={st_refus} niv={niv2_refus} traces={[t.action for t in tr_c2_refus]}")

        calme()
        depuis = dernier(AuditLog)
        st_ok, _ = call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=adm)
        with Session(engine) as s:
            niv2_ok = s.get(Ticket, t2["id"]).niveau_securite
        tr_c2_ok = traces_depuis(depuis, action="ticket_securite_niveau", cible=t2["reference"])
        show("C2 clic suivant reussi -> 200, niveau incident, 1 seule trace ticket_securite_niveau",
             st_ok == 200 and niv2_ok == "incident" and len(tr_c2_ok) == 1,
             f"st={st_ok} niv={niv2_ok} traces={len(tr_c2_ok)}")

        # ------------------------------------------------------------------
        # Critere 3 : suspicion effacee (ecran, modification de nature, qualification)
        # ------------------------------------------------------------------
        print("== Critere 3 : suspicion effacee (3 chemins) ==")
        st, tok_outil = call("POST", "/integrations/tokens", {
            "nom": f"zz-s4-outil-{X.lower()}", "source": f"zz-s4-out-{X.lower()}",
            "droits": ["tickets_lecture", "tickets_ecriture", "tickets_creation"],
            "duree_jours": 30, "portee_globale": True,
        }, cookie=adm)
        assert st == 201, (st, tok_outil)
        crees_tokens.append(tok_outil["id"])

        def creer_ticket_suspicion(suffixe):
            ext = f"zz-s4-susp-{suffixe}-{X}"
            st, r = call("PUT", f"/v1/tickets/{ext}", {
                "nature_code": "panne_materiel", "titre": f"ZZ Susp {suffixe} {X}",
                "canal": "email", "suspicion_securite": "phishing",
            }, bearer=tok_outil["jeton"])
            assert st == 200 and r.get("id"), (st, r)
            crees_tickets.append(r["id"])
            return r, ext

        # Chemin A : DELETE /tickets/{id}/securite/suspicion
        t3a, _ = creer_ticket_suspicion("A")
        calme()
        depuis = dernier(AuditLog)
        with journal_bloque():
            st_b, _ = call("DELETE", f"/tickets/{t3a['id']}/securite/suspicion", bearer=adm)
        with Session(engine) as s:
            susp_b = s.get(Ticket, t3a["id"]).suspicion_securite
        attendre(lambda: not en_file())
        tr_b = traces_depuis(depuis, action="ticket_suspicion_effacee", cible=t3a["reference"])
        show("C3a ecran journal bloque -> 503, suspicion inchangee, 0 trace",
             st_b == 503 and susp_b == "phishing" and len(tr_b) == 0, f"{st_b} susp={susp_b} traces={len(tr_b)}")

        calme()
        depuis = dernier(AuditLog)
        st_ok, _ = call("DELETE", f"/tickets/{t3a['id']}/securite/suspicion", bearer=adm)
        tr_ok = traces_depuis(depuis, action="ticket_suspicion_effacee", cible=t3a["reference"])
        show("C3a ecran journal libre -> 200 et 1 seule trace ticket_suspicion_effacee",
             st_ok == 200 and len(tr_ok) == 1, f"{st_ok} traces={len(tr_ok)}")

        # Chemin B : PUT /tickets/{id} changement de nature vers message_suspect (signale_securite=True)
        t3b, _ = creer_ticket_suspicion("B")
        calme()
        depuis = dernier(AuditLog)
        with journal_bloque():
            st_b, _ = call("PUT", f"/tickets/{t3b['id']}", {"nature_code": "message_suspect"}, bearer=adm)
        with Session(engine) as s:
            susp_b = s.get(Ticket, t3b["id"]).suspicion_securite
        attendre(lambda: not en_file())
        tr_b = traces_depuis(depuis, action="ticket_suspicion_effacee", cible=t3b["reference"])
        show("C3b nature journal bloque -> 503, suspicion inchangee, 0 trace",
             st_b == 503 and susp_b == "phishing" and len(tr_b) == 0, f"{st_b} susp={susp_b} traces={len(tr_b)}")

        calme()
        depuis = dernier(AuditLog)
        st_ok, _ = call("PUT", f"/tickets/{t3b['id']}", {"nature_code": "message_suspect"}, bearer=adm)
        tr_ok = traces_depuis(depuis, action="ticket_suspicion_effacee", cible=t3b["reference"])
        show("C3b nature journal libre -> 200 et 1 seule trace ticket_suspicion_effacee",
             st_ok == 200 and len(tr_ok) == 1, f"{st_ok} traces={len(tr_ok)}")

        # Chemin C : POST /tickets/{id}/securite/niveau (qualification)
        t3c, _ = creer_ticket_suspicion("C")
        calme()
        depuis = dernier(AuditLog)
        st_ok, _ = call("POST", f"/tickets/{t3c['id']}/securite/niveau", {"niveau_securite": "signale"}, bearer=adm)
        tr_ok = traces_depuis(depuis, action="ticket_suspicion_effacee", cible=t3c["reference"])
        show("C3c qualification journal libre -> 200 et 1 seule trace ticket_suspicion_effacee",
             st_ok == 200 and len(tr_ok) == 1, f"{st_ok} traces={len(tr_ok)}")

        # ------------------------------------------------------------------
        # Critere 4 : creation et suspicion par /v1 journal bloque -> en file puis versee une seule fois
        # ------------------------------------------------------------------
        print("== Critere 4 : creation et suspicion /v1 en file ==")
        calme()
        depuis_log = dernier(AuditLog)
        depuis_file = dernier(AuditAttente)
        ext_c4 = f"zz-s4-c4-{X}"
        with journal_bloque():
            st_c4, r_c4 = call("PUT", f"/v1/tickets/{ext_c4}", {
                "nature_code": "message_suspect", "titre": f"ZZ S4 C4 {X}",
                "canal": "api", "signaler_securite": True,
            }, bearer=tok_outil["jeton"])
            if st_c4 == 200 and r_c4.get("id"):
                crees_tickets.append(r_c4["id"])
            en_attente_c4 = file_depuis(depuis_file, action="ticket_creation", cible=r_c4.get("reference") if isinstance(r_c4, dict) else None)
        attendre(lambda: not en_file())
        tr_c4 = traces_depuis(depuis_log, action="ticket_creation", cible=r_c4.get("reference") if isinstance(r_c4, dict) else None)
        show("C4 creation /v1 journal bloque -> 200, en file puis 1 trace versee",
             st_c4 == 200 and len(en_attente_c4) == 1 and len(tr_c4) == 1,
             f"st={st_c4} file={len(en_attente_c4)} log={len(tr_c4)}")

        # Refus d'insertion dans audit_attente sur creation /v1 -> echec et rien enregistre
        calme()
        depuis_log = dernier(AuditLog)
        depuis_file = dernier(AuditAttente)
        ext_c4_ref = f"zz-s4-c4-ref-{X}"
        with refus_audit_attente("ticket_creation"):
            st_c4_ref, r_c4_ref = call("PUT", f"/v1/tickets/{ext_c4_ref}", {
                "nature_code": "message_suspect", "titre": f"ZZ S4 C4 Refus {X}",
                "canal": "api", "signaler_securite": True,
            }, bearer=tok_outil["jeton"])
            if st_c4_ref == 200 and isinstance(r_c4_ref, dict) and r_c4_ref.get("id"):
                crees_tickets.append(r_c4_ref["id"])
        with Session(engine) as s:
            lien_c4_ref = s.exec(
                select(ExternalLink).where(ExternalLink.objet == "ticket", ExternalLink.externe_id == ext_c4_ref)
            ).first()
            tk_c4_ref = s.exec(select(Ticket).where(Ticket.titre == f"ZZ S4 C4 Refus {X}")).first()
        attendre(lambda: not en_file())
        tr_c4_ref = traces_depuis(depuis_log, action="ticket_creation")
        fl_c4_ref = file_depuis(depuis_file, action="ticket_creation")
        show("C4 creation /v1 refus audit_attente -> erreur, aucun ticket cree, 0 trace",
             st_c4_ref >= 500 and lien_c4_ref is None and tk_c4_ref is None
             and len(tr_c4_ref) == 0 and len(fl_c4_ref) == 0,
             f"st={st_c4_ref} lien={lien_c4_ref is not None} tk={tk_c4_ref is not None} log={len(tr_c4_ref)} file={len(fl_c4_ref)}")

        # PUT /v1 modification qui efface une suspicion : refus audit_attente -> erreur, suspicion inchangee, 0 trace
        t4_susp, ext_4s = creer_ticket_suspicion("V1")
        calme()
        depuis_log = dernier(AuditLog)
        depuis_file = dernier(AuditAttente)
        with refus_audit_attente("ticket_suspicion_effacee"):
            st_4s_ref, _ = call("PUT", f"/v1/tickets/{ext_4s}", {
                "nature_code": "message_suspect", "titre": f"ZZ Susp V1 {X}", "canal": "email",
            }, bearer=tok_outil["jeton"])
        with Session(engine) as s:
            susp_4s_ref = s.get(Ticket, t4_susp["id"]).suspicion_securite
        attendre(lambda: not en_file())
        tr_4s_ref = traces_depuis(depuis_log, action="ticket_suspicion_effacee", cible=t4_susp["reference"])
        fl_4s_ref = file_depuis(depuis_file, action="ticket_suspicion_effacee", cible=t4_susp["reference"])
        show("C4 PUT /v1 suspicion effacee refus audit_attente -> erreur, suspicion inchangee, 0 trace",
             st_4s_ref >= 500 and susp_4s_ref == "phishing" and len(tr_4s_ref) == 0 and len(fl_4s_ref) == 0,
             f"st={st_4s_ref} susp={susp_4s_ref} log={len(tr_4s_ref)} file={len(fl_4s_ref)}")

        # PUT /v1 modification qui efface une suspicion journal bloque -> en file puis 1 trace
        calme()
        depuis_log = dernier(AuditLog)
        depuis_file = dernier(AuditAttente)
        with journal_bloque():
            st_4s, _ = call("PUT", f"/v1/tickets/{ext_4s}", {
                "nature_code": "message_suspect", "titre": f"ZZ Susp V1 {X}", "canal": "email",
            }, bearer=tok_outil["jeton"])
            en_attente_4s = file_depuis(depuis_file, action="ticket_suspicion_effacee", cible=t4_susp["reference"])
        attendre(lambda: not en_file())
        tr_4s = traces_depuis(depuis_log, action="ticket_suspicion_effacee", cible=t4_susp["reference"])
        show("C4 PUT /v1 suspicion effacee journal bloque -> 200, en file puis 1 trace",
             st_4s == 200 and len(en_attente_4s) == 1 and len(tr_4s) == 1,
             f"st={st_4s} file={len(en_attente_4s)} log={len(tr_4s)}")

        # ------------------------------------------------------------------
        # Critere 6 : suppression piece jointe a l'ecran journal bloque
        # ------------------------------------------------------------------
        print("== Critere 6 : suppression piece jointe a l'ecran ==")
        t6 = creer_ticket(f"ZZ S4 C6 {X}")
        st_up, pj6 = upload_txt(f"/tickets/{t6['id']}/pieces-jointes", "zz_s4_c6.txt", b"contenu test s4 c6", adm)
        assert st_up in (200, 201), (st_up, pj6)
        with Session(engine) as s:
            att6_ref = s.get(Attachment, pj6["id"]).storage_ref

        calme()
        depuis = dernier(AuditLog)
        with journal_bloque():
            st_del_b, _ = call("DELETE", f"/tickets/{t6['id']}/pieces-jointes/{pj6['id']}", bearer=adm)
        with Session(engine) as s:
            att6_still = s.get(Attachment, pj6["id"]) is not None
        fich6_still = fichier_existe(att6_ref)
        attendre(lambda: not en_file())
        tr_c6_b = traces_depuis(depuis, action="pj_suppression", cible=t6["reference"])
        show("C6 suppression PJ journal bloque -> 503, ligne et fichier conserves, 0 trace",
             st_del_b == 503 and att6_still and fich6_still and len(tr_c6_b) == 0,
             f"st={st_del_b} db={att6_still} file={fich6_still} traces={len(tr_c6_b)}")

        calme()
        depuis = dernier(AuditLog)
        st_del_ok, _ = call("DELETE", f"/tickets/{t6['id']}/pieces-jointes/{pj6['id']}", bearer=adm)
        with Session(engine) as s:
            att6_gone = s.get(Attachment, pj6["id"]) is None
        fich6_gone = not fichier_existe(att6_ref)
        tr_c6_ok = traces_depuis(depuis, action="pj_suppression", cible=t6["reference"])
        show("C6 suppression PJ journal libre -> 204, ligne et fichier supprimes, 1 trace",
             st_del_ok == 204 and att6_gone and fich6_gone and len(tr_c6_ok) == 1,
             f"st={st_del_ok} db_gone={att6_gone} file_gone={fich6_gone} traces={len(tr_c6_ok)}")

        # ------------------------------------------------------------------
        # Critere 5 : purge des tickets clos (et stats tickets) journal bloque
        # ------------------------------------------------------------------
        print("== Critere 5 : purge tickets clos et stats ==")
        t5 = creer_ticket(f"ZZ S4 C5 {X}")
        st_up5, pj5 = upload_txt(f"/tickets/{t5['id']}/pieces-jointes", "zz_s4_c5.txt", b"contenu test s4 c5", adm)
        assert st_up5 in (200, 201), (st_up5, pj5)
        vieux = utcnow() - timedelta(days=365 * 4)
        with Session(engine) as s:
            att5_ref = s.get(Attachment, pj5["id"]).storage_ref
            tk5 = s.get(Ticket, t5["id"])
            tk5.statut = "ferme"
            tk5.cree_le = vieux
            tk5.ferme_le = vieux
            s.add(tk5)
            s.commit()

        calme()
        depuis = dernier(AuditLog)
        with Session(engine) as s:
            nb_purge_doc_avant = s.exec(select(func.count()).select_from(PurgeDocument).where(PurgeDocument.reference == att5_ref)).one()
        with journal_bloque():
            st_p5_b, _ = call("POST", "/rgpd/purge-tickets", {"ids": [t5["id"]]}, bearer=adm)
        with Session(engine) as s:
            tk5_apres = s.get(Ticket, t5["id"])
            anon_b = tk5_apres.anonymise_le is not None
            nb_purge_doc_apres = s.exec(select(func.count()).select_from(PurgeDocument).where(PurgeDocument.reference == att5_ref)).one()
        fich5_still = fichier_existe(att5_ref)
        attendre(lambda: not en_file())
        tr_c5_b = traces_depuis(depuis, action="rgpd_purge_tickets")
        show("C5 purge tickets clos journal bloque -> 503, rien anonymise, aucun fichier deplace, 0 trace",
             st_p5_b == 503 and not anon_b and fich5_still and nb_purge_doc_apres == nb_purge_doc_avant and len(tr_c5_b) == 0,
             f"st={st_p5_b} anon={anon_b} fich={fich5_still} pdoc={nb_purge_doc_apres} traces={len(tr_c5_b)}")

        calme()
        depuis = dernier(AuditLog)
        st_p5_ok, _ = call("POST", "/rgpd/purge-tickets", {"ids": [t5["id"]]}, bearer=adm)
        with Session(engine) as s:
            anon_ok = s.get(Ticket, t5["id"]).anonymise_le is not None
        tr_c5_ok = traces_depuis(depuis, action="rgpd_purge_tickets")
        show("C5 purge tickets clos journal libre -> 200, anonymise, 1 trace",
             st_p5_ok == 200 and anon_ok and len(tr_c5_ok) == 1, f"st={st_p5_ok} anon={anon_ok} traces={len(tr_c5_ok)}")

        # Atomicite tickets clos + violations : refus au moment de la trace des violations -> rien modifie
        t5a = creer_ticket(f"ZZ S4 C5A {X}")
        st_up5a, pj5a = upload_txt(f"/tickets/{t5a['id']}/pieces-jointes", "zz_s4_c5a.txt", b"contenu test s4 c5a", adm)
        assert st_up5a in (200, 201), (st_up5a, pj5a)
        t5v = creer_ticket(f"ZZ S4 C5V {X}", signaler_securite=True)
        date_viol = datetime(2019, 6, 15, 14, 30, 0)
        with Session(engine) as s:
            att5a_ref = s.get(Attachment, pj5a["id"]).storage_ref
            tk5a = s.get(Ticket, t5a["id"])
            tk5a.statut = "ferme"
            tk5a.cree_le = vieux
            tk5a.ferme_le = vieux
            s.add(tk5a)
            tk5v = s.get(Ticket, t5v["id"])
            tk5v.statut = "ferme"
            tk5v.cree_le = date_viol
            tk5v.ferme_le = date_viol
            tk5v.anonymise_le = vieux
            s.add(tk5v)
            sec5v = s.get(TicketSecurityDetail, t5v["id"])
            sec5v.violation_donnees_potentielle = True
            sec5v.cause_racine = "ZZ cause violation"
            sec5v.actions_correctives = "ZZ action violation"
            sec5v.signale_le = date_viol
            sec5v.date_decouverte_violation = date_viol
            s.add(sec5v)
            s.commit()

        calme()
        depuis = dernier(AuditLog)
        with Session(engine) as s:
            nb_pdoc_5a_avant = s.exec(select(func.count()).select_from(PurgeDocument).where(PurgeDocument.reference == att5a_ref)).one()
        with refus_trace_action("rgpd_purge_violations"):
            st_at_b, _ = call("POST", "/rgpd/purge-tickets", {"ids": [t5a["id"]]}, bearer=adm)
        with Session(engine) as s:
            tk5a_b = s.get(Ticket, t5a["id"])
            sec5v_b = s.get(TicketSecurityDetail, t5v["id"])
            anon_5a_b = tk5a_b.anonymise_le is not None
            viol_intacte_b = sec5v_b.cause_racine == "ZZ cause violation" and sec5v_b.actions_correctives == "ZZ action violation"
            nb_pdoc_5a_apres = s.exec(select(func.count()).select_from(PurgeDocument).where(PurgeDocument.reference == att5a_ref)).one()
        fich5a_still = fichier_existe(att5a_ref)
        attendre(lambda: not en_file())
        tr_at_b = [t.action for t in traces_depuis(depuis) if t.action in ("rgpd_purge_tickets", "rgpd_purge_violations")]
        show("C5 atomicite tickets+violations refus sur violations -> 503, rien modifie, 0 trace, 0 fichier deplace",
             st_at_b == 503 and not anon_5a_b and viol_intacte_b and fich5a_still
             and nb_pdoc_5a_apres == nb_pdoc_5a_avant and len(tr_at_b) == 0,
             f"st={st_at_b} anon={anon_5a_b} viol_ok={viol_intacte_b} fich={fich5a_still} pdoc={nb_pdoc_5a_apres} tr={tr_at_b}")

        calme()
        depuis = dernier(AuditLog)
        st_at_ok, _ = call("POST", "/rgpd/purge-tickets", {"ids": [t5a["id"]]}, bearer=adm)
        with Session(engine) as s:
            anon_5a_ok = s.get(Ticket, t5a["id"]).anonymise_le is not None
            sec5v_ok = s.get(TicketSecurityDetail, t5v["id"])
            viol_purgee_ok = sec5v_ok.cause_racine is None and sec5v_ok.actions_correctives is None
        tr_at_t = traces_depuis(depuis, action="rgpd_purge_tickets")
        tr_at_v = traces_depuis(depuis, action="rgpd_purge_violations")
        show("C5 atomicite tickets+violations journal libre -> 200, ticket+violation purges, 2 traces",
             st_at_ok == 200 and anon_5a_ok and viol_purgee_ok and len(tr_at_t) == 1 and len(tr_at_v) == 1,
             f"st={st_at_ok} anon={anon_5a_ok} viol={viol_purgee_ok} tr_t={len(tr_at_t)} tr_v={len(tr_at_v)}")

        # Purges simultanees : 3 tickets clos -> la seconde purge ne compte et ne trace que ce qu'elle a fait
        lot_c5 = [creer_ticket(f"ZZ S4 C5CONC {i} {X}") for i in range(3)]
        ids_c5 = [t["id"] for t in lot_c5]
        with Session(engine) as s:
            for tid in ids_c5:
                tk = s.get(Ticket, tid)
                tk.statut = "ferme"
                tk.cree_le = vieux
                tk.ferme_le = vieux
                s.add(tk)
            s.commit()
        calme()
        depuis = dernier(AuditLog)
        res_c5 = []

        def lancer_purge_lot():
            res_c5.append(call("POST", "/rgpd/purge-tickets", {"ids": ids_c5}, bearer=adm))

        with engine.connect() as verrou_c5:
            verrou_c5.execute(text("SELECT id FROM tickets WHERE id = :tid FOR UPDATE"), {"tid": ids_c5[0]})
            pid_c5 = verrou_c5.execute(text("SELECT pg_backend_pid()")).scalar()
            ths = [threading.Thread(target=lancer_purge_lot), threading.Thread(target=lancer_purge_lot)]
            for th in ths:
                th.start()
            attendre_verrous(2, pid_c5)
            verrou_c5.rollback()
            for th in ths:
                th.join(timeout=30)
        codes_c5 = [st for st, _ in res_c5]
        comptes_c5 = sorted(r.get("anonymises") for _, r in res_c5 if isinstance(r, dict))
        tr_c5_conc = traces_depuis(depuis, action="rgpd_purge_tickets")
        show("C5 purges croisees 3 tickets -> [0, 3] et 1 seule trace rgpd_purge_tickets",
             codes_c5 == [200, 200] and comptes_c5 == [0, 3] and len(tr_c5_conc) == 1
             and tr_c5_conc[0].detail == "3 ticket(s) anonymise(s)",
             f"codes={codes_c5} comptes={comptes_c5} traces={[(t.action, t.detail) for t in tr_c5_conc]}")

        # Purges simultanees : aucun ticket a anonymiser, 1 dossier violation echu -> 1 seul dossier compte et 1 seule trace
        t5v2 = creer_ticket(f"ZZ S4 C5V2 {X}", signaler_securite=True)
        with Session(engine) as s:
            tk5v2 = s.get(Ticket, t5v2["id"])
            tk5v2.statut = "ferme"
            tk5v2.cree_le = date_viol
            tk5v2.ferme_le = date_viol
            tk5v2.anonymise_le = vieux
            s.add(tk5v2)
            sec5v2 = s.get(TicketSecurityDetail, t5v2["id"])
            sec5v2.violation_donnees_potentielle = True
            sec5v2.cause_racine = "ZZ cause croisee"
            sec5v2.actions_correctives = "ZZ action croisee"
            sec5v2.signale_le = date_viol
            sec5v2.date_decouverte_violation = date_viol
            s.add(sec5v2)
            s.commit()
        calme()
        depuis = dernier(AuditLog)
        res_v2 = []

        def lancer_purge_viol():
            res_v2.append(call("POST", "/rgpd/purge-tickets", {"ids": []}, bearer=adm))

        with engine.connect() as verrou_v2:
            verrou_v2.execute(text("SELECT id FROM tickets WHERE id = :tid FOR UPDATE"), {"tid": t5v2["id"]})
            pid_v2 = verrou_v2.execute(text("SELECT pg_backend_pid()")).scalar()
            ths = [threading.Thread(target=lancer_purge_viol), threading.Thread(target=lancer_purge_viol)]
            for th in ths:
                th.start()
            attendre_verrous(2, pid_v2)
            verrou_v2.rollback()
            for th in ths:
                th.join(timeout=30)
        codes_v2 = [st for st, _ in res_v2]
        tr_v2_conc = traces_depuis(depuis, action="rgpd_purge_violations")
        show("C5 purges croisees violation seule -> 200x2 et 1 seule trace rgpd_purge_violations",
             codes_v2 == [200, 200] and len(tr_v2_conc) == 1
             and tr_v2_conc[0].detail == "1 dossier(s) violation purges",
             f"codes={codes_v2} traces={[(t.action, t.detail) for t in tr_v2_conc]}")

        # Course purger_tickets_clos / suppression salarie / purge stats : ne pas toucher un dossier non verrouille
        tres_vieux_nv = utcnow() - timedelta(days=365 * 7)
        t_nv_clos = creer_ticket(f"ZZ S4 C5NV CLOS {X}")
        st_u1, u1 = call("POST", "/users", {
            "matricule": f"ZZ-S4-U1-{X}", "nom": "ZZ", "prenom": f"S4U1-{X}", "entite_id": ent_id,
        }, bearer=adm)
        assert st_u1 == 201, (st_u1, u1)
        crees_users.append(u1["id"])
        t_nv_viol = creer_ticket(f"ZZ S4 C5NV VIOL {X}", signaler_securite=True)
        with Session(engine) as s:
            tk_c = s.get(Ticket, t_nv_clos["id"])
            tk_c.statut = "ferme"
            tk_c.cree_le = vieux
            tk_c.ferme_le = vieux
            s.add(tk_c)
            tk_v = s.get(Ticket, t_nv_viol["id"])
            tk_v.user_id = u1["id"]
            tk_v.statut = "ferme"
            tk_v.cree_le = tres_vieux_nv
            tk_v.ferme_le = tres_vieux_nv
            tk_v.anonymise_le = None
            s.add(tk_v)
            sec_v = s.get(TicketSecurityDetail, t_nv_viol["id"])
            sec_v.violation_donnees_potentielle = True
            sec_v.cause_racine = "ZZ cause non verrouillee"
            sec_v.actions_correctives = "ZZ action non verrouillee"
            sec_v.signale_le = tres_vieux_nv
            sec_v.date_decouverte_violation = tres_vieux_nv
            s.add(sec_v)
            s.commit()

        calme()
        depuis = dernier(AuditLog)
        res_nv_clos = []
        res_nv_stats = []

        def lancer_nv_clos():
            res_nv_clos.append(call("POST", "/rgpd/purge-tickets", {"ids": [t_nv_clos["id"]]}, bearer=adm))

        def lancer_nv_stats():
            res_nv_stats.append(call("POST", "/rgpd/purge-stats-tickets", {"ids": [t_nv_viol["id"]]}, bearer=adm))

        with engine.connect() as verrou_nv:
            pid_nv = verrou_nv.execute(text("SELECT pg_backend_pid()")).scalar()
            verrou_nv.execute(text("SELECT id FROM tickets WHERE id = :tid FOR UPDATE"), {"tid": t_nv_clos["id"]})
            th_clos = threading.Thread(target=lancer_nv_clos)
            th_clos.start()
            attendre_verrous(1, pid_nv)
            # Suppression du salarie pendant que purger_tickets_clos attend : t_nv_viol devient anonymise hors verrou
            st_del_u1, _ = call("DELETE", f"/users/{u1['id']}", bearer=adm)
            assert st_del_u1 == 204, st_del_u1
            with engine.connect() as verrou_ch:
                verrou_ch.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
                pid_ch = verrou_ch.execute(text("SELECT pg_backend_pid()")).scalar()
                try:
                    th_stats = threading.Thread(target=lancer_nv_stats)
                    th_stats.start()
                    attendre_verrous(2, [pid_nv, pid_ch])
                    verrou_nv.rollback()
                    attendre_verrous(2, pid_ch)
                finally:
                    verrou_ch.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
            th_clos.join(timeout=30)
            th_stats.join(timeout=30)
        st_nv_clos = res_nv_clos[0][0] if res_nv_clos else 0
        st_nv_stats = res_nv_stats[0][0] if res_nv_stats else 0
        tr_nv_t = traces_depuis(depuis, action="rgpd_purge_tickets")
        tr_nv_v = traces_depuis(depuis, action="rgpd_purge_violations")
        tr_nv_s = traces_depuis(depuis, action="rgpd_purge_stats_tickets")
        show("C5 course purger_tickets_clos dossier non verrouille -> 200 sans double trace",
             st_nv_clos == 200 and st_nv_stats == 200
             and len(tr_nv_t) == 1 and len(tr_nv_v) == 0 and len(tr_nv_s) == 1,
             f"st_clos={st_nv_clos} st_stats={st_nv_stats} tr_t={len(tr_nv_t)} tr_v={len(tr_nv_v)} tr_s={len(tr_nv_s)}")

        # Course appel direct purger_violations_echues / suppression salarie / purge stats : meme regle
        t_dir_a = creer_ticket(f"ZZ S4 C5DIR A {X}", signaler_securite=True)
        st_u2, u2 = call("POST", "/users", {
            "matricule": f"ZZ-S4-U2-{X}", "nom": "ZZ", "prenom": f"S4U2-{X}", "entite_id": ent_id,
        }, bearer=adm)
        assert st_u2 == 201, (st_u2, u2)
        crees_users.append(u2["id"])
        t_dir_b = creer_ticket(f"ZZ S4 C5DIR B {X}", signaler_securite=True)
        with Session(engine) as s:
            tk_a = s.get(Ticket, t_dir_a["id"])
            tk_a.statut = "ferme"
            tk_a.cree_le = date_viol
            tk_a.ferme_le = date_viol
            tk_a.anonymise_le = vieux
            s.add(tk_a)
            sec_a = s.get(TicketSecurityDetail, t_dir_a["id"])
            sec_a.violation_donnees_potentielle = True
            sec_a.cause_racine = "ZZ cause dir A"
            sec_a.actions_correctives = "ZZ action dir A"
            sec_a.signale_le = date_viol
            sec_a.date_decouverte_violation = date_viol
            s.add(sec_a)
            tk_b = s.get(Ticket, t_dir_b["id"])
            tk_b.user_id = u2["id"]
            tk_b.statut = "ferme"
            tk_b.cree_le = tres_vieux_nv
            tk_b.ferme_le = tres_vieux_nv
            tk_b.anonymise_le = None
            s.add(tk_b)
            sec_b = s.get(TicketSecurityDetail, t_dir_b["id"])
            sec_b.violation_donnees_potentielle = True
            sec_b.cause_racine = "ZZ cause dir B"
            sec_b.actions_correctives = "ZZ action dir B"
            sec_b.signale_le = tres_vieux_nv
            sec_b.date_decouverte_violation = tres_vieux_nv
            s.add(sec_b)
            s.commit()

        calme()
        depuis = dernier(AuditLog)
        res_dir = []
        res_dir_stats = []

        def lancer_dir_viol():
            try:
                with Session(engine) as s_dir:
                    n = tickets.purger_violations_echues(s_dir, ADMIN)
                res_dir.append(("ok", n))
            except Exception as exc:
                res_dir.append(("err", f"{type(exc).__name__}: {exc}"))

        def lancer_dir_stats():
            res_dir_stats.append(call("POST", "/rgpd/purge-stats-tickets", {"ids": [t_dir_b["id"]]}, bearer=adm))

        with engine.connect() as verrou_dir:
            pid_dir = verrou_dir.execute(text("SELECT pg_backend_pid()")).scalar()
            verrou_dir.execute(text("SELECT id FROM tickets WHERE id = :tid FOR UPDATE"), {"tid": t_dir_a["id"]})
            th_dir = threading.Thread(target=lancer_dir_viol)
            th_dir.start()
            attendre_verrous(1, pid_dir)
            st_del_u2, _ = call("DELETE", f"/users/{u2['id']}", bearer=adm)
            assert st_del_u2 == 204, st_del_u2
            with engine.connect() as verrou_ch2:
                verrou_ch2.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
                pid_ch2 = verrou_ch2.execute(text("SELECT pg_backend_pid()")).scalar()
                try:
                    th_stats2 = threading.Thread(target=lancer_dir_stats)
                    th_stats2.start()
                    attendre_verrous(2, [pid_dir, pid_ch2])
                    verrou_dir.rollback()
                    attendre_verrous(2, pid_ch2)
                finally:
                    verrou_ch2.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
            th_dir.join(timeout=30)
            th_stats2.join(timeout=30)
        etat_dir = res_dir[0] if res_dir else ("none", None)
        st_dir_stats = res_dir_stats[0][0] if res_dir_stats else 0
        tr_dir_v = traces_depuis(depuis, action="rgpd_purge_violations")
        tr_dir_s = traces_depuis(depuis, action="rgpd_purge_stats_tickets")
        show("C5 course purger_violations_echues direct dossier non verrouille -> ok(1) sans erreur ni double trace",
             etat_dir == ("ok", 1) and st_dir_stats == 200
             and len(tr_dir_v) == 1 and tr_dir_v[0].detail == "1 dossier(s) violation purges"
             and len(tr_dir_s) == 1,
             f"dir={etat_dir} st_stats={st_dir_stats} tr_v={[(t.action, t.detail) for t in tr_dir_v]} tr_s={len(tr_dir_s)}")

        # Stats tickets (conservation statistique echue : > 60 mois)
        tres_vieux = utcnow() - timedelta(days=365 * 7)
        with Session(engine) as s:
            tk5 = s.get(Ticket, t5["id"])
            tk5.cree_le = tres_vieux
            s.add(tk5)
            s.commit()
        calme()
        depuis = dernier(AuditLog)
        with journal_bloque():
            st_st_b, _ = call("POST", "/rgpd/purge-stats-tickets", {"ids": [t5["id"]]}, bearer=adm)
        with Session(engine) as s:
            tk5_still = s.get(Ticket, t5["id"]) is not None
        attendre(lambda: not en_file())
        tr_st_b = traces_depuis(depuis, action="rgpd_purge_stats_tickets")
        show("C5 purge stats journal bloque -> 503, ticket conserve, 0 trace",
             st_st_b == 503 and tk5_still and len(tr_st_b) == 0, f"st={st_st_b} still={tk5_still} traces={len(tr_st_b)}")

        calme()
        depuis = dernier(AuditLog)
        st_st_ok, _ = call("POST", "/rgpd/purge-stats-tickets", {"ids": [t5["id"]]}, bearer=adm)
        with Session(engine) as s:
            tk5_gone = s.get(Ticket, t5["id"]) is None
        tr_st_ok = traces_depuis(depuis, action="rgpd_purge_stats_tickets")
        show("C5 purge stats journal libre -> 200, ticket supprime, 1 trace",
             st_st_ok == 200 and tk5_gone and len(tr_st_ok) == 1, f"st={st_st_ok} gone={tk5_gone} traces={len(tr_st_ok)}")

        # ------------------------------------------------------------------
        # Critere 7 : tache periodique journal bloque -> postes et VM conserves, suite du cycle executee
        # ------------------------------------------------------------------
        print("== Critere 7 : tache periodique journal bloque ==")
        il_y_a_2_ans = utcnow() - timedelta(days=730)
        calme()
        with planificateur_en_pause() as verrou_planif:
            with Session(engine) as s:
                src = VmSource(nom=f"ZZ-S4-VM-{X}", genre="fichier")
                s.add(src)
                s.flush()
                crees_vm_sources.append(src.id)
                vm = MachineVirtuelle(source_id=src.id, id_externe=f"zz-vm-{X}", nom=f"ZZ VM {X}",
                                      cree_le=il_y_a_2_ans, vue_le=il_y_a_2_ans, disparue_le=il_y_a_2_ans)
                s.add(vm)
                pd = PosteDemande(libelle_propose=f"ZZ Poste S4 {X}", statut="refusee",
                                  cree_le=il_y_a_2_ans, traite_le=il_y_a_2_ans)
                s.add(pd)
                s.commit()
                vm_id, pd_id = vm.id, pd.id
                crees_postes_demandes.append(pd_id)

            # Remplacer purge.purger_chartes_orphelines le temps du tick pour prouver que la suite du cycle s'execute (compatible S5)
            appels_chartes = []
            orig_purger_chartes = purge.purger_chartes_orphelines

            def spy_purger_chartes(session, *args, **kwargs):
                appels_chartes.append(True)
                return 0

            depuis = dernier(AuditLog)
            purge.purger_chartes_orphelines = spy_purger_chartes
            try:
                with journal_bloque():
                    verrou_planif.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})
                    try:
                        reminders.tick()
                    finally:
                        verrou_planif.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
            finally:
                purge.purger_chartes_orphelines = orig_purger_chartes
            with Session(engine) as s:
                vm_still = s.get(MachineVirtuelle, vm_id) is not None
                pd_still = s.get(PosteDemande, pd_id) is not None
            attendre(lambda: not en_file())
            tr_c7_b = [t.action for t in traces_depuis(depuis) if t.action in ("vm_purge", "postes_demandes_purge")]
            show("C7 tache periodique journal bloque -> VM et demande de poste conservees, 0 trace, chartes executees",
                 vm_still and pd_still and len(appels_chartes) == 1 and len(tr_c7_b) == 0,
                 f"vm={vm_still} pd={pd_still} chartes={len(appels_chartes)} traces={tr_c7_b}")

            calme()
            depuis = dernier(AuditLog)
            verrou_planif.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})
            try:
                reminders.tick()
            finally:
                verrou_planif.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
        with Session(engine) as s:
            vm_gone = s.get(MachineVirtuelle, vm_id) is None
            pd_gone = s.get(PosteDemande, pd_id) is None
        tr_vm_ok = traces_depuis(depuis, action="vm_purge")
        tr_pd_ok = traces_depuis(depuis, action="postes_demandes_purge")
        show("C7 tache periodique journal libre -> VM et demande purgees, 1 trace chacune",
             vm_gone and pd_gone and len(tr_vm_ok) == 1 and len(tr_pd_ok) == 1,
             f"vm_gone={vm_gone} pd_gone={pd_gone} vm_tr={len(tr_vm_ok)} pd_tr={len(tr_pd_ok)}")

    finally:
        with Session(engine) as s:
            for pid in crees_postes_demandes:
                row = s.get(PosteDemande, pid)
                if row:
                    s.delete(row)
            for sid in crees_vm_sources:
                s.exec(delete(MachineVirtuelle).where(MachineVirtuelle.source_id == sid))
                row = s.get(VmSource, sid)
                if row:
                    s.delete(row)
            for tid in crees_tickets:
                s.exec(delete(ExternalLink).where(ExternalLink.objet == "ticket", ExternalLink.kikan_id == tid))
                for att in s.exec(select(Attachment).where(Attachment.entity_type == "ticket", Attachment.entity_id == tid)).all():
                    try:
                        filestore.delete_attachment(att.storage_ref)
                    except Exception:
                        pass
                    s.delete(att)
                sec = s.get(TicketSecurityDetail, tid)
                if sec:
                    s.delete(sec)
                tk = s.get(Ticket, tid)
                if tk:
                    s.delete(tk)
            for tok_id in crees_tokens:
                s.exec(delete(Confirmation).where(Confirmation.token_id == tok_id))
                s.exec(delete(ApiDelegation).where(ApiDelegation.token_id == tok_id))
                tok = s.get(ApiToken, tok_id)
                if tok:
                    s.delete(tok)
            for uid in crees_users:
                u = s.get(User, uid)
                if u:
                    s.delete(u)
            for eid in crees_entites:
                ent = s.get(Entite, eid)
                if ent:
                    s.delete(ent)
            for aid in crees_accounts:
                acc = s.get(Account, aid)
                if acc:
                    s.delete(acc)
            s.commit()

    print(f"\nTotal echecs : {fails}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
