#!/usr/bin/env bash
# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
#
# Passage natif sur macOS (Apple Silicon) : llama-server de Homebrew tourne HORS de Docker, sur le GPU Apple (Metal) ;
# la pile Kikan de test et l'executeur du banc restent dans Docker et joignent llama-server par host.docker.internal.
# But : estimer ce qu'apporterait un Mac Studio comme serveur d'inference (voir README.md, limites).
#
#   brew install llama.cpp                          # une fois ; la version est relevee dans les resultats
#   ../banc.sh pile                                 # pile Kikan de test (Docker), comme pour le passage en conteneur
#   ./llm-natif.sh telecharger qwen3.5-4b ...       # modeles epingles (SHA-256) dans ~/kikan-banc-modeles
#   ./llm-natif.sh modele qwen3.5-4b [options]      # demarre llama-server (Metal), joue les 42 scenarios, arrete le serveur
#   ./llm-natif.sh isolation qwen3.5-4b             # --parallel 2, cache RAM 8192 puis 0
#   ./llm-natif.sh cache-hybride qwen3.5-4b
#   ../banc.sh rapport && ../banc.sh fin
#
# Variables : BANC_DOSSIER_MODELES (~/kikan-banc-modeles), BANC_PORT (8080), BANC_CTX (16384), BANC_ECOUTE (127.0.0.1 ;
# 0.0.0.0 seulement si Docker ne joint pas l'hote, la cle d'API protege alors le serveur), BANC_NGL (999 = toutes les
# couches sur le GPU ; 0 = processeur seul, pour comparer).
{   # script lu en entier avant execution (voir banc.sh)
set -euo pipefail
cd "$(dirname "$0")"
BANC="$(cd .. && pwd)"
MODELES="${BANC_DOSSIER_MODELES:-$HOME/kikan-banc-modeles}"
PORT="${BANC_PORT:-8080}"
ECOUTE="${BANC_ECOUTE:-127.0.0.1}"
mkdir -p "$MODELES" "$BANC/etat" "$BANC/resultats"

[ "$(uname -s)" = "Darwin" ] || { echo "Ce script est prevu pour macOS (Apple Silicon)." >&2; exit 2; }

champ() {   # champ <cle> <nom du champ> : valeur lue dans modeles.json
  python3 -c 'import json, sys
m = next((m for m in json.load(open(sys.argv[1], encoding="utf-8"))["modeles"] if m["cle"] == sys.argv[2]), None)
print(m[sys.argv[3]] if m else "")' "$BANC/modeles.json" "$1" "$2"
}

cmd_telecharger() {
  for cle in "$@"; do
    local fichier depot revision sha
    fichier="$(champ "$cle" fichier)"; depot="$(champ "$cle" depot)"; revision="$(champ "$cle" revision)"
    sha="$(champ "$cle" sha256)"
    [ -n "$fichier" ] || { echo "Modele inconnu : $cle" >&2; exit 2; }
    if [ -f "$MODELES/$fichier" ] && [ "$(shasum -a 256 "$MODELES/$fichier" | cut -d' ' -f1)" = "$sha" ]; then
      echo "deja present et verifie : $fichier"; continue
    fi
    curl -fL -C - -o "$MODELES/$fichier.partiel" "https://huggingface.co/$depot/resolve/$revision/$fichier"
    if [ "$(shasum -a 256 "$MODELES/$fichier.partiel" | cut -d' ' -f1)" != "$sha" ]; then
      rm -f "$MODELES/$fichier.partiel"; echo "EMPREINTE DIFFERENTE pour $fichier : fichier supprime" >&2; exit 1
    fi
    mv "$MODELES/$fichier.partiel" "$MODELES/$fichier"
    echo "telecharge et verifie : $fichier"
  done
}

LLAMA_PID=""; SONDE_PID=""
arreter() {
  [ -n "$SONDE_PID" ] && kill "$SONDE_PID" 2>/dev/null || true
  [ -n "$LLAMA_PID" ] && kill "$LLAMA_PID" 2>/dev/null && wait "$LLAMA_PID" 2>/dev/null || true
  LLAMA_PID=""; SONDE_PID=""
}
trap arreter EXIT

demarrer() {   # demarrer <cle> <parallele> <cache-ram>
  local cle="$1" parallele="$2" cache_ram="$3" fichier
  command -v llama-server >/dev/null || { echo "llama-server absent : brew install llama.cpp" >&2; exit 2; }
  fichier="$(champ "$cle" fichier)"
  [ -f "$MODELES/$fichier" ] || { echo "Modele absent : ./llm-natif.sh telecharger $cle" >&2; exit 2; }
  umask 077
  python3 -c "import secrets; print(secrets.token_urlsafe(32))" > "$BANC/etat/llm-cle"   # cle jetable, jamais affichee
  llama-server -m "$MODELES/$fichier" --alias "$cle" --host "$ECOUTE" --port "$PORT" --ctx-size "${BANC_CTX:-16384}" \
    --parallel "$parallele" --cache-ram "$cache_ram" --n-gpu-layers "${BANC_NGL:-999}" --jinja --metrics --offline \
    --api-key-file "$BANC/etat/llm-cle" > "$BANC/resultats/llama-server-$cle.log" 2>&1 &
  LLAMA_PID=$!
  for _ in $(seq 1 120); do curl -fs "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break; sleep 2; done
  curl -fs "http://127.0.0.1:$PORT/health" >/dev/null || { echo "llama-server ne repond pas : voir resultats/llama-server-$cle.log" >&2; exit 1; }
  # Pic de memoire residente du processus (Mo), releve toutes les 2 s. Sous macOS, la memoire unifiee allouee par Metal
  # n'apparait pas toute dans le RSS : comparer avec le Moniteur d'activite (colonne Memoire).
  ( pic=0; while kill -0 "$LLAMA_PID" 2>/dev/null; do
      rss=$(ps -o rss= -p "$LLAMA_PID" 2>/dev/null | tr -d ' '); rss=${rss:-0}
      [ "$rss" -gt "$pic" ] && pic=$rss && echo "$pic" > "$BANC/etat/pic-rss-$cle"
      sleep 2; done ) &
  SONDE_PID=$!
  export BANC_LLM_URL="http://host.docker.internal:$PORT" BANC_LLM_CLE; BANC_LLM_CLE="$(cat "$BANC/etat/llm-cle")"
  export BANC_CACHE_RAM="$cache_ram"
  export BANC_HOTE="$(sysctl -n machdep.cpu.brand_string) ; $(sysctl -n hw.perflevel0.physicalcpu 2>/dev/null || echo ?) coeurs performance ; $(( $(sysctl -n hw.memsize) / 1073741824 )) Go unifies ; macOS $(sw_vers -productVersion) ; llama-server natif $(llama-server --version 2>&1 | grep -m1 -i version | tr -d '\r') ; Metal, --n-gpu-layers ${BANC_NGL:-999}"
}

memoire() {   # ecrit le pic releve dans resultats/memoire-hote-<cle>.json
  local cle="$1" pic=0
  [ -f "$BANC/etat/pic-rss-$cle" ] && pic="$(cat "$BANC/etat/pic-rss-$cle")"
  printf '{"modele": "%s", "pic_rss_mo": %d, "mesure": "ps -o rss (memoire Metal partiellement visible)"}\n' \
    "$cle" "$((pic / 1024))" > "$BANC/resultats/memoire-hote-$cle.json"
  echo "Pic de memoire residente de llama-server : $((pic / 1024)) Mo"
}

cmd_modele() {
  local cle="$1"; shift
  demarrer "$cle" 1 8192
  "$BANC/banc.sh" modele "$cle" "$@"
  memoire "$cle"
}

cmd_isolation() {
  local cle="$1"; shift
  for cache in 8192 0; do
    demarrer "$cle" 2 "$cache"
    "$BANC/banc.sh" isolation "$cle" "$@"
    arreter
  done
}

cmd_cache_hybride() {
  local cle="$1"; shift
  demarrer "$cle" 1 8192
  "$BANC/banc.sh" cache-hybride "$cle" "$@"
}

action="${1:-}"; shift || true
case "$action" in
  telecharger) cmd_telecharger "$@" ;;
  modele) cmd_modele "$@" ;;
  isolation) cmd_isolation "$@" ;;
  cache-hybride) cmd_cache_hybride "$@" ;;
  *) sed -n '4,19p' "$0"; exit 1 ;;
esac
exit $?
}
