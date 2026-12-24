### Sécurité

- **Lectures `/v1` déjà tracées : plus de donnée sans trace (T2, contrat `/v1` 1.67.0)** :
  - Documents de remise, pièces jointes, chartes, accès, dossier de sécurité et correctif d'un ticket, fiche matériel, rapports, journal d'audit, revues, RGPD, exploitation, comptes, jetons, entités, simulation d'annulation d'import et aperçus GLPI : la trace est au journal ou en file avant l'envoi, sinon `503` avec `Retry-After` et aucune donnée. Auparavant, une trace impossible laissait partir la réponse.
  - Exception, `GET /v1/audit/integrite` : ni journal ni file, le rapport (sans donnée personnelle) est rendu et l'entrée comptée perdue ; file d'attente illisible, `503`.
  - La trace porte désormais `jeton=<id>` et l'adresse IP ; toujours une seule entrée par appel.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : en plus de ce qui était noté, l'identifiant du jeton et l'adresse IP. 2. *Pourquoi* : savoir qui a consulté quoi et détecter un abus. 3. *Qui la voit* : le rôle informatique ; `GET /v1/audit` sans adresse ni détail ; SIEM sans détail. 4. *Combien de temps* : durée du journal d'audit. 5. *Effacement* : purge du journal.
