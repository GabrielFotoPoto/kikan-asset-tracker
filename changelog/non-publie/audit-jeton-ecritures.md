### Sécurité

- Journal d'audit : les traces d'écriture `/v1` se terminent par `jeton=<id>`, y compris au clic d'une carte d'assistant et dans la tâche lancée par ce clic. Deux jetons de même nom sont désormais distinguables.
    - Écran du journal : une transition de statut suivie de `jeton=<id>` reste affichée en clair.
    - Donnée : identifiant interne du jeton, aucune donnée de salarié nouvelle.
    - Finalité : imputer une écriture au bon jeton.
    - Qui la voit : les personnes qui consultent déjà le journal (informatique).
    - Conservation : celle du journal d'audit, inchangée.
    - Effacement : avec l'entrée du journal ; les entrées antérieures ne sont pas modifiées.
