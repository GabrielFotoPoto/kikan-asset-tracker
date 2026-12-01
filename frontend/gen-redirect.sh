#!/bin/sh
# Genere la regle de redirection HTTP -> HTTPS pour nginx (/etc/nginx/kikan/http-redirect.conf).
# - Si KIKAN_PUBLIC_URL est definie et valide (https://<hote>[:port]), la redirection pointe toujours vers cette origine
#   fixe (aucune dependance a l'en-tete Host fourni par le client).
# - Sinon (installation standard par IP ou nom de machine), $host est valide par $kikan_valid_host dans nginx.conf
#   (400 en cas d'en-tete Host invalide).
set -eu

OUT="${KIKAN_REDIRECT_OUT:-/etc/nginx/kikan/http-redirect.conf}"
PORT="${KIKAN_HTTPS_PORT:-3443}"
if ! printf '%s\n' "$PORT" | grep -Eq '^[0-9]{1,5}$'; then
  PORT="3443"
fi

mkdir -p "$(dirname "$OUT")"

RAW="${KIKAN_PUBLIC_URL:-}"
ORIGIN=""
if [ -n "$RAW" ]; then
  # Refuse toute valeur multi-ligne (protection contre l'injection de directives nginx).
  NL=$(printf '\n_')
  NL=${NL%_}
  case "$RAW" in
    *"$NL"*)
      echo "kikan: KIKAN_PUBLIC_URL invalide (saut de ligne), repli sur \$kikan_valid_host" >&2
      ;;
    *)
      CANDIDATE=$(printf '%s' "$RAW" | sed 's:/*$::')
      if printf '%s\n' "$CANDIDATE" | grep -Eq '^https://([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*|\[[0-9A-Fa-f:]+\])(:[0-9]{1,5})?$'; then
        ORIGIN="$CANDIDATE"
      else
        echo "kikan: KIKAN_PUBLIC_URL invalide pour la redirection HTTP, repli sur \$kikan_valid_host" >&2
      fi
      ;;
  esac
fi

if [ -n "$ORIGIN" ]; then
  cat > "$OUT" <<EOF
return 301 ${ORIGIN}\$request_uri;
EOF
else
  cat > "$OUT" <<EOF
if (\$kikan_valid_host = "") {
    return 400;
}
return 301 https://\$kikan_valid_host:${PORT}\$request_uri;
EOF
fi
