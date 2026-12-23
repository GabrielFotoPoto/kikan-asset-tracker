### Sécurité

- **Journal d'audit : les échecs de connexion ne peuvent plus le remplir** :
  - Les échecs de connexion et de retour Microsoft 365 sont détaillés jusqu'à 60 par minute et par adresse, 120 toutes adresses confondues (par instance de l'API). Au-delà, ils sont comptés : une entrée `connexion_echecs_total` donne leur nombre et la durée, même si l'attaque s'arrête ou si l'API est arrêtée proprement.
  - Le premier échec de chaque compte existant reste détaillé, sans différence de réponse ni de durée avec un compte inconnu. Un compte LDAP est reconnu aussi par son identifiant d'annuaire. Une connexion réussie est toujours tracée. Un arrêt brutal de l'API perd ce qui n'est pas encore écrit : le total de la minute en cours et les premiers échecs de compte en attente.
  - **À faire si un SIEM compte les `login_echec`** : ajouter `connexion_echecs_total` à la règle (le nombre est dans `target`).
  - **RGPD (5 questions)** : 1. *Quelle donnée* : un nombre d'échecs par action et une durée, sans adresse IP ni identifiant ; moins d'adresses IP conservées qu'avant. 2. *Pourquoi* : garder une attaque visible sans remplir le journal. 3. *Qui la voit* : rôle `informatique`, jetons qui lisent le journal et SIEM s'il est activé. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : purge du journal.
