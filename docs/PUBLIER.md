# Publier une version et utiliser l'intégration continue

## Ce que fait l'intégration continue

À chaque envoi sur `main` et à chaque demande de fusion, GitHub Actions (`.github/workflows/ci.yml`, `codeql.yml` et `dependency-review.yml`) rejoue **les mêmes contrôles qu'en local** :

| Travail | Contenu |
|---|---|
| Hygiène du dépôt | pas de tiret long, tests en ASCII (`tests/`, `backend/tests/`), en-têtes de licence, aucun secret ni fichier sensible versionné, code Python compilable, YAML et JSON valides (`tests/hygiene_check.py`) |
| Audit des dépendances | `pip-audit` (Python : `backend/requirements.txt`, puis `backend/requirements-dev.txt`, dépendances de test) et `npm audit` (front, niveau élevé) |
| Tests unitaires du backend | `pytest` sur `backend/tests/` (fonctions pures, sans base ni réseau : nommage des PDF, bornes de longueur, garde des serveurs sortants), avec `backend/requirements.txt` et `backend/requirements-dev.txt` (versions figées, jamais dans l'image de production) |
| Compilation du front | `npm ci` puis `npm run build`, puis les tests de la logique des listes (`node --test src/*.test.js`, tri et pagination) |
| Suites de tests | la pile complète (base, convertisseur, API) puis **toutes les suites** : tests unitaires du backend (pytest, dans un conteneur jetable tiré de l'image de l'API), sécurité, fonctionnel, signatures, chartes, import, comptes, cloisonnement, e-mails, API, couverture de l'API `/v1` (toute route déclarée dans `docs/api/couverture-v1.yml`), contrat OpenAPI `/v1` à jour (`docs/api/openapi-v1.json`, `tests/openapi_v1_check.py`), référentiels `/v1` (droit, périmètre, version, ETag et 304 : `tests/referentiels_check.py`), mode strict des jetons (valeur hors référentiel refusée : `tests/mode_strict_check.py`) et documentation de l'API masquée en mode production, GLPI (faux GLPI), SharePoint et DocuWare (faux services), SSO (faux fournisseur) (`tests/run_all.sh`) |
| Contrat API v1 | compare `docs/api/openapi-v1.json` à celui de la branche cible (ou du commit précédent sur `main`) avec **oasdiff** : une rupture (champ retiré, type changé, route retirée) sans montée de la version **majeure** du contrat (`API_V1_VERSION`) échoue, tout autre changement de l'API sans montée de la version **mineure** échoue, une version qui recule échoue (hors liste blanche étroite et documentée `CHANGEMENTS_SANS_EFFET_CLIENT` pour les changements de description OpenAPI sans effet client) ; la garde est d'abord testée sur des copies fabriquées du document (`scripts/contrat_api_v1.py`, image Docker `tufin/oasdiff` v1.39.0 figée par empreinte) |
| Sauvegarde et restauration | restauration dans une instance vierge, mauvaise clé, archive altérée, partage Samba (`tests/backup_check.py`) |
| Images Docker | construction des quatre images (api, web, convertisseur, sauvegarde) et analyse Trivy (information, ne bloque pas) |
| Sécurité des workflows | `actionlint` et `zizmor` sur `.github/` (injection, permissions, actions vulnérables) |
| CodeQL | analyse statique du Python et du JavaScript (aussi chaque lundi) : `.github/workflows/codeql.yml` |
| Revue des dépendances | une demande de fusion qui introduit une dépendance vulnérable de gravité haute est refusée : `.github/workflows/dependency-review.yml` |

Le fichier `.env` de la CI est fabriqué avec des secrets aléatoires jetables : aucun secret réel n'est nécessaire. Le nom du projet Docker Compose
est fixé à `kikan` (`COMPOSE_PROJECT_NAME`) pour les étapes de sauvegarde et d'images ; les suites de tests, elles, tournent dans leur propre projet
`kiktest` (voir ci-dessous).

**En local** : `bash tests/run_all.sh` (tout), `bash tests/run_all.sh --avec-sauvegarde` (plus la sauvegarde de bout en bout),
`bash tests/run_all.sh security_check crud_check` (certaines suites), `bash tests/run_all.sh pytest_backend` (tests unitaires du backend seuls ; sans Docker :
`cd backend && python -m pytest`, après `pip install -r requirements.txt -r requirements-dev.txt`), `python tests/hygiene_check.py` (hygiène seule). Uniquement sur une
**pile de test séparée** que le script crée lui-même (projet Docker `kiktest` : conteneurs `kiktest-*`, volumes, réseau et port 8081 propres,
secrets repris de `.env` sans le reste) : les tests créent puis effacent des données `ZZ...` et des réglages (e-mails, GLPI...), et ne touchent jamais à
votre instance ni à votre `.env`. Pour la supprimer : `docker compose -p kiktest down -v`. `KIKAN_TEST_PREFIX` et `KIKAN_TEST_API_PORT` changent le nom et
le port. Les suites lancées à la main (`docker exec -i ... kikan-api`, voir SECURITY.md) visent la pile qui porte ce nom : remplacer par `kiktest-api`
pour la pile de test. `run_all.sh` **recrée l'API au début de chaque passage** : les limiteurs de débit et de connexion gardent leurs compteurs en mémoire, donc une suite relancée à la main dans la même minute peut échouer à tort (par exemple `security_check`) ; redémarrer le conteneur de l'API entre deux exécutions.

**Garde-fous de `run_all.sh`** (avant tout appel à Docker, code de sortie 2, message en français, aucun mot de passe affiché) :
- **sans `.env` dans le dossier du dépôt et sans `KIKAN_TEST_PREFIX`**, le script s'arrête : il viserait sinon la pile partagée `kiktest` avec les
  secrets de l'environnement de la session, qui peuvent différer de ceux de son volume. Lancer le script depuis le dossier qui contient le `.env`, ou
  définir un préfixe propre (`KIKAN_TEST_PREFIX=kt-essai KIKAN_TEST_API_PORT=8091 bash tests/run_all.sh`) : la pile séparée prend alors ses secrets
  (`POSTGRES_PASSWORD`, `KIKAN_ADMIN_PASSWORD`, `KIKAN_SECRET_KEY`) dans l'environnement ;
- **avec un `.env`, lui seul fait foi** : les variables de secrets de la session sont ignorées (Docker Compose les ferait passer avant `--env-file`) ;
- **si la base de la pile visée (`<préfixe>-db`) existe avec un autre mot de passe**, le script s'arrête : Postgres ne relit pas `POSTGRES_PASSWORD`
  quand le volume existe déjà, et l'API redémarrerait en boucle. Relancer depuis le dossier dont le `.env` a créé la pile, ou changer de préfixe.

Ces garde-fous sont vérifiés par `tests/hygiene_check.py` sur une copie du script, avec un faux `docker` et des secrets fictifs.

## Réglages GitHub

**En place** (à contrôler de temps en temps, dans *Settings* du dépôt) :

- **Règle « Protection de main »** (*Rules, Rulesets*) : passage par une demande de fusion, **9 contrôles obligatoires** (hygiène, audit des dépendances, compilation du
  front, suites de tests, sauvegarde et restauration, sécurité des workflows, analyses CodeQL Python et JavaScript, revue des dépendances), branche à jour avant fusion,
  envois forcés et suppression de `main` interdits. Le nombre d'approbations exigé est **0** tant que le projet n'a qu'un mainteneur : à repasser à 1 dès qu'une deuxième
  personne relit.
- **Code security** : alertes Dependabot, mises à jour de sécurité Dependabot, *Secret scanning* avec *Push protection* (bloque l'envoi d'un secret) et
  *Private vulnerability reporting* (le signalement privé annoncé par `SECURITY.md`).
- **Image d'aperçu du dépôt** (*Settings, General, Social preview*) : téléverser `docs/logo/kikan-social.png` (1280 x 640 px). GitHub ne permet pas de la poser par programme ; elle s'affiche dans les partages du lien du dépôt (messageries, réseaux sociaux). Pensez aussi à renseigner la description et les sujets (*topics*) du dépôt.
- **Actions** : jeton des workflows en **lecture seule** par défaut (chaque workflow demande ce dont il a besoin) ; les workflows d'un contributeur extérieur à sa première
  contribution attendent l'**approbation d'un mainteneur** (bouton « Approuver et exécuter les workflows » en bas de la demande de fusion).
- Toutes les actions des workflows sont **figées sur une empreinte de commit**, et le dépôt **l'exige** (*Actions, General, Require actions to be pinned to a full-length commit SHA*) :
  un workflow qui utiliserait une action non figée est refusé. `tests/hygiene_check.py` le contrôle aussi en amont.
- **Règle « Protection des étiquettes de version »** (cible : étiquettes `v*`) : seuls les administrateurs du dépôt peuvent créer une étiquette de version ; une étiquette
  existante ne peut être ni déplacée, ni modifiée, ni supprimée. Une version publiée ne peut donc pas être remplacée en silence.

## Dependabot

`.github/dependabot.yml` ouvre chaque lundi des demandes de fusion groupées pour les dépendances Python, npm, les images Docker, le
fichier compose et les actions GitHub. **La CI les teste avant fusion** : une mise à jour qui casse un test est visible tout de suite.
Ne fusionnez que ce qui est au vert ; lisez les notes de version des mises à jour majeures.

## Publier une version

1. Mettre à jour `CHANGELOG.md` : renommer la section **[Non publié]** en `[X.Y.Z] - date`, puis en rouvrir une vide au-dessus.
2. Vérifier que la CI est verte sur `main`.
3. Étiqueter et envoyer :
   ```bash
   git tag vX.Y.Z      # par exemple v0.8.0
   git push origin vX.Y.Z
   ```
4. Le workflow `.github/workflows/release.yml` construit et publie sur le **GitHub Container Registry** quatre images (`amd64` et `arm64`),
   `ghcr.io/gabrielfotopoto/kikan-api`, `kikan-web`, `kikan-converter` et `kikan-backup`, étiquetées `X.Y.Z`, `X.Y` et `latest` (`latest` seulement pour une version finale, pas pour une préversion `-rc`), puis crée la
   **version GitHub** (notes générées, `docker-compose.yml`, `docker-compose.ghcr.yml`, `.env.example` et le contrat de l'API `/v1` `openapi-v1.json` en pièces jointes).
5. Au premier envoi, ouvrir chaque paquet dans *Packages* et le rendre **public** si vous voulez que d'autres puissent le télécharger sans
   identifiants (les paquets créés par un workflow sont privés par défaut).

La version s'affiche dans `/health` et dans la page **À propos** (variable `KIKAN_VERSION` fixée à la construction ; `dev` en développement) ; la date de publication de cette page vient de `KIKAN_RELEASE_DATE`, renseignée par le workflow.

## Installer à partir des images publiées

Aucune compilation sur le serveur (pas à pas complet dans le [guide d'installation](INSTALLATION.md)) :

```bash
export KIKAN_VERSION=0.8.0            # ou latest
docker compose -f docker-compose.yml -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.yml -f docker-compose.ghcr.yml up -d --no-build
```

La configuration (volumes, réseaux, durcissement, variables) reste celle de `docker-compose.yml` ; seule l'origine des images change.
Mise à jour : changer `KIKAN_VERSION`, `pull`, `up -d --no-build` ; les migrations de base s'appliquent au démarrage. **Faites une
sauvegarde avant** ([SAUVEGARDE.md](SAUVEGARDE.md)).
