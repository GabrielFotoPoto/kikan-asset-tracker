# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Essais PostgreSQL 19 reels du lot E3a (concurrence, verrous, 503 audit, volumetrie 2 000 CVE).

Lance dans le conteneur API d'une pile isolee (jamais kikan ni prod) :
  docker exec -i <api> python - < tests/edr_propositions_check.py

Verifie :
1. Concurrence PG reel : deux ajouts simultanes de propositions EDR -> 0 deadlock 40P01, 0 erreur 500, 0 doublon.
2. Concurrence PG reel : ajout de propositions croise avec verrouillage suppression materiel -> 0 deadlock 40P01.
3. Audit fail-closed 503 reel : VERROU_CHAINE tenu -> lecture et ajout renvoient 503, 0 ecriture.
4. Mesure PG 19 reel avec 2 000 CVE + 20 000 machines / 200 000 CVE / 200 000 logiciels.
Nettoie toutes les donnees ZZ-TEST-* sans toucher a audit_log. ASCII strict.
"""
from datetime import date, timedelta
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import delete, text  # noqa: E402
from sqlmodel import Session, col, select  # noqa: E402

from app import appsettings, audit_chaine, correctifs_appareils, edr_propositions, edr_socle  # noqa: E402
from app.audit import JournalOccupe  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    ApiDelegation,
    ApiToken,
    Asset,
    AssetStatus,
    AuditLog,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    Entite,
    Role,
    Ticket,
    TicketCorrectif,
    TicketCorrectifAppareil,
    TicketNature,
    utcnow,
)
from app.scope import GLOBAL, Scope  # noqa: E402

fails = 0


def show(name: str, ok: bool, detail="") -> None:
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


reglages_avant: dict[str, str | None] = {}
ids_sources: list[int] = []
ids_tickets: list[int] = []
ids_assets: list[int] = []
ids_entites: list[int] = []
nature_creee_id: int | None = None
compte_cree_id: int | None = None
comptes_crees_ids: list[int] = []
jeton_v1_id: int | None = None
BASE_URL = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
HTTP_PW = "Zz-Test-E3a-Passw0rd-2026!"


def _http_call(method: str, path: str, payload=None, cookie: str | None = None,
               bearer: str | None = None, delegation: str | None = None):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = "kikan_session=" + cookie
        headers["X-Kikan-Request"] = "1"
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    if delegation:
        headers["X-Kikan-Delegation"] = delegation
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE_URL + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status, body = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def _http_login(username: str, password: str) -> str:
    st, body = _http_call("POST", "/auth/login", {"username": username, "password": password})
    assert st == 200 and isinstance(body, dict) and body.get("access_token"), (username, st, body)
    return body["access_token"]

with Session(engine) as s_init:
    for cle in edr_socle.CLES_REGLAGES:
        reglages_avant[cle] = appsettings.get(s_init, cle)

try:
    now = utcnow()
    with Session(engine) as s:
        edr_socle.enregistrer_reglages(s, {"actif": True, "seuil_obsolescence_jours": 7, "seuil_alerte_heures": 48})

        acc = s.exec(select(Account).where(Account.role == Role.informatique)).first()
        if acc is None:
            acc = Account(username="zz-test-e3a-info", password_hash="x", nom_affiche="ZZ E3a", role=Role.informatique)
            s.add(acc)
            s.flush()
            compte_cree_id = acc.id
        acc_id = acc.id

        nature = s.exec(select(TicketNature).where(TicketNature.suivi_correctif, TicketNature.actif)).first()
        if nature is None:
            nature = TicketNature(code="zz_test_e3a_cor", libelle="ZZ Test Correctif", suivi_correctif=True, actif=True)
            s.add(nature)
            s.flush()
            nature_creee_id = nature.id
        nature_code = nature.code

        src = EdrSource(nom="ZZ-TEST-E3A-SRC", mode="csv", derniere_lecture_le=now - timedelta(minutes=10), dernier_statut="ok")
        s.add(src)
        s.flush()
        ids_sources.append(src.id)

        a1 = Asset(identifiant_interne="ZZ-TEST-E3A-PC-01", numero_serie="ZZ-TEST-E3A-SN-01", statut=AssetStatus.affecte)
        a2 = Asset(identifiant_interne="ZZ-TEST-E3A-PC-02", numero_serie="ZZ-TEST-E3A-SN-02", statut=AssetStatus.affecte)
        s.add_all([a1, a2])
        s.flush()
        ids_assets.extend([a1.id, a2.id])

        m1 = EdrMachine(source_id=src.id, id_edr="ZZ-TEST-E3A-M1", nom_hote="ZZ-TEST-E3A-PC-01", numero_serie="ZZ-TEST-E3A-SN-01", derniere_vue_le=now)
        m2 = EdrMachine(source_id=src.id, id_edr="ZZ-TEST-E3A-M2", nom_hote="ZZ-TEST-E3A-PC-02", numero_serie="ZZ-TEST-E3A-SN-02", derniere_vue_le=now)
        s.add_all([m1, m2])
        s.flush()
        s.add_all([
            EdrMachineCve(machine_id=m1.id, cve_id="CVE-2026-95001"),
            EdrMachineCve(machine_id=m2.id, cve_id="CVE-2026-95001"),
        ])

        tkt = Ticket(
            reference="ZZ-TEST-E3A-T1",
            nature_code=nature_code,
            titre="ZZ Test E3a concurrence",
            description="Test",
            statut="ouvert",
            criticite="haute",
            cree_le=now - timedelta(hours=1),
            maj_le=now - timedelta(hours=1),
        )
        s.add(tkt)
        s.flush()
        ids_tickets.append(tkt.id)
        cor = TicketCorrectif(
            ticket_id=tkt.id,
            actif=True,
            delai_court_jours=7,
            delai_long_jours=30,
            alerte_avant_jours=3,
            echeance_le=date(2027, 1, 20),
            reference_certfr="CERTFR-2026-AVI-9501",
            avis_copie=json.dumps({"cves": ["CVE-2026-95001"], "produits": ["Navigateur Demo"]}),
            avis_copie_le=now,
        )
        s.add(cor)
        s.commit()
        m1_id, m2_id, tkt_id, a1_id, a2_id = m1.id, m2.id, tkt.id, a1.id, a2.id

    # 1. Deux ajouts simultanes de propositions sur le meme ticket
    barriere = threading.Barrier(2)
    res_sim = [None, None]

    def _ajout_concurrent(idx: int):
        try:
            barriere.wait(timeout=5)
            with Session(engine) as s_t:
                acc_t = s_t.get(Account, acc_id)
                out = edr_propositions.ajouter_propositions(
                    s_t, acc_t, tkt_id, scope=GLOBAL, machine_edr_ids=[m1_id, m2_id]
                )
                res_sim[idx] = f"ok:{out.ajoutes}:{out.deja_presents}"
        except HTTPException as exc:
            res_sim[idx] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_sim[idx] = f"err:{type(exc).__name__}:{exc}"

    t1 = threading.Thread(target=_ajout_concurrent, args=(0,))
    t2 = threading.Thread(target=_ajout_concurrent, args=(1,))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    with Session(engine) as s:
        lignes_tkt = s.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == tkt_id)).all()
    ok_sim = all(isinstance(r, str) and (r.startswith("ok:") or r == "http:409") for r in res_sim) and len(lignes_tkt) == 2
    show("concurrence 2 ajouts simultanes : 0 deadlock 40P01, 2 lignes uniques", ok_sim, f"{res_sim} lignes={len(lignes_tkt)}")

    # 2. Croisement ajout propositions vs verrouiller_avant_suppression (ordre_verrous.py)
    with Session(engine) as s:
        s.exec(delete(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == tkt_id))
        s.commit()

    bar2 = threading.Barrier(2)
    res_croise = {"ajout": None, "supp": None}

    def _t_ajout():
        try:
            bar2.wait(timeout=5)
            with Session(engine) as s_a:
                acc_a = s_a.get(Account, acc_id)
                out = edr_propositions.ajouter_propositions(
                    s_a, acc_a, tkt_id, scope=GLOBAL, machine_edr_ids=[m1_id, m2_id]
                )
                res_croise["ajout"] = f"ok:{out.ajoutes}"
        except Exception as exc:  # noqa: BLE001
            res_croise["ajout"] = f"err:{type(exc).__name__}:{exc}"

    def _t_verrou_supp():
        try:
            bar2.wait(timeout=5)
            with Session(engine) as s_v:
                correctifs_appareils.verrouiller_avant_suppression(s_v, [a1_id, a2_id])
                time.sleep(0.05)
                s_v.rollback()
                res_croise["supp"] = "ok"
        except Exception as exc:  # noqa: BLE001
            res_croise["supp"] = f"err:{type(exc).__name__}:{exc}"

    ta = threading.Thread(target=_t_ajout)
    ts = threading.Thread(target=_t_verrou_supp)
    ta.start()
    ts.start()
    ta.join(timeout=15)
    ts.join(timeout=15)
    ok_croise = res_croise["ajout"] == "ok:2" and res_croise["supp"] == "ok"
    show("croisement ajout propositions vs verrouiller_avant_suppression : 0 deadlock", ok_croise, res_croise)

    # 3. Audit fail-closed 503 reel sur PG 19 (VERROU_CHAINE tenu)
    with Session(engine) as s:
        s.exec(delete(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == tkt_id))
        s.commit()

    verrou_pris = threading.Event()
    liberer_verrou = threading.Event()

    def _tenir_verrou_chaine():
        with Session(engine) as s_lock:
            s_lock.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
            verrou_pris.set()
            liberer_verrou.wait(timeout=10)
            s_lock.rollback()

    t_lock = threading.Thread(target=_tenir_verrou_chaine)
    t_lock.start()
    verrou_pris.wait(timeout=5)
    try:
        code_get = None
        with Session(engine) as s_g:
            acc_g = s_g.get(Account, acc_id)
            try:
                edr_propositions.lister_propositions(s_g, acc_g, tkt_id, scope=GLOBAL)
            except JournalOccupe as exc:
                code_get = exc.status_code

        code_post = None
        with Session(engine) as s_p:
            acc_p = s_p.get(Account, acc_id)
            try:
                edr_propositions.ajouter_propositions(s_p, acc_p, tkt_id, scope=GLOBAL, machine_edr_ids=[m1_id])
            except JournalOccupe as exc:
                code_post = exc.status_code
    finally:
        liberer_verrou.set()
        t_lock.join(timeout=5)

    with Session(engine) as s:
        nb_apres_503 = len(s.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == tkt_id)).all())
    show("audit fail-closed 503 reel PG 19 (GET + POST, 0 ligne ecrite)", code_get == 503 and code_post == 503 and nb_apres_503 == 0,
         f"get={code_get} post={code_post} lignes={nb_apres_503}")

    # 3b. Points 1 et 2 sur PG 19 reel avec DEUX entites et DEUX sources
    with Session(engine) as s:
        ent_a = Entite(code="ZZ-TEST-E3A-EA", nom="ZZ Test Entite A")
        ent_b = Entite(code="ZZ-TEST-E3A-EB", nom="ZZ Test Entite B")
        s.add_all([ent_a, ent_b])
        s.flush()
        ids_entites.extend([ent_a.id, ent_b.id])

        src2 = EdrSource(nom="ZZ-TEST-E3A-SRC2", mode="csv", derniere_lecture_le=now - timedelta(minutes=8), dernier_statut="ok")
        s.add(src2)
        s.flush()
        ids_sources.append(src2.id)

        a_ea = Asset(identifiant_interne="ZZ-TEST-E3A-HA", numero_serie="ZZ-TEST-E3A-SNA1", statut=AssetStatus.affecte, entite_id=ent_a.id)
        a_eb = Asset(identifiant_interne="ZZ-TEST-E3A-HB", numero_serie="ZZ-TEST-E3A-SNB1", statut=AssetStatus.affecte, entite_id=ent_b.id)
        a_amb_a = Asset(identifiant_interne="ZZ-TEST-E3A-AMB.a.exemple.test", statut=AssetStatus.affecte, entite_id=ent_a.id)
        a_amb_b = Asset(identifiant_interne="ZZ-TEST-E3A-AMB.b.exemple.test", statut=AssetStatus.affecte, entite_id=ent_b.id)
        a_cible = Asset(identifiant_interne="ZZ-TEST-E3A-CIBLE", numero_serie="ZZ-TEST-E3A-SNC1", statut=AssetStatus.affecte, entite_id=ent_a.id)
        s.add_all([a_ea, a_eb, a_amb_a, a_amb_b, a_cible])
        s.flush()
        ids_assets.extend([a_ea.id, a_eb.id, a_amb_a.id, a_amb_b.id, a_cible.id])

        m_piege = EdrMachine(
            source_id=ids_sources[0],
            id_edr="ZZ-TEST-E3A-PIEGE",
            nom_hote="ZZ-TEST-E3A-HA",
            numero_serie="ZZ-TEST-E3A-SNB1",
            derniere_vue_le=now,
        )
        m_amb_ab = EdrMachine(
            source_id=src2.id,
            id_edr="ZZ-TEST-E3A-AMBAB",
            nom_hote="ZZ-TEST-E3A-AMB",
            derniere_vue_le=now,
        )
        m_dup1 = EdrMachine(
            source_id=ids_sources[0],
            id_edr="ZZ-TEST-E3A-DUP1",
            nom_hote="ZZ-TEST-E3A-CIBLE",
            numero_serie="ZZ-TEST-E3A-SNC1",
            derniere_vue_le=now,
        )
        m_dup2 = EdrMachine(
            source_id=src2.id,
            id_edr="ZZ-TEST-E3A-DUP2",
            nom_hote="ZZ-TEST-E3A-CIBLE",
            numero_serie="ZZ-TEST-E3A-SNC1",
            derniere_vue_le=now,
        )
        s.add_all([m_piege, m_amb_ab, m_dup1, m_dup2])
        s.flush()
        for m_item in (m_piege, m_amb_ab, m_dup1, m_dup2):
            s.add(EdrMachineCve(machine_id=m_item.id, cve_id="CVE-2026-95001"))
        s.commit()
        ent_a_id = ent_a.id
        m_piege_id, m_amb_ab_id, m_dup1_id, m_dup2_id = m_piege.id, m_amb_ab.id, m_dup1.id, m_dup2.id

    scope_ea = Scope(False, frozenset({ent_a_id}))
    with Session(engine) as s:
        acc_p = s.get(Account, acc_id)
        out_ea = edr_propositions.lister_propositions(s, acc_p, tkt_id, scope=scope_ea)
        ids_visibles_ea = {p.machine_edr_id for p in out_ea.propositions}
        add_p1 = edr_propositions.ajouter_propositions(
            s, acc_p, tkt_id, scope=scope_ea, machine_edr_ids=[m_piege_id, m_amb_ab_id]
        )
        ok_p1 = (
            m_piege_id not in ids_visibles_ea
            and m_amb_ab_id not in ids_visibles_ea
            and add_p1.ajoutes == 0
            and {i.machine_edr_id: i.motif for i in add_p1.ignores} == {
                m_piege_id: "non_disponible",
                m_amb_ab_id: "non_disponible",
            }
        )
        show("point 1 PG 19 (2 entites, 2 sources) : aucune fuite entite B ni ambiguite A/B", ok_p1,
             f"visibles={ids_visibles_ea} ignores={add_p1.ignores}")

        add_p2_global = edr_propositions.ajouter_propositions(
            s, acc_p, tkt_id, scope=GLOBAL, machine_edr_ids=[m_dup1_id]
        )
        add_p2_scope = edr_propositions.ajouter_propositions(
            s, acc_p, tkt_id, scope=scope_ea, machine_edr_ids=[m_dup1_id]
        )
        ok_p2 = (
            m_dup1_id not in ids_visibles_ea
            and m_dup2_id not in ids_visibles_ea
            and add_p2_global.ajoutes == 0
            and [(i.machine_edr_id, i.motif) for i in add_p2_global.ignores] == [(m_dup1_id, "ambiguite")]
            and add_p2_scope.ajoutes == 0
            and [(i.machine_edr_id, i.motif) for i in add_p2_scope.ignores] == [(m_dup1_id, "non_disponible")]
        )
        show("point 2 PG 19 (2 sources) : ajout voit ambiguite inter-sources et cachee par scope", ok_p2,
             f"global={add_p2_global.ignores} scope={add_p2_scope.ignores}")

    # 3c. Majeur 1 PG 19 reel a deux sessions : entite changee entre le controle initial et la prise du verrou FOR KEY SHARE
    with Session(engine) as s:
        a_move = Asset(
            identifiant_interne="ZZ-TEST-E3A-MOVE",
            numero_serie="ZZ-TEST-E3A-SNMV",
            statut=AssetStatus.affecte,
            entite_id=ent_a_id,
        )
        s.add(a_move)
        s.flush()
        ids_assets.append(a_move.id)
        m_move = EdrMachine(
            source_id=ids_sources[0],
            id_edr="ZZ-TEST-E3A-MOVE",
            nom_hote="ZZ-TEST-E3A-MOVE",
            numero_serie="ZZ-TEST-E3A-SNMV",
            derniere_vue_le=now,
        )
        s.add(m_move)
        s.flush()
        s.add(EdrMachineCve(machine_id=m_move.id, cve_id="CVE-2026-95001"))
        s.commit()
        a_move_id, m_move_id = a_move.id, m_move.id
        ent_b_id = ids_entites[1]

    def _attendre_blocage_verrou(pid_attente: int, pid_bloquant: int, timeout_sec: float = 5.0) -> bool:
        fin = time.monotonic() + timeout_sec
        while time.monotonic() < fin:
            with Session(engine) as s_chk:
                attente = s_chk.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE datname = current_database() AND pid = :pid_attente "
                        "AND wait_event_type = 'Lock' "
                        "AND :pid_bloquant = ANY(pg_blocking_pids(pid))"
                    ),
                    {"pid_attente": pid_attente, "pid_bloquant": pid_bloquant},
                ).scalar()
                if attente and int(attente) > 0:
                    return True
            time.sleep(0.02)
        return False

    # 3c-1 : correctifs_appareils.ajouter direct
    res_move_direct = {"code": None, "detail": None}
    s2_prete = threading.Event()
    s2_peut_commiter = threading.Event()
    s1_prete = threading.Event()
    pids = {"s1": None, "s2": None}

    def _s2_deplace_entite():
        with Session(engine) as s2:
            pids["s2"] = s2.execute(text("SELECT pg_backend_pid()")).scalar()
            # FOR UPDATE bloque FOR KEY SHARE : S1 lit encore ent_a au controle initial (READ COMMITTED),
            # puis attend sur FOR KEY SHARE jusqu'au commit de S2 qui deplace le materiel vers ent_b.
            s2.execute(text("SELECT id FROM assets WHERE id = :aid FOR UPDATE"), {"aid": a_move_id})
            s2.execute(
                text("UPDATE assets SET entite_id = :eb WHERE id = :aid"),
                {"eb": ent_b_id, "aid": a_move_id},
            )
            s2_prete.set()
            s2_peut_commiter.wait(timeout=8)
            s2.commit()

    def _s1_ajoute_direct():
        try:
            with Session(engine) as s1:
                pids["s1"] = s1.execute(text("SELECT pg_backend_pid()")).scalar()
                s1_prete.set()
                acc_1 = s1.get(Account, acc_id)
                correctifs_appareils.ajouter(
                    s1, acc_1, tkt_id, scope=scope_ea, asset_ids=[a_move_id]
                )
                s1.commit()
                res_move_direct["code"] = 200
        except HTTPException as exc:
            res_move_direct["code"] = exc.status_code
            res_move_direct["detail"] = str(exc.detail)

    th2 = threading.Thread(target=_s2_deplace_entite)
    th2.start()
    s2_prete.wait(timeout=5)
    th1 = threading.Thread(target=_s1_ajoute_direct)
    th1.start()
    s1_prete.wait(timeout=5)
    bloque = _attendre_blocage_verrou(pids["s1"], pids["s2"])
    s2_peut_commiter.set()
    th1.join(timeout=10)
    th2.join(timeout=10)

    with Session(engine) as s:
        lignes_mv = s.exec(
            select(TicketCorrectifAppareil).where(
                TicketCorrectifAppareil.ticket_id == tkt_id,
                TicketCorrectifAppareil.asset_id == a_move_id,
            )
        ).all()
    ok_mv_direct = (
        bloque
        and res_move_direct["code"] == 422
        and "Mat\u00e9riel inconnu" in (res_move_direct["detail"] or "")
        and len(lignes_mv) == 0
    )
    show("majeur 1 PG 19 (2 sessions, ajouter direct) : entite changee sous verrou -> 422, 0 ligne ecrite",
         ok_mv_direct, f"bloque={bloque} res={res_move_direct} lignes={len(lignes_mv)}")

    # 3c-2 : edr_propositions.ajouter_propositions (remise en ent_a puis meme course -> 409 neutre, 0 ligne)
    with Session(engine) as s:
        s.exec(
            delete(TicketCorrectifAppareil).where(
                TicketCorrectifAppareil.ticket_id == tkt_id,
                TicketCorrectifAppareil.asset_id == a_move_id,
            )
        )
        s.execute(text("UPDATE assets SET entite_id = :ea WHERE id = :aid"), {"ea": ent_a_id, "aid": a_move_id})
        s.commit()

    res_move_edr = {"code": None, "detail": None}
    s2_prete.clear()
    s2_peut_commiter.clear()
    s1_prete.clear()
    pids["s1"] = pids["s2"] = None

    def _s1_ajoute_edr():
        try:
            with Session(engine) as s1:
                pids["s1"] = s1.execute(text("SELECT pg_backend_pid()")).scalar()
                s1_prete.set()
                acc_1 = s1.get(Account, acc_id)
                edr_propositions.ajouter_propositions(
                    s1, acc_1, tkt_id, scope=scope_ea, machine_edr_ids=[m_move_id]
                )
                res_move_edr["code"] = 200
        except HTTPException as exc:
            res_move_edr["code"] = exc.status_code
            res_move_edr["detail"] = str(exc.detail)

    th2b = threading.Thread(target=_s2_deplace_entite)
    th2b.start()
    s2_prete.wait(timeout=5)
    th1b = threading.Thread(target=_s1_ajoute_edr)
    th1b.start()
    s1_prete.wait(timeout=5)
    bloque_edr = _attendre_blocage_verrou(pids["s1"], pids["s2"])
    s2_peut_commiter.set()
    th1b.join(timeout=10)
    th2b.join(timeout=10)

    with Session(engine) as s:
        lignes_mv_edr = s.exec(
            select(TicketCorrectifAppareil).where(
                TicketCorrectifAppareil.ticket_id == tkt_id,
                TicketCorrectifAppareil.asset_id == a_move_id,
            )
        ).all()
    ok_mv_edr = (
        bloque_edr
        and res_move_edr["code"] == 409
        and str(a_move_id) not in (res_move_edr["detail"] or "")
        and len(lignes_mv_edr) == 0
    )
    show("majeur 1 PG 19 (2 sessions, propositions EDR) : entite changee sous verrou -> 409 neutre, 0 ligne ecrite",
         ok_mv_edr, f"bloque={bloque_edr} res={res_move_edr} lignes={len(lignes_mv_edr)}")

    # 3c-3 : avis T2 point 1 PG 19 (2 sessions, propositions EDR) : materiel passe a reforme sous verrou -> 409 neutre, 0 ligne
    with Session(engine) as s:
        s.exec(
            delete(TicketCorrectifAppareil).where(
                TicketCorrectifAppareil.ticket_id == tkt_id,
                TicketCorrectifAppareil.asset_id == a_move_id,
            )
        )
        s.execute(
            text("UPDATE assets SET entite_id = :ea, statut = 'affecte' WHERE id = :aid"),
            {"ea": ent_a_id, "aid": a_move_id},
        )
        s.commit()

    res_ref_edr = {"code": None, "detail": None}
    s2_prete.clear()
    s2_peut_commiter.clear()
    s1_prete.clear()
    pids["s1"] = pids["s2"] = None

    def _s2_reforme_asset():
        with Session(engine) as s2:
            pids["s2"] = s2.execute(text("SELECT pg_backend_pid()")).scalar()
            s2.execute(text("SELECT id FROM assets WHERE id = :aid FOR UPDATE"), {"aid": a_move_id})
            s2.execute(text("UPDATE assets SET statut = 'reforme' WHERE id = :aid"), {"aid": a_move_id})
            s2_prete.set()
            s2_peut_commiter.wait(timeout=8)
            s2.commit()

    def _s1_ajoute_edr_reforme():
        try:
            with Session(engine) as s1:
                pids["s1"] = s1.execute(text("SELECT pg_backend_pid()")).scalar()
                s1_prete.set()
                acc_1 = s1.get(Account, acc_id)
                edr_propositions.ajouter_propositions(
                    s1, acc_1, tkt_id, scope=scope_ea, machine_edr_ids=[m_move_id]
                )
                res_ref_edr["code"] = 200
        except HTTPException as exc:
            res_ref_edr["code"] = exc.status_code
            res_ref_edr["detail"] = str(exc.detail)

    th2c = threading.Thread(target=_s2_reforme_asset)
    th2c.start()
    s2_prete.wait(timeout=5)
    th1c = threading.Thread(target=_s1_ajoute_edr_reforme)
    th1c.start()
    s1_prete.wait(timeout=5)
    bloque_ref = _attendre_blocage_verrou(pids["s1"], pids["s2"])
    s2_peut_commiter.set()
    th1c.join(timeout=10)
    th2c.join(timeout=10)

    with Session(engine) as s:
        lignes_ref_edr = s.exec(
            select(TicketCorrectifAppareil).where(
                TicketCorrectifAppareil.ticket_id == tkt_id,
                TicketCorrectifAppareil.asset_id == a_move_id,
            )
        ).all()
    ok_ref_edr = (
        bloque_ref
        and res_ref_edr["code"] == 409
        and str(a_move_id) not in (res_ref_edr["detail"] or "")
        and len(lignes_ref_edr) == 0
    )
    show("avis T2 point 1 PG 19 (2 sessions, propositions EDR) : reforme sous verrou -> 409 neutre, 0 ligne ecrite",
         ok_ref_edr, f"bloque={bloque_ref} res={res_ref_edr} lignes={len(lignes_ref_edr)}")

    # 3d. Mineur 4 : vraies requetes HTTP (401 sans session, 404 role sans droit, 422 invalide, 200 ajout reussi)
    with Session(engine) as s:
        s.exec(delete(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == tkt_id))
        acc_http_info = Account(
            username="zz-test-e3a-http-info",
            hashed_password=hash_password(HTTP_PW),
            nom_affiche="ZZ E3a HTTP Info",
            role=Role.informatique,
            must_change_password=False,
        )
        acc_http_lec = Account(
            username="zz-test-e3a-http-lec",
            hashed_password=hash_password(HTTP_PW),
            nom_affiche="ZZ E3a HTTP Lec",
            role=Role.lecture,
            must_change_password=False,
        )
        s.add_all([acc_http_info, acc_http_lec])
        s.commit()
        comptes_crees_ids.extend([acc_http_info.id, acc_http_lec.id])

    chemin_prop = f"/tickets/{tkt_id}/correctif/propositions-edr"
    st_anon_get, _ = _http_call("GET", chemin_prop)
    st_anon_post, _ = _http_call("POST", chemin_prop + "/ajouter", {"machine_edr_ids": [m1_id]})
    show("HTTP sans session -> 401 (GET + POST)", st_anon_get == 401 and st_anon_post == 401,
         f"get={st_anon_get} post={st_anon_post}")

    ck_lec = _http_login("zz-test-e3a-http-lec", HTTP_PW)
    st_lec_get, _ = _http_call("GET", chemin_prop, cookie=ck_lec)
    st_lec_post, _ = _http_call("POST", chemin_prop + "/ajouter", {"machine_edr_ids": [m1_id]}, cookie=ck_lec)
    show("HTTP role lecture -> 404 neutre (GET + POST)", st_lec_get == 404 and st_lec_post == 404,
         f"get={st_lec_get} post={st_lec_post}")

    ck_info = _http_login("zz-test-e3a-http-info", HTTP_PW)
    st_bad_get, _ = _http_call("GET", chemin_prop + "?par_page=999", cookie=ck_info)
    st_bad_post, _ = _http_call("POST", chemin_prop + "/ajouter", {"machine_edr_ids": []}, cookie=ck_info)
    show("HTTP parametre invalide -> 422 (GET + POST)", st_bad_get == 422 and st_bad_post == 422,
         f"get={st_bad_get} post={st_bad_post}")

    st_ok_post, body_ok = _http_call("POST", chemin_prop + "/ajouter", {"machine_edr_ids": [m1_id]}, cookie=ck_info)
    with Session(engine) as s:
        lignes_http = s.exec(
            select(TicketCorrectifAppareil).where(
                TicketCorrectifAppareil.ticket_id == tkt_id,
                TicketCorrectifAppareil.asset_id == a1_id,
            )
        ).all()
    ok_http_add = st_ok_post == 200 and isinstance(body_ok, dict) and body_ok.get("ajoutes") == 1 and len(lignes_http) == 1
    show("HTTP ajout reussi (role informatique) -> 200 et ligne ecrite", ok_http_add,
         f"status={st_ok_post} body={body_ok} lignes={len(lignes_http)}")

    # 3e. Lot B : appel HTTP reel GET /v1/tickets/{reference}/correctif/propositions-edr + trace scellee
    st_tok, body_tok = _http_call("POST", "/integrations/tokens", {
        "nom": "ZZ E3a Assistant EDR v1",
        "source": "zze3av1",
        "droits": ["edr_propositions_lecture"],
        "portee_globale": True,
        "jours": 1,
        "usage": "assistant",
        "roles_delegants": ["informatique"],
    }, cookie=ck_info)
    assert st_tok in (200, 201) and isinstance(body_tok, dict) and body_tok.get("jeton"), (st_tok, body_tok)
    jeton_v1_id = body_tok["id"]
    st_del, body_del = _http_call("POST", "/delegations", {"token_id": jeton_v1_id}, cookie=ck_info)
    assert st_del == 201 and isinstance(body_del, dict) and body_del.get("delegation"), (st_del, body_del)

    with Session(engine) as s:
        tkt_ref = s.get(Ticket, tkt_id).reference
        avant_audit_id = s.exec(select(AuditLog.id).order_by(AuditLog.id.desc())).first() or 0

    st_v1, body_v1 = _http_call(
        "GET", f"/v1/tickets/{tkt_ref}/correctif/propositions-edr",
        bearer=body_tok["jeton"], delegation=body_del["delegation"],
    )
    with Session(engine) as s:
        traces_v1 = s.exec(
            select(AuditLog).where(
                AuditLog.id > avant_audit_id,
                AuditLog.action == "edr_propositions_lecture",
            )
        ).all()
    ok_v1_trace = (
        len(traces_v1) == 1
        and traces_v1[0].actor == "api:ZZ E3a Assistant EDR v1"
        and bool(traces_v1[0].chaine_empreinte)
        and "ZZ-TEST-E3A" not in (traces_v1[0].detail or "")
        and "CVE-" not in (traces_v1[0].detail or "")
    )
    show("HTTP /v1 propositions EDR (assistant informatique) -> 200 et trace scellee sans machine/CVE",
         st_v1 == 200 and isinstance(body_v1, dict) and body_v1.get("ticket_reference") == tkt_ref and ok_v1_trace,
         f"status={st_v1} traces={len(traces_v1)}")

    # 4. Mesure PG 19 reel : 2 000 CVE + 20 000 machines / 200 000 CVE / 200 000 logiciels
    with Session(engine) as s:
        src_vol = EdrSource(nom="ZZ-TEST-E3A-VOL", mode="csv", derniere_lecture_le=now - timedelta(minutes=5), dernier_statut="ok")
        s.add(src_vol)
        s.flush()
        src_vol_id = src_vol.id
        ids_sources.append(src_vol_id)

        # Insertion rapide par SQL natif generate_series pour 20k machines, 200k CVE, 200k logiciels
        s.execute(
            text("""
                INSERT INTO edr_machines (source_id, id_edr, nom_hote, derniere_vue_le, cree_le)
                SELECT :sid, 'ZZ-TEST-VOL-' || g, 'zz-test-vol-' || g, :now, :now
                FROM generate_series(1, 20000) AS g
            """),
            {"sid": src_vol_id, "now": now},
        )
        s.execute(
            text("""
                INSERT INTO edr_machine_cves (machine_id, cve_id)
                SELECT m.id, 'CVE-2026-' || (20000 + ((m.id * 7 + k) % 10000))
                FROM edr_machines m
                CROSS JOIN generate_series(1, 10) AS k
                WHERE m.source_id = :sid
                ON CONFLICT DO NOTHING
            """),
            {"sid": src_vol_id},
        )
        s.execute(
            text("""
                INSERT INTO edr_machine_logiciels (machine_id, produit, version)
                SELECT m.id, 'Suite Demo Module' || ((m.id + k) % 400), '1.' || k
                FROM edr_machines m
                CROSS JOIN generate_series(1, 10) AS k
                WHERE m.source_id = :sid
            """),
            {"sid": src_vol_id},
        )

        # Avis avec 2 000 CVE (dont ~200 presentes dans le parc) + 50 produits d'avis
        cves_2000 = [f"CVE-2026-{20000 + i}" for i in range(2_000)]
        produits_50 = [f"Suite Demo Module{i}" for i in range(50)]
        tkt_vol = Ticket(
            reference="ZZ-TEST-E3A-VOL",
            nature_code=nature_code,
            titre="ZZ Test E3a 2000 CVE",
            description="Volumetrie",
            statut="ouvert",
            criticite="critique",
            cree_le=now - timedelta(hours=1),
            maj_le=now - timedelta(hours=1),
        )
        s.add(tkt_vol)
        s.flush()
        tkt_vol_id = tkt_vol.id
        ids_tickets.append(tkt_vol_id)
        s.add(
            TicketCorrectif(
                ticket_id=tkt_vol_id,
                actif=True,
                delai_court_jours=7,
                delai_long_jours=30,
                alerte_avant_jours=3,
                echeance_le=date(2027, 1, 20),
                reference_certfr="CERTFR-2026-AVI-9998",
                avis_copie=json.dumps({"cves": cves_2000, "produits": produits_50}),
                avis_copie_le=now,
            )
        )
        s.commit()

    t0 = time.perf_counter()
    with Session(engine) as s:
        acc_v = s.get(Account, acc_id)
        out_vol = edr_propositions.lister_propositions(s, acc_v, tkt_vol_id, scope=GLOBAL, page=1, par_page=50)
    duree_sec = time.perf_counter() - t0
    ok_vol = out_vol.nb_concerne_cve > 0 and len(out_vol.propositions) == 50 and duree_sec < 10.0
    show(
        "mesure PG 19 reel (2 000 CVE + 20k machines / 200k CVE / 200k logiciels)",
        ok_vol,
        f"duree={duree_sec:.3f}s cve={out_vol.nb_concerne_cve} prod={out_vol.nb_a_verifier_produit} "
        f"tronque={out_vol.tronque} motifs={out_vol.motifs_troncature}",
    )

finally:
    with Session(engine) as s_clean:
        if ids_tickets:
            s_clean.exec(delete(TicketCorrectifAppareil).where(col(TicketCorrectifAppareil.ticket_id).in_(ids_tickets)))
            s_clean.exec(delete(TicketCorrectif).where(col(TicketCorrectif.ticket_id).in_(ids_tickets)))
            s_clean.exec(delete(Ticket).where(col(Ticket.id).in_(ids_tickets)))
        if ids_sources:
            mids = list(s_clean.exec(select(EdrMachine.id).where(col(EdrMachine.source_id).in_(ids_sources))).all())
            if mids:
                s_clean.exec(delete(EdrMachineCve).where(col(EdrMachineCve.machine_id).in_(mids)))
                s_clean.exec(delete(EdrMachineLogiciel).where(col(EdrMachineLogiciel.machine_id).in_(mids)))
                s_clean.exec(delete(EdrMachine).where(col(EdrMachine.id).in_(mids)))
            s_clean.exec(delete(EdrSource).where(col(EdrSource.id).in_(ids_sources)))
        if ids_assets:
            s_clean.exec(delete(Asset).where(col(Asset.id).in_(ids_assets)))
        if ids_entites:
            s_clean.exec(delete(Entite).where(col(Entite.id).in_(ids_entites)))
        if nature_creee_id is not None:
            s_clean.exec(delete(TicketNature).where(TicketNature.id == nature_creee_id))
        if compte_cree_id is not None:
            s_clean.exec(delete(Account).where(Account.id == compte_cree_id))
        if comptes_crees_ids:
            s_clean.exec(delete(Account).where(col(Account.id).in_(comptes_crees_ids)))
        if jeton_v1_id is not None:
            s_clean.exec(delete(ApiDelegation).where(ApiDelegation.token_id == jeton_v1_id))
            s_clean.exec(delete(ApiToken).where(ApiToken.id == jeton_v1_id))
        for cle, val in reglages_avant.items():
            if val is None:
                s_clean.execute(text("DELETE FROM settings WHERE key = :k"), {"k": cle})
            else:
                appsettings.put(s_clean, cle, val)
        s_clean.commit()

if fails:
    print(f"ECHEC : {fails} verification(s) en erreur")
    sys.exit(1)
print("SUCCES : tous les essais PG 19 E3a sont verts")
