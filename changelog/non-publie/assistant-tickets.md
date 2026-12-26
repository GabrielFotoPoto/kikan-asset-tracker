### Ajouté

- **Un assistant propose le statut ou un commentaire public d'un ticket, sous carte de confirmation (#743, T2)** :
  - Nouveau droit `tickets_suivi_ecriture`, réservé aux jetons assistant (informatique). `tickets_ecriture` reste interdit aux assistants et inchangé pour les jetons outil. Contrat `/v1` 1.72.0.
  - La carte, rendue par Kikan, montre le ticket, le salarié, le statut ou le texte complet et l'e-mail éventuel. La simulation répond `202` ; rien n'est écrit ni envoyé avant le clic ; la personne qui valide est l'auteur.
  - Note interne, commentaire au nom du salarié et ticket de sécurité sont refusés.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : statut visé, texte du commentaire public (4 000 caractères au plus) et empreinte de la situation ; aucune adresse e-mail dans la demande. 2. *Pourquoi* : faire relire une personne avant d'écrire et de prévenir le salarié. 3. *Qui la voit* : la seule personne qui a délégué. 4. *Combien de temps* : 5 minutes au plus, puis le contenu est effacé ; après validation, la durée du ticket. 5. *Effacement* : au clic, au refus, à l'expiration, à l'anonymisation du ticket, puis avec la purge des tickets clos.
