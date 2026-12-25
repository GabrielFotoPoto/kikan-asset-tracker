### Corrigé

- Formulaires : sur un 503 d'enregistrement (journal d'audit indisponible), la saisie n'est plus perdue. Les rôles de délégation et les adresses IP des jetons, ainsi que la référence SMSI et la période choisie dans Accès et Paramètres > Revue, sont conservés dans la confirmation en cours et reproposés avec le message d'erreur ; un 409 de valeur modifiée, un 403 ou un 404 gardent leur comportement existant, et rien n'est conservé hors de cette confirmation (changement d'élément ou annulation). Le secret d'un jeton créé n'est jamais conservé.
