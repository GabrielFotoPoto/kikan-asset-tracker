### Corrige

- **Tests SIEM mTLS** : suppression de la course entre l'incrementation du compteur d'echecs et l'emission du journal hors verrou dans `_verifier_echec` (`backend/tests/test_siem_mtls.py`).
