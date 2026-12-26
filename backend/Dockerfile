FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

# Utilisateur non privilegie ; /certs et /archive sont les volumes d'ecriture.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin kikan \
 && mkdir -p /certs /archive \
 && chown kikan:kikan /certs /archive

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

# Version affichee par /health (positionnee a la construction des images publiees)
ARG KIKAN_VERSION=dev
ENV KIKAN_VERSION=$KIKAN_VERSION
ARG KIKAN_RELEASE_DATE=
ENV KIKAN_RELEASE_DATE=$KIKAN_RELEASE_DATE

USER kikan
EXPOSE 8000
# --no-proxy-headers : uvicorn ne reecrit jamais l'adresse du client depuis X-Forwarded-For (par defaut il le fait pour un pair
# 127.0.0.1). L'adresse vient seulement de auth.client_ip : X-Real-IP pose par le nginx de Kikan, accepte d'un proxy de confiance.
# --ws none : Kikan n'utilise aucun WebSocket ; uvicorn journaliserait leur adresse complete, chaine de requete comprise.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-proxy-headers", "--ws", "none"]
