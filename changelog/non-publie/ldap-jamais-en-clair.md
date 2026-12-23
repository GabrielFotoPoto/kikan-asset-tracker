### Sécurité

- LDAP : le réglage `KIKAN_LDAP_TLS` fait foi. Un `ldap://` écrit dans `KIKAN_LDAP_HOSTS` faisait partir la connexion sans chiffrement malgré `ldaps`, mot de passe compris. Le chiffrement est désormais contrôlé juste avant chaque envoi d'identifiant.
  - Un port contraire au mode (389 ou 3268 avec `ldaps`, 636 ou 3269 avec `starttls`) ou une adresse autre que `serveur` ou `serveur:port` (schéma `ldap(s)://` toléré) est refusé avec un message explicite.
  - **À la mise à jour** : une installation dont le port contredit le mode perd la connexion LDAP tant que le port n'est pas corrigé : 636 avec `ldaps` et 389 avec `starttls`, ou pour le catalogue global 3269 avec `ldaps` et 3268 avec `starttls`. Le compte informatique local continue de fonctionner.
  - Si `KIKAN_LDAP_HOSTS` contenait `ldap://` avec `KIKAN_LDAP_TLS=ldaps` : changez le mot de passe du compte de liaison, considérez ceux des salariés connectés par ce biais comme exposés sur le réseau, et vérifiez que le contrôleur de domaine répond en LDAPS.
  - Un refus de StartTLS par le serveur ferme aussitôt la connexion.
  - RGPD : (1) donnée : identifiant et mot de passe d'annuaire, déjà traités ; (2) finalité : authentification, inchangée ; (3) qui la voit : le serveur d'annuaire, sous TLS seulement ; (4) conservation : aucune ; (5) effacement : sans objet.
