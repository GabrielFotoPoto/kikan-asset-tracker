# Tests navigateur (Playwright) et captures de la documentation

Tests de Kikan dans un vrai navigateur (Chromium), sur une **pile Docker jetable** qui ne touche ni à votre instance ni à la pile
de `tests/run_all.sh`. Ils produisent aussi, à la demande, les captures d'écran de `docs/captures`.

## Lancer les tests

```bash
bash tests/e2e/run_e2e.sh                       # parcours principaux (environ 30 s une fois les images construites)
bash tests/e2e/run_e2e.sh -- --grep jetons      # arguments passés tels quels à « playwright test »
bash tests/e2e/run_e2e.sh --garder              # garde la pile à la fin pour l'inspecter (https://localhost:3543)
bash tests/run_all.sh --avec-navigateur         # toutes les suites, puis les tests navigateur
```

Prérequis : Docker et Bash (Git Bash sous Windows). Rien à installer d'autre : le navigateur tourne dans l'image officielle de
Playwright, figée par empreinte dans `run_e2e.sh` (même rendu et mêmes polices sur tous les postes et dans la CI).

Résultats dans `tests/e2e/sortie/` (jamais versionné) : `rapport/index.html` (rapport HTML), `resultats/` (capture, trace et
contexte de chaque test en échec).

## Ce que fait le script

1. Génère `tests/e2e/.env.e2e.tmp` avec des **secrets aléatoires** (base, clé de session, mot de passe du compte `admin`), effacé
   à la sortie. Le `.env` de votre instance n'est **jamais lu** ; les secrets ne sont jamais affichés.
2. Démarre `db`, `converter`, `api` et `web` dans le projet Docker **`kike2e`** (variable `KIKAN_E2E_PREFIX`), en repartant
   de zéro. Ports publiés sur `127.0.0.1` seulement : 3180 (HTTP), 3543 (HTTPS), 8183 (API), modifiables par
   `KIKAN_E2E_HTTP_PORT`, `KIKAN_E2E_HTTPS_PORT` et `KIKAN_E2E_API_PORT`. Le navigateur, lui, passe par le réseau de la pile
   (`https://web`) et ne dépend pas de ces ports.
3. Lance Playwright dans son conteneur : les sources sont montées en lecture seule et copiées dans le conteneur
   (`node_modules` ne pollue pas le dépôt).
4. Détruit la pile **volumes compris** (`docker compose down -v`), sauf avec `--garder`.

## Parcours couverts (`parcours/`)

| Fichier | Ce qui est vérifié |
|---|---|
| `01-connexion.spec.js` | page protégée sans session, mauvais mot de passe refusé sans session, connexion puis déconnexion (session fermée côté serveur) |
| `02-postes-salaries.spec.js` | Paramétrage > Postes : ajout d'un poste ; fiche salarié avec ce poste, recherche, contrôle par l'API |
| `03-parc.spec.js` | ajout d'un matériel (champs à suggestions), recherche conservée dans l'adresse, contrôle par l'API |
| `04-tickets.spec.js` | ticket saisi par l'informatique, fiche du ticket, recherche par référence |
| `05-jetons.spec.js` | jeton d'intégration : secret affiché une seule fois, accepté par `/api/v1/me`, refusé sans jeton, refusé après révocation |
| `06-scellement.spec.js` | remise créée, signature tracée à la souris, PDF scellé téléchargé (`/ByteRange`, `ETSI.CAdES.detached`) |
| `07-droits.spec.js` | compte RH : pas de Paramétrage dans l'interface, `403` sur les postes, les jetons et les comptes, création de jeton refusée |

Une seule connexion par l'interface (`lib/session.setup.js`) ; son cookie sert aux autres parcours. Les tests de connexion et
de droits ouvrent un navigateur vierge. Les données créées portent un suffixe propre au passage, des adresses en `@exemple.test`
et disparaissent avec la pile.

## Mettre à jour Playwright

La version du paquet `@playwright/test` (`package.json` et `package-lock.json`) et celle de l'image (`PW_IMAGE` dans
`run_e2e.sh`, étiquette **et** empreinte) doivent rester identiques : un écart fait échouer le lancement du navigateur. Pour
cette raison, `tests/e2e` n'est pas confié à Dependabot ; mettre à jour les deux dans la même PR
(`npm install --package-lock-only @playwright/test@<version>`, `docker pull mcr.microsoft.com/playwright:v<version>-noble`
pour lire l'empreinte).

## Régénérer les captures de `docs/captures`

```bash
bash tests/e2e/run_e2e.sh --captures                       # tout le catalogue (environ 1 min 10)
bash tests/e2e/run_e2e.sh --captures -- --grep parametrage # une partie seulement
```

Le script charge le **jeu de démonstration fictif** (`scripts/demo.sh charger` : groupe « Exemple », salariés et matériel
`DEMO-...`, adresses `@exemple.test`) puis écrit les images dans `tests/e2e/sortie/captures/`. **Rien n'est copié dans
`docs/captures` automatiquement** : relire chaque image (aucune donnée réelle, rendu correct), puis copier à la main celles qui
remplacent une capture existante, et vérifier le texte qui l'accompagne.

Le catalogue est dans `captures/catalogue.js` (une entrée = un fichier ; page, onglet, cadrage, taille, thème). Pourquoi pas
dans la CI : la génération prend environ 1 min de plus, ses images changent avec les dates du jour et ne servent qu'après
relecture humaine ; la CI rejoue en revanche les parcours à chaque demande de fusion.

### Limites connues (non masquées)

- **Première tranche** : 32 vues sur 69 (guide utilisateur et pages simples du README). Restent manuelles, car elles demandent
  un état particulier : portail salarié (`tickets-portail-*`), signature en cours (`guide-signature`, `interface-signature-tablette`),
  échange (`echange-*`), création de ticket avec matériel, besoins vus par une RH (`besoins-saisie-rh`, `rh-perimetre-limite`,
  `compte-sans-perimetre`, `comptes-perimetre-creation`), GLPI, SharePoint, DocuWare, e-mails reçus, alerte de sauvegarde,
  notification d'erreur, fenêtre de confirmation, parcours d'arrivée, `api-jetons`, `besoins-gammes`, `besoins-remise-solde`,
  `besoins-tableau-de-bord`, `revue-campagne`, `parametrage-etat-scellement` (chaîne de certification fictive), les autres vues
  des Postes (`parametrage-postes-vide`, `-changement-code`, `-demandes`, `-import`, `fiche-salarie-poste`, `demande-poste`,
  `notification-demande-poste`).
- **Pas d'image identique à l'octet d'un passage à l'autre** : le jeu de démonstration est daté par rapport au jour du
  chargement (dates, échéances) ; aucune date n'est figée côté serveur.
- **Différences avec les captures actuelles**, faites à la main sous Windows : police Liberation Sans (au lieu de Segoe UI),
  champs date au format `dd/mm/yyyy` (au lieu de `jj/mm/aaaa`), textes propres au navigateur en anglais (« Choose File »,
  « No file chosen »), bandeau « Sauvegarde à vérifier » sur le tableau de bord (la
  pile de test n'a pas de sauvegarde), images en pleine résolution et sur toute la hauteur de la page.
