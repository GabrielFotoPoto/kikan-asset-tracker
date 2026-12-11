# Audit RGAA 4.1.2 - synthèse des trois rapports et plan de correctifs P5

> **Décision du 2026-12-11** : l'utilisateur garde l'acquis RGAA mais n'ira pas plus loin (pas de démarche de conformité complète). Ce document reste un constat daté ; les lots et vérifications qu'il décrit comme restant à faire ne sont plus planifiés. Le statut publié (non conforme) est inchangé.

> Issue [#166](https://github.com/GabrielFotoPoto/kikan-asset-tracker/issues/166), niveau T0 (documentation seule : **aucun code applicatif modifié, aucun défaut corrigé**).
> Sources : [rapport A](AUDIT-RGAA-RAPPORT-BOT-A.md) (thèmes 1 à 6, 37 critères), [rapport B](AUDIT-RGAA-RAPPORT-BOT-B.md) (thèmes 7 à 10, 33 critères),
> [rapport C](AUDIT-RGAA-RAPPORT-BOT-C.md) (thèmes 11 à 13, 36 critères), [protocole](AUDIT-RGAA-PROTOCOLE.md), [ACCESSIBILITE.md](ACCESSIBILITE.md).
> Version auditée : Kikan 0.12.0, commit `6780534` (les trois rapports portent sur ce commit ; `main` n'a reçu depuis que de la documentation).
> **Ce document ne déclare pas l'application conforme.** Le statut publié reste « non conforme » (voir section 6). Les statuts ci-dessous sont ceux
> de bots, sans lecteur d'écran réel : un statut « conforme » signifie « aucune non-conformité détectée par les tests exécutés listés dans le rapport source ».
> Les durées et les estimations en jours-bot sont des **estimations non mesurées**.
> **Mise à jour du 2026-12-05** : un essai humain partiel de la 0.13.0-rc.1 a été consigné en section 1.6. Les sections 1.1 à 1.5 et 2 restent le constat daté de la 0.12.0 (non réécrit) ;
> seule la section 1.6 donne le bilan à jour (douze critères passent à « conforme, vérifié par un essai humain »).

## 1. Bilan chiffré sur les 106 critères

### 1.1 Recalcul depuis les trois rapports

Chaque rapport a été recompté critère par critère (les listes de la section 1.3 permettent de refaire l'addition). Les sous-totaux de chaque rapport sont exacts :

| Rapport | Critères | Conformes | Non conformes | Non applicables | À vérifier (humain) | Contrôle |
|---|---|---|---|---|---|---|
| A (thèmes 1 à 6) | 37 | 3 | 7 | 21 | 6 | 3 + 7 + 21 + 6 = 37 |
| B (thèmes 7 à 10) | 33 | 14 | 7 | 4 | 8 | 14 + 7 + 4 + 8 = 33 |
| C (thèmes 11 à 13) | 36 | 16 | 10 | 3 | 7 | 16 + 10 + 3 + 7 = 36 |
| **Somme brute** | **106** | **33** | **24** | **28** | **21** | 33 + 24 + 28 + 21 = 106 |

Les thèmes couvrent bien 9 + 2 + 3 + 13 + 8 + 2 + 5 + 10 + 4 + 14 + 13 + 11 + 12 = 106 critères, sans trou ni doublon entre les trois rapports.

### 1.2 Bilan consolidé (après rattachement des constats croisés)

Deux critères passent de « conforme » à « non conforme » parce qu'un constat d'un autre rapport les contredit. Les deux sont rattachés au texte de la grille
officielle RGAA 4.1.2 (lue en ligne le 2026-12-04) :

| Critère | Rapport source | Constat croisé | Raison du changement |
|---|---|---|---|
| 9.1 (B : conforme) | A, §7 | axe `p-as-heading` : un `<p>` stylé fait office de titre sur 7 écrans (`.code` « 404 » dans `PageIntrouvable.jsx`, `.k-vide-titre` dans `State.jsx`) | le test 9.1.3 exige qu'un passage de texte constituant un titre soit une balise `hx` ou `role="heading"` avec `aria-level`. B a mesuré la hiérarchie des titres existants, pas les faux titres |
| 9.2 (B : conforme) | C, observations | le portail salarié n'a pas de repère `banner` | le test 9.2.1 exige une zone d'en-tête structurée par `<header>`. Vérifié dans le code : `App.jsx:209-237` (portail) a `skip-link`, `BarreLaterale`, `nav`, `main` mais aucun `<header>` ; la gestion en a un (`BarreOutils.jsx:29`) |

Les autres constats croisés ne changent aucun statut (voir section 2.3) : `target="_blank"` (13.2 reste conforme, car 13.2.1 ne vise que l'ouverture non sollicitée ; la grille ne demande pas d'annoncer
l'ouverture dans une nouvelle fenêtre, sous réserve d'une lecture du glossaire du critère 6.1 par un humain), contenu CSS généré des cartes empilées (reste rattaché à 5.6 et 5.7, pas à 10.14).

| Statut | Somme brute | Ajustements | **Consolidé** | Part des 106 |
|---|---|---|---|---|
| Conformes (C) | 33 | -2 (9.1, 9.2) | **31** | 29,2 % |
| Non conformes (NC) | 24 | +2 | **26** | 24,5 % |
| Non applicables (NA) | 28 | 0 | **28** | 26,4 % |
| À vérifier par un humain (H) | 21 | 0 | **21** | 19,8 % |
| **Total** | **106** | | **106** | 100 % |

Par thème (consolidé) :

| Thème | Critères | C | NC | NA | H |
|---|---|---|---|---|---|
| 1 Images | 9 | 2 | 2 | 2 | 3 |
| 2 Cadres | 2 | 0 | 0 | 2 | 0 |
| 3 Couleurs | 3 | 0 | 2 | 0 | 1 |
| 4 Multimédia | 13 | 0 | 0 | 13 | 0 |
| 5 Tableaux | 8 | 0 | 3 | 4 | 1 |
| 6 Liens | 2 | 1 | 0 | 0 | 1 |
| 7 Scripts | 5 | 0 | 2 | 0 | 3 |
| 8 Éléments obligatoires | 10 | 6 | 2 | 2 | 0 |
| 9 Structure | 4 | 0 | 3 | 1 | 0 |
| 10 Présentation | 14 | 6 | 2 | 1 | 5 |
| 11 Formulaires | 13 | 6 | 3 | 0 | 4 |
| 12 Navigation | 11 | 6 | 3 | 2 | 0 |
| 13 Consultation | 12 | 4 | 4 | 1 | 3 |
| **Total** | **106** | **31** | **26** | **28** | **21** |

### 1.3 Listes pour refaire le compte

- **Conformes (31)** : 1.2, 1.9 ; 6.2 ; 8.1, 8.3, 8.4, 8.5, 8.7, 8.9 ; 10.1, 10.2, 10.4, 10.7, 10.8, 10.12 ; 11.1, 11.4, 11.5, 11.6, 11.12, 11.13 ; 12.2, 12.5, 12.6, 12.7, 12.9, 12.10 ; 13.2, 13.7, 13.8, 13.9.
- **Non conformes (26)** : 1.1, 1.8 ; 3.2, 3.3 ; 5.4, 5.6, 5.7 ; 7.3, 7.4 ; 8.2, 8.6 ; 9.1, 9.2, 9.3 ; 10.6, 10.11 ; 11.8, 11.10, 11.11 ; 12.1, 12.8, 12.11 ; 13.1, 13.3, 13.5, 13.11.
- **Non applicables (28)** : 1.4, 1.5 ; 2.1, 2.2 ; 4.1 à 4.13 ; 5.1, 5.2, 5.3, 5.8 ; 8.8, 8.10 ; 9.4 ; 10.14 ; 12.3, 12.4 ; 13.12.
- **À vérifier par un humain (21)** : 1.3, 1.6, 1.7 ; 3.1 ; 5.5 ; 6.1 ; 7.1, 7.2, 7.5 ; 10.3, 10.5, 10.9, 10.10, 10.13 ; 11.2, 11.3, 11.7, 11.9 ; 13.4, 13.6, 13.10.

### 1.4 Couverture et taux

- **Couverture d'examen par les bots** : 106 / 106 critères examinés (aucun « non testé »).
- **Couverture de verdict ferme** : 31 + 26 + 28 = **85 / 106 = 80,2 %** ; les 21 restants (19,8 %) attendent un jugement humain. (Avant ajustement : 85 aussi, 33 + 24 + 28.)
- **Taux de conformité sur critères applicables tranchés** : 31 / (31 + 26) = **54,4 %** (somme brute : 33 / 57 = 57,9 %). Ce taux ne vaut pas déclaration.
- **Bornes du taux RGAA par critère** (applicables = 106 - 28 = 78) : si les 21 critères humains sont tous non conformes, 31 / 78 = **39,7 %** ; s'ils sont tous conformes, 52 / 78 = **66,7 %**. Le taux réel est dans cette fourchette.
- Limite de méthode : le taux officiel de la méthode RGAA se calcule par page d'un échantillon ; ici le décompte est par critère sur l'ensemble de l'application (151 écrans distincts du catalogue). Les deux ne sont pas interchangeables et aucun des deux n'est publié.
- Taux par rapport (indicatifs, donnés par les rapports) : A 3 / 10 = 30 % ; B 14 / 21 = 66,7 % ; C 16 / 26 = 61,5 % (calculé ici, le rapport C ne le donne que par thème).

### 1.5 Écarts relevés entre les rapports et avec la documentation

| # | Écart | Traitement |
|---|---|---|
| E1 | Les totaux de chaque rapport sont exacts (voir 1.1), mais **9.1 et 9.2 (B : conformes) contredisent A (`p-as-heading`) et C (pas de `banner` au portail)** | Reclassés NC (1.2) ; à reconfirmer à la correction |
| E2 | **Nombre de liens `target="_blank"`** : A compte 14 (cumul sur les écrans du catalogue), C compte 5 liens distincts dans `APropos.jsx:64-116` | Même objet : 5 liens, vus sur plusieurs écrans. Retenu : 5 |
| E3 | **Temps humain du rapport A** : « environ 2 h 15 » ; la somme de ses six lignes fait 140 min = 2 h 20 (2 h 05 sans la confirmation de D1) | Somme recalculée en section 4 |
| E4 | **Taille du catalogue axe** : `ACCESSIBILITE.md` annonçait 134 entrées (268 audits) ; A et B comptaient 154 entrées (151 noms distincts, 302 audits) ; un `grep -c "nom:"` sur `ecrans.js` n'inclut pas la boucle `SECTIONS_PARAMETRAGE` | **Réconcilié (lot P5-18, 2026-12-10)** : mesuré par `bash tests/e2e/run_e2e.sh --accessibilite` sur `main` -> **166 entrées distinctes** (151 littérales + 15 sections de paramétrage), soit **332 audits axe-core** (0 violation critique, grave, moyenne ou mineure). `ACCESSIBILITE.md` mis à jour |
| E5 | **Hint de A sur 10.14** (« 10.14 pour la tâche B » à propos des cartes empilées) | B classe 10.14 non applicable (aucun contenu affiché au survol ou au focus) ; le contenu `::before` est statique. Le défaut reste rattaché à 5.6 et 5.7 |
| E6 | **Défauts « D1 » à « D13 » numérotés dans chaque rapport** : trois « D1 » différents | Renumérotés S01 à S33 en section 2, avec la correspondance |
| E7 | Le protocole cite des `optgroup` dans `Assignments.jsx` et `Comptes.jsx` (C : ce sont des `fieldset`, 0 `optgroup` dans `frontend/src`) | Corrigé dans le protocole (ligne 200) ; décompte non affecté |
| E8 | B signale la spec `10-charte.spec.js:457` (hauteur de ligne Compact 50 px au lieu de 40 px) qui échoue sur le poste de test de C | Non rattaché à un critère ; à rejouer en CI avant le lot P5-10 |

### 1.6 Essai humain partiel de la 0.13.0-rc.1 (consigné le 2026-12-05)

**Ce qui a été fait.** L'utilisateur a exécuté les sections 1 à 6 de la fiche de test de la 0.13.0-rc.1 (clavier, lecteur d'écran, contrastes et thèmes, session, PDF balisés, horodatage), sur la pile de son poste fixe, sous Chromium, avec des données fictives. Résultat déclaré par lui : **OK** à chaque section.
La section 7 de la fiche (webhooks) n'a **pas** été essayée par une personne : elle n'a pas de critère RGAA associé et ne justifie aucun changement de statut.

**Version essayée.** La 0.13.0-rc.1. La version finale 0.13.0 a le même code que la 0.13.0-rc.1 : le commit de version ne modifie que `CHANGELOG.md` (`git diff v0.13.0-rc.1 origin/main`) ; les résultats valent donc pour la 0.13.0, sous réserve de cette vérification.

**Limites de l'essai (à reprendre dans tout texte qui s'en réclame).**
- Un seul navigateur : Chromium. Ni Firefox, ni Safari.
- Lecteur d'écran : NVDA ou Narrateur, **le lecteur exact n'a pas été consigné** ; ni JAWS, ni VoiceOver, ni TalkBack.
- Contrastes et thèmes : 5 écrans (tableau de bord, tickets, matériel, paramétrage, journal), thèmes clair et sombre. Les autres écrans ne sont pas couverts par un essai humain.
- Session : avertissement et prolongation essayés ; le plafond de 12 h n'est pas essayable en pratique (noté seulement).
- PDF : documents de remise, d'échange et de restitution fictifs ; PDF de rapports et classeurs xlsx non essayés.
- Aucune personne en situation de handicap n'a participé ; ce n'est pas un audit complet des 106 critères.

**Résultat sur les critères : douze passages.** Le critère **7.1** passe de « à vérifier par un humain » à « vérifié par un essai humain ». Sur **décision de l'utilisateur** (2026-12-05), onze critères corrigés depuis la 0.12.0 et comptés « non conformes » dans la section 1.2 passent aussi à « **conforme, vérifié par un essai humain** » : 1.1, 1.8, 3.2, 3.3, 5.6, 5.7, 8.2, 9.3, 10.6, 11.11, 13.5. Les statuts « non évalué » et « non conforme » des autres critères ne changent pas.

**Périmètre commun à publier avec chaque statut ci-dessous** : « vérifié par un essai humain sur la version 0.13.0-rc.1 (code identique à la 0.13.0), sous Chromium, lecteur d'écran non consigné (NVDA ou Narrateur), données fictives, contrastes et thèmes sur 5 écrans (tableau de bord, tickets, matériel, paramétrage, journal) en clair et en sombre ; Firefox, Safari et les autres lecteurs d'écran ne sont pas essayés ». Une ligne du tableau précise ce que la fiche a réellement examiné ; quand la fiche ne l'examine qu'indirectement, la colonne « justification » le dit.

| Critère | Ancien statut | Nouveau statut | Section de la fiche | Justification et réserve connue |
|---|---|---|---|---|
| 7.1 | à vérifier (H) | conforme, vérifié par un essai humain | 1.2, 2.1, 2.3, 4.2 et 4.3 | couvert directement : compteurs du menu lus avec leur texte, focus et annonce du premier champ en erreur, boîte de fin de session au clavier (sans lecteur d'écran consigné pour cette étape). Palette Ctrl+K, onglets, autocomplétion et canevas non essayés par une personne |
| 1.1 | non conforme (NC) | conforme, vérifié par un essai humain | 2.2 | couvert directement pour la charte fictive de la page de signature de remise (texte lu page par page). **Réserves connues non levées** : charte PDF sans couche texte (dérogation assumée, `ACCESSIBILITE.md` section 2) ; 1.1 du canevas de signature « à confirmer » (S04, section 4.2) ; chartes réelles non essayées |
| 1.8 | non conforme (NC) | conforme, vérifié par un essai humain | 2.2 | couvert directement, charte fictive de la page de signature de remise ; mêmes réserves que 1.1 (ordre de lecture d'un Word complexe, chartes réelles) |
| 3.2 | non conforme (NC) | conforme, vérifié par un essai humain | 3.1 | couvert directement : texte indicatif des champs, thèmes clair et sombre, 5 écrans seulement ; mesure automatique complémentaire dans `contrastes.test.js` |
| 3.3 | non conforme (NC) | conforme, vérifié par un essai humain | 3.1 | couvert directement : flèches de tri lisibles, clair et sombre, 5 écrans seulement |
| 5.6 | non conforme (NC) | conforme, vérifié par un essai humain | 1.3 et 1.4 | décision de l'utilisateur, couvert indirectement : en-têtes parcourus au clavier (1.3) et intitulés présents devant chaque valeur en cartes empilées (1.4) ; l'association cellule / en-tête au lecteur d'écran n'est pas examinée par la fiche (contrôle automatique Chromium seulement) |
| 5.7 | non conforme (NC) | conforme, vérifié par un essai humain | 1.3 et 1.4 | décision de l'utilisateur, couvert indirectement, comme 5.6 (`scope="col"` contrôlé automatiquement, non écouté) |
| 8.2 | non conforme (NC) | conforme, vérifié par un essai humain | 1.2 et 2.1 | décision de l'utilisateur, couvert indirectement : la fiche vérifie l'effet du défaut S03 (compteurs lus avec leur texte), pas la validité du code source. **Défaut S11 corrigé dans le code** (PR #459) : première option vide « Choisir... » et état initial vide dans `DepartParcours.jsx`, `MesTickets.jsx` et `Tickets.jsx`, garde statique `frontend/src/selectsObligatoires.test.js` |
| 9.3 | non conforme (NC) | conforme, vérifié par un essai humain | 2.1 | couvert directement pour le menu principal (annoncé comme liste, page courante signalée) ; les autres listes de l'application ne sont pas examinées par la fiche |
| 10.6 | non conforme (NC) | conforme, vérifié par un essai humain | 3.1 | couvert directement : liens de « Mes tickets » lisibles ; la distinction avec le texte voisin n'est pas mesurée par la fiche (soulignement contrôlé par `contrastes.test.js`) |
| 11.11 | non conforme (NC) | conforme, vérifié par un essai humain | 2.3 | couvert directement : message de champ en français, focus sur le premier champ en erreur, annonce ; un seul formulaire essayé (création d'un salarié) |
| 13.5 | non conforme (NC) | conforme, vérifié par un essai humain | 2.4 | couvert directement : colonne « Détail » du journal lue en phrases, sans `->` ni `nature=` |

Bilan à jour :

| Statut | Avant (0.12.0, 1.2) | Après essai | Part des 106 |
|---|---|---|---|
| Conformes (C) | 31 | **43** (dont 12 vérifiés par un essai humain) | 40,6 % |
| Non conformes (NC) | 26 | **15** | 14,2 % |
| Non applicables (NA) | 28 | **28** | 26,4 % |
| À vérifier par un humain (H), notés « non évalués par un humain » | 21 | **20** | 18,9 % |
| **Total** | **106** | **106** | 100 % |

- Conformes (43) : 1.1, 1.2, 1.8, 1.9 ; 3.2, 3.3 ; 5.6, 5.7 ; 6.2 ; 7.1 ; 8.1, 8.2, 8.3, 8.4, 8.5, 8.7, 8.9 ; 9.3 ; 10.1, 10.2, 10.4, 10.6, 10.7, 10.8, 10.12 ; 11.1, 11.4, 11.5, 11.6, 11.11, 11.12, 11.13 ; 12.2, 12.5, 12.6, 12.7, 12.9, 12.10 ; 13.2, 13.5, 13.7, 13.8, 13.9.
- Non conformes (15) : 5.4 ; 7.3, 7.4 ; 8.6 ; 9.1, 9.2 ; 10.11 ; 11.8, 11.10 ; 12.1, 12.8, 12.11 ; 13.1, 13.3, 13.11.
- Verdict ferme : 43 + 15 + 28 = **86 / 106 = 81,1 %** ; 20 critères (18,9 %) attendent encore un jugement humain.
- Taux sur critères applicables tranchés : 43 / (43 + 15) = **74,1 %** (31 / 57 = 54,4 % avant). Il ne vaut pas déclaration.
- Bornes du taux par critère (applicables = 78) : tous les critères restants non conformes 43 / 78 = **55,1 %** ; tous conformes 63 / 78 = **80,8 %**. Le taux n'est toujours **pas publiable** : les 11 passages décidés par l'utilisateur reposent en partie sur un essai indirect (5.6, 5.7, 8.2), et des réserves subsistent pour 1.1 ; le défaut S11 (8.2) est corrigé dans le code (PR #459).
- Liste des critères à vérifier restants (20) : 1.3, 1.6, 1.7 ; 3.1 ; 5.5 ; 6.1 ; 7.2, 7.5 ; 10.3, 10.5, 10.9, 10.10, 10.13 ; 11.2, 11.3, 11.7, 11.9 ; 13.4, 13.6, 13.10.
- Le **statut global reste « non conforme »** : 15 critères non conformes, 20 non évalués, un essai partiel, et la déclaration engage l'organisme (section 6).

**Critères examinés puis laissés inchangés (raisons).**

| Critère | Statut gardé | Pourquoi l'essai ne suffit pas |
|---|---|---|
| 7.5 (messages de statut) | à vérifier | la fiche n'essaie pas l'annonce de « Enregistré » ni des messages de statut (ligne 9 de la section 4 ci-dessous) |
| 10.13 (contenu au survol ou au focus) | à vérifier | la fiche 3.3 vérifie que l'information des infobulles est visible sans survol, pas la fermeture, le maintien ni le survol du contenu ; la question 10.13 de la ligne 13 porte sur l'autocomplétion, non essayée |
| 13.4 (document bureautique, version accessible) | à vérifier | la fiche 5 examine le balisage du PDF, pas l'équivalence d'information entre le PDF et l'écran (ligne 18) |
| 3.1 (information par la couleur) | à vérifier | la fiche 3 mesure lisibilité et reflow, pas l'usage de la couleur seule (étape en retard, orange) |
| 11.2 (étiquettes pertinentes) | à vérifier | la fiche 2.3 vérifie le nom du champ en erreur, pas la pertinence des étiquettes du Paramétrage |
| 13.1 (limite de temps) | non conforme | la session est prolongeable (fiche 4 OK) mais plafonnée à 12 h ; le test 13.1.4 demande 20 h ou une limite supprimable ; les notifications de 6 s restent une dérogation assumée |
| 13.3 (documents bureautiques accessibles) | non conforme | les PDF de remise, d'échange et de restitution ont été balisés et essayés (fiche 5), mais les PDF de rapports et les classeurs xlsx ne le sont pas (S16, S17) |
| 9.1, 9.2, 10.11, 11.8, 11.10, 12.8, 13.11, 7.4, 8.6, 5.4 | non conforme | défauts S11 à S33 non corrigés ou non examinés par la fiche |
| 1.3, 1.6, 1.7, 5.5, 6.1, 7.2, 10.3, 10.5, 10.9, 10.10, 11.3, 11.7, 11.9, 13.6, 13.10 | à vérifier | aucune étape de la fiche ne les examine |

## 2. Défauts dédoublonnés et priorisés

33 défauts (31 relevés bruts : A 9, B 9, C 13 ; plus 3 constats croisés ; moins 1 doublon fusionné : le canevas de signature, relevé par A et B) :
**1 bloquant (à confirmer), 5 majeurs, 27 mineurs.**
Gravité : bloquant (empêche l'accès à la fonction), majeur (gêne forte), mineur. Les gravités sont celles des bots auditeurs, à relire.
Correspondance : `A-Dn`, `B-Dn`, `C-Dn` = défaut n du rapport A, B ou C ; `croisé` = constat annexe d'un rapport rattaché ici au bon critère.

### 2.1 Bloquant et majeurs

| # | Gravité | Critères | Écran(s) | Fichiers | Correctif probable | Source |
|---|---|---|---|---|---|---|
| S01 | **bloquant, confirmé par le constat D1 (#433) ; corrigé par le lot P5-1 (texte extrait de la charte, à requalifier par l'audit humain ; PDF sans couche texte : dérogation assumée, voir `docs/ACCESSIBILITE.md`)** | 1.1, 1.8 | `/signer/{token}` (charte avant signature), `/renouveler`, aperçu de charte (Paramétrage, chartes) | `frontend/src/components/PolicyViewer.jsx:52-54`, `pages/Sign.jsx:180-182`, `Renouveler.jsx`, `Policies.jsx`, backend `apparence_chartes_api.py` | Une charte DOCX ou PDF n'est montrée qu'en images (`alt="Charte, page N sur M"`) : le texte signé n'est pas lisible au lecteur d'écran. Servir aussi le texte extrait (zone « Texte de la charte » déjà utilisée pour les chartes texte) ou un PDF balisé téléchargeable | A-D1 (lecture du code, non rejoué : charte DOCX hors jeu fictif) |
| S02 | majeur | 5.6, 5.7 | tous les tableaux de données à 760 px et moins (37 écrans étroits sur 47) | `frontend/src/styles.css:597-614`, `components/charte/Tableau.jsx:115,123-124`, `ThTri.jsx` | En cartes empilées `thead` est en `display: none` : plus aucun `columnheader` dans l'arbre d'accessibilité, le titre de colonne n'est qu'un `::before`. Garder les `<th>` (masquage visuel `visually-hidden`), rôles `table/row/cell/columnheader` explicites si `display: block` les efface (Safari), retirer ou rendre décoratif le `::before` | A-D2 |
| S03 | majeur | 8.2, 7.1 (H) | 129 écrans connectés (menu) | `frontend/src/components/NavPrincipale.jsx:68,83,103,117` | 770 `<span class="k-nb-menu" aria-label="4 à traiter">` : `aria-label` interdit sur un `span` sans rôle, le nom est ignoré par certains lecteurs (le compteur est lu « 4 »). Remplacer par un texte `visually-hidden` | B-D1 |
| S04 | majeur (bloquant tant que la signature manuscrite est obligatoire) | 7.3, 1.1, 13.10 (H) | `/signer/{token}`, `/signer/remise/{id}` | `frontend/src/components/SignaturePad.jsx:117-127`, `pages/Sign.jsx:198` | Le canevas ne se pilote qu'au pointeur ; l'alternative (mode confirmation) est un réglage serveur, pas un choix de l'utilisateur. Rôle et état annoncés (`role="img"` ou `application`, « vide » / « tracé »), pilotage au clavier (flèches, Espace pour poser le stylet, Effacer), alternative documentée | B-D2 + A-D9 (fusionnés) |
| S05 | majeur | 13.3 (et 13.4 H) | PDF scellés de remise et de restitution | `backend/app/pdfgen.py:60`, `remise_service.py`, `routers/assignments.py:550-566` | PDF non balisé (ni `/StructTreeRoot` ni `/MarkInfo`), sans `/Lang` ni `/DisplayDocTitle`, image de signature sans `/Alt` (9 PDF contrôlés avec pypdf). Le balisage doit être fait **avant** le scellement PAdES (toute retouche après signature l'invalide) ; langue `fr-FR`, titre affiché, mention de l'alternative HTML près du bouton | C-D1 |
| S06 | majeur | 11.11 | tout formulaire dont le serveur renvoie une 422 (vu : « Nouveau compte ») | `frontend/src/api.js:135-141`, `pages/Comptes.jsx:322`, `Sign.jsx:67`, `Renouveler.jsx:36` et les 15 formulaires qui affichent `errFeuille` | Message d'erreur en JSON brut (`{"detail":[{"type":"value_error",...}]}`), focus perdu sur `body`. Formater `detail` (liste) en phrase, relier le message au champ, focus sur le premier champ en erreur ; ne pas rendre un `detail` non chaîne tel quel (risque d'échec de rendu React dans `Sign.jsx` et `Renouveler.jsx`) | C-D2 |

### 2.2 Mineurs

| # | Critères | Écran(s) | Fichiers | Défaut et correctif probable | Source |
|---|---|---|---|---|---|
| S07 | 13.1 | tous (session de 240 min, réglable 30 min à 12 h) | `backend/app/auth.py:302-355`, `routers/auth.py`, `frontend/src/api.js:71-74`, `auth.jsx` | Aucun avertissement avant l'expiration ni prolongation (le test officiel 13.1.4 demande de pouvoir supprimer ou augmenter la limite, ou une limite d'au moins 20 h). Avertissement environ 2 min avant, bouton « Prolonger » ; **décision utilisateur : acceptée** | C-D8 |
| S08 | 13.1 | notifications (succès et information retirées après 6 s, erreurs conservées) | `components/Notifications.jsx:24,45` | **Dérogation assumée** (section 3) : aucune correction | C-D9 + B-O5 |
| S09 | 12.11, 10.13 (H) | `/utilisateurs` (Dernière activité), Paramétrage > Intégrations, assistant « Nouveau jeton » | `pages/Users.jsx:365`, `components/charte/Tableau.jsx:115`, `ThTri.jsx:29-31`, `pages/ParametresJetons.jsx:196,229`, `AssistantNouveauJeton.jsx:383` | Aide fournie par `title` natif, non affichée au clavier. **Dérogation assumée** (section 3) ; seule vérification demandée : aucune information essentielle uniquement dans un `title` (à `ParametresJetons.jsx:196,229`, C relève que l'aide n'est reprise nulle part ailleurs) | C-D7 |
| S10 | 11.10 | tous les formulaires (20 champs `required`) | `components/charte/Champ.jsx` | Caractère obligatoire non indiqué visuellement (attribut natif seul) ; erreurs personnalisées non reliées au champ (`aria-invalid`, `aria-describedby` absents sauf `ParametresPostes.jsx:147`). Mention visible dans `Champ`, `aria-invalid` + `aria-describedby` | C-D3 |
| S11 | 8.2, 11.10 | départ (motif), portail (nature) | `pages/DepartParcours.jsx:243`, `pages/MesTickets.jsx:152` | `select required` dont la première option n'est pas vide : « obligatoire » sans effet. Option vide « Choisir... ». **Corrigé** (PR #459) : première option vide et état initial vide dans les trois écrans (`DepartParcours.jsx`, `MesTickets.jsx`, `Tickets.jsx`), garde statique `frontend/src/selectsObligatoires.test.js` | B-D9 |
| S12 | 8.2 | Paramétrage > E-mails | `pages/parametres/ThemeSupport.jsx:172-180` | `label.k-case-phrase` contient une case et un champ numérique (deux contrôles) : sortir le champ ou `aria-labelledby` | B-D8 |
| S13 | 11.8 | `/tickets` feuille « Nouveau ticket », portail | `pages/Tickets.jsx`, `MesTickets.jsx` | 78 options de types mêlés (PC, téléphones) sans `optgroup` : regrouper par type d'actif | C-D4 |
| S14 | 12.1 | portail salarié (3 entrées de menu) | `frontend/src/App.jsx:74` (`ROUTES_PORTAIL`), `:209-237` | Un seul système de navigation, ni recherche ni plan du site ; la palette Ctrl+K (valide côté gestion, décision utilisateur) n'existe pas au portail. Plan du site ou recherche : **décision D-1** | C-D5 |
| S15 | 12.8 | `/materiel`, boîte « Supprimer la sélection... » (et lot « Réformer ») | `pages/Assets.jsx:159-184,356-357`, `components/charte/DialogueSuppression.jsx` | À la fermeture (Échap ou Annuler) le focus tombe sur `body` : le déclencheur est `disabled` pendant l'ouverture. Ne pas le désactiver ou rendre le focus explicitement | C-D6 |
| S16 | 13.3 | PDF de rapports (détentions, prévisions, statistiques, revue des accès, charte) | `routers/reports.py:114`, `previsions.py:198`, `stats.py:274`, `revue_acces.py:265`, `charte.py:209` | Mêmes défauts de balisage et de langue ; alternative CSV, xlsx ou HTML non signalée près du bouton | C-D10 |
| S17 | 13.3 | classeurs xlsx | `backend/app/xlsx_io.py:175,213-236` | Pas d'objet tableau Excel, pas de titre, en-têtes sans accents (`Acces`, `Salarie`) | C-D11 |
| S18 | 13.5 | Journal d'audit, colonne « Détail » | `pages/Audit.jsx:56`, `backend/app/tickets.py:444,598,729` | Chaînes brutes `a->b` et `cle=valeur` lues telles quelles : libellés lisibles à l'affichage sans changer le format stocké | C-D12 |
| S19 | 13.11 | autocomplétion (type, marque, modèle, service) | `components/Autocomplete.jsx:122` | Choix déclenché à l'appui souris (`onMouseDown`), non annulable : `onClick`, garder `onMouseDown` pour `preventDefault` (comme `Palette.jsx`) | C-D13 |
| S20 | 5.4 | À propos (licences), carte de confirmation (2 tableaux), « À valider », suppression en lot (matériel, salariés), demande de poste | `APropos.jsx:123`, `CarteConfirmation.jsx:49,69`, `AValider.jsx:74`, `DemandePoste.jsx:113`, `Assets.jsx:507`, `Users.jsx:825,857` | 14 tableaux sans `<caption>` ni nom : `<caption className="visually-hidden">` | A-D3 |
| S21 | 3.2 | placeholders, thème sombre (47 écrans, 75 champs) | `frontend/src/styles.css` (autour de la ligne 733) | 4,11:1 (seuil 4,5:1) : règle `::placeholder { color: var(--muted); opacity: 1 }` et test dans `contrastes.test.js` | A-D4 |
| S22 | 3.3 | en-têtes triables (matériel, salariés, remises, feuilles) | `styles.css:371` | Indicateur de tri inactif « ⇕ » à 1,96:1 (clair) et 2,49:1 (sombre) à cause de `opacity: .45` : `var(--muted)` | A-D5 |
| S23 | 3.2 (à confirmer) | feuille « jeton », filtres, aide | `styles.css` (`.k-btn-discret`, `.k-aide`, `.k-assist-sous`) | Mesures sur pixels sous 4,5:1, méthode bruitée : mesurer à la pipette, puis relever les jetons `--muted` | A-D6 |
| S24 | 6.1 | accueil (cartes chiffres, 26 liens) | `components/charte/CarteChiffre.jsx:53-58` | Intitulé visible « 79% » (SVG) différent du nom accessible « , 79 % » (test 6.1.5) : même texte des deux côtés | A-D7 |
| S25 | 5.7 (à confirmer) | tableaux triables | `components/ThTri.jsx:29` | `<th>` triables sans `scope="col"` | A-D8 |
| S26 | 7.4 | `/acces` | `pages/Acces.jsx:216` (confirmation ligne 139) | Changer le `select` « Période de revue » ouvre une boîte et déplace le focus sans prévenir : bouton « Appliquer » ou aide dans le champ | B-D3 |
| S27 | 8.6 | `/confirmations/{id inexistant}` | `frontend/src/nav.js`, `pages/Confirmation.jsx` | Titre de document « Confirmation » pour une page « Page introuvable » | B-D4 |
| S28 | 9.3, 10.3 | écrans connectés | `components/NavPrincipale.jsx` | Menu principal en suite de liens sans `ul`/`li` : `<ul>`/`<li>` | B-D5 |
| S29 | 10.6 | portail, « Mes tickets » | `pages/MesTickets.jsx`, `styles.css` | Liens d'intitulés de tickets non soulignés, 2,66:1 contre le texte voisin : souligner ou foncer au-delà de 3:1 | B-D6 |
| S30 | 10.11 (et obs. O1 sur 10.12) | `/a-valider` à 320 px ; 20 écrans à 320 px avec espacements 1.4.12 | `pages/AValider.jsx:82`, `styles.css` (`.k-btn` en `white-space: nowrap`) | `th > span.visually-hidden` sort du conteneur défilant (441 px de défilement de page) : `position: relative` sur le conteneur ; boutons `nowrap` qui débordent avec les espacements | B-D7 + B-O1 |
| S31 | 9.1 | 7 écrans (404, états vides) | `pages/PageIntrouvable.jsx` (`.code`), `components/State.jsx` (`.k-vide-titre`) | Un `<p>` stylé fait office de titre (axe `p-as-heading`) : `<h2>` ou `role="heading"` avec niveau | croisé (A §7) |
| S32 | 6.1 (H), recommandation | `/a-propos` | `pages/APropos.jsx:64-116` | 5 liens `target="_blank"` (`rel="noopener noreferrer"`) sans mention « nouvelle fenêtre » dans l'intitulé. **Pas un échec de 13.2** (la grille ne l'exige pas) ; bonne pratique peu coûteuse, à confirmer avec la question 6.1 de la fiche humaine | croisé (A §7, C) |
| S33 | 9.2 | portail salarié | `frontend/src/App.jsx:209-237` | Pas de `<header>` (repère `banner`) ; la gestion en a un via `BarreOutils` | croisé (C, observations) |

Observations non classées en défaut (à arbitrer, extraites de B) : O2 `span.k-chiffre-n` déborde de 4 px à 200 % de police (sans troncature) ; O3 page vide sans JavaScript et sans `<noscript>` (7.2, humain) ; O4 `landmark-unique` sur 13 écrans, dont `Acces.jsx:253` (intégré au lot P5-11).

### 2.3 Rattachement des constats croisés

| Constat | Vu par | Critère retenu | Statut |
|---|---|---|---|
| `p-as-heading` (axe, bonnes pratiques) | A §7 | 9.1 (test 9.1.3), thème 9 | S31, 9.1 -> NC |
| `target="_blank"` sans annonce (5 liens, 14 occurrences cumulées) | A §7, C | 6.1 (nom de lien, humain) ; **pas 13.2** (13.2.1 ne vise que l'ouverture non sollicitée, 0 `window.open`) | S32, recommandation |
| Pas de `banner` au portail | C | 9.2 (test 9.2.1, balise `<header>`) | S33, 9.2 -> NC |
| Contenu CSS généré des cartes empilées | A §7 | 5.6, 5.7 (pas 10.14) | S02 |
| `select required` sans option vide | B §7 | 11.10 en plus de 8.2 | S11 |
| `color-contrast` `incomplete` sur `.k-chevron` (99 écrans) | B §7 | 3.2, élément `aria-hidden` : sans effet | aucun |
| Notifications retirées après 6 s | B-O5, C | 13.1 | S08, dérogation |
| Canevas de signature | A (1.1), B (7.3), C (13.10) | 7.3 (NC), 1.1 (à confirmer), 13.10 (H) | S04 |

## 3. Dérogations assumées (décisions de l'utilisateur, 2026-12-04)

Vocabulaire : en droit, la « dérogation » du RGAA est surtout la charge disproportionnée, qui demande une évaluation écrite. Ce qui est décidé ici est une
**non-conformité connue et assumée, avec justification**. Les critères concernés **restent comptés non conformes** dans le bilan ; ils sont publiés comme tels
dans la déclaration (section 6).

| Sujet | Critères | Décision | Justification pour la déclaration | Condition |
|---|---|---|---|---|
| Infobulles `title` natives (affichage au survol à la souris seulement) | 12.11 (NC), 10.13 (H) | Conserver, ne pas refaire en composant accessible | L'infobulle ne porte qu'un complément (aide à l'usage, ex. « Trier par cette colonne ») ; le même contrôle garde son nom accessible et son libellé visible ; la fonction ne dépend pas de l'infobulle | Lot P5-15 : vérifier qu'**aucune information essentielle** ne tient seulement dans un `title` (à examiner en premier : `ParametresJetons.jsx:196,229`, `AssistantNouveauJeton.jsx:383`, `Users.jsx:365`) et rendre visible celles qui le sont |
| Notifications de 6 s (succès et information ; les erreurs persistent) | 13.1 (NC) | Rien à faire | Message de confort qui confirme une action dont le résultat est visible à l'écran ; les erreurs, elles, restent affichées jusqu'à fermeture ; la zone d'annonce `role="status"` / `role="alert"` est permanente | À reverifier au lot P5-15 : qu'aucune information utile ne soit uniquement dans un toast. Note : les tests officiels 13.1.1 à 13.1.4 visent le rafraîchissement, la redirection et la limite de session, pas les messages temporaires ; la qualification finale revient à l'auditeur humain |
| Palette Ctrl+K = moteur de recherche | 12.1, 12.5 | Validé côté gestion | Un champ de recherche accessible (`button.k-recherche` + palette `combobox` / `listbox`) sur toutes les routes de la gestion, à la même place | Ne règle pas le portail salarié (S14, décision D-1) |
| Avertissement de fin de session (accepté, ce n'est pas une dérogation) | 13.1 (13.1.4) | Intégré au plan P5 (lot P5-8) | Message environ 2 min avant l'expiration, bouton « Prolonger », prolongation seulement sur action de la personne | Voir le lot P5-8 et la décision D-4 |

## 4. Fiche « ce que l'humain doit faire »

Seuls restent à l'humain les jugements qu'un bot ne peut pas porter (écoute réelle d'un lecteur d'écran, pertinence, ressenti). Mise en place commune (pile jetable
et comptes fictifs : protocole §6.1 et §6.2, une seconde pile avec `KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE=false` pour la signature) : **30 min**.

> **État au 2026-12-05** : les lignes 6 (1.1 et 1.8, charte fictive) et 7 (critère 7.1) sont traitées par l'essai humain de la 0.13.0-rc.1 (section 1.6, sous Chromium, lecteur d'écran non précisé, et non avec NVDA + Firefox ni VoiceOver iOS comme la ligne 7 le prévoyait). Les autres lignes (1 à 5, 8 à 20) et les réserves R restent à faire.

| # | Critère(s) | Écran et chemin | Question précise | Durée |
|---|---|---|---|---|
| 1 | 1.3 | `/parametres?onglet=apparence` (menu, connexion), `?onglet=pdf` (aperçu), fiche de ticket avec pièce jointe | Chaque alternative (« Icône actuelle dans le menu », « Logo actuel », « Aperçu de l'accusé ») dit-elle ce que l'image apporte ? Le nom de fichier d'une pièce jointe suffit-il ? | 15 min |
| 2 | 1.6, 1.7 | `/statistiques?vue=tickets` au lecteur d'écran ; anneau et jauge du score de préparation (`/parametres?onglet=integrations`) | Comprend-on les tendances de la courbe à l'écoute (titre et description) ? La bascule Tableau est-elle un équivalent suffisant ? L'aperçu PDF de 520 x 735 px a-t-il besoin d'une description détaillée ? | 30 min |
| 3 | 3.1 | `/arrivee/{id}`, `/depart/{id}` | L'étape courante est-elle repérable sans percevoir l'orange ? Le détail d'une étape en retard dit-il « en retard » en toutes lettres ? | 20 min |
| 4 | 5.5 | 53 intitulés de tableaux (liste au rapport A, §6-4) | Chaque intitulé (notamment « Types », « Services », « Tickets ») identifie-t-il le tableau dans sa page ? | 30 min |
| 5 | 6.1 | `/sorties`, `/renouvellements`, `/besoins`, carte chiffres de l'accueil, `/a-propos` | Dans la liste des liens (NVDA, touche K), chaque « Renouveler » est-il compréhensible grâce à la ligne ? Faut-il annoncer « nouvelle fenêtre » (S32) ? | 30 min |
| 6 | 1.1, 1.8 (confirmation de S01) | téléverser une charte DOCX fictive, ouvrir `/signer/{token}` avec NVDA | Qu'est-ce qui est lu de la charte ? (facultatif si le lot P5-0 confirme déjà par l'arbre d'accessibilité) | 15 min |
| 7 | 7.1 | connexion `informatique`, Tab dans le menu ; NVDA + Firefox, VoiceOver iOS | Les compteurs sont-ils lus « 4 à traiter » (S03) ? | 30 min |
| 8 | 7.2 | écran de signature, mode confirmation, tout au clavier, NVDA + Firefox | Le mode confirmation est-il une alternative équivalente et accessible au canevas ? Que faire de la page vide sans JavaScript (O3) ? | 15 min |
| 9 | 7.5 | carte du Paramétrage, « Mot de passe oublié », notifications | L'enregistrement annonce-t-il « Enregistré » ? (le test du bot n'a rien capté) | 30 min |
| 10 | 10.3 | écrans E3, E4, E7, E10 sans feuille de style | L'ordre et le sens restent-ils compréhensibles, menu compris ? | 20 min |
| 11 | 10.5 | feuilles de style (69 règles de fond sans couleur de texte, 110 de couleur sans fond) | Accepte-t-on qu'une couleur héritée de `body` satisfasse la règle ? (arbitrage de lecture, pas une écoute) | 10 min |
| 12 | 10.9, 10.10 | badges, pastilles, compteurs | Aucune information portée par la seule forme, taille ou position ? L'implémentation est-elle pertinente ? | 20 min |
| 13 | 10.13 | champ central de l'accueil, autocomplétion | Les suggestions ouvertes au focus se ferment-elles à Échap sans déplacer le focus ? (les infobulles `title` relèvent de la dérogation, section 3) | 10 min |
| 14 | 11.2 | `/parametres` (Référentiels, E-mails), NVDA en mode formulaire | Les étiquettes douteuses (« Nouveau catégorie », « Id interne », champs en phrase) sont-elles compréhensibles seules ? | 30 min |
| 15 | 11.3 | tickets (`Titre` / `Objet`), `Rechercher` / `Filtrer`, entités | Ces champs de même fonction doivent-ils porter le même libellé ? | 15 min |
| 16 | 11.7 | légendes des 12 groupes (rapport C §6.1) | Chaque légende est-elle pertinente ? | 10 min |
| 17 | 11.9 | `/materiel`, `/besoins`, `/sorties` (liste des boutons, NVDA+F7) | Le contexte de ligne suffit-il pour « Reporter... » x10, « Restituer et signer » x4 ? | 20 min |
| 18 | 13.4 | `/remises` > « PDF scellé », comparé à `/signer/remise/{id}` et à la fiche salarié | L'écran donne-t-il toutes les informations du PDF scellé (charte, horodatage, état scellé, méthode) ? | 30 min |
| 19 | 13.6 | Mon compte (raccourcis), frise de `/arrivee/{id}` | « Étape 2 (en cours) » et « ↑ ↓ Début Fin » sont-ils restitués de façon compréhensible ? | 20 min |
| 20 | 13.10 | pile en mode confirmation, `/signer/remise/{id}`, cocher et valider au clavier | La signature manuscrite est-elle un geste essentiel ? L'alternative par réglage serveur est-elle acceptable ? | 30 min |
| | **Sous-total, 21 critères** | | | **430 min = 7 h 10** |
| R | Réserves sur critères déjà tranchés : 8.6 (écarts de titres, 10 min), 10.4 (lecture à 200 %, 20 min), 10.7 (focus des champs date, 10 min) | voir rapport B §6 Q4, Q6, Q8 | | 40 min |
| M | Mise en place des piles et comptes fictifs | | | 30 min |
| | **Total estimé** | | | **500 min = 8 h 20** |

Estimations non mesurées (aucune des durées des rapports n'a été chronométrée). Plusieurs lignes se font dans la même session NVDA, donc le total peut baisser.
Pour mémoire, le protocole complet de départ chiffrait ~38 h (estimation non mesurée) ; cette fiche n'en est que le reste.
Ordre conseillé : les corrections de P5 qui changent le résultat d'un critère (S03, S04, S28) **avant** les lignes 7, 8, 20, pour éviter d'écouter deux fois.

## 5. Plan P5 en lots

Niveaux (voir [METHODE-DEV.md](METHODE-DEV.md)) : T0 documentation, T1 interface et fonctionnalité courante, T2 sécurité, signature, verrous, migrations, contrat `/v1`.
Chaque lot : une branche et une PR (`fix(a11y)`, `test(a11y)` ou `docs(a11y)`), `CHANGELOG.md`, captures et documentation à jour si l'écran change, tests qui échouent avant et passent après,
`tests/hygiene_check.py` et CI verts. Les jours-bot comprennent la documentation et les captures. Bots : **Claude-Sonnet** pour les droits, la sécurité et la session ;
**Mistral** pour l'interface et les tests ; pour tout lot T2, relecture sécurité par un second bot (autre modèle) incluse dans l'estimation.

| Lot | Intitulé | Niveau | Bot | j-bot | Dépend de |
|---|---|---|---|---|---|
| P5-0 | Confirmation de S01 (charte lisible ou non) | T1 (test) | Mistral | 0,5 | rien |
| P5-1 | Charte DOCX/PDF lisible au lecteur d'écran | T1 | Mistral | 2 | P5-0, D-5 |
| P5-2 | Compteurs du menu (`aria-label` sur `span`) et menu en liste | T1 | Mistral | 0,75 | rien |
| P5-3 | Tableaux empilés : en-têtes conservés, `scope` | T1 | Mistral | 1,5 | rien |
| P5-4 | Canevas de signature pilotable au clavier | T2 | Mistral + relecture Claude-Sonnet | 2,25 | D-2 |
| P5-5a | Étude de faisabilité du PDF balisé avant scellement | T0 | Claude-Sonnet | 1 | D-3 |
| P5-5b | PDF scellés de remise et de restitution balisés, langue `fr-FR` | T2 | Claude-Sonnet + relecture second bot | 4,5 | P5-5a |
| P5-6 | PDF de rapports et classeurs xlsx | T1 | Claude-Sonnet | 1,5 | P5-5a |
| P5-7 | Erreurs 422 lisibles et focus | T1 | Mistral | 1 | rien |
| P5-8 | Avertissement de fin de session et prolongation | T2 | Claude-Sonnet + relecture second bot | 1,75 | D-4 |
| P5-9 | Formulaires : obligatoire visible, `aria-invalid`, `select`, étiquettes | T1 | Mistral | 1,25 | P5-7 |
| P5-10 | Feuille de styles : placeholder, tri, contrastes, liens, 320 px | T1 | Mistral | 1,5 | rien |
| P5-11 | Focus, saisie et regroupements (4 fichiers de pages) | T1 | Mistral | 1 | rien |
| P5-12 | Structure : titres, repère `banner`, titre de page, chiffre, lien externe | T1 | Mistral | 0,75 | P5-2 |
| P5-13 | Légendes de tableaux (`caption`) | T1 | Mistral | 0,5 | P5-3 |
| P5-14 | Journal d'audit lisible | T1 | Mistral | 0,5 | rien |
| P5-15 | Infobulles : aucune information essentielle seule ; toasts | T1 | Mistral | 0,5 | rien |
| P5-16 | Navigation du portail salarié | T1 | Mistral | 0,5 | D-1, P5-12 |
| P5-17 | Sondes de non-régression versionnées (validateur HTML, `ariaSnapshot`, `best-practice`) | T1 (tests) | Mistral | 1,5 | P5-2, P5-3 |
| P5-18 | Documentation, captures et déclaration d'accessibilité | T0 | Mistral | 0,5 | tous, audit humain |
| | **Total : 20 lots** | | | **25,25** | |

Hors total : les 8 h 20 de l'humain (section 4) ; une marge d'incertitude de +/- 30 % est raisonnable (estimations non mesurées, risque principal : P5-5b).
Séquence conseillée : vague 1 (indépendants, en parallèle si l'utilisateur l'autorise) P5-0, P5-2, P5-3, P5-7, P5-10, P5-11, P5-14, P5-15 ;
vague 2 P5-1, P5-9, P5-12, P5-13, P5-16, P5-17 ; vague 3 (T2, une à la fois) P5-8, P5-4, puis P5-5a, P5-5b, P5-6 ; vague 4 P5-18 après l'audit humain.

### 5.1 Fiches de lot

**P5-0 - Confirmation de S01.** *But* : prouver ou écarter que la charte DOCX n'est lisible qu'en images. *Fichiers* : un test Playwright jetable ou versionné
(`tests/e2e/accessibilite/`), une charte DOCX fictive du jeu `DEMO-*`, `PolicyViewer.jsx` en lecture. *Fini quand* : l'arbre d'accessibilité (`ariaSnapshot`) de `/signer/{token}` et de l'aperçu de charte est
consigné (texte lisible : oui ou non) et, si non, un test rouge le reproduit. *Niveau* T1. *Estimation* 0,5 j. *Bot* Mistral. *Dépendances* aucune. *Risques* : le jeu fictif n'a pas de charte DOCX (à créer) ; un bot ne remplace pas
l'écoute NVDA (fiche humaine n° 6).

**P5-1 - Charte lisible.** *But* : le texte signé est lisible sans voir les images. *Fichiers* : `components/PolicyViewer.jsx`, `pages/Sign.jsx`, `Renouveler.jsx`, `Policies.jsx`,
`backend/app/apparence_chartes_api.py` (extraction du texte). *Fini quand* : la page de signature expose le texte de la charte en plus des images (ou un PDF balisé téléchargeable), le test de P5-0 passe, une charte DOCX et une charte PDF fictives sont couvertes,
captures mises à jour. *Niveau* T1 (le texte extrait est un contenu affiché, aucune donnée nouvelle ; si l'extraction touche l'empreinte de la charte signée, passer en T2). *Estimation* 2 j. *Bot* Mistral. *Dépendances* P5-0 confirmé, décision D-5.
*Risques* : extraction fidèle du DOCX (tableaux, listes) ; le texte affiché doit rester celui dont l'empreinte est signée.

**P5-2 - Menu.** *But* : compteurs lus avec leur sens et menu en vraie liste. *Fichiers* : `components/NavPrincipale.jsx`, `styles.css` (si la liste change le rendu). *Fini quand* : plus aucun `aria-label` sur un `span` sans rôle
(contrôle statique ajouté à `accessibiliteStatique.test.js` et validateur HTML : 0 erreur sur ce point), menu en `ul`/`li`, rendu visuel inchangé (captures avant et après), axe vert. *Niveau* T1. *Estimation* 0,75 j. *Bot* Mistral.
*Dépendances* aucune. *Risques* : raccourcis clavier et focus du menu mobile ; styles des `li`.

**P5-3 - Tableaux empilés.** *But* : en cartes empilées, chaque cellule reste associée à son en-tête. *Fichiers* : `styles.css:597-614`, `components/charte/Tableau.jsx`, `components/ThTri.jsx` (+ `scope="col"`). *Fini quand* :
`ariaSnapshot` des 47 écrans étroits montre des `columnheader` (ou équivalent testé), le `::before` n'est plus la seule source du titre de colonne, aucun changement visuel à 390 et 320 px (captures), suites responsive et clavier vertes.
*Niveau* T1. *Estimation* 1,5 j. *Bot* Mistral. *Dépendances* aucune. *Risques* : `display: block` efface les rôles de tableau (Safari, VoiceOver) : le correctif ne se prouve qu'au lecteur d'écran (fiche humaine) ; Chromium seul en test.

**P5-4 - Canevas au clavier.** *But* : une personne qui n'utilise pas de pointeur peut tracer ou valider sa signature sans affaiblir la preuve. *Fichiers* : `components/SignaturePad.jsx`, `pages/Sign.jsx`, `docs/ACCESSIBILITE.md` (section 2),
tests `06-scellement.spec.js`. *Fini quand* : le canevas a un nom, un rôle et un état annoncés, se pilote au clavier (flèches, Espace pour poser ou lever le stylet, Effacer), le tracé produit la même image d'entrée que la souris,
test E2E clavier vert, rien ne change dans le PDF scellé ni dans l'empreinte. *Niveau* T2 (chaîne de signature : relecture complète et second avis). *Estimation* 2,25 j. *Bot* Mistral, relecture Claude-Sonnet.
*Dépendances* décision D-2. *Risques* : valeur probante d'un tracé au clavier (à valider avec le DPO) ; ergonomie d'un tracé par flèches (test utilisateur à prévoir) ; ne pas faire du mode confirmation le choix par défaut.

**P5-5a - Étude du PDF balisé.** *But* : savoir comment produire un PDF balisé avant le scellement PAdES. *Fichiers* : `backend/app/pdfgen.py`, `remise_service.py`, note dans `docs/` ; pas de code livré hors maquette jetable. *Fini quand* : une note courte compare les
options (balisage ReportLab, ajout d'une structure par post-traitement avant scellement, autre générateur), vérifie la sortie avec un validateur PDF/UA (veraPDF) et pypdf (`/StructTreeRoot`, `/MarkInfo`, `/Lang`, `/DisplayDocTitle`), dit si une option tient sans casser
l'empreinte ni les PDF déjà scellés. *Niveau* T0. *Estimation* 1 j. *Bot* Claude-Sonnet. *Dépendances* décision D-3. *Risques* : ReportLab n'écrit pas nativement une structure balisée complète (à vérifier dans l'étude) ; la réponse peut être « non faisable proprement ».

**P5-5b - PDF scellés balisés.** *But* : PDF de remise et de restitution lisibles au lecteur d'écran, scellés après balisage. *Fichiers* : `backend/app/pdfgen.py:60`, `remise_service.py`, `routers/assignments.py:550-566`, `backend/tests`, `docs/ACCESSIBILITE.md`.
*Fini quand* : les PDF neufs ont structure balisée, `/Lang fr-FR`, `/DisplayDocTitle`, texte alternatif de la signature ; le scellement PAdES se vérifie toujours (tests existants de scellement verts) ; les PDF déjà scellés ne sont jamais modifiés ni rescellés ;
l'écran Remises signale l'alternative HTML ; test de contrôle des marqueurs ajouté. *Niveau* T2. *Estimation* 4,5 j. *Bot* Claude-Sonnet, second bot pour la relecture (ordre des verrous, intégrité du scellement). *Dépendances* P5-5a concluant.
*Risques* : le plus lourd et le plus incertain ; régression de la mise en page ; la signature de l'ancien format reste vérifiable.

**P5-6 - PDF de rapports et xlsx.** *But* : mêmes garanties (langue, titre, structure) pour les PDF non scellés, tableaux et titres dans les classeurs. *Fichiers* : `routers/reports.py:114`, `previsions.py:198`, `stats.py:274`, `revue_acces.py:265`, `charte.py:209`, `xlsx_io.py:175,213-236`.
*Fini quand* : balisage ou, à défaut, mention de l'alternative près de chaque bouton ; classeurs avec objet tableau, titre et en-têtes accentués ; tests de format verts (y compris la pièce jointe de `reminders.py:402`). *Niveau* T1. *Estimation* 1,5 j. *Bot* Claude-Sonnet.
*Dépendances* P5-5a (réutilise sa technique). *Risques* : changer des en-têtes d'import ou d'export casse des consommateurs : rester compatible avec les modèles d'import existants et le contrat `/v1` (tests de contrat).

**P5-7 - Erreurs 422.** *But* : une erreur de validation du serveur est un message lisible, relié au champ, avec le focus. *Fichiers* : `frontend/src/api.js:135-141`, `pages/Comptes.jsx:322`, `Sign.jsx:67`, `Renouveler.jsx:36` et les 15 formulaires à `errFeuille`.
*Fini quand* : un `detail` en liste donne une phrase (sans préfixe « Value error, » ni structure JSON), jamais un objet rendu tel quel, le focus va au premier champ en erreur ; test unitaire de `errorText` et E2E « Nouveau compte » avec identifiant invalide. *Niveau* T1.
*Estimation* 1 j. *Bot* Mistral. *Dépendances* aucune. *Risques* : ne pas afficher de donnée personnelle ni de texte interne dans l'erreur ; messages Pydantic en anglais (laisser le serveur fournir le français ou mapper).

**P5-8 - Fin de session.** *But* : prévenir environ 2 min avant l'expiration de la session et permettre de la prolonger, seulement sur action de la personne. *Fichiers* : `backend/app/auth.py:302-355`, `routers/auth.py` (nouvelle route de prolongation,
champ d'expiration additif dans `GET /auth/me`), `docs/api/couverture-v1.yml`, `frontend/src/auth.jsx`, `api.js`, `tests/security_check.py`, `SECURITY.md`. *Fini quand* : message `role="alertdialog"` (ou région annoncée) avec « Prolonger la session » et « Se déconnecter » ;
la route exige la session valide (cookie `SameSite=Strict`), révoque l'ancien jeton (`jti`) et en émet un neuf pour la durée réglée, **n'est jamais appelée automatiquement** (ni par l'activité, ni par un minuteur, ni par un onglet inactif), est limitée en débit,
respecte un plafond absolu de session (décision D-4), est journalisée sans donnée personnelle (acteur pseudonymisé comme aujourd'hui) ; retour à la connexion avec message « session expirée » ; tests 401/403, jeton révoqué, plafond atteint, deux onglets.
*Niveau* **T2** (la note de départ disait T1 ; `auth.py` et le cookie de session figurent dans la liste T2 de METHODE-DEV : relecture complète et second avis). *Estimation* 1,75 j. *Bot* Claude-Sonnet, second bot pour la relecture sécurité.
*Dépendances* décision D-4. *Risques* : prolongation d'un jeton volé (d'où plafond, révocation, pas d'automatisme) ; horloge du navigateur (se caler sur l'expiration serveur) ; durée réglable 30 min à 12 h (avertissement proportionnel pour les durées courtes) ;
compatibilité `/v1` : aucune (route interne), à confirmer par `scripts/contrat_api_v1.py`.

**P5-9 - Formulaires.** *But* : indiquer visiblement ce qui est obligatoire et relier les erreurs aux champs. *Fichiers* : `components/charte/Champ.jsx`, `pages/DepartParcours.jsx:243`, `pages/MesTickets.jsx:152`, `pages/parametres/ThemeSupport.jsx:172-180`.
*Fini quand* : mention visible expliquée (« obligatoire » ou `*` avec légende), `aria-invalid` et `aria-describedby` dans `Champ`, option vide en tête des `select required`, un seul contrôle par étiquette ; test `champsNommes.test.js` étendu ; captures.
*Niveau* T1. *Estimation* 1,25 j. *Bot* Mistral. *Dépendances* P5-7 (même composant d'erreur). *Risques* : `Champ` est partagé par presque tous les formulaires (jeu de captures large).

**P5-10 - Feuille de styles.** *But* : contrastes et débordements. *Fichiers* : `frontend/src/styles.css`, `pages/MesTickets.jsx`, `pages/AValider.jsx:82`, `contrastes.test.js`. *Fini quand* : placeholder >= 4,5:1 dans les deux thèmes, indicateur de tri >= 3:1,
`.k-btn-discret` et `.k-aide` mesurés à la pipette puis corrigés si besoin, liens en ligne du portail soulignés ou >= 3:1, plus de défilement horizontal de page à 320 px (`/a-valider`) ni avec les espacements 1.4.12, tests de contraste étendus, captures clair et sombre.
*Niveau* T1. *Estimation* 1,5 j. *Bot* Mistral. *Dépendances* aucune ; rejouer d'abord `10-charte.spec.js:457` (E8). *Risques* : toucher aux jetons `--muted` change tout l'interface (revue visuelle).

**P5-11 - Focus, saisie, regroupements.** *But* : un clavier ne perd pas le focus et les saisies sont annulables. *Fichiers* : `pages/Assets.jsx:159-184,356-357`, `components/charte/DialogueSuppression.jsx`, `components/Autocomplete.jsx:122`, `pages/Acces.jsx:216,253`, `pages/Tickets.jsx`, `MesTickets.jsx`.
*Fini quand* : le focus revient au déclencheur à la fermeture de la boîte de suppression en lot (et du lot « Réformer »), `onClick` remplace `onMouseDown` dans l'autocomplétion, la période de revue a un bouton « Appliquer » ou une aide, `optgroup` par type d'actif, régions de même nom distinguées (O4) ; tests clavier ajoutés à `17-accessibilite-clavier.spec.js`.
*Niveau* T1. *Estimation* 1 j. *Bot* Mistral. *Dépendances* aucune. *Risques* : le bouton « Appliquer » change un geste existant (revue d'accès : couvrir par le test de confirmation).

**P5-12 - Structure.** *But* : titres, repères, titres de page, intitulés. *Fichiers* : `pages/PageIntrouvable.jsx`, `components/State.jsx`, `frontend/src/App.jsx:209-237` (`<header>` du portail), `nav.js`, `pages/Confirmation.jsx`, `components/charte/CarteChiffre.jsx:53-58`,
`pages/APropos.jsx:64-116`. *Fini quand* : plus d'alerte `p-as-heading` (axe `best-practice`), un `<header>` au portail, « Page introuvable - Kikan » pour une confirmation introuvable, texte identique « 79 % » des deux côtés, intitulé des 5 liens externes complété si l'humain le confirme.
*Niveau* T1. *Estimation* 0,75 j. *Bot* Mistral. *Dépendances* P5-2 (même coque). *Risques* : faible ; un `<header>` ajouté ne doit pas changer la mise en page.

**P5-13 - Légendes de tableaux.** *But* : 14 tableaux nommés. *Fichiers* : `APropos.jsx:123`, `CarteConfirmation.jsx:49,69`, `AValider.jsx:74`, `DemandePoste.jsx:113`, `Assets.jsx:507`, `Users.jsx:825,857`. *Fini quand* : chaque tableau a une `<caption>` (masquée) reprenant son titre ;
test statique « tout tableau a un nom » ajouté. *Niveau* T1. *Estimation* 0,5 j. *Bot* Mistral. *Dépendances* P5-3 (même composant). *Risques* : aucun notable.

**P5-14 - Journal lisible.** *But* : la colonne « Détail » se lit sans symbole. *Fichiers* : `pages/Audit.jsx:56` (formatage à l'affichage seulement). *Fini quand* : `nouveau->en_cours` s'affiche « de nouveau à en cours » et `cle=valeur` en phrase, **sans changer** le format stocké ni la chaîne d'audit (`audit_chaine`) ; test d'affichage. *Niveau* T1. *Estimation* 0,5 j. *Bot* Mistral. *Dépendances* aucune.
*Risques* : ne pas toucher aux écritures du journal (`tickets.py:444,598,729`) qui sont chaînées.

**P5-15 - Infobulles et toasts.** *But* : tenir la condition posée par l'utilisateur. *Fichiers* : `pages/ParametresJetons.jsx:196,229`, `AssistantNouveauJeton.jsx:383`, `Users.jsx:365`, `components/Notifications.jsx` (lecture). *Fini quand* : la liste de tous les `title` porteurs d'information
est dressée, chaque information essentielle est rendue visible (texte ou aide), aucun composant d'infobulle n'est créé, aucun changement aux toasts ; la dérogation est notée dans `ACCESSIBILITE.md`. *Niveau* T1. *Estimation* 0,5 j. *Bot* Mistral. *Dépendances* aucune. *Risques* : en rendant une aide visible on charge l'écran.

**P5-16 - Portail salarié.** *But* : second système de navigation au portail. *Fichiers* : `App.jsx` (`ROUTES_PORTAIL`), une page « Plan du site » ou l'ouverture de la palette pour le rôle demandeur. *Fini quand* : l'option choisie en D-1 est livrée, accessible au clavier, limitée aux 3 pages du portail
(aucune route de gestion révélée : moindre privilège, test de droits du rôle `demandeur`) ; captures. *Niveau* T1. *Estimation* 0,5 j (plan du site ; 1 j si palette). *Bot* Mistral. *Dépendances* D-1, P5-12. *Risques* : la palette expose des actions et des recherches
conçues pour la gestion ; la restreindre côté serveur, pas seulement dans l'interface.

**P5-17 - Sondes versionnées.** *But* : empêcher la régression des défauts corrigés. *Fichiers* : `tests/e2e/accessibilite/` (règles axe `best-practice` ciblées, validateur HTML sur le DOM rendu, `ariaSnapshot` des tableaux étroits), `tests/run_all.sh` si besoin.
*Fini quand* : les sondes jetables des trois rapports qui servent de preuve (p-as-heading, `aria-label` sur `span`, `columnheader` à 390 px, titre de page) sont des tests versionnés rejoués par la CI, sans désactiver aucune règle existante. *Niveau* T1 (tests seuls).
*Estimation* 1,5 j. *Bot* Mistral. *Dépendances* P5-2, P5-3. *Risques* : durée de CI ; le validateur HTML est une image à tag mobile (épingler la version).

**P5-18 - Documentation et déclaration.** *But* : mettre à jour `ACCESSIBILITE.md`, le modèle de déclaration et corriger les écarts E4 et E7. *Fichiers* : `docs/ACCESSIBILITE.md`, `docs/AUDIT-RGAA-RAPPORT-MODELE.md`, `docs/AUDIT-RGAA-PROTOCOLE.md`, `docs/captures/`, `CHANGELOG.md`.
*Fini quand* : les nombres d'écrans et d'audits sont rejoués et exacts, le statut de la déclaration suit la section 6, les dérogations sont écrites, rien n'est déclaré conforme sans preuve. *Niveau* T0. *Estimation* 0,5 j. *Bot* Mistral. *Dépendances* lots livrés et audit humain rendu.
*Risques* : aucun.

## 6. Mise à jour proposée de la déclaration d'accessibilité

**Statut à publier aujourd'hui : « non conforme », inchangé** (y compris après l'essai humain partiel de la section 1.6 : 20 critères sur 106 attendent encore l'humain, 15 restent non conformes). Raisons à l'origine : 21 critères sur 106 attendaient l'humain, aucun lecteur d'écran réel n'a servi, les statuts « conforme » viennent de tests de bots sur un échantillon.
La règle du protocole (« partiellement conforme » seulement si l'audit exécuté le justifie ; en cas de doute, « non conforme ») s'applique.

**Passage possible à « partiellement conforme »** seulement quand les quatre conditions sont réunies : (1) la fiche humaine de la section 4 est exécutée et ses résultats consignés ; (2) les lots qui corrigent un défaut majeur sont livrés
(P5-1 si S01 est confirmé, P5-2, P5-3, P5-4 ou son alternative documentée, P5-5b ou une non-conformité déclarée, P5-7) ; (3) le taux est recalculé sur les résultats humains et indiqué avec sa méthode ; (4) l'organisme (et son DPO) valide le texte.
Dans l'état actuel des données, le taux par critère se situe entre 39,7 % et 66,7 % (section 1.4) : à ce stade il n'est **pas** publiable.

**Texte proposé pour la rubrique « Contenus non accessibles »** (à ajouter à `ACCESSIBILITE.md` une fois l'utilisateur d'accord ; rien n'est déclaré conforme) :

- *Non-conformités connues, en cours de correction (lot P5)* : alternative textuelle de la charte affichée en images (1.1, 1.8, à confirmer) ; en-têtes de tableaux en cartes empilées sur petits écrans (5.6, 5.7) ; compteurs du menu (8.2, 7.1) ;
  signature manuscrite sur canevas non réalisable au clavier, alternative par confirmation (7.3, 13.10) ; PDF scellés non balisés, alternative : l'écran HTML équivalent (13.3, 13.4) ; messages d'erreur du serveur et indication des champs obligatoires (11.10, 11.11) ; titres, repères et liens du portail (9.1, 9.2).
- *Non-conformités assumées* : aide par infobulles (`title`) visible au survol de la souris seulement (12.11, 10.13) ; notifications de succès affichées 6 secondes (13.1) ; la session de 4 h est prolongeable sur action de la personne une fois P5-8 livré.
- *Hors périmètre applicatif* : pages de connexion Microsoft 365 / Entra ID (inchangé).
- *Ce qui n'est pas vérifié* (à conserver) : lecteurs d'écran réels, Firefox et Safari, thème sombre pour le zoom et les espacements, mode confirmation de la signature, contenus saisis par les utilisateurs.

Aucune donnée réelle, aucun nom, aucun identifiant ne figure dans ces textes (jeu fictif `DEMO-*`).

## 7. Décisions à trancher (questions fermées)

| # | Question | Réponses | Recommandation | Effet |
|---|---|---|---|---|
| D-1 | Ajouter une page « Plan du site » (3 liens) au portail salarié pour satisfaire 12.1 ? | oui plan du site / oui recherche (palette) / non, rester non conforme | oui plan du site (0,5 j, ne révèle rien de la gestion) | lot P5-16 |
| D-2 | Rendre le canevas de signature pilotable au clavier (rôle, état, flèches et Espace) ? | oui / non, garder uniquement le mode confirmation réglé sur le serveur | oui (2,25 j, T2, validation DPO de la valeur probante) | lot P5-4 ; 7.3 reste NC si non |
| D-3 | Lancer l'étude de faisabilité du PDF scellé balisé (1 j) et accepter que, si elle conclut à l'impossible sans casser le scellement, 13.3 reste déclaré non conforme pour ces PDF (alternative : écran HTML) ? | oui / non | oui | lots P5-5a puis P5-5b ou déclaration |
| D-4 | Plafonner la session prolongée à 12 h au total (maximum du réglage actuel), prolongation sur clic seulement, ancien jeton révoqué à chaque prolongation, et classer ce lot en T2 (et non T1) parce qu'il touche `auth.py` ? | oui / non | oui | lot P5-8 |
| D-5 | Si P5-0 confirme que la charte DOCX n'est lisible qu'en images : servir le texte extrait en plus des images (2 j), plutôt que garder la charte lue par un tiers ? | oui / non | oui, S01 est le seul défaut bloquant | lot P5-1 |
