### Corrigé

- Import CSV : l'apostrophe que les exports de Kikan ajoutent devant un texte qu'un tableur prendrait pour une formule (`=1+1`, `+33 1 23`, `-5`) est retirée à la lecture ; une autre apostrophe (`'t Hooft`) est gardée. La règle, déjà utilisée pour l'import des machines virtuelles, est désormais commune à tous les imports CSV. Un nouvel export neutralise de nouveau ces valeurs.
  - Limite : une valeur qui commençait vraiment par une apostrophe suivie d'une formule (`'=x`), exportée par le serveur, perd cette apostrophe au réimport.
