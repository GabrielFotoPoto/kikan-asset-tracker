# Fragments de journal des changements

Chaque PR ajoute son entree dans un petit fichier Markdown sous `changelog/non-publie/` au lieu de modifier directement `CHANGELOG.md` : deux PR ouvertes en parallele ne creent plus de conflit de fusion.

## Emplacement et nommage

- Dossier unique : `changelog/non-publie/<sujet>.md`
- Nom de fichier : minuscules ASCII, chiffres et tirets uniquement (par exemple `export-siem-curseur.md` ou `670-export-siem-curseur.md`). Conseil : reprendre le nom de la branche sans son prefixe.
- Aucun autre fichier n'est autorise dans `changelog/` (en dehors de `README.md` et `non-publie/`), ni d'autre extension dans `changelog/non-publie/`.

## Format d'un fragment

- Encodage UTF-8 sans BOM, pas de tiret long (utiliser `-`).
- Une entree Markdown commencant par `- ` (les sous-puces indentees, par exemple les 5 questions RGPD, sont autorisees).
- En-tete de rubrique facultatif en premiere ligne parmi : `### Sécurité`, `### Corrigé`, `### Ajouté`, `### Modifié`, `### Déprécié`, `### Retiré` (formes sans accent acceptees et normalisees a l'assemblage). Sans en-tete, l'entree est inseree directement sous `## [Non publié]`.
- Tout autre titre Markdown (`#`, `##`, `###` inconnu) ou fragment vide fait echouer les controles.

## Assemblage lors d'une version

```bash
python3 scripts/assembler_changelog.py
```

Le script valide tous les fragments avant toute ecriture, insere les entrees dans `## [Non publié]` de `CHANGELOG.md` dans un ordre stable (en conservant les entrees deja presentes), puis retire les fragments assembles. Relance une seconde fois ou sans fragment, il affiche un message clair et ne modifie rien.

Verification seule (sans modification) :

```bash
python3 scripts/assembler_changelog.py --verifier
```

Avant toute publication d'une version, le workflow `release.yml` execute `python3 scripts/assembler_changelog.py --exiger-vide` et bloque la publication s'il reste un fragment non assemble dans `changelog/non-publie/`.
