### Sécurité

- **Exports CSV du serveur** (détentions, prévisions, statistiques, revue des accès) : un texte où des espaces, un saut de ligne ou la marque invisible U+FEFF précèdent `=`, `+`, `-` ou `@` est désormais précédé d'une apostrophe, comme un texte qui commence par ces caractères. Les autres valeurs sont inchangées. Aucune donnée nouvelle, aucune migration, aucune dépendance, contrat `/v1` inchangé.
