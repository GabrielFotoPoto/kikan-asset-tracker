### Ajouté

- **Proposition de l'IA locale sur un ticket venu d'un mail - lot 16a, serveur seul (T2, migration `0053`, contrat `/v1` 1.60.0)** :
  - `PUT /v1/tickets/{reference}/proposition` (droit `tickets_proposition`, jeton outil, sur ses propres tickets) ; routes d'écran pour appliquer, écarter et rétablir l'ancien titre (informatique seule, `404` pour les autres). Une proposition ne change rien sans geste humain ; Kikan n'appelle jamais l'IA. La carte à l'écran et le flux n8n viendront avec les lots 16b et 16c.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : nature, criticité, titre proposé (peut reprendre un nom venu du mail), modèle, ancien titre, compte ayant décidé. 2. *Pourquoi* : qualifier plus vite et savoir qui a appliqué. 3. *Qui la voit* : rôle `informatique`. 4. *Combien de temps* : comme le ticket. 5. *Effacement* : l'anonymisation du ticket supprime la ligne. Aucun texte proposé dans le journal.
