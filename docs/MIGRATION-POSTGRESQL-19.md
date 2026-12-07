# Migration de PostgreSQL 16 vers 19

Cette page s'applique à la première version de Kikan qui embarque **PostgreSQL 19** (voir le [CHANGELOG](../CHANGELOG.md)) : la base passe de la
version majeure 16 à la 19. **Une mise à jour ordinaire (`docker compose up -d`, `scripts/update.sh`) ne suffit pas** : suivez cette procédure.

## Pourquoi une procédure à part

- Une version majeure de PostgreSQL ne relit pas les fichiers de données de la précédente : la base doit être **exportée puis réimportée**.
- À partir de PostgreSQL 18, l'image Docker range les données dans un sous-dossier par version majeure et attend le volume sur
  `/var/lib/postgresql` (et non plus `/var/lib/postgresql/data`). Avec l'ancien point de montage, l'image 19 **refuse de démarrer** (message
  « in 18+, these Docker images are configured to store database data in a format ... ») sans rien modifier.
- Kikan utilise pour cela sa propre sauvegarde : l'export `pg_dump` (format personnalisé) fait avec la version 16 se restaure dans la 19 avec
  `pg_restore` 19, et le même outil sert au retour arrière. Le nouveau compose utilise un **nouveau volume** (`kikan_pgdata19`) : l'ancien
  (`kikan_pgdata`) reste intact et sert de filet de sécurité.

## Avant de commencer

- La sauvegarde est configurée ([SAUVEGARDE.md](SAUVEGARDE.md), `KIKAN_BACKUP_RECIPIENT` dans `.env`) et vous avez la **clé privée**
  (`identity.txt`) sous la main : sans elle, l'archive n'est pas restaurable.
- Prévoyez une **interruption** de Kikan (API et web arrêtés) : de quelques minutes à un quart d'heure selon la taille de la base et des PDF scellés.
- Prévoyez de l'espace disque pour **deux copies** de la base (ancien et nouveau volume) pendant la période d'observation.
- Le fichier `.env` n'est pas modifié (le mot de passe `POSTGRES_PASSWORD` reste le même).
- Si vous utilisez les images publiées (méthode A) sans `COMPOSE_FILE` dans `.env`, ajoutez `-f docker-compose.yml -f docker-compose.ghcr.yml` à chaque
  commande `docker compose` ci-dessous. Sous Windows, remplacez `scripts/restore.sh` par `scripts\restore.ps1 -Archive ... -Identity ...
  -SansSauvegardeDeSecurite`.

## Procédure

1. **Arrêter l'API et le web, puis sauvegarder** (avec la version encore en place, pour qu'aucune écriture ne se perde entre la sauvegarde et le
   changement) :
   ```bash
   docker compose stop api web
   docker compose --profile backup run --rm backup backup
   docker compose --profile backup run --rm backup status
   ```
   Contrôlez que l'archive existe (dossier ou partage de sauvegarde), que son fichier `.sha256` l'accompagne et que `status` ne signale aucun échec.
   Copiez l'archive **hors du serveur**. Ne passez pas à l'étape suivante sans cette archive.
2. **Récupérer la nouvelle version, sans la démarrer** : méthode B, `git pull --ff-only` ; méthode A, remplacez `docker-compose.yml` et
   `docker-compose.ghcr.yml` par ceux de la version et renseignez `KIKAN_VERSION=X.Y.Z` dans `.env`. Si vous avez lancé `scripts/update.sh`, il s'est
   arrêté de lui-même après la sauvegarde (message « PostgreSQL 19 ») : reprenez ici.
3. **Arrêter la pile, sans supprimer les volumes**, puis construire ou télécharger les images :
   ```bash
   docker compose down            # surtout PAS "down -v" : cela supprimerait aussi l'ancienne base
   docker compose build           # méthode A : docker compose -f docker-compose.yml -f docker-compose.ghcr.yml pull
   ```
4. **Démarrer la base seule** (PostgreSQL 19, volume `kikan_pgdata19` vierge) et attendre qu'elle soit saine :
   ```bash
   docker compose up -d db
   docker compose ps db           # l'état doit passer à "healthy"
   ```
5. **Restaurer l'archive** dans la base vierge (la sauvegarde de sécurité est inutile : il n'y a encore rien à protéger) :
   ```bash
   scripts/restore.sh <archive>.tar.gz.age /chemin/identity.txt --sans-sauvegarde-de-securite
   ```
   Tapez `RESTAURER` quand le script le demande. Il restaure la base, les PDF scellés, les clés et le certificat, redémarre toute la pile, puis vérifie
   chaque PDF scellé. Au démarrage, l'API applique seule les migrations de la base propres à la nouvelle version.
6. **Vérifier** :
   ```bash
   docker compose exec db psql -U kikan -d kikan -tAc "show server_version"     # 19.x
   docker compose exec api alembic current                                        # la migration attendue
   docker compose --profile restore run --rm restore verify                       # base et PDF scellés
   ```
   Connectez-vous, ouvrez quelques fiches (salariés, matériel, une remise signée) et comparez avec ce que vous attendez.
7. **Refaire une sauvegarde** avec la nouvelle version (`docker compose --profile backup run --rm backup backup`) et contrôlez-la : elle est la première
   à porter l'export de la 19. Les anciennes archives (faites avec la 16) restent restaurables.

## Retour arrière

Tant que l'ancien volume existe, vous revenez à l'état de l'étape 1 (les données saisies depuis le démarrage de la 19 sont perdues) :

```bash
docker compose down
git checkout <version précédente>     # méthode A : remettre les anciens fichiers compose et l'ancien KIKAN_VERSION dans .env
docker compose up -d --build
```

Le compose précédent relit l'ancien volume `kikan_pgdata`, resté intact. Si ce volume avait disparu, restaurez l'archive de l'étape 1 sur une base 16
vierge ([SAUVEGARDE.md](SAUVEGARDE.md), « Reprise après sinistre »).

## Après la période d'observation

Quand la 19 a fait ses preuves (quelques jours, plusieurs sauvegardes réussies), **supprimez l'ancien volume** : il contient des données personnelles
non chiffrées et ne doit pas rester indéfiniment (limitation de la conservation). Vérifiez d'abord son nom, puis supprimez-le : la suppression est
**définitive**.

```bash
docker volume ls | grep kikan_pgdata        # repérer <projet>_kikan_pgdata (sans le 19)
docker volume rm <projet>_kikan_pgdata
```

Les anciennes archives de sauvegarde chiffrées suivent la politique de rétention habituelle ([SAUVEGARDE.md](SAUVEGARDE.md), « Rétention »).

## Ce qui est vérifié, et ce qui ne l'est pas

- **Vérifié automatiquement** (`tests/migration_postgresql_check.py`, sur une base fictive) : un export `pg_dump -Fc` fait par PostgreSQL 16 d'une base
  migrée par Kikan et remplie de données fictives se restaure dans PostgreSQL 19 avec les options de la sauvegarde de Kikan (`--clean --if-exists
  --no-owner --no-privileges`) ; tous les comptages de tables et la version de migration sont identiques ; l'API démarre sur la base restaurée.
  `tests/backup_check.py` vérifie l'archive chiffrée de bout en bout sur PostgreSQL 19.
- **Vérifié par simulation** (`tests/hygiene_check.py`, avec un faux Docker) : `scripts/update.sh` refuse de démarrer une base 19 vierge quand l'ancien
  volume existe.
- **Non vérifié** : la procédure complète sur une installation réelle (grosse base, partage SMB réel, délai d'interruption mesuré). Faites-en d'abord
  l'essai sur une copie, comme pour toute reprise ([SAUVEGARDE.md](SAUVEGARDE.md), « Essai complet de restauration »).
