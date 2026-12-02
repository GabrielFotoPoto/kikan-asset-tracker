---
name: grille-interface-web
description: Relit le code de l'interface de Kikan (frontend/src, React) avec la grille "Web Interface Guidelines" de Vercel, adaptée au projet (français, WCAG 2.2 AA de bonne foi, CSP stricte, pas de rendu serveur). À utiliser après une modification d'une page ou d'un composant, avant une demande de fusion qui touche l'interface, ou quand on demande une revue d'ergonomie ou d'accessibilité du code.
---

# /grille-interface-web

Relecture du code de l'interface avec une grille de règles concrètes (accessibilité, focus, formulaires, contenus, thèmes,
navigation). Elle complète l'audit automatique (`bash tests/e2e/run_e2e.sh --accessibilite`, axe-core) : axe voit la page
rendue, cette grille voit le code (ce qu'axe ne peut pas juger : libellés trop vagues, confirmation des actions
destructrices, état dans l'adresse, messages d'erreur sans solution...).

Argument : fichiers ou motif à relire (ex. `frontend/src/pages/Parametres.jsx`). Sans argument : les fichiers de
`frontend/src` modifiés sur la branche (`git diff --name-only origin/main...HEAD -- frontend/src`).

## Démarche

1. Lire `regles-vercel.md` (dans ce dossier) en entier.
2. Appliquer ces règles aux fichiers, **avec les adaptations à Kikan ci-dessous, qui priment**.
3. Rendre les constats groupés par fichier, au format `fichier:ligne - constat`, en français, sans préambule. Pour chaque
   fichier sans constat : `ok`. Terminer par les trois corrections les plus utiles.

## Adaptations à Kikan (priment sur la grille)

- **Langue et typographie** : interface en français. Ignorer « Title Case » : majuscule au premier mot seulement. Guillemets
  « » plutôt que les guillemets anglais. Les « … » et les nombres en chiffres s'appliquent. Les textes sont aujourd'hui
  écrits sans accents : ne pas signaler l'absence d'accents tant que le plan de passage aux accents n'est pas engagé, et
  ne jamais mélanger accents et non-accents dans un même écran.
- **Accessibilité** : objectif WCAG 2.2 AA « de bonne foi », sans conformité RGAA déclarée. Préférer l'élément natif
  (`<button>`, `<a>`, `<label>`) à ARIA ; la règle « keyboard handlers » ne vise que les éléments non natifs rendus
  cliquables (à remplacer par un `<button>`).
- **Pas de rendu serveur** (React + Vite, application monopage) : la section « Hydration Safety » et les mentions Next.js
  (`priority`, `nuqs`) ne s'appliquent pas ; l'idée « l'état dans l'adresse » s'applique avec `useSearchParams`.
- **Rien d'externe** : la politique CSP (`frontend/nginx.conf`) n'autorise que l'origine de Kikan (`font-src 'self'`). Ne jamais proposer de
  CDN, de police web distante ni de `preconnect`. Polices système (`system-ui`) pour le corps et la chasse fixe, Space Grotesk auto-hébergée (`frontend/public/polices`) pour les titres et chiffres clés.
- **Styles en ligne** : `style={{...}}` est à éviter dans le code nouveau (préférer une classe de `styles.css`) ; leur
  disparition permettra de retirer `'unsafe-inline'` de `style-src`.
- **Actions destructrices** : suppression définitive par `useDialogueSuppression` (charte, skill `kikan-charte`), autre
  action à confirmer par `useConfirm` (fenêtre commune `ConfirmDialog`) ; libellé du bouton qui dit ce qui sera touché, avec
  des points de suspension (« Supprimer… », « Désactiver… »). Le déclencheur d'une suppression ou d'une purge est un
  `Bouton variante="danger"` ; action en lot ou irréversible (RGPD, purge) : `useConfirm({ danger: true })` avec un aperçu de
  ce qui sera touché, et `requireText` si rien ne peut être récupéré. `ConfirmButton` (confirmation dans la ligne) a été
  retiré au lot 5 de la charte.
- **Grands tableaux** : la virtualisation n'est pas demandée ; Kikan pagine (`useTableau`, `Pagination`, `ThTri`).
- **Données personnelles** : un constat ne doit jamais recopier une donnée réelle ; les exemples viennent du jeu de
  démonstration fictif (`scripts/demo.sh`).

## Provenance et licence

- `regles-vercel.md` : copie de `command.md` du dépôt
  [vercel-labs/web-interface-guidelines](https://github.com/vercel-labs/web-interface-guidelines), commit
  `434b7f91364665f2f733b310ec54809bf8f37937`, lue en entier avant copie (règles en Markdown, aucun script, aucun appel
  réseau). Seule modification : tirets longs remplacés par « - » (règle d'écriture du dépôt, `tests/hygiene_check.py`).
- Licence MIT, Copyright (c) 2025 Vercel Labs : texte dans `LICENSE-vercel`, à conserver avec la copie.
- Mise à jour : relire la nouvelle version, puis recopier à la main en notant le commit. Ne pas utiliser
  `npx skills add` ni d'installeur (`install.sh` du dépôt d'origine).
