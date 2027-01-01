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

"""Tests d'integration des durees reglables jetons et assistant (lot 1 : A1-A6) sur PostgreSQL reel.

Verifie :
- retrocompatibilite (defauts sans reglage) et repli sur (valeurs illisibles ou hors bornes en base) ;
- non-retroactivite des echeances deja creees (confirmation, delegation, jeton) ;
- A5 applique partout (422 avec le vrai maximum, aucun 365 en dur) et A6 applique si jours absent ;
- purge A4 sure avec A4 = 1 h et A3 = 60 min (aucune ligne encore valide ni lisible au titre d'A3 supprimee) ;
- droits : anonyme (401), rh (403), lecture (403), demandeur (404), jeton API (401/403) ;
- concurrence sur PG : deux PUT simultanes -> traces A -> B puis B -> C, cles absentes en parallele -> jamais 500,
  coherence A6 <= A5 apres verrou (422), journal d'audit bloque -> 503 sans ecriture, mise a jour partielle ;
- nettoyage complet des donnees ZZ-TEST-DJA-* et verification de la chaine d'audit en fin de suite.
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlalchemy import text
from sqlmodel import Session, delete, select

from app import appsettings, confirmations, durees_jetons_assistant
from app.routers import parametres as parametres_router
from app.audit_chaine import VERROU_CHAINE, verifier_chaine
from app.auth import create_access_token, hash_password
from app.db import engine
from app.docname import jour_local
from app.models import Account, ApiDelegation, ApiToken, ApiTokenScope, AuditLog, Confirmation, Setting, utcnow

BASE = os.environ.get("API", "http://127.0.0.1:8000")
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD") or os.environ.get("KIKAN_ADMIN_PASSWORD", "")
RUN_ID = secrets.token_hex(3)

DEFAUTS = {
    "confirmation_validite_min": 5,
    "delegation_duree_max_min": 30,
    "delegation_fin_visible_min": 10,
    "conservation_technique_heures": 24,
    "jeton_duree_max_jours": 365,
    "jeton_duree_defaut_jours": 90,
    "preparation_signature_validite_heures": 72,
}

ok = 0
ko = 0


def show(label, cond, detail=""):
    global ok, ko
    if cond:
        ok += 1
        print(f"PASS: {label}")
    else:
        ko += 1
        print(f"FAIL: {label} -- {detail}")


def req(method, path, body=None, token=None, cookie=None, headers=None):
    hdrs = {"X-Kikan-Request": "1"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if cookie:
        hdrs["Cookie"] = f"kikan_session={cookie}"
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    r = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            set_cookie = resp.headers.get("Set-Cookie", "")
            return resp.status, (json.loads(raw) if raw else None), set_cookie
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else None
        except Exception:
            parsed = raw
        return e.code, parsed, ""


def login(username, password):
    s, body, sc = req("POST", "/auth/login", {"username": username, "password": password})
    assert s == 200, f"login {username} failed: {s} {body}"
    cookie = ""
    for part in sc.split(";"):
        part = part.strip()
        if part.startswith("kikan_session="):
            cookie = part.split("=", 1)[1]
    return body["access_token"], cookie


def reset_settings():
    with Session(engine) as s:
        s.exec(delete(Setting).where(Setting.key.in_(list(durees_jetons_assistant.CLES.values()))))
        s.commit()


admin_tok, admin_cookie = login(ADMIN_USER, ADMIN_PASS)

created_token_ids = []
created_account_ids = []
created_delegation_ids = []
created_conf_ids = []

try:
    reset_settings()

    # 1. Retrocompatibilite : valeurs par defaut sans reglage en base
    s, body, _ = req("GET", "/parametres/durees-jetons-assistant", token=admin_tok)
    show("1 GET defauts sans reglage -> 200", s == 200 and body == DEFAUTS, (s, body))

    s, cpt, _ = req("GET", "/confirmations/durees", cookie=admin_cookie)
    show(
        "1b GET /confirmations/durees expose les durees par defaut",
        s == 200 and cpt.get("confirmation_validite_min") == 5 and cpt.get("delegation_duree_max_min") == 30,
        (s, cpt),
    )

    # 2. Repli sur : valeurs corrompues ou hors bornes en base
    with Session(engine) as ses:
        for cle, val in zip(
            durees_jetons_assistant.CLES.values(),
            ["", "abc", "\u00b2", "999999999999", "999", "0"],
        ):
            appsettings.put(ses, cle, val)
        ses.commit()
    s, body, _ = req("GET", "/parametres/durees-jetons-assistant", token=admin_tok)
    show("2 valeurs corrompues/hors bornes en base -> repli sur defaut sans 500", s == 200 and body == DEFAUTS, (s, body))
    reset_settings()

    # 6. Droits : anonyme, rh, lecture, demandeur, jeton API
    s_an, _, _ = req("GET", "/parametres/durees-jetons-assistant")
    show("6a anonyme GET -> 401", s_an == 401, s_an)

    pwd_test = "Zz-Test-Dja-2026!"
    role_tokens = {}
    with Session(engine) as ses:
        for role in ("rh", "lecture", "demandeur"):
            uname = f"zz_test_dja_{role}_{RUN_ID}"
            acc = Account(username=uname, hashed_password=hash_password(pwd_test), role=role, actif=True)
            ses.add(acc)
            ses.flush()
            created_account_ids.append(acc.id)
        ses.commit()
    for role in ("rh", "lecture"):
        uname = f"zz_test_dja_{role}_{RUN_ID}"
        tok_r, _ = login(uname, pwd_test)
        role_tokens[role] = tok_r
    role_tokens["demandeur"] = create_access_token(f"zz_test_dja_demandeur_{RUN_ID}", "demandeur", 0)

    for role in ("rh", "lecture"):
        sg, _, _ = req("GET", "/parametres/durees-jetons-assistant", token=role_tokens[role])
        sp, _, _ = req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": 10}, token=role_tokens[role])
        show(f"6b {role} GET/PUT -> 403", sg == 403 and sp == 403, (sg, sp))

    sg_d, _, _ = req("GET", "/parametres/durees-jetons-assistant", token=role_tokens["demandeur"])
    sp_d, _, _ = req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": 10}, token=role_tokens["demandeur"])
    show("6c demandeur GET/PUT -> 404 neutre", sg_d == 404 and sp_d == 404, (sg_d, sp_d))

    # Creation d'un jeton API outil pour tester le refus d'un jeton sur /parametres/durees-jetons-assistant
    s, tok_resp, _ = req(
        "POST",
        "/integrations/tokens",
        {
            "nom": f"ZZ-TEST-DJA-OUTIL-{RUN_ID}",
            "source": "zztestdja",
            "droits": ["assets_lecture"],
            "portee_globale": True,
            "usage": "outil",
            "hebergement": "externe",
        },
        token=admin_tok,
    )
    show("6d creation jeton outil -> 201", s == 201, (s, tok_resp))
    if s == 201:
        created_token_ids.append(tok_resp["id"])
        api_raw = tok_resp["jeton"]
        sg_api, _, _ = req("GET", "/parametres/durees-jetons-assistant", token=api_raw)
        sp_api, _, _ = req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": 10}, token=api_raw)
        show("6e jeton API GET/PUT -> 401", sg_api == 401 and sp_api == 401, (sg_api, sp_api))

    # 4. A5 applique partout + A6 par defaut
    s, body, _ = req(
        "PUT",
        "/parametres/durees-jetons-assistant",
        {"jeton_duree_max_jours": 90, "jeton_duree_defaut_jours": 30},
        token=admin_tok,
    )
    show("4a reglage A5=90, A6=30 -> 200", s == 200 and body["jeton_duree_max_jours"] == 90 and body["jeton_duree_defaut_jours"] == 30, (s, body))

    s, err_a5, _ = req(
        "POST",
        "/integrations/tokens",
        {
            "nom": f"ZZ-TEST-DJA-TROP-{RUN_ID}",
            "source": "zztestdja",
            "droits": ["assets_lecture"],
            "portee_globale": True,
            "usage": "outil",
            "hebergement": "externe",
            "jours": 180,
        },
        token=admin_tok,
    )
    detail_a5 = (err_a5 or {}).get("detail", "") if isinstance(err_a5, dict) else str(err_a5)
    show(
        "4b creation jeton 180 j avec A5=90 -> 422 avec 90 (sans 365)",
        s == 422 and "90" in detail_a5 and "365" not in detail_a5,
        (s, err_a5),
    )

    s, tok_def, _ = req(
        "POST",
        "/integrations/tokens",
        {
            "nom": f"ZZ-TEST-DJA-DEF-{RUN_ID}",
            "source": "zztestdja",
            "droits": ["assets_lecture"],
            "portee_globale": True,
            "usage": "outil",
            "hebergement": "externe",
        },
        token=admin_tok,
    )
    attendu_def = (jour_local(utcnow()) + timedelta(days=30)).isoformat()
    show(
        "4c creation jeton sans jours applique A6=30",
        s == 201 and tok_def["expire_le"] == attendu_def,
        (s, tok_def, attendu_def),
    )
    if s == 201:
        created_token_ids.append(tok_def["id"])
        echeance_jeton_avant = tok_def["expire_le"]
        id_jeton_def = tok_def["id"]

    # 3. Non-retroactivite : jeton, delegation, confirmation
    # Creer un jeton assistant pour tester delegation et confirmation
    s, tok_asst, _ = req(
        "POST",
        "/integrations/tokens",
        {
            "nom": f"ZZ-TEST-DJA-ASST-{RUN_ID}",
            "source": "zztestdja",
            "droits": ["users_lecture", "users_ecriture"],
            "portee_globale": True,
            "usage": "assistant",
            "roles_delegants": ["informatique"],
            "hebergement": "externe",
            "jours": 60,
        },
        token=admin_tok,
    )
    show("3a creation jeton assistant -> 201", s == 201, (s, tok_asst))
    created_token_ids.append(tok_asst["id"])
    asst_id = tok_asst["id"]
    asst_raw = tok_asst["jeton"]

    # Regler A1=20 min, A2=60 min
    s, _, _ = req(
        "PUT",
        "/parametres/durees-jetons-assistant",
        {"confirmation_validite_min": 20, "delegation_duree_max_min": 60},
        token=admin_tok,
    )
    show("3b reglage A1=20, A2=60 -> 200", s == 200, s)

    s, deleg_resp, _ = req("POST", "/delegations", {"token_id": asst_id}, cookie=admin_cookie)
    show("3c ouverture delegation -> 201", s == 201, (s, deleg_resp))
    deleg_id = deleg_resp["id"]
    deleg_secret = deleg_resp["delegation"]
    created_delegation_ids.append(deleg_id)
    with Session(engine) as ses:
        d_row = ses.get(ApiDelegation, deleg_id)
        d_expire_avant = d_row.expire_le
        d_duree_sec = (d_row.expire_le - d_row.cree_le).total_seconds()
    show("3d delegation creee avec A2=60 min (~3600s)", 3500 <= d_duree_sec <= 3610, d_duree_sec)

    # Proposer une confirmation via /v1/users/{id_externe}?dry_run=true
    s, prop_resp, _ = req(
        "PUT",
        f"/v1/users/ZZ-TEST-DJA-{RUN_ID}?dry_run=true",
        {"nom": "ZZ-TEST-DJA", "prenom": "Alice", "email": f"zz.dja.{RUN_ID}@exemple.test"},
        token=asst_raw,
        headers={"X-Kikan-Delegation": deleg_secret},
    )
    conf_obj = (prop_resp or {}).get("confirmation") if isinstance(prop_resp, dict) else None
    conf_id = conf_obj.get("id") if isinstance(conf_obj, dict) else None
    show("3e simulation /v1 cree confirmation -> 200", s == 200 and bool(conf_id), (s, prop_resp))
    created_conf_ids.append(conf_id)
    with Session(engine) as ses:
        c_row = ses.get(Confirmation, conf_id)
        c_expire_avant = c_row.expire_le
        c_duree_sec = (c_row.expire_le - c_row.cree_le).total_seconds()
    show("3f confirmation creee avec A1=20 min (~1200s)", 1190 <= c_duree_sec <= 1210, c_duree_sec)

    # Changer les reglages (baisse A1=2, A2=10, A5=15, A6=10) : aucune echeance existante ne doit bouger
    s, _, _ = req(
        "PUT",
        "/parametres/durees-jetons-assistant",
        {
            "confirmation_validite_min": 2,
            "delegation_duree_max_min": 10,
            "jeton_duree_max_jours": 15,
            "jeton_duree_defaut_jours": 10,
        },
        token=admin_tok,
    )
    show("3g baisse des reglages -> 200", s == 200, s)
    with Session(engine) as ses:
        c_after = ses.get(Confirmation, conf_id)
        d_after = ses.get(ApiDelegation, deleg_id)
        t_after = ses.get(ApiToken, id_jeton_def)
    show(
        "3h non-retroactivite : confirmation, delegation et jeton conservent leurs echeances",
        c_after.expire_le == c_expire_avant
        and d_after.expire_le == d_expire_avant
        and t_after.expire_le.isoformat() == echeance_jeton_avant,
        (c_after.expire_le, c_expire_avant, d_after.expire_le, d_expire_avant, t_after.expire_le, echeance_jeton_avant),
    )

    # 5. Purge A4 sure avec A4=1 h et A3=60 min
    s, _, _ = req(
        "PUT",
        "/parametres/durees-jetons-assistant",
        {"conservation_technique_heures": 1, "delegation_fin_visible_min": 60},
        token=admin_tok,
    )
    show("5a reglage A4=1 h, A3=60 min -> 200", s == 200, s)
    maintenant = utcnow()
    with Session(engine) as ses:
        admin_acc = ses.exec(select(Account).where(Account.username == ADMIN_USER)).one()
        # Delegation active (expire dans +20 min) : NE DOIT PAS etre purgee
        d_active = ApiDelegation(
            secret_hash=secrets.token_hex(32),
            token_id=asst_id,
            account_id=admin_acc.id,
            jti=f"zz-dja-act-{RUN_ID}",
            token_epoch=admin_acc.token_epoch,
            cree_le=maintenant - timedelta(minutes=10),
            expire_le=maintenant + timedelta(minutes=20),
        )
        # Delegation finie il y a 30 min (dans la fenetre A3=60 min) : NE DOIT PAS etre purgee
        d_recente = ApiDelegation(
            secret_hash=secrets.token_hex(32),
            token_id=asst_id,
            account_id=admin_acc.id,
            jti=f"zz-dja-rec-{RUN_ID}",
            token_epoch=admin_acc.token_epoch,
            cree_le=maintenant - timedelta(minutes=90),
            expire_le=maintenant - timedelta(minutes=30),
            terminee_le=maintenant - timedelta(minutes=30),
            motif_fin="terminee",
        )
        # Delegation expiree il y a 120 min (> A4=1h et > A3=60min) : DOIT etre purgee
        d_vieille = ApiDelegation(
            secret_hash=secrets.token_hex(32),
            token_id=asst_id,
            account_id=admin_acc.id,
            jti=f"zz-dja-old-{RUN_ID}",
            token_epoch=admin_acc.token_epoch,
            cree_le=maintenant - timedelta(minutes=180),
            expire_le=maintenant - timedelta(minutes=120),
        )
        ses.add_all([d_active, d_recente, d_vieille])
        ses.flush()
        created_delegation_ids.extend([d_active.id, d_recente.id, d_vieille.id])

        # Confirmation encore valide (creee il y a 70 min mais expire dans +5 min) : NE DOIT PAS etre purgee
        c_valide = Confirmation(
            id=secrets.token_hex(16),
            token_id=asst_id,
            delegation_id=d_active.id,
            account_id=admin_acc.id,
            jti=d_active.jti,
            operation="users.creer",
            cible=f"users/ZZ-VAL-{RUN_ID}",
            contenu={"nom": "ZZ-TEST-DJA"},
            empreinte=secrets.token_hex(32),
            version_contrat="1.0.0",
            resultat="cree",
            statut="en_attente",
            cree_le=maintenant - timedelta(minutes=70),
            expire_le=maintenant + timedelta(minutes=5),
        )
        # Confirmation expiree il y a 90 min : DOIT etre purgee
        c_vieille = Confirmation(
            id=secrets.token_hex(16),
            token_id=asst_id,
            delegation_id=d_vieille.id,
            account_id=admin_acc.id,
            jti=d_vieille.jti,
            operation="users.creer",
            cible=f"users/ZZ-OLD-{RUN_ID}",
            contenu=None,
            empreinte=secrets.token_hex(32),
            version_contrat="1.0.0",
            resultat="cree",
            statut="expiree",
            cree_le=maintenant - timedelta(minutes=150),
            expire_le=maintenant - timedelta(minutes=90),
        )
        ses.add_all([c_valide, c_vieille])
        ses.commit()
        created_conf_ids.extend([c_valide.id, c_vieille.id])
        id_d_act, id_d_rec, id_d_old = d_active.id, d_recente.id, d_vieille.id
        id_c_val, id_c_old = c_valide.id, c_vieille.id

    with Session(engine) as ses:
        confirmations.purger(ses, maintenant=maintenant)

    with Session(engine) as ses:
        show("5b purge A4=1h/A3=60m garde confirmation encore valide", ses.get(Confirmation, id_c_val) is not None)
        show("5c purge A4=1h/A3=60m supprime confirmation vieille", ses.get(Confirmation, id_c_old) is None)
        show("5d purge A4=1h/A3=60m garde delegation active", ses.get(ApiDelegation, id_d_act) is not None)
        show("5e purge A4=1h/A3=60m garde delegation lisible A3", ses.get(ApiDelegation, id_d_rec) is not None)
        show("5f purge A4=1h/A3=60m supprime delegation vieille", ses.get(ApiDelegation, id_d_old) is None)

    # 7a. Coherence A6 <= A5 apres verrou + mise a jour partielle
    s, _, _ = req(
        "PUT",
        "/parametres/durees-jetons-assistant",
        {"jeton_duree_max_jours": 100, "jeton_duree_defaut_jours": 50},
        token=admin_tok,
    )
    show("7a-init A5=100, A6=50 -> 200", s == 200, s)
    s, _, _ = req("PUT", "/parametres/durees-jetons-assistant", {"jeton_duree_defaut_jours": 120}, token=admin_tok)
    show("7a-1 A6=120 > A5=100 -> 422", s == 422, s)
    s, _, _ = req("PUT", "/parametres/durees-jetons-assistant", {"jeton_duree_max_jours": 40}, token=admin_tok)
    show("7a-2 baisse A5=40 < A6=50 -> 422", s == 422, s)
    s, part, _ = req("PUT", "/parametres/durees-jetons-assistant", {"delegation_fin_visible_min": 25}, token=admin_tok)
    show(
        "7a-3 mise a jour partielle laisse A5/A6 inchanges",
        s == 200 and part["delegation_fin_visible_min"] == 25 and part["jeton_duree_max_jours"] == 100 and part["jeton_duree_defaut_jours"] == 50,
        (s, part),
    )

    # 7b. Deux enregistrements simultanes sur PG : traces A -> B puis B -> C (jamais deux fois A ->)
    s, _, _ = req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": 10}, token=admin_tok)
    assert s == 200
    with Session(engine) as ses:
        dernier_audit_id = ses.exec(select(AuditLog.id).order_by(AuditLog.id.desc())).first() or 0

    barriere = threading.Barrier(2)

    def _put_concurrent(val):
        barriere.wait(timeout=5)
        return req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": val}, token=admin_tok)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_put_concurrent, 20)
        f2 = pool.submit(_put_concurrent, 35)
        r1 = f1.result()
        r2 = f2.result()

    with Session(engine) as ses:
        traces = ses.exec(
            select(AuditLog)
            .where(AuditLog.id > dernier_audit_id, AuditLog.action == "durees_jetons_assistant_reglages")
            .order_by(AuditLog.id)
        ).all()
    details = [t.detail for t in traces]
    valide_chaine = details in (
        ["confirmation_validite_min 10 -> 20 min", "confirmation_validite_min 20 -> 35 min"],
        ["confirmation_validite_min 10 -> 35 min", "confirmation_validite_min 35 -> 20 min"],
    )
    show("7b concurrence PG : traces A->B puis B->C", r1[0] == 200 and r2[0] == 200 and valide_chaine, (r1[0], r2[0], details))

    # 7c. Cles absentes : meme champ ecrit 2 fois en parallele -> 200/200 et traces chainees (jamais 500)
    reset_settings()
    with Session(engine) as ses:
        id_audit_abs = ses.exec(select(AuditLog.id).order_by(AuditLog.id.desc())).first() or 0
    barriere2 = threading.Barrier(2)

    def _put_absent(val):
        barriere2.wait(timeout=5)
        return req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": val}, token=admin_tok)

    with ThreadPoolExecutor(max_workers=2) as pool:
        p1 = pool.submit(_put_absent, 15)
        p2 = pool.submit(_put_absent, 25)
        res_abs = [p1.result()[0], p2.result()[0]]
    with Session(engine) as ses:
        traces_abs = [
            t.detail
            for t in ses.exec(
                select(AuditLog)
                .where(AuditLog.id > id_audit_abs, AuditLog.action == "durees_jetons_assistant_reglages")
                .order_by(AuditLog.id)
            ).all()
        ]
    abs_chaine_ok = traces_abs in (
        ["confirmation_validite_min 5 -> 15 min", "confirmation_validite_min 15 -> 25 min"],
        ["confirmation_validite_min 5 -> 25 min", "confirmation_validite_min 25 -> 15 min"],
    )
    show(
        "7c-1 cles absentes meme champ en parallele -> 200/200 et traces chainees (jamais 500)",
        res_abs == [200, 200] and abs_chaine_ok,
        (res_abs, traces_abs),
    )

    # 7c-2. INSERT exterieur sans ce verrou sur cle absente -> 409 propre (jamais 500)
    reset_settings()
    vrai_put = durees_jetons_assistant.appsettings.put
    deja_ins = {"ok": False}

    def _put_avec_insert_ext(sess, key, value):
        vrai_put(sess, key, value)
        if not deja_ins["ok"] and key == durees_jetons_assistant.CLES["confirmation_validite_min"]:
            deja_ins["ok"] = True
            with Session(engine) as s_ext:
                s_ext.add(Setting(key=key, value="18"))
                s_ext.commit()

    statut_ext = 200
    try:
        durees_jetons_assistant.appsettings.put = _put_avec_insert_ext
        with Session(engine) as ses:
            acc_ext = ses.exec(select(Account).where(Account.username == ADMIN_USER)).one()
            try:
                parametres_router.put_durees_jetons_assistant(
                    durees_jetons_assistant.DureesJetonsAssistantIn(confirmation_validite_min=19),
                    session=ses,
                    account=acc_ext,
                )
            except parametres_router.HTTPException as exc:
                statut_ext = exc.status_code
    finally:
        durees_jetons_assistant.appsettings.put = vrai_put
    show("7c-2 INSERT exterieur sans verrou sur cle absente -> 409 propre", statut_ext == 409, statut_ext)

    # 7c-3. Cles absentes : A5=60 et A6=120 en parallele (10 tours) -> [200, 422], jamais A6 > A5 en base
    incoh_60 = 0
    statuts_60 = []
    for _ in range(10):
        reset_settings()
        bar_a56 = threading.Barrier(2)

        def _put_a56(payload):
            bar_a56.wait(timeout=5)
            return req("PUT", "/parametres/durees-jetons-assistant", payload, token=admin_tok)[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            fa5 = pool.submit(_put_a56, {"jeton_duree_max_jours": 60})
            fa6 = pool.submit(_put_a56, {"jeton_duree_defaut_jours": 120})
            pair = sorted([fa5.result(), fa6.result()])
        statuts_60.append(pair)
        with Session(engine) as ses:
            raw_a5 = appsettings.get(ses, durees_jetons_assistant.CLES["jeton_duree_max_jours"])
            raw_a6 = appsettings.get(ses, durees_jetons_assistant.CLES["jeton_duree_defaut_jours"])
            val_a5 = int(raw_a5) if raw_a5 is not None else 365
            val_a6 = int(raw_a6) if raw_a6 is not None else 90
        if val_a6 > val_a5:
            incoh_60 += 1
    show(
        "7c-3 cles absentes A5=60 vs A6=120 (10 tours) -> [200, 422], jamais A6 > A5",
        incoh_60 == 0 and all(p == [200, 422] for p in statuts_60),
        (incoh_60, statuts_60),
    )

    # 7c-4. Cles absentes : A5=100 et A6=120 en parallele (10 tours, les deux passent isolement sur defauts 365/90) -> [200, 422], jamais A6 > A5
    incoh_100 = 0
    statuts_100 = []
    for _ in range(10):
        reset_settings()
        bar_a100 = threading.Barrier(2)

        def _put_a100(payload):
            bar_a100.wait(timeout=5)
            return req("PUT", "/parametres/durees-jetons-assistant", payload, token=admin_tok)[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            fa5 = pool.submit(_put_a100, {"jeton_duree_max_jours": 100})
            fa6 = pool.submit(_put_a100, {"jeton_duree_defaut_jours": 120})
            pair = sorted([fa5.result(), fa6.result()])
        statuts_100.append(pair)
        with Session(engine) as ses:
            raw_a5 = appsettings.get(ses, durees_jetons_assistant.CLES["jeton_duree_max_jours"])
            raw_a6 = appsettings.get(ses, durees_jetons_assistant.CLES["jeton_duree_defaut_jours"])
            val_a5 = int(raw_a5) if raw_a5 is not None else 365
            val_a6 = int(raw_a6) if raw_a6 is not None else 90
        if val_a6 > val_a5:
            incoh_100 += 1
    show(
        "7c-4 cles absentes A5=100 vs A6=120 (10 tours) -> [200, 422], jamais A6 > A5",
        incoh_100 == 0 and all(p == [200, 422] for p in statuts_100),
        (incoh_100, statuts_100),
    )

    # 7d. Journal d'audit bloque -> 503 sans aucune ecriture en base
    s, avant_503, _ = req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": 11}, token=admin_tok)
    assert s == 200
    conn_lock = engine.connect()
    try:
        conn_lock.execute(text("SELECT pg_advisory_lock(:k)"), {"k": VERROU_CHAINE})
        conn_lock.commit()
        s_503, _, _ = req("PUT", "/parametres/durees-jetons-assistant", {"confirmation_validite_min": 44}, token=admin_tok)
    finally:
        conn_lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": VERROU_CHAINE})
        conn_lock.commit()
        conn_lock.close()
    s_apres, apres_503, _ = req("GET", "/parametres/durees-jetons-assistant", token=admin_tok)
    show(
        "7d journal bloque -> 503 et valeur inchangee en base",
        s_503 == 503 and s_apres == 200 and apres_503["confirmation_validite_min"] == 11,
        (s_503, apres_503),
    )
    # Le refus 55P03 arme `audit_attente.passage_direct()` pendant PASSAGE_DIRECT_SEC (5 s) dans le processus API :
    # attendre la refermeture pour ne pas envoyer les traces de la suite suivante (`postes_check`) dans `audit_attente`.
    from app.audit_attente import PASSAGE_DIRECT_SEC  # noqa: E402
    time.sleep(PASSAGE_DIRECT_SEC + 0.5)

finally:
    # Nettoyage complet et restauration des defauts
    reset_settings()
    with Session(engine) as ses:
        if created_conf_ids:
            ses.exec(delete(Confirmation).where(Confirmation.id.in_(created_conf_ids)))
        if created_delegation_ids:
            ses.exec(delete(ApiDelegation).where(ApiDelegation.id.in_(created_delegation_ids)))
        if created_token_ids:
            ses.exec(delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(created_token_ids)))
            ses.exec(delete(ApiToken).where(ApiToken.id.in_(created_token_ids)))
        if created_account_ids:
            ses.exec(delete(Account).where(Account.id.in_(created_account_ids)))
        ses.commit()

# Verification de la chaine d'audit en fin de suite
with Session(engine) as ses:
    rapport_chaine = verifier_chaine(ses)
show("8 integrite chaine d'audit intacte en fin de suite", rapport_chaine.get("statut") == "ok", rapport_chaine)

print(f"\nBilan durees_jetons_assistant_check : {ok} PASS, {ko} FAIL")
sys.exit(0 if ko == 0 else 1)
