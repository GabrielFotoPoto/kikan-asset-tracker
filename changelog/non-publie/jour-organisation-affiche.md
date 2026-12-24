### Corrigé

- **Dates affichées au jour de l'organisation (T1)** : entre minuit et 1 h ou 2 h à Paris, la date de version d'une charte déposée et la date du dernier report d'échéance étaient celles de la veille (jour UTC). Elles suivent maintenant `KIKAN_TIMEZONE`. La date de version déjà enregistrée des chartes existantes n'est pas réécrite. Contrat `/v1` inchangé, aucune migration.
