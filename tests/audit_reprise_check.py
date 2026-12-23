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

"""Reprise de la purge du journal d'audit, sur PostgreSQL et par la vraie commande `python -m app.audit_reprise`.

Travaille dans des bases jetables a part (prefixe zz_reprise_), jamais dans la base de la pile : refus, confirmation, deux
reprises simultanees, reprise pendant une purge ou des ecritures, copie restauree et nouvelles alterations.
Usage : bash tests/run_all.sh audit_reprise_check
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

URL = make_url(os.environ["DATABASE_URL"])
BASE, COPIE = "zz_reprise_base", "zz_reprise_copie"
MOTIF = "Rupture constatee pendant un essai fictif"
fails = 0


def show(nom, ok, detail=""):
    global fails
    fails += not ok
    print(("PASS " if ok else "FAIL ") + nom + (" | " + str(detail)[-400:] if detail and not ok else ""))


def administrer(*ordres):
    moteur = create_engine(URL, isolation_level="AUTOCOMMIT")
    with moteur.connect() as c:
        for ordre in ordres:
            c.execute(text(ordre))
    moteur.dispose()


def sql(base, ordre):
    moteur = create_engine(URL.set(database=base))
    with moteur.begin() as c:
        res = c.execute(text(ordre))
        lignes = res.all() if res.returns_rows else []
    moteur.dispose()
    return lignes


def lancer(base, *arguments, saisie=""):
    env = {**os.environ, "DATABASE_URL": URL.set(database=base).render_as_string(hide_password=False)}
    return subprocess.run([sys.executable, *arguments], cwd="/app", env=env, input=saisie, capture_output=True, text=True, timeout=120)


def python(base, code):
    res = lancer(base, "-c", code)
    if res.returncode:
        show("preparation", False, res.stderr)
    return res.stdout


def reprendre(base, *options, compte="zz-info", motif=MOTIF, saisie=""):
    return lancer(base, "-m", "app.audit_reprise", "--compte", compte, "--motif", motif, *options, saisie=saisie)


def controler(base):
    res = lancer(base, "-m", "app.audit_chaine")
    rapport = json.loads(res.stdout[res.stdout.index("{"):])
    return res.returncode, rapport["motif_rupture"], rapport["reprises"]


def purger(base):
    sortie = python(base, """
import json
from sqlmodel import Session
from app import purge
from app.db import engine
with Session(engine) as s:
    r = purge.purger_audit(s, "zz-test")
print("RESULTAT" + json.dumps([r["supprimees"], r["purge_chaine_suspendue"]]))
""")
    return json.loads(sortie.split("RESULTAT")[-1])


def nombre(base):
    return sql(base, "SELECT count(*) FROM audit_log")[0][0]


def copier():
    administrer(f"DROP DATABASE IF EXISTS {COPIE} WITH (FORCE)", f"CREATE DATABASE {COPIE} TEMPLATE {BASE}")


PREPARER = """
from datetime import timedelta
from alembic import command
from sqlmodel import Session
from app import appsettings, audit_chaine, purge
from app.db import _alembic_config, engine
from app.models import Account, Role, utcnow
command.upgrade(_alembic_config(), "head")
with Session(engine) as s:
    appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
    for nom, role, actif in (("zz-info", Role.informatique, True), ("zz-inactif", Role.informatique, False), ("zz-rh", Role.rh, True),
                             ("zz-lecture", Role.lecture, True), ("zz-demandeur", Role.demandeur, True)):
        s.add(Account(username=nom, password_hash="x", role=role, actif=actif))
    for jours in [300] * 1500 + [5] * 10:
        audit_chaine.ecrire_entree(s, "zz-test", "zz_action", ts=utcnow() - timedelta(days=jours))
    s.commit()
"""
ECRIRE = "from app.audit import audit\nfor i in range({}): audit('zz-test', 'zz_ecriture')"
SUPPRIMER = [f"DROP DATABASE IF EXISTS {base} WITH (FORCE)" for base in (BASE, COPIE)]
PREMIER_RECENT = "(SELECT min(id) FROM audit_log WHERE action = 'zz_action' AND ts > now() - interval '30 days')"
DERNIER = "(SELECT max(id) FROM audit_log)"
ALTERATIONS = {
    "contenu modifie": f"UPDATE audit_log SET detail = 'zz' WHERE id = {PREMIER_RECENT}",
    "date modifiee": f"UPDATE audit_log SET ts = ts - interval '1 day' WHERE id = {PREMIER_RECENT}",
    "ligne ajoutee": "INSERT INTO audit_log (id, ts, actor, action) VALUES (0, now(), 'zz', 'zz')",
    "ligne echangee": f"WITH retiree AS (DELETE FROM audit_log WHERE id = {PREMIER_RECENT} RETURNING id) "
                      f"UPDATE audit_log SET id = -1 FROM retiree WHERE audit_log.id = {DERNIER}",
}
try:
    administrer(*SUPPRIMER, f"CREATE DATABASE {BASE}")
    python(BASE, PREPARER)
    show("journal sain : reprise refusee", (reprendre(BASE, "--oui").returncode, controler(BASE)) == (1, (0, None, 0)))
    sql(BASE, "UPDATE audit_log SET detail = 'zz' WHERE chaine_seq = 700")
    show("journal modifie : la purge se suspend et garde la ligne", purger(BASE) == [0, True] and controler(BASE)[0] == 2)

    avant = nombre(BASE)
    refus = [reprendre(BASE, "--oui", compte=c) for c in ("zz-absent", "zz-inactif", "zz-rh", "zz-lecture", "zz-demandeur")]
    show("compte absent, inactif ou d'un autre role : meme refus", {(r.returncode, r.stderr) for r in refus} == {(1, refus[0].stderr)}, refus)
    refus = [reprendre(BASE, "--oui", motif=m) for m in ("", "court", "motif sur\ndeux lignes", "x" * 201)]
    show("motif vide, trop court, trop long ou sur deux lignes : refus", all(r.returncode == 1 for r in refus), refus)
    refus = [reprendre(BASE), reprendre(BASE, saisie="oui\n")]
    show("sans confirmation explicite : refus", all(r.returncode == 1 for r in refus), refus)
    moteur = create_engine(URL.set(database=BASE))
    with moteur.connect() as c:
        c.execute(text("SELECT pg_advisory_lock(4100842)"))
        show("purge en cours : reprise refusee", reprendre(BASE, "--oui").returncode == 1)
    moteur.dispose()
    show("aucun refus n'ecrit au journal", nombre(BASE) == avant)

    with ThreadPoolExecutor(5) as taches:
        ecritures = [taches.submit(lancer, BASE, "-c", ECRIRE.format(150)) for _ in range(2)]
        reprises = [taches.submit(reprendre, BASE, saisie="REPRENDRE\n") for _ in range(3)]
        codes = sorted(r.result().returncode for r in reprises)
        show("ecritures simultanees : aucune erreur", all(e.result().returncode == 0 for e in ecritures))
    show("trois reprises simultanees : une seule enregistree",
         codes == [0, 1, 1] and sql(BASE, "SELECT count(*) FROM audit_log WHERE action = 'audit_chaine_reprise'")[0][0] == 1, codes)
    show("aucune ecriture perdue", nombre(BASE) == avant + 301, nombre(BASE) - avant)
    show("rupture reconnue, code 3", controler(BASE) == (3, "rupture_reconnue", 1), controler(BASE))

    copier()
    show("copie restauree avant purge : meme etat", controler(COPIE) == (3, "rupture_reconnue", 1))
    show("la purge repart par lots", purger(BASE) == [1500, False] and controler(BASE) == (3, "rupture_reconnue", 1), controler(BASE))
    for nom, ordre in ALTERATIONS.items():
        copier()
        sql(COPIE, ordre)
        show(f"apres purge, {nom} : rupture et purge suspendue", controler(COPIE)[0] == 2 and purger(COPIE) == [0, True], controler(COPIE))
    for date in ("20000-01-01", "0044-03-15 BC", "infinity"):
        copier()
        sql(COPIE, f"UPDATE audit_log SET ts = '{date}' WHERE id = {PREMIER_RECENT}")
        show(f"date {date} : rupture sans erreur, purge suspendue, ecriture possible",
             controler(COPIE)[0] == 2 and purger(COPIE) == [0, True] and lancer(COPIE, "-c", ECRIRE.format(1)).returncode == 0, controler(COPIE))
    copier()
    sql(COPIE, "DELETE FROM audit_log WHERE action <> 'audit_chaine_reprise'")
    sql(COPIE, "UPDATE audit_log SET ts = '20000-01-01'")
    show("date illisible sur la trace de reprise : purge suspendue et ecritures possibles",
         purger(COPIE) == [0, True] and lancer(COPIE, "-c", ECRIRE.format(1)).returncode == 0 and controler(COPIE)[0] == 2)
finally:
    administrer(*SUPPRIMER)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
