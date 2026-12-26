### Ajouté

- **Un assistant propose les appareils d'un correctif, sous carte de confirmation (#756, T2)** :
  - Nouveau droit `correctifs_appareils_ecriture`, réservé aux jetons assistant (informatique). `correctifs_ecriture` seul ne suffit pas et les jetons outil sont inchangés. Contrat `/v1` 1.71.0.
  - Ajout d'appareils (une carte par lot, 500 au plus) et mise à jour d'une ligne (une carte par appareil). Retrait, déploiement général, actualisation et avis restent interdits à un assistant.
  - La carte, rendue par Kikan, montre les états en clair, les appareils restants dans le périmètre et l'échéance inchangée. La simulation répond `202` ; rien n'est écrit avant le clic ; la personne qui valide est le technicien.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : identifiants techniques de matériels, ligne libre, cause, action et motif saisis (sans nom de salarié par contrat), empreinte de la situation. 2. *Pourquoi* : faire relire une personne avant de modifier une liste sensible d'appareils à corriger. 3. *Qui la voit* : la seule personne qui a délégué. 4. *Combien de temps* : 5 minutes au plus, puis le contenu est effacé ; après validation, la durée du ticket. 5. *Effacement* : au clic, au refus, à l'expiration, au passage en ticket de sécurité, à l'anonymisation du ticket, puis avec la purge des tickets clos.
