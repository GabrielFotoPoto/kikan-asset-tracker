#!/usr/bin/env bash
# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
# Licence GPLv3 (voir LICENSE).
#
# Rejoue TOUTES les suites de tests sur la pile de DEVELOPPEMENT (jamais sur une production : les tests creent puis nettoient des
# donnees ZZ...). Utilise par l'integration continue (.github/workflows/ci.yml) et en local.
#
#   tests/run_all.sh                 # tout, sauf la sauvegarde de bout en bout
#   tests/run_all.sh --avec-sauvegarde   # + tests/backup_check.py (restauration dans une instance vierge), migration_postgresql_check.py et
#                                         #   anti_flood_concurrence_postgresql_check.py (plus long, redemarre reellement le conteneur API)
#   tests/run_all.sh --avec-navigateur   # + tests navigateur Playwright (tests/e2e/run_e2e.sh, pile jetable kike2e a part)
#   tests/run_all.sh security_check crud_check   # seulement ces suites (mode normal)
#   tests/run_all.sh pytest_backend              # seulement les tests unitaires du backend (backend/tests, pytest)
#   tests/run_all.sh --partie=1          # une moitie des suites (--partie=2 : l'autre), jouees en parallele par la CI ; chaque suite
#                                         #   d'un passage complet est dans une partie et une seule (verifie par tests/hygiene_check.py)
#
# Prerequis : Docker, un fichier .env (POSTGRES_PASSWORD, KIKAN_ADMIN_PASSWORD, KIKAN_SECRET_KEY) ; la pile db, converter et api
# est demarree par ce script. Code de sortie 1 si une suite echoue, 2 si un garde-fou arrete le script avant Docker (voir plus bas).
set -uo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1

WITH_BACKUP=0
WITH_BROWSER=0
PARTIE=""
ONLY=()
for a in "$@"; do
  case "$a" in
    --avec-sauvegarde) WITH_BACKUP=1 ;;
    --avec-navigateur) WITH_BROWSER=1 ;;
    --partie=*)
      [ -z "$PARTIE" ] && { [ "${a#--partie=}" = 1 ] || [ "${a#--partie=}" = 2 ]; } \
        || { echo "ARRET : --partie=1 ou --partie=2, une seule fois." >&2; exit 2; }
      PARTIE="${a#--partie=}" ;;
    *) ONLY+=("$a") ;;
  esac
done
# Une partie ne se combine avec rien : sinon des suites pourraient etre ignorees en silence.
if [ -n "$PARTIE" ] && { [ ${#ONLY[@]} -gt 0 ] || [ "$WITH_BACKUP" -eq 1 ] || [ "$WITH_BROWSER" -eq 1 ]; }; then
  echo "ARRET : --partie ne se combine ni avec des noms de suites ni avec --avec-sauvegarde ou --avec-navigateur." >&2
  exit 2
fi

# Pile de TEST separee de votre instance : autre projet Docker (conteneurs, reseau et volumes propres), autre port, et un fichier
# d'environnement reduit aux secrets. Les tests creent puis effacent des donnees et des reglages : ils ne touchent jamais a votre base
# ni a votre .env (adresse publique, e-mails...). KIKAN_TEST_PREFIX et KIKAN_TEST_API_PORT permettent de changer le nom et le port.
#
# Garde-fou 1 : sans .env ni KIKAN_TEST_PREFIX, le script viserait la pile partagee kiktest avec les secrets pris dans
# l'environnement de la session, qui peuvent differer de ceux de son volume (incident du 29/11 : API en boucle de redemarrage).
if [ ! -f .env ] && [ -z "${KIKAN_TEST_PREFIX:-}" ]; then
  cat >&2 <<EOF
ARRET : aucun fichier .env dans $(pwd) et KIKAN_TEST_PREFIX n'est pas defini.
Sans .env, les mots de passe viendraient de l'environnement de la session et pourraient differer de ceux du volume de la pile
de test partagee kiktest : Postgres les refuserait et l'API redemarrerait en boucle. Aucune pile Docker n'a ete touchee.
Que faire :
  - lancer le script depuis le dossier du depot qui contient le .env ;
  - ou definir un prefixe propre a ce passage pour creer une pile de test separee, par exemple :
      KIKAN_TEST_PREFIX=kt-essai KIKAN_TEST_API_PORT=8091 bash tests/run_all.sh
EOF
  exit 2
fi
PFX="${KIKAN_TEST_PREFIX:-kiktest}"
export COMPOSE_PROJECT_NAME="$PFX" KIKAN_PREFIX="$PFX" KIKAN_API_PORT="${KIKAN_TEST_API_PORT:-8081}"
TESTENV=".env.test.tmp"
SECRETS_TEST=".secrets-test.tmp"
export KIKAN_SIGN_KEY_HOST_FILE="$SECRETS_TEST/kikan-sign-key.pem"
export KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE="$SECRETS_TEST/kikan-sign-key-passphrase"
TEST_VARS='POSTGRES_PASSWORD|KIKAN_ADMIN_USER|KIKAN_ADMIN_PASSWORD|KIKAN_SECRET_KEY'
if [ -f .env ]; then
  grep -E "^($TEST_VARS)=" .env > "$TESTENV"
  # Docker Compose fait passer les variables du shell avant celles de --env-file : avec un .env, lui seul fait foi.
  unset POSTGRES_PASSWORD KIKAN_ADMIN_USER KIKAN_ADMIN_PASSWORD KIKAN_SECRET_KEY KIKAN_UPDATE_CHECK KIKAN_ENV
else
  : > "$TESTENV"  # sans .env (prefixe propre exige plus haut) : secrets pris dans l'environnement
fi
echo "KIKAN_UPDATE_CHECK=false" >> "$TESTENV"
echo "KIKAN_ENV=development" >> "$TESTENV"  # la pile de test tourne en developpement (cle de session generee, /docs expose)
trap 'rm -f "$TESTENV"; rm -rf "$SECRETS_TEST"' EXIT
# Fichiers compose de la pile de test ; une configuration particuliere ajoute sa surcharge derriere (-f tests/...).
COMPOSE_TEST=(-f docker-compose.yml -f tests/certfr-hors-ligne.override.yml)
dc() { docker compose --env-file "$TESTENV" "${COMPOSE_TEST[@]}" "$@"; }

# valeur_env <NOM> : valeur dans .env, comme la lit Docker Compose (derniere occurrence, guillemets et fin de ligne Windows retires)
valeur_env() { grep "^$1=" .env | tail -1 | cut -d= -f2- | tr -d '\r' | sed -E "s/^\"(.*)\"$/\\1/; s/^'(.*)'$/\\1/"; }
if [ -f .env ]; then
  ENV_ADMIN_PW=$(valeur_env KIKAN_ADMIN_PASSWORD)
  DB_PW=$(valeur_env POSTGRES_PASSWORD)
else
  ENV_ADMIN_PW="${KIKAN_ADMIN_PASSWORD:-}"
  DB_PW="${POSTGRES_PASSWORD:-}"
fi
[ -n "$ENV_ADMIN_PW" ] || { echo "KIKAN_ADMIN_PASSWORD absent (.env ou environnement)" >&2; exit 1; }

# Garde-fou 2 : Postgres ne relit pas POSTGRES_PASSWORD quand le volume existe deja. Si la base de cette pile existe avec un autre
# mot de passe, recreer l'API la mettrait en boucle de redemarrage : on s'arrete avant. Les mots de passe ne sont jamais affiches.
EXISTING_DB_PW=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$PFX-db" 2>/dev/null | grep '^POSTGRES_PASSWORD=' | cut -d= -f2-)
if [ -n "$EXISTING_DB_PW" ] && [ "$EXISTING_DB_PW" != "$DB_PW" ]; then
  cat >&2 <<EOF
ARRET : la base existante de la pile de test $PFX ($PFX-db) a ete creee avec un autre mot de passe que celui de ce passage
(source : $([ -f .env ] && echo "$(pwd)/.env" || echo "environnement de la session")). Aucune pile Docker n'a ete modifiee.
Que faire :
  - lancer le script depuis le dossier dont le .env a servi a creer la pile $PFX ;
  - ou choisir un autre prefixe (KIKAN_TEST_PREFIX=...) pour creer une pile de test separee.
EOF
  exit 2
fi
unset EXISTING_DB_PW DB_PW

NORMAL_SUITES=(connexion_journal_occupe_check security_check functional_smoke signature_check cle_scellement_check policy_check import_check crud_check parametres_check accounts_check
               acces_pdf_check catalogue_check xlsx_check besoins_check scope_check search_check integrite_check arrivee_check parcours_depart_check depart_exception_check api_check storage_check verrous_check audit_chaine_check audit_attente_check audit_transaction_check audit_confirmation_check audit_jeton_ecritures_check audit_reglages_check audit_departs_check audit_imports_revues_check audit_tickets_purges_check audit_fichiers_check audit_creations_check lectures_tracees_check audit_chaine_origine_check audit_reprise_check siem_reprise_check index_check purge_check purge_audit_concurrence_check purge_audit_planifiee_check import_annulation_check
               revue_check durees_revues_rappels_check stats_check apropos_check previsions_check branding_check echange_check perimetre_salarie_check perimetre_parc_check notes_materiel_check renouvellements_check audit_pagination_check assets_suppression_lot_check duplication_materiel_check users_suppression_lot_check users_minimisation_check lecture_minimisation_check tickets_check tickets_recherche_check tickets_sql_check webhooks_tickets_check attachments_check portail_demandeur_check tickets_securite_check stats_tickets_check api_tickets_check campagne_check tickets_plafond_v1_check mail_expediteur_inconnu_check tickets_suspicion_check correctifs_nature_delais_check correctifs_fiche_check correctifs_appareils_check correctifs_appareils_assistant_check propositions_ia_check certfr_veille_check ldap_check
               api_couverture_check openapi_v1_check referentiels_check mode_strict_check jetons_duree_check durees_jetons_assistant_check postes_check confirmation_check exemple_assistant_check
               lecture_routes_check journaux_sql_check
               confirmation_durcissement_check pool_check arrivees_v1_check verrou_identifiants_check
               besoins_concurrence_check besoins_v1_check depart_v1_check detenus_check remises_v1_check lier_salarie_v1_check
               acces_echeance_v1_check acces_traces_check verrous_croises_check parametrage_v1_check postes_v1_check chartes_apparence_v1_check durees_connexion_check
               lectures_v1_check tickets_securite_v1_check tickets_suivi_v1_check audit_revues_v1_check rgpd_v1_check
               exploitation_v1_check connecteurs_v1_check
               exploitation_actions_v1_check depot_verrou_check reprise_documents_check reprise_pieces_jointes_check
               revues_rgpd_actions_v1_check perf_v1_listes_check revue_lancement_unique_check revue_cloture_concurrence_check audit_doublons_check exports_trace_check anti_flood_check echecs_connexion_check recherche_plafond_check
               comptes_entites_v1_check comptes_jetons_pagination_check v1_nul_check
               suppressions_v1_check materiel_correction_v1_check comptes_reductions_v1_check
               vm_check vm_import_check edr_import_check edr_propositions_check fuites_fournisseurs_check fuites_fournisseurs_tickets_check jetons_hebergement_check verrous_departs_check verrous_tickets_salaries_check verrous_purge_retraits_check verrou_compte_portail_check revue_lignes_suppression_check interblocage_409_check perf_accueil_compteurs_check perf_accueil_check durees_postes_purge_check baisse_conservation_concurrente_check preparations_concurrence_postgresql_check)
SUMMARY=()
FAIL_DETAILS=()
FAILED=0

# Filtre les secrets courants (jetons, cookies de session, mots de passe) avant tout affichage dans le journal de CI.
masquer_secrets() {
  sed -E \
    -e 's/(Bearer[[:space:]]+)[^[:space:]"'\'',;)]+/\1[MASQUE]/g' \
    -e 's/(kikan_session=)[^[:space:];,"'\'')]+/\1[MASQUE]/g' \
    -e 's/eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/[JWT_MASQUE]/g' \
    -e 's/kikan_[A-Za-z0-9_-]{12,}/kikan_[MASQUE]/g' \
    -e 's/("(password|passwd|secret|access_token|refresh_token|client_secret|old_password|new_password)"[[:space:]]*:[[:space:]]*")[^"]*"/\1[MASQUE]"/g' \
  | ENV_ADMIN_PW="${ENV_ADMIN_PW:-}" awk '{
      pw = ENVIRON["ENV_ADMIN_PW"]
      if (pw != "") {
        while ((i = index($0, pw)) > 0) {
          $0 = substr($0, 1, i - 1) "[MASQUE]" substr($0, i + length(pw))
        }
      }
      print
    }'
}

extraire_echec() {
  local out="$1" detail="" trace=""
  detail=$(printf '%s\n' "$out" | grep -E '^(FAIL|KO|FAILED|ERROR)([[:space:]:]|$)' | head -n 30 || true)
  trace=$(printf '%s\n' "$out" | awk '/^Traceback \(most recent call last\):/{f=1} f{print}' | tail -n 30 || true)
  if [ -n "$detail" ] && [ -n "$trace" ]; then
    printf '%s\n%s\n' "$detail" "$trace"
  elif [ -n "$detail" ]; then
    printf '%s\n' "$detail"
  elif [ -n "$trace" ]; then
    printf '%s\n' "$trace"
  else
    printf '%s\n' "$out" | tail -n 20
  fi
}

enregistrer_echec() {
  local label="$1" rc="$2" out="$3" bloc
  bloc=$(printf -- '--- ECHEC %s (rc=%s) ---\n%s\n' "$label" "$rc" "$(extraire_echec "$out" | masquer_secrets)")
  printf '%s\n' "$bloc"
  FAIL_DETAILS+=("$bloc")
}

wait_api() {
  for _ in $(seq 1 60); do
    curl -sf "http://localhost:$KIKAN_API_PORT/health" >/dev/null 2>&1 && return 0
    sleep 2
  done
  echo "L'API ne repond pas" >&2
  return 1
}

# up_api <surcharges -f ...> ; env GLPI_TEST_TOKEN facultatif
up_api() {
  dc "$@" up -d --force-recreate api >/dev/null 2>&1 || true
  wait_api
}

cleanup_data() {
  docker exec -i "$PFX-db" psql -U kikan -d kikan < tests/cleanup_test_data.sql >/dev/null 2>&1 || true
}

# suite <nom> : execute tests/<nom>.py dans l'API, enregistre PASS/FAIL
suite() {
  local name="$1" label="${2:-$1}" out pass fail
  cleanup_data
  out=$(docker exec -i -e TEST_ADMIN_USER=admin -e "TEST_ADMIN_PASSWORD=$ENV_ADMIN_PW" "$PFX-api" python - < "tests/$name.py" 2>&1)
  local rc=$?
  pass=$(printf '%s\n' "$out" | grep -c '^PASS')
  fail=$(printf '%s\n' "$out" | grep -c '^FAIL')
  # Echec = une ligne FAIL, ou un code de sortie non nul (suite plantee). Certaines suites affichent des traces d'erreur ATTENDUES
  # (validation d'un certificat auto-signe, par exemple) : leur seule presence n'est pas un echec.
  if [ "$rc" -ne 0 ] && [ "$fail" -eq 0 ]; then fail=1; fi
  if [ "$pass" -eq 0 ] && [ "$fail" -eq 0 ]; then fail=1; fi
  SUMMARY+=("$(printf '%-34s PASS=%-4s FAIL=%s' "$label" "$pass" "$fail")")
  if [ "$fail" -ne 0 ]; then
    FAILED=1
    enregistrer_echec "$label" "$rc" "$out"
  fi
}

# Tests unitaires du backend (backend/tests, pytest) : dans un conteneur jetable tire de l'image de l'API de test (memes dependances
# qu'en production), en lecture seule, sans privilege. pytest et ses dependances (backend/requirements-dev.txt, versions figees)
# s'installent dans son /tmp : l'image et le conteneur de l'API n'en contiennent jamais. Les fichiers passent par l'entree standard.
PYTEST_DOCKER_OPTS=(--rm -i --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges -e PYTHONPATH=/tmp/ut/deps:/app)
PYTEST_CMD='mkdir /tmp/ut && cd /tmp/ut && tar -xf - && cd backend && pip install -q --no-cache-dir --disable-pip-version-check --target /tmp/ut/deps -r requirements-dev.txt && python -m pytest -q'
pytest_backend() {
  local img out rc bilan pass fail
  img=$(docker inspect -f '{{.Image}}' "$PFX-api" 2>/dev/null)
  out=$(tar -cf - backend/pytest.ini backend/requirements-dev.txt backend/tests frontend/src/jetons.js frontend/src/confirmations.js frontend/public/modele-machines-virtuelles.csv scripts/export_hyperv.ps1 backup/kikan_backup.py tests/audit_deps.py tests/hygiene_check.py scripts/assembler_changelog.py scripts/revue_mecanique.py | docker run "${PYTEST_DOCKER_OPTS[@]}" "$img" sh -c "$PYTEST_CMD" 2>&1)
  rc=$?
  # Derniere ligne de pytest, par exemple "1 failed, 135 passed in 0.70s"
  bilan=$(printf '%s\n' "$out" | grep -E '(passed|failed|error).* in [0-9.]+s' | tail -1)
  pass=$(printf '%s\n' "$bilan" | grep -oE '[0-9]+ passed' | grep -oE '[0-9]+')
  fail=0
  for n in $(printf '%s\n' "$bilan" | grep -oE '[0-9]+ (failed|errors?)' | grep -oE '^[0-9]+'); do fail=$((fail + n)); done
  pass=${pass:-0}
  if [ "$rc" -ne 0 ] && [ "$fail" -eq 0 ]; then fail=1; fi
  if [ "$pass" -eq 0 ] && [ "$fail" -eq 0 ]; then fail=1; fi
  SUMMARY+=("$(printf '%-34s PASS=%-4s FAIL=%s' 'pytest_backend' "$pass" "$fail")")
  if [ "$fail" -ne 0 ]; then
    FAILED=1
    enregistrer_echec "pytest_backend" "$rc" "$out"
  fi
}

# api_couverture_check lit docs/api/couverture-v1.yml depuis le conteneur API (le script y passe par l'entree standard). Le systeme de
# fichiers du conteneur est en lecture seule (docker cp refuse) : on ecrit le fichier dans son /tmp prive (tmpfs), perdu a chaque
# recreation de l'API. openapi_v1_check compare docs/api/openapi-v1.json a l'export du code : meme passage par le /tmp du conteneur.
copier_contrats_v1() {
  docker exec -i "$PFX-api" sh -c 'cat > /tmp/kikan-couverture-v1.yml' < docs/api/couverture-v1.yml || echo "Copie du fichier de couverture /v1 impossible" >&2
  docker exec -i "$PFX-api" sh -c 'cat > /tmp/kikan-openapi-v1.json' < docs/api/openapi-v1.json || echo "Copie du contrat OpenAPI /v1 impossible" >&2
  docker exec -i "$PFX-api" sh -c 'cat > /tmp/kikan-guide-llm-v1.md' < docs/api/guide-llm-v1.md || echo "Copie du guide LLM /v1 impossible" >&2
  docker exec -i "$PFX-api" sh -c 'cat > /tmp/kikan-exemple-assistant.py' < scripts/exemple_assistant.py || echo "Copie de l'exemple de connecteur impossible" >&2
}

# Suites qui pilotent elles-memes les cycles du planificateur (reminders.tick) ou manipulent des lignes expirees purgees par lui :
# le planificateur de l'API (un cycle toutes les 5 minutes, meme verrou consultatif) les ferait echouer au hasard. Elles tournent
# sur une API sans planificateur (tests/planificateur-off.override.yml), remise ensuite en configuration normale.
SANS_PLANIFICATEUR=(mail_check rapport_alerte_check session_cookie_check)
suite_sans_planificateur() {
  up_api -f tests/planificateur-off.override.yml
  suite "$1"
  up_api
  copier_contrats_v1
}

wait_api2() {
  for _ in $(seq 1 60); do
    docker exec "$PFX-api" python -c "import urllib.request; urllib.request.urlopen('http://api2:8000/health', timeout=2)" >/dev/null 2>&1 && return 0
    sleep 2
  done
  echo "La seconde instance de l'API (api2) ne repond pas" >&2
  return 1
}

suite_multi_instances() {
  dc -f tests/multi-instances.override.yml up -d --build --force-recreate api api2 >/dev/null 2>&1 || true
  wait_api && wait_api2
  suite multi_instances_check
  dc -f tests/multi-instances.override.yml rm -sf api2 >/dev/null 2>&1 || true
  up_api
  copier_contrats_v1
}

wait_web() {
  for _ in $(seq 1 60); do
    if docker exec "$PFX-web" test -s /etc/nginx/certs/kikan.crt >/dev/null 2>&1; then
      docker exec "$PFX-web" cat /etc/nginx/certs/kikan.crt \
        | docker exec -i "$PFX-api" sh -c 'cat > /tmp/kikan-web.crt' >/dev/null 2>&1 || true
      docker exec "$PFX-api" python -c \
        "import ssl, urllib.request; ctx = ssl.create_default_context(cafile='/tmp/kikan-web.crt'); urllib.request.urlopen('https://web/api/health', timeout=3, context=ctx)" \
        >/dev/null 2>&1 && return 0
    fi
    sleep 2
  done
  echo "Le serveur web (nginx) ne repond pas" >&2
  return 1
}

suite_web_compression() {
  # --no-deps evite de recreer api/db/converter (depends_on) et de couper l'API en cours de passe.
  KIKAN_TLS_SAN="DNS:web" KIKAN_HTTP_PORT="${KIKAN_TEST_HTTP_PORT:-3180}" KIKAN_HTTPS_PORT="${KIKAN_TEST_HTTPS_PORT:-3543}" \
    dc up -d --no-deps --build --force-recreate web >/dev/null 2>&1 || true
  for _ in $(seq 1 30); do
    docker exec "$PFX-web" test -s /etc/nginx/certs/kikan.crt >/dev/null 2>&1 && break
    sleep 1
  done
  # Si le volume de certificats de la pile de test existait deja sans SAN DNS:web, on regenere le certificat de test.
  if ! docker exec "$PFX-web" openssl x509 -in /etc/nginx/certs/kikan.crt -noout -ext subjectAltName 2>/dev/null | grep -q 'DNS:web'; then
    docker exec "$PFX-web" rm -f /etc/nginx/certs/kikan.crt /etc/nginx/certs/kikan.key >/dev/null 2>&1 || true
    KIKAN_TLS_SAN="DNS:web" KIKAN_HTTP_PORT="${KIKAN_TEST_HTTP_PORT:-3180}" KIKAN_HTTPS_PORT="${KIKAN_TEST_HTTPS_PORT:-3543}" \
      dc up -d --no-deps --force-recreate web >/dev/null 2>&1 || true
  fi
  wait_web
  suite perf_budget_web_check
  dc rm -sf web >/dev/null 2>&1 || true
}

echo "== Demarrage de la pile =="
dc build api >/dev/null 2>&1 || { echo "Construction de l'image API impossible" >&2; exit 1; }
API_IMG=$(dc config --images | grep -E -- '-api$' | head -n 1)
bash tests/generer_secrets_test.sh "$SECRETS_TEST" "$API_IMG" || { echo "Generation des secrets de test impossible" >&2; exit 1; }
dc up -d --build db converter api >/dev/null 2>&1 || { echo "Demarrage de la pile impossible" >&2; dc logs --tail 40 2>&1; exit 1; }
# Limiteurs en memoire (connexion, refus journalises, reinitialisation) : un API neuf a chaque passage, sinon les
# budgets du passage precedent faussent les suites lancees a la suite.
dc up -d --force-recreate api >/dev/null 2>&1 || true
wait_api || { dc logs --tail 60 api; exit 1; }
copier_contrats_v1

if [ ${#ONLY[@]} -gt 0 ]; then
  for s in "${ONLY[@]}"; do
    if [ "$s" = pytest_backend ]; then pytest_backend
    elif [ "$s" = multi_instances_check ]; then suite_multi_instances
    elif [ "$s" = perf_budget_web_check ]; then suite_web_compression
    elif [[ " ${SANS_PLANIFICATEUR[*]} " == *" $s "* ]]; then suite_sans_planificateur "$s"
    else suite "$s"; fi
  done
else
  # Suites en configuration normale, partagees en deux moities (--partie), dans l'ordre du tableau.
  MILIEU=$(( (${#NORMAL_SUITES[@]} + 1) / 2 ))
  case "$PARTIE" in
    1) SUITES_NORMALES=("${NORMAL_SUITES[@]:0:MILIEU}") ;;
    2) SUITES_NORMALES=("${NORMAL_SUITES[@]:MILIEU}") ;;
    *) SUITES_NORMALES=("${NORMAL_SUITES[@]}") ;;
  esac

  # Controles du depot et tests unitaires : une seule fois, dans la partie 1.
  if [ "$PARTIE" != 2 ]; then
    echo "== Hygiene du depot =="
    if python3 tests/hygiene_check.py >/tmp/hygiene.out 2>&1 || python tests/hygiene_check.py >/tmp/hygiene.out 2>&1; then
      SUMMARY+=("$(printf '%-34s OK' 'hygiene_check')")
    else
      enregistrer_echec "hygiene_check" "$?" "$(cat /tmp/hygiene.out)" ; SUMMARY+=("$(printf '%-34s ECHEC' 'hygiene_check')"); FAILED=1
    fi

    echo "== Tests du script de revue mecanique =="
    if python3 tests/revue_mecanique_check.py >/tmp/revue_mecanique.out 2>&1 || python tests/revue_mecanique_check.py >/tmp/revue_mecanique.out 2>&1; then
      SUMMARY+=("$(printf '%-34s OK' 'revue_mecanique_check')")
    else
      enregistrer_echec "revue_mecanique_check" "$?" "$(cat /tmp/revue_mecanique.out)" ; SUMMARY+=("$(printf '%-34s ECHEC' 'revue_mecanique_check')"); FAILED=1
    fi

    echo "== Tests des hooks Claude Code =="
    if python3 tests/hooks_claude_check.py >/tmp/hooks_claude.out 2>&1 || python tests/hooks_claude_check.py >/tmp/hooks_claude.out 2>&1; then
      SUMMARY+=("$(printf '%-34s OK' 'hooks_claude_check')")
    else
      enregistrer_echec "hooks_claude_check" "$?" "$(cat /tmp/hooks_claude.out)" ; SUMMARY+=("$(printf '%-34s ECHEC' 'hooks_claude_check')"); FAILED=1
    fi

    echo "== Tests unitaires du backend (pytest) =="
    pytest_backend
  fi

  echo "== Suites en configuration normale =="
  for s in "${SUITES_NORMALES[@]}"; do suite "$s"; done

  # Le reste (services simules, configurations particulieres) va dans la partie 2.
  if [ "$PARTIE" != 1 ]; then
    echo "== Compression gzip et budgets via nginx (E9 lot 3) =="
    suite_web_compression

    echo "== Suites sans planificateur de l'API (rappels et purge periodique) =="
    for s in "${SANS_PLANIFICATEUR[@]}"; do suite_sans_planificateur "$s"; done

    echo "== Connecteur GLPI (faux GLPI integre) =="
    up_api -f tests/glpi-test.override.yml
    suite glpi_check
    suite connecteurs_actions_v1_check
    suite glpi_verrou_check

    echo "== Stockage SharePoint et DocuWare (faux services integres) =="
    up_api -f tests/storage-sharepoint.override.yml
    suite documents_check "documents_check (sharepoint)"
    up_api -f tests/storage-docuware.override.yml
    suite documents_check "documents_check (docuware)"

    echo "== Connexion Microsoft 365 (faux fournisseur d'identite) =="
    up_api -f tests/sso-test.override.yml
    suite sso_check

    echo "== Mot de passe oublie (adresse publique d'essai) =="
    up_api -f tests/reset-test.override.yml
    suite reset_check

    echo "== Mode production (documentation de l'API masquee) =="
    up_api -f tests/production.override.yml
    suite openapi_v1_check "openapi_v1_check (production)"

    echo "== Deux instances de l'API sur la meme base =="
    dc -f tests/multi-instances.override.yml up -d --build --force-recreate api api2 >/dev/null 2>&1 || true
    wait_api && wait_api2
    suite multi_instances_check
    dc -f tests/multi-instances.override.yml rm -sf api2 >/dev/null 2>&1 || true

    echo "== Retour a la configuration normale =="
    up_api
    cleanup_data
  fi

  if [ "$WITH_BACKUP" -eq 1 ]; then
    echo "== Sauvegarde et restauration de bout en bout =="
    if python3 tests/backup_check.py >/tmp/backup.out 2>&1 || python tests/backup_check.py >/tmp/backup.out 2>&1; then
      SUMMARY+=("$(printf '%-34s PASS=%-4s FAIL=0' 'backup_check' "$(grep -c '^PASS' /tmp/backup.out)")")
    else
      enregistrer_echec "backup_check" "$?" "$(cat /tmp/backup.out)"
      SUMMARY+=("$(printf '%-34s ECHEC' 'backup_check')"); FAILED=1
    fi
    cleanup_data
    echo "== Migration de PostgreSQL 16 vers 19 (base fictive, conteneurs jetables) =="
    if python3 tests/migration_postgresql_check.py >/tmp/migration.out 2>&1 || python tests/migration_postgresql_check.py >/tmp/migration.out 2>&1; then
      SUMMARY+=("$(printf '%-34s PASS=%-4s FAIL=0' 'migration_postgresql_check' "$(grep -c '^PASS' /tmp/migration.out)")")
    else
      enregistrer_echec "migration_postgresql_check" "$?" "$(cat /tmp/migration.out)"
      SUMMARY+=("$(printf '%-34s ECHEC' 'migration_postgresql_check')"); FAILED=1
    fi
    cleanup_data
    echo "== Anti-inondation : concurrence PostgreSQL et redemarrage reel du conteneur API =="
    if python3 tests/anti_flood_concurrence_postgresql_check.py >/tmp/anti_flood_conc.out 2>&1 \
      || python tests/anti_flood_concurrence_postgresql_check.py >/tmp/anti_flood_conc.out 2>&1; then
      SUMMARY+=("$(printf '%-34s PASS=%-4s FAIL=0' 'anti_flood_concurrence_postgresql_check' "$(grep -c '^PASS' /tmp/anti_flood_conc.out)")")
    else
      enregistrer_echec "anti_flood_concurrence_postgresql_check" "$?" "$(cat /tmp/anti_flood_conc.out)"
      SUMMARY+=("$(printf '%-34s ECHEC' 'anti_flood_concurrence_postgresql_check')"); FAILED=1
    fi
    cleanup_data
  fi

  if [ "$WITH_BROWSER" -eq 1 ]; then
    echo "== Tests navigateur (Playwright, pile jetable separee) =="
    bash tests/e2e/run_e2e.sh >/tmp/e2e.out 2>&1
    rc=$?
    pass=$(grep -oE '^ +[0-9]+ passed' /tmp/e2e.out | grep -oE '[0-9]+' | tail -1)
    fail=$(grep -oE '^ +[0-9]+ failed' /tmp/e2e.out | grep -oE '[0-9]+' | tail -1)
    if [ "$rc" -ne 0 ]; then enregistrer_echec "tests navigateur (e2e)" "$rc" "$(cat /tmp/e2e.out)"; FAILED=1; fi
    SUMMARY+=("$(printf '%-34s PASS=%-4s FAIL=%s' 'tests navigateur (e2e)' "${pass:-0}" "${fail:-$([ "$rc" -ne 0 ] && echo 1 || echo 0)}")")
  fi
fi

echo
echo "================ Resume ================"
printf '%s\n' "${SUMMARY[@]}"
if [ ${#FAIL_DETAILS[@]} -gt 0 ]; then
  echo
  echo "============ Details des echecs ============"
  printf '%s\n' "${FAIL_DETAILS[@]}"
fi
if [ "$FAILED" -eq 0 ]; then echo "TOUT EST VERT"; else echo "AU MOINS UNE SUITE EN ECHEC"; fi
exit "$FAILED"
