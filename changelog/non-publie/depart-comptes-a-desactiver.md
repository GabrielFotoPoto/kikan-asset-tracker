### Sécurité

- **« Mot de passe oublié » réservé au portail salarié (T2)** :
  - **Changement de comportement** : les comptes `informatique`, `rh` et `lecture` ne reçoivent plus de lien, et un lien de ce type déjà envoyé est refusé. La réponse est la même que pour un identifiant inconnu. L'informatique réinitialise leur mot de passe dans **Comptes** ; `python -m app.reset_admin` reste disponible sur le serveur. La connexion par mot de passe ne change pas.
  - **Conseil** : garder au moins deux comptes `informatique` locaux, pour que l'un puisse réinitialiser l'autre.
  - La réponse à une demande prend au moins 250 ms.
  - Aucune migration, réponses `/v1` inchangées.
- **Départ d'un salarié qui a un compte Kikan** : en haut de **Sorties**, l'informatique seule voit les comptes `informatique`, `rh` ou `lecture` encore actifs dont l'adresse est celle d'une fiche en départ (information, avec la date) ou, la date atteinte ou le salarié sorti, en avertissement. Un départ ne désactive et ne modifie aucun de ces comptes.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : aucune donnée nouvelle ; identifiant et rôle du compte rapprochés du nom et de la date de sortie de la fiche. 2. *Pourquoi* : désactiver les comptes des personnes parties. 3. *Qui la voit* : le rôle `informatique`. 4. *Combien de temps* : calculé à l'affichage, rien n'est conservé. 5. *Comment l'effacer* : rien à effacer.
