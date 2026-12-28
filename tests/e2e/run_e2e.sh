#!/usr/bin/env bash
# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
# Licence GPLv3 (voir LICENSE).
#
# Tests navigateur (Playwright) sur une pile Docker JETABLE, separee de votre instance et de la pile de tests/run_all.sh.
#
#   tests/e2e/run_e2e.sh                 # parcours principaux (connexion, parc, salaries, tickets, parametrage, jetons, scellement, droits)
#   tests/e2e/run_e2e.sh --captures      # jeu de demonstration fictif + captures d'ecran dans tests/e2e/sortie/captures (a relire)
#   tests/e2e/run_e2e.sh --accessibilite # jeu de demonstration fictif + audit axe-core (WCAG 2.2 A/AA, clair et sombre),
#                                        #   rapport dans tests/e2e/sortie/accessibilite (resume.md, rapport.json)
#   tests/e2e/run_e2e.sh --accessibilite --partie=1|2   # la moitie des ecrans (CI : les deux parties en parallele)
#   tests/e2e/run_e2e.sh --garder       # ne detruit pas la pile a la fin (inspection : https://localhost:3543)
#   tests/e2e/run_e2e.sh -- --grep jetons    # arguments passes tels quels a "playwright test"
#
# Isolation : projet Docker et prefixe dedies (KIKAN_E2E_PREFIX, defaut kike2e), fichier d'environnement genere a chaque
# passage avec des secrets aleatoires (le .env de votre instance n'est jamais lu), ports publies sur 127.0.0.1 seulement,
# et "docker compose down -v" a la fin : base, PDF scelles et certificats de la pile de test disparaissent.
# Le navigateur tourne dans l'image officielle de Playwright (version figee par empreinte) : memes polices et meme rendu
# partout, rien a installer sur le poste. Code de sortie non nul si un test echoue.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
export MSYS_NO_PATHCONV=1

PW_IMAGE="mcr.microsoft.com/playwright:v1.65.1-noble@sha256:1507cbfc550a63a6b7396791ca4f00df17beb56342d2447b3f106c306f525579"
PFX="${KIKAN_E2E_PREFIX:-kike2e}"
MODE=parcours
GARDER=0
PARTIE=""
PW_ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --captures) MODE=captures ;;
    --accessibilite) MODE=accessibilite ;;
    --garder) GARDER=1 ;;
    --partie=1|--partie=2)
      [ -z "$PARTIE" ] || { echo "--partie ne se donne qu'une fois" >&2; exit 2; }
      PARTIE="${1#--partie=}" ;;
    --) shift; PW_ARGS=("$@"); break ;;
    *) echo "Option inconnue : $1 (voir l'en-tete de tests/e2e/run_e2e.sh)" >&2; exit 2 ;;
  esac
  shift
done
if [ -n "$PARTIE" ] && [ "$MODE" != accessibilite ]; then
  echo "--partie ne s'emploie qu'avec --accessibilite" >&2; exit 2
fi
# Toujours defini ici : une valeur restee dans le terminal ne doit pas reduire l'audit sans qu'on le demande.
export KIKAN_A11Y_PARTIE="$PARTIE"

export COMPOSE_PROJECT_NAME="$PFX" KIKAN_PREFIX="$PFX"
ENVF="tests/e2e/.env.e2e.tmp"
SECRETS_TEST=".secrets-test.tmp"
export KIKAN_SIGN_KEY_HOST_FILE="$SECRETS_TEST/kikan-sign-key.pem"
export KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE="$SECRETS_TEST/kikan-sign-key-passphrase"
SORTIE="tests/e2e/sortie"
# Chemin du depot pour les montages Docker : forme Windows (C:/...) sous Git Bash, chemin POSIX ailleurs.
HOTE="$(pwd -W 2>/dev/null || pwd)"

alea() { openssl rand -hex "$1" 2>/dev/null || python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"; }

# Secrets jetables : jamais affiches, jamais ecrits ailleurs que dans ce fichier temporaire (efface a la sortie).
umask 077
KIKAN_E2E_PASSWORD="E2e-$(alea 12)-Aa1"
export KIKAN_E2E_PASSWORD
{
  echo "POSTGRES_PASSWORD=$(alea 16)"
  echo "KIKAN_SECRET_KEY=$(alea 32)"
  echo "KIKAN_ADMIN_USER=admin"
  echo "KIKAN_ADMIN_PASSWORD=$KIKAN_E2E_PASSWORD"
  echo "KIKAN_ENV=development"
  echo "KIKAN_UPDATE_CHECK=false"
  echo "KIKAN_HTTP_PORT=${KIKAN_E2E_HTTP_PORT:-3180}"
  echo "KIKAN_HTTPS_PORT=${KIKAN_E2E_HTTPS_PORT:-3543}"
  echo "KIKAN_API_PORT=${KIKAN_E2E_API_PORT:-8183}"
  echo "KIKAN_BIND=127.0.0.1"
} > "$ENVF"
umask 022
# Docker Compose prefere les variables du shell a celles du fichier : on exporte celles de la pile de test pour qu'une
# variable KIKAN_* deja definie dans le terminal (port, adresse d'ecoute...) ne s'applique pas a cette pile.
set -a
# shellcheck disable=SC1090
. "$ENVF"
set +a

dc() { docker compose --env-file "$ENVF" -f docker-compose.yml -f tests/certfr-hors-ligne.override.yml "$@"; }

fin() {
  local rc=$?
  if [ "$GARDER" -eq 1 ]; then
    echo "Pile $PFX conservee (--garder). Pour la detruire : docker compose -p $PFX down -v"
  else
    echo "== Destruction de la pile de test ($PFX, volumes compris) =="
    dc down -v --remove-orphans >/dev/null 2>&1 || true
  fi
  rm -f "$ENVF"
  rm -rf "$SECRETS_TEST"
  exit "$rc"
}
trap fin EXIT

attendre() {  # attendre <description> <commande...>
  local quoi="$1"; shift
  for _ in $(seq 1 90); do
    "$@" >/dev/null 2>&1 && return 0
    sleep 2
  done
  echo "$quoi ne repond pas" >&2
  return 1
}

echo "== Pile de test $PFX (repart de zero) =="
dc down -v --remove-orphans >/dev/null 2>&1 || true
# Image Playwright telechargee pendant la construction ; en cas d'echec, "docker run" la retelechargera et dira pourquoi.
docker pull -q "$PW_IMAGE" >/dev/null 2>&1 &
TELECHARGEMENT=$!
dc build api converter web >/dev/null 2>&1 || { echo "Construction des images impossible" >&2; exit 1; }
API_IMG=$(dc config --images | grep -E -- '-api$' | head -n 1)
bash tests/generer_secrets_test.sh "$SECRETS_TEST" "$API_IMG" || { echo "Generation des secrets de test impossible" >&2; exit 1; }
dc up -d db converter api web >/dev/null 2>&1 || { echo "Demarrage de la pile impossible" >&2; dc logs --tail 40 2>&1; exit 1; }
attendre "L'API" docker exec "$PFX-api" python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)" \
  || { dc logs --tail 60 api; exit 1; }
docker exec "$PFX-api" python -c "import socket; assert {i[4][0] for i in socket.getaddrinfo('cert.cyber.gouv.fr', 443)} == {'127.0.0.1'}" \
  || { echo "La pile de test peut joindre le CERT-FR : tests/certfr-hors-ligne.override.yml non applique" >&2; exit 1; }
# Interface vue depuis le reseau de la pile, comme le navigateur de test (certificat auto-signe : verification desactivee ici seulement).
attendre "L'interface web" docker exec "$PFX-api" python -c \
  "import ssl, urllib.request; urllib.request.urlopen('https://web/', timeout=3, context=ssl._create_unverified_context())" \
  || { dc logs --tail 30 web; exit 1; }

PROJET=parcours
if [ "$MODE" != parcours ]; then
  echo "== Jeu de demonstration fictif (scripts/demo.sh) =="
  KIKAN_PREFIX="$PFX" KIKAN_ADMIN_PASSWORD="$KIKAN_E2E_PASSWORD" bash scripts/demo.sh charger | tail -3 \
    || { echo "Chargement du jeu de demonstration en echec" >&2; exit 1; }
  PROJET="$MODE"
else
  docker exec "$PFX-api" python -c '
import sys; sys.path.insert(0, "/app")
from datetime import timedelta
from sqlmodel import Session, select
from app.db import engine
from app.models import FuiteProposition, utcnow
now = utcnow()
with Session(engine) as s:
    for idx, (emp, titre, niveau, conf, fourn) in enumerate([
        ("zz-test-e2e-fuite-1", "Fuite confirmee Alpha ZZ-TEST", "confirmed", True, "Alpha ZZ-TEST"),
        ("zz-test-e2e-fuite-2", "Revendication Beta ZZ-TEST", "credible", False, "Beta ZZ-TEST"),
    ]):
        if not s.exec(select(FuiteProposition).where(FuiteProposition.empreinte == emp)).first():
            s.add(FuiteProposition(
                empreinte=emp, titre=titre, niveau=niveau, confirme=conf,
                publie_le=now - timedelta(hours=idx + 1),
                lien=f"https://frenchbreaches.com/zz-test-{idx + 1}",
                fournisseur_touche=fourn, lu_le=now, statut="a_valider",
            ))
    s.commit()
' >/dev/null || { echo "Injection des propositions ZZ-TEST en echec" >&2; exit 1; }
fi

echo "== Playwright ($PROJET) =="
mkdir -p "$SORTIE"
wait "$TELECHARGEMENT" || true
# Le rapport d'accessibilite ne reprend que les resultats de ce passage.
[ "$MODE" = accessibilite ] && rm -rf "$SORTIE/accessibilite"
# Sources montees en lecture seule puis copiees dans le conteneur : node_modules et resultats ne polluent pas le depot.
docker run --rm --network "${PFX}_default" --shm-size=1g \
  -e KIKAN_E2E_BASE_URL=https://web -e KIKAN_E2E_USER=admin -e KIKAN_E2E_PASSWORD -e KIKAN_E2E_SORTIE=/sortie -e CI \
  -e KIKAN_A11Y_BLOQUANT -e KIKAN_A11Y_CAPTURES -e KIKAN_A11Y_PARTIE -e LANGUAGE=fr -e NPM_CONFIG_UPDATE_NOTIFIER=false \
  -v "$HOTE/tests/e2e:/src:ro" -v "$HOTE/$SORTIE:/sortie" \
  "$PW_IMAGE" bash -c '
    set -e
    cp /src/polices.conf /etc/fonts/local.conf && fc-cache -f >/dev/null
    mkdir /work && cd /src && tar -cf - --exclude=./sortie --exclude=./node_modules --exclude=./.env.e2e.tmp . | tar -xf - -C /work
    cd /work && npm ci --no-audit --no-fund --loglevel=error
    npx playwright test --project="$0" "$@"' "$PROJET" ${PW_ARGS[@]+"${PW_ARGS[@]}"}
RC=$?
echo "Rapport : $SORTIE/rapport/index.html"
[ "$MODE" = captures ] && echo "Captures a relire avant toute copie dans docs/captures : $SORTIE/captures"
[ "$MODE" = accessibilite ] && echo "Audit d'accessibilite : $SORTIE/accessibilite/resume.md (detail : rapport.json, ecrans/)"
exit "$RC"
