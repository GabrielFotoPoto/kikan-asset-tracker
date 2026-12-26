### Corrigé

- Suppression d'un salarié (écran, API, annulation d'un import) : ses lignes de revue des accès (matricule compris) sont effacées avec lui, comme à la purge RGPD.
- Purge RGPD : les lignes de revue restées sans salarié sont effacées ; leur nombre figure dans l'aperçu (`GET /rgpd/purge-preview`) et dans la trace.
  - RGPD : aucune donnée nouvelle ; effacement des lignes de revue d'un salarié supprimé.
