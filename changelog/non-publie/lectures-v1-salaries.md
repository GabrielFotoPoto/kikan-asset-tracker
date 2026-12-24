### Sécurité

- **Lectures de salariés par `/v1` tracées (T2, contrat `/v1` 1.65.0)** :
  - Liste, fiche, parcours d'arrivée et de départ, matériel détenu et recherche : une entrée de journal par appel, avec l'adresse IP, écrite avant l'envoi de la réponse. Journal occupé, elle passe par la file d'attente ; ni journal ni file, réponse `503` avec `Retry-After` et aucune donnée.
  - Contrôle en CI : une nouvelle lecture `/v1` ni tracée, ni déclarée sans trace, ni inscrite à un lot fait échouer la suite.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : nom et identifiant du jeton, adresse IP, compte délégant, identifiants internes des salariés lus, nombre d'éléments, présence d'un filtre ; jamais de nom, matricule, e-mail ni terme cherché. 2. *Pourquoi* : savoir qui a consulté quoi et détecter un abus. 3. *Qui la voit* : le rôle informatique ; `GET /v1/audit` sans adresse ni détail ; SIEM sans détail. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : purge du journal.
