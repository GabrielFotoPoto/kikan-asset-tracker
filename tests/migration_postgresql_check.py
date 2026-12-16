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

"""Migration de PostgreSQL 16 vers 19 (docs/MIGRATION-POSTGRESQL-19.md), sur une base FICTIVE et des conteneurs jetables.

Deroule : une base PostgreSQL 16 est migree par l'API de la pile de test et remplie de donnees fictives (ZZBK) ; son export pg_dump 16
(format personnalise) est restaure dans une base PostgreSQL 19 vierge avec les options de la sauvegarde de Kikan ; les comptages de
chaque table et la version de migration sont compares ; une API demarre sur la base 19. Verifie aussi que l'image 19 REFUSE de demarrer
avec l'ancien point de montage (/var/lib/postgresql/data) sur un volume 16, qui reste intact : le compose utilise donc un nouveau volume.

A lancer DEPUIS LA MACHINE HOTE, a la racine du projet, pile de test demarree (l'image de l'API est celle de la pile) :

  KIKAN_PREFIX=kiktest python tests/migration_postgresql_check.py

Ne touche a aucune base de la pile : tout se passe dans des conteneurs et volumes kikan-mig-* jetables, supprimes en fin d'essai.
Code de sortie 1 si un test echoue. ASCII uniquement.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PFX = (os.environ.get("KIKAN_PREFIX") or "").strip()
if not PFX:
    sys.exit("KIKAN_PREFIX obligatoire (ex. kiktest) : l'image de l'API de cette pile sert a l'essai")
OLD, NEW = "postgres:16", "postgres:19"
NET = f"{PFX}_default"
DB16, DB19, API_A, API_B = "kikan-mig-db16", "kikan-mig-db19", "kikan-mig-api-a", "kikan-mig-api-b"
VOLUMES = ("kikan_mig_pg16", "kikan_mig_pg19", "kikan_mig_archive_a", "kikan_mig_certs_a", "kikan_mig_archive_b", "kikan_mig_certs_b")
PG_PW = "migpass"
TMP = ROOT / ".tmp-migration-test"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""), flush=True)


def sh(cmd, stdin=None, timeout=900):
    r = subprocess.run(cmd, cwd=ROOT, input=stdin, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def dotenv(key):
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return os.environ.get(key, "")


ADMIN_PW = dotenv("KIKAN_ADMIN_PASSWORD")
COUNT_ALL = ("select table_name || '=' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), "
             "false, true, '')))[1]::text from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by 1")


def psql(container, query):
    rc, out = sh(["docker", "exec", container, "psql", "-U", "kikan", "-d", "kikan", "-tAc", query])
    return out.strip() if rc == 0 else None


def counts(container):
    out = psql(container, COUNT_ALL)
    return dict(line.split("=", 1) for line in out.splitlines()) if out else {}


def wait_db(container):
    for _ in range(40):
        if sh(["docker", "exec", container, "pg_isready", "-U", "kikan", "-d", "kikan"])[0] == 0:
            time.sleep(2)
            return True
        time.sleep(2)
    return False


def start_db(name, image, volume, target):
    return sh(["docker", "run", "-d", "--name", name, "--network", NET, "-v", f"{volume}:{target}", "-e", f"POSTGRES_PASSWORD={PG_PW}",
               "-e", "POSTGRES_USER=kikan", "-e", "POSTGRES_DB=kikan", image])


def start_api(name, host, api_img, archive_vol, certs_vol):
    secrets = []
    for variable, cible in (("KIKAN_SIGN_KEY_HOST_FILE", "/run/secrets/kikan-sign-key.pem"),
                            ("KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE", "/run/secrets/kikan-sign-key-passphrase")):
        source = os.environ.get(variable)
        if source:
            chemin = Path(source).resolve().as_posix()
            secrets += ["-v", f"{chemin}:{cible}:ro"]
    return sh(["docker", "run", "-d", "--name", name, "--network", NET,
               "-e", f"DATABASE_URL=postgresql+psycopg2://kikan:{PG_PW}@{host}:5432/kikan", "-e", "KIKAN_ENV=development",
               "-e", f"KIKAN_ADMIN_PASSWORD={ADMIN_PW}", "-e", "KIKAN_STORAGE_BACKEND=local", "-e", "KIKAN_CERT_DIR=/certs",
               "-e", "KIKAN_ARCHIVE_DIR=/archive", "-e", "KIKAN_UPDATE_CHECK=false", "-v", f"{archive_vol}:/archive",
               "-v", f"{certs_vol}:/certs", *secrets, api_img])


def wait_api(name):
    for _ in range(60):
        if sh(["docker", "exec", name, "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"])[0] == 0:
            return True
        time.sleep(2)
    return False


def cleanup():
    sh(["docker", "rm", "-f", DB16, DB19, API_A, API_B])
    for v in VOLUMES:
        sh(["docker", "volume", "rm", "-f", v])
    if TMP.exists():
        sh(["docker", "run", "--rm", "-v", f"{TMP.as_posix()}:/t", "alpine", "sh", "-c", "rm -rf /t/* /t/.[!.]* 2>/dev/null; true"])
        try:
            TMP.rmdir()
        except OSError:
            pass


try:
    print("== Preparation ==")
    cleanup()
    TMP.mkdir(exist_ok=True)
    rc, api_img = sh(["docker", "inspect", "--format", "{{.Config.Image}}", f"{PFX}-api"])
    api_img = api_img.strip()
    show("image de l'API de la pile de test trouvee", rc == 0 and bool(api_img), api_img)

    print("== Base PostgreSQL 16 fictive, migree et remplie par l'API ==")
    rc, out = start_db(DB16, OLD, "kikan_mig_pg16", "/var/lib/postgresql/data")
    show("PostgreSQL 16 demarre", rc == 0 and wait_db(DB16), out[-150:])
    show("version du serveur : 16", (psql(DB16, "show server_version") or "").startswith("16."), psql(DB16, "show server_version"))
    rc, out = start_api(API_A, DB16, api_img, "kikan_mig_archive_a", "kikan_mig_certs_a")
    show("l'API migre la base 16 et demarre", rc == 0 and wait_api(API_A), out[-200:])
    rc, out = sh(["docker", "exec", "-i", "-e", "TEST_ADMIN_USER=admin", "-e", f"TEST_ADMIN_PASSWORD={ADMIN_PW}", API_A, "python", "-"],
                 stdin=(ROOT / "tests" / "backup_seed.py").read_text(encoding="utf-8"))
    seed = json.loads(re.search(r"SEED:(\{.*\})", out).group(1)) if "SEED:" in out else {}
    show("donnees fictives creees (salarie, materiel, remise signee)", seed.get("status") == 201, out[-200:])
    sh(["docker", "stop", API_A])
    SRC = counts(DB16)
    MIG = psql(DB16, "select version_num from alembic_version")
    show("etat de reference releve (plusieurs dizaines de tables, donnees presentes)",
         len(SRC) > 30 and int(SRC.get("users", 0)) >= 1 and int(SRC.get("assignments", 0)) >= 1 and bool(MIG), (len(SRC), MIG))

    print("== Export pg_dump 16 (format personnalise, comme la sauvegarde de Kikan) ==")
    rc, out = sh(["docker", "exec", DB16, "sh", "-c", f"PGPASSWORD={PG_PW} pg_dump -U kikan -Fc -d kikan -f /tmp/kikan.dump && pg_restore -l /tmp/kikan.dump | grep -E 'Dumped (from|by)'"])
    show("export realise par pg_dump 16", rc == 0 and re.search(r"Dumped from database version: 16.", out) is not None, out[:200])
    rc, out = sh(["docker", "cp", f"{DB16}:/tmp/kikan.dump", str(TMP / "kikan.dump")])
    show("export copie hors du conteneur", rc == 0 and (TMP / "kikan.dump").stat().st_size > 1000, out[-120:])

    print("== L'image 19 refuse l'ancien point de montage sur un volume 16, sans le modifier ==")
    sh(["docker", "stop", DB16])
    rc, out = sh(["docker", "run", "--rm", "--name", "kikan-mig-refus", "-v", "kikan_mig_pg16:/var/lib/postgresql/data", "-e", f"POSTGRES_PASSWORD={PG_PW}", NEW], timeout=180)
    show("PostgreSQL 19 refuse de demarrer sur le volume 16 monte a l'ancien emplacement (image 18 et plus)",
         rc != 0 and "in 18+" in out, out[:200])
    sh(["docker", "start", DB16])
    show("le volume 16 est intact (la base 16 redemarre avec les memes donnees)", wait_db(DB16) and counts(DB16) == SRC)

    print("== Restauration dans PostgreSQL 19 vierge ==")
    rc, out = start_db(DB19, NEW, "kikan_mig_pg19", "/var/lib/postgresql")
    show("PostgreSQL 19 demarre sur un volume neuf", rc == 0 and wait_db(DB19), out[-150:])
    show("version du serveur : 19", (psql(DB19, "show server_version") or "").startswith("19."), psql(DB19, "show server_version"))
    show("base 19 vierge", psql(DB19, "select count(*) from information_schema.tables where table_schema='public'") == "0")
    sh(["docker", "cp", str(TMP / "kikan.dump"), f"{DB19}:/tmp/kikan.dump"])
    rc, out = sh(["docker", "exec", DB19, "sh", "-c", f"PGPASSWORD={PG_PW} pg_restore -U kikan -d kikan --clean --if-exists --no-owner --no-privileges "
                  "--single-transaction /tmp/kikan.dump"])
    show("pg_restore 19 restaure l'export 16 (options de la sauvegarde de Kikan, une seule transaction)", rc == 0, out[-300:])
    DST = counts(DB19)
    show("memes tables et memes comptages que la source", DST == SRC, {k: (SRC.get(k), DST.get(k)) for k in set(SRC) | set(DST) if SRC.get(k) != DST.get(k)})
    show("meme version de migration", psql(DB19, "select version_num from alembic_version") == MIG, MIG)
    show("la remise signee fictive est presente dans la base 19", psql(DB19, "select count(*) from users where matricule='ZZBK-1'") == "1")

    print("== L'API demarre sur la base 19 restauree ==")
    rc, out = start_api(API_B, DB19, api_img, "kikan_mig_archive_b", "kikan_mig_certs_b")
    show("API demarree sur PostgreSQL 19 (/health OK, aucune migration en echec)", rc == 0 and wait_api(API_B), out[-200:])
    probe = ("import json, os, urllib.request as u;B='http://localhost:8000';"
             "tok=json.loads(u.urlopen(u.Request(B+'/auth/login',data=json.dumps({'username':'admin','password':os.environ['P']}).encode(),"
             "headers={'Content-Type':'application/json'})).read())['access_token'];H={'Authorization':'Bearer '+tok};"
             "get=lambda p: json.loads(u.urlopen(u.Request(B+p,headers=H)).read());"
             "print(json.dumps({'users':len(get('/users?limit=1000')),'assets':len(get('/assets?limit=1000'))}))")
    rc, out = sh(["docker", "exec", "-e", f"P={ADMIN_PW}", API_B, "python", "-c", probe])
    got = json.loads(out.strip().splitlines()[-1]) if rc == 0 and out.strip() else {}
    show("connexion avec le compte restaure et comptages de l'API identiques a la source",
         got.get("users") == int(SRC["users"]) and got.get("assets") == int(SRC["assets"]), (got, SRC.get("users"), SRC.get("assets")))
    rc, out = sh(["docker", "logs", API_B])
    show("aucune erreur de base de donnees au demarrage de l'API sur PostgreSQL 19", rc == 0 and not re.search(r"(?i)psycopg2\.\w*Error|Traceback", out), out[-200:])
finally:
    cleanup()

print(f"{fails} echec(s)")
sys.exit(1 if fails else 0)
