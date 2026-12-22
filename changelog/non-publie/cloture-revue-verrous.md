### Corrigé
- **Clôture d'une revue des accès face aux modifications simultanées** (`backend/app/revue_acces.py`, `backend/app/filestore.py`, `backend/app/codes/revues.py`, `frontend/src/i18n/`, `tests/revue_cloture_concurrence_check.py`) : un accès modifié pendant la clôture pouvait être écrasé sans avertissement ; un accès ou un salarié supprimé au même moment pouvait provoquer une erreur 500 ou un interblocage, et laisser dans le stockage un rapport sans revue.
  - Le rapport PDF est scellé et déposé sans aucun verrou, sous un nom propre à chaque tentative. Les lignes sont ensuite verrouillées dans l'ordre unique (salariés, comptes, revue, accès) et relues.
  - Si une décision, une ligne ou un accès à retirer a changé entre-temps, la clôture est refusée (`409`, code `revue_modifiee_pendant_cloture`) : rien n'est écrit, le PDF est retiré du stockage (ou suivi pour suppression, dans une GED ou si le stockage ne répond pas), et il suffit de relancer la clôture.
  - Une décision prise pendant la clôture n'attend plus la fin du dépôt du PDF.
  - **RGPD** : aucune donnée nouvelle. Un rapport qui porterait le matricule d'une personne purgée pendant la clôture n'est plus conservé.
