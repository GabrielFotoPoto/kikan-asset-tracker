@AGENTS.md

Specifique a Claude Code :
- Utiliser les skills du depot a la demande : `/kikan-securite` (`.claude/skills/kikan-securite/SKILL.md`), `/kikan-charte` (`.claude/skills/kikan-charte/SKILL.md`) et `/grille-interface-web` (`.claude/skills/grille-interface-web/SKILL.md`).
- Pour une revue de schema ou de requetes PostgreSQL (lecture seule, base de test uniquement) : utiliser l'agent `.claude/agents/database-reviewer.md`.
- Si votre client ne charge pas l'import `@AGENTS.md`, lire directement `AGENTS.md` a la racine du depot avant toute modification.
