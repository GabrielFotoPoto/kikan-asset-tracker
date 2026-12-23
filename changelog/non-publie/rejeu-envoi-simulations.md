### Corrigé

- **Envoi d’un fichier (pièce jointe, import, document) et téléchargement** quand la session vient d’être prolongée : la requête est rejouée une fois au lieu de renvoyer à la connexion, sans double dépôt.
- **Simulations `/v1` simultanées d’une même demande** : quand la seconde est reçue avant l’enregistrement de la première, une seule validation est créée et chaque appel reçoit une réponse normale.
