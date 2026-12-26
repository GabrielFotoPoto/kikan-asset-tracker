### Corrigé

- **Focus du titre des listes** : Matériel (suppression d'une fiche, suppression en lot), Entités (suppression) et Renouvellements (report d'échéance) reprennent le focus sur le titre de la liste après le rechargement, même en échec, via le hook partagé `useRepriseFocusListe` également utilisé par la liste des salariés. La création de remise gardait déjà le focus sur son déclencheur et reste inchangée.
