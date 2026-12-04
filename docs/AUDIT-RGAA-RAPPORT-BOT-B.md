# Audit RGAA 4.1.2 - rapport de la part « bot », tâche B (thèmes 7 à 10)

> Lot P4c, issue [#166](https://github.com/GabrielFotoPoto/kikan-asset-tracker/issues/166), niveau T0 (documentation seule, aucun
> code applicatif modifié, **aucun défaut corrigé** : les correctifs relèvent du lot P5).
> Périmètre : **thèmes 7 à 10 uniquement** (Scripts, Éléments obligatoires, Structure de l'information, Présentation de l'information,
> soit 33 critères). Les thèmes 1 à 6 (tâche A) et 11 à 13 (tâche C) sont dans leurs rapports ; la consolidation est faite à part.
> Protocole : [AUDIT-RGAA-PROTOCOLE.md](AUDIT-RGAA-PROTOCOLE.md). Modèle : [AUDIT-RGAA-RAPPORT-MODELE.md](AUDIT-RGAA-RAPPORT-MODELE.md).
> **Ce rapport ne déclare pas l'application conforme** : l'état de [ACCESSIBILITE.md](ACCESSIBILITE.md) (non conforme, audit humain
> non réalisé) reste inchangé.

## 1. Identification

| Champ | Valeur |
|---|---|
| Version auditée | Kikan 0.12.0, base `main` au commit `6780534` (2026-12-04) ; le lot P4a (`0f45334`, zoom 200 % et espacements) est dans cette base |
| Auditeur | bot Claude (Sonnet 5.5), tâche B ; aucun humain n'a encore relu |
| Date | 2026-12-04 |
| Environnement | pile Docker jetable préfixe `kikaudb` (ports 3381 / 3744 / 8384), jeu de démonstration fictif `DEMO-*` (`scripts/demo.sh charger`), détruite en fin de session (`docker compose -p kikaudb down -v`) ; ni `kikan`, ni `kiktest`, ni la pile d'un autre bot touchées |
| Outils | Playwright 1.65.1 (image figée de `tests/e2e/run_e2e.sh`, Chromium), axe-core 4.14.0 avec les jeux `wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa` **et `best-practice`**, Nu Html Checker (`ghcr.io/validator/validator:latest`, tiré le 2026-12-04) sur le DOM rendu, sondes Playwright jetables (§8) |
| Échantillon | les **151 écrans distincts** du catalogue `tests/e2e/accessibilite/ecrans.js` (154 entrées, 3 doublons de nom), en clair **et** en sombre : écrans, largeurs 390 et 320 px, modales, feuilles, portail salarié, états simulés fictifs. Les 24 écrans E1 à E24 du protocole y sont présents sauf E11 (hors catalogue) et E8 en mode confirmation (réglage serveur non basculé). |
| Largeurs et états | 1440 px (base), 640 px CSS (= zoom 200 % sur 1280 px), 320 px, 320 x 256 px ; taille de police racine à 200 % ; feuille d'espacements WCAG 1.4.12 de la section 5.3 du protocole |

## 2. Synthèse de la tâche B

33 critères.

| Thème | Critères | Conforme | Non conforme | Non applicable | À vérifier par un humain |
|---|---|---|---|---|---|
| 7 Scripts | 5 | 0 | 2 (7.3, 7.4) | 0 | 3 (7.1, 7.2, 7.5) |
| 8 Éléments obligatoires | 10 | 6 (8.1, 8.3, 8.4, 8.5, 8.7, 8.9) | 2 (8.2, 8.6) | 2 (8.8, 8.10) | 0 |
| 9 Structure | 4 | 2 (9.1, 9.2) | 1 (9.3) | 1 (9.4) | 0 |
| 10 Présentation | 14 | 6 (10.1, 10.2, 10.4, 10.7, 10.8, 10.12) | 2 (10.6, 10.11) | 1 (10.14) | 5 (10.3, 10.5, 10.9, 10.10, 10.13) |
| **Total** | **33** | **14** | **7** | **4** | **8** |

- **Couverture bot** : les 33 critères ont été examinés (0 « non testé »). 25 reçoivent un verdict ferme ; 8 restent à l'humain
  (écoute réelle, jugement de pertinence, ordre de lecture ressenti, méthode de lecture du 10.5), chacun avec la question précise (§6).
- **Taux sur critères applicables tranchés** : 14 conformes / (14 + 7 non conformes) = 67 %. À lire avec prudence : 8 critères
  applicables ne sont pas tranchés, et le taux RGAA officiel se calcule sur l'ensemble des 106 critères de l'échantillon complet.
- **Défauts relevés : 9** (0 bloquant, 2 majeurs, 7 mineurs), liste priorisée au §4. Aucun n'était détecté par la suite
  automatique existante, qui reste verte (axe : 0 violation sur les règles WCAG ; ces sondes y ajoutent `best-practice` et le
  validateur HTML).
- **Réserve de portée** : « conforme » signifie ici « aucune non-conformité détectée par les tests exécutés listés au §3 sur
  l'échantillon ». Aucun lecteur d'écran réel n'a été utilisé (NVDA, VoiceOver, TalkBack : section 4 du protocole, humain).

## 3. Grille de résultats détaillée

Convention : `C` conforme, `NC` non conforme, `NA` non applicable, `H` à vérifier par un humain. « 151 écrans » = les 151 noms
distincts du catalogue, en clair et en sombre pour le DOM et le focus. Les nombres viennent des fichiers de sortie des sondes
(§8). Les défauts `D1` à `D9` sont décrits au §4.

### Thème 7 - Scripts

| Critère | Statut | Écrans | Preuve (sélecteur, résultat) | Commentaire |
|---|---|---|---|---|
| 7.1 | H | 151 écrans, onglets du Paramétrage, palette, modales | axe `best-practice` + `wcag*` : 0 violation ARIA sur 151 écrans ; onglets `[role=tab]` avec `aria-selected`, `aria-controls="themes-parametrage-panneau"`, `tabindex` itinérant, flèche droite déplace la sélection ; `<dialog>` natif avec nom ; palette `combobox` + `listbox` | Les rôles et états sont corrects. Reste à confirmer l'**écoute réelle** et le défaut **D1** (`aria-label` sur `span` : nom possiblement ignoré par un lecteur d'écran) |
| 7.2 | H | E8 et page sans JavaScript | contexte Playwright `javaScriptEnabled: false` sur `/` : `document.body.innerText` vide, 0 `<noscript>` | L'application est une SPA : sans JavaScript la page est vide, sans message de repli. L'alternative du canevas de signature (mode confirmation, réglage de l'instance) est à juger par un humain (§6, Q1) |
| 7.3 | NC | E8 (signature), autres écrans conformes | `frontend/src/components/SignaturePad.jsx:120-125` : `onPointerDown`, `onContextMenu`, aucun gestionnaire clavier ; listes : `ArrowDown` / `ArrowUp` / `j` / `k` / `Home` / `End` déplacent la ligne, `Entrée` ouvre la fiche (`/utilisateurs`, `/materiel`, `/comptes`, `/tickets`, 4 écrans sur 4 testés) ; onglets, palette, modales : au clavier (suite `clavier` existante) | Défaut **D2** : le canevas de signature manuscrite n'est utilisable qu'au pointage ; l'alternative (mode confirmation) est un réglage serveur, pas un choix de l'utilisateur |
| 7.4 | NC | `/acces` | sélecteur `main select[aria-label^="Période de revue"]` : un changement de valeur ouvre un `<dialog>` de confirmation (`confirm-titre`) et déplace le focus sur « Annuler » ; les autres `select` testés (`/utilisateurs`, `/materiel`, `/tickets`, `/journal`, `/statistiques`, `/besoins`, `/remises`, `/parametres?onglet=tickets`) : aucune fenêtre, aucun changement de titre, 0 `popup` | Défaut **D3**. Aucune ouverture de fenêtre ni navigation sur focus (6148 arrêts de tabulation en clair : 0 changement d'adresse, 0 boîte ouverte par le focus) |
| 7.5 | H | connexion, `/utilisateurs`, palette, Paramétrage | erreur de connexion injectée dans `[role=alert]` (« Identifiant ou mot de passe incorrect. ») ; filtre de liste : `[role=status]` « 2 résultats sur 52 salariés » puis « 0 résultat » ; palette : `[role=status]` « 3 résultats, flèches haut et bas pour parcourir » ; carte du Paramétrage : `[role=status]` passe de « Enregistré » à « Modifications non enregistrées » ; notifications : conteneurs `role="status"` et `role="alert"` permanents (`Notifications.jsx`) | Mécanisme technique correct (régions dynamiques présentes avant le message). **Non capturé** : l'annonce après l'enregistrement d'une carte (0 mutation vue, cause non élucidée, voir §6 Q3) et le formulaire « Mot de passe oublié ». Restitution réelle : humain |

### Thème 8 - Éléments obligatoires

| Critère | Statut | Écrans | Preuve | Commentaire |
|---|---|---|---|---|
| 8.1 | C | 151 | `document.doctype` = `html`, `compatMode` = `CSS1Compat` sur 151 écrans, clair et sombre | |
| 8.2 | NC | 129 écrans sur 151 | Nu Html Checker sur le HTML rendu (`page.content()`) de 151 écrans : **844 erreurs**, dont 770 (129 écrans) « `aria-label` interdit sur `span` » ; 12 (2 écrans) `label` avec plusieurs contrôles ; 3 `select required` dont la première option n'est pas vide ; 59 `pathLength` sur `circle` = **faux positif** (SVG 2 valide, validateur en SVG 1.1) | Défauts **D1**, **D8**, **D9**. Validation du DOM rendu (l'application est une SPA : la source servie est un squelette) |
| 8.3 | C | 151 | `html[lang="fr"]` sur 151 écrans, clair et sombre | |
| 8.4 | C | 151 | `lang="fr"` valide ; l'interface est entièrement en français (aucune phrase anglaise dans le texte visible des 151 écrans, recherche de mots-outils anglais) | |
| 8.5 | C | 151 | `document.title` non vide sur 151 écrans, 34 titres distincts (un par route), tous suffixés « - Kikan » | |
| 8.6 | NC | `confirmations-introuvable` | titre « Confirmation - Kikan » pour une page dont le `h1` est « Page introuvable » (l'écran `404` a bien « Page introuvable - Kikan ») | Défaut **D4**. Autres écarts relevés, non classés en défaut : titre « Salariés » / `h1` « Utilisateurs » (`/utilisateurs`), « Accès et revues » / « Accès applicatifs », « Import » / « Import CSV », « Matériel » / « Renouvellements » (sous-vues) : à trancher par l'humain (§6, Q4) |
| 8.7 | C | 151 | 0 attribut `lang` interne ; 0 phrase en langue étrangère ; seuls des noms propres (Microsoft, Entra, GLPI) dans le texte | Contenus saisis par les utilisateurs non couverts (données fictives) |
| 8.8 | NA | 151 | 0 changement de langue dans l'échantillon (0 `[lang]` autre que la racine) | |
| 8.9 | C | 151 | 0 `style=`, 0 `<style>`, 0 `font`, `center`, `big`, `tt`, `strike`, `u`, 0 attribut de présentation (`align`, `bgcolor`...), 0 `<br>`, 0 tableau de mise en forme (`role="presentation"`) ; `<b>` et `<i>` valides en HTML5, 4 écrans (`Kikan`, `compte.provisoire`, exemples « Normal, Pro, XL ») | Observation : `<i>` sert à mettre des exemples en italique (`ThemeReferentiels.jsx:173`), `<em>` serait plus parlant : non classé en défaut |
| 8.10 | NA | 151 | 0 caractère de script droite-à-gauche dans le texte des 151 écrans ; valeurs libres isolées par `<bdi dir="auto">` (`confirmations-carte`) | Précaution déjà prise ; rien à signaler |

### Thème 9 - Structure de l'information

| Critère | Statut | Écrans | Preuve | Commentaire |
|---|---|---|---|---|
| 9.1 | C | 151 | un seul `h1` sur 151 écrans, aucun saut de niveau, 0 titre vide | Pertinence des intitulés : relecture humaine conseillée |
| 9.2 | C | 151 | exactement un `<main>` par écran ; `<header>` et `<nav aria-label="Navigation principale">` sur les écrans connectés ; 0 `nav` sans nom ; axe `best-practice` : seule règle levée `landmark-unique` (13 écrans, gravité moyenne) | Observation **O4** : plusieurs régions de même nom accessible (ex. `section[aria-labelledby="titre-catalogue"]` de `Acces.jsx:253`). Pas de `<footer>` : sans objet |
| 9.3 | NC | écrans connectés | `nav[aria-label="Navigation principale"]` : liens `a` et `div.k-section-items` sans `ul`/`li` (`NavPrincipale.jsx`) ; 0 `ul` à enfants invalides, 0 fausse liste détectée dans le texte | Défaut **D5**. Sans feuille de styles les entrées de menu se suivent sans séparation (« matériel4besoins4remises... ») |
| 9.4 | NA | 151 | 0 `blockquote`, `q`, `cite` ; les guillemets français ne servent qu'à nommer des valeurs (« Globale », « admin »), pas à citer | |

### Thème 10 - Présentation de l'information

| Critère | Statut | Écrans | Preuve | Commentaire |
|---|---|---|---|---|
| 10.1 | C | 151 | 0 attribut `style`, 0 `<style>`, 0 attribut de présentation dans le DOM rendu ; CSS dans des feuilles externes (test statique existant `accessibiliteStatique.test.js`) | |
| 10.2 | C | 17 écrans représentatifs | feuilles retirées du DOM (`link[rel=stylesheet]`, `style`, `adoptedStyleSheets`) : tous les mots du texte visible subsistent (les « mots perdus » ne sont que des mots collés par la perte des sauts de ligne) ; aucun `url()` hors polices dans les CSS ; contenu généré `::before` limité aux libellés des cartes empilées à 390 px et moins (28 écrans), déjà présents dans les `th` | |
| 10.3 | H | 17 écrans | l'ordre du DOM suit l'ordre visuel (lien d'évitement, menu, `main`, titres) | Ordre de lecture « HTML brut » ressenti : humain. Le menu sans liste (D5) y est le point faible (§6, Q5) |
| 10.4 | C | 151 | viewport 640 x 450 px CSS (= 200 % de zoom sur 1280 px) : 0 écran avec défilement horizontal de la page, 0 texte tronqué (`overflow` masqué ou `text-overflow`), 0 élément hors fenêtre ; taille de police racine à 200 % : 0 troncature, 1 écran avec défilement horizontal (`confirmations-a-valider-320px`, voir D7) | Mesure sur le DOM ; lisibilité visuelle sur captures : voir §6, Q6. Observation **O2** : `span.k-chiffre-n` (accueil, statistiques, prévisions) déborde de 4 px de sa hauteur fixe à 200 % (46 > 42 px), sans troncature |
| 10.5 | H | feuilles de style (823 règles) | 69 règles posent un fond sans couleur de texte, 110 posent une couleur de texte sans fond (ex. `.card`, `.login-wrap`, `.sigpad`) ; les couleurs de texte viennent de l'héritage de `body` et des jetons CSS | Le verdict dépend de la lecture de la règle (même sélecteur ou héritage admis) : à trancher par l'humain (§6, Q7). Aucun défaut de contraste associé (suite `contrastes` existante) |
| 10.6 | NC | `portail-mes-tickets`, `portail-390px-menu`, `support-portail-mes-tickets-320px`, `support-portail-feuille` | lien d'intitulé de ticket (ex. « Remplacement du chargeur USB-C ») : `text-decoration` sans soulignement, couleur `rgb(10, 88, 204)` contre `rgb(28, 28, 30)` autour, rapport calculé 2,66:1 (< 3:1), pas de graisse ni de bordure | Défaut **D6**. 16 autres liens dans du texte sont soulignés ; les boutons-liens `.k-btn` n'ont pas été comptés (leur nature est évidente) |
| 10.7 | C | 151 clair, 149 sombre | Tabulation réelle : 6148 arrêts en clair, 6108 en sombre ; 0 arrêt sans indicateur : contour `3px solid` (clair `rgb(10, 88, 204)`, sombre `rgb(6, 182, 212)`), `box-shadow` ou changement de fond ; pour 93 arrêts sans changement de style propre, comparaison de captures avant / après : 93 différentes, 0 identique ; 0 élément hors fenêtre au focus | Réserve : sur les champs `input[type=date]` (3 écrans), `:focus-visible` est faux et le contour est `none` : l'indicateur est celui du navigateur sur le segment ; son contraste et son épaisseur sont à confirmer visuellement (§6, Q8) |
| 10.8 | C | 151 | 0 élément focalisable dans un `aria-hidden="true"` ; les `aria-hidden` portent des icônes, `kbd`, anneaux de ratio, doublés de texte `.visually-hidden` (ex. « , 79 % ») ; 1 `[hidden]` | |
| 10.9 | H | écrans à badges et compteurs | badges d'état avec texte (« En départ »), mention `(imminent)` présente (protocole) | Le jugement « pas seulement par la forme, la taille ou la position » demande un parcours visuel humain (§6, Q9) |
| 10.10 | H | - | - | Pertinence de l'implémentation : jugement humain |
| 10.11 | NC | `confirmations-a-valider-320px`, `confirmations-a-valider-rempli` | viewport 320 px : `documentElement.scrollWidth` 441 > 320 ; 147 autres écrans sans défilement horizontal (149 mesurés) ; hauteur 256 px : sans objet (contenu à défilement vertical) | Défaut **D7** |
| 10.12 | C | 147 écrans mesurés | feuille WCAG 1.4.12 injectée (interligne 1,5, lettres 0,12 em, mots 0,16 em, paragraphes 2 em) : 0 nouvelle troncature, 0 nouveau chevauchement, 0 contrôle perdu | Observation **O1** : à 320 px avec ces espacements, 20 écrans ont un défilement horizontal de 328 à 381 px (boutons `.k-btn` en `white-space: nowrap`) ; ce cumul 1.4.10 + 1.4.12 n'est pas un échec du 10.12 mais mérite correction |
| 10.13 | H | 151 | aucune règle CSS qui révèle un contenu au survol ou au focus (analyse des 823 règles) ; seuls `title` natifs (« Trier par cette colonne ») ; survol de 25 contrôles de `/materiel` et des éléments de la courbe : aucun contenu ajouté | Restent les listes de suggestions ouvertes au focus : `Autocomplete.jsx:108` (`onFocus` ouvre la liste), `Palette.jsx:240` (§6, Q10) |
| 10.14 | NA | 151 | aucune règle `:hover` / `:focus` / `:focus-within` qui affiche un descendant (`display`, `visibility`, `opacity`, `height`, `transform`) dans les feuilles chargées | Le contenu `::before` des cartes empilées est statique et déjà dans les `th` |

## 4. Défauts priorisés (rien n'est corrigé ici)

Gravité : `bloquant` (empêche l'accès ou la fonction), `majeur` (gêne forte, contournement difficile), `mineur`.

| # | Critère | Écran / état | Gravité | Description | Correctif probable | Fichier |
|---|---|---|---|---|---|---|
| D1 | 8.2, 7.1 (à confirmer) | 129 écrans connectés (menu) | majeur | `<span class="k-nb-menu" aria-label="4 à traiter">4</span>` : l'attribut `aria-label` est interdit sur un `span` sans rôle (ARIA 1.2) ; 770 occurrences ; le nom est ignoré par certains lecteurs, le compteur est alors lu « 4 » sans contexte | Remplacer l'attribut par un texte masqué visuellement (`<span class="visually-hidden"> à traiter</span>`) ou donner `role="img"` | `frontend/src/components/NavPrincipale.jsx:68,83,103,117` |
| D2 | 7.3 | E8 signature manuscrite | majeur (bloquant tant que le mode manuscrite est obligatoire) | le canevas ne se pilote qu'au pointage (aucun gestionnaire clavier) ; l'alternative est un réglage serveur | proposer dans l'écran un choix « signer par simple confirmation » ou une saisie du nom au clavier ; documenter ; trancher avec le DPO (limite déjà connue d'`ACCESSIBILITE.md`) | `frontend/src/components/SignaturePad.jsx:120-127` |
| D3 | 7.4 | `/acces` | mineur | changer la valeur du `select` « Période de revue de <application> » ouvre une boîte de confirmation et déplace le focus, sans avertissement préalable | ajouter un bouton « Appliquer » ou prévenir dans l'aide du champ | `frontend/src/pages/Acces.jsx:216` (confirmation à la ligne 139) |
| D4 | 8.6 | `/confirmations/{id inexistant}` | mineur | le titre du document dit « Confirmation » alors que la page affiche « Page introuvable » | utiliser le titre « Page introuvable - Kikan » quand la page neutre s'affiche | `frontend/src/nav.js` (route `/confirmations`), `frontend/src/pages/Confirmation.jsx` |
| D5 | 9.3, 10.3 | écrans connectés | mineur | le menu principal est une suite de liens sans `ul`/`li` | `<ul>`/`<li>` dans `nav` et pour les sous-listes | `frontend/src/components/NavPrincipale.jsx` |
| D6 | 10.6 | portail salarié, « Mes tickets » | mineur | liens d'intitulés de tickets non soulignés, 2,66:1 contre le texte voisin | souligner les liens en ligne ou foncer la couleur au-delà de 3:1 | `frontend/src/pages/MesTickets.jsx`, `frontend/src/styles.css` |
| D7 | 10.11 | `/a-valider` à 320 px | mineur | `th > span.visually-hidden` (colonne « Action ») sort du conteneur défilant (conteneur sans `position: relative`) et fait défiler toute la page de 441 px | `position: relative` sur le conteneur du tableau, ou `overflow-x: clip` | `frontend/src/pages/AValider.jsx:82`, `frontend/src/styles.css` |
| D8 | 8.2 | Paramétrage > E-mails | mineur | `label.k-case-phrase` contient une case et un champ numérique (deux contrôles) | sortir le champ numérique de l'étiquette ou utiliser `aria-labelledby` | `frontend/src/pages/parametres/ThemeSupport.jsx:172-180` |
| D9 | 8.2 | parcours de départ (motif), portail (nature) | mineur | `select required` dont la première option n'est pas vide : « obligatoire » n'a aucun effet | option vide « Choisir... » en tête | `frontend/src/pages/DepartParcours.jsx:243`, `frontend/src/pages/MesTickets.jsx:152` |

Observations non classées en défaut (à arbitrer) : **O1** boutons `nowrap` qui débordent à 320 px avec espacements WCAG
(20 écrans) ; **O2** hauteur fixe de `span.k-chiffre-n` à 200 % ; **O3** page vide sans JavaScript, pas de `<noscript>` ;
**O4** `landmark-unique` (13 écrans, ex. `Acces.jsx:253`) ; **O5** les notifications de succès disparaissent seules après 6 s
(`Notifications.jsx`, `DUREE_MS`), à rapprocher du critère 13.1 de la tâche C.

## 5. Non applicables justifiés

| Critère | Justification | Vérification |
|---|---|---|
| 8.8 | aucun changement de langue dans le contenu : 0 `[lang]` interne sur 151 écrans, aucun texte étranger hors noms propres | sonde DOM, 2026-12-04 |
| 8.10 | aucun texte à sens de lecture inverse : 0 caractère RTL sur 151 écrans | sonde DOM, 2026-12-04 |
| 9.4 | aucune citation (`blockquote`, `q`, `cite`) ni texte cité | sonde DOM, 2026-12-04 |
| 10.14 | aucun contenu additionnel affiché par CSS seul au survol ou au focus | analyse de toutes les règles des feuilles chargées, 2026-12-04 |

## 6. Restant pour l'humain (questions précises et chemin pour les tester)

1. **7.2 / 7.3 (Q1)** : le mode confirmation de la signature (`KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE=false`, pile jetable distincte) est-il une alternative équivalente et accessible au canevas ? Chemin : E8, tout au clavier, avec NVDA + Firefox.
2. **7.1 (Q2)** : NVDA + Firefox et VoiceOver iOS lisent-ils « 4 à traiter » sur les compteurs du menu (D1) ? Chemin : connexion `informatique`, Tab dans le menu.
3. **7.5 (Q3)** : l'enregistrement d'une carte du Paramétrage (E13) annonce-t-il « Enregistré » ? Mon test n'a capturé aucune annonce (cause non élucidée : bouton non activé ou annonce inexistante). Rejouer aussi le formulaire « Mot de passe oublié » (E2) et les notifications de succès, avec le visionneur de parole NVDA.
4. **8.6 (Q4)** : les écarts de titre (« Salariés » / « Utilisateurs », « Accès et revues » / « Accès applicatifs », « Import » / « Import CSV ») rendent-ils le titre non pertinent ?
5. **10.3 (Q5)** : désactiver les styles (Firefox : Affichage > Style de page > Aucun style) sur E3, E4, E7, E10 : l'ordre et le sens restent-ils compréhensibles, menu compris ?
6. **10.4 (Q6)** : relire à 200 % de zoom (Ctrl +) les écrans E3, E4, E5, E9, E13, E21 : aucun texte illisible ? Aucune fonction perdue ?
7. **10.5 (Q7)** : accepter ou non qu'une couleur de texte héritée de `body` satisfasse la règle « fond et couleur déclarés ensemble » (69 règles de fond sans couleur, 110 de couleur sans fond).
8. **10.7 (Q8)** : l'indicateur de focus natif des champs date (feuille d'ajout de matériel, « Sorties et restitutions », « Besoins ») est-il visible et assez contrasté en clair et en sombre ?
9. **10.9 (Q9)** : parcours visuel des badges, pastilles et compteurs : aucune information portée par la seule forme, taille ou position ? Et **10.10** : l'implémentation est-elle pertinente ?
10. **10.13 (Q10)** : les suggestions ouvertes au focus (champ central de l'accueil, autocomplétion) se ferment-elles à `Échap` sans déplacer le focus, et restent-elles ouvertes au survol ?

## 7. Constats annexes pour les autres tâches

- Thème 3 (tâche A) : axe signale `color-contrast` en `incomplete` (gravité sérieuse) sur 99 écrans, principalement `.k-chevron` du menu (`aria-hidden`) : à rapprocher de 3.2.
- Thème 11 (tâche C) : D9 (`select required` sans option vide) concerne aussi le critère 11.10 (contrôle de saisie).
- Thème 13 (tâche C) : O5 (disparition des notifications après 6 s) concerne 13.1.

## 8. Méthode, reproductibilité et limites

- **Pile** : `kikaudb` (ports 3381 / 3744 / 8384), `docker compose` du dépôt avec fichier d'environnement jetable (secrets aléatoires, non versionnés), jeu `DEMO-*`.
- **Sondes** : fichiers Playwright jetables basés sur `tests/e2e/accessibilite/ecrans.js` et `tests/e2e/lib/page.js`, exécutés par un script dérivé de `tests/e2e/run_e2e.sh` (image Playwright figée, 4 conteneurs en parallèle, un par quart du catalogue). Elles **ne sont pas versionnées** dans cette PR (T0, documentation seule) ; elles pourront alimenter un lot P4a complémentaire. Les mesures reproduites : DOM (titres, repères, listes, styles, ARIA), tabulation réelle avec comparaison de styles et de captures, viewports 640 / 320 / 320 x 256, police racine à 200 %, injection de la feuille 1.4.12, retrait des feuilles de style, validation Nu Html Checker, scénarios de messages de statut avec `MutationObserver`.
- **Validateur HTML** : image `ghcr.io/validator/validator:latest` tirée le 2026-12-04 (tag mobile) ; version précise non relevée.
- **Non vérifié** : lecteurs d'écran réels (aucun) ; thème sombre pour le zoom, le reflow et les espacements (mesurés en clair seulement) ; mode confirmation de la signature ; PDF et XLSX (13.3, 13.4, lot P4b) ; contenus saisis par des utilisateurs ; 2 écrans en erreur de sonde au reflow et 4 aux espacements (rechargement de l'état simulé), soit 149 et 147 écrans mesurés sur 151.
- **Faux positifs écartés** : `pathLength` sur `circle` (validateur SVG 1.1) ; clics sur cellules de lignes à focus itinérant (`tr[tabindex]`, flèches et `Entrée` vérifiés) ; dialogue modal natif qui rend la tabulation au navigateur.
- **Données** : jeu fictif uniquement ; aucune capture, aucun identifiant, aucun secret dans ce rapport ; pile détruite (`docker compose -p kikaudb down -v`).
