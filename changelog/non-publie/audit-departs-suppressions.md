### Sécurité

- **Départs et suppressions : la trace est écrite avec l'action (T2)** :
  - Déclarer ou clôturer un départ, constater une non-restitution : le geste aboutit même journal occupé, sa trace rejoint le journal ensuite, à sa date. La coupure du compte portail a désormais sa propre trace.
  - Supprimer des salariés, des matériels ou des applications : journal occupé plus de 2 secondes, réponse 503 « réessayez » et rien n'est supprimé.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : l'auteur, l'action et l'identifiant interne visé (le nom de l'application supprimée), sans donnée de salarié. 2. *Pourquoi* : savoir qui a déclaré un départ ou supprimé un élément. 3. *Qui la voit* : comme le journal ; une ligne en file n'est lisible que des administrateurs de la base. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : au versement, puis purge du journal.
  - Deux suppressions simultanées du même matériel ou de la même application ne laissent qu'une trace.
