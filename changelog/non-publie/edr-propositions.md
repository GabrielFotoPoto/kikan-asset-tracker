### Ajouté
- Propositions EDR sur les tickets de correctif (lot E3a, cote serveur) : le moteur rapproche les machines EDR de l'inventaire complet et des avis CERT-FR (passe CVE complete sans plafond bas, puis passe logiciels protegee contre les avis volumineux), filtre les resultats selon la portee d'entite du compte et signale toute source EDR trop ancienne.
- Deux routes internes reservees a l'informatique permettent de consulter les propositions paginées (avec trace scellee obligatoire) et d'ajouter en statut a faire uniquement les machines cochees, sans jamais modifier automatiquement un appareil deja suivi.
- Aucune nouvelle table ni donnee personnelle ajoutee (reutilisation des donnees EDR existantes et trace d'audit limitee a la reference du ticket et aux compteurs).
