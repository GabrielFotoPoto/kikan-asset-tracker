# Kikan - banc d'essai de l'assistant (lot A0) : executeur des scenarios. Bibliotheque standard Python seulement (aucune
# dependance a auditer). Image multi-architecture (amd64, arm64) epinglee par empreinte.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin banc \
 && mkdir /modeles /resultats && chown 10001:10001 /modeles /resultats
WORKDIR /banc
COPY modeles.json ./
COPY banc ./banc
COPY tests ./tests
USER 10001:10001
ENTRYPOINT ["python", "-m"]
CMD ["banc.executer", "--help"]
