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
| `01-connexion.spec.js` | page protégée sans session, mauvais mot de passe refusé sans session, connexion puis déconnexion (attente de `POST /api/auth/logout`, absence d'écran de connexion avant révocation serveur, rejeu du cookie refusé en `401`) |
| `02-postes-salaries.spec.js` | Paramétrage > Postes : ajout d'un poste ; fiche salarié avec ce poste, recherche, contrôle par l'API |
| `03-parc.spec.js` | ajout d'un matériel (champs à suggestions), recherche conservée dans l'adresse, contrôle par l'API |
| `04-tickets.spec.js` | ticket saisi par l'informatique, fiche du ticket, recherche par référence |
| `05-jetons.spec.js` | jeton d'intégration : secret affiché une seule fois, accepté par `/api/v1/me`, refusé sans jeton, refusé après révocation ; jeton local avec adresses autorisées, restriction (« Restreindre… ») et trace d'audit, refus d'élargissement (`422`), aucun défilement horizontal à 320 px et 1440 px |
| `06-scellement.spec.js` | remise créée, signature tracée à la souris, PDF scellé téléchargé (`/ByteRange`, `ETSI.CAdES.detached`) |
| `07-droits.spec.js` | compte RH : pas de Paramétrage dans l'interface, `403` sur les postes, les jetons et les comptes, création de jeton refusée |
| `08-confirmation.spec.js` | confirmation prouvée (lot 0c-2) : un assistant fictif prépare une création de salarié ; validation sur la carte (double clic = une écriture, reçu, contenu effacé), refus signalé, expiration (horloge avancée, état annoncé en `role="status"`), carte de modification (avant / après, champs inchangés repliés), clic refusé par le serveur (`409`, message `role="alert"`), valeurs isolées (`<bdi>`, `unicode-bidi: isolate`), liste « A valider » sans donnée du salarié et lien *Ouvrir* au nom contextuel, autre compte -> même page 404, jeton assistant dans Paramétrage (souple impossible, *Ecrire les tickets* décochée et grisée, création impossible sans droit utilisable, outil -> assistant), journal *Confirme par* |
| `09-besoins-rh.spec.js` | compte RH limite a une entite : depuis la fiche d'arrivee, ajout de deux besoins, correction de la quantite, annulation en deux temps ; besoin pris en charge par l'informatique non corrigeable ; besoin d'une autre entite invisible et `404` en ecriture, changement de suivi `403`, reponses sans les champs de l'informatique |
| `10-charte.spec.js` | socle de la charte « Clarté » : palette `Ctrl+K` (`combobox` / `listbox`, flèches, `Entrée`, `Échap`, filtrée selon le rôle), sélecteur de thème, feuille de mot de passe (`Échap` rend le focus, `Ctrl+Entrée` valide), raccourcis d'une lettre désactivables, navigation clavier dans une liste et panneau de détail |
| `11-modification-salarie-rh.spec.js` | compte RH limite a une entite : liste sans e-mail ni acronyme, feuille de modification remplie depuis la fiche complete, enregistrement qui conserve e-mail et acronyme ; pendant la lecture de la fiche, etat de chargement annonce et aucun envoi possible ; lecture abandonnee puis remplacee : la reponse perimee est ignoree ; un echec de lecture referme la feuille |
| `11-personnes.spec.js` | domaine Personnes : ajout/modification de salarié, inspecteur clavier, minimisation rôle `lecture`, sous-modale *Demander un nouveau poste*, suppression en lot, vue cartes à `320 px`, entités, accès applicatifs et revue des accès |
| `12-cycle-de-vie.spec.js` | domaine Cycle de vie : remises, sorties, constat de non-restitution, parcours d'arrivée, dépôt de charte, absence de style en ligne et de défilement horizontal à `320 px` |
| `13-lecture-accueil-sorties.spec.js` | rôle `lecture` : tableau de bord et sorties minimisés sans date de sortie |
| `14-lecture-routes.spec.js` | rôle `lecture` : besoins, rapports, revue des accès, statistiques et parcours de départ minimisés |
| `15-support.spec.js` | domaine Support et portail : création et fiche ticket, confirmation d'annulation, note interne, pièce jointe, portail salarié, cloisonnement des rôles, absence de style en ligne et vue `320 px` |
| `16-pilotage.spec.js` | domaine Pilotage et administration : comptes, statistiques Parc/Tickets, journal d'audit, cloisonnement des rôles, absence de style en ligne et vue `320 px` |
| `17-accessibilite-clavier.spec.js` | accessibilité transversale (#166) : lien d'évitement *Aller au contenu*, titres d'onglets distincts et repères `<main>` sur les écrans connectés et hors session, menu mobile (`390 px`, fermeture par `Échap` et retour du focus), menu en 5 espaces (droits des 3 rôles `informatique`/`rh`/`lecture`, pastille agrégée sur espace replié, audit `axe-core` clair et sombre), sous-modale imbriquée `DemandePoste` (`Échap` et retour du focus), régions défilables accessibles au clavier à `320 px` |
| `20-tableaux-empiles.spec.js` | tableaux en cartes empilées à `390` et `320 px` (`/utilisateurs`, `/materiel`) : en-têtes `columnheader` conservés dans l'arbre d'accessibilité, une cellule par en-tête, titre du `::before` non relu, bandeau masqué visuellement (1 px) mais visible au focus clavier, `scope="col"` sur le `th` triable au bureau, audit `axe-core` du tableau (Chromium seul) |
| `21-webhooks.spec.js` | Paramétrage > Événements sortants (lot P16b) : écran en lecture seule (aucun champ de saisie, nom d'hôte seul), état normal, envoi de test après confirmation, refus d'un second test dans la minute, état en échec, envoi désactivé, configuration refusée, lecture en échec (réponses simulées, aucun destinataire réel) |
| `20-session-fin.spec.js` | fin de session (P5-e) : boîte `alertdialog` 2 minutes avant la fin (lectures du temps restant simulées, prolongation réelle), focus sur *Prolonger la session*, saisie conservée, ancien jeton révoqué, `Échap` sans prolonger, plafond atteint sans bouton, retour à la connexion « Session expirée », deux onglets |
| `23-suspicion.spec.js` | marqueur de suspicion de sécurité : badges de la liste (Hameçonnage, Vol, parent de campagne, côte à côte avec « Signalé » sur réponse modifiée), fiche (encadré, bouton), confirmation au clavier (focus sur *Annuler*, bouton bleu, aucun motif, focus rendu), état écarté sans bouton, échec de l'appel affiché en alerte, ticket clos sans bouton, salarié sans trace (interface et réponses de l'API, `404` à l'écartement) |
| `24-filtre-suspicion.spec.js` | filtre « Suspicion » de la liste des tickets : valeurs Active, Écartée, Toutes (aucun paramètre envoyé), combinaison avec Statut et Criticité, états vides (phrase seulement pour une suspicion avec Incident ou Sans suite), champ étiqueté piloté aux flèches, salarié sans filtre (paramètre ignoré, recherche refusée en `404`), valeur hors liste refusée en `422` |
| `26-dupliquer-materiel.spec.js` | Dupliquer un matériel (#554) : feuille ouverte depuis l'inspecteur, nombre borné de 1 à 50, douchette (Entrée passe à la ligne suivante, ne crée rien sur la dernière), refus par ligne (doublon, ligne vide) sans rien créer, correction puis retour à la liste filtrée sur les nouveaux matériels, copie des champs et des notes contrôlée par l'API |

Une seule connexion par l'interface (`lib/session.setup.js`) ; son cookie sert aux autres parcours. Les tests de connexion et
de droits ouvrent un navigateur vierge. Les données créées portent un suffixe propre au passage, des adresses en `@exemple.test`
et disparaissent avec la pile.

## Audit d'accessibilité (axe-core)

```bash
bash tests/e2e/run_e2e.sh --accessibilite                          # tous les écrans, clair et sombre (bloquant sur critical et serious)
bash tests/e2e/run_e2e.sh --accessibilite --partie=1               # la moitié des écrans (--partie=2 pour le reste)
KIKAN_A11Y_CAPTURES=1 bash tests/e2e/run_e2e.sh --accessibilite    # avec une capture pleine page par écran et par thème
KIKAN_A11Y_BLOQUANT=aucun bash tests/e2e/run_e2e.sh --accessibilite -- --grep tickets  # rapport seul sans échec sur violation
```

Le script charge le **jeu de démonstration fictif** puis `accessibilite/axe.a11y.js` ouvre chaque écran de
`accessibilite/ecrans.js` (connexion, réinitialisation, retour SSO, mot de passe provisoire, tableau de bord, listes,
inspecteurs, feuilles `<dialog>`, fiche d'un ticket, portail salarié, les 15 sections du Paramétrage, comptes, confirmations
prouvées, `À propos`, vues mobiles `390 px` et `320 px`) en thème **clair** puis **sombre** (thème du système, sans choix
enregistré) et lance [axe-core](https://github.com/dequelabs/axe-core) avec les règles **WCAG 2.2 niveaux A et AA**
(`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`).

Résultats dans `tests/e2e/sortie/accessibilite/` (jamais versionné, effacé au passage suivant) :

| Fichier | Contenu |
|---|---|
| `resume.md` | violations par impact et par thème, règles en échec (nombre d'écrans, d'éléments), tableau par écran |
| `rapport.json` | la même chose, lisible par un outil (comparaison d'un passage à l'autre) |
| `ecrans/<écran>-<thème>.json` | détail : règle, critères WCAG, cinq éléments en exemple (sélecteur, extrait HTML tronqué, correction attendue) |
| `captures/` | avec `KIKAN_A11Y_CAPTURES=1` seulement |

Écrans à état particulier également audités : **authentification hors coque** (oubli de mot de passe, erreur SSO,
réinitialisation avec et sans jeton, retour `/sso`, changement de mot de passe provisoire), **portail salarié**
(`/mes-tickets`, `/mes-tickets/{id}`, `/mon-materiel`, avec une session de salarié créée sur le jeu fictif par
`lib/session-demandeur.setup.js`, mot de passe aléatoire jetable), **Renouveler**, **À valider** (vide et rempli),
**carte de confirmation** (changements, valeurs ignorées et détails dépliés), **parcours d'arrivée et de départ**,
**signature d'une remise**, **fenêtre de confirmation** ouverte (aperçu d'une suppression en lot, jamais confirmée),
**sous-modale Demander un nouveau poste**, **notification toast**, **390 px** avec le menu mobile ouvert (application et
portail), **320 px** sur l'ensemble des domaines et **thème choisi** dans le menu, contraire à celui du système
(`themeChoisi`). Inventaire complet et déclaration d'accessibilité : [docs/ACCESSIBILITE.md](../../docs/ACCESSIBILITE.md).

Tableaux à champs par ligne, remplis pour que chaque champ soit audité (#268) : **accès d'un salarié**, **comptes en
modification** (avec la liaison Microsoft 365 ouverte), **revue des accès en cours**, **retraits à confirmer** et
**aperçus d'import et d'export GLPI**. Les états absents du jeu de démonstration reçoivent des réponses simulées fictives
(`accessibilite/simulations.js`, champ `simuler` d'un écran, posé avant le chargement de la page) ; rien n'est écrit en
base. En complément, `frontend/src/champsNommes.test.js` et `frontend/src/accessibiliteStatique.test.js` vérifient dans le
code que tout champ de saisie a un nom accessible, qu'aucun `<th>` n'est vide, qu'aucun style en ligne `style=` n'existe et
que toute zone défilable en lecture seule est accessible au clavier.

Le rapport consolidé est écrit par le projet de clôture `accessibilite-rapport` (`accessibilite/consolider.teardown.js`),
une fois tous les écrans audités, quel que soit le nombre de workers.

**Bloquant par défaut** : `KIKAN_A11Y_BLOQUANT` liste les impacts qui font échouer le test (`critical`, `serious`,
`moderate`, `minor`, séparés par des virgules, ou `aucun` pour un rapport seul) ; il vaut **`critical,serious` par défaut**
en local comme dans la CI (`.github/workflows/ci.yml`), afin d'interdire toute régression critique ou grave (#166). L'étape
échoue aussi si l'audit ne peut pas tourner. Le résumé s'affiche dans la page du job et le dossier est joint en artefact
(`rapport-accessibilite-1` et `-2`, 14 jours ; données fictives uniquement).

En CI, l'audit tourne en **deux parties parallèles** (un écran sur deux, avec ses deux thèmes et ses sondes), chacune sur sa
pile. Le job « Accessibilite (axe-core) » n'est vert que si les deux le sont et si `node verifier_parties.mjs` confirme que,
réunies, elles jouent chaque test d'un passage complet une fois et une seule.

**Aucun appel extérieur** : axe-core est injecté dans la page et analyse le DOM sur place ; son seul accès réseau possible
est la relecture des feuilles de style déjà chargées par la page (même origine). Le test le vérifie : il échoue si une
requête part vers une autre origine que la pile de test. Pas de télémétrie, pas de compte ni de service en ligne.

**Ce qu'un audit automatique ne voit pas** (environ un tiers des critères seulement est testable ainsi) : essais réels avec
lecteurs d'écran (NVDA, JAWS, VoiceOver, Orca), pertinence métier fine des libellés et messages d'erreur, audit humain des
106 critères RGAA 4.1.2 et accessibilité des documents PDF/XLSX exportés. Voir le détail dans
[docs/ACCESSIBILITE.md](../../docs/ACCESSIBILITE.md) et la grille dans `.claude/skills/grille-interface-web/`.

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
bash tests/e2e/run_e2e.sh --captures                       # tout le catalogue (environ 2 min 15)
bash tests/e2e/run_e2e.sh --captures -- --grep parametrage # une partie seulement
```

Le script charge le **jeu de démonstration fictif** (`scripts/demo.sh charger` : groupe « Exemple », salariés et matériel
`DEMO-...`, adresses `@exemple.test`) puis écrit les images dans `tests/e2e/sortie/captures/`. **Rien n'est copié dans
`docs/captures` automatiquement** : relire chaque image (aucune donnée réelle, rendu correct), puis copier à la main celles qui
remplacent une capture existante, et vérifier le texte qui l'accompagne.

Le catalogue est dans `captures/catalogue.js` (une entrée = un fichier ; page, onglet, cadrage, taille, thème), complété par
`captures/simulations.js` pour les écrans qui supposent un connecteur ou un contexte externe (réponses API simulées localement
dans le navigateur uniquement pour les captures : GLPI, SharePoint/DocuWare, aperçu e-mail, alerte de sauvegarde, scellement AC,
périmètres limités). Pourquoi pas dans la CI : la génération prend environ 2 min de plus, ses images changent avec les dates du
jour et ne servent qu'après relecture humaine ; la CI rejoue en revanche les parcours à chaque demande de fusion.

### Limites connues (non masquées)

- **Couverture : 112 vues sur 114 automatisées, 2 produites par procédure documentée** (issue `#165`). Seules **2** captures restent hors du catalogue Playwright principal, car elles représentent un rendu extérieur à l'interface web de Kikan et n'ajoutent ainsi aucune dépendance de rendu PDF ni de service SMTP au produit :
  - `echange-document.png` : rendu visuel du PDF scellé d'échange produit par ReportLab (utilisée dans `docs/GUIDE-UTILISATEUR.md`) ;
  - `emails-recapitulatif-recu.png` : capture de l'interface web externe de Mailpit (utilisée dans `README.md`).
- **Pas d'image identique à l'octet d'un passage à l'autre** : le jeu de démonstration est daté par rapport au jour du
  chargement (dates, échéances) ; aucune date n'est figée côté serveur.
- **Différences avec les captures faites à la main sous Windows** : police Liberation Sans (au lieu de Segoe UI),
  champs date au format `dd/mm/yyyy` (au lieu de `jj/mm/aaaa`), textes propres au navigateur en anglais (« Choose File »,
  « No file chosen »), bandeau « Sauvegarde à vérifier » sur le tableau de bord (la
  pile de test n'a pas de sauvegarde), images en pleine résolution et sur toute la hauteur de la page.

#### Procédure des 2 captures hors interface web

À exécuter sur une **pile Docker jetable** à préfixe unique (ne jamais utiliser `kikan` ni `kiktest`), chargée avec le jeu de démonstration fictif (`scripts/demo.sh charger`, adresses `@exemple.test` et matricules `DEMO-*` uniquement) :

1. **Démarrer la pile jetable et Mailpit** : le plus simple est de réutiliser le script des captures, qui monte la pile, charge le jeu fictif et la garde : `KIKAN_E2E_PREFIX=<prefixe> KIKAN_E2E_HTTP_PORT=<p1> KIKAN_E2E_HTTPS_PORT=<p2> KIKAN_E2E_API_PORT=<p3> bash tests/e2e/run_e2e.sh --captures --garder -- --grep a-propos` (préfixe contenant « k », ports libres sur `127.0.0.1`). Démarrer ensuite Mailpit **sans publier de port** : `docker run -d --name <prefixe>-mailpit --network <prefixe>_default --network-alias mailpit --security-opt no-new-privileges:true axllent/mailpit:v1.34` (le profil `mail-test` de `docker-compose.yml` publie le port fixe `8025`, en conflit avec le Mailpit d'une autre pile). Les deux captures se font ensuite dans un conteneur Playwright lancé sur le réseau de la pile (`docker run --network <prefixe>_default ...` avec l'image figée `PW_IMAGE` de `run_e2e.sh`, mêmes polices) : l'application est jointe par `https://web` et Mailpit par `http://mailpit:8025`. Le mot de passe du compte `admin` jetable se lit dans le conteneur (`docker exec <prefixe>-api printenv KIKAN_ADMIN_PASSWORD`) et ne s'écrit nulle part.
2. **`echange-document.png`** : depuis un compte `informatique`, ouvrir `/renouveler` pour le premier salarié actif détenteur de matériel (ex. `Camille Martin`, `DEMO-0001`), cocher un matériel à récupérer (devenir *Retour en stock*) et un matériel en stock à remettre, tracer une signature fictive (faire défiler la zone de signature dans la fenêtre avant de tracer à la souris, sinon le tracé est perdu et *Valider l'échange* reste grisé), valider l'échange, puis télécharger le PDF scellé (`/api/assignments/<id>/document?type=echange`). Convertir la page en PNG via un outil de développement hors produit, dans un conteneur jetable `python:3.12-slim` (`apt-get install poppler-utils`, `pip install pillow`) : `pdftoppm -png -r 170 -singlefile`, puis recadrer les marges blanches vides en gardant 60 px autour du contenu (environ 1060 x 1160). La date du document est celle du jour de la capture.
3. **`emails-recapitulatif-recu.png`** : régler *Paramétrage > E-mails* (ou `PUT /api/mail/config`) : serveur `mailpit`, port `1025`, sécurité *aucune*, expéditeur `kikan@exemple.test`, liste `informatique@exemple.test`, rappels cochés, puis déclencher un cycle manuel (*Exécuter maintenant*, soit `POST /api/mail/executer` avec le corps `{"rappels": true, "rapport": false}` : sans corps l'API répond `422`). Ouvrir l'interface web de Mailpit (`http://mailpit:8025` depuis le conteneur Playwright), sélectionner le message `[Kikan] Rappels : ...` (onglet *Text*) et capturer la fenêtre `1440x900` à l'échelle 1 (interface de Mailpit en anglais, non traduite).
4. **Relecture visuelle et nettoyage** : vérifier chaque PNG (lisibilité, cohérence visuelle, aucune donnée réelle, ni nom d'hôte interne ou adresse hors `@exemple.test` en bordure de fenêtre) avant toute copie dans `docs/captures/`, puis détruire le conteneur Mailpit (`docker rm -f <prefixe>-mailpit`) et la pile jetable volumes compris (`docker compose -p <prefixe> down -v`, puis `docker network rm <prefixe>_default` si le réseau subsiste).
