# Cadrage - confier la conversation à un assistant depuis « À valider » (issue #486)

Maquette à valider : [delegation-assistant-486.html](delegation-assistant-486.html) (autonome, CSS et script en ligne, données fictives). Option A choisie le 2026-12-10. **Maquette validée le 2026-12-11** avec les trois choix recommandés (voir « Choix validés » ci-dessous). Ce document et la maquette sont la seule livraison de cette PR (documentation, T0) : **rien n'est codé**. Le lot de code (T2, il touche un secret et les droits) démarre après validation de la maquette (faite le 2026-12-11).

## Choix validés le 2026-12-11

1. L'entrée « À valider » est visible dès qu'un assistant est disponible pour le profil (critère 17), pas seulement quand une demande existe.
2. Le code est affiché d'emblée, sans bouton « Afficher » (critère 6).
3. Pas de bouton « Prolonger » : continuer = nouvelle délégation, nouveau code.

## État de l'existant (relu dans le code de `main`)

- Routes serveur déjà livrées : `POST /delegations` (201, renvoie `id`, `delegation` = secret affiché une fois, `expire_le`) et `POST /delegations/{id}/terminer` (204) : `backend/app/routers/confirmations.py:120-133`.
- Garde-fous serveur : le secret n'est stocké qu'en empreinte, 30 minutes au plus (`DUREE_DELEGATION`, `backend/app/confirmation_regles.py:42`), jamais au-delà de la session, une seule délégation active par compte et par jeton, fin automatique à la déconnexion, au changement de mot de passe, à la désactivation du compte ou à la révocation du jeton (`backend/app/confirmations.py:189-292`). Jeton inconnu, révoqué, expiré ou hors rôle : `404` « Assistant introuvable » (même réponse).
- Rôles qui peuvent déléguer : `rh`, `informatique`, `lecture` (`ROLES_DELEGANTS`, `confirmation_regles.py:47`). Un jeton assistant porte `confirmation_requise` et `roles_delegants` (`backend/app/models.py:543-545`).
- Interface : `frontend/src/confirmations.js:343-345` ne fait que décider si l'entrée « À valider » est visible (une demande en attente ou une délégation active), et `GET /confirmations/compteur` ne renvoie que le nombre de délégations actives. **Aucun bouton, aucun écran de délégation.** Le guide `docs/GUIDE-ASSISTANT-IA.md:155-156` marque ce bouton « À confirmer ».
- La liste des jetons (`GET /integrations/tokens`) est réservée à `informatique` (`backend/app/routers/integrations.py:34`) : un profil RH ou lecture ne peut pas la lire.
- Réutilisé de l'ancienne maquette `kikan-assistant-chat-maquette.html` (bloc « délégation » et message « La délégation a pris fin ») : la barre « Agit pour vous jusqu'à HH:MM » avec « Mettre fin » et le libellé de fin de délégation.

## Intention

Permettre à une personne connectée (rh, informatique, lecture) de confier sa conversation à un de ses assistants depuis « À valider » : bouton **« Confier à un assistant »**, choix dans la liste de **ses** assistants (noms de jetons seulement), **code secret affiché une seule fois** à coller dans l'assistant, **compte à rebours de 30 minutes au plus**, bouton **« Mettre fin »**. Le code reste en mémoire de la page : ni URL, ni journal, ni stockage du navigateur.

## Hors périmètre

- Prolonger une délégation (continuer = nouvelle délégation, nouveau code).
- Toute modification des garde-fous serveur existants (durée, fin à la déconnexion, empreinte, `404` uniforme).
- Effacer le presse-papiers du poste (non fiable depuis une page web ; limite documentée).
- Le client assistant lui-même (`kikan-assistant`) : où et comment il demande le code reste à sa charge.
- Création, révocation ou réglage des jetons assistant (page Intégrations, informatique).
- Notifications (e-mail, son) de fin de délégation.
- Le profil `demandeur` (portail salarié) : aucune délégation.

## Critères (GIVEN / WHEN / THEN)

Chaque critère devient un test (pytest, sécurité/droits, Vitest, parcours Playwright, axe). Données fictives : comptes `rh.demo@exemple.test`, jetons `DEMO-ASSIST-*`.

**Liste personnelle des assistants (route à créer)**

1. GIVEN un compte RH et deux jetons assistant dont un seul autorise le rôle RH WHEN il liste ses assistants THEN il reçoit uniquement le jeton autorisé, avec `id` et `nom` et **aucun autre champ** (ni empreinte, ni droits, ni entités, ni date d'expiration).
2. GIVEN un profil lecture WHEN il liste les assistants THEN il ne voit que ceux dont `roles_delegants` inclut `lecture`, actifs, non expirés et avec `confirmation_requise` (jamais la liste complète des jetons).
3. GIVEN un compte `demandeur` ou une requête sans session navigateur WHEN elle appelle la route THEN `404` pour le demandeur (même réponse qu'un assistant inconnu) et `401` sans session ; un jeton d'API ne peut pas l'appeler.
4. GIVEN un jeton assistant révoqué, expiré ou désactivé WHEN la liste est lue THEN il n'y figure pas.
5. GIVEN un compte sans aucun assistant autorisé WHEN il ouvre « À valider » THEN il voit « Aucun assistant n'est disponible pour votre profil », sans bouton « Confier ».

**Ouverture de la délégation**

6. GIVEN un assistant disponible WHEN la personne clique « Confier », choisit l'assistant et « Générer le code » THEN le code s'affiche, le focus est sur le champ du code, un avertissement « ne partagez pas votre écran » est visible, et l'heure de fin (30 minutes, ou la fin de session si elle vient avant) est indiquée.
7. GIVEN le code affiché WHEN la personne recharge la page, change de page ou clique « Masquer » THEN le code n'est plus affiché nulle part et ne peut pas être relu ; `localStorage`, `sessionStorage`, cookies, URL et historique du navigateur n'en contiennent aucune trace (test navigateur).
8. GIVEN le code affiché WHEN la personne active « Copier le code » au clavier THEN le presse-papiers contient exactement le code et un message de statut « Code copié » est annoncé (zone `role="status"`) ; si la copie est refusée, le code est sélectionné et un message invite à faire Ctrl+C.
9. GIVEN un assistant révoqué ou plus autorisé entre l'affichage de la liste et le clic WHEN la personne génère le code THEN `404` côté serveur, message « Cet assistant n'est pas disponible » en `role="alert"` qui ne dit pas pourquoi, et aucun code affiché.
10. GIVEN une délégation déjà active pour le même assistant WHEN la personne en génère une nouvelle THEN l'ancienne prend fin, son code n'est plus accepté, et l'écran n'affiche qu'une délégation active pour cet assistant.
11. GIVEN un compte `demandeur` WHEN il appelle `POST /delegations`, `GET /delegations` ou `GET /delegations/assistants` THEN `404` **neutre du portail** (`Not Found`, identique à une route inconnue : la liste blanche `ALLOWED_FOR_DEMANDEUR` répond avant la route) ; ce profil ne voit aucun bloc « Assistant ». Précisé le 2026-12-11 après le second avis de #541 : le texte d'origine annonçait « Assistant introuvable » (réponse de `creer_delegation` pour un jeton inconnu, qui reste celle d'un compte rh, informatique ou lecture).

**Délégation active, fin**

12. GIVEN une délégation active WHEN la page « À valider » s'ouvre ou se recharge THEN elle affiche l'assistant, l'heure de fin et le temps restant calculé depuis `expire_le` fourni par le serveur (route de lecture personnelle des délégations actives, à créer), jamais le code.
13. GIVEN une délégation active WHEN il reste 10, 5 puis 1 minute THEN une phrase courte est annoncée à chacun de ces seuils (zone `role="status"` polie) et **aucune annonce n'a lieu à chaque seconde** (le chiffre qui défile n'est pas une zone `aria-live`) ; sous 5 minutes un message écrit « Moins de 5 minutes » s'ajoute.
14. GIVEN une délégation active et 2 demandes en attente WHEN la personne clique « Mettre fin » puis confirme THEN la délégation se termine, les 2 demandes sont annulées, le message « La délégation a pris fin » est annoncé et le focus est sur un élément utile ; si elle choisit « Garder », rien ne change et le focus revient sur « Mettre fin ».
15. GIVEN une délégation active WHEN la session se ferme, le mot de passe change, le compte est désactivé ou le jeton révoqué THEN l'écran affiche « La délégation a été coupée » (motif en une phrase, sans nom de personne ni contenu de demande).
16. GIVEN la fin à zéro du compte à rebours WHEN le temps est écoulé THEN l'écran passe à « La délégation a pris fin » sans action de la personne, et un rechargement montre la même chose (couvert par l'issue #546 : `GET /delegations/terminees`, motif donné par le serveur, 10 minutes).

**Entrée du menu**

17. GIVEN un profil rh, informatique ou lecture avec au moins un assistant disponible et rien à valider WHEN il ouvre le menu THEN l'entrée « À valider » est présente sans badge (aujourd'hui : seulement avec demande ou délégation, d'où un bouton introuvable) ; sans assistant ni demande, l'entrée reste cachée.

**Accessibilité (RGAA / WCAG 2.2 AA, axe clair et sombre sur chaque état)**

18. GIVEN chacun des 6 états de la maquette WHEN la page est parcourue au clavier seul THEN tout est atteignable et actionnable, le focus est toujours visible (anneau 3 px), l'ordre est logique et aucun piège de focus n'existe ; axe ne remonte aucune violation critique ou sérieuse, en clair et en Nuit, et à 320 px sans défilement horizontal.

## Alternatives écartées

- **Bouton « Confier » dans le panneau de discussion** : ce n'est pas le choix de l'utilisateur (option A) et le panneau n'existe pas encore côté Kikan.
- **Un bouton par assistant dans une liste** : plus de clics évités, mais la liste change selon le profil et le secret apparaîtrait sous un bouton ambigu ; un seul bouton puis un choix explicite.
- **Étendre `GET /integrations/tokens` aux profils RH et lecture** : élargirait la lecture des jetons (droits, entités, échéances) ; route personnelle réduite à `id` et `nom` à la place.
- **Code stocké (session, `localStorage`) pour le retrouver au rechargement** : contraire à la règle « mémoire de page seulement » ; on regénère.
- **Code masqué par défaut avec « Afficher »** : protège d'un regard mais ajoute un clic ; écarté le 2026-12-11 (point 2 de la maquette) : le code est affiché d'emblée.
- **Bouton « Prolonger »** : demande une route et un contrat de sécurité nouveaux ; nouvelle délégation à la place.
- **Annonce vocale à chaque seconde ou minute** : harcèle le lecteur d'écran ; annonces aux seuils 10, 5, 1 minute et à la fin seulement.

## Les 5 questions RGPD

Aucune donnée personnelle nouvelle n'est créée : la table des délégations et les routes existent déjà. Les deux routes de lecture ajoutent une vue personnelle d'informations déjà stockées.

| Question | Réponse |
|---|---|
| Quelle donnée ? | Nom du jeton assistant (liste personnelle), identifiant et heure de fin de la délégation active du compte. Le code secret n'est **jamais** stocké ni journalisé (Kikan garde l'empreinte seulement). Aucune donnée de salarié n'apparaît dans le bloc. |
| Pourquoi ? | Permettre à la personne de confier sa conversation à un assistant sous son contrôle, avec preuve de son clic pour chaque écriture. |
| Qui la voit ? | Seulement le compte qui délègue (liste et délégation propres). Le code n'est vu que par la personne, une seule fois, dans sa page. L'informatique garde sa liste de jetons complète et le journal d'audit existant (`delegation_creee`, `delegation_terminee`, sans secret). |
| Combien de temps ? | Le code n'existe que dans la page, au plus 30 minutes de validité. La ligne de délégation expirée est purgée après 24 h (inchangé). Rien n'est ajouté aux conservations. |
| Comment l'effacer ? | « Masquer », « Mettre fin », rechargement ou déconnexion effacent l'affichage et terminent la délégation. La purge RGPD et la révocation du jeton existantes couvrent le reste ; aucune copie dans les sauvegardes ou les journaux (à confirmer par test : le secret n'apparaît ni dans les logs ni dans `audit`). |

À reporter dans la PR du lot de code et le `CHANGELOG.md` si le traitement change (il ne devrait pas changer : à confirmer à la revue).

## Sécurité par conception (relecture avant code)

- Qui peut appeler : session navigateur des rôles `rh`, `informatique`, `lecture` seulement ; jeton d'API refusé ; `demandeur` en `404`. Chaque nouvelle route porte sa garde serveur, est déclarée dans `docs/api/couverture-v1.yml` et testée dans `tests/security_check.py` (401/403/404).
- Détournée, que se passe-t-il ? La route de liste ne renvoie que `id` et `nom` : au pire, un compte voit le nom de ses propres assistants. Le code secret n'est jamais sur ces routes de lecture.
- Aucune dépendance nouvelle ; CSP stricte conservée (aucun script ou style en ligne dans l'application : la maquette en contient, pas le code livré).

## Effort estimé du lot de code (T2)

| Poste | Estimation |
|---|---|
| Backend : route de liste personnelle des assistants et route de lecture des délégations actives (réponse réduite, `expire_le`), contrat interne, `couverture-v1.yml` | 0,5 j |
| Frontend : bloc « Assistant » dans « À valider » (états 1 à 6), visibilité de l'entrée du menu, compte à rebours calculé et annonces aux seuils, copie, focus, styles clair et Nuit | 1 à 1,5 j |
| Tests : pytest (droits, rôle, jeton révoqué, secret absent des journaux), `security_check`, `scope_check` si applicable, Vitest, parcours Playwright (affichage unique du code, aucune trace de stockage), axe clair/Nuit et 320 px | 1 j |
| Documentation : `GUIDE-ASSISTANT-IA.md` (retirer « À confirmer »), `GUIDE-UTILISATEUR.md`, `API.md`, `CHANGELOG.md`, registre des traitements si besoin, BPMN 2.0 du processus de délégation (`docs/processus/`) avec état en Mermaid et BPMN | 0,5 j |
| Captures (6 états, clair et Nuit) et revue de la maquette finale | 0,5 j |
| **Total** | **3,5 à 4 j** (un lot ; la route personnelle et le bouton peuvent être deux PR si l'on veut une livraison en deux temps : environ 1,5 j puis 2,5 j) |

## Non vérifié à ce stade

- Le rendu a été contrôlé dans Chrome sans tête (thème sombre du système) ; le thème clair et les tailles 320 px / 200 % n'ont pas été vues à l'écran, ni testées avec un lecteur d'écran réel ou axe. Les contrastes reprennent les jetons de `frontend/src/styles.css` ; les couleurs « succès » (`--ok`) sont propres à la maquette et à reprendre dans la charte si elles n'y existent pas.
- Les relectures de code ci-dessus sont des constats de `main` au 2026-12-10 : à reprendre au démarrage du lot de code.
- Le comportement du presse-papiers sur d'autres navigateurs et en HTTP simple (sans contexte sécurisé) n'est pas testé : repli prévu en sélection manuelle.
