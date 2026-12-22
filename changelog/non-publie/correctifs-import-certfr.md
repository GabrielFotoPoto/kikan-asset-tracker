### Ajouté

- **Ticket de correctif créé depuis un avis CERT-FR.** L'informatique saisit une référence ou un lien, voit l'aperçu, puis crée le ticket ; la copie de l'avis reste sur le ticket et *Actualiser* n'applique les différences qu'après accord. La fiche du correctif gagne le champ *Exploitation* (exploitation active : importance « Critique » proposée, jamais imposée). L'import est **désactivé par défaut** (*Paramétrage > Support*), l'adresse du CERT-FR est réglable et testable. Contrat `/v1` 1.54.0 : aperçu, création idempotente et actualisation. Migration `0051`.
  - RGPD - quelle donnée : référence, lien et copie d'un avis public, date de copie, niveau d'exploitation ; aucune donnée personnelle nouvelle.
  - Pourquoi : traiter le correctif avec le contenu de l'avis.
  - Qui la voit : informatique ; jetons `correctifs_lecture` (masqué sur un ticket de sécurité).
  - Combien de temps : comme le ticket.
  - Comment l'effacer : anonymisation du ticket.

### Sécurité

- Lecture des avis, des alertes et des flux du CERT-FR durcie.
