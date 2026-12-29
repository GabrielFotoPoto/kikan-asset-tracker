### Corrigé

- CI, job `Tests unitaires du backend (pytest)` : limite portée de 10 à 20 minutes pour laisser la suite unitaire (8 à 10 minutes sur un runner lent) et l'étape veraPDF aller au bout ; un test bloqué reste coupé par la limite. Aucune autre modification du workflow.
