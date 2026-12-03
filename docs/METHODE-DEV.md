# Methode de developpement et revue des PR

Cette page complete [AGENTS.md](../AGENTS.md) (lu par tous les bots : voir son tableau *Quel bot lit quel fichier*) : elle fixe les niveaux de risque, le format de brief court pour les agents, la repartition des roles et la premiere passe mecanique automatisee.

## 1. Les trois niveaux de risque

| Niveau | Perimetre type | Exigences avant fusion |
|---|---|---|
| **T0** | Documentation (`docs/` hors contrat `/v1`, `*.md` racine hors `SECURITY.md`), captures, `.github/`, `.claude/` | CI verte + verification rapide (`tests/hygiene_check.py` et relecture courte). La suite complete `tests/run_all.sh` n'est pas exigee si aucun code applicatif ne change (le preciser dans la PR). |
| **T1** | Fonctionnalite courante, interface (`frontend/`), scripts, correctif hors modules critiques | CI verte + premiere passe mecanique + relecture du diff + tests cibles (unitaires, securite/droits, et E2E si UI). |
| **T2** | Securite (`auth`, `scope`, `apitoken`, `confirmations`, `proxies_confiance`, `journal_securise`, `audit_chaine`, `netguard`, `signing`, `sso`, `ldap_auth`), verrous (`ordre_verrous`, `depot_verrou`), RGPD (`routers/rgpd`, `purge`), migrations Alembic (`backend/migrations/`), contrat `/v1` (`api_v1.py`, `openapi-v1.json`, `couverture-v1.yml`), `SECURITY.md` | Premiere passe mecanique + relecture complete ligne a ligne + suite complete en local sur pile Docker jetable (`bash tests/run_all.sh`, plus `tests/e2e/run_e2e.sh` si UI) + **second avis independant** avant fusion. |

## 2. Brief type court pour un bot

Les regles stables (pile, commandes, securite, RGPD, Git, interdits) vivent dans [AGENTS.md](../AGENTS.md) : ne pas les recopier dans chaque mission. Un brief tient en trois blocs :

```markdown
But : <resultat observable, lien d'issue, niveau de risque T0/T1/T2>.
Fichiers : <points d'entree probables, contraintes ou garde-fous specifiques au lot>.
Fini quand :
- branche <nom>, PR vers main (ne pas fusionner), CI verte ;
- tests qui echouent avant et passent apres (<suites attendues>) ;
- CHANGELOG.md et doc a jour, reponse avec lien PR, nombres de tests et ce qui n'est pas verifie.
```

## 3. Repartition des roles

- **Bots de developpement** : travaillent sur un clone frais dans leur espace de travail et une pile Docker jetable a nom unique (detruite par `down -v`). Avant le premier commit dans chaque clone, ils configurent l'identite Git en local (`git config --local user.name` et `user.email`) sur l'adresse noreply GitHub `Gabriel Chollet <9866280+GabrielFotoPoto@users.noreply.github.com>`, jamais en `--global` ni avec l'adresse privee de l'utilisateur (arret et signalement si `git config user.email` differe, sans jamais desactiver la protection e-mail cote GitHub). Ecrivent les tests avant/avec le code, verifient `tests/hygiene_check.py` et `scripts/revue_mecanique.py`, ouvrent une PR par sujet sans fusionner, suivent la CI jusqu'au vert et rendent compte factuellement (fait / non verifie).
- **Relecteur de premiere passe** : la passe mecanique (`scripts/revue_mecanique.py` + CI) filtre les erreurs reproductibles. Pour une PR **T2**, un second avis independant (autre agent ou autre modele) relit la securite, l'ordre des verrous, les cas limites et le RGPD.
- **Fusion sous controle du bot principal** : un bot de developpement peut fusionner sa PR au besoin, mais seulement apres un feu vert explicite du bot principal (Codync) pour cette PR, en squash, CI verte, sans `--admin` ni push sur `main`. Meme regle pour les tags et les publications (voir [AGENTS.md](../AGENTS.md), *Interdits*).
- **Relecteur final** : arbitre les signalements, valide la coherence d'ensemble et les choix DPO/RGPD, puis fusionne en squash et gere les tags/releases.

## 4. Premiere passe mecanique (`scripts/revue_mecanique.py`)

Script autonome (bibliotheque standard Python seule, aucun appel reseau ni service externe) qui analyse le diff d'une PR et produit un resume Markdown. En CI (`.github/workflows/ci.yml`, job `revue_mecanique`), son resultat est publie dans le resume du job (`GITHUB_STEP_SUMMARY`).

```bash
python3 scripts/revue_mecanique.py --base origin/main
```

Codes de retour : `0` si aucun blocage (meme avec des points a relire), `1` si au moins un blocage est detecte, `2` en cas d'erreur d'invocation.

| Controle | Gravite | Ce qui est verifie sur le diff |
|---|---|---|
| **(a) Tirets longs** | **Blocage** | Tirets cadratins (`U+2014`) ou demi-cadratins (`U+2013`) ajoutes (hors `LICENSE` et `frontend/package-lock.json`). |
| **(b) Secrets evidents** | **Blocage** | Cles privees PEM/age, jetons (`kik_`, `gh*_`, `AKIA`, `xox*-`), en-tetes `Authorization` en dur ou secrets/mots de passe en dur non fictifs. |
| **(c) Variables `KIKAN_*`** | A relire | Nouvelle variable `KIKAN_*` lue dans le code mais absente de `.env.example` et de la documentation. |
| **(d) Routes FastAPI** | A relire | Nouvelle route `@router.*` / `@app.*` sans garde d'acces visible (sur la route ou son routeur) ou sans fichier de test touche dans la PR. |
| **(e) Verrous** | A relire | Appel `with_for_update` ou `pg_advisory*` ajoute hors `backend/app/ordre_verrous.py` (verifier les 8 rangs de `SECURITY.md`). |
| **(f) CHANGELOG et contrat `/v1`** | A relire | Modification dans `backend/app/` sans entree `CHANGELOG.md`, ou modification du contrat `/v1` sans mise a jour de la version (`API_V1_VERSION` / `openapi-v1.json`). |
| **(g) Migration Alembic** | A relire | Migration dans `backend/migrations/versions/` sans fonction `downgrade()` effective. |
| **(h) E-mails en test/captures** | A relire | Adresse e-mail ajoutee dans les tests, donnees de demo ou captures hors domaines fictifs (`.test`, `.invalid`, dont `@exemple.test`). |
| **(i) Classement T0 / T1 / T2** | Info | Proposition automatique du niveau de risque selon les chemins touches et rappel des exigences correspondantes. |

### Hooks Claude Code

Pour Claude Code uniquement, `.claude/settings.json` branche deux hooks (scripts Python stdlib, sans reseau) : `scripts/hook_claude_avant_commit.py` (avant `git commit` et `gh pr create`, bloque si la passe mecanique retourne 1 ; il analyse le contenu indexe, ou les modifications suivies avec `-a`, pour un commit, et `--base origin/main` pour une PR) et `scripts/hook_claude_tirets_longs.py` (apres Edit et Write, signale U+2013 et U+2014 avec le numero de ligne). Ils ne remplacent pas la CI : les autres outils n'ont pas ces hooks, leur filet commun est la CI et `scripts/revue_mecanique.py`. Tests : `python3 tests/hooks_claude_check.py`.

Tests unitaires du script (vrais positifs et faux positifs pour chaque controle) :

```bash
python3 tests/revue_mecanique_check.py
```
