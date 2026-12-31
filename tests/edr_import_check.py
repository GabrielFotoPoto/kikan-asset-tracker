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
"""Essais PostgreSQL 19 reels du lot E2a (concurrence, verrous, journal occupe 503).

Lance dans le conteneur API d'une pile isolee (jamais kikan ni prod) :
  docker exec -i <api> python - < tests/edr_import_check.py

Verifie :
1. Import CSV croise avec purger_disparues : ni 40P01, ni 500, ni cliche a moitie ecrit.
2. Deux imports simultanes : un reussit, l'autre recoit 409, ni 40P01 ni 500.
3. Suppression de source croisee avec un import : ni 40P01, ni 500, etat coherent.
4. Journal d'audit occupe (VERROU_CHAINE tenu) : 503 et rollback complet.
Nettoie toutes les donnees ZZ-TEST-* sans toucher a audit_log. ASCII strict.
"""
from datetime import timedelta
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, "/app")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402
from starlette.requests import Request  # noqa: E402

from app import appsettings, audit_chaine, edr_import, edr_socle  # noqa: E402
from app.audit import JournalOccupe, audit_scelle  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, AuditLog, EdrMachine, EdrMachineCve, EdrMachineLogiciel, EdrSource, Setting, utcnow  # noqa: E402
from app.routers import api_v1, edr as edr_router  # noqa: E402

fails = 0


def show(name: str, ok: bool, detail="") -> None:
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def _csv(lignes: list[str]) -> bytes:
    return ("id_edr;nom_hote;cves;logiciels\n" + "\n".join(lignes) + "\n").encode("utf-8")


def _fake_request() -> Request:
    scope = {
        "type": "http",
        "method": "PUT",
        "path": "/edr/reglages",
        "headers": [],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
        "scheme": "http",
    }
    return Request(scope)


sources_creees: list[int] = []
reglages_edr_avant: dict[str, str | None] = {}
with Session(engine) as s_init:
    for cle in edr_socle.CLES_REGLAGES:
        reglages_edr_avant[cle] = appsettings.get(s_init, cle)

try:
    # 1. Import CSV croise avec la purge (purger_disparues)
    csv_init = _csv([
        "ZZ-TEST-PG-01;ZZ-TEST-PC-01;CVE-2026-90001;Outil A|1.0|Ed",
        "ZZ-TEST-PG-02;ZZ-TEST-PC-02;CVE-2026-90002;Outil B|1.0|Ed",
        "ZZ-TEST-PG-03;ZZ-TEST-PC-03;CVE-2026-90003;Outil C|1.0|Ed",
    ])
    with Session(engine) as s:
        dem = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-CROISE")
        ap = edr_import.apercu(s, csv_init, dem)
        dem_v = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-CROISE", attendu=ap["empreinte"])
        res = edr_import.importer(s, csv_init, dem_v, "zz-test-pg")
        src1_id = res["source"]["id"]
        sources_creees.append(src1_id)

        # Marquer PG-03 comme disparue ancienne (60 jours) pour qu'elle soit eligible a la purge
        m3 = s.exec(select(EdrMachine).where(EdrMachine.source_id == src1_id, EdrMachine.id_edr == "ZZ-TEST-PG-03")).one()
        m3.disparue_le = utcnow() - timedelta(days=60)
        s.add(m3)
        s.commit()

    csv_maj = _csv([
        "ZZ-TEST-PG-01;ZZ-TEST-PC-01-MAJ;CVE-2026-90011;Outil A|2.0|Ed",
        "ZZ-TEST-PG-02;ZZ-TEST-PC-02-MAJ;CVE-2026-90012;Outil B|2.0|Ed",
    ])
    with Session(engine) as s:
        ap_maj = edr_import.apercu(s, csv_maj, edr_import.DemandeImportEdr(source_id=src1_id))

    barriere = threading.Barrier(2)
    res_croise = {"import": None, "purge": None}

    def _run_import():
        try:
            barriere.wait(timeout=5)
            with Session(engine) as s_i:
                dem_i = edr_import.DemandeImportEdr(source_id=src1_id, attendu=ap_maj["empreinte"])
                edr_import.importer(s_i, csv_maj, dem_i, "zz-test-pg")
            res_croise["import"] = "ok"
        except HTTPException as exc:
            res_croise["import"] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_croise["import"] = f"err:{type(exc).__name__}:{exc}"

    def _run_purge():
        try:
            barriere.wait(timeout=5)
            with Session(engine) as s_p:
                n = edr_socle.purger_disparues(s_p, utcnow())
            res_croise["purge"] = f"ok:{n}"
        except Exception as exc:  # noqa: BLE001
            res_croise["purge"] = f"err:{type(exc).__name__}:{exc}"

    t1 = threading.Thread(target=_run_import)
    t2 = threading.Thread(target=_run_purge)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    ok_croise = (
        res_croise["import"] in ("ok", "http:409")
        and isinstance(res_croise["purge"], str)
        and res_croise["purge"].startswith("ok:")
    )
    show("import croise avec purger_disparues : 0 deadlock 40P01, 0 erreur 500", ok_croise, res_croise)

    # 2. Deux imports simultanes sur la meme source avec la meme empreinte
    csv_sim = _csv([
        "ZZ-TEST-PG-01;ZZ-TEST-PC-01-SIM;CVE-2026-90021;Outil A|3.0|Ed",
        "ZZ-TEST-PG-02;ZZ-TEST-PC-02-SIM;CVE-2026-90022;Outil B|3.0|Ed",
    ])
    with Session(engine) as s:
        ap_sim = edr_import.apercu(s, csv_sim, edr_import.DemandeImportEdr(source_id=src1_id))

    bar2 = threading.Barrier(2)
    res_sim = [None, None]

    def _worker_sim(idx: int):
        try:
            bar2.wait(timeout=5)
            with Session(engine) as s_w:
                dem_w = edr_import.DemandeImportEdr(source_id=src1_id, attendu=ap_sim["empreinte"])
                edr_import.importer(s_w, csv_sim, dem_w, f"zz-test-pg-{idx}")
            res_sim[idx] = "ok"
        except HTTPException as exc:
            res_sim[idx] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_sim[idx] = f"err:{type(exc).__name__}:{exc}"

    ta = threading.Thread(target=_worker_sim, args=(0,))
    tb = threading.Thread(target=_worker_sim, args=(1,))
    ta.start()
    tb.start()
    ta.join(timeout=15)
    tb.join(timeout=15)

    show(
        "deux imports simultanes : 1 ok + 1 409 (empreinte perimee), 0 deadlock 40P01",
        sorted(res_sim) == ["http:409", "ok"],
        res_sim,
    )

    with Session(engine) as s:
        cves_count = len(
            s.exec(
                select(EdrMachineCve)
                .join(EdrMachine, EdrMachine.id == EdrMachineCve.machine_id)
                .where(EdrMachine.source_id == src1_id)
            ).all()
        )
        show("cliche complet et coherent apres imports simultanes (2 CVE)", cves_count == 2, cves_count)

    # 3. Suppression de source croisee avec un import simultane
    csv_del = _csv([
        "ZZ-TEST-PG-01;ZZ-TEST-PC-01-DEL;CVE-2026-90031;Outil A|4.0|Ed",
        "ZZ-TEST-PG-02;ZZ-TEST-PC-02-DEL;CVE-2026-90032;Outil B|4.0|Ed",
    ])
    with Session(engine) as s:
        ap_del = edr_import.apercu(s, csv_del, edr_import.DemandeImportEdr(source_id=src1_id))

    bar3 = threading.Barrier(2)
    res_del = {"import": None, "delete": None}

    def _run_imp_del():
        try:
            bar3.wait(timeout=5)
            with Session(engine) as s_i:
                dem_i = edr_import.DemandeImportEdr(source_id=src1_id, attendu=ap_del["empreinte"])
                edr_import.importer(s_i, csv_del, dem_i, "zz-test-pg-imp")
            res_del["import"] = "ok"
        except HTTPException as exc:
            res_del["import"] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_del["import"] = f"err:{type(exc).__name__}:{exc}"

    def _run_delete():
        try:
            bar3.wait(timeout=5)
            with Session(engine) as s_d:
                n = edr_import.supprimer_source(s_d, src1_id, "zz-test-pg-del")
            res_del["delete"] = f"ok:{n}"
        except HTTPException as exc:
            res_del["delete"] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_del["delete"] = f"err:{type(exc).__name__}:{exc}"

    tc = threading.Thread(target=_run_imp_del)
    td = threading.Thread(target=_run_delete)
    tc.start()
    td.start()
    tc.join(timeout=15)
    td.join(timeout=15)

    ok_del = (
        res_del["import"] in ("ok", "http:404")
        and isinstance(res_del["delete"], str)
        and res_del["delete"].startswith("ok:")
    )
    with Session(engine) as s:
        src_rest = s.get(EdrSource, src1_id)
        mach_rest = s.exec(select(EdrMachine).where(EdrMachine.source_id == src1_id)).all()
    show(
        "suppression de source croisee avec import : 0 deadlock 40P01, source et machines effacees",
        ok_del and src_rest is None and len(mach_rest) == 0,
        (res_del, src_rest is None, len(mach_rest)),
    )

    # 4. Journal occupe sur PostgreSQL reel (VERROU_CHAINE tenu -> 503 et rollback complet)
    csv_503 = _csv(["ZZ-TEST-503-01;ZZ-TEST-PC-503;CVE-2026-90503;Outil 503|1.0|Ed"])
    with Session(engine) as s:
        ap_503 = edr_import.apercu(s, csv_503, edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-503"))

    ev_lock = threading.Event()
    ev_fin = threading.Event()

    def _tenir_journal():
        with Session(engine) as s_lock:
            s_lock.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
            ev_lock.set()
            ev_fin.wait(timeout=10)
            s_lock.rollback()

    tl = threading.Thread(target=_tenir_journal, daemon=True)
    tl.start()
    ev_lock.wait(timeout=5)
    code_503 = None
    try:
        with Session(engine) as s:
            dem_503 = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-503", attendu=ap_503["empreinte"])
            edr_import.importer(s, csv_503, dem_503, "zz-test-pg-503")
    except JournalOccupe as exc:
        code_503 = exc.status_code
    finally:
        ev_fin.set()
        tl.join(timeout=5)

    with Session(engine) as s:
        src_503 = s.exec(select(EdrSource).where(EdrSource.nom == "ZZ-TEST-PG-503")).first()
    show("journal occupe PG reel : 503 et rollback complet", code_503 == 503 and src_503 is None, (code_503, src_503))

    # 5. Deux enregistrements simultanes des reglages EDR sur PostgreSQL 19 reel
    # 5a. Deux PUT /edr/reglages simultanes (30 -> 45 et 30 -> 60) : traces sequentielles sans doublon '30 ->'
    fake_account = Account(id=1, username="zz-test-pg-reg", role="informatique", active=True)
    with Session(engine) as s:
        edr_socle.enregistrer_reglages(s, {"conservation_jours": 30})
        s.commit()
        max_audit_id = s.exec(select(func.max(AuditLog.id))).one() or 0

    bar_reg = threading.Barrier(2)
    res_reg = [None, None]

    def _ecrire_reglage(idx: int, jours: int):
        try:
            bar_reg.wait(timeout=5)
            with Session(engine) as s_r:
                edr_router.modifier_reglages_edr(
                    _fake_request(),
                    edr_router.ReglagesEdrInterneIn(conservation_jours=jours),
                    account=fake_account,
                    session=s_r,
                )
            res_reg[idx] = "ok"
        except HTTPException as exc:
            res_reg[idx] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_reg[idx] = f"err:{type(exc).__name__}:{exc}"

    tr1 = threading.Thread(target=_ecrire_reglage, args=(0, 45))
    tr2 = threading.Thread(target=_ecrire_reglage, args=(1, 60))
    tr1.start()
    tr2.start()
    tr1.join(timeout=15)
    tr2.join(timeout=15)

    with Session(engine) as s:
        logs_reg = list(
            s.exec(
                select(AuditLog)
                .where(AuditLog.id > max_audit_id, AuditLog.action == "edr_reglages")
                .order_by(AuditLog.id)
            ).all()
        )
    details_reg = [lg.detail for lg in logs_reg]
    ok_reg_seq = (
        (res_reg == ["ok", "ok"] and details_reg == ["conservation_jours : 30 -> 45", "conservation_jours : 45 -> 60"])
        or (res_reg == ["http:409", "ok"] and details_reg == ["conservation_jours : 30 -> 60"])
    )
    show(
        "concurrence PG reglages EDR (30 -> 45/60) : traces sequentielles sans doublon '30 ->'",
        ok_reg_seq,
        (res_reg, details_reg),
    )

    # 5b. Hausse ecran (30 -> 60) croisee avec /v1 (45) : sous verrou, /v1 relit 60 et refuse la baisse en 422
    with Session(engine) as s:
        edr_socle.enregistrer_reglages(s, {"conservation_jours": 30})
        s.commit()

    ev_reg_lock = threading.Event()
    res_v1_conc = {"ecran": None, "v1": None}

    class _FakeAuthV1:
        actor = "zz-test-pg-v1"
        scope = SimpleNamespace(globale=True)
        token = SimpleNamespace(portee_globale=True, confirmation_requise=False)

        def need(self, droit: str) -> None:
            return None

    def _ecran_monte_60():
        try:
            with Session(engine) as s_e:
                appsettings.verrouiller(s_e, edr_socle.CLES_REGLAGES)
                ev_reg_lock.set()
                time.sleep(0.2)
                avant_e = edr_socle.lire_reglages(s_e)
                apres_e = edr_socle.enregistrer_reglages(s_e, {"conservation_jours": 60})
                det_e = edr_import.detail_reglages(avant_e, apres_e)
                if det_e:
                    audit_scelle(s_e, "zz-test-pg-reg", "edr_reglages", target="edr/reglages", detail=det_e)
                s_e.commit()
            res_v1_conc["ecran"] = "ok"
        except Exception as exc:  # noqa: BLE001
            res_v1_conc["ecran"] = f"err:{type(exc).__name__}:{exc}"

    def _v1_tente_45():
        ev_reg_lock.wait(timeout=5)
        try:
            with Session(engine) as s_v:
                api_v1.put_reglages_edr_v1(
                    _fake_request(),
                    edr_import.ReglagesEdrIn(conservation_jours=45),
                    dry_run=False,
                    auth=_FakeAuthV1(),
                    session=s_v,
                )
            res_v1_conc["v1"] = "ok"
        except HTTPException as exc:
            res_v1_conc["v1"] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_v1_conc["v1"] = f"err:{type(exc).__name__}:{exc}"

    tv1 = threading.Thread(target=_ecran_monte_60)
    tv2 = threading.Thread(target=_v1_tente_45)
    tv1.start()
    tv2.start()
    tv1.join(timeout=15)
    tv2.join(timeout=15)

    with Session(engine) as s:
        cons_finale = edr_socle.conservation_jours(s)
    show(
        "concurrence PG hausse ecran (30 -> 60) vs /v1 (45) : /v1 refuse en 422 et conservation reste 60",
        res_v1_conc == {"ecran": "ok", "v1": "http:422"} and cons_finale == 60,
        (res_v1_conc, cons_finale),
    )

    # 5c. Aucune cle EDR en base : deux PUT simultanes des reglages -> traces qui s'enchainent
    with Session(engine) as s:
        for cle in edr_socle.CLES_REGLAGES:
            row = s.get(Setting, cle)
            if row is not None:
                s.delete(row)
        s.commit()
        max_audit_id_vide = s.exec(select(func.max(AuditLog.id))).one() or 0

    bar_vide = threading.Barrier(2)
    res_vide = [None, None]

    def _ecrire_reglage_vide(idx: int, jours: int):
        try:
            bar_vide.wait(timeout=5)
            with Session(engine) as s_r:
                edr_router.modifier_reglages_edr(
                    _fake_request(),
                    edr_router.ReglagesEdrInterneIn(conservation_jours=jours),
                    account=fake_account,
                    session=s_r,
                )
            res_vide[idx] = "ok"
        except HTTPException as exc:
            res_vide[idx] = f"http:{exc.status_code}"
        except Exception as exc:  # noqa: BLE001
            res_vide[idx] = f"err:{type(exc).__name__}:{exc}"

    tv_a = threading.Thread(target=_ecrire_reglage_vide, args=(0, 45))
    tv_b = threading.Thread(target=_ecrire_reglage_vide, args=(1, 60))
    tv_a.start()
    tv_b.start()
    tv_a.join(timeout=15)
    tv_b.join(timeout=15)

    with Session(engine) as s:
        logs_vide = list(
            s.exec(
                select(AuditLog)
                .where(AuditLog.id > max_audit_id_vide, AuditLog.action == "edr_reglages")
                .order_by(AuditLog.id)
            ).all()
        )
    details_vide = [lg.detail for lg in logs_vide]
    ok_vide_seq = (
        (res_vide == ["ok", "ok"] and details_vide == ["conservation_jours : 30 -> 45", "conservation_jours : 45 -> 60"])
        or (res_vide == ["http:409", "ok"] and details_vide == ["conservation_jours : 30 -> 60"])
    )
    show(
        "concurrence PG reglages EDR sans cle initiale : deux PUT simultanes s'enchainent",
        ok_vide_seq,
        (res_vide, details_vide),
    )

    # 6. Plus de 1 000 nouvelles machines (1 200, 2 lots internes) : correspondance exacte id_edr -> CVE / logiciel
    nb_ord = 1200
    lignes_ord = [
        f"ZZ-TEST-ORD-{i:04d};ZZ-TEST-PC-ORD-{i:04d};CVE-2026-{40000 + i};LogicielOrd{i:04d}|1.0|EdOrd{i:04d}"
        for i in range(1, nb_ord + 1)
    ]
    csv_ord = _csv(lignes_ord)
    with Session(engine) as s:
        ap_ord = edr_import.apercu(s, csv_ord, edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-ORDRE"))
        dem_ord = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-ORDRE", attendu=ap_ord["empreinte"])
        res_ord = edr_import.importer(s, csv_ord, dem_ord, "zz-test-pg-ord")
        src_ord_id = res_ord["source"]["id"]
        sources_creees.append(src_ord_id)

    with Session(engine) as s:
        machines_ord = s.exec(select(EdrMachine).where(EdrMachine.source_id == src_ord_id)).all()
        id_vers_edr = {m.id: m.id_edr for m in machines_ord}
        cves_par_edr: dict[str, list[str]] = {m.id_edr: [] for m in machines_ord}
        for mid, cve_id in s.exec(
            select(EdrMachineCve.machine_id, EdrMachineCve.cve_id)
            .join(EdrMachine, EdrMachine.id == EdrMachineCve.machine_id)
            .where(EdrMachine.source_id == src_ord_id)
        ).all():
            cves_par_edr[id_vers_edr[mid]].append(cve_id)
        logs_par_edr: dict[str, list[tuple[str, str, str]]] = {m.id_edr: [] for m in machines_ord}
        for mid, prod, ver, ed in s.exec(
            select(
                EdrMachineLogiciel.machine_id,
                EdrMachineLogiciel.produit,
                EdrMachineLogiciel.version,
                EdrMachineLogiciel.editeur,
            )
            .join(EdrMachine, EdrMachine.id == EdrMachineLogiciel.machine_id)
            .where(EdrMachine.source_id == src_ord_id)
        ).all():
            logs_par_edr[id_vers_edr[mid]].append((prod, ver, ed))

    ecarts_ord = 0
    for i in range(1, nb_ord + 1):
        cle_m = f"ZZ-TEST-ORD-{i:04d}"
        if cves_par_edr.get(cle_m) != [f"CVE-2026-{40000 + i}"]:
            ecarts_ord += 1
        if logs_par_edr.get(cle_m) != [(f"LogicielOrd{i:04d}", "1.0", f"EdOrd{i:04d}")]:
            ecarts_ord += 1
    show(
        f"import > 1 000 nouvelles machines ({nb_ord}) : chaque id_edr porte exactement sa CVE et son logiciel",
        len(machines_ord) == nb_ord and ecarts_ord == 0,
        f"machines={len(machines_ord)}, ecarts={ecarts_ord}",
    )

    # 8. synchro_en_cours() sur PostgreSQL reel : lecture pg_locks sans prendre de verrou (lot E4a)
    from app import edr_sync
    from app.depot_verrou import verrou_unique

    avant_verrou = edr_sync.synchro_en_cours()
    pendant_verrou = None
    second_pris = None
    with verrou_unique(edr_sync.VERROU_SYNC_API) as pris:
        if pris:
            pendant_verrou = edr_sync.synchro_en_cours()
            with verrou_unique(edr_sync.VERROU_SYNC_API) as pris2:
                second_pris = pris2
    apres_verrou = edr_sync.synchro_en_cours()
    show(
        "synchro_en_cours() PostgreSQL reel via pg_locks sans prise de verrou",
        avant_verrou is False and pendant_verrou is True and second_pris is False and apres_verrou is False,
        (avant_verrou, pendant_verrou, second_pris, apres_verrou),
    )

    # 9. Source coupee et non lue : purge reelle (SKIP LOCKED sur sous-requete, trace dans la meme transaction)
    with Session(engine) as s:
        dem = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-COUPEE")
        contenu = _csv(["ZZ-TEST-PG-C1;ZZ-TEST-PC-C1;CVE-2026-90021;Outil C|1.0|Ed"])
        ap = edr_import.apercu(s, contenu, dem)
        dem = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-PG-COUPEE", attendu=ap["empreinte"])
        src_id = edr_import.importer(s, contenu, dem, "zz-test-pg")["source"]["id"]
        sources_creees.append(src_id)
        src = s.get(EdrSource, src_id)
        src.derniere_lecture_le = utcnow() - timedelta(days=60)
        s.add(src)
        edr_socle.enregistrer_reglages(s, {"actif": True, "mode": "csv"})
        s.commit()
        edr_import.purger_sources_non_lues(s, utcnow())
        restantes_actives = s.exec(select(func.count()).select_from(EdrMachine).where(EdrMachine.source_id == src_id)).one()
        edr_socle.enregistrer_reglages(s, {"actif": False})
        s.commit()
        juste_coupee = edr_import.purger_sources_non_lues(s, utcnow())
        # La coupure est vieillie, sans avancer l'horloge : les autres sources de la base ne deviennent pas purgeables.
        appsettings.put(s, edr_socle.CLE_COUPURE_LE, (utcnow() - timedelta(days=31)).isoformat())
        s.commit()
        effacees = edr_import.purger_sources_non_lues(s, utcnow())
        restantes = s.exec(select(func.count()).select_from(EdrMachine).where(EdrMachine.source_id == src_id)).one()
    show(
        "source coupee non lue : delai depuis la coupure, puis machines effacees ; source active conservee",
        restantes_actives == 1 and juste_coupee == 0 and effacees >= 1 and restantes == 0,
        (restantes_actives, juste_coupee, effacees, restantes),
    )

finally:
    # Nettoyage des donnees ZZ-TEST-* et restauration des reglages EDR sans toucher a audit_log
    with Session(engine) as s:
        for src in s.exec(select(EdrSource).where(EdrSource.nom.like("ZZ-TEST-%"))).all():
            s.delete(src)
        for cle, val_avant in reglages_edr_avant.items():
            row = s.get(Setting, cle)
            if val_avant is None:
                if row is not None:
                    s.delete(row)
            else:
                appsettings.put(s, cle, val_avant)
        s.commit()

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
