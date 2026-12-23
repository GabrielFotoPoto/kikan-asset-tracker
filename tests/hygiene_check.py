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

"""Hygiene du depot : regles du projet verifiees automatiquement (sans Docker, sans base).

  python tests/hygiene_check.py

- aucun tiret long (cadratin, demi-cadratin) dans les fichiers texte versionnes : on ecrit "-" ;
- les fichiers texte versionnes sont en UTF-8 valide, sans BOM invisible ecrit en clair dans le code ;
- les tests (tests/*.py) restent en ASCII (independants du lanceur) ;
- en-tete de licence GPLv3 dans le code (backend, frontend, tests, outil de sauvegarde, scripts) ;
- aucun secret ni fichier sensible versionne (.env, cles privees, jetons) ;
- tout le code Python compile ; les fichiers YAML et JSON sont valides.
- les garde-fous de scripts/update.sh et tests/run_all.sh (copies jouees avec un faux docker, secrets fictifs).
Code de sortie 1 si un controle echoue.
"""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
fails = 0
EM, EN = chr(0x2014), chr(0x2013)   # cadratin et demi-cadratin (ecrits par code pour que ce fichier reste conforme)
BOM = chr(0xFEFF)                     # BOM / espace insecable de largeur nulle : invisible dans un editeur
IMAGEMATH_PREFIXES = ("backend/app/", "backend/migrations/", "converter/", "backup/", "scripts/", "kikan-assistant/")
IMAGEMATH_RX = re.compile(r"\bImageMath\b")


def detecter_imagemath(sources: dict[str, str | None]) -> list[str]:
    """Detecte toute reference a PIL.ImageMath dans le code source applicatif (hors tests et hygiene_check.py)."""
    hits_im: list[str] = []
    for p, t in sources.items():
        if not t or not p.endswith(".py") or not p.startswith(IMAGEMATH_PREFIXES):
            continue
        if "/tests/" in f"/{p}" or p == "tests/hygiene_check.py":
            continue
        for n, line in enumerate(t.splitlines(), 1):
            if IMAGEMATH_RX.search(line):
                hits_im.append(f"{p}:{n}")
    return hits_im


def verifier_fragments_changelog(racine: Path) -> list[str]:
    """Valide le dossier changelog/ via scripts/assembler_changelog.py."""
    script = ROOT / "scripts" / "assembler_changelog.py"
    spec = importlib.util.spec_from_file_location("kikan_assembler_changelog", script)
    if spec is None or spec.loader is None:
        return [f"Script introuvable : {script}"]
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    _, erreurs = mod.valider_dossier_changelog(racine)
    return erreurs


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--check-imagemath":
    racine = Path(sys.argv[2])
    textes_im = {
        p.relative_to(racine).as_posix(): p.read_text(encoding="utf-8", errors="ignore")
        for p in sorted(racine.rglob("*.py")) if p.is_file()
    }
    trouves_im = detecter_imagemath(textes_im)
    if trouves_im:
        print("FAIL aucun usage de PIL.ImageMath dans le code source | " + ", ".join(trouves_im[:5]))
        sys.exit(1)
    print("PASS aucun usage de PIL.ImageMath dans le code source")
    sys.exit(0)


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--check-changelog":
    racine = Path(sys.argv[2])
    errs_cl = verifier_fragments_changelog(racine)
    if errs_cl:
        print("FAIL fragments CHANGELOG (changelog/) valides | " + " ; ".join(errs_cl[:5]))
        sys.exit(1)
    print("PASS fragments CHANGELOG (changelog/) valides")
    sys.exit(0)


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail else ""))


files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
TEXT_EXT = {".py", ".js", ".jsx", ".md", ".yml", ".yaml", ".sh", ".ps1", ".sql", ".json", ".css", ".html", ".txt", ".example", ".toml", ".ini", ".conf", ".mako"}
SKIP_DASH = {"frontend/package-lock.json"}


def is_text(p: str) -> bool:
    name = Path(p).name
    return Path(p).suffix in TEXT_EXT or name in ("Dockerfile", ".gitignore", ".env.example", "LICENSE")


mal_encodes: list[str] = []


def read(p: str) -> str | None:
    try:
        return (ROOT / p).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        mal_encodes.append(p)  # un fichier texte illisible en UTF-8 echoue (plus bas), il n'est pas ignore
        return None
    except OSError:
        return None


texts = {p: read(p) for p in files if is_text(p) and (ROOT / p).is_file()}

print("== Regles d'ecriture ==")
show("fichiers texte versionnes en UTF-8 valide", not mal_encodes, mal_encodes[:5])
boms = [p for p, t in texts.items() if t and p.endswith((".py", ".js", ".jsx")) and BOM in t]
show("aucun BOM (U+FEFF) invisible dans le code : l'ecrire par son code (codecs.BOM_UTF8, String.fromCharCode(0xfeff))",
     not boms, boms[:5])
dashes = [f"{p}:{n}" for p, t in texts.items() if t and p not in SKIP_DASH and p != "LICENSE"
          for n, line in enumerate(t.splitlines(), 1) if EM in line or EN in line]
show("aucun tiret long (utiliser '-')", not dashes, dashes[:5])
non_ascii = [p for p in files if p.startswith(("tests/", "backend/tests/")) and p.endswith(".py") and texts.get(p) and not texts[p].isascii()]
show("les tests (tests/*.py, backend/tests/*.py) sont en ASCII", not non_ascii, non_ascii)
changelog_errs = verifier_fragments_changelog(ROOT)
show("fragments CHANGELOG (changelog/) valides", not changelog_errs, " ; ".join(changelog_errs[:5]))

print("== Chaine d'approvisionnement ==")
UNPINNED = []
for p, t in texts.items():
    if p.startswith(".github/workflows/") and t:
        for n, line in enumerate(t.splitlines(), 1):
            m = re.match(r"^\s*(?:- )?uses:\s*(\S+)", line)
            if m and not m.group(1).startswith("./") and not re.search(r"@[0-9a-f]{40}$", m.group(1)):
                UNPINNED.append(f"{p}:{n} {m.group(1)}")
show("toute action GitHub est figee sur une empreinte de commit (40 hexadecimaux)", not UNPINNED, UNPINNED[:5])
NO_CREDS = [p for p, t in texts.items() if p.startswith(".github/workflows/") and t and t.count("actions/checkout@") != t.count("persist-credentials: false")]
show("chaque checkout ne conserve pas le jeton du depot (persist-credentials: false)", not NO_CREDS, NO_CREDS)

print("== Licence ==")
HEADER = "This program is free software"
need = [p for p in files if re.match(r"^(backend/app|backend/migrations|backend/tests|frontend/src|tests|backup|scripts)/", p)
        and Path(p).suffix in (".py", ".jsx", ".js", ".sh", ".ps1")]
missing = [p for p in need if texts.get(p) and HEADER not in texts[p][:1500] and "Licence GPLv3" not in texts[p][:1500]]
show("en-tete de licence dans le code", not missing, missing[:8])
show("fichier LICENSE present", (ROOT / "LICENSE").is_file())

print("== Secrets et fichiers sensibles ==")
forbidden = [p for p in files if re.search(r"(^|/)\.env$|\.pem$|\.key$|\.pfx$|identity\.txt$|recipient\.txt$|(^|/)backups/|restore-output/|\.dump$|\.age$", p)]
show("aucun fichier sensible versionne (.env, cles, sauvegardes)", not forbidden, forbidden)
PATTERNS = {
    "cle privee": r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "cle age": r"AGE-SECRET-KEY-[A-Z0-9]{20,}",
    "jeton Kikan": r"\bkik_[A-Za-z0-9_-]{40,}\b", "jeton GitHub": r"\bgh[pousr]_[A-Za-z0-9]{30,}\b", "cle AWS": r"\bAKIA[0-9A-Z]{16}\b",
    "secret Slack": r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",
}
hits = [f"{p} ({label})" for p, t in texts.items() if t and p != "tests/hygiene_check.py"
        for label, rx in PATTERNS.items() if re.search(rx, t)]
show("aucun secret reconnaissable dans le code", not hits, hits[:5])
imagemath_hits = detecter_imagemath(texts)
show("aucun usage de PIL.ImageMath dans le code source (exception pillow GHSA-rr9w-vmjp-9cg9)",
     not imagemath_hits, imagemath_hits[:5])

print("== TLS ==")
conf = texts.get("frontend/nginx.conf") or ""
m = re.search(r"^\s*ssl_ciphers\s+([^;]+);", conf, re.M)
suites = m.group(1).strip().split(":") if m else []
show("nginx : liste de suites TLS 1.2 explicite", bool(suites))
show("nginx : uniquement ECDHE (confidentialite persistante) avec GCM ou ChaCha20",
     bool(suites) and all(s.startswith("ECDHE-") and ("GCM" in s or "CHACHA20" in s) for s in suites), suites)
show("nginx : aucune suite CBC ni SHA-1", bool(suites) and not any(("CBC" in s or s.endswith("-SHA")) for s in suites))
show("nginx : TLS 1.2 minimum", re.search(r"^\s*ssl_protocols\s+TLSv1\.2 TLSv1\.3;", conf, re.M) is not None)
show("nginx : journal d'acces sans query string (F3)",
     "log_format kikan_sans_query" in conf and "$kikan_uri" in conf and conf.count("access_log /var/log/nginx/access.log kikan_sans_query;") >= 2)
show("nginx : redirection HTTP sans $host non valide (F4)",
     "return 301 https://$host:" not in conf and "include /etc/nginx/kikan/http-redirect.conf;" in conf)

print("== Validite ==")
code_v1 = re.search(r'^API_V1_VERSION = "([0-9.]+)"', texts.get("backend/app/routers/api_v1.py") or "", re.M)
doc_v1 = re.search(r"Version courante du contrat `/v1` : ([0-9]+(?:\.[0-9]+)+)", texts.get("docs/API.md") or "")
show("docs/API.md annonce la version du contrat /v1 (API_V1_VERSION)", bool(code_v1 and doc_v1) and code_v1[1] == doc_v1[1],
     f"code {code_v1[1] if code_v1 else '?'} / doc {doc_v1[1] if doc_v1 else '?'}")
bad_py = []
for p in files:
    if p.endswith(".py") and texts.get(p):
        try:
            ast.parse(texts[p], filename=p)
        except SyntaxError as exc:
            bad_py.append(f"{p}:{exc.lineno}")
show("tout le code Python compile", not bad_py, bad_py)
bad_sh = []
for p in files:
    if p.endswith(".sh") and (ROOT / p).is_file():
        res = subprocess.run(["bash", "-n", str(ROOT / p)], capture_output=True, text=True)
        if res.returncode != 0:
            bad_sh.append(f"{p}: {res.stderr.strip()[:120]}")
show("les scripts shell (.sh) ont une syntaxe valide (bash -n)", not bad_sh, bad_sh)
if shutil_which := __import__("shutil").which("shellcheck"):
    bad_sc = []
    for p in ("scripts/update.sh",):
        if (ROOT / p).is_file():
            res = subprocess.run([shutil_which, "-S", "warning", str(ROOT / p)], capture_output=True, text=True)
            if res.returncode != 0:
                bad_sc.append(f"{p}: {res.stdout.strip()[:160]}")
    show("scripts/update.sh passe shellcheck", not bad_sc, bad_sc)
if (ROOT / "scripts/update.sh").is_file():
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory() as tmpd:
        shutil.copytree(ROOT / "scripts", Path(tmpd) / "scripts")
        env_p = Path(tmpd) / ".env"
        env_p.write_text("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.5.0\n", encoding="utf-8")
        env_p.chmod(0o600)
        (Path(tmpd) / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
        (Path(tmpd) / "docker-compose.ghcr.yml").write_text("services: {}\n", encoding="utf-8")
        secrets_d = Path(tmpd) / "secrets"
        secrets_d.mkdir()
        cle_fictive = secrets_d / "kikan-sign-key.pem"
        phrase_fictive = secrets_d / "kikan-sign-key-passphrase"
        cle_fictive.write_text("-----BEGIN " + "ENCRYPTED PRIVATE KEY-----\nZZ-TEST\n", encoding="ascii")
        phrase_fictive.write_text("ZZ-TEST-phrase-fictive\n", encoding="ascii")
        bin_d = Path(tmpd) / "bin"
        bin_d.mkdir()
        fake_docker = bin_d / "docker"
        fake_docker.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        fake_docker.chmod(0o755)
        fake_curl = bin_d / "curl"
        fake_curl.write_text('#!/usr/bin/env bash\nv="$(cat "$(dirname "$0")/../faux_health_version.txt" 2>/dev/null || echo 0.6.0)"\n'
                             'echo "{\\"status\\":\\"ok\\",\\"version\\":\\"$v\\"}"\n', encoding="utf-8")
        fake_curl.chmod(0o755)
        env_sim = {k: v for k, v in os.environ.items()
                   if k not in ("KIKAN_SIGN_KEY_HOST_FILE", "KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE")}
        env_sim["PATH"] = f"{bin_d}:{os.environ.get('PATH', '')}"

        def _run_upd(*args):
            return subprocess.run(["bash", str(Path(tmpd) / "scripts/update.sh"), *args], cwd=tmpd, env=env_sim, capture_output=True, text=True)

        args_log = Path(tmpd) / "docker_args.log"
        fake_docker.write_text('#!/usr/bin/env bash\necho "$*" >> "$(dirname "$0")/../docker_args.log"\nexit 0\n', encoding="utf-8")
        secrets_d.rename(Path(tmpd) / "secrets.absents")
        args_log.write_text("", encoding="utf-8")
        r_sec = _run_upd("0.6.0", "--oui", "--sans-sauvegarde")
        calls_sec = args_log.read_text(encoding="utf-8").splitlines()
        show("update.sh : secrets de scellement absents refuses avant tout changement",
             r_sec.returncode != 0 and "Migration" in r_sec.stderr and "docs/INSTALLATION.md" in r_sec.stderr
             and not any(k in f" {c} " for c in calls_sec for k in (" pull ", " up ", " backup ", " run "))
             and env_p.read_text(encoding="utf-8") == "POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.5.0\n",
             f"rc={r_sec.returncode} appels={calls_sec} err={r_sec.stderr.strip()[:120]}")
        secrets_d.mkdir()
        cle_fictive.write_text("ZZ-TEST-cle-non-chiffree\n", encoding="ascii")
        phrase_fictive.write_text("ZZ-TEST-phrase-fictive\n", encoding="ascii")
        args_log.write_text("", encoding="utf-8")
        r_inv = _run_upd("0.6.0", "--oui", "--sans-sauvegarde")
        calls_inv = args_log.read_text(encoding="utf-8").splitlines()
        show("update.sh : cle de scellement invalide ou non chiffree refusee avant tout changement",
             r_inv.returncode != 0 and "invalide ou non chiffree" in r_inv.stderr and "Migration" in r_inv.stderr
             and not any(k in f" {c} " for c in calls_inv for k in (" pull ", " up ", " backup ", " run ")),
             f"rc={r_inv.returncode} appels={calls_inv} err={r_inv.stderr.strip()[:120]}")
        cle_fictive.write_text("-----BEGIN " + "ENCRYPTED PRIVATE KEY-----\nZZ-TEST\n", encoding="ascii")
        phrase_fictive.write_text("\n", encoding="ascii")
        args_log.write_text("", encoding="utf-8")
        r_vide = _run_upd("0.6.0", "--oui", "--sans-sauvegarde")
        calls_vide = args_log.read_text(encoding="utf-8").splitlines()
        show("update.sh : phrase de passe vide refusee avant tout changement",
             r_vide.returncode != 0 and "phrase de passe vide" in r_vide.stderr and "Migration" in r_vide.stderr
             and not any(k in f" {c} " for c in calls_vide for k in (" pull ", " up ", " backup ", " run ")),
             f"rc={r_vide.returncode} appels={calls_vide} err={r_vide.stderr.strip()[:120]}")
        phrase_fictive.write_text("ZZ-TEST-phrase-fictive\n", encoding="ascii")
        # Present mais non lisible par l'utilisateur courant (simule par un dossier non vide a la place du fichier) :
        # avertissement seulement, la mise a jour continue.
        cle_fictive.unlink()
        cle_fictive.mkdir()
        (cle_fictive / "ZZ-TEST").write_text("x", encoding="ascii")
        args_log.write_text("", encoding="utf-8")
        r_ill = _run_upd("0.6.0", "--oui", "--sans-sauvegarde")
        calls_ill = args_log.read_text(encoding="utf-8").splitlines()
        show("update.sh : secrets presents mais illisibles : avertissement et pas de refus",
             r_ill.returncode == 0 and "Avertissement" in r_ill.stderr
             and "API le verifiera au demarrage" in r_ill.stderr
             and any(" pull" in c for c in calls_ill) and any(" up " in f" {c} " for c in calls_ill),
             f"rc={r_ill.returncode} appels={calls_ill} err={r_ill.stderr.strip()[:160]}")
        shutil.rmtree(cle_fictive)
        cle_fictive.write_text("-----BEGIN " + "ENCRYPTED PRIVATE KEY-----\nZZ-TEST\n", encoding="ascii")
        env_p.write_text("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.5.0\n", encoding="utf-8")
        env_p.chmod(0o600)
        r_bad = _run_upd("0.5.0/x", "--oui")
        show("update.sh : version invalide refusee", r_bad.returncode != 0 and "invalide" in r_bad.stderr, r_bad.stderr.strip())
        r_down = _run_upd("0.4.2", "--oui")
        show("update.sh : retour arriere (0.5.0 -> 0.4.2) refuse", r_down.returncode != 0 and "retour arriere" in r_down.stderr, r_down.stderr.strip())
        r_same = _run_upd("0.5.0", "--oui")
        show("update.sh : meme version (0.5.0) s'arrete proprement", r_same.returncode == 0 and "deja en version" in r_same.stdout, r_same.stdout.strip())
        r_nobk = _run_upd("0.6.0", "--oui")
        show("update.sh : sans KIKAN_BACKUP_RECIPIENT ni --sans-sauvegarde refuse", r_nobk.returncode != 0 and "KIKAN_BACKUP_RECIPIENT" in r_nobk.stderr, r_nobk.stderr.strip())
        r_ok = _run_upd("0.6.0", "--oui", "--sans-sauvegarde")
        mode_after = env_p.stat().st_mode & 0o777
        show("update.sh : mise a jour simulee reussit et preserve le mode 0600 de .env",
             r_ok.returncode == 0 and mode_after == 0o600 and "KIKAN_VERSION=0.6.0" in env_p.read_text(encoding="utf-8"),
             f"rc={r_ok.returncode} mode={oct(mode_after)} err={r_ok.stderr.strip()[:120]}")
        # Verification de la sauvegarde prealable (-T, status et sha256sum)
        bkp_dir = Path(tmpd) / "backups"
        bkp_dir.mkdir()
        arc_file = bkp_dir / "kikan-20261103-100000.tar.gz.age"
        arc_file.write_bytes(b"encrypted-backup-payload")
        import hashlib
        arc_sha = hashlib.sha256(arc_file.read_bytes()).hexdigest()
        (bkp_dir / "kikan-20261103-100000.tar.gz.age.sha256").write_text(f"{arc_sha}  kikan-20261103-100000.tar.gz.age\n", encoding="utf-8")
        env_p.write_text("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.5.0\nKIKAN_BACKUP_RECIPIENT=age1test\n", encoding="utf-8")
        env_p.chmod(0o600)
        fake_docker.write_text(
            '#!/usr/bin/env bash\n'
            'if [[ "$*" == *" status"* ]]; then\n'
            '  echo \'{"fichier":"kikan-20261103-100000.tar.gz.age","taille":24,"dernier_echec":null}\'\n'
            'fi\n'
            'exit 0\n',
            encoding="utf-8",
        )
        r_bkp = _run_upd("0.6.0", "--oui")
        show("update.sh : sauvegarde prealable avec verification status et sha256",
             r_bkp.returncode == 0 and "Sauvegarde verifiee" in r_bkp.stdout,
             f"rc={r_bkp.returncode} err={r_bkp.stderr.strip()[:120]}")
        # COMPOSE_FILE du .env (surcharge propre au site) : un -f sur la ligne de commande l'ignorerait et supprimerait la surcharge.
        args_log = Path(tmpd) / "docker_args.log"
        fake_docker.write_text('#!/usr/bin/env bash\necho "$*" >> "$(dirname "$0")/../docker_args.log"\nexit 0\n', encoding="utf-8")

        def _compose_calls(env_text, version="0.6.0"):
            env_p.write_text(env_text, encoding="utf-8")
            env_p.chmod(0o600)
            args_log.write_text("", encoding="utf-8")
            (Path(tmpd) / "faux_health_version.txt").write_text(version, encoding="utf-8")
            res = _run_upd(version, "--oui", "--sans-sauvegarde")
            calls = [c for c in args_log.read_text(encoding="utf-8").splitlines()
                     if c.startswith("compose") and (" pull" in c or " up " in f"{c} ")]
            return res, calls

        r_cf, calls_cf = _compose_calls("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.5.0\n"
                                        "COMPOSE_FILE=docker-compose.yml:docker-compose.ghcr.yml:docker-compose.site.yml\n")
        show("update.sh : COMPOSE_FILE du .env respecte (aucun -f passe a docker compose)",
             r_cf.returncode == 0 and len(calls_cf) >= 2 and all(" -f " not in f" {c} " for c in calls_cf),
             f"rc={r_cf.returncode} appels={calls_cf}")
        r_nf, calls_nf = _compose_calls("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.5.0\n")
        show("update.sh : sans COMPOSE_FILE, les fichiers compose ghcr sont passes explicitement",
             r_nf.returncode == 0 and len(calls_nf) >= 2
             and all("-f docker-compose.yml -f docker-compose.ghcr.yml" in c for c in calls_nf),
             f"rc={r_nf.returncode} appels={calls_nf}")
        # Passage a PostgreSQL 19 (docs/MIGRATION-POSTGRESQL-19.md) : le compose attend un volume neuf, l'ancienne base tourne encore.
        fake_docker.write_text(
            '#!/usr/bin/env bash\n'
            'D="$(dirname "$0")/.."\n'
            'echo "$*" >> "$D/docker_args.log"\n'
            'case "$*" in\n'
            '  *"config --volumes"*) cat "$D/faux_volumes.txt" ;;\n'
            '  *"ps -aq db"*) echo cid-fictif ;;\n'
            '  inspect*) cat "$D/faux_mount.txt" ;;\n'
            'esac\n'
            'exit 0\n', encoding="utf-8")

        def _garde_pg19(volumes, mount, version="0.6.0"):
            (Path(tmpd) / "faux_volumes.txt").write_text(volumes, encoding="utf-8")
            (Path(tmpd) / "faux_mount.txt").write_text(mount, encoding="utf-8")
            return _compose_calls("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.5.0\n", version)

        r_g1, calls_g1 = _garde_pg19("kikan_pgdata19\nkikan_certs\n", "kikan_kikan_pgdata \n")
        show("update.sh : base 16 en service et compose PostgreSQL 19 : arret avant tout pull ou up, rien redemarre",
             r_g1.returncode != 0 and "PostgreSQL 19" in r_g1.stderr and "MIGRATION-POSTGRESQL-19" in r_g1.stderr and not calls_g1
             and "etape 1" in r_g1.stderr and "etape 3" not in r_g1.stderr and "base vide" in r_g1.stderr,
             f"rc={r_g1.returncode} appels={calls_g1} err={r_g1.stderr.strip()[:120]}")
        r_g2, calls_g2 = _garde_pg19("kikan_pgdata19\nkikan_certs\n", "kikan_kikan_pgdata19 \n")
        show("update.sh : base deja migree (volume kikan_pgdata19) : la mise a jour continue",
             r_g2.returncode == 0 and len(calls_g2) >= 2, f"rc={r_g2.returncode} appels={calls_g2}")
        r_g3, calls_g3 = _garde_pg19("kikan_pgdata\nkikan_certs\n", "kikan_kikan_pgdata \n")
        show("update.sh : ancien compose (PostgreSQL 16) : la garde ne s'applique pas",
             r_g3.returncode == 0 and len(calls_g3) >= 2, f"rc={r_g3.returncode} appels={calls_g3}")
        r_g4, calls_g4 = _garde_pg19("kikan_pgdata19\n", "")
        show("update.sh : volume de la base non reconnu : la garde ne s applique pas",
             r_g4.returncode == 0 and len(calls_g4) >= 2, f"rc={r_g4.returncode} appels={calls_g4}")
        # Mode images publiees : le script ne remplace pas les fichiers compose, restes en PostgreSQL 16 quand on vise la 0.14.0 ou plus.
        for version, attendu_stop in (("0.14.0", True), ("0.14.0-rc.1", True), ("0.15.2", True), ("0.13.1", False)):
            r_v, calls_v = _garde_pg19("kikan_pgdata\nkikan_certs\n", "kikan_kikan_pgdata \n", version)
            show(f"update.sh : images publiees {version}, compose reste PostgreSQL 16 : " + ("arret avant pull et up" if attendu_stop else "la mise a jour continue"),
                 (r_v.returncode != 0 and "ne remplace pas les fichiers docker-compose" in r_v.stderr and "etape 1" in r_v.stderr and not calls_v)
                 if attendu_stop else (r_v.returncode == 0 and len(calls_v) >= 2),
                 f"rc={r_v.returncode} appels={calls_v} err={r_v.stderr.strip()[:120]}")
        r_v2, calls_v2 = _garde_pg19("kikan_pgdata19\n", "kikan_kikan_pgdata19 \n", "0.14.0")
        show("update.sh : images publiees 0.14.0, base deja sur kikan_pgdata19 : la mise a jour continue",
             r_v2.returncode == 0 and len(calls_v2) >= 2, f"rc={r_v2.returncode} appels={calls_v2}")
        # L'arret precede la sauvegarde : aucune sauvegarde (faite API en marche, donc a refaire) n'est lancee.
        (Path(tmpd) / "faux_volumes.txt").write_text("kikan_pgdata\n", encoding="utf-8")
        (Path(tmpd) / "faux_mount.txt").write_text("kikan_kikan_pgdata \n", encoding="utf-8")
        env_p.write_text("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.13.0\nKIKAN_BACKUP_RECIPIENT=age1test\n", encoding="utf-8")
        env_p.chmod(0o600)
        args_log.write_text("", encoding="utf-8")
        r_b = _run_upd("0.14.0", "--oui")
        show("update.sh : arret PostgreSQL 19 avant toute sauvegarde (aucun appel backup)",
             r_b.returncode != 0 and "backup" not in args_log.read_text(encoding="utf-8"),
             f"rc={r_b.returncode} err={r_b.stderr.strip()[:120]}")
        # Mode sources : un faux git sert le docker-compose.yml de la branche amont ; le git pull n'est lance qu'apres la garde.
        fake_git = bin_d / "git"
        fake_git.write_text(
            '#!/usr/bin/env bash\n'
            'D="$(dirname "$0")/.."\n'
            'echo "git $*" >> "$D/docker_args.log"\n'
            'case "$1" in\n'
            '  show) cat "$D/faux_amont.txt" ;;\n'
            'esac\n'
            'exit 0\n', encoding="utf-8")
        fake_git.chmod(0o755)

        def _sources(amont):
            (Path(tmpd) / "faux_amont.txt").write_text(amont, encoding="utf-8")
            env_p.write_text("POSTGRES_PASSWORD=test\n", encoding="utf-8")
            env_p.chmod(0o600)
            args_log.write_text("", encoding="utf-8")
            return _run_upd("--sources", "--oui", "--sans-sauvegarde"), args_log.read_text(encoding="utf-8")

        r_s1, log_s1 = _sources("volumes:\n  kikan_pgdata19:\n")
        show("update.sh : sources, la branche amont attend PostgreSQL 19 : arret avant git pull et avant up",
             r_s1.returncode != 0 and "git fetch" in log_s1 and "git pull" not in log_s1 and " up " not in f"{log_s1} " and "etape 1" in r_s1.stderr,
             f"rc={r_s1.returncode} log={log_s1.strip()[:160]} err={r_s1.stderr.strip()[:120]}")
        r_s2, log_s2 = _sources("volumes:\n  kikan_pgdata:\n")
        show("update.sh : sources, la branche amont reste en PostgreSQL 16 : git pull puis mise a jour",
             r_s2.returncode == 0 and "git pull --ff-only" in log_s2 and " up " in f"{log_s2} ", f"rc={r_s2.returncode} log={log_s2.strip()[:160]}")
        fake_git.unlink()

    # scripts/restore.sh : memes fichiers compose que update.sh (images publiees : -f docker-compose.yml -f docker-compose.ghcr.yml, sauf
    # COMPOSE_FILE ou depot Git), joue avec un faux docker sur une copie.
    with tempfile.TemporaryDirectory() as tmpr:
        shutil.copytree(ROOT / "scripts", Path(tmpr) / "scripts")
        (Path(tmpr) / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
        (Path(tmpr) / "docker-compose.ghcr.yml").write_text("services: {}\n", encoding="utf-8")
        (Path(tmpr) / "identity.txt").write_text("AGE-SECRET-KEY-FICTIVE\n", encoding="utf-8")
        bin_r = Path(tmpr) / "bin"
        bin_r.mkdir()
        faux = bin_r / "docker"
        faux.write_text('#!/usr/bin/env bash\necho "$*" >> "$(dirname "$0")/../docker_args.log"\nexit 0\n', encoding="utf-8")
        faux.chmod(0o755)
        log_r = Path(tmpr) / "docker_args.log"
        env_r = {k: v for k, v in os.environ.items() if k != "COMPOSE_FILE"}
        env_r["PATH"] = f"{bin_r}:{os.environ.get('PATH', '')}"

        def _restore(env_text, depot_git, *extra):
            (Path(tmpr) / ".env").write_text(env_text, encoding="utf-8")
            git_dir = Path(tmpr) / ".git"
            if depot_git:
                git_dir.mkdir(exist_ok=True)
            elif git_dir.exists():
                git_dir.rmdir()
            log_r.write_text("", encoding="utf-8")
            res = subprocess.run(["bash", str(Path(tmpr) / "scripts/restore.sh"), "archive.tar.gz.age", str(Path(tmpr) / "identity.txt"), *extra],
                                 cwd=tmpr, env=env_r, input="RESTAURER\n", capture_output=True, text=True)
            return res, [c for c in log_r.read_text(encoding="utf-8").splitlines() if c.startswith("compose")]

        r1, c1 = _restore("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.14.0\n", False, "--sans-sauvegarde-de-securite")
        show("restore.sh : images publiees (KIKAN_VERSION, sans COMPOSE_FILE) : les deux fichiers compose passes a chaque appel",
             r1.returncode == 0 and len(c1) >= 3 and all("-f docker-compose.yml -f docker-compose.ghcr.yml" in c for c in c1),
             f"rc={r1.returncode} appels={c1} err={r1.stderr.strip()[:120]}")
        r2, c2 = _restore("POSTGRES_PASSWORD=test\nKIKAN_VERSION=0.14.0\nCOMPOSE_FILE=docker-compose.yml:docker-compose.ghcr.yml\n", False,
                          "--sans-sauvegarde-de-securite")
        show("restore.sh : COMPOSE_FILE du .env respecte (aucun -f)",
             r2.returncode == 0 and len(c2) >= 3 and all(" -f " not in f" {c} " for c in c2), f"rc={r2.returncode} appels={c2}")
        r3, c3 = _restore("POSTGRES_PASSWORD=test\n", True)
        show("restore.sh : depot Git sans KIKAN_VERSION (methode sources) : aucun -f, sauvegarde de securite comprise",
             r3.returncode == 0 and len(c3) >= 4 and all(" -f " not in f" {c} " for c in c3), f"rc={r3.returncode} appels={c3}")
if (ROOT / "tests/run_all.sh").is_file():
    # Garde-fous de tests/run_all.sh, joues sur une copie avec un faux docker (aucune pile reelle touchee) et des secrets fictifs.
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory() as tmpd:
        (Path(tmpd) / "tests").mkdir()
        (Path(tmpd) / "docs" / "api").mkdir(parents=True)
        for _fn in ("tests/security_check.py", "tests/session_cookie_check.py", "tests/cleanup_test_data.sql",
                    "tests/generer_secrets_test.sh",
                    "docs/api/couverture-v1.yml", "docs/api/openapi-v1.json", "docs/api/guide-llm-v1.md"):
            (Path(tmpd) / _fn).write_text("", encoding="utf-8")
        shutil.copy(ROOT / "tests/run_all.sh", Path(tmpd) / "tests/run_all.sh")
        bin_d = Path(tmpd) / "bin"
        bin_d.mkdir()
        log_p = Path(tmpd) / "docker.log"
        exec_out_p = Path(tmpd) / "exec.out"
        (bin_d / "docker").write_text(
            '#!/usr/bin/env bash\n'
            'echo "$1 pg=${POSTGRES_PASSWORD:+present} args=$*" >> "$FAUX_DOCKER_LOG"\n'
            'if [ "$1" = inspect ] && [ -n "${FAUX_DB_PW:-}" ]; then echo "POSTGRES_PASSWORD=$FAUX_DB_PW"; fi\n'
            'if [ "$1" = compose ] && [[ "$*" == *" config --images"* ]]; then echo "faux-image-api"; echo "faux-image-api"; echo "faux-image-api"; fi\n'
            'if [ "$1" = exec ] && [[ "$*" == *"python -"* ]] && [ -n "${FAUX_EXEC_FILE:-}" ]; then\n'
            '  cat "$FAUX_EXEC_FILE"\n'
            '  exit "${FAUX_EXEC_RC:-0}"\n'
            'fi\n'
            'exit 0\n', encoding="utf-8")
        (bin_d / "curl").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        for f in bin_d.iterdir():
            f.chmod(0o755)
        base_env = {k: v for k, v in os.environ.items()
                    if k not in ("KIKAN_TEST_PREFIX", "POSTGRES_PASSWORD", "KIKAN_ADMIN_PASSWORD",
                                 "FAUX_DB_PW", "FAUX_EXEC_FILE", "FAUX_EXEC_RC")}
        base_env.update(PATH=f"{bin_d}{os.pathsep}{os.environ.get('PATH', '')}", FAUX_DOCKER_LOG=str(log_p))
        env_p = Path(tmpd) / ".env"

        def _run_all(*args, **extra):
            log_p.write_text("", encoding="utf-8")
            r = subprocess.run(["bash", str(Path(tmpd) / "tests/run_all.sh"), *args], cwd=tmpd,
                               env={**base_env, **extra}, capture_output=True, text=True, timeout=120)
            return r, log_p.read_text(encoding="utf-8")

        r1, log1 = _run_all(POSTGRES_PASSWORD="pg-fictif-session", KIKAN_ADMIN_PASSWORD="adm-fictif")
        show("run_all.sh : sans .env ni KIKAN_TEST_PREFIX, arret avant tout appel a docker",
             r1.returncode != 0 and "KIKAN_TEST_PREFIX" in r1.stderr and ".env" in r1.stderr and log1 == ""
             and "pg-fictif" not in r1.stdout + r1.stderr, f"rc={r1.returncode} docker={log1.split()} err={r1.stderr.strip()[:160]}")

        env_p.write_text("POSTGRES_PASSWORD=pg-fictif-env\nKIKAN_ADMIN_PASSWORD=adm-fictif\n", encoding="utf-8")
        r2, log2 = _run_all("security_check", FAUX_DB_PW="pg-fictif-volume")
        show("run_all.sh : base existante creee avec un autre mot de passe, arret sans recreer la pile",
             r2.returncode != 0 and "autre mot de passe" in r2.stderr and "compose" not in log2
             and "pg-fictif" not in r2.stdout + r2.stderr, f"rc={r2.returncode} docker={log2.split()} err={r2.stderr.strip()[:160]}")

        r3, log3 = _run_all("security_check", FAUX_DB_PW="pg-fictif-env", POSTGRES_PASSWORD="pg-fictif-session")
        show("run_all.sh : avec un .env, le mot de passe de la session ne passe pas a docker compose",
             "compose pg=" in log3 and "pg=present" not in log3 and "autre mot de passe" not in r3.stderr,
             f"rc={r3.returncode} docker={log3.split()[:6]}")

        env_p.unlink()
        r4, log4 = _run_all("security_check", KIKAN_TEST_PREFIX="kt-hygiene", POSTGRES_PASSWORD="pg-fictif-session",
                            KIKAN_ADMIN_PASSWORD="adm-fictif")
        show("run_all.sh : sans .env mais avec KIKAN_TEST_PREFIX, la pile separee demarre",
             "compose pg=present" in log4 and "ARRET" not in r4.stderr, f"rc={r4.returncode} err={r4.stderr.strip()[:160]}")

        exec_out_p.write_text(
            "PASS connexion\n"
            "FAIL cookie HttpOnly | kikan_session=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZG1pbiJ9.sig123456; Path=/api\n"
            "FAIL jeton | Bearer tok-secret-fictif {\"password\":\"adm-fictif\",\"access_token\":\"kikan_abcdefghijklmno\"}\n",
            encoding="utf-8",
        )
        r5, _ = _run_all("security_check", KIKAN_TEST_PREFIX="kt-hygiene", POSTGRES_PASSWORD="pg-fictif-session",
                         KIKAN_ADMIN_PASSWORD="adm-fictif", FAUX_EXEC_FILE=str(exec_out_p), FAUX_EXEC_RC="1")
        out5 = r5.stdout + r5.stderr
        show("run_all.sh : detail des lignes FAIL affiche avec nom de suite et secrets masques",
             r5.returncode == 1 and "ECHEC security_check" in out5 and "Details des echecs" in out5
             and "FAIL cookie HttpOnly" in out5 and "FAIL jeton" in out5
             and all(s not in out5 for s in ("eyJhbGciOiJIUzI1NiJ9", "sig123456", "tok-secret-fictif", "adm-fictif", "kikan_abcdefghijklmno")),
             f"rc={r5.returncode} out={out5[-300:]}")

        exec_out_p.write_text(
            "PASS connexion\n"
            "Traceback (most recent call last):\n"
            '  File "<stdin>", line 247, in <module>\n'
            "sqlalchemy.exc.NoResultFound: No row was found when one was required\n",
            encoding="utf-8",
        )
        r6, _ = _run_all("security_check", KIKAN_TEST_PREFIX="kt-hygiene", POSTGRES_PASSWORD="pg-fictif-session",
                         KIKAN_ADMIN_PASSWORD="adm-fictif", FAUX_EXEC_FILE=str(exec_out_p), FAUX_EXEC_RC="1")
        out6 = r6.stdout + r6.stderr
        show("run_all.sh : trace complete affichee meme pour une exception hors *Error (NoResultFound)",
             r6.returncode == 1 and 'File "<stdin>", line 247' in out6 and "sqlalchemy.exc.NoResultFound" in out6,
             f"rc={r6.returncode} out={out6[-300:]}")

        exec_out_p.write_text("PASS ok\n", encoding="utf-8")
        r7, log7 = _run_all("session_cookie_check", KIKAN_TEST_PREFIX="kt-hygiene", POSTGRES_PASSWORD="pg-fictif-session",
                            KIKAN_ADMIN_PASSWORD="adm-fictif", FAUX_EXEC_FILE=str(exec_out_p), FAUX_EXEC_RC="0")
        show("run_all.sh : session_cookie_check tourne sans le planificateur de l'API",
             r7.returncode == 0 and "planificateur-off.override.yml" in log7,
             f"rc={r7.returncode} log={log7[:240]}")

        # Suites en deux parties (CI) : chaque suite d'un passage complet est jouee par une partie et une seule, et une valeur ou
        # une combinaison qui ne jouerait rien est refusee avant tout appel a docker (jamais verte a vide).
        for _nom in re.findall(r"\b([a-z0-9_]+_check|functional_smoke)\b", (ROOT / "tests/run_all.sh").read_text(encoding="utf-8")):
            if _nom not in ("hygiene_check", "revue_mecanique_check", "hooks_claude_check"):
                (Path(tmpd) / "tests" / f"{_nom}.py").write_text("", encoding="utf-8")
        exec_out_p.write_text("PASS ok\n", encoding="utf-8")

        def _suites(*args):
            r, log = _run_all(*args, KIKAN_TEST_PREFIX="kt-hygiene", POSTGRES_PASSWORD="pg-fictif-session",
                              KIKAN_ADMIN_PASSWORD="adm-fictif", FAUX_EXEC_FILE=str(exec_out_p), FAUX_EXEC_RC="0")
            resume = r.stdout.split("Resume ====", 1)[-1].split("Details des echecs", 1)[0]
            return r, log, re.findall(r"^(\S+(?: \([a-z]+\))?)\s+(?:PASS=|OK|ECHEC)", resume, re.M)

        _, _, tout = _suites()
        _, _, partie1 = _suites("--partie=1")
        _, _, partie2 = _suites("--partie=2")
        show("run_all.sh --partie : les deux parties couvrent exactement toutes les suites d'un passage complet, sans doublon",
             len(tout) > 100 and partie1 and partie2 and sorted(partie1 + partie2) == sorted(tout)
             and not set(partie1) & set(partie2),
             f"tout={len(tout)} p1={len(partie1)} p2={len(partie2)} manquantes={sorted(set(tout) - set(partie1 + partie2))[:5]}")
        show("run_all.sh --partie : deux moities de taille comparable",
             partie1 and partie2 and abs(len(partie1) - len(partie2)) <= len(tout) // 4, f"p1={len(partie1)} p2={len(partie2)}")
        for _args in (["--partie=0"], ["--partie=3"], ["--partie="], ["--partie=1", "security_check"],
                      ["--partie=2", "--partie=1"], ["--partie=1", "--avec-navigateur"]):
            r, log, _ = _suites(*_args)
            show(f"run_all.sh {' '.join(_args)} : refus (code 2) avant tout appel a docker",
                 r.returncode == 2 and log == "", f"rc={r.returncode} docker={log.split()[:4]}")

_ci = ROOT / ".github/workflows/ci.yml"
try:
    import yaml as _yaml
except ImportError:
    _yaml = None  # la verification obligatoire 'Hygiene du depot' installe PyYAML : ces controles y tournent toujours
    print("SKIP forme de ci.yml (PyYAML absent)")
if _ci.is_file() and _yaml:
    _jobs = _yaml.safe_load(_ci.read_text(encoding="utf-8"))["jobs"]
    _commandes = lambda j: "\n".join(str(st.get("run", "")) for st in _jobs.get(j, {}).get("steps", []))
    _par_nom = {j.get("name"): (cle, j) for cle, j in _jobs.items()}
    _cle, _verdict = _par_nom.get("Suites de tests (pile complete)", ("", {}))
    _besoins = _verdict.get("needs")
    _besoins = [_besoins] if isinstance(_besoins, str) else (_besoins or [])
    show("ci.yml : la verification obligatoire des suites juge les deux parties et ne peut etre ni ignoree ni verte a tort",
         _besoins == ["suites"] and "always()" in str(_verdict.get("if", ""))
         and '"$RESULTAT" = success' in _commandes(_cle)
         and "needs.suites.result" in str(_verdict.get("steps", "")), f"needs={_besoins} if={_verdict.get('if')}")
    _strategie = _jobs.get("suites", {}).get("strategy", {})
    show("ci.yml : les suites tournent en deux parties independantes",
         _strategie.get("fail-fast") is False and _strategie.get("matrix", {}).get("partie") == [1, 2]
         and "bash tests/run_all.sh --partie=${{ matrix.partie }}" in _commandes("suites"), _strategie)
    _a11y = _jobs.get("accessibilite_parties", {})
    _strategie_a11y = _a11y.get("strategy", {})
    show("ci.yml : l'audit d'accessibilite tourne en deux parties independantes, toujours bloquant sur critiques et graves",
         _strategie_a11y.get("fail-fast") is False and _strategie_a11y.get("matrix", {}).get("partie") == [1, 2]
         and "run_e2e.sh --accessibilite --partie=${{ matrix.partie }}" in _commandes("accessibilite_parties")
         and "critical,serious" in str(_a11y) and "continue-on-error" not in str(_a11y)
         and "run_e2e.sh --accessibilite" not in _commandes("navigateur")
         and "proxy_confiance_check.sh" in _commandes("navigateur") and "run_e2e.sh" in _commandes("navigateur"), sorted(_jobs))
    _cle, _verdict = _par_nom.get("Accessibilite (axe-core)", ("", {}))
    _besoins = _verdict.get("needs")
    _besoins = [_besoins] if isinstance(_besoins, str) else (_besoins or [])
    show("ci.yml : le verdict d'accessibilite juge les deux parties, leur couverture, et ne peut etre ni ignore ni vert a tort",
         _besoins == ["accessibilite_parties"] and "always()" in str(_verdict.get("if", ""))
         and '"$RESULTAT" = success' in _commandes(_cle) and "node verifier_parties.mjs" in _commandes(_cle)
         and "needs.accessibilite_parties.result" in str(_verdict.get("steps", ""))
         and "continue-on-error" not in str(_verdict), f"needs={_besoins} if={_verdict.get('if')}")

if (ROOT / "tests/e2e/run_e2e.sh").is_file():
    # Option --partie de tests/e2e/run_e2e.sh, jouee sur une copie avec un faux docker : la partie demandee atteint le
    # navigateur de test, et une valeur ou une combinaison invalide est refusee avant tout appel a docker.
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory() as tmpe:
        for _sous in ("tests/e2e", "scripts", "bin"):
            (Path(tmpe) / _sous).mkdir(parents=True)
        shutil.copy(ROOT / "tests/e2e/run_e2e.sh", Path(tmpe) / "tests/e2e/run_e2e.sh")
        (Path(tmpe) / "tests/generer_secrets_test.sh").write_text("exit 0\n", encoding="utf-8")
        (Path(tmpe) / "scripts/demo.sh").write_text("exit 0\n", encoding="utf-8")
        (Path(tmpe) / "bin/docker").write_text(
            '#!/usr/bin/env bash\n'
            'echo "partie=${KIKAN_A11Y_PARTIE-absente} args=$*" | tr "\\n" " " >> "$FAUX_DOCKER_LOG"; echo >> "$FAUX_DOCKER_LOG"\n'
            'if [[ "$*" == *" config --images"* ]]; then echo "faux-api"; fi\n'
            'exit 0\n', encoding="utf-8")
        (Path(tmpe) / "bin/docker").chmod(0o755)
        _log_e = Path(tmpe) / "docker.log"

        def _run_e2e(*args):
            _log_e.write_text("", encoding="utf-8")
            r = subprocess.run(["bash", str(Path(tmpe) / "tests/e2e/run_e2e.sh"), *args], cwd=tmpe, capture_output=True,
                               text=True, timeout=120, env={**os.environ, "KIKAN_A11Y_PARTIE": "heritee",
                               "FAUX_DOCKER_LOG": str(_log_e), "PATH": f"{Path(tmpe) / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"})
            return r, _log_e.read_text(encoding="utf-8").splitlines()

        for _args, _attendue in ((["--accessibilite", "--partie=2"], "2"), (["--accessibilite"], "")):
            r, log = _run_e2e(*_args)
            _nav = [c for c in log if "--shm-size" in c]
            show(f"run_e2e.sh {' '.join(_args)} : partie transmise au navigateur (valeur heritee du terminal ignoree)",
                 r.returncode == 0 and len(_nav) == 1 and _nav[0].startswith(f"partie={_attendue} ")
                 and "-e KIKAN_A11Y_PARTIE " in _nav[0], f"rc={r.returncode} appels={_nav} err={r.stderr[-160:]}")
        for _args in (["--accessibilite", "--partie=0"], ["--accessibilite", "--partie=3"], ["--accessibilite", "--partie="],
                      ["--accessibilite", "--partie=1", "--partie=2"], ["--partie=1"], ["--captures", "--partie=1"]):
            r, log = _run_e2e(*_args)
            show(f"run_e2e.sh {' '.join(_args)} : refus (code 2) avant tout appel a docker",
                 r.returncode == 2 and not log, f"rc={r.returncode} docker={log[:2]}")

# Publication : rien n'est publie si la CI du commit etiquete n'est pas verte (scripts/ci_verte.py, joue avec de fausses reponses
# de l'API GitHub).
if (ROOT / "scripts/ci_verte.py").is_file():
    sys.path.insert(0, str(ROOT / "scripts"))
    import ci_verte

    _sha = "a" * 40

    def _passage(**champs):
        return {"id": 7, "run_number": 7, "head_sha": _sha, "head_branch": "main", "event": "push",
                "status": "completed", "conclusion": "success", **champs}

    def _job(conclusion="success", nom="Hygiene"):
        return {"name": nom, "status": "completed", "conclusion": conclusion}

    def _refus(passages, jobs=None, total=None):
        jobs = [_job()] if jobs is None else jobs

        def lire(chemin):
            if "/jobs" in chemin:
                return {"total_count": len(jobs) if total is None else total, "jobs": jobs}
            return {"workflow_runs": passages}

        return ci_verte.motif_de_refus("o/d", _sha, lire)

    show("ci_verte : CI verte du commit sur main, publication acceptee", _refus([_passage()]) is None, _refus([_passage()]))
    _cas = {
        "aucun passage": ([], None, None),
        "en attente": ([_passage(status="queued", conclusion=None)], None, None),
        "en cours": ([_passage(status="in_progress", conclusion=None)], None, None),
        "rouge": ([_passage(conclusion="failure")], None, None),
        "annulee": ([_passage(conclusion="cancelled")], None, None),
        "ignoree": ([_passage(conclusion="skipped")], None, None),
        "autre commit": ([_passage(head_sha="b" * 40)], None, None),
        "autre branche": ([_passage(head_branch="essai")], None, None),
        "passage de demande de fusion": ([_passage(event="pull_request")], None, None),
        "plus recent rouge": ([_passage(), _passage(id=8, run_number=8, conclusion="failure")], None, None),
        "un job ignore": ([_passage()], [_job(), _job("skipped")], None),
        "un job rouge": ([_passage()], [_job("failure")], None),
        "aucun job": ([_passage()], [], None),
        "liste de jobs incomplete": ([_passage()], [_job()], 200),
    }
    for _nom, (_passages, _jobs_ci, _total) in _cas.items():
        _motif = _refus(_passages, _jobs_ci, _total)
        show(f"ci_verte : {_nom}, publication refusee", isinstance(_motif, str) and _motif != "", _motif)

    def _api_en_panne(chemin):
        raise OSError("API indisponible")

    show("ci_verte : API illisible, publication refusee (code 1)",
         ci_verte.main({"GITHUB_REPOSITORY": "o/d"}, lire=_api_en_panne, commit=lambda: _sha) == 1)
    show("ci_verte : code 0 seulement quand la CI est verte",
         ci_verte.main({"GITHUB_REPOSITORY": "o/d"}, commit=lambda: _sha,
                       lire=lambda c: {"total_count": 1, "jobs": [_job()]} if "/jobs" in c else {"workflow_runs": [_passage()]}) == 0)
else:
    show("scripts/ci_verte.py present", False)

_publication = ROOT / ".github/workflows/release.yml"
if _publication.is_file() and _yaml:
    _doc = _yaml.safe_load(_publication.read_text(encoding="utf-8"))
    _pub = _doc["jobs"]
    _garde = _pub.get("ci_verte", {})
    show("release.yml : les images attendent la CI verte et la version attend les images, sans condition qui contourne",
         "python3 scripts/ci_verte.py" in "\n".join(str(st.get("run", "")) for st in _garde.get("steps", []))
         and _pub["images"].get("needs") == "ci_verte" and _pub["release"].get("needs") == "images"
         and not any("if" in j or "continue-on-error" in str(j) for j in _pub.values()), sorted(_pub))
    show("release.yml : aucun droit par defaut, chaque job n'a que le sien",
         _doc.get("permissions") == {}
         and {nom: j.get("permissions") for nom, j in _pub.items()} == {
             "ci_verte": {"actions": "read", "contents": "read"},
             "images": {"contents": "read", "packages": "write"},
             "release": {"contents": "write"}},
         {nom: j.get("permissions") for nom, j in _pub.items()})

# Banc n8n (manuel) : le faux Kikan n'ecoute jamais sur toutes les interfaces (alerte CodeQL py/bind-socket-all-network-interfaces).
_banc = ROOT / "tests/n8n_banc_reel.py"
if _banc.is_file():
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("_banc_n8n", _banc)
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    _lire = getattr(_mod, "adresse_ecoute", None)
    _desktop = [_lire(pf, lambda: "172.17.0.1") for pf in ("win32", "darwin")] if _lire else []
    _linux = _lire("linux", lambda: "172.17.0.1\n") if _lire else ""
    show("n8n_banc_reel.py : boucle locale avec Docker Desktop, passerelle du pont Docker sous Linux, jamais toutes les interfaces",
         _desktop == ["127.0.0.1", "127.0.0.1"] and _linux == "172.17.0.1"
         and '"0.0.0.0"' not in _banc.read_text(encoding="utf-8"), f"desktop={_desktop} linux={_linux!r}")
    _refus = []
    for _valeur in ("", "0.0.0.0", "::", "pas une adresse"):
        try:
            _lire("linux", lambda v=_valeur: v)
        except (RuntimeError, TypeError):
            _refus.append(_valeur)
    show("n8n_banc_reel.py : passerelle Docker introuvable ou non bornee refusee", _lire is not None and len(_refus) == 4, _refus)

# Dependances Python des images : versions figees, auditees en CI et suivies par Dependabot. Une image n'installe aucun paquet
# hors d'un fichier requirements.txt, sinon il echapperait aux trois.
_dependabot = (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
_libres, _non_figes, _non_audites, _non_suivis = [], [], [], []
for _dockerfile in (p for p in files if Path(p).name == "Dockerfile"):
    _image = Path(_dockerfile).parent.as_posix()
    _instructions = re.sub(r"\\\n", " ", texts.get(_dockerfile, ""))
    _installs = re.findall(r"\bpip3? +install([^&;|\n]*)", _instructions)
    for _args in _installs:
        if [Path(a).name for a in _args.split() if not a.startswith("-")] != ["requirements.txt"] or "-r" not in _args.split():
            _libres.append(f"{_dockerfile}: pip install{_args.rstrip()}")
    if not _installs:
        continue
    _exigences = texts.get(f"{_image}/requirements.txt", "")
    _lignes = [li.strip() for li in _exigences.splitlines() if li.strip() and not li.strip().startswith("#")]
    _non_figes += [f"{_image}: {li}" for li in _lignes if not re.fullmatch(r"[A-Za-z0-9._-]+==[0-9][0-9A-Za-z.]*", li)]
    if not _lignes:
        _non_figes.append(f"{_image}: requirements.txt absent ou vide")
    if f"$PWD/{_image}/requirements.txt:/r.txt:ro" not in texts.get(".github/workflows/ci.yml", ""):
        _non_audites.append(_image)
    if not re.search(rf"package-ecosystem: pip\n(?:    .*\n)*?    director(?:y: |ies: \[[^\]]*)/{_image}\b", _dependabot):
        _non_suivis.append(_image)
show("images : aucun paquet Python installe hors d'un requirements.txt", not _libres, _libres)
show("images : toutes les versions Python sont figees (nom==version)", not _non_figes, _non_figes)
show("images : chaque requirements.txt est audite par la CI (tests/audit_deps.py)", not _non_audites, _non_audites)
show("images : chaque requirements.txt est suivi par Dependabot", not _non_suivis, _non_suivis)
_trivy = re.findall(r"uses: aquasecurity/trivy-action@[0-9a-f]{40}.*\n +with:\n +image-ref: (\S+)", texts.get(".github/workflows/ci.yml", ""))
show("ci.yml : Trivy analyse les images api, web, converter et sauvegarde",
     {"kikan-api", "kikan-web", "kikan-converter", "kikan-backup"} <= set(_trivy), _trivy)

bad_json = []
for p in files:
    if p.endswith(".json") and texts.get(p):
        try:
            json.loads(texts[p])
        except ValueError:
            bad_json.append(p)
show("les fichiers JSON sont valides", not bad_json, bad_json)
# Exemple n8n des webhooks (docs/WEBHOOKS-N8N.json) : n8n lit le corps brut dans parameters.options.rawBody, pas a la
# racine de parameters (sans corps brut, le noeud Code echoue et Kikan recoit un 500) ; un test sur "doublon" doit
# preceder l'aiguillage par type, sinon un identifiant deja vu relance l'action (docs/WEBHOOKS.md, regle 4 du paragraphe 3).
n8n = texts.get("docs/WEBHOOKS-N8N.json")
if n8n is not None:
    flux = json.loads(n8n)
    noeuds = flux.get("nodes", [])
    webhooks = [n for n in noeuds if n.get("type") == "n8n-nodes-base.webhook"]
    show("exemple n8n : un seul noeud Webhook", len(webhooks) == 1, len(webhooks))
    if webhooks:
        params = webhooks[0].get("parameters", {})
        show("exemple n8n : rawBody dans parameters.options, jamais a la racine de parameters",
             params.get("options", {}).get("rawBody") is True and "rawBody" not in params,
             sorted(params))

    def _cibles(nom):
        return [c.get("node") for sorties in flux.get("connections", {}).get(nom, {}).get("main", []) for c in sorties]

    aiguillages = [n for n in noeuds if n.get("type") == "n8n-nodes-base.switch"]
    tests_doublon = [n for n in noeuds if n.get("type") == "n8n-nodes-base.if"
                     and any("doublon" in str(c.get("leftValue", ""))
                             for c in n.get("parameters", {}).get("conditions", {}).get("conditions", []))]
    show("exemple n8n : un test sur doublon precede l'aiguillage par type",
         len(aiguillages) == 1 and len(tests_doublon) == 1
         and tests_doublon[0].get("name") in _cibles("Repondre 200")
         and aiguillages[0].get("name") in _cibles(tests_doublon[0].get("name"))
         and aiguillages[0].get("name") not in _cibles("Repondre 200"),
         [n.get("name") for n in tests_doublon])
try:
    import yaml
    bad_yaml = []
    for p in files:
        if p.endswith((".yml", ".yaml")) and texts.get(p):
            try:
                list(yaml.safe_load_all(texts[p]))
            except yaml.YAMLError as exc:
                bad_yaml.append(f"{p}: {str(exc)[:80]}")
    show("les fichiers YAML sont valides", not bad_yaml, bad_yaml)
except ImportError:
    print("SKIP validation YAML (PyYAML absent)")

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
