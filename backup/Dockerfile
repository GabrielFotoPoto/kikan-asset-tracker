# Image de sauvegarde et de restauration de Kikan : pg_dump et pg_restore 19 (comme la base), age (chiffrement), SMB (smbprotocol).
FROM postgres:19@sha256:4ea94de574c17f0372722806c949757050fbb1cd7648410fe45d6bba275cc00e

COPY requirements.txt /tmp/requirements.txt
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv age ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && python3 -m venv /opt/venv \
 && cd /tmp && /opt/venv/bin/pip install --no-cache-dir --no-deps -r requirements.txt \
 && /opt/venv/bin/pip check

ENV PATH=/opt/venv/bin:$PATH
WORKDIR /app
COPY kikan_backup.py test_retention.py test_cle_en_clair.py /app/
# Execute en root a dessein : la sauvegarde ecrit sur un partage ou un dossier de l'hote (droits DAC_READ_SEARCH et DAC_OVERRIDE, voir
# docs/SAUVEGARDE.md) ; le conteneur n'ecoute aucun port et n'est lance que par le profil backup ou restore.
# nosemgrep: dockerfile.security.missing-user-entrypoint.missing-user-entrypoint
ENTRYPOINT ["python", "/app/kikan_backup.py"]
