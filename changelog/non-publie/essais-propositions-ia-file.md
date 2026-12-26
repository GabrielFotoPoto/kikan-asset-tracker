### Modifié

- Essai `propositions_ia_check` : la file d'attente d'audit est vidée avant chaque repère du journal, pour qu'une trace encore en file (création de ticket par `/v1`) n'arrive pas après le repère et ne fasse pas échouer l'essai. Essais seulement, aucun code applicatif.
