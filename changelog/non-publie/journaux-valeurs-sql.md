### Sécurité

- **Erreurs de base de données sans la valeur refusée dans les journaux de l'API** : le message de PostgreSQL est remplacé par le type d'erreur, le SQLSTATE et le nom de la contrainte. Le journal d'erreurs de Nginx est aussi coupé pour les listes `/v1` des besoins et des remises, comme pour les salariés. Tests : `tests/journaux_sql_check.py`, `tests/proxy_confiance_check.sh`. RGPD : aucune donnée nouvelle, moins de données dans les journaux.
