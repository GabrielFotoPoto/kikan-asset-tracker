# Polices de l'interface

Space Grotesk (graisses 400, 600 et 700, sous-ensembles `latin` et `latin-ext`), police libre dessinée par Florian Karsten
d'après Space Mono (Colophon Foundry), distribuée sous licence SIL Open Font License 1.1 (texte complet : [OFL.txt](OFL.txt)).

- Provenance : paquet `@fontsource/space-grotesk` 5.3.0 (fichiers WOFF2 non modifiés).
- SHA-256 des fichiers :
  - `OFL.txt` : `18a4de52385f6b988782639d5d0cc1326e5a8c2de9a7f01d7b20d9aedcc60943`
  - `space-grotesk-latin-400-normal.woff2` : `65fd17fcbd2e2f522940b5f67ead3d23329e02891aa5495e74d11a499c0b0673`
  - `space-grotesk-latin-600-normal.woff2` : `685bbbf69fa616df1ef81847c85fc76be097ddfb3468ff2257be54511ab3130f`
  - `space-grotesk-latin-700-normal.woff2` : `35f8aec56cfd5cbfdb03cc68733a54a0b05bb3617ffcd5fd332badc0b045ca55`
  - `space-grotesk-latin-ext-400-normal.woff2` : `a6658ce608a36f9ece7a65842725deebeb5f01df2debeb696b79c8536bf2ddc8`
  - `space-grotesk-latin-ext-600-normal.woff2` : `0bdc872e2806e0eb2ecca08221ea0b49d36efd9b9239a5744b81afbc0376e9cf`
  - `space-grotesk-latin-ext-700-normal.woff2` : `7ce350b706d79c955ebf91314295f39fa82999f980b7e9beee743c2f3580a15e`
- Usage : réservée aux titres (`h1`, `h2`) et aux chiffres clés (`--affiche` dans `src/styles.css`, `font-display: swap`).
  Le corps de texte et les identifiants restent en polices système (`--police`, `--mono`).
- Hébergement : servie localement par l'image `kikan-web` sous `/polices/` (`font-src 'self'` dans la politique CSP de
  `frontend/nginx.conf`), sans aucun appel vers un serveur tiers ni CDN. Le sous-ensemble `latin-ext` n'est téléchargé par le
  navigateur (`unicode-range`) que lorsqu'un titre contient un caractère d'Europe centrale (ex. polonais, roumain).
