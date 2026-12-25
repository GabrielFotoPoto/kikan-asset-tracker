### Sécurité

- **Sécurité des tickets, purges en base et suppression de pièce jointe : la trace est écrite avec l'action (T2)** :
  - Qualifier le niveau de sécurité d'un ticket, modifier son dossier de sécurité, effacer une suspicion (écran, changement de nature, qualification), purger les tickets clos, violations ou statistiques, et supprimer une pièce jointe à l'écran : journal d'audit occupé plus de 2 secondes, réponse 503 « réessayez », rien n'est modifié ni supprimé et aucun e-mail d'alerte ne part.
  - Validation d'une demande assistant de qualification ou de dossier de sécurité : les traces métier sont retenues et scellées avec le clic, aucune trace en cas de refus par la base.
  - Création et effacement de suspicion par `/v1` (`PUT /v1/tickets/{id_externe}`) : le geste aboutit même journal occupé, sa trace attend en file dans la transaction puis est versée une seule fois.
  - Purges périodiques des machines virtuelles disparues et des demandes de poste : scellées dans leur transaction ; journal occupé, rien n'est supprimé et la suite du cycle (chartes, e-mails) s'exécute.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : aucune nouvelle ; l'auteur, l'action, la cible et les métadonnées déjà notées au journal. 2. *Pourquoi* : aucune de ces actions ne doit réussir sans trace, ni tracer une action refusée. 3. *Qui la voit* : comme le journal. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : purge du journal.
