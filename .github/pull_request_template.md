## Objectif

<!-- Resumer en quelques lignes ce que la PR change et lier l'issue (ex. #164). -->

## Niveau de risque

Voir [docs/METHODE-DEV.md](../docs/METHODE-DEV.md). Cocher le niveau correspondant :

- [ ] **T0** - documentation, captures, CI ou outillage sans impact applicatif
- [ ] **T1** - fonctionnalite courante ou correctif cible
- [ ] **T2** - sensible : securite, verrous/concurrence, RGPD, migration Alembic, contrat `/v1`, `SECURITY.md` - exige relecture complete, suite complete en local (`bash tests/run_all.sh`) et second avis independant avant fusion

## RGPD - les 5 questions

<!-- A remplir seulement si une donnee nouvelle est collectee, stockee ou transmise. Sinon indiquer : Sans objet (aucun champ ni traitement nouveau). -->

1. **Quelle donnee ?**
2. **Pourquoi (finalite) ?**
3. **Qui la voit (roles / perimetre) ?**
4. **Combien de temps (conservation) ?**
5. **Comment l'effacer (purge / anonymisation) ?**

## Tests reellement executes

<!-- Indiquer les commandes lancees et les nombres exacts (PASS / FAIL), y compris hygiene_check.py et revue_mecanique.py. -->

-

## Ce qui n'est pas verifie

<!-- Lister franchement ce qui n'a pas ete teste en local ou ne peut pas etre simule. -->

-

## Actions de deploiement

<!-- Migrations, nouvelles variables .env, reconstruction de service, ou "Aucune". -->

- Aucune
