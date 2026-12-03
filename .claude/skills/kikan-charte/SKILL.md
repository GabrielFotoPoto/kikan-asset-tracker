---
name: kikan-charte
description: Charte graphique « Clarté » de Kikan (direction D) - jetons CSS, composants partagés (frontend/src/components/charte), règles d'usage, raccourcis clavier et vérifications (contrastes, axe, Playwright). À lire avant de créer ou de modifier un écran, un composant ou une couleur de l'interface, et pour migrer un écran au lot 5.
---

# /kikan-charte

Charte « Clarté » de Kikan : interface sobre et lisible, dans l'esprit des Human Interface Guidelines d'Apple **sans rien en
reprendre** (ni police SF embarquée, ni icône, ni logo, ni capture). L'ergonomie passe avant l'effet. Décision de
l'utilisateur du 2026-11-30 : direction D, plus la palette Ctrl K de la direction C filtrée côté serveur et la chasse fixe
pour les identifiants ; vouvoiement ; thème qui suit le système.

Source unique : `frontend/src/styles.css` (bloc `:root`, puis section « Charte Clarté »). Ce skill dit **comment s'en
servir** ; en cas d'écart, le code fait foi et ce fichier se corrige dans la même PR.

## 1. Jetons

Toujours un jeton, jamais une valeur en dur (couleur, taille, rayon, ombre, durée). Pas de `style={{...}}` nouveau :
le retrait de `'unsafe-inline'` de la CSP (PR séparée, fin du lot 5) en dépend.

| Famille | Jetons | Usage |
|---|---|---|
| Police | `--affiche` (Space Grotesk auto-hébergée, `font-src 'self'`), `--police` (police du système), `--mono` | `--affiche` pour `h1`, `h2`, chiffres clés et marque ; `--mono` (`k-id` ou `mono`) pour **identifiants** : n° de série, matricule, référence de ticket, identifiant de compte, empreinte |
| Tailles | `--fs-1` 12, `--fs-2` 14, `--fs-3` 16 (corps), `--fs-4` 20 (h2 de panneau), `--fs-5` 34 (h1), `--fs-6` 48 | h1 de page = `--fs-5` (28 px sous 720 px) ; chiffres clés 40 px |
| Interlignes | `--lh` 1,47, `--lh-titre` 1,12 | |
| Espacements | `--sp-1` 4 -> `--sp-6` 32 (4, 8, 12, 16, 24, 32) | aucune autre valeur |
| Rayons | `--r-1` 8 (bouton, champ), `--r-2` 12 (carte, panneau), `--r-3` 20 (feuille), `--r-pilule` | |
| Ombres | `--ombre-1` (carte), `--ombre-2` (survol), `--ombre-3` (feuille, palette) | en Nuit, la carte se détache par un filet opaque (`--bord-carte` `#263145`) |
| Gabarits | `--btn-h` 36, `--ligne-tableau-confortable` 60 (`--ligne-tableau` par défaut), `--ligne-tableau-compacte` 40 (44 au toucher), `--menu-larg` 260, `--cible-min` 24 | deux densités de liste (*Confortable* 60 px par défaut, *Compact* 40 px / 44 px avec `pointer: coarse`, mémorisée par navigateur dans `localStorage` sous `kikan_densite`) |
| Mouvement | `--duree` 220 ms, `--duree-courte` 120 ms, `--courbe` | seulement `transform` et `opacity`, en réponse à une action ; tout s'annule avec `prefers-reduced-motion` |

**Couleurs** : chacune est définie une fois avec `light-dark(clair, sombre)` ; le thème sombre s'intitule **Nuit** (bleu nuit `#0c1222`, surface `#111a2e`, filets opaques `#263145`). Sans choix, `color-scheme: light dark` suit le système ; `data-theme` sur `<html>` impose un thème (Mon compte : *Système*, *Clair*, *Nuit*).

| Rôle | Jetons |
|---|---|
| Surfaces | `--bg` (fond : `#f2f2f5` / `#0c1222`), `--card` (`#ffffff` / `#111a2e`), `--surface-2`, `--input-bg`, `--disabled-bg`, `--line` et `--bord-carte` (filets opaques `#263145` en Nuit), `--field` (bordure de champ >= 3:1) |
| Texte | `--ink` (`#e2e8f0` en Nuit), `--ink-2`, `--muted` (`#9aa8bd` en Nuit), `--disabled-ink` (tous >= 4,5:1) |
| Action | `--brand` (`#0a58cc` en clair / cyan `#06b6d4` en Nuit), `--brand-survol`, `--on-brand` (`#ffffff` en clair / navy `#0c1222` en Nuit, 7,7:1), `--link`, `--focus` |
| Repère | `--accent` (orange du logo `#d86018` / `#e8613a`) : repère graphique et arc d'anneau (jamais seul porteur d'information ; texte blanc 3,39:1 refusé, `--on-accent` impose le navy `#0c1222`) |
| Doux | `--soft`, `--soft-2`, `--soft-ink`, `--info-bg`, `--info-line` |
| États | `--ok*` (`#35d39d` en Nuit), `--warn*` (`#ffd166` en Nuit), `--danger*`, `--danger-fill` (bouton de suppression) |
| Barres et halos | `--menu-*` (entrée active en pastille cyan à texte navy en Nuit), `--seg-fond`, `--seg-actif`, `--barre-translucide`, `--barre-laterale-translucide` (opacité 0,92), `--halo` (dégradé radial limité à `.login-wrap` et `.k-entete-accueil`, jamais sur les surfaces de lecture) |

Les anciens noms (`--sidebar`, `--err-*`, `--ok-toast-*`, `--danger-fill-hover`) sont des alias : à ne plus utiliser,
ils disparaîtront à la fin du lot 5.

**Translucidité** : uniquement la barre latérale (`.k-laterale`) et la barre d'outils (`.k-outils`), avec repli opaque
(`@supports` sans flou, `prefers-reduced-transparency`, `forced-colors`). Aucune autre surface translucide. Opacité 0,92 :
à 0,8, un bouton bleu qui défilait sous la barre d'outils faisait tomber le fil d'Ariane à 4,37:1 (audit axe du lot 4) ;
le test des contrastes compose désormais chaque barre sur le texte le plus contrasté de la page (`--ink`).

## 2. Composants (`frontend/src/components/charte/`)

Classes préfixées `k-` : elles ne se mélangent pas aux classes d'avant, que le lot 5 retire écran par écran.

| Composant | Quand | Règles |
|---|---|---|
| `Bouton` | toute action | `variante` : `principal` (**une seule** par zone), `secondaire`, `danger` (suppression), `discret` ; `raccourci="Ctrl Entrée"` affiche la touche et pose `aria-keyshortcuts` |
| `Champ` | saisie | libellé visible toujours ; `aide` et `erreur` reliés par `aria-describedby`, erreur en `role="alert"` ; `element="textarea"` ou `"select"` |
| `Tableau` | liste de lignes | `legende` obligatoire (`legendeMasquee` si un titre visible la précède) ; sélecteur segmenté *Confortable* (60 px par défaut) / *Compact* (40 px) dans `.k-outils-tableau` au-dessus de `.k-defile`, mémorisé dans `localStorage` (`kikan_densite`) ; `onOuvrir` rend la liste navigable au clavier (tabindex mobile, flèches, Début/Fin, Entrée, J/K/E/R ; un clic sur une case ou un bouton de cellule n'ouvre pas la ligne) ; `tri` (en-têtes triables, `aria-sort`), `selection` (colonne de cases), `ligneActive` (ligne ouverte dans le panneau, `aria-current`), `empilable` (sous 760 px, une carte par ligne, sans défilement latéral : prévoir alors un menu « Trier par », `.k-tri-mobile`) |
| `Segmente` | 2 à 5 choix exclusifs, effet immédiat (thème, vue) | groupe nommé, `aria-pressed` ; au-delà de 5, une liste déroulante |
| `Interrupteur` | réglage oui/non appliqué tout de suite | `role="switch"`, état écrit en toutes lettres ; si un bouton Enregistrer est nécessaire, prendre une case à cocher |
| `BadgeStatut` | statut d'un objet | **toujours un libellé** (`domaine` + `code` via `statuts.js`, ou texte libre) ; tons `neutre`, `info`, `ok`, `attention`, `danger` |
| `Feuille` | tâche courte qui suspend l'écran (confirmation attendue, saisie rapide) | `<dialog>` modal : focus piégé, Échap, focus rendu ; contenu en `<form>` (Ctrl Entrée valide) ; une fenêtre ouverte dans la feuille ne la ferme pas en se fermant ; `echapFerme={false}` pour un contenu montré une seule fois (mots de passe provisoires) |
| `PanneauDetail` | détail d'une ligne à côté de la liste, ouvert à la demande | non modal, dans `.k-avec-panneau` ; focus sur son titre, Échap ou × referme et rend le focus |
| `BarreLaterale` / `IconeMenu` | coque seulement | sections repliables (`NavPrincipale`), icônes SVG au trait maison (`iconesMenu.js`, 1,7 px, `currentColor`, `aria-hidden`), compteurs `k-nb-menu`, libellés `.k-libelle-menu` sans troncature, devient une barre du haut sous 760 px |
| `BarreOutils` | coque seulement | fil d'Ariane + bouton « Rechercher ou aller à… » (Ctrl K) |
| `CarteAttention` | point d'attention de l'accueil avec action directe | dans `<ul className="k-attention">` ; tons `info`, `attention`, `danger`, `ok`, `neutre` ; le libellé et l'aide disent toujours l'état en mots |
| `CarteChiffre` | chiffre clé du tableau de bord ou d'une liste | dans `<ul className="k-chiffres">` ; `alerte` = rouge **et** texte qui le dit ; `anneau={{ pct, ton }}` dessine un anneau SVG piloté par classes `.k-arc-0`..`.k-arc-100` (aucun `style` en ligne) ; `denominateur` ajoute `/ N` ; `onClick` + `actif` rendent la tuile cliquable (`<button aria-pressed>`) |
| `Empty` / `IllustrationVide` | liste ou bloc sans élément | dans `State.jsx` ; illustration SVG en ligne (`illustrationsVide.js`, `aria-hidden="true"`, `focusable="false"`, `currentColor`), titre (`.k-vide-titre` sans balise `h1..h6` pour préserver la hiérarchie), phrase explicative facultative et **au plus une action** de sortie (`action` ou `children`) ; variante `compact` (`.k-vide-petit`) ; classes `.k-vide*` |
| `useDialogueSuppression` | toute suppression définitive | « Supprimer … ? », focus de départ sur Annuler, liste des éléments, mot à taper pour une suppression de masse ; **Ctrl Entrée ne confirme pas** |

**Assistant** (lots suivants) : en **feuille** quand une confirmation attend la personne, en **panneau** ouvert à la
demande sinon. Une carte de confirmation reste rendue par Kikan, jamais par le texte de l'assistant.

## 3. Rédaction

- **Vouvoiement**, phrases courtes, verbe d'action sur les boutons (« Enregistrer », « Supprimer », pas « OK »).
- Points de suspension sur un bouton qui ouvre une fenêtre avant d'agir (« Changer le mot de passe… »).
- Accents partout dans les textes lus ; identifiants, clés et routes sans accent.
- Jamais de tiret cadratin ni demi-cadratin : trait d'union `-`.
- Une erreur dit quoi faire (« Les deux nouveaux mots de passe sont différents. »).

## 4. Raccourcis clavier (`frontend/src/raccourcis.js`)

| Touches | Effet | Portée |
|---|---|---|
| Ctrl K / Cmd K | palette de commande | partout sauf le portail salarié |
| Ctrl Entrée | `requestSubmit(bouton)` du formulaire qui a le focus, par son bouton d'envoi | partout ; rien si ce bouton manque ou est désactivé, ni sur touche maintenue ; un formulaire `data-ctrl-entree="non"` (suppression) est exclu |
| Échap | ferme palette, dialogue, feuille, panneau | partout |
| ↑ ↓ Début Fin Entrée | parcourir et ouvrir | liste `Tableau` navigable qui a le focus |
| J K E R | suivante, précédente, modifier, actualiser | **seulement** dans une liste qui a le focus, jamais dans une saisie ; désactivables dans Mon compte (WCAG 2.1.4) |

Ne jamais ajouter de raccourci à une lettre global. Un nouveau raccourci se documente ici, dans Mon compte et dans
`docs/GUIDE-UTILISATEUR.md` §4.2.

## 5. Palette Ctrl K

- Le **serveur fait autorité** : `POST /palette` (`backend/app/routers/palette.py`, route interne, pas de `/v1`) renvoie
  pages et actions permises au rôle (`backend/app/palette_registre.py`, refus par défaut) et la recherche bornée au
  périmètre d'entités (`backend/app/recherche.py`). L'interface n'ajoute rien.
- Le terme voyage dans le **corps**, jamais dans l'URL ; une destination ne porte pas de nom ni de matricule dans
  l'adresse (état de navigation à la place).
- Nouvelle page dans `nav.js` : l'ajouter aussi dans `PAGES` du registre (le test de contrat
  `backend/tests/test_palette_registre.py` échoue sinon). Nouvelle action : `ACTIONS`, avec les mêmes rôles que la route
  d'écriture visée.
- Accessibilité : `combobox` + `listbox` + groupes, `aria-activedescendant`, annonce du nombre de résultats en
  `role="status"`.

## 6. Vérifier

1. `cd frontend && node --test src/*.test.js` : dont `contrastes.test.js` (chaque paire texte/fond de la charte, clair et
   sombre, WCAG 2.2 AA ; barres translucides composées sur le pire contenu qui défile dessous, `--ink`). **Toute nouvelle couleur ou paire s'y ajoute.**
2. `bash tests/e2e/run_e2e.sh` : parcours, dont `10-charte.spec.js` (palette, droits RH, thème, feuille, raccourcis).
3. `KIKAN_A11Y_BLOQUANT=critical bash tests/e2e/run_e2e.sh --accessibilite` : axe-core sur tous les écrans, clair et
   sombre, dont les états `charte-*` (palette ouverte, feuille, panneau, 320 px).
4. Skill `grille-interface-web` sur le code modifié ; à 320 px, aucun défilement horizontal de la page.
5. Toujours définir un préfixe de pile dédié (`KIKAN_E2E_PREFIX`, `KIKAN_TEST_PREFIX`) pour ne pas écraser une autre pile.

## 7. Migrer un écran (lot 5)

Mise en page commune (classes de `styles.css`, section « Mise en page des écrans ») : `k-entete-page` (h1 et action
principale à droite), `k-intro` (texte d'introduction), `k-filtres` (grille de filtres ; `k-filtre-large`, `k-filtre-case`),
`k-grille-form` (formulaire sur deux colonnes, `k-pleine` pour une ligne entière), `k-case` (case à cocher et son texte,
cible 24 px, 44 au toucher), `k-groupe-cases` (fieldset de cases), `k-deux-colonnes`, `k-pile`, `k-badges`, `k-nombre`
(colonne de montants alignée à droite). Une barre de graphique se dessine en SVG (attributs de présentation), jamais avec
un `style`. Modèle de liste avec inspecteur et feuille : `pages/Assets.jsx` (domaine Parc, premier migré).


1. Remplacer `button`/`.ghost`/`.danger` par `Bouton`, les `<label>` + `<input>` par `Champ`, les `<table>` par `Tableau`,
   les badges par `BadgeStatut`, `window.confirm` et suppressions par `useDialogueSuppression`.
2. Supprimer les `style={{...}}` de l'écran (jetons et classes `k-`).
3. Identifiants en `k-id` ; statuts bruts (`affecte`, `prevu`) en libellés (`statuts.js`).
4. Retirer les classes d'avant devenues inutiles de `styles.css` dans la même PR.
5. Captures du domaine régénérées (`run_e2e.sh --captures`, données fictives), relues avant commit.

Domaine Personnes (deuxième migré, refonte Nuit lot D2) : même modèle que le Parc pour *Utilisateurs* (inspecteur, feuille, cartes sous 760 px) ;
logique d'affichage, agrégation des tuiles et minimisation par rôle dans `frontend/src/personnes.js` (ce qu'un rôle en lecture voit dans la fiche,
actions offertes à chaque rôle). Classes ajoutées : `k-encadre` (message en encadré, tons `info`, `attention`, `danger`,
mêmes paires de couleurs que les badges), `k-liste-puces`, `k-serre` (pile à petit écart), `k-vues` (contrôle segmenté de
vues sous le titre), `k-chiffres-salaries` (3 tuiles cliquables, 3 colonnes sous 640 px sans anneau ni aide), `k-outils-salaries`,
`k-defile-puces`, `k-btn.k-puce`, `k-puces-liste`, `k-compteur-filtre`, `k-panneau-filtres`, `k-filtres-feuille`, `k-bureau-seulement` ;
les colonnes de `Tableau` acceptent `infoBulle` pour le `title` de l'en-tête. Une recherche ou un filtre sur des personnes ne passe jamais dans une adresse : filtrer la liste déjà chargée, ou
envoyer le terme dans le corps d'une requête (comme la palette).

Domaine Cycle de vie (troisième migré) : *Remises*, *Sorties* et *Chartes* sur le modèle d'*Entités* (bouton principal qui
ouvre une feuille, liste en `Tableau` empilable) ; le lien `?user=` ouvre la feuille, le salarié déjà choisi. Parcours
d'arrivée et de départ : `components/EtapesParcours.jsx` (`EnteteParcours` : surtitre, titre, phrase d'avancement, barre en
SVG ; `EtapesParcours` : frise verticale, étape courante au repère orange `--accent` et `aria-current="step"` ;
`EncartProchaineAction` : encadré avec le bouton principal de la page) ; une voie d'exception (constat, clôture) se fait
dans une feuille. Logique d'affichage dans `frontend/src/cycle.js` ; statuts `remise` et `charte` dans `statuts.js`.
Classes ajoutées : `k-entete-parcours`, `k-surtitre`, `k-recit`, `k-progres`, `k-prochaine`, `k-parcours`, `k-frise`,
`k-jalon`, `k-etape*`, `k-journal`, `k-liste-nue`, `k-coupe` (identifiant long qui peut passer à la ligne),
`k-visionneuse` (pages d'une charte), `k-texte-charte`, `k-case-signature` (case agrandie en mode tablette),
`k-encadre.ok`. Mode tablette (`/signer/...`) : `.mode-signature .k-btn` porte les boutons à 56 px.

Domaine Support et portail (quatrième migré) : *Tickets* sur le modèle d'*Entités* (bouton principal **Nouveau ticket…** qui
ouvre une feuille, `?nouveau=1` de la palette l'ouvre aussi ; chiffres en `CarteChiffre` ; liste en `Tableau` empilable dont
`onOuvrir` mène à la fiche). Fiches ticket (informatique et portail) : `components/FicheTicket.jsx` (`EnteteTicket` : retour,
h1 avec la référence en `k-id`, badges, actions de statut ; `ListeMessages` : échanges, note interne au fond `--warn-bg` **et**
mention écrite ; `CartePiecesJointes` : dépôt par un `<label>` en bouton qui garde le focus visible, vignettes, suppression par
`useDialogueSuppression`) ; une seule action principale par état et confirmation avant **Annuler le ticket…**
(`transitionsTicket` dans `frontend/src/support.js`) ; type de message (public ou note interne) en `Segmente`. Portail :
*Mes tickets* (feuille **Ouvrir un ticket…**, `?nouveau=1&asset=` n'accepte qu'un matériel affecté au salarié,
`materielPreselectionne`) et *Mon matériel* en `Tableau` empilable. Statuts `ticket_criticite` et `ticket_securite` dans
`statuts.js`. Classes ajoutées : `k-entete-ticket`, `k-retour`, `k-fiche-ticket` (deux colonnes, une sous 960 px),
`k-carte-alerte`, `k-qualification`, `k-messages`, `k-message`, `k-message-tete`, `k-message-texte`, `k-compositeur`,
`k-depot`, `k-pieces`, `k-piece`, `k-piece-nom`, `k-vignette`, `k-encadre-ticket`.

Domaine Pilotage et administration (cinquième et dernier migré) : *Paramétrage* en **réglages** d'après le témoin de la
maquette D (`components/Reglages.jsx` : groupe titré au-dessus d'une carte, liste « libellé, valeur » en lecture seule ;
sections en liens `?onglet=<clé>` dans `nav` « Sections du paramétrage », `aria-current="page"`) ; une activation qui passe
par **Enregistrer** reste une case (`k-case`), pas un `Interrupteur`. *Comptes* sur le modèle d'*Utilisateurs* (liste,
inspecteur `PanneauDetail`, feuilles de création, de modification et de liaison ; mot de passe provisoire dans une feuille
`echapFerme={false}`). *Statistiques* : vues en `Segmente`, chiffres en `CarteChiffre` (dans une carte : `k-chiffres-carte`),
répartitions en `Tableau` (libellé, nombre, barre SVG `k-barre`). *Journal d'audit* : `Tableau` triable et empilable avec
`k-tri-mobile` ; une ligne en alerte porte un `BadgeStatut` « Alerte » (pas de couleur de ligne seule). Logique d'affichage
dans `frontend/src/pilotage.js` et `frontend/src/parametrage.js`. Classes ajoutées : `k-espace-haut`, `k-marge-bas`,
`k-exports`, `k-coupe`, `k-formulaire-large`, `k-titre-encadre`, `k-chiffres-carte`, `k-secret-affiche`, `k-colonnes-cases`,
`k-depot-occupe`, `k-details`, `k-reglages*`, `k-titre-section`, `k-groupe*`, `k-propriete*`, `k-form-ligne`,
`k-lignes-reglage`, `k-ligne-ajout`, `k-encadre-liste`, `k-secret`, `k-carte-secret`, `k-jeton`, `k-case-phrase`,
`k-nombre-court`, `k-choix-periodes`, `k-choix`, `k-apercu*`, `k-exemple`, `k-bloc`. `ConfirmButton` est supprimé :
`useDialogueSuppression` ou `useConfirm`. Restent hors domaine, avec des styles en ligne, avant le retrait de
`'unsafe-inline'` : connexion et mots de passe, *À propos*, *À valider*, `CarteConfirmation`, `DemandePoste`.
