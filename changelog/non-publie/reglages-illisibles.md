### Corrigé

- **Réglages numériques illisibles** : la lecture d'un réglage passe par une seule fonction partagée ; une valeur corrompue (`²`, texte, vide, négative ou géante) ne provoque plus d'erreur 500. Pour les durées de conservation (salariés sortis, délai de grâce, journal d'audit, tickets clos, dossiers de violation, statistiques, VM), une valeur illisible ou hors bornes applique la conservation la plus longue permise (0, illimitée, pour le journal d'audit) afin de ne pas purger trop tôt ; les autres réglages gardent leur valeur d'installation. Les valeurs valides restent inchangées.
