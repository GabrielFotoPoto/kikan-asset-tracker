#!/usr/bin/env bash
# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
# Licence GPLv3 (voir LICENSE).
#
# Genere des secrets de scellement jetables pour une pile de test :
#   tests/generer_secrets_test.sh <dossier> <image api>
# La phrase de passe n'est jamais affichee.
set -euo pipefail
dossier="$1"
image="$2"
if [ -z "$image" ]; then
  echo "Image API introuvable pour generer les secrets de test" >&2
  exit 1
fi
rm -rf "$dossier"
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) mkdir -p "$dossier" ;;
  *) umask 077; mkdir -p "$dossier"; chmod 700 "$dossier" ;;
esac
hote="$(cd "$dossier" && (pwd -W 2>/dev/null || pwd))"
docker run --rm --user 0:0 --entrypoint sh -v "$hote:/out:rw" "$image" -c \
  "python -m app.cle_scellement generer --cle-chiffree /out/kikan-sign-key.pem --phrase-fichier /out/kikan-sign-key-passphrase && chown 10001:10001 /out/kikan-sign-key.pem /out/kikan-sign-key-passphrase && chmod 600 /out/kikan-sign-key.pem /out/kikan-sign-key-passphrase" >/dev/null
chmod 700 "$dossier"
