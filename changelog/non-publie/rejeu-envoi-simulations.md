### Corrigé

- **Envoi d’un fichier (pièce jointe, import, document)** quand la session vient d’être prolongée : l’envoi est rejoué une fois au lieu de renvoyer à la connexion, sans double dépôt.
- **Simulations `/v1` simultanées d’une même demande** : une seule validation est créée et chaque appel reçoit une réponse normale.
