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

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlmodel import Session, func, select  # noqa: E402

from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, ApiDelegation, ApiToken, AuditLog, Confirmation, EmployeeStatus, ExternalLink, Role, Ticket, TicketComment, TicketCorrectif, TicketNature, User  # noqa: E402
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


def call(method, path, payload=None, cookie=None, token=None, delegation=None):
    h = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
    if token:
        h["Authorization"] = "Bearer " + token
    if delegation:
        h["X-Kikan-Delegation"] = delegation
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
created_tokens = []
created_ext_ids = []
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

    # Non cumulable avec signale_securite -> 422 avec code metier explicite
    st, body_cumul, _ = call("POST", "/tickets/natures", {
        "code": "zzcor1_cumul", "libelle": "Cumul", "signale_securite": True, "suivi_correctif": True,
    }, cookie=it_cookie)
    show("Nature non cumulable signale_securite + suivi_correctif -> 422 avec code metier",
         st == 422 and isinstance(body_cumul, dict) and body_cumul.get("code") == "ticket_nature_cumul_interdit",
         f"st={st} body={body_cumul}")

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

    # Restaurer les reglages 14/30/4 pour la suite des tests
    call("PUT", "/parametres/tickets", {
        "correctif_delai_court_jours": 14,
        "correctif_delai_long_jours": 30,
        "correctif_alerte_avant_jours": 4,
    }, cookie=it_cookie)

    # Point 8 : booleen JSON true refuse en 422 sur /parametres/tickets
    st_bool, _, _ = call("PUT", "/parametres/tickets", {"correctif_delai_court_jours": True}, cookie=it_cookie)
    show("Point 8 : booleen true refuse en 422 sur PUT /parametres/tickets", st_bool == 422, f"st={st_bool}")

    # Point 1 : ticket de salarie requalifie en suivi_correctif masque comme "autre" (liste, fiche, filtre)
    st, tk_dem, _ = call("POST", "/tickets", {
        "nature_code": "panne_materiel", "titre": "ZZCOR1 Demande salarie",
    }, cookie=dem_cookie)
    if st == 201:
        created_tickets.append(tk_dem["id"])
        call("PUT", f"/tickets/{tk_dem['id']}", {"nature_code": "correctif_securite"}, cookie=it_cookie)
        st_f, fiche_dem, _ = call("GET", f"/tickets/{tk_dem['id']}", cookie=dem_cookie)
        st_l, liste_dem, _ = call("GET", "/tickets", cookie=dem_cookie)
        st_ign, liste_ign, _ = call("GET", "/tickets?nature=correctif_securite", cookie=dem_cookie)
        st_inc_f, liste_inc_f, _ = call("GET", "/tickets?nature=zz_inconnue", cookie=dem_cookie)
        st_aut, liste_aut, _ = call("GET", "/tickets?nature=autre", cookie=dem_cookie)
        item_l = next((x for x in (liste_dem or {}).get("items", []) if x["id"] == tk_dem["id"]), None)
        show("Point 1 : fiche et liste portail masquent suivi_correctif en autre",
             st_f == 200 and fiche_dem.get("nature_code") == "autre" and fiche_dem.get("nature_libelle") == "Autre"
             and st_l == 200 and item_l is not None and item_l.get("nature_code") == "autre",
             f"fiche={fiche_dem.get('nature_code')}/{fiche_dem.get('nature_libelle')} liste={item_l}")
        show("Regle 1 : filtre ?nature=correctif_securite renvoie 0 resultat comme code inconnu et ?nature=autre inclut le ticket",
             st_ign == 200 and (liste_ign or {}).get("total") == 0 and (liste_ign or {}).get("items") == []
             and st_inc_f == 200 and (liste_inc_f or {}).get("total") == 0
             and st_aut == 200 and any(x["id"] == tk_dem["id"] for x in (liste_aut or {}).get("items", [])),
             f"ign={st_ign}/{liste_ign} aut={st_aut}")

        # Point 5 : nature correctif_securite decochee (suivi_correctif=False) reste cachee au salarie
        try:
            call("PUT", f"/tickets/natures/{cor_nat['id']}", {"suivi_correctif": False}, cookie=it_cookie)
            st_nd, nats_dec, _ = call("GET", "/tickets/natures", cookie=dem_cookie)
            st_cd, _, _ = call("POST", "/tickets", {"nature_code": "correctif_securite", "titre": "ZZCOR1"}, cookie=dem_cookie)
            st_fd, fiche_dec, _ = call("GET", f"/tickets/{tk_dem['id']}", cookie=dem_cookie)
            st_ld, liste_dec, _ = call("GET", "/tickets?nature=correctif_securite", cookie=dem_cookie)
            show("Point 5 : correctif_securite decochee reste cachee au salarie (natures, creation 422, fiche autre, filtre 0)",
                 st_nd == 200 and all(n["code"] != "correctif_securite" for n in (nats_dec or []))
                 and st_cd == 422
                 and st_fd == 200 and fiche_dec.get("nature_code") == "autre"
                 and st_ld == 200 and (liste_dec or {}).get("total") == 0,
                 f"nd={st_nd} cd={st_cd} fd={fiche_dec.get('nature_code')} ld={liste_dec}")
        finally:
            call("PUT", f"/tickets/natures/{cor_nat['id']}", {"suivi_correctif": True}, cookie=it_cookie)

    # Point 4 : ticket ferme dans les temps se fige a la resolution (pas de depassement apres cloture)
    st, tk_clos, _ = call("POST", "/tickets", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 Ferme a temps", "criticite": "critique",
    }, cookie=it_cookie)
    if st == 201:
        created_tickets.append(tk_clos["id"])
        # Midi UTC pour que +10j tombe le meme jour local de part et d'autre d'un changement d'heure
        ancien_cree = datetime.utcnow().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=60)
        ancien_ech = jour_local(ancien_cree) + timedelta(days=14)
        ancien_resolu = ancien_cree + timedelta(days=10)
        ancien_ferme = ancien_cree + timedelta(days=12)
        with Session(engine) as s:
            t_db = s.get(Ticket, tk_clos["id"])
            t_db.cree_le = ancien_cree
            t_db.statut = "ferme"
            t_db.resolu_le = ancien_resolu
            t_db.ferme_le = ancien_ferme
            c_db = s.get(TicketCorrectif, tk_clos["id"])
            c_db.echeance_le = ancien_ech
            s.add(t_db)
            s.add(c_db)
            s.commit()
        st_cl, fiche_clos, _ = call("GET", f"/tickets/{tk_clos['id']}", cookie=it_cookie)
        show("Point 4 : ticket ferme dans les temps fige a la resolution (depasse=False, jours_restants=4)",
             st_cl == 200 and fiche_clos["correctif"]["depasse"] is False and fiche_clos["correctif"]["jours_restants"] == 4,
             f"cor={fiche_clos.get('correctif') if isinstance(fiche_clos, dict) else fiche_clos}")

    # Point 6 : effacement de l'importance via API
    st, tk_eff, _ = call("POST", "/tickets", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 Effacement",
    }, cookie=it_cookie)
    if st == 201:
        created_tickets.append(tk_eff["id"])
        call("PUT", f"/tickets/{tk_eff['id']}", {"criticite": "moyenne"}, cookie=it_cookie)
        aid = dernier_audit_id()
        st_e, tk_e, _ = call("PUT", f"/tickets/{tk_eff['id']}", {"importance_choisie_effacer": True}, cookie=it_cookie)
        expected_14 = (jour_local() + timedelta(days=14)).isoformat()
        with Session(engine) as s:
            eff_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "ticket_correctif_importance")).all()
        show("Point 6 : effacement importance remet None, delai court et trace audit",
             st_e == 200 and tk_e["correctif"]["importance_choisie"] is None
             and tk_e["correctif"]["echeance_le"] == expected_14 and len(eff_logs) == 1,
             f"cor={tk_e.get('correctif') if isinstance(tk_e, dict) else tk_e} logs={len(eff_logs)}")

    # Point 6 : contrainte CHECK en base PostgreSQL (signale_securite AND suivi_correctif interdit)
    check_ok = False
    with Session(engine) as s:
        try:
            s.execute(text(
                "INSERT INTO ticket_natures (code, libelle, signale_securite, suivi_correctif, actif, ordre) "
                "VALUES ('zzcor1_pg_check', 'Check PG', true, true, true, 999)"
            ))
            s.commit()
        except IntegrityError:
            s.rollback()
            check_ok = True
    show("Point 6 : contrainte CHECK PostgreSQL refuse signale_securite + suivi_correctif", check_ok)

    # Points 2, 6, 7, 8 : API /v1 (correctifs, reglages, natures, traces)
    st_tok, tok_res, _ = call("POST", "/integrations/tokens", {
        "nom": "ZZCOR1 API Outil", "source": "zzcor1_api",
        "droits": ["tickets_lecture", "tickets_ecriture", "parametrage_lecture"],
        "portee_globale": True, "entites": [], "jours": 7,
    }, cookie=it_cookie)
    assert st_tok in (200, 201), f"creation token outil -> {st_tok} {tok_res}"
    api_tok = tok_res["jeton"]
    created_tokens.append(tok_res["id"])

    st_atok, atok_res, _ = call("POST", "/integrations/tokens", {
        "nom": "ZZCOR1 API Assistant", "source": "zzcor1_asst",
        "droits": ["parametrage_lecture", "parametrage_ecriture"],
        "usage": "assistant", "roles_delegants": ["informatique"],
        "portee_globale": True, "duree_jours": 7, "mode_strict": True,
    }, cookie=it_cookie)
    assert st_atok in (200, 201), f"creation token assistant -> {st_atok} {atok_res}"
    asst_tok = atok_res["jeton"]
    created_tokens.append(atok_res["id"])
    st_del, del_res, _ = call("POST", "/delegations", {"token_id": atok_res["id"]}, cookie=it_cookie)
    assert st_del == 201, f"delegation -> {st_del} {del_res}"
    asst_deleg = del_res["delegation"]

    def valider_conf(conf_id):
        sc, carte, _ = call("GET", f"/confirmations/{conf_id}", cookie=it_cookie)
        assert sc == 200 and carte["statut"] == "en_attente", f"carte {conf_id}: {sc} {carte}"
        sv, val, _ = call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=it_cookie)
        assert sv == 200 and val["statut"] == "validee", f"valider {conf_id}: {sv} {val}"
        return val

    ext_id = "ZZCOR1-V1-001"
    created_ext_ids.append(ext_id)
    st_v1c, r_v1c, _ = call("PUT", f"/v1/tickets/{ext_id}", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 V1 Ticket", "criticite": "moyenne",
    }, token=api_tok)
    if st_v1c == 200 and r_v1c.get("id"):
        created_tickets.append(r_v1c["id"])
    ref_v1 = r_v1c.get("reference")
    st_v1g, t_v1g, _ = call("GET", f"/v1/tickets/{ref_v1}", token=api_tok)
    ech_init = t_v1g["correctif"]["echeance_le"]
    show("Point 6 : /v1 creation + lecture correctif (importance None, 14j)",
         st_v1c == 200 and st_v1g == 200 and t_v1g["correctif"]["importance_choisie"] is None
         and t_v1g["correctif"]["delai_court_jours"] == 14,
         f"st={st_v1c}/{st_v1g} cor={t_v1g.get('correctif')}")

    # Point 2 : renvoyer le meme PUT /v1 avec "moyenne" ne repousse pas l'echeance
    st_rep, r_rep, _ = call("PUT", f"/v1/tickets/{ext_id}", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 V1 Ticket", "criticite": "moyenne",
    }, token=api_tok)
    _, t_v1g2, _ = call("GET", f"/v1/tickets/{ref_v1}", token=api_tok)
    show("Point 2 : PUT /v1 meme criticite moyenne ne repousse pas l'echeance",
         st_rep == 200 and r_rep["resultat"] == "inchange"
         and t_v1g2["correctif"]["importance_choisie"] is None
         and t_v1g2["correctif"]["echeance_le"] == ech_init,
         f"res={r_rep} cor={t_v1g2.get('correctif')}")

    # Point 7 : changement d'importance par /v1 porte auteur dans note interne et dates dans audit
    aid = dernier_audit_id()
    st_upd, r_upd, _ = call("PUT", f"/v1/tickets/{ext_id}", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 V1 Ticket", "criticite": "faible",
    }, token=api_tok)
    _, t_v1g3, _ = call("GET", f"/v1/tickets/{ref_v1}", token=api_tok)
    with Session(engine) as s:
        v1_notes = s.exec(select(TicketComment).where(TicketComment.ticket_id == r_v1c["id"], TicketComment.interne == True)).all()  # noqa: E712
        v1_imp_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "ticket_correctif_importance")).all()
    expected_30 = (jour_local() + timedelta(days=30)).isoformat()
    show("Points 6 & 7 : /v1 passage en faible -> +30j, note porte auteur, audit porte dates avant/apres",
         st_upd == 200 and r_upd["resultat"] == "modifie"
         and t_v1g3["correctif"]["importance_choisie"] == "faible"
         and t_v1g3["correctif"]["echeance_le"] == expected_30
         and any("api:" in n.contenu for n in v1_notes)
         and any(ech_init in (l.detail or "") and expected_30 in (l.detail or "") for l in v1_imp_logs),
         f"cor={t_v1g3.get('correctif')} notes={[n.contenu for n in v1_notes]} logs={[l.detail for l in v1_imp_logs]}")

    # Point 2 : PUT /v1 sans criticite n'ecrase pas le choix du technicien
    st_no_crit, r_no_crit, _ = call("PUT", f"/v1/tickets/{ext_id}", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 V1 Ticket",
    }, token=api_tok)
    _, t_v1g4, _ = call("GET", f"/v1/tickets/{ref_v1}", token=api_tok)
    show("Point 2 : PUT /v1 sans criticite n'ecrase pas le choix existant",
         st_no_crit == 200 and r_no_crit["resultat"] == "inchange"
         and t_v1g4["correctif"]["importance_choisie"] == "faible",
         f"res={r_no_crit} cor={t_v1g4.get('correctif')}")

    # Regle 12 : correctif dans la liste /v1
    st_v1l, liste_v1, _ = call("GET", "/v1/tickets?nature=correctif_securite&limit=50", token=api_tok)
    item_v1 = next((x for x in (liste_v1 or []) if x.get("reference") == ref_v1), None)
    show("Regle 12 : GET /v1/tickets expose le bloc correctif dans la liste",
         st_v1l == 200 and item_v1 is not None and item_v1.get("correctif") is not None
         and item_v1["correctif"].get("echeance_le") == expected_30,
         f"st={st_v1l} item={item_v1}")

    # Regle 5 : etat fige dans /v1 sur ticket ferme dans les temps
    st_v1cl, t_v1cl, _ = call("GET", f"/v1/tickets/{tk_clos['reference']}", token=api_tok)
    show("Regle 5 : GET /v1/tickets/{ref} fige l'etat sur ticket ferme (depasse=False, jours_restants=4)",
         st_v1cl == 200 and t_v1cl.get("correctif") is not None
         and t_v1cl["correctif"]["depasse"] is False and t_v1cl["correctif"]["jours_restants"] == 4,
         f"st={st_v1cl} cor={t_v1cl.get('correctif') if isinstance(t_v1cl, dict) else t_v1cl}")

    # Point 3 /v1 : retour dans le suivi via PUT /v1 avec criticite changee ne saute plus l'audit
    call("PUT", f"/v1/tickets/{ext_id}", {
        "nature_code": "incident_logiciel", "titre": "ZZCOR1 V1 Ticket", "criticite": "critique",
    }, token=api_tok)
    aid = dernier_audit_id()
    st_ret, r_ret, _ = call("PUT", f"/v1/tickets/{ext_id}", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 V1 Ticket",
    }, token=api_tok)
    with Session(engine) as s:
        v1_ret_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "ticket_correctif_importance")).all()
    show("Point 3 (/v1) : retour dans le suivi avec criticite modifiee audite ticket_correctif_importance",
         st_ret == 200 and r_ret.get("resultat") == "modifie" and len(v1_ret_logs) == 1,
         f"st={st_ret} r={r_ret} logs={[l.detail for l in v1_ret_logs]}")

    # T2-Point 1 : nature custom suivie puis decochee -> ticket ayant ticket_correctifs reste masque en "autre" cote portail
    st_nc, nat_cust, _ = call("POST", "/tickets/natures", {
        "code": "zzcor1_custom_suivi", "libelle": "ZZCOR1 Correctif custom",
        "signale_securite": False, "suivi_correctif": True,
    }, cookie=it_cookie)
    assert st_nc == 201 and nat_cust, f"creation nature custom -> {st_nc} {nat_cust}"
    created_natures.append(nat_cust["id"])
    st_ts, tk_cust_suivi, _ = call("POST", "/tickets", {
        "nature_code": "zzcor1_custom_suivi", "titre": "ZZCOR1 Suivi custom", "user_id": created_users[0],
    }, cookie=it_cookie)
    assert st_ts == 201, f"ticket suivi custom -> {st_ts} {tk_cust_suivi}"
    created_tickets.append(tk_cust_suivi["id"])
    call("PUT", f"/tickets/natures/{nat_cust['id']}", {"suivi_correctif": False}, cookie=it_cookie)
    st_to, tk_cust_ord, _ = call("POST", "/tickets", {
        "nature_code": "zzcor1_custom_suivi", "titre": "ZZCOR1 Ordinaire custom", "user_id": created_users[0],
    }, cookie=it_cookie)
    assert st_to == 201, f"ticket ordinaire custom -> {st_to} {tk_cust_ord}"
    created_tickets.append(tk_cust_ord["id"])
    st_cl, l_dem_c, _ = call("GET", "/tickets", cookie=dem_cookie)
    st_cfs, f_dem_s, _ = call("GET", f"/tickets/{tk_cust_suivi['id']}", cookie=dem_cookie)
    st_cfo, f_dem_o, _ = call("GET", f"/tickets/{tk_cust_ord['id']}", cookie=dem_cookie)
    st_cfc, l_fil_c, _ = call("GET", "/tickets?nature=zzcor1_custom_suivi", cookie=dem_cookie)
    st_cfa, l_fil_a, _ = call("GET", "/tickets?nature=autre", cookie=dem_cookie)
    par_id_c = {x["id"]: x for x in (l_dem_c or {}).get("items", [])}
    ids_fil_c = [x["id"] for x in (l_fil_c or {}).get("items", [])]
    ids_fil_a = [x["id"] for x in (l_fil_a or {}).get("items", [])]
    show("T2-Point 1 : portail masque ticket suivi sur nature custom decochee (liste, fiche, filtres)",
         st_cl == 200 and st_cfs == 200 and st_cfo == 200 and st_cfc == 200 and st_cfa == 200
         and par_id_c.get(tk_cust_suivi["id"], {}).get("nature_code") == "autre"
         and par_id_c.get(tk_cust_ord["id"], {}).get("nature_code") == "zzcor1_custom_suivi"
         and f_dem_s.get("nature_code") == "autre" and f_dem_s.get("nature_libelle") == "Autre"
         and f_dem_o.get("nature_code") == "zzcor1_custom_suivi"
         and tk_cust_suivi["id"] not in ids_fil_c and tk_cust_ord["id"] in ids_fil_c
         and tk_cust_suivi["id"] in ids_fil_a and tk_cust_ord["id"] not in ids_fil_a,
         f"suivi={f_dem_s.get('nature_code')} ord={f_dem_o.get('nature_code')} fil_c={ids_fil_c} fil_a={ids_fil_a}")

    # T2-Point 2 : canal email en criticite faible -> delai court (14j) a la creation et a la requalification, puis 30j par technicien
    expected_14_t2 = (jour_local() + timedelta(days=14)).isoformat()
    expected_30_t2 = (jour_local() + timedelta(days=30)).isoformat()
    ext_em1 = "ZZCOR1-V1-EMAIL-1"
    ext_em2 = "ZZCOR1-V1-EMAIL-2"
    created_ext_ids.extend([ext_em1, ext_em2])
    st_em1, r_em1, _ = call("PUT", f"/v1/tickets/{ext_em1}", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 Email direct faible", "criticite": "faible", "canal": "email",
    }, token=api_tok)
    if st_em1 == 200 and r_em1.get("id"):
        created_tickets.append(r_em1["id"])
    st_em1g, t_em1, _ = call("GET", f"/v1/tickets/{r_em1['reference']}", token=api_tok)
    st_em2, r_em2, _ = call("PUT", f"/v1/tickets/{ext_em2}", {
        "nature_code": "panne_materiel", "titre": "ZZCOR1 Email requalif faible", "criticite": "faible", "canal": "email",
    }, token=api_tok)
    if st_em2 == 200 and r_em2.get("id"):
        created_tickets.append(r_em2["id"])
    st_em2r, t_em2r, _ = call("PUT", f"/tickets/{r_em2['id']}", {"nature_code": "correctif_securite"}, cookie=it_cookie)
    st_em2f, t_em2f, _ = call("PUT", f"/tickets/{r_em2['id']}", {"criticite": "faible"}, cookie=it_cookie)
    show("T2-Point 2 : canal email faible -> 14j (creation et requalif) puis 30j quand technicien choisit faible",
         st_em1 == 200 and st_em1g == 200 and t_em1["correctif"]["importance_choisie"] is None
         and t_em1["correctif"]["echeance_le"] == expected_14_t2
         and st_em2r == 200 and t_em2r["correctif"]["importance_choisie"] is None
         and t_em2r["correctif"]["echeance_le"] == expected_14_t2
         and st_em2f == 200 and t_em2f["correctif"]["importance_choisie"] == "faible"
         and t_em2f["correctif"]["echeance_le"] == expected_30_t2,
         f"em1={t_em1.get('correctif')} em2r={t_em2r.get('correctif')} em2f={t_em2f.get('correctif')}")

    # T2-Point 3 : premiere entree dans le suivi + changement de criticite via PUT /v1 audite ticket_correctif_importance
    ext_ent = "ZZCOR1-V1-ENTREE"
    created_ext_ids.append(ext_ent)
    st_ent0, r_ent0, _ = call("PUT", f"/v1/tickets/{ext_ent}", {
        "nature_code": "incident_logiciel", "titre": "ZZCOR1 V1 premiere entree", "criticite": "moyenne",
    }, token=api_tok)
    if st_ent0 == 200 and r_ent0.get("id"):
        created_tickets.append(r_ent0["id"])
    aid = dernier_audit_id()
    st_ent1, r_ent1, _ = call("PUT", f"/v1/tickets/{ext_ent}", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 V1 premiere entree", "criticite": "faible",
    }, token=api_tok)
    with Session(engine) as s:
        ent_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "ticket_correctif_importance")).all()
    show("T2-Point 3 : PUT /v1 premiere entree suivi + changement criticite audite ticket_correctif_importance",
         st_ent1 == 200 and r_ent1.get("resultat") == "modifie" and len(ent_logs) == 1
         and "non_renseignee->faible" in (ent_logs[0].detail or "")
         and expected_14_t2 in (ent_logs[0].detail or "") and expected_30_t2 in (ent_logs[0].detail or ""),
         f"st={st_ent1} r={r_ent1} logs={[l.detail for l in ent_logs]}")

    # Point 6 & 8 & Regle 10 : /v1/parametres/tickets bornes court, bornes croisees, booleen true, audit (jeton assistant + confirmation)
    st_v1b1, _, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {"correctif_delai_court_jours": True}, token=asst_tok, delegation=asst_deleg)
    st_v1b2, _, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {"correctif_delai_court_jours": 25, "correctif_delai_long_jours": 20}, token=asst_tok, delegation=asst_deleg)
    st_v1b3, _, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {"correctif_delai_court_jours": 10, "correctif_alerte_avant_jours": 10}, token=asst_tok, delegation=asst_deleg)
    st_v1c0, _, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {"correctif_delai_court_jours": 0}, token=asst_tok, delegation=asst_deleg)
    st_v1c91, _, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {
        "correctif_delai_court_jours": 91, "correctif_delai_long_jours": 100, "correctif_alerte_avant_jours": 4,
    }, token=asst_tok, delegation=asst_deleg)
    show("Points 6 & 8 : /v1/parametres/tickets refuse booleen true et bornes croisees en 422",
         st_v1b1 == 422 and st_v1b2 == 422 and st_v1b3 == 422,
         f"b1={st_v1b1} b2={st_v1b2} b3={st_v1b3}")
    show("Regle 10 : /v1/parametres/tickets borne delai court (0 et 91 avec long=100 -> 422)",
         st_v1c0 == 422 and st_v1c91 == 422,
         f"c0={st_v1c0} c91={st_v1c91}")

    aid = dernier_audit_id()
    st_v1p, r_v1p, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {
        "correctif_delai_court_jours": 12, "correctif_delai_long_jours": 24, "correctif_alerte_avant_jours": 2,
    }, token=asst_tok, delegation=asst_deleg)
    assert st_v1p == 200 and r_v1p.get("confirmation"), f"v1p={st_v1p} {r_v1p}"
    valider_conf(r_v1p["confirmation"]["id"])
    with Session(engine) as s:
        v1_p_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "api_parametres_tickets")).all()
    show("Point 6 : /v1/parametres/tickets valide audite ancien->nouveau",
         any("correctif_delai_court_jours=14->12" in (l.detail or "") for l in v1_p_logs),
         f"st={st_v1p} logs={[l.detail for l in v1_p_logs]}")

    # Points 6, 7, 8 & Regles 8, 9 : /v1/tickets/natures non-cumul 422 et audit creation/modification suivi_correctif (via confirmation)
    st_v1n_bad, _, _ = call("POST", "/v1/tickets/natures?dry_run=true", {
        "code": "zzcor1_v1_cumul", "libelle": "Cumul V1", "signale_securite": True, "suivi_correctif": True,
    }, token=asst_tok, delegation=asst_deleg)
    nat_sec_id = next((n["id"] for n in (nats_it or []) if n.get("signale_securite")), None)
    st_v1n_bad2, _, _ = call("PUT", f"/v1/tickets/natures/{nat_sec_id}?dry_run=true", {
        "suivi_correctif": True,
    }, token=asst_tok, delegation=asst_deleg)
    show("Regle 9 : POST et PUT /v1/tickets/natures cumul -> 422 clair",
         st_v1n_bad == 422 and st_v1n_bad2 == 422, f"post={st_v1n_bad} put={st_v1n_bad2}")

    aid = dernier_audit_id()
    st_v1nc, r_v1nc, _ = call("POST", "/v1/tickets/natures?dry_run=true", {
        "code": "zzcor1_v1_nat", "libelle": "Nature V1 test", "signale_securite": False, "suivi_correctif": True,
    }, token=asst_tok, delegation=asst_deleg)
    assert st_v1nc in (200, 201) and r_v1nc.get("confirmation"), f"v1nc={st_v1nc} {r_v1nc}"
    valider_conf(r_v1nc["confirmation"]["id"])
    with Session(engine) as s:
        v1_crea_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "api_nature_ticket_creation")).all()
        nat_v1 = s.exec(select(TicketNature).where(TicketNature.code == "zzcor1_v1_nat")).first()
    show("Regle 8 : POST /v1/tickets/natures valide audite api_nature_ticket_creation avec suivi_correctif=True",
         any("suivi_correctif=True" in (l.detail or "") for l in v1_crea_logs),
         f"logs={[l.detail for l in v1_crea_logs]}")
    if nat_v1 is not None:
        created_natures.append(nat_v1.id)
        aid = dernier_audit_id()
        st_v1nm, r_v1nm, _ = call("PUT", f"/v1/tickets/natures/{nat_v1.id}?dry_run=true", {"suivi_correctif": False}, token=asst_tok, delegation=asst_deleg)
        assert st_v1nm == 200 and r_v1nm.get("confirmation"), f"v1nm={st_v1nm} {r_v1nm}"
        valider_conf(r_v1nm["confirmation"]["id"])
        with Session(engine) as s:
            v1_n_logs = s.exec(select(AuditLog).where(AuditLog.id > aid, AuditLog.action == "api_nature_ticket_modification")).all()
        show("Points 6 & 7 : PUT /v1/tickets/natures audite suivi_correctif=True->False",
             any("suivi_correctif=True->False" in (l.detail or "") for l in v1_n_logs),
             f"st={st_v1nm} logs={[l.detail for l in v1_n_logs]}")

    # Regle 6 : verrou pg_advisory_xact_lock dans sauver_parametres (PostgreSQL reel)
    from app import tickets as svc_mod
    from sqlalchemy.exc import OperationalError as SAOperationalError
    lock_param_ok = False
    with engine.connect() as c_hold:
        t_hold = c_hold.begin()
        c_hold.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": svc_mod.VERROU_PARAMETRES_TICKETS})
        try:
            with Session(engine) as s2:
                s2.execute(text("SET LOCAL lock_timeout = '150ms'"))
                try:
                    svc_mod.sauver_parametres(s2, "zzcor1_lock", correctif_delai_court_jours=14)
                except SAOperationalError:
                    lock_param_ok = True
                    s2.rollback()
        finally:
            t_hold.rollback()
    show("Regle 6 : verrou des reglages pg_advisory_xact_lock bloque une ecriture concurrente", lock_param_ok)

    # Regle 7 : verrou de la nature with_for_update dans modifier_nature (PostgreSQL reel)
    lock_nat_ok = False
    if cor_nat is not None:
        with engine.connect() as c_hold:
            t_hold = c_hold.begin()
            c_hold.execute(text("SELECT id FROM ticket_natures WHERE id = :nid FOR UPDATE"), {"nid": cor_nat["id"]})
            try:
                with Session(engine) as s2:
                    s2.execute(text("SET LOCAL lock_timeout = '150ms'"))
                    try:
                        svc_mod.modifier_nature(s2, "zzcor1_lock", cor_nat["id"], libelle=cor_nat["libelle"])
                    except SAOperationalError:
                        lock_nat_ok = True
                        s2.rollback()
            finally:
                t_hold.rollback()
    show("Regle 7 : verrou de la nature with_for_update bloque une modification concurrente", lock_nat_ok)

    # Regle 14 : cascade ON DELETE CASCADE a la purge des statistiques de tickets (PostgreSQL reel)
    st_p, tk_p, _ = call("POST", "/tickets", {
        "nature_code": "correctif_securite", "titre": "ZZCOR1 Purge cascade",
    }, cookie=it_cookie)
    cascade_ok = False
    if st_p == 201:
        pid = tk_p["id"]
        with Session(engine) as s:
            tp = s.get(Ticket, pid)
            tp.cree_le = datetime.utcnow() - timedelta(days=365 * 7)
            tp.statut = "ferme"
            tp.ferme_le = tp.cree_le + timedelta(days=1)
            tp.anonymise_le = tp.cree_le + timedelta(days=2)
            s.add(tp)
            s.commit()
            assert s.get(TicketCorrectif, pid) is not None
            supprimes = svc_mod.purger_stats_tickets(s, "zzcor1_purge", ids=[pid])
            cor_restant = s.get(TicketCorrectif, pid)
            cascade_ok = (supprimes == 1 and cor_restant is None and s.get(Ticket, pid) is None)
        if not cascade_ok:
            created_tickets.append(pid)
    show("Regle 14 : cascade ON DELETE CASCADE supprime ticket_correctifs a la purge", cascade_ok)

    # Point 1 : tests PostgreSQL reels de la migration 0047 (schema temporaire isole)
    import importlib.util
    import pathlib
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    mig_path = pathlib.Path("/app/migrations/versions/0047_correctifs_nature_delais.py")
    spec = importlib.util.spec_from_file_location("mig_0047_pg_check", mig_path)
    mig_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig_mod)

    schema_pg = "zzcor1_mig0047"
    pg_mig_ok = True
    pg_mig_err = ""
    try:
        for cas in ("desactivee", "admin_securite", "aller_retour"):
            with engine.begin() as conn:
                conn.execute(text(f"DROP SCHEMA IF EXISTS {schema_pg} CASCADE"))
                conn.execute(text(f"CREATE SCHEMA {schema_pg}"))
                conn.execute(text(f"SET LOCAL search_path TO {schema_pg}"))
                conn.execute(text(
                    "CREATE TABLE ticket_natures ("
                    "id SERIAL PRIMARY KEY, code VARCHAR(40) UNIQUE NOT NULL, libelle VARCHAR(100) NOT NULL, "
                    "signale_securite BOOLEAN NOT NULL DEFAULT false, actif BOOLEAN NOT NULL DEFAULT true, "
                    "ordre INTEGER NOT NULL DEFAULT 0)"
                ))
                conn.execute(text(
                    "CREATE TABLE tickets (id SERIAL PRIMARY KEY, reference VARCHAR(20) UNIQUE NOT NULL, nature_code VARCHAR(40) NOT NULL)"
                ))
                if cas == "desactivee":
                    conn.execute(text(
                        "INSERT INTO ticket_natures (code, libelle, signale_securite, actif, ordre) "
                        "VALUES ('correctif_securite', 'Desactivee', false, false, 65)"
                    ))
                    with Operations.context(MigrationContext.configure(conn)):
                        mig_mod.upgrade()
                    row = conn.execute(text(
                        "SELECT actif, signale_securite, suivi_correctif FROM ticket_natures WHERE code = 'correctif_securite'"
                    )).one()
                    if row != (False, False, False):
                        pg_mig_ok, pg_mig_err = False, f"desactivee={row}"
                elif cas == "admin_securite":
                    conn.execute(text(
                        "INSERT INTO ticket_natures (code, libelle, signale_securite, actif, ordre) "
                        "VALUES ('correctif_securite', 'Admin secu', true, true, 65)"
                    ))
                    with Operations.context(MigrationContext.configure(conn)):
                        mig_mod.upgrade()
                    row = conn.execute(text(
                        "SELECT actif, signale_securite, suivi_correctif FROM ticket_natures WHERE code = 'correctif_securite'"
                    )).one()
                    if row != (True, True, False):
                        pg_mig_ok, pg_mig_err = False, f"admin_securite={row}"
                else:
                    with Operations.context(MigrationContext.configure(conn)):
                        mig_mod.upgrade()
                    conn.execute(text("INSERT INTO tickets (reference, nature_code) VALUES ('TKT-2026-9999', 'correctif_securite')"))
                    tid_m = conn.execute(text("SELECT id FROM tickets WHERE reference = 'TKT-2026-9999'")).one()[0]
                    conn.execute(text(
                        "INSERT INTO ticket_correctifs (ticket_id, actif, delai_court_jours, delai_long_jours, alerte_avant_jours, echeance_le) "
                        "VALUES (:tid, true, 14, 30, 4, DATE '2027-01-01')"
                    ), {"tid": tid_m})
                    with Operations.context(MigrationContext.configure(conn)):
                        mig_mod.downgrade()
                    with Operations.context(MigrationContext.configure(conn)):
                        mig_mod.upgrade()
                    row = conn.execute(text(
                        "SELECT actif, suivi_correctif FROM ticket_natures WHERE code = 'correctif_securite'"
                    )).one()
                    nb_cor = conn.execute(text("SELECT COUNT(*) FROM ticket_correctifs")).one()[0]
                    if row != (False, False) or nb_cor != 0:
                        pg_mig_ok, pg_mig_err = False, f"aller_retour={row} nb_cor={nb_cor}"
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema_pg} CASCADE"))
    show("Point 1 (PG) : migration 0047 (desactivee, admin signale_securite, aller-retour 0047->0046->0047)", pg_mig_ok, pg_mig_err)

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
        for ext in created_ext_ids:
            for lk in s.exec(select(ExternalLink).where(ExternalLink.externe_id == ext)).all():
                s.delete(lk)
        for tid in created_tickets:
            for c in s.exec(select(TicketComment).where(TicketComment.ticket_id == tid)).all():
                s.delete(c)
            cor = s.get(TicketCorrectif, tid)
            if cor:
                s.delete(cor)
            t = s.get(Ticket, tid)
            if t:
                s.delete(t)
        for nid in created_natures:
            n = s.get(TicketNature, nid)
            if n:
                s.delete(n)
        for tok_id in created_tokens:
            for c in s.exec(select(Confirmation).where(Confirmation.token_id == tok_id)).all():
                s.delete(c)
            for d in s.exec(select(ApiDelegation).where(ApiDelegation.token_id == tok_id)).all():
                s.delete(d)
            tk_obj = s.get(ApiToken, tok_id)
            if tk_obj:
                s.delete(tk_obj)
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
