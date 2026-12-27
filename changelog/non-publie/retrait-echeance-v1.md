### Ajoute

- API `/v1` (contrat `1.85.0`, issue #758 ligne 5) : un assistant informatique peut proposer le retrait de l'echeance de renouvellement d'un materiel via `POST /v1/assets/{id_externe}/report-echeance` avec `echeance: null` et un `motif` obligatoire, sous carte de validation humaine affichant l'ancienne date, le motif et la mention « Plus de suivi de renouvellement ». L'historique (`EcheanceReport`) conserve l'ancienne date, le motif et l'auteur ; le journal d'audit trace la transition (jamais le motif). Les jetons outil restent refuses en `403`, un champ `echeance` omis ou un motif vide est refuse en `422`.
- Analyse RGPD (5 questions) :
  - Donnee : date d'echeance precedente (null ensuite) et motif libre du retrait (`max 200` caracteres, sans donnee personnelle).
  - Pourquoi : documenter la raison pour laquelle le materiel n'est plus suivi en renouvellement et permettre un retour arriere ou une nouvelle date.
  - Qui la voit : personnel informatique dans le perimetre de l'entite (carte de validation, historique des reports) ; jamais dans le journal d'audit.
  - Combien de temps : duree de conservation de l'historique du materiel (`EcheanceReport`), purgee avec la suppression definitive de la fiche materiel.
  - Comment l'effacer : suppression de la fiche materiel (cascade sur `EcheanceReport`) ou purge de la base selon la politique de conservation.
