### Ajouté
- **Socle source d'inventaire et de vulnérabilités (EDR, lot E1)** : tables tampons (`edr_sources`, `edr_machines`, `edr_machine_cves`, `edr_machine_logiciels`, migration `0058` avec `downgrade()` complet), réglages globaux bornés (désactivé par défaut, aucun appel réseau, conservation illisible repliée sur `365` jours), moteur pur de normalisation et de rapprochement (machines par série / UUID / nom d'hôte sans choix automatique en cas d'ambiguïté, avis par CVE puis produit/version) et purge planifiée atomique (`edr_purge`, nombres uniquement).
  - *RGPD - Quelle donnée* : identifiants techniques de machines (`id_edr`, `nom_hote`, `numero_serie`, `uuid_materiel`, `os_nom`), CVE et logiciels/versions, dates de vue et de disparition ; ni adresse IP, ni adresse MAC, ni utilisateur connecté.
  - *RGPD - Pourquoi* : préparer le rapprochement entre le parc et les avis CERT-FR (gestion des vulnérabilités, ISO 27001 A.8.8).
  - *RGPD - Qui la voit* : rôle `informatique` uniquement dans les lots suivants (aucune route exposée dans E1).
  - *RGPD - Combien de temps* : `30` jours par défaut après disparition d'une machine (bornes `7` à `365` jours ; valeur illisible = `365` jours).
  - *RGPD - Comment l'effacer* : purge planifiée automatique (trace d'audit scellée dans la même transaction, compteurs seuls) et suppression en cascade par source.
