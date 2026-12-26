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

sys.path.insert(0, "/app")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import audit_chaine, edr_import, edr_socle  # noqa: E402
from app.audit import JournalOccupe  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import EdrMachine, EdrMachineCve, EdrMachineLogiciel, EdrSource, utcnow  # noqa: E402

fails = 0


def show(name: str, ok: bool, detail="") -> None:
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def _csv(lignes: list[str]) -> bytes:
    return ("id_edr;nom_hote;cves;logiciels\n" + "\n".join(lignes) + "\n").encode("utf-8")


sources_creees: list[int] = []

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

finally:
    # Nettoyage des donnees ZZ-TEST-* sans toucher a audit_log
    with Session(engine) as s:
        for src in s.exec(select(EdrSource).where(EdrSource.nom.like("ZZ-TEST-%"))).all():
            s.delete(src)
        s.commit()

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
