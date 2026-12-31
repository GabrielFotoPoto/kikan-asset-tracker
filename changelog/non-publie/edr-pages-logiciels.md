### Corrigé

- **Source EDR (inventaires volumineux)** :
  - La taille de page de lecture API des logiciels passe de 1 000 à 500 éléments et le plafond de pages par chemin de 200 à 400 (`backend/app/edr_connecteur_oauth_curseur.py`), afin d'éviter qu'une réponse dépasse la limite de 5 Mo tout en conservant le plafond global de 200 000 logiciels.
  - Les plafonds par machine `max_cves_par_machine` et `max_logiciels_par_machine` deviennent réglables (défaut 10 000, bornes 2 000 à 50 000, sans migration) dans les réglages EDR à l'écran et via `GET/PUT /v1/edr/reglages` (contrat `/v1` `1.90.0`), appliqués au connecteur API comme à l'import CSV, avec un message d'erreur indiquant le plafond atteint, sa valeur et où l'augmenter (sans nom ni identifiant de machine).
  - Documentation d'installation complétée sur la protection et la révocation du secret API lorsque la solution ne permet pas de restreindre les droits du compte (`docs/INSTALLATION.md`).
