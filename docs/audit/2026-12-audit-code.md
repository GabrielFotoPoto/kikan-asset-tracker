# Audit de code et de comportement - décembre 2026

Audit de sécurité défensif de Kikan, réalisé sur la branche `main` (après la PR #350), à la suite d'un audit externe de la version 0.9.2 (outil ARTEX, 28/11/2026) qui n'avait confirmé aucune vulnérabilité mais laissé onze pistes non testées. Cet audit les reprend une à une.

## Méthode et limites

- **Lecture du code** de `backend/app`, `frontend/src`, `frontend/nginx.conf` et `docker-compose.yml`, avec un recoupement automatique des routes et de leurs dépendances d'authentification.
- **Tests dynamiques** sur une pile jetable (`KIKAN_ENV=production`, secrets aléatoires, données fictives, détruite à la fin). Ils ont porté sur : documentation interactive, CORS, en-têtes, jetons de session (algorithme `none`, signature retirée, charge modifiée, époque de session, rejeu après déconnexion), verrouillage de connexion, écart de temps entre compte connu et inconnu, redirection de nginx, erreurs 500, et la course de la clôture de revue (test déterministe).
- **Non rejoué dynamiquement** : IDOR par rôle demandeur, routes `/v1` avec jeton, SSRF (GLPI, SMTP), téléversements hostiles (XLSX, DOCX, PDF), en-têtes des e-mails. Ces points reposent sur la lecture du code et sont marqués « code seul » ci-dessous.
- Ne sont pas refaits : champ `input` des erreurs 422, verrou de `POST /auth/reset`, en-têtes HTTP (traités par la PR #355).
- Tout ce qui n'est pas listé comme testé ci-dessus a été établi par lecture du code : la colonne « Preuve » de la synthèse et les titres de section le disent pour chaque candidat.
- Sans exploit prêt à l'emploi : chaque point décrit le défaut, l'impact et la correction.

## Synthèse

| # | Candidat | Verdict | Gravité | Preuve |
|---|---|---|---|---|
| 1 | Injection SQL | Non exploitable (jokers `LIKE` et `OFFSET` : voir défauts faibles) | Faible | Code seul ; `offset` testé |
| 2 | XSS, injection de formules, PDF | Non exploitable | - | Code seul |
| 3 | Courses TOCTOU | **Confirmé** pour la clôture de revue ; non exploitable pour statut de ticket et signature | Moyenne | Code ; clôture de revue testée (test déterministe) |
| 4 | Téléversements | Non exploitable (réserves faibles) | Faible | Code seul |
| 5 | CORS | Non exploitable | - | Testé |
| 6 | JWT et sessions | Non exploitable | - | Testé |
| 7 | `/v1` en écriture | Non exploitable | - | Code seul |
| 8 | IDOR | Non exploitable | - | Code seul |
| 9 | SSRF | Non exploitable en lecture ; sondage aveugle par un administrateur | Faible | Code seul |
| 10 | Authentification | Non exploitable ; plafond par adresse à documenter | Faible | Testé |
| 11 | Divers | Non exploitable ; réserves faibles | Faible | Testé en partie (documentation, redirection HTTP, 500) ; le reste par le code |

Aucun défaut critique ni élevé. Un défaut de gravité moyenne confirmé, corrigé par la PR #353.

## Détail par candidat

### 1. Injection SQL - non exploitable (code seul ; `offset` testé)
- Tous les `text()` sont statiques avec paramètres liés (verrous consultatifs, verrou de migration, ordre d'import). Aucune requête n'est construite par concaténation avec une saisie.
- Tris dynamiques : liste blanche (`audit_log.py`, `TRIS`) et sens en `Literal`. Aucun `getattr(Modele, champ_client)` n'atteint une requête.
- Recherche `/v1/users` : `LIKE` avec échappement (`escape="!"`). Les recherches de tickets et de postes filtrent en Python.
- Limites de pagination bornées partout (`le=50` à `1000`).
- Réserves faibles : voir la section « Défauts de gravité faible ».

### 2. XSS et injection de formules - non exploitable (code seul)
- Aucun `dangerouslySetInnerHTML`, `innerHTML`, `eval`, `javascript:` dans `frontend/src`. Les `href` dynamiques viennent du serveur (adresse GitHub contrainte à `https://github.com/`). Noms, titres et commentaires passent par le JSX échappé.
- CSP de nginx : `default-src 'self'`, pas de script en ligne ni d'`eval`, `object-src 'none'`, `frame-ancestors 'none'`. Seul `style-src 'unsafe-inline'` subsiste (faible).
- Exports XLSX : cellules écrites comme texte (`data_type "s"`), jamais évaluées. Exports CSV : les cinq appelants neutralisent `= + - @ tabulation retour-chariot` (`_safe_cell`) ; le modèle d'import n'écrit que des exemples fixes.
- PDF (reportlab) : tout texte utilisateur passe par `escape()` avant `Paragraph`. E-mails : texte brut, en-têtes refusant CR/LF.

### 3. Courses TOCTOU
- **`POST /tickets/{id}/statut` - non exploitable** : `SELECT ... FOR UPDATE` avant la lecture du statut ; la seconde requête reçoit 409.
- **`POST /assignments/{id}/sign` - non exploitable** pour la double signature : la ligne de l'affectation est verrouillée puis la signature existante relue ; aucune contrainte d'unicité en base, l'unicité repose sur ce verrou et tous les chemins de signature y passent. Réserve faible : une restitution ou un échange simultané peut faire signer un PDF listant du matériel déjà rendu (incohérence du reçu, pas d'élévation de droits ; non reproduit).
- **Acceptation de charte** : sans objet, l'acceptation est la signature de la remise ; l'activation d'une version est protégée par l'index unique partiel `uq_policy_active_scope`.
- **Clôture de revue - CONFIRMÉ, gravité moyenne** : `cloturer` et `decider` (`backend/app/revue_acces.py`) testaient l'état de la revue sans verrou.
  - **Impact** : une décision « à retirer » arrivant pendant la clôture pouvait échapper au rapport scellé et au marquage du retrait, laissant un accès ouvert dans une revue close ; deux clôtures simultanées scellaient deux rapports sous la même clé (empreinte en base possiblement différente du PDF stocké) et traçaient deux fois la clôture. Comptes informatique ou de portée requis, horaire serré.
  - **Correction** : verrou de la ligne de la revue et relecture de son état avant toute décision ou clôture (PR #353). Test déterministe : échoue avant, passe après.

### 4. Téléversements - non exploitable, réserves faibles (code seul)
- Type réel par octets magiques pour les imports, chartes, pièces jointes et logos ; images ré-encodées ; PDF reconstruit page par page (annotations et actions retirées, chiffrement refusé).
- Noms de fichiers jamais utilisés comme chemins (clé de stockage calculée côté serveur) ; `Content-Disposition` assaini ; pièces jointes en `attachment` avec `nosniff`, jamais de SVG ni de HTML.
- XML : `defusedxml` imposé par le chargeur XLSX ; le DOCX n'est pas analysé par l'API (contrôle de structure du ZIP seulement, puis conversion dans un conteneur isolé : réseau interne, lecture seule, `cap_drop ALL`).
- Zip bombs : 2000 entrées et 150 Mo décompressés au plus.
- Réserves faibles : plafond de taille effectif porté par nginx (12 Mo) ; le corps est écrit sur disque temporaire avant le refus applicatif ; 150 Mo de XML décompressé peuvent encore être lus (coût CPU et mémoire).

### 5. CORS - non exploitable
- Origines explicites (jamais `*`), `Allow-Credentials` absent. Test : l'origine `https://evil.com` n'est pas reflétée, ni en direct ni par nginx ; la requête préliminaire est refusée (400).
- Réserve faible : les origines par défaut (`localhost:3000`, `localhost:3443`) restent actives si la variable n'est pas définie.

### 6. JWT et sessions - non exploitable (testé)
- Algorithme fixé à HS256 (liste fermée) : jetons `alg:none`, algorithme HS512, signature conservée avec charge modifiée (rôle, époque de session) : tous refusés (401).
- Le rôle est relu en base, jamais lu dans le jeton. L'époque de session change à la désactivation, au changement de rôle et de mot de passe. Déconnexion : jeton révoqué (rejeu refusé, testé).
- Cookie : `HttpOnly`, `Secure`, `SameSite=Strict`, en-tête anti-CSRF exigé sur les méthodes qui modifient.
- Réserve faible : l'incrément de l'époque de session n'est pas verrouillé dans `change_password` (fenêtre très étroite entre deux opérations simultanées). Pour `reset_password`, le compte est désormais verrouillé par la PR #355.

### 7. `/v1` en écriture - non exploitable (code seul)
- Commentaires et pièces jointes exigent le droit d'écriture avant toute recherche ; le périmètre est contrôlé par `_ticket_by_ref` (inexistant et hors portée donnent le même 404). Tickets de sécurité refusés. Jetons d'assistant : confirmation obligatoire.
- Jetons : empreinte SHA-256 de 256 bits, durée de vie de 1 à 365 jours, liste d'adresses, 300 requêtes par minute et par jeton.

### 8. IDOR - non exploitable (code seul)
- `GET /tickets/materiel-salarie/{id}` : rôle informatique et périmètre, 404 hors portée. Rôle demandeur : liste blanche de routes, tickets filtrés en SQL sur le salarié.
- Documents d'affectation et chartes : périmètre vérifié, 404 sinon. Le recoupement automatique des routes ne révèle aucune route de données sans authentification : seules `/auth/login`, `/auth/logout`, `/auth/forgot`, `/auth/reset` (et sa configuration), `/branding`, le SSO, `/health`.

### 9. SSRF - non exploitable en lecture ; sondage aveugle par un administrateur (faible ; code seul)
- `/storage/test` et `/storage/pieces-jointes/test` n'ont aucun paramètre : la cible vient de l'infrastructure. LDAP et SSO : hôtes en variables d'environnement ; découverte SSO validée (émetteur et autorité).
- `/glpi/tester` et `/mail/test` : cible réglée par un compte informatique. Schémas `http`/`https` seulement, redirections non suivies (GLPI), adresses de métadonnées cloud et link-local refusées (nom résolu et contrôlé). Le bouclage et les réseaux privés sont permis par conception (GLPI et SMTP internes). Les réponses ne renvoient jamais le contenu de la cible, seulement des comptages ou le type d'erreur.
- Réserves faibles : sondage de ports à l'aveugle par un compte informatique (réseau interne), résolution du nom refaite à la connexion (rebinding, limite déjà reconnue dans `netguard.py`), appel au convertisseur par `urllib` qui suit les redirections (cible fixée par l'environnement).

### 10. Authentification - non exploitable (testé)
- Connexion : réponse uniforme (401 « Identifiants invalides »), bcrypt toujours exécuté (empreinte factice) ; temps mesurés équivalents pour un compte connu et inconnu (environ 0,20 s dans les deux cas). `/auth/forgot` : réponse unique 202, limitée.
- Verrouillage (testé) : refus (429) après 5 échecs sur la clé compte + adresse ; limite globale par adresse de 30 échecs. Casse et espaces normalisés avant la clé.
- Réserve : la clé comprend l'adresse, il n'existe pas de plafond global par compte (choix assumé : un attaquant distant ne peut pas verrouiller l'administrateur) ; derrière un autre proxy que nginx, toutes les adresses se confondent (voir la PR #349 sur la confiance accordée à `X-Real-IP`).
- Pas de mot de passe par défaut : sans variable, mot de passe aléatoire écrit une fois dans les journaux, changement obligatoire. Comptes SSO et LDAP : mot de passe local refusé ; comptes de secours encadrés.

### 11. Divers - non exploitable, réserves faibles (testé en partie)
- `/docs`, `/redoc`, `/openapi.json` : 404 en production (testé, en direct et par nginx).
- Erreurs 500 : page générique de Starlette, sans trace.
- API directe : seuls `nosniff` et `no-store` (pas de CSP ni HSTS, port lié à `127.0.0.1`).
- nginx : TLS 1.2 et 1.3, chiffrements ECDHE, HSTS un an. La redirection HTTP vers HTTPS reprend l'en-tête `Host` (testé : `Location` reprend l'hôte fourni) ; exploitable seulement par une requête forgée (empoisonnement de cache), jamais par un lien.
- Liens des e-mails de réinitialisation : construits depuis `KIKAN_PUBLIC_URL`, jamais depuis `Host`. Aucune redirection ouverte côté API ni interface.

## Défauts de gravité faible (sans PR)

| Réf. | Constat | Piste |
|---|---|---|
| F1 | `GET /audit?offset=<nombre au-delà d'un entier 64 bits>` renvoie 500 (testé) ; mêmes `offset` sans plafond dans plusieurs routes `/v1` et `revues.py` | `le=2_147_483_647` partout |
| F2 | Jokers `%` et `_` non échappés dans la recherche des lignes de revue (`routers/revues.py`) et le filtre d'action du journal | reprendre l'échappement de `/v1/users` |
| F3 | Jeton de réinitialisation (30 min, usage unique) et ticket SSO (60 s) dans l'URL, donc dans le journal d'accès de nginx | masquer la requête de ces chemins dans le journal |
| F4 | Redirection HTTP de nginx fondée sur `$host` | utiliser `KIKAN_PUBLIC_URL` |
| F5 | Plafond de taille des téléversements porté uniquement par nginx ; XLSX jusqu'à 150 Mo décompressés | plafond applicatif sur `Content-Length`, limite plus basse |
| F6 | Pas de plafond global par compte (verrouillage lié à l'adresse) ; limiteur en mémoire, remis à zéro au redémarrage | documenter ; à étudier avec la supervision |
| F7 | Signature d'une remise : ni le salarié ni les actifs ne sont verrouillés (reçu possiblement incohérent après une restitution simultanée) | verrouiller les actifs de l'affectation |
| F8 | Époque de session incrémentée sans verrou dans `change_password` (`reset_password` est verrouillé depuis la PR #355) | passer par `compte_verrouille` |
| F9 | GLPI et SMTP : réseau privé permis sans option pour l'interdire ; résolution non épinglée | variable de durcissement et épinglage de l'adresse |
| F10 | `style-src 'unsafe-inline'`, HSTS sans `includeSubDomains`, CORS par défaut non vide en production, `CONVERTER_URL` sans refus des redirections | durcissements d'hygiène |
| F11 | Jeton `/v1` cherché par égalité d'empreinte sans `compare_digest` (entropie de 256 bits : sans effet pratique) | hygiène |

## Ce qui n'est pas vérifié

- IDOR, `/v1` avec jeton, SSRF et téléversements hostiles : lecture du code, pas de rejeu dynamique.
- Comportement de PostgreSQL sur les identifiants énormes en écriture (hors `offset`).
- Durée réelle des écarts de temps de `/auth/forgot` et du chemin LDAP.
- Rendu des vignettes de pièces jointes avec la CSP (`img-src` n'autorise pas `blob:`).
- Aucune analyse réseau externe, aucune charge : débit modéré sur la pile jetable.
