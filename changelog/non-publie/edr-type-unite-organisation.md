### Ajouté
- Suivi EDR (étape 6/10, C28) : proposition automatique du type de matériel d'après l'unité d'organisation (OU) vue par l'API EDR (`agent.active_directory.machine.ou`), avec correspondance exacte ou parente (règle la plus précise prioritaire, virgule échappée `\,` en DN prise en charge), préremplissage modifiable dans « Changements EDR » et bilan à 3 compteurs (`ou_avec_unite`, `ou_reconnues`, `ou_sans_unite`) sans aucun libellé d'OU.
  - API `/v1` (`1.99.0`) : champ `correspondance_ou` sur `GET/PUT /v1/edr/reglages` (avec `?dry_run=true`) et compteurs `ou_avec_unite`, `ou_reconnues`, `ou_sans_unite` sur `GET /v1/edr/api/etat`.
  - RGPD (5 questions) :
    - Donnée : `edr_machines.type_propose_id` (identifiant de type de matériel Kikan, aucune donnée personnelle ; aucune OU de machine n'est enregistrée en base ni journalisée), règles `(ou, type_id)` dans `app_settings` (`edr_correspondance_ou`, mention à l'écran de ne saisir aucun nom de personne), trois compteurs numériques dans `app_settings` (`edr_api_etat`).
    - Finalité : préremplir le type de matériel dans « Changements EDR » et vérifier que les règles reconnaissent les machines sans exposer d'OU.
    - Accès : rôle `informatique` uniquement (et jeton outil global `/v1` muni de `edr_lecture` / `edr_ecriture`).
    - Conservation : `type_propose_id` suit la durée de vie de `edr_machines` (`conservation_jours`, 30 jours par défaut après disparition) ; les règles restent tant que l'informatique les conserve ; les 3 compteurs sont écrasés à chaque lecture réussie.
    - Effacement : tout changement de `correspondance_ou` remet immédiatement `type_propose_id` à `NULL` sur toutes les machines ; la purge ou suppression de source efface `edr_machines` ; supprimer un type déclenche `ON DELETE SET NULL`.
