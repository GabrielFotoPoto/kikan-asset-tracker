### Ajouté
- Événements sortants pour les tickets (#747) : `ticket.cree`, `ticket.statut_modifie` et `ticket.clos`, envoyés seulement s'ils sont cités dans `KIKAN_WEBHOOK_EVENEMENTS` (une liste vide garde les quatre types existants). Mêmes cinq champs, même signature ; la référence est celle du ticket. Les tickets de sécurité, les mails suspects, les correctifs de sécurité et les tickets anonymisés sont exclus. Au-delà de 50 événements par action, le journal donne le nombre non envoyé.
  - Donnée : type d'événement, référence `TKT-AAAA-NNNN`, heure, identifiant aléatoire ; ni texte libre ni nom.
  - Finalité : faire réagir un outil de l'organisme sans interroger Kikan en boucle.
  - Qui la voit : le seul destinataire configuré, pour toutes les entités.
  - Conservation : rien en base ; au plus cinq minutes en mémoire.
  - Effacement : retirer les types de la liste et redémarrer ; ce qui est reçu n'est pas rappelable.
