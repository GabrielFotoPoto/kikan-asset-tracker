### Sécurité

- Contrôle gitleaks : les sept empreintes des résultats de l'historique sur des données d'essai (règle `generic-api-key`, tests proxy, n8n, webhooks, anti-flood et sécurité) sont déclarées dans `.gitleaksignore` avec leur motif ; aucune valeur n'est recopiée et la détection reste active sur le reste du dépôt et de l'historique.
