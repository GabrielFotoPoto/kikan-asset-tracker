# D1 (S01) - Charte PDF avant signature

**Défaut confirmé sur la remise et le renouvellement.** Les deux pages du PDF sont chargées et décodées. L'arbre d'accessibilité donne leur position dans le document. Les deux phrases témoins sont absentes de l'arbre d'accessibilité des deux écrans.

## Reproduction du 4 décembre 2026

Révision `0b11d76`, pile Docker locale dédiée `kikp5astra`, ports 18751 à 18753. Playwright 1.65.1 avec Chromium headless révision 1243. Jeu fictif DEMO-D1, deux matériels et une charte PDF de deux pages déposée par l'API. Chaque page contient une phrase imprimée distincte, respectivement « DEMO-ALPHA Verrouiller le poste. » et « DEMO-BETA Ranger le materiel. ».

| Écran avant signature | Actions | Preuve visuelle |
| --- | --- | --- |
| `/signer/remise/:id` | Ouvrir la remise préparée avec la charte active. | [Visionneuse de remise](p5-remise.png) |
| `/renouveler` | Sélectionner le salarié, le matériel à récupérer et son remplacement. Cocher la charte et continuer vers la signature. | [Visionneuse de renouvellement](p5-renouveler.png) |

Pour chaque écran, attendre les deux images avec `.k-visionneuse img` et leur décodage avec `HTMLImageElement.decode()`. Lire la région par `page.locator('.k-visionneuse').ariaSnapshot()` et rechercher chacun des marqueurs dans `page.locator('body').ariaSnapshot()`.

Sortie Playwright obtenue sur chacun des deux écrans (alpha et beta indiquent la présence du marqueur correspondant dans l'arbre de la page entière) :

```text
- region "Pages de la charte, défilable":
  - img "Charte, page 1 sur 2"
  - img "Charte, page 2 sur 2"
alpha=false beta=false
```

## Portée

Le constat porte sur le PDF avant signature. Le DOCX, l'aperçu du paramétrage et la restitution vocale avec un lecteur d'écran restent hors de cet essai. Aucun parcours par jeton identifié dans cette révision. La route attend un mode et un identifiant (`frontend/src/App.jsx:95`). Le composant distingue la restitution de la remise et charge un récapitulatif par identifiant (`frontend/src/pages/Sign.jsx:57-62`).
