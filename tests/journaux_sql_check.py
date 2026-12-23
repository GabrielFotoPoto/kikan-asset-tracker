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

"""Erreurs de PostgreSQL : les journaux gardent le type, le SQLSTATE et la contrainte, jamais la valeur refusee.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/journaux_sql_check.py

Vraies erreurs sur la base de la pile, dans des tables temporaires ou des transactions annulees : aucune donnee creee.
Code de sortie 1 si un test echoue.
"""
import os
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app import db, depot_verrou

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail else ""))


VALEURS = ("ZZ-TEST-", "zz-test-", "exemple.test")
TABLE = ("CREATE TEMP TABLE zz_journal (email text CONSTRAINT zz_journal_email UNIQUE, nom text NOT NULL, "
         "age int CONSTRAINT zz_journal_age CHECK (age > 0)) ON COMMIT DROP")
INSERTION = "INSERT INTO zz_journal VALUES (:email, :nom, :age)"
LIGNE = {"email": "zz-test-doublon@exemple.test", "nom": "ZZ-TEST-NOM", "age": 1}
VALIDE = {"v": "zz-test-valide@exemple.test"}
CURSEUR, VALIDATION = "lecture par curseur", "contrainte differee, a la validation"
# nom, requete, valeurs, attendus dans la trace
CAS = (
    ("doublon", INSERTION, LIGNE, ("UniqueViolation", "SQLSTATE 23505", "zz_journal_email")),
    ("CHECK", INSERTION, {**LIGNE, "email": "zz-test-check@exemple.test", "age": -1}, ("CheckViolation", "SQLSTATE 23514", "zz_journal_age")),
    ("NOT NULL", INSERTION, {**LIGNE, "email": "zz-test-null@exemple.test", "nom": None}, ("NotNullViolation", "SQLSTATE 23502", "nom")),
    ("conversion", "SELECT CAST(:v AS integer)", {"v": "ZZ-TEST-CONVERSION"}, ("InvalidTextRepresentation", "SQLSTATE 22P02")),
    # Valeur valide, requete refusee : PostgreSQL recopie la ligne de la requete (LINE n:), valeurs comprises.
    ("colonne absente, avec HINT", "SELECT 1 FROM zz_journal WHERE nom = :v AND emial = 'x'", VALIDE, ("UndefinedColumn", "SQLSTATE 42703", "emial")),
    ("table absente", "SELECT :v FROM zz_absente", VALIDE, ("UndefinedTable", "SQLSTATE 42P01", "zz_absente")),
    ("type inconnu", "SELECT CAST(:v AS zz_type)", VALIDE, ("UndefinedObject", "SQLSTATE 42704", "zz_type")),
    ("erreur de syntaxe", "SELECT :v FROM FROM zz_journal", VALIDE, ("SyntaxError", "SQLSTATE 42601")),
    ("fonction inconnue, avec HINT", "SELECT zz_fonction(:v)", VALIDE, ("UndefinedFunction", "SQLSTATE 42883", "zz_fonction")),
    ("requete sur plusieurs lignes", "SELECT 1\nFROM zz_journal\nWHERE email = :v AND inconnue = 1", VALIDE, ("UndefinedColumn", "SQLSTATE 42703", "inconnue")),
    ("QUERY et CONTEXT", "DO $$ BEGIN PERFORM :v FROM zz_absente; END $$", VALIDE, ("UndefinedTable", "SQLSTATE 42P01", "zz_absente")),
    ("envoi par lot", INSERTION, [{**LIGNE, "email": VALIDE["v"]}] * 2, ("UniqueViolation", "SQLSTATE 23505", "zz_journal_email")),
    (CURSEUR, "SELECT CAST(email AS integer) FROM zz_journal", {}, ("InvalidTextRepresentation", "SQLSTATE 22P02")),
    (VALIDATION, "CREATE TEMP TABLE zz_differe (email text CONSTRAINT zz_differe_email UNIQUE DEFERRABLE INITIALLY DEFERRED) ON COMMIT DROP; "
     "INSERT INTO zz_differe VALUES (:v), (:v)", VALIDE, ("UniqueViolation", "SQLSTATE 23505", "zz_differe_email")),
)


def executer(connexion, cas, requete, valeurs):
    if cas == CURSEUR:
        connexion.execution_options(stream_results=True)
    resultat = connexion.execute(text(requete), valeurs)
    if resultat.returns_rows:
        resultat.all()
    connexion.commit()


for nom_moteur, moteur in (("principal", db.engine), ("annexe", db.engine_annexe), ("verrou", depot_verrou._engine_verrou)):
    for cas, requete, valeurs, attendus in CAS:
        trace, erreur = "", None
        with moteur.connect() as connexion:
            connexion.execute(text(TABLE))
            connexion.execute(text(INSERTION), LIGNE)
            try:
                executer(connexion, cas, requete, valeurs)
            except DBAPIError as exc:
                trace, erreur = traceback.format_exc(), exc
        show(f"moteur {nom_moteur}, {cas} : type, SQLSTATE, contrainte et requete dans la trace",
             all(a in trace for a in (*attendus, *(() if cas == VALIDATION else ("[SQL: ",)))), "" if trace else "aucune erreur")
        show(f"moteur {nom_moteur}, {cas} : aucune valeur dans la trace ni dans le texte des erreurs",
             erreur is not None and not any(v in t for v in VALEURS for t in (trace, str(erreur), repr(erreur), str(erreur.orig), repr(erreur.orig))))
        show(f"moteur {nom_moteur}, {cas} : message d'origine reduit a une ligne (ni LINE, ni curseur, ni HINT, ni CONTEXT)",
             erreur is not None and "\n" not in str(erreur.orig) and str(erreur.orig).startswith(attendus[1]), "" if erreur else "aucune erreur")
        show(f"moteur {nom_moteur}, {cas} : code lu par l'application inchange",
             erreur is not None and f"SQLSTATE {erreur.orig.pgcode}" == attendus[1])

try:
    create_engine("postgresql+psycopg2://zz@127.0.0.1:1/zz", hide_parameters=True).connect()
    panne = ""
except DBAPIError as exc:
    panne = str(exc)
show("panne de connexion : la cause reste ecrite", "Connection refused" in panne, panne)

# Vrai serveur : gestionnaires d'erreurs de l'application et tache de fond, traces ecrites par uvicorn.
SERVEUR = f"""
import uvicorn
from fastapi import BackgroundTasks
from sqlalchemy import text
from app.db import engine
from app.main import app
def echec(age: int, email: str):
    with engine.connect() as c:
        c.execute(text({TABLE!r}))
        for _ in range(2):
            c.execute(text({INSERTION!r}), dict(email=email, nom="ZZ-TEST-NOM", age=age))
def en_fond(taches: BackgroundTasks):
    taches.add_task(echec, -1, "zz-test-fond@exemple.test")
app.add_api_route("/zz-doublon", lambda: echec(1, "zz-test-http@exemple.test"))
app.add_api_route("/zz-check", lambda: echec(-1, "zz-test-http@exemple.test"))
app.add_api_route("/zz-fond", en_fond)
def colonne_absente():
    with engine.connect() as c:
        c.execute(text("SELECT 1 FROM users WHERE email = :v AND inconnue = 1"), {VALIDE!r})
app.add_api_route("/zz-colonne", colonne_absente)
uvicorn.run(app, host="127.0.0.1", port=8899, lifespan="off")
"""


def statut(chemin):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8899" + chemin, timeout=10) as reponse:
            return reponse.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return 0


with tempfile.TemporaryFile("w+") as sortie:
    serveur = subprocess.Popen([sys.executable, "-c", SERVEUR], stdout=sortie, stderr=sortie)
    try:
        for _ in range(60):
            if statut("/health"):
                break
            time.sleep(0.5)
        statuts = [statut(c) for c in ("/zz-doublon", "/zz-check", "/zz-fond", "/zz-colonne")]
        time.sleep(1)
    finally:
        serveur.terminate()
        serveur.wait(20)
    sortie.seek(0)
    journal = sortie.read()
show("uvicorn : reponses inchangees (doublon 409, CHECK 500, tache de fond 200, colonne absente 500)", statuts == [409, 500, 200, 500], statuts)
show("uvicorn : les trois echecs sont traces avec leur SQLSTATE et leur contrainte",
     journal.count("Exception in ASGI application") == 3 and "SQLSTATE 23514" in journal and "SQLSTATE 42703" in journal and "zz_journal_age" in journal, journal[-300:])
show("uvicorn : aucune valeur dans le journal", bool(journal) and not any(v in journal for v in VALEURS))

# Le curseur et la validation dependent de la connexion, pas du moteur : verifies plus haut.
CAS_ALEMBIC = [c for c in CAS if c[0] not in (CURSEUR, VALIDATION)]
# Alembic : une migration d'essai echoue, sa transaction est annulee (la revision de la base ne change pas).
MIGRATION = f"""
import traceback
import sqlalchemy as sa
from alembic import op
revision, down_revision, branch_labels, depends_on = "zz_test", "{{tete}}", None, None
CAS = {[(requete, valeurs) for _, requete, valeurs, _ in CAS_ALEMBIC]!r}
LIGNE = {LIGNE!r}  # hors de la ligne en echec : une trace Python recopie le code source
def upgrade():
    op.execute({TABLE!r})
    connexion = op.get_bind()
    connexion.execute(sa.text({INSERTION!r}), LIGNE)
    for requete, valeurs in CAS:
        try:
            with connexion.begin_nested():
                connexion.execute(sa.text(requete), valeurs)
        except sa.exc.DBAPIError:
            traceback.print_exc()
    connexion.execute(sa.text({INSERTION!r}), LIGNE)
def downgrade():
    pass
"""
LANCEMENT = """
import sys
from pathlib import Path
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
cfg = Config("alembic.ini")
migration = Path(sys.argv[1], "zz_test.py")
migration.write_text(sys.argv[2].replace("{tete}", ScriptDirectory.from_config(cfg).get_current_head()))
cfg.set_main_option("path_separator", "os")
cfg.set_main_option("version_locations", "migrations/versions:" + sys.argv[1])
command.upgrade(cfg, "head")
"""


def revision():
    with db.engine.connect() as connexion:
        return connexion.execute(text("SELECT version_num FROM alembic_version")).scalar()


avant = revision()
with tempfile.TemporaryDirectory() as dossier:
    alembic = subprocess.run([sys.executable, "-c", LANCEMENT, dossier, MIGRATION], capture_output=True, text=True, timeout=60,
                             env={**os.environ, "PYTHONPATH": os.getcwd()})
show("Alembic : migration en echec tracee avec son SQLSTATE et sa contrainte",
     alembic.returncode == 1 and "SQLSTATE 23505" in alembic.stderr and "zz_journal_email" in alembic.stderr, alembic.stderr[-300:])
show("Alembic : chaque cas trace avec son type et son SQLSTATE", all(a in alembic.stderr for c in CAS_ALEMBIC for a in c[3]))
show("Alembic : aucun extrait de requete (LINE n:)", bool(alembic.stderr) and "LINE " not in alembic.stderr)
show("Alembic : aucune valeur dans la trace", bool(alembic.stderr) and not any(v in alembic.stdout + alembic.stderr for v in VALEURS))
show("Alembic : la revision de la base est inchangee", revision() == avant, avant)

print("")
print("ECHECS :", fails)
sys.exit(1 if fails else 0)
