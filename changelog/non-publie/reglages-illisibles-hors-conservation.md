### Corrigé

- **Réglages GLPI et rappels illisibles** : l'entité Kikan de GLPI enregistrée avec une valeur illisible (`²`) est traitée comme non réglée sans erreur 500 à la lecture de la configuration ; une entité valide garde son effet. Les périodicités des rappels de non-restitution et de purge RGPD (`rappel_nonrestit_sem`, `rappel_purge_sem`) lisent désormais la valeur avec la lecture numérique partagée : un nombre géant ou hors bornes retombe sur la valeur par défaut au lieu de faire échouer l'aperçu des mails, une valeur valide restant inchangée.
