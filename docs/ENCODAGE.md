# Accents et encodage

Kikan écrit et lit tout en UTF-8. Cette page dit, pour chaque sortie vers un autre système, ce qui est garanti et comment
c'est vérifié.

| Sortie | Règle | Vérifié par |
|---|---|---|
| Interface et API JSON | UTF-8 ; les clés, codes, routes et valeurs d'énumération restent sans accent (seuls les textes lus par une personne en ont). | `tests/e2e/accessibilite` : aucun caractère de remplacement ni texte mal décodé (« Ã© ») à l'écran. |
| Exports CSV | UTF-8 avec BOM, séparateur `;` (Excel les ouvre directement). Les imports acceptent UTF-8, avec ou sans BOM, et le Windows-1252 d'Excel. | `backend/tests/test_csv_io.py` |
| Interface web (titres et chiffres clés) | Police Space Grotesk auto-hébergée en WOFF2 (`frontend/public/polices`, sous-ensembles `latin` et `latin-ext`, graisses 400/600/700, licence SIL OFL 1.1, `font-src 'self'`, `font-display: swap`). Corps et chasse fixe en polices système. | `backend/tests/test_securite_durcissements.py`, `tests/apropos_check.py` |
| PDF | Police Liberation Sans embarquée (`backend/app/polices`, licence SIL OFL 1.1, métriques d'Helvetica) : latin étendu (Ł, Ș...), ligatures, espace fine, euro. | `backend/tests/test_polices_pdf.py` |
| E-mails | Objet encodé selon la RFC 2047, corps UTF-8 en quoted-printable, noms de pièces jointes selon la RFC 2231 : le message est en 7 bits et passe par tout relais. | `backend/tests/test_mailer_encodage.py` |
| Fichiers téléchargés | `Content-Disposition` toujours en ASCII : `filename="..."` porte un repli translittéré, `filename*=UTF-8''...` le nom exact. Les pièces jointes gardent leurs accents ; contrôles, inversion du sens d'écriture et symboles sont remplacés par `_`. | `backend/tests/test_noms_fichiers.py`, `tests/attachments_check.py` |
| Noms de fichiers des PDF scellés, acronymes, identifiants GLPI | ASCII translittéré : accents retirés, ligatures développées (« Lætitia » donne `LAETITIA`, « Bœuf » `BOEUF`, « Łukasz » `LUKASZ`). | `backend/tests/test_translitteration.py`, `frontend/src/translitteration.test.js` |
| Recherche et unicité des listes | Comparaison sans accents ni casse (`backend/app/accents.py`). Les ligatures y restent telles quelles : le `translate` de PostgreSQL ne remplace qu'un caractère par un caractère. | `backend/tests/test_csv_io.py` |

## Scripts PowerShell (lot 0e, à venir)

Windows PowerShell 5.1 lit un script UTF-8 **sans** BOM comme du Windows-1252 : « Hélène » y devient « HÃ©lÃ¨ne ». Le futur
script de création des comptes Active Directory devra donc être servi **en UTF-8 avec BOM** (octets `EF BB BF`), avec des fins
de ligne CRLF et un nom de fichier ASCII, et être testé réellement sous PowerShell 5.1 avec un nom accentué fictif. Les `.ps1`
du dépôt restent en ASCII.
