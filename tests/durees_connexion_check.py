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

"""Tests d'integration des durees reglables de connexion (lot 2 : A7-A10, A28) sur PostgreSQL reel.

Verifie :
- droits (401), validation stricte (422), mise a jour partielle, trace d'audit scellee avant/apres ;
- effets reels sur PostgreSQL :
  * reset_mdp_min = 15 -> PasswordResetToken.expire_le = demande + 15 min, refuse apres expiration ;
  * portail_activation_heures = 48 -> lien d'activation expire a 48 h ;
  * premiere_liaison_autorisation_jours = 14 -> autorisation a J+14 ;
  * premiere_liaison_initiale_jours = 60 -> creation ecran ET import a J+60 ou date_arrivee + 60 si a venir ;
  * non-retroactivite : un lien ou un delai deja pose ne bouge pas quand on change le reglage ;
  * journal d'audit bloque -> HTTP 503 et aucune duree modifiee en base.
Restaure toujours les valeurs par defaut et nettoie les donnees fictives ZZ-TEST-DC-* en fin de suite.
"""
import contextlib
import email
import email.policy
import json
import os
import re
import secrets
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

sys.path.insert(0, "/app")

from fastapi import BackgroundTasks
from sqlalchemy import func, text
from sqlmodel import Session, delete, select
from starlette.requests import Request

from app import appsettings
from app.audit_attente import PASSAGE_DIRECT_SEC
from app.audit_chaine import VERROU_CHAINE
from app.db import engine
from app.docname import jour_local
from app.models import Account, AuditLog, ImportLot, PasswordResetToken, Setting, User, utcnow
from app.routers import auth as auth_router
from app.routers import portail as portail_router

BASE = os.environ.get("API", "http://127.0.0.1:8000")
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD") or os.environ.get("KIKAN_ADMIN_PASSWORD", "")
RUN_ID = secrets.token_hex(3)

DEFAUTS = {
    "reset_mdp_min": 30,
    "portail_activation_heures": 72,
    "premiere_liaison_autorisation_jours": 7,
    "premiere_liaison_initiale_jours": 90,
    "sso_secret_alerte_jours": 30,
}

SMTP_KEYS = ("mail_actif", "mail_hote", "mail_port", "mail_expediteur", "mail_securite")
SMTP_PORT = 2526
INBOX = []

OK = 0
FAIL = 0


def show(nom: str, ok: bool, detail: str = "") -> None:
    global OK, FAIL
    if ok:
        OK += 1
        print(f"PASS  {nom}")
    else:
        FAIL += 1
        print(f"FAIL  {nom}" + (f" ({detail})" if detail else ""))


def call(method: str, path: str, body=None, token: str | None = None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw) if raw else None
        except Exception:
            payload = raw.decode("utf-8", "replace")
        return e.code, payload


def upload_csv(path: str, filename: str, content: str, token: str):
    boundary = "----KikanBench" + secrets.token_hex(6)
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: text/csv\r\n\r\n"
        f"{content}\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Authorization": f"Bearer {token}",
    }
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw) if raw else None
        except Exception:
            payload = raw.decode("utf-8", "replace")
        return e.code, payload


def login(username: str, password: str) -> str:
    s, r = call("POST", "/auth/login", {"username": username, "password": password})
    assert s == 200 and r and r.get("access_token"), f"login {username} echoue: {s} {r}"
    return r["access_token"]


class _SmtpHandler(socketserver.StreamRequestHandler):
    def handle(self):
        def w(line):
            self.wfile.write((line + "\r\n").encode())

        w("220 fake ESMTP")
        rcpts = []
        while True:
            line = self.rfile.readline()
            if not line:
                break
            cmd = line.decode(errors="replace").strip()
            up = cmd.upper()
            if up.startswith(("EHLO", "HELO")):
                w("250 fake")
            elif up.startswith("MAIL FROM"):
                rcpts = []
                w("250 ok")
            elif up.startswith("RCPT TO"):
                rcpts.append(cmd[cmd.index("<") + 1:cmd.index(">")].lower())
                w("250 ok")
            elif up == "DATA":
                w("354 go")
                raw = []
                while True:
                    row = self.rfile.readline()
                    if row in (b".\r\n", b""):
                        break
                    raw.append(row[1:] if row.startswith(b"..") else row)
                msg = email.message_from_bytes(b"".join(raw), policy=email.policy.default)
                msg["X-Test-Rcpt"] = ",".join(rcpts)
                INBOX.append(msg)
                w("250 queued")
            elif up in ("RSET", "NOOP"):
                w("250 ok")
            elif up == "QUIT":
                w("221 bye")
                break
            else:
                w("502 unsupported")


class _SmtpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


@contextlib.contextmanager
def journal_bloque():
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


def _fake_request():
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/auth/forgot",
        "headers": [],
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


def _extraire_corps_mail(addr: str) -> str:
    for msg in reversed(INBOX):
        if msg.get("X-Test-Rcpt") == addr.lower():
            part = msg.get_body(preferencelist=("plain",))
            return part.get_content() if part else ""
    return ""


def _extraire_token_mail(addr: str) -> str | None:
    corps = _extraire_corps_mail(addr)
    m = re.search(r"token=([A-Za-z0-9_-]+)", corps)
    return m.group(1) if m else None


adm = login(ADMIN_USER, ADMIN_PASS)
smtp_srv = _SmtpServer(("127.0.0.1", SMTP_PORT), _SmtpHandler)
threading.Thread(target=smtp_srv.serve_forever, daemon=True).start()

with Session(engine) as s:
    smtp_avant = {k: appsettings.get(s, k) for k in SMTP_KEYS}
    adm_acc = s.exec(select(Account).where(Account.username == ADMIN_USER)).one()
    adm_acc_id = adm_acc.id

public_url_avant = os.environ.get("KIKAN_PUBLIC_URL")
created_user_ids = []
created_import_lot_ids = []

try:
    # 1. Sans authentification -> 401
    s_g, _ = call("GET", "/parametres/durees-connexion")
    s_p, _ = call("PUT", "/parametres/durees-connexion", {"reset_mdp_min": 15})
    show("sans jeton : GET et PUT /parametres/durees-connexion -> 401", s_g == 401 and s_p == 401, f"{s_g}/{s_p}")

    # 2. Valeurs par defaut
    s, r = call("GET", "/parametres/durees-connexion", token=adm)
    show("GET /parametres/durees-connexion renvoie les 5 defauts", s == 200 and r == DEFAUTS, f"{s} {r}")

    # 3. Refus 422 sur hors bornes, booleens, types invalides, champ inconnu
    invalides = [
        ("reset_mdp_min < 5", {"reset_mdp_min": 4}),
        ("reset_mdp_min > 60", {"reset_mdp_min": 61}),
        ("reset_mdp_min booleen true", {"reset_mdp_min": True}),
        ("portail_activation_heures booleen false", {"portail_activation_heures": False}),
        ("portail_activation_heures > 168", {"portail_activation_heures": 169}),
        ("premiere_liaison_autorisation_jours < 1", {"premiere_liaison_autorisation_jours": 0}),
        ("premiere_liaison_autorisation_jours > 30", {"premiere_liaison_autorisation_jours": 31}),
        ("premiere_liaison_initiale_jours < 7", {"premiere_liaison_initiale_jours": 6}),
        ("premiere_liaison_initiale_jours > 180", {"premiere_liaison_initiale_jours": 181}),
        ("sso_secret_alerte_jours < 7", {"sso_secret_alerte_jours": 6}),
        ("sso_secret_alerte_jours > 90", {"sso_secret_alerte_jours": 91}),
        ("chaine au lieu d'entier", {"reset_mdp_min": "15"}),
        ("champ inconnu", {"champ_inconnu": 10}),
    ]
    tous_422 = True
    detail_err = ""
    for lib, payload in invalides:
        st, _ = call("PUT", "/parametres/durees-connexion", payload, token=adm)
        if st != 422:
            tous_422 = False
            detail_err = f"{lib} -> {st}"
            break
    show("tous les cas invalides refuses 422", tous_422, detail_err)

    s, r_apres = call("GET", "/parametres/durees-connexion", token=adm)
    show("aucune ecriture apres refus 422", s == 200 and r_apres == DEFAUTS, f"{r_apres}")

    # 4. Mise a jour partielle + trace d'audit scellee avant/apres
    s, r = call(
        "PUT",
        "/parametres/durees-connexion",
        {"reset_mdp_min": 15, "premiere_liaison_autorisation_jours": 14},
        token=adm,
    )
    attendu = {**DEFAUTS, "reset_mdp_min": 15, "premiere_liaison_autorisation_jours": 14}
    show("PUT partiel met a jour uniquement les champs envoyes", s == 200 and r == attendu, f"{s} {r}")

    s_aud, r_aud = call("GET", "/audit?action=durees_connexion_reglages&limit=5", token=adm)
    items_aud = r_aud.get("items", []) if isinstance(r_aud, dict) else (r_aud or [])
    entree = items_aud[0] if items_aud else {}
    det = entree.get("detail") or ""
    show(
        "trace d'audit scellee contient ancienne -> nouvelle valeur",
        s_aud == 200
        and entree.get("target") == "parametres/durees-connexion"
        and "reset_mdp_min 30 -> 15 min" in det
        and "premiere_liaison_autorisation_jours 7 -> 14 j" in det
        and "portail_activation_heures" not in det,
        f"{s_aud} {entree}",
    )

    # 5. Effet reel sur /auth/forgot (affiche 15 minutes au lieu de 30)
    s_f, r_f = call("POST", "/auth/forgot", {"identifiant": "zz-test-inconnu@exemple.test"})
    show(
        "POST /auth/forgot affiche la duree reglee (15 minutes)",
        s_f == 202 and isinstance(r_f, dict) and "15 minutes" in (r_f.get("detail") or ""),
        f"{s_f} {r_f}",
    )

    # Active un SMTP de test local pour prouver les effets reels sur les liens (reset + activation portail)
    with Session(engine) as s:
        appsettings.put(s, "mail_actif", "1")
        appsettings.put(s, "mail_hote", "127.0.0.1")
        appsettings.put(s, "mail_port", str(SMTP_PORT))
        appsettings.put(s, "mail_expediteur", "kikan-test@exemple.test")
        appsettings.put(s, "mail_securite", "aucune")
        s.commit()
    os.environ["KIKAN_PUBLIC_URL"] = "https://kikan.test"

    # 6. Effet reel PG : reset_mdp_min = 15 -> expire_le = demande + 15 min, puis refus apres expiration
    email_reset = f"zz-test-dc-reset-{RUN_ID}@exemple.test"
    st_u, u_reset = call(
        "POST",
        "/users",
        {
            "nom": "ZZReset",
            "prenom": "Test",
            "matricule": f"ZZ-TEST-DC-R-{RUN_ID}",
            "email": email_reset,
            "statut": "actif",
        },
        token=adm,
    )
    assert st_u == 201, f"creation salarie reset: {st_u} {u_reset}"
    created_user_ids.append(u_reset["id"])
    st_p, p_reset = call("POST", f"/users/{u_reset['id']}/compte-demandeur", {"mode": "mot_de_passe"}, token=adm)
    assert st_p == 201, f"creation compte portail reset: {st_p} {p_reset}"
    acc_reset_id = p_reset["account_id"]

    avant_demande = utcnow()
    bg = BackgroundTasks()
    with Session(engine) as s:
        auth_router.forgot_password(auth_router.ForgotRequest(identifiant=email_reset), _fake_request(), bg, s)
    for task in bg.tasks:
        task.func(*task.args, **task.kwargs)
    apres_demande = utcnow()

    with Session(engine) as s:
        tok_row = s.exec(
            select(PasswordResetToken).where(PasswordResetToken.account_id == acc_reset_id)
        ).first()
        expire_reset = tok_row.expire_le if tok_row else None
        delta_reset = (expire_reset - avant_demande).total_seconds() if expire_reset else -1

    show(
        "reset_mdp_min=15 : expire_le en base PG = demande + 15 min",
        expire_reset is not None and (15 * 60 - 15) <= delta_reset <= (15 * 60 + 15)
        and abs((expire_reset - apres_demande).total_seconds() - 15 * 60) <= 15,
        f"delta={delta_reset:.1f}s expire={expire_reset}",
    )

    corps_reset = _extraire_corps_mail(email_reset)
    show(
        "mail de reinitialisation annonce la duree reelle du lien (15 minutes)",
        "15 minutes" in corps_reset and "30 minutes" not in corps_reset,
        corps_reset[:120],
    )
    lien_token = _extraire_token_mail(email_reset)
    assert lien_token, "jeton de reinitialisation absent du mail de test"
    # Simule l'expiration du lien en base PG, puis verifie le refus HTTP 400 sur /auth/reset
    with Session(engine) as s:
        tok_row = s.exec(
            select(PasswordResetToken).where(PasswordResetToken.account_id == acc_reset_id)
        ).one()
        tok_row.expire_le = utcnow() - timedelta(seconds=5)
        s.add(tok_row)
        s.commit()
    st_exp, r_exp = call(
        "POST",
        "/auth/reset",
        {"token": lien_token, "new_password": "Zz-Nouveau-Passw0rd-2026!"},
    )
    show("lien de reinitialisation refuse (400) apres expiration", st_exp == 400, f"{st_exp} {r_exp}")

    # 7. Effet reel PG : portail_activation_heures = 48 -> lien d'activation expire a 48 h
    st_set, _ = call("PUT", "/parametres/durees-connexion", {"portail_activation_heures": 48}, token=adm)
    assert st_set == 200
    email_act = f"zz-test-dc-act-{RUN_ID}@exemple.test"
    st_u2, u_act = call(
        "POST",
        "/users",
        {
            "nom": "ZZAct",
            "prenom": "Test",
            "matricule": f"ZZ-TEST-DC-A-{RUN_ID}",
            "email": email_act,
            "statut": "actif",
        },
        token=adm,
    )
    assert st_u2 == 201, f"creation salarie activation: {st_u2} {u_act}"
    created_user_ids.append(u_act["id"])

    avant_act = utcnow()
    bg_act = BackgroundTasks()
    with Session(engine) as s:
        admin_obj = s.get(Account, adm_acc_id)
        res_act = portail_router.provision_one_demandeur(
            u_act["id"],
            portail_router.ProvisionOneRequest(mode="lien"),
            bg_act,
            session=s,
            admin=admin_obj,
        )
    acc_act_id = res_act["account_id"]
    with Session(engine) as s:
        tok_act = s.exec(
            select(PasswordResetToken).where(PasswordResetToken.account_id == acc_act_id)
        ).one()
        expire_act = tok_act.expire_le
        delta_act_h = (expire_act - avant_act).total_seconds() / 3600.0
    show(
        "portail_activation_heures=48 : lien d'activation expire a 48 h en base PG",
        47.95 <= delta_act_h <= 48.05,
        f"delta={delta_act_h:.4f}h expire={expire_act}",
    )

    # 8. Effet reel PG : premiere_liaison_autorisation_jours = 14 -> autorisation a J+14
    st_u3, u_auth = call(
        "POST",
        "/users",
        {
            "nom": "ZZAuth",
            "prenom": "Test",
            "matricule": f"ZZ-TEST-DC-L-{RUN_ID}",
            "email": f"zz-test-dc-l-{RUN_ID}@exemple.test",
            "statut": "actif",
        },
        token=adm,
    )
    assert st_u3 == 201
    created_user_ids.append(u_auth["id"])
    with Session(engine) as s:
        u_obj = s.get(User, u_auth["id"])
        u_obj.premiere_liaison_jusqu_au = None
        s.add(u_obj)
        s.commit()

    st_pl, r_pl = call("POST", "/users/premiere-liaison", {"ids": [u_auth["id"]]}, token=adm)
    attendu_j14 = jour_local() + timedelta(days=14)
    with Session(engine) as s:
        date_pg_auth = s.get(User, u_auth["id"]).premiere_liaison_jusqu_au
    show(
        "premiere_liaison_autorisation_jours=14 : date en base PG = J+14",
        st_pl == 200
        and r_pl.get("nb_autorises") == 1
        and r_pl.get("jusqu_au") == attendu_j14.isoformat()
        and date_pg_auth == attendu_j14,
        f"http={st_pl} {r_pl} pg={date_pg_auth} attendu={attendu_j14}",
    )

    # 9. Effet reel PG : premiere_liaison_initiale_jours = 60 -> ecran ET import (J+60 et date_arrivee+60)
    st_set60, _ = call("PUT", "/parametres/durees-connexion", {"premiere_liaison_initiale_jours": 60}, token=adm)
    assert st_set60 == 200
    aujourd_hui = jour_local()
    arrivee_ecran = aujourd_hui + timedelta(days=10)
    arrivee_import = aujourd_hui + timedelta(days=12)

    st_e1, u_e1 = call(
        "POST",
        "/users",
        {
            "nom": "ZZEcran",
            "prenom": "Actif",
            "matricule": f"ZZ-TEST-DC-E1-{RUN_ID}",
            "email": f"zz-test-dc-e1-{RUN_ID}@exemple.test",
            "statut": "actif",
        },
        token=adm,
    )
    st_e2, u_e2 = call(
        "POST",
        "/users",
        {
            "nom": "ZZEcran",
            "prenom": "Prevu",
            "matricule": f"ZZ-TEST-DC-E2-{RUN_ID}",
            "email": f"zz-test-dc-e2-{RUN_ID}@exemple.test",
            "statut": "prevu",
            "date_arrivee": arrivee_ecran.isoformat(),
        },
        token=adm,
    )
    assert st_e1 == 201 and st_e2 == 201
    created_user_ids.extend([u_e1["id"], u_e2["id"]])

    with Session(engine) as s:
        d_e1 = s.get(User, u_e1["id"]).premiere_liaison_jusqu_au
        d_e2 = s.get(User, u_e2["id"]).premiere_liaison_jusqu_au
    show(
        "premiere_liaison_initiale_jours=60 (ecran) : J+60 et date_arrivee+60",
        d_e1 == aujourd_hui + timedelta(days=60) and d_e2 == arrivee_ecran + timedelta(days=60),
        f"actif={d_e1} prevu={d_e2}",
    )

    mat_i1 = f"ZZ-TEST-DC-I1-{RUN_ID}"
    mat_i2 = f"ZZ-TEST-DC-I2-{RUN_ID}"
    csv_data = (
        "matricule;nom;prenom;email;statut;date_arrivee\n"
        f"{mat_i1};ZZImp;Actif;zz-test-dc-i1-{RUN_ID}@exemple.test;actif;\n"
        f"{mat_i2};ZZImp;Prevu;zz-test-dc-i2-{RUN_ID}@exemple.test;prevu;{arrivee_import.isoformat()}\n"
    )
    st_imp, r_imp = upload_csv("/import/utilisateurs?dry_run=false", "zz-durees.csv", csv_data, adm)
    assert st_imp == 200 and r_imp.get("imported") == 2, f"import: {st_imp} {r_imp}"
    if r_imp.get("lot_id"):
        created_import_lot_ids.append(r_imp["lot_id"])
    with Session(engine) as s:
        u_i1 = s.exec(select(User).where(User.matricule == mat_i1)).one()
        u_i2 = s.exec(select(User).where(User.matricule == mat_i2)).one()
        created_user_ids.extend([u_i1.id, u_i2.id])
        d_i1, d_i2 = u_i1.premiere_liaison_jusqu_au, u_i2.premiere_liaison_jusqu_au
    show(
        "premiere_liaison_initiale_jours=60 (import) : J+60 et date_arrivee+60",
        d_i1 == aujourd_hui + timedelta(days=60) and d_i2 == arrivee_import + timedelta(days=60),
        f"actif={d_i1} prevu={d_i2}",
    )

    # 9b. Effet reel PG : premiere_liaison_initiale_jours = 45 -> nouvelle fiche ET fiche prevu dont date_arrivee change
    st_set45, _ = call("PUT", "/parametres/durees-connexion", {"premiere_liaison_initiale_jours": 45}, token=adm)
    assert st_set45 == 200
    arrivee_init_45 = aujourd_hui + timedelta(days=8)
    arrivee_maj_45 = aujourd_hui + timedelta(days=20)
    st_p45, u_p45 = call(
        "POST",
        "/users",
        {
            "nom": "ZZPrevu45",
            "prenom": "Test",
            "matricule": f"ZZ-TEST-DC-P45-{RUN_ID}",
            "email": f"zz-test-dc-p45-{RUN_ID}@exemple.test",
            "statut": "prevu",
            "date_arrivee": arrivee_init_45.isoformat(),
        },
        token=adm,
    )
    assert st_p45 == 201, f"creation prevu 45: {st_p45} {u_p45}"
    created_user_ids.append(u_p45["id"])
    with Session(engine) as s:
        d_p45_init = s.get(User, u_p45["id"]).premiere_liaison_jusqu_au

    st_put45, r_put45 = call(
        "PUT",
        f"/users/{u_p45['id']}",
        {
            "nom": "ZZPrevu45",
            "prenom": "Test",
            "matricule": f"ZZ-TEST-DC-P45-{RUN_ID}",
            "email": f"zz-test-dc-p45-{RUN_ID}@exemple.test",
            "statut": "prevu",
            "date_arrivee": arrivee_maj_45.isoformat(),
        },
        token=adm,
    )
    assert st_put45 == 200, f"maj date_arrivee 45: {st_put45} {r_put45}"
    with Session(engine) as s:
        d_p45_maj = s.get(User, u_p45["id"]).premiere_liaison_jusqu_au
    show(
        "premiere_liaison_initiale_jours=45 : nouvelle fiche prevu puis changement de date_arrivee suivent 45 j",
        d_p45_init == arrivee_init_45 + timedelta(days=45)
        and d_p45_maj == arrivee_maj_45 + timedelta(days=45),
        f"init={d_p45_init} maj={d_p45_maj}",
    )

    # 10. Non-retroactivite : un lien ou un delai deja pose ne bouge pas quand on change le reglage
    st_chg, _ = call(
        "PUT",
        "/parametres/durees-connexion",
        {
            "reset_mdp_min": 10,
            "portail_activation_heures": 120,
            "premiere_liaison_autorisation_jours": 3,
            "premiere_liaison_initiale_jours": 30,
        },
        token=adm,
    )
    assert st_chg == 200
    with Session(engine) as s:
        expire_act_apres = s.exec(
            select(PasswordResetToken).where(PasswordResetToken.account_id == acc_act_id)
        ).one().expire_le
        d_auth_apres = s.get(User, u_auth["id"]).premiere_liaison_jusqu_au
        d_e1_apres = s.get(User, u_e1["id"]).premiere_liaison_jusqu_au
        d_i2_apres = s.get(User, u_i2.id).premiere_liaison_jusqu_au
    show(
        "non-retroactivite : lien et delais deja poses ne bougent pas apres changement de reglage",
        expire_act_apres == expire_act
        and d_auth_apres == attendu_j14
        and d_e1_apres == d_e1
        and d_i2_apres == d_i2,
        f"lien={expire_act_apres}/{expire_act} auth={d_auth_apres}/{attendu_j14} e1={d_e1_apres}/{d_e1}",
    )

    # 11. Journal d'audit bloque -> HTTP 503 et aucune duree modifiee en base
    st_avant_503, etat_avant_503 = call("GET", "/parametres/durees-connexion", token=adm)
    assert st_avant_503 == 200
    with journal_bloque():
        st_503, r_503 = call("PUT", "/parametres/durees-connexion", {"reset_mdp_min": 25}, token=adm)
    st_apres_503, etat_apres_503 = call("GET", "/parametres/durees-connexion", token=adm)
    show(
        "journal d'audit bloque -> HTTP 503 et aucune duree modifiee en base",
        st_503 == 503 and st_apres_503 == 200 and etat_apres_503 == etat_avant_503,
        f"status={st_503} detail={r_503} avant={etat_avant_503} apres={etat_apres_503}",
    )
    # Apres un refus, l'API passe un temps par la file : sans cette attente, la suite suivante lirait le journal trop tot.
    time.sleep(PASSAGE_DIRECT_SEC + 0.5)

    # 12. Deux enregistrements simultanes sur PostgreSQL : traces sequentielles (30 -> 15 puis 15 -> 20, jamais deux fois "30 ->")
    st_init30, _ = call("PUT", "/parametres/durees-connexion", {"reset_mdp_min": 30}, token=adm)
    assert st_init30 == 200
    with Session(engine) as s:
        max_conc = s.exec(select(func.max(AuditLog.id))).one() or 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(call, "PUT", "/parametres/durees-connexion", {"reset_mdp_min": 15}, adm)
        f2 = pool.submit(call, "PUT", "/parametres/durees-connexion", {"reset_mdp_min": 20}, adm)
        c1, c2 = f1.result(), f2.result()
    with Session(engine) as s:
        logs_conc = list(
            s.exec(
                select(AuditLog)
                .where(AuditLog.id > max_conc, AuditLog.action == "durees_connexion_reglages")
                .order_by(AuditLog.id)
            ).all()
        )
    details_conc = [l.detail for l in logs_conc]
    ok_conc = (
        c1[0] == 200
        and c2[0] == 200
        and len(details_conc) == 2
        and (
            details_conc == ["reset_mdp_min 30 -> 15 min", "reset_mdp_min 15 -> 20 min"]
            or details_conc == ["reset_mdp_min 30 -> 20 min", "reset_mdp_min 20 -> 15 min"]
        )
    )
    show(
        "concurrence PG 2 ecritures simultanees (30 -> 15/20) : traces sequentielles sans doublon '30 ->'",
        ok_conc,
        f"rc={c1[0]}/{c2[0]} details={details_conc}",
    )

finally:
    call("PUT", "/parametres/durees-connexion", DEFAUTS, token=adm)
    if public_url_avant is None:
        os.environ.pop("KIKAN_PUBLIC_URL", None)
    else:
        os.environ["KIKAN_PUBLIC_URL"] = public_url_avant
    with Session(engine) as s:
        for k, v in smtp_avant.items():
            if v is None:
                row = s.get(Setting, k)
                if row:
                    s.delete(row)
            else:
                appsettings.put(s, k, v)
        if created_user_ids:
            acc_ids = list(s.exec(select(Account.id).where(Account.user_id.in_(created_user_ids))).all())
            if acc_ids:
                s.exec(delete(PasswordResetToken).where(PasswordResetToken.account_id.in_(acc_ids)))
                s.exec(delete(Account).where(Account.id.in_(acc_ids)))
            s.exec(delete(User).where(User.id.in_(created_user_ids)))
        if created_import_lot_ids:
            s.exec(delete(ImportLot).where(ImportLot.id.in_(created_import_lot_ids)))
        s.commit()
    smtp_srv.shutdown()

print(f"RESULTAT durees_connexion_check : PASS={OK} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
