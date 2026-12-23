### Modifié

- **Flux n8n à IA locale : une proposition à vérifier au lieu d'une note interne - lot 16c (T2)** :
  - `docs/TICKETS-EMAIL-IA-N8N.json` envoie la proposition par `PUT /v1/tickets/{reference}/proposition`, et `indisponible` quand l'IA ne répond pas. Rien n'est soumis à l'IA pour un mail regroupé ou suspect.
  - **Droits réduits** : le jeton passe de `tickets_ecriture` + `tickets_interne` à `tickets_creation` + `tickets_proposition`. Ordre : mettre à jour Kikan, créer ce jeton (même système `mail_bridge`), importer le flux, révoquer l'ancien jeton. Rejouer un mail déjà créé est alors noté au bilan « à vérifier dans Kikan » (`403`) au lieu de `inchange`. Une proposition non envoyée est aussi au bilan.
  - **RGPD** : aucune donnée nouvelle ; l'IA locale reçoit moins de mails qu'avant. La proposition suit les règles du lot 16a.
