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

"""Lot 3 des durees (revues d'acces et rappels, A13-A20) : effet reel sur PostgreSQL,
validation stricte, plafond preavis, champ absent inchange, non-retroactivite A15,
repli sur valeur illisible, non-rafale/non-doublon, concurrence, droits et audit scelle 503.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/durees_revues_rappels_check.py

Donnees fictives ZZ-TEST-* nettoyees en fin de passage. Code de sortie 1 si un test echoue.
"""
import contextlib
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/app")
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, delete, select  # noqa: E402

from app import (  # noqa: E402
    appsettings, arrivees, audit_chaine, auth as auth_svc, mailer, rapport_alerte, reminders,
    revue_acces, revue_periode, revues_rgpd_actions, revues_rgpd_actions_regles,
)
from app.audit_attente import PASSAGE_DIRECT_SEC  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.confirmation_regles import empreinte_etat  # noqa: E402
from app.routers import revue_periode as periode_ui  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import (  # noqa: E402
    Account, ApiDelegation, ApiToken, ApiTokenScope, Application, Asset, AssetStatus, Assignment, AssignmentAsset, AuditLog, Besoin,
    EmployeeStatus, ReminderSent, RevueAcces, RevueLigne, Role, Setting, Ticket,
    TicketNature, TicketSecurityDetail, User, UserApplication,
)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
X = secrets.token_hex(3)
PW = "Zz-" + secrets.token_urlsafe(14) + "-Aa1"
TAG = f"ZZ-TEST-D3-{X}"
CLES_REGLAGES = (
    "revue_acces_periode_mois",
    "revue_acces_preavis_jours",
    "revue_acces_retrait_delai_jours",
    "revue_acces_delai_date_limite_jours",
    "revue_acces_allongement_signale_jours",
    "revue_acces_rapport_alerte_heures",
    "revue_acces_allongement",
    "rappel_relance_renouv_jours",
    "rappel_relance_jours",
    "rappel_securite_dpo_heures",
    "rappel_renouv",
    "rappel_renouv_jours",
    "rappel_depart",
    "rappel_depart_jours",
    "rappel_besoins",
    "rappel_besoins_jours",
    "rappel_revue",
    "mail_liste",
)
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:260] if detail != "" else ""), flush=True)


def j(method, path, body=None, token=None, extra_headers=None, cookie=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if cookie:
        headers["Cookie"] = "kikan_session=" + cookie
        headers["X-Kikan-Request"] = "1"
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        B + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode("utf-8", "replace")


def login(username, password):
    s, r = j("POST", "/auth/login", {"username": username, "password": password})
    assert s == 200, f"login {username} -> {s} {r}"
    return r["access_token"]


@contextlib.contextmanager
def journal_bloque():
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


def sauvegarder_reglages():
    with Session(engine) as s:
        return {k: appsettings.get(s, k) for k in CLES_REGLAGES}


def restaurer_reglages(avant):
    with Session(engine) as s:
        for k, v in avant.items():
            row = s.get(Setting, k)
            if v is None:
                if row is not None:
                    s.delete(row)
            else:
                appsettings.put(s, k, v)
        s.commit()


def main():
    tok_admin = login(ADMIN, ADMIN_PW)
    avant = sauvegarder_reglages()
    created_ids = {
        "accounts": [],
        "users": [],
        "apps": [],
        "assets": [],
        "assignments": [],
        "besoins": [],
        "revues": [],
        "tickets": [],
        "tokens": [],
        "dest": f"zz-test-d3-{X}@exemple.test",
    }
    try:
        # 1. Retrocompatibilite : supprimer les nouvelles cles -> defauts exacts (A13-A20)
        nouvelles_cles = (
            "revue_acces_preavis_jours",
            "revue_acces_retrait_delai_jours",
            "revue_acces_delai_date_limite_jours",
            "revue_acces_allongement_signale_jours",
            "revue_acces_rapport_alerte_heures",
            "rappel_relance_renouv_jours",
            "rappel_relance_jours",
            "rappel_securite_dpo_heures",
        )
        with Session(engine) as s:
            for k in nouvelles_cles:
                row = s.get(Setting, k)
                if row is not None:
                    s.delete(row)
            s.commit()
        st, reg = j("GET", "/parametres/revue-acces", token=tok_admin)
        show("retrocompat revue-acces defauts A13/A14/A15/A19/A20",
             st == 200 and reg.get("preavis_jours") == 7 and reg.get("preavis_applique_jours") == 7
             and reg.get("retrait_delai_jours") == 7 and reg.get("delai_date_limite_jours") == 30
             and reg.get("allongement_signale_jours") == 30 and reg.get("rapport_alerte_heures") == 24
             and reg["situation"].get("preavis_jours") == 7,
             f"{st}")
        st, mc = j("GET", "/mail/config", token=tok_admin)
        show("retrocompat mail/config defauts A16/A17/A18",
             st == 200 and mc["config"].get("relance_renouv_jours") == 30
             and mc["config"].get("relance_jours") == 7
             and mc["config"].get("securite_dpo_heures") == 12,
             f"{st}")
        base_mail = dict(mc["config"])

        # 2. Validation stricte -> 422 et rien ecrit en base (dont A19 min 30, A20 1..24, A18 1..12)
        invalides_revue = [
            {"preavis_jours": 0}, {"preavis_jours": 91}, {"preavis_jours": ""}, {"preavis_jours": "\u00b2"},
            {"preavis_jours": True}, {"preavis_jours": False}, {"preavis_jours": 7.5}, {"preavis_jours": "7"},
            {"preavis_jours": 10**30}, {"preavis_jours": None},
            {"retrait_delai_jours": 0}, {"retrait_delai_jours": 31},
            {"delai_date_limite_jours": 6}, {"delai_date_limite_jours": 91},
            {"allongement_signale_jours": 29}, {"allongement_signale_jours": 181},
            {"rapport_alerte_heures": 0}, {"rapport_alerte_heures": 25}, {"rapport_alerte_heures": True},
        ]
        ok_vr, det_vr = True, ""
        for payload in invalides_revue:
            st, r = j("PUT", "/parametres/revue-acces", payload, tok_admin)
            if st != 422:
                ok_vr, det_vr = False, f"{payload} -> {st} {r}"
                break
        show("validation stricte revue-acces -> 422", ok_vr, det_vr)

        invalides_mail = [
            {"relance_renouv_jours": 0}, {"relance_renouv_jours": 181}, {"relance_renouv_jours": ""},
            {"relance_renouv_jours": "\u00b2"}, {"relance_renouv_jours": True}, {"relance_renouv_jours": 15.5},
            {"relance_renouv_jours": "15"}, {"relance_renouv_jours": 10**30}, {"relance_renouv_jours": None},
            {"relance_jours": 0}, {"relance_jours": 31}, {"relance_jours": False}, {"relance_jours": None},
            {"securite_dpo_heures": 0}, {"securite_dpo_heures": 13}, {"securite_dpo_heures": True},
            {"securite_dpo_heures": None},
        ]
        ok_vm, det_vm = True, ""
        for extra in invalides_mail:
            st, r = j("PUT", "/mail/config", {**base_mail, **extra}, tok_admin)
            if st != 422:
                ok_vm, det_vm = False, f"{extra} -> {st} {r}"
                break
        show("validation stricte mail/config -> 422", ok_vm, det_vm)

        # 3. Point 3 : PAS de 422 sur relance_renouv > renouv_jours
        # GIVEN renouv_jours = 15 et relance jamais reglee WHEN j'enregistre un autre reglage THEN 200
        with Session(engine) as s:
            row = s.get(Setting, "rappel_relance_renouv_jours")
            if row is not None:
                s.delete(row)
            appsettings.put(s, "rappel_renouv", "1")
            appsettings.put(s, "rappel_renouv_jours", "15")
            s.commit()
        payload_sans_relance = {k: v for k, v in base_mail.items()
                                if k not in ("relance_renouv_jours", "relance_jours", "securite_dpo_heures")}
        st_no422, r_no422 = j("PUT", "/mail/config", {**payload_sans_relance, "renouv": True, "renouv_jours": 15, "heure": 8},
                              tok_admin)
        show("GIVEN renouv_jours=15 et relance jamais reglee WHEN maj autre reglage THEN 200",
             st_no422 == 200 and r_no422["config"]["renouv_jours"] == 15 and r_no422["config"]["relance_renouv_jours"] == 30,
             f"{st_no422}")

        # 4. Point 4 : seul 422 preavis >= delai_date_limite ; plafond min(preavis, periode_mois * 14)
        st1, r1 = j("PUT", "/parametres/revue-acces", {"preavis_jours": 30, "delai_date_limite_jours": 30}, tok_admin)
        show("incompatibilite preavis >= delai_date_limite -> 422", st1 == 422, f"{st1} {r1}")

        # GIVEN preavis 90 WHEN la periode passe a 1 mois THEN 200 et preavis applique 14
        with Session(engine) as s:
            appsettings.put(s, revue_periode.CLE_REGLAGE, "12")
            appsettings.put(s, revue_periode.CLE_PREAVIS, "90")
            s.commit()
        st_plaf, reg_plaf = j("PUT", "/parametres/revue-acces", {"periode_mois": 1, "periode_actuelle": 12}, tok_admin)
        show("GIVEN preavis=90 WHEN periode->1 mois THEN 200 et preavis_applique=14",
             st_plaf == 200 and reg_plaf["preavis_jours"] == 90 and reg_plaf["preavis_applique_jours"] == 14
             and reg_plaf["situation"]["preavis_jours"] == 14,
             f"{st_plaf} regle={reg_plaf.get('preavis_jours')} app={reg_plaf.get('preavis_applique_jours')}")
        # Remettre periode a 12 et preavis a 7
        j("PUT", "/parametres/revue-acces", {"periode_mois": 12, "periode_actuelle": 1, "preavis_jours": 7}, tok_admin)

        # 5. Point 5 : periode inchangee + changement du seul preavis -> enregistre, trace, et 409 si delais_actuels stale
        with Session(engine) as s:
            row = s.get(Setting, revue_periode.CLE_ALLONGEMENT)
            if row is not None:
                s.delete(row)
                s.commit()
            max_audit = s.exec(select(func.max(AuditLog.id))).one() or 0
        st_d, reg2 = j("PUT", "/parametres/revue-acces", {
            "preavis_jours": 14,
            "retrait_delai_jours": 3,
            "delai_date_limite_jours": 45,
            "allongement_signale_jours": 60,
            "rapport_alerte_heures": 2,
            "delais_actuels": {
                "preavis_jours": 7, "retrait_delai_jours": 7,
                "delai_date_limite_jours": 30, "allongement_signale_jours": 30, "rapport_alerte_heures": 24,
            },
        }, tok_admin)
        with Session(engine) as s:
            allong = appsettings.get(s, revue_periode.CLE_ALLONGEMENT)
            logs = list(s.exec(select(AuditLog).where(AuditLog.id > max_audit)).all())
        actions = [l.action for l in logs]
        st_409, _ = j("PUT", "/parametres/revue-acces", {
            "preavis_jours": 20,
            "delais_actuels": {"preavis_jours": 7},
        }, tok_admin)
        show("maj delais sans allongement, trace scellee et 409 si delais_actuels stale",
             st_d == 200 and reg2["preavis_jours"] == 14 and reg2["rapport_alerte_heures"] == 2
             and allong is None and "revue_periode_modifiee" not in actions and "revue_delais_modifies" in actions
             and st_409 == 409,
             f"st={st_d} st_409={st_409} actions={actions}")

        # 6. Point 6 : champ absent = valeur inchangee sur PUT /parametres/revue-acces et PUT /mail/config
        st_abs_r, reg_abs = j("PUT", "/parametres/revue-acces", {"retrait_delai_jours": 4}, tok_admin)
        show("champ absent = inchange sur PUT /parametres/revue-acces",
             st_abs_r == 200 and reg_abs["retrait_delai_jours"] == 4 and reg_abs["preavis_jours"] == 14
             and reg_abs["delai_date_limite_jours"] == 45 and reg_abs["allongement_signale_jours"] == 60
             and reg_abs["rapport_alerte_heures"] == 2)
        j("PUT", "/mail/config", {**base_mail, "relance_renouv_jours": 10, "relance_jours": 3, "securite_dpo_heures": 4}, tok_admin)
        st_abs_m, mc_abs = j("PUT", "/mail/config", {**payload_sans_relance, "heure": 9}, tok_admin)
        show("champ absent = inchange sur PUT /mail/config",
             st_abs_m == 200 and mc_abs["config"]["relance_renouv_jours"] == 10
             and mc_abs["config"]["relance_jours"] == 3 and mc_abs["config"]["securite_dpo_heures"] == 4)

        # 6b. Point 6 sur /v1 (champ absent = inchange + coherence preavis_jours)
        st_tok, tok_data = j("POST", "/integrations/tokens", {
            "nom": f"{TAG}-TOK",
            "usage": "assistant",
            "portee_globale": True,
            "roles_delegants": ["informatique"],
            "jours": 1,
            "droits": ["revues_periode_lecture", "revues_action", "emails_lecture", "emails_action"],
        }, tok_admin)
        assert st_tok == 201, f"token create -> {st_tok} {tok_data}"
        tok_v1 = tok_data["jeton"]
        created_ids["tokens"].append(tok_data["id"])
        st_del, del_data = j("POST", "/delegations", {"token_id": tok_data["id"]}, cookie=tok_admin)
        assert st_del == 201, f"delegation -> {st_del} {del_data}"
        hdr_del = {"X-Kikan-Delegation": del_data["delegation"]}
        st_v1r, v1r = j("GET", "/v1/parametres/revue-acces", token=tok_v1, extra_headers=hdr_del)
        st_v1m, v1m = j("GET", "/v1/emails/config", token=tok_v1, extra_headers=hdr_del)
        show("GET /v1/parametres/revue-acces et /v1/emails/config exposent A13-A20",
             st_v1r == 200 and v1r["preavis_jours"] == 14 and v1r["rapport_alerte_heures"] == 2
             and v1r["preavis_applique_jours"] == v1r["situation"]["preavis_jours"] == 14
             and st_v1m == 200 and v1m["config"]["securite_dpo_heures"] == 4)
        st_sim_r, sim_r = j("PUT", "/v1/parametres/revue-acces?dry_run=true", {"retrait_delai_jours": 5},
                            token=tok_v1, extra_headers=hdr_del)
        st_sim_m, sim_m = j("PUT", "/v1/emails/config?dry_run=true", {"heure": 10},
                            token=tok_v1, extra_headers=hdr_del)
        show("champ absent = inchange sur PUT /v1/parametres/revue-acces et PUT /v1/emails/config",
             st_sim_r == 200 and sim_r["apercu"]["preavis_jours"] == 14 and sim_r["apercu"]["rapport_alerte_heures"] == 2
             and st_sim_m == 200 and sim_m["apercu"]["relance_renouv_jours"] == 10
             and sim_m["apercu"]["securite_dpo_heures"] == 4)

        # 6c. Base deja incoherente (preavis=35 >= delai_date_limite=30) : ecran et /v1 (simulation + validation)
        def valider_carte(conf_id):
            st_c, carte = j("GET", f"/confirmations/{conf_id}", cookie=tok_admin)
            if st_c != 200:
                return st_c, carte
            return j("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=tok_admin)

        def preparer_base_incoherente():
            with Session(engine) as s:
                appsettings.put(s, revue_periode.CLE_REGLAGE, "12")
                appsettings.put(s, revue_periode.CLE_PREAVIS, "35")
                appsettings.put(s, revue_periode.CLE_DELAI_DATE_LIMITE, "30")
                appsettings.put(s, revue_periode.CLE_RAPPORT_ALERTE, "24")
                s.commit()

        # /v1 : rapport_alerte_heures=8 puis periode_mois=6 acceptes et valides, 35 et 30 inchanges
        preparer_base_incoherente()
        with Session(engine) as s:
            max_inc = s.exec(select(func.max(AuditLog.id))).one() or 0
        st_s1, sim1 = j("PUT", "/v1/parametres/revue-acces?dry_run=true", {"rapport_alerte_heures": 8},
                        token=tok_v1, extra_headers=hdr_del)
        st_v1, _ = valider_carte(sim1["confirmation"]["id"]) if st_s1 == 200 else (st_s1, sim1)
        st_s2, sim2 = j("PUT", "/v1/parametres/revue-acces?dry_run=true", {"periode_mois": 6},
                        token=tok_v1, extra_headers=hdr_del)
        st_v2, _ = valider_carte(sim2["confirmation"]["id"]) if st_s2 == 200 else (st_s2, sim2)
        with Session(engine) as s:
            logs_inc = [l.action for l in s.exec(select(AuditLog).where(AuditLog.id > max_inc)).all()]
            v_rap = appsettings.get(s, revue_periode.CLE_RAPPORT_ALERTE)
            v_per = appsettings.get(s, revue_periode.CLE_REGLAGE)
            v_pre = appsettings.get(s, revue_periode.CLE_PREAVIS)
            v_lim = appsettings.get(s, revue_periode.CLE_DELAI_DATE_LIMITE)
        show("base incoherente (35/30) /v1 : rapport_alerte=8 et periode=6 -> 200, ecrits, traces, 35/30 inchanges",
             st_s1 == 200 and st_v1 == 200 and st_s2 == 200 and st_v2 == 200
             and v_rap == "8" and v_per == "6" and v_pre == "35" and v_lim == "30"
             and revue_periode.ACTION_AUDIT_DELAIS in logs_inc and revue_periode.ACTION_AUDIT in logs_inc,
             f"s1={st_s1}/{st_v1} s2={st_s2}/{st_v2} vals={(v_rap, v_per, v_pre, v_lim)}")

        # /v1 meme base (35/30) : preavis -> 40 refuse 422 des la simulation ; preavis -> 20 accepte
        st_40, _ = j("PUT", "/v1/parametres/revue-acces?dry_run=true", {"preavis_jours": 40},
                     token=tok_v1, extra_headers=hdr_del)
        st_20_s, sim_20 = j("PUT", "/v1/parametres/revue-acces?dry_run=true", {"preavis_jours": 20},
                            token=tok_v1, extra_headers=hdr_del)
        st_20_v, _ = valider_carte(sim_20["confirmation"]["id"]) if st_20_s == 200 else (st_20_s, sim_20)
        with Session(engine) as s:
            v_pre_20 = appsettings.get(s, revue_periode.CLE_PREAVIS)
        show("base incoherente (35/30) /v1 : preavis=40 -> 422 simulation, preavis=20 -> 200",
             st_40 == 422 and st_20_s == 200 and st_20_v == 200 and v_pre_20 == "20",
             f"40={st_40} 20={st_20_s}/{st_20_v} pre={v_pre_20}")

        # Ecran PUT /parametres/revue-acces : memes cas sur base 35/30
        preparer_base_incoherente()
        with Session(engine) as s:
            max_inc_ui = s.exec(select(func.max(AuditLog.id))).one() or 0
        st_u1, u1 = j("PUT", "/parametres/revue-acces", {
            "preavis_jours": 35, "delai_date_limite_jours": 30, "rapport_alerte_heures": 8,
        }, tok_admin)
        st_u2, u2 = j("PUT", "/parametres/revue-acces", {
            "periode_mois": 6, "periode_actuelle": 12, "preavis_jours": 35, "delai_date_limite_jours": 30,
        }, tok_admin)
        st_u40, _ = j("PUT", "/parametres/revue-acces", {"preavis_jours": 40}, tok_admin)
        st_u20, u20 = j("PUT", "/parametres/revue-acces", {"preavis_jours": 20}, tok_admin)
        with Session(engine) as s:
            logs_ui = [l.action for l in s.exec(select(AuditLog).where(AuditLog.id > max_inc_ui)).all()]
        show("base incoherente (35/30) ecran : rapport=8 & periode=6 -> 200 (35/30 inchanges), preavis=40 -> 422, 20 -> 200",
             st_u1 == 200 and u1["rapport_alerte_heures"] == 8 and u1["preavis_jours"] == 35 and u1["delai_date_limite_jours"] == 30
             and st_u2 == 200 and u2["situation"]["periode_mois"] == 6 and u2["preavis_jours"] == 35 and u2["delai_date_limite_jours"] == 30
             and st_u40 == 422 and st_u20 == 200 and u20["preavis_jours"] == 20
             and revue_periode.ACTION_AUDIT_DELAIS in logs_ui and revue_periode.ACTION_AUDIT in logs_ui,
             f"u1={st_u1} u2={st_u2} u40={st_u40} u20={st_u20}")

        # Retablir valeurs attendues par la section 7 (periode 12, preavis 14, delai_date_limite 45, allongement 60, rapport 2)
        with Session(engine) as s:
            appsettings.put(s, revue_periode.CLE_REGLAGE, "12")
            appsettings.put(s, revue_periode.CLE_PREAVIS, "14")
            appsettings.put(s, revue_periode.CLE_DELAI_DATE_LIMITE, "45")
            appsettings.put(s, revue_periode.CLE_ALLONGEMENT_SIGNALE, "60")
            appsettings.put(s, revue_periode.CLE_RAPPORT_ALERTE, "2")
            s.commit()

        # 7. Effet reel sur PostgreSQL pour A13, A14, A15 (+ non-retroactivite), A16, A17, A18, A19, A20
        today = jour_local()
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        j("PUT", "/parametres/revue-acces", {"retrait_delai_jours": 3}, tok_admin)
        with Session(engine) as s:
            u = User(nom=TAG, prenom="Alice", matricule=f"{TAG}-M1", email=f"zz-u-{X}@exemple.test",
                     statut=EmployeeStatus.en_depart, date_sortie=today + timedelta(days=5))
            s.add(u)
            s.flush()
            created_ids["users"].append(u.id)

            app_obj = Application(nom=f"{TAG}-APP", actif=True)
            s.add(app_obj)
            s.flush()
            created_ids["apps"].append(app_obj.id)
            s.add(UserApplication(user_id=u.id, application_id=app_obj.id, acces=True))

            asset = Asset(identifiant_interne=f"{TAG}-PC1", type="PC portable", statut=AssetStatus.affecte,
                          echeance_renouvellement=today + timedelta(days=10))
            s.add(asset)
            s.flush()
            created_ids["assets"].append(asset.id)
            asgn = Assignment(user_id=u.id, date_remise=now_utc - timedelta(days=30))
            s.add(asgn)
            s.flush()
            created_ids["assignments"].append(asgn.id)
            s.add(AssignmentAsset(assignment_id=asgn.id, asset_id=asset.id))

            besoin = Besoin(user_id=u.id, type="PC portable", quantite=1, statut="demande",
                            date_souhaitee=today + timedelta(days=5))
            s.add(besoin)
            s.flush()
            created_ids["besoins"].append(besoin.id)

            rev_close = RevueAcces(titre=f"{TAG}-REV-CLOSE", statut="cloturee",
                                   cree_par=ADMIN, cloture_par=ADMIN,
                                   cloture_le=now_utc - timedelta(days=4),
                                   perimetre={"entites": [999999], "applications": [app_obj.id]})
            s.add(rev_close)
            s.flush()
            created_ids["revues"].append(rev_close.id)
            s.add(RevueLigne(revue_id=rev_close.id, user_id=u.id, matricule=u.matricule,
                             application=app_obj.nom, decision="a_retirer", retrait="a_faire"))

            echeance_ouverte = today + timedelta(days=12)
            rev_open = RevueAcces(titre=f"{TAG}-REV-OPEN", statut="en_cours",
                                  cree_par=ADMIN, echeance=echeance_ouverte,
                                  perimetre={"entites": [], "applications": [app_obj.id]})
            s.add(rev_open)
            s.flush()
            created_ids["revues"].append(rev_open.id)
            s.add(RevueLigne(revue_id=rev_open.id, user_id=u.id, matricule=u.matricule,
                             application=app_obj.nom, decision="a_traiter"))

            appsettings.put(s, revue_periode.CLE_ALLONGEMENT,
                            revue_periode.valeur_allongement(now_utc - timedelta(days=40), "autre-admin", 3, 6))
            s.commit()

            # A15 non-retroactivite : changer delai_date_limite_jours ne deplace pas rev_open.echeance
            j("PUT", "/parametres/revue-acces", {"delai_date_limite_jours": 60}, tok_admin)
            s.expire_all()
            rev_relue = s.get(RevueAcces, rev_open.id)
            show("A15 non-retroactivite sur revue deja ouverte",
                 rev_relue.echeance == echeance_ouverte
                 and revue_periode.date_limite_proposee(None, today, revue_acces.delai_date_limite_jours(s)) == today + timedelta(days=60))

            sit = revue_acces.situation_periodique(s, today)
            rap = revue_acces.etat_rappels(s, today)
            show("A13 preavis_jours=14 effet reel echeance_proche", sit["preavis_jours"] == 14 and rap["echeance_proche"] is True)
            show("A14 retrait_delai_jours=3 effet reel retraits_en_attente", rap["retraits_en_attente"] >= 1)

            cfg_tmp = mailer.load_config(s)
            cfg_tmp.revue = True
            has_60 = any(it["cle"].startswith(reminders.ALLONGEMENT_CLE) for it in reminders.collect(s, cfg_tmp, today)["revue"])
            appsettings.put(s, "revue_acces_allongement_signale_jours", "30")
            s.commit()
            has_30 = any(it["cle"].startswith(reminders.ALLONGEMENT_CLE) for it in reminders.collect(s, cfg_tmp, today)["revue"])
            show("A19 allongement_signale_jours effet reel (60 oui, 30 non sur J-40)", has_60 and not has_30)

            # A20 rapport_alerte_heures effet reel sur PG (2 h vs 24 h sur une alerte de J-3h)
            audit_chaine.ecrire_entree(
                s, "systeme", rapport_alerte.ACTION_ALERTE,
                target=rapport_alerte.cible(rev_close.id),
                detail="1 destinataire(s)",
                ts=now_utc - timedelta(hours=3),
            )
            s.commit()
            res_24 = rapport_alerte._reserver_alerte(s, rev_close.id, 1, now_utc, delai=timedelta(hours=24))
            res_2 = rapport_alerte._reserver_alerte(s, rev_close.id, 1, now_utc,
                                                    delai=timedelta(hours=revue_acces.rapport_alerte_heures(s)))
            show("A20 rapport_alerte_heures=2 effet reel sur PG (24h non, 2h oui)", (not res_24) and res_2)

            # A16, A17, A18 effet reel sur PG
            j("PUT", "/mail/config", {
                **base_mail, "liste": created_ids["dest"],
                "renouv": True, "renouv_jours": 30, "relance_renouv_jours": 10,
                "depart": True, "depart_jours": 14, "besoins": True, "besoins_jours": 14,
                "revue": True, "relance_jours": 3, "securite_dpo_heures": 4,
            }, tok_admin)
            nature = s.exec(select(TicketNature.code)).first()
            tkt = Ticket(reference=f"ZZ-D3-{X}", titre=f"{TAG} incident", nature_code=nature, statut="ouvert")
            s.add(tkt)
            s.flush()
            created_ids["tickets"].append(tkt.id)
            s.add(TicketSecurityDetail(ticket_id=tkt.id, signale_par=ADMIN, violation_donnees_potentielle=True,
                                       date_decouverte_violation=now_utc - timedelta(hours=20)))
            dest = created_ids["dest"]
            s.add(ReminderSent(kind="renouv", cle=f"asset:{asset.id}", destinataire=dest, envoye_le=now_utc - timedelta(days=12)))
            s.add(ReminderSent(kind="depart", cle=f"user:{u.id}", destinataire=dest, envoye_le=now_utc - timedelta(days=4)))
            s.add(ReminderSent(kind="besoins", cle=f"besoin:{besoin.id}", destinataire=dest, envoye_le=now_utc - timedelta(days=4)))
            s.add(ReminderSent(kind="revue", cle="revue:echeance", destinataire=dest, envoye_le=now_utc - timedelta(days=4)))
            s.add(ReminderSent(kind="securite_dpo", cle=f"ticket_dpo:{tkt.id}", destinataire=dest, envoye_le=now_utc - timedelta(hours=5)))
            s.commit()

            digs = {d.email: d for d in reminders.digests(s, mailer.load_config(s), now_utc)}
            cles_dest = set(digs[dest].items) if dest in digs else set()
            show("A16 relance_renouv_jours=10 effet reel J+12", ("renouv", f"asset:{asset.id}") in cles_dest)
            show("A17 relance_jours=3 effet reel depart/besoins/revue J+4",
                 ("depart", f"user:{u.id}") in cles_dest and ("besoins", f"besoin:{besoin.id}") in cles_dest
                 and ("revue", "revue:echeance") in cles_dest)
            show("A18 securite_dpo_heures=4 effet reel J+5h relance", ("securite_dpo", f"ticket_dpo:{tkt.id}") in cles_dest)
            appsettings.put(s, "rappel_securite_dpo_heures", "12")
            s.commit()
            digs_12 = {d.email: d for d in reminders.digests(s, mailer.load_config(s), now_utc)}
            cles_12 = set(digs_12[dest].items) if dest in digs_12 else set()
            show("A18 securite_dpo_heures=12 bloque J+5h", ("securite_dpo", f"ticket_dpo:{tkt.id}") not in cles_12)

            # Non-rafale / non-doublon
            s.exec(delete(ReminderSent).where(ReminderSent.destinataire == dest))
            s.add(ReminderSent(kind="depart", cle=f"user:{u.id}", destinataire=dest, envoye_le=now_utc - timedelta(days=2)))
            s.commit()
            for val in (14, 3):
                appsettings.put(s, "rappel_relance_jours", str(val))
                s.commit()
                digs2 = {d.email: d for d in reminders.digests(s, mailer.load_config(s), now_utc)}
                items2 = set(digs2[dest].items) if dest in digs2 else set()
                show(f"non-rafale changement cadence a {val} j (envoye J-2)", ("depart", f"user:{u.id}") not in items2)

        # 8. Concurrence PG : 2 enregistrements simultanes -> traces d'audit sequentielles (A->B puis B->C)
        j("PUT", "/parametres/revue-acces", {"retrait_delai_jours": 5}, tok_admin)
        with Session(engine) as s:
            max_conc = s.exec(select(func.max(AuditLog.id))).one() or 0
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(j, "PUT", "/parametres/revue-acces", {"retrait_delai_jours": 10}, tok_admin)
            f2 = pool.submit(j, "PUT", "/parametres/revue-acces", {"retrait_delai_jours": 15}, tok_admin)
            r1_c, r2_c = f1.result(), f2.result()
        with Session(engine) as s:
            conc_logs = list(s.exec(
                select(AuditLog).where(AuditLog.id > max_conc, AuditLog.action == revue_periode.ACTION_AUDIT_DELAIS)
                .order_by(AuditLog.id)
            ).all())
        details_c = [l.detail for l in conc_logs]
        seq_ok = (
            r1_c[0] == 200 and r2_c[0] == 200 and len(details_c) == 2
            and (
                (details_c == ["retrait_delai_jours : 5 j -> 10 j", "retrait_delai_jours : 10 j -> 15 j"])
                or (details_c == ["retrait_delai_jours : 5 j -> 15 j", "retrait_delai_jours : 15 j -> 10 j"])
            )
        )
        show("concurrence PG 2 ecritures simultanees -> traces sequentielles A->B puis B->C", seq_ok, f"{details_c}")

        # 8b. Concurrence PG dans _executer_periode : delai modifie entre comparaison et verrou -> 409, rien d'ecrase
        with Session(engine) as s:
            appsettings.put(s, revue_periode.CLE_RAPPORT_ALERTE, "10")
            s.commit()
            acc_admin = s.exec(select(Account).where(Account.username == ADMIN)).one()
            sit_conc, cont_conc = revues_rgpd_actions._situation_periode(
                s, revues_rgpd_actions_regles.REVUE_PERIODE, {"rapport_alerte_heures": 4}
            )
            etat_conc = empreinte_etat(sit_conc)
        vrai_verrouiller = periode_ui.appsettings.verrouiller
        deja_mute = {"ok": False}

        def verrouiller_apres_concurrent(sess, cles):
            if not deja_mute["ok"]:
                deja_mute["ok"] = True
                with Session(engine) as s_conc:
                    appsettings.put(s_conc, revue_periode.CLE_RAPPORT_ALERTE, "16")
                    s_conc.commit()
            return vrai_verrouiller(sess, cles)

        statut_conc_exec = 200
        try:
            periode_ui.appsettings.verrouiller = verrouiller_apres_concurrent
            with Session(engine) as s:
                try:
                    revues_rgpd_actions._executer_periode(
                        s, revues_rgpd_actions_regles.REVUE_PERIODE, cont_conc, acc_admin, "api:test", etat_conc
                    )
                    s.commit()
                except arrivees.Refus as exc:
                    s.rollback()
                    statut_conc_exec = exc.code
        finally:
            periode_ui.appsettings.verrouiller = vrai_verrouiller
        with Session(engine) as s:
            val_finale = appsettings.get(s, revue_periode.CLE_RAPPORT_ALERTE)
        show("concurrence PG _executer_periode entre comparaison et verrou -> 409 et rien d'ecrase",
             statut_conc_exec == 409 and val_finale == "16",
             f"statut={statut_conc_exec} val={val_finale}")

        # 8c. Essai 1 (TDD VERROU_REGLAGES) : toutes les cles revue absentes, preavis=25 vs delai=20 en parallele (10 tours)
        # Ecran PUT /parametres/revue-acces
        toutes_cles_revue = [revue_periode.CLE_REGLAGE, *revue_periode.CLES_DELAIS.values()]
        ecran_incoherent = 0
        ecran_statuts = []
        for _ in range(10):
            with Session(engine) as s:
                s.exec(delete(Setting).where(Setting.key.in_(toutes_cles_revue)))
                s.commit()
            bar1 = threading.Barrier(2)

            def _put_revue(payload):
                bar1.wait(timeout=5)
                return j("PUT", "/parametres/revue-acces", payload, tok_admin)[0]

            with ThreadPoolExecutor(max_workers=2) as pool:
                f_pre = pool.submit(_put_revue, {"preavis_jours": 25})
                f_del = pool.submit(_put_revue, {"delai_date_limite_jours": 20})
                pair = sorted([f_pre.result(), f_del.result()])
            ecran_statuts.append(pair)
            with Session(engine) as s:
                vp = revue_acces.preavis_jours(s)
                vd = revue_acces.delai_date_limite_jours(s)
            if vp >= vd:
                ecran_incoherent += 1
        show("8c-1 cles absentes ecran : preavis=25 vs delai=20 (10 tours) -> [200, 422], jamais 25 >= 20",
             ecran_incoherent == 0 and all(p == [200, 422] for p in ecran_statuts),
             f"incoherents={ecran_incoherent} statuts={ecran_statuts}")

        # Clic /v1 croise avec ecran sur cles absentes (10 tours)
        v1_incoherent = 0
        v1_statuts = []
        for _ in range(10):
            with Session(engine) as s:
                s.exec(delete(Setting).where(Setting.key.in_(toutes_cles_revue)))
                s.commit()
            st_sim_c, sim_c = j("PUT", "/v1/parametres/revue-acces?dry_run=true", {"preavis_jours": 25},
                                token=tok_v1, extra_headers=hdr_del)
            cid_c = sim_c["confirmation"]["id"] if st_sim_c == 200 else None
            bar_v1 = threading.Barrier(2)

            def _clic_v1():
                bar_v1.wait(timeout=5)
                return valider_carte(cid_c)[0]

            def _ecran_delai():
                bar_v1.wait(timeout=5)
                return j("PUT", "/parametres/revue-acces", {"delai_date_limite_jours": 20}, tok_admin)[0]

            with ThreadPoolExecutor(max_workers=2) as pool:
                fv1 = pool.submit(_clic_v1)
                fec = pool.submit(_ecran_delai)
                pair_v1 = (fv1.result(), fec.result())
            v1_statuts.append(pair_v1)
            with Session(engine) as s:
                vp = revue_acces.preavis_jours(s)
                vd = revue_acces.delai_date_limite_jours(s)
            if vp >= vd:
                v1_incoherent += 1
        show("8c-2 cles absentes clic /v1 vs ecran : preavis=25 vs delai=20 (10 tours) -> un 200 et un 409/422, jamais 25 >= 20",
             v1_incoherent == 0 and all(p in ((200, 422), (409, 200)) for p in v1_statuts),
             f"incoherents={v1_incoherent} statuts={v1_statuts}")

        # 8d. Essai 2 : cles absentes, meme champ ecrit deux fois en parallele -> 200/200, traces qui se suivent, jamais 500
        with Session(engine) as s:
            s.exec(delete(Setting).where(Setting.key.in_(toutes_cles_revue)))
            s.commit()
            max_abs = s.exec(select(func.max(AuditLog.id))).one() or 0
        bar2 = threading.Barrier(2)

        def _put_retrait(val):
            bar2.wait(timeout=5)
            return j("PUT", "/parametres/revue-acces", {"retrait_delai_jours": val}, tok_admin)[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(_put_retrait, 10)
            fb = pool.submit(_put_retrait, 15)
            ra_abs, rb_abs = fa.result(), fb.result()
        with Session(engine) as s:
            abs_logs = [l.detail for l in s.exec(
                select(AuditLog).where(AuditLog.id > max_abs, AuditLog.action == revue_periode.ACTION_AUDIT_DELAIS)
                .order_by(AuditLog.id)
            ).all()]
        abs_seq_ok = (
            ra_abs == 200 and rb_abs == 200 and len(abs_logs) == 2
            and (
                abs_logs == ["retrait_delai_jours : 7 j -> 10 j", "retrait_delai_jours : 10 j -> 15 j"]
                or abs_logs == ["retrait_delai_jours : 7 j -> 15 j", "retrait_delai_jours : 15 j -> 10 j"]
            )
        )
        show("8d-1 cles absentes meme champ en parallele -> 200/200 et traces qui se suivent (jamais 500)",
             abs_seq_ok, f"statuts={(ra_abs, rb_abs)} logs={abs_logs}")

        # 8d-2. INSERT exterieur concurrent sans ce verrou -> toujours 409 (jamais 500)
        with Session(engine) as s:
            s.exec(delete(Setting).where(Setting.key.in_(toutes_cles_revue)))
            s.commit()
        vrai_put_ins = periode_ui.appsettings.put
        insere_ext = {"ok": False}

        def put_avec_insert_exterieur(sess, key, value):
            vrai_put_ins(sess, key, value)
            if not insere_ext["ok"] and key == revue_periode.CLE_RETRAIT_DELAI:
                insere_ext["ok"] = True
                with Session(engine) as s_ext:
                    s_ext.add(Setting(key=revue_periode.CLE_RETRAIT_DELAI, value="11"))
                    s_ext.commit()

        statut_ins_ext = 200
        try:
            periode_ui.appsettings.put = put_avec_insert_exterieur
            with Session(engine) as s:
                acc_admin2 = s.exec(select(Account).where(Account.username == ADMIN)).one()
                try:
                    periode_ui.set_reglage(periode_ui.PeriodeIn(retrait_delai_jours=12), session=s, account=acc_admin2)
                except periode_ui.HTTPException as exc:
                    statut_ins_ext = exc.status_code
        finally:
            periode_ui.appsettings.put = vrai_put_ins
        show("8d-2 INSERT exterieur sans verrou sur cle absente -> 409 propre (jamais 500)",
             statut_ins_ext == 409, f"statut={statut_ins_ext}")

        # 8e. Essai 3 : interblocage croise (clic /v1, ecran revue, ecran e-mails, ecriture journal) -> 0 erreur 40P01
        erreurs_40p01 = []
        for tour in range(5):
            st_s3, sim_3 = j("PUT", "/v1/parametres/revue-acces?dry_run=true", {"rapport_alerte_heures": 6 + (tour % 3)},
                             token=tok_v1, extra_headers=hdr_del)
            cid_3 = sim_3["confirmation"]["id"] if st_s3 == 200 else None
            bar4 = threading.Barrier(4)

            def _t_v1():
                bar4.wait(timeout=5)
                return ("v1", valider_carte(cid_3))

            def _t_revue():
                bar4.wait(timeout=5)
                return ("revue", j("PUT", "/parametres/revue-acces", {"retrait_delai_jours": 4 + (tour % 5)}, tok_admin))

            def _t_mail():
                bar4.wait(timeout=5)
                return ("mail", j("PUT", "/mail/config", {**base_mail, "relance_jours": 5 + (tour % 4)}, tok_admin))

            def _t_audit():
                bar4.wait(timeout=5)
                try:
                    with Session(engine) as s_a:
                        audit_chaine.ecrire_entree(s_a, ADMIN, "zz_test_croise_verrou", target=f"tour/{tour}", detail="ok")
                        s_a.commit()
                    return ("audit", (200, "ok"))
                except Exception as exc:
                    return ("audit", (500, str(exc)))

            with ThreadPoolExecutor(max_workers=4) as pool:
                res4 = [f.result() for f in (pool.submit(_t_v1), pool.submit(_t_revue), pool.submit(_t_mail), pool.submit(_t_audit))]
            for nom_t, (code_t, body_t) in res4:
                if code_t >= 500 or "40P01" in str(body_t):
                    erreurs_40p01.append((tour, nom_t, code_t, body_t))
        show("8e croisement clic /v1 + ecran revue + ecran e-mails + audit (5 tours) -> 0 erreur 40P01 / 500",
             len(erreurs_40p01) == 0, f"erreurs={erreurs_40p01}")

        # 9. Repli sur DB corrompue sans 500
        with Session(engine) as s:
            for k in nouvelles_cles:
                appsettings.put(s, k, "corrompu-999")
            s.commit()
        st_r, reg_c = j("GET", "/parametres/revue-acces", token=tok_admin)
        st_m, mc_c = j("GET", "/mail/config", token=tok_admin)
        show("repli sur DB corrompue sans 500 (A13-A20)",
             st_r == 200 and reg_c["preavis_jours"] == 7 and reg_c["retrait_delai_jours"] == 7
             and reg_c["delai_date_limite_jours"] == 30 and reg_c["allongement_signale_jours"] == 30
             and reg_c["rapport_alerte_heures"] == 24
             and st_m == 200 and mc_c["config"]["relance_renouv_jours"] == 30
             and mc_c["config"]["relance_jours"] == 7 and mc_c["config"]["securite_dpo_heures"] == 12)

        # 10. Droits RH refuses
        rh_user = f"zz-rh-d3-{X}"
        with Session(engine) as s:
            acc = Account(username=rh_user, hashed_password=auth_svc.hash_password(PW), role=Role.rh, actif=True)
            s.add(acc)
            s.commit()
            s.refresh(acc)
            created_ids["accounts"].append(acc.id)
        tok_rh = login(rh_user, PW)
        show("droits RH refuses (404 revue-acces, 403 mail/config)",
             j("GET", "/parametres/revue-acces", token=tok_rh)[0] == 404
             and j("PUT", "/parametres/revue-acces", {"preavis_jours": 10}, tok_rh)[0] == 404
             and j("GET", "/mail/config", token=tok_rh)[0] == 403
             and j("PUT", "/mail/config", {**base_mail, "relance_jours": 10}, tok_rh)[0] == 403)

        # 11. Journal bloque -> 503 et rien ecrit en base
        with Session(engine) as s:
            appsettings.put(s, "revue_acces_preavis_jours", "7")
            appsettings.put(s, "rappel_relance_jours", "7")
            s.commit()
        with journal_bloque():
            s_503_r, _ = j("PUT", "/parametres/revue-acces", {"preavis_jours": 15}, tok_admin)
            s_503_m, _ = j("PUT", "/mail/config", {**base_mail, "relance_jours": 12}, tok_admin)
        with Session(engine) as s:
            v_r = appsettings.get(s, "revue_acces_preavis_jours")
            v_m = appsettings.get(s, "rappel_relance_jours")
        show("journal bloque -> 503 et rien ecrit en base",
             s_503_r == 503 and s_503_m == 503 and v_r == "7" and v_m == "7")
        # Apres un refus, l'API passe un temps par la file : sans cette attente, la suite suivante lirait le journal trop tot.
        time.sleep(PASSAGE_DIRECT_SEC + 0.5)

        # 12. Integrite de la chaine d'audit en fin de suite
        with Session(engine) as s:
            verif_chaine = audit_chaine.verifier_chaine(s)
        show("chaine d'audit valide en fin de suite", verif_chaine.get("statut") == "ok", f"{verif_chaine}")
    finally:
        restaurer_reglages(avant)
        with Session(engine) as s:
            s.exec(delete(ReminderSent).where(ReminderSent.destinataire == created_ids["dest"]))
            if created_ids["tokens"]:
                s.exec(delete(ApiDelegation).where(ApiDelegation.token_id.in_(created_ids["tokens"])))
                s.exec(delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(created_ids["tokens"])))
                s.exec(delete(ApiToken).where(ApiToken.id.in_(created_ids["tokens"])))
            if created_ids["tickets"]:
                s.exec(delete(TicketSecurityDetail).where(TicketSecurityDetail.ticket_id.in_(created_ids["tickets"])))
                s.exec(delete(Ticket).where(Ticket.id.in_(created_ids["tickets"])))
            if created_ids["revues"]:
                s.exec(delete(RevueLigne).where(RevueLigne.revue_id.in_(created_ids["revues"])))
                s.exec(delete(RevueAcces).where(RevueAcces.id.in_(created_ids["revues"])))
            if created_ids["besoins"]:
                s.exec(delete(Besoin).where(Besoin.id.in_(created_ids["besoins"])))
            if created_ids["assignments"]:
                s.exec(delete(AssignmentAsset).where(AssignmentAsset.assignment_id.in_(created_ids["assignments"])))
                s.exec(delete(Assignment).where(Assignment.id.in_(created_ids["assignments"])))
            if created_ids["assets"]:
                s.exec(delete(Asset).where(Asset.id.in_(created_ids["assets"])))
            if created_ids["users"]:
                s.exec(delete(UserApplication).where(UserApplication.user_id.in_(created_ids["users"])))
                s.exec(delete(User).where(User.id.in_(created_ids["users"])))
            if created_ids["apps"]:
                s.exec(delete(Application).where(Application.id.in_(created_ids["apps"])))
            if created_ids["accounts"]:
                s.exec(delete(Account).where(Account.id.in_(created_ids["accounts"])))
            s.commit()

    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
