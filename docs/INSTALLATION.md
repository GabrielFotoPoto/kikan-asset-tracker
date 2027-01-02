# Guide d'installation

Ce guide s'adresse à la personne qui installe et exploite Kikan (administrateur système). Il va du serveur vide à une instance utilisable,
sauvegardée et à jour. Pour l'utilisation au quotidien, voir le [guide d'utilisation](GUIDE-UTILISATEUR.md).

> Kikan manipule des données personnelles (salariés) et produit des documents qui font preuve (remises signées). Il se déploie **sur le réseau de
> l'organisation** (on-premise) et ne doit **jamais être exposé directement sur Internet**.

## 1. Avant de commencer

| Il vous faut | Détail |
|---|---|
| Un serveur | Linux (recommandé) ou Windows avec Docker Desktop. Le service de conversion Word est limité à 1 Go de mémoire ; prévoyez de la place disque pour les PDF scellés si le stockage reste local. |
| **Docker** et **Docker Compose** (v2) | `docker --version` et `docker compose version` doivent répondre. |
| Un accès à GitHub Container Registry | seulement pour la méthode A (images publiées). |
| Un nom ou une adresse pour Kikan | par exemple `kikan.exemple.local` : sert au certificat HTTPS et aux liens des e-mails. |
| *Facultatif* : un serveur SMTP interne | rappels, rapport mensuel et « Mot de passe oublié ? » (comptes du portail salarié). |
| *Facultatif* : un partage réseau (SMB) | sauvegarde nocturne chiffrée, et stockage des PDF scellés. |

Deux méthodes d'installation :

- **A. Images publiées** (recommandée) : rien à compiler, on télécharge les images de la version voulue.
- **B. Depuis les sources** : on clone le dépôt et Docker compile les images (utile pour tester une version en cours de développement).

## 2. Récupérer les fichiers

**Méthode A**, sans cloner le dépôt : sur la page de la version (https://github.com/GabrielFotoPoto/kikan-asset-tracker/releases), télécharger
`docker-compose.yml`, `docker-compose.ghcr.yml` et le modèle de configuration, et les mettre dans un dossier dédié, par exemple `/opt/kikan` ou `C:\kikan`.

> GitHub renomme le modèle de configuration : le fichier s'appelle `default.env.example` sur la page de la version. Il se copie en `.env` (étape 3).

**Méthode B** :

```bash
git clone https://github.com/GabrielFotoPoto/kikan-asset-tracker.git /opt/kikan
cd /opt/kikan
```

## 3. Configurer `.env`

Le fichier `.env` contient les secrets : **ne le versionnez jamais** et gardez-en une copie en lieu sûr (il est aussi inclus, chiffré, dans les sauvegardes).

```bash
cp .env.example .env            # méthode B ;  cp default.env.example .env  (méthode A)
```

Renseignez au minimum :

| Variable | Rôle | Comment la remplir |
|---|---|---|
| `POSTGRES_PASSWORD` | mot de passe de la base | une valeur longue et aléatoire |
| `KIKAN_SECRET_KEY` | signature des sessions (32 caractères minimum) | `python -c "import secrets; print(secrets.token_urlsafe(48))"` ou `openssl rand -base64 48` |
| `KIKAN_ENV` | `production` (valeur par défaut, à garder en exploitation) ; `development` réservé au poste de développement | refuse de démarrer sans clé solide, masque la documentation interactive de l'API et impose le cookie de session sécurisé |
| `KIKAN_PUBLIC_URL` | adresse publique en HTTPS, par exemple `https://kikan.exemple.local` | **nécessaire** pour les liens des e-mails et « Mot de passe oublié ? » |
| `KIKAN_ADMIN_USER` / `KIKAN_ADMIN_PASSWORD` | premier compte | facultatif : sinon un mot de passe aléatoire est généré (voir étape 5) |
| `KIKAN_OUBLI_REFUS_MAX_IP` | plafond par adresse des demandes « Mot de passe oublié » refusées détaillées au journal | facultatif : `10` par défaut (`1` à `1000`) |
| `KIKAN_OUBLI_REFUS_MAX_TOTAL` | plafond total des demandes « Mot de passe oublié » refusées détaillées au journal | facultatif : `60` par défaut (`1` à `10000`) |
| `KIKAN_OUBLI_REFUS_WINDOW_SEC` | durée de la fenêtre de ce plafond (secondes) | facultatif : `300` par défaut (`30` à `86400`) |

Autres réglages utiles (tous facultatifs, commentés dans `.env.example`) : `KIKAN_BIND` et `KIKAN_TLS_SAN` (accès depuis le réseau, étape 6),
`KIKAN_TIMEZONE` (fuseau de l'organisation : dates des noms de fichier, jours et mois des statistiques et du rapport mensuel, calcul des échéances - renouvellements, prévisions, revue des accès, purge RGPD et rappels - et heure d'envoi des rappels par e-mail ; `Europe/Paris` par défaut), `KIKAN_STORAGE_BACKEND` (étape 8), `KIKAN_TOKEN_TTL_MIN` (durée de session, 240 min par défaut ; réglable ensuite dans Paramétrage).

## 4. Démarrer

**Méthode A** (images publiées) :

```bash
export KIKAN_VERSION=0.8.0       # la version voulue ; par défaut : la dernière version finale. Préférez la ligne KIKAN_VERSION=... dans .env (voir .env.example) : un export ne vaut que pour ce terminal
docker compose -f docker-compose.yml -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.yml -f docker-compose.ghcr.yml up -d --no-build
```

**Méthode B** (sources) :

```bash
docker compose up -d --build
```

Si le téléchargement des images est refusé
(paquets non publics), connectez-vous d'abord : `docker login ghcr.io` avec un jeton personnel GitHub autorisé à lire les paquets (`read:packages`).

Vérification (une minute après le démarrage) :

```bash
docker compose ps                      # db, api, web et converter : "Up" (healthy)
curl -sk https://localhost:3443/api/health
```

La réponse attendue est `{"status":"ok","app":"Kikan","version":"0.8.0"}`. La base est créée et les migrations s'appliquent seules au démarrage de l'API.

## 5. Première connexion

1. Ouvrez **https://localhost:3443** (ou l'adresse du serveur). Le certificat est **auto-signé** : le navigateur affiche un avertissement à accepter
   (voir l'étape 6 pour le remplacer par celui de l'organisation).
2. Si vous n'avez pas défini `KIKAN_ADMIN_PASSWORD`, le mot de passe du compte `admin` est affiché **une seule fois** dans les journaux :

   ```bash
   docker compose logs api | grep "COMPTE INITIAL"
   ```

   Ce mot de passe est **provisoire** : Kikan impose de le changer dès la première connexion.
3. Créez ensuite des **comptes nominatifs** (page *Comptes*) et gardez `admin` comme compte de secours. Gardez au moins **deux comptes informatique locaux** : « Mot de passe oublié ? » ne sert qu'au portail salarié, l'un réinitialise donc l'autre.

![Écran de connexion](captures/guide-connexion.png)

## 6. Accès depuis le réseau et HTTPS

Par défaut, l'interface n'est publiée que sur la machine locale (`127.0.0.1`). Pour l'ouvrir au réseau de l'organisation (postes, **tablette de signature**) :

1. Dans `.env` : `KIKAN_BIND=<adresse IP du serveur>` et `KIKAN_TLS_SAN=DNS:kikan.exemple.local,IP:192.168.1.10` (noms et adresses ajoutés au certificat).
2. À faire **avant le premier démarrage** (le certificat est généré une fois) ; sinon supprimer le volume `kikan_webcerts` pour le régénérer.
3. Ouvrir le port `3443` du pare-feu vers le réseau interne **uniquement**.

> **Compatibilité TLS** : nginx n'accepte en TLS 1.2 que des suites ECDHE avec AES-GCM ou ChaCha20-Poly1305 (voir [SECURITY.md](../SECURITY.md)). Les navigateurs et tablettes récents n'y voient rien ; un très vieux poste ou un outil ancien qui ne sait pas les négocier ne pourra pas se connecter. Pour vérifier : `openssl s_client -connect serveur:443 -tls1_2 -cipher AES128-SHA` doit échouer, et `-cipher ECDHE-RSA-AES128-GCM-SHA256` réussir.

**Certificat de l'organisation** : montez-le dans le volume `kikan_webcerts` (fichiers `kikan.crt` et `kikan.key`) à la place du certificat auto-signé ; les postes ne verront alors plus d'avertissement.

**Derrière un reverse-proxy d'entreprise** : Nginx ne voit alors que l'adresse du proxy, et tous les utilisateurs partageraient la même limite de tentatives
de connexion. Décommentez dans `frontend/nginx.conf` les lignes `set_real_ip_from` / `real_ip_header` en indiquant l'adresse du proxy (jamais un réseau plus large).

**Compression HTTP (`gzip`)** : `frontend/nginx.conf` compresse en `gzip` les réponses texte (HTML, CSS, JS, JSON, SVG, manifeste web) dès 256 octets avec `Vary: Accept-Encoding` et `gzip_proxied any` (actif aussi derrière un reverse-proxy amont qui pose un en-tête `Via`), tout en excluant les formats déjà compressés (images, PDF, archives XLSX/ZIP, polices WOFF2) et les routes d'authentification ou d'émission de secrets (`/api/auth/`, `/api/integrations/tokens`, `/api/delegations`, `/api/users/*/compte-demandeur` et `/api/users/comptes-demandeurs-lot`, défense en profondeur contre BREACH). Si un reverse-proxy d'entreprise est placé devant Kikan, laissez Kikan compresser en relayant `Accept-Encoding` et `Vary` - ou, si le proxy amont compresse lui-même, veillez à y exclure ces mêmes routes.

**Adresse du client vue par l'API** : laissez `KIKAN_TRUSTED_PROXIES` vide. L'API ne croit alors l'en-tête `X-Real-IP` que du conteneur `web` (le nginx de Kikan) ; la machine hôte et les autres conteneurs ne peuvent plus choisir l'adresse vue par Kikan. Si l'API journalise au démarrage `KIKAN_TRUSTED_PROXIES trop large`, revoyez cette variable (`docker compose logs api | grep TRUSTED`). Détails dans [API.md](API.md), « Adresse du client ».

## 7. Premier paramétrage

Dans cet ordre, depuis un compte informatique (détail dans le [guide d'utilisation](GUIDE-UTILISATEUR.md)) :

1. **Entités** : le groupe et ses filiales (ou import CSV / Excel).
2. **Paramétrage** : types de matériel, services, catégories de besoin, **modèle de PDF** (logo, mentions).
3. **Chartes** : déposer la charte informatique (Word, PDF ou Markdown), globale ou par entité.
4. **Comptes** : un compte nominatif par personne, avec son rôle (informatique, RH, lecture) et, pour RH et lecture, le périmètre d'entités.
5. **Salariés, matériel, accès applicatifs** : saisie, ou **Import** de l'existant (modèles CSV et Excel fournis).
6. **E-mails** (Paramétrage, onglet E-mails) : serveur SMTP interne (une adresse link-local ou de métadonnées cloud est refusée ; les adresses privées sont acceptées par défaut, ou refusées avec `KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser` si le relais est externe ; l'adresse IP résolue est épinglée à la connexion), expéditeur, adresse de liste, puis message de test. `KIKAN_PUBLIC_URL` doit être défini.
7. **Stockage et sauvegarde** (vues *Stockage* et *Sauvegarde*) : étapes 8 et 9.

Pour **essayer avant de saisir les vraies données**, utilisez le jeu de démonstration sur une instance vide : `bash scripts/demo.sh charger` (retrait : `bash scripts/demo.sh effacer`).
Il refuse de se charger si la base contient déjà des données réelles.

## 8. Où sont stockés les PDF scellés ?

Par défaut dans le volume Docker `kikan_archive`. On peut les déposer ailleurs, un seul moteur à la fois (`KIKAN_STORAGE_BACKEND`) :

| Moteur | Quand | Documentation |
|---|---|---|
| `local` | par défaut ; le volume peut être un lecteur réseau monté sur l'hôte | ce guide |
| `smb` | partage Windows/Samba | `.env.example` |
| `webdav` | partage web (HTTPS) | `.env.example` |
| `sharepoint` | SharePoint Online | [SHAREPOINT.md](SHAREPOINT.md) |
| `docuware` | DocuWare | [DOCUWARE.md](DOCUWARE.md) |

Le PDF est toujours écrit d'abord en local, déposé, relu et **comparé par empreinte SHA-256** ; si le stockage distant est indisponible, la signature réussit et le dépôt est repris plus tard.
La vue **Stockage** de la page *Stockage et sauvegarde* teste la connexion et permet de copier les documents vers un nouveau moteur.
Délais des moteurs distants (`backend/app/filestore.py`) : `KIKAN_STORAGE_TIMEOUT_SEC` (15 s par défaut) est le délai de connexion du partage SMB (ligne 382) et le délai d'une requête WebDAV (ligne 517) ; `KIKAN_STORAGE_DEADLINE_SEC` (par défaut le double, 30 s) borne une opération SMB entière (ligne 364). Ce sont des entiers en secondes. `KIKAN_STORAGE_TIMEOUT_SEC` accepte de 1 à 3600 ; une valeur hors de ces bornes (texte, décimal, zéro, négatif) est remplacée par 15 s avec un avertissement dans le journal (la valeur n'y est pas recopiée) et l'API démarre. `KIKAN_STORAGE_DEADLINE_SEC` reste strict : une valeur invalide fait échouer l'opération SMB avec une erreur de configuration (`_entier_env`).

### Clé de scellement chiffrée (secrets Docker)

La clé privée de scellement n'est jamais écrite dans le volume `kikan_certs` (donc jamais dans les sauvegardes de ce volume) : Kikan
la lit dans un secret Docker en lecture seule (`/run/secrets/kikan-sign-key.pem`, PKCS#8 chiffré en AES-256) et la déchiffre avec la
phrase de passe d'un second secret (`/run/secrets/kikan-sign-key-passphrase`). `docker-compose.yml` déclare ces secrets à partir des
fichiers hôtes `./secrets/kikan-sign-key.pem` et `./secrets/kikan-sign-key-passphrase` (surchargeables par
`KIKAN_SIGN_KEY_HOST_FILE` et `KIKAN_SIGN_KEY_PASSPHRASE_HOST_FILE`) et les monte en lecture seule dans l'API ; les variables
`KIKAN_SIGN_KEY_PATH` et `KIKAN_SIGN_KEY_PASSPHRASE_FILE` désignent leurs chemins dans le conteneur. Le dossier `secrets/` est ignoré
par Git : ne le versionnez jamais, sauvegardez-le à part et ne mettez jamais son contenu dans un journal, une variable d'environnement
ni une sortie de commande.

La clé chiffrée et la phrase de passe sont toutes deux dans le même dossier hôte `./secrets` : le chiffrement protège une copie
hors de l'hôte (sauvegarde, dépôt), mais **pas un hôte compromis** ni un accès administrateur à l'hôte Docker, qui peut lire les
deux fichiers.

**Installation neuve** : préparez l'image API (`docker compose build api` en méthode B, ou l'image publiée
`ghcr.io/gabrielfotopoto/kikan-api:<version>`), puis générez la clé chiffrée et sa phrase de passe (aucune n'est affichée) :

```bash
umask 077
mkdir -p secrets && chmod 700 secrets
API_IMAGE=ghcr.io/gabrielfotopoto/kikan-api:latest   # ou l'image construite localement
docker run --rm --user 0:0 --entrypoint sh -v "$PWD/secrets:/out:rw" "$API_IMAGE" -c \
  "python -m app.cle_scellement generer --cle-chiffree /out/kikan-sign-key.pem --phrase-fichier /out/kikan-sign-key-passphrase && chown 10001:10001 /out/kikan-sign-key.pem /out/kikan-sign-key-passphrase && chmod 600 /out/kikan-sign-key.pem /out/kikan-sign-key-passphrase"
```

Sous Linux/macOS, `chmod 700 secrets` rend le dossier parent privé ; sous Windows, remplacez cette commande par une restriction NTFS
au compte administrateur (ne pas utiliser `chmod 700` de Git Bash sur ce dossier, qui bloque Docker Desktop). Les fichiers de secret
doivent être possédés par l'utilisateur de l'API (`10001:10001`, l'utilisateur `kikan` de `backend/Dockerfile`) et en mode `0600`
(ou `0400`) ; les commandes ci-dessus le posent.

Démarrez ensuite la pile : le certificat auto-signé est créé dans `kikan_certs` au premier scellement ou à l'écran Paramétrage
(la clé n'y est jamais copiée). Pour un certificat d'AC, voir la section suivante.

**Refus au démarrage sans secret de scellement valide** : l'API vérifie le secret de scellement (clé chiffrée et phrase de passe)
et, si un certificat existe, sa correspondance avec la clé, **avant** d'initialiser la base. En cas de secret absent, de phrase
absente, vide, trop longue ou incorrecte, de clé non chiffrée ou de certificat d'une autre clé, le conteneur API s'arrête avec un
code non nul : la boucle de redémarrage est visible dans `docker compose logs api`, avec un motif fixe sans chemin ni valeur
secrète qui renvoie vers la section **Migration** ci-dessous. Une installation non migrée (clé en clair dans `/certs`, aucun secret
chiffré dans `./secrets`) ne démarre donc plus : suivez la migration avant de mettre à jour ; la clé en clair est conservée
jusqu'à `supprimer-clair`. Un certificat absent ne bloque pas le démarrage et n'est pas créé à ce moment-là (il reste créé au
premier scellement ou à l'écran Paramétrage). La règle s'applique aussi avec `KIKAN_ENV=development`.
Pour une reprise après sinistre depuis une archive antérieure à la migration, la restauration ne réinstalle plus la clé en clair :
extrayez `kikan-key.pem` de l'archive à la main (`age` puis `tar`, voir `docs/SAUVEGARDE.md`), lancez `chiffrer` avec la phrase
de passe (section **Migration** ci-dessous), remettez les secrets dans `./secrets`, puis démarrez l'API. S'il n'existe ni secret
ni archive antérieure à la migration, générez une nouvelle clé et un nouveau certificat (procédure **Installation neuve** ci-dessus) :
les PDF déjà scellés restent valides car chacun embarque son certificat.

**Migration d'une installation existante** (clé en clair dans `/certs/kikan-key.pem`) : la clé et le certificat restent les mêmes et
les PDF déjà scellés restent vérifiables. Faites d'abord une **sauvegarde vérifiée** du volume `kikan_certs` (clé en clair et certificat)
pour pouvoir revenir en arrière. Créez le dossier privé et la phrase de passe (sans l'afficher et sans jamais écraser un fichier existant,
grâce à `generer-phrase` qui refuse un nom déjà pris), puis chiffrez la clé existante : l'outil vérifie que le certificat correspond à la
clé, écrit la clé chiffrée, contrôle qu'elle se relit et **laisse la clé en clair en place** (sauvegarde) jusqu'à l'étape explicite de
suppression, après vérification réelle du nouveau montage.

```bash
umask 077
mkdir -p secrets && chmod 700 secrets
API_IMAGE=ghcr.io/gabrielfotopoto/kikan-api:latest   # ou l'image construite localement
docker run --rm --user 0:0 --entrypoint sh -v "$PWD/secrets:/out:rw" "$API_IMAGE" -c \
  "test ! -e /out/kikan-sign-key.pem && test ! -e /out/kikan-sign-key-passphrase && python -m app.cle_scellement generer-phrase --phrase-fichier /out/kikan-sign-key-passphrase && chown 10001:10001 /out/kikan-sign-key-passphrase && chmod 600 /out/kikan-sign-key-passphrase"
VOL=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/certs"}}{{.Name}}{{end}}{{end}}' kikan-api)
docker run --rm --user 0:0 --entrypoint sh -v "$VOL:/certs" -v "$PWD/secrets:/out:rw" "$API_IMAGE" -c \
  "python -m app.cle_scellement chiffrer --cle-source /certs/kikan-key.pem --certificat /certs/kikan-cert.pem --phrase-fichier /out/kikan-sign-key-passphrase --cle-chiffree /out/kikan-sign-key.pem && chown 10001:10001 /out/kikan-sign-key.pem && chmod 600 /out/kikan-sign-key.pem"
docker compose up -d
```

Remplacez `kikan-api` par `<KIKAN_PREFIX>-api` si vous avez changé le préfixe. Vérifiez que la pile démarre, que l'état du scellement
montre le même certificat et qu'un scellement fonctionne (ou qu'un PDF de test est produit) ; alors seulement, supprimez explicitement
la clé en clair, après contrôle par l'outil que la copie chiffrée correspond exactement à la clé en clair et au certificat :

```bash
docker run --rm --user 0:0 --entrypoint sh -v "$VOL:/certs" -v "$PWD/secrets:/out:ro" "$API_IMAGE" -c \
  "python -m app.cle_scellement supprimer-clair --cle-source /certs/kikan-key.pem --cle-chiffree /out/kikan-sign-key.pem --phrase-fichier /out/kikan-sign-key-passphrase --certificat /certs/kikan-cert.pem"
```

Contrôlez enfin que `/certs` ne contient plus `kikan-key.pem`, que le certificat n'a pas changé et que les secrets sont possédés par
`10001:10001` en mode `0600` dans un dossier `secrets/` privé (`0700` sous Linux/macOS, ACL NTFS sous Windows). Les sauvegardes
antérieures contiennent encore l'ancienne clé en clair (protégée par le chiffrement `age` de l'archive) : laissez-les sortir par rotation.

**En cas de clé ou de phrase absente, illisible ou fausse**, le scellement est refusé explicitement (HTTP 503, journal `kikan.signing`
sans secret, message public uniforme et détail réservé au journal administrateur) et Kikan ne reprend jamais en silence sur une
nouvelle clé auto-signée ; la clé existante n'est jamais écrasée. La même vérification refuse un certificat de `/certs` qui ne
correspond pas à la clé du secret. L'état du scellement signale un secret absent, invalide ou non concordant, et la présence
éventuelle de l'ancienne clé en clair.

### Remplacer le certificat de scellement auto-signé par un certificat d'AC, avec sa chaîne

Kikan crée un certificat **auto-signé** dans le volume `kikan_certs` à partir de la clé chiffrée (section précédente) : les PDF sont intègres (toute modification
invalide le sceau), mais un lecteur PDF affiche une signature « d'identité inconnue ». Pour une valeur probante reconnue, remplacez-le par un
certificat émis par une autorité de certification (AC interne de l'organisation ou AC du commerce) et déposez sa **chaîne** : elle est alors
embarquée dans chaque PDF scellé, et un poste qui fait confiance à la racine valide la signature sans rien installer d'autre.

1. **Demander le certificat** : un certificat de cachet ou de signature de documents (usages de clé `digitalSignature` et `nonRepudiation`),
   pas un certificat de serveur web. Préparez trois fichiers **PEM** dans un dossier temporaire du serveur, par exemple `nouveau-sceau/` :

   | Fichier | Contenu | Droits |
   |---|---|---|
   | `kikan-key.pem` | la clé privée, non chiffrée, temporaire (chiffrée dans `secrets/kikan-sign-key.pem` à l'étape 3, conservée jusqu'à suppression explicite) | `0600` |
   | `kikan-cert.pem` | le certificat de scellement seul | `0644` |
   | `kikan-chain.pem` | facultatif, recommandé : les AC intermédiaires puis la racine, **certificats seulement** | `0644` |

   Depuis un fichier PKCS#12 (`.p12` ou `.pfx`) remis par l'AC :

   ```bash
   openssl pkcs12 -in sceau.p12 -nocerts -nodes -out nouveau-sceau/kikan-key.pem
   openssl pkcs12 -in sceau.p12 -clcerts -nokeys -out nouveau-sceau/kikan-cert.pem
   openssl pkcs12 -in sceau.p12 -cacerts -nokeys -out nouveau-sceau/kikan-chain.pem
   # la cle et le certificat doivent aller ensemble : les deux empreintes doivent etre identiques
   openssl x509 -in nouveau-sceau/kikan-cert.pem -noout -pubkey | openssl sha256
   openssl pkey -in nouveau-sceau/kikan-key.pem -pubout | openssl sha256
   ```

   Le fichier de chaîne part dans chaque PDF : il ne doit **jamais** contenir de clé privée (Kikan le refuse s'il en trouve une).
2. **Sauvegarde** : la sauvegarde chiffrée (étape 9) contient le volume `kikan_certs` (certificat et chaîne) ; la clé chiffrée est
   le secret Docker hors volume (`secrets/`), à sauvegarder séparément. Lancez-en une juste avant le remplacement pour pouvoir revenir
   en arrière. Les PDF déjà scellés restent valides : chacun embarque le certificat qui l'a scellé.
3. **Chiffrer la nouvelle clé puis copier certificat et chaîne dans le volume** (le conteneur de l'API est en lecture seule, on passe
   par des conteneurs jetables avec le même `API_IMAGE` qu'à la section précédente) :

   ```bash
   docker compose stop api
   mv -n secrets/kikan-sign-key.pem secrets/kikan-sign-key.pem.ancien
   mv -n secrets/kikan-sign-key-passphrase secrets/kikan-sign-key-passphrase.ancien
   docker run --rm --user 0:0 --entrypoint sh -v "$PWD/secrets:/out:rw" "$API_IMAGE" -c \
     "test ! -e /out/kikan-sign-key.pem && test ! -e /out/kikan-sign-key-passphrase && python -m app.cle_scellement generer-phrase --phrase-fichier /out/kikan-sign-key-passphrase && chown 10001:10001 /out/kikan-sign-key-passphrase && chmod 600 /out/kikan-sign-key-passphrase"
   docker run --rm --user 0:0 --entrypoint sh -v "$PWD/secrets:/out:rw" -v "$PWD/nouveau-sceau:/src" "$API_IMAGE" -c \
     "python -m app.cle_scellement chiffrer --cle-source /src/kikan-key.pem --certificat /src/kikan-cert.pem --phrase-fichier /out/kikan-sign-key-passphrase --cle-chiffree /out/kikan-sign-key.pem && chown 10001:10001 /out/kikan-sign-key.pem && chmod 600 /out/kikan-sign-key.pem"
   VOL=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/certs"}}{{.Name}}{{end}}{{end}}' kikan-api)
   docker run --rm -v "$VOL:/certs" -v "$PWD/nouveau-sceau:/src:ro" alpine:3.20 sh -c 'cp /src/kikan-cert.pem /src/kikan-chain.pem /certs/ && chown 10001:10001 /certs/kikan-cert.pem /certs/kikan-chain.pem && chmod 644 /certs/kikan-cert.pem /certs/kikan-chain.pem; rm -f /certs/kikan-key.pem'
   docker compose up -d
   ```

   Remplacez `kikan-api` par `<KIKAN_PREFIX>-api` si vous avez changé le préfixe ; sans fichier de chaîne, retirez `/src/kikan-chain.pem`
   de la commande `cp` et `/certs/kikan-chain.pem` des commandes `chown` et `chmod`.
4. **Contrôler** dans **Paramétrage > Etat du scellement** : l'émetteur est votre AC, le badge « auto-signe » a disparu et la ligne
   **Chaine de certification** indique « presente (N certificats) » (« absente » sans fichier de chaîne ; une chaîne refusée est signalée
   en rouge, « invalide », suivie du motif).

   ![Etat du scellement avec un certificat émis par une AC (certificat fictif)](captures/parametrage-etat-scellement.png)

   Le même état est rendu par `GET /api/parametres/etat` (champ `chaine` : `absente`, `valide` avec le nombre de certificats, ou
   `invalide` avec le motif). Une chaîne illisible ou qui ne correspond pas au certificat (AC émettrice absente, certificat en trop,
   AC expirée) est **ignorée** : les PDF restent scellés avec le certificat seul, et l'API l'écrit dans ses journaux au démarrage et au
   premier scellement (`docker compose logs api | grep -i chaine`), sans jamais citer la clé ni le contenu du fichier.
5. **Vérifier un document** : signez une remise de test et ouvrez le PDF dans un lecteur PDF d'un poste qui fait confiance à la racine
   (racine interne déployée sur les postes, ou AC reconnue par le lecteur) : la signature doit apparaître valide et approuvée.
   Après cette vérification seulement, supprimez explicitement la clé en clair temporaire (la copie chiffrée est contrôlée avant
   suppression), puis effacez le dossier `nouveau-sceau/` :

   ```bash
   docker run --rm --user 0:0 --entrypoint sh -v "$PWD/nouveau-sceau:/src" -v "$PWD/secrets:/out:ro" "$API_IMAGE" -c \
     "python -m app.cle_scellement supprimer-clair --cle-source /src/kikan-key.pem --cle-chiffree /out/kikan-sign-key.pem --phrase-fichier /out/kikan-sign-key-passphrase --certificat /src/kikan-cert.pem"
   rm -rf nouveau-sceau
   ```

Retour arrière : restaurer le volume `kikan_certs` depuis la sauvegarde et remettre les anciens fichiers `secrets/kikan-sign-key.pem.ancien`
et `secrets/kikan-sign-key-passphrase.ancien` à leur place, puis redémarrer l'API.

### Horodatage RFC 3161 des PDF scellés (facultatif)

Par défaut, le scellement PAdES n'est **pas** horodaté par un tiers : la date de signature est celle de l'horloge du serveur. Une autorité d'horodatage (RFC 3161) atteste à un tiers qu'un PDF existait à une date donnée ; c'est ce qui donne une preuve de date opposable et permet la validation à long terme (PAdES-B-T).

**Quand l'activer** : seulement si l'organisme a besoin de cette preuve (exigence juridique ou contractuelle, litige possible sur la date d'une remise). Sinon, laissez-le désactivé : aucun envoi, aucune dépendance à un service tiers.

**Ce qui est transmis, et à qui** : pour chaque PDF scellé, l'**empreinte SHA-256 de la signature CMS du document** (l'horodatage porte sur la valeur de signature, comme l'attribut *signature-time-stamp* de PAdES-B-T ; jamais le document ni une donnée personnelle directe) et, par la connexion, l'**adresse IP du serveur Kikan** (celle d'une machine ; avec une autorité publique, l'adresse IP publique de l'organisme). À inscrire au registre des traitements de l'organisme.

**Activation** : `KIKAN_TSA_URL=https://autorite.exemple.test/tsr` dans `.env` (une seule autorité ; `http` ou `https`, sans identifiant dans l'adresse), puis `docker compose up -d`. Sans cette variable, rien ne part. Même garde réseau que les autres connecteurs (`netguard`) : les adresses link-local, multicast et de métadonnées cloud sont refusées, les adresses privées sont autorisées par défaut (`KIKAN_CONNECTEURS_RESEAU_PRIVE`), l'adresse validée est celle utilisée, les redirections et les proxys d'environnement ne sont pas suivis, et le certificat TLS est vérifié.

**Ce que Kikan vérifie dans le jeton, et ce qu'il ne vérifie pas** (RFC 3161, 2.2 et 2.3) : avant d'incorporer un jeton au PDF, Kikan vérifie le **statut « accordé »** et le **nonce**, que l'**algorithme et la valeur de l'empreinte du jeton sont ceux qui ont été envoyés**, que la **signature du jeton** est valide pour le certificat qu'il embarque et que ce certificat porte l'**usage étendu « horodatage » (critique)**. Le contenu signé du jeton (TSTInfo) est lu **strictement** : aucun octet après la structure, et **aucun champ inconnu ou en trop dans la séquence signée** (la structure ré-encodée en DER doit être identique, octet pour octet, à celle reçue : un jeton en BER non DER est donc aussi refusé). Ses champs sont contrôlés **dans le jeton signé** : version, empreinte, nonce, numéro de série, heure présente et à moins d'un jour de celle du serveur, l'heure devant être écrite **en UTC avec le suffixe Z** (RFC 3161, 2.4.2 : un décalage horaire explicite est refusé même s'il désigne le même instant ; le texte est contrôlé avant toute conversion en date). Le jeton doit avoir **un seul signataire** et **désigner son certificat de signature** par **un seul** attribut *signing-certificate* (v1) **ou** *signing-certificate-v2* (choix de prudence propre à Kikan : un seul attribut est accepté, la présence de plusieurs attributs, ou des deux versions à la fois, est un rejet, et son absence aussi ; le RFC 5035 n'impose pas cette exclusivité et admet la coexistence des deux versions) avec une empreinte, un émetteur et un numéro de série qui correspondent. Un jeton qui échoue à l'un de ces contrôles est refusé : repli (PDF scellé sans horodatage, motif « jeton d'horodatage invalide »). **Sans `KIKAN_TSA_CA_BUNDLE`, la chaîne du certificat de l'autorité vers une ancre de confiance n'est PAS vérifiée** : un jeton bien formé, émis par n'importe quel certificat d'horodatage, est accepté. Pour la vérifier, renseignez `KIKAN_TSA_CA_BUNDLE=/ca/autorite-temps.pem` (certificats PEM des ancres de confiance de l'autorité, dans le dossier monté sur `/ca`) : le jeton est alors refusé si son certificat ne chaîne pas vers elles (fichier illisible : refus, motif « ancres de confiance illisibles » ; le fichier est lu une fois, puis relu si sa date ou sa taille change). **Dans tous les cas, ne sont pas vérifiés** : la révocation du certificat (CRL, OCSP), la politique de l'autorité et l'écart fin entre l'heure du jeton et celle du serveur (seul un écart de plus d'un jour est refusé). **Limites connues du contrôle du jeton, non vérifiées** : le ré-encodage DER du TSTInfo ne détecte pas du BER imbriqué dans les champs de type ANY (asn1crypto conserve leur contenu tel quel) ; la précision *accuracy* (millisecondes et microsecondes) n'est pas contrôlée dans l'intervalle 1 à 999 ; le champ facultatif *tsa* n'est pas comparé au nom du certificat signataire. La confiance dans l'autorité reste, pour ces points, à la charge du lecteur du PDF. Le jeton est accepté d'une autorité que l'informatique a configurée (`KIKAN_TSA_URL`) : la confiance repose sur cette configuration. **Limites de la validation structurelle** : le refus des champs en trop repose sur le ré-encodage DER du seul TSTInfo (asn1crypto ne les rejette pas lui-même) ; les autres structures du jeton (SignerInfo, certificats) sont contrôlées par pyHanko et asn1crypto, pas par un schéma ASN.1 maison. **Échéance** : la lecture des ancres (fichier, verrou) et la validation sont sous l'échéance du scellement ou de l'essai, mais un calcul sans point d'attente n'est pas interruptible ; l'échéance est donc aussi contrôlée **à la fin** de la validation, et un jeton validé trop tard est refusé (repli, motif « délai dépassé »).

**Repli propre** : si l'autorité est injoignable, répond mal, est trop lente ou émet un jeton refusé, le PDF est scellé **sans horodatage** : une autorité en panne ne bloque jamais une remise. Le délai d'une requête est de 5 s (résolution du nom, connexion et lecture comprises) et l'ensemble d'un scellement est borné à 8 s (pyHanko envoie une requête de dimensionnement puis la requête réelle). Le repli est signalé dans *Paramétrage*, rubrique *État du scellement* (ligne *Horodatage RFC 3161* : état, motif, date de la dernière tentative, nombre de PDF scellés sans horodatage depuis le démarrage) et dans `GET /v1/parametres/etat` (champ `horodatage`, sans adresse). **Pause** : après un échec, l'autorité n'est pas recontactée pendant 60 secondes, puis réessayée ; tant que son état n'est pas connu comme bon (au démarrage, en repli), **un seul scellement à la fois** la sollicite, les autres sont scellés sans horodatage ; un succès parti avant un échec n'efface pas la pause. États : *désactivé*, *configuré, pas encore utilisé*, *actif*, *repli*, *adresse invalide*. Les compteurs sont en mémoire seulement (perdus au redémarrage).

**Essai à la demande** : le bouton *Tester l'autorité de temps* (informatique) horodate une **empreinte aléatoire** (aucun document) et met l'état à jour ; l'essai est tracé dans le journal d'audit (`horodatage_essai`). Un essai réussi lève la pause (décision explicite de l'informatique), sauf si un échec est survenu depuis son départ, un essai ignore la pause mais est **limité à un toutes les 10 secondes, un seul à la fois, quota commun à l'écran et à l'API** (réponse `429` sinon). Par l'API, `POST /v1/parametres/horodatage/essai` suit le même cycle que les autres actions : simulation (`?dry_run=true`), qui répond **`409` si aucune autorité n'est configurée** (rien à tester), puis validation humaine dans Kikan ; **l'essai part après le clic, en tâche de fond, hors de tout verrou** : le reçu dit « lancé », le résultat se lit dans l'état du scellement et la trace `api_horodatage_test_termine` (`ok`, `echec` ou `essai trop rapproche`).

**Limites** : l'authentification par identifiants auprès de l'autorité n'est pas prise en charge ; **un PDF scellé pendant un repli n'est jamais horodaté après coup**. **Comparaison avec le contrôle de dérive de l'horloge** (section suivante) : le contrôle de dérive détecte une horloge du serveur fausse, sans rien attester à un tiers ; l'horodatage tiers atteste une date à un tiers, sans dire si l'horloge du serveur est juste. Ils se complètent.

### Surveiller la dérive de l'horloge du serveur (facultatif)

Les dates des remises, du journal d'audit et du certificat de scellement reposent sur l'heure du serveur. Kikan peut la comparer à celle de serveurs de temps que vous indiquez, et afficher l'écart dans *Paramétrage*, rubrique *État du scellement* (ligne *Horloge du serveur*) et dans `GET /v1/parametres/etat` (champ `horloge`, sans nom de serveur).

> **Limite à connaître** : ce contrôle **ne remplace pas une preuve de date opposable**. Il détecte une horloge fausse ; il n'atteste rien à un tiers. Une preuve opposable exige une autorité d'horodatage tierce (RFC 3161, `KIKAN_TSA_URL`, facultative et désactivée par défaut). Kikan **ne règle jamais l'horloge du serveur** et ne bloque ni remise ni scellement : il signale seulement.

**Désactivé par défaut, aucun serveur préconfiguré** : tant que `KIKAN_HORLOGE_SERVEURS` est vide, Kikan n'envoie aucun paquet. Indiquez de préférence le serveur NTP interne de l'organisme ou celui de votre fournisseur d'accès ; un pool public n'est à choisir que par décision de l'organisme (il verra l'adresse IP publique du serveur Kikan).

| Variable (`.env`) | Rôle | Défaut |
|---|---|---|
| `KIKAN_HORLOGE_SERVEURS` | Serveurs `hôte[:port]` séparés par des virgules (5 au plus ; IPv6 entre crochets) | vide = désactivé |
| `KIKAN_HORLOGE_SEUIL_MS` | Écart au-delà duquel l'état devient *dérive* (10 à 3 600 000) | `1000` |
| `KIKAN_HORLOGE_INTERVALLE_SEC` | Intervalle entre deux mesures (60 à 86 400) | `3600` |
| `KIKAN_HORLOGE_TIMEOUT_SEC` | Délai maximal d'attente par serveur (1 à 10) | `3` |

États affichés : *désactivé*, *première mesure en cours*, *ok* (écart sous le seuil), *dérive*, *injoignable* (aucune réponse valable). Avec plusieurs serveurs, l'écart retenu est la médiane des mesures valides. Un serveur NTP interne a le plus souvent une adresse privée : elle est **autorisée par défaut** (`KIKAN_CONNECTEURS_RESEAU_PRIVE=autoriser`) et refusée seulement avec `refuser` ; les adresses link-local, multicast et de métadonnées cloud sont toujours refusées. Le trafic UDP sortant du serveur doit être autorisé vers ces serveurs, sur le port indiqué (`hôte[:port]`, 123 par défaut). Chaque mesure envoie un datagramme par serveur, et au plus 3 si le nom du serveur correspond à plusieurs adresses dont les premières restent muettes. **Le contrôle suppose un seul processus de l'API** (configuration livrée : un seul worker `uvicorn`) : avec plusieurs workers, chacun ferait sa propre mesure et enverrait ses propres datagrammes. Après modification de `.env`, `docker compose up -d` recrée le conteneur de l'API ; la dernière mesure est conservée en mémoire seulement (perdue au redémarrage). Pour désactiver : vider `KIKAN_HORLOGE_SERVEURS`.

### Envoyer les événements sortants (webhooks, facultatif)

Kikan peut prévenir **un seul autre outil** de l'organisme (par exemple n8n, un outil de messagerie d'équipe, un outil de gestion) quand un fait métier survient : remise signée, restitution signée, départ déclaré, départ clôturé. **Désactivé par défaut.** Le message, signé HMAC-SHA256, ne contient que le type d'événement, un identifiant de référence, l'heure et un identifiant aléatoire : **aucun nom, e-mail, matricule, texte libre ni statut**. L'outil destinataire devient un destinataire de données personnelles : inscrivez-le au registre des traitements ([RGPD.md](RGPD.md)) et réglez la durée de conservation de ses journaux d'exécution. Le détail complet (charge utile, vérification de la signature avec vecteur de test, reprises et pertes, exemple de récepteur et points d'attention n8n) est dans [WEBHOOKS.md](WEBHOOKS.md).

Mise en place :

1. générer un secret de 32 caractères au minimum : `openssl rand -hex 32` ;
2. dans `.env` : `KIKAN_WEBHOOK_ACTIF=true`, `KIKAN_WEBHOOK_URL=https://n8n.exemple.local/webhook/kikan-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX` (remplacez les `X` par 32 caractères aléatoires, `openssl rand -hex 16` : un chemin devinable comme `/webhook/kikan` se trouve en une recherche ; la **signature HMAC-SHA256 reste la protection principale**, un envoi qui devine le chemin sans signature valide est refusé en `401` par le récepteur), `KIKAN_WEBHOOK_HOTES_AUTORISES=n8n.exemple.local`, `KIKAN_WEBHOOK_SECRET=...` (les dix variables, leur défaut et leurs bornes sont détaillés dans [WEBHOOKS.md](WEBHOOKS.md), section 7, commentés dans `.env.example` et déclarés dans `docker-compose.yml`) ;
3. `docker compose up -d` : le conteneur de l'API relit `.env` (sans la déclaration dans `docker-compose.yml`, les variables n'atteignent pas le conteneur).

Points à connaître avant d'activer :
- **Le chemin de l'URL est un secret** (les URL de webhook n8n contiennent un identifiant non devinable) : ne le journalisez ni ne le copiez, protégez `.env` ; Kikan n'écrit jamais l'URL complète dans ses journaux ni dans l'audit (nom d'hôte seulement).
- **Un hôte nu dans la liste blanche autorise tous les ports** du destinataire ; la forme `hôte:port` restreint au port indiqué. La liste blanche s'ajoute à la politique `KIKAN_CONNECTEURS_RESEAU_PRIVE` (un n8n interne nécessite `autoriser`, le défaut).
- **Livraison au mieux, jamais garantie** : file en mémoire ; un redémarrage, une file pleine ou l'épuisement des tentatives perd l'événement, sans reprise. Le destinataire qui ne peut rien perdre relit l'API `/v1` (recommandation : un balayage quotidien de rattrapage).
- **Alias des départs et `KIKAN_SECRET_KEY`** : la référence des événements de départ (`depart.declare`, `depart.cloture`) est un alias non résoluble calculé avec `KIKAN_SECRET_KEY` (celle de l'authentification, pas le secret des webhooks). Il est stable tant que cette clé ne change pas ; **si elle est absente ou trop courte (moins de 32 caractères) hors production, une clé aléatoire est générée à chaque démarrage et les alias changent à chaque redémarrage** : le destinataire ne peut plus rapprocher les départs d'un même salarié. En production, l'API refuse de démarrer sans clé solide. Tourner `KIKAN_SECRET_KEY` change tous les alias : à faire en connaissance de cause (détail dans [WEBHOOKS.md](WEBHOOKS.md), §1).
- **Vérification côté récepteur obligatoire** : signature, fenêtre de 300 s sur l'horodatage, identifiant d'événement déjà vu (doublon traité comme un succès). Le vecteur de test du §3 de [WEBHOOKS.md](WEBHOOKS.md) permet de vérifier l'implémentation octet pour octet.
- Au démarrage, Kikan fait une résolution DNS de contrôle du destinataire (`getaddrinfo`) : un DNS lent retarde légèrement le démarrage, sans jamais le bloquer ni le faire échouer. À l'arrêt, l'envoi en cours termine au plus sa reprise restante (120 s au plus) : l'arrêt n'interrompt pas une attente en cours. `Retry-After` n'est honoré que sur `429` (plafonné à 60 s).

L'événement n'est envoyé qu'**après le commit** de l'action métier : une transaction annulée (simulation `/v1` comprise) n'émet jamais rien, et une panne du destinataire ne ralentit ni ne fait échouer l'action.

## 9. Sauvegarde (à faire dès le premier jour)

Kikan fournit une sauvegarde **chiffrée** (base, PDF scellés locaux, clés, certificat, `.env`). Elle se met en place en quatre commandes ; le détail,
la planification nocturne (tâche Windows ou `cron`), la rétention (30 jours, puis une par mois pendant un an) et la restauration sont dans [SAUVEGARDE.md](SAUVEGARDE.md).

```bash
docker compose --profile backup run --rm -v ./cles:/keys backup keygen --out /keys   # 1. paire de clés
#  2. copier la clé privée (cles/identity.txt) HORS du serveur, en deux exemplaires, puis la supprimer du serveur
#  3. renseigner KIKAN_BACKUP_RECIPIENT et le partage KIKAN_BACKUP_SMB_* dans .env
docker compose --profile backup run --rm backup backup                               # 4. première sauvegarde
```

> **Sans la clé privée, aucune sauvegarde ne peut être restaurée.** Faites une restauration d'essai avant de compter dessus, puis chaque trimestre.
> La vue **Sauvegarde** de la page *Stockage et sauvegarde* et le tableau de bord alertent si la dernière sauvegarde a plus de 36 heures.

## 10. Mettre à jour Kikan

La page **À propos** et le **Tableau de bord** (rôle informatique) vérifient automatiquement (actif par défaut, `KIKAN_UPDATE_CHECK=true`) si une nouvelle version finale est publiée sur GitHub. Sur un serveur sans accès à Internet, désactivez cette vérification avec `KIKAN_UPDATE_CHECK=false` dans `.env`. Derrière un proxy ou avec une autorité interne : `KIKAN_UPDATE_PROXY` (proxy HTTP(S), sinon `KIKAN_SSO_PROXY` s'il est défini) et `KIKAN_UPDATE_CA_BUNDLE` (fichier PEM, sinon `KIKAN_SSO_CA_BUNDLE`) ; les redirections ne sont pas suivies et la réponse est limitée à 256 Kio (`backend/app/routers/apropos.py`, lignes 133-158). `KIKAN_UPDATE_CHECK` n'est désactivé que par `0`, `false`, `no` ou `off` (ligne 169). `KIKAN_UPDATE_CHECK_URL` est **interne** (banc d'essai) : ne pas la modifier en exploitation.

Sur un serveur Linux (Debian, Ubuntu, RHEL), vous pouvez utiliser le **script de mise à jour guidée** (qui vérifie `.env`, déclenche et contrôle une sauvegarde préalable, met à jour les conteneurs et vérifie `/health`) :

```bash
./scripts/update.sh 0.8.0                 # images publiées (méthode A)
./scripts/update.sh --sources             # depuis un clone Git (méthode B)
```

Ou procéder manuellement :

1. **Sauvegardez** (étape 9), et lisez le [CHANGELOG](../CHANGELOG.md) : les changements qui demandent une action y sont signalés. Le passage de PostgreSQL 16 à 19 (de la 0.13.x à la **0.14.0** ou plus) ne se fait **pas** par une mise à jour ordinaire : `scripts/update.sh` s'arrête avant toute sauvegarde ou téléchargement, et la méthode A ne remplace pas les fichiers compose ; voir [MIGRATION-POSTGRESQL-19.md](MIGRATION-POSTGRESQL-19.md), qui donne aussi le retour arrière.
   **Journal d'audit, avant de basculer** (instance en 0.10.0 ou plus, quelle que soit la méthode, script guidé compris) :
   - connectez-vous une fois à Kikan sous l'ancienne version (cette connexion est inscrite au journal) ;
   - lancez `docker compose exec api python -m app.audit_chaine` et lisez le champ `statut` : il doit valoir `"ok"`. Ne vous fiez pas au seul code de sortie : les versions antérieures renvoient aussi `0` pour `"non_chaine"` (aucune entrée chaînée : la connexion n'a pas été inscrite, ne basculez pas). Pour `"rupture"`, ne basculez pas non plus : analysez-la d'abord ;
   - arrêtez toutes les anciennes instances de l'API (`docker compose stop api`, sur chaque serveur s'il y en a plusieurs), puis basculez sans attendre : une ancienne version ne doit plus écrire dans la base une fois la nouvelle démarrée.

   Sans cela, une base qui n'a reçu aucune écriture d'audit depuis la migration `0040` est signalée `origine_absente` par la nouvelle version, sans réparation possible (voir [SECURITY.md](../SECURITY.md)).
2. **Méthode A** :

   ```bash
   export KIKAN_VERSION=X.Y.Z          # la nouvelle version (ou la ligne KIKAN_VERSION=X.Y.Z dans .env, conservée d'une session à l'autre)
   docker compose -f docker-compose.yml -f docker-compose.ghcr.yml pull
   docker compose -f docker-compose.yml -f docker-compose.ghcr.yml up -d --no-build
   ```

   **Méthode B** :

   ```bash
   git pull
   docker compose up -d --build
   ```

3. Les **migrations de la base s'appliquent seules** au démarrage de l'API. Vérifiez : `curl -sk https://localhost:3443/api/health` (version) et `docker compose exec api alembic current`.
4. Les utilisateurs peuvent devoir **se reconnecter une fois** (la session est un cookie sécurisé, renouvelé à chaque version qui change son format).
5. En cas de problème, revenez à la version précédente avec la sauvegarde faite à l'étape 1 (voir [SAUVEGARDE.md](SAUVEGARDE.md)). Si la nouvelle version a ajouté des migrations, la version précédente ne démarre pas sur la base migrée : redescendez d'abord la migration **avec la nouvelle version** (API et web arrêtés, `alembic downgrade <dernière migration de l'ancienne version>`), puis restaurez **avec l'ancienne** (`scripts/restore.sh`). Les données saisies depuis la mise à jour sont perdues. Cet enchaînement a été essayé de la 0.21.0 vers la 0.20.0 : les commandes exactes sont dans le [CHANGELOG](../CHANGELOG.md), section 0.21.0, « Revenir en 0.20.0 » (pour la 0.22.0, voir section 0.22.0, « Revenir en 0.21.0 » ; pour la 0.23.0, voir section 0.23.0, « Revenir en 0.22.0 »).
   **Export SIEM et mise à jour** : au premier démarrage, l'export contrôle tout le journal avant de repartir. Lancez `docker compose exec api python -m app.audit_chaine` avant la mise à jour : si le résultat est `rupture`, l'export restera arrêté jusqu'à une reprise du journal. Après un retour arrière puis une nouvelle mise à jour, l'export repart de sa dernière position signée : le SIEM peut recevoir des doublons, à écarter par `seq` et `hash`, et une annonce `purge` pour des entrées que l'ancienne version avait déjà envoyées puis purgées. Si l'export est activé pour la première fois sur un journal rompu, il attend aussi la reprise et l'annonce avec des rangs `inconnu`.

   **Retour arrière après une reprise du journal d'audit** (voir « Reprise de la purge du journal d'audit ») : une version antérieure ne connaît pas la reprise. Si elle purge le journal, puis que vous revenez à une version récente, le contrôle signale une rupture `passe_altere` et suspend la purge, alors que personne n'a modifié le journal. Avant un retour arrière, désactivez la purge planifiée (page *RGPD*) et ne purgez pas le journal sous l'ancienne version. Si c'est déjà fait, déclarez une nouvelle reprise en indiquant ce retour arrière comme motif.

## 11. Dépannage

| Symptôme | Cause probable | Que faire |
|---|---|---|
| **502 Bad Gateway** | le serveur web a gardé l'ancienne adresse de l'API après sa recréation | `docker compose restart web` (corrigé depuis la version qui résout l'adresse à chaque requête) |
| L'API ne démarre pas, « clé de session » | `KIKAN_ENV=production` sans `KIKAN_SECRET_KEY` solide | renseigner une clé de 32 caractères minimum |
| L'API redémarre en boucle, « secret de scellement absent » ou autre motif de scellement (le journal contient une trace Python `ErreurDemarrageScellement`, sans secret) | secret de scellement Docker non migré, absent, illisible ou invalide, ou certificat d'une autre clé | suivre « Clé de scellement chiffrée (secrets Docker) » et sa **Migration** ci-dessus avant de mettre à jour ; voir `docker compose logs api` ; la clé en clair est conservée |
| Après restauration d'une archive antérieure à la migration, l'API refuse de démarrer | la sauvegarde ne réinstalle plus la clé en clair et l'API exige les secrets de scellement chiffrés | extraire `kikan-key.pem` de l'archive à la main (`age` puis `tar`), lancer `chiffrer` avec la phrase de passe (section **Migration**), remettre les fichiers dans `./secrets`, puis démarrer l'API (voir `docs/SAUVEGARDE.md`) |
| **503** « Service momentanement surcharge », ou intégrations qui reçoivent `503` avec `Retry-After` | toutes les connexions à la base sont occupées depuis `KIKAN_DB_POOL_TIMEOUT` secondes (rafale d'appels d'API, imports ou PDF longs simultanés) ; le journal du conteneur API indique « Pool de connexions a la base epuise » | attendre et réessayer ; si cela se répète, augmenter `KIKAN_DB_POOL_SIZE` (par exemple 10) dans `.env` en gardant `POOL_SIZE + MAX_OVERFLOW + ANNEXE_POOL_SIZE` sous `max_connections` de PostgreSQL (100), puis `docker compose up -d api` (variables commentées dans `.env.example`) |
| `POSTGRES_PASSWORD est requis` | `.env` absent ou incomplet | créer `.env` (étape 3) |
| « Mot de passe oublié ? » n'apparaît pas | e-mails non configurés, ou `KIKAN_PUBLIC_URL` vide | Paramétrage > E-mails, et `.env` |
| « Mot de passe oublié ? » n'envoie rien à un compte informatique, RH ou lecture | ce parcours est réservé au portail salarié | un autre compte informatique réinitialise le mot de passe (page Comptes) |
| Plus aucun administrateur ne peut se connecter | mot de passe perdu | `docker compose exec api python -m app.reset_admin <identifiant> [--activer]` (mot de passe provisoire affiché une fois) |
| Avertissement du navigateur | certificat auto-signé | normal en local ; installer le certificat de l'organisation (étape 6) |
| Signature d'« identité inconnue » dans le lecteur PDF | certificat de scellement auto-signé, ou chaîne absente ou ignorée | remplacer le certificat de scellement et déposer sa chaîne (étape 8) ; état dans Paramétrage et dans les journaux de l'API |
| `429` avec `Retry-After` sur la création de tickets par e-mail, ou alertes e-mail manquantes pendant une rafale | anti-inondation : plafond de tickets par expéditeur (canal e-mail), plafond de créations par source de jeton (60 par heure sur le canal e-mail), accusés et quotas d'alertes par catégorie | attendre le délai, ou régler `KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE`, `KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE` (`0` = sans plafond) et les quotas (`.env.example`, [TICKETS.md](TICKETS.md) section *Anti-inondation*) ; journal : `ticket_plafond_email`, `ticket_creation_plafond_refusee`, `notifications_plafond` |
| Un utilisateur est déconnecté trop vite | durée de session | Paramétrage (authentification) ou `KIKAN_TOKEN_TTL_MIN` (minutes) |
| Trop de tentatives de connexion | limite anti-force-brute (5 échecs par compte, 15 minutes) | attendre, ou voir les journaux (`login_bloque` ; en cas d'attaque, `connexion_echecs_total` donne le nombre d'échecs non détaillés) |
| Le PDF n'apparaît pas sur le partage | partage indisponible : le dépôt est repris plus tard | vue **Stockage** : test de connexion puis « Reprendre » |

Commandes de diagnostic :

```bash
docker compose ps                    # état des conteneurs
docker compose logs --tail 100 api   # journaux de l'API
docker compose logs --tail 50 web    # journaux du serveur web
docker compose exec api alembic current         # version du schéma de la base
docker compose exec api python -m app.audit_chaine   # vérification de l'intégrité du journal chaîné (code 0 = intègre, 2 = rupture, 3 = rupture passée reconnue par une reprise)
```

Le **journal d'audit** de l'application (page *Journal d'audit*) enregistre les connexions, les écritures et les refus d'accès, sans mot de passe ni donnée personnelle superflue. Chaque nouvelle entrée est chaînée par HMAC-SHA-256 (clé dérivée de `KIKAN_SECRET_KEY`, ou clé dédiée `KIKAN_AUDIT_HMAC_KEY` dans `.env` ; attention à ne pas la modifier sans archiver le journal antérieur). L'état d'intégrité est visible en haut de la page *Journal d'audit* (`GET /audit/integrite`) et par la commande CLI ci-dessus. Pour transmettre en temps réel les métadonnées minimisées (sans `detail` ni secret) vers un SIEM syslog RFC 5424, renseigner `KIKAN_SIEM_ACTIF=true`, `KIKAN_SIEM_HOTE`, `KIKAN_SIEM_PROTOCOLE` (`tls` recommandé, `tcp` ou `udp`), `KIKAN_SIEM_PORT` et `KIKAN_SIEM_CA_BUNDLE` (si autorité interne) dans `.env` (voir `.env.example`). Le TLS simple reste disponible ; pour le TLS mutuel (Ganken), déposer le certificat client et sa clé privée sans phrase de passe dans `./secrets/kikan-siem-client.pem` et `./secrets/kikan-siem-client.key` (jamais dans Git), les monter en secrets Docker en lecture seule sous `/run/secrets/kikan-siem-client.pem` et `/run/secrets/kikan-siem-client.key` (par exemple via une surcharge Compose dédiée ; `docker-compose.yml` ne les monte pas par défaut afin de ne pas exiger ces fichiers quand l'export est désactivé) et renseigner `KIKAN_SIEM_CERT_CLIENT`, `KIKAN_SIEM_CLE_CLIENT` et `KIKAN_SIEM_MTLS_OBLIGATOIRE=true` ; un chemin seul, un fichier absent ou une clé non appariée désactive l'export, et le drapeau mTLS avec `udp` ou `tcp` est refusé au démarrage. La vérification du certificat serveur et de son nom n'est jamais désactivable ; `KIKAN_SIEM_NOM_SERVEUR` permet de vérifier un nom du SAN différent de `KIKAN_SIEM_HOTE` (adresse de connexion). Réglages facultatifs de l'envoi (`backend/app/siem.py`, `charger_config`) : `KIKAN_SIEM_FENETRE_ALERTE_MS` (fenêtre de lecture bornée de l'alerte TLS, avant la première trame et après la dernière de chaque connexion, 50 ms par défaut, 10 à 1000), `KIKAN_SIEM_TIMEOUT_SEC` (délai réseau maximal, 3 s par défaut, 1 à 15), `KIKAN_SIEM_QUEUE_MAX` (nom historique : plafond de débit en trames par seconde, 1000 par défaut, 10 à 10000, fenêtre de 0,1 s ; reprise après échec avec attente de 30 s puis 60 s plafonnée), `KIKAN_SIEM_ALERTE_RETARD_SEC` (seuil d'alerte de retard de l'export SIEM en secondes, 900 par défaut, 0 à 86400 : le rapport d'intégrité expose le dernier envoi réussi, le curseur, le retard, la catégorie d'erreur non sensible et l'alerte de retard), `KIKAN_SIEM_SIGNAL_VIE_SEC` (sans événement à envoyer, intervalle en secondes du signal de vie `signal-vie` émis vers le SIEM, sans donnée personnelle, 300 par défaut, 0 le désactive, 86400 au plus), `KIKAN_SIEM_TLS_PAR_LOT` (`false` par défaut pour conserver le mode TLS historique à une connexion par trame ; `true` active l'envoi d'un lot par connexion TLS avec fermeture en ordre `close_notify` pour les collecteurs validés, garantissant les coupures détectées sans prouver la réception complète), `KIKAN_SIEM_APP_NAME` (champ APP-NAME du message syslog, `kikan` par défaut, 48 caractères ASCII imprimables au plus) et `KIKAN_SIEM_HOSTNAME` (champ HOSTNAME, nom de la machine par défaut, 255 caractères au plus) ; un caractère hors ASCII imprimable est remplacé par `_`, une valeur entière hors bornes est ramenée à la borne. Les adresses sortantes suivent la règle `KIKAN_CONNECTEURS_RESEAU_PRIVE` avec épinglage DNS.

### Reprise de la purge du journal d'audit

Une rupture du journal suspend sa purge : les entrées échues ne sont plus effacées. Quand la rupture a été analysée, l'informatique peut relancer la purge depuis le serveur. Il n'existe ni écran ni route d'API pour cela.

1. **Analysez la rupture** (`docker compose exec api python -m app.audit_chaine`). Si la clé HMAC a changé par erreur, remettez l'ancienne et relancez le contrôle : s'il redevient `ok`, aucune reprise n'est nécessaire. Des entrées écrites entre-temps avec la mauvaise clé restent une rupture.
2. **Faites une sauvegarde** ([SAUVEGARDE.md](SAUVEGARDE.md)) et gardez-la : elle seule conserve le détail des entrées rompues, que les prochaines purges effaceront une fois échues.
3. Lancez la commande, avec l'identifiant de votre compte `informatique` et un motif de 10 à 200 caractères, **sans donnée personnelle** (il est conservé 5 ans par défaut) :

   ```bash
   docker compose exec api python -m app.audit_reprise --compte <identifiant> --motif "<raison de la reprise>"
   ```

   Elle affiche l'état constaté et le nombre d'entrées échues qui seront effacées, puis attend que vous tapiez `REPRENDRE`. Sans cette confirmation, rien n'est écrit. `--oui` confirme d'avance pour une exécution non interactive ; `--cle-changee` est exigé si l'ancienne clé HMAC est définitivement perdue.

Le compte est **déclaré, pas vérifié** : c'est l'accès au serveur qui vaut autorisation. La commande refuse un journal sain, un compte absent, inactif ou d'un autre rôle, une reprise pendant une purge et un journal dont une ligne porte une date illisible ou un rang anormal (analyse manuelle : cherchez une date avant 1900 ou après 9999 dans les colonnes `ts` de `audit_log` et `audit_ancres`). Notez la reprise hors de Kikan (ticket, registre). Ensuite, la purge repart, mais le contrôle continue d'annoncer la rupture (`rupture_reconnue`, code 3) : adaptez votre supervision si elle attend le code 0. Toute nouvelle altération redonne le code 2 et suspend de nouveau la purge. Limites : [SECURITY.md](../SECURITY.md).

**Avec un export SIEM actif**, l'export s'arrête dès que la suite du journal ne prolonge plus ce qui a été envoyé (`categorie_erreur` : `chaine_rompue`, motif `export_discordant` si seule la dernière entrée envoyée a disparu). Après la reprise, il annonce au SIEM, une seule fois en fonctionnement normal, les rangs non envoyés, puis envoie les entrées à partir de la reprise :

```
<84>1 <horodatage UTC> <hôte> kikan <pid> trou-export [kikan@32473 cause="reprise" du="121" au="180" lignes_non_envoyees="60" rang_suivant="181"] rangs du journal d'audit non envoyes
```

`cause` vaut `reprise`, `purge` (purge faite export éteint), `trou` (rang manquant depuis plus de 60 s ; l'export continue) ou `curseur_absent` ; une valeur non prouvée vaut `inconnu`. Créez une alerte sur le MSGID `trou-export` dans le SIEM. Le contrôle complet d'un journal rompu n'est refait que toutes les 15 minutes ou dès qu'une reprise est déclarée. Tant que l'annonce d'une reprise n'est pas partie (SIEM injoignable), la purge du journal est refusée (`409`). Pendant un arrêt, le signal de vie `signal-vie` ne part plus.

### Connecteur API EDR en lecture seule (facultatif)

Désactivé par défaut (`edr_actif = 0`, aucun appel sortant). Pour utiliser le mode API de la source EDR, renseignez ces variables dans `.env` (valeurs vides par défaut ; aucun secret n'est stocké en base) puis relancez `docker compose up -d` :

- `KIKAN_EDR_CLIENT_ID`, `KIKAN_EDR_CLIENT_SECRET`, `KIKAN_EDR_ACCOUNT_ID` : identifiants du compte API en lecture seule.
- `KIKAN_EDR_HOTE_AUTORISE` : hôte exact autorisé (port compris si différent de 443, par exemple `api.exemple.test` ou `api.exemple.test:443`). Obligatoire pour enregistrer l'adresse API à l'écran et recontrôlé avant chaque envoi de secret ou de jeton ; absent ou différent, aucun appel réseau n'est émis.
- `KIKAN_EDR_RESEAU_PRIVE` : vide par défaut (adresses privées et de bouclage refusées par `netguard`) ; renseigner `autoriser` uniquement si le serveur API EDR est hébergé sur un réseau interne.

Une fois ces variables en place, l'écran *Paramétrage > Intégrations > Source EDR* affiche leur état (Oui/Non, sans jamais saisir ni exposer de secret), permet de basculer en mode API, de tester la connexion en lecture seule et de lancer une synchronisation manuelle.

**Droits minimaux du compte API (lecture seule)** : donnez au compte API uniquement les droits de lecture couvrant les 4 domaines interrogés par la liste blanche du connecteur : authentification par jeton, inventaire des machines, vulnérabilités (CVE) et logiciels installés. Les droits sur les vulnérabilités (CVE) ne sont pas nécessaires si `lire_cves` est décoché, et ceux sur les logiciels installés ne sont pas nécessaires si `lire_logiciels` est décoché. Aucune permission d'écriture, de remédiation ou d'administration n'est requise. Si la solution ne permet pas de restreindre les droits du compte qui crée l'accès, le secret peut ouvrir toutes les consultations, y compris des secrets d'administration, voire certaines actions : protégez-le comme un mot de passe d'administrateur et révoquez-le dès qu'il ne sert plus.

**Désactiver après activation** :
1. Dans *Paramétrage > Intégrations > Source EDR*, décochez **Activer la source EDR** puis enregistrez : les appels réseau et la synchronisation planifiée s'arrêtent.
2. Retirez `KIKAN_EDR_CLIENT_ID`, `KIKAN_EDR_CLIENT_SECRET`, `KIKAN_EDR_ACCOUNT_ID` et `KIKAN_EDR_HOTE_AUTORISE` (ainsi que `KIKAN_EDR_RESEAU_PRIVE` s'il était défini) de `.env`, puis relancez `docker compose up -d`.
3. Révoquez le compte API côté solution EDR.
4. **Données déjà lues** : la désactivation ne les efface pas tout de suite. Les machines d'une source qui n'est plus lue (source EDR désactivée, ou source du mode non retenu) sont effacées automatiquement, avec leurs CVE et logiciels, une fois passé le délai réglé sur l'écran (**Conservation des données d'une source coupée**, 30 jours par défaut, de 7 à 365), compté depuis la plus récente des deux dates : dernière lecture réussie, coupure (désactivation ou changement de mode). Couper n'efface donc rien avant ce délai ; chaque nouvelle coupure le relance pour toutes les sources coupées. Pour une source coupée avant la mise à jour, seule la dernière lecture compte : si elle est déjà plus ancienne que le délai, l'effacement a lieu au passage suivant (quelques minutes). Une source active dont les lectures échouent n'est pas concernée : son état en erreur est affiché à l'écran. En mode CSV actif, une ancienne source CSV n'est pas effacée : elle reste stockée jusqu'à sa suppression à la main. Pour effacer immédiatement les données locales, cliquez sur **Supprimer…** puis **Supprimer définitivement** sur la source concernée.

## 12. Aller plus loin

- [SECURITY.md](../SECURITY.md) : modèle de sécurité, liste de contrôle de mise en production, risques acceptés.
- [SSO.md](SSO.md) : connexion Microsoft 365 (Entra ID), facultative.
- [GLPI.md](GLPI.md) et [API.md](API.md) : intégration avec GLPI et API d'import par jetons.
- [RGPD.md](RGPD.md) : durée de conservation, purge et traçabilité.
- [REVUE-ACCES.md](REVUE-ACCES.md) : revue périodique des droits d'accès.
- [PUBLIER.md](PUBLIER.md) : publier une version (pour les mainteneurs du projet).
