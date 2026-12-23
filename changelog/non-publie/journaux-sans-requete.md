### Sécurité

- **Journaux des conteneurs sans chaîne de requête** : le journal d'accès de l'API ne garde plus que la méthode, le chemin et le statut, pour toutes les routes. Pour le retour de connexion Microsoft 365, le journal d'erreurs de Nginx, qui recopie la requête entière, est coupé ; le journal d'accès montre toujours le statut (`502` si l'API est arrêtée). Les erreurs des autres routes restent journalisées. Test : `tests/proxy_confiance_check.sh` (pile réelle, API arrêtée comprise). RGPD : aucune donnée nouvelle, moins de données dans les journaux.
