### Corrigé

- **Deux écritures en masse au même moment** (renommage d'un type, fusion de marques, lot de matériels, import d'affectations, réforme, suppression, remise, annulation d'un import) : plus d'erreur `500` due à un interblocage ou à une ligne supprimée entre-temps.
- **Écriture validée pendant une attente** : un champ absent de la fiche enregistrée n'efface plus la valeur ajoutée entre-temps, l'annulation d'un import d'affectations ne laisse plus un matériel « affecté » sans affectation et ne supprime plus une affectation restituée entre-temps, la fusion annonce le nombre de matériels réellement écrits.
- **Clic de confirmation d'un import d'affectations** pendant qu'un matériel du fichier est tenu ailleurs : refus (`409`) immédiat, rien d'écrit.
- **Lot de matériels `/v1`, jeton limité** : il n'attend plus un matériel hors de son périmètre.
- **Fiche enregistrée pendant le renommage de son service** : refus (`409`) au lieu de recréer l'ancien service. Le refus d'un renommage de service porte son propre code (`service_salaries_modifies`).
- **Fiche salarié enregistrée pendant qu'elle change d'entité** : la portée est relue après l'attente ; hors portée, « Utilisateur introuvable » (`404`) et rien n'est écrit.
