### Sécurité

- **Comptes et jetons : la trace est écrite avec l'action (T2)** :
  - Créer ou modifier un compte, réinitialiser un mot de passe, lier ou délier Microsoft 365, créer un compte du portail, créer ou modifier un jeton : la trace est écrite avec l'action. Journal occupé plus de 2 secondes : réponse 503 « réessayez », rien n'est enregistré.
  - Mot de passe oublié, changement de son propre mot de passe, réinitialisation en console, révocation d'un jeton et désactivation seule d'un compte aboutissent même journal occupé : leur trace est enregistrée avec l'action et rejoint le journal environ une seconde après, à sa date.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : celles des entrées de journal existantes, rien de plus. 2. *Pourquoi* : garder la trace des actions sur les comptes et les jetons. 3. *Qui la voit* : comme le journal ; une ligne en file n'est lisible que des administrateurs de la base. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : au versement, puis purge du journal.
