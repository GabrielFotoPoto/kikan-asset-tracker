### Corrigé

- Création d'un compte du portail pendant une modification de la fiche : la fiche est verrouillée et relue avant la création. Un départ validé au même instant donne un refus (409), un e-mail tout juste modifié est celui du compte, le délai de première liaison se referme comme prévu, et une fiche supprimée ou purgée répond « introuvable » au lieu d'une erreur 500.
