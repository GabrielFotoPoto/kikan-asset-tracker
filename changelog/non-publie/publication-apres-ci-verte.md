### Sécurité
- **Publication après CI verte (T1)** : `release.yml` ne construit ni ne publie rien tant que la CI du commit étiqueté n'est pas verte sur `main` (`scripts/ci_verte.py` : absente, en cours, rouge, annulée ou ignorée = refus), et chaque job n'a plus que les droits dont il a besoin.
