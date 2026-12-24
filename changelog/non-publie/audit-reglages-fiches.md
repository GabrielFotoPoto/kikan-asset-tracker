### Sécurité

- **Réglages, entités et fiches : la trace est écrite avec l'action (T2)** :
  - Réglages (Microsoft 365, annuaire, GLPI, messagerie, tickets, rétention), entités, et correction de l'entité, de l'e-mail ou du matricule d'une fiche : journal occupé plus de 2 secondes, réponse 503 « réessayez » et rien n'est modifié.
  - Une première connexion Microsoft 365 reste possible journal occupé : sa trace rejoint le journal ensuite, à sa date.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : celles des entrées de journal existantes ; le détail nomme les champs modifiés, jamais un secret ni un mot de passe. 2. *Pourquoi* : savoir qui a changé un réglage ou un rattachement. 3. *Qui la voit* : comme le journal ; une ligne en file n'est lisible que des administrateurs de la base. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : purge du journal.
