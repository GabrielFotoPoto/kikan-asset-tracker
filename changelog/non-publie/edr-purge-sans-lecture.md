### Sécurité
- Source EDR : les machines d'une source qui n'est plus lue (désactivée ou mode non retenu) sont effacées automatiquement, avec leurs CVE et logiciels, quand la dernière lecture réussie dépasse un délai réglable à l'écran et par `/v1` (30 jours par défaut, de 7 à 365 ; une baisse se confirme à l'écran). Contrat `/v1` 1.90.0 : champ `conservation_sans_lecture_jours` des réglages EDR. À la mise à jour, les données d'une source déjà coupée depuis plus de 30 jours sont effacées au premier passage.
  - Quelle donnée : identifiants techniques de machines (un nom d'hôte peut contenir un nom de salarié), CVE et logiciels.
  - Pourquoi : ne pas conserver sans limite un inventaire qui n'est plus tenu à jour.
  - Qui la voit : rôle informatique seul.
  - Combien de temps : le délai réglé après la dernière lecture réussie.
  - Comment l'effacer : purge planifiée (journal `edr_purge`, nombres seulement), ou suppression de la source.
