# Spécification fonctionnelle et technique - Gestion de tickets native (v0.9)

> **Statut** : tous les lots de la v0.9 (`G1`, `G2`, `G3`, `G4a`, `G4b`, `G5`, `G6`, `G7`) sont livrés (migrations `0025` à `0030`, suites automatisées vertes).
> **Milestone GitHub** : `v0.9 - Tickets` (8/8 issues dans le projet *Kikan - feuille de route*).
> **Date** : 2026-11-24.

---

## 1. Objectif, contexte et alignement ISO 27001

Ajouter à Kikan un module **natif** de gestion de tickets (incidents, demandes de support, événements et incidents de sécurité) accompagné d'un **portail salarié**, afin que les petites et moyennes structures puissent gérer leur parc matériel et leur support informatique dans un seul outil, **sans devoir déployer GLPI** en parallèle.

Le connecteur GLPI existant (`B5`) reste disponible pour les organisations qui disposent déjà de GLPI.

### Alignement ISO/IEC 27001:2022 (Annexe A)
En complément des contrôles déjà soutenus par Kikan (`A.5.9`, `A.5.10`, `A.5.11`, `A.5.18`), ce module soutient :
- **A.6.8** - Signalement des événements de sécurité de l'information (canal dédié accessible aux salariés).
- **A.5.24 à A.5.26** - Planification, évaluation et réponse aux événements et incidents de sécurité de l'information (qualification, escalade, confinement, traçabilité).
- **A.5.27** - Tirer des enseignements des incidents de sécurité (cause racine, actions correctives, KPI sécurité).

> **Important** : Kikan facilite la conformité du SMSI mais n'est pas certifié ISO 27001.

---

## 2. Acteurs, rôles et matrice des droits (RBAC)

Un 4e rôle **`demandeur`** est ajouté aux rôles existants (`informatique`, `rh`, `lecture`). Un compte `demandeur` est obligatoirement rattaché à une fiche salarié active (`accounts.user_id -> users.id`).

| Capacité / Ressource | `demandeur` (salarié) | `informatique` | `rh` | `lecture` |
|---|---|---|---|---|
| Ouvrir un ticket | Oui (pour lui-même ; ses actifs affectés sont pré-proposés) | Oui (pour tout salarié, actif ou ticket interne IT) | Non (les RH continuent d'utiliser `Besoins` à l'arrivée) | Non |
| Consulter la liste et le détail des tickets | **Uniquement ses propres tickets** (règle 1 ci-dessous) | Tous (global) | Aucun accès aux tickets individuels | Aucun accès aux tickets individuels |
| Consulter son matériel affecté | Oui (lecture seule dans *Mon espace*) | Tous (global) | Périmètre d'entité | Périmètre d'entité |
| Commentaires publics | Lecture + ajout sur ses propres tickets (non fermés/annulés) | Lecture + ajout | Non | Non |
| Notes internes IT | **Jamais visibles** (filtrées côté serveur) | Lecture + ajout | Non | Non |
| Pièces jointes | Ajout + téléchargement sur ses propres tickets | Ajout + téléchargement + suppression | Non | Non |
| Signaler un événement de sécurité | Oui (case dédiée à l'ouverture) | Oui (ouverture ou requalification) | Non | Non |
| Qualifier un signalement, escalader en `incident`, rétrograder | Non (ne voit que son ticket public, jamais le dossier d'investigation) | Oui (qualification, escalade, rétrogradation, confinement, clôture) | Non | Non |
| Statistiques et KPI tickets | Non | Oui (global, exports CSV/Excel) | Non en v0.9 | Non en v0.9 |
| Gestion des comptes salariés et AD/LDAP | Non | Oui | Non | Non |
| Reste de Kikan (parc, salariés, recherche `Ctrl+K`, statistiques, paramétrage, chartes, revues) | **Aucun accès** (refus par défaut, voir règle 4) | Inchangé | Inchangé | Inchangé |

### Règles impératives de contrôle d'accès
1. **Isolation stricte du demandeur** : côté API, toute requête sur `/tickets*` ou `/mon-espace/*` émise par un `demandeur` passe par une dépendance unique `demandeur_dep`, qui vérifie **à chaque requête** :
   - que `current_account.user_id` n'est **pas nul** (un compte sans fiche salarié n'a accès à rien : sinon la comparaison de deux valeurs nulles donnerait accès aux tickets internes IT et aux tickets anonymisés) ;
   - que la fiche `User` liée existe et a le statut `actif` ;
   - que le ticket appartient au salarié, par un filtre **dans la requête SQL** (`WHERE tickets.user_id = :user_id`), jamais par une comparaison faite après chargement.

   En cas d'écart, l'API renvoie **404** (jamais 403) pour empêcher l'énumération. Aucune route ticket ne lit un ticket pour un `demandeur` sans passer par cette dépendance.
2. **Aucun accès au module pour `rh` et `lecture`** : ces deux rôles reçoivent **403** sur toutes les routes `/tickets*` (liste, détail, commentaires, pièces jointes, dossier sécurité) et sur `/stats/tickets`. C'est un refus de rôle, décidé avant tout accès aux données : il ne révèle l'existence d'aucun ticket et il est journalisé par le middleware d'audit, qui ne trace que les 401 et 403. Les statistiques de tickets leur sont fermées de la même façon en v0.9 (§10). La palette de commande (`POST /palette`, `Ctrl+K`) ne renvoie des tickets **qu'au rôle `informatique`**.
3. **Étancheité des données internes** : les commentaires marqués `interne = true` et les champs du dossier d'investigation sécurité ne sont **jamais chargés** pour un `demandeur` : les notes internes sont écartées dans la requête SQL (`WHERE interne = false`) et les schémas Pydantic du portail ne contiennent pas ces champs (double barrière).
4. **Refus par défaut pour le rôle `demandeur`** : aujourd'hui, la plupart des routes de lecture de Kikan n'exigent qu'un compte authentifié (`get_current_account` ou `writer_guard`, qui ne filtre que les écritures). Un `demandeur` ne doit atteindre **que** une liste blanche de gabarits de route : `/auth/me`, `/auth/change-password`, `/auth/logout`, `/auth/session`, `/auth/session/prolonger`, `/apropos`, `/branding`, `/mon-espace/materiel`, `/tickets`, `/tickets/natures`, `/tickets/{ticket_id}`, `/tickets/{ticket_id}/statut`, `/tickets/{ticket_id}/commentaires`, `/tickets/{ticket_id}/pieces-jointes` et `/tickets/{ticket_id}/pieces-jointes/{pj_id}`. Le contrôle est central, dans `get_current_account`, sur le gabarit de la route (`request.scope["route"].path`), sur le modèle de `ALLOWED_WHEN_PASSWORD_MUST_CHANGE`.
   - **Hors liste blanche : 404**, identique à celui d'une route inconnue (`{"detail": "Not Found"}`), uniforme et décidé avant tout accès aux données : la route ne révèle pas son existence et aucun élément n'est révélé. Le middleware d'audit ne journalisant que les 401 et 403, la garde pose un marqueur sur la requête (`auth.SCOPE_REFUS_PORTAIL`) et le refus reste journalisé (statut 404, acteur pseudonyme `dem-<id>`, sans corps de requête), plafonné à 60 par minute et par couple (adresse IP, appelant) comme les autres refus : un salarié qui sonde l'application laisse une trace. Un 404 ordinaire (route inconnue, ressource introuvable) n'est pas journalisé. `POST /palette` (`Ctrl+K`) fait partie des routes fermées. Le 403 retenu jusqu'à la version 0.13.0 est remplacé : l'ancienne justification (journalisation) ne tient plus. Restent en 403 pour un salarié : le mot de passe provisoire, une méthode réservée à l'informatique sur un chemin de la liste blanche (`PUT /tickets/{id}`, `POST /tickets/natures`, `DELETE /tickets/{id}/pieces-jointes/{pj_id}`), la note interne, un compte non rattaché à une fiche active ou un salarié sorti.
   - **Dans la liste blanche : 404** pour toute ressource qui n'appartient pas au salarié (règle 1).
5. **Portée toujours vide pour un `demandeur`** : `accounts.portee_globale` est forcé à `false` à la création et à chaque changement de rôle, aucune ligne `account_scopes`, et `compute_scope` renvoie une portée vide pour ce rôle quelle que soit la valeur en base (seconde barrière si la liste blanche était contournée).

---

## 3. Authentification et provisionnement des salariés (3 modes)

Pour couvrir aussi bien les organisations sous Microsoft 365, les PME équipées d'un Active Directory sur site et les petites structures sans aucun annuaire, trois modes sont pris en charge, activables et combinables selon les règles du §3.4.

### 3.1 Mode 1 - Comptes locaux (structures sans annuaire)
- Depuis la page *Utilisateurs* (fiche salarié ou sélection en lot), un administrateur `informatique` peut créer un compte `demandeur` local lié à chaque salarié `actif` disposant d'une adresse e-mail (ou d'un identifiant généré).
- Deux modes de remise initiale :
  - **Lien d'activation par e-mail** (si SMTP configuré) : réutilise le mécanisme `PasswordResetToken` (jeton haché, usage unique) avec une **durée de validité propre de 72 heures par défaut** (réglable de 24 à 168 h) : les 30 minutes par défaut (réglables de 5 à 60 min) de la réinitialisation de mot de passe sont trop courtes pour un e-mail d'accueil. Un lien expiré se régénère depuis la fiche salarié.
  - **Mot de passe provisoire** affiché une seule fois à l'écran avec changement obligatoire à la première connexion (champ existant `must_change_password`).
- **Politique mot de passe** : identique aux autres comptes locaux (bcrypt, 12 caractères min, 72 octets max, verrouillage progressif après échecs).
- **Départ d'un salarié** : le passage d'un `User` au statut `sorti` (parcours de départ ou modification) coupe l'accès **immédiatement**, parce que `demandeur_dep` relit le statut de la fiche à chaque requête (règle 1 du §2). Ce contrôle ne dépend donc pas du chemin qui a posé le statut `sorti` (trois aujourd'hui dans le code : `lifecycle.py`, l'import et la saisie d'une fiche salarié), ni de ceux qui s'ajouteraient plus tard. En complément, le compte est désactivé et `token_epoch` incrémenté. Le compte et ses données sont ensuite effacés à l'échéance de conservation (§12).

### 3.2 Mode 2 - Extension du SSO Microsoft 365 / Entra ID (`B1`)
- Ajout du rôle d'application `Kikan.Demandeur`, à attribuer dans Entra ID à un groupe (par exemple « tous les salariés »). C'est le mode recommandé : l'accès reste décidé dans l'annuaire.
- Option paramétrable, désactivée par défaut : « autoriser tout membre du tenant dont l'adresse correspond à un salarié actif dans Kikan ». Elle exclut toujours les **comptes invités** (B2B) et exige, comme les autres rôles, la MFA si `sso_exiger_mfa` est actif.
- À la connexion OIDC + PKCE :
  - Si l'utilisateur porte `Kikan.IT` ou `Kikan.RH`, le comportement existant reste prioritaire.
  - Sinon, s'il est éligible `demandeur`, Kikan cherche d'abord un compte déjà lié par `sso_oid` (identifiant stable Entra, règle existante de `Account`). L'adresse e-mail ne sert **qu'à la première connexion**, pour trouver la fiche `User` active (insensible à la casse) ; ensuite seul `sso_oid` fait foi, car une adresse peut être modifiée ou réattribuée.
  - `users.email` n'étant pas unique, si **plusieurs** fiches actives portent la même adresse, la connexion est refusée (même réponse 403) et l'informatique est invitée à corriger les fiches.
  - Si trouvée : création ou mise à jour du compte `Account` (`role = demandeur`, `user_id = user.id`, `source_auth = sso`), puis ouverture de session.
  - Si aucune fiche `User` active ne correspond : refus uniforme **403** (« Accès non provisionné dans Kikan ») et trace dans `AuditLog` sans PII.

### 3.3 Mode 3 - Active Directory local (LDAP / LDAPS)
- **Protocole** : LDAPS (port 636) ou LDAP + StartTLS (port 389). Le LDAP non chiffré est **refusé par défaut** (pas de transmission de mot de passe en clair). Possibilité de monter le certificat CA interne de l'entreprise en volume (volume `/ca` déjà monté dans le conteneur, variable `KIKAN_LDAP_CA_BUNDLE=/ca/<fichier>.pem`, comme pour WebDAV et le SSO) pour vérifier le certificat du contrôleur de domaine.
- **Configuration** :
  - **Connexion à l'annuaire en variables d'environnement** (comme le SSO et le partage SMB) : `KIKAN_LDAP_HOSTS`, `KIKAN_LDAP_PORT`, `KIKAN_LDAP_TLS` (`ldaps` | `starttls`), `KIKAN_LDAP_BASE_DN`, `KIKAN_LDAP_BIND_DN`, `KIKAN_LDAP_CA_BUNDLE`. Si l'hôte était modifiable depuis l'interface, un compte administrateur compromis pourrait le remplacer par un serveur pirate et récolter le mot de passe du compte de service et ceux des salariés.
  - Réglages non sensibles dans `Setting` (interface *Paramétrage > Annuaire AD/LDAP*, réservée à `informatique`) : activation, attribut de correspondance (`mail`, `userPrincipalName` ou `sAMAccountName`), groupe AD autorisé (facultatif). L'interface affiche la connexion en lecture seule, sans le secret.
  - **Rôle unique** : une connexion LDAP ne donne que le rôle `demandeur`. Aucun groupe AD ne donne `informatique`, `rh` ou `lecture` : ces rôles passent par le SSO (qui peut exiger la MFA) ou par un compte local. Sinon l'annuaire offrirait un accès administrateur par simple mot de passe. Évolution possible, non prévue en v0.9 : faire correspondre plusieurs groupes AD à des droits différents dans Kikan, si le besoin se confirme.
  - Secret du compte de bind **uniquement en variable d'environnement** (`KIKAN_LDAP_BIND_PASSWORD`), jamais en base ni dans les journaux.
- **Sécurité LDAP** :
  - Échappement strict RFC 4515 de toute saisie utilisateur avant construction du filtre LDAP (protection contre l'injection LDAP).
  - Rejet systématique des mots de passe vides (évite les binds anonymes acceptés par certains annuaires).
  - Flux en deux temps : bind avec le compte de service lecture seule -> recherche du DN exact de l'utilisateur -> bind avec le DN trouvé et le mot de passe saisi -> lecture des groupes -> fermeture immédiate de la connexion.
  - Temporisation et limitation de tentatives (rate-limit identique au login local), réponse uniforme **401** en cas d'échec.
  - **Verrouillage AD** : chaque essai transmis à l'annuaire compte dans sa politique de verrouillage. Le plafond de Kikan (5 échecs par compte et par adresse IP) doit rester inférieur au seuil de l'AD ; à documenter dans `docs/AD-LDAP.md`.
  - Bind simple sur TLS uniquement (pas de NTLM) ; l'hôte passe par `netguard.py` comme les autres serveurs sortants.
- **Liaison salarié** : à la première connexion, recherche du `User` actif par l'attribut de correspondance (refus si plusieurs fiches correspondent), puis création de `Account` (`role = demandeur`, `source_auth = ldap`, `user_id = user.id`, `external_uid = objectGUID`). Aux connexions suivantes, seul `external_uid` fait foi.
- **Dépendance Python retenue** : `ldap3` (pur Python, sans compilation C ni `libldap` système, sans contrainte avec l'image Docker en lecture seule), auditée par `pip-audit`. Constat de la contre-analyse du 2026-11-24 (PyPI et GitHub) : maintenance très sporadique, dernière version stable `2.9.1` ancienne, pré-versions `2.10` en cours avec un correctif sur `objectGUID`. À revérifier au lancement de G5, avec sa dépendance `pyasn1` ; c'est une raison de plus de garder G5 en dernier.

### 3.4 Règles de combinaison des trois modes
- **Un seul compte par salarié** (`accounts.user_id` unique), donc une seule source d'authentification à la fois. Changer de source (local vers SSO, par exemple) convertit le compte existant, sans en créer un second ; ses tickets restent attachés à la fiche salarié, pas au compte.
- **Aiguillage de `/auth/login`** (identifiant + mot de passe) : si un compte existe, sa `source_auth` décide (local : bcrypt ; `ldap` : annuaire ; `sso` : refus, connexion Microsoft). Si aucun compte n'existe et que LDAP est actif, l'annuaire est interrogé ; un compte `demandeur` local désactivé, ou dont le salarié n'est plus actif, et un compte `demandeur` lié à Microsoft 365 seul comptent alors comme absents. Un mot de passe n'est jamais envoyé à l'annuaire pour un compte local, ni l'inverse. Durée de réponse et message identiques dans tous les cas d'échec.
- **SSO actif et comptes locaux** : le réglage existant `sso_mode_local = secours` bloque tout compte local qui n'est pas de secours, ce qui bloquerait les demandeurs locaux. Règle retenue : quand le SSO est actif en mode `secours`, les comptes `demandeur` locaux ne peuvent pas être créés (les salariés passent par Microsoft) ; en mode `autorise`, ils coexistent.
- Les comptes de secours restent réservés au rôle `informatique` (règle existante inchangée) : si le SSO est indisponible, les administrateurs gardent leur accès local pour diagnostiquer et dépanner.
- **Conséquence assumée** : en mode `secours`, une panne du SSO prive les salariés du portail tant qu'elle dure. Pendant ce temps, l'informatique saisit les tickets pour eux (canal `it`), ou ils passent par le canal e-mail s'il est branché (§8bis).

### Processus 1 - Connexion et provisionnement d'un salarié

> Version BPMN 2.0 éditable dans draw.io : [`processus/tickets-01-connexion-provisionnement.drawio`](processus/tickets-01-connexion-provisionnement.drawio). Le bloc Mermaid ci-dessous en est l'aperçu lisible sur GitHub.

```mermaid
flowchart TD
    A["Salarie accede a Kikan"] --> B{"Mode d'authentification"}
    B -->|"SSO Entra ID"| C["OIDC + PKCE vers Entra ID"]
    B -->|"Active Directory local"| D["Saisie identifiant / mot de passe"]
    B -->|"Compte local"| E["Verification bcrypt + rate-limit"]

    C --> F["Verification jeton et role / groupe"]
    D --> G["Bind service LDAPS -> recherche DN -> Bind utilisateur"]
    G -->|"Echec ou MDP vide"| X1["Refus uniforme 401 + audit sans PII"]
    F -->|"Hors groupe autorise"| X1
    E -->|"Echec"| X1

    F -->|"Valide"| H["1re connexion : recherche fiche User active, premiere connexion permise (ensuite identifiant stable)"]
    G -->|"Valide"| H
    H -->|"User trouve et actif"| I["Creation ou synchro Account (role demandeur, lien user_id)"]
    H -->|"Aucun User actif, plusieurs fiches ou 1re connexion a valider"| X2["Refus uniforme, comme un inconnu"]

    E -->|"Valide (compte actif)"| J["Verification changement MDP impose"]
    I --> K["Emission cookie HttpOnly SameSite=Strict"]
    J --> K
    K --> L["Redirection portail : Mes tickets & Mon materiel"]
```

---

## 4. Modèle de données détaillé

Toutes les clés étrangères sont indexées (cohérence avec la migration `0024_index_cles_etrangeres.py`).

- **Dates** : comme tout le modèle existant, les horodatages sont stockés en **UTC sans fuseau** (`NaiveDatetime`, `utcnow()`), notés `TIMESTAMP` ci-dessous ; la conversion vers `KIKAN_TIMEZONE` se fait à l'affichage.
- **Rôle** : `accounts.role` est un type énuméré PostgreSQL natif. L'ajout de `demandeur` demande une migration `ALTER TYPE role ADD VALUE`, exécutée hors transaction et avant toute migration qui utilise la nouvelle valeur.

### 4.1 Évolutions des tables existantes
- **`accounts`** :
  - `user_id` : `INTEGER NULL UNIQUE FK -> users.id ON DELETE SET NULL` (obligatoire pour `role = demandeur`, nullable pour les autres rôles). Un compte `demandeur` dont `user_id` est devenu nul n'a plus aucun accès.
  - `portee_globale` : forcé à `false` pour `role = demandeur` (règle 5 du §2).
  - **Acteur du journal d'audit** : pour un `demandeur`, le journal n'enregistre jamais `username` (souvent l'adresse e-mail) mais un libellé pseudonyme `dem-<id du compte>`. Une fois le compte supprimé par la purge, plus rien ne relie ce libellé à une personne. Mise en oeuvre, à cause de deux usages différents du jeton :
    - le claim `sub` du jeton reste le `username` (`get_current_account` s'en sert pour retrouver le compte) ; un **claim dédié `act`** porte le libellé d'audit, et `actor_from_request` (utilisé par le middleware, sans accès à la base) lit `act` en priorité ;
    - un helper unique `audit_actor(account)` renvoie ce libellé, et **tous** les appels applicatifs `audit(...)` passent par lui au lieu de `account.username`. Un test parcourt le journal après un scénario complet et échoue s'il y trouve l'identifiant ou l'adresse d'un salarié.
  - `source_auth` : valeurs étendues `local`, `sso`, `ldap`.
  - `external_uid` : `VARCHAR(255) NULL` (identifiant technique stable côté AD, ex. `objectGUID` en hexadécimal, pour résister aux renommages de compte).
- **`purge_documents`** :
  - Extension pour suivre également la quarantaine (`A_PURGER/`) et la suppression définitive des pièces jointes issues des tickets purgés (`type_doc`: `pdf_scelle` | `piece_jointe`). La **restauration** depuis la quarantaine reste réservée aux PDF scellés : une pièce jointe purgée n'a plus de ligne `attachments` ni de ticket lisible, la remettre en place créerait un fichier orphelin.

### 4.2 `ticket_natures` (catalogue configurable)
| Champ | Type | Contraintes / Notes |
|---|---|---|
| `id` | PK | |
| `code` | `VARCHAR(40)` | unique, snake_case (`panne_materiel`, `perte_vol_materiel`, `incident_logiciel`, `reseau`, `acces_compte`, `message_suspect`, `demande_service`, `autre`). Aucune nature « sécurité » : la sécurité est portée par `tickets.niveau_securite` (§6) |
| `libelle` | `VARCHAR(100)` | affiché dans l'UI |
| `signale_securite` | `BOOLEAN` | défaut `false` ; `true` pour `perte_vol_materiel` et `message_suspect` : choisir cette nature coche d'office le signalement de sécurité |
| `actif` | `BOOLEAN` | défaut `true` |
| `ordre` | `INTEGER` | ordre d'affichage |

### 4.3 `tickets`
| Champ | Type | Contraintes / Notes |
|---|---|---|
| `id` | PK | |
| `reference` | `VARCHAR(20)` | unique, format `TKT-AAAA-NNNN`. Le numéro vient d'un compteur annuel dédié (table `ticket_compteurs`, verrou de ligne), jamais du plus grand numéro existant : un numéro n'est ainsi jamais réattribué. **Remplacée par `ANON-<id>` à l'anonymisation**, car la référence d'origine figure dans les e-mails déjà reçus par le salarié |
| `entite_id` | `INTEGER NULL` | FK `entites.id`, indexé. Déduit du salarié, sinon du matériel, **figé à la création** ; nul si ni l'un ni l'autre n'a d'entité (ticket interne IT). Sert au filtre par entité des statistiques et à la portée des jetons d'intégration : un ticket sans entité n'est visible que d'un jeton à portée globale |
| `user_id` | `INTEGER NULL` | FK `users.id ON DELETE SET NULL`, indexé (null après anonymisation RGPD ou ticket purement interne IT) |
| `cree_par_account_id` | `INTEGER NULL` | FK `accounts.id ON DELETE SET NULL` ; **mis à `NULL` à l'anonymisation** (c'est le compte du salarié quand il ouvre lui-même le ticket) |
| `assigne_a_account_id` | `INTEGER NULL` | FK `accounts.id ON DELETE SET NULL`, indexé (compte `informatique`) ; **mis à `NULL` à l'anonymisation** (aucun KPI n'en a besoin) |
| `asset_id` | `INTEGER NULL` | FK `assets.id ON DELETE SET NULL`, indexé ; **mis à `NULL` à l'anonymisation** (l'historique des affectations permettrait de retrouver le salarié) |
| `assignment_id` | `INTEGER NULL` | FK `assignments.id ON DELETE SET NULL` (lien optionnel vers échange/remise) ; **mis à `NULL` à l'anonymisation** (une remise désigne directement un salarié) |
| `materiel_type` | `VARCHAR(100) NULL` | copie du type de l'actif, renseignée quand `asset_id` est posé ou modifié ; conservée après anonymisation pour le KPI de fiabilité |
| `materiel_marque` | `VARCHAR(100) NULL` | idem (marque) |
| `materiel_modele` | `VARCHAR(100) NULL` | idem (modèle) ; aucun numéro de série ni identifiant interne n'est copié |
| `nature_code` | `VARCHAR(40) NOT NULL` | FK `ticket_natures.code`, indexé |
| `criticite_demandeur` | `VARCHAR(16) NOT NULL` | `faible`, `moyenne`, `haute`, `critique` |
| `criticite` | `VARCHAR(16) NOT NULL` | `faible`, `moyenne`, `haute`, `critique` (qualifiée par l'IT, initialisée à `criticite_demandeur`) |
| `statut` | `VARCHAR(20) NOT NULL` | `nouveau`, `en_cours`, `en_attente`, `resolu`, `ferme`, `annule` (indexé) |
| `titre` | `VARCHAR(200) NULL` | texte brut ; mis à `NULL` lors de la purge RGPD |
| `description` | `VARCHAR(5000) NULL` | texte brut ; mis à `NULL` lors de la purge RGPD |
| `canal` | `VARCHAR(16) NOT NULL` | origine du ticket : `portail` (salarié connecté), `it` (saisi par l'informatique), `api` (outil externe), `email` (outil externe relayant un e-mail) ; indexé, conservé après anonymisation (statistique par canal) |
| `demandeur_verifie` | `BOOLEAN NOT NULL` | `true` si le salarié s'est authentifié (portail), a été choisi par l'informatique, ou a été désigné par un outil externe de confiance (canal `api`) ; `false` pour le canal `email`, où l'adresse de l'expéditeur peut être falsifiée. Un ticket non vérifié porte un bandeau « expéditeur non vérifié » côté IT, que l'informatique lève en confirmant le demandeur |
| `niveau_securite` | `VARCHAR(16) NOT NULL` | `aucun` (défaut), `signale`, `incident`, `sans_suite` ; indexé. **Seule source de vérité** de l'état de sécurité du ticket (transitions au §6) |
| `suspicion_securite` | `VARCHAR(16) NOT NULL` | `aucune` (défaut), `phishing`, `vol`, et `ecartee` (posée seulement par l'effacement de l'informatique : ne compte pas, n'est jamais remplacée par un mail regroupé) ; **indicateur distinct de `niveau_securite`** (migration `0042`, index partiel sur les valeurs autres que `aucune`). Posé à la création par l'analyse d'un mail (canal `email`, jeton outil), jamais effacé par un jeton outil ; compte dans « Sécurité à qualifier » tant que `niveau_securite = aucun` et que l'informatique ne l'a ni effacé ni qualifié ; **ne déclenche ni alerte, ni masquage, ni dossier de sécurité**. Remplacé par `aucune` à la première qualification, au passage en `signale` par une modification du ticket (une nature de sécurité choisie par l'informatique, `PUT /tickets/{id}` ou `PUT /v1/tickets/{id_externe}` : la présomption automatique cède à la décision humaine, l'ancienne valeur reste dans l'audit `ticket_suspicion_effacee`, détail `suspicion=phishing->aucune`, comme à la qualification ; à la création d'un ticket déjà qualifié par `PUT /v1/tickets/{id_externe}`, la suspicion annoncée par le mail n'est pas stockée mais l'entrée `ticket_creation` la note (`suspicion_annoncee=phishing` ou `vol`, jamais `suspicion=`) ; la migration `0044` a rattrapé les tickets déjà qualifiés et suspects, acteur `systeme`) et à l'anonymisation ; passe à `ecartee` à l'effacement par l'informatique (aucune migration : la colonne n'a pas de contrainte, la valeur n'est pas dans la liste d'entrée de `/v1`). Jamais exposé au salarié ni aux jetons de lecture. **Filtre de la liste** (informatique, `GET /tickets` et `POST /tickets/recherche`) : liste fermée `active` (`phishing` ou `vol`, valeur de filtre jamais stockée), `phishing`, `vol`, `ecartee` ; toute autre valeur (dont `aucune`) = `422` sans reprendre la valeur ; le salarié (`demandeur`) voit le paramètre ignoré, sans validation ni `422` (réponse identique à celle sans paramètre). L'index partiel sert `IN ('phishing', 'vol')` (vérifié par `EXPLAIN`). |
| `cree_le` | `TIMESTAMP NOT NULL` | indexé ; **ramené au premier jour du mois à l'anonymisation**, comme tous les horodatages du ticket |
| `premiere_reponse_le` | `TIMESTAMP NULL` | 1re prise en charge ou 1er commentaire public IT (calcul MTTA) |
| `en_attente_depuis` | `TIMESTAMP NULL` | début de la pause courante |
| `duree_attente_sec` | `INTEGER NOT NULL` | défaut `0` (temps cumulé en `en_attente`, déduit du MTTR) |
| `resolu_le` | `TIMESTAMP NULL` | dernière résolution (calcul MTTR) |
| `ferme_le` | `TIMESTAMP NULL` | clôture définitive **ou annulation** (point de départ de la durée de conservation des tickets clos) |
| `nb_reouvertures` | `INTEGER NOT NULL` | défaut `0` |
| `mtta_sec` | `INTEGER NULL` | délai de première réponse en secondes, **figé à l'anonymisation** (les horodatages exacts disparaissent, la durée reste) |
| `mttr_sec` | `INTEGER NULL` | délai de résolution net (attente déduite) en secondes, figé à l'anonymisation |
| `anonymise_le` | `TIMESTAMP NULL` | renseigné lors de la purge RGPD ; la ligne anonymisée ne sert plus qu'aux KPI et est **supprimée définitivement** à l'échéance de conservation des statistiques (§12) |
| `maj_le` | `TIMESTAMP NOT NULL` | toute modification, notes internes comprises ; **jamais renvoyé au `demandeur`** (il révélerait l'activité interne) |
| `maj_publique_le` | `TIMESTAMP NOT NULL` | dernier changement visible du salarié (statut, commentaire public, pièce jointe) ; c'est la date affichée dans le portail |
| `empreinte_campagne` | `VARCHAR(64) NULL` | HMAC-SHA-256 hexadécimal (clé dérivée de `KIKAN_SECRET_KEY`) de l'entité, du domaine de l'expéditeur et de l'objet normalisé, posé à la création d'un ticket de canal `email` quand le regroupement est actif (`campagnes.py`) ; index partiel (valeurs non nulles). Jamais renvoyé par une API ni écrit dans un journal ; **mis à `NULL` à la résolution, à la clôture, à l'annulation et à l'anonymisation** |
| `nb_mails` | `INTEGER NOT NULL` | défaut `1` : mails portés par ce ticket, le premier compris ; les mails suivants d'une campagne l'incrémentent sans créer de ticket. Conservé après anonymisation (compteur sans donnée personnelle) ; renvoyé à l'informatique et aux jetons `tickets_lecture`, jamais au demandeur |

### 4.3 bis `ticket_mails_regroupes` (mails d'une campagne, sans ticket propre)
| Champ | Type | Contraintes / Notes |
|---|---|---|
| `id` | PK | |
| `ticket_id` | `INTEGER NOT NULL` | FK `tickets.id ON DELETE CASCADE`, indexé : le ticket parent |
| `systeme` | `VARCHAR(100) NOT NULL` | système du jeton qui a écrit le mail |
| `externe_id` | `VARCHAR(100) NOT NULL` | `id_externe` du mail (le haché du `Message-ID` côté flux n8n) ; unique avec `systeme` : rejouer le mail ne le compte pas deux fois |
| `recu_le` | `TIMESTAMP NOT NULL` | date de réception |

> Ni expéditeur, ni objet, ni texte. Les lignes sont **supprimées à l'anonymisation** du parent (et en cascade avec lui). Règles de regroupement : [TICKETS-EMAIL.md](TICKETS-EMAIL.md), section « Campagne de mails identiques ». Réglages : `tickets_campagne_fenetre_h` (0 désactivé, 24 à 72 h ; **48 par défaut** quand la ligne n'existe pas) et `tickets_campagne_seuil` (1 à 50 ; **5 par défaut**). Aucune migration de données : le défaut vit dans le code, pas dans une ligne de `settings`.

### 4.4 `ticket_comments`
| Champ | Type | Contraintes / Notes |
|---|---|---|
| `id` | PK | |
| `ticket_id` | `INTEGER NOT NULL` | FK `tickets.id ON DELETE CASCADE`, indexé |
| `auteur_account_id` | `INTEGER NULL` | FK `accounts.id ON DELETE SET NULL` |
| `interne` | `BOOLEAN NOT NULL` | défaut `false` (`true` = note interne IT, lisible de `informatique` et des jetons d'intégration dotés du droit `tickets_interne`, jamais du `demandeur`) |
| `contenu` | `VARCHAR(4000) NOT NULL` | texte brut, nettoyé des caractères de contrôle |
| `cree_le` | `TIMESTAMP NOT NULL` | |

> Lors de la purge RGPD d'un ticket, toutes les lignes de `ticket_comments` associées sont **supprimées définitivement**.

### 4.5 `ticket_security_details` (dossier d'investigation sécurité, 1-1 avec `tickets`)
Table dédiée afin de garantir une isolation nette en base et en sérialisation API (jamais chargée ni renvoyée aux rôles `demandeur`, `rh`, `lecture`). La ligne est créée **dès le signalement** (passage à `signale`), pas seulement à l'escalade, et conservée si le signalement est classé `sans_suite`.

| Champ | Type | Contraintes / Notes |
|---|---|---|
| `ticket_id` | PK / FK | `tickets.id ON DELETE CASCADE` |
| `signale_le` | `TIMESTAMP NOT NULL` | date du signalement (point de départ du délai de qualification) |
| `signale_par` | `VARCHAR(16) NOT NULL` | `demandeur` ou `informatique` (origine du signalement, sans identité) |
| `qualifie_le` | `TIMESTAMP NULL` | dernière qualification (`incident` ou `sans_suite`) |
| `qualification_sec` | `INTEGER NULL` | délai de qualification en secondes, figé à l'anonymisation ; les dates du dossier sont alors ramenées au mois, sauf dossier de violation de données (dates exactes nécessaires au registre) |
| `qualifie_par_account_id` | `INTEGER NULL` | FK `accounts.id ON DELETE SET NULL` ; mis à `NULL` à l'anonymisation |
| `sous_categorie` | `VARCHAR(40) NULL` | `phishing`, `perte_vol_materiel`, `malware`, `acces_non_autorise`, `fuite_donnees`, `autre` |
| `escalade_le` | `TIMESTAMP NULL` | horodatage de la dernière escalade en `incident` |
| `escalade_par_account_id` | `INTEGER NULL` | FK `accounts.id ON DELETE SET NULL` |
| `violation_donnees_potentielle` | `BOOLEAN NOT NULL` | défaut `false` |
| `date_decouverte_violation` | `TIMESTAMP NULL` | point de départ du délai réglementaire de 72h (RGPD art. 33) |
| `notification_dpo_le` | `TIMESTAMP NULL` | traçabilité d'alerte interne DPO |
| `notification_cnil_requise` | `VARCHAR(16) NULL` | `a_evaluer`, `oui`, `non` |
| `confine_le` | `TIMESTAMP NULL` | fin de la phase de confinement |
| `cause_racine` | `VARCHAR(3000) NULL` | texte brut ; **effacé à l'anonymisation** (un texte libre ne peut pas être anonymisé automatiquement), sauf incident avec violation de données, conservé pour la durée dédiée du §12 |
| `actions_correctives` | `VARCHAR(3000) NULL` | texte brut ; même règle que `cause_racine` |

### 4.6 `attachments` (table transversale réutilisable pour `C5`)
| Champ | Type | Contraintes / Notes |
|---|---|---|
| `id` | PK | |
| `entity_type` | `VARCHAR(24) NOT NULL` | `ticket` (et `asset` dans le futur chantier `C5`) |
| `entity_id` | `INTEGER NOT NULL` | index composite `(entity_type, entity_id)` |
| `storage_ref` | `VARCHAR(255) NOT NULL` | ex. `local:pieces-jointes/2026/<uuid>.png` ou `smb:...` |
| `sha256` | `CHAR(64) NOT NULL` | empreinte vérifiée à l'écriture et à la purge |
| `mime_type` | `VARCHAR(80) NOT NULL` | type MIME détecté par octets magiques |
| `size_bytes` | `INTEGER NOT NULL` | |
| `display_name` | `VARCHAR(180) NOT NULL` | nom nettoyé pour l'affichage (jamais utilisé comme chemin disque) |
| `uploaded_by_account_id` | `INTEGER NULL` | FK `accounts.id ON DELETE SET NULL` |
| `cree_le` | `TIMESTAMP NOT NULL` | |

---

## 5. Catégorisation, workflow et règles métier

### 5.1 Transitions d'état autorisées
- **`nouveau` -> `en_cours`** : prise en charge par `informatique` (renseigne `premiere_reponse_le` si nul, assigne automatiquement le compte courant si non assigné).
- **`nouveau` -> `annule`** : par `informatique` ou par le `demandeur` tant que le ticket n'est pas encore pris en charge.
- **`en_cours` -> `en_attente`** : par `informatique` (démarre `en_attente_depuis`, met en pause le décompte MTTR).
- **`en_attente` -> `en_cours`** : par `informatique` ou automatiquement lorsqu'un `demandeur` publie un nouveau commentaire public (ajoute le delta à `duree_attente_sec`, remet `en_attente_depuis = NULL`).
- **`en_cours` -> `resolu`** : par `informatique` (renseigne `resolu_le`).
- **`resolu` -> `en_cours`** : réouverture par le `demandeur` ou `informatique` (incrémente `nb_reouvertures`, efface `resolu_le`).
- **`resolu` -> `ferme`** : confirmation par le `demandeur`, clôture manuelle par `informatique`, ou **clôture automatique** après un délai sans réponse (7 jours par défaut, réglable, 0 = désactivé), exécutée par le planificateur existant. L'e-mail envoyé au passage en `resolu` annonce ce délai. **Exception sécurité** : aucun ticket dont le niveau est `signale` ou `incident` n'est clos automatiquement. La clôture manuelle est elle aussi refusée tant que le signalement n'est pas qualifié (`signale`), et, pour un incident avec violation de données, tant que `notification_cnil_requise` vaut `a_evaluer`.
- **`ferme` / `annule`** : états finaux (aucune modification ni ajout de pièce jointe).
- **Purge RGPD** : un ticket encore ouvert d'un salarié purgé est fermé d'office, puis anonymisé ; la ligne anonymisée est elle-même supprimée à l'échéance de conservation des statistiques (§12).

Toute transition utilise un verrou de ligne PostgreSQL (`SELECT ... FOR UPDATE`) pour éviter les courses concurrentes (cohérent avec `tests/verrous_check.py`).

### Processus 2 - Cycle de vie d'un ticket standard

> Version BPMN 2.0 éditable dans draw.io : [`processus/tickets-02-cycle-de-vie.drawio`](processus/tickets-02-cycle-de-vie.drawio) (les états y apparaissent comme le résultat des activités). Le bloc Mermaid ci-dessous en est l'aperçu lisible sur GitHub.

```mermaid
stateDiagram-v2
    [*] --> nouveau : Creation (salarie ou IT)
    nouveau --> en_cours : Prise en charge IT (horodatage 1ere reponse)
    nouveau --> annule : Annulation (doublon / erreur)

    en_cours --> en_attente : Attente retour salarie ou tiers (pause MTTR)
    en_attente --> en_cours : Reponse salarie ou reprise IT

    en_cours --> resolu : Solution apportee par l'IT
    resolu --> en_cours : Reouverture par le salarie ou l'IT
    resolu --> ferme : Confirmation salarie, cloture IT ou cloture automatique

    ferme --> [*]
    annule --> [*]
```

---

## 6. Événements de sécurité et escalade en incident de sécurité

**Un seul champ porte l'état de sécurité d'un ticket : `tickets.niveau_securite`.** La sécurité est un axe séparé de la nature : un portable volé reste de nature « perte ou vol de matériel », et porte en plus un niveau de sécurité.

| Niveau | Sens |
|---|---|
| `aucun` | Ticket ordinaire |
| `signale` | Événement de sécurité signalé, à qualifier par l'informatique |
| `incident` | Incident de sécurité confirmé (escalade) |
| `sans_suite` | Signalement écarté : fausse alerte, ou événement réel qui ne constitue pas un incident |

1. **Signalement (`aucun` -> `signale`)** :
   - Le salarié coche *"Cela concerne un événement de sécurité (phishing, perte/vol, accès suspect...)"* à l'ouverture. La case est cochée d'office pour les natures marquées `signale_securite` dans le catalogue (perte ou vol de matériel, message suspect). Un bandeau sobre rappelle de ne pas coller de mot de passe et d'appeler l'astreinte en cas d'urgence critique.
   - Ou un administrateur `informatique` signale un ticket existant, à tout moment.
   - Le dossier `ticket_security_details` est créé à ce moment (date et origine du signalement).
2. **Alerte immédiate** : le passage à `signale` envoie un e-mail d'alerte (hors regroupement quotidien) à la liste sécurité/IT configurée, avec uniquement la référence, la criticité et le lien vers Kikan (aucun texte libre). C'est le seul déclencheur de cette alerte ; l'escalade en `incident` en envoie une seconde.
3. **Qualification par `informatique`** (date et auteur enregistrés dans le dossier) :
   - `signale` -> `sans_suite` : le ticket poursuit un cycle ordinaire.
   - `signale` -> `incident` : escalade. Le dossier reçoit la sous-catégorie, le suivi du confinement, la cause racine et les actions correctives.
   - Si l'indicateur **Violation potentielle de données personnelles** est coché, `date_decouverte_violation` est exigée et l'interface affiche le compte à rebours indicatif de **72 heures** (RGPD art. 33) avec un rappel e-mail dédié si `notification_dpo_le` n'est pas renseigné.
   - Les liens vers le parc permettent d'enchaîner directement avec un constat de matériel `non_restitue` (perte/vol) ou la revue des accès applicatifs du salarié.
4. **Rétrogradation et reprise** : une qualification peut être corrigée par `informatique`, avec trace dans le journal d'audit.
   - `incident` -> `sans_suite` ou `signale` : un incident déclaré à tort peut être rétrogradé. Refusé tant que la violation de données est cochée : il faut d'abord la décocher, ce qui est tracé. Le dossier est conservé.
   - `sans_suite` -> `signale` ou `incident` : un signalement écarté peut être repris.
   - Aucun retour à `aucun` : un signalement n'est jamais effacé, il est classé `sans_suite`.
5. **Ce que voit le salarié** : un seul badge, « Signalement de sécurité pris en compte », dès que le niveau n'est plus `aucun`. Le portail ne reçoit qu'un booléen `signalement_securite` : ni le niveau exact (`incident`, `sans_suite`), ni le dossier. Le salarié ne peut pas retirer un signalement.

### Processus 3 - Signalement, qualification et escalade

> Version BPMN 2.0 éditable dans draw.io : [`processus/tickets-03-signalement-incident-securite.drawio`](processus/tickets-03-signalement-incident-securite.drawio) pour le processus, et [`processus/tickets-05-niveaux-securite.drawio`](processus/tickets-05-niveaux-securite.drawio) pour les niveaux de sécurité. Le bloc Mermaid ci-dessous en est l'aperçu lisible sur GitHub.

```mermaid
stateDiagram-v2
    [*] --> aucun : Ticket ordinaire
    aucun --> signale : Case cochee par le salarie OU signalement par l'IT (alerte e-mail ; la suspicion automatique est remplacee par aucune)
    signale --> incident : Escalade par l'IT (dossier d'investigation)
    signale --> sans_suite : Ecarte par l'IT
    incident --> sans_suite : Retrogradation (trace d'audit, violation decochee)
    incident --> signale : Retrogradation (a requalifier)
    sans_suite --> signale : Reprise par l'IT
    sans_suite --> incident : Reprise et escalade
```

**Suspicion de sécurité (`tickets.suspicion_securite`)** : axe distinct du niveau, posé par l'analyse d'un mail (canal `email`) et sans effet sur le niveau tant que l'informatique n'a pas qualifié. Version BPMN 2.0 éditable dans draw.io : [`processus/tickets-07-suspicion-securite.drawio`](processus/tickets-07-suspicion-securite.drawio). Sources : `backend/app/tickets.py` (`SUSPICIONS_SECURITE` l. 54, création l. 447, qualification l. 742, effacement l. 759, anonymisation l. 1065), `backend/app/campagnes.py` (`regrouper`, l. 154-165).

```mermaid
stateDiagram-v2
    [*] --> aucune : Creation sans suspicion, ou ticket deja qualifie
    [*] --> phishing : Creation par mail, suspicion annoncee par l'analyse
    [*] --> vol : Creation par mail, suspicion annoncee par l'analyse
    aucune --> phishing : Mail de campagne suspect (parent sans suspicion ni qualification)
    aucune --> vol : Mail de campagne suspect (parent sans suspicion ni qualification)
    phishing --> ecartee : Ecartement par l'IT (audit, niveau inchange)
    vol --> ecartee : Ecartement par l'IT (audit, niveau inchange)
    phishing --> aucune : Qualification IT ou passage en signale par une modification (ancienne valeur dans l'audit), rattrapage de la migration 0044, ou anonymisation du ticket
    vol --> aucune : Qualification IT ou passage en signale par une modification (ancienne valeur dans l'audit), rattrapage de la migration 0044, ou anonymisation du ticket
    ecartee --> aucune : Qualification IT ou passage en signale par une modification (ancienne valeur dans l'audit), rattrapage de la migration 0044, ou anonymisation du ticket
    phishing --> phishing : Mails suivants de la campagne (inchangee)
    vol --> vol : Mails suivants de la campagne (inchangee)
    ecartee --> ecartee : Mails suivants de la campagne (decision tenue)
```

```mermaid
flowchart TD
    F["niveau_securite = incident"] --> H{"Violation potentielle de donnees personnelles ?"}
    H -->|"Oui"| I["Horodatage decouverte + suivi delai 72h (DPO / CNIL)"]
    H -->|"Non"| J["Confinement et remediation (revocation acces, perte/vol materiel)"]
    I --> J
    J --> K["Cloture incident : cause racine + actions correctives (interne)"]
    K --> L["Reponse sobre au demandeur + cloture du ticket"]
    L --> M["Alimentation KPI securite + trace AuditLog"]
```

---

## 7. Gestion transversale des pièces jointes

Conçue dès le départ pour les tickets (`entity_type = "ticket"`) et prête à être réutilisée pour `C5` (`entity_type = "asset"` : factures, garanties).

### Règles techniques et de sécurité
- **Moteur de stockage (Option 1 - profil indépendant)** : `backend/app/filestore.py` gère un profil dédié aux pièces jointes (`KIKAN_ATTACHMENTS_BACKEND`, `inherit` par défaut, ou `local`, `smb`, `webdav`, `sharepoint`, `docuware`) et des variables d'environnement indépendantes `KIKAN_ATTACHMENTS_*` (sans interférer avec le stockage des PDF scellés `KIKAN_STORAGE_BACKEND`), avec préfixe `pieces-jointes/AAAA/<uuid>.<ext>`.
  - En mode `inherit`, si `KIKAN_STORAGE_BACKEND` vaut `sharepoint` ou `docuware`, les pièces jointes basculent automatiquement en `local` ; un backend dédié `sharepoint` ou `docuware` reste possible lorsqu'il est explicitement configuré via `KIKAN_ATTACHMENTS_BACKEND`.
  - **Reprise après panne du partage** : `sync_pending` (*Reprendre les dépôts en attente*) redépose les PDF scellés (signatures et rapports de revue d'accès) **et** les pièces jointes ; `sync_pending_attachments` ne reprend que les pièces jointes. Même protection pour tous : copie relue (SHA-256), référence changée en base seulement si elle est restée la même pendant la copie, puis tampon vidé ; une pièce supprimée ou purgée pendant sa reprise ne reste pas sur le partage (copie retirée, ou suivie dans `purge_documents`). `migrate_to_active` (*Copier vers le stockage actif*) ne copie que les PDF scellés : les pièces jointes déjà rangées sur un ancien partage y restent.
  - **Espace disque** : un plafond global des pièces jointes (réglable, 2 Gio par défaut) et un contrôle de l'espace libre avant écriture sur `/archive` refusent le dépôt (`507`) avant de saturer le volume ; l'état et le test de connexion du profil pièces jointes sont visibles dans la page *Stockage*.
- **Liste blanche stricte** (vérification des octets magiques côté serveur, jamais sur la seule extension ni sur le `Content-Type` HTTP) :
  - Images : `image/png`, `image/jpeg`, `image/webp`, **toujours ré-encodées** par Pillow avant stockage (**SVG interdit**). Le ré-encodage retire les métadonnées EXIF (position GPS et modèle du téléphone sur une photo d'écran) et neutralise les fichiers à double format. Dimensions plafonnées (25 mégapixels) contre les images piégées ; l'empreinte SHA-256 est celle du fichier ré-encodé.
  - Documents : `application/pdf` (en-tête `%PDF-` vérifié, jamais rendu ni ouvert côté serveur).
  - Journaux : `text/plain` (`.txt`, `.log`). Le texte n'a pas d'octets magiques : la règle est UTF-8 valide, aucun octet nul, aucun caractère de contrôle hors tabulation et saut de ligne.
  - Refus systématique des exécutables, scripts, HTML, SVG, macros Office, archives ZIP et **CSV** (un CSV ouvert dans un tableur par l'informatique peut exécuter des formules ; un extrait de journal se dépose en `.txt`).
  - Pas d'antivirus embarqué : limite documentée, les fichiers ne sont jamais exécutés ni interprétés par Kikan.
- **Quotas** : taille max par fichier **5 Mio** (configurable de 1 à 10 Mio : Nginx plafonne les requêtes à 12 Mo), **5 fichiers max par ticket par défaut** (configurable de 1 à 20 dans *Paramétrage > Support et conformité > Tickets*, clé `pj_max_par_ticket` ; baisser le réglage n'efface aucun fichier existant et ne refuse que les nouveaux ajouts), plafond global du volume (ci-dessus). Le quota par ticket est le même pour tous les chemins (portail demandeur, agent, `/v1`, e-mail entrant) ; deux ajouts simultanés sur le même ticket sont sérialisés par le verrou du ticket.
- **Service & CSP** :
  - Route authentifiée dédiée vérifiant les droits sur le ticket parent (404 sinon).
  - En-têtes obligatoires : `Content-Disposition: attachment; filename="..."`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`.
  - Dans le frontend, les vignettes/aperçus d'images passent par `fetchDataUrl` (déjà utilisé dans `frontend/src/api.js`), afin de préserver la CSP Nginx actuelle (`img-src 'self' data:; object-src 'none'`, sans `blob:`).

### Processus 4 - Cycle d'une pièce jointe (dépôt, consultation, purge)

> Version BPMN 2.0 éditable dans draw.io : [`processus/tickets-04-piece-jointe.drawio`](processus/tickets-04-piece-jointe.drawio) (dépôt et purge ; la consultation n'y figure pas). Le bloc Mermaid ci-dessous en est l'aperçu lisible sur GitHub.

```mermaid
sequenceDiagram
    participant U as Demandeur ou IT
    participant API as Kikan API
    participant FS as Filestore (local / SMB / WebDAV)
    participant DB as PostgreSQL

    U->>API: POST /tickets/{id}/pieces-jointes (multipart + X-Kikan-Request)
    API->>API: Controle droits sur le ticket (404 hors perimetre)
    API->>API: Controle taille, quota, magic bytes (PNG/JPEG/WEBP/PDF/TXT/LOG), re-encodage des images
    API->>FS: Ecriture pieces-jointes/AAAA/uuid.ext + SHA-256
    FS-->>API: Confirmation + empreinte verifiee
    API->>DB: Insert Attachment (entity_type=ticket, entity_id, storage_ref, sha256)
    API->>DB: AuditLog (action=pj_ajout, sans nom de fichier ni PII)
    API-->>U: 201 Created (metadonnees)

    Note over U,FS: Consultation / Telechargement
    U->>API: GET /tickets/{id}/pieces-jointes/{pj_id}
    API->>API: Controle droits (demandeur = son ticket uniquement)
    API->>FS: Lecture fichier
    API-->>U: Flux binaire (Content-Disposition: attachment, nosniff)

    Note over API,FS: Purge RGPD (bouton page RGPD)
    API->>DB: Suppression Attachment + suivi dans purge_documents
    API->>FS: Deplacement vers A_PURGER/ (delai de grace)
    API->>FS: A l'echeance : suppression definitive
    API->>DB: Empreinte SHA-256 conservee en AuditLog
```

---

## 8. Surface API pressentie

Toutes les routes exigent une session valide (`get_current_account`) et l'en-tête `X-Kikan-Request: 1` sur les méthodes mutantes. Pour un `demandeur`, ces routes (avec `/auth/me`, `/auth/change-password`, `/auth/logout`, `/apropos` et `/branding`) forment la **seule** surface accessible : tout le reste de l'API lui répond 404 (règle 4 du §2).

| Domaine | Route | Rôles autorisés | Règle d'isolation |
|---|---|---|---|
| Tickets | `GET /tickets` | `informatique`, `demandeur` | `demandeur` : filtre SQL `user_id = soi` via `demandeur_dep` (`user_id` non nul, salarié actif) ; `informatique` : global ; `rh` et `lecture` : 403. Filtres sans terme de recherche : `?q=` est refusé (`400`, message neutre), le terme ne passe jamais dans l'adresse. `suspicion_securite` (`active`, `phishing`, `vol`, `ecartee`) : toute autre valeur, ou un paramètre répété, est refusé (`422`) pour `informatique` ; pour `demandeur`, le paramètre est ignoré dans tous les cas (réponse identique à celle sans paramètre, sans `422`) |
| Tickets | `POST /tickets/recherche` | `informatique` | Même liste et mêmes filtres que `GET /tickets`, terme (référence, titre, nom ou prénom du salarié, marque, modèle ; 80 caractères au plus) et pagination dans le corps JSON, champ inconnu refusé (`422`). Une lecture : pas de ligne au journal d'audit. Hors de la liste blanche du `demandeur` (404), `rh` et `lecture` : 403 ; `suspicion_securite` : `active`, `phishing`, `vol` ou `ecartee`, sinon `422` |
| Tickets | `POST /tickets` | `informatique`, `demandeur` | `demandeur` : forcé sur `user_id = soi` et actif lui appartenant ; `informatique` : si salarié et matériel sont fournis et que le matériel est affecté à un autre salarié, refus `409` sauf `materiel_hors_affectation: true` (tracé en audit `ticket_materiel_hors_affectation`) |
| Tickets | `GET /tickets/materiel-salarie/{user_id}` | `informatique` | 403 pour `rh` et `lecture`, 404 pour `demandeur` (portail), 404 si salarié inexistant ; retourne uniquement les actifs actuellement affectés au salarié (identifiant interne, type, marque, modèle, numéro de série, sans donnée personnelle superflue) |
| Tickets | `GET /tickets/{id}` | `informatique`, `demandeur` | 404 hors droits ; le `demandeur` ne reçoit ni notes internes ni `ticket_security_details` (écartés dès la requête SQL), et du niveau de sécurité seulement le booléen `signalement_securite` |
| Tickets | `PUT /tickets/{id}` | `informatique` | Qualification (nature, criticité, assignation, actif, lien remise, confirmation du demandeur d'un ticket « non vérifié ») ; même contrôle de cohérence salarié/matériel (`409` sauf `materiel_hors_affectation: true`) sur le couple final |
| Tickets | `GET /tickets/natures` | `informatique`, `demandeur` | Catalogue des natures actives |
| Tickets | `POST /tickets/{id}/statut` | `informatique`, `demandeur` | Transitions filtrées par rôle (`demandeur` : annuler si `nouveau`, réouvrir ou fermer si `resolu`) |
| Commentaires | `POST /tickets/{id}/commentaires` | `informatique`, `demandeur` | `interne=true` refusé (403) pour `demandeur` ; 404 si ticket hors droits |
| Sécurité | `GET / PUT /tickets/{id}/securite` | `informatique` | 403 pour `rh` et `lecture`, 404 pour `demandeur` (portail, §2 règle 4) |
| Sécurité | `POST /tickets/{id}/securite/niveau` | `informatique` | Signaler, escalader en `incident`, classer `sans_suite`, rétrograder ou reprendre (transitions du §6) ; trace d'audit ; rétrogradation d'un incident refusée tant que la violation de données est cochée |
| Sécurité | `DELETE /tickets/{id}/securite/suspicion` | `informatique` | 403 pour `rh` et `lecture`, 404 pour `demandeur` (portail), 404 si le ticket n'existe pas ; écarte la suspicion de sécurité posée par l'analyse d'un mail : état `ecartee`, qui ne revient pas avec les mails suivants de la campagne (idempotent, tracé `ticket_suspicion_effacee`) ; ne change ni le niveau ni le statut. Équivalent `/v1` pour un assistant, sous carte de validation : `DELETE /v1/tickets/{reference}/securite/suspicion` (droit `tickets_securite_ecriture`) |
| Pièces jointes | `POST /tickets/{id}/pieces-jointes` | `informatique`, `demandeur` | 404 hors droits ; contrôle magic bytes + quotas |
| Pièces jointes | `GET /tickets/{id}/pieces-jointes/{pj_id}` | `informatique`, `demandeur` | 404 hors droits (`demandeur` : son ticket uniquement) |
| Pièces jointes | `DELETE /tickets/{id}/pieces-jointes/{pj_id}` | `informatique` | Suppression + trace audit (empreinte SHA-256) |
| Portail | `GET /mon-espace/materiel` | `demandeur` | Lecture seule des actifs affectés à `current_account.user_id` |
| Comptes locaux | `POST /users/{id}/compte-demandeur` et `POST /users/comptes-demandeurs-lot` | `informatique` | Provisionnement unitaire ou en lot des comptes locaux `demandeur` |
| AD / LDAP | `GET / PUT /admin/ldap`, `POST /admin/ldap/test` | `informatique` | Réglages non sensibles (activation, attribut de correspondance, groupe autorisé) + test de connexion ; hôte, Base DN et secret viennent de l'environnement et ne sont pas modifiables ici |
| Statistiques | `GET /stats/tickets` (+ `?format=csv\|xlsx`) | `informatique` | 403 pour `rh` et `lecture`, 404 pour `demandeur` (portail) ; aucune PII dans la réponse ni les exports |

---

## 8bis. Pilotage par API (API d'intégration `/v1`)

**Principe** : tout ce qu'une personne fait dans le module tickets doit pouvoir être fait par un autre outil de l'écosystème, par API et sans toucher au code de Kikan. Le module étend l'API par jetons existante (`/api/v1`, `docs/API.md`), il n'en crée pas une seconde.

### Règles de conception
- **Une seule logique métier** : validations, transitions, verrous, notifications et audit vivent dans un module de service (`backend/app/tickets.py`). Les routes de session (§8) et les routes `/v1` ne sont que deux couches fines au-dessus. Aucune règle métier dans un routeur : c'est ce qui garantit que l'API et l'interface font exactement la même chose.
- **Authentification** : jetons d'intégration existants (hachés, expirables, portée par entité, refus par défaut). Trois nouveaux droits :
  - `tickets_lecture` : tickets de la portée du jeton et leurs commentaires publics ;
  - `tickets_ecriture` : création, qualification, transitions, commentaires publics, pièces jointes ;
  - `tickets_interne` : lecture et ajout de notes internes.
- **Conventions reprises de `/v1`** : idempotence par `id_externe` (table `external_links`, `objet = ticket`), simulation `?dry_run=1`, lots de 100 au plus, pagination, aucune suppression, 404 hors portée.

### Routes prévues
| Route | Droit | Notes |
|---|---|---|
| `GET /v1/tickets` | `tickets_lecture` | Filtres : statut, nature, criticité, modifié depuis |
| `GET /v1/tickets/{reference}` | `tickets_lecture` | Notes internes seulement avec `tickets_interne` |
| `PUT /v1/tickets/{id_externe}` | `tickets_ecriture` | Création ou mise à jour idempotente ; salarié désigné par matricule, `id_externe` ou **adresse e-mail**, dans la portée du jeton. Par adresse : aucune fiche active ou plusieurs fiches -> refus (422), l'outil appelant décide quoi faire. Champ `canal` (`api` par défaut, ou `email`). Cohérence salarié/matériel appliquée à la création et à la mise à jour : refus `409` si le matériel est affecté à un autre salarié, sauf `materiel_hors_affectation: true` (tracé en audit) |
| `POST /v1/tickets/{reference}/statut` | `tickets_ecriture` | Mêmes transitions que l'interface |
| `POST /v1/tickets/{reference}/commentaires` | `tickets_ecriture` (`tickets_interne` si `interne = true`) | |
| `GET / POST /v1/tickets/{reference}/pieces-jointes` | `tickets_lecture` / `tickets_ecriture` | Mêmes contrôles que le §7 |
| `GET /v1/tickets/natures` | `tickets_lecture` | Catalogue |
| `GET /v1/referentiels/natures-ticket` | `referentiels_lecture` | Mêmes natures actives, au format commun des référentiels (code, libellé, alias), avec version, `ETag` et `304` (lot 0b-1, `docs/API.md`) |

### Sécurité
- Un jeton est une identité machine, sans salarié derrière : `tickets_lecture` donne accès aux textes libres de tous les tickets de sa portée. C'est un droit sensible, signalé comme tel à la création du jeton.
- Les tickets dont le niveau est `signale` ou `incident` ne sont renvoyés qu'avec leurs champs non textuels (un ticket `sans_suite` redevient un ticket ordinaire) ; `ticket_security_details` n'est **jamais** exposé par l'API.
- Limitation de débit par jeton ; audit sous `api:<nom du jeton>`, sans contenu.

### Volontairement hors API
Ces actions exigent une personne authentifiée dans l'interface : gestion des comptes et des jetons, réglages SSO / LDAP / SMTP, purge RGPD, dossier d'investigation sécurité, journal d'audit.

### Tickets par e-mail : une brique externe, pas une fonction de Kikan
Un salarié peut vouloir écrire à une adresse de support plutôt que d'ouvrir le portail. **Kikan n'embarque ni lecteur de boîte mail ni moteur d'IA** : ce besoin est couvert par un outil d'automatisation indépendant (n8n, par exemple) qui lit la boîte, puis crée le ticket par `PUT /v1/tickets/{id_externe}` avec `canal = email`. Le cœur de Kikan reste léger, et chaque structure branche (ou non) cette brique.

- **Ce que Kikan fournit (lot G7)** : la désignation du salarié par adresse e-mail, le champ `canal`, le marquage `demandeur_verifie = false`, et l'idempotence (l'identifiant du message sert d'`id_externe`, un e-mail relu deux fois ne crée qu'un ticket, **à condition que le déclencheur IMAP soit au format `resolved`** : voir [TICKETS-EMAIL.md](TICKETS-EMAIL.md)).
- **Ce que la brique externe prend en charge** : lecture de la boîte, filtrage (domaine interne uniquement, réponses automatiques, spam, boucles), réduction du HTML en texte brut, envoi des pièces jointes par la route du §7 (mêmes contrôles et même quota par ticket réglé).
- **L'adresse de l'expéditeur n'est pas une identité** : un ticket arrivé par e-mail n'ouvre aucun droit. Le salarié ne le retrouve dans son portail qu'après s'être authentifié normalement, et l'informatique voit le bandeau « expéditeur non vérifié ».
- **Analyse du mail, hors de Kikan** : le flux d'exemple lit le texte du mail avec des **règles** (mots-clés, sans IA, rien n'est envoyé à un service en ligne) pour proposer la nature, la criticité, le matériel et un titre nettoyé, et écrit ce qu'il a détecté dans une **note interne** du ticket (droit `tickets_interne` du jeton en plus de `tickets_ecriture`). **Une nature de sécurité n'est jamais appliquée par l'analyse** : elle est seulement proposée dans la note, l'informatique l'applique. Kikan revalide tout côté serveur. Une analyse par un modèle de langage **local** reste possible plus tard, avec les mêmes règles : sortie limitée aux listes fermées de Kikan, simple suggestion que l'informatique valide, jamais de contenu d'e-mail vers un service en ligne. Détail : [TICKETS-EMAIL.md](TICKETS-EMAIL.md).
- **Campagne de mails identiques** : un hameçonnage de masse ne doit pas créer des dizaines de tickets. Kikan regroupe côté serveur les mails de même objet et de même domaine d'expéditeur, dans une fenêtre réglable de 24 à 72 h (48 h par défaut) et seulement au-delà d'un seuil réglable (5 tickets identiques par défaut) : sous le seuil chaque mail garde son ticket ; ensuite les mails suivants rejoignent le premier ticket de la campagne sans en créer (`regroupe = true`, compteur `nb_mails`, note interne). L'écran montre un badge « N mails » dans la liste, un encadré « Campagne » dans la fiche et la précision « dont 1 campagne de N mails » sous « Sécurité à qualifier ». « Sécurité à qualifier » compte la campagne une seule fois. Détail et limites : [TICKETS-EMAIL.md](TICKETS-EMAIL.md).
- **Marqueur de suspicion dans l'interface (informatique seulement)** : `suspicion_securite` (`phishing`, `vol`, `ecartee`) se lit dans la liste (badge ambre à bordure en pointillé, « Suspicion : Hameçonnage » ou « Suspicion : Vol », posé à côté de « Signalé » sans le remplacer, y compris sur le parent d'une campagne) et dans la fiche (badge dans l'en-tête et encadré d'attention dans la carte « Sécurité et dossier d'investigation », avec le bouton secondaire « Écarter la suspicion »). Le bouton ouvre une confirmation (`dialog`, focus initial sur « Annuler », bouton de confirmation bleu, aucun motif à saisir), appelle `DELETE /tickets/{id}/securite/suspicion` puis annonce « Suspicion écartée. » ; il est absent d'un ticket clos et le serveur reste juge du droit (403 pour `rh` et `lecture`, 404 pour le salarié). Une suspicion écartée reste visible (badge neutre à coche, encadré neutre sans bouton) ; il n'existe pas de bouton pour la reposer. Le salarié n'a aucune trace : le champ est absent de la réponse du portail, et ses pages ne le lisent pas. **Limite connue : la date et l'auteur de l'écartement ne sont pas affichés**, car ni la fiche ni `GET /tickets/{id}/securite` ne les exposent (seule l'entrée d'audit `ticket_suspicion_effacee` les porte) ; l'afficher demande un champ serveur, hors périmètre de ce lot. Après l'écartement le serveur ne garde pas non plus la nature (`ecartee` remplace `phishing` ou `vol`) : l'encadré dit donc seulement « Suspicion écartée ». Écran : `frontend/src/components/charte/BadgeSuspicion.jsx`, logique dans `frontend/src/support.js` (`etatSuspicion`, `peutEcarterSuspicion`, `descriptionSuspicion`).
- **Filtre « Suspicion » de la liste (informatique seulement)** : un champ étiqueté « Suspicion » à côté de « Sécurité », options *Toutes* (aucun paramètre envoyé), *Active* (hameçonnage ou vol : `suspicion_securite = active`), *Hameçonnage*, *Vol*, *Écartée* ; il s'ajoute (ET) aux autres filtres et au terme de recherche, et le nombre de résultats est annoncé comme avant. Toute valeur de suspicion (*Active*, *Hameçonnage*, *Vol*, *Écartée*) avec *Incident* ou *Sans suite* donne toujours une liste vide : ces deux niveaux ne s'obtiennent que par la qualification (`backend/app/tickets.py`, `changer_niveau_securite`, ligne `ticket.suspicion_securite = "aucune"`), le ticket créé ne peut être qu'`aucun` ou `signale` (`creer_ticket`), et la suspicion n'est reprise (mail regroupé) que sur un ticket de niveau `aucun` (`campagnes.py`). L'état vide ajoute alors une phrase d'explication, sans bloquer la combinaison ; elle n'apparaît pas pour *À qualifier* : un ticket qui y arrive par sa nature (`modifier_ticket`) perd lui aussi sa suspicion (il est alors `signale`, jamais à la fois `signale` et suspect). Le portail « Mes tickets » n'a ni ce champ ni ce mot. Côté serveur, valeur hors de la liste fermée = `422` pour l'informatique ; le salarié voit le paramètre ignoré. Écran : `frontend/src/pages/Tickets.jsx`, logique dans `frontend/src/support.js` (`SUSPICIONS_FILTRE`, `corpsRechercheTickets`, `filtresSansResultatPossible`).
- **RGPD** : la boîte mail et l'outil d'automatisation traitent des données personnelles hors de Kikan ; leur conservation (purge de la boîte, journaux du flux) relève de la structure et doit figurer à son registre.
- **Livrable** : `docs/TICKETS-EMAIL.md` et le flux n8n importable `docs/TICKETS-EMAIL-N8N.json` (boîte mail vers ticket, analyse par règles, note interne). Livré après G7 ; **essayé sur une boîte de test locale**, non vérifié sur une vraie boîte ; réessais, plafond par exécution et filtre de taille exécutés dans un vrai n8n contre un faux Kikan (voir TICKETS-EMAIL.md).

### Prévu plus tard
- **Événements sortants (webhooks)** : Kikan prévient un autre outil (ticket créé, statut changé) au lieu d'être interrogé. Charge utile réduite à la référence et au type d'événement, signature HMAC, adresse contrôlée par `netguard.py`.
- **Statistiques** : droit `stats_lecture` (§10).

### Documentation
`docs/API.md` est complété à chaque lot, avec des exemples d'appel. Le schéma OpenAPI des routes `/v1` est publié comme fichier dans la documentation (il reste désactivé sur le serveur en production).

---

## 9. Notifications e-mail et rappels

Réutilisation de `backend/app/mailer.py` et `backend/app/reminders.py` (avec déduplication `reminder_sent`) :
- **Principe de confidentialité** : les e-mails ne contiennent **jamais** le titre libre, la description, le texte d'un commentaire ni le nom d'une pièce jointe. Ils indiquent uniquement : référence (`TKT-AAAA-NNNN`), événement (création, réponse, changement de statut, escalade sécurité), criticité et lien direct vers Kikan.
- **Déclencheurs immédiats** :
  - Ouverture d'un ticket par un salarié -> e-mail à la liste IT (ou aux comptes `informatique` actifs selon réglage).
  - Réponse publique IT ou passage à `resolu` -> e-mail au salarié demandeur (si son `User.email` est renseigné) ; celui du passage à `resolu` annonce la clôture automatique.
  - Réponse du salarié sur un ticket assigné -> e-mail au compte `informatique` assigné.
  - Passage à `signale` ou escalade en `incident` -> alerte immédiate aux destinataires sécurité / IT.
- **Notes internes** : l'ajout d'une note interne ne déclenche aucun e-mail vers le salarié et ne modifie pas `maj_publique_le`.
- **Mode d'envoi des e-mails immédiats** : `reminders.py` est un cycle quotidien, il ne convient pas. Ces e-mails partent en tâche de fond après la réponse HTTP (comme `/auth/forgot`), pour qu'un serveur SMTP lent ne bloque pas l'utilisateur.
  - **Plafonds anti-rafale** : au plus un e-mail par ticket, destinataire et catégorie toutes les 10 minutes, puis un quota horaire par catégorie de notification, compté par alerte (une alerte envoyée à dix comptes informatique use un seul emplacement) (détail et réglages : section *Anti-inondation* ci-dessous). Un salarié, une boîte compromise ou une boucle de messagerie ne peuvent donc pas inonder les salariés ni l'informatique, et une rafale de bruit ne masque pas un incident de sécurité.
  - **Pas de file de reprise** : si le SMTP est en panne, l'e-mail immédiat est perdu (échec tracé dans l'audit). Rien ne repose sur l'e-mail seul : la page Tickets affiche un compteur des tickets nouveaux et des événements de sécurité non qualifiés.
- **Rappels planifiés (`reminders.py`)** :
  - Récapitulatif quotidien IT : tickets `nouveau` non pris en charge et tickets dépassant le délai cible (en heures calendaires).
  - Clôture automatique des tickets `resolu` restés sans réponse, hors tickets de niveau `signale` ou `incident` (§5.1).
  - Alerte délai 72h : incident de sécurité avec `violation_donnees_potentielle = true` et `notification_dpo_le` vide.

---

### Anti-inondation des tickets par e-mail et des notifications (lot 3, chantier phishing de masse)

Kikan est sur site, mais l'inondation reste possible : boîte interne compromise, hameçonnage transféré en masse par les salariés, boucle de messagerie. Chaque ticket créé par e-mail enverrait sinon un accusé au demandeur et, selon son niveau, une alerte à l'informatique. Les protections suivantes sont toutes réglables par variables d'environnement (valeurs par défaut entre parenthèses ; `docker-compose.yml` et `.env.example`) :

| Protection | Réglage | Effet |
|---|---|---|
| Plafond de créations par expéditeur (canal `email`) | `KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE` (20 ; 0 = sans plafond) | au-delà, `PUT /api/v1/tickets/{id_externe}` répond **429** avec `Retry-After` (secondes) et **ne crée rien** ; l'expéditeur est le salarié trouvé par `demandeur_email` |
| Plafond de créations par jeton (canal `email`) | `KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE` (60 ; 0 = sans plafond), `KIKAN_TICKETS_PLAFOND_API_PAR_HEURE` (0 : pas de plafond sur le canal `api`) | au-delà, `PUT /api/v1/tickets/{id_externe}` répond **429** avec `Retry-After` et ne crée rien ; compte lu en base sur la dernière heure, par **source** du jeton et par canal du ticket, indépendant du plafond par expéditeur (le premier atteint refuse) ; un rejeu d'un `id_externe` déjà créé et un mail regroupé ne sont ni comptés ni refusés ; refus tracé `ticket_creation_plafond_refusee` au plus une fois par heure, source et canal (détail : [TICKETS-EMAIL.md](TICKETS-EMAIL.md), [API.md](API.md)) |
| Plafond des expéditeurs inconnus (ticket sans demandeur) | `KIKAN_TICKETS_PLAFOND_INCONNUS_PAR_HEURE` (20 ; 0 = sans plafond) | global, toutes sources ; ces tickets ne comptent pas dans le plafond par jeton des salariés ; par adresse, 5 par heure (ou le plafond par expéditeur s'il est plus bas), comptés par empreinte HMAC dans `echeance_notification` (détail : [TICKETS-EMAIL.md](TICKETS-EMAIL.md), *Expéditeur inconnu*) |
| Accusé « Ticket créé » agrégé | `KIKAN_ACCUSE_FENETRE_MIN` (60), `KIKAN_ACCUSES_MAX_PAR_HEURE` (100) | au plus **un accusé par salarié et par fenêtre** (les tickets suivants du même salarié ne renvoient rien ; ils restent visibles dans son portail) et un plafond horaire global vers les salariés |
| Autres e-mails vers les salariés (réponse, résolution) | `KIKAN_MAIL_SALARIES_MAX_PAR_HEURE` (300) | seau séparé des accusés : une rafale d'accusés ne prive pas un salarié de la réponse de l'informatique |
| Alertes vers l'informatique : un seau par catégorie | `KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE` (30), `KIKAN_ALERTES_SIGNALE_MAX_PAR_HEURE` (30), `KIKAN_ALERTES_INCIDENT_MAX_PAR_HEURE` (30) | le **bruit** (réponse d'un salarié...), les **signalements** de sécurité et les **incidents confirmés** ont chacun leur quota : une rafale de bruit ou de signalements ne masque jamais l'alerte d'un incident confirmé |

Choix et justifications :
- **429 plutôt qu'une mise en attente** : une file de tickets en attente stockerait du contenu non vérifié d'un expéditeur qui inonde (nouvelle table, nouvelle donnée personnelle, purge à prévoir) et la vider créerait la même inondation plus tard. Le 429 ne stocke rien. Contrepartie : dans le flux n8n d'exemple, le mail est déjà marqué lu quand Kikan répond 429 (voir [TICKETS-EMAIL.md](TICKETS-EMAIL.md)) ; il reste dans la boîte et dans l'exécution n8n en erreur, et peut être rejoué (remettre le mail en non lu) une fois l'expéditeur identifié comme légitime ou le plafond relevé.
- **Le plafond par expéditeur se compte en base** (tickets `canal = email` de l'heure écoulée) : il survit au redémarrage et vaut pour toutes les instances. Un premier contrôle se fait **sans verrou** : une rafale déjà au plafond reçoit son `429` sans se sérialiser sur la fiche du salarié ni retenir de connexion (la transaction est close avant l'écriture d'audit). Sous le plafond, la fiche du salarié est verrouillée (rang 3 de l'ordre des verrous, transaction courte) et le compte est refait : des mails simultanés du même expéditeur ne dépassent pas le plafond (testé avec 40 requêtes parallèles). Il ne vise pas le canal `api` ni `it`, les expéditeurs inconnus ont leurs propres plafonds (ligne du tableau) ; un mail d'expéditeur ambigu reste refusé (`422`) sans rien créer.
- **Limite connue, adresse non vérifiée** : l'expéditeur est celui de l'en-tête `From`, que Kikan ne peut pas authentifier (`demandeur_verifie = false`). Quelqu'un qui usurpe l'adresse d'un salarié peut donc épuiser son plafond horaire et retarder ses vrais mails (429) ; l'informatique n'est pas touchée (aucune restriction sur l'interface), et les tickets forgés restent visibles. À traiter au niveau de la passerelle de messagerie (SPF, DKIM, DMARC, rejet des expéditeurs internes venant de l'extérieur) avant n8n.
- **Les compteurs de notification sont persistés en base (lot 3 bis)** : `echeance_notification` (fin de fenêtre de déduplication : ticket/campagne, accusé par salarié, emplacement de seau partagé par une alerte) et `compteur_envoi` (seau horaire par catégorie, `(categorie, fenetre_debut)` incrémenté par `INSERT ... ON CONFLICT DO UPDATE ... WHERE nombre < plafond ... RETURNING`, une seule instruction SQL atomique). **Fenêtre fixe, alignée sur l'époque Unix, pas glissante** : volontairement sobre, comme envisagé ci-dessus ; un envoi juste avant la limite d'une fenêtre peut donc avoir une fenêtre effective plus courte qu'une heure pleine, sans jamais dépasser le plafond. Survit à un redémarrage et vaut pour toutes les instances (non rejoué en conditions réelles multi-instances : correct par construction grâce à l'instruction atomique). Purge par lots bornés (`anti_flood.purger_compteurs_notification`, `FOR UPDATE SKIP LOCKED` et ordre stable pour ne jamais interbloquer `autoriser_notification`, branchée sur le planificateur). Clé opaque (condensat HMAC-SHA-256, clé secrète applicative) : jamais une adresse ni un contenu de mail, non ré-identifiable sans la clé secrète de l'installation. Aucune route n'expose ces deux tables.
- **Une seule alerte par campagne qualifiée** : l'alerte de sécurité accepte un paramètre `regroupement` (identifiant opaque d'une campagne, `tickets.alerter_securite_en_fond(..., regroupement=...)`). Renseigné, une seule alerte part par campagne, destinataire et catégorie sur 24 h, quel que soit le nombre de tickets ; une escalade (signalé puis incident) alerte de nouveau. **État avec le regroupement de campagne (lot 2, fusionné)** : le regroupement ne crée aucun ticket pour les mails identiques suivants, donc ni « Ticket créé » ni alerte : seul le ticket parent notifie, ce qui donne déjà une alerte par campagne ordinaire. Il ne regroupe jamais un signalement de sécurité (le mail garde son propre ticket), si bien que rien ne renseigne encore `regroupement` : une alerte part par ticket signalé, dans la limite du quota « signalé » (30 par heure par défaut) et du plafond par expéditeur ; au-delà les signalements restent visibles dans la liste des tickets et l'indicateur « Sécurité à qualifier », sans e-mail. Brancher le paramètre sur l'empreinte de campagne reviendrait à taire les alertes suivantes d'un même objet et d'un même domaine pendant 24 h : choix de produit laissé à un lot ultérieur. Un mail regroupé ne crée pas de ticket, donc ne compte pas dans le plafond par expéditeur (testé : 25 mails identiques, un ticket, aucun `429`).
- **Audit sans donnée personnelle** : `ticket_plafond_email` (cible `salarie#<identifiant interne>`, acteur `api:<nom du jeton>`) et `notifications_plafond` (cible : nom de la catégorie), **au plus une fois par heure et par cible**. Les refus intermédiaires sont comptés et cités dans la trace suivante (`refus_non_traces=N`). Jamais d'adresse ni de contenu de mail.
- **Données conservées** : deux tables techniques (`echeance_notification`, `compteur_envoi`, migration `0043`), clé opaque et horodatages seulement, purgées par lots bornés ; le journal d'audit (deux types d'entrées) garde sa conservation et sa purge inchangées.

## 10. Rapports statistiques et KPI

Onglet **Tickets** (`?tab=tickets`) intégré dans la page **Statistiques** (à côté de l'onglet *Parc matériel*), réservé à `informatique` (barre d'onglets masquée hors IT, `403` sur `GET /stats/tickets` pour `rh` et `lecture`, `404` pour `demandeur`), filtrable par **période**, **entité**, **nature** et **criticité**. Exports **CSV et Excel (.xlsx)** aux couleurs de Kikan (`#1D428A`) (l'export PDF est reporté après la v0.9), **strictement sans donnée nominative**.

**Tableau de bord natif** : les indicateurs sont affichés dans Kikan, comme la page *Statistiques* actuelle, et passent tous par l'API (droits et thème appliqués par construction). Aucun outil de tableaux de bord (Grafana, Metabase, Superset...) n'est embarqué : un tel outil lirait la base en SQL, hors du cloisonnement de l'API, imposerait un service, des comptes et un suivi de failles supplémentaires, et obligerait à assouplir la CSP pour l'afficher. Si les graphiques le demandent (courbes mensuelles, répartitions), une bibliothèque de graphiques open source côté navigateur peut être ajoutée, sans service supplémentaire et sans changement de CSP.

### Indicateurs calculés
1. **Activité et backlog** :
   - Tickets créés, résolus, fermés, annulés sur la période.
   - Stock ouvert actuel (`nouveau`, `en_cours`, `en_attente`) ventilé par criticité et par ancienneté (`< 24h`, `1-7j`, `> 7j`).
   - Évolution mensuelle (créés vs résolus).
   - Répartition par canal (`portail`, `it`, `api`, `email`).
2. **Réactivité et qualité de service** :
   - **MTTA** (temps de première réponse : `premiere_reponse_le - cree_le`, ou `mtta_sec` pour une ligne anonymisée), affiché en **médiane** et **moyenne**.
   - **MTTR** (temps de résolution net : `(resolu_le - cree_le) - duree_attente_sec`, ou `mttr_sec` pour une ligne anonymisée), affiché en **médiane** et **moyenne**.
   - **Délais cibles** par criticité, en **heures calendaires**, réglables en Paramétrage (défauts : critique 4 h, haute 24 h, moyenne 72 h, faible 120 h). Ce sont des délais indicatifs, pas des engagements ; ils servent au récapitulatif quotidien. Le **taux de respect des cibles** est reporté après la v0.9, de même qu'un éventuel calcul en jours ouvrés.
   - **Taux de réouverture** (`tickets avec nb_reouvertures > 0 / tickets résolus`).
3. **Fiabilité du parc matériel** :
   - Répartition des tickets par **nature**.
   - **Top types, marques et modèles** de matériel générant le plus d'incidents (`panne_materiel`, d'après les colonnes `materiel_type`, `materiel_marque`, `materiel_modele`) et taux d'incidents rapporté au nombre d'actifs du parc (éclaire les prévisions `C3` et renouvellements `C6`).
4. **Pilotage sécurité** :
   - Nombre d'événements de sécurité signalés sur la période, par origine (salarié ou informatique).
   - Nombre d'escalades en **incident de sécurité**, taux de signalements classés sans suite, nombre de rétrogradations.
   - Répartition par sous-catégorie sécurité (`phishing`, `perte_vol_materiel`, etc.).
   - Délai moyen de qualification (`qualifie_le - signale_le`, ou `qualification_sec` pour une ligne anonymisée).
   - Nombre d'incidents avec violation potentielle de données personnelles.

### Règles de confidentialité des statistiques
- **Réservées à `informatique` en v0.9** : `rh` et `lecture` n'ont aucun accès au module, pas même aux agrégats. Dans une structure de 15 à 50 salariés, presque toutes les valeurs par entité seraient assez petites pour désigner quelqu'un (« 1 ticket » dans une entité de trois personnes), et un masquage fiable de ces petites valeurs, sans recalcul possible par différence avec les totaux, est difficile à garantir.
- **Ouverture ultérieure** : si le besoin se confirme, elle se limitera à des totaux globaux par trimestre, ou exigera un seuil de masquage des petites valeurs (moins de 5) spécifié et testé à part.
- **KPI sécurité** : comme le reste, visibles de `informatique` uniquement, et exclus de toute ouverture ultérieure.
- Les statistiques ne portent que sur les lignes encore conservées (durée de conservation des statistiques, §12).

### Rapport mensuel par e-mail
Le rapport mensuel existant (`reminders.py`) est complété par trois chiffres tickets du mois écoulé : tickets ouverts, tickets résolus, délai médian de résolution. Chiffres globaux, sans KPI sécurité ni donnée nominative, ajoutés seulement dans l'exemplaire destiné à l'informatique.

### Outils externes (hors périmètre v0.9, prévu plus tard)
Pour les structures qui disposent déjà d'un outil de tableaux de bord (Grafana, Metabase, Power BI), une sortie des mêmes agrégats par l'API d'intégration `/v1` est prévue **après la v0.9** : nouveau droit `stats_lecture` sur les jetons d'intégration, réservé aux jetons à portée globale, sans KPI sécurité. Kikan fournit les chiffres, pas l'outil ; aucun accès direct à la base n'est proposé.

---

## 11. Synthèse Security by design

- **Anti-IDOR et isolement strict** : dépendance unique `demandeur_dep` (filtre SQL sur `user_id`, `user_id` non nul, salarié actif vérifié à chaque requête), réponse uniforme **404** hors droits/périmètre, séparation physique de `ticket_security_details`.
- **Refus par défaut** : un `demandeur` n'atteint que la liste blanche du portail ; le reste de l'API (parc, salariés, recherche, statistiques, paramétrage) lui répond 404 (journalisé par marqueur), et sa portée par entité est toujours vide.
- **Moindre privilège** : `rh` et `lecture` n'ont aucun accès au module tickets en v0.9, ni aux tickets individuels ni aux statistiques.
- **Durcissement des entrées** : texte brut uniquement (échappement natif React, aucun rendu HTML/Markdown), longueurs max strictes, nettoyage des caractères de contrôle, liste blanche magic bytes pour les pièces jointes.
- **Durcissement LDAP/AD** : LDAPS/StartTLS obligatoire par défaut, certificat CA vérifiable, hôte et secret de bind en variables d'environnement (non modifiables depuis l'interface), rôle `demandeur` seul, échappement RFC 4515, refus des mots de passe vides, timeout court.
- **API d'intégration** : droits dédiés par jeton, portée par entité, tickets de sécurité sans texte libre, dossier d'investigation jamais exposé, expéditeur d'un e-mail jamais traité comme une identité.
- **Anti-abus** : limitation de débit sur la connexion et sur la création de tickets/commentaires/pièces jointes par un `demandeur`.
- **Journal d'audit (`AuditLog`)** : tout refus par défaut (404 du portail, repéré par un marqueur de requête) y figure, grâce au middleware existant ; trace création, modification, transition, assignation, escalade sécurité, ajout/suppression PJ, consultation du dossier sécurité, provisioning local et connexion LDAP, **sans jamais consigner** titre, description, commentaire, nom de fichier ni identité personnelle. Les actions d'un `demandeur` (y compris les écritures journalisées automatiquement par le middleware et les connexions SSO/LDAP) sont enregistrées sous le libellé pseudonyme `dem-<id du compte>`, jamais sous son identifiant, son UPN ou son adresse e-mail ; le provisionnement d'un compte salarié est tracé avec ce même libellé en cible.
- **Concurrence** : verrous `with_for_update` sur la génération de référence `TKT-AAAA-NNNN`, les transitions d'état et la purge RGPD.

---

## 12. Synthèse Privacy by design (RGPD - 5 questions)

1. **Quelles données ?** Lien vers le salarié (`user_id`), actif concerné (`asset_id`), textes libres (titre, description, commentaires), pièces jointes, horodatages, canal d'origine, et le compte du portail (identifiant, adresse e-mail, nom affiché). Un bandeau discret à la saisie rappelle de ne pas saisir de mot de passe ni de donnée personnelle non nécessaire.
2. **Finalité ?** Support informatique, maintien en condition opérationnelle du parc matériel et traitement des incidents de sécurité (intérêt légitime / obligation légale pour la sécurité du SI ; base légale à confirmer avec le DPO).
3. **Qui les voit ?** Le demandeur (uniquement ses tickets), `informatique` (tous). `rh` et `lecture` ne voient rien du module en v0.9, ni ticket ni statistique.
4. **Durée de conservation ?** Principe : passé le délai de conservation après le départ d'un salarié, **plus aucune donnée à caractère personnel le concernant n'existe** dans le module ; seules des lignes anonymisées subsistent pour les statistiques, elles-mêmes pour une durée limitée. Quatre durées paramétrables dans la page *RGPD* (jamais de purge automatique silencieuse, action explicite par bouton `informatique` avec prévisualisation, rappel par e-mail comme pour la purge existante) :
   - **Salarié sorti** : à `date_sortie + retention_apres_sortie_mois` (12 mois par défaut), anonymisation de tous ses tickets (y compris ceux encore ouverts, alors clos d'office) et suppression de son compte `demandeur`.
   - **Tickets clos d'un salarié actif** : `retention_tickets_clos_mois`, **24 mois par défaut** après `ferme_le` (clôture ou annulation), réglable de 0 à 120 mois.
   - **Statistiques anonymes** : `retention_stats_tickets_mois` (**60 mois, soit 5 ans, par défaut** ; réglable de 12 à 120 mois, par exemple 36 pour 3 ans). Passé ce délai compté depuis `cree_le`, la ligne anonymisée est **supprimée définitivement** (avec son éventuel `ticket_security_details`). Cette durée ne peut pas être inférieure à celle des tickets clos. Exception : une ligne qui porte un dossier de violation de données n'est supprimée qu'à la plus tardive des deux échéances.
   - **Incidents avec violation de données** : le RGPD (art. 33.5) impose de documenter les violations (faits, effets, mesures prises). Pour un incident où `violation_donnees_potentielle = true`, le dossier (`cause_racine`, `actions_correctives`, dates, décision de notification) est conservé pendant `retention_violations_mois` (60 mois par défaut, **à valider avec le DPO**), visible de `informatique` seulement. Le lien vers le salarié, le titre, la description, les commentaires et les pièces jointes suivent, eux, les règles ordinaires. Un bandeau demande de rédiger ces deux champs sans nommer de personne.
5. **Comment effacer ?**
   - Suppression des `ticket_comments`.
   - Déplacement des `attachments` vers `A_PURGER/` (délai de grâce identique aux PDF scellés, puis suppression définitive avec conservation de l'empreinte SHA-256 en `AuditLog`).
   - Anonymisation de la ligne `tickets` : `user_id`, `cree_par_account_id`, `assigne_a_account_id`, `asset_id`, `assignment_id`, `titre` et `description` mis à `NULL`, `anonymise_le = now()`. La `reference` devient `ANON-<id>`. Les durées utiles aux KPI sont figées (`mtta_sec`, `mttr_sec`, `qualification_sec`), puis tous les horodatages sont ramenés au premier jour de leur mois. Tout lien direct ou indirect vers le salarié est coupé (compte, matériel, remise) ; il s'agit bien d'une anonymisation et non d'une pseudonymisation, aucune table de correspondance n'étant conservée.
   - Dossier sécurité : `cause_racine` et `actions_correctives` (textes libres) effacés (sauf incident avec violation de données, voir la durée dédiée ci-dessus), `escalade_par_account_id` et `qualifie_par_account_id` mis à `NULL` ; seuls restent la sous-catégorie, les indicateurs et les horodatages.
   - Suppression du compte `demandeur` du salarié sorti (`accounts` : identifiant, e-mail, nom affiché, UPN, `external_uid`) et de ses `password_reset_tokens`. Le journal d'audit ne contient que le libellé `dem-<id>`, qui ne désigne alors plus personne.
   - **Ce qui reste pour les statistiques** : entité, nature, criticités, statut, niveau de sécurité, mois de création et de clôture, durées figées, compteur de réouvertures, type/marque/modèle du matériel (copie, sans numéro de série), canal. Cela suffit pour le volume, le MTTA, le MTTR, la fiabilité par modèle et les compteurs sécurité.
   - **Suppression directe d'une fiche salarié** (suppression unitaire ou en lot, annulation d'import) : si le salarié a des tickets ou un compte de portail, la suppression applique d'abord, dans la même transaction, exactement les effets ci-dessus. Sans cela, `ON DELETE SET NULL` laisserait des tickets orphelins avec leurs textes libres.
   - **Risque résiduel documenté** : la référence d'origine et les dates exactes ayant disparu, il ne reste que le recoupement « mois, entité, nature » dans une très petite entité. Ce risque est faible et borné par la durée de conservation des statistiques.
   - **Limite documentée** : les sauvegardes chiffrées (30 jours + 1 par mois sur 12 mois) conservent les données purgées jusqu'à leur expiration.

---

## 13. Plan de tests et vérification

Conformément aux pratiques de Kikan (pile isolée `kiktest`, aucune touche à la base de dev/prod) :
- `tests/tickets_check.py` : CRUD, numérotation `TKT-AAAA-NNNN`, transitions, calcul MTTA/MTTR et pause `en_attente`, clôture automatique (délai atteint, désactivée à 0, jamais sur un ticket de niveau `signale` ou `incident`), clôture manuelle refusée tant qu'un signalement n'est pas qualifié, recherche `Ctrl+K` (tickets renvoyés à `informatique` seulement, jamais à `rh` ni `lecture`), notifications SMTP (Mailpit).
- `tests/tickets_securite_check.py` : signalement par le salarié et par l'IT, nature marquée `signale_securite`, dossier créé dès le signalement, toutes les transitions du §6 (escalade, sans suite, rétrogradation refusée si violation cochée, reprise, aucun retour à `aucun`), une seule alerte par signalement, portail limité au booléen `signalement_securite`, étanchéité du dossier d'investigation (403 pour `rh` et `lecture`, champs absents pour `demandeur`), suivi 72h.
- `tests/attachments_check.py` : liste blanche magic bytes, rejet SVG/HTML/CSV/exécutable/taille dépassée, ré-encodage des images (EXIF retiré, image surdimensionnée refusée), texte non UTF-8 refusé, plafond global du volume, reprise d'une pièce jointe restée dans le tampon local, restauration de quarantaine refusée pour une pièce jointe, nommage UUID, en-têtes `Content-Disposition: attachment` et `nosniff`, contrôle d'accès 404.
- `tests/portail_demandeur_check.py` : isolation stricte inter-salariés (un demandeur A ne peut ni lister, ni lire, ni commenter, ni télécharger les PJ d'un ticket du demandeur B -> 404), création locale unitaire et en lot, révocation automatique au départ, extension SSO Entra ID (mock). Cas obligatoires : compte `demandeur` dont `user_id` est nul (aucun ticket visible, en particulier ni ticket interne IT ni ticket anonymisé) ; salarié passé `sorti` par chaque chemin (accès coupé à la requête suivante) ; **inventaire de toutes les routes de l'application** appelées avec un jeton `demandeur` (tout ce qui n'est pas dans la liste blanche répond 404 et laisse une ligne dans le journal d'audit, `POST /palette` compris ; routes des routeurs inclus dépliées par `fastapi.routing.iter_route_contexts`, au moins 150 routes vues sinon échec ; seules les routes publiques de la page de connexion sont exemptées, chacune avec son motif, et le test vérifie qu'elles existent et n'exigent pas de compte) ; `rh` et `lecture` -> 403 sur toutes les routes `/tickets*` et sur `/stats/tickets` ; journal d'audit sans identifiant ni e-mail du salarié.
- `tests/ldap_check.py` : authentification contre un serveur LDAP/LDAPS simulé, refus mot de passe vide, protection contre injection LDAP, groupe autorisé, rôle `demandeur` seul (aucun groupe ne donne un rôle supérieur), liaison par `external_uid` après la première connexion, aiguillage de `/auth/login` (un mot de passe local n'est jamais envoyé à l'annuaire).
- `tests/api_tickets_check.py` : parité entre l'interface et `/v1` (mêmes transitions, mêmes refus), droits des jetons (`tickets_lecture`, `tickets_ecriture`, `tickets_interne`), portée par entité, idempotence par `id_externe`, tickets de sécurité sans texte libre, dossier sécurité jamais renvoyé, création par adresse e-mail (fiche unique acceptée, aucune ou plusieurs fiches refusées), `canal = email` marqué non vérifié, même e-mail soumis deux fois = un seul ticket.
- Dans `tests/portail_demandeur_check.py` et `tests/sso_check.py` : compte invité refusé, deux fiches avec la même adresse refusées, liaison par `sso_oid` après la première connexion, lien d'activation valable 72 h, règles de combinaison du §3.4.
- Dans `tests/mail_check.py` : aucune notification sur note interne, plafond anti-rafale, envoi en tâche de fond.
- Dans `tests/anti_flood_check.py` et `backend/tests/test_anti_flood.py` : plafond par expéditeur (429, `Retry-After`, autre expéditeur et autre canal non touchés, audit une fois par heure), un accusé par salarié et par fenêtre, quotas séparés, incident alerté sous rafale de bruit, une alerte par campagne, persistance des compteurs de notification (survit à un redémarrage simulé, seau exact sous 40 appels simultanés, purge bornée, clé opaque, aucune route exposée).
- Extension des suites transversales existantes : `tests/scope_check.py` (inventaire des nouvelles routes), `tests/security_check.py`, `tests/purge_check.py` (anonymisation tickets + quarantaine `A_PURGER/` des PJ ; après purge d'un salarié sorti : plus aucun lien vers lui dans `tickets`, compte supprimé, textes du dossier sécurité effacés, KPI inchangés ; référence remplacée par `ANON-<id>`, horodatages ramenés au mois, MTTA et MTTR identiques avant et après anonymisation, numéro de ticket jamais réattribué ; suppression des lignes anonymisées à l'échéance des statistiques ; suppression directe d'une fiche salarié ayant des tickets : mêmes effets que la purge, aucun ticket orphelin avec texte), `tests/verrous_check.py` (double clic sur transition et numérotation).

---

## 14. Découpage en lots (Milestone `v0.9 - Tickets`) et décisions

| Lot | Issue | Statut | Contenu | Dépendances |
|---|---|---|---|---|
| **G1** | `#175` - Socle tickets natif (IT) | **Livré** (PR `#184`) | Modèle `Ticket` + `TicketComment` + `TicketNature`, module de service partagé `tickets.py`, workflow, page Tickets IT, `Ctrl+K` (IT), SMTP, audit, tests. **Purge livrée avec le lot** : anonymisation des tickets, suppression des commentaires, durée des tickets clos | - |
| **G2** | `#176` - Événements et escalade en incident de sécurité | **Livré** (PR `#187`) | `ticket_security_details`, escalade, alerte immédiate, suivi 72h DPO/CNIL, tests d'étanchéité. **Purge livrée avec le lot** : effacement des textes du dossier, durée dédiée aux violations de données | G1 |
| **G3** | `#177` - Gestion transversale des pièces jointes | **Livré** (PR `#185`) | `Attachment`, profil indépendant `KIKAN_ATTACHMENTS_*` dans `filestore.py`, magic bytes, ré-encodage des images, téléchargement protégé, reprise après panne du partage, plafond du volume (socle prêt pour `C5`). **Purge livrée avec le lot** : quarantaine `A_PURGER/` puis suppression | G1 |
| **G4a** | `#178` - Portail salarié (`demandeur`) et comptes locaux | **Livré** (PR `#186`) | 4e rôle, refus par défaut (liste blanche), isolation stricte (`demandeur_dep`), portail *Mes tickets* et *Mon matériel*, provisionnement local unitaire/lot, coupure d'accès au départ, acteur d'audit pseudonyme. **Purge livrée avec le lot** : suppression du compte du salarié sorti | G1 |
| **G4b** | `#181` - Extension SSO Entra ID pour les salariés | **Livré** (PR `#189`) | Rôle `Kikan.Demandeur`, option membre du tenant, liaison par `sso_oid`, invités exclus, règles de combinaison du §3.4 | G4a |
| **G6** | `#180` - Statistiques et KPI tickets | **Livré** (PR `#188`) | Onglet KPI natif dans *Statistiques* réservé à `informatique` (aucun outil externe embarqué), exports CSV et Excel sans PII, chiffres tickets dans le rapport mensuel, durée de conservation des statistiques (suppression des lignes anonymisées). Reportés après la v0.9 : export PDF, taux de respect des cibles, sortie `/v1` pour outils externes | G1, G2 |
| **G7** | `#182` - API d'intégration tickets | **Livré** (PR `#190`) | Routes `/v1/tickets*`, droits `tickets_lecture` / `tickets_ecriture` / `tickets_interne`, idempotence, désignation du salarié par adresse e-mail, champs `canal` et `demandeur_verifie`, `docs/API.md`, `docs/TICKETS-EMAIL.md`, tests de parité (§8bis) | G1, G3 |
| **G5** | `#179` - Connecteur Active Directory local (LDAP / LDAPS) | **Livré** | Auth LDAPS/StartTLS, connexion en variables d'environnement, rôle `demandeur` seul (groupe AD autorisé facultatif), `docs/AD-LDAP.md`, tests annuaire simulé | G4a |

**Règles du découpage**
- **Chaque lot livre sa propre purge RGPD.** Aucun lot ne met en service une donnée personnelle sans le moyen de l'effacer : il n'y a plus de lot « purge complète » en fin de parcours.
- **Ordre de réalisation** : G1, G3, G4a, G2, G6, G4b, G7, puis G5. Le portail (G4a) est le lot le plus sensible : il passe tôt, seul, et sa validation réelle conditionne G4b et G5.
- Un lot = un résultat observable, vérifié puis validé avant le suivant.

### Décisions prises (2026-11-24)
Les sept points ouverts du cadrage initial sont tranchés, ainsi qu'un huitième apparu à la relecture :
1. **Rôles `rh` et `lecture` et statistiques** : aucun accès en v0.9, les KPI tickets sont réservés à `informatique`. Décision révisée après la contre-analyse : la première version ouvrait des agrégats avec masquage des valeurs inférieures à 5, écarté comme trop fragile et peu lisible dans une petite structure.
2. **Clôture des tickets `resolu`** : clôture automatique après 7 jours sans réponse du salarié (réglable, 0 = désactivé), annoncée dans l'e-mail de résolution.
3. **Délais cibles** : en heures calendaires, présentés comme des délais indicatifs. Le calcul en jours ouvrés n'est pas retenu pour la v0.9.
4. **Bibliothèque LDAP** : `ldap3`, avec vérification de son état de maintenance au lancement de G5.
5. **Conservation des tickets clos** : 24 mois par défaut, réglable.
6. **Conservation des statistiques anonymes** : 5 ans (60 mois) par défaut, réglable de 12 à 120 mois.
7. **API d'intégration tickets (G7)** : dans la v0.9 ; les tickets par e-mail en dépendent.
8. **État de sécurité d'un ticket** : un seul champ `niveau_securite` (`aucun`, `signale`, `incident`, `sans_suite`), séparé de la nature ; le booléen `est_evenement_securite` et la nature `evenement_securite` sont supprimés. Le salarié ne voit qu'un badge « signalement pris en compte ». Un incident peut être rétrogradé par l'informatique, avec trace d'audit.

### Reste à valider
- Avec le DPO : base légale du traitement, durées de conservation (tickets clos, statistiques, dossiers de violation de données).
- Validé le 2026-11-24 : pas de compte demandeur local quand le SSO est actif en mode `secours`, LDAP limité au rôle `demandeur`, tickets ouverts d'un salarié purgé fermés d'office, suppression des statistiques anonymes par le bouton de la page RGPD, règles de rétrogradation du §6.
- Les plafonds chiffrés proposés dans ce document (volume des pièces jointes, dimensions d'image, durée du lien d'activation, plafond anti-rafale des e-mails) sont des valeurs de départ, toutes réglables.

---

## 15. Tickets de correctif de sécurité - Étape 1 (nature avec suivi, délais, échéance)

- **Nature avec suivi (`ticket_natures.suivi_correctif`, migration `0047`)** : booléen faux par défaut, non cumulable avec `signale_securite` (refus `422` avec code `ticket_nature_cumul_interdit` côté API et contrainte PostgreSQL). La migration crée la nature `correctif_securite` (« Correctif de sécurité ») cochée ; si le code existe déjà, elle ne touche jamais `actif` ni `signale_securite` et ne coche `suivi_correctif` que si la ligne est active et n'a pas `signale_securite = true`. Le retour arrière à `0046` supprime les fiches `ticket_correctifs` (perdues) et désactive toutes les natures suivies, ainsi que `correctif_securite` même décochée, car l'ancienne version ne sait pas les cacher au salarié ; une nature `signale_securite` n'est jamais touchée. Après remontée en `0047`, ces natures restent inactives et sans suivi : **recocher « Suivi de correctif » avant de les réactiver à la main**, sinon leurs nouveaux tickets n'ont pas d'échéance et, sauf `correctif_securite`, la nature devient visible au portail salarié. En `0046`, le salarié lit la vraie nature sur ses tickets déjà ouverts ; après remontée aussi, tant que le suivi n'est pas recoché (sauf `correctif_securite`). Toute nature portant `suivi_correctif = true` ainsi que le code `correctif_securite` (même si `suivi_correctif` a été décoché) restent cachés au salarié : absents de `GET /tickets/natures`, masqués comme `autre` sur la liste et la fiche, `0` résultat sur le filtre `?nature=` (comme un code inconnu) et `422` (« Nature de ticket inconnue ou inactive ») à la création portail. Décocher la case sur une nature ne modifie pas les tickets déjà ouverts.
- **Réglages de correctif (`GET`/`PUT /parametres/tickets` et `/v1/parametres/tickets`)** :
  - `correctif_delai_court_jours` : 14 par défaut, de 1 à 90 jours (importance `critique`, `haute` ou non renseignée).
  - `correctif_delai_long_jours` : 30 par défaut, du délai court à 180 jours (importance `moyenne` ou `faible` explicitement choisie).
  - `correctif_alerte_avant_jours` : 4 par défaut, entier de 0 à `delai_court - 1`.
  - Modifiables séparément dans le paramétrage des tickets (carte dédiée) et par l'API, validés côté serveur (`422` hors bornes, booléen ou incohérence croisée, `403` tracé pour `rh` et `lecture`), audités avec ancienne et nouvelle valeur. Un changement de réglage ne modifie jamais les tickets déjà ouverts.
- **Suivi d'échéance (`ticket_correctifs`)** : une ligne par ticket (`actif`, `importance_choisie` vide au départ, `delai_court_jours`, `delai_long_jours`, `alerte_avant_jours`, `echeance_le` en jours calendaires depuis le jour local d'ouverture, sans pause `en_attente`). Un ticket créé avec la criticité `moyenne` par défaut garde `importance_choisie = null` et part donc sur le délai court tant qu'aucune importance n'a été choisie. Sur un ticket `resolu`, `ferme` ou `annule`, l'état d'échéance (`jours_restants`, `depasse`) reste figé à la date de résolution/clôture.
- **Changement d'importance et de nature** : choisir ou changer l'importance recalcule `echeance_le` depuis la date d'ouverture et laisse une trace dans le journal d'audit (`ticket_correctif_importance`) ainsi qu'une note interne sur le ticket (auteur, ancienne et nouvelle date). Passer un ticket ordinaire en nature de correctif calcule son échéance depuis sa date d'ouverture avec les réglages en vigueur ; l'importance choisie par un salarié (`canal = portail`) ne compte pas (`importance_choisie` reste vide et le délai reste de 14 jours tant qu'un technicien n'a pas choisi, puis 30 jours si le technicien choisit `faible`). Sortir un ticket du suivi désactive `actif = false` sans effacer les données ; le ramener réactive les délais figés, laisse `importance_choisie` vide si elle était vide (sans la remplir depuis la criticité du ticket), et recalcule `echeance_le` avec note interne et audit seulement si `importance_choisie` était renseignée et diffère de la criticité actuelle du ticket.
- **Hors délai en heures** : les tickets de correctif actifs sont exclus du drapeau `hors_delai` et du compteur `hors_delai` (`GET /tickets/compteurs`, `GET /v1/tickets/compteurs`). Les autres tickets gardent leur comportement inchangé.

## 16. Tickets de correctif de sécurité - Étape 2 (fiche du correctif)

- **Saisie à la main par l'informatique** (`GET`/`PUT /tickets/{id}/correctif`, carte *Fiche du correctif* du ticket ; colonnes de `ticket_correctifs`, migration `0049`) : lien et titre de l'avis, applicabilité (`concerne`, `non_concerne`, `a_analyser` par défaut), importance, correctif publié ou non par l'éditeur, analyse d'applicabilité et contournement. Modification partielle : un champ absent garde sa valeur, `null` l'efface. Un ticket fermé ou annulé se lit mais ne se modifie plus (`409`).
- **Lien** : `https` seulement, 500 caractères au plus tel que saisi, sans identifiant, espace intérieur, caractère de contrôle ou invisible ni barre oblique inverse (`422` sinon) ; seuls les espaces ordinaires au début et à la fin sont retirés. Kikan ne l'appelle jamais. L'écran le revérifie avec la même règle avant de le rendre cliquable ; à défaut, il l'affiche en texte.
- **Non concerné** : exige un motif dans l'analyse d'applicabilité (`422` sinon). Passer à « non concerné » **résout le ticket dans la même transaction** (un ticket nouveau ou en attente est pris en charge au passage), l'écran l'annonce avant l'enregistrement, et le demandeur reçoit l'avis habituel de résolution. S'il reste des appareils à traiter : `409` avec le nombre, rien d'écrit. Un ticket déjà résolu garde son statut, et réenregistrer la fiche d'un ticket rouvert ne le referme pas. Sur `/v1`, résoudre ainsi exige aussi `tickets_ecriture` (`403` sinon, rien d'écrit) ; un jeton assistant ne le peut pas, comme pour un changement de statut.
- **En attente de correctif, contournement en place** : affiché quand aucun correctif n'est publié et qu'un contournement est saisi. L'échéance ne change pas.
- **Importance** : règle de l'étape 1 inchangée (recalcul de l'échéance depuis l'ouverture, note interne et trace `ticket_correctif_importance`) ; elle se choisit maintenant dans la fiche.
- **Changement de nature** : la fiche est gardée mais introuvable (`404`) hors suivi, et revient à l'identique si le ticket y revient.
- **Droits** : rôle `informatique` seul. `rh`, `lecture`, salarié et ticket inexistant ou anonymisé reçoivent le même `404`, en lecture comme en écriture ; rien n'apparaît au portail. Le journal d'audit garde la référence et le nom des champs modifiés, jamais leur contenu.
- **API `/v1`** : `GET`/`PUT /v1/tickets/{reference}/correctif`, droits `correctifs_lecture` et `correctifs_ecriture` (voir [API.md](API.md)).

## 17. Veille CERT-FR : avis proposés (lot 9b)

**Désactivée par défaut.** Réglage `correctif_veille_certfr` (`PUT /parametres/tickets` ou `PUT /v1/parametres/tickets` ; à l'écran, l'interrupteur **Proposer les nouveaux avis** de *Paramétrage > Support* ; les avis se traitent dans **Cybersécurité > Vulnérabilités**, `/vulnerabilites`, avec redirection de l'ancienne adresse `/tickets?vue=avis` ; les tickets de correctif sont suivis dans **Cybersécurité > Correctifs**, `/correctifs`, et restent accessibles dans **Tickets**) : `422` si l'import CERT-FR est désactivé, et couper l'import coupe la veille dans la même écriture. Chaque activation repart de zéro : seuls les avis publiés depuis ce jour (30 jours au plus) sont proposés, jamais une référence déjà portée par un ticket. La veille lit l'adresse réglée (`correctif_certfr_hote`). Rien n'est jamais créé sans la décision d'une personne.

**Produits suivis** (réglage `correctif_veille_mots`, même écriture, sous l'interrupteur) : 0 à 50 mots de 2 à 60 caractères, sans virgule (un point-virgule ou un retour à la ligne sépare deux mots), cherchés dans le titre et le résumé entiers, avant leur coupe, sans tenir compte de la casse ni des accents ; tirets et apostrophes valent une espace. Un changement de liste s'applique à la lecture suivante. Liste vide : tout est proposé. Les alertes le sont toujours. Un avis non retenu n'est jamais enregistré ; seul leur nombre à la dernière lecture est rendu (`veille.ignores`). Il reste proposable tant qu'il figure dans le flux, si la liste change. Les mots nomment des produits du parc : lus par le rôle `informatique` et, par `/v1`, par les seuls jetons portant `parametrage_ecriture` (`null` sinon) ; l'audit n'en garde que le nombre.

**Durées** (mêmes écritures, sous la veille) :

| Réglage | Par défaut | Bornes |
|---|---|---|
| `correctif_veille_intervalle_heures` : entre deux lectures réussies | 6 h | 1 à 24 h |
| `correctif_veille_alerte_heures` : veille sans lecture signalée sur l'accueil | 48 h | 24 à 168 h, supérieur à l'intervalle |
| `correctif_veille_conservation_jours` : avis traités | 90 jours | 30 à 365 jours |

Hors bornes ou incohérent : `422`, rien n'est écrit. Le plancher d'un jour du signalement vient de l'accueil, qui compte en jours entiers. Après un échec, le nouvel essai reste fixé à 1 heure (protection du serveur du CERT-FR). Une conservation réduite efface les avis traités plus anciens à la purge suivante ; l'écran le fait confirmer. Par `/v1`, la conservation ne peut que s'allonger (`422` sinon, à la demande comme au clic de validation). Une valeur illisible en base vaut 365 jours.

États d'un avis proposé (diagramme BPMN 2.0 : [processus/correctifs-02-veille-certfr-etats.drawio](processus/correctifs-02-veille-certfr-etats.drawio) ; processus de lecture : [processus/correctifs-01-veille-certfr.drawio](processus/correctifs-01-veille-certfr.drawio)) :

```mermaid
stateDiagram-v2
    [*] --> a_valider : avis lu par la veille
    a_valider --> ecarte : écarter
    ecarte --> a_valider : rétablir
    a_valider --> ticket_cree : créer le ticket, ou ticket saisi pour la référence
    ecarte --> [*] : purge 90 jours après la décision
    ticket_cree --> [*] : purge 90 jours après la décision
```

| Route (informatique seule, `404` sinon) | Effet |
|---|---|
| `GET /correctifs/avis?statut=a_valider\|ecarte&limit=&offset=` | État de la veille (dernière lecture, motif d'échec, numéros peut-être non lus) et avis, alertes d'abord |
| `POST /correctifs/avis/ecarter`, `POST /correctifs/avis/retablir` | `{"references": [1 à 100]}`, tout ou rien : `404` si une référence est inconnue, `409` si une est déjà traitée ; audit avec l'auteur et la référence |
| `POST /correctifs/avis/{reference}/ticket` | Même service que la création à partir d'une référence (section 18) : `201` `{ticket_id, reference, echeance, avis_importe}` ; `404` avis inconnu ; `409` déjà traité ou aucune nature active avec suivi. Avis injoignable : ticket créé avec le lien. Un ticket non annulé porte déjà la référence (ouvert, fermé ou sorti du suivi) : `200` avec ce ticket, son `statut` et `suivi_actif`, aucun second ticket, l'avis passe à `ticket_cree`. Un ticket annulé ne compte pas : nouveau ticket |
| `GET /v1/correctifs/avis` | Même liste, droit `correctifs_lecture`, lecture seule, sans aucun compte |

Un ticket créé à la main pour la référence d'un avis **à valider** le passe à `ticket_cree` dans la même transaction. Un avis **écarté** reste écarté ; rétabli, il rejoint le ticket existant non annulé. Journal d'audit : `ticket_creation` (avec `avis=<référence>`), `certfr_avis_ticket_existant`, `certfr_avis_ecarte`, `certfr_avis_retabli`.

`GET /accueil/compteurs` et `GET /accueil` ajoutent, pour l'informatique seule et seulement quand il y a quelque chose à signaler, `avis_a_valider` et `veille_jours_sans_lecture` (veille active sans lecture réussie depuis le délai réglé, 48 heures par défaut).

## 18. Tickets de correctif de sécurité - Étape 3 (création depuis un avis CERT-FR)

Processus (BPMN 2.0) : [processus/correctifs-03-import-avis.drawio](processus/correctifs-03-import-avis.drawio). Réservé au rôle `informatique` (`404` sinon).

- **Saisie** (écran *Cybersécurité > Vulnérabilités*, bouton *Importer un avis CERT-FR*) : référence `CERTFR-AAAA-AVI-NNNN` ou `CERTFR-AAAA-ALE-NNN`, ou lien de l'avis sur `cert.cyber.gouv.fr`, `www.cert.ssi.gouv.fr` ou l'adresse réglée. L'URL appelée est toujours reconstruite sur l'adresse réglée. Référence hors format ou autre hôte : `422` sans aucun appel sortant.
- **Aperçu avant création** : titre, résumé, CVE, produits touchés, risques, bulletins de l'éditeur et source ; un champ absent de l'avis est signalé. Rien n'est écrit. L'avis est affiché comme du texte ; seul un lien `https` est cliquable.
- **Création** : ticket de la première nature active avec suivi de correctif, importance non renseignée (donc délai court). Titre repris de l'avis, ou `Avis <référence>`. Kikan garde la référence, le lien et, si l'avis a été lu, sa copie datée (sans le champ `content`).
- **Avis non lu** (introuvable, injoignable, redirection, réponse trop grosse ou au mauvais format, adresse refusée) ou **import désactivé** : le ticket est créé avec la référence et le lien. Une redirection vers un autre hôte est refusée et le message dit où régler l'adresse.
- **Actualiser** (carte *Avis importé*, ticket ouvert et import activé) : relit l'avis, montre les différences, ne les applique qu'après accord (`409` si l'avis a encore changé entre-temps). Les saisies du technicien ne sont jamais touchées. Sert aussi à importer plus tard un avis non lu à la création.
- **Exploitation** (fiche du correctif) : *aucune connue*, *preuve de concept* ou *active*. Active : l'importance « Critique » est **proposée** avec sa raison et un contournement immédiat est demandé ; le choix du technicien n'est pas modifié.
- **Réglages** (*Paramétrage > Support*, carte *Correctifs de sécurité*) : `correctif_import_certfr`, désactivé par défaut ; `correctif_certfr_hote`, `cert.cyber.gouv.fr` par défaut. Nom d'hôte public seul (ni adresse IP, ni nom interne, ni port, chemin ou identifiant) ; l'adresse publique est revérifiée à chaque appel. *Tester* lit un avis connu sur l'adresse saisie sans rien enregistrer, l'écran demande ce test avant d'enregistrer une nouvelle adresse (l'API ne l'exige pas), *Rétablir l'adresse par défaut* revient à `cert.cyber.gouv.fr`. Chaque changement est tracé.
- **Appel sortant** : TLS vérifié, adresse DNS épinglée et publique, sans proxy ni redirection, 10 secondes, 512 Ko, 60 appels par heure et par compte ou jeton (`429`).
- **Journal d'audit** : `ticket_correctif_avis_import` et `ticket_correctif_avis_actualisation` (référence seule).

| Route | Effet |
|---|---|
| `POST /correctifs/apercu` | `{"reference": "..."}` : ce que la création importerait, sans rien écrire |
| `POST /correctifs` | Crée le ticket |
| `POST /tickets/{id}/correctif/actualisation` | `{"appliquer": false}` puis `{"appliquer": true, "empreinte": "..."}` ; par `/v1`, un assistant délégué par un compte informatique peut le proposer sous carte de validation (`POST /v1/tickets/{reference}/correctif/actualisation?dry_run=true`) |
| `POST /correctifs/certfr/tester` | `{"hote": "..."}` : lit un avis sur cette adresse, écran seulement |

L'API `/v1` équivalente est décrite dans [API.md](API.md).

## 19. Tickets de correctif de sécurité - Étape 4 (appareils, pilote, déploiement général)

![Carte des appareils concernés](captures/tickets-correctif-appareils.png)

- **Liste des appareils** (carte *Appareils concernés*, table `ticket_correctif_appareils`) : une ligne par appareil, soit un matériel du parc, soit une ligne libre (200 caractères). Aucun nom de salarié n'est recopié.
- **Ajout** : matériels choisis par type, marque ou modèle, identifiants collés (identifiant interne d'abord, puis numéro de série) ou ligne libre. Un identifiant inconnu fait tout refuser (`422`). Les doublons sont ignorés. 500 appareils au plus par ajout, 2000 par ticket.
- **Pilote et résultats** : chaque ligne peut entrer au groupe pilote et recevoir un résultat (section 20), avec la date et le technicien.
- **Déploiement général** : on saisit la date, l'outil et les échecs (cases ou identifiants collés). Les autres lignes « à faire » passent « corrigé ». Le nombre annoncé est vérifié : s'il a changé, rien n'est écrit (`409`). La date du déploiement va du jour d'ouverture du ticket à aujourd'hui (`422` sinon).
- **Droits** : rôle `informatique` seul ; `rh`, `lecture` et salarié reçoivent `404`. Avec un périmètre limité, seuls les matériels de ses entités sont visibles et modifiables. Ticket fermé ou annulé : lecture seule (`409`).
- **API `/v1`** : voir [API.md](API.md).

Les états et la clôture sont décrits section 20.

## 20. Tickets de correctif de sécurité - Étape 5 (cas par cas et clôture)

- **File à traiter** : en échec, régression, relancé et à la main. La carte peut n'afficher qu'elle.
- **Je m'en occupe** : l'appareil passe « à la main » au nom de la personne ; une autre reçoit `409`.
- **Relance ciblée** : une seule par appareil, pour un poste éteint ou un agent hors ligne (`422` pour une autre cause, `409` à la seconde, même après une remise « à faire »). L'appareil reste dans la file, « relancé, à vérifier ».
- **Depuis la file** : la cause constatée est exigée ; « corrigé » et « toujours en échec » exigent aussi l'action faite (`422`).
- **Exception** : motif et date de revue (aujourd'hui ou plus tard). **Non concerné** : motif.
- **Régression** : le déploiement général ne la touche pas ; elle se solde par « corrigé » (avec l'action) ou par une exception, jamais par une relance ni par « non concerné ». Une prise en charge ne l'efface pas.
- **Remettre à faire** corrige une erreur de saisie ou libère un appareil : cause, action, motif et date de revue sont effacés, la relance et la mémoire d'un échec ou d'une régression restent. Un tel appareil ne se note « corrigé » qu'avec la cause et l'action (`422`), et le déploiement général ne le solde pas.
- **Appareil pris en charge** : seul son technicien note un résultat (`409` pour les autres). Absent, n'importe quel compte informatique le libère avec « Remettre à faire », tracé `libere=oui`.
- **Retrait** : `409` pour un appareil pris par un autre compte, ou qui a déjà connu un échec ou une régression (il se termine : corrigé, exception ou « non concerné »). Retirer puis rajouter n'efface donc rien.
- **Laissés de côté par le déploiement général** : la réponse (`laisses`) et l'écran donnent le nombre d'appareils cochés en échec mais déjà pris en charge, relancés ou en régression, et celui des appareils déjà en échec une fois, qui ne sont pas soldés en masse.
- **Corriger une saisie soldée** (API) : renvoyer le même état avec les seuls champs à changer ; les autres champs, la date et le technicien restent. Les noms des champs corrigés vont au journal. « Relance » et « Je m'en occupe » gardent l'action précédente jusqu'au résultat suivant.
- **Clôture** : le ticket ne se résout pas tant qu'un appareil n'est pas corrigé, non concerné ou en exception (`409` avec le nombre pour qui peut lire la liste, sans nombre sinon). Un ticket résolu doit être rouvert avant tout nouvel appareil à traiter. Preuves : la fiche de chaque appareil, le journal d'audit et le rapport de l'outil joint au ticket.
- **Journal d'audit** : numéro de ligne, état et cause ; jamais l'action, le motif ni un nom d'appareil.
- **Droits** : ceux de la section 19. Le technicien noté est le compte connecté ; l'API accepte `technicien_id` (compte informatique actif), nécessaire à un jeton sans compte pour une prise en charge.

États d'un appareil (diagramme BPMN 2.0 : [processus/correctifs-04-appareils-etats.drawio](processus/correctifs-04-appareils-etats.drawio)) :

```mermaid
stateDiagram-v2
    [*] --> a_faire : appareil ajouté
    a_faire --> corrige : résultat ou déploiement
    a_faire --> en_echec : résultat ou déploiement
    a_faire --> regression : résultat
    a_faire --> exception : motif et date de revue
    a_faire --> non_concerne : motif
    corrige --> en_echec : échec saisi
    corrige --> regression : régression constatée
    state file_a_traiter {
        en_echec --> relance : poste éteint ou hors ligne, une fois
        en_echec --> a_la_main : je m'en occupe
        en_echec --> regression : régression constatée
        relance --> en_echec : toujours en échec
        relance --> a_la_main : je m'en occupe
        relance --> regression : régression constatée
        a_la_main --> relance : une fois
        a_la_main --> en_echec : toujours en échec
        a_la_main --> regression : régression constatée
        regression --> a_la_main : je m'en occupe
    }
    file_a_traiter --> corrige : cause et action
    file_a_traiter --> exception : motif et date de revue
    file_a_traiter --> non_concerne : motif (hors régression)
    corrige --> a_faire : remettre à faire
    file_a_traiter --> a_faire : remettre à faire
    exception --> a_faire : remettre à faire
    non_concerne --> a_faire : remettre à faire
```

## 20. Proposition de l'IA locale sur un ticket venu d'un mail (lot 16a)

Kikan n'appelle jamais l'IA. Le flux qui a créé le ticket dépose sa proposition (`PUT /v1/tickets/{reference}/proposition`, voir [API.md](API.md)) ; **elle ne change rien** tant qu'une personne de l'informatique ne l'applique pas.

- **Écran** : `GET /tickets/{id}` rend `proposition_ia` à l'informatique seule. `POST /tickets/{id}/proposition/appliquer` (champs choisis, chacun avec la valeur vue), `/ecarter`, `/retablir-titre`. Autres rôles : `404`. L'envoi par le flux n8n est décrit dans [TICKETS-EMAIL.md](TICKETS-EMAIL.md) (lot 16c).
- **Carte** (lot 16b) : sous l'en-tête du ticket, les seuls champs différents, cochés d'avance ; « Appliquer » ou « Écarter », puis « Rétablir l'ancien titre » tant que le titre appliqué est en place. Un refus s'affiche, le ticket est relu et le message demande de le vérifier avant de recommencer : après une réponse perdue, la décision a pu être enregistrée.
- **États** : `a_verifier` puis `appliquee` ou `ecartee` (définitifs : un renvoi répond `inchange`) ; `indisponible` quand l'IA n'a pas répondu, remplacé par une vraie proposition ; il ne remplace jamais une proposition en attente (`inchange`).
- **Refus** : `409` si la version, l'état ou la valeur actuelle ont changé, ou si le ticket est clos ; `422` pour un champ sans valeur proposée ou une nature devenue interdite. Une nature de sécurité n'est jamais applicable.
- **Traces** : `ticket_proposition_ia_recue`, `_appliquee`, `_ecartee`, `_titre_retabli` ; codes et noms de champs, jamais le titre.

États (diagramme BPMN 2.0 : [processus/tickets-proposition-ia-etats.drawio](processus/tickets-proposition-ia-etats.drawio)) :

```mermaid
stateDiagram-v2
    [*] --> a_verifier : proposition reçue
    [*] --> indisponible : IA sans réponse
    indisponible --> a_verifier : proposition reçue ensuite
    a_verifier --> a_verifier : nouvelle réception
    a_verifier --> appliquee : Appliquer
    a_verifier --> ecartee : Écarter
```
