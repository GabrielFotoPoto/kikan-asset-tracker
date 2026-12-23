### Sécurité

- **Serveurs sortants : nom encodé ou ambigu (T2)** : la garde réseau pouvait accepter une écriture que le client lisait autrement (`%31%32%37.0.0.1` joignait `127.0.0.1` ; `fd00:ec2::25%34` les métadonnées AWS ; `ldap://` ou un port dans `KIKAN_LDAP_HOSTS` échappaient au contrôle). Un nom qui n'est pas une IP n'admet plus que des lettres, des chiffres, `-`, `_` et `.` . Pour LDAP, le contrôle porte sur le nom que `ldap3` joindra : `ldaps://` et `hôte:port` restent acceptés.
  - Adresse reçue de SharePoint ou DocuWare avec un port illisible (IPv6 sans crochets, `https://fd00:ec2::254:443/`) : refusée ; à l'enregistrement de l'adresse GLPI, même écriture refusée proprement.
  - Avec `KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser`, un annuaire LDAP interne écrit avec un schéma ou un port est désormais bloqué.
  - `192.0.0.192` (métadonnées Oracle Cloud) est refusée dans les deux modes.
  - Avec `KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser`, `2001::/23` et `3fff::/20` sont refusés quelle que soit la version de Python.
  - NAT64 local (`64:ff9b:1::/48`), réglage par défaut : des adresses publiques peuvent aussi être refusées (environ 6 % avec un préfixe `/64` ou `/56`, environ 12 % avec un `/48`). RGPD : aucune donnée nouvelle.
