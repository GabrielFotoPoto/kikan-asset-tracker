# Modèles d'import Kikan

Fichiers CSV pour la reprise de l'existant. L'import Excel (.xlsx) est pris en charge ; des modèles Excel (listes déroulantes, feuille d'aide) sont téléchargeables depuis la page Import.

## Règles de format
- **Encodage** : UTF-8 avec ou sans BOM (« CSV UTF-8 » d'Excel, conseillé) ou Windows-1252 (« CSV (séparateur : point-virgule) »), détecté automatiquement. Un fichier lu en Windows-1252 est signalé dans le rapport de simulation ; un fichier qui n'est ni l'un ni l'autre est refusé plutôt que lu avec des accents abîmés.
- **Modèles et exports** : écrits en UTF-8 avec BOM et séparateur `;`, ils s'ouvrent directement dans Excel avec leurs accents.
- **Séparateur** : `;` (ouverture directe dans Excel FR). L'import acceptera aussi `,` (détection auto).
- **En-têtes** : reconnues sans tenir compte des accents ni de la casse (`Prénom`, `PRENOM` et `prenom` désignent la même colonne). Les anciens fichiers et les macros Excel restent importables si l'interface ou les modèles rétablissent les accents dans les en-têtes. Les espaces et soulignés, eux, comptent (`code_entite`, pas `code entite`).
- **Dates** : format ISO `AAAA-MM-JJ` (ex. 2026-09-15).
- **Booléens** : `oui` / `non`.
- **Liens entre fichiers** : on relie les lignes par des **codes** (code entité, matricule,
  identifiant matériel), pas par les libellés. Remplir d'abord `entites.csv` et `applications.csv`.

## Ordre d'import conseillé
1. `entites.csv`        - les filiales / entités
2. `applications.csv`   - le catalogue d'applications
3. `utilisateurs.csv`   - les salariés (référencent une entité)
4. `materiel.csv`       - les actifs
5. `affectations.csv`   - qui détient quoi aujourd'hui
6. `acces_applicatifs.csv` - les accès applicatifs par salarié

Priorité pour une première reprise : 1, 3, 4, 5. Les applications et accès peuvent aussi se
saisir ensuite dans l'interface.

## Validation

Depuis l'interface (page **Import**), chaque fichier est d'abord **simule** : rien n'est ecrit tant que le
rapport n'est pas propre. Les lignes en erreur (code inconnu, date invalide, doublon de n° de serie...)
sont localisees par numero de ligne ; l'import reel est refuse tant qu'il reste une erreur (tout ou rien).
L'import ne fait que **creer** : un element deja present (meme code, matricule, application ou acces) est ignore.
Ces modeles sont aussi telechargeables depuis la page Import.
