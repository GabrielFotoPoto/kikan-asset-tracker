# Protocole d'audit manuel RGAA 4.1.2 et lecteurs d'écran - Kikan

> **Décision du 2026-12-11** : l'utilisateur garde l'acquis RGAA mais n'ira pas plus loin (pas de démarche de conformité complète). Ce document reste un constat daté ; les lots et vérifications qu'il décrit comme restant à faire ne sont plus planifiés. Le statut publié (non conforme) est inchangé.

> **Audit non exécuté.** Ce document est un protocole prêt à l'emploi. Aucun critère n'a été testé dans le cadre de ce lot :
> tous les statuts de la grille sont vierges (`non testé`). Aucune affirmation de conformité n'est faite ici.
> Lot P3, niveau T0 (documentation seule, aucun code applicatif), issue [#166](https://github.com/GabrielFotoPoto/kikan-asset-tracker/issues/166).
> Décision de l'utilisateur (D1) : l'audit est exécuté par lui, ou par les bots dans la mesure du possible ; l'humain tranche le reste.

Documents liés :

- [AUDIT-RGAA-RAPPORT-MODELE.md](AUDIT-RGAA-RAPPORT-MODELE.md) : rapport vierge et modèle de déclaration d'accessibilité.
- [processus/audit-rgaa-01-protocole.drawio](processus/audit-rgaa-01-protocole.drawio) : processus d'audit en BPMN 2.0.
- [ACCESSIBILITE.md](ACCESSIBILITE.md) : état d'accessibilité, inventaire des écrans, limites connues, modèle de déclaration.

## Source de la grille

Les 106 critères et leurs intitulés proviennent de la page officielle DINUM
« Critères et tests RGAA », version **4.1.2** : <https://accessibilite.numerique.gouv.fr/methode/criteres-et-tests/>
(consultée le 2026-12-03 ; le texte brut de la page a été conservé et les 106 intitulés en ont été extraits un à un).
Répartition vérifiée : 9 + 2 + 3 + 13 + 8 + 2 + 5 + 10 + 4 + 14 + 13 + 11 + 12 = **106 critères**, 13 thèmes.
Les intitulés courts de la grille sont des abrégés fidèles ; en cas de doute, la page officielle fait foi.
Si cette page n'est pas joignable au moment de l'exécution, le signaler dans le rapport : la grille n'a pas de source hors ligne de secours.

## 1. Qui fait quoi

| Catégorie | Contenu | Exécutant |
|---|---|---|
| Déjà couvert par un test automatique | axe-core WCAG 2.2 A/AA sur le catalogue d'écrans en deux thèmes ; contrastes mathématiques ; noms accessibles des champs ; garde-fous statiques JSX ; titres de document ; clavier, focus, modales, menu mobile, reflow 320 px | bot (rejouer les suites, section 6) |
| Automatisable mais pas encore couvert | zoom 200 %, espacements du texte (1.4.12) sur les états transitoires, reflow à 256 px de haut, validation HTML, lecture du code et du HTML rendu | bot (lot **P4a** distinct pour la partie Playwright ; le reste à la main avec ce protocole) |
| Exige un humain | lecteurs d'écran réels (NVDA, VoiceOver iOS, TalkBack), pertinence d'un libellé ou d'une alternative, ordre de lecture ressenti, cohérence d'un parcours métier, valeur probante de la signature, déclaration d'accessibilité | humain (utilisateur), assisté des bots pour la préparation et la consignation |

Un bot ne doit jamais conclure « conforme » à la place d'un humain sur un critère qui exige une écoute réelle ou un jugement
de pertinence. Il peut consigner « testé par bot, résultat technique joint, validation humaine requise ».

### Fichiers de test cités dans la grille (tous vérifiés présents dans le dépôt le 2026-12-03)

Abréviation utilisée dans la grille -> fichier réel :

| Abréviation | Fichier | Ce qu'il établit |
|---|---|---|
| `axe` | `tests/e2e/accessibilite/axe.a11y.js` | audit axe-core 4.14.0 (`tests/e2e/package.json`), jeux de règles `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa` (`tests/e2e/accessibilite/rapport.js`), sur chaque écran du catalogue, en clair et en sombre ; bloquant sur `critical,serious` (`KIKAN_A11Y_BLOQUANT`) |
| `catalogue` | `tests/e2e/accessibilite/ecrans.js` | liste des écrans, modales, panneaux et largeurs audités (entrées littérales + 14 sections du Paramétrage générées en `parametrage-*`, ligne 328) ; états simulés fictifs via `tests/e2e/accessibilite/simulations.js` |
| `contrastes` | `frontend/src/contrastes.test.js` | ratios WCAG 1.4.3 (texte >= 4,5:1) et 1.4.11 (composants >= 3:1) sur les jetons CSS des deux thèmes, y compris barres translucides et halos composés dans le pire cas |
| `champs` | `frontend/src/champsNommes.test.js` | tout champ `input`, `select`, `textarea` du code JSX a un nom accessible (label englobant, `htmlFor`, `aria-label`, `aria-labelledby`), lignes de tableaux vides comprises |
| `statique` | `frontend/src/accessibiliteStatique.test.js` | aucun `style=` en ligne ; aucun `<th>` vide ; zones défilables en lecture seule atteignables au clavier (`tabIndex={0}` + `aria-label`) ; repère `<main id="contenu">` sur les écrans autonomes hors coque |
| `nav` | `frontend/src/nav.test.js` | titre de document distinct par route (`titreDocument`), menu en 5 espaces, badges de compteurs |
| `clavier` | `tests/e2e/parcours/17-accessibilite-clavier.spec.js` | lien d'évitement (premier arrêt Tab, visible, focus sur `main#contenu`) ; titres d'onglets et repères `<main>` ; menu mobile 390 px (Échap, retour du focus) ; menu 5 espaces par rôle avec axe-core ; sous-modale imbriquée ; régions défilables à 320 px |
| `charte` | `tests/e2e/parcours/10-charte.spec.js` | palette Ctrl+K (combobox/listbox, flèches, Entrée, Échap) ; thème ; feuille mot de passe (Échap rend le focus, Ctrl+Entrée valide) ; raccourcis d'une lettre désactivables ; note de troncature annoncée en `role="status"` ; densité des listes au clavier ; 390 px sans défilement horizontal |
| `confirmation` | `tests/e2e/parcours/08-confirmation.spec.js` | carte de confirmation : expiration annoncée en `role="status"` (ligne 129), conflit serveur en `role="alert"` (ligne 226), double clic = une écriture, valeurs isolées `<bdi>`, page 404 neutre pour un autre compte |
| `jetons` | `tests/e2e/parcours/05-jetons.spec.js` | secret affiché une seule fois, restriction réseau, aucun défilement horizontal à 320 px et 1440 px |
| `cycle` | `tests/e2e/parcours/12-cycle-de-vie.spec.js` | remises, sorties, constat, arrivée, charte ; absence de style en ligne et de défilement horizontal à 320 px |
| `scellement` | `tests/e2e/parcours/06-scellement.spec.js` | remise créée, signature tracée à la souris, PDF scellé téléchargé |
| `parametres` | `tests/e2e/parcours/19-parametres-cartes.spec.js` | cartes du Paramétrage : brouillons, enregistrement par carte, garde de confirmation « Modifications non enregistrées » |
| `pilotage` | `tests/e2e/parcours/16-pilotage.spec.js` | comptes, statistiques, journal ; cloisonnement des rôles ; vue 320 px |
| `support` | `tests/e2e/parcours/15-support.spec.js` | tickets et portail salarié ; vue 320 px |

**Couverture partielle** : quand la grille indique `axe (partiel)`, le test automatique ne vérifie qu'une partie technique du
critère (présence, syntaxe, ratio) ; la pertinence et le comportement réel avec technologie d'assistance restent à vérifier.
Les identifiants de règles axe-core cités éventuellement sont indicatifs : le rapport produit (`tests/e2e/sortie/accessibilite/rapport.json`) fait foi.
Aucune règle axe-core n'est désactivée dans le dépôt.

## 2. Grille des 106 critères RGAA 4.1.2

Statut vierge pour tous : `non testé`. Valeurs possibles à l'exécution : `non testé`, `conforme`, `non conforme`, `non applicable`.
Un `non applicable` doit être justifié (absence du type de contenu dans tout l'échantillon, vérifiée par lecture du code et des écrans).
La colonne « Qui » indique qui peut exécuter la vérification restante ; « bot + humain » signifie bot sur la partie technique, humain sur le jugement.

### Thème 1 - Images (9 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 1.1 | Chaque image porteuse d'information a une alternative textuelle | `axe` (partiel : présence d'alternative) ; `catalogue` ; compléter à la main sur les états non catalogués | bot + humain | non testé |
| 1.2 | Chaque image de décoration est ignorée par les technologies d'assistance | `axe` (partiel) ; à vérifier à la main (icônes, halos, filigrane du canevas de signature `aria-hidden`) | bot + humain | non testé |
| 1.3 | L'alternative d'une image porteuse d'information est pertinente | à vérifier à la main (jugement) | humain | non testé |
| 1.4 | Alternative d'une image CAPTCHA ou image-test : nature et fonction identifiables | aucun CAPTCHA ni image-test trouvé dans `frontend/src` (`git grep`, 2026-12-03) : non applicable probable, à confirmer sur l'échantillon | bot + humain | non testé |
| 1.5 | Solution d'accès alternatif au CAPTCHA | même constat que 1.4 : non applicable probable, à confirmer | bot + humain | non testé |
| 1.6 | Description détaillée si nécessaire (images complexes) | à vérifier à la main ; lire le code des graphiques (courbe SVG des statistiques, anneau de ratio) : titre et description présents selon le CHANGELOG lot F, à confirmer | bot + humain | non testé |
| 1.7 | La description détaillée est pertinente | à vérifier à la main (jugement) | humain | non testé |
| 1.8 | Image texte remplacée par du texte stylé si possible | `axe` (partiel) ; lecture du code (logo `docs/logo/kikan.svg`, icônes au trait) | bot + humain | non testé |
| 1.9 | Légende d'image correctement reliée à l'image | à vérifier à la main (lecture du code : `figure`/`figcaption` le cas échéant) | bot + humain | non testé |

### Thème 2 - Cadres (2 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 2.1 | Chaque cadre a un titre de cadre | aucun `iframe` trouvé dans `frontend/src` (`git grep`, 2026-12-03) : non applicable probable, à confirmer (la visionneuse de charte DOCX convertie en images n'est pas un cadre) | bot + humain | non testé |
| 2.2 | Le titre de cadre est pertinent | même constat que 2.1 : non applicable probable, à confirmer | bot + humain | non testé |

### Thème 3 - Couleurs (3 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 3.1 | L'information n'est pas donnée uniquement par la couleur | `axe` (partiel) ; à vérifier à la main : badges, pastilles d'état, courbe des tickets (traits et marqueurs differents en plus de la couleur), mention `(imminent)` accompagnée de texte | bot + humain | non testé |
| 3.2 | Contraste texte / arrière-plan suffisant | `contrastes` (mathématique, deux thèmes, pire cas des barres translucides et halos) ; `axe` (partiel, `color-contrast` en `incomplete` sur les superpositions, voir ACCESSIBILITE.md) ; vérifier à la main les états non couverts par les jetons | bot | non testé |
| 3.3 | Contraste des composants d'interface et éléments graphiques porteurs d'information | `contrastes` (bordures de champs, anneau de focus, composants >= 3:1) ; `axe` (partiel) ; compléter à la main | bot | non testé |

### Thème 4 - Multimédia (13 critères)

Aucun média temporel ou non temporel (`video`, `audio`, `source`, `embed`, `object`) trouvé dans `frontend/src`
(`git grep`, 2026-12-03). Le canevas de signature n'est pas un média au sens RGAA. Les 13 critères sont donc
**non applicables probables** : l'exécutant confirme par lecture du code et parcours de l'échantillon, puis justifie le
`non applicable` dans le rapport. Les documents PDF et XLSX relèvent du thème 13 (13.3, 13.4) et du lot P4b, pas du thème 4.

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 4.1 | Média temporel pré-enregistré : transcription ou audiodescription | à vérifier à la main : non applicable probable (aucun média trouvé) | bot + humain | non testé |
| 4.2 | Transcription ou audiodescription synchronisée pertinente | idem 4.1 | bot + humain | non testé |
| 4.3 | Média synchronisé pré-enregistré : sous-titres synchronisés | idem 4.1 | bot + humain | non testé |
| 4.4 | Sous-titres synchronisés pertinents | idem 4.1 | bot + humain | non testé |
| 4.5 | Média pré-enregistré : audiodescription synchronisée | idem 4.1 | bot + humain | non testé |
| 4.6 | Audiodescription synchronisée pertinente | idem 4.1 | bot + humain | non testé |
| 4.7 | Média temporel clairement identifiable | idem 4.1 | bot + humain | non testé |
| 4.8 | Média non temporel : alternative | idem 4.1 | bot + humain | non testé |
| 4.9 | Alternative d'un média non temporel pertinente | idem 4.1 | bot + humain | non testé |
| 4.10 | Son déclenché automatiquement contrôlable | idem 4.1 (aucun son automatique connu) | bot + humain | non testé |
| 4.11 | Consultation d'un média temporel contrôlable au clavier et au pointage | idem 4.1 | bot + humain | non testé |
| 4.12 | Consultation d'un média non temporel contrôlable au clavier et au pointage | idem 4.1 | bot + humain | non testé |
| 4.13 | Média compatible avec les technologies d'assistance | idem 4.1 | bot + humain | non testé |

### Thème 5 - Tableaux (8 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 5.1 | Tableau de données complexe : résumé | à vérifier à la main (lecture du code et des tableaux : listes, accès, revue, journal, statistiques) | bot + humain | non testé |
| 5.2 | Résumé de tableau complexe pertinent | à vérifier à la main (jugement) | humain | non testé |
| 5.3 | Tableau de mise en forme : contenu linéarisé compréhensible | à vérifier à la main ; les tableaux de données basculent en cartes empilées (`.k-empilable`, `frontend/src/styles.css`) sous 390 px : vérifier la linéarisation | bot + humain | non testé |
| 5.4 | Titre de tableau correctement associé | `axe` (partiel) ; à vérifier à la main | bot + humain | non testé |
| 5.5 | Titre de tableau pertinent | à vérifier à la main (jugement) | humain | non testé |
| 5.6 | En-têtes de colonne et de ligne correctement déclarés | `statique` (aucun `<th>` vide) ; `axe` (partiel : en-têtes déclarés et valides) ; compléter à la main sur les tableaux empilés | bot | non testé |
| 5.7 | Technique appropriée d'association cellule / en-têtes | `axe` (partiel) ; à vérifier à la main : association conservée en cartes empilées à 390 px et 320 px (`cycle`, `jetons`, `support`, `pilotage`, `catalogue`) | bot + humain | non testé |
| 5.8 | Tableau de mise en forme sans éléments propres aux tableaux de données | à vérifier à la main (lecture du code) | bot | non testé |

### Thème 6 - Liens (2 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 6.1 | Chaque lien est explicite | `axe` (partiel : intitulé présent, liens identiques de même destination) ; pertinence contextuelle à vérifier à la main (liens « Ouvrir » des confirmations, liens du menu, liens externes de À propos) | bot + humain | non testé |
| 6.2 | Chaque lien a un intitulé | `axe` (partiel : nom accessible de lien) ; `champs` ne couvre que les champs, pas les liens | bot | non testé |

### Thème 7 - Scripts (5 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 7.1 | Script compatible avec les technologies d'assistance | `axe` (partiel : rôles et attributs ARIA valides) ; `clavier`, `charte`, `confirmation` (comportements) ; écoute réelle à vérifier à la main (section 4) | bot + humain | non testé |
| 7.2 | Alternative à un script pertinente | à vérifier à la main ; alternative documentée pour la signature manuscrite (mode confirmation, `KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE=false`, voir ACCESSIBILITE.md) : juger la pertinence et l'équivalence | humain | non testé |
| 7.3 | Script contrôlable au clavier et par tout dispositif de pointage | `clavier`, `charte` (partiel : modales, palette, menu, listes) ; canevas de signature : tracé uniquement au pointage, alternative clavier documentée (ACCESSIBILITE.md) ; compléter à la main | bot + humain | non testé |
| 7.4 | Changement de contexte initié par un script : utilisateur averti ou aux commandes | à vérifier à la main (navigation, ouverture de feuilles, focus forcé) ; `clavier` et `charte` couvrent une partie des changements de focus | bot + humain | non testé |
| 7.5 | Messages de statut correctement restitués | `confirmation` (`role="status"` ligne 129, `role="alert"` ligne 226) ; `charte` (note de troncature `role="status"`) ; restitution réelle à vérifier à la main avec lecteurs d'écran (section 4) | bot + humain | non testé |

### Thème 8 - Éléments obligatoires (10 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 8.1 | Chaque page est définie par un type de document | vérifié dans le code : `<!doctype html>` (`frontend/index.html:1`) ; à rejouer sur le HTML rendu | bot | non testé |
| 8.2 | Code source généré valide selon le type de document | à vérifier à la main (bot possible : validateur HTML type Nu Validator sur le HTML rendu de l'échantillon ; outil externe, hors dépôt) | bot + humain | non testé |
| 8.3 | Langue par défaut présente | vérifié dans le code : `<html lang="fr">` (`frontend/index.html:2`) ; `axe` (partiel) | bot | non testé |
| 8.4 | Code de langue par défaut pertinent | `axe` (partiel : code valide) ; pertinence `fr` à confirmer à la main (interface entièrement française) | bot + humain | non testé |
| 8.5 | Chaque page a un titre de page | `nav` (titre par route) ; `clavier` (titres distincts vérifiés en navigateur, y compris hors session) ; `axe` (partiel) | bot | non testé |
| 8.6 | Titre de page pertinent | `nav` (intitulés) ; jugement à la main sur l'échantillon | bot + humain | non testé |
| 8.7 | Chaque changement de langue indiqué dans le code source | à vérifier à la main (bot : lecture du code et du HTML rendu ; termes étrangers, noms propres, citations) | bot + humain | non testé |
| 8.8 | Code de langue de chaque changement valide et pertinent | `axe` (partiel : attributs `lang` valides) ; compléter à la main | bot + humain | non testé |
| 8.9 | Balises non utilisées uniquement à des fins de présentation | `statique` (aucun style en ligne, séparation structure / présentation) ; à vérifier à la main (lecture du HTML rendu) | bot + humain | non testé |
| 8.10 | Changements du sens de lecture signalés | `confirmation` (valeurs isolées `<bdi>`, `unicode-bidi: isolate`, voir README e2e) ; à vérifier à la main sur les contenus concernés | bot + humain | non testé |

### Thème 9 - Structure de l'information (4 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 9.1 | Information structurée par des titres appropriés | `axe` (partiel : hiérarchie de titres, titre principal) ; pertinence et exhaustivité à vérifier à la main | bot + humain | non testé |
| 9.2 | Structure du document cohérente | `statique` (`<main id="contenu">` sur écrans autonomes) ; `clavier` (repères `<main>`) ; `axe` (partiel : repères) ; compléter à la main (en-tête, navigation, contenu, pied) | bot + humain | non testé |
| 9.3 | Chaque liste correctement structurée | `axe` (partiel : `list`, `listitem`) ; à vérifier à la main (menu, listes de résultats, cartes empilées) | bot + humain | non testé |
| 9.4 | Chaque citation correctement indiquée | à vérifier à la main (bot : lecture du code ; peu ou pas de citations dans l'interface, à confirmer) | bot + humain | non testé |

### Thème 10 - Présentation de l'information (14 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 10.1 | Feuilles de styles utilisées pour contrôler la présentation | `statique` (aucun `style=` en ligne dans tout `frontend/src`) ; `charte`, `clavier` (absence de style en ligne en navigateur) | bot | non testé |
| 10.2 | Contenu visible porteur d'information présent sans feuilles de styles | à vérifier à la main (bot possible : désactiver les CSS dans le navigateur et inspecter le HTML rendu) | bot + humain | non testé |
| 10.3 | Information compréhensible sans feuilles de styles | à vérifier à la main (ordre de lecture du HTML brut) | bot + humain | non testé |
| 10.4 | Texte lisible à 200 % de zoom au moins | à vérifier à la main : checklist zoom de la section 5 ; automatisation complémentaire prévue au lot P4a | bot + humain | non testé |
| 10.5 | Déclarations CSS de couleurs de fond et de police correctement utilisées | `contrastes` (partiel : paires texte/fond) ; à vérifier à la main (héritages, fonds d'éléments) | bot + humain | non testé |
| 10.6 | Lien dont la nature n'est pas évidente visible par rapport au texte environnant | à vérifier à la main ; liens autonomes soulignés (ACCESSIBILITE.md), à confirmer sur l'échantillon | bot + humain | non testé |
| 10.7 | Prise de focus visible | `clavier` (lien d'évitement visible au focus) ; `charte` (partiel) ; à vérifier à la main sur tous les éléments focusables, deux thèmes | bot + humain | non testé |
| 10.8 | Contenus cachés ont vocation à être ignorés par les technologies d'assistance | `axe` (partiel : `aria-hidden`, focus dans contenu caché) ; à vérifier à la main (contenus masqués visuellement mais lus, et inversement) | bot + humain | non testé |
| 10.9 | Information non donnée uniquement par la forme, taille ou position | à vérifier à la main (états, badges, compteurs, mention `(imminent)` : texte présent en plus de la forme) | bot + humain | non testé |
| 10.10 | Règle forme/taille/position implémentée de façon pertinente | à vérifier à la main (jugement) | humain | non testé |
| 10.11 | Reflow sans défilement vertical à 256 px de haut / horizontal à 320 px de large | `cycle`, `jetons`, `support`, `pilotage`, `charte` (390 px), `clavier` (320 px), `catalogue` (entrées 320 px) : absence de défilement horizontal vérifiée ; **hauteur 256 px non testée** ; compléter à la main (section 5) | bot + humain | non testé |
| 10.12 | Espacement du texte redéfinissable sans perte | à vérifier à la main : feuille de style d'espacement de la section 5 ; automatisation prévue au lot P4a | bot + humain | non testé |
| 10.13 | Contenus additionnels au focus ou au survol contrôlables par l'utilisateur | `charte` (palette, inspecteur) ; `clavier` (modales, menu) ; à vérifier à la main (info-bulles, contenus au survol : persistence, dismissal, hoverable) | bot + humain | non testé |
| 10.14 | Contenus additionnels via CSS uniquement rendus disponibles si nécessaire | à vérifier à la main (bot : lecture du code, pseudo-éléments `::before`/`::after` porteurs d'information) | bot + humain | non testé |

### Thème 11 - Formulaires (13 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 11.1 | Chaque champ a une étiquette | `champs` (tout le code JSX, lignes vides comprises) ; `axe` (partiel, HTML rendu) | bot | non testé |
| 11.2 | Étiquette associée pertinente | à vérifier à la main (jugement) | humain | non testé |
| 11.3 | Étiquettes cohérentes pour un champ répété de même fonction | à vérifier à la main (bot : comparer les libellés entre écrans, ex. recherche, filtres) | bot + humain | non testé |
| 11.4 | Étiquette et champ accolés | à vérifier à la main (bot : lecture du code et du rendu, proximité visuelle) | bot + humain | non testé |
| 11.5 | Champs de même nature regroupés si nécessaire | à vérifier à la main ; `fieldset` présents dans `frontend/src/pages/Assignments.jsx` et `Comptes.jsx` ; `optgroup` présents dans `frontend/src/pages/Tickets.jsx` et `MesTickets.jsx` : vérifier la pertinence des regroupements | bot + humain | non testé |
| 11.6 | Chaque regroupement de champs a une légende | à vérifier à la main (bot : lecture du code, `legend` associée au `fieldset`) | bot | non testé |
| 11.7 | Légende de regroupement pertinente | à vérifier à la main (jugement) | humain | non testé |
| 11.8 | Items de même nature d'une liste de choix regroupés de manière pertinente | à vérifier à la main (bot : `optgroup` dans les `select`, listes de la palette) | bot + humain | non testé |
| 11.9 | Intitulé de chaque bouton pertinent | `axe` (partiel : nom accessible de bouton) ; pertinence à vérifier à la main (« Enregistrer », « Annuler », « Quitter », actions des cartes du Paramétrage) | bot + humain | non testé |
| 11.10 | Contrôle de saisie utilisé de manière pertinente | `confirmation` (erreurs serveur en `role="alert"`) ; `parametres` (garde de confirmation) ; à vérifier à la main sur les formulaires de l'échantillon (types, formats, messages) | bot + humain | non testé |
| 11.11 | Suggestions facilitant la correction des erreurs | à vérifier à la main (messages d'erreur, aides de saisie, suggestions de champs) | bot + humain | non testé |
| 11.12 | Données modifiables, récupérables avant validation définitive (conséquences juridiques ou financières) | à vérifier à la main : remise signée (engagement, confirmation), suppression en lot (`DialogueSuppression`), annulation en deux temps des besoins ; `confirmation`, `parametres`, `cycle` couvrent une partie des garde-fous | bot + humain | non testé |
| 11.13 | Finalité du champ déductible pour le remplissage automatique | vérifié dans le code : `autoComplete="username"`, `current-password`, `new-password` (`frontend/src/pages/Login.jsx:107-119`, `Compte.jsx:114-116`, `ForcePassword.jsx:58-64`, `ResetPassword.jsx:66-69`) ; `autoComplete="off"` sur les champs métier ; exhaustivité à vérifier à la main | bot + humain | non testé |

### Thème 12 - Navigation (11 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 12.1 | Au moins deux systèmes de navigation différents | menu en 5 espaces (`nav`, `clavier`) + palette de commande Ctrl+K et champ central de recherche (`charte`) ; à confirmer à la main sur l'échantillon (pas de plan du site connu) | bot + humain | non testé |
| 12.2 | Menu et barres de navigation toujours à la même place | `clavier` (menu 5 espaces, 3 rôles) ; à vérifier à la main sur l'échantillon | bot + humain | non testé |
| 12.3 | Page « plan du site » pertinente | aucune page plan du site connue dans l'application : non applicable probable si absence confirmée (bot : `frontend/src/App.jsx`, routes) ; à confirmer | bot + humain | non testé |
| 12.4 | Plan du site accessible à partir d'une fonctionnalité identique | même constat que 12.3 : non applicable probable, à confirmer | bot + humain | non testé |
| 12.5 | Moteur de recherche atteignable de manière identique | `charte` (palette Ctrl+K présente sur les écrans connectés, champ central de l'accueil) ; à vérifier à la main (portail salarié inclus) | bot + humain | non testé |
| 12.6 | Zones de regroupement de contenus atteintes ou évitées | `clavier` (lien d'évitement, repères `<main>`) ; `axe` (partiel : `bypass`, repères) ; à vérifier à la main (en-tête, navigation, contenu, pied) | bot + humain | non testé |
| 12.7 | Lien d'évitement ou d'accès rapide au contenu principal | `clavier` (premier arrêt Tab, visible au focus, déplace le focus sur `main#contenu`) ; `statique` (`<main>` sur écrans autonomes) | bot | non testé |
| 12.8 | Ordre de tabulation cohérent | `clavier`, `charte` (partiel : focus, modales, palette) ; à vérifier à la main sur l'échantillon complet (ordre ressenti) | bot + humain | non testé |
| 12.9 | Pas de piège au clavier | `clavier` (Échap ferme modales et sous-modales, retour du focus ; menu mobile) ; `charte` (feuille mot de passe) ; à vérifier à la main (tous les états, y compris canevas de signature et visionneuse) | bot + humain | non testé |
| 12.10 | Raccourcis clavier d'une seule touche contrôlables | `charte` (raccourcis `j`, `k`, `e`, `r` désactivables dans Mon compte, sans effet hors liste focusée) | bot | non testé |
| 12.11 | Contenus additionnels au survol / focus / activation atteignables au clavier si nécessaire | `charte` (inspecteur, palette) ; `clavier` (régions défilables) ; `statique` (zones défilables `tabIndex={0}`) ; à vérifier à la main (info-bulles, panneaux) | bot + humain | non testé |

### Thème 13 - Consultation (12 critères)

| Critère | Intitulé court | Couverture existante ou à vérifier à la main | Qui | Statut |
|---|---|---|---|---|
| 13.1 | Contrôle de chaque limite de temps modifiant le contenu | `confirmation` (expiration de carte annoncée en `role="status"`, horloge avancée) ; à vérifier à la main : session, jeton de réinitialisation (30 min), rafraîchissements automatiques éventuels ; proposer prolongation ou désactivation le cas échéant | bot + humain | non testé |
| 13.2 | Pas d'ouverture de nouvelle fenêtre sans action de l'utilisateur | vérifié dans le code : `target="_blank"` uniquement sur des liens explicites de À propos (`frontend/src/pages/APropos.jsx:64-116`, `rel="noopener noreferrer"`) ; à confirmer à la main (aucune ouverture automatique connue) | bot + humain | non testé |
| 13.3 | Document bureautique en téléchargement : version accessible si nécessaire | **non audité** : PDF de remise/restitution (ReportLab + pyHanko PAdES) et exports `.xlsx` (ACCESSIBILITE.md, limites connues) ; lot **P4b** (PDF/UA) ; à vérifier à la main d'ici là | humain + bot (P4b) | non testé |
| 13.4 | Version accessible offrant la même information | les informations des PDF/XLSX sont consultables dans les écrans HTML (ACCESSIBILITE.md) : équivalence à vérifier à la main | humain | non testé |
| 13.5 | Contenu cryptique (art ASCII, émoticône, syntaxe) : alternative | à vérifier à la main (bot : lecture du code, icônes et symboles ; le filigrane du canevas est `aria-hidden`) | bot + humain | non testé |
| 13.6 | Alternative d'un contenu cryptique pertinente | à vérifier à la main (jugement) | humain | non testé |
| 13.7 | Changements brusques de luminosité ou effets de flash correctement utilisés | à vérifier à la main ; `prefers-reduced-motion: reduce` présent (`frontend/src/styles.css:1199`) ; aucun flash connu, à confirmer sur l'échantillon | bot + humain | non testé |
| 13.8 | Contenu en mouvement ou clignotant contrôlable | à vérifier à la main ; animations coupées par `prefers-reduced-motion` (`frontend/src/styles.css:669,1199`) ; vérifier pause/arrêt sur les états animés (compteurs, transitions) | bot + humain | non testé |
| 13.9 | Contenu consultable quelle que soit l'orientation de l'écran | à vérifier à la main (bot possible : Playwright, viewport portrait et paysage sur l'échantillon ; aucun verrou d'orientation CSS connu, à confirmer) | bot + humain | non testé |
| 13.10 | Geste complexe disponible aussi par geste simple | à vérifier à la main : signature manuscrite (tracé = geste complexe) et son alternative clavier documentée ; gestes multipoints éventuels (pincement) à confirmer | humain | non testé |
| 13.11 | Action au pointage sur un point unique annulable | à vérifier à la main (bot possible : événements `pointerdown`/`pointerup`, glisser-déposer éventuel ; aucune action connue déclenchée au survol ou au presser sans relâchement, à confirmer) | bot + humain | non testé |
| 13.12 | Fonctionnalités impliquant un mouvement de l'appareil : alternative | aucune fonctionnalité de mouvement d'appareil connue (pas de secousse, d'inclinaison) : non applicable probable, à confirmer par lecture du code | bot + humain | non testé |

**Comptage de la grille : 9 + 2 + 3 + 13 + 8 + 2 + 5 + 10 + 4 + 14 + 13 + 11 + 12 = 106 critères, tous présents, tous `non testé`.**

## 3. Échantillon d'écrans et de parcours

Échantillon représentatif au sens RGAA : il couvre les 13 thèmes, les 4 rôles (`informatique`, `rh`, `lecture`, `demandeur`),
les deux thèmes (clair et Nuit), les largeurs 1440 px, 390 px et 320 px, et les états transitoires (feuilles, modales,
confirmations, erreurs, expiration). Chaque entrée cite son nom dans `tests/e2e/accessibilite/ecrans.js` quand il existe
(vérifié le 2026-12-03) ; les états sans entrée dédiée sont marqués « hors catalogue » et renvoient au parcours fonctionnel qui les teste.

| # | Écran / état | Route | Rôle | État de départ | Entrée `ecrans.js` / parcours |
|---|---|---|---|---|---|
| E1 | Connexion | `/` | aucun (hors session) | navigateur vierge, thème système | `connexion` ; `01-connexion.spec.js` |
| E2 | Mot de passe oublié | `/` (formulaire ouvert) | aucun | clic sur « Mot de passe oublié » | `auth-connexion-oubli` |
| E3 | Accueil « Aujourd'hui » | `/` | informatique | session ouverte, jeu de démonstration chargé | `tableau-de-bord`, `accueil-champ-central`, `accueil-informatique-tout-a-jour` ; `charte` |
| E4 | Liste Salariés (tuiles) et inspecteur | `/utilisateurs` | informatique puis rh puis lecture | jeu de démonstration, densité Confortable | `utilisateurs`, `personnes-utilisateurs-inspecteur`, `personnes-utilisateurs-320px` ; `11-personnes.spec.js` |
| E5 | Tableau empilé à 390 px | `/utilisateurs` | informatique | viewport 390 px, filtres ouverts | `personnes-utilisateurs-390px-filtres` ; `.k-empilable` (`styles.css`) |
| E6 | Menu mobile ouvert | `/` | informatique | viewport 390 px, menu ouvert | `tableau-de-bord-390px-menu` ; `clavier` |
| E7 | Remises : liste et feuille de nouvelle remise | `/remises` | informatique | jeu de démonstration | `remises`, `cycle-remises-feuille` ; `cycle` |
| E8 | Signature d'une remise | `/signer/{token}` | demandeur (lien signé) ou informatique | remise non signée du jeu fictif ; tester les deux modes : manuscrite obligatoire et mode confirmation (`KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE=false` sur une pile jetable distincte) | `cycle-signature`, `cycle-signature-320px` ; `scellement` |
| E9 | Carte de confirmation prouvée | `/confirmations/{id}` | informatique | carte avec avant/après, valeurs ignorées, détails dépliés (simulation fictive) | `confirmations-carte`, `confirmations-carte-320px` ; `confirmation` |
| E10 | Liste « À valider » avec échéance imminente | `/a-valider` | informatique | liste remplie simulée, échéance normale et échéance `(imminent)` (moins de 60 s, mention textuelle dans `frontend/src/components/CarteConfirmation.jsx` et `frontend/src/pages/AValider.jsx`) | `confirmations-a-valider-rempli`, `confirmations-a-valider-320px` ; `confirmation` |
| E11 | Confirmation expirée / refusée | `/confirmations/{id}` | informatique | horloge avancée (expiration) puis conflit serveur (409) : états annoncés `role="status"` / `role="alert"` | hors catalogue ; `confirmation` (lignes 129, 226) |
| E12 | Jetons d'intégration et secret affiché une fois | `/parametres` (onglet « Jetons et assistant », titre « Jetons d'accès à l'API » ; aussi `?onglet=integrations`) | informatique | assistant de création en 5 questions, encart secret affiché une seule fois, modale « Restreindre… », révocation | pas d'entrée dédiée « jetons » au catalogue ; `parametrage-integrations` (généré) ; `jetons` (lignes 23, 155) |
| E13 | Paramétrage : thèmes, cartes, brouillon non enregistré | `/parametres` | informatique | ouvrir chaque thème (4 onglets), modifier une carte sans enregistrer, tenter de quitter (garde de confirmation) | `parametrage-*` (14 sections générées, `?onglet=`) ; `parametres` |
| E14 | Parcours d'arrivée | `/arrivee/{id}` | informatique | arrivée prévue du jeu fictif | `arrivee`, `cycle-arrivee-320px` ; `cycle` |
| E15 | Parcours de départ et constat | `/depart/{id}` | informatique | départ en cours du jeu fictif | `cycle-depart`, `cycle-depart-constat` ; `cycle` |
| E16 | Ticket : liste, fiche, création | `/tickets`, `/tickets/{id}` | informatique | tickets de démonstration | `tickets`, `ticket-detail`, `support-tickets-feuille` ; `support` |
| E17 | Portail salarié : mes tickets, fiche, ouverture | `/mes-tickets`, `/mes-tickets/{id}` | demandeur | compte portail du salarié fictif DEMO-0001 (Camille Martin), tickets de démonstration | `support-portail-feuille`, `support-portail-ticket`, `portail-390px-menu` ; `support` |
| E18 | Portail salarié : mon matériel | `/mon-materiel` | demandeur | matériel remis fictif | `portail-mon-materiel`, `support-portail-mon-materiel-320px` |
| E19 | Comptes et périmètres | `/comptes` | informatique | comptes de démonstration, inspecteur, création | `comptes`, `pilotage-comptes-inspecteur`, `pilotage-comptes-nouveau` ; `pilotage` |
| E20 | Journal d'audit | `/journal` | informatique | entrées de démonstration | `journal`, `pilotage-journal-320px` ; `pilotage` |
| E21 | Statistiques (courbe et tableau) | `/statistiques` | informatique | vue Parc puis vue Tickets, bascule Graphique / Tableau | `statistiques`, `pilotage-statistiques-tickets` ; `pilotage` |
| E22 | Mon compte (thème, raccourcis, mot de passe) | `/compte` | tout rôle connecté | feuille mot de passe ouverte, interrupteur raccourcis | `mon-compte`, `charte-feuille-mot-de-passe` ; `charte` |
| E23 | À propos (liens externes, licences) | `/a-propos` | tout rôle connecté | zone licences défilante au clavier | `a-propos`, `a-propos-320px` ; `clavier` |
| E24 | Page introuvable (404 neutre) | `/confirmations/{id-inexistant}` | informatique | identifiant inexistant | `confirmations-introuvable` |

Parcours métier à dérouler en entier (au clavier, puis avec chaque lecteur d'écran de la section 4) :

1. **Connexion et première session** : E1 -> E3 (ou E2 si mot de passe oublié) ; vérifier l'annonce du titre, du champ central, des erreurs de connexion uniformes.
2. **Remise et signature** : E7 -> E8 -> reçu de signature ; tester le mode confirmation entièrement au clavier (case d'engagement + bouton) et le mode manuscrite au pointage ; vérifier l'annonce de l'état « simple confirmation, sans signature manuscrite ».
3. **Confirmation prouvée** : E10 -> E9 -> validation (reçu) ou refus signalé ; vérifier l'annonce de l'échéance `(imminent)`, du reçu, de l'expiration (E11).
4. **Salarié et inspecteur** : E4 -> E5 (390 px) -> inspecteur au clavier -> feuille d'ajout -> sous-modale « Demander un nouveau poste » ; vérifier l'ordre de lecture des tuiles puis des cartes empilées.
5. **Portail salarié** : E17 -> E18 ; ouverture d'un ticket, lecture de la fiche, menu mobile (E6 version portail).
6. **Paramétrage** : E13 -> E12 ; modifier une carte, enregistrer, annuler, quitter avec brouillon (garde), créer un jeton fictif et lire le secret une seule fois.

## 4. Scénarios par lecteur d'écran

Règles communes :

- Utiliser le **jeu de démonstration fictif** uniquement (`DEMO-*`, `@exemple.test`) ; aucune donnée réelle, aucun jeton réel dans les annonces consignées.
- Consigner chaque échec avec : combinaison lecteur/navigateur, version, écran, parcours, action, annonce attendue, annonce obtenue (transcription), critère RGAA pressenti.
- NVDA : activer le **Visionneur de parole** (Outils NVDA) pour capturer les annonces ; mode d'exploration par défaut, bascule mode formulaire avec NVDA+Espace dans les champs.
- VoiceOver iOS : Safari, rotor (molette sur trackpad ou geste de rotation) pour naviguer par titres, liens, repères ; noter les annonces du rotor.
- TalkBack : Chrome Android, navigation par glissement gauche/droite, menu contextuel TalkBack pour les repères ; noter la lecture des cartes empilées.
- Un échec typique n'est pas une preuve de non-conformité à lui seul : le consigner, puis trancher avec le critère et la méthodologie RGAA.

### 4.1 NVDA + Firefox (Windows)

Configuration : NVDA dernière version stable, Firefox dernière version stable, voix française, visionneur de parole actif.

| Parcours | Actions | Ce qui doit être annoncé | Échecs typiques à guetter |
|---|---|---|---|
| Connexion (E1) | Tab depuis l'adresse ; Entrée sur le lien d'évitement ; Tab jusqu'aux champs ; saisir un identifiant fictif et un mauvais mot de passe ; valider | « Aller au contenu, lien » au premier Tab ; « Connexion - Kikan » au chargement ; étiquette de chaque champ ; message d'erreur de connexion (uniforme, sans révéler l'existence du compte) | lien d'évitement absent ou non vocalisé ; champ lu sans étiquette ; erreur non annoncée (pas de `role="alert"` ni de focus) ; titre de page non lu |
| Accueil et palette (E3) | Ctrl+K ; saisir « sal » ; flèches bas/haut ; Entrée ; Échap | ouverture de la palette, nombre de résultats (`role="status"`), option active (`aria-activedescendant`), fermeture et retour du focus | liste non vocalisée ; option active non annoncée ; focus perdu à la fermeture ; résultats non filtrés selon le rôle |
| Liste Salariés et inspecteur (E4, E5) | Tab dans la liste ; raccourcis `j`/`k` si actifs ; ouvrir l'inspecteur ; Échap ; passer en 390 px (ou fenêtre étroite) et relire | nom de la liste, tuile ou ligne active, ouverture de l'inspecteur (dialogue), restitution du focus au déclencheur à la fermeture ; en cartes empilées : chaque carte lue avec ses champs nommés | ordre de lecture incohérent ; cartes empilées lues comme tableau vide ; en-têtes de tri lus alors qu'ils sont masqués ; inspecteur non annoncé comme dialogue |
| Remise et signature (E7, E8) | ouvrir la feuille de remise ; remplir au clavier ; sur l'écran de signature, lire l'état, cocher l'engagement, valider (mode confirmation) | titre de la feuille, étiquettes des champs, état de la signature (« simple confirmation, sans signature manuscrite » en mode alternatif), reçu de validation | canevas lu comme contenu vide sans alternative ; case d'engagement sans étiquette ; reçu non annoncé ; filigrane lu (il doit être ignoré, `aria-hidden`) |
| Confirmation prouvée (E9, E10, E11) | ouvrir « À valider » ; lire la liste ; ouvrir une carte ; déplier les détails ; valider ; revenir sur une carte expirée | échéance et mention `(imminent)` lues comme texte ; avant/après lus dans un ordre compréhensible ; reçu annoncé ; expiration annoncée (`role="status"`) ; conflit annoncé (`role="alert"`) | valeurs avant/après lues sans contexte ; mention imminente non vocalisée ; statut non annoncé ; double validation possible |
| Portail salarié (E17, E18) | session demandeur ; lire « Mes tickets » ; ouvrir un ticket ; ouvrir la feuille « Ouvrir un ticket » ; Échap | titre du portail, liste des tickets, fiche (dialogue ou page), étiquettes du formulaire de ticket | menu mobile non annoncé (`aria-expanded`) ; feuille non fermable au clavier ; ticket d'un autre salarié accessible (doit être 404 neutre) |
| Paramétrage (E12, E13) | parcourir les thèmes ; ouvrir une carte ; modifier un champ ; tenter de quitter ; enregistrer ; créer un jeton fictif | onglets et leur état ; état de la carte (« Enregistré » / « Modifications non enregistrées ») ; garde de confirmation (dialogue, boutons Annuler/Quitter) ; secret du jeton lu une seule fois | état de carte non annoncé ; garde non vocalisée ; secret relu après fermeture de l'encart ; focus non rendu au bon endroit |

### 4.2 NVDA + Chrome (Windows)

Mêmes parcours et mêmes attentes que 4.1, avec ces points d'attention propres à Chrome :

- Vérifier la bascule mode exploration / mode formulaire dans les champs et la palette (`combobox` + `aria-activedescendant`) : l'option active doit être annoncée comme sous Firefox.
- Vérifier les annonces `role="status"` et `role="alert"` (région live) : Chrome et NVDA peuvent différer sur la politesse d'interruption ; consigner toute annonce manquée ou doublée.
- Vérifier le lien d'évitement et le focus sur `main#contenu` (le comportement de focus programmatique peut différer).
- Vérifier les modales natives `<dialog>` : fermeture Échap, focus rendu, sous-modale imbriquée (DemandePoste) fermée sans fermer la feuille parente.
- Consigner toute différence avec Firefox comme observation, pas comme non-conformité automatique : le critère s'apprécie sur la restitution réelle.

### 4.3 VoiceOver iOS (Safari, iPhone ou iPad)

Configuration : VoiceOver activé (Réglages > Accessibilité), Safari, langue française, rotor disponible.

| Parcours | Actions | Ce qui doit être annoncé | Échecs typiques à guetter |
|---|---|---|---|
| Connexion (E1) | glissement droite depuis le haut ; double-tap sur le lien d'évitement ; saisie au clavier virtuel | titre « Connexion - Kikan », lien d'évitement, étiquettes des champs, erreur de connexion | clavier virtuel qui masque le champ sans annonce ; erreur non vocalisée ; lien d'évitement introuvable au rotor |
| Accueil et menu mobile (E3, E6) | rotor « Repères » ; ouvrir le menu (bouton Menu) ; naviguer dans les 5 espaces ; fermer | repère principal, bouton Menu avec état (`aria-expanded`), espaces et compteurs, fermeture et retour du focus | menu lu comme contenu de page sans état ; compteurs lus sans contexte ; focus piégé dans le menu |
| Liste Salariés en cartes empilées (E5) | naviguer au glissement dans la liste à 390 px ; ouvrir une fiche | chaque carte lue avec ses champs nommés, dans un ordre compréhensible ; pas d'en-têtes de tri fantômes | carte lue comme un seul bloc sans structure ; ordre incohérent ; cible tactile trop petite (44 px minimum attendu, `pointer: coarse`) |
| Signature (E8, mode confirmation) | lire l'état, cocher l'engagement, valider | état de la signature, case d'engagement nommée, reçu | canevas annoncé comme image sans alternative ; case sans étiquette ; validation impossible au seul geste simple |
| Confirmation (E9, E10) | ouvrir la carte ; déplier les détails ; valider | avant/après, mention `(imminent)`, reçu, expiration | valeurs lues sans étiquette ; statut non annoncé ; bouton de validation hors d'atteinte du rotor |
| Portail (E17) | lire Mes tickets ; ouvrir un ticket ; créer un ticket | liste, fiche, formulaire, confirmation d'annulation | feuille non annoncée comme dialogue ; fermeture impossible au geste ; ticket d'autrui accessible |

### 4.4 TalkBack (Chrome Android)

Configuration : TalkBack activé, Chrome Android, langue française, navigation par glissement.

| Parcours | Actions | Ce qui doit être annoncé | Échecs typiques à guetter |
|---|---|---|---|
| Connexion (E1) | glissement depuis le haut ; activer le lien d'évitement ; saisir | titre, lien d'évitement, étiquettes, erreur | champ non étiqueté ; erreur silencieuse ; focus non visible |
| Accueil et menu (E3, E6) | menu contextuel TalkBack > Repères ; ouvrir le menu ; parcourir | repère principal, état du bouton Menu, espaces | menu sans état ; compteurs sans contexte ; piège de focus |
| Cartes empilées (E5) | glissement dans la liste ; ouvrir une fiche | cartes structurées, champs nommés, ordre cohérent | bloc unique non structuré ; en-têtes masqués lus ; cibles trop petites |
| Signature (E8) | mode confirmation : cocher, valider | état, case nommée, reçu | alternative clavier/pointage simple absente ou non annoncée |
| Confirmation (E9, E10) | ouvrir, déplier, valider | avant/après, `(imminent)`, reçu, expiration | statut non annoncé ; double validation |
| Portail (E17, E18) | Mes tickets, Mon matériel, ouvrir un ticket | listes, fiches, formulaire | dialogue non annoncé ; fermeture impossible ; cloisonnement non respecté (404 attendu) |

## 5. Checklist zoom 200 %, reflow 320 px et espacements du texte

Cette checklist distingue ce que **Playwright peut vérifier** (lot P4a, distinct de ce lot) de la **vérification visuelle humaine**.
Tant que P4a n'est pas livré, tout se fait à la main avec les outils ci-dessous.

### 5.1 Zoom 200 % (RGAA 10.4 / WCAG 1.4.4)

À faire sur chaque écran de l'échantillon (section 3), deux thèmes, avec le zoom du navigateur (Ctrl+molette ou Ctrl+plus jusqu'à 200 %) :

- [ ] Le texte reste lisible : aucun troncation de mot, aucun chevauchement de lignes, aucun texte masqué.
- [ ] Aucune perte d'information : les libellés, états, compteurs et mentions (`(imminent)`, « Modifications non enregistrées ») restent présents.
- [ ] Aucune fonctionnalité perdue : boutons, champs, liens restent atteignables et activables.
- [ ] Pas de défilement horizontal de la page à 200 % sur une fenêtre de 1280 px de large (le contenu doit refluer).
- [ ] Les modales, feuilles et panneaux restent utilisables à 200 % (fermeture, focus, validation).
- [ ] Vérifier aussi le zoom **texte seul** (Firefox : Affichage > Zoom > Zoom texte seulement) : les mises en page en `em`/`rem` doivent suivre.

Bot possible dès maintenant : Playwright avec `deviceScaleFactor` ou zoom CSS, capture et comparaison ; la lisibilité et la perte de sens restent humaines. P4a automatisera la détection de débordement et de troncature.

### 5.2 Reflow 320 px de large / 256 px de haut (RGAA 10.11 / WCAG 1.4.10)

- [ ] Viewport 320 px de large : aucun défilement horizontal de la page (déjà couvert en partie par `cycle`, `jetons`, `support`, `pilotage`, `clavier`, `catalogue` ; compléter sur les états transitoires).
- [ ] Viewport 320 x 256 : aucun défilement vertical nécessaire pour lire un contenu qui tient en une colonne, sauf exceptions RGAA (tableaux de données complexes, cartes, images) ; les tableaux de Kikan basculent en cartes empilées (`.k-empilable`) : vérifier qu'ils ne nécessitent pas de défilement bidirectionnel.
- [ ] Les zones défilables en lecture seule (`.k-exemple`, `.confirm-list`, `.k-visionneuse`, `.k-texte-charte`, `.apercu-lot`) restent atteignables et défilables au clavier (`statique`, `clavier`).
- [ ] Aucun contenu coupé ou superposé à 320 px ; les cibles tactiles restent >= 44 px (`pointer: coarse`).

Bot possible : Playwright, mesure `scrollWidth > clientWidth` et `scrollHeight > clientHeight` par écran et par état ; P4a couvrira les états transitoires. La compréhension du contenu reflue reste humaine.

### 5.3 Espacements du texte (RGAA 10.12 / WCAG 1.4.12)

Feuille de style de test à injecter (valeurs WCAG 1.4.12) :

```css
/* Espacements RGAA 10.12 / WCAG 1.4.12 - a injecter sans modifier le code de l'application */
* {
  line-height: 1.5 !important;
  letter-spacing: 0.12em !important;
  word-spacing: 0.16em !important;
}
p {
  margin-bottom: 2em !important;
}
```

Injection :

- **Bot / Playwright (P4a)** : `page.addStyleTag({ content: css })` après chargement, sur chaque écran et état transitoire ; mesurer débordements, troncatures, chevauchements ; capturer.
- **Humain** : extension de style utilisateur du navigateur, ou DevTools (insérer une feuille `<style>` dans le document), ou un fichier CSS local chargé via un outil d'injection ; ne pas modifier le code source de l'application. La CSP stricte de Kikan n'autorise pas les styles en ligne dans le code applicatif, mais l'injection par l'outil de test ou le navigateur est hors périmètre de la CSP du produit.

Checklist après injection, sur chaque écran de l'échantillon :

- [ ] Aucun texte tronqué ou masqué (libellés de boutons, états de cartes, badges, compteurs).
- [ ] Aucun chevauchement de textes ou de composants.
- [ ] Aucune perte de fonctionnalité : tous les boutons et champs restent utilisables.
- [ ] Les cartes empilées, les modales, les feuilles et la palette restent lisibles et fermables.
- [ ] Les mentions textuelles (`(imminent)`, « Modifications non enregistrées », « Enregistré ») restent visibles.

## 6. Mode d'emploi pour l'exécutant (utilisateur ou bot)

### 6.1 Environnement de test (pile jetable, jamais `kikan` ni `kiktest`)

Prérequis : Docker Desktop et Git Bash sous Windows (ou Bash sous Linux/macOS). Aucune installation d'autre outil : le navigateur
de test tourne dans l'image Playwright figée par empreinte (`tests/e2e/run_e2e.sh`).

```bash
# Audit axe-core complet + jeu de demonstration fictif, pile conservee pour l'inspection manuelle
bash tests/e2e/run_e2e.sh --accessibilite --garder
```

- La pile s'appelle `kike2e` (préfixe par défaut). Si un autre bot utilise déjà ce préfixe, choisir un nom unique :
  `KIKAN_E2E_PREFIX=kikaudit-<votre-nom> bash tests/e2e/run_e2e.sh --accessibilite --garder`.
- Interface : `https://localhost:3543` (certificat auto-signé : accepter l'exception de sécurité dans le navigateur de test uniquement).
- Le rapport axe est dans `tests/e2e/sortie/accessibilite/` (`resume.md`, `rapport.json`, `ecrans/*.json`) ; non versionné.
- **Destruction obligatoire en fin de session** (volumes compris) :

```bash
docker compose -p kike2e down -v
# ou, si prefixe personnalise :
docker compose -p kikaudit-<votre-nom> down -v
```

Ne jamais toucher aux piles `kikan` (instance) ni `kiktest` (suite de tests séparée). Ne jamais charger le jeu de démonstration sur une base réelle.

### 6.2 Comptes de démonstration fictifs

- Le jeu de démonstration est chargé automatiquement par `--accessibilite` (`scripts/demo.sh charger`) : groupe fictif « Exemple »,
  52 salariés `DEMO-*`, adresses `@exemple.test`, matériel, tickets, remises, PDF scellés fictifs.
- **Compte informatique `admin`** : le mot de passe de la pile est aléatoire et jamais affiché (`run_e2e.sh`). Pour se connecter
  manuellement sur la pile conservée, générer un mot de passe provisoire (commande de secours documentée, `README.md:137`) :

```bash
docker exec kike2e-api python -m app.reset_admin admin
```

  Le mot de passe provisoire est affiché une seule fois ; la connexion impose ensuite un changement de mot de passe (écran `ForcePassword`).
  Utiliser un mot de passe fictif jetable, jamais un mot de passe réel.
- **Compte portail (demandeur)** : le jeu de démonstration crée un compte portail pour le salarié fictif `DEMO-0001` (Camille Martin)
  (`scripts/demo_data.py:386-387`). Si le mot de passe n'est pas connu, le réinitialiser depuis l'interface informatique (fiche salarié,
  compte portail) ou recréer le compte ; consigner l'identifiant fictif utilisé, jamais un secret.
- **Comptes RH et lecture** : les créer depuis l'interface informatique (écran Comptes) avec des identifiants fictifs
  (ex. `rh.audit`, `lecture.audit`) et des mots de passe jetables ; périmètre global ou limité selon le scénario.
- Aucune donnée réelle dans les comptes, les captures, les transcriptions d'annonces ni le rapport. Aucun jeton réel consigné.

### 6.3 Ordre conseillé et durée estimée par thème

Ordre conseillé (du plus automatisé au plus humain) :

1. Rejouer les suites automatiques (axe, clavier, statique, contrastes) et lire le rapport : socle déjà couvert.
2. Grille : parties bot (lecture du code, HTML rendu, validation HTML, zoom/reflow/espacements mesurables).
3. Checklist section 5 (zoom, reflow, espacements) sur l'échantillon.
4. Scénarios lecteurs d'écran (section 4) : humain, 4 combinaisons.
5. Rapport de non-conformités (modèle) et déclaration d'accessibilité (modèle), validation humaine.

Durées **estimées, non mesurées** (ordre de grandeur pour un exécutant humain familiarisé avec RGAA ; un bot peut réduire la partie technique) :

| Thème | Durée estimée | Remarque |
|---|---|---|
| 1 Images | 1 h | alternatives et pertinence sur l'échantillon |
| 2 Cadres | 0,25 h | confirmation du non applicable |
| 3 Couleurs | 0,5 h | largement couvert par `contrastes` et `axe` ; vérifier les états hors jetons |
| 4 Multimédia | 0,25 h | confirmation du non applicable |
| 5 Tableaux | 1,5 h | cartes empilées, en-têtes, résumés |
| 6 Liens | 0,75 h | explicite et intitulés |
| 7 Scripts | 2 h | dont écoute réelle des messages de statut |
| 8 Éléments obligatoires | 1 h | dont validation HTML |
| 9 Structure | 1 h | titres, listes, repères |
| 10 Présentation | 2,5 h | zoom, reflow, espacements, focus |
| 11 Formulaires | 2,5 h | étiquettes, regroupements, erreurs, autocomplete |
| 12 Navigation | 2 h | deux systèmes, évitement, pièges, raccourcis |
| 13 Consultation | 1,5 h | limites de temps, orientation, gestes, PDF/XLSX (P4b) |
| **Sous-total grille** | **~17 h** | |
| Lecteurs d'écran (4 combinaisons x ~4 h) | ~16 h | humain, section 4 |
| Checklist zoom / reflow / espacements | ~3 h | peut chevaucher le thème 10 |
| Rapport + déclaration | ~2 h | consignation et relecture |
| **Total humain estimé** | **~38 h (environ 5 jours)** | la part bot (grille technique, mesures, rapport axe) peut en retirer une partie significative ; non mesuré |

### 6.4 Consigner une preuve

Pour chaque vérification (conforme ou non conforme) :

- Critère RGAA, écran (nom de l'échantillon), thème (clair/Nuit), largeur, rôle, état de départ.
- Outil et version (axe-core 4.14.0, NVDA x.y, Firefox x.y, VoiceOver iOS x.y, TalkBack x.y, commit de Kikan audité).
- Preuve : capture d'écran (données fictives uniquement), extrait du rapport axe (`ecrans/<écran>-<thème>.json`), transcription
  d'annonce (visionneur de parole NVDA, ou note manuelle pour VoiceOver/TalkBack), mesure (ratio, débordement, taille de cible).
- Résultat : `conforme`, `non conforme`, `non applicable` (justifié), ou `non testé` (avec la raison).
- Stockage : `tests/e2e/sortie/` pour les artefacts de test (non versionnés) ; le rapport final relu et expurgé de toute donnée
  réelle peut être versionné dans `docs/audit/` (comme `docs/audit/2026-12-audit-code.md`). Ne jamais versionner de capture
  contenant une donnée réelle, un nom de salarié réel, une adresse réelle ou un jeton.

## 7. Processus d'audit (BPMN 2.0)

Le skill `bpmn-2.0` n'était pas disponible dans l'environnement de rédaction de ce lot. Le diagramme
[processus/audit-rgaa-01-protocole.drawio](processus/audit-rgaa-01-protocole.drawio) a donc été **écrit à la main** en suivant
le format des diagrammes existants du dépôt (`docs/processus/tickets-*.drawio`) ; **son rendu n'a pas été vérifié dans draw.io**.
Le processus est aussi décrit ci-dessous en liste numérotée (référence en cas de problème de rendu) :

1. **Préparer l'environnement** (bot ou humain) : pile jetable `kike2e` via `bash tests/e2e/run_e2e.sh --accessibilite --garder` ; jeu de démonstration fictif chargé ; comptes fictifs prêts (section 6).
2. **Rejouer les suites automatiques** (bot) : axe-core deux thèmes, clavier, statique, contrastes ; lire `tests/e2e/sortie/accessibilite/resume.md`.
3. **Exécuter la partie bot de la grille** (bot) : lecture du code et du HTML rendu, validation HTML, mesures zoom/reflow/espacements ; consigner les résultats techniques, sans conclure « conforme » sur les critères humains.
4. **Exécuter la checklist zoom / reflow / espacements** (bot pour les mesures, humain pour la lisibilité) : section 5.
5. **Exécuter les scénarios lecteurs d'écran** (humain) : NVDA+Firefox, NVDA+Chrome, VoiceOver iOS, TalkBack ; section 4 ; consigner annonces et échecs.
6. **Trancher les critères restants** (humain) : pertinence, ordre de lecture, cohérence des parcours, non applicables justifiés.
7. **Renseigner le rapport** (humain, assisté bot) : tableau de non-conformités (critère, écran, gravité, preuve, correctif proposé) ; modèle `AUDIT-RGAA-RAPPORT-MODELE.md`.
8. **Décider du statut de conformité** (humain) : « partiellement conforme » seulement si l'audit exécuté le justifie (taux de conformité calculé sur l'échantillon selon la méthodologie RGAA) ; sinon « non conforme » ; jamais « totalement conforme » sans audit complet.
9. **Compléter la déclaration d'accessibilité** (humain) : organisme, URL, contact, voies de recours ; modèle dans `AUDIT-RGAA-RAPPORT-MODELE.md`, cohérent avec `ACCESSIBILITE.md`.
10. **Détruire la pile jetable** (bot ou humain) : `docker compose -p kike2e down -v` ; ne jamais laisser de pile de test avec des données, même fictives, au-delà de la session.
11. **Planifier les correctifs** (Codync / utilisateur) : lot P5 après le rapport ; P4a (automatisation zoom/espacements) et P4b (PDF/UA, xlsx) selon les conclusions.

## 8. Rapport et déclaration

- Rapport vierge : [AUDIT-RGAA-RAPPORT-MODELE.md](AUDIT-RGAA-RAPPORT-MODELE.md). Aucun résultat n'y est prérempli.
- Déclaration d'accessibilité : modèle dans le même fichier, à compléter par l'organisme ; il reprend sans le contredire le
  modèle de [ACCESSIBILITE.md](ACCESSIBILITE.md) (état de conformité, contenus non accessibles, retour d'information, voie de recours).
- Règle : le statut « partiellement conforme » n'est utilisé que si l'audit exécuté le justifie. Tant que l'audit manuel complet
  n'a pas eu lieu, l'application reste déclarée **non conforme** (état actuel de `ACCESSIBILITE.md`).

## 9. Limites et honnêteté

- Ce protocole ne préjuge d'aucun résultat : tous les statuts sont vierges, l'audit n'est pas exécuté.
- Les PDF scellés (PAdES) et les exports `.xlsx` ne sont pas audités par ce protocole ; ils relèvent du lot P4b (PDF/UA) et des
  critères 13.3 / 13.4, à traiter avec la même exigence de preuve.
- Les pages de connexion Microsoft 365 / Entra ID (SSO) sont hors périmètre applicatif (éditeur tiers, paramétrage du tenant).
- La signature manuscrite sur canevas nécessite un pointage ; l'alternative clavier documentée (mode confirmation) est moins
  probante : le choix du réglage relève de l'organisme et de son DPO (ACCESSIBILITE.md). L'audit doit vérifier l'accessibilité
  de l'alternative, pas la valeur probante du mode manuscrite.
- Les identifiants de règles axe-core cités sont indicatifs ; le rapport produit fait foi. Aucune règle n'est désactivée.
- Le diagramme BPMN a été écrit à la main (skill absent) et son rendu n'est pas vérifié ; la liste numérotée de la section 7 fait foi.
- Les durées de la section 6 sont des estimations non mesurées.
