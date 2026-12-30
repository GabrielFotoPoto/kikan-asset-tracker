### Ajouté
- Connecteur API EDR en lecture seule (lot E4a, backend, contrats `/v1` `1.88.0` et documentation, désactivé par défaut) :
  - Moteur générique (`backend/app/edr_sync.py`) et adaptateur isolé (`backend/app/edr_connecteur_oauth_curseur.py`) avec liste blanche stricte de 4 chemins en lecture seule, secret lié à l'hôte (`KIKAN_EDR_HOTE_AUTORISE`), garde `netguard` épinglé (`KIKAN_EDR_RESEAU_PRIVE` refusé par défaut), HTTPS vérifié sans redirection ni proxy, rejet des réponses compressées, plafond 5 Mo, 360 req/min, durée réglable 1 à 15 min, verrou hors-pool `4_100_882`, exécution asynchrone (HTTP 202) et passage planifié en dernier dans `reminders._loop`.
  - Protection contre les chutes ou réponses vides (`a_confirmer`, confirmation manuelle requise), modules `lire_cves` et `lire_logiciels` réglables indépendamment (`non_lue` si désactivé, échec complet nommant la partie sur 403), isolation par mode actif dans `edr_propositions.py` (CSV et API coexistent sans suppression au changement de mode).
  - RGPD :
    - Donnée : identifiants techniques de machines (`id_edr`, `nom_hote`, `numero_serie`, `uuid_materiel`, `os_nom`), CVE et logiciels/versions ; aucun utilisateur connecté, IP, MAC, alerte ni secret en base ou journaux.
    - Finalité : rapprocher le parc des avis CERT-FR (gestion des vulnérabilités, ISO 27001 A.8.8).
    - Qui la voit : rôle `informatique` uniquement (404 neutre hors droits) et jetons `/v1` globaux dédiés (`edr_lecture` / `edr_ecriture`, état et lancement seulement, modification d'adresse API exclue de `/v1`).
    - Conservation : 30 jours par défaut après disparition (réglable de 7 à 365 jours).
    - Effacement : purge automatique planifiée (`edr_socle.purger_disparues`) et suppression en cascade de la source.
