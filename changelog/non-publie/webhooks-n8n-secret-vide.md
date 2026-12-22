### Sécurité
- **Récepteur n8n d'exemple des webhooks (T1)** : `docs/WEBHOOKS-N8N.json` refuse désormais tout envoi (`401`) quand le secret est absent, vide ou de moins de 32 caractères, comme Kikan côté émetteur. **Si vous avez importé ce flux, réimportez-le** ou reportez la ligne dans le nœud « Verifier la signature ».
