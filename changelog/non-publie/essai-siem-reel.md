### Corrigé

- Tests de l'export SIEM : deux courses entre le test et le fil d'export supprimées. La position d'export est posée avant le démarrage (sinon le fil pouvait lire un journal encore sans origine et attendre 30 s), et les compteurs, mis à jour après le curseur, sont attendus explicitement. Aucun changement du produit ni des valeurs attendues.
