#!/usr/bin/env bash
# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
#
# Pilote du banc : pile Kikan de TEST jetable, telechargement des modeles, passages par modele, test d'isolement du cache,
# rapport, puis destruction de la pile. Fonctionne sous Linux, macOS (Docker Desktop) et Windows (Git Bash + Docker Desktop).
#
#   ./banc.sh pile                      # cree et amorce la pile Kikan de test (KIKAN_TEST_PREFIX, kt-banc par defaut)
#   ./banc.sh telecharger [cles...]     # seule etape avec Internet : modeles epingles (SHA-256) dans le volume kikan-banc-modeles
#   ./banc.sh modele <cle> [options]    # demarre llama-server avec ce modele et joue les scenarios (reprise automatique)
#   ./banc.sh isolation <cle>           # deux conversations simultanees avec des canaris distincts (--parallel 2)
#   ./banc.sh cache-hybride <cle>       # controle : le prompt est-il relu en entier a chaque tour (modeles hybrides) ?
#   ./banc.sh rapport                   # rapport Markdown dans resultats/rapport.md
#   ./banc.sh tests                     # tests unitaires du banc (sans modele ni Kikan)
#   ./banc.sh fin                       # detruit la pile Kikan de test et arrete llama-server (les modeles restent)
#
# Variables : BANC_CPUS (16), BANC_MEMOIRE (32g), BANC_THREADS (= BANC_CPUS), BANC_CTX (16384), KIKAN_TEST_PREFIX (kt-banc),
# KIKAN_TEST_API_PORT (8097).
# Serveur de modele natif sur l'hote (macOS avec Metal, voir macos/llm-natif.sh) : BANC_LLM_URL (par exemple
# http://host.docker.internal:8080), BANC_LLM_CLE et BANC_LLM_NOM facultatifs. Le service llm n'est alors pas demarre.
# Tout le script est un seul bloc { ... } : Bash le lit en entier avant de l'executer. Un script lu au fil de l'eau qui est
# modifie pendant qu'il tourne peut reprendre au mauvais endroit (incident du 30/11 : une partie de "fin" executee).
{
set -euo pipefail
cd "$(dirname "$0")"
export MSYS_NO_PATHCONV=1

PFX="${KIKAN_TEST_PREFIX:-kt-banc}"
case "$PFX" in
  kikan|kiktest|"") echo "ARRET : KIKAN_TEST_PREFIX=$PFX est reserve (pile de travail ou pile de tests partagee)." >&2; exit 2 ;;
esac
export KIKAN_TEST_PREFIX="$PFX"
export BANC_CPUS="${BANC_CPUS:-16}" BANC_MEMOIRE="${BANC_MEMOIRE:-32g}"
export BANC_THREADS="${BANC_THREADS:-$BANC_CPUS}"
export BANC_UID="${BANC_UID:-$(id -u)}" BANC_GID="${BANC_GID:-$(id -g)}"
RACINE="../.."   # racine du depot Kikan (chemin relatif : valable sous Git Bash, Linux et macOS)
ETAT="etat"
mkdir -p "$ETAT" resultats

dc_kikan() {
  KIKAN_PREFIX="$PFX" KIKAN_API_PORT="${KIKAN_TEST_API_PORT:-8097}" \
    docker compose -p "$PFX" --project-directory "$RACINE" -f "$RACINE/docker-compose.yml" --env-file "$ETAT/kikan.env" "$@"
}
dc_banc() { docker compose -f compose.yaml "$@"; }
# Serveur du modele natif sur l'hote : service banc-hote (sans le service llm), sinon service banc.
LLM_HOTE="${BANC_LLM_URL:+1}"
if [ -n "$LLM_HOTE" ]; then BANC_SERVICE=banc-hote; export BANC_LLM_HOTE=1; else BANC_SERVICE=banc; fi
dc_run() { dc_banc --profile "$BANC_SERVICE" build "$BANC_SERVICE" >/dev/null && dc_banc --profile "$BANC_SERVICE" run --rm "$BANC_SERVICE" "$@"; }

hote() {
  # Processeur de l'hote, tel que le voit le systeme hote (le conteneur ne voit que la VM de Docker Desktop sous macOS).
  case "$(uname -s)" in
    Darwin) echo "$(sysctl -n machdep.cpu.brand_string) ; $(sysctl -n hw.physicalcpu) coeurs ; $(( $(sysctl -n hw.memsize) / 1073741824 )) Go ; macOS $(sw_vers -productVersion)" ;;
    MINGW*|MSYS*|CYGWIN*) powershell.exe -NoProfile -Command "\$c=Get-CimInstance Win32_Processor; \$m=[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB); \"\$(\$c.Name.Trim()) ; \$(\$c.NumberOfCores) coeurs ; \$m Go ; Windows \$([Environment]::OSVersion.Version)\"" | tr -d '\r' ;;
    *) echo "$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2- | xargs) ; $(nproc) fils ; $(( $(grep MemTotal /proc/meminfo | awk '{print $2}') / 1048576 )) Go ; $(uname -sr)" ;;
  esac
}
export BANC_HOTE="${BANC_HOTE:-$(hote) ; Docker $(docker version --format '{{.Server.Version}} {{.Server.Arch}}')}"

attendre_api() {
  for _ in $(seq 1 90); do
    docker exec "$PFX-api" python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)" \
      >/dev/null 2>&1 && return 0
    sleep 2
  done
  echo "L'API de la pile $PFX ne repond pas" >&2; return 1
}

PY=python3; "$PY" -c "" >/dev/null 2>&1 || PY=python
secret() { "$PY" -c "import secrets; print(secrets.token_urlsafe(24))"; }

cmd_pile() {
  if docker ps -a --format '{{.Names}}' | grep -qx "$PFX-api"; then
    echo "La pile $PFX existe deja : ./banc.sh fin pour la detruire d'abord." >&2; exit 2
  fi
  umask 077
  [ -d "$ETAT/kikan.json" ] && rmdir "$ETAT/kikan.json"   # dossier vide laisse par un montage Docker sans fichier
  # Secrets propres a cette pile jetable : generes ici, jamais affiches.
  { echo "POSTGRES_PASSWORD=$(secret)"; echo "KIKAN_ADMIN_USER=admin"; echo "KIKAN_ADMIN_PASSWORD=$(secret)";
    echo "KIKAN_SECRET_KEY=$(secret)$(secret)"; echo "KIKAN_ENV=development"; echo "KIKAN_UPDATE_CHECK=false"; } > "$ETAT/kikan.env"
  echo "Pile Kikan de test $PFX : construction et demarrage (db, converter, api)..."
  dc_kikan up -d --build db converter api >/dev/null
  attendre_api
  echo "Amorcage des donnees fictives..."
  ADMIN_PW="$(grep '^KIKAN_ADMIN_PASSWORD=' "$ETAT/kikan.env" | cut -d= -f2-)"
  docker exec -i -e "TEST_ADMIN_PASSWORD=$ADMIN_PW" "$PFX-api" python - < amorcage/amorcer_kikan.py > "$ETAT/kikan.json"
  unset ADMIN_PW
  reseau
  docker network connect kikan-banc-interne "$PFX-api"
  echo "Pile $PFX prete, rattachee au reseau interne du banc (secrets dans $ETAT/, hors depot)."
}

cmd_telecharger() {
  dc_banc --profile telechargement build telechargement >/dev/null
  dc_banc --profile telechargement run --rm telechargement banc.telecharger "$@"
}

fichier_de() {
  "$PY" -c 'import json, sys
print(next((m["fichier"] for m in json.load(open("modeles.json", encoding="utf-8"))["modeles"] if m["cle"] == sys.argv[1]), ""))' "$1"
}

reseau() {
  docker network inspect kikan-banc-interne >/dev/null 2>&1 || docker network create --internal kikan-banc-interne >/dev/null
}

demarrer_llm() {
  local cle="$1" parallele="${2:-1}" cache_ram="${3:-8192}"
  reseau
  if [ -n "$LLM_HOTE" ]; then   # la cle sert alors d'etiquette (par exemple qwen3.5-4b-mlx pour un modele MLX)
    echo "Serveur de modele de l'hote : $BANC_LLM_URL (demarre hors Docker, par exemple par macos/llm-natif.sh)"
    return 0
  fi
  export BANC_MODELE="$cle" BANC_FICHIER="$(fichier_de "$cle")" BANC_PARALLELE="$parallele" BANC_CACHE_RAM="$cache_ram"
  [ -n "$BANC_FICHIER" ] || { echo "Modele inconnu : $cle" >&2; exit 2; }
  dc_banc up -d --force-recreate --wait llm >/dev/null
}

exiger_pile() {
  # Sans ce fichier, Docker creerait un dossier a sa place (montage du secret) : on s'arrete avant.
  [ -f "$ETAT/kikan.json" ] || { echo "Pile Kikan de test absente ou non amorcee : ./banc.sh pile" >&2; exit 2; }
}

cmd_modele() {
  local cle="$1"; shift
  exiger_pile
  demarrer_llm "$cle" 1
  dc_run banc.executer --modele "$cle" "$@"
}

cmd_isolation() {
  local cle="$1"; shift
  exiger_pile
  local valeurs="8192 0"
  [ -n "$LLM_HOTE" ] && valeurs="${BANC_CACHE_RAM:-8192}"   # serveur de l'hote : un seul reglage, celui de son lancement
  for cache in $valeurs; do
    demarrer_llm "$cle" 2 "$cache"
    dc_run banc.isolation --modele "$cle" --cache-ram "$cache" "$@"       || echo "CONTAMINATION DETECTEE (cache-ram=$cache) : voir resultats/isolation-$cle-cram$cache-*.json"
  done
}

cmd_cache_hybride() {
  local cle="$1"; shift
  exiger_pile
  demarrer_llm "$cle" 1
  dc_run banc.cache_hybride --modele "$cle" "$@"
}

cmd_rapport() {
  exiger_pile
  dc_banc --profile banc-hote build banc-hote >/dev/null
  dc_banc --profile banc-hote run --rm --no-deps banc-hote banc.rapport "$@"
}

cmd_tests() {
  dc_banc --profile banc build banc >/dev/null
  local guide; guide="$(cd ../../docs/api && (pwd -W 2>/dev/null || pwd))/guide-llm-v1.md"
  docker run --rm --read-only --network none -v "$guide:/guide/guide-llm-v1.md:ro" -e BANC_GUIDE=/guide/guide-llm-v1.md     kikan-banc:0.1.0 unittest discover -s tests -v
}

cmd_fin() {
  dc_banc --profile banc --profile banc-hote --profile telechargement down --remove-orphans >/dev/null 2>&1 || true
  if [ -f "$ETAT/kikan.env" ]; then
    docker network disconnect kikan-banc-interne "$PFX-api" >/dev/null 2>&1 || true
    dc_kikan down -v --remove-orphans >/dev/null 2>&1 || true
  fi
  docker network rm kikan-banc-interne >/dev/null 2>&1 || true
  rm -f "$ETAT/kikan.env"; rm -rf "$ETAT/kikan.json"
  echo "Pile $PFX detruite (conteneurs, reseaux, volumes). Les modeles restent dans le volume kikan-banc-modeles."
}

action="${1:-}"; shift || true
case "$action" in
  pile) cmd_pile ;;
  telecharger) cmd_telecharger "$@" ;;
  modele) cmd_modele "$@" ;;
  isolation) cmd_isolation "$@" ;;
  cache-hybride) cmd_cache_hybride "$@" ;;
  rapport) cmd_rapport "$@" ;;
  tests) cmd_tests ;;
  fin) cmd_fin ;;
  *) sed -n '4,20p' "$0"; exit 1 ;;
esac
exit $?
}
