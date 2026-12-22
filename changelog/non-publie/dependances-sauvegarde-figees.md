### Sécurité
- **Dépendances des images de sauvegarde figées et auditées (T1)** : les versions Python de l'image `backup` sont toutes figées dans `backup/requirements.txt`, auditées par `tests/audit_deps.py` en CI et suivies par Dependabot ; l'analyse Trivy (à titre informatif) couvre aussi les images `converter` et `backup`.
