### Ajouté
- Veille du CERT-FR : trois durées réglables (*Paramétrage > Support*, `PUT /parametres/tickets` et `PUT /v1/parametres/tickets`, contrat `1.68.0`). Intervalle entre deux lectures (6 h par défaut, 1 à 24 h), signalement sur l'accueil d'une veille sans lecture (48 h, 24 à 168 h, supérieur à l'intervalle), conservation des avis traités (90 jours, 30 à 365). Sans réglage saisi, rien ne change. Réduire la conservation demande confirmation à l'écran : les avis traités plus anciens sont effacés à la purge suivante. Par `/v1` : allonger seulement. L'audit garde l'ancienne et la nouvelle valeur.
  - Donnée : aucune nouvelle ; la conservation porte sur les avis traités, qui gardent le compte ayant décidé.
  - Finalité : laisser chaque organisation adapter la durée à sa politique de conservation.
  - Qui la voit : inchangé (rôle `informatique` ; `/v1` sans le compte).
  - Conservation : 90 jours après la décision par défaut, de 30 à 365 jours.
  - Effacement : purge automatique ; compte supprimé, référence mise à vide.
