# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek, DeepSeek).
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

"""Essai de montee puis de retour de version depuis la derniere version publiee.

Deroule sur une base PostgreSQL 19 vierge et des conteneurs jetables :
1. API de la derniere version publiee (tag vX.Y.Z sans -rc) : base migree a son ancienne tete, donnees fictives ZZ creees par son API ;
2. API construite depuis la PR : migrations et nouvelles tetes, /health, comptes des tables existantes conserves ;
3. ancienne image sans retour de schema : elle ne doit pas devenir saine ;
4. retour documente : alembic downgrade vers l'ancienne tete avec la nouvelle image, puis ancienne API saine et memes comptes.
Signale la perte des entrees de audit_attente au downgrade 0056 (table supprimee sans avertissement), sans corriger la migration.
Si la version publiee et la PR ont la meme tete, aucune migration n'est tentee : sante et comptes sont controles, sans essai d'erreur ni downgrade.
Si audit_attente existait deja avant la montee, le retour doit conserver la table et les 2 entrees fictives.
Variables d'environnement d'essai : KIKAN_MONTEE_ATTENTE_IMAGE_SEC (duree totale des tentatives de pull de l'image publiee,
120 s par defaut) et KIKAN_MONTEE_IMAGE_PUBLIEE_ESSAI (image publiee de remplacement, reservee aux essais locaux, jamais posee en CI).

A lancer depuis la machine hote, a la racine du projet, apres avoir construit l'image API de la pile de test
et genere les secrets de scellement comme dans le job backup :

  KIKAN_PREFIX=kiktest python tests/montee_retour_check.py

Ne touche a aucune pile kikan ni kiktest : noms de conteneurs, volumes et reseau propres au prefixe, supprimes en fin d'essai.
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
SAFE = re.sub(r"[^a-z0-9_-]+", "-", PFX.lower()).strip("-") or "local"
NET = f"kikmontee-{SAFE}-net"
DB = f"kikmontee-{SAFE}-db"
API_OLD = f"kikmontee-{SAFE}-api-ancienne"
API_NEW = f"kikmontee-{SAFE}-api-neuve"
VOLUMES = (f"kikmontee_{SAFE}_pg", f"kikmontee_{SAFE}_archive", f"kikmontee_{SAFE}_certs")
PG_IMG = "postgres:19"
API_GHCR = "ghcr.io/gabrielfotopoto/kikan-api"
PG_PW = "monteepass"
fails = 0


def env_entier(name, defaut):
    brut = os.environ.get(name, str(defaut)).strip()
    try:
        valeur = int(brut)
    except ValueError:
        sys.exit(f"{name} doit etre un entier positif ou nul")
    if valeur < 0:
        sys.exit(f"{name} doit etre un entier positif ou nul")
    return valeur


ATTENTE_IMAGE_SEC = env_entier("KIKAN_MONTEE_ATTENTE_IMAGE_SEC", 120)
IMAGE_PUBLIEE_ESSAI = os.environ.get("KIKAN_MONTEE_IMAGE_PUBLIEE_ESSAI", "").strip()

COUNT_ALL = ("select table_name || '=' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), "
             "false, true, '')))[1]::text from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by 1")


def setting(key):
    value = os.environ.get(key, "").strip()
    if value:
        return value
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return ""


ADMIN_PW = setting("KIKAN_ADMIN_PASSWORD")
VALEURS_MASQUEES = tuple(valeur for valeur in (ADMIN_PW, PG_PW) if valeur)


def masquer(texte):
    texte = str(texte)
    for valeur in VALEURS_MASQUEES:
        texte = texte.replace(valeur, "***")
    return texte


def masquage_verifie():
    return all(valeur not in masquer("ZZ-TEST " + valeur + " ZZ-TEST") for valeur in VALEURS_MASQUEES if valeur)


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    texte = masquer(detail) if detail else ""
    print(("PASS " if ok else "FAIL ") + name + (" | " + texte[:170] if texte else ""), flush=True)


def sh(cmd, stdin=None, timeout=900):
    r = subprocess.run(cmd, cwd=ROOT, input=stdin, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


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


def montages_scellement():
    args = []
    for variable, cible in (("KIKAN_SIGN_KEY_HOST_FILE", "/run/secrets/kikan-sign-key.pem"),
                            ("KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE", "/run/secrets/kikan-sign-key-passphrase")):
        source = os.environ.get(variable)
        if source:
            args += ["-v", f"{Path(source).resolve().as_posix()}:{cible}:ro"]
    return args


def fichiers_scellement_prets():
    for variable in ("KIKAN_SIGN_KEY_HOST_FILE", "KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE"):
        chemin = os.environ.get(variable, "")
        if not chemin or not Path(chemin).is_file():
            return False
    return True


def api_env(host):
    return ["-e", f"DATABASE_URL=postgresql+psycopg2://kikan:{PG_PW}@{host}:5432/kikan", "-e", "KIKAN_ENV=development",
            "-e", f"KIKAN_ADMIN_PASSWORD={ADMIN_PW}", "-e", "KIKAN_ADMIN_USER=admin", "-e", "KIKAN_STORAGE_BACKEND=local",
            "-e", "KIKAN_CERT_DIR=/certs", "-e", "KIKAN_ARCHIVE_DIR=/archive", "-e", "KIKAN_UPDATE_CHECK=false"]


def start_db():
    return sh(["docker", "run", "-d", "--name", DB, "--network", NET, "-v", f"{VOLUMES[0]}:/var/lib/postgresql",
               "-e", f"POSTGRES_PASSWORD={PG_PW}", "-e", "POSTGRES_USER=kikan", "-e", "POSTGRES_DB=kikan", PG_IMG])


def start_api(name, image, host):
    return sh(["docker", "run", "-d", "--name", name, "--network", NET, *api_env(host),
               "-v", f"{VOLUMES[1]}:/archive", "-v", f"{VOLUMES[2]}:/certs", *montages_scellement(), image])


def run_alembic(image, *args):
    return sh(["docker", "run", "--rm", "--network", NET, *api_env(DB), "-v", f"{VOLUMES[1]}:/archive",
               "-v", f"{VOLUMES[2]}:/certs", *montages_scellement(), image, "alembic", *args])


HEALTH_PY = "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health', timeout=2).read().decode())"


def health(name):
    rc, out = sh(["docker", "exec", name, "python", "-c", HEALTH_PY], timeout=30)
    if rc != 0:
        return None
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def container_running(name):
    rc, out = sh(["docker", "inspect", "-f", "{{.State.Running}}", name], timeout=30)
    return rc == 0 and out.strip().lower() == "true"


def wait_health(name, essais=75, delai=2):
    for _ in range(essais):
        h = health(name)
        if h is not None:
            return h
        if not container_running(name):
            return None
        time.sleep(delai)
    return None


def logs(name):
    rc, out = sh(["docker", "logs", "--tail", "20", name], timeout=30)
    return out if rc == 0 else ""


def stop_rm(name):
    sh(["docker", "stop", name], timeout=60)
    sh(["docker", "rm", "-f", name], timeout=60)


def cleanup():
    sh(["docker", "rm", "-f", DB, API_OLD, API_NEW], timeout=120)
    for volume in VOLUMES:
        sh(["docker", "volume", "rm", "-f", volume], timeout=120)
    sh(["docker", "network", "rm", NET], timeout=120)


def latest_version():
    rc, out = sh(["git", "ls-remote", "--tags", "origin", "refs/tags/v*"], timeout=60)
    if rc != 0:
        return None, out[-170:]
    versions = []
    for line in out.splitlines():
        m = re.search(r"refs/tags/v(\d+)\.(\d+)\.(\d+)$", line)
        if m:
            versions.append(tuple(int(x) for x in m.groups()))
    if not versions:
        return None, "aucun tag vX.Y.Z"
    return ".".join(str(x) for x in max(versions)), ""


def image_presente(image):
    rc, out = sh(["docker", "image", "inspect", "--format", "{{.Id}}", image], timeout=60)
    return rc == 0 and bool(out.strip())


def telecharger_image(image, attendre_sec):
    tentatives, debut = 0, time.monotonic()
    while True:
        rc, out = sh(["docker", "pull", image], timeout=900)
        tentatives += 1
        if rc == 0:
            return True, out, tentatives
        ecoule = time.monotonic() - debut
        if ecoule >= attendre_sec:
            return False, out, tentatives
        pause = min(15, max(1, int(attendre_sec - ecoule)))
        print(f"INFO image {image} pas encore disponible (tentative {tentatives}) : nouvelle tentative dans {pause}s", flush=True)
        time.sleep(pause)


def table_exists(name):
    return (psql(DB, f"select to_regclass('public.{name}') is not null") or "").lower() == "t"


print("== Preparation ==", flush=True)
cleanup()
try:
    fichiers_prets = fichiers_scellement_prets()
    show("fichiers de scellement de test disponibles", fichiers_prets,
         "" if fichiers_prets else "fichiers absents ou illisibles (script de generation du job backup)")
    show("mot de passe administrateur de test disponible", bool(ADMIN_PW), "" if ADMIN_PW else "KIKAN_ADMIN_PASSWORD absent (.env ou variable)")
    version, detail_version = latest_version()
    show("derniere version publiee (tag vX.Y.Z sans -rc) trouvee", bool(version), version or detail_version)
    new_img = f"{PFX}-api"
    rc, out = sh(["docker", "image", "inspect", "--format", "{{.Id}}", new_img], timeout=60)
    show("image de l'API de la PR trouvee", rc == 0 and bool(out.strip()), new_img)
    if not (fichiers_prets and ADMIN_PW and version and rc == 0):
        raise SystemExit(1)
    masquage_ok = masquage_verifie()
    show("masquage des mots de passe dans les sorties", masquage_ok)
    if not masquage_ok:
        raise SystemExit(1)
    old_img = IMAGE_PUBLIEE_ESSAI or f"{API_GHCR}:{version}"
    if IMAGE_PUBLIEE_ESSAI and image_presente(old_img):
        show("image publiee d'essai presente localement (variable reservee aux essais locaux)", True, old_img)
    else:
        ok_image, out_image, tentatives = telecharger_image(old_img, ATTENTE_IMAGE_SEC)
        if ok_image:
            show("image publiee telechargee", True, masquer(out_image[-170:]))
        else:
            show("image publiee pour la derniere version disponible sur GHCR", False,
                 f"tag v{version} publie, {old_img} indisponible (publication en cours ?), "
                 f"{tentatives} tentative(s)/{ATTENTE_IMAGE_SEC}s, aucun repli de version")
            raise SystemExit(1)
    rc, out = sh(["docker", "network", "create", NET], timeout=60)
    show("reseau jetable cree", rc == 0, masquer(out[-120:]))
    if rc != 0:
        raise SystemExit(1)

    print("== Base PostgreSQL 19 vierge, API de la version publiee ==", flush=True)
    rc, out = start_db()
    show("PostgreSQL 19 demarre", rc == 0 and wait_db(DB), masquer(out[-150:]))
    show("version du serveur : 19", (psql(DB, "show server_version") or "").startswith("19."), psql(DB, "show server_version"))
    show("base initialement vierge (aucune table publique)", counts(DB) == {}, sorted(counts(DB))[:5])
    rc, out = start_api(API_OLD, old_img, DB)
    show("l'API publiee demarre sur la base vierge", rc == 0, masquer(out[-150:]))
    h_old = wait_health(API_OLD) if rc == 0 else None
    show("l'API de la version publiee est saine", bool(h_old) and h_old.get("status") == "ok",
         masquer(h_old if h_old else logs(API_OLD)[-170:]))
    if not IMAGE_PUBLIEE_ESSAI:
        show("l'API publiee annonce sa version", bool(h_old) and h_old.get("version") == version, (h_old or {}).get("version"))
    old_head = psql(DB, "select version_num from alembic_version") or ""
    show("base migree a l'ancienne tete", bool(old_head), old_head)
    if not h_old or not old_head:
        raise SystemExit(1)
    rc, out = sh(["docker", "exec", "-i", "-e", "TEST_ADMIN_USER=admin", "-e", f"TEST_ADMIN_PASSWORD={ADMIN_PW}", API_OLD, "python", "-"],
                 stdin=(ROOT / "tests" / "backup_seed.py").read_text(encoding="utf-8"))
    match = re.search(r"SEED:(\{.*\})", out)
    seed = json.loads(match.group(1)) if match else {}
    show("donnees fictives ZZ creees par l'API publiee (remise signee)",
         seed.get("status") in (200, 201) and bool(seed.get("signature")), masquer(seed if seed else out[-170:]))
    stop_rm(API_OLD)
    SRC = counts(DB)
    show("comptes par table releves avant la montee",
         bool(SRC) and int(SRC.get("users", "0")) >= 1 and int(SRC.get("assets", "0")) >= 1,
         {k: SRC.get(k) for k in ("users", "assets", "assignments", "audit_log")})
    avait_attente = "audit_attente" in SRC
    n_attente_base = int(SRC.get("audit_attente", "0"))
    n_alteree_base = int(psql(DB, "select count(*) from audit_log where action = 'audit_attente_alteree'") or "0")

    print("== Montee : API construite depuis la PR ==", flush=True)
    rc, out = start_api(API_NEW, new_img, DB)
    show("l'API de la PR demarre sur la base publiee", rc == 0, masquer(out[-150:]))
    h_new = wait_health(API_NEW) if rc == 0 else None
    show("l'API de la PR est saine", bool(h_new) and h_new.get("status") == "ok",
         masquer(h_new if h_new else logs(API_NEW)[-170:]))
    if not h_new:
        raise SystemExit(1)
    new_head = psql(DB, "select version_num from alembic_version") or ""
    rc, out = sh(["docker", "exec", API_NEW, "alembic", "heads"], timeout=60)
    match = re.search(r"(?m)^\s*([0-9A-Za-z_]+)\s+\(head\)", out)
    expected_new_head = match.group(1) if match else ""
    memes_tetes = bool(new_head) and new_head == expected_new_head and new_head == old_head
    if memes_tetes:
        show("base a la meme tete que la version publiee", True, new_head)
    else:
        show("base montee a la nouvelle tete des migrations",
             bool(new_head) and new_head == expected_new_head and new_head != old_head,
             f"{old_head} -> {new_head} (attendu {expected_new_head})")
    if not new_head or new_head != expected_new_head:
        raise SystemExit(1)
    APRES = counts(DB)
    if memes_tetes:
        ecarts = {t: (SRC.get(t), APRES.get(t)) for t in sorted(set(SRC) | set(APRES)) if SRC.get(t) != APRES.get(t)}
        show("donnees conservees : comptes identiques sur toutes les tables", bool(SRC) and not ecarts, ecarts)
        print(f"INFO aucune migration \u00e0 essayer (tete publiee = tete de la PR : {new_head})", flush=True)
        stop_rm(API_NEW)
    else:
        changed = {t: (SRC[t], APRES.get(t)) for t in SRC if APRES.get(t) != SRC[t]}
        show("donnees conservees : comptes identiques sur toutes les tables existantes", bool(SRC) and not changed, changed)
        nouvelles = sorted(set(APRES) - set(SRC))
        if avait_attente:
            show("table audit_attente deja presente avant la montee, comptes conserves",
                 "audit_attente" in APRES and APRES.get("audit_attente") == SRC.get("audit_attente"),
                 {"avant": SRC.get("audit_attente"), "apres": APRES.get("audit_attente"), "nouvelles_tables": nouvelles})
        else:
            show("table audit_attente creee par la montee", "audit_attente" in APRES and APRES.get("audit_attente") == "0",
                 {t: APRES[t] for t in nouvelles})

        print("== Erreur : ancienne API sans retour de schema ==", flush=True)
        stop_rm(API_NEW)
        rc, out = start_api(API_OLD, old_img, DB)
        show("l'ancienne image demarre sur la base montee", rc == 0, masquer(out[-150:]))
        h_err = wait_health(API_OLD, essais=15) if rc == 0 else None
        show("sans retour de schema, l'ancienne image ne devient pas saine", h_err is None,
             masquer(h_err if h_err else logs(API_OLD)[-170:]))
        head_sans_retour = psql(DB, "select version_num from alembic_version") or ""
        show("la base reste a la nouvelle tete apres l'essai de l'ancienne image", head_sans_retour == new_head, head_sans_retour)
        stop_rm(API_OLD)

        print("== Retour : audit_attente puis alembic downgrade ==", flush=True)
        attente = ("INSERT INTO audit_attente (ts, actor, action, target, status, ip, detail, confirme_par, signature, alteree) "
                   "VALUES (now(), 'ZZ-MONTEE', 'zz_retour', 'ZZ-TEST', 200, '127.0.0.1', 'ZZ-TEST file attente', 'ZZ-MONTEE', repeat('a', 64), false)")
        inserted = [psql(DB, attente) is not None for _ in range(2)]
        ids_zz = [
            int(ligne)
            for ligne in (psql(DB, "select id from audit_attente where actor = 'ZZ-MONTEE' order by id") or "").splitlines()
            if ligne.isdigit()
        ]
        n_attente = int(psql(DB, "select count(*) from audit_attente") or "-1")
        n_zz = int(psql(DB, "select count(*) from audit_attente where actor = 'ZZ-MONTEE'") or "-1")
        show("entrees fictives placees dans audit_attente avant le retour",
             all(inserted) and n_attente == n_attente_base + 2 and n_zz == 2 and len(ids_zz) == 2,
             {"total": n_attente, "zz": n_zz, "base": n_attente_base, "ids": ids_zz})
        rc, out = run_alembic(new_img, "downgrade", old_head)
        show("alembic downgrade vers l'ancienne tete avec la nouvelle image", rc == 0, masquer(out[-170:]))
        if rc != 0:
            raise SystemExit(1)
        head_retour = psql(DB, "select version_num from alembic_version") or ""
        show("la base est revenue a l'ancienne tete", head_retour == old_head, head_retour)
        if avait_attente:
            attente_presente = table_exists("audit_attente")
            n_attente_apres = int(psql(DB, "select count(*) from audit_attente") or "-1") if attente_presente else -1
            n_zz_apres = int(psql(DB, "select count(*) from audit_attente where actor = 'ZZ-MONTEE'") or "-1") if attente_presente else -1
            show("le retour conserve la table audit_attente deja presente avant la montee", attente_presente,
                 "table absente" if not attente_presente else "table presente")
            show("le retour conserve les 2 entrees fictives de audit_attente",
                 attente_presente and n_attente_apres == n_attente and n_zz_apres == 2,
                 {"total": n_attente_apres, "zz": n_zz_apres})
        else:
            attente_absente = not table_exists("audit_attente")
            show("0056.downgrade() supprime la table audit_attente (comportement lu, non corrige)", attente_absente,
                 "table encore presente" if not attente_absente else "table absente")
            if attente_absente:
                print(f"SIGNAL 0056.downgrade() supprime audit_attente sans prevenir : {n_zz} entree(s) fictive(s) perdue(s) ; non corrige ici", flush=True)
        rc, out = start_api(API_OLD, old_img, DB)
        show("l'ancienne API demarre apres le retour", rc == 0, masquer(out[-150:]))
        h_retour = wait_health(API_OLD) if rc == 0 else None
        show("l'ancienne API est saine apres le retour", bool(h_retour) and h_retour.get("status") == "ok",
             masquer(h_retour if h_retour else logs(API_OLD)[-170:]))
        if h_retour and not IMAGE_PUBLIEE_ESSAI:
            show("l'ancienne API annonce sa version apres le retour", h_retour.get("version") == version, h_retour.get("version"))
        if avait_attente:
            cibles_zz = sorted(f"audit_attente/{i}" for i in ids_zz)
            liste_sql = ", ".join(f"'{c}'" for c in cibles_zz)
            debut_attente = time.monotonic()
            n_alteree_apres = -1
            cibles_trouvees = []
            while time.monotonic() - debut_attente < 15:
                n_alteree_apres = int(psql(DB, "select count(*) from audit_log where action = 'audit_attente_alteree'") or "-1")
                if liste_sql:
                    out_cibles = psql(
                        DB,
                        f"select target from audit_log where action = 'audit_attente_alteree' and target in ({liste_sql}) order by target",
                    ) or ""
                    cibles_trouvees = [ligne for ligne in out_cibles.splitlines() if ligne]
                if n_alteree_apres >= n_alteree_base + 2 and cibles_trouvees == cibles_zz:
                    break
                time.sleep(0.5)
            show(
                "les 2 entrees fictives de audit_attente produisent exactement 2 mentions audit_attente_alteree",
                len(cibles_zz) == 2 and n_alteree_apres == n_alteree_base + 2 and cibles_trouvees == cibles_zz,
                {"base": n_alteree_base, "apres": n_alteree_apres, "cibles": cibles_trouvees, "attendues": cibles_zz},
            )
        RETOUR = counts(DB)
        attendu = dict(SRC)
        if avait_attente:
            attendu["audit_attente"] = str(n_attente_base + 2)
            attendu["audit_log"] = str(int(SRC.get("audit_log", "0")) + 2)
        changed_retour = {t: (attendu.get(t), RETOUR.get(t)) for t in attendu if RETOUR.get(t) != attendu[t]}
        extra_retour = sorted(set(RETOUR) - set(attendu))
        libelle = ("ancienne API saine avec les memes comptes et les 2 entrees audit_attente conservees" if avait_attente
                   else "ancienne API saine avec les memes comptes apres le retour")
        show(libelle, bool(SRC) and not changed_retour and not extra_retour,
             {"changees": changed_retour, "tables_en_plus": extra_retour})
        head_final = psql(DB, "select version_num from alembic_version") or ""
        show("la base reste a l'ancienne tete apres redemarrage de l'ancienne API", head_final == old_head, head_final)
finally:
    cleanup()

print(f"{fails} echec(s)", flush=True)
sys.exit(1 if fails else 0)
