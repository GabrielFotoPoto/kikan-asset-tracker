### Sécurité

- **Imports, revues d'accès et accès : la trace est écrite avec l'action (T2)** :
  - Importer un fichier ou depuis GLPI, annuler un import, recevoir un lot d'un connecteur : journal d'audit occupé, réponse 503 et rien n'est enregistré, après jusqu'à 10 secondes d'attente pour un import à l'écran et 2 secondes pour un connecteur `/v1`, qui renvoie alors le même envoi sans doublon.
  - Lancer, décider, clôturer une revue d'accès, confirmer ou retirer un accès, changer une période de revue, attribuer ou retirer un accès à l'écran : journal occupé plus de 2 secondes, réponse 503 « réessayez » et rien n'est changé.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : aucune nouvelle ; l'auteur, l'action, la cible et les compteurs déjà notés au journal. 2. *Pourquoi* : aucune de ces actions ne doit réussir sans trace. 3. *Qui la voit* : comme le journal. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : purge du journal.
