### Corrigé

- **Ticket et suppression de matériel au même moment** : choisir sur un ticket (à l'écran ou par `/v1`), ou à la création d'un ticket, un matériel supprimé au même instant répond `404` sans rien écrire, au lieu d'une erreur `500` (interblocage ou clé étrangère). Le matériel est désormais retenu avant la ligne du ticket. Le contrat `/v1` ne change pas.
