### Ajouté

- API `/v1` (contrat 1.102.0) : `GET /v1/edr/changements` liste en lecture seule les changements proposés par l'EDR, calculés comme à l'écran (six genres), paginés, avec les nombres par genre et par catégorie. Nouveau droit dédié `edr_changements_lecture` (jeton outil à portée globale seulement, jamais délégué à un assistant, jamais coché par défaut) : aucun jeton existant ne le reçoit et `edr_lecture` ne donne pas cette liste. Accepter, ignorer et reporter restent à l'écran.
  - RGPD - donnée : nom d'hôte (celui d'un mobile peut contenir un nom de personne), numéro de série, système, identifiant interne du matériel. Aucun dernier utilisateur ni unité d'organisation.
  - Finalité : suivre le parc informatique depuis un outil du service informatique.
  - Qui la voit : le porteur d'un jeton outil créé par l'informatique avec le droit `edr_changements_lecture` et une portée globale ; les jetons assistant sont refusés.
  - Conservation : rien de nouveau n'est stocké par Kikan (calcul à la demande) ; la trace de lecture suit la conservation du journal et ne cite aucune machine.
  - Effacement : inchangé (données EDR et fiches matériel) ; une copie faite par l'outil lecteur relève de cet outil.
