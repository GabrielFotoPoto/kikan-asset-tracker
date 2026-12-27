# Accessibilité numérique (RGAA / WCAG)

Ce document présente l'état d'accessibilité de l'interface web de **Kikan**, le modèle de **déclaration d'accessibilité** inspiré du RGAA 4.1.2 (à compléter par chaque organisme qui déploie l'application), le détail des vérifications automatisées et manuelles, l'inventaire complet des écrans audités et les limites connues.

> **Périmètre retenu (décision de l'utilisateur du 2026-12-11).** Kikan garde le niveau d'accessibilité déjà atteint et le maintient par les contrôles automatiques décrits plus bas (audit axe-core bloquant en CI, tests de clavier, de contrastes et de refusion, contrôle PDF/UA par veraPDF). Il ne prévoit **pas** de démarche de mise en conformité complète au RGAA : ni audit manuel des 106 critères, ni campagne d'essais avec lecteurs d'écran, ni validation humaine supplémentaire des points listés comme non vérifiés. Ces points restent publiés comme **non vérifiés** ; ils ne sont ni planifiés ni un engagement de calendrier. Le statut déclaré ci-dessous (**non conforme**) n'est pas modifié par cette décision. Un organisme qui déploie Kikan et qui est soumis à l'obligation légale reste responsable de sa propre déclaration et de son propre audit.

---

## Déclaration d'accessibilité (modèle RGAA 4.1.2)

> **Note aux administrateurs déployant Kikan** : la déclaration réglementaire engage l'organisme qui publie et exploite le service auprès de ses agents ou salariés. Adaptez les champs entre crochets (`[Nom de l'organisme]`, `[URL de l'instance]`, `[Contact accessibilité]`) lors de la mise en service.

`[Nom de l'organisme]` s'engage à rendre son service de suivi du parc informatique et des remises signées (**Kikan**, accessible à l'adresse `[URL de l'instance]`) accessible conformément à l'article 47 de la loi n° 2005-102 du 11 février 2005.

### État de conformité

L'application **Kikan** est **non conforme** avec le référentiel général d'amélioration de l'accessibilité (**RGAA**, version 4.1.2), en l'absence d'un audit manuel complet portant sur l'ensemble des 106 critères du référentiel.

Un audit automatisé ne peut vérifier qu'environ un tiers des critères du RGAA / WCAG : même avec **zéro violation** détectée par les outils automatiques sur l'ensemble des écrans testés, aucune conformité partielle chiffrée ni conformité totale au RGAA n'est revendiquée tant qu'un audit humain complet avec technologies d'assistance n'a pas été réalisé.

**Essai humain partiel de la 0.13.0-rc.1 (consigné le 2026-12-05).** Une personne a exécuté les sections 1 à 6 de la fiche de test de la 0.13.0-rc.1 (clavier, lecteur d'écran, contrastes et thèmes, session, PDF balisés, horodatage) sur une pile de test, sous **Chromium seulement**, avec des données fictives ; résultat déclaré : OK à chaque section. Le lecteur d'écran employé (NVDA ou Narrateur) n'a pas été consigné ; les contrastes et thèmes ont été parcourus sur **5 écrans** (tableau de bord, tickets, matériel, paramétrage, journal). La version finale 0.13.0 a le même code que la 0.13.0-rc.1 (le commit de version ne modifie que le journal des changements), les résultats valent donc pour elle. La section « webhooks » de la fiche a été essayée de bout en bout avec un récepteur local seulement (ni n8n ni destinataire HTTPS) et n'a pas de critère RGAA associé. Effet sur le décompte, détaillé critère par critère dans [AUDIT-RGAA-SYNTHESE.md](AUDIT-RGAA-SYNTHESE.md) (section 1.6, avec le périmètre de chaque statut) : **douze critères** passent à « conforme, vérifié par un essai humain » : **7.1** (« à vérifier » jusque-là) et, **sur décision de l'utilisateur**, onze critères corrigés depuis la 0.12.0 (1.1, 1.8, 3.2, 3.3, 5.6, 5.7, 8.2, 9.3, 10.6, 11.11, 13.5), dont trois (5.6, 5.7, 8.2) couverts seulement indirectement par la fiche ; un défaut connu subsiste pour 8.2 (listes déroulantes obligatoires dont la première option n'est pas vide) et des réserves pour 1.1 (charte PDF sans couche texte, canevas de signature). Décompte sur 106 critères : 43 conformes, 15 non conformes, 28 non applicables et **20 non évalués par un humain**. Par décision de l'utilisateur (2026-12-04), les critères restant non évalués par un humain sont acceptés comme tels - conservés non évalués et jamais marqués conformes - sans changer le statut. Cet essai ne vaut ni audit complet ni conformité de toute l'application : **le statut reste « non conforme »** et aucun taux n'est publié.

### Résultats des tests techniques réalisés sur le logiciel

Les contrôles suivants sont intégrés au dépôt et exécutés automatiquement dans un navigateur réel (Chromium via Playwright) ainsi que par des tests unitaires :

1. **Audit automatisé axe-core (WCAG 2.0, 2.1 et 2.2 niveaux A et AA)** :
   - Jeux de règles actifs : `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa` (`tests/e2e/accessibilite/rapport.js`).
   - Périmètre : **182 écrans, fenêtres modales, panneaux et largeurs d'écran** (`1440 px`, `390 px`, `320 px`), testés chacun en **thème clair** et en **thème sombre** (**364 audits** au total) sur le jeu de démonstration fictif et des réponses d'API simulées fictives (`bash tests/e2e/run_e2e.sh --accessibilite`).
   - Résultat sur la version courante : **0 violation critique, 0 violation grave (`serious`), 0 violation modérée et 0 violation mineure** sur les 364 audits.
   - Seuil bloquant : `KIKAN_A11Y_BLOQUANT=critical,serious` par défaut en local et dans l'intégration continue (`.github/workflows/ci.yml`). Aucune règle axe-core n'est désactivée.
2. **Vérification mathématique des contrastes (`frontend/src/contrastes.test.js`)** :
   - Calcul du ratio de contraste WCAG 1.4.3 et 1.4.11 sur les jetons CSS des thèmes clair et sombre : texte courant et secondaire (`>= 4,5:1`), bordures de champs et composants d'interface (`>= 3:1`), pastilles d'état, bannières de notification et barres de répartition translucides (`color-mix`, mesurées dans le pire cas sur `--ink`).
   - Lot P5-g1 (défauts S21, S22, S23, S29, S30 de l'audit #166) : le test lit aussi les règles de `styles.css`. Texte indicatif des champs (`input::placeholder, textarea::placeholder`) en `--muted` opaque (le défaut du navigateur, `#757575`, ne donnait que 4,11:1 sur le fond sombre des champs : 4,61:1 en clair) ; flèche de tri inactive `.th-fleche` en `--muted` sans opacité (`>= 3:1`, contre 1,96:1 en clair et 2,49:1 en sombre avec `opacity: .45`) ; `.k-aide`, `.k-assist-sous` et `.k-btn-discret` mesurés **sur les valeurs calculées des jetons** (pas sur des pixels) : `>= 5,11:1` sur toutes leurs surfaces dans les deux thèmes, donc aucun jeton `--muted` relevé (le constat de l'audit sur pixels n'est pas confirmé) ; liens d'intitulé de « Mes tickets » soulignés par une règle CSS portée sur `a[href^="/mes-tickets/"]` (critère 10.6).
3. **Garde-fous statiques sur l'ensemble des composants JSX (`frontend/src/champsNommes.test.js`, `frontend/src/accessibiliteStatique.test.js`, `frontend/src/nav.test.js`)** :
   - Chaque champ de formulaire (`input`, `select`, `textarea`) possède un nom accessible (`<label>`, `htmlFor`, `aria-label` ou `aria-labelledby`), y compris dans les lignes de tableaux non peuplées lors d'un passage donné.
   - Aucun attribut `style=` en ligne dans tout `frontend/src/` (séparation stricte structure / présentation, aucun style ni script inline dans l'interface, ouvrant la voie au retrait de `'unsafe-inline'` de `style-src`).
   - Aucun en-tête de colonne `<th>` vide dans les tableaux.
   - Tous les écrans autonomes hors coque (`Login`, `ForcePassword`, `ResetPassword`, `SsoReturn`) exposent un repère principal `<main id="contenu">`.
   - Toutes les régions défilables en lecture seule (`.k-exemple`, `.confirm-list`, `.k-visionneuse`, `.k-texte-charte`, `.apercu-lot` et conteneurs `.k-defile` de tableaux non interactifs) sont atteignables et défilables au clavier (`tabIndex={0}` et `aria-label`).
   - Chaque route possède un titre de document (`document.title`) distinct et explicite (`<Écran> - Kikan`).
   - Aucun `aria-label` sur un `<span>` sans rôle (lot P5-b) et menu principal structuré en `<ul>`/`<li>` (`NavPrincipale.jsx`) : les pastilles de compteur portent un texte réellement présent dans le DOM, masqué visuellement.
4. **Tests navigateur de navigation au clavier et de gestion du focus (`tests/e2e/parcours/10-charte.spec.js`, `tests/e2e/parcours/17-accessibilite-clavier.spec.js` et parcours métier)** :
   - Lien d'évitement *Aller au contenu* en premier arrêt `Tab`, visible à la prise de focus et déplaçant le focus sur `<main id="contenu">`.
   - Palette de commande `Ctrl+K` (`role="combobox"`, `role="listbox"`, `aria-activedescendant`, annonce du nombre de résultats via `role="status"`).
   - Raccourcis clavier d'une seule lettre dans les listes (`j`, `k`, `e`, `r`) limités aux listes ayant le focus et désactivables dans *Mon compte* (conformité WCAG 2.1.4).
   - Fenêtres modales natives `<dialog>` (`Feuille`, `ConfirmDialog`, `DialogueSuppression`, `DemandePoste`), inspecteur latéral (`PanneauDetail`) et menu mobile (`390 px`) : fermeture par `Échap` (y compris pour une sous-modale imbriquée sans fermer la feuille parente) et restitution du focus au bouton déclencheur.
   - Refusion responsive jusqu'à `320 px` de large (WCAG 1.4.10) sans défilement horizontal de la page : bascule des tableaux principaux en cartes empilées (`.k-empilable`). Les en-têtes de colonne ne sont plus retirés de l'arbre d'accessibilité : le `<thead>` est masqué visuellement (`position: absolute` + `clip`), redevient visible tant qu'un bouton de tri a le focus au clavier, et le titre de colonne répété devant chaque valeur (`::before`) porte un texte de remplacement vide (`content: attr(data-titre) / ""`) pour ne pas être lu en double ; les `<th>` triables portent `scope="col"` (RGAA 5.6 et 5.7, vérifié sous Chromium seulement, `tests/e2e/parcours/20-tableaux-empiles.spec.js`).
   - Erreur de validation 422 (lot P5-c, RGAA 11.11) : le message est une phrase en français qui nomme le champ en erreur quand il est identifiable (sans JSON brut ni préfixe « Value error », et sans jamais réafficher la valeur saisie), annoncé par `role="alert"`, et le focus est posé sur le premier champ en erreur, sinon sur le message (`tests/e2e/parcours/17-accessibilite-clavier.spec.js`, `frontend/src/erreursApi.test.js`).
   - Lot P5-g2, retour du focus (RGAA 12.8) : à la fermeture des confirmations en lot (matériel : supprimer et réformer ; salariés), le focus revient au bouton qui les a ouvertes (test clavier).
   - Lot P5-g2, pointeur annulable (RGAA 13.11) : dans la saisie assistée, la suggestion n'est choisie qu'au relâchement ; relâcher hors de la ligne annule.
   - Lot P5-g2, changement de contexte (RGAA 7.4) : changer la liste « Période de revue » n'ouvre plus rien, le bouton « Appliquer » ouvre la confirmation.
   - Lot P5-g2, regroupements (RGAA 11.8) : le matériel proposé à la création d'un ticket (écran Tickets et portail) est groupé par type (`optgroup`), avec les mêmes options.
   - Lot P5-g2, régions (observation O4) : sur les écrans accès, arrivée, chartes, imports, revue et statistiques, la section et son tableau ne portent plus le même nom.
5. **Mesures automatisées du zoom 200 % et des espacements 1.4.12 sur les états transitoires (lot P4a, WCAG 1.4.4 et 1.4.12)** :
   - Zoom 200 % émulé par une fenêtre de `640 x 450` px CSS (équivalent `1280 x 900` px à 200 %), et espacements WCAG 1.4.12 injectés par une feuille de style de test (`CSS_ESPACEMENTS_1412` dans `tests/e2e/accessibilite/rapport.js`), appliqués à trois états transitoires - feuille « Ajouter un salarié », carte de confirmation, erreur de connexion - chacun en **thème clair et sombre** (`tests/e2e/parcours/17-accessibilite-clavier.spec.js`).
   - Contrôles mesurés : aucun défilement horizontal de la page, aucun texte tronqué, la feuille reste contenue dans la fenêtre et se ferme par `Échap` avec restitution du focus, l’alerte d’erreur reste visible, les mentions clés de la carte restent présentes.
   - À `320 px`, avec et sans les espacements 1.4.12, `/a-valider` et six écrans de liste (matériel, salariés, tickets, besoins, journal, compte) ne défilent pas horizontalement, en clair et en sombre (`17-accessibilite-clavier.spec.js`, lot P5-g1) : le conteneur défilant `.k-defile` est positionné (le texte masqué des en-têtes ne s'échappe plus) et, jusqu'à `480 px`, les boutons `.k-btn` peuvent passer à la ligne.
   - Ces mesures ne remplacent pas la vérification humaine de lisibilité et de pertinence (protocole d’audit, section 5).

---

## Contenus non accessibles, limites connues et ce qui n'est pas vérifié

Par transparence, voici la liste précise de ce qui **n'est pas vérifié** à ce stade et des limites connues :

### 1. Ce qui n'a pas été vérifié

- **Tests manuels avec lecteurs d'écran (réalisés en partie, lecteur non consigné)** : seul l'essai humain partiel décrit plus haut a eu lieu (fiche de la 0.13.0-rc.1, Chromium, NVDA ou Narrateur sans précision). L'application **n'a pas été testée manuellement** avec JAWS, VoiceOver, Orca ou TalkBack, ni sous Firefox ou Safari. Le comportement réel de lecture vocale et braille (restitution des tableaux empilés sur mobile, y compris le texte de remplacement vide du `::before` et le bandeau d'en-têtes masqué, non vérifiés sous VoiceOver / Safari ; enchaînement des annonces `role="status"` / `role="alert"`, lecture des cartes de confirmation) n'est pas validé avec ces outils, et aucune validation n'est prévue (voir le périmètre retenu en tête de ce document).
- **Audit manuel complet des 106 critères RGAA 4.1.2 (non réalisé)** : la pertinence contextuelle de chaque intitulé, l'ordre de lecture complet dans tous les scénarios métier complexes, la lisibilité humaine au zoom 200 % et avec les espacements personnalisés (WCAG 1.4.4 et 1.4.12) sur chaque état transitoire (depuis le lot P4a, seuls trois états transitoires sont mesurés automatiquement : feuille, carte de confirmation, erreur de connexion ; la vérification visuelle humaine n’a pas été faite) et les tests utilisateurs en situation de handicap n'ont pas fait l'objet d'une campagne formelle. **Audit manuel : protocole disponible, non exécuté et non planifié (décision du 2026-12-11).** Le protocole d'exécution est disponible : [AUDIT-RGAA-PROTOCOLE.md](AUDIT-RGAA-PROTOCOLE.md) (grille des 106 critères avec couverture automatique vérifiée, échantillon d'écrans et de parcours, scénarios NVDA / VoiceOver / TalkBack, checklist zoom 200 % / reflow 320 px / espacements 1.4.12, mode d'emploi sur pile jetable) ; rapport vierge et modèle de déclaration : [AUDIT-RGAA-RAPPORT-MODELE.md](AUDIT-RGAA-RAPPORT-MODELE.md) ; processus : [processus/audit-rgaa-01-protocole.drawio](processus/audit-rgaa-01-protocole.drawio). Aucun résultat d'audit n'est prérempli ; tous les statuts sont vierges (l'essai humain partiel de la 0.13.0-rc.1 est consigné à part, dans la synthèse). Les trois rapports d'audit réalisés par des bots (sans lecteur d'écran réel) sont consolidés, avec le plan de correctifs P5 et la fiche de ce qui reste à l'humain, dans [AUDIT-RGAA-SYNTHESE.md](AUDIT-RGAA-SYNTHESE.md) : cela ne change pas l'état de conformité déclaré ci-dessus (non conforme).
- **Texte de la charte (RGAA 1.1 et 1.8, lot P5-1)** : mesuré avec Playwright et l'arbre d'accessibilité de Chromium (PDF et Word fictifs), puis ouvert au clavier et lu lors de l'essai humain partiel de la 0.13.0-rc.1 (page de signature de remise, lecteur d'écran non consigné, charte fictive) ; l'ordre de lecture des tableaux et des colonnes d'un document Word complexe, et les chartes réelles de l'organisation, ne sont pas vérifiés.
- **Documents PDF et classeurs Excel générés (audit humain incomplet)** : les PDF de remise, d'échange, de restitution (y compris avec charte annexée, avant scellement PAdES, lot P5-5b) et les quatre PDF de rapports (détentions, prévisions, statistiques, revue des droits d'accès, lot P5-6a) sont **balisés PDF/UA-1** (langue `fr-FR`, titre affiché, structure de titres et de tableaux). Leur balisage est vérifié automatiquement par `pytest` (pypdf) et en CI par `veraPDF --flavour ua1` sur neuf échantillons fictifs `DEMO-*` (`.github/workflows/ci.yml`, étape `PDF/UA-1 (veraPDF)` : remise, échange, restitution, remise avec charte annexée, remise annexée scellée et les quatre rapports). Ce contrôle machine ne vaut pas déclaration de conformité PDF/UA complète : seuls les PDF fictifs de remise, d'échange et de restitution ont fait l'objet d'un essai humain partiel sur la 0.13.0-rc.1 (pas les quatre PDF de rapports ni les PDF déjà scellés avant le lot P5-5b). Les exports `.xlsx` produits par `build_table` (`backend/app/xlsx_io.py`, lot P5-6b) comportent un objet tableau Excel (filtre intégré), un titre et la langue `fr-FR` du classeur ; en revanche, aucun contrôle automatique d'accessibilité ne tourne sur les classeurs, les en-têtes restent sans accents (compatibilité) et les classeurs `.xlsx` restent non audités par un humain. Les informations correspondantes (matériel remis, salarié, dates, accès, statistiques) restent consultables directement dans les écrans HTML de Kikan.
- **Fournisseurs d'identité externes (hors périmètre applicatif)** : lorsque l'authentification unique Microsoft 365 / Entra ID est activée, les pages de connexion hébergées par Microsoft relèvent de l'éditeur tiers et du paramétrage du tenant de l'organisation.

### 2. Limite fonctionnelle connue et alternative intégrée

- **Signature manuscrite sur canevas (`frontend/src/components/SignaturePad.jsx`, écran `/signer/{token}`)** :
  - *Limite* : le tracé d'une signature manuscrite dans l'élément `<canvas>` nécessite un pointeur (souris, pavé tactile, stylet ou écran tactile) et n'est pas réalisable au seul clavier (WCAG 2.1.1).
  - *Alternative intégrée* : l'administrateur peut définir `KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE=false` dans la configuration du serveur (`.env` ; valeur par défaut `true`, rien n'est affaibli tant que ce réglage n'est pas modifié volontairement). Dans ce mode, la signature manuscrite devient facultative et la validation de la remise s'effectue entièrement au clavier par la case d'engagement et le bouton de validation (méthode « confirmation », **moins probante** qu'une signature manuscrite ; l'écran de fin le précise : « simple confirmation, sans signature manuscrite »). Le PDF reste scellé cryptographiquement (PAdES). Choisir ce réglage relève de l'organisme et de son DPO, qui apprécient la valeur probante requise. En présence physique au guichet informatique, l'agent peut également assister le salarié ou recueillir une signature papier archivée selon la procédure interne.

- **Charte PDF sans couche texte (dérogation assumée, lot P5-1)** : le texte de la charte est extrait du PDF déposé ; un PDF numérisé (image seule) ou dont la police est mal encodée n'a pas de texte lisible (statut `absent`, `partiel` ou `illisible`). Il n'y a pas de reconnaissance de caractères (dépendance lourde, fidélité non garantie). L'interface le dit à la place du texte et la page de dépôt prévient la personne qui dépose, sans bloquer le dépôt : « Ce PDF ne contient pas de texte sélectionnable : une personne qui utilise un lecteur d'écran ne pourra pas le lire. Déposez de préférence un export PDF depuis Word, ou un fichier Markdown. » Le critère 1.1 reste à qualifier pour ces documents.

### 3. Éléments signalés « à vérifier » (`incomplete`) par axe-core (aucune dérogation de règle)

Aucune règle d'axe-core n'est désactivée ni ignorée. Deux vérifications que l'outil ne peut pas trancher seul apparaissent dans la rubrique `incomplete` du rapport brut et ont été contrôlées séparément :

| Règle axe-core | Écrans concernés | Raison du statut `incomplete` et vérification effectuée |
|---|---|---|
| `color-contrast` | Barres translucides (`.k-laterale`, `.k-outils`) et halos radiaux décoratifs (`--halo` sur la connexion et l'en-tête du tableau de bord) | Axe-core ne résout pas la couleur effective issue d'une superposition translucide ou d'un `radial-gradient` ; les ratios minimaux sont vérifiés mathématiquement par `frontend/src/contrastes.test.js` (`>= 4,5:1` pour le texte sur le pire fond sous les barres translucides et sur les halos cyan/orange composés sur `--bg`, `>= 3:1` pour les bordures et composants, en clair comme en Nuit). |
| `color-contrast` | *Signature d'une remise* (`cycle-signature`, `.sigpad-hint`) | Le filigrane centré sur le canevas vierge est purement décoratif (`aria-hidden="true"`, non lu par les technologies d'assistance) et répète l'étiquette visible ainsi que l'état textuel situés immédiatement au-dessus du cadre. |

### 4. Dérogations assumées (non-conformités connues et justifiées, décidées le 2026-12-04)

Ces dérogations ne sont pas des conformités : les critères concernés **restent comptés non conformes, ou à vérifier**, dans l'état de conformité ci-dessus et dans la déclaration publiée par l'organisme. Elles sont écrites pour que l'écart soit connu et justifié, pas pour le retirer du bilan.

#### 4.1 Infobulles `title` natives (critère 12.11 **non conforme**, critère 10.13 **à vérifier**)

- *Limite* : une infobulle d'attribut `title` ne s'affiche qu'au survol de la souris ; elle n'est pas atteignable au clavier et n'est pas restituée de façon fiable par les technologies d'assistance.
- *Justification* : l'infobulle ne porte qu'un complément (aide à l'usage, par exemple « Trier par cette colonne », ou le sens d'une colonne) ; le même contrôle garde son nom accessible et son libellé visible ; aucune fonction ne dépend de l'infobulle.
- *Condition tenue (lot P5-15)* : aucune information essentielle ne tient seulement dans un `title`. Les quatre informations qui l'étaient sont désormais affichées en texte visible : aide d'usage et de mode du tableau des jetons (`ParametresJetons.jsx`), libellé complet d'un droit sous son libellé court dans « Personnaliser » (`AssistantNouveauJeton.jsx`), sens de la colonne « Dernière activité Kikan » (`Users.jsx`). Les infobulles sont conservées en complément et aucun composant d'infobulle n'a été créé.

*Liste des attributs `title` porteurs d'information dans le frontend (relevé du 2026-12-04)*

| Fichier:ligne | Élément | Information portée | Classement | Suite donnée |
|---|---|---|---|---|
| `components/charte/Tableau.jsx:115` | en-tête `<th>` non triable | aide de colonne (`c.infoBulle`) | complément d'usage | conservé |
| `components/ThTri.jsx:29` | en-tête `<th>` triable | même aide de colonne | complément d'usage | conservé |
| `components/ThTri.jsx:31` | bouton de tri de l'en-tête | « Trier par cette colonne » et sens du tri courant ; le nom accessible du bouton est le libellé de la colonne | complément d'usage | conservé |
| `pages/Users.jsx:365` | valeur de la colonne « Dernière activité Kikan » | date du dernier événement, sans contenu | information essentielle | rendue visible au-dessus du tableau, `title` conservé |
| `pages/ParametresJetons.jsx:196` | badge d'usage d'un jeton | assistant : validation humaine de chaque écriture ; outil : écriture directe | information essentielle | rendue visible en légende du tableau, `title` conservé |
| `pages/ParametresJetons.jsx:229` | badge de mode d'un jeton | strict : une valeur absente des listes est refusée ; souple : elle est ajoutée | information essentielle | rendue visible en légende du tableau, `title` conservé |
| `pages/AssistantNouveauJeton.jsx:383` | case d'un droit, dans « Personnaliser » | libellé complet du droit (sensibilité, journalisation, portée) | information essentielle | rendu visible sous le libellé court, `title` conservé |

Sept attributs examinés, quatre informations rendues visibles sur trois écrans. Les numéros de ligne datent du 2026-12-04 ; `frontend/src/infobulles.test.js` fige la liste par fichier et par élément, donc un nouvel attribut `title` fait échouer la chaîne d'intégration tant qu'il n'est pas classé ici.

#### 4.2 Canevas de signature manuscrite (`SignaturePad.jsx`, `/signer/{token}`, `/signer/remise/{id}`) non pilotable au clavier

- *Limite* : décrite en section 2 (le tracé au canevas demande un pointeur).
- *Critères* : 7.3 **reste non conforme** (défaut S04) ; 1.1 **à confirmer** et 13.10 **à vérifier** restent comme dans la synthèse de l'audit.
- *Décision (utilisateur, 2026-12-04)* : aucun développement ; le canevas ne sera pas rendu pilotable au clavier (lot P5-4 abandonné).
- *Justification, reprise mot pour mot* : « la signature manuscrite a déjà une alternative clavier validée par le DPO (confirmation, décision du 02/12/2026) ».

---

## Fonctionnalités d'accessibilité disponibles dans l'interface

- **Lien d'évitement** : *Aller au contenu* en tête de document sur les coques informatique/RH/lecture et portail salarié, conduisant directement à `<main id="contenu">`.
- **Thèmes clair, Nuit et système** : respect automatique de `prefers-color-scheme`, avec sélecteur explicite (*Système*, *Clair*, *Nuit*) dans *Mon compte*.
- **Réduction des animations** : respect de `@media (prefers-reduced-motion: reduce)` dans `frontend/src/styles.css` (animations et transitions désactivées).
- **Raccourcis clavier maîtrisables** : palette `Ctrl+K` (`Cmd+K` sur macOS), validation de formulaire par `Ctrl+Entrée`, fermeture par `Échap`, et interrupteur dans *Mon compte* permettant de désactiver les raccourcis d'une seule lettre dans les listes.
- **Texte de la charte lisible (RGAA 1.1 et 1.8)** : sous les pages en images, un bloc natif `<details>` « Texte de la charte (aide à la lecture) » (Entrée ou Espace pour l'ouvrir, annonce réduit ou développé) donne le texte du PDF de la charte, page par page, dans des zones nommées et atteignables au clavier. Le texte n'est demandé qu'à la première ouverture ; le nom des images renvoie vers lui une fois chargé. C'est une **aide à la lecture** : le document signé est le PDF de la charte (empreinte SHA-256), qui fait foi en cas de différence. Limites connues : l'ordre de lecture des tableaux et des colonnes est celui du PDF (le Word est converti en PDF sans balisage, voir le lot P5-5a) ; la couche texte d'un PDF peut différer de ce qu'on voit (police mal encodée, scan reconnu, **texte masqué ou blanc sur blanc dans la zone visible, que l'extraction ne détecte pas** : seul le texte hors du cadre de recadrage de la page est écarté) ; les pages sans couche texte n'ont pas de texte (le dépôt avertit). Constat de départ : [docs/AUDIT-RGAA-CONSTAT-D1.md](AUDIT-RGAA-CONSTAT-D1.md). Test : `tests/e2e/parcours/20-charte-texte.spec.js`.
- **Non-dépendance à la couleur seule** : liens autonomes soulignés, états des badges, des notes internes IT, des refus d'audit (**Alerte**) et des comptes à rebours imminents (`(imminent)` sous 60 secondes) systématiquement accompagnés d'un libellé textuel explicite.
- **Avertissement avant la fin de session (critère 13.1, défaut S07)** : environ 2 minutes avant la fin, une boîte `role="alertdialog"` nommée et décrite s'ouvre, le focus va sur *Prolonger la session* (second bouton *Se déconnecter*), `Échap` la ferme sans rien prolonger, la page n'est pas rechargée (les saisies en cours sont conservées). La session ne se prolonge que sur ce clic, au plus 12 h au total depuis la connexion ; plafond proche ou atteint, la boîte n'offre plus la prolongation et dit « Votre session se termine à HH:MM, enregistrez votre travail ». À l'échéance, retour à la connexion avec « Session expirée, reconnectez-vous. ». Le temps restant est fourni par le serveur (`GET /auth/session`) ; avec deux onglets, la prolongation faite dans l'un referme la boîte de l'autre. **Statut de conformité inchangé** : la limite de 12 h ne répond pas à la lettre du test 13.1.4 (« au moins 20 h ») ; la possibilité de prolonger est livrée, le critère 13.1 reste à qualifier par l'auditeur humain (l'avertissement et la prolongation ont été essayés par une personne au clavier lors de l'essai de la 0.13.0-rc.1, Chromium seul, sans lecteur d'écran consigné pour cette étape). Captures : `docs/captures/session-fin-avertissement.png` et `session-fin-avertissement-nuit.png`.
- **Tailles de cibles** : hauteur minimale de `40 px` à la souris et `44 px` sur écran tactile (`@media (pointer: coarse)`), mode tablette dédié sur l'écran de signature (`56 px`).
- **Journal d'audit lisible (critère 13.5)** : la colonne « Détail » du journal (`/journal`) reformate à l'affichage les chaînes techniques en phrases lisibles (`nouveau->en_cours` devient « de nouveau à en cours », `cle=valeur` devient « clé : valeur ») ; une chaîne non reconnue s'affiche telle quelle et le format stocké, la chaîne d'audit (`audit_chaine`) et l'export restent inchangés (`frontend/src/formatAudit.js`).
- **Champs obligatoires (critère 11.10, défaut S10)** : les champs `required` du composant `Champ` affichent la mention visible « (obligatoire) » après leur libellé (règle `::after` de `styles.css`, le texte du libellé reste inchangé ; l'attribut natif est annoncé par les lecteurs d'écran ; `frontend/src/formulairesObligatoires.test.js`). Les champs hors `Champ` (connexion, changement de mot de passe) gardent l'attribut natif seul. **Étiquette à un seul contrôle (critère 8.2, défaut S12)** : les rappels de Paramétrage > E-mails ont des `<label htmlFor>` qui ne portent que le texte de la case (avant et après le champ), sans `<label>` englobant la case et le champ numérique ; cliquer sur le texte coche la case et le champ numérique garde son propre nom accessible.
- **Légendes de tableaux (critère 5.4, défaut S20)** : tout tableau de données a une `<caption>` : le composant `Tableau` l'émet toujours, et chaque `<table>` écrite à la main (8 cas) porte la sienne, masquée (`visually-hidden`) ; garde statique `frontend/src/tableauxLegende.test.js` (aucune `<table>` sans légende dans `frontend/src`).

---

## Inventaire complet des écrans et domaines

### 1. Écrans et états couverts par l'audit automatisé (`tests/e2e/accessibilite/ecrans.js`)

Chaque entrée ci-dessous est auditée dans les **deux thèmes** (`clair` et `sombre`), soit **182 entrées x 2 thèmes = 364 audits**.

| Domaine | Nb d'entrées | Écrans, modales, panneaux et résolutions audités (`nom` dans `ecrans.js`) |
|---|---:|---|
| **Authentification et session** | 10 | `connexion` (`/`), `auth-connexion-320px`, `auth-connexion-oubli` (formulaire mot de passe oublié), `auth-connexion-sso-erreur` (erreur SSO affichée), `auth-reinitialisation-sans-jeton` (`/reinitialisation` sans jeton), `auth-reinitialisation-formulaire` (`/reinitialisation?token=...`), `auth-reinitialisation-320px`, `auth-sso-retour-erreur` (`/sso`), `auth-mot-de-passe-provisoire` (`ForcePassword`), `auth-mot-de-passe-provisoire-320px` |
| **Accueil, coque et socle « Clarté »** | 18 | `404` (`/adresse-inconnue`), `tableau-de-bord` (`/`), `accueil-informatique-tout-a-jour`, `accueil-rh`, `accueil-rh-tout-a-jour`, `accueil-lecture`, `accueil-lecture-tout-a-jour`, `accueil-champ-central`, `accueil-veille` (`/` avec veille en échec simulée), `tableau-de-bord-320px`, `tableau-de-bord-390px-menu` (menu mobile ouvert), `tableau-de-bord-theme-choisi` (thème forcé contraire au système), `charte-palette-ouverte` (`Ctrl+K` avec résultats), `charte-panneau-detail` (inspecteur de départ), `charte-notification` (toast visible), `mon-compte` (`/compte`), `charte-feuille-mot-de-passe`, `charte-mon-compte-320px` |
| **Parc matériel, besoins et renouvellements** | 17 | `materiel` (`/materiel`), `materiel-compact` (densité compacte), `materiel-320px`, `vide-materiel` (`/materiel` vide simulé), `parc-materiel-inspecteur`, `parc-materiel-feuille-ajout`, `parc-materiel-feuille-duplication`, `dialogue-suppression-lot` (`alertdialog` de suppression multiple), `besoins` (`/besoins`), `parc-besoins-320px`, `previsions` (`/previsions`), `parc-previsions-320px`, `renouvellements` (`/renouvellements`), `parc-renouvellements-feuille-report`, `parc-renouvellements-320px`, `renouveler` (`/renouveler`), `parc-renouveler-320px` |
| **Personnes, entités, postes, accès et revues** | 24 | `utilisateurs` (`/utilisateurs`), `utilisateurs-compact` (densité compacte), `personnes-utilisateurs-inspecteur`, `personnes-utilisateurs-fiche-materiel` (fiche 360° onglet Matériel), `personnes-utilisateurs-feuille-ajout`, `personnes-utilisateurs-390px-filtres` (feuille de filtres mobile), `personnes-utilisateurs-puces-actives` (panneau de filtres, pastille et puces supprimables), `personnes-premiere-connexion-fiche`, `personnes-premiere-connexion-confirmation`, `personnes-premiere-connexion-390px-filtres`, `personnes-utilisateurs-320px`, `vide-utilisateurs-filtre-320px` (recherche sans résultat à 320 px), `personnes-demande-poste` (sous-modale `<dialog>` *Demander un nouveau poste*), `personnes-demande-poste-320px`, `entites` (`/entites`), `personnes-entites-feuille-ajout`, `personnes-entites-320px`, `acces` (`/acces`), `acces-salarie` (tableau par salarié rempli), `personnes-acces-salarie-320px`, `revues` (`/revues`), `revue-en-cours`, `personnes-revue-en-cours-320px`, `revue-retraits` |
| **Cycle de vie (arrivées, remises, signatures, chartes, départs)** | 16 | `arrivee` (`/arrivee/{id}`), `cycle-arrivee-320px`, `remises` (`/remises`), `cycle-remises-feuille`, `cycle-remises-320px`, `cycle-signature` (`/signer/{token}`), `cycle-signature-320px`, `chartes` (`/chartes`), `cycle-chartes-feuille`, `cycle-chartes-320px`, `sorties` (`/sorties`), `cycle-sorties-feuille`, `cycle-sorties-320px`, `cycle-depart` (`/depart/{id}`), `cycle-depart-constat`, `cycle-depart-320px` |
| **Support (tickets IT) et portail salarié (`demandeur`)** | 32 | `tickets` (`/tickets`), `vide-tickets` (`/tickets` vide simulé), `tickets-avis` (`/vulnerabilites`), `tickets-avis-echec` (`/vulnerabilites` avec lecture en échec simulée), `support-tickets-feuille`, `support-tickets-320px`, `tickets-suspicion`, `tickets-suspicion-filtre`, `tickets-suspicion-filtre-vide`, `ticket-detail` (`/tickets/{id}`), `support-ticket-detail-320px`, `ticket-proposition-ia`, `ticket-detail-campagne`, `support-ticket-campagne-320px`, `ticket-correctif-apercu`, `ticket-correctif-avis`, `ticket-correctif-differences`, `ticket-correctif-appareils`, `support-ticket-appareils-320px`, `support-ticket-proposition-ia-320px`, `ticket-detail-suspicion`, `ticket-detail-suspicion-confirmation`, `ticket-detail-suspicion-ecartee`, `portail-mes-tickets` (`/mes-tickets`), `vide-portail-mes-tickets` (`/mes-tickets` vide simulé), `support-portail-mes-tickets-320px`, `support-portail-feuille` (*Ouvrir un ticket*), `support-portail-ticket` (`/mes-tickets/{id}`), `support-portail-ticket-320px`, `portail-mon-materiel` (`/mon-materiel`), `support-portail-mon-materiel-320px`, `portail-390px-menu` (menu mobile portail ouvert) |
| **Confirmations prouvées (assistant IA)** | 6 | `a-valider` (`/a-valider` vide), `confirmations-a-valider-rempli` (liste avec échéance normale et échéance imminente), `confirmations-a-valider-320px`, `confirmations-carte` (`/confirmations/{id}` avec avant/après, valeurs ignorées et détails techniques dépliés), `confirmations-carte-320px`, `confirmations-introuvable` (`PageIntrouvable` 404) |
| **Pilotage, administration, paramétrage et À propos** | 59 | `rapports` (`/statistiques?vue=rapports`), `pilotage-rapports-320px`, `statistiques` (`/statistiques` vue Parc), `pilotage-statistiques-tickets` (vue Tickets), `pilotage-statistiques-courbe-320px`, `pilotage-statistiques-tableau`, `pilotage-statistiques-tableau-320px`, `pilotage-statistiques-320px`, `rgpd` (`/rgpd`), `pilotage-rgpd-apercu`, `pilotage-rgpd-320px`, `import` (`/import`), `pilotage-import-320px`, 17 onglets de `/parametres` (`types`, `categories-besoin`, `services`, `postes`, `couts`, `marques`, `tickets`, `revue-acces`, `mail`, `accueil`, `integrations`, `evenements-sortants`, `apparence`, `pdf`, `auth`, `etat`, `previsions`), `parametrage-glpi-apercus`, `parametrage-jeton-assistant-q1`, `parametrage-jeton-assistant-q3`, `parametrage-jeton-assistant-verif`, `parametrage-jeton-assistant-320px`, `parametrage-webhooks-normal`, `parametrage-webhooks-en-echec`, `parametrage-webhooks-desactive`, `parametrage-webhooks-configuration-refusee`, `parametrage-webhooks-erreur-lecture`, `parametrage-webhooks-320px`, `pilotage-parametrage-feuille-poste`, `pilotage-parametrage-320px`, `pilotage-parametrage-integrations-320px`, `pilotage-parametrage-postes-320px`, `comptes` (`/comptes`), `pilotage-comptes-inspecteur`, `pilotage-comptes-nouveau`, `comptes-modification`, `pilotage-comptes-390px`, `stockage` (`/stockage`), `pilotage-stockage-320px`, `sauvegarde` (`/sauvegarde`), `pilotage-sauvegarde-320px`, `journal` (`/journal`), `pilotage-journal-320px`, `a-propos` (`/a-propos`), `a-propos-maj` (mise à jour disponible simulée), `a-propos-320px` |

*(Total : 10 + 18 + 17 + 24 + 16 + 32 + 6 + 59 = **182 entrées**, soit **364 audits axe-core** ; mesuré par `bash tests/e2e/run_e2e.sh --accessibilite`.)*

### 2. États secondaires restant hors catalogue axe-core automatisé

Toutes les routes de l'application (`frontend/src/App.jsx`) sont couvertes par le catalogue ci-dessus. Les seuls sous-états interactifs qui ne font pas l'objet d'une entrée dédiée dans `ecrans.js` (mais partagent les mêmes composants `Feuille`, `ConfirmDialog`, `Tableau` et jetons CSS, ou sont couverts par les parcours fonctionnels Playwright `parcours/*.spec.js`) sont :

- l'état « reçu après validation » et la boîte de confirmation de refus signalé sur `CarteConfirmation` (testés fonctionnellement dans `08-confirmation.spec.js`) ;
- la boîte modale *Restreindre l'accès réseau du jeton* et l'encart d'affichage unique d'un secret de jeton ou de mot de passe provisoire (testés dans `05-jetons.spec.js` et `16-pilotage.spec.js`) ;
- la visionneuse d'aperçu d'une charte DOCX convertie en images (`PolicyViewer`, vérifiée statiquement par `accessibiliteStatique.test.js` et fonctionnellement dans les suites de chartes) ;
- le tracé effectif d'une signature sur `<canvas>` et l'écran de confirmation post-signature sur `/signer/{token}` (testés dans `06-scellement.spec.js`) ;
- le formulaire d'échange étape par étape après sélection d'un salarié et d'un matériel sur `/renouveler`.

---

## Rejouer les contrôles d'accessibilité

```bash
# 1. Tests unitaires frontend (contrastes, noms accessibles des champs, garde-fous statiques JSX, titres)
cd frontend && npm test

# 2. Parcours navigateur (clavier, focus, modales, responsive 320 px)
bash tests/e2e/run_e2e.sh

# 3. Audit axe-core complet (182 ecrans x 2 themes = 364 audits, bloquant sur critical et serious)
bash tests/e2e/run_e2e.sh --accessibilite
```

Le rapport consolidé est généré dans `tests/e2e/sortie/accessibilite/resume.md` et `rapport.json` (non versionnés).

### PDF de remise, d'échange et de restitution (balisage PDF/UA-1, lot P5-5b)

Ces PDF sont balisés **avant** le scellement (`backend/app/pdf_balise.py`) : langue `fr-FR`, titre affiché, titres, tableaux avec cellules d'en-tête, alternative de la signature manuscrite, pied de page et fonds en artefacts. Contrôle automatique : `pytest` (clés `/StructTreeRoot`, `/MarkInfo`, `/Lang`, `/DisplayDocTitle`, arbre de structure, scellement, rendu identique) et veraPDF en CI. Contrôle manuel :

```bash
cd backend && python ../scripts/pdf_ua_echantillons.py /tmp/pdf-ua      # PDF fictifs DEMO-*
docker run --rm -v /tmp/pdf-ua:/data:ro verapdf/cli --flavour ua1 /data/remise.pdf
```

veraPDF vérifie les règles machine, pas la pertinence de l'ordre de lecture ni la qualité des alternatives : une lecture par une personne reste nécessaire : elle a été faite en partie lors de l'essai de la 0.13.0-rc.1, selon les étapes de la fiche (arbre des balises d'Acrobat Reader, lecture à haute voix, signature valide ; PDF fictifs de remise, d'échange et de restitution, lecteur d'écran non consigné), pas pour les PDF de rapports ni les classeurs Excel. **Limites** : les PDF **déjà scellés** ne sont pas balisés (une retouche après signature invalide la preuve) ; la **charte annexée** n'est pas balisable (PDF source non balisé) : chacune de ses pages est une figure dont l'alternative renvoie vers l'écran de la charte (texte intégral : lot P5-1) ; une charte à polices non incorporées peut faire échouer le contrôle PDF/UA.

---

## Retour d'information et contact (modèle à compléter par l'organisme)

Si vous n'arrivez pas à accéder à un contenu ou à une fonctionnalité de Kikan, vous pouvez contacter le responsable de l'instance pour être orienté vers une alternative accessible ou obtenir le contenu sous une autre forme :

- **Contact accessibilité / support interne** : `[adresse e-mail ou canal de contact de l'organisme]`
- **Signalement d'un défaut logiciel sur le projet open source Kikan** : [Issues GitHub du projet](https://github.com/GabrielFotoPoto/kikan-asset-tracker/issues) (ne jamais y inclure de données personnelles ni d'informations internes à votre organisation).

### Voie de recours (France)

Si vous constatez un défaut d'accessibilité vous empêchant d'accéder à un contenu ou une fonctionnalité du service déployé par un organisme soumis à l'obligation légale, que vous le signalez à cet organisme et que vous ne parvenez pas à obtenir de réponse satisfaisante, vous êtes en droit de saisir le **Défenseur des droits** :

- Écrire un message au Défenseur des droits : https://formulaire.defenseurdesdroits.fr/
- Contacter le délégué du Défenseur des droits dans votre région : https://www.defenseurdesdroits.fr/carte-des-delegues
- Envoyer un courrier gratuit (sans affranchissement) : *Défenseur des droits - Libre réponse 71120 - 75342 Paris CEDEX 07*.
