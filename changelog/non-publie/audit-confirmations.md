### Sécurité

- **Assistants : la trace est écrite avec l'action (T2)** :
  - Valider une carte ou ouvrir une délégation : la trace est écrite avec l'action. Journal occupé plus de 2 secondes (10 pour un import) : réponse 503 « réessayez », rien n'est enregistré, la carte reste à valider.
  - Proposer, refuser, signaler, terminer une délégation et essayer un service externe aboutissent même journal occupé : leur trace est enregistrée avec l'action et rejoint le journal environ une seconde après, à sa date.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : celles des entrées de journal existantes, rien de plus. 2. *Pourquoi* : garder la trace de ce qu'un assistant fait faire. 3. *Qui la voit* : comme le journal ; une ligne en file n'est lisible que des administrateurs de la base. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : au versement, puis purge du journal.
