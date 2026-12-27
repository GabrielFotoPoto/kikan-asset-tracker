### Ajouté

- Paramétrage > Jetons et assistant : durées réglables pour les confirmations d'assistant (`1-60` min, défaut `5`), délégations (`5-240` min, défaut `30`), relecture des délégations finies (`1-60` min, défaut `10`), conservation technique des lignes expirées (`1-168` h, défaut `24`), durée maximale d'un jeton (`1-365` j, défaut `365`) et durée proposée à la création (`1-365` j, défaut `90`, jamais au-dessus de la durée maximale), réservées au rôle `informatique`, avec verrouillage en base, contrôle de cohérence après verrou, trace d'audit scellée et non-rétroactivité sur les objets déjà créés.
  - RGPD (5 questions) :
    1. Donnée : six entiers de configuration globale dans la table `settings` (aucune donnée personnelle).
    2. Finalité : permettre à l'organisation d'adapter la durée de vie des jetons, délégations, confirmations et la rétention technique des lignes expirées à sa politique de sécurité et de conformité.
    3. Qui la voit : lecture et écriture réservées au rôle `informatique` (`GET/PUT /parametres/durees-jetons-assistant`) ; les durées actives de confirmation et délégation sont exposées aux utilisateurs connectés dans `GET /confirmations/durees` pour l'affichage.
    4. Conservation : durée de vie de l'instance (paramètres globaux).
    5. Effacement : remise à défaut par mise à jour ou suppression de la clé dans `settings` ; les traces de modification suivent la conservation du journal d'audit.
