# Sauvegarde et restauration

Une sauvegarde que l'on n'a jamais restaurée n'est qu'une hypothèse. Cette procédure est **testée de bout en bout** (sauvegarde,
destruction, restauration dans une instance vierge, vérification des empreintes : `KIKAN_PREFIX=kiktest COMPOSE_PROJECT_NAME=kiktest python tests/backup_check.py`) ; refaites-la
vous-même sur votre serveur avant d'en dépendre, puis **chaque trimestre**.

## Ce qui est sauvegardé

Une seule archive chiffrée, datée (`kikan-AAAAMMJJ-HHMMSS.tar.gz.age`), contenant :

| Élément | Pourquoi |
|---|---|
| **Base PostgreSQL** (export `pg_dump`, à chaud) | salariés, matériel, remises, signatures, journal d'audit, comptes, réglages |
| **PDF scellés locaux** (volume `kikan_archive`) | les preuves, tant que le stockage est local ou en attente de dépôt |
| **Certificat et chaîne de scellement** (volume `kikan_certs`) | continuer à sceller avec le même certificat (la clé privée chiffrée est un secret Docker hors volume) |
| **Certificat HTTPS** (volume `kikan_webcerts`) | éviter de le régénérer |
| **Fichier `.env`** | les secrets : clé de session, mots de passe, jetons |
| **Manifeste** | empreinte SHA-256 de chaque fichier, vérifiée avant toute restauration |

**Hors sauvegarde** : les documents rangés sur un stockage externe (SMB, WebDAV, SharePoint, DocuWare), qui relèvent de la sauvegarde de
ces services (la vue *Sauvegarde* de la page *Stockage et sauvegarde* le rappelle) ; les services tiers (GLPI, serveur de messagerie) ;
et les fichiers de secret Docker de la clé de scellement (`secrets/kikan-sign-key.pem` chiffré et `secrets/kikan-sign-key-passphrase`),
à sauvegarder séparément en lieu sûr (coffre ou gestionnaire de secrets). Les archives antérieures à la migration de la clé contiennent
encore l'ancienne clé en clair, protégée par le chiffrement `age` de l'archive : les laisser sortir par rotation selon la durée de conservation.

**Clé en clair oubliée après migration** : l'ancien fichier `/certs/kikan-key.pem` (clé de scellement non chiffrée d'avant la migration)
**n'est plus jamais archivé**, pas plus que toute copie sous un autre nom (`kikan-key.pem.bak`, lien physique, sous-dossier) : la sauvegarde
exclut de l'archive et du manifeste **tout fichier du dossier des certificats qui contient une clé privée non chiffrée** (détectée par son
en-tête PEM, par exemple `BEGIN PRIVATE KEY` ou `BEGIN RSA PRIVATE KEY` ; une clé `BEGIN ENCRYPTED PRIVATE KEY` est conservée). Le
certificat et la chaîne sont conservés. La sauvegarde ne supprime rien (le volume est monté en lecture seule). Tant qu'un tel fichier reste
sur le serveur, la sauvegarde se termine par un **avertissement sans secret qui nomme le fichier** (jamais son contenu) : dans le journal de
la commande, dans l'état de la sauvegarde (`kikan_backupstatus`), dans la vue *Sauvegarde* de la page *Stockage et sauvegarde* et sous forme
d'alerte sur le tableau de bord (l'écran Paramétrage > État du scellement ne signale que `kikan-key.pem`). Un dossier ou un lien portant ce
nom ne déclenche rien.

**Limites de la détection** (à connaître) : elle lit les 64 premiers Kio de chaque fichier régulier du dossier des certificats et repère
une clé privée **PEM** en clair (chaque bloc PEM de ces 64 Kio est jugé séparément, un bloc chiffré ne masque donc pas un bloc en clair qui
le suit). Elle **ne repère pas** : une clé au format **DER** (binaire, sans en-tête PEM) sous un autre nom que `kikan-key.pem` ; un bloc
en clair dont l'en-tête est au-delà des 64 premiers Kio du fichier ; une clé dans un fichier illisible. Un fichier illisible n'est de plus
**pas protégé contre le vidage** lors d'une restauration : la restauration ne refuse que si elle a pu **lire** une clé en clair. Seul le nom
`kikan-key.pem` est exclu quel que soit son contenu. En cas de doute sur le contenu du dossier, listez-le (`docker run --rm -v kikan_certs:/c:ro
alpine ls -la /c`) et supprimez ou chiffrez toute clé que vous reconnaissez. Lancez l'étape explicite `supprimer-clair` (procédure dans `docs/INSTALLATION.md`) ou supprimez la copie : l'avertissement
disparaît à la sauvegarde suivante.

**Anciennes archives qui contiennent déjà la clé en clair** (faites avant cette correction) : Kikan ne les purge pas automatiquement.
Elles sortent par la rotation (`KIKAN_BACKUP_KEEP_DAYS` et `KIKAN_BACKUP_KEEP_MONTHS`, la première sauvegarde de chaque mois étant gardée
jusqu'à 12 mois par défaut) ; pour les retirer plus tôt, à la main et après avoir vérifié qu'une sauvegarde récente existe :

1. lister le contenu d'une archive sans la restaurer : `age -d -i identity.txt kikan-AAAAMMJJ-HHMMSS.tar.gz.age | tar tzf - | grep kikan-key.pem` ;
2. si la ligne apparaît, supprimer l'archive **et** son fichier `.sha256` sur le dossier ou le partage de sauvegarde ;
3. faire de même pour les copies hors site, et considérer la clé comme exposée si une archive a quitté l'organisation : renouveler le
   certificat de scellement (rotation de clé, `docs/INSTALLATION.md`).

À la **restauration** d'une telle archive, aucune clé en clair (`kikan-key.pem` ou autre nom) n'est réinstallée dans `/certs` : un avertissement la nomme.
À l'inverse, la restauration **vide** le dossier `/certs` de destination ; si celui-ci contient une clé privée en clair (installation non
migrée, où la clé n'est plus dans aucune archive), la restauration est **refusée avant toute modification** avec un message clair : chiffrez
la clé (`python -m app.cle_scellement chiffrer`) ou déplacez-la hors du dossier, puis relancez. Si `/certs` contient un certificat de
scellement courant (`kikan-cert.pem`) différent de celui de l'archive (par exemple renouvelé après la date de l'archive), la restauration
`--force` met de côté le certificat courant (et `kikan-chain.pem` s'il diffère) dans `/certs` sous un nom horodaté
`*.avant-restauration-AAAAMMJJ-HHMMSS` avant toute modification et affiche un avertissement explicite dès cette mise de côté ; au plus
3 copies horodatées sont conservées par fichier (les plus anciennes sont supprimées). Si la mise de côté est impossible (droit refusé,
source non régulière ou lien symbolique), la restauration s'arrête avant toute modification. Le
scellement reprend avec la clé chiffrée fournie en secret Docker ; si vous n'avez plus ce secret et que l'archive est la seule copie de la
clé, extrayez-la à la main avec `age` et `tar`, chiffrez-la avec `python -m app.cle_scellement chiffrer`, puis détruisez la copie en clair.

## Principe de sécurité : le chiffrement par clé publique

L'archive est chiffrée avec une **clé publique** (outil `age`). Le serveur ne contient donc que de quoi **chiffrer** : quelqu'un qui
vole le serveur ou le partage de sauvegarde ne peut **rien déchiffrer**. La **clé privée** sert uniquement à restaurer ; elle doit
vivre **hors du serveur** (coffre de mots de passe, clé USB dans un coffre).

> **Sans la clé privée, aucune sauvegarde ne peut être restaurée.** Faites-en deux copies, dans deux endroits différents, dès la
> génération. Kikan ne peut pas la régénérer.

## Mise en place (une fois)

1. **Générer la paire de clés** :
   ```bash
   docker compose --profile backup run --rm -v ./cles:/keys backup keygen --out /keys
   ```
   Le dossier `cles` contient `identity.txt` (**clé privée** : à mettre en lieu sûr puis à **supprimer du serveur**) et `recipient.txt`
   (clé publique).
2. **Renseigner `.env`** :
   ```
   KIKAN_BACKUP_RECIPIENT=age1...                      # contenu de recipient.txt
   KIKAN_BACKUP_SMB_SERVER=fichiers.societe.local      # le partage réseau
   KIKAN_BACKUP_SMB_SHARE=sauvegardes
   KIKAN_BACKUP_SMB_PATH=kikan
   KIKAN_BACKUP_SMB_USER=svc-sauvegarde
   KIKAN_BACKUP_SMB_PASSWORD=...
   KIKAN_BACKUP_SMB_DOMAIN=SOCIETE
   ```
   Le compte du partage a besoin de **lire, écrire, lister et supprimer** dans ce seul dossier (la suppression sert à la rétention).
   Sans partage SMB, `KIKAN_BACKUP_DIR` désigne un dossier (disque externe, lecteur monté) ; le conteneur de sauvegarde y écrit en root, quel
   qu'en soit le propriétaire.
3. **Première sauvegarde** :
   ```bash
   docker compose --profile backup run --rm backup backup
   ```
4. **Vérifier** : la vue **Sauvegarde** de la page *Stockage et sauvegarde* (informatique) affiche la date, la taille et la destination ; le tableau de bord alerte
   si la dernière sauvegarde a plus de 36 h (`KIKAN_BACKUP_ALERT_HOURS`) ou si la dernière tentative a échoué.

## Planification (toutes les nuits)

**Windows** (Docker Desktop doit être démarré ; la tâche s'exécute sous un compte autorisé à utiliser Docker) :

```powershell
schtasks /Create /TN "Kikan sauvegarde" /SC DAILY /ST 02:00 /RL HIGHEST `
  /TR "powershell -NoProfile -Command \"Set-Location 'C:\kikan'; docker compose --profile backup run --rm backup backup >> sauvegarde.log 2>&1\""
```

**Linux** (`crontab -e`) :

```
0 2 * * * cd /opt/kikan && docker compose --profile backup run --rm backup backup >> sauvegarde.log 2>&1
```

Kikan **ne lance pas lui-même** les sauvegardes (il n'a pas, et ne doit pas avoir, accès à tous les volumes) : il lit l'état qu'elles
écrivent et alerte quand elles manquent.

## Rétention

Par défaut (`KIKAN_BACKUP_KEEP_DAYS=30`, `KIKAN_BACKUP_KEEP_MONTHS=12`), après chaque sauvegarde réussie :

- **toutes** les sauvegardes de moins de **30 jours** sont conservées ;
- au-delà, seule la **première sauvegarde de chaque mois** est conservée, pendant **12 mois** ;
- la plus récente n'est **jamais** supprimée ; les fichiers étrangers au dossier ne sont jamais touchés.

Soit environ 30 + 12 = 42 archives. Une sauvegarde échouée ne supprime rien.

## Copier les sauvegardes hors du serveur (recommandations)

La copie hors serveur dépend de l'infrastructure de chaque organisation qui déploie Kikan : le comparatif ci-dessous est une recommandation, pas un choix imposé par le projet.

Les archives produites par Kikan (`kikan-AAAAMMJJ-HHMMSS.tar.gz.age`) sont **déjà chiffrées avec la clé publique `age` avant de quitter le serveur** : la destination distante ne stocke que des fichiers chiffrés et leur empreinte `.sha256`, sans jamais détenir la clé privée.

**Mises en garde importantes** :
- **Incendie et vol** : un NAS placé dans le même bâtiment que le serveur Kikan ne protège ni d'un incendie ni d'un vol ; prévoyez une copie ou une réplication hors site.
- **S3 avec verrouillage d'objet (Object Lock)** : la durée de verrouillage doit être alignée sur la politique de conservation (`KIKAN_BACKUP_KEEP_DAYS` / `KIKAN_BACKUP_KEEP_MONTHS`), sinon la rotation des archives échoue.

**Durée de conservation proposée par défaut** : aligner la copie hors serveur sur la politique actuelle (**30 jours glissants, puis la première sauvegarde de chaque mois sur 12 mois**, soit environ 42 archives, réglable via `KIKAN_BACKUP_KEEP_DAYS` et `KIKAN_BACKUP_KEEP_MONTHS` dans `.env`). **Point RGPD à retenir** : les sauvegardes conservent les données déjà purgées dans Kikan jusqu'à leur expiration (à documenter dans le registre des traitements ; après une restauration, relancer la purge).

### Comparatif des options (classées par simplicité de mise en place)

| Critère | 1. Partage SMB / NAS interne (recommandé en premier) | 2. Stockage objet compatible S3 hors site | 3. Disque externe en rotation |
|---|---|---|---|
| **Chiffrement** | Archive déjà chiffrée `age` avant transfert + SMB 3 chiffré en transit | Archive déjà chiffrée `age` avant transfert + TLS en transit + chiffrement au repos côté fournisseur | Archive déjà chiffrée `age` (+ chiffrement matériel/BitLocker/LUKS du disque recommandé) |
| **Conservation** | 30 jours + 1/mois sur 12 mois gérés par Kikan (optionnel : snapshots immuables côté NAS) | 30 jours + 1/mois sur 12 mois (avec verrouillage d'objet / Object Lock possible contre ransomware, durée alignée sur la conservation) | 30 jours + 1/mois sur 12 mois (selon capacité du disque et fréquence de rotation) |
| **Droits minimaux du compte** | Compte de service dédié, lecture/écriture/liste/suppression **uniquement** sur le sous-dossier Kikan ; aucun accès à la clé privée | Clé S3 dédiée limitée au seul bucket/préfixe Kikan (`PutObject`, `GetObject`, `ListBucket`, `DeleteObject`) ; aucun droit IAM ni clé privée | Accès physique restreint aux administrateurs ; écriture limitée au répertoire de montage `KIKAN_BACKUP_DIR` |
| **Restauration** | Directe via `scripts/restore.sh` / `restore.ps1` depuis le partage SMB | Téléchargement de l'archive `.tar.gz.age` + `.sha256` depuis S3 puis `restore` (ou restauration directe si moteur S3 ajouté) | Branchement du disque, puis `restore` en pointant vers le dossier monté |
| **Coût et complexité** | **Faible** (infrastructure interne souvent existante, déjà pris en charge par Kikan) ; prévoir une copie hors site (un NAS dans le même bâtiment ne protège ni d'un incendie ni d'un vol) | **Modéré** (abonnement stockage objet + configuration pare-feu/proxy sortant), meilleure isolation hors site | **Faible** en coût matériel (2 disques en alternance), mais dépend d'une rotation manuelle régulière |

### Selon l'option retenue par votre organisation

- **Si option 1 (partage SMB / NAS interne)** : **rien à coder dans Kikan**, le moteur SMB existe déjà (`KIKAN_BACKUP_SMB_*` dans `.env` et tests `tests/backup_check.py`). Il suffira de créer le compte de service dédié, le dossier cible et de renseigner `.env`.
- **Si option 2 (stockage objet S3)** : ajouter un moteur S3 dans `backup/` (client S3 avec vérification TLS stricte et `KIKAN_BACKUP_S3_*` pour endpoint, bucket, préfixe, région, clés et autorité interne facultative), supporter `backup`, `list`, `restore` et la rétention, puis ajouter les tests automatisés contre un faux serveur S3 (ex. MinIO) en CI.
- **Si option 3 (disque externe en rotation)** : **rien à coder pour le transfert** (`KIKAN_BACKUP_DIR` existe déjà) ; on pourra ajouter un script d'aide vérifiant la présence du point de montage et l'espace libre avant l'exécution planifiée.

## Restaurer

> **Passage de PostgreSQL 16 à 19** : l'export et la restauration de la sauvegarde servent aussi à changer de version majeure de la base ; suivez [MIGRATION-POSTGRESQL-19.md](MIGRATION-POSTGRESQL-19.md).

### Cas courant : revenir à une sauvegarde sur le serveur

```powershell
.\scripts\restore.ps1 -Archive kikan-20261029-020000.tar.gz.age -Identity C:\cles\identity.txt        # Windows
```
```bash
scripts/restore.sh kikan-20261029-020000.tar.gz.age /chemin/identity.txt                              # Linux
```

Le script demande de taper `RESTAURER`, arrête l'API et le web, fait une **sauvegarde de sécurité de l'état actuel**, restaure la base,
les PDF scellés, les clés et le certificat, redémarre, puis **vérifie** chaque PDF scellé (empreinte relue et comparée à celle enregistrée).
`docker compose --profile backup run --rm backup list` liste les archives disponibles.

La restauration **refuse d'écraser** une base ou des volumes non vides sans `--force` (que le script ajoute après la sauvegarde de sécurité).

### Reprise après sinistre : serveur perdu

1. Installer Docker et récupérer le projet Kikan (`git clone`).
2. Recréer le `.env` : si vous avez une copie, la remettre. **Sinon**, restaurer d'abord (étape 4) : la copie du `.env` contenue dans la
   sauvegarde est écrite dans `restore-output/env.restored` (jamais appliquée automatiquement). Il faut au minimum `POSTGRES_PASSWORD`
   (nouveau mot de passe possible sur un serveur neuf) et les paramètres de partage de sauvegarde.
3. Démarrer la base seule : `docker compose up -d db`.
4. `scripts/restore.sh <archive> <cle-privee> --sans-sauvegarde-de-securite` (serveur neuf : rien à protéger).
5. Copier `restore-output/env.restored` vers `.env` si le `.env` a été perdu, puis `docker compose up -d`.
6. Se connecter, contrôler la page *Stockage et sauvegarde* (vue **Stockage** : test de connexion ; vue **Sauvegarde**) ; relancer une sauvegarde.

### Essai complet de restauration sur pile jetable (procédure vérifiée)

Pour valider la chaîne complète (chiffrement, déchiffrement, restauration de la base et des volumes, redémarrage de l'API et lecture d'un PDF signé) sans jamais toucher à l'instance en place :

1. **Automatisé (recommandé)** : lancer la suite de bout en bout sur la pile de test isolée (`kiktest`) :
   ```bash
   KIKAN_PREFIX=kiktest COMPOSE_PROJECT_NAME=kiktest python tests/backup_check.py
   ```
   *(Ou via `bash tests/run_all.sh --avec-sauvegarde`.)*
2. **Déroulement exact exécuté et vérifié** :
   - Génération d'une paire de clés `age` jetable (`backup keygen --out /keys`, clé privée jamais affichée).
   - Sauvegarde chiffrée complète (`backup backup`), vérification qu'aucune donnée en clair (`%PDF`, `PGDMP`, secret) ne figure dans l'archive `.tar.gz.age` et contrôle du fichier `.sha256`.
   - Démarrage d'une base PostgreSQL 19 vierge (`kikan-dr-db`) et de volumes vides (`kikan_dr_archive`, `kikan_dr_certs`, `kikan_dr_webcerts`, `kikan_dr_work`).
   - Déchiffrement et restauration complète (`restore <archive> --identity /keys/identity.txt`), qui restitue la base, les PDF scellés, le certificat de scellement (propriété UID `10001`), le certificat HTTPS et `env.restored` à part, puis exécute `verify`.
   - Démarrage d'un conteneur API jetable (`kikan-dr-api`) branché sur `kikan-dr-db`, `kikan_dr_archive` et `kikan_dr_certs`, puis contrôle réel : `/health` (`200`), authentification (`POST /auth/login`), comptages identiques (`GET /users`, `GET /assets`, `GET /assignments`) et téléchargement d'un document signé (`GET /assignments/{id}/document`, en-tête `%PDF-` et empreinte SHA-256 identique à l'original).
   - Contrôle des garde-fous : refus sans `--force` sur base non vide, refus sur mauvaise clé privée, détection d'archive ou de PDF altéré/manquant, restauration directe depuis un partage SMB de test.
   - Nettoyage intégral en fin d'essai : suppression des conteneurs (`kikan-dr-api`, `kikan-dr-db`), des volumes `kikan_dr_*`, du partage de test et du dossier temporaire contenant les clés jetables.

### Si le `.env` est perdu

L'archive en contient une copie : voir ci-dessus. Sans `.env` **ni** archive, les secrets (clé de session, jetons, mots de passe de
services) sont perdus : les sessions sont invalidées, les comptes locaux restent utilisables (les mots de passe sont en base), mais
les jetons GLPI, les secrets SharePoint ou DocuWare et le mot de passe SMTP doivent être ressaisis.

### Si la clé privée est perdue

Les sauvegardes existantes **ne sont plus restaurables**. Générez une nouvelle paire de clés, mettez à jour `KIKAN_BACKUP_RECIPIENT`
et refaites une sauvegarde : les suivantes seront utilisables.

## Vérifications

Avec les images publiées, ajoutez les deux fichiers Compose, comme à la mise à jour :

```bash
docker compose -f docker-compose.yml -f docker-compose.ghcr.yml --profile restore run --rm restore verify
```

- `docker compose --profile restore run --rm restore verify` (ou automatiquement en fin de restauration) contrôle la base (migrations,
  comptages) et **relit chaque PDF scellé local (signatures et rapports de revue d'accès) pour comparer son empreinte** à celle enregistrée au scellement ; il signale les
  documents manquants, altérés ou illisibles, les références locales qui sortent de l'archive (chemin absolu, `..`, lien symbolique : le fichier
  n'est jamais ouvert), les références que Kikan ne reconnaît pas, les PDF présents sans empreinte enregistrée (« non vérifiables ») et le
  nombre de documents sur stockage externe (non couverts par cette sauvegarde). Chaque anomalie nomme le document (`signature 12`, `revue 3`)
  et donne le code de sortie 1, y compris en fin de restauration : les données sont alors restaurées, mais un document est à examiner.
- Compteurs de PDF dans la ligne `Verification : {...}` :

  | Clé | Sens |
  |---|---|
  | `pdf_locaux_verifies` | références locales contrôlées, anomalies de la ligne suivante comprises, PDF non vérifiables exclus |
  | `pdf_alteres_ou_manquants` | parmi elles : PDF manquant, altéré, illisible, ou référence qui sort de l'archive |
  | `pdf_non_verifiables` | PDF local présent, mais sans empreinte en base : rien ne prouve qu'il est intact |
  | `pdf_sur_stockage_externe` | référence valide vers SMB, WebDAV, SharePoint ou DocuWare : à vérifier dans Kikan (page Stockage) |
  | `references_non_reconnues` | référence vide, mal formée ou d'un moteur inconnu : l'application ne peut pas lire ce document non plus |
- La suite `tests/backup_check.py` rejoue tout le parcours dans des conteneurs jetables ; `backup/test_retention.py` teste la rétention.

## Objectifs réalistes

- **Perte de données maximale** : l'intervalle entre deux sauvegardes (24 h avec la planification ci-dessus).
- **Durée de reprise** : de l'ordre de la demi-heure pour un parc de quelques milliers de documents (temps de transfert du partage compris),
  plus la réinstallation du serveur en cas de sinistre.
- Les documents signés **après** la dernière sauvegarde et stockés sur un moteur externe restent disponibles sur ce moteur.

## Liste de contrôle trimestrielle

- [ ] La page *Sauvegarde* est « à jour » et la taille est cohérente.
- [ ] Les deux copies de la clé privée sont lisibles.
- [ ] Une restauration d'essai dans une instance vierge (`KIKAN_PREFIX=kiktest COMPOSE_PROJECT_NAME=kiktest python tests/backup_check.py`, ou à la main sur une machine de test) réussit.
- [ ] Le mot de passe du compte de partage n'a pas expiré.
- [ ] Les sauvegardes des stockages externes (SharePoint, DocuWare, SMB) sont en place.
