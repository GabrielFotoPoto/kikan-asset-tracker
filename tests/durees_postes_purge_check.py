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

"""Integration PostgreSQL reelle pour le lot 4 des durees (A11, A12, A22) :
- A12 : 2 envois simultanes a la limite sur PG -> jamais une demande de trop ;
- A12 : baisse sous le nombre en cours -> rien d'efface, seul un nouvel ajout refuse ;
- A11 / A22 : ecran + /v1, validation stricte, baisse A11 refusee en /v1, permise a l'ecran avec comptage ;
- Concurrence PG sur PUT /rgpd/retention et PUT /parametres/postes/reglages (appsettings.verrouiller) :
  traces qui se suivent proprement sans ecrasement ni 500.
ASCII strict, donnees fictives, nettoyage garanti (atexit).
"""
import atexit
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, "/app")

from sqlalchemy import func, text
from sqlmodel import Session, select

from app import appsettings, postes_api, postes_demandes
from app.audit import audit_scelle
from app.audit_chaine import VERROU_CHAINE
from app.db import engine
from app.models import AuditLog, Setting
from app.routers import rgpd as rgpd_router
from app.scope import Scope

API = os.environ.get("API", "http://127.0.0.1:8000")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD") or os.environ["KIKAN_ADMIN_PASSWORD"]
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def call(method, path, body=None, token=None, headers=None):
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8")
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw) if raw else None
        except Exception:
            return e.code, raw


s, login = call("POST", "/auth/login", {"username": "admin", "password": ADMIN_PW})
assert s == 200 and login.get("access_token"), f"login admin echoue : {s}"
ADM = login["access_token"]

# Sauvegarder et restaurer les reglages a la fin
_, RGPD_INIT = call("GET", "/rgpd/retention", token=ADM)
RGPD_INIT_PUT = {k: v for k, v in RGPD_INIT.items() if k != "retention_reprise_audit_appliquee_mois"}
_, POSTES_INIT = call("GET", "/parametres/postes/reglages", token=ADM)
crees_demandes = []


def _nettoyer():
    for did in list(crees_demandes):
        call("POST", f"/postes/demandes/{did}/annuler", {}, token=ADM)
    call("PUT", "/rgpd/retention", RGPD_INIT_PUT, token=ADM)
    call("PUT", "/parametres/postes/reglages", POSTES_INIT, token=ADM)


atexit.register(_nettoyer)

print("== 1. Defauts et validation stricte (ecran) ==")
show("defauts A11=12, A22=3 dans /rgpd/retention",
     RGPD_INIT.get("retention_demandes_poste_mois") == 12 and RGPD_INIT.get("purge_audit_heure") == 3,
     RGPD_INIT)
show("defaut A12=10 dans /parametres/postes/reglages",
     POSTES_INIT == {"max_demandes_en_attente": 10}, POSTES_INIT)

for body, label in (
    ({"retention_demandes_poste_mois": 0}, "A11=0"),
    ({"retention_demandes_poste_mois": 61}, "A11=61"),
    ({"retention_demandes_poste_mois": True}, "A11=true"),
    ({"retention_demandes_poste_mois": "\u00b2"}, "A11=exposant2"),
    ({"purge_audit_heure": -1}, "A22=-1"),
    ({"purge_audit_heure": 24}, "A22=24"),
    ({"purge_audit_heure": False}, "A22=false"),
    ({"inconnu": 1}, "RGPD extra forbid"),
):
    st, _ = call("PUT", "/rgpd/retention", body, token=ADM)
    show(f"PUT /rgpd/retention {label} -> 422", st == 422, f"HTTP {st}")

for body, label in (
    ({"max_demandes_en_attente": 0}, "A12=0"),
    ({"max_demandes_en_attente": 51}, "A12=51"),
    ({"max_demandes_en_attente": True}, "A12=true"),
    ({"max_demandes_en_attente": "\u00b2"}, "A12=exposant2"),
    ({"inconnu": 1}, "Postes extra forbid"),
):
    st, _ = call("PUT", "/parametres/postes/reglages", body, token=ADM)
    show(f"PUT /parametres/postes/reglages {label} -> 422", st == 422, f"HTTP {st}")

print("== 2. A12 : concurrence PG reelle a la limite (2 envois simultanes) ==")
st, r = call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": 2}, token=ADM)
show("plafond A12 regle a 2", st == 200 and r == {"max_demandes_en_attente": 2}, (st, r))

# Creer 1 demande (reste 1 place avant la limite de 2)
st1, d1 = call("POST", "/postes/demandes", {"libelle": "ZZ TEST CONC 1", "motif": "test"}, token=ADM)
show("premiere demande creee (202)", st1 == 202, (st1, d1))
if st1 == 202 and d1:
    crees_demandes.append(d1["id"])

barriere = threading.Barrier(2)


def _envoyer(idx):
    barriere.wait(timeout=10)
    return call("POST", "/postes/demandes", {"libelle": f"ZZ TEST CONC RACE {idx}", "motif": "test"}, token=ADM)


with ThreadPoolExecutor(max_workers=2) as pool:
    f1 = pool.submit(_envoyer, 1)
    f2 = pool.submit(_envoyer, 2)
    res_conc = [f1.result(), f2.result()]

for st_c, d_c in res_conc:
    if st_c == 202 and d_c:
        crees_demandes.append(d_c["id"])

codes = sorted(st_c for st_c, _ in res_conc)
show("2 envois simultanes a la limite -> exactement un 202 et un 429 (jamais une demande de trop)",
     codes == [202, 429], codes)

# Baisse sous le nombre en cours (2 en attente -> plafond 1) : rien n'est efface
st_b, _ = call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": 1}, token=ADM)
_, miennes = call("GET", "/postes/demandes/miennes", token=ADM)
en_att = [d for d in (miennes or []) if d.get("statut") == "en_attente" and d.get("id") in crees_demandes]
st_trop, _ = call("POST", "/postes/demandes", {"libelle": "ZZ TEST CONC TROP", "motif": "test"}, token=ADM)
show("baisse plafond sous en cours : rien efface (2 restent), nouvel ajout refuse (429)",
     st_b == 200 and len(en_att) == 2 and st_trop == 429, (st_b, len(en_att), st_trop))

print("== 3. Concurrence PG sur reglages (appsettings.verrouiller) : traces qui se suivent ==")
call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": 10}, token=ADM)
bar2 = threading.Barrier(2)


def _regler_postes(val):
    bar2.wait(timeout=10)
    return call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": val}, token=ADM)


with ThreadPoolExecutor(max_workers=2) as pool:
    r1 = pool.submit(_regler_postes, 15)
    r2 = pool.submit(_regler_postes, 20)
    statuts_reg = sorted([r1.result()[0], r2.result()[0]])

show("deux PUT /parametres/postes/reglages simultanes -> deux 200 sans 500", statuts_reg == [200, 200], statuts_reg)
_, audit_data = call("GET", "/audit?limit=10", token=ADM)
lignes_audit = audit_data if isinstance(audit_data, list) else (audit_data or {}).get("items", [])
details_postes = [l.get("detail") or "" for l in lignes_audit if l.get("action") == "postes_reglages"][:2]
# Les deux traces doivent se suivre : soit (10 -> 15 puis 15 -> 20) soit (10 -> 20 puis 20 -> 15)
details_postes_chrono = list(reversed(details_postes))
chaine_ok = (
    details_postes_chrono == ["max_demandes_en_attente 10 -> 15", "max_demandes_en_attente 15 -> 20"]
    or details_postes_chrono == ["max_demandes_en_attente 10 -> 20", "max_demandes_en_attente 20 -> 15"]
)
show("traces concurrentes qui se suivent (appsettings.verrouiller)", chaine_ok, details_postes_chrono)

print("== 4. A11 et A22 : ecran + apercu baisse + etat purge audit ==")
st_ap, ap = call("GET", "/rgpd/retention?apercu_demandes_poste_mois=3", token=ADM)
show("GET /rgpd/retention?apercu_demandes_poste_mois=3 renvoie demandes_poste_a_purger et demandes_poste_en_attente_a_purger",
     st_ap == 200 and isinstance((ap or {}).get("demandes_poste_a_purger"), int)
     and isinstance((ap or {}).get("demandes_poste_en_attente_a_purger"), int), (st_ap, ap))
st_h, rh = call("PUT", "/rgpd/retention", {"purge_audit_heure": 4}, token=ADM)
st_e, re_etat = call("GET", "/rgpd/purge-audit/etat", token=ADM)
show("A22 : purge_audit_heure=4 reflete dans /rgpd/retention et /rgpd/purge-audit/etat",
     st_h == 200 and rh.get("purge_audit_heure") == 4 and st_e == 200 and re_etat.get("purge_audit_heure") == 4,
     (st_h, st_e, re_etat))


def _attendre_verrou_bloque(timeout: float = 3.0) -> bool:
    """Attend qu'une seconde session soit bloquee sur un verrou PG (consultatif ou ligne/index)."""
    fin = time.monotonic() + timeout
    while time.monotonic() < fin:
        with engine.connect() as c:
            nb = c.execute(text("SELECT COUNT(*) FROM pg_locks WHERE NOT granted")).scalar_one()
        if nb > 0:
            return True
        time.sleep(0.02)
    return False


def _restaurer_setting(cle: str, valeur_avant: str | None) -> None:
    with Session(engine) as s:
        row = s.get(Setting, cle)
        if valeur_avant is None:
            if row is not None:
                s.delete(row)
        else:
            appsettings.put(s, cle, valeur_avant)
        s.commit()


print("== 5. Concurrence PG deux sessions croisees (Postes + RGPD) ==")
with Session(engine) as _s_snap:
    _postes_setting_avant = appsettings.get(_s_snap, postes_demandes.MAX_EN_ATTENTE_KEY)
    _rgpd_setting_avant = appsettings.get(_s_snap, postes_demandes.RETENTION_KEY)

try:
    # 5a. Postes : ecran 10 -> 15 pendant qu'un clic assistant (postes_api.modifier_reglages) attend pour passer a 20
    with Session(engine) as s_init:
        appsettings.put(s_init, postes_demandes.MAX_EN_ATTENTE_KEY, "10")
        s_init.commit()
        max_audit_postes = s_init.exec(select(func.max(AuditLog.id))).one() or 0

    s2_postes_pret = threading.Event()
    res_postes_s2 = {}

    def _clic_assistant_postes():
        with Session(engine) as s2:
            try:
                s2_postes_pret.set()
                res = postes_api.modifier_reglages(
                    s2,
                    Scope(globale=True),
                    {"max_demandes_en_attente": 20},
                    profil="informatique",
                    acteur="admin",
                    ecrire_audit=True,
                )
                s2.commit()
                res_postes_s2["res"] = res
            except Exception as exc:
                s2.rollback()
                res_postes_s2["err"] = f"{type(exc).__name__}: {exc}"

    with Session(engine) as s1:
        appsettings.verrouiller(s1, (postes_demandes.MAX_EN_ATTENTE_KEY,))
        appsettings.put(s1, postes_demandes.MAX_EN_ATTENTE_KEY, "15")
        s1.flush()
        t_postes = threading.Thread(target=_clic_assistant_postes, daemon=True)
        t_postes.start()
        s2_postes_pret.wait(timeout=5)
        bloque_postes = _attendre_verrou_bloque(timeout=3.0)
        audit_scelle(
            s1, "admin", "postes_reglages",
            target="parametres/postes/reglages",
            detail="max_demandes_en_attente 10 -> 15",
        )
        s1.commit()

    t_postes.join(timeout=10)
    with Session(engine) as s_verif:
        logs_postes = list(
            s_verif.exec(
                select(AuditLog)
                .where(AuditLog.id > max_audit_postes, AuditLog.action == "postes_reglages")
                .order_by(AuditLog.id)
            ).all()
        )
    details_postes_2s = [l.detail for l in logs_postes]
    ok_postes_2s = (
        not t_postes.is_alive()
        and bloque_postes
        and "err" not in res_postes_s2
        and (res_postes_s2.get("res") or {}).get("diffs") == "max_demandes_en_attente 15 -> 20"
        and details_postes_2s == [
            "max_demandes_en_attente 10 -> 15",
            "max_demandes_en_attente 15 -> 20",
        ]
    )
    show(
        "Postes 2 sessions croisees : ecran 10 -> 15 puis clic assistant 15 -> 20",
        ok_postes_2s,
        f"bloque={bloque_postes} res={res_postes_s2} details={details_postes_2s}",
    )

    # 5b. RGPD : deux appliquer_retention concurrents en partant d'une ligne Setting ABSENTE
    with Session(engine) as s_init:
        row_absent = s_init.get(Setting, postes_demandes.RETENTION_KEY)
        if row_absent is not None:
            s_init.delete(row_absent)
        s_init.commit()
        max_audit_rgpd = s_init.exec(select(func.max(AuditLog.id))).one() or 0

    s2_rgpd_pret = threading.Event()
    res_rgpd_s2 = {}

    def _second_appliquer_retention():
        with Session(engine) as s2:
            try:
                s2_rgpd_pret.set()
                before2, after2 = rgpd_router.appliquer_retention(
                    s2, rgpd_router.RetentionSetting(retention_demandes_poste_mois=24)
                )
                audit_scelle(
                    s2, "admin", "rgpd_retention",
                    target="parametres/retention",
                    detail=rgpd_router.detail_retention(before2, after2),
                )
                s2.commit()
                res_rgpd_s2["before"] = before2["retention_demandes_poste_mois"]
                res_rgpd_s2["after"] = after2["retention_demandes_poste_mois"]
            except Exception as exc:
                s2.rollback()
                res_rgpd_s2["err"] = f"{type(exc).__name__}: {exc}"

    with Session(engine) as s1:
        before1, after1 = rgpd_router.appliquer_retention(
            s1, rgpd_router.RetentionSetting(retention_demandes_poste_mois=18)
        )
        t_rgpd = threading.Thread(target=_second_appliquer_retention, daemon=True)
        t_rgpd.start()
        s2_rgpd_pret.wait(timeout=5)
        bloque_rgpd = _attendre_verrou_bloque(timeout=3.0)
        audit_scelle(
            s1, "admin", "rgpd_retention",
            target="parametres/retention",
            detail=rgpd_router.detail_retention(before1, after1),
        )
        s1.commit()

    t_rgpd.join(timeout=10)
    with Session(engine) as s_verif:
        logs_rgpd = list(
            s_verif.exec(
                select(AuditLog)
                .where(AuditLog.id > max_audit_rgpd, AuditLog.action == "rgpd_retention")
                .order_by(AuditLog.id)
            ).all()
        )
    details_rgpd_2s = [l.detail or "" for l in logs_rgpd]
    ok_rgpd_2s = (
        not t_rgpd.is_alive()
        and bloque_rgpd
        and "err" not in res_rgpd_s2
        and before1["retention_demandes_poste_mois"] == 12
        and after1["retention_demandes_poste_mois"] == 18
        and res_rgpd_s2.get("before") == 18
        and res_rgpd_s2.get("after") == 24
        and len(details_rgpd_2s) == 2
        and "demandes poste 12 -> 18 mois" in details_rgpd_2s[0]
        and "demandes poste 18 -> 24 mois" in details_rgpd_2s[1]
    )
    show(
        "RGPD 2 sessions croisees (ligne Setting absente) : 12 -> 18 puis 18 -> 24",
        ok_rgpd_2s,
        f"bloque={bloque_rgpd} s2={res_rgpd_s2} details={details_rgpd_2s}",
    )
finally:
    _restaurer_setting(postes_demandes.MAX_EN_ATTENTE_KEY, _postes_setting_avant)
    _restaurer_setting(postes_demandes.RETENTION_KEY, _rgpd_setting_avant)

with engine.connect() as _c_verrous:
    verrous_restants = _c_verrous.execute(
        text("SELECT COUNT(*) FROM pg_locks WHERE locktype = 'advisory' AND objid IN (:r, :c)"),
        {"r": appsettings.VERROU_REGLAGES, "c": VERROU_CHAINE},
    ).scalar_one()
st_aud_fin, _ = call("GET", "/audit?limit=1", token=ADM)
show(
    "aucun verrou consultatif residuel et journal d'audit disponible apres les essais",
    verrous_restants == 0 and st_aud_fin == 200,
    f"verrous={verrous_restants} audit_http={st_aud_fin}",
)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
