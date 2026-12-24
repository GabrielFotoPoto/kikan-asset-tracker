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

"""Concurrence PostgreSQL reelle : purge d'audit par lots pendant des ecritures d'audit paralleles.

Execute par tests/run_all.sh dans le conteneur API de la pile de test (PostgreSQL). Cree une base temporaire
dediee (supprimee a la fin) pour ne pas toucher au journal chaine de la base de test, puis verifie que les
ecritures concurrentes aboutissent toutes, que verifier_chaine reste ok et qu'aucun interblocage n'a lieu.
Affiche la duree maximale de verrou par lot mesuree sur PostgreSQL (information, pas un echec CI sur le timing).
Code de sortie 1 si un test echoue. ASCII uniquement.
"""
import logging
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

os.environ["KIKAN_SIEM_ACTIF"] = "false"
os.environ.setdefault("KIKAN_ENV", "development")

import psycopg2  # noqa: E402
from psycopg2 import sql  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import appsettings, audit_chaine, purge  # noqa: E402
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

nom_db = f"kikan_purge_test_{secrets.token_hex(4)}"
admin = None
engine = None
try:
    admin = psycopg2.connect(host=base_url.host, port=base_url.port or 5432, user=base_url.username,
                             password=base_url.password, dbname="postgres")
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(nom_db)))
    engine = create_engine(base_url.set(database=nom_db), pool_pre_ping=True, pool_size=10, max_overflow=5)
    AuditLog.__table__.create(engine)
    AuditAncre.__table__.create(engine)
    AuditAttente.__table__.create(engine)
    Setting.__table__.create(engine)

    maintenant = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    vieux = maintenant - timedelta(days=300)
    with Session(engine) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        for i in range(5000):
            audit_chaine.ecrire_entree(s, "zz-purge-pg", f"evt_{i + 1}", ts=vieux + timedelta(seconds=i), activation=i == 0)
        s.commit()

    debut = threading.Event()
    original_verrou = audit_chaine.verrouiller_chaine

    def verrou_avec_signal(session):
        original_verrou(session)
        debut.set()

    audit_chaine.verrouiller_chaine = verrou_avec_signal
    erreurs = []
    pendant = {"n": 0}
    purge_active = {"oui": True}
    mesures = []

    class _Capture(logging.Handler):
        def emit(self, record):
            mesures.append(record.getMessage())

    capture = _Capture()
    logger = logging.getLogger("kikan.purge")
    ancien_niveau = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(capture)

    def ecrire_concurrent(idx):
        try:
            if not debut.wait(10.0):
                raise RuntimeError("signal de verrou non recu")
            with Session(engine) as ws:
                for i in range(20):
                    audit_chaine.ecrire_entree(ws, "zz-purge-pg", f"concurrent_{idx}_{i}", ts=maintenant)
                    ws.commit()
                    if purge_active["oui"]:
                        pendant["n"] += 1
                    time.sleep(0.002)
        except Exception as exc:  # noqa: BLE001
            erreurs.append(f"{type(exc).__name__}: {exc}")

    fils = [threading.Thread(target=ecrire_concurrent, args=(i,), daemon=True) for i in range(2)]
    for fil in fils:
        fil.start()
    try:
        with Session(engine) as s:
            resultat = purge.purger_audit(s, "admin", now_utc=maintenant)
            purge_active["oui"] = False
            rapport = audit_chaine.verifier_chaine(s)
            ancres = s.exec(select(AuditAncre)).all()
    finally:
        purge_active["oui"] = False
        for fil in fils:
            fil.join(timeout=30.0)
        audit_chaine.verrouiller_chaine = original_verrou
        logger.removeHandler(capture)
        logger.setLevel(ancien_niveau)

    interblocage = any(fil.is_alive() for fil in fils)
    with Session(engine) as s:
        actions_concurrentes = len([
            ligne for ligne in s.exec(select(AuditLog)).all()
            if (ligne.action or "").startswith("concurrent_")
        ])
        rapport_final = audit_chaine.verifier_chaine(s)
    show("aucun interblocage (2 ecrivains joints en moins de 30 s)", not interblocage)
    show("toutes les ecritures concurrentes ont abouti", not erreurs and actions_concurrentes == 40,
         f"ecritures={actions_concurrentes} erreurs={erreurs[:3]}")
    show("ecritures pendant la purge", pendant["n"] > 0, f"{pendant['n']} ecriture(s) pendant la purge")
    show("purge par lots sur PostgreSQL : 5000 entrees supprimees, 5 ancres",
         resultat.get("supprimees") == 5000 and len(ancres) == 5,
         f"supprimees={resultat.get('supprimees')} ancres={len(ancres)}")
    show("verifier_chaine ok apres purge et ecritures concurrentes",
         rapport.get("statut") == "ok" and rapport_final.get("statut") == "ok",
         f"statut={rapport_final.get('statut')} motif={rapport_final.get('motif_rupture')}")
    attente = None
    detention = None
    for message in mesures:
        trouve_attente = re.search(r"attente max verrou par lot ([0-9.]+) ms", message)
        if trouve_attente:
            attente = float(trouve_attente.group(1))
        trouve_detention = re.search(r"duree max verrou par lot ([0-9.]+) ms", message)
        if trouve_detention:
            detention = float(trouve_detention.group(1))
    show("attente maximale du verrou par lot mesuree sur PostgreSQL (information)",
         attente is not None, f"{attente} ms" if attente is not None else "mesure absente")
    show("duree maximale de detention du verrou par lot mesuree sur PostgreSQL (information, cible < 200 ms)",
         detention is not None, f"{detention} ms" if detention is not None else "mesure absente")
finally:
    if engine is not None:
        engine.dispose()
    if admin is not None:
        try:
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nom_db)))
        finally:
            admin.close()

sys.exit(1 if fails else 0)
