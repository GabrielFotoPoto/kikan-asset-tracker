### Corrigé

- **Niveau de sécurité d'un ticket (écran et validation d'une demande de l'assistant) et ajout d'une pièce jointe (écran et portail)** pendant la suppression du salarié ou la désactivation du compte : les deux opérations aboutissent, au lieu d'un refus ou d'une erreur `500`.
- **Pièce jointe et niveau de sécurité d'un ticket** : un compte désactivé ou dont le rôle change pendant l'attente est refusé, sans rien écrire ni déposer (de même au portail pour un salarié qui n'est plus actif).
- **Simulation `/v1` du niveau de sécurité** pendant la validation de la suppression du salarié : les deux opérations aboutissent.
