# Connecteur GLPI

Kikan lit et alimente **GLPI** par son **API REST** :

- **Import** : Kikan lit GLPI et vous **propose** les ordinateurs, les téléphones et les utilisateurs ; rien n'est créé sans votre
  sélection. Le matériel importé arrive **en stock**, avec son **numéro de série**.
- **Export** : Kikan crée dans GLPI les **salariés** choisis (matricule, e-mail et profil) et leur **matériel affecté avec les
  numéros de série**, ce qui permettra ensuite de créer des tickets d'assistance pour eux.

Seuls les **ordinateurs** (*Computer*) et les **téléphones** (*Phone*) sont suivis ; écrans, casques, claviers… relèvent de la
fourniture et sont ignorés.

## Règles

- **Rien n'est jamais supprimé ni écrasé**, ni dans Kikan ni dans GLPI.
- **Kikan est la source de vérité des salariés** (la RH y saisit les arrivants). Une fiche Kikan existante n'est jamais
  écrasée par GLPI : seuls ses champs vides sont complétés.
- Un élément déjà connu (même **numéro de série**, même **matricule**, même **e-mail**) est **lié** à son équivalent, jamais
  dupliqué. Un salarié de même nom et prénom (homonyme) n'est lié que sur votre décision explicite.
- Un matériel GLPI **déjà affecté à quelqu'un d'autre** n'est pas modifié ; un matériel GLPI **sans utilisateur** reçoit le salarié.
- Un élément déjà lié à une autre fiche est signalé en **conflit**, pas écrasé.
- Les données sont **relues dans GLPI au moment de l'application** : le navigateur ne fait que choisir les éléments.
- Aucune synchronisation automatique : tout se fait **à la demande**, par un bouton (page *Paramétrage, onglet Intégrations*).
- Matériel sans numéro de série : proposé à l'import (signalé), **non exporté** vers GLPI.

## Préparer GLPI

Testé avec **GLPI 10.0.28, 11.0.12 et 12.0.1** (images officielles `glpi/glpi`). Le connecteur utilise l'API REST « historique »
(`/apirest.php`), identique dans ces trois versions.

1. **Activer l'API** : *Configuration, Générale, API* : « Activer l'API Rest ». Laissez « connexion avec identifiants » désactivée.
2. **Client API** : dans la même page, ajoutez (ou modifiez) un client autorisé pour l'**adresse IP du serveur Kikan**, avec un
   **jeton d'application** si vous le souhaitez (recommandé).
3. **Compte de service** : créez dans GLPI un utilisateur dédié (par exemple `kikan`) dont le profil permet de **lire et créer**
   des ordinateurs, des téléphones et des utilisateurs, et de **créer** des fabricants et des modèles (menus déroulants). Évitez
   un super-administrateur si vous pouvez l'éviter.
4. **Jeton utilisateur** : dans les préférences de ce compte, section « Clé d'accès distant », générez le **jeton d'API**.
5. Profil donné aux utilisateurs créés par Kikan : **Self-Service** par défaut (réglable, vide = aucun profil).

## Configurer Kikan

Dans le fichier `.env` (**jamais** dans l'interface, jamais affichés) :

```
KIKAN_GLPI_USER_TOKEN=<jeton utilisateur du compte de service>
KIKAN_GLPI_APP_TOKEN=<jeton d'application, si le client API de GLPI en exige un>
# KIKAN_GLPI_CA_BUNDLE=/certs/ca-entreprise.pem   # autorité de certification interne (facultatif)
# KIKAN_GLPI_PROXY=http://proxy:3128              # facultatif
```

Puis `docker compose up -d api`, et dans **Paramétrage, onglet Intégrations, section GLPI** :

1. Adresse du serveur (`https://glpi.entreprise.local`). **HTTPS est exigé en production** (les jetons ne doivent pas circuler en
   clair) ; `KIKAN_GLPI_ALLOW_HTTP=1` lève cette exigence pour un réseau de confiance, à vos risques.
2. **Types Kikan** correspondant à un ordinateur et à un téléphone (ex. *PC portable* ; *Smartphone*).
3. Entité Kikan par défaut pour l'import, entité GLPI par défaut pour l'export, **correspondance des champs** (champ GLPI qui alimente l'identifiant interne Kikan à l'import : *Nom (nom du PC)* par défaut, *Numéro d'inventaire* ou *Numéro de série*), correspondance des entités (facultatif).
4. **Tester la connexion** : affiche le nombre d'ordinateurs, de téléphones et d'utilisateurs, et les entités GLPI.
5. Cocher **Activer le connecteur GLPI**.

Messages d'erreur courants : *GLPI exige un jeton d'application* (renseignez `KIKAN_GLPI_APP_TOKEN`), *adresse IP non autorisée*
(client API de GLPI), *API REST désactivée*, *certificat* (utilisez `KIKAN_GLPI_CA_BUNDLE`), *adresse de serveur non autorisée* (Kikan refuse les adresses link-local, multicast, non spécifiée et de métadonnées cloud, y compris quand le nom du serveur y pointe ; les réseaux privés comme `192.168.x.x` sont permis par défaut via `KIKAN_CONNECTEURS_RESEAU_PRIVE=autoriser`, et refusés avec `KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser` lorsque GLPI est externe ; l'adresse IP résolue est épinglée pour la connexion afin d'empêcher un changement DNS entre contrôle et appel).

## Importer depuis GLPI

*Lire GLPI* affiche le matériel (avec la colonne **ID interne proposé** lorsque l'identifiant interne est alimenté par le nom du PC) et les utilisateurs avec leur état :

| État | Sens |
|---|---|
| Nouveau | Pas encore dans Kikan : sera créé |
| Existe dans Kikan (sera lié) | Même numéro de série, matricule ou e-mail : sera lié, sans modification |
| Homonyme dans Kikan | Même nom et prénom qu'une fiche existante : à vous de choisir *lier* ou *créer* |
| Déjà lié | Importé ou lié précédemment : rien à faire |
| Sans numéro de série / nom ou prénom manquant | Signalé |

Par défaut, la **correspondance des champs** associe l'identifiant interne au *Nom (nom du PC)* GLPI : Kikan reprend le nom s'il est libre ; s'il est déjà utilisé comme identifiant interne (sans tenir compte de la casse), il propose et attribue `nom-ANNÉE` (année en cours), puis `nom-ANNÉE-2`, `-3`, etc. Avec *Numéro d'inventaire* ou *Numéro de série* (à choisir dans le réglage), aucun suffixe n'est ajouté et un doublon est refusé. Un matériel déjà connu dans Kikan par son numéro de série est lié sans modifier son identifiant interne.

Pour le matériel et les salariés, des filtres aident à trier une longue liste :
- **Matériel** : recherche libre (nom, numéro de série, modèle, utilisateur), type, état d'import et fabricant, avec la case *Tous sauf ce fabricant* pour exclure par exemple les machines virtuelles.
- **Salariés** : recherche libre (identifiant GLPI, prénom, nom, e-mail, matricule), état d'import et entité GLPI, avec la case *Tous sauf cette entité*.

*Cocher les N affichés*, *Décocher les affichés* et *Tout décocher* ne touchent que ce qui est visible (pour les salariés, un homonyme n'est jamais coché en masse car il exige de choisir *lier* ou *créer*, et le décocher remet son choix à *Ne pas importer*) ; le compteur indique ce qui est sélectionné au total, y compris hors de l'écran.

Cochez ce que vous voulez, choisissez au besoin l'entité Kikan, puis **Importer la sélection**.

## Procédure de contrôle sur un vrai GLPI (doublons `nom-ANNÉE`)

À dérouler avant la mise en production ou lors d'une reprise d'import sur un vrai GLPI (aucune donnée n'est écrasée par l'import, mais le contrôle évite d'accumuler des suffixes inattendus).

1. **Sauvegarde préalable** : réaliser une sauvegarde complète avant tout import (`docker compose --profile backup run --rm backup backup` ou `pg_dump -Fc` vérifié par `pg_restore -l`, voir [SAUVEGARDE.md](SAUVEGARDE.md)).
2. **Simulation (*Lire GLPI*)** :
   - Vérifier dans *Paramétrage > Intégrations > GLPI* que la correspondance des champs est bien sur le mode voulu (*Nom (nom du PC)* par défaut).
   - Cliquer sur **Lire GLPI** (lecture seule, rien n'est écrit) et contrôler la colonne **ID interne proposé** : repérer les suffixes `nom-ANNÉE` et `nom-ANNÉE-2` (si le nom GLPI se termine déjà par `-ANNÉE` pour l'année en cours, Kikan propose directement `nom-ANNÉE-2`, `-3`, etc., sans double suffixe).
   - Filtrer aussi par état *Sans numéro de série* et *Homonyme dans Kikan* pour décider des cas particuliers avant d'appliquer.
3. **Import progressif (*Importer la sélection*)** :
   - Importer d'abord un petit lot représentatif (par exemple 5 à 10 postes, dont un doublon de nom connu) pour confirmer le comportement, puis importer le reste du périmètre.
4. **Contrôle après import** :
   - **Dans l'interface** : page *Matériel*, filtrer sur `-2026` (l'année en cours) pour passer en revue tous les identifiants suffixés.
   - **Par requête SQL en lecture seule** (depuis le serveur, sans modifier la base) :
     ```sql
     -- Postes ayant recu un suffixe nom-ANNEE ou nom-ANNEE-N
     SELECT id, identifiant_interne, numero_serie, marque, modele, statut
     FROM assets
     WHERE identifiant_interne ~ '-[0-9]{4}(-[0-9]+)?$'
     ORDER BY identifiant_interne;

     -- Controle des imports anterieurs a cette version : reperer d'eventuels doubles suffixes
     SELECT id, identifiant_interne, numero_serie
     FROM assets
     WHERE identifiant_interne ~ '-[0-9]{4}-[0-9]{4}';
     ```
5. **Actions correctives selon le cas** :
   - **Même poste physique en double** (numéro de série manquant ou différent entre Kikan et GLPI) : corriger le numéro de série sur la fiche légitime dans Kikan, supprimer le doublon s'il n'a aucun historique d'affectation, puis relancer *Lire GLPI* pour lier la fiche existante.
   - **Deux postes distincts de même nom dans GLPI** (remplacement de poste sans renommage, ancien matériel encore présent) : conserver `nom-ANNÉE` / `nom-ANNÉE-2`, ou renommer l'identifiant interne dans Kikan (le lien GLPI reste attaché à l'identifiant technique GLPI).
   - **Nom déjà suffixé par l'année en cours dans GLPI** : Kikan évite désormais le double suffixe et attribue directement `-2`, `-3`, etc. (ex. `PC-2026` -> `PC-2026-2`). Les noms finissant par une autre année conservent le suffixe de l'année en cours (ex. `PC-2025` -> `PC-2025-2026`). Pour d'anciens imports ayant produit un double suffixe, renommer l'identifiant interne dans Kikan si souhaité.

## Exporter vers GLPI

*Préparer l'export* liste les salariés (hors sortis) avec leur matériel affecté et leur état dans GLPI. Les salariés à traiter sont
cochés ; **Exporter la sélection** :

- crée l'utilisateur GLPI (identifiant tiré de l'e-mail, ou `prénom.nom` ; suffixe si l'identifiant est pris par quelqu'un d'autre),
  avec nom, prénom, matricule (*numéro d'enregistrement*), e-mail et profil ;
- crée les ordinateurs et téléphones affectés avec **numéro de série**, nom (identifiant interne Kikan), numéro d'inventaire (`otherserial`, également l'identifiant interne Kikan), fabricant,
  modèle, entité et utilisateur ;
- lie, sans les modifier, les utilisateurs et matériels déjà présents dans GLPI.

L'historique des synchronisations (compteurs, sans données personnelles) est affiché en bas de la section.

**Une seule synchronisation à la fois**, import et export confondus, qu'elle soit lancée depuis cet écran ou par l'API `/v1`
(action validée par une personne) : si une synchronisation est déjà en cours, la seconde ne part pas et l'écran affiche
« Une synchronisation GLPI est déjà en cours : réessayez dans quelques instants ». Un import et un export simultanés
pourraient sinon créer deux fois le même utilisateur ou matériel, dans GLPI ou dans Kikan.

## Limites

- L'API REST historique de GLPI pourrait être dépréciée dans une version future ; tous les appels sont isolés dans
  `backend/app/glpi.py` et pourront être portés vers l'API de nouvelle génération.
- Pas de mise à jour automatique des fiches déjà liées dans un sens ou dans l'autre (par choix : jamais d'écrasement).
- Pas de création de tickets pour l'instant ; l'export prépare ce chantier (utilisateurs et matériel présents dans GLPI).

## Tester sans toucher à votre GLPI

Une instance jetable est fournie :

```bash
tests/glpi_test_setup.sh 12.0.1 jeton.txt      # installe GLPI, active l'API, génère le jeton (versions : 12.0.1, 11.0.12, 10.0.28)
GLPI_TEST_TOKEN=$(cat jeton.txt) docker compose -f docker-compose.yml -f tests/glpi-test.override.yml up -d api
# Suite complète contre ce vrai GLPI :
docker exec -i -e GLPI_LIVE=1 -e GLPI_TEST_TOKEN=$(cat jeton.txt) -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/glpi_check.py
# Suite avec le faux GLPI intégré (sans jeton) :
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/glpi_check.py
# Arrêt et retour à la normale :
docker compose -f tests/glpi-test.yml down -v ; docker compose up -d --force-recreate api
```

L'interface de ce GLPI de test est sur http://127.0.0.1:8088 (compte `glpi` / `glpi`, instance **de test uniquement**).

## Liens orphelins après une suppression

Avant la version qui corrige ce point, supprimer un matériel ou un salarié laissait son lien GLPI en base : l'élément apparaissait « Déjà lié » et
ne pouvait plus être réimporté. Les suppressions faites depuis ne laissent plus de lien, mais celles d'avant en ont laissé. Pour les retirer
(après une sauvegarde, [SAUVEGARDE.md](SAUVEGARDE.md)) :

```
docker exec -i kikan-db psql -U kikan kikan -c "DELETE FROM external_links WHERE objet = 'asset' AND kikan_id NOT IN (SELECT id FROM assets)"
docker exec -i kikan-db psql -U kikan kikan -c "DELETE FROM external_links WHERE objet = 'user' AND kikan_id NOT IN (SELECT id FROM users)"
```

Cela ne touche que les liens dont la fiche Kikan n'existe plus ; les éléments liés à une fiche existante restent « Déjà lié ».
