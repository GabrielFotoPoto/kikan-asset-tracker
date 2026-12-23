### Sécurité
- **Analyse Trivy étendue à l'image web (T1)** : la CI analyse aussi `kikan-web`, comme les images `api`, `converter` et `backup`, à titre informatif (elle ne bloque pas).
- **Conseil avant la montée de version** : lancer `docker compose --profile restore run --rm restore verify` une fois avant de mettre à jour (`docs/SAUVEGARDE.md`, « Vérifications »). La vérification devient plus stricte : une anomalie doit être vue avant la mise à jour, pas pendant. Les contrôles ajoutés par cette version ne s'appliquent qu'avec le nouvel outil.
