# Polices des PDF

Liberation Sans 2.1.5 (Regular, Bold, Italic, BoldItalic), police libre de Red Hat sous licence SIL Open Font License 1.1
(texte complet : [OFL.txt](OFL.txt)). Ses métriques sont celles d'Helvetica et d'Arial : la mise en page des PDF ne change pas.

- Provenance : paquet Debian `fonts-liberation` 1:2.1.5-3 (SHA-256 du paquet
  `3d5c47480067b9615f6bf9b0eda6eefcab9d837af609827015445e8e759b5b8c`), fichiers non modifiés.
- SHA-256 des fichiers :
  - `LiberationSans-Regular.ttf` : `bade59d822652f76e6941aa87b40a87c13d1cc70db98ededb5011127efafd1d3`
  - `LiberationSans-Bold.ttf` : `1b5f2da6f4cadce4c05b9ecebe3a6fcd374eb95ae443605e799f4c3287978939`
  - `LiberationSans-Italic.ttf` : `93ff5260834141b6f9d8f2b846d427f3a5dc492dbdce8ebdad406e38a38f34bb`
  - `LiberationSans-BoldItalic.ttf` : `352e9dc2be89f210dbd3c0fd5dfaf97135de70e0beb5f22378601861462493a7`
- Pourquoi : les polices standard des PDF (Helvetica, encodage WinAnsi) n'ont que les caractères de Windows-1252 ; un nom
  polonais (Ł), roumain (Ș) ou une espace fine sortaient en carré noir ou disparaissaient. La police est embarquée (sous-ensemble
  des seuls caractères utilisés) dans chaque PDF : aucun téléchargement, ni à la construction ni à l'exécution.
