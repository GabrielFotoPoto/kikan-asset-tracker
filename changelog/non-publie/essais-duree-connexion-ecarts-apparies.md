### Modifié

- Essai `echecs_connexion_check` : la comparaison de durée entre compte existant et inconnu utilise la médiane des écarts par paire (15 paires visées, 9 au moins, bornées par le temps dans le cas au-delà du plafond ; ordre alterné équilibré dans chaque paire) ; la limite de 0,5 s et les contrôles de statut 401 restent inchangés. Essais seulement, aucun code applicatif.
