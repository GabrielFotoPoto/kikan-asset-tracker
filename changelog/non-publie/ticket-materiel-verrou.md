### Corrigé

- **Ticket au même moment qu'une remise, une suppression de matériel, une clôture ou la suppression du salarié** : plus d'erreur `500` due à un interblocage ; un ticket clos ou anonymisé pendant l'attente n'est plus réécrit ; un salarié supprimé pendant une création répond `404` ; sur `/v1`, un matériel ou un salarié sorti du périmètre du jeton pendant l'attente est refusé.
- **Ticket et suppression de matériel au même moment** : choisir sur un ticket (à l'écran ou par `/v1`), ou à la création d'un ticket, un matériel supprimé au même instant répond `404` sans rien écrire, au lieu d'une erreur `500` (interblocage ou clé étrangère). Le matériel est désormais retenu avant la ligne du ticket. Le contrat `/v1` ne change pas.
