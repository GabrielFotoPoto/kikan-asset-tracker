### Corrigé

- Cartes de confirmation d'un assistant : refus cote serveur de U+3164 (remplisseur Hangul), U+2028 et U+2029 (separateurs de ligne/paragraphe) au meme titre que les caracteres invisibles de categorie C* (dont U+00AD), affichage visible `[U+XXXX]` de ces caracteres a l'ecran (`INVISIBLES` aligne sur `\p{C}` et `INVISIBLES_HORS_C`), et test de parite serveur/ecran contre toute derive.
