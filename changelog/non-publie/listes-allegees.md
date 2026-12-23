### Modifié

- **Listes Matériel et Salariés allégées.** `GET /assets` et `GET /users` ne lisent en base que les colonnes renvoyées au rôle, nommées une à une. `GET /assets` n'envoie plus `cree_le` ni `maj_le` ; `GET /users` n'envoie plus au rôle informatique l'e-mail, l'acronyme, le compteur de documents ni les dates techniques (comme pour les RH). Le panneau d'un salarié lit l'e-mail et l'acronyme dans sa fiche à l'ouverture et signale un échec de lecture. Contrat `/v1` et périmètre inchangés. Un script interne qui lisait ces champs dans ces deux listes doit lire la fiche (`GET /users/{id}`, `GET /assets/{id}`).
  - Mesure du temps serveur : `GET /assets` -16 %, `GET /users` -17 %.
  - RGPD - quelle donnée : aucune nouvelle ; les listes envoient moins de données (e-mail et acronyme des salariés, dates techniques).
  - Pourquoi : minimisation, ces champs n'étaient affichés que salarié par salarié.
  - Qui la voit : inchangé (informatique ; rh dans sa fiche de modification), un salarié à la fois.
  - Combien de temps : conservation inchangée.
  - Comment l'effacer : inchangé (purge RGPD des salariés sortis, suppression par l'informatique).
