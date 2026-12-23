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

"""Origine signee de la chaine d'audit, sur PostgreSQL et avec les vraies migrations.

Travaille dans des bases jetables a part (prefixe zz_origine_), jamais dans la base de la pile : installation neuve, mise a
jour depuis 0039 et depuis une base deja chainee, copie restauree, puis chaine videe suivie d'un redemarrage et d'ecritures.
Usage : bash tests/run_all.sh audit_chaine_origine_check
"""
import json
import os
import subprocess
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

URL = make_url(os.environ["DATABASE_URL"])
PREFIXE = "zz_origine_"
BASES = [PREFIXE + nom for nom in ("neuve", "ancienne", "copie")]
fails = 0


def show(nom, ok, detail=""):
    global fails
    fails += not ok
    print(("PASS " if ok else "FAIL ") + nom + (" | " + str(detail)[:300] if detail and not ok else ""))


def administrer(*ordres):
    moteur = create_engine(URL, isolation_level="AUTOCOMMIT")
    with moteur.connect() as c:
        for ordre in ordres:
            c.execute(text(ordre))
    moteur.dispose()


def sql(base, *ordres):
    moteur = create_engine(URL.set(database=base))
    with moteur.begin() as c:
        for ordre in ordres:
            c.execute(text(ordre))
    moteur.dispose()


def lancer(base, *arguments):
    env = {**os.environ, "DATABASE_URL": URL.set(database=base).render_as_string(hide_password=False)}
    return subprocess.run([sys.executable, *arguments], cwd="/app", env=env, capture_output=True, text=True, timeout=120)


def migrer(base, revision="head"):
    res = lancer(base, "-c", f"from alembic import command; from app.db import _alembic_config; command.upgrade(_alembic_config(), {revision!r})")
    show(f"{base} : migration vers {revision}", res.returncode == 0, res.stderr[-300:])


def demarrer_et_ecrire(base):
    """Demarrage de l'API (init_db) puis deux ecritures ordinaires."""
    res = lancer(base, "-c", "from app.db import init_db; init_db(); from app.audit import audit; audit('zz', 'zz_1'); audit('zz', 'zz_2')")
    show(f"{base} : demarrage et ecritures", res.returncode == 0, res.stderr[-300:])


def verifier(nom, base, code, **attendu):
    res = lancer(base, "-m", "app.audit_chaine")
    try:
        rapport = json.loads(res.stdout[res.stdout.index("{"):])
    except ValueError:
        rapport = {"erreur": res.stderr[-300:]}
    show(nom, res.returncode == code and all(rapport.get(c) == v for c, v in attendu.items()), (res.returncode, rapport))


VIDER_COLONNES = "UPDATE audit_log SET chaine_seq = NULL, chaine_precedent = NULL, chaine_empreinte = NULL"
supprimer = [f"DROP DATABASE IF EXISTS {base} WITH (FORCE)" for base in BASES]
neuve, ancienne, copie = BASES
try:
    administrer(*supprimer, f"CREATE DATABASE {neuve}", f"CREATE DATABASE {ancienne}")

    migrer(neuve)
    verifier("installation neuve : origine presente avant toute ecriture", neuve, 0, statut="ok", chainees=1)
    demarrer_et_ecrire(neuve)
    verifier("installation neuve : ok apres ecritures", neuve, 0, statut="ok", chainees=3)

    migrer(ancienne, "0039")
    sql(ancienne, "INSERT INTO audit_log (ts, actor, action) VALUES (now(), 'zz', 'zz_historique'), (now(), 'zz', 'zz_historique')")
    demarrer_et_ecrire(ancienne)
    verifier("mise a jour depuis 0039 : lignes anterieures admises", ancienne, 0, statut="ok", non_chainees_avant=2, chainees=3)
    demarrer_et_ecrire(ancienne)
    verifier("redemarrage : aucune seconde origine", ancienne, 0, statut="ok", chainees=5)

    administrer(f"CREATE DATABASE {copie} TEMPLATE {ancienne}")
    demarrer_et_ecrire(copie)
    verifier("copie complete de la base reprise ailleurs : ok", copie, 0, statut="ok", chainees=7)

    sql(copie, VIDER_COLONNES, "DELETE FROM audit_ancres")
    verifier("chaine videe : rupture", copie, 2, statut="rupture", motif_rupture="origine_absente")
    demarrer_et_ecrire(copie)
    verifier("chaine videe, redemarrage et ecritures : toujours rupture", copie, 2, statut="rupture", motif_rupture="origine_absente")

    sql(ancienne, "DELETE FROM audit_log WHERE chaine_seq = 1")
    demarrer_et_ecrire(ancienne)
    verifier("origine supprimee, redemarrage et ecritures : rupture", ancienne, 2, statut="rupture")

    sql(neuve, "DELETE FROM audit_log")
    demarrer_et_ecrire(neuve)
    verifier("journal supprime, redemarrage et ecritures : rupture", neuve, 2, statut="rupture", motif_rupture="origine_absente")
finally:
    administrer(*supprimer)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
