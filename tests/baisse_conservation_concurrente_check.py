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

"""Integration PostgreSQL reelle (2 sessions) pour la baisse concurrente de conservation.

Verifie les 5 criteres sur RGPD (VM disparues, demandes de poste) et veille CERT-FR :
- C1 : 2 sessions PG croisees sous appsettings.verrouiller (A 12->24, B 18 -> 409, rien ecrit) ;
- C2 : un autre reglage change par A n'est pas ecrase par B ;
- C3 : valeur changee encore avant le clic (24->36) -> 409 avec *_actuelle=24, puis 200 avec *_actuelle=36 et trace 36 -> 18 ;
- C4 : comptes sans droit (rh, lecture) -> 403 sans reveler la valeur actuelle ;
- C5 : hausse ou valeur inchangee -> 200 sans confirmation ;
- Chaine d'audit valide et aucun verrou consultatif residuel.
ASCII strict, donnees fictives ZZ-TEST-*, nettoyage garanti (atexit).
"""
import atexit
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlmodel import Session, select

from app import appsettings, audit_chaine, edr_import, edr_socle, postes_demandes, tickets as tickets_svc, vm_service
from app.audit import audit_scelle
from app.audit_chaine import VERROU_CHAINE
from app.db import engine
from app.models import Account, AuditLog, Setting
from app.routers import edr as edr_router, rgpd as rgpd_router

API = os.environ.get("API", "http://127.0.0.1:8000")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD") or os.environ["KIKAN_ADMIN_PASSWORD"]
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def call(method, path, body=None, token=None):
    hdrs = {}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, raw


def login(username, password):
    st, data = call("POST", "/auth/login", {"username": username, "password": password})
    assert st == 200 and data and "access_token" in data, f"login {username} echoue: {st} {data}"
    return data["access_token"]


def _sauver_settings(cles):
    out = {}
    with Session(engine) as s:
        for cle in cles:
            row = s.get(Setting, cle)
            out[cle] = row.value if row is not None else None
    return out


def _restaurer_settings(snapshot):
    with Session(engine) as s:
        for cle, val in snapshot.items():
            row = s.get(Setting, cle)
            if val is None:
                if row is not None:
                    s.delete(row)
            else:
                appsettings.put(s, cle, val)
        s.commit()


def _attendre_verrou_bloque(timeout=3.0):
    fin = time.monotonic() + timeout
    while time.monotonic() < fin:
        with engine.connect() as c:
            n = c.execute(
                text("SELECT COUNT(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = :k AND NOT granted"),
                {"k": appsettings.VERROU_REGLAGES},
            ).scalar_one()
            if n >= 1:
                return True
        time.sleep(0.05)
    return False


CLES_SAUVEGARDEES = (
    vm_service.RETENTION_KEY,
    postes_demandes.RETENTION_KEY,
    "retention_apres_sortie_mois",
    "purge_delai_grace_jours",
    "retention_audit_mois",
    "retention_reprise_audit_mois",
    "purge_audit_planifiee",
    tickets_svc.VEILLE_CONSERVATION_KEY,
    tickets_svc.CORRECTIF_DELAI_COURT_KEY,
    tickets_svc.VEILLE_INTERVALLE_KEY,
    *edr_socle.CLES_REGLAGES,
)
_SNAPSHOT = _sauver_settings(CLES_SAUVEGARDEES)
_COMPTES_CREES = []


def _cleanup():
    _restaurer_settings(_SNAPSHOT)
    if _COMPTES_CREES:
        with Session(engine) as s:
            for uname in _COMPTES_CREES:
                acc = s.exec(select(Account).where(Account.username == uname)).first()
                if acc is not None:
                    s.delete(acc)
            s.commit()


atexit.register(_cleanup)

with Session(engine) as s_init_ch:
    _CHAINE_DEBUT = audit_chaine.verifier_chaine(s_init_ch)
    _MAX_AUDIT_ID_DEBUT = s_init_ch.exec(select(func.max(AuditLog.id))).one() or 0

ADM = login("admin", ADMIN_PW)

# Creer deux comptes fictifs (rh et lecture) pour C4
TOK_ROLES = {}
for role in ("rh", "lecture"):
    uname = f"zz-test-cons-{role}"
    pw = f"ZzTestCons!{role}2026"
    st_c, body_c = call("POST", "/auth/accounts", {"username": uname, "password": pw, "role": role}, token=ADM)
    if st_c in (200, 201) and body_c:
        _COMPTES_CREES.append(uname)
        call("PUT", f"/auth/accounts/{body_c['id']}", {"portee_globale": True}, token=ADM)
    TOK_ROLES[role] = login(uname, pw)


print("== 1. C1 + C3 : 2 sessions PG croisees sous appsettings.verrouiller (RGPD demandes de poste) ==")
with Session(engine) as s_init:
    appsettings.put(s_init, postes_demandes.RETENTION_KEY, "12")
    s_init.commit()
    max_audit_rgpd = s_init.exec(select(func.max(AuditLog.id))).one() or 0

s2_pret = threading.Event()
res_s2 = {}


def _session_b_rgpd():
    with Session(engine) as s2:
        try:
            s2_pret.set()
            rgpd_router.appliquer_retention(s2, rgpd_router.RetentionSetting(retention_demandes_poste_mois=18))
            s2.commit()
            res_s2["status"] = 200
        except HTTPException as exc:
            s2.rollback()
            res_s2["status"] = exc.status_code
            res_s2["detail"] = exc.detail
        except Exception as exc:
            s2.rollback()
            res_s2["err"] = f"{type(exc).__name__}: {exc}"


with Session(engine) as s1:
    b1, a1 = rgpd_router.appliquer_retention(s1, rgpd_router.RetentionSetting(retention_demandes_poste_mois=24))
    t2 = threading.Thread(target=_session_b_rgpd, daemon=True)
    t2.start()
    s2_pret.wait(timeout=5)
    bloque = _attendre_verrou_bloque(timeout=3.0)
    audit_scelle(s1, "admin", "rgpd_retention", target="parametres/retention", detail=rgpd_router.detail_retention(b1, a1))
    s1.commit()

t2.join(timeout=10)
st_lu, lu = call("GET", "/rgpd/retention", token=ADM)
show(
    "C1 PG 2 sessions RGPD : A passe 12->24 sous verrou, B (18 sans confirmation) attend puis recoit 409",
    bloque and res_s2.get("status") == 409 and lu.get("retention_demandes_poste_mois") == 24,
    f"bloque={bloque} s2={res_s2} lu={lu.get('retention_demandes_poste_mois')}",
)

# C3 : valeur passee 24->36 avant clic de confirmation (actuelle=24 refusee en 409, puis actuelle=36 -> 200 + trace 36 -> 18)
st_36, _ = call("PUT", "/rgpd/retention", {"retention_demandes_poste_mois": 36}, token=ADM)
st_c3_refus, c3_refus = call(
    "PUT", "/rgpd/retention",
    {"retention_demandes_poste_mois": 18, "retention_demandes_poste_mois_actuelle": 24},
    token=ADM,
)
st_c3_ok, c3_ok = call(
    "PUT", "/rgpd/retention",
    {"retention_demandes_poste_mois": 18, "retention_demandes_poste_mois_actuelle": 36},
    token=ADM,
)
with Session(engine) as s_v:
    logs_rgpd = [
        l.detail or ""
        for l in s_v.exec(
            select(AuditLog).where(AuditLog.id > max_audit_rgpd, AuditLog.action == "rgpd_retention").order_by(AuditLog.id)
        ).all()
    ]
show(
    "C3 PG RGPD : 24->36 avant clic -> 409 avec actuelle=24, puis 200 avec actuelle=36 et trace 36 -> 18",
    st_36 == 200
    and st_c3_refus == 409 and c3_refus.get("code") == "baisse_conservation_confirmation_requise"
    and st_c3_ok == 200 and c3_ok.get("retention_demandes_poste_mois") == 18
    and any("demandes poste 36 -> 18 mois" in d for d in logs_rgpd),
    f"refus={(st_c3_refus, c3_refus)} ok={st_c3_ok} logs={logs_rgpd[-2:]}",
)

print("== 2. C1 + C3 : veille CERT-FR (PUT /parametres/tickets) ==")
st_v_180, _ = call("PUT", "/parametres/tickets", {"correctif_veille_conservation_jours": 180}, token=ADM)
st_v_refus, v_refus = call("PUT", "/parametres/tickets", {"correctif_veille_conservation_jours": 120}, token=ADM)
st_v_240, _ = call("PUT", "/parametres/tickets", {"correctif_veille_conservation_jours": 240}, token=ADM)
st_v_c3, v_c3 = call(
    "PUT", "/parametres/tickets",
    {"correctif_veille_conservation_jours": 120, "correctif_veille_conservation_jours_actuelle": 180},
    token=ADM,
)
st_v_ok, v_ok = call(
    "PUT", "/parametres/tickets",
    {"correctif_veille_conservation_jours": 120, "correctif_veille_conservation_jours_actuelle": 240},
    token=ADM,
)
show(
    "C1+C3 PG veille CERT-FR : baisse sans confirmation 409, obsolete 180->409, confirmee 240->200",
    st_v_180 == 200 and st_v_refus == 409 and v_refus.get("code") == "baisse_conservation_confirmation_requise"
    and st_v_240 == 200 and st_v_c3 == 409 and v_c3.get("code") == "baisse_conservation_confirmation_requise"
    and st_v_ok == 200 and v_ok.get("correctif_veille_conservation_jours") == 120,
    f"refus={st_v_refus} c3={st_v_c3} ok={st_v_ok}",
)

print("== 2b. C1 + C3 : 2 sessions PG croisees sous appsettings.verrouiller (Source EDR) ==")
with Session(engine) as s_e_init:
    edr_socle.enregistrer_reglages(s_e_init, {"conservation_jours": 30})
    s_e_init.commit()
    max_audit_edr = s_e_init.exec(select(func.max(AuditLog.id))).one() or 0
    acc_admin = s_e_init.exec(select(Account).where(Account.username == "admin")).first()

s2_edr_pret = threading.Event()
res_s2_edr = {}


class _FakeReqEdr:
    client = type("C", (), {"host": "127.0.0.1"})()
    headers = {}


def _session_b_edr():
    with Session(engine) as s2:
        try:
            s2_edr_pret.set()
            edr_router.modifier_reglages_edr(
                _FakeReqEdr(),
                edr_router.ReglagesEdrInterneIn(conservation_jours=45),
                account=acc_admin,
                session=s2,
            )
            res_s2_edr["status"] = 200
        except HTTPException as exc:
            s2.rollback()
            res_s2_edr["status"] = exc.status_code
            res_s2_edr["detail"] = exc.detail
        except Exception as exc:
            s2.rollback()
            res_s2_edr["err"] = f"{type(exc).__name__}: {exc}"


with Session(engine) as s1:
    appsettings.verrouiller(s1, edr_socle.CLES_REGLAGES)
    avant_e1 = edr_socle.lire_reglages(s1)
    apres_e1 = edr_socle.enregistrer_reglages(s1, {"conservation_jours": 90})
    t2_e = threading.Thread(target=_session_b_edr, daemon=True)
    t2_e.start()
    s2_edr_pret.wait(timeout=5)
    bloque_edr = _attendre_verrou_bloque(timeout=3.0)
    det_e1 = edr_import.detail_reglages(avant_e1, apres_e1)
    if det_e1:
        audit_scelle(s1, "admin", "edr_reglages", target="edr/reglages", detail=det_e1)
    s1.commit()

t2_e.join(timeout=10)
st_edr_lu, edr_lu = call("GET", "/edr/reglages", token=ADM)
show(
    "C1 PG 2 sessions EDR : A passe 30->90 sous verrou, B (45 sans confirmation) attend puis recoit 409",
    bloque_edr and res_s2_edr.get("status") == 409 and edr_lu.get("conservation_jours") == 90,
    f"bloque={bloque_edr} s2={res_s2_edr} lu={edr_lu.get('conservation_jours')}",
)

st_e_120, _ = call("PUT", "/edr/reglages", {"conservation_jours": 120}, token=ADM)
st_e_c3, e_c3 = call(
    "PUT", "/edr/reglages",
    {"conservation_jours": 45, "conservation_jours_actuelle": 90},
    token=ADM,
)
st_e_ok, e_ok = call(
    "PUT", "/edr/reglages",
    {"conservation_jours": 45, "conservation_jours_actuelle": 120},
    token=ADM,
)
with Session(engine) as s_ve:
    logs_edr = [
        l.detail or ""
        for l in s_ve.exec(
            select(AuditLog).where(AuditLog.id > max_audit_edr, AuditLog.action == "edr_reglages").order_by(AuditLog.id)
        ).all()
    ]
show(
    "C3 PG EDR : 90->120 avant clic -> 409 avec actuelle=90, puis 200 avec actuelle=120 et trace 120 -> 45",
    st_e_120 == 200
    and st_e_c3 == 409 and e_c3.get("code") == "baisse_conservation_confirmation_requise"
    and st_e_ok == 200 and e_ok.get("conservation_jours") == 45
    and any("conservation_jours : 120 -> 45" in d for d in logs_edr),
    f"c3={(st_e_c3, e_c3)} ok={st_e_ok} logs={logs_edr[-2:]}",
)

print("== 2c. Audit + reprise + purge planifiee (regle unique : duree reellement appliquee) ==")
call("PUT", "/rgpd/retention", {"purge_audit_planifiee": False, "retention_audit_mois": 0, "retention_reprise_audit_mois": 60}, token=ADM)
# Meme clic active purge planifiee + 0 -> 12 : 409 sans actuelle, 200 avec audit=0 et reprise=60
st_aud_409, aud_409 = call("PUT", "/rgpd/retention", {"purge_audit_planifiee": True, "retention_audit_mois": 12}, token=ADM)
st_aud_ok, aud_ok = call(
    "PUT", "/rgpd/retention",
    {
        "purge_audit_planifiee": True,
        "retention_audit_mois": 12,
        "retention_audit_mois_actuelle": 0,
        "retention_reprise_audit_mois_actuelle": 60,
    },
    token=ADM,
)
# Reprise 60 -> 24 avec purge planifiee active (audit=12) -> 409 sans actuelle, 200 avec audit=12 et reprise=60
st_rep_409, rep_409 = call("PUT", "/rgpd/retention", {"retention_reprise_audit_mois": 24}, token=ADM)
st_rep_ok, rep_ok = call(
    "PUT", "/rgpd/retention",
    {
        "retention_reprise_audit_mois": 24,
        "retention_audit_mois_actuelle": 12,
        "retention_reprise_audit_mois_actuelle": 60,
    },
    token=ADM,
)
# 12 -> 0 n'est pas une baisse -> 200 sans confirmation
st_aud_illim, aud_illim = call("PUT", "/rgpd/retention", {"retention_audit_mois": 0}, token=ADM)
show(
    "PG audit + reprise : 0->12 409 puis 200, reprise 60->24 409 puis 200, 12->0 direct",
    st_aud_409 == 409 and aud_409.get("code") == "baisse_conservation_confirmation_requise"
    and st_aud_ok == 200 and aud_ok.get("retention_audit_mois") == 12
    and st_rep_409 == 409 and rep_409.get("code") == "baisse_conservation_confirmation_requise"
    and st_rep_ok == 200 and rep_ok.get("retention_reprise_audit_mois") == 24
    and st_aud_illim == 200 and aud_illim.get("retention_audit_mois") == 0,
    f"aud={(st_aud_409, st_aud_ok, st_aud_illim)} rep={(st_rep_409, st_rep_ok)}",
)

print("== 2d. 2 scenarios a 2 personnes sur PostgreSQL (regle unique : activation purge et trace de reprise) ==")
# Scenario 1 (Bloquant) : A voit journal illimite (0), purge inactive ; B passe journal a 6 (200 sans avertir) ;
# A active la purge -> 409 sous verrou, rien ecrit, confirmation montre 6 mois, puis 200 avec (6, 60).
call("PUT", "/rgpd/retention", {"purge_audit_planifiee": False, "retention_audit_mois": 0, "retention_reprise_audit_mois": 60}, token=ADM)
s_a1_pret = threading.Event()
res_a1 = {}


def _session_a_active_purge():
    with Session(engine) as s_a:
        try:
            s_a1_pret.set()
            rgpd_router.appliquer_retention(s_a, rgpd_router.RetentionSetting(purge_audit_planifiee=True))
            s_a.commit()
            res_a1["status"] = 200
        except HTTPException as exc:
            s_a.rollback()
            res_a1["status"] = exc.status_code
            res_a1["detail"] = exc.detail
        except Exception as exc:
            s_a.rollback()
            res_a1["err"] = f"{type(exc).__name__}: {exc}"


with Session(engine) as s_b1:
    # B passe journal a 6 (purge inactive -> 200 sans avertir) sous verrou
    b_b1, a_b1 = rgpd_router.appliquer_retention(s_b1, rgpd_router.RetentionSetting(retention_audit_mois=6))
    t_a1 = threading.Thread(target=_session_a_active_purge, daemon=True)
    t_a1.start()
    s_a1_pret.wait(timeout=5)
    bloque_a1 = _attendre_verrou_bloque(timeout=3.0)
    audit_scelle(s_b1, "admin", "rgpd_retention", target="parametres/retention", detail=rgpd_router.detail_retention(b_b1, a_b1))
    s_b1.commit()

t_a1.join(timeout=10)
st_lu1, lu1 = call("GET", "/rgpd/retention", token=ADM)
st_conf1, conf1 = call(
    "PUT", "/rgpd/retention",
    {
        "purge_audit_planifiee": True,
        "retention_audit_mois_actuelle": lu1.get("retention_audit_mois"),
        "retention_reprise_audit_mois_actuelle": lu1.get("retention_reprise_audit_mois"),
    },
    token=ADM,
)
show(
    "PG 2 personnes (Bloquant) : B passe journal 0->6, A active purge -> 409 rien ecrit, relecture=6, confirmation->200",
    bloque_a1 and res_a1.get("status") == 409
    and lu1.get("purge_audit_planifiee") is False and lu1.get("retention_audit_mois") == 6
    and st_conf1 == 200 and conf1.get("purge_audit_planifiee") is True,
    f"bloque={bloque_a1} a1={res_a1} lu={(lu1.get('purge_audit_planifiee'), lu1.get('retention_audit_mois'))} conf={st_conf1}",
)

# Scenario 2 (Majeur) : meme scenario sur la trace de reprise quand le journal passe de 0 a 12
call("PUT", "/rgpd/retention", {"purge_audit_planifiee": False, "retention_audit_mois": 0, "retention_reprise_audit_mois": 60}, token=ADM)
s_a2_pret = threading.Event()
res_a2 = {}


def _session_a_active_sans_reprise():
    with Session(engine) as s_a:
        try:
            s_a2_pret.set()
            # A envoie audit_actuelle=12 mais sans reprise_actuelle -> doit recevoir 409 car reprise passe de None a 60
            rgpd_router.appliquer_retention(
                s_a,
                rgpd_router.RetentionSetting(purge_audit_planifiee=True, retention_audit_mois_actuelle=12),
            )
            s_a.commit()
            res_a2["status"] = 200
        except HTTPException as exc:
            s_a.rollback()
            res_a2["status"] = exc.status_code
            res_a2["detail"] = exc.detail
        except Exception as exc:
            s_a.rollback()
            res_a2["err"] = f"{type(exc).__name__}: {exc}"


with Session(engine) as s_b2:
    b_b2, a_b2 = rgpd_router.appliquer_retention(s_b2, rgpd_router.RetentionSetting(retention_audit_mois=12))
    t_a2 = threading.Thread(target=_session_a_active_sans_reprise, daemon=True)
    t_a2.start()
    s_a2_pret.wait(timeout=5)
    bloque_a2 = _attendre_verrou_bloque(timeout=3.0)
    audit_scelle(s_b2, "admin", "rgpd_retention", target="parametres/retention", detail=rgpd_router.detail_retention(b_b2, a_b2))
    s_b2.commit()

t_a2.join(timeout=10)
st_lu2, lu2 = call("GET", "/rgpd/retention", token=ADM)
st_conf2, conf2 = call(
    "PUT", "/rgpd/retention",
    {
        "purge_audit_planifiee": True,
        "retention_audit_mois_actuelle": lu2.get("retention_audit_mois"),
        "retention_reprise_audit_mois_actuelle": lu2.get("retention_reprise_audit_mois"),
    },
    token=ADM,
)
show(
    "PG 2 personnes (Majeur) : B passe journal 0->12, A active sans reprise_actuelle -> 409 rien ecrit, puis 200 avec (12, 60)",
    bloque_a2 and res_a2.get("status") == 409
    and lu2.get("purge_audit_planifiee") is False and lu2.get("retention_audit_mois") == 12
    and st_conf2 == 200 and conf2.get("purge_audit_planifiee") is True,
    f"bloque={bloque_a2} a2={res_a2} lu={(lu2.get('purge_audit_planifiee'), lu2.get('retention_audit_mois'))} conf={st_conf2}",
)

print("== 3. C2 : un autre reglage change par A n'est pas ecrase par B ==")
st_a2, _ = call("PUT", "/rgpd/retention", {"mois": 36}, token=ADM)
st_b2, r_b2 = call("PUT", "/rgpd/retention", {"delai_grace_jours": 45}, token=ADM)
show(
    "C2 PG RGPD : changement de A (mois=36) preserve quand B modifie delai_grace_jours=45",
    st_a2 == 200 and st_b2 == 200 and r_b2.get("mois") == 36 and r_b2.get("delai_grace_jours") == 45,
    (st_a2, st_b2, r_b2.get("mois"), r_b2.get("delai_grace_jours")),
)

print("== 4. C4 : comptes sans droit -> 403 sans reveler la valeur actuelle ==")
call("PUT", "/rgpd/retention", {"retention_vm_disparues_mois": 47}, token=ADM)
call("PUT", "/parametres/tickets", {"correctif_veille_conservation_jours": 273}, token=ADM)
call("PUT", "/edr/reglages", {"conservation_jours": 173}, token=ADM)
ok_c4 = True
det_c4 = []
for role, tok in TOK_ROLES.items():
    for chemin, corps, secret, attendu_st in (
        ("/rgpd/retention", {"retention_vm_disparues_mois": 12}, "47", 403),
        ("/parametres/tickets", {"correctif_veille_conservation_jours": 90}, "273", 403),
        ("/edr/reglages", {"conservation_jours": 30}, "173", 404),
    ):
        st_r, rep_r = call("PUT", chemin, corps, token=tok)
        if st_r != attendu_st or secret in json.dumps(rep_r):
            ok_c4 = False
        det_c4.append((role, chemin, st_r))
show("C4 PG sans droit (rh, lecture) : 403/404 sans fuite de valeur", ok_c4, det_c4)

print("== 5. C5 : hausse ou valeur inchangee -> 200 sans confirmation ==")
st_h1, _ = call("PUT", "/rgpd/retention", {"retention_vm_disparues_mois": 50}, token=ADM)
st_h2, _ = call("PUT", "/rgpd/retention", {"retention_vm_disparues_mois": 50}, token=ADM)
st_h3, _ = call("PUT", "/parametres/tickets", {"correctif_veille_conservation_jours": 300}, token=ADM)
st_h4, _ = call("PUT", "/parametres/tickets", {"correctif_veille_conservation_jours": 300}, token=ADM)
st_h5, _ = call("PUT", "/edr/reglages", {"conservation_jours": 200}, token=ADM)
st_h6, _ = call("PUT", "/edr/reglages", {"conservation_jours": 200}, token=ADM)
show("C5 PG hausse et valeur inchangee : 200 direct sans confirmation",
     [st_h1, st_h2, st_h3, st_h4, st_h5, st_h6] == [200, 200, 200, 200, 200, 200],
     [st_h1, st_h2, st_h3, st_h4, st_h5, st_h6])

print("== 6. Integrite chaine d'audit et verrous consultatifs ==")
with Session(engine) as s_ch:
    etat_chaine = audit_chaine.verifier_chaine(s_ch)
    prec_row = s_ch.exec(
        select(AuditLog)
        .where(AuditLog.id <= _MAX_AUDIT_ID_DEBUT, AuditLog.chaine_seq.is_not(None))
        .order_by(AuditLog.id.desc())
        .limit(1)
    ).first()
    ajoutees = s_ch.exec(
        select(AuditLog).where(AuditLog.id > _MAX_AUDIT_ID_DEBUT).order_by(AuditLog.id.asc())
    ).all()
    ajoutees_ok = bool(ajoutees) and prec_row is not None
    if ajoutees_ok:
        prev_seq = int(prec_row.chaine_seq)
        prev_hash = prec_row.chaine_empreinte
        for r in ajoutees:
            if r.chaine_seq is None or not r.chaine_precedent or not r.chaine_empreinte:
                ajoutees_ok = False
                break
            attendu_hmac = audit_chaine.calculer_empreinte(
                chaine_seq=int(r.chaine_seq),
                chaine_precedent=r.chaine_precedent,
                ts=r.ts,
                actor=r.actor,
                action=r.action,
                target=r.target,
                status=r.status,
                ip=r.ip,
                detail=r.detail,
                confirme_par=r.confirme_par,
            )
            if int(r.chaine_seq) != prev_seq + 1 or r.chaine_precedent != prev_hash or r.chaine_empreinte != attendu_hmac:
                ajoutees_ok = False
                break
            prev_seq = int(r.chaine_seq)
            prev_hash = r.chaine_empreinte
with engine.connect() as c_v:
    verrous_restants = c_v.execute(
        text("SELECT COUNT(*) FROM pg_locks WHERE locktype = 'advisory' AND objid IN (:r, :c)"),
        {"r": appsettings.VERROU_REGLAGES, "c": VERROU_CHAINE},
    ).scalar_one()
aucune_nouvelle_rupture = (
    (etat_chaine.get("statut") == "ok" if _CHAINE_DEBUT.get("statut") == "ok" else True)
    and etat_chaine.get("premiere_rupture_id") == _CHAINE_DEBUT.get("premiere_rupture_id")
    and etat_chaine.get("motif_rupture") == _CHAINE_DEBUT.get("motif_rupture")
)
show(
    "chaine d'audit sans nouvelle rupture (lignes ajoutees chainees) et aucun verrou consultatif residuel",
    aucune_nouvelle_rupture and ajoutees_ok and verrous_restants == 0,
    f"debut={(_CHAINE_DEBUT.get('statut'), _CHAINE_DEBUT.get('motif_rupture'), _CHAINE_DEBUT.get('premiere_rupture_id'))} "
    f"fin={(etat_chaine.get('statut'), etat_chaine.get('motif_rupture'), etat_chaine.get('premiere_rupture_id'))} "
    f"ajoutees={len(ajoutees)} ajoutees_ok={ajoutees_ok} verrous={verrous_restants}",
)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
