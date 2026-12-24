### Corrigé

- **Droits relus après une attente** : départ, restitution, clôture de départ, constat de non-restitution, attribution d’un accès, saisie d’un besoin (écran et `/v1`) et création d’une remise répondent « introuvable » et n’écrivent rien si la fiche est sortie du périmètre du compte, ou a été supprimée, pendant que la demande attendait.
- **Fiche hors périmètre par `/v1`** : déclarer ou clôturer un départ et corriger une fiche répondent « introuvable » sans attendre qu’une autre écriture libère la fiche, comme pour un identifiant inconnu.
