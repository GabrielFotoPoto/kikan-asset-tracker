# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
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

"""Purge planifiee du journal d'audit (L3) sur PostgreSQL reel : acteur systeme, verrou partage avec la purge
manuelle, retention illimitee sans purge. Base temporaire dediee, supprimee a la fin. ASCII uniquement."""
import json
import os
import secrets
import sys
from datetime import datetime, timedelta

os.environ["KIKAN_SIEM_ACTIF"] = "false"
os.environ.setdefault("KIKAN_ENV", "development")

import psycopg2  # noqa: E402
from psycopg2 import sql  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import appsettings, audit_chaine, depot_verrou, purge  # noqa: E402
from app.models import AuditAncre, AuditAttente, AuditLog, Setting  # noqa: E402

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" | {str(detail)[:300]}" if detail else ""), flush=True)


base_url = make_url(os.environ.get("DATABASE_URL", ""))
if not base_url.drivername.startswith("postgresql"):
    sys.exit("ARRET : PostgreSQL requis (DATABASE_URL non PostgreSQL)")
if base_url.password is None:
    sys.exit("ARRET : mot de passe PostgreSQL absent de DATABASE_URL")

nom_db = f"kikan_purge_planifiee_{secrets.token_hex(4)}"
admin = psycopg2.connect(host=base_url.host, port=base_url.port or 5432, user=base_url.username,
                         password=base_url.password, dbname="postgres")
admin.autocommit = True
engine = None
try:
    with admin.cursor() as cur:
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(nom_db)))
    engine = create_engine(base_url.set(database=nom_db), pool_pre_ping=True)
    AuditLog.__table__.create(engine)
    AuditAncre.__table__.create(engine)
    AuditAttente.__table__.create(engine)
    Setting.__table__.create(engine)
    due = datetime(2026, 12, 2, 3, 0, 0)  # 04:00 Europe/Paris
    vieux = due - timedelta(days=300)
    with Session(engine) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        purge.regler_planification(s, True)
        s.commit()
        for i in range(8):
            audit_chaine.ecrire_entree(s, "admin", f"evt_{i + 1}", ts=vieux + timedelta(seconds=i), activation=i == 0)
        s.commit()
        etat_avant = purge.etat_purge_audit(s, now=due)
        show("etat : prochaine execution aujourd'hui 03:00 locale tant que le marqueur du jour est absent",
             etat_avant["prochaine_execution"] == "2026-12-02T02:00:00" and etat_avant["derniere_execution"] is None,
             etat_avant)

    with depot_verrou.verrou_unique(purge.VERROU_PURGE_AUDIT) as pris:
        show("verrou de purge pris pour simuler une execution concurrente", pris)
        with Session(engine) as s:
            montre = purge.purger_audit_planifie(s, now=due)
            show("purge planifiee suspendue quand une purge tient le verrou", montre is None, montre)
            statut_manuel = None
            detail_manuel = None
            try:
                purge.lancer_purge_audit(s, "admin_zz", now_utc=due)
            except HTTPException as exc:
                statut_manuel = exc.status_code
                detail_manuel = exc.detail
            show("purge manuelle refusee en 409 quand une purge tient le verrou", statut_manuel == 409, detail_manuel)
            show("aucune entree supprimee pendant le chevauchement", len(s.exec(select(AuditLog)).all()) == 8)

    with Session(engine) as s:
        res = purge.purger_audit_planifie(s, now=due)
        show("purge planifiee executee apres liberation du verrou", res and res["executee"] is True
             and res["purge"]["supprimees"] == 8, res)
        traces = s.exec(select(AuditLog).where(AuditLog.action == "audit_purge")).all()
        show("trace audit_purge avec l'acteur systeme", len(traces) == 1 and traces[0].actor == "systeme",
             [t.actor for t in traces])
        show("chaine ok apres la purge planifiee", audit_chaine.verifier_chaine(s)["statut"] == "ok")
        show("deuxieme passage le meme jour sans effet", purge.purger_audit_planifie(s, now=due) is None)
        etat = purge.etat_purge_audit(s, now=due)
        show("etat : derniere execution planifiee, 8 lignes, prochaine execution 03:00 locale",
             etat == {
                 "planification_active": True, "retention_audit_mois": 6, "purge_audit_heure": 3,
                 "derniere_execution": {"date": due.isoformat(timespec="seconds"), "mode": "planifiee",
                                        "lignes_purgees": 8, "issue": "ok", "motif": None},
                 "prochaine_execution": "2026-12-03T02:00:00",
             }, etat)
        show("etat : aucune donnee personnelle ni acteur",
             "systeme" not in str(etat) and "admin" not in str(etat), etat)

    with Session(engine) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "0")
        appsettings.put(s, purge.CLE_DERNIER_JOUR, "2026-12-01")
        s.commit()
        avant = len(s.exec(select(AuditLog)).all())
        res0 = purge.purger_audit_planifie(s, now=due)
        apres = len(s.exec(select(AuditLog)).all())
        show("retention 0 : aucune purge, motif retention_illimitee",
             res0 == {"executee": False, "motif": "retention_illimitee"} and apres == avant, res0)
        etat0 = purge.etat_purge_audit(s, now=due)
        show("etat : derniere execution planifiee sans effet (retention illimitee)",
             etat0["derniere_execution"] == {"date": due.isoformat(timespec="seconds"), "mode": "planifiee",
                                             "lignes_purgees": 0, "issue": "illimitee",
                                             "motif": "retention_illimitee"}
             and etat0["prochaine_execution"] is None, etat0)
        appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, json.dumps({
            "date": "2026-12-02T03:00:00 texte libre", "mode": "planifiee", "lignes_purgees": 4,
            "issue": "ok", "motif": None,
        }))
        s.commit()
        etat_date = purge.etat_purge_audit(s, now=due)
        show("etat PG : date corrompue neutralisee sans exposer de texte libre",
             etat_date["derniere_execution"] is None and "texte libre" not in json.dumps(etat_date), etat_date)
        appsettings.put(s, purge.CLE_DERNIERE_EXECUTION, json.dumps({
            "date": due.isoformat(timespec="seconds"), "mode": "planifiee", "lignes_purgees": 4,
            "issue": "ok", "motif": ["garde_syslog"],
        }))
        s.commit()
        etat_motif = purge.etat_purge_audit(s, now=due)
        show("etat PG : motif liste neutralise a None sans 500",
             etat_motif["derniere_execution"] is not None and etat_motif["derniere_execution"]["motif"] is None,
             etat_motif)
finally:
    if engine is not None:
        engine.dispose()
    with admin.cursor() as cur:
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nom_db)))
    admin.close()

sys.exit(1 if fails else 0)
