### Ajouté

- **Tickets de correctif de sécurité - Étape 4 : appareils, groupe pilote, déploiement général (T2, migration `0052`, contrat `/v1` 1.59.0)** :
  - Carte *Appareils concernés* (informatique, français et anglais) : ajout par type, marque ou modèle, identifiants collés ou ligne libre ; groupe pilote ; résultat par appareil ; déploiement général avec échecs et confirmation du nombre annoncé.
  - Routes d'écran et `/v1` ; `rh`, `lecture` et salarié reçoivent `404` ; les jetons assistant ne peuvent que lire.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : matériel ou ligne libre, pilote, résultat, date, compte du technicien ; aucun nom de salarié. 2. *Pourquoi* : suivre et prouver le déploiement. 3. *Qui la voit* : rôle `informatique` et jetons `correctifs_lecture`. 4. *Combien de temps* : durée du ticket. 5. *Effacement* : retrait de ligne ; à l'anonymisation, lignes et outil supprimés, seuls des nombres restent.
  - Supprimer plusieurs matériels pendant un déploiement général ou une anonymisation, ou annuler un import pendant un ajout d'appareils, ne provoque plus d'interblocage (erreur 500), y compris quand le matériel est aussi celui du ticket.
  - À l'écran : boutons inactifs pendant l'envoi ; date du déploiement proposée du jour d'ouverture du ticket à aujourd'hui (jours de Paris).
