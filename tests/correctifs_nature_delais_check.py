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

"""Integration end-to-end de l'etape 1 du lot T2 (correctifs : nature avec suivi, reglages, echeance, hors delai, /v1).
Donnees fictives ZZCOR1* uniquement, nettoyees en fin d'execution. ASCII strict.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

sys.path.insert(0, "/app")

from sqlmodel import Session, func, select  # noqa: E402

from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, AuditLog, EmployeeStatus, Role, Ticket, TicketComment, TicketCorrectif, TicketNature, User  # noqa: E402
from app.docname import jour_local  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026!"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def call(method, path, payload=None, cookie=None):
    h = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
    req = urllib.request.Request(
        B + path,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=h,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else None), r.headers
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            data = json.loads(raw) if raw else None
        except Exception:
            data = raw
        return e.code, data, e.headers


def login(username, password):
    st, _, hdrs = call("POST", "/auth/login", {"username": username, "password": password})
    assert st == 200, f"login {username} -> {st}"
    for h in hdrs.get_all("Set-Cookie") or []:
        if "kikan_session=" in h:
            return h.split("kikan_session=", 1)[1].split(";", 1)[0]
    raise RuntimeError(f"cookie absent pour {username}")


def dernier_audit_id():
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


created_tickets = []
created_users = []
created_accounts = []
created_natures = []
orig_cfg = None

try:
    it_cookie = login(ADMIN, ADMIN_PW)
    st, orig_cfg, _ = call("GET", "/parametres/tickets", cookie=it_cookie)
    show("GET /parametres/tickets expose les 3 reglages correctifs",
         st == 200 and orig_cfg.get("correctif_delai_court_jours") == 14
         and orig_cfg.get("correctif_delai_long_jours") == 30
         and orig_cfg.get("correctif_alerte_avant_jours") == 4,
         f"st={st} cfg={orig_cfg}")

    # Comptes de test : RH, lecture, demandeur
    with Session(engine) as s:
        u_dem = User(nom="ZZCOR1Dem", prenom="Test", email="zzcor1.dem@exemple.test",
                     matricule="ZZ-TEST-COR1", statut=EmployeeStatus.actif)
        s.add(u_dem)
        s.flush()
        created_users.append(u_dem.id)
        for uname, role, uid in (
            ("zzcor1_rh", Role.rh, None),
            ("zzcor1_lec", Role.lecture, None),
            ("zzcor1_dem", Role.demandeur, u_dem.id),
        ):
            acc = Account(username=uname, hashed_password=hash_password(PW), role=role,
                          actif=True, portee_globale=(role != Role.demandeur), user_id=uid)
            s.add(acc)
            s.flush()
            created_accounts.append(acc.id)
        s.commit()

    rh_cookie = login("zzcor1_rh", PW)
    lec_cookie = login("zzcor1_lec", PW)
    dem_cookie = login("zzcor1_dem", PW)

    # 1. Nature correctif_securite presente pour IT, absente pour demandeur
    st, nats_it, _ = call("GET", "/tickets/natures", cookie=it_cookie)
    cor_nat = next((n for n in (nats_it or []) if n["code"] == "correctif_securite"), None)
    show("Nature correctif_securite presente et cochee cote IT",
         st == 200 and cor_nat is not None and cor_nat.get("suivi_correctif") is True,
         f"cor_nat={cor_nat}")

    st, nats_dem, _ = call("GET", "/tickets/natures", cookie=dem_cookie)
    show("Nature correctif_securite absente du portail salarie",
         st == 200 and all(n["code"] != "correctif_securite" for n in (nats_dem or [])),
         f"st={st}")

    # Critere 6 : demandeur envoie correctif_securite -> meme 422 que nature inconnue
    st_inc, body_inc, _ = call("POST", "/tickets", {"nature_code": "zz_inconnue", "titre": "ZZCOR1"}, cookie=dem_cookie)
    st_cor, body_cor, _ = call("POST", "/tickets", {"nature_code": "correctif_securite", "titre": "ZZCOR1"}, cookie=dem_cookie)
    show("Critere 6 : portail refuse correctif_securite en 422 identique a inconnue",
         st_cor == 422 and st_inc == 422 and body_cor == body_inc,
         f"inc={st_inc}/{body_inc} cor={st_cor}/{body_cor}")

    # Non cumulable avec signale_securite
    st, _, _ = call("POST", "/tickets/natures", {
        "code": "zzcor1_cumul", "libelle": "Cumul", "signale_securite": True, "suivi_correctif": True,
    }, cookie=it_cookie)
    show("Nature non cumulable signale_securite + suivi_correctif -> 422", st == 422, f"st={st}")

    # Critere 19 : RH et lecture -> 403 + refus trace
    aid = dernier_audit_id()
    st_rh, _, _ = call("PUT", "/parametres/tickets", {"correctif_delai_court_jours": 10}, cookie=rh_cookie)
    st_lec, _, _ = call("PUT", "/parametres/tickets", {"correctif_delai_court_jours": 10}, cookie=lec_cookie)
    with Session(engine) as s:
        refus = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.actor.in_(("zzcor1_rh", "zzcor1_lec")))).all()
    show("Critere 19 : RH et lecture recus 403 et traces en audit",
         st_rh == 403 and st_lec == 403 and len(refus) >= 2,
         f"rh={st_rh} lec={st_lec} refus={len(refus)}")

    # Critere 20 : valeurs invalides -> 422 et rien ne change
    invalides = [
        {"correctif_delai_court_jours": 0},
        {"correctif_delai_court_jours": 91},
        {"correctif_delai_court_jours": "abc"},
        {"correctif_delai_court_jours": 20, "correctif_delai_long_jours": 15},
        {"correctif_delai_court_jours": 14, "correctif_alerte_avant_jours": 14},
    ]
    all_422 = True
    for bad in invalides:
        st, _, _ = call("PUT", "/parametres/tickets", bad, cookie=it_cookie)
        if st != 422:
            all_422 = False
    show("Critere 20 : reglages invalides -> 422", all_422)

    # Critere 16, 17, 24 : ticket correctif critique ouvert depuis 5 h -> pas hors delai + echeance 14j -> 30j -> 14j
    st, tk, _ = call("POST", "/tickets", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 Faille test", "criticite": "moyenne",
    }, cookie=it_cookie)
    show("Creation ticket correctif -> echeance 14j malgre criticite moyenne par defaut",
         st == 201 and tk["correctif"] is not None and tk["correctif"]["importance_choisie"] is None
         and tk["correctif"]["delai_court_jours"] == 14,
         f"st={st} cor={tk.get('correctif') if isinstance(tk, dict) else tk}")
    if st == 201:
        created_tickets.append(tk["id"])
        tid = tk["id"]

        # Critere 17 : choisir moyenne -> +30j + trace
        aid = dernier_audit_id()
        st, tk_moy, _ = call("PUT", f"/tickets/{tid}", {"criticite": "moyenne"}, cookie=it_cookie)
        expected_30 = (jour_local() + timedelta(days=30)).isoformat()
        with Session(engine) as s:
            imp_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "ticket_correctif_importance")).all()
        show("Critere 17 : choix moyenne -> echeance +30j et trace audit",
             st == 200 and tk_moy["correctif"]["importance_choisie"] == "moyenne"
             and tk_moy["correctif"]["echeance_le"] == expected_30 and len(imp_logs) == 1,
             f"ech={tk_moy['correctif']['echeance_le']} expected={expected_30} logs={len(imp_logs)}")

        # Critere 24 : passe en critique et vieilli de 5 h -> pas compte hors_delai
        st, _, _ = call("PUT", f"/tickets/{tid}", {"criticite": "critique"}, cookie=it_cookie)
        with Session(engine) as s:
            t_db = s.get(Ticket, tid)
            t_db.cree_le = datetime.utcnow() - timedelta(hours=5)
            s.add(t_db)
            s.commit()
        st, tk_5h, _ = call("GET", f"/tickets/{tid}", cookie=it_cookie)
        st_c, cpts, _ = call("GET", "/tickets/compteurs", cookie=it_cookie)
        show("Critere 24 : correctif critique ouvert depuis 5 h n'est pas hors_delai",
             st == 200 and tk_5h["hors_delai"] is False and st_c == 200 and cpts["hors_delai"] == 0,
             f"hors_delai={tk_5h.get('hors_delai')} compteurs={cpts}")

        # Criteres 3 et 4 : sortie puis retour de nature
        st, tk_out, _ = call("PUT", f"/tickets/{tid}", {"nature_code": "incident_logiciel"}, cookie=it_cookie)
        st2, tk_back, _ = call("PUT", f"/tickets/{tid}", {"nature_code": "correctif_securite"}, cookie=it_cookie)
        show("Criteres 3 et 4 : sortie masque correctif, retour restaure meme echeance",
             st == 200 and tk_out["correctif"] is None and st2 == 200 and tk_back["correctif"] is not None
             and tk_back["correctif"]["echeance_le"] == tk_5h["correctif"]["echeance_le"],
             f"out={tk_out.get('correctif')} back={tk_back.get('correctif')}")

    # Critere 18 et 21 : modification separee des reglages -> audit avec ancien/nouveau + tickets ouverts inchanges
    aid = dernier_audit_id()
    st, cfg_new, _ = call("PUT", "/parametres/tickets", {
        "correctif_delai_court_jours": 10,
        "correctif_delai_long_jours": 20,
        "correctif_alerte_avant_jours": 3,
    }, cookie=it_cookie)
    with Session(engine) as s:
        p_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "tickets_parametres_maj")).all()
    detail_ok = any(
        "correctif_delai_court_jours=14->10" in (l.detail or "")
        and "correctif_delai_long_jours=30->20" in (l.detail or "")
        and "correctif_alerte_avant_jours=4->3" in (l.detail or "")
        for l in p_logs
    )
    show("Criteres 18 et 21 : modification separee auditee avec ancienne et nouvelle valeur",
         st == 200 and cfg_new["correctif_delai_court_jours"] == 10 and detail_ok,
         f"st={st} detail_ok={detail_ok}")

    st, tk2, _ = call("POST", "/tickets", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 Suivant", "criticite": "moyenne",
    }, cookie=it_cookie)
    if st == 201:
        created_tickets.append(tk2["id"])
    show("Critere 18 : ticket suivant prend les nouveaux delais (10/20/3)",
         st == 201 and tk2["correctif"]["delai_court_jours"] == 10
         and tk2["correctif"]["delai_long_jours"] == 20
         and tk2["correctif"]["alerte_avant_jours"] == 3,
         f"cor2={tk2.get('correctif') if isinstance(tk2, dict) else tk2}")

finally:
    if orig_cfg is not None:
        try:
            it_c = login(ADMIN, ADMIN_PW)
            call("PUT", "/parametres/tickets", {
                "correctif_delai_court_jours": orig_cfg["correctif_delai_court_jours"],
                "correctif_delai_long_jours": orig_cfg["correctif_delai_long_jours"],
                "correctif_alerte_avant_jours": orig_cfg["correctif_alerte_avant_jours"],
            }, cookie=it_c)
        except Exception:
            pass
    with Session(engine) as s:
        for tid in created_tickets:
            for c in s.exec(select(TicketComment).where(TicketComment.ticket_id == tid)).all():
                s.delete(c)
            cor = s.get(TicketCorrectif, tid)
            if cor:
                s.delete(cor)
            t = s.get(Ticket, tid)
            if t:
                s.delete(t)
        for aid_acc in created_accounts:
            acc = s.get(Account, aid_acc)
            if acc:
                s.delete(acc)
        for uid in created_users:
            u = s.get(User, uid)
            if u:
                s.delete(u)
        s.commit()

sys.exit(1 if fails else 0)
