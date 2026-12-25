### Corrigé

- **Réglages GLPI et rappels illisibles** : l'entité Kikan de GLPI enregistrée avec une valeur illisible (`²`) est traitée comme non réglée sans erreur 500 à la lecture de la configuration ; une entité valide garde son effet. Les périodicités des rappels de non-restitution et de purge RGPD (`rappel_nonrestit_sem`, `rappel_purge_sem`) lisent désormais la valeur avec la lecture numérique partagée : un nombre illisible ou géant prend la valeur par défaut, un nombre lisible hors bornes prend la borne la plus proche (`0` donne 1, `99` donne 12) ; une valeur valide reste inchangée.
