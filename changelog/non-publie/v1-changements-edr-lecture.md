### Ajouté

- API `/v1` (contrat 1.100.0) : `GET /v1/edr/changements` liste en lecture seule les changements proposés par l'EDR, les mêmes qu'à l'écran, paginés, avec les nombres par genre et par catégorie. Droit existant `edr_lecture` (jeton outil, portée globale) : un jeton qui le détient déjà lit désormais aussi cette liste. Accepter, ignorer et reporter restent à l'écran.
  - RGPD - donnée : nom d'hôte (celui d'un mobile peut contenir un nom de personne), numéro de série, système, identifiant interne du matériel. Aucun dernier utilisateur ni unité d'organisation.
  - Finalité : suivre le parc informatique depuis un outil du service informatique.
  - Qui la voit : le porteur d'un jeton outil créé par l'informatique avec le droit `edr_lecture` et une portée globale ; les jetons assistant sont refusés.
  - Conservation : rien de nouveau n'est stocké par Kikan (calcul à la demande) ; la trace de lecture suit la conservation du journal et ne cite aucune machine.
  - Effacement : inchangé (données EDR et fiches matériel) ; une copie faite par l'outil lecteur relève de cet outil.
