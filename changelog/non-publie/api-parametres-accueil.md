### Ajouté
- **API /v1 : durée des sortis récents de la page d'accueil** (`GET` et `PUT /v1/parametres/accueil`, contrat `1.70.0`) : lecture avec `parametrage_lecture`, écriture avec `parametrage_ecriture` (informatique, portée globale, jeton assistant sous validation humaine), 7 à 365 jours, 90 par défaut, refus `422` hors bornes.
