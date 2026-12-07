# Le dist est du JavaScript statique, identique pour toutes les architectures : on le construit sur la machine de build
# (pas sous emulation QEMU, dont `npm ci` plantait par moments en arm64).
FROM --platform=$BUILDPLATFORM node:24-alpine@sha256:116b800c3754b440ee0aa3ed2f20f5bf3d99a554bfd9adeea09ea8017f6e85f5 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.31-alpine@sha256:7fc0fb4af7bf006aeb31aea88069976060f8f0a0a86b667126742cc17f4e31ae
RUN apk add --no-cache openssl
# Modele de configuration : les variables ${KIKAN_*} sont substituees au demarrage.
COPY nginx.conf /etc/nginx/templates/default.conf.template
# Reglages communs du relais vers l'API, inclus par les locations /api/ (hors modele : aucune variable a substituer).
COPY proxy-api.conf /etc/nginx/kikan/proxy-api.conf
# Genere la redirection HTTP -> HTTPS au demarrage (origine fixe KIKAN_PUBLIC_URL ou $kikan_valid_host strict).
COPY gen-redirect.sh /docker-entrypoint.d/35-kikan-redirect.sh
# Genere un certificat TLS auto-signe au premier demarrage (volume /etc/nginx/certs).
COPY gen-cert.sh /docker-entrypoint.d/40-kikan-cert.sh
RUN chmod +x /docker-entrypoint.d/35-kikan-redirect.sh /docker-entrypoint.d/40-kikan-cert.sh
COPY --from=build /app/dist /usr/share/nginx/html
ENV KIKAN_HTTPS_PORT=3443
ENV KIKAN_PUBLIC_URL=""
EXPOSE 80 443
