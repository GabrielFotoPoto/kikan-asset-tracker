#!/usr/bin/env bash
# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
# Licence GPLv3 (voir LICENSE).
#
# Confiance accordee a X-Real-IP (KIKAN_TRUSTED_PROXIES), sur une pile Docker JETABLE complete (nginx compris) :
#
#   tests/proxy_confiance_check.sh            # KIKAN_PX_PREFIX (defaut kikprx), ports KIKAN_PX_API_PORT/HTTPS_PORT
#
# - un X-Real-IP forge depuis la machine hote (port publie de l'API) ou depuis un autre conteneur de la pile est ignore ;
# - le trafic legitime par le nginx de Kikan est inchange (connexion, adresse reelle dans le journal) ;
# - un jeton local est accepte depuis sa vraie adresse, par nginx comme en direct ;
# - avertissement au demarrage quand la confiance est trop large (KIKAN_TRUSTED_PROXIES=reseaux-prives), absent par defaut ;
#   avec cet ancien defaut, l'en-tete forge depuis l'hote est de nouveau cru (la faille corrigee est bien celle-ci).
# Secrets aleatoires dans un fichier temporaire (jamais affiches), pile detruite a la fin (volumes compris).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export MSYS_NO_PATHCONV=1

PFX="${KIKAN_PX_PREFIX:-kikprx}"
API_PORT="${KIKAN_PX_API_PORT:-8193}"
export COMPOSE_PROJECT_NAME="$PFX" KIKAN_PREFIX="$PFX"
ENVF="tests/.env.proxy.tmp"
SECRETS_TEST=".secrets-test.tmp"
export KIKAN_SIGN_KEY_HOST_FILE="$SECRETS_TEST/kikan-sign-key.pem"
export KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE="$SECRETS_TEST/kikan-sign-key-passphrase"
SORTIE="$(mktemp -d)"
HOTE_SORTIE="$(cd "$SORTIE" && (pwd -W 2>/dev/null || pwd))"
HOTE="$(pwd -W 2>/dev/null || pwd)"
AILLEURS="10.200.0.12"

alea() { openssl rand -hex "$1" 2>/dev/null || python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"; }
umask 077
KIKAN_PX_PASSWORD="Px-$(alea 12)-Aa1"
export KIKAN_PX_PASSWORD
{
  echo "POSTGRES_PASSWORD=$(alea 16)"
  echo "KIKAN_SECRET_KEY=$(alea 32)"
  echo "KIKAN_ADMIN_USER=admin"
  echo "KIKAN_ADMIN_PASSWORD=$KIKAN_PX_PASSWORD"
  echo "KIKAN_ENV=development"
  echo "KIKAN_UPDATE_CHECK=false"
  echo "KIKAN_HTTP_PORT=${KIKAN_PX_HTTP_PORT:-3190}"
  echo "KIKAN_HTTPS_PORT=${KIKAN_PX_HTTPS_PORT:-3553}"
  echo "KIKAN_API_PORT=$API_PORT"
  echo "KIKAN_BIND=127.0.0.1"
  echo "KIKAN_TRUSTED_PROXIES="
} > "$ENVF"
umask 022
set -a
# shellcheck disable=SC1090
. "$ENVF"
set +a
dc() { docker compose --env-file "$ENVF" -f docker-compose.yml -f tests/certfr-hors-ligne.override.yml "$@"; }

ECHECS=0
show() { if [ "$2" = 1 ]; then echo "PASS $1"; else echo "FAIL $1"; ECHECS=$((ECHECS + 1)); fi; }

fin() {
  echo "== Destruction de la pile de test ($PFX, volumes compris) =="
  dc down -v --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$ENVF" "$SORTIE"
  rm -rf "$SECRETS_TEST"
}
trap fin EXIT

attendre() {
  for _ in $(seq 1 90); do "$@" >/dev/null 2>&1 && return 0; sleep 2; done
  return 1
}

attendre_log() {
  for _ in $(seq 1 30); do
    if dc logs api 2>&1 | grep -q "$1"; then
      return 0
    fi
    sleep 1
  done
  return 1
}
api_prete() {
  attendre docker exec "$PFX-api" python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)"
}
# Champ du fichier d'etat ecrit par la sonde (JSON a plat, valeurs sans guillemet ni virgule).
champ() { sed -E "s/.*\"$1\": \"?([^\",}]*)\"?.*/\1/" "$SORTIE/etat.json"; }
# Code HTTP d'un appel depuis la machine hote, par le port publie de l'API (jeton lu dans le fichier d'etat, jamais affiche).
depuis_hote() {
  local jeton
  jeton=$(champ ailleurs)
  [ -n "$jeton" ] || { echo "jeton-absent"; return; }
  curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $jeton" -H "X-Real-IP: $AILLEURS"        "http://127.0.0.1:$API_PORT/v1/me"
}
# Adresses vues par Kikan dans les refus du jeton "ailleurs" (journal d'audit), separees par des espaces.
adresses_refusees() {
  docker exec -i "$PFX-api" python - "$1" <<'EOF'
import sys
from sqlmodel import Session, select
from app.db import engine
from app.models import AuditLog
with Session(engine) as s:
    lignes = s.exec(select(AuditLog.ip).where(AuditLog.action == "jeton_api_adresse_refusee",
                                              AuditLog.target == sys.argv[1])).all()
print(" ".join(sorted(set(lignes))))
EOF
}

echo "== Pile de test $PFX (nginx compris, repart de zero) =="
dc down -v --remove-orphans >/dev/null 2>&1 || true
dc build api >/dev/null 2>&1 || { echo "Construction de l'image API impossible" >&2; exit 1; }
API_IMG=$(dc config --images | grep -E -- '-api$' | head -n 1)
bash tests/generer_secrets_test.sh "$SECRETS_TEST" "$API_IMG" || { echo "Generation des secrets de test impossible" >&2; exit 1; }
dc up -d --build db converter api web >/dev/null 2>&1 || { echo "Demarrage impossible" >&2; dc logs --tail 40; exit 1; }
api_prete || { dc logs --tail 60 api; exit 1; }
attendre docker exec "$PFX-api" python -c \
  "import ssl, urllib.request; urllib.request.urlopen('https://web/', timeout=3, context=ssl._create_unverified_context())" \
  || { dc logs --tail 30 web; exit 1; }

echo "== Defaut (variable vide) : seul le conteneur web est de confiance =="
show "aucun avertissement de confiance trop large au demarrage" \
  "$(dc logs api 2>&1 | grep -q 'KIKAN_TRUSTED_PROXIES trop large' && echo 0 || echo 1)"

IMAGE=$(docker inspect -f '{{.Image}}' "$PFX-api")
docker run --rm --network "${PFX}_default" --read-only --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" \
  -e KIKAN_PX_PASSWORD -v "$HOTE/tests/proxy_confiance_sonde.py:/sonde.py:ro" -v "$HOTE_SORTIE:/sortie" \
  --entrypoint python "$IMAGE" /sonde.py
show "sonde (autre conteneur de la pile) sans echec" "$([ $? -eq 0 ] && echo 1 || echo 0)"
[ -s "$SORTIE/etat.json" ] || { echo "Etat de la sonde absent" >&2; exit 1; }
ICI=$(champ ici)
ID=$(champ ailleurs_id)
[ -n "$ICI" ] && [ -n "$ID" ] || { echo "Etat de la sonde illisible" >&2; exit 1; }

show "hote, port publie de l'API, X-Real-IP forge : ignore (401)" "$([ "$(depuis_hote)" = 401 ] && echo 1 || echo 0)"
VUES=$(adresses_refusees "$ID")
show "journal : jamais l'adresse forgee $AILLEURS parmi les refus ($VUES)" \
  "$(case " $VUES " in *" $AILLEURS "*) echo 0 ;; *) echo 1 ;; esac)"
show "journal : l'adresse reelle de l'autre conteneur ($ICI) est tracee" \
  "$(case " $VUES " in *" $ICI "*) echo 1 ;; *) echo 0 ;; esac)"
CONNEXION=$(docker exec -i "$PFX-api" python - <<'EOF'
from sqlmodel import Session, select
from app.db import engine
from app.models import AuditLog
with Session(engine) as s:
    print(s.exec(select(AuditLog.ip).where(AuditLog.action == "login_ok").order_by(AuditLog.id.desc())).first())
EOF
)
show "connexion par nginx : adresse reelle du client dans le journal ($CONNEXION)" "$([ "$CONNEXION" = "$ICI" ] && echo 1 || echo 0)"

echo "== En-tetes de securite servis par nginx : une seule valeur, CSP avec script-src 'self' =="
en_tetes() { curl -sk -D - -o /dev/null "https://127.0.0.1:${KIKAN_PX_HTTPS_PORT:-3553}$1" | tr -d '\r'; }
compter() { printf '%s\n' "$1" | grep -ci "^$2:"; }
ENTETES_API=$(en_tetes /api/health)
ENTETES_PAGE=$(en_tetes /)
for nom in X-Content-Type-Options Referrer-Policy Content-Security-Policy X-Frame-Options; do
  show "/api/health : $nom present une seule fois" "$([ "$(compter "$ENTETES_API" "$nom")" = 1 ] && echo 1 || echo 0)"
done
show "/api/health : Cache-Control no-store conserve" \
  "$(printf '%s\n' "$ENTETES_API" | grep -qi '^cache-control: no-store$' && echo 1 || echo 0)"
show "page d'accueil : CSP avec script-src 'self'" \
  "$(printf '%s\n' "$ENTETES_PAGE" | grep -i '^content-security-policy:' | grep -q "script-src 'self'" && echo 1 || echo 0)"

echo "== Erreurs de PostgreSQL : journaux de l'API sans les valeurs =="
docker exec -i "$PFX-api" python - < tests/journaux_sql_check.py
show "erreurs SQL provoquees : suite journaux_sql_check sans echec" "$([ $? -eq 0 ] && echo 1 || echo 0)"

echo "== Journaux des conteneurs web et api : chaine de requete absente (retour SSO, journal d'audit, listes /v1), meme API arretee =="
RETOUR=/api/auth/sso/callback
appel() { curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:${KIKAN_PX_HTTPS_PORT:-3553}$1"; }
show "API active : retour SSO sans session -> renvoye a la connexion (303)" "$([ "$(appel "$RETOUR?code=ZZCODE1&state=ZZETAT1")" = 303 ] && echo 1 || echo 0)"
curl -s -o /dev/null "http://127.0.0.1:${KIKAN_PX_HTTP_PORT:-3190}$RETOUR?code=ZZCODE2&state=ZZETAT2"
CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' \
  -H 'Sec-WebSocket-Key: MDEyMzQ1Njc4OWFiY2RlZg==' "http://127.0.0.1:$API_PORT/auth/sso/callback?code=ZZCODE4&state=ZZETAT4")
show "port de l'API : demande WebSocket traitee comme une requete ordinaire ($CODE)" "$([ "$CODE" = 303 ] && echo 1 || echo 0)"
dc stop api >/dev/null 2>&1
CODE=$(appel "$RETOUR?code=ZZCODE3&state=ZZETAT3")
for route in "audit?actor=" "audit/?actor=" "v1/users?recherche=" "v1/besoins?salarie_id_externe=" "v1/remises?salarie_id_externe="; do
  CODE_ROUTE=$(appel "/api/${route}ZZNOM")
  show "API arretee : /api/${route%%\?*} -> 502 ou 504 ($CODE_ROUTE)" "$([[ "$CODE_ROUTE" = 50[24] ]] && echo 1 || echo 0)"
done
appel "/api/v1/users/ZZ-TEST-1" >/dev/null
appel "/api/v1/remises/1" >/dev/null
show "API arretee : retour SSO -> 502 ou 504 ($CODE)" "$([[ "$CODE" = 50[24] ]] && echo 1 || echo 0)"
appel "/api/health?essai=1" >/dev/null
sleep 1
JOURNAUX=$(dc logs web api 2>&1)
contient() { grep -qE "$1" <<< "$JOURNAUX" && echo 1 || echo 0; }   # sans tube : grep -q l'interromprait (pipefail)
show "ni code ni state dans les journaux de nginx et de l'API" "$([ "$(contient 'ZZCODE|ZZETAT')" = 0 ] && echo 1 || echo 0)"
show "aucun terme de recherche dans les journaux (journal d'audit, salaries, besoins et remises /v1)" "$([ "$(contient ZZNOM)" = 0 ] && echo 1 || echo 0)"
show "journal d'acces de nginx : statut 502 ou 504 du journal d'audit et des salaries /v1" \
  "$([ "$(contient '"GET /api/audit HTTP/1.1" 50[24]')$(contient '"GET /api/v1/users HTTP/1.1" 50[24]')" = 11 ] && echo 1 || echo 0)"
show "journal d'acces de nginx : statut 502 ou 504 des besoins et des remises /v1" \
  "$([ "$(contient '"GET /api/v1/besoins HTTP/1.1" 50[24]')$(contient '"GET /api/v1/remises HTTP/1.1" 50[24]')" = 11 ] && echo 1 || echo 0)"
show "journal d'acces de l'API : methode, chemin et statut du retour SSO" "$(contient '"GET /auth/sso/callback HTTP/1.1" 303')"
show "journal d'acces de nginx : methode, chemin et statut 303 puis 502 ou 504" \
  "$([ "$(contient "\"GET $RETOUR HTTP/1.1\" 303")$(contient "\"GET $RETOUR HTTP/1.1\" 50[24]")" = 11 ] && echo 1 || echo 0)"
show "journal d'erreurs de nginx conserve pour les autres routes" "$([ "$(contient '\[error\].*GET /api/health')$(contient '\[error\].*GET /api/v1/users/ZZ-TEST-1')$(contient '\[error\].*GET /api/v1/remises/1 ')" = 111 ] && echo 1 || echo 0)"

echo "== Ancien defaut (KIKAN_TRUSTED_PROXIES=reseaux-prives) : avertissement, et la faille corrigee reapparait =="
sed -i 's/^KIKAN_TRUSTED_PROXIES=.*/KIKAN_TRUSTED_PROXIES=reseaux-prives/' "$ENVF"
export KIKAN_TRUSTED_PROXIES=reseaux-prives
dc up -d --no-deps --force-recreate api >/dev/null 2>&1
api_prete || { dc logs --tail 60 api; exit 1; }
show "avertissement au demarrage : configuration trop large" \
  "$(attendre_log 'KIKAN_TRUSTED_PROXIES trop large' && echo 1 || echo 0)"
show "avertissement au demarrage : la passerelle Docker est nommee" \
  "$(attendre_log 'passerelle Docker' && echo 1 || echo 0)"
show "ancien defaut : X-Real-IP forge depuis l'hote de nouveau cru (200), d'ou le changement" \
  "$([ "$(depuis_hote)" = 200 ] && echo 1 || echo 0)"

echo "== Bilan : $ECHECS echec(s) =="
[ "$ECHECS" -eq 0 ]
