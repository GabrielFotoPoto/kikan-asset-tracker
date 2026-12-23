### Sécurité

- **Comptes du portail : une adresse changée est à confirmer par l'informatique (T2)** :
  - **Changement de comportement** : « Mot de passe oublié » n'envoie un lien que si l'adresse de la fiche est celle que l'informatique a enregistrée sur le compte. Après un changement (écran, import, API, GLPI), aucun lien tant que l'informatique n'a pas confirmé. À la mise à jour, les comptes dont les deux adresses diffèrent sont à confirmer.
  - Confirmation : `PUT /auth/accounts/{id}` avec `adresse_confirmee` (l'adresse vue dans **Comptes**), réservée au rôle `informatique` ; 422 si la fiche a changé entre-temps. Les liens en cours du compte sont supprimés et l'action est tracée, sans l'adresse.
  - Écran **Comptes** (informatique) : pastille *Adresse à confirmer* dans la liste et la fiche du compte, bouton **Confirmer cette adresse** avec demande de confirmation ; l'adresse d'un compte du portail n'est pas modifiable.
  - Les comptes affichent l'adresse de la fiche et `adresse_a_confirmer` ; une valeur différente envoyée dans `email` est refusée (422).
  - Une connexion Microsoft 365 ou Active Directory ne modifie plus l'adresse d'un compte du portail.
  - Aucune migration.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : aucune donnée nouvelle ; l'adresse e-mail confirmée reste sur le compte. 2. *Pourquoi* : écrire à la bonne personne. 3. *Qui la voit* : le rôle `informatique` et l'intéressé, comme avant. 4. *Combien de temps* : comme le compte. 5. *Comment l'effacer* : avec la fiche et le compte, par les mécanismes existants.
