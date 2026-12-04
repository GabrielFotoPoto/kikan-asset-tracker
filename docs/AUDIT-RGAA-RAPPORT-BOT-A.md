# Audit RGAA 4.1.2 - rapport de la part « bot », tâche A (thèmes 1 à 6)

> Lot P4c, issue [#166](https://github.com/GabrielFotoPoto/kikan-asset-tracker/issues/166), niveau T0 (documentation seule, aucun
> code applicatif modifié, **aucun défaut corrigé** : les correctifs relèvent du lot P5).
> Périmètre de ce rapport : **thèmes 1 à 6 uniquement** (Images, Cadres, Couleurs, Multimédia, Tableaux, Liens, soit 37 critères).
> Les thèmes 7 à 10 (tâche B) et 11 à 13 (tâche C) ne sont pas traités ici ; la consolidation est faite à part.
> Protocole : [AUDIT-RGAA-PROTOCOLE.md](AUDIT-RGAA-PROTOCOLE.md). Modèle : [AUDIT-RGAA-RAPPORT-MODELE.md](AUDIT-RGAA-RAPPORT-MODELE.md).
> **Ce rapport ne déclare pas l'application conforme** : l'état de [ACCESSIBILITE.md](ACCESSIBILITE.md) (non conforme, audit humain
> non réalisé) reste inchangé.

## 1. Identification

| Champ | Valeur |
|---|---|
| Version auditée | Kikan 0.12.0, commit `6780534` (`main` du 2026-12-04) |
| Auditeur | bot Claude (Sonnet 5.5), tâche A ; aucun humain n'a encore relu |
| Date | 2026-12-04 |
| Environnement | pile Docker jetable préfixe `kikauda` (ports 3281 / 3644 / 8284), jeu de démonstration fictif `DEMO-*` (`scripts/demo.sh charger`), détruite en fin de session ; ni `kikan`, ni `kiktest`, ni la pile d'un autre bot |
| Outils | axe-core 4.14.0 (`@axe-core/playwright`), Playwright 1.65.1 dans l'image figée de `tests/e2e/run_e2e.sh` (Chromium), scripts d'analyse DOM jetables (non versionnés, voir §8), `node --test` pour les tests unitaires du frontend |
| Échantillon | les **154 entrées du catalogue** `tests/e2e/accessibilite/ecrans.js` (151 noms distincts : écrans, largeurs 390 et 320 px, modales, feuilles, portail salarié, états simulés), clair **et** sombre, soit 302 audits axe de référence (151 x 2) ; rôles : informatique et demandeur (portail) ; pas d'écran RH ni lecture dédié hors des entrées du catalogue |
| Écart au protocole | le protocole cite 24 écrans E1 à E24 ; le catalogue les contient tous sauf E11 (« hors catalogue ») et E8 en mode confirmation (réglage serveur non basculé) ; la visionneuse de charte (pages d'images) n'est pas au catalogue : elle est analysée par lecture du code seulement (§5, D1) |

## 2. Synthèse de la tâche A

37 critères, 3 thèmes sans contenu concerné.

| Thème | Critères | Conforme | Non conforme | Non applicable | À vérifier par un humain |
|---|---|---|---|---|---|
| 1 Images | 9 | 2 (1.2, 1.9) | 2 (1.1, 1.8) | 2 (1.4, 1.5) | 3 (1.3, 1.6, 1.7) |
| 2 Cadres | 2 | 0 | 0 | 2 | 0 |
| 3 Couleurs | 3 | 0 | 2 (3.2, 3.3) | 0 | 1 (3.1) |
| 4 Multimédia | 13 | 0 | 0 | 13 | 0 |
| 5 Tableaux | 8 | 0 | 3 (5.4, 5.6, 5.7) | 4 (5.1, 5.2, 5.3, 5.8) | 1 (5.5) |
| 6 Liens | 2 | 1 (6.2) | 0 | 0 | 1 (6.1) |
| **Total** | **37** | **3** | **7** | **21** | **6** |

- **Couverture bot** : les 37 critères ont été examinés (0 « non testé »). 31 reçoivent un verdict ferme (3 conformes, 7 non conformes, 21 non applicables justifiés) ; 6 restent à l'humain pour un jugement de pertinence, avec la question précise au §6.
- **Taux de conformité sur critères applicables tranchés** (conformes / (conformes + non conformes)) : 3 / 10 = 30 %. Chiffre à lire avec prudence : 6 critères applicables ne sont pas tranchés, et le taux RGAA officiel se calcule sur l'ensemble des 106 critères, pas sur ces 37.
- **Défauts relevés** : 9 (1 bloquant, 1 majeur, 7 mineurs), liste priorisée au §4. Tous détectés sur le code ou le rendu réel ; aucun n'était détecté par la suite automatique existante (axe : 0 violation sur 302 audits).
- **Non traité** : thèmes 7 à 13 (tâches B et C). Dans ces thèmes, trois constats annexes sont signalés au §7 pour consolidation.

## 3. Grille de résultats (37 critères)

Légende : C conforme, NC non conforme, NA non applicable, H à vérifier par un humain. « Écrans » renvoie aux noms du catalogue `ecrans.js`. Les preuves chiffrées viennent de l'analyse du DOM rendu des 151 écrans distincts en clair (sauf mention) et du rapport axe `tests/e2e/sortie/accessibilite` (non versionné).

### Thème 1 - Images

| Critère | Statut | Preuve |
|---|---|---|
| 1.1 | **NC** | DOM rendu : 155 `<img>` (150 décoratives `alt=""`, 5 avec `alt` renseigné dont 2 vignettes de pièce jointe dont l'`alt` est le nom de fichier), 5 `role="img"` nommés (jauge x4, courbe x1), 1 `<canvas>` (`aria-label="Zone de signature"`) ; axe `image-alt`, `svg-img-alt`, `role-img-alt` : 0 violation. **Mais** `frontend/src/components/PolicyViewer.jsx:52-54` affiche les pages d'une charte (DOCX ou PDF converti) en images avec `alt="Charte, page N sur M"` : le texte de la charte, lu avant signature, n'a aucune alternative textuelle (D1). Lecture du code, écran hors catalogue : à reproduire en navigateur avec une charte DOCX. |
| 1.2 | **C** | 2 798 `<svg>` sur 2 803 sont `aria-hidden="true"` (les 5 autres sont les `role="img"` informatifs) ; 150 `<img alt="">` décoratives (dont 2 non affichées) (logo `icon-192.png` à côté du texte « Kikan »), sans `title` ni `aria-label` ; `grep` : filigrane du canevas `aria-hidden` (`SignaturePad.jsx:127`) ; axe `aria-hidden-focus` : 0 violation (141 écrans). Contenu CSS généré : uniquement les titres de colonne des tableaux empilés (voir D2), aucune image décorative de fond (`background-image: url(` : 0 occurrence dans `styles.css`). |
| 1.3 | **H** | Alternatives présentes à juger (7 textes distincts) : « Icône actuelle dans le menu », « Icône actuelle sur la page de connexion », « Logo actuel », « Aperçu de l'accusé », nom de fichier des vignettes de ticket (`FicheTicket.jsx:81`), « N pour cent » des jauges. Question §6-1. |
| 1.4 | **NA** | Aucun CAPTCHA : `grep -ri captcha` sur `frontend/src`, `frontend/index.html`, `backend/app` = 0 ; aucune image-test dans les 151 écrans. |
| 1.5 | **NA** | Même constat que 1.4. |
| 1.6 | **H** | Courbe `Stats.jsx:72-97` : `<svg role="img" aria-labelledby>` + `<title>` + `<desc>` chiffrés, `<figure>/<figcaption>` et tableau équivalent (bascule Graphique / Tableau) ; jauge : `aria-label` + texte visible « N % » ; anneau `aria-hidden` + texte masqué. La présence est établie ; la suffisance de la description pour une personne qui ne voit pas la courbe est un jugement humain. L'aperçu PDF (520 x 735 px, `alt` court) est une image complexe à juger. Question §6-2. |
| 1.7 | **H** | Dépend de 1.6 : lire la `<desc>` de la courbe et le texte masqué de l'anneau. Question §6-2. |
| 1.8 | **NC** | Les pages de charte de `PolicyViewer.jsx` sont des images de texte (rendu d'un document texte) ; aucun texte stylé équivalent n'est servi quand `nb_pages` est renseigné (`Sign.jsx:180-182` : images **ou** texte, jamais les deux). Même défaut D1. Le logo et les icônes au trait ne portent pas de texte. |
| 1.9 | **C** | 2 `<figure>` avec `<figcaption>` dans le DOM : aperçus d'apparence (`ThemeConnexion.jsx:86-94`) et courbe des tickets (`Stats.jsx:72-97`) ; chaque légende est le fils direct de sa `figure`. |

### Thème 2 - Cadres

| Critère | Statut | Preuve |
|---|---|---|
| 2.1 | **NA** | 0 `iframe`, `frame`, `frameset`, `object` ou `embed` dans les 151 écrans distincts rendus, en clair ; `grep -E "<(iframe|frame|object|embed)"` sur `frontend/src` et `frontend/index.html` = 0. La visionneuse de charte est une zone d'images, pas un cadre. |
| 2.2 | **NA** | Même constat que 2.1. |

### Thème 3 - Couleurs

| Critère | Statut | Preuve |
|---|---|---|
| 3.1 | **H** | Éléments techniquement conformes : `BadgeStatut.jsx` (libellé toujours écrit, point de couleur en renfort), courbe (traits plein/pointillé et ronds/carrés), anneau et jauge (valeur en texte), `(imminent)` en texte, 16 écrans axe `link-in-text-block` réussis. Restent à juger : étape courante d'une frise (`styles.css:955-959`, repère orange + anneau, numéro) et détail d'étape en retard (`.k-etape-detail.retard`, rouge et gras ; le texte « en retard » vient du serveur et n'a pas été vérifié). Question §6-3. |
| 3.2 | **NC** | Référence : axe `color-contrast` 0 violation sur 302 audits, 699 nœuds `incomplete` en clair (barres translucides, halos, boîtes de dialogue) ; `frontend/src/contrastes.test.js` : 201 tests unitaires frontend verts (commande `cd frontend && node --test src/contrastes.test.js src/accessibiliteStatique.test.js src/champsNommes.test.js`). Calcul propre sur 17 518 éléments de texte par thème : **placeholders en thème sombre à 4,11:1** (< 4,5:1) sur 47 écrans (75 champs ; les valeurs aberrantes mesurées dans des boîtes de dialogue sont écartées) ; aucune règle `::placeholder` dans `styles.css` hors `.k-hero-champ` (ligne 733), le défaut du navigateur s'applique (D4). Texte sur halos et dégradés (connexion, en-tête d'accueil) : calcul > 4,5:1 sur fond plat, dégradé non mesurable, déjà documenté dans `ACCESSIBILITE.md` section 3. |
| 3.3 | **NC** | 1 107 champs mesurés : bordure des champs texte, listes et zones de texte à 3,62:1 (>= 3:1) ; cases à cocher natives 4,54:1 (clair) et 4,70:1 (sombre), boutons radio 3,84:1 (clair) et 4,22:1 (sombre), mesurés sur les pixels rendus ; champ de recherche d'accueil 9,53:1. **Indicateur de tri inactif « ⇕ »** (`styles.css:371`, `opacity: .45`) : 1,96:1 en clair et 2,49:1 en sombre (jusqu'à 1,03:1 dans certaines feuilles), sous le seuil de 3:1 pour une information graphique (D5). |

### Thème 4 - Multimédia (13 critères, tous non applicables)

| Critères | Statut | Preuve commune |
|---|---|---|
| 4.1 à 4.13 | **NA** | 0 `video`, `audio`, `source`, `track`, `bgsound`, `embed`, `object`, attribut `autoplay`, animation SVG (`animate`, `set`) et lien vers un fichier média (`.mp3`, `.mp4`, `.webm`...) dans les 151 écrans distincts rendus ; `grep` des mêmes balises dans `frontend/src` et `frontend/index.html` = 0. Le canevas de signature n'est pas un média. 4.10 (son automatique) et 4.13 (compatibilité des technologies d'assistance) suivent le même constat. Les PDF et XLSX relèvent de 13.3 et 13.4. |

### Thème 5 - Tableaux

147 `<table>` rendus dans l'échantillon (toutes avec `<th>`, aucune `role="presentation"`, aucune imbriquée).

| Critère | Statut | Preuve |
|---|---|---|
| 5.1 | **NA** | 0 cellule fusionnée (`colspan`, `rowspan`), 0 attribut `headers` sur 147 tableaux : aucun tableau de données complexe. Cas limite : `Acces.jsx:149-155` (en-têtes de colonne et de ligne, simple) ; à signaler à l'humain si son appréciation diffère. |
| 5.2 | **NA** | Dépend de 5.1. |
| 5.3 | **NA** | Aucune table de mise en forme : 147 tableaux ont tous des `<th>` et une structure de données ; la mise en page est en flex et grille. |
| 5.4 | **NC** | 133 tableaux sur 147 ont un `<caption>` (19 visibles, 114 masqués visuellement) ; **14 instances (6 emplacements observés dans le DOM, 8 dans le code) n'ont ni `<caption>` ni nom accessible**, alors qu'un titre existe à côté (région `aria-label` ou titre visible) : D3. |
| 5.5 | **H** | 53 intitulés distincts à juger (liste §6-4), dont des intitulés courts : « Tickets », « Types », « Marques », « Services ». |
| 5.6 | **NC** | En dessous de 760 px (cartes empilées, `.k-empilable`, `styles.css:597-614`), `thead` est en `display: none` : l'arbre d'accessibilité (`locator.ariaSnapshot()`) des 47 écrans étroits montre `table > rowgroup > row > cell` **sans aucun `columnheader`** sur 37 d'entre eux (8 écrans étroits gardent leurs en-têtes : tableaux non empilables d'À propos, des confirmations et de la demande de poste ; 1 non classé) ; 48 instances de tableau en `display: block`. Le titre de colonne n'est plus qu'un texte généré par CSS (`td::before { content: attr(data-titre) }`), D2. En largeur >= 760 px : 0 `<th>` vide, `empty-table-header` et `th-has-data-cells` réussis. |
| 5.7 | **NC** | Même cause que 5.6 : à <= 760 px l'association cellule - en-têtes n'est plus programmatique (le nom de cellule devient « Type Smartphone » par contenu CSS généré, restitué par Chromium mais non garanti ailleurs). En largeur >= 760 px : axe `td-headers-attr` (89 écrans), `scope-attr-valid` (63), `td-has-header` (71) réussis. À confirmer par l'humain : les `<th>` triables de `ThTri.jsx:29` n'ont pas d'attribut `scope` (acceptable en tableau simple selon HTML5, mais à trancher selon la lecture du test 5.7 de la grille officielle) : D8. |
| 5.8 | **NA** | Aucun tableau de mise en forme (voir 5.3). |

### Thème 6 - Liens

2 630 liens (2 032 visibles) sur 151 écrans, dont 14 `target="_blank"` (5 destinations de `APropos.jsx`, `rel="noopener noreferrer"`).

| Critère | Statut | Preuve |
|---|---|---|
| 6.1 | **H** | 0 nom de lien générique (« cliquez ici », « en savoir plus »...) ; axe `identical-links-same-purpose` en `incomplete` sur 6 écrans : « Suivre le parcours » (4 destinations, `Departures.jsx:104`), « Renouveler » (jusqu'à 16 destinations, `Renouvellements.jsx:96`), « Remettre le matériel » (`Besoins.jsx:116`), le contexte étant la ligne du tableau. 26 liens dont l'intitulé visible n'est pas strictement inclus dans le nom accessible : cartes chiffres de l'accueil, « 79% » dessiné en SVG contre « , 79 % » texte masqué (`CarteChiffre.jsx:53-58`, D7). Question §6-5. |
| 6.2 | **C** | 2 630 liens et `role="link"` : 0 nom accessible vide (calcul propre : `aria-labelledby`, `aria-label`, texte, `alt`, `title`), 0 `href` absent ou `#` ; axe `link-name` réussi sur 120 écrans, 0 violation. |

## 4. Défauts, par ordre de priorité

Gravité : bloquant (empêche l'accès à la fonction), majeur (gêne forte), mineur (gêne limitée). Tous à traiter au lot P5 ; aucun n'est corrigé ici.

| # | Gravité | Critères | Écran(s) | Défaut | Preuve | Correctif probable | Fichiers |
|---|---|---|---|---|---|---|---|
| D1 | **bloquant** (à confirmer en navigateur) | 1.1, 1.8 | `/signer/{token}` (charte avant signature), `/renouveler`, aperçu de charte (Paramétrage > chartes) | Une charte DOCX ou PDF est montrée **uniquement en images** (`alt="Charte, page N sur M"`) : une personne qui utilise un lecteur d'écran ne peut pas lire le texte qu'elle signe. | Lecture du code (`PolicyViewer.jsx:52-54`, `Sign.jsx:180-182`) ; écran hors catalogue | Servir aussi le texte extrait de la charte (zone « Texte de la charte » comme pour les chartes texte) ou un PDF balisé téléchargeable ; décrire l'alternative dans l'`alt` ; tester avec une charte DOCX du jeu fictif | `frontend/src/components/PolicyViewer.jsx`, `frontend/src/pages/Sign.jsx`, `Renouveler.jsx`, `Policies.jsx`, backend `apparence_chartes_api.py` (extraction du texte) |
| D2 | **majeur** | 5.6, 5.7 (et 10.14 pour la tâche B) | tous les tableaux de données à <= 760 px (37 écrans du catalogue : matériel, salariés, journal, remises, besoins...) | En cartes empilées, `thead { display: none }` retire les en-têtes de l'arbre d'accessibilité ; le titre de colonne n'existe plus que dans un `::before` (contenu CSS généré). | `ariaSnapshot()` : `table > row > cell "Type Smartphone"` sans `columnheader` ; `styles.css:597-614`, `Tableau.jsx:115,123-124` | Garder les `<th>` dans l'arbre (masquage visuel `visually-hidden`, hors boutons de tri), ajouter `role` explicites `table/row/cell/columnheader` si `display: block` les efface (Safari), et retirer le `::before` ou le marquer décoratif ; tester VoiceOver iOS et TalkBack (protocole §4.3, 4.4) | `frontend/src/styles.css`, `frontend/src/components/charte/Tableau.jsx`, `ThTri.jsx` |
| D3 | mineur | 5.4 | À propos (licences), carte de confirmation (2 tableaux), « À valider », aperçu de suppression en lot (matériel, salariés), demande de poste | 14 tableaux de données avec un titre voisin mais sans `<caption>` ni `aria-labelledby`. | DOM : `caption` absent, `aria-label` absent ; code `APropos.jsx:123`, `CarteConfirmation.jsx:49,69`, `AValider.jsx:74`, `DemandePoste.jsx:113`, `Assets.jsx:507`, `Users.jsx:825,857` | Ajouter `<caption className="visually-hidden">` reprenant l'intitulé de la région (ou le composant `Tableau`) | les 6 fichiers cités |
| D4 | mineur | 3.2 | tous les champs avec placeholder, thème sombre | Placeholder à 4,11:1 (seuil 4,5:1) : couleur par défaut du navigateur, aucune règle `::placeholder`. | calcul sur 17 518 éléments : 47 écrans en sombre, 75 champs, valeur 4,11:1 ; clair : aucun | Règle `::placeholder { color: var(--muted); opacity: 1 }` (déjà utilisée pour `.k-hero-champ`) et ajout au test `contrastes.test.js` | `frontend/src/styles.css` (autour de la ligne 733) |
| D5 | mineur | 3.3 | en-têtes triables : matériel, salariés, remises, feuilles | Indicateur de tri inactif « ⇕ » à 1,96:1 clair, 2,49:1 sombre (jusqu'à 1,03:1 en feuille) à cause de `opacity: .45`. | `styles.css:371` ; mesures pixels et calcul | Retirer l'opacité, utiliser `var(--muted)` (>= 3:1 vérifié par les jetons) | `frontend/src/styles.css` |
| D6 | mineur, à confirmer | 3.2 | feuille « jeton » (assistant), filtres, aide | Mesures sur pixels < 4,5:1 : `.k-btn-discret` « Fermer sans créer » (2,55:1 clair, 1,53:1 sombre), `.k-aide` (4,46:1 clair, 4,33:1 sombre), `.k-assist-sous` ; méthode bruitée (éléments sous une feuille modale), à reprendre avec une pipette | `tests/e2e/sortie/audit-a3` (non versionné) | Vérifier à l'œil, puis relever les jetons `--muted` | `frontend/src/styles.css` |
| D7 | mineur | 6.1 | accueil (cartes chiffres) | Intitulé visible « 79% » (SVG) non repris à l'identique dans le nom accessible « , 79 % » (espace insécable). | 26 liens, `CarteChiffre.jsx:53-58` | Même texte des deux côtés (`79 %`) | `frontend/src/components/charte/CarteChiffre.jsx` |
| D8 | mineur, à confirmer | 5.7 | tableaux triables | `<th>` triables sans `scope="col"`. | `ThTri.jsx:29` | Ajouter `scope="col"` | `frontend/src/components/ThTri.jsx` |
| D9 | mineur, à confirmer | 1.1 | signature d'une remise | `<canvas aria-label="Zone de signature">` sans rôle ni état (vide ou tracé) ; non utilisable au clavier (alternative documentée : mode confirmation). | DOM (`cycle-signature`) ; ACCESSIBILITE.md section 2 | Ajouter `role="img"` ou `role="application"` avec état annoncé ; tester NVDA | `frontend/src/components/SignaturePad.jsx` |

## 5. Non applicables justifiés

21 critères : 1.4 et 1.5 (aucun CAPTCHA), 2.1 et 2.2 (aucun cadre), 4.1 à 4.13 (aucun média), 5.1, 5.2, 5.3 et 5.8 (ni tableau complexe ni tableau de mise en forme). Chaque cas repose sur les mêmes preuves : analyse du DOM rendu des 151 écrans distincts du catalogue et `grep` des balises concernées dans `frontend/src` et `frontend/index.html` (détail §3). Limite : un type de contenu absent de l'échantillon mais présent dans l'application (par exemple une page HTML servie par le backend hors de l'interface React) n'est pas exclu ; le backend ne sert aucune page HTML applicative d'après `AGENTS.md`, non revérifié ligne à ligne.

## 6. À vérifier par un humain : questions et chemins

Temps estimé total de ces 6 critères : environ 2 h 15 (non mesuré). Comptes fictifs et pile : protocole §6.1 et §6.2.

1. **1.3** (15 min). Écrans : `/parametres?onglet=apparence` (menu et connexion), `/parametres?onglet=pdf` (aperçu), fiche de ticket avec pièce jointe. Question : « Chaque alternative (« Icône actuelle dans le menu », « Logo actuel », « Aperçu de l'accusé ») dit-elle ce que l'image apporte à une personne qui ne la voit pas ? Le nom de fichier d'une pièce jointe (`declaration-perte-demo.png`) suffit-il comme alternative ? »
2. **1.6 et 1.7** (30 min). Écran : `/statistiques?vue=tickets` avec NVDA ou VoiceOver. Question : « En écoutant la courbe (titre et description), comprend-on les tendances sans voir l'image ? La bascule Tableau est-elle un équivalent suffisant ? Même question pour l'anneau et la jauge du score de préparation (`/parametres?onglet=integrations`, assistant de jeton). L'aperçu PDF de 520 x 735 px a-t-il besoin d'une description détaillée ? »
3. **3.1** (20 min). Écrans : parcours d'arrivée `/arrivee/{id}` et de départ `/depart/{id}`. Question : « L'étape courante est-elle repérable sans percevoir l'orange (anneau plus épais, numéro) ? Le détail d'une étape en retard (rouge et gras) dit-il « en retard » en toutes lettres pour un utilisateur qui ne distingue pas le rouge ? »
4. **5.5** (30 min). Liste des 53 intitulés de tableaux : Applications de ..., Catalogue des applications, Salariés en départ, Matériel demandé, Besoins de matériel, Charte appliquée à chaque entité, Comptes, Matériel à récupérer, Affectations, Matériel remis, Départs en cours, Matériel, Entités, Imports réalisés, Journal d'audit, Catégories, Gammes par catégorie, Marques, Postes, Services, Natures de tickets, Types, Budget estimé (4 variantes), Matériels à renouveler, Salariés, Accès de la revue, Détentions à l'instant T, Salariés à purger, Modèles les plus distribués, Actifs par entité / service, Stock ouvert (2), Tickets par canal / nature, Évolution mensuelle des tickets, Documents par emplacement, Mes tickets, Mon matériel, Accès à vérifier, Tickets, etc. Question : « Chaque intitulé (notamment « Types », « Services », « Tickets ») identifie-t-il bien le contenu du tableau dans sa page ? »
5. **6.1** (30 min). Écrans : `/sorties`, `/renouvellements`, `/besoins` (liens « Suivre le parcours », « Renouveler », « Remettre le matériel » répétés), carte chiffres de l'accueil. Question : « Quand la liste des liens est lue sans le tableau (NVDA touche K / liste des liens), chaque « Renouveler » est-il compréhensible grâce à la ligne qui le contient, ou faut-il ajouter le nom du matériel dans le nom accessible ? »
6. **Confirmer D1** (15 min). Écran : téléverser une charte DOCX fictive (Paramétrage > chartes), l'ouvrir à la signature (`/signer/{token}`) avec NVDA ; noter ce qui est lu. Arbitrage utilisateur : accepter l'alternative actuelle (charte lue par un tiers, mode confirmation) ou financer le texte extrait.

## 7. Constats hors périmètre A, transmis à la consolidation

- **Thème 9 (tâche B), 9.1** : axe `p-as-heading` (bonnes pratiques) signale 7 écrans en clair et en sombre où un `<p>` stylé fait office de titre : `.code` (« 404 », `PageIntrouvable.jsx`) et `.k-vide-titre` (état vide, `State.jsx`) ; 2 autres écrans en `incomplete` (`vide-materiel`, `vide-utilisateurs-filtre-320px`).
- **Thème 13 (tâche C), 13.2** : 14 liens `target="_blank"` dans À propos (`APropos.jsx:64-116`) sans indication « nouvelle fenêtre » dans l'intitulé (à vérifier par la tâche C).
- **Thème 10 (tâche B), 10.14** : le contenu CSS généré porteur d'information (titres de colonne en `::before`, voir D2) est le seul contenu généré de l'application (105 occurrences « Type », « Modèle », etc. dans les 147 tableaux).

## 8. Reproductibilité et limites

- **Commandes** : pile et axe de référence `KIKAN_E2E_PREFIX=kikauda KIKAN_E2E_HTTP_PORT=3281 KIKAN_E2E_HTTPS_PORT=3644 KIKAN_E2E_API_PORT=8284 bash tests/e2e/run_e2e.sh --accessibilite --garder` (305 tests passés, 0 violation) ; analyses DOM, calcul de contrastes et mesures sur pixels : trois scripts Playwright jetables (`tests/e2e/accessibilite/zz-audit-a*.a11y.js`, non versionnés, exclus par `.git/info/exclude`) lancés dans l'image Playwright figée sur la même pile ; tests unitaires frontend : `cd frontend && npm ci && node --test src/contrastes.test.js src/accessibiliteStatique.test.js src/champsNommes.test.js` (201 tests, 0 échec). Destruction : `docker compose -p kikauda down -v`. Les scripts peuvent être versionnés dans une PR de tests séparée si l'utilisateur le souhaite.
- **Ce qui n'est pas vérifié** : aucun lecteur d'écran réel (NVDA, VoiceOver, TalkBack) ; Chromium seul (pas de Firefox ni Safari, d'où la prudence sur le contenu CSS généré de D2) ; rôles RH et lecture non rejoués hors des entrées du catalogue ; mode de signature en confirmation non basculé ; visionneuse de charte non exécutée (D1 par lecture du code) ; contrastes sur dégradés et superpositions non mesurables par calcul (les mesures sur pixels sont approximatives et ne sont pas retenues comme défauts, sauf D5) ; PDF et XLSX (thème 13, lot P4b).
- **Biais connus** : le calcul de contraste de texte (17 518 éléments par thème) produit des faux positifs sur les boîtes de dialogue natives et les superpositions ; seuls les résultats confirmés par une deuxième méthode (calcul et pixels pour D5, calcul des couleurs calculées pour D4) sont retenus comme défauts.
