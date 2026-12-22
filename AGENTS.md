# Kikan - consignes du projet (source unique)

Kikan (GPL-3.0-or-later) gere le suivi d'actifs, les remises signees PAdES, les tickets et le portail salarie. Il traite des donnees personnelles de salaries : securite et vie privee priment sur la commodite. Langue : francais.

## Pile technique
- Backend : Python 3.12, FastAPI, SQLModel/SQLAlchemy, Alembic (`backend/app`, `backend/migrations/versions`), tests unitaires pytest (`backend/tests`).
- Frontend : React 19, React Router 7, Vite (`frontend`), servi par nginx avec CSP stricte (`frontend/nginx.conf`, `frontend/proxy-api.conf`).
- Base : PostgreSQL 19, Docker Compose (`docker-compose.yml`). API d'integration `/v1` (exposee `/api/v1` via nginx), contrat OpenAPI `docs/api/openapi-v1.json` controle par `scripts/contrat_api_v1.py` (`oasdiff`).

## Commandes de test reelles
- Suite complete (pile de test separee `kiktest`, jamais `kikan` ni prod) : `bash tests/run_all.sh` (code `2` sans `.env` ni `KIKAN_TEST_PREFIX`). Suites ciblees : `bash tests/run_all.sh pytest_backend security_check crud_check`. Options : `--avec-sauvegarde`, `--avec-navigateur`.
- Navigateur / E2E / accessibilite / captures (pile jetable `kike2e`) : `bash tests/e2e/run_e2e.sh` (`--accessibilite`, `--captures`).
- Hygiene du depot (apres `git add`) : `python tests/hygiene_check.py` (sous Windows, dans `python:3.12-slim`).
- Premiere passe mecanique sur une PR : `python3 scripts/revue_mecanique.py --base origin/main` et ses tests `python3 tests/revue_mecanique_check.py`.
- Scan securite local (Docker) : `bash scripts/securite_scan.sh`.

## Git et demandes de fusion (PR)
- Une branche et une PR par sujet (`feat(...)`, `fix(...)`, `test(...)`, `docs(...)`, `chore(...)`), fusion en squash sur `main` protegee, pas de milestone sur les PR.
- Auteur des commits : voir la section *Identite Git des bots* ci-dessous.
- PR empilees (`delete_branch_on_merge=false`) : recibler la PR enfant (`gh pr edit N --base main`) AVANT de fusionner la parente avec `--delete-branch`, sinon GitHub ferme la PR enfant.
- Niveaux de risque T0 / T1 / T2, briefs et roles : voir [docs/METHODE-DEV.md](docs/METHODE-DEV.md).
- Attribution : chaque commit porte une ligne `Co-authored-by: <Nom exact du modele> <adresse>` par IA qui y a contribue (code, correctif, relecture appliquee), en fin de message apres une ligne vide ; ne pas citer une IA qui n'a pas contribue. Adresse (liste fermee) : Claude `noreply@anthropic.com`, Codex `noreply@openai.com`, Qwen Code `qwen-coder@alibabacloud.com` ; toute autre IA `<modele>@ia.invalid` (domaine reserve, RFC 2606), ex. `deepseek-4-1-flash@ia.invalid`. Interdits : `users.noreply.github.com` pour une IA, une adresse inventee sur un vrai domaine, l'adresse privee de l'utilisateur ; l'auteur du commit reste l'identite noreply de l'utilisateur. La section *Contributions IA* du [README](README.md) doit rester exacte (familles de modeles qui ont reellement contribue).

## Methode commune de developpement
- Methode generale (cadrage, lots, tests, PR) : depot prive ConfIA, `regles/COMMUN.md`, deja chargee dans le fichier global de chaque IA ; ce depot ne la recopie pas. Rappel des points essentiels, a appliquer sans qu'on le redemande :
- Cadrage d'un lot : *Hors perimetre*, *Criteres* au format GIVEN/WHEN/THEN (un comportement observable par critere, dont au moins un cas d'erreur ou de droits, chaque critere devenant un test) et *Alternatives ecartees* (une ligne chacune).
- Si le travail depasse le cadrage : signaler et s'arreter, jamais l'absorber ni reduire un critere en silence. Lot de plus d'une session : `PROGRESS.md` dans son clone, exclu de la PR (`.git/info/exclude`).
- Description de PR dans l'ordre : Intention, Hors perimetre, Criteres, Verifie, Non verifie, puis le diff.
- Aucune nouvelle dependance sans accord explicite (nom, licence, maintenance, audit). Chercher l'existant avant d'ecrire du code.
- Code lisible (clean code) : noms explicites, fonctions courtes a responsabilite unique, pas de duplication ni de code mort ; un commentaire n'explique que le pourquoi.

## Identite Git des bots
- Tout commit d'un bot utilise l'identite noreply GitHub `Gabriel Chollet <9866280+GabrielFotoPoto@users.noreply.github.com>`, configuree en **local** dans chaque clone avant le premier commit (`git config --local user.name "Gabriel Chollet"` et `git config --local user.email "9866280+GabrielFotoPoto@users.noreply.github.com"`).
- Jamais en `--global`, jamais l'adresse privee de l'utilisateur (sinon GitHub refuse le push avec `GH007` et l'adresse fuiterait dans l'historique).
- Avant de commiter, verifier `git config user.email` : si la commande renvoie une autre valeur, s'arreter immediatement et le signaler.
- Ne jamais desactiver la protection de l'adresse e-mail cote GitHub.

## Securite et RGPD (details : [SECURITY.md](SECURITY.md), [docs/RGPD.md](docs/RGPD.md))
- Ordre des verrous (8 rangs, feuille `audit_chaine` rang 8) : source unique [backend/app/ordre_verrous.py](backend/app/ordre_verrous.py) et `SECURITY.md` (*Ordre des verrous*). Ne jamais inverser un ordre existant ; transactions courtes ; aucun appel externe sous verrou.
- Autorisations : roles `informatique`, `rh`, `lecture`, `demandeur`. Toute route porte une garde serveur (`require_roles`, `require_roles_or_404`, `writer_guard`, `demandeur_dep`, `api_auth`). Cloisonnement par entite dans `backend/app/scope.py` ; hors perimetre = `404` neutre, jamais `403`.
- Couverture et tests obligatoires : toute nouvelle route est declaree dans `docs/api/couverture-v1.yml` (sinon `tests/api_couverture_check.py` echoue) et testee dans `tests/security_check.py` (401/403) et `tests/scope_check.py` si applicable.
- Aucun secret ni donnee personnelle dans les journaux, `audit(...)`, URL, messages d'erreur ou captures (donnees fictives `@exemple.test` uniquement).
- Migrations Alembic additives avec `downgrade()` effectif ; ne jamais modifier une migration deja appliquee.
- Nouveau champ ou traitement : repondre aux 5 questions RGPD (donnee, finalite, qui la voit, conservation, effacement) dans la PR et `CHANGELOG.md`.

## Typographie et hygiene
- Trait d'union `-` (U+002D) partout : aucun tiret cadratin ni demi-cadratin dans aucun fichier, commit ou PR.
- En-tete GPLv3 obligatoire dans `backend/app`, `backend/migrations`, `backend/tests`, `frontend/src`, `tests`, `backup`, `scripts` (`.py`, `.js`, `.jsx`, `.sh`, `.ps1`).
- Fichiers `tests/*.py` et `backend/tests/*.py` en ASCII strict. Actions GitHub epinglees par SHA (40 hex) avec `persist-credentials: false`.

## Interdits
- Ne jamais pousser sur `main` (jamais de push sur cette branche, jamais de `--force`).
- Fusion, tag et publication sous controle du bot principal (Codync) : tout bot peut fusionner une PR au besoin, mais aucun bot ne fusionne, ne tague ni ne publie sans feu vert explicite du bot principal pour cette PR (le feu vert d'une PR ne vaut pas pour une autre). Fusion en squash (`gh pr merge N --squash`), CI verte, jamais `--admin`. Sans feu vert : ouvrir la PR, suivre la CI, rendre compte et s'arreter.
- Ne jamais toucher aux piles Docker `kikan` ni `kiktest` en parallele (utiliser une pile jetable a nom unique, detruite par `docker compose down -v`), ni travailler dans une copie partagee hors de son espace de travail.
- Ne jamais versionner de secret, `.env`, cle ou donnee reelle de salarie, ni desactiver un controle de securite pour faire passer un scan.

## Quel bot lit quel fichier
`AGENTS.md` est la source unique : ne jamais recopier ses regles dans un autre fichier de consignes.

| Backend du bot | Outil | Fichier de consignes lu | Mise en place dans le depot |
|---|---|---|---|
| `claude` | Claude Code | `CLAUDE.md` (pas `AGENTS.md` seul des qu'un `CLAUDE.md` existe) | `CLAUDE.md` importe `@AGENTS.md` |
| `antigravity` | Antigravity (Google) | `AGENTS.md` et `GEMINI.md` | rien (natif) |
| `antigravity` | Gemini CLI (Google) | `GEMINI.md` par defaut | `.gemini/settings.json` : `context.fileName` = `AGENTS.md`, `GEMINI.md` |
| `codex` | Codex CLI (OpenAI) | `AGENTS.md` | rien (natif) |
| `qwen` | Qwen Code | `QWEN.md` et `AGENTS.md` (documentation en desaccord selon la version) | rien ; si un bot ne suit pas ces consignes, verifier sa version |
| `vibe` | Mistral Vibe | `AGENTS.md` (dossier de confiance) | rien (natif) |
| `opencode-v2` | opencode | `AGENTS.md` (repli sur `CLAUDE.md` si absent) | rien (natif) |

Les reglages et hooks de `.claude/settings.json` ne s'appliquent qu'a Claude Code : pour tous les bots le filet commun reste la CI et `scripts/revue_mecanique.py` (a lancer soi-meme avant de pousser).

Hooks Claude Code (scripts Python stdlib du depot, sans reseau, Windows et Linux ; tests : `python3 tests/hooks_claude_check.py`) :
- avant `git commit` et `gh pr create` (PreToolUse, outil Bash) : `scripts/hook_claude_avant_commit.py` lance la revue mecanique (contenu a commiter, ou `--base origin/main` pour la PR) et bloque la commande si elle retourne 1 (tiret long ou secret evident), ou si le texte de la commande contient un tiret long ; silencieux sinon, y compris si le controle ne peut pas s'executer (la CI reste le filet bloquant) ;
- apres chaque ecriture de fichier (PostToolUse, outils Edit et Write) : `scripts/hook_claude_tirets_longs.py` signale U+2013 et U+2014 avec le numero de ligne. Sous Claude Code, `permissions.deny` refuse l'ecriture de `.env`, `*.pem`, `*.key`, `backups/`, `docker compose down` sur les piles `kikan` et `kiktest`, et `git push --force`.

## Sobriete (code et tokens)
- Ecrire la plus petite modification complete : reutiliser l'existant (composants charte, helpers, bibliotheque standard) avant d'ecrire du code neuf ; pas de dependance, d'abstraction ni de configuration "pour plus tard" ; pas de code mort.
- Ne jamais economiser sur la securite, la validation aux frontieres, la gestion d'erreurs ni les tests : toute fonction nouvelle garde ses tests (les tests securite/droits restent obligatoires).
- Accessibilite : garder les controles automatiques existants, sans aller au-dela (pas de chantier de conformite RGAA).
- Lire seulement les fichiers necessaires : `grep` ou lecture partielle plutot que fichier entier ; ne pas lire une maquette HTML en entier (police en base64) ni les captures ; ne pas relire un fichier que l'on vient d'editer.
- Lancer d'abord les tests cibles, la suite complete une seule fois avant la PR ; ne pas rejouer ce que la CI rejouera de toute facon.
- Compte rendu court : fait / non fait / reste, sans recopier le diff ni les journaux.
- Ne pas refaire un travail deja livre : verifier l'etat de `main` et des PR ouvertes avant de commencer, et attendre la confirmation d'arret quand un lot est annule.

## Definition de fini
- Tests qui echouent avant le changement et passent apres (fonctionnels, securite/droits, verrous si concurrence).
- Entree de journal des changements ajoutee dans un fragment `changelog/non-publie/<sujet>.md` (format dans `changelog/README.md`) plutot que dans `CHANGELOG.md` directement, pour eviter les conflits de fusion entre PR ; `python3 scripts/assembler_changelog.py` les rassemble au moment d'une version (les PR deja ouvertes modifiant `CHANGELOG.md` restent acceptees). Documentation et captures a jour si l'interface change, `tests/hygiene_check.py` et CI verts.
- Compte rendu honnete : nombres de tests reellement executes et liste explicite de ce qui n'est pas verifie.

## References utiles (a lire a la demande)
- [SECURITY.md](SECURITY.md) | [docs/RGPD.md](docs/RGPD.md) | [docs/METHODE-DEV.md](docs/METHODE-DEV.md) | [SPEC.md](SPEC.md) | [docs/API.md](docs/API.md)
- Relecture securite / UI / base : `.claude/skills/kikan-securite/SKILL.md`, `.claude/skills/kikan-charte/SKILL.md`, `.claude/skills/grille-interface-web/SKILL.md`, `.claude/agents/database-reviewer.md`.
