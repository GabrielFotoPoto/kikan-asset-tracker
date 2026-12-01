# Tests navigateur (Playwright) et captures de la documentation

Tests de Kikan dans un vrai navigateur (Chromium), sur une **pile Docker jetable** qui ne touche ni à votre instance ni à la pile
de `tests/run_all.sh`. Ils produisent aussi, à la demande, les captures d'écran de `docs/captures`.

## Lancer les tests

```bash
bash tests/e2e/run_e2e.sh                       # parcours principaux (environ 30 s une fois les images construites)
bash tests/e2e/run_e2e.sh -- --grep jetons      # arguments passés tels quels à « playwright test »
bash tests/e2e/run_e2e.sh --accessibilite       # audit d'accessibilité axe-core, clair et sombre (environ 3 min)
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
| `05-jetons.spec.js` | jeton d'intégration : secret affiché une seule fois, accepté par `/api/v1/me`, refusé sans jeton, refusé après révocation ; jeton local avec adresses autorisées, restriction (« Restreindre… ») et trace d'audit, refus d'élargissement (`422`), aucun défilement horizontal à 320 px et 1440 px |
| `06-scellement.spec.js` | remise créée, signature tracée à la souris, PDF scellé téléchargé (`/ByteRange`, `ETSI.CAdES.detached`) |
| `07-droits.spec.js` | compte RH : pas de Paramétrage dans l'interface, `403` sur les postes, les jetons et les comptes, création de jeton refusée |
| `08-confirmation.spec.js` | confirmation prouvée (lot 0c-2) : un assistant fictif prépare une création de salarié ; validation sur la carte (double clic = une écriture, reçu, contenu effacé), refus signalé, expiration (horloge avancée, état annoncé en `role="status"`), carte de modification (avant / après, champs inchangés repliés), clic refusé par le serveur (`409`, message `role="alert"`), valeurs isolées (`<bdi>`, `unicode-bidi: isolate`), liste « A valider » sans donnée du salarié et lien *Ouvrir* au nom contextuel, autre compte -> même page 404, jeton assistant dans Paramétrage (souple impossible, *Ecrire les tickets* décochée et grisée, création impossible sans droit utilisable, outil -> assistant), journal *Confirme par* |
| `09-besoins-rh.spec.js` | compte RH limite a une entite : depuis la fiche d'arrivee, ajout de deux besoins, correction de la quantite, annulation en deux temps ; besoin pris en charge par l'informatique non corrigeable ; besoin d'une autre entite invisible et `404` en ecriture, changement de suivi `403`, reponses sans les champs de l'informatique |
| `11-modification-salarie-rh.spec.js` | compte RH limite a une entite : liste sans e-mail ni acronyme, feuille de modification remplie depuis la fiche complete, enregistrement qui conserve e-mail et acronyme ; pendant la lecture de la fiche, etat de chargement annonce et aucun envoi possible ; lecture abandonnee puis remplacee : la reponse perimee est ignoree ; un echec de lecture referme la feuille |

Une seule connexion par l'interface (`lib/session.setup.js`) ; son cookie sert aux autres parcours. Les tests de connexion et
de droits ouvrent un navigateur vierge. Les données créées portent un suffixe propre au passage, des adresses en `@exemple.test`
et disparaissent avec la pile.

## Audit d'accessibilité (axe-core)

```bash
bash tests/e2e/run_e2e.sh --accessibilite                          # 49 écrans x 2 thèmes, rapport seul
KIKAN_A11Y_CAPTURES=1 bash tests/e2e/run_e2e.sh --accessibilite    # avec une capture pleine page par écran et par thème
KIKAN_A11Y_BLOQUANT=critical bash tests/e2e/run_e2e.sh --accessibilite -- --grep tickets   # échoue sur les violations critiques
```

Le script charge le **jeu de démonstration fictif** puis `accessibilite/axe.a11y.js` ouvre chaque écran de
`accessibilite/ecrans.js` (connexion, tableau de bord, listes, fiche d'un ticket, les 14 onglets du Paramétrage, comptes,
journal...) en thème **clair** puis **sombre** (thème du système, sans choix enregistré) et lance
[axe-core](https://github.com/dequelabs/axe-core) avec les règles **WCAG 2.2 niveaux A et AA** (`wcag2a`, `wcag2aa`,
`wcag21a`, `wcag21aa`, `wcag22aa`).

Résultats dans `tests/e2e/sortie/accessibilite/` (jamais versionné, effacé au passage suivant) :

| Fichier | Contenu |
|---|---|
| `resume.md` | violations par impact et par thème, règles en échec (nombre d'écrans, d'éléments), tableau par écran |
| `rapport.json` | la même chose, lisible par un outil (comparaison d'un passage à l'autre) |
| `ecrans/<écran>-<thème>.json` | détail : règle, critères WCAG, cinq éléments en exemple (sélecteur, extrait HTML tronqué, correction attendue) |
| `captures/` | avec `KIKAN_A11Y_CAPTURES=1` seulement |

Écrans à état particulier également audités : **portail salarié** (`/mes-tickets`, `/mon-materiel`, avec une session de
salarié créée sur le jeu fictif par `lib/session-demandeur.setup.js`, mot de passe aléatoire jetable), **Renouveler**, **A valider**,
**parcours d'arrivée**, **fenêtre de confirmation** ouverte (aperçu d'une suppression en lot, jamais confirmée), **390 px**
avec le menu mobile ouvert (application et portail), **320 px** (Matériel) et **thème choisi** dans le menu, contraire à
celui du système (`themeChoisi`). Champs d'un écran : voir l'en-tête de `accessibilite/ecrans.js`.

Tableaux à champs par ligne, remplis pour que chaque champ soit audité (#268) : **accès d'un salarié**, **comptes en
modification** (avec la liaison Microsoft 365 ouverte), **revue des accès en cours**, **retraits à confirmer** et
**aperçus d'import et d'export GLPI**. Les trois derniers n'existent pas dans le jeu de démonstration : leurs lectures
sont remplacées par des réponses simulées fictives (`accessibilite/simulations.js`, champ `simuler` d'un écran, posé
avant le chargement de la page) ; rien n'est écrit en base. En complément, `frontend/src/champsNommes.test.js` vérifie
dans le code que tout champ de saisie a un nom accessible, lignes de tableaux vides comprises.

Le rapport consolidé est écrit par le projet de clôture `accessibilite-rapport` (`accessibilite/consolider.teardown.js`),
une fois tous les écrans audités, quel que soit le nombre de workers.

**Bloquant ou non** : `KIKAN_A11Y_BLOQUANT` liste les impacts qui font échouer le test (`critical`, `serious`, `moderate`,
`minor`, séparés par des virgules) ; défaut `aucun` en local. Dans la CI, l'audit tourne après les parcours avec
`KIKAN_A11Y_BLOQUANT=critical` : les violations critiques (`label`, `select-name`) ont été ramenées à zéro par les gains
rapides de #166 et ne doivent pas revenir. Les violations graves (`target-size` notamment) restent rapportées sans bloquer
pour l'instant ; passer à `critical,serious` quand elles seront corrigées. L'étape échoue aussi si l'audit ne peut pas
tourner. Le résumé s'affiche dans la
page du job et le dossier est joint en artefact (`rapport-accessibilite`, 14 jours ; données fictives uniquement).

**Aucun appel extérieur** : axe-core est injecté dans la page et analyse le DOM sur place ; son seul accès réseau possible
est la relecture des feuilles de style déjà chargées par la page (même origine). Le test le vérifie : il échoue si une
requête part vers une autre origine que la pile de test. Pas de télémétrie, pas de compte ni de service en ligne.

**Ce qu'un audit automatique ne voit pas** (environ un tiers des critères seulement est testable ainsi) : navigation au
clavier et ordre du focus, pertinence des libellés et des messages d'erreur, sens des titres, fenêtres de confirmation,
écrans à état particulier non audités (signature en cours, parcours de départ). Ils se vérifient à la main ;
la grille de relecture du code est dans le skill de projet `.claude/skills/grille-interface-web/`.

## Mettre à jour Playwright

La version du paquet `@playwright/test` (`package.json` et `package-lock.json`) et celle de l'image (`PW_IMAGE` dans
`run_e2e.sh`, étiquette **et** empreinte) doivent rester identiques : un écart fait échouer le lancement du navigateur. Pour
cette raison, `tests/e2e` n'est pas confié à Dependabot ; mettre à jour les deux dans la même PR
(`npm install --package-lock-only @playwright/test@<version>`, `docker pull mcr.microsoft.com/playwright:v<version>-noble`
pour lire l'empreinte).

`@axe-core/playwright` et `axe-core` sont figés à la même version (`npm install --package-lock-only --save-exact
@axe-core/playwright@<v> axe-core@<v>`) ; choisir une version publiée depuis quelques semaines, et relire les règles
ajoutées ou durcies (elles peuvent faire apparaître de nouvelles violations sans changement de Kikan).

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

- **Première tranche** : 38 vues sur 81 (guide utilisateur et pages simples du README). Restent manuelles, car elles demandent
  un état particulier : portail salarié (`tickets-portail-*`), échange (`echange-*`), création de ticket avec matériel, besoins vus par une RH (`besoins-saisie-rh`, `rh-perimetre-limite`,
  `compte-sans-perimetre`, `comptes-perimetre-creation`), GLPI, SharePoint, DocuWare, e-mails reçus, alerte de sauvegarde,
  notification d'erreur, fenêtre de confirmation, `api-jetons`, `besoins-gammes`,
  `besoins-tableau-de-bord`, `revue-campagne`, `parametrage-etat-scellement` (chaîne de certification fictive), les autres vues
  des Postes (`parametrage-postes-vide`, `-changement-code`, `-demandes`, `-import`, `fiche-salarie-poste`, `demande-poste`,
  `notification-demande-poste`).
- **Pas d'image identique à l'octet d'un passage à l'autre** : le jeu de démonstration est daté par rapport au jour du
  chargement (dates, échéances) ; aucune date n'est figée côté serveur.
- **Différences avec les captures actuelles**, faites à la main sous Windows : police Liberation Sans (au lieu de Segoe UI),
  champs date au format `dd/mm/yyyy` (au lieu de `jj/mm/aaaa`), textes propres au navigateur en anglais (« Choose File »,
  « No file chosen »), bandeau « Sauvegarde à vérifier » sur le tableau de bord (la
  pile de test n'a pas de sauvegarde), images en pleine résolution et sur toute la hauteur de la page.
