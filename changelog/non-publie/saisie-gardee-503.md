### Corrigé

- Formulaires : sur un 503 d'enregistrement (journal d'audit indisponible), la saisie n'est plus perdue. Les rôles de délégation et les adresses IP des jetons, ainsi que la référence SMSI et la période choisie dans Accès et Paramètres > Revue, sont conservés et reproposés dans la même confirmation avec le message d'erreur ; un 409 de valeur modifiée, un 403 ou un 404 gardent leur comportement existant, et un brouillon est oublié à l'annulation ou au changement d'élément. Le secret d'un jeton créé n'est jamais conservé.
