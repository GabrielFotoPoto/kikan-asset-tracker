# Journal des changements

Format inspiré de [Keep a Changelog](https://keepachangelog.com/fr/) ; versions numérotées `MAJEUR.MINEUR.CORRECTIF`. La feuille de route
détaillée est dans [SPEC.md](SPEC.md) (§13).

## [Non publié]

### Ajouté
- **Postes : Paramétrage > Postes, changement de code et référentiel `/v1/referentiels/postes` (`backend/migrations/versions/0032_postes.py`, `backend/app/models.py`, `backend/app/postes.py`, `backend/app/routers/postes.py`, `backend/app/referentiels.py`, `backend/app/routers/api_v1.py`, `backend/app/openapi_v1.py`, `docs/api/openapi-v1.json`, `docs/api/guide-llm-v1.md`, `docs/api/couverture-v1.yml`, `frontend/src/postes.js`, `frontend/src/pages/ParametresPostes.jsx`, `scripts/demo_data.py`, lot 0b-2, #160)** : table `postes` (code unique `[A-Z0-9-]` de 30 caractères, libellé, alias, actif) et champ `users.code_poste` facultatif, lié à la table par une clé étrangère qui suit un changement de code. Nouvel onglet *Paramétrage > Postes* (rôle informatique) : ajout avec code proposé depuis le libellé et modifiable, alias, recherche sans accents ni casse, désactivation sans suppression, nombre de salariés rattachés. **Changement de code** réservé au rôle informatique (décision du 2026-11-29) : aperçu, confirmation qui annonce le nombre de salariés, mise à jour de tous les salariés rattachés, ancien code gardé en alias, entrée d'audit `poste_code_change` (ancien et nouveau code, nombre). Une installation neuve n'a **aucun poste** ; les 7 postes fictifs vont seulement dans la démonstration. `GET /v1/referentiels/postes` (actifs, alias avec anciens codes) : contrat `/v1` **1.2.0**. Couverture : 3 routes nouvelles en `a_couvrir` (lot 1a), seuil monté de 161 à 164 (décision du 2026-11-29 ; à couvrir avec la confirmation humaine de 0c).
  - **RGPD** : quelle donnée : le poste d'un salarié (`users.code_poste`) et la liste des postes (codes et libellés, sans personne) ; pourquoi : dotation et droits informatiques déterministes (script AD, lot 0e) ; qui la voit : la liste, le rôle informatique et les jetons `referentiels_lecture` (sans nombre ni nom) ; combien de temps : comme la fiche salarié ; comment l'effacer : la purge RGPD supprime la fiche entière (`purge.py`), donc son poste. Aucune donnée personnelle dans l'audit (codes et nombres).
  - **Vérifié** : `tests/postes_check.py` (60 PASS : droits `401`/`403` pour rh, lecture et jeton, injection de libellé, code et alias (longueurs, NUL, retour à la ligne, échappement ANSI, accents), unicité sans accents ni casse, désactivation et réactivation, changement de code avec aperçu, nombre périmé refusé, salariés mis à jour, ancien code en alias, retour à l'ancien code, audit sans nom, clé étrangère, référentiel `/v1`) ; `backend/tests/test_postes.py` ; `frontend/src/postes.test.js` ; migration `0032` en retour arrière puis en montée ; Chromium (Playwright) sur la pile de test : liste vide, liste remplie, recherche par alias, confirmation annonçant 4 salariés, code changé, aucune erreur de console.
  - **Non vérifié** : CI GitHub au moment de l'écriture. Le champ Poste de la fiche salarié et `code_poste` dans `/v1` arrivent dans la demande de fusion suivante.
- **Chaîne de certification du sceau des PDF et procédure de remplacement du certificat (`backend/app/signing.py`, `backend/app/routers/parametres.py`, `backend/app/main.py`, `backend/tests/test_signing.py`, `tests/signature_check.py`, `docs/INSTALLATION.md`, `SECURITY.md`, `README.md`, `docs/captures/parametrage-etat-scellement.png`, E2a, #163)** : nouveau fichier facultatif `kikan-chain.pem` dans `KIKAN_CERT_DIR` (volume `kikan_certs`) : les certificats des AC intermédiaires et de la racine, embarqués dans chaque PDF scellé (`ca_chain_files` de pyHanko). Sans ce fichier, rien ne change. La chaîne est relue et vérifiée à chaque scellement et au démarrage, maillon par maillon : l'AC émettrice du certificat doit y figurer, chaque signature d'AC doit se vérifier, chaque AC doit être dans sa période de validité, aucun certificat en trop, aucune clé privée dans le fichier. Une chaîne illisible ou qui ne correspond pas est **ignorée** (scellement avec le certificat seul, jamais bloquant) et signalée une fois par changement dans les journaux de l'API (motif, noms d'AC et nombres seulement, jamais la clé ni le contenu du fichier). `GET /parametres/etat` gagne le champ `chaine` (`etat` : `absente`, `valide` ou `invalide`, `certificats`, `emetteurs`, `message`) ; `certificat.auto_signe` indique déjà « non auto-signé ». `docs/INSTALLATION.md` (étape 8) décrit le remplacement du certificat auto-signé par un certificat d'AC : type de certificat, fichiers PEM et droits `0600`, extraction depuis un PKCS#12, contrôle clé et certificat, sauvegarde (le volume est déjà sauvegardé en entier), copie par un conteneur jetable, contrôle dans Paramétrage, retour arrière ; ligne ajoutée au dépannage. Aucune variable d'environnement nouvelle (`.env.example` inchangé), aucune migration, aucune route nouvelle, interface inchangée. Sécurité : aucune surface nouvelle (lecture d'un fichier du volume déjà monté, champ en lecture seule sur une route réservée à l'informatique). RGPD : aucune donnée personnelle (noms d'AC seulement).
  - **Vérifié** : `tests/signature_check.py` (51 PASS, dont 11 nouveaux, sur une AC racine, une AC intermédiaire et un certificat fictifs générés pendant le test : sans fichier, état `absente` et un seul certificat dans le PDF ; avec chaîne, état `valide`, « non auto-signé », le PDF embarque les 3 certificats et pyHanko valide la signature avec la seule racine comme ancre de confiance (`INTACT:TRUSTED,UNTOUCHED`) ; fichier illisible et chaîne d'une autre AC : état `invalide` avec motif, sans le contenu du fichier, et scellement maintenu avec le certificat seul ; certificat d'origine remis en place) ; 19 tests pytest (`analyser_chaine` : ordre, chaîne partielle, AC absente, AC en trop, AC usurpée avec le même nom, AC expirée, fichiers illisibles, clé privée refusée sans être citée, certificat auto-signé ; journal une seule fois et sans contenu ; PDF scellé avec et sans chaîne) ; PDF scellé avec chaîne fictive relu hors de Kikan : `openssl pkcs7 -print_certs` y lit les 3 certificats et `openssl verify` valide le chemin avec la seule racine, PDF ouvert par pypdfium2 ; procédure de l'étape 8 rejouée telle quelle sur la pile de test (`docker inspect`, conteneur `alpine`, propriétaire `10001`, droits `0600`) ; suite complète `tests/run_all.sh` sur une pile de test séparée (55 suites, 2 983 PASS, 0 FAIL, dont `pytest_backend` 220 PASS ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans `python:3.12-slim` (22 PASS, 0 échec) ; pyflakes et Bandit sans signalement ; capture `parametrage-etat-scellement.png` faite sur la pile de test avec un certificat fictif.
  - **Non vérifié** : aucun essai avec un vrai certificat d'AC du commerce (ni avec un PKCS#12 réel) ni dans Adobe Acrobat Reader ; la révocation (CRL, OCSP) n'est pas embarquée ; l'écran *Etat du scellement* n'affiche pas encore l'état de la chaîne (le champ est dans l'API, l'ajout d'une ligne à l'écran est une question ouverte) ; CI GitHub au moment de l'écriture.
- **Écran des jetons d'API : droit de lecture des référentiels et mode strict modifiable (`frontend/src/pages/Parametres.jsx`, `frontend/src/jetons.js`, `frontend/src/jetons.test.js`, `backend/app/routers/integrations.py`, `docs/api/couverture-v1.yml`, `tests/api_couverture_check.py`, `tests/mode_strict_check.py`, `docs/API.md`, `docs/GUIDE-UTILISATEUR.md`, `docs/captures/parametrage-integrations.png`, lot 0b-1, maquette validée le 2026-11-29)** : à la création d'un jeton, case « Lire les referentiels » (`referentiels_lecture`) cochée par défaut et choix « Valeurs hors referentiel » par boutons radio, *Strict* présélectionné, avec une phrase d'aide sous chaque choix (reprise en infobulle). Liste des jetons : colonne **Mode** (pastille `strict` ou `souple`, infobulle) et bouton « Passer en souple » ou « Passer en strict » avec fenêtre de confirmation (le passage en souple est signalé comme un risque). Nouvelle route interne `PUT /integrations/tokens/{token_id}/mode` : rôle `informatique` seulement, contrôlé côté serveur (`403` pour les autres rôles, `401` pour tout jeton d'API, qui ne change donc pas son propre mode), corps limité à `mode_strict` (booléen JSON strict, tout autre champ refusé en `422`), `404` jeton inconnu, `409` jeton révoqué, renvoyer le même mode ne change rien ; chaque changement est tracé (`jeton_api_mode_modifie` : nom du jeton, ancien et nouveau mode, jamais le jeton ni son empreinte). La route est une exclusion `acces-machine` de `couverture-v1.yml` (une IA n'élargit pas un accès machine), avec une note de risque ; seuil `a_couvrir` inchangé (161) et contrat `/v1` inchangé (1.1.0). Sécurité et RGPD : moindre privilège côté serveur, aucune donnée personnelle nouvelle, aucun secret dans le journal.
  - **Vérifié** : `tests/mode_strict_check.py` (78 PASS, dont 29 nouveaux : passage en souple puis en strict avec effet réel sur une valeur inconnue, audit avec ancien et nouveau mode et sans jeton, même mode sans audit, 6 corps invalides, `404`, `403` pour `rh` et `lecture` même sur un jeton inconnu, `401` pour le jeton lui-même et pour un autre jeton, `401` sans authentification, `409` jeton révoqué) ; 7 tests unitaires du frontend (54 au total) ; suite complète `tests/run_all.sh` sur une pile de test séparée (55 suites vertes, 2 953 PASS, 0 FAIL ; `hygiene_check` rejoué dans `python:3.12-slim` : 22 PASS, 0 FAIL) ; vérification dans Chromium (Playwright) sur la même pile avec des données fictives : 19 contrôles (case et radios par défaut, textes d'aide, infobulles, création en strict, confirmation, annulation, passage en souple puis en strict, colonne Mode) ; capture `parametrage-integrations.png` refaite sur cette pile, données fictives.
  - **Non vérifié** : CI GitHub au moment de l'écriture ; l'affichage réel de l'infobulle native au survol (seul l'attribut `title` est contrôlé : un navigateur sans souris ne l'affiche pas, d'où le texte d'aide visible) ; la suite complète a tourné avant le dernier ajustement d'affichage (libellé court du droit dans la liste, bouton sur une ligne), revérifié par les tests unitaires, le build et Playwright. Constaté, hors lot : l'attribut `pattern` du champ « Systeme d'origine » (déjà sur `main`) est rejeté par Chrome (expression invalide en mode `v`), donc ce champ n'est contrôlé que par le serveur : à corriger dans une demande de fusion séparée.
- **Mode strict des jetons d'API (`backend/migrations/versions/0031_api_token_mode_strict.py`, `backend/app/models.py`, `backend/app/routers/integrations.py`, `backend/app/integration.py`, `backend/app/catalogs.py`, `backend/app/referentiels.py`, `backend/app/routers/api_v1.py`, `backend/app/openapi_v1.py`, `docs/api/guide-llm-v1.md`, `tests/mode_strict_check.py`, `tests/run_all.sh`, `backend/tests/test_referentiels.py`, `docs/API.md`, `docs/GUIDE-UTILISATEUR.md`, `SECURITY.md`, `docs/PUBLIER.md`, lot 0b-1, #160)** : nouvel attribut de jeton `mode_strict` (migration `0031`, **faux pour tous les jetons existants**, vrai par défaut à la création d'un jeton neuf, `mode_strict: false` pour un jeton souple ; affiché dans la liste des jetons). Avec un jeton strict, l'API `/v1` ne crée plus rien dans les listes : un `service` de salarié ou un `type` de matériel absent des valeurs **actives** est refusé (`resultat: refuse`, `message: "Valeur hors referentiel : service"` ou `... : type`), la liste ne change pas et aucune fiche ni aucun lien n'est créé ; la casse est ignorée (graphie du référentiel reprise), un champ absent ou blanc est accepté, une fiche déjà liée n'est pas complétée avec une valeur inconnue, la simulation (`dry_run`) refuse de même. Une valeur avec un caractère de contrôle ou de plus de 100 caractères ne peut pas figurer dans un référentiel : refusée sans interroger la base (`libelle_acceptable`). Un jeton souple garde le comportement actuel (valeur inconnue ajoutée à la liste). Le connecteur GLPI n'est pas concerné. **Changement visible** : un jeton créé depuis l'écran *Intégrations* est désormais strict, sans que l'écran l'indique (le choix du mode à la création arrive avec l'interface, après validation de la maquette `kikan-0b1-maquette-jeton.html`). Contrat `/v1` inchangé (1.1.0 : le motif de refus est un texte du champ `message` existant) ; guide LLM : une règle de plus (environ **2 217 tokens**, contre 2 142 avec la PR précédente). Aucune donnée personnelle nouvelle, aucune route nouvelle, aucune capture (interface inchangée).
  - **Vérifié** : appels HTTP réels sur une pile de test séparée (même valeur inconnue : refusée avec un jeton strict, créée avec un jeton souple, puis acceptée par le jeton strict une fois présente) ; migration `0031` sur une base à l'état `0030` : jeton existant à `mode_strict = faux`, insertion brute sans mode à faux, retour arrière puis remontée sans erreur ; `tests/mode_strict_check.py` (49 PASS : mode à la création, refus de service et de type, liste et version inchangées, casse, valeur désactivée, simulation, fiche déjà liée, lot, 8 injections de libellé sur le service et sur le type dont NUL, retour à la ligne et balise, 101 caractères en `422`, jeton souple conservé, `403` sans le droit d'écriture, journal sans jeton ni valeur refusée) ; 33 tests pytest de plus (`libelle_acceptable`) ; `tests/api_check.py` crée désormais ses jetons en mode souple (comportement historique vérifié, 88 PASS) ; contrat OpenAPI inchangé à l'octet ; suite complète `tests/run_all.sh` sur une pile de test séparée et vierge (55 suites, 2 924 PASS, 0 FAIL, dont `pytest_backend` 201 PASS ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec) ; pyflakes et Bandit sans signalement sur le code de l'application (seul `urlopen` des suites de test, B310).
  - **Non vérifié** : CI GitHub au moment de l'écriture ; l'attribut `mode_strict` n'est pas dans `GET /v1/me` (ce serait un ajout au contrat, donc une version mineure de plus) : un assistant ne connaît le mode de son jeton que par le refus ; le choix du mode dans l'écran de création de jeton et la colonne « Mode » sont en maquette seulement ; passer un jeton existant de souple à strict n'est pas possible sans le recréer.
- **Référentiels en lecture sur l'API /v1 (`backend/app/referentiels.py`, `backend/app/routers/api_v1.py`, `backend/app/apitoken.py`, `backend/app/openapi_v1.py`, `docs/api/openapi-v1.json`, `docs/api/guide-llm-v1.md`, `docs/api/couverture-v1.yml`, `tests/referentiels_check.py`, `tests/openapi_v1_check.py`, `tests/run_all.sh`, `backend/tests/test_referentiels.py`, `docs/API.md`, `docs/TICKETS.md`, lot 0b-1, #160)** : nouvelle route `GET /v1/referentiels/{type}` pour `services`, `types-materiel`, `categories-besoin`, `natures-ticket` et `entites`, avec le nouveau droit de jeton `referentiels_lecture`. Réponse `{type, version, elements: [{code, libelle, alias}]}`, valeurs actives seulement ; `entites` ne liste que le périmètre du jeton (sous-entités comprises). `version` est l'empreinte du contenu renvoyé : elle change à chaque modification de la liste, sans colonne ni migration, et elle est reprise dans l'en-tête `ETag` ; `If-None-Match` donne `304` sans corps si rien n'a changé. Codes : `200`, `304`, `401`, `403` sans le droit (contrôlé avant le type et avant l'ETag), `404` type inconnu, `429`. Contrat `/v1` en **1.1.0** (ajout compatible, vérifié par oasdiff) ; guide LLM régénéré, avec une règle « lire le référentiel avant d'écrire, renvoyer l'ETag » (environ **2 142 tokens**, contre 1 957 avant, estimation caractères divisés par 4). Couverture : 6 routes internes passent en `v1` (`GET /users/catalogue/services`, `GET /assets/catalogue/types`, `GET /besoins/categories`, `GET /parametres/types`, `GET /parametres/services`, `GET /parametres/categories-besoin`, valeurs actives seulement) ; `GET /besoins/choix` passe au lot `0d-2` (ses gammes viendront avec les besoins RH) ; le lot `0b-1`, sans route restante, est retiré ; seuil `a_couvrir` de 167 à **161**. L'écran *Intégrations* ne propose pas encore la case du nouveau droit (maquette à valider) : en attendant, le droit se donne par la route interne de création de jeton. Aucune donnée personnelle (noms de listes de paramétrage et codes d'entité), aucun identifiant interne ni compteur d'usage ; aucune capture (interface inchangée).
  - **Vérifié** : appels HTTP réels sur une pile de test séparée (`200` avec `ETag`, `304` sans corps avec le même `ETag`, `401`, `403` sans le droit, `404` pour `postes`) ; `tests/referentiels_check.py` (46 PASS : droits, types inconnus, forme de chaque type, périmètre des entités et sous-entités, version stable puis changeante, ETag, `304`, liste d'ETags, forme faible, aucun jeton dans le journal) ; 32 tests pytest des fonctions pures (`version_liste`, `etag`, `etag_correspond`, `par_nom`) ; garde `oasdiff` en local : 1.0.0 vers 1.1.0, 0 rupture ; suite complète `tests/run_all.sh` sur une pile de test séparée et vierge (54 suites, 2 842 PASS, 0 FAIL, dont `pytest_backend` 168 PASS ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec) ; pyflakes sans signalement ; Bandit : seul `urlopen` des suites de test (B310, même motif que les suites existantes).
  - **Non vérifié** : CI GitHub au moment de l'écriture ; le droit `referentiels_lecture` n'est pas encore sélectionnable dans l'écran *Intégrations* (maquette `kikan-0b1-maquette-jeton.html` à valider) ; l'`ETag` ne sert qu'à un client qui le garde (les réponses restent `Cache-Control: no-store`) ; le mode strict arrive dans la demande de fusion suivante.
- **Socle de tests unitaires du backend avec pytest (`backend/tests/`, `backend/pytest.ini`, `backend/requirements-dev.txt`, `.github/workflows/ci.yml`, `tests/run_all.sh`, `tests/hygiene_check.py`, `README.md`, `docs/PUBLIER.md`, `SECURITY.md`, E6a, #165)** : premiers tests unitaires du backend, sur des fonctions pures, sans base de données ni réseau : nommage des PDF scellés (`docname.py` : `ascii_maj`, `acronyme_defaut`, `normaliser_acronyme`, `cle_sans_nom`, fuseau et jour local), bornes de longueur des champs texte (`models._borne` et son branchement dans les modèles salarié, entité et application) et garde des serveurs sortants (`netguard.py` : adresses interdites, IPv4 dans IPv6, crochets, noms résolus par un faux DNS ; toute résolution réelle fait échouer le test). 136 tests, cas limites compris (valeurs vides, accents, pleine chasse, idéogrammes, caractères de chemin, limite exacte et limite plus un, heure d'été). Nouvelle tâche CI « Tests unitaires du backend (pytest) » ; `tests/run_all.sh` les rejoue aussi (`bash tests/run_all.sh pytest_backend` pour eux seuls) dans un conteneur jetable tiré de l'image de l'API de test, en lecture seule et sans privilège, pytest étant installé dans son `/tmp`. `tests/hygiene_check.py` étend aux fichiers de `backend/tests/` la règle ASCII et l'en-tête de licence. **Dépendance nouvelle, de développement seulement** (jamais dans l'image de production : `backend/Dockerfile` n'installe que `requirements.txt`) : pytest 9.2.0 (licence MIT, source officielle `github.com/pytest-dev/pytest`, publié le 2026-10-27) et ses dépendances figées : pluggy 1.7.0 (MIT), iniconfig 2.3.1 (MIT), packaging 26.3 (Apache-2.0 ou BSD-2-Clause ; 26.4, publiée depuis moins de 7 jours, est écartée), Pygments 2.21.0 (BSD-2-Clause), colorama 0.4.6 (BSD-3-Clause, sous Windows seulement). Chaque version a été publiée au moins 7 jours avant son adoption. `pip-audit` contrôle désormais aussi `requirements-dev.txt` en CI ; Dependabot suit déjà le dossier `backend`. Aucun changement de l'application, aucune route, aucune donnée personnelle (noms et adresses fictifs) ; pas de capture (pas d'interface).
  - **Vérifié** : 136 tests passent dans `python:3.12-slim` ; chaque fichier de tests détecte des défauts fabriqués (borne `>=` au lieu de `>` : 9 échecs ; contrôle link-local retiré : 11 ; IPv4 dans IPv6 non dépliée : 1 ; acronyme complété à 2 lettres : 6 ; acronyme accepté avec chiffres : 2 ; tirets gardés aux bouts : 5) ; `pip-audit` sans vulnérabilité sur `requirements-dev.txt` ; suite complète `tests/run_all.sh` sur une pile de test séparée et vierge (53 suites, 2 764 PASS, 0 FAIL, dont `pytest_backend` 136 PASS ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec) ; pyflakes sans signalement ; Bandit sans signalement hors `assert` des tests pytest (B101, attendu) et deux `0.0.0.0` de données de test annotés `nosec B104` ; `actionlint` et `zizmor` sans signalement.
  - **Non vérifié** : CI GitHub au moment de l'écriture ; Dependabot n'a pas encore proposé de mise à jour de `requirements-dev.txt`. Tests de l'interface dans un navigateur (Playwright) et captures générées : lots ultérieurs de #165.
- **Guide compact de l'API /v1 pour les assistants (LLM) (`backend/app/openapi_v1.py`, `scripts/export_openapi_v1.py`, `docs/api/guide-llm-v1.md`, `tests/openapi_v1_check.py`, `tests/run_all.sh`, `.gitattributes`, `docs/API.md`, `README.md`, lot 0a-2)** : nouveau fichier `docs/api/guide-llm-v1.md`, dérivé du contrat OpenAPI par `scripts/export_openapi_v1.py --guide`. En tête, les règles transverses : jeton, périmètre et `404`, `dry_run`, `id_externe` idempotent, erreurs et débit, tickets de sécurité, confirmation humaine à venir (0c), routes exclues. Puis chaque objet d'entrée et de sortie une fois, **une ligne par route** (méthode, chemin, droit, entrée, sortie, codes d'erreur, rôle) et les valeurs possibles. Taille estimée (caractères divisés par 4) : **environ 1 957 tokens, contre environ 19 907 pour `openapi-v1.json`** (10,2 fois moins). `tests/openapi_v1_check.py` échoue si le guide commité diffère de l'export (« relancez l'export »), s'il manque une route, un droit ou une règle, s'il contient une URL ou une adresse, ou s'il dépasse 20 % du contrat en tokens. Aucun changement de l'application ni du contrat.
  - **Vérifié** : guide périmé détecté (cas fabriqué) ; contrat `openapi-v1.json` inchangé à l'octet ; suite complète `tests/run_all.sh` sur une pile de test séparée et vierge (52 suites, 2 628 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec) ; pyflakes et Bandit sans signalement.
  - **Non vérifié** : le gain réel en tokens d'un assistant (l'estimation caractères divisés par 4 n'est pas un comptage par un tokeniseur) et la qualité du pilotage par un vrai LLM avec ce guide seul.
- **Garde du contrat de l'API /v1 en CI (`scripts/contrat_api_v1.py`, `.github/workflows/ci.yml`, `docs/API.md`, `docs/PUBLIER.md`, `SECURITY.md`, lot 0a-2)** : nouvelle tâche CI « Contrat API v1 ». Elle compare `docs/api/openapi-v1.json` à celui de la branche cible (ou du commit précédent sur `main`) avec **oasdiff**. Une rupture (champ retiré, type changé, route retirée) sans montée de la version majeure du contrat fait échouer la CI ; tout autre changement de l'API (ajout de route, de paramètre ou de champ) sans montée de la version mineure aussi ; une version qui recule aussi. Un changement de la seule documentation (titre, description) n'exige rien. Une base introuvable fait échouer la tâche au lieu de passer pour une première publication. La garde est d'abord testée à chaque exécution sur des copies fabriquées du document (9 cas). **Dépendance nouvelle** : oasdiff v1.39.0, licence Apache-2.0, source officielle `github.com/oasdiff/oasdiff`, image Docker officielle `tufin/oasdiff` figée par empreinte (`sha256:004bef22058ace818b61f0eb2f05efb89fc6a3882f68bf4db0b6a86f40723fe0`, version publiée le 2026-11-17, plus de 7 jours avant son adoption), lancée sans réseau ; Dependabot ne la suit pas, la mise à jour est manuelle (`docs/API.md`). Aucun changement de l'application.
  - **Vérifié** : auto-test de la garde (9 cas sur 9, dont rupture sans montée majeure refusée, ajout sans montée mineure refusé, rupture avec montée majeure acceptée) ; logique de l'étape CI rejouée en local (base `main` : compatible ; base introuvable : échec ; base sans contrat : première publication) ; `actionlint` et `zizmor` sans signalement ; suite complète `tests/run_all.sh` sur une pile de test séparée et vierge (52 suites, 2 621 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec) ; pyflakes et Bandit sans signalement.
  - **Non vérifié** : la tâche n'a encore jamais refusé une vraie demande de fusion (seulement les copies fabriquées).
- **Contrat OpenAPI versionné de l'API /v1 (`backend/app/routers/api_v1.py`, `backend/app/openapi_v1.py`, `scripts/export_openapi_v1.py`, `docs/api/openapi-v1.json`, `tests/openapi_v1_check.py`, `tests/production.override.yml`, `tests/run_all.sh`, `.github/workflows/release.yml`, `.gitattributes`, `docs/API.md`, `docs/PUBLIER.md`, `README.md`, `SECURITY.md`, lot 0a-2)** : les 15 routes `/v1` déclarent un modèle de sortie Pydantic (`response_model`) qui décrit leurs réponses **sans en changer les champs**, ainsi que leurs erreurs (`401`, `403`, `404`, `409`, `413`, `429`, modèle `Erreur`) ; le `403` des écritures sur un ticket de sécurité (`signale`, `incident` : statut, commentaires, pièces jointes) est décrit, et le droit exigé par chaque route figure dans l'extension `x-kikan-droit`. Nouvelle constante `API_V1_VERSION = "1.0.0"` (version du contrat, distincte de celle de l'application), exposée dans `info.version` du document et dans `GET /v1/me` (nouveau champ `api_version`, ajout compatible). `scripts/export_openapi_v1.py` génère `docs/api/openapi-v1.json` (chemins `/v1` seuls, clés triées, sans serveur ni exemple), joint à chaque version GitHub par `release.yml`. `tests/openapi_v1_check.py`, ajouté à `tests/run_all.sh`, échoue si le fichier commité diffère de l'export (« relancez l'export »), si une route `/v1` n'est pas décrite, si une opération n'a pas de modèle de sortie, si `x-kikan-droit` ne correspond pas au `auth.need` du code, si le `403` des tickets de sécurité manque, ou si le document contient un exemple, un serveur, une URL, une adresse e-mail ou IP ; il compare aussi les champs réels de `GET /v1/me` et `GET /v1/tickets/natures` au contrat. `tests/run_all.sh` le rejoue sur une API relancée en `KIKAN_ENV=production` : `/openapi.json`, `/docs` et `/redoc` y répondent `404`. `.gitattributes` garde le fichier en fins de ligne LF sur tous les postes (comparaison à l'octet). `docs/API.md` renvoie vers le fichier OpenAPI pour le détail des champs. Aucune route nouvelle, aucune donnée personnelle nouvelle ; pas de capture (interface inchangée).
  - **Vérifié** : réponses réelles avant et après sur la même base de test (code de `main` puis code de la branche) : 34 réponses sur 36 identiques à l'octet (lectures, simulations, erreurs `401`/`403`/`404`/`422`, `champs_ignores` et `message` compris), les 2 autres sont `GET /v1/me`, qui gagne seulement `api_version` ; formes identiques pour 10 écritures réelles ; fichier commité périmé détecté ; mode production vérifié aussi depuis l'hôte ; suite complète `tests/run_all.sh` sur une pile de test séparée (52 suites, 2 621 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec) ; pyflakes et Bandit sans signalement sur les fichiers modifiés.
  - **Non vérifié** : CI GitHub au moment de l'écriture ; la garde `oasdiff` (rupture sans montée de version) arrive dans une demande de fusion séparée ; les `422` restent décrits par le schéma de validation de FastAPI, alors que certains renvoient un message simple (signalé dans la description du document).
- **Couverture de l'API /v1 (`docs/api/couverture-v1.yml`, `tests/api_couverture_check.py`, `tests/run_all.sh`, `docs/API.md`, `README.md`, `docs/PUBLIER.md`, `SECURITY.md`, lot 0a-1)** : objectif fixé le 2026-11-28 : un assistant (LLM) doit pouvoir piloter l'entièreté de Kikan par `/v1`, sans connexion MCP (économie de tokens). Chaque route interne de l'application (204 aujourd'hui, dont les 12 routes générées par `_register` dans `parametres.py`) est déclarée avec exactement un statut : `v1` (équivalent existant, 13 routes), `exclusion` (24 routes) ou `a_couvrir` avec un lot (167 routes, seuil commité `seuil_a_couvrir: 167`, qui ne doit jamais augmenter). Une exclusion se limite à ce qu'une machine ne doit jamais faire ou qui n'a pas de sens par API, dans une liste fermée de catégories : `authentification` (12 : connexion, session web, Microsoft 365, son propre mot de passe), `signature-humaine` (9 : signature du salarié, écrans de la tablette et décision de revue d'accès), `portail-salarie` (1), `technique` (1 : sonde de disponibilité) et `acces-machine` (1 : création d'un jeton d'API) ; l'administration n'est plus une exclusion. Les lots sont déclarés dans le fichier (clé `lots`) : `0b-1`, `0d-1` à `0d-5`, puis des lots nommés après le lot 0 (`1a-referentiels-et-parametrage`, `1b-suppressions-et-reforme`, `1c-tickets-securite`, `1d-lectures-statistiques-et-recherche`, `1e-comptes-jetons-et-entites`, `1f-rgpd-audit-et-revues`, `1g-import-et-connecteurs`, `1h-exploitation`). Les 43 routes à risque élevé (suppressions, purges, comptes et rôles, jetons, entités, tickets de sécurité, revues d'accès) portent une note : elles exigeront un droit dédié et une confirmation humaine prouvée côté serveur (sous-lot 0c). Décisions de l'utilisateur du 2026-11-28 : les 4 routes qui produisent un mot de passe provisoire (création de compte, réinitialisation par l'informatique, 2 routes de compte du portail) restent à couvrir, mais seulement pour un jeton déclaré « brique locale » (LLM hébergé en local) lié aux adresses IP du serveur d'IA, règle appliquée côté serveur ; un jeton « externe » est refusé et la décision reste humaine ; même en local, le secret n'est remis qu'à l'humain sur la carte de confirmation, jamais dans la réponse API (RGPD : en local, aucune donnée personnelle ne part chez un fournisseur cloud). La création d'un jeton d'API (`POST /integrations/tokens`) est exclue dans tous les cas (nouvelle catégorie `acces-machine` : une IA ne fabrique jamais de nouvel accès machine) ; la liste et la révocation des jetons restent à couvrir. La décision de revue d'accès (`POST /revues/{revue_id}/decisions`) est exclue en `signature-humaine` (attestation, ISO 27001 A.5.18) ; le reste des revues reste à couvrir pour qu'une IA puisse analyser et signaler les anomalies. `GET /apropos` passe en `a_couvrir` (`1h-exploitation`) pour qu'un LLM puisse lire la version. Le nouveau contrôle, ajouté aux suites normales de `tests/run_all.sh`, échoue si une route n'est pas déclarée, si une entrée vise une route disparue, si une cible `v1` n'existe pas, si un lot n'est pas déclaré ou si le nombre d'entrées `a_couvrir` dépasse le seuil ; il teste d'abord le vérificateur sur une application et une couverture fictives en mémoire, dont l'acceptation de la catégorie `acces-machine`. `tests/run_all.sh` copie le fichier de couverture dans le conteneur API de test. `docs/API.md` explique l'objectif, la règle des exclusions, la règle « brique locale ou externe » des routes à secret, l'exclusion de la création de jeton, les décisions de revue humaines, les lots, le seuil et la marche à suivre quand on ajoute une route ; `README.md`, `docs/PUBLIER.md` et `SECURITY.md` mentionnent le nouveau contrôle. Pas de capture : rien ne change dans l'interface. Aucune route nouvelle, aucun changement de comportement, aucune donnée personnelle.
  - **Vérifié** : `tests/api_couverture_check.py` (29 PASS, dont 22 sur le vérificateur lui-même : route non déclarée, entrée orpheline, cible v1 inexistante, seuil dépassé, entrées mal formées, clé en double, catégorie `acces-machine` acceptée) ; suite complète `tests/run_all.sh` sur une pile de test séparée (50 suites, 2 589 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec).
  - **Non vérifié** : CI GitHub (pas encore poussé) ; 13 cas de classement restent « à confirmer » dans la page de relecture ; la règle « brique locale ou externe » n'est qu'annoncée : elle sera codée et testée en 0c et 1e.

### Corrigé
- **Le navigateur ne contrôlait pas le champ « Systeme d'origine » de l'écran des jetons d'API (`frontend/src/motifs.js`, `frontend/src/motifs.test.js`, `frontend/src/pages/Parametres.jsx`)** : depuis Chrome 114, l'attribut HTML `pattern` est compilé avec le drapeau `v` des expressions régulières, qui exige d'échapper le `-` dans une classe de caractères. Le motif `[a-z][a-z0-9_-]{1,29}` était donc rejeté (« Invalid regular expression: /[a-z][a-z0-9_-]{1,29}/v: Invalid character in character class » dans la console), le navigateur l'ignorait et laissait passer toute valeur : seul le serveur refusait (`422`). Le motif devient `[a-z][a-z0-9_\-]{1,29}`, équivalent à la règle du serveur (`TokenIn.source`, `^[a-z][a-z0-9_-]{1,29}$`), qui ne change pas. Les motifs `pattern` de l'interface sont désormais rangés dans `frontend/src/motifs.js` ; c'était le seul attribut `pattern` du frontend. Nouveau test unitaire : chaque motif se compile en mode `v` comme dans le navigateur, aucun attribut `pattern` de l'interface n'est écrit en dur hors de `motifs.js`, et le motif du système d'origine accepte et refuse les mêmes valeurs que la règle du serveur. Aucune donnée personnelle, aucune route, aucun changement visible de l'écran (pas de capture).
  - **Vérifié** : cause reproduite dans Chromium 136 (Playwright) sur une pile de test séparée avec des données fictives, image de `main` : avertissement en console et 5 valeurs invalides acceptées par le navigateur ; avec le correctif (15 contrôles) : aucun avertissement, 5 valeurs invalides bloquées (`patternMismatch`, formulaire non envoyé, aucune requête au serveur), 4 valeurs valides acceptées, jeton créé (`201`) avec une valeur valide ; 5 tests unitaires du frontend de plus (59 au total), échec du nouveau test constaté sur l'ancien motif ; build ; suite complète `tests/run_all.sh` sur une pile de test séparée (55 suites, 2 953 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans `python:3.12-slim` (22 PASS, 0 échec).
  - **Non vérifié** : le comportement dans Firefox et Safari (seul Chromium a été testé) ; CI GitHub au moment de l'écriture.
- **`tests/tickets_check.py` pouvait échouer sur une pile de test réutilisée (`tests/api_tickets_check.py` aussi corrigé)** : `tests/depart_exception_check.py` redescend les migrations sous `0025`, ce qui recrée `ticket_compteurs` à zéro ; la numérotation `TKT-AAAA-NNNN` repart alors à 1 alors que le journal d'audit, append-only, garde les entrées des exécutions précédentes. La lecture de l'audit `ticket_materiel_hors_affectation`, filtrée sur la seule référence et sans tri, pouvait renvoyer une ancienne entrée (dans `api_tickets_check`, faire passer le test à tort). Les deux tests ne lisent plus que les entrées écrites après la requête testée (borne sur l'identifiant d'audit, tri explicite) et exigent exactement une entrée. Aucun changement de l'application.
  - **Vérifié** : échec reproduit avant correction (`depart_exception_check` puis `tickets_check` sur la même pile : l'entrée d'une exécution précédente est lue), même enchaînement vert après ; suite complète sur une pile de test séparée et vierge (52 suites, 2 628 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (0 échec).
- **Deux tests de sécurité passaient à vide depuis FastAPI 0.163 (`tests/portail_demandeur_check.py`, `tests/scope_check.py`, `SECURITY.md`, `docs/TICKETS.md`)** : `app.routes` ne contient plus que les routes de premier niveau et des routeurs inclus emballés, si bien que l'inventaire « tout est 403 pour un compte `demandeur` » testait 0 route et que l'inventaire des lectures de données sans filtre de périmètre n'en voyait aucune. Les deux tests déplient désormais les routeurs inclus avec `fastapi.routing.iter_route_contexts`, comme `tests/api_couverture_check.py` (pas de module partagé : les suites sont envoyées au conteneur par l'entrée standard). Garde-fous ajoutés : au moins 150 routes vues dans chaque inventaire (179 routes appelées avec un jeton `demandeur`, 223 routes inventoriées par `scope_check`) et au moins 25 lectures de données contrôlées (30), sinon échec ; chaque test vérifie d'abord sa détection sur une application fictive avec un routeur inclus. Écarts révélés par la réparation, sans défaut de sécurité : la liste des routes publiques exemptées du portail était périmée (`/auth/sso/start`, qui n'existe plus, au lieu de `/auth/sso/login`, et `/auth/reset/config` absente) ; elle porte maintenant un motif par route, et le test vérifie que chaque route exemptée existe et n'exige pas de compte. `/besoins/categories` et `/besoins/choix`, listes de paramétrage globales sans entité ni donnée personnelle, sont exemptées du contrôle de périmètre avec leur motif, comme le catalogue. Aucun changement de l'application, aucune donnée personnelle.
  - **Vérifié** : chaque test réparé échoue sur un défaut fabriqué (route ouverte hors liste blanche : `GET /fictif-ouvert` -> 200 signalée ; lecture `/users/fictif-sans-perimetre` sans `scope_dep` signalée), puis repasse après retrait ; suite complète `tests/run_all.sh` sur une pile de test séparée (50 suites, 2 595 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins) ; `tests/hygiene_check.py` rejoué dans un conteneur Linux (22 PASS, 0 échec) ; pyflakes et Bandit sans nouveau signalement sur les deux fichiers.
  - **Non vérifié** : l'inventaire du portail ne contrôle qu'une méthode par route (GET si elle existe, comme avant) et remplace les paramètres de chemin par `1`.

### Sécurité
- **Périmètre sur le parc : suggestions de marques et de modèles, import CSV et annulation d'un lot (`backend/app/asset_catalog.py`, `backend/app/routers/assets.py`, `backend/app/importer.py`, `backend/app/routers/import_data.py`, `backend/app/import_undo.py`, `tests/perimetre_parc_check.py`, `backend/tests/test_import_perimetre.py`, `tests/scope_check.py`, `SECURITY.md`, `README.md`)** : trois défauts relevés pendant la PR `#235`.
  - `GET /assets/catalogue/marques` et `GET /assets/catalogue/modeles` ne proposent et ne comptent plus que le matériel du périmètre du compte : un compte `rh` ou `lecture` limité à une entité ne voit plus les marques, les modèles ni les nombres d'usages des autres entités (ni le matériel sans entité). Un compte global garde le comportement actuel. La graphie canonique appliquée à l'enregistrement reste calculée sur tout le parc. `tests/scope_check.py` ne les exempte plus de l'inventaire des lectures filtrées (seuls les types de matériel et les services restent des référentiels communs).
  - Import CSV et Excel (`POST /import/{kind}`) : chaque ligne est contrôlée contre le périmètre du compte, au format de rejet existant (rapport ligne par ligne, refus complet en mode strict). Matériel, salariés et applications : `entite hors de votre perimetre: CODE`, ou `code_entite obligatoire: une entite de votre perimetre est requise` pour un compte limité ; affectations et accès : un salarié, un matériel ou une application hors périmètre est `inconnu`, comme un élément inexistant.
  - Annulation d'un lot (`GET /import/lots/{id}/annulation`, `POST /import/lots/{id}/annuler`) : un compte limité n'annule qu'un lot entièrement dans son périmètre ; sinon refus complet (`409`), sans détail ni compte des éléments hors périmètre (la simulation répond `annulable: false` avec ce seul motif). Refuser plutôt qu'annuler en partie garde l'annulation « tout ou rien » du module et n'écrit rien en cas de doute.
  - L'import est réservé à l'informatique, dont la portée est toujours globale : ces contrôles sont une défense en profondeur, sans effet visible aujourd'hui. Aucune migration.
  - Doublons (numéro de série, identifiant interne), uniques sur toute la base : vérifié que le refus ne renvoie que la valeur saisie, jamais l'identifiant, l'entité ni la fiche du matériel existant (routes internes `409`, import, `/api/v1` `refuse`) ; aucun code modifié, tests de non-régression ajoutés et risque résiduel décrit dans `SECURITY.md`.
  - Aucune nouvelle donnée personnelle collectée, affichée ni conservée ; les suggestions affichées à un compte limité diminuent.
  - **Vérifié** : `tests/perimetre_parc_check.py` (50 tests : appels HTTP réels avec des comptes `rh` et `lecture` limités et globaux, des jetons `/api/v1` limité et global, et appels des routes d'import dans le processus avec une portée limitée) et 15 tests pytest des fonctions pures ; sans le correctif, 27 de ces 50 tests échouent (11 sur les suggestions, 16 sur l'import et l'annulation ; ceux des doublons passent, aucun code n'y change), `scope_check` signale les deux routes non filtrées et pytest ne trouve pas les fonctions ; suite complète `tests/run_all.sh` sur une pile de test séparée (56 suites, 3 018 PASS, 0 FAIL ; seul `hygiene_check` échoue sous Windows à cause des chemins, rejoué sous Linux) ; pyflakes et Bandit sans alerte.
  - **Non vérifié** : préproduction et production ; aucun compte informatique limité n'existe (sa portée est toujours globale), l'import et l'annulation limités ne sont donc vérifiés qu'en appelant les routes dans le processus.

## [0.9.4-rc.1] - 2026-11-28

**Pré-version corrective 0.9.4-rc.1 : à essayer avant la 0.9.4.** Regroupe les PR `#223` à `#235` fusionnées depuis la `0.9.3` (hors `#234`, cette préparation) : contrôles de périmètre et de statut du salarié (remise, signature, échange, départ, recherche du détenteur), contrôles de périmètre sur la création, la modification et la suppression d'un matériel, masquage des erreurs inattendues du stockage, conservation paramétrable du journal d'audit, correctif d'import GLPI, documentation RGPD et sauvegardes, tests de restauration. **Aucune nouvelle migration de base de données** (la base reste en `0030`). **`docker-compose.yml` et `.env.example` inchangés.** **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)).

**À savoir avant de mettre à jour** :
- **Salariés sortis** : `POST /lifecycle/depart/{id}` et `POST /assignments` refusent désormais un salarié déjà sorti (`409`) ; redéclarer le départ d'un salarié en cours de départ (correction de date) reste possible.
- **Journal d'audit** : nouveau réglage `retention_audit_mois` dans la page *RGPD*, à `0` (conservation illimitée) par défaut : rien ne change tant qu'il n'est pas modifié ; la purge reste manuelle.

**Procédure de mise à jour** : faire une sauvegarde ([SAUVEGARDE.md](docs/SAUVEGARDE.md)), mettre `KIKAN_VERSION=0.9.4-rc.1` dans `.env`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.9.4-rc.1` sous Linux).

**Vérifié** : intégration continue verte sur `main` (`c2709a1`, CI et CodeQL) et sur chaque PR regroupée (`#223` à `#233` et `#235`, 11/11 contrôles dont CodeQL, pile complète de tests et sauvegarde/restauration de bout en bout) ; suite complète `tests/run_all.sh` sur une pile de test séparée après `#235` (49 suites, 2560 tests, 0 échec) et `hygiene_check` rejoué dans un conteneur Linux (21 tests, 0 échec).

**Non vérifié en conditions réelles** : validation de la `0.9.4-rc.1` sur la préproduction, purge du journal d'audit sur une instance réelle, import contre un vrai serveur GLPI, restauration sur le vrai serveur de production, moteurs SMB, SharePoint et DocuWare réels.

### Ajouté
- **Conservation paramétrable et purge manuelle du journal d'audit (`backend/app/purge.py`, `backend/app/routers/rgpd.py`, `frontend/src/pages/Rgpd.jsx`, `docs/RGPD.md`, `tests/purge_check.py`, `tests/security_check.py`, PR `#230`)** : nouveau réglage `retention_audit_mois` dans la page *RGPD* (`0` = illimitée par défaut pour ne rien changer aux installations existantes, sinon `6` à `120` mois). La prévisualisation est intégrée à `GET /rgpd/purge-preview` (`audit_count`, `audit_date_limite`, `retention_audit_mois`) et la purge manuelle passe par `POST /rgpd/purge-audit` (réservée au rôle `informatique`, refus `409` si `0`, date limite recalculée côté serveur en UTC, suppression et entrée `audit_purge` sans donnée personnelle dans la même transaction).
  - **Vérifié** : `tests/purge_check.py` (droits `401`/`403` sur anonyme/`rh`/`lecture`/`demandeur`, bornes `422`/`200`, `409` si `0`, aperçu et purge sélective sur `kiktest`), `tests/security_check.py`, `npm test` et `npm run build` du frontend, CI GitHub.
  - **Non vérifié en conditions réelles** : exécution manuelle sur l'instance de production.

### Corrigé
- **Import GLPI : éviter le double suffixe `nom-ANNÉE-ANNÉE` (`backend/app/glpi.py`, `tests/glpi_check.py`, `docs/GLPI.md`, PR `#229`)** : dans `interne_libre`, lorsqu'un nom de poste GLPI se termine déjà par `-ANNÉE` (année en cours) et que cet identifiant est déjà pris dans Kikan, l'aperçu et l'import proposent directement `nom-2`, `nom-3`, etc. (au lieu de `nom-ANNÉE-ANNÉE`). Les noms terminés par une autre année conservent le comportement actuel (`nom-AUTRE-ANNÉE`).
  - **Vérifié** : `tests/glpi_check.py` sur `kiktest` avec le faux GLPI intégré et en CI GitHub.
  - **Non vérifié en conditions réelles** : import contre un vrai serveur GLPI.

### Documentation
- **Paramètres RGPD et recommandations de sauvegardes hors serveur (`docs/RGPD.md`, `docs/modeles/registre-traitements-rgpd.md`, `docs/SAUVEGARDE.md`, `#168`, `#170`, PR `#231`)** :
  - `docs/SAUVEGARDE.md` (`#168`) : reformule la section en recommandations adaptées à chaque infrastructure (sans choix imposé par le projet) et met en avant les mises en garde NAS même bâtiment (incendie/vol) et alignement S3 Object Lock sur la conservation.
  - `docs/RGPD.md` et `docs/modeles/registre-traitements-rgpd.md` (`#170`) : remplace le tableau par *Paramètres à définir par chaque organisation* (valeurs par défaut, emplacement des réglages page *RGPD* / `.env`, décision du responsable de traitement et de son DPO), consigne la position du DPO du projet (2026-11-28 : toutes les durées doivent être paramétrables) et met à jour les mentions du modèle de registre.
- **Procédure de contrôle d'import GLPI (`docs/GLPI.md`, `tests/glpi_check.py`, `#169`, PR `#227`)** : ajoute la procédure pas à pas pour un vrai GLPI (sauvegarde préalable, simulation *Lire GLPI*, import progressif, contrôle interface et requêtes SQL des doublons `nom-ANNÉE` / `nom-ANNÉE-2` / doubles suffixes, actions correctives) et complète `tests/glpi_check.py` (3 occurrences dans un même lot et nom déjà suffixé par l'année).
  - **Vérifié** : `tests/glpi_check.py` avec le faux GLPI intégré sur `kiktest` et en CI GitHub.
  - **Non vérifié en conditions réelles** : import contre un vrai serveur GLPI.
- **Points RGPD à valider avec le DPO (`docs/RGPD.md`, `docs/modeles/registre-traitements-rgpd.md`, `#170`, PR `#226`)** : ajout d'un tableau de décisions ouvertes pour le DPO (conservation du journal d'audit, AIPD et critères, durée des sauvegardes, bases légales par traitement T-01 à T-05), avec proposition par défaut, argument, impact technique dans Kikan (réglage existant ou à coder) et case de décision laissée vide ; ajout de la fiche **T-05** (tickets d'assistance, portail salarié et documentation des violations art. 33.5) au modèle de registre des traitements.
- **Sauvegardes hors serveur (`docs/SAUVEGARDE.md`, `#168`, PR `#225`)** : ajout d'un comparatif classé de trois options de copie hors serveur (partage SMB / NAS interne, stockage objet S3, disque externe en rotation), de la conservation par défaut proposée (30 jours + 1 par mois sur 12 mois, rappel RGPD) et du périmètre à coder selon l'option retenue.

### Tests
- **Garde-fou `KIKAN_PREFIX` dans `tests/backup_check.py` (PR `#228`)** : refuse désormais de s'exécuter (code de sortie non nul) si `KIKAN_PREFIX` n'est pas défini explicitement (évite de viser une pile `kikan` par défaut) ; CI (`ci.yml`) et `docs/SAUVEGARDE.md` alignés sur `KIKAN_PREFIX=kiktest`.
- **Restauration complète depuis une sauvegarde chiffrée (`tests/backup_check.py`, `tests/backup_seed.py`, `docs/SAUVEGARDE.md`, `#167`, PR `#224`)** : complète la suite de sauvegarde/restauration pour démarrer un conteneur API jetable (`kikan-dr-api`) sur l'instance vierge restaurée (`kikan-dr-db` + volumes restaurés), vérifier `/health`, la connexion, les comptages (`users`, `assets`, `assignments`) et le téléchargement d'un PDF signé (`GET /assignments/{id}/document`, en-tête `%PDF-` et empreinte SHA-256 identique), avant nettoyage complet des conteneurs, volumes et clés de test.
  - **Vérifié** : `tests/backup_check.py` sur la pile jetable `kiktest` avec données fictives (48/48 PASS, `ECHECS: 0`) et CI GitHub (job sauvegarde et restauration de bout en bout).
  - **Non vérifié en conditions réelles** : restauration sur le vrai serveur de production.

### Sécurité
- **Périmètre et statut du salarié sur la remise, la signature, l'échange et le départ (`backend/app/routers/assignments.py`, `backend/app/routers/lifecycle.py`, `tests/perimetre_salarie_check.py`, PR `#232`)** :
  - `POST /lifecycle/depart/{id}` refuse un salarié déjà sorti (`409`) : il n'est plus repassé « en départ ». Redéclarer le départ d'un salarié en cours de départ (correction de date) reste possible.
  - `POST /assignments` contrôle le périmètre du salarié (`404` identique à un salarié inexistant) et refuse une remise à un salarié sorti (`409`) ; le salarié est verrouillé, comme pour l'échange.
  - `POST /assignments/{id}/sign` et `POST /assignments/echange` contrôlent le périmètre (`404` identique à une ressource inexistante) avec les helpers existants `visible_assignment` et `visible_user`.
  - Ces routes sont réservées à l'informatique, dont la portée est toujours globale : les contrôles de périmètre y sont une défense en profondeur ; le refus des salariés sortis change, lui, le comportement observable.
  - Aucune nouvelle donnée personnelle collectée, affichée ni conservée.
  - **Vérifié** : `perimetre_salarie_check` (20 tests : refus hors périmètre identique à l'inexistant, refus des salariés sortis, cas nominaux) et suite complète `tests/run_all.sh` sur une pile de test séparée (49 suites, 2506 tests, 0 échec) ; `hygiene_check` rejoué dans un conteneur Linux (22 tests, 0 échec).
  - **Non vérifié en conditions réelles** : préproduction et production.
- **Périmètre sur la recherche du détenteur d'un matériel (`backend/app/routers/assignments.py`, `tests/perimetre_salarie_check.py`, PR `#233`)** : `GET /assignments/detenteur/{asset_id}` contrôle désormais le périmètre du matériel et celui du salarié qui le détient ; un matériel ou un détenteur hors périmètre reçoit la même réponse `404` qu'un matériel inexistant ou sans détenteur, sans révéler son existence ni le nom du salarié.
  - La route est réservée à l'informatique, dont la portée est toujours globale : c'est une défense en profondeur, sans changement observable pour les comptes existants.
  - Aucune nouvelle donnée personnelle collectée, affichée ni conservée.
  - **Vérifié** : `perimetre_salarie_check` (28 tests, dont matériel hors périmètre, détenteur hors périmètre, les deux à la fois, matériel inexistant et cas nominaux) ; test de mutation (correctif sans ses contrôles : les 3 cas hors périmètre renvoient `200` avec le nom du salarié et le test échoue) ; suite complète `tests/run_all.sh` sur une pile de test séparée (49 suites, 2542 tests, 0 échec) ; `hygiene_check` rejoué dans un conteneur Linux (22 tests, 0 échec).
  - **Non vérifié en conditions réelles** : préproduction et production.
- **Périmètre sur la création, la modification et la suppression d'un matériel (`backend/app/routers/assets.py`, `tests/perimetre_salarie_check.py`, PR `#235`)** :
  - `PUT /assets/{id}` et `DELETE /assets/{id}` : un matériel hors périmètre reçoit la même réponse `404` (« Actif introuvable ») qu'un matériel inexistant, sans révéler son existence ; même contrôle que `GET /assets/{id}`, désormais partagé.
  - `POST /assets` et `PUT /assets/{id}` : une entité cible hors périmètre (ou absente pour un compte limité) est refusée en `403`, comme pour les salariés (`require_in_scope`) : la requête nomme elle-même l'entité. Un matériel ne peut donc ni sortir du périmètre ni y entrer depuis une autre entité.
  - Ces routes sont réservées à l'informatique, dont la portée est toujours globale : c'est une défense en profondeur, sans changement observable pour les comptes existants.
  - Aucune nouvelle donnée personnelle collectée, affichée ni conservée.
  - **Vérifié** : `perimetre_salarie_check` (46 tests, dont 18 nouveaux : hors périmètre `404` identique à l'inexistant, entité cible interdite `403`, cas nominaux avec un compte global et un compte limité) ; test de mutation (contrôles retirés : 10 tests échouent, création, modification et suppression hors périmètre acceptées) ; suite complète `tests/run_all.sh` sur une pile de test séparée (49 suites, 2560 tests, 0 échec) ; `hygiene_check` rejoué dans un conteneur Linux (21 tests, 0 échec, validation YAML ignorée faute de PyYAML) ; pyflakes sur les fichiers modifiés (0 alerte) ; Bandit (0 alerte sur `assets.py`, 2 alertes `B310` préexistantes sur l'appel `urlopen` du test, adresse fixée par l'environnement de test).
  - **Non vérifié en conditions réelles** : préproduction et production.
- **Masquage des erreurs inattendues du stockage (`backend/app/filestore.py`, PR `#223`)** : corrige les 3 alertes CodeQL `py/stack-trace-exposure` sur `backend/app/routers/storage_admin.py` ; les `StorageError` conservent leur message métier lisible sans secret, tandis que toute autre exception est journalisée côté serveur (`log.exception`) et remplacée dans les réponses API par un message générique.
  - **Vérifié** : `security_check` (incluant le test d'erreur inattendue `RuntimeError` et `StorageError` sur `/storage/test`, `/storage/sync` et `/storage/pieces-jointes/test`), `documents_check` SharePoint et DocuWare sur `kiktest`, et CI GitHub (dont CodeQL).
  - **Non vérifié en conditions réelles** : moteurs SMB, SharePoint et DocuWare réels.

## [0.9.3] - 2026-11-28

Version corrective consolidant la pré-version `0.9.3-rc.1` (PR `#216` à `#220`). **Aucune nouvelle migration de base de données** (la base reste en `0030`).

**À savoir avant de mettre à jour** :
- **LDAP + SSO** : si la connexion Microsoft 365 est active avec `mode_local = secours`, les comptes LDAP qui ne sont pas des comptes de secours sont désormais refusés (`401`) à la connexion par mot de passe ; vérifier ce réglage avant la mise à jour.
- **API `/v1`** : `statut`, `commentaires` et `pieces-jointes` renvoient `403` sur les tickets de sécurité (`signale` ou `incident`).
- **API `/v1` users** : un homonyme hors du périmètre du jeton n'est plus signalé ; la fiche est créée dans l'entité du jeton.

**Procédure de mise à jour** : faire une sauvegarde ([SAUVEGARDE.md](docs/SAUVEGARDE.md)), mettre `KIKAN_VERSION=0.9.3` dans `.env`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.9.3` sous Linux) ; remplacer `docker-compose.yml` sur les déploiements utilisant une copie pour pouvoir configurer `KIKAN_TRUSTED_PROXIES` (sinon la valeur par défaut RFC 1918 / ULA s'applique).

**Vérifié** : intégration continue verte sur `main` (`7a34a92`) et chaque PR regroupée (`#216` à `#220`, 11/11 contrôles dont CodeQL, pile complète de tests et sauvegarde/restauration de bout en bout), suites API et intégrations sur `kiktest` (48/48), build et tests frontend (47/47), et validation réelle de la `0.9.3-rc.1` sur la préproduction (2026-11-28) : mise à jour, connexion et fonctionnement conformes.

**Non vérifié en conditions réelles** : comportement derrière un vrai reverse proxy de production, serveurs DocuWare et SharePoint réels, annuaire LDAP/AD réel couplé au SSO Entra ID.

### Sécurité
- **Durcissement API `/v1`, SSO et `client_ip` (lot 1, PR `#217`)** :
  - `POST /v1/tickets/{reference}/statut`, `/commentaires` et `/pieces-jointes` renvoient `403` sur les tickets de sécurité (`signale` ou `incident`), aligné avec le masquage en lecture (`backend/app/routers/api_v1.py`, `docs/API.md`).
  - `integration.upsert_user` et `match_user` filtrent la recherche par nom (`how == "nom"`) sur le périmètre du jeton et ignorent toute correspondance par nom hors périmètre (évite toute fuite d'existence ou d'ID inter-entités ; les correspondances par lien, matricule ou e-mail hors périmètre restent refusées).
  - SSO : `sso_policy.is_active` revérifié sur `/auth/sso/callback` (redirection `/login?sso_erreur=desactive`, message dédié dans `frontend/src/pages/Login.jsx`) et `/auth/sso/exchange` (sans compter d'échec dans `login_limiter`), appel de `login_limiter.success` sur échange valide, et limitation de débit dédiée (`429`) sur `GET /auth/sso/login`.
  - `client_ip()` (`backend/app/auth.py`) : `X-Real-IP` accepté uniquement depuis un proxy de confiance (`KIKAN_TRUSTED_PROXIES` dans `docker-compose.yml` et `.env.example`, plages privées RFC 1918 / ULA par défaut, `none` ou liste CIDR) et validé comme adresse IP (`README.md`, `SECURITY.md`).
- **Durcissement connecteurs SSRF et LDAP + SSO (lot 2, PR `#217`)** :
  - `storage_docuware.py` : validation de `IdentityServiceUrl` (`https` toujours accepté, `http` uniquement si `KIKAN_DOCUWARE_URL` est en `http`, absence d'identifiants dans l'URL, contrôle `netguard.probleme_hote`).
  - `storage_sharepoint.py` : validation du schéma, de l'absence d'identifiants dans l'URL et de `netguard.probleme_hote` sur `uploadUrl` et `Location` (302).
  - `ldap_auth.py` : `auto_referrals=False` explicite sur `ldap3.Connection`.
  - `routers/auth.py` : avec SSO actif en `mode_local = secours`, les comptes non secours (et inexistants) sont refusés en `401` uniforme avant tout appel à l'annuaire AD (avec vérification maintenue après résolution pour les comptes créés automatiquement).

### Documentation
- **README et `.env.example` (PR `#216`, `#219`)** : alignement du descriptif avec le périmètre `v0.9` et ajout de `KIKAN_TRUSTED_PROXIES` dans `.env.example`.

## [0.9.3-rc.1] - 2026-11-28

**Pré-version corrective 0.9.3-rc.1 : à essayer avant la 0.9.3.** Regroupe le durcissement sécurité issu de l'audit de la `0.9.2` (PR `#217`) et la mise à jour du README (PR `#216`). **Aucune nouvelle migration de base de données** (la base reste en `0030`).

**A savoir avant de mettre a jour** :
- **LDAP + SSO** : si la connexion Microsoft 365 est active avec `mode_local = secours`, les comptes LDAP qui ne sont pas des comptes de secours sont désormais refusés (`401`) à la connexion par mot de passe ; vérifier ce réglage avant la mise à jour.
- **API `/v1`** : `statut`, `commentaires` et `pieces-jointes` renvoient `403` sur les tickets de sécurité (`signale` ou `incident`).
- **API `/v1` users** : un homonyme hors du périmètre du jeton n'est plus signalé ; la fiche est créée dans l'entité du jeton.

**Procédure de mise à jour** : faire une sauvegarde ([SAUVEGARDE.md](docs/SAUVEGARDE.md)), mettre `KIKAN_VERSION=0.9.3-rc.1` dans `.env`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.9.3-rc.1` sous Linux) ; remplacer `docker-compose.yml` sur les déploiements utilisant une copie pour pouvoir configurer `KIKAN_TRUSTED_PROXIES` (sinon la valeur par défaut RFC 1918 / ULA s'applique).

**Vérifié** : intégration continue de la PR `#217` verte sur tous les contrôles (11/11 : CodeQL, Analyse Python, Analyse JS/TS, suites de tests pile complète, sauvegarde/restauration de bout en bout, hygiène du dépôt, compilation frontend, images Docker, audits des dépendances et workflows) ; suites API et intégrations vertes sur la pile isolée `kiktest` (48/48) ; build et tests frontend verts (47/47).

**Non vérifié en conditions réelles** : comportement derrière un vrai reverse proxy de production, serveurs DocuWare et SharePoint réels, annuaire LDAP/AD réel couplé au SSO Entra ID.

### Sécurité
- **Durcissement API `/v1`, SSO et `client_ip` (lot 1, PR `#217`)** :
  - `POST /v1/tickets/{reference}/statut`, `/commentaires` et `/pieces-jointes` renvoient `403` sur les tickets de sécurité (`signale` ou `incident`), aligné avec le masquage en lecture (`backend/app/routers/api_v1.py`, `docs/API.md`).
  - `integration.upsert_user` et `match_user` filtrent désormais la recherche par nom (`how == "nom"`) sur le périmètre du jeton et ignorent toute correspondance par nom hors périmètre (évite toute fuite d'existence ou d'ID inter-entités ; les correspondances par lien, matricule ou e-mail hors périmètre restent refusées).
  - SSO : `sso_policy.is_active` revérifié sur `/auth/sso/callback` (redirection `/login?sso_erreur=desactive`, message dédié dans `frontend/src/pages/Login.jsx`) et `/auth/sso/exchange` (sans compter d'échec dans `login_limiter`), appel de `login_limiter.success` sur échange valide, et limitation de débit dédiée (`429`) sur `GET /auth/sso/login`.
  - `client_ip()` (`backend/app/auth.py`) : `X-Real-IP` n'est accepté que depuis un proxy de confiance (`KIKAN_TRUSTED_PROXIES` transmis dans `docker-compose.yml`, plages privées RFC 1918 / ULA par défaut, `none` ou liste CIDR) et validé comme adresse IP (`README.md`, `SECURITY.md`).
- **Durcissement connecteurs SSRF et LDAP + SSO (lot 2, PR `#217`)** :
  - `storage_docuware.py` : validation de `IdentityServiceUrl` (`https` toujours accepté, `http` uniquement si `KIKAN_DOCUWARE_URL` est en `http`, absence d'identifiants dans l'URL, contrôle `netguard.probleme_hote`).
  - `storage_sharepoint.py` : validation du schéma, de l'absence d'identifiants dans l'URL et de `netguard.probleme_hote` sur `uploadUrl` et `Location` (302).
  - `ldap_auth.py` : `auto_referrals=False` explicite sur `ldap3.Connection`.
  - `routers/auth.py` : avec SSO actif en `mode_local = secours`, les comptes non secours (et inexistants) sont refusés en `401` uniforme avant tout appel à l'annuaire AD (avec vérification maintenue après résolution pour les comptes créés automatiquement).

### Documentation
- **README (`README.md`, PR `#216`)** : alignement du descriptif avec le périmètre `v0.9`.

## [0.9.2] - 2026-11-26

Version corrective consolidant les pré-versions `0.9.2-rc.1` et `0.9.2-rc.2` (PR `#207` à `#211` et `#213`). **Aucune nouvelle migration de base de données** (la base reste en `0030`) et **fichiers compose inchangés** depuis la `0.9.1`. **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). La mise à jour se limite à changer `KIKAN_VERSION` dans `.env` pour `0.9.2`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.9.2` sous Linux) ; les quatre images ensemble.

**Vérifié** : intégration continue verte sur `main` et chaque PR regroupée (`#207` à `#214`), tests du frontend en local (47/47) et compilation, ainsi que **validation réelle de la `0.9.2-rc.2` sur la préproduction (2026-11-26)** : connexion Microsoft 365 (SSO Entra ID), tri de « Départs à suivre » (`#210`), affichage des dates (remises, dernier test SSO, parcours de départ, `#211` et `#213`), et notification des comptes `informatique` sur réponse salarié à un ticket non assigné (`#209`) essayée avec un faux serveur SMTP Mailpit (3 e-mails reçus par les 3 comptes `informatique` actifs, sans titre ni texte de la demande).

**Non vérifié en conditions réelles** : envoi d'e-mails par un vrai serveur SMTP (la préproduction n'en a pas ; l'essai de `#209` s'est fait avec Mailpit), et reprise `en_attente -> en_cours` via `/v1` par un outil externe réel (`#208`).

### Corrigé
- **Dates du parcours de départ au format `JJ/MM/AAAA` (`frontend/src/pages/DepartParcours.jsx`, `backend/app/routers/parcours.py`, PR `#213`)** : la date de sortie prévue en tête de page, le détail de l'étape « Départ déclaré » (« Sortie le ... ») et celui de l'étape « Purge RGPD possible » s'affichaient encore au format ISO `AAAA-MM-JJ`, que `#211` ne couvrait pas. Le champ technique `date_purge_possible` de l'API reste au format ISO.
- **Formatage uniforme des dates restantes (`frontend/src/parcours.js`, `frontend/src/pages/Assignments.jsx`, `frontend/src/pages/Parametres.jsx`, PR `#211`)** : utilise `formaterDate` / `formaterDateHeure` (`frontend/src/format.js`, format `JJ/MM/AAAA` et `JJ/MM/AAAA HH:MM`) pour les dates de parcours, les dates de remise/signature/besoins des affectations, le dernier test SSO et les dates d'expiration et d'utilisation des jetons API.
- **Tri de « Départs à suivre » sur le tableau de bord (`frontend/src/departs.js`, `frontend/src/pages/Dashboard.jsx`, PR `#210`)** : trie les salariés `en_depart` en premier par date de sortie croissante (plus proches en tête), puis les salariés `sorti` par date de sortie décroissante (sans date en fin de groupe).
- **Notification IT sur réponse salarié pour un ticket non assigné (`backend/app/tickets.py`, `backend/app/routers/tickets.py`, `backend/app/routers/api_v1.py`, `docs/API.md`, PR `#209`)** : lorsqu'un salarié répond sur un ticket non assigné (ou dont le compte assigné est inactif / sans adresse e-mail), via le portail ou via `POST /v1/tickets/{reference}/commentaires` (`auteur_type = "demandeur"`), tous les comptes `informatique` actifs disposant d'une adresse e-mail sont notifiés ; si le ticket est assigné à un compte actif muni d'une adresse e-mail, seul cet assigné est notifié. Supprime au passage l'import local de `Account` dans `api_v1.py`.
- **Reprise automatique `en_attente -> en_cours` sur l'API `/v1` (`backend/app/tickets.py`, `backend/app/routers/api_v1.py`, `docs/API.md`, PR `#208`)** : un commentaire public avec `auteur_type = "demandeur"` (valeur par défaut) envoyé via `POST /v1/tickets/{reference}/commentaires` fait désormais repasser un ticket `en_attente` à `en_cours` (cumul de `duree_attente_sec` et remise à vide de `en_attente_depuis`), comme sur le portail salarié. Un commentaire public `auteur_type = "it"` et une note interne (`interne = true`) laissent le ticket `en_attente`.

### Tests
- **Portail salarié (`tests/portail_demandeur_check.py`, PR `#207`)** : vérifie qu'un compte `demandeur` reçoit `403` sur `GET /tickets/materiel-salarie/{id}`, route réservée à l'informatique.

## [0.9.2-rc.2] - 2026-11-26

**Pré-version corrective 0.9.2-rc.2 : à essayer avant la 0.9.2.** Complète la `0.9.2-rc.1` avec un correctif d'affichage (PR `#213`). **Aucune nouvelle migration de base de données** (la base reste en `0030`) et **fichiers compose inchangés** : la mise à jour se limite à `KIKAN_VERSION`, après une sauvegarde.

**Vérifié** : intégration continue de la PR `#213` verte (tous les contrôles, dont la pile complète de tests) ; tests du frontend en local (47/47) et compilation. Sur la préproduction en `0.9.2-rc.1` (essai du 2026-11-26) : connexion Microsoft 365, tri de « Départs à suivre » (#210) et dates des remises et du dernier test SSO (#211) conformes.

**Non vérifié en conditions réelles** : notification e-mail des comptes `informatique` sur un vrai serveur SMTP (#209, aucun SMTP configuré sur la préproduction).

### Corrigé
- **Dates du parcours de départ au format `JJ/MM/AAAA` (`frontend/src/pages/DepartParcours.jsx`, `backend/app/routers/parcours.py`, PR `#213`)** : la date de sortie prévue en tête de page, le détail de l'étape « Départ déclaré » (« Sortie le ... ») et celui de l'étape « Purge RGPD possible » s'affichaient encore au format ISO `AAAA-MM-JJ`, que #211 ne couvrait pas (constaté à l'essai de la 0.9.2-rc.1 sur la préproduction). Le champ technique `date_purge_possible` de l'API reste au format ISO.

## [0.9.2-rc.1] - 2026-11-26

**Pré-version corrective 0.9.2-rc.1 : à essayer avant la 0.9.2.** Quatre correctifs et un test depuis la `0.9.1` (PR `#207` à `#211`). **Aucune nouvelle migration de base de données** (la base reste en `0030`) et **fichiers compose inchangés** par rapport à la `0.9.1` : la mise à jour se limite à `KIKAN_VERSION`, après une sauvegarde.

**Vérifié** : intégration continue de `main` verte sur `89479af` (tous les contrôles, dont la pile complète de tests et la sauvegarde/restauration de bout en bout ; l'audit des dépendances, d'abord en échec sur un délai réseau vers `pypi.org`, est passé à la relance).

**Non vérifié en conditions réelles** : notification e-mail des comptes `informatique` sur un vrai serveur SMTP, reprise `en_attente -> en_cours` par un outil externe réel appelant `/v1`, affichage des dates et tri du tableau de bord à l'écran.

### Corrigé
- **Formatage uniforme des dates restantes (`frontend/src/parcours.js`, `frontend/src/pages/Assignments.jsx`, `frontend/src/pages/Parametres.jsx`, PR `#211`)** : utilise `formaterDate` / `formaterDateHeure` (`frontend/src/format.js`, format `JJ/MM/AAAA` et `JJ/MM/AAAA HH:MM`) pour les dates de parcours, les dates de remise/signature/besoins des affectations, le dernier test SSO et les dates d'expiration et d'utilisation des jetons API.
- **Tri de « Départs à suivre » sur le tableau de bord (`frontend/src/departs.js`, `frontend/src/pages/Dashboard.jsx`, PR `#210`)** : trie les salariés `en_depart` en premier par date de sortie croissante (plus proches en tête), puis les salariés `sorti` par date de sortie décroissante (sans date en fin de groupe).
- **Notification IT sur réponse salarié pour un ticket non assigné (`backend/app/tickets.py`, `backend/app/routers/tickets.py`, `backend/app/routers/api_v1.py`, `docs/API.md`, PR `#209`)** : lorsqu'un salarié répond sur un ticket non assigné (ou dont le compte assigné est inactif / sans adresse e-mail), via le portail ou via `POST /v1/tickets/{reference}/commentaires` (`auteur_type = "demandeur"`), tous les comptes `informatique` actifs disposant d'une adresse e-mail sont notifiés ; si le ticket est assigné à un compte actif muni d'une adresse e-mail, seul cet assigné est notifié. Supprime au passage l'import local de `Account` dans `api_v1.py`.
- **Reprise automatique `en_attente -> en_cours` sur l'API `/v1` (`backend/app/tickets.py`, `backend/app/routers/api_v1.py`, `docs/API.md`, PR `#208`)** : un commentaire public avec `auteur_type = "demandeur"` (valeur par défaut) envoyé via `POST /v1/tickets/{reference}/commentaires` fait désormais repasser un ticket `en_attente` à `en_cours` (cumul de `duree_attente_sec` et remise à vide de `en_attente_depuis`), comme sur le portail salarié. Un commentaire public `auteur_type = "it"` et une note interne (`interne = true`) laissent le ticket `en_attente`.

### Tests
- **Portail salarié (`tests/portail_demandeur_check.py`, PR `#207`)** : vérifie qu'un compte `demandeur` reçoit `403` sur `GET /tickets/materiel-salarie/{id}`, route réservée à l'informatique.

## [0.9.1] - 2026-11-25

Version corrective consolidant les pré-versions `0.9.1-rc.1` et `0.9.1-rc.2`. **Aucune nouvelle migration de base de données** par rapport à la `0.9.0` (alignement des modèles SQLAlchemy/SQLModel avec les migrations `0025` à `0030` existantes et intégration d'`alembic check` à la CI). **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.9.1`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.9.1` sous Linux) ; les quatre images ensemble.

**Vérifié** : intégration continue verte (11/11 contrôles) sur `main` et chaque PR (`#195`, `#196`, `#199` à `#205`), suite locale complète (48/48 suites `kiktest` dont `alembic check`, 44/44 tests front + build Vite), cycle complet `scripts/demo_data.py` et vérification visuelle des 12 captures sur une pile de démonstration isolée, ainsi que **validation réelle de la `0.9.1-rc.2` par l'auteur sur son instance locale**.

**Non vérifié en conditions réelles** : connexion à un vrai Active Directory (LDAP / LDAPS), connexion à un vrai tenant Microsoft Entra ID (en particulier la détection `idp != iss`), envoi réel des e-mails (rappel 72 h DPO, notifications `/v1/tickets*`) sur un serveur SMTP de production.

### Ajouté
- **Cohérence salarié / matériel sur les tickets IT et `/v1` (PR `#199`)** :
  - **Service `backend/app/detentions.py`** : extraction de `actifs_detenus_salarie` hors de `routers/portail.py` et ajout de `detenteur_actuel_actif` (partagés entre portail et tickets).
  - **Contrôle serveur (`backend/app/tickets.py`, `/tickets`, `/tickets/{id}`, `/v1/tickets/{id_externe}`)** : si un salarié et un matériel sont fournis et que le matériel est actuellement affecté à un autre salarié, refus `409` sauf drapeau explicite `materiel_hors_affectation: true` (tracé dans `AuditLog` sous `ticket_materiel_hors_affectation` avec identifiants techniques uniquement). Matériel du salarié ou non affecté accepté ; portail `demandeur` inchangé.
  - **Route `GET /tickets/materiel-salarie/{user_id}`** : réservée au rôle `informatique` (`403` pour `rh`, `lecture`, `demandeur` ; `404` si salarié inexistant), renvoie uniquement les actifs actuellement affectés au salarié sans donnée personnelle superflue.
  - **Interface IT (`frontend/src/pages/Tickets.jsx`)** : lorsqu'un salarié est sélectionné, le menu *Matériel concerné* propose uniquement ses actifs affectés par défaut, avec une case explicite *Autre matériel (hors affectation)* pour rouvrir tout le parc et réinitialisation automatique du matériel au changement de salarié.
- **Jeu de démonstration tickets (`scripts/demo_data.py`, PR `#201`)** : ajout de 8 tickets fictifs étalés sur 2 mois (dont 1 incident sécurité avec pièce jointe et 1 signalement à qualifier), 1 compte portail `demandeur` local (`DEMO-0001`), date de remise antérieure aux tickets, compteur dans `etat()` et nettoyage complet dans `effacer()`.

### Corrigé
- **Sécurité et cadrage Active Directory / LDAP (G5) (`backend/app/ldap_auth.py`, `backend/app/routers/auth.py`, `docs/AD-LDAP.md`, PR `#195`)** : refus uniforme `401 Identifiants invalides` (au lieu de `403`), plancher de latence adaptatif sur les échecs `401` quand LDAP est actif (calé sur la latence AD observée, borné par le timeout), `get_info=NONE` dans `ldap3`, non-exposition du nom d'hôte AD aux requêtes anonymes, première liaison effectuée sur l'attribut configuré (`mail`, `userPrincipalName` ou `sAMAccountName` -> `matricule`, avec avertissement explicite dans `docs/AD-LDAP.md`), tests LDAP étendus (`tests/ldap_check.py`).
- **Portail salarié - page « À propos » (PR `#196`)** : ajout de `GET /apropos` (lecture sans donnée métier ni PII) dans `ALLOWED_FOR_DEMANDEUR` (`backend/app/auth.py`, `GET /apropos/mise-a-jour` reste `403`) et lien *À propos* dans la barre latérale du portail (`frontend/src/App.jsx`).
- **Rappel 72 h au DPO (`backend/app/reminders.py`, PR `#196`)** : collecte et rappel e-mail (envoyé au plus une fois par jour au cycle quotidien des rappels si SMTP configuré, pas de second envoi dans les 12 h, réservé à l'informatique, sans texte libre ni PII) pour tout incident de sécurité non clos avec `violation_donnees_potentielle = true` tant que `notification_dpo_le` est vide.
- **Suppression immédiate des liens externes à l'anonymisation (`backend/app/tickets.py`, PR `#196`)** : `anonymiser_ticket` retire immédiatement les `ExternalLink` (`objet = "ticket"`) au lieu d'attendre la purge statistique finale.
- **Détection des invités Entra ID par claim `idp` (`backend/app/sso.py`, PR `#196`)** : `is_guest` rejette désormais tout jeton dont le claim `idp` diffère de `iss` (approche prudente : à vérifier sur un vrai tenant Entra ID si un membre légitime porte un `idp` au format `sts.windows.net`).
- **Notifications e-mail et MTTA sur l'API `/v1/tickets*` (`backend/app/routers/api_v1.py`, `backend/app/routers/tickets.py`, `backend/app/tickets.py`, PR `#196`)** : envoi en tâche de fond des notifications de création, passage à `resolu` (avec mention de clôture auto) et alerte sécurité sur mise à jour de nature ; sur `POST /v1/tickets/{reference}/commentaires`, ajout du champ `auteur_type` (`"demandeur"` par défaut, évitant toute boucle e-mail et tout faux calcul de `premiere_reponse_le`, notifiant l'assigné IT si le ticket est assigné ; `"it"` notifiant le salarié et comptant comme première réponse IT).
- **Concordance modèles / migrations (`backend/app/models.py`, `tests/index_check.py`, PR `#196`)** : alignement des clauses `ondelete`, index et contraintes uniques avec les migrations `0025` à `0030` (`alembic check` vierge et intégré à la CI via `tests/index_check.py`).
- **Correctifs mineurs G2 et G7 (PR `#196`)** : refus d'un salarié `sorti` désigné par matricule ou identifiant externe sur `PUT /v1/tickets/{id_externe}`, pas de nouvelle alerte sécurité lors d'une rétrogradation `incident -> signale`, et vérification complète de l'arrondi au premier du mois dans `purger_violations_echues`.
- **Formatage des dates et libellés de statuts (`frontend/src/format.js`, PR `#202`)** : affichage des horodatages en `JJ/MM/AAAA HH:MM` (portail *Mes tickets*, *Mon matériel*, échanges des tickets) et des dates en `JJ/MM/AAAA` (*Tableau de bord*), avec libellés lisibles pour les statuts de tickets (`Nouveau`, `En cours`, `En attente`, `Résolu`, `Fermé`, `Annulé`), la criticité, la sécurité, le canal et les statuts salarié (`En départ`, `Sorti`).
- **Badges de statut et libellé de canal (`frontend/src/styles.css`, `Tickets.jsx`, `Stats.jsx`, PR `#203`)** : suppression du chevauchement entre `En cours` et `Hors délai` dans la liste IT (`.badge` en `inline-block; white-space: nowrap`, `.badge.warn` isolé du padding bloc `.warn`, conteneur `.badge-group`) et affichage du libellé lisible du canal (`IT`, `Portail`, `API`, `E-mail`) dans *Statistiques > Tickets*.

### Documentation
- **Documentation technique v0.9 (PR `#200`)** : mise à jour de [docs/RGPD.md](docs/RGPD.md) (5 durées et purges réelles de la v0.9, rappel quotidien 72 h DPO), [docs/TICKETS.md](docs/TICKETS.md) (`/apropos` demandeur, `GET /tickets/materiel-salarie/{user_id}`, contrôle `409` / `materiel_hors_affectation`), [docs/API.md](docs/API.md) (`auteur_type` sur les commentaires `/v1`, `materiel_hors_affectation`) et [README.md](README.md) (structure du projet).
- **Captures d'écran v0.9 (`docs/captures/`, PR `#201`)** : 12 captures rafraîchies et complétées sur données fictives uniquement (tickets IT, création avec filtrage matériel, détail sécurité, statistiques, portail salarié, RGPD, tableau de bord, paramétrage Tickets / Authentification AD LDAP / Intégrations).
- **Guide d'utilisation ([docs/GUIDE-UTILISATEUR.md](docs/GUIDE-UTILISATEUR.md), PR `#204`)** : mise à jour complète pour la v0.9 (rôle `demandeur`, connexion SSO / AD LDAP / compte local, tickets IT, portail salarié, statistiques tickets, purge RGPD et paramétrage).

## [0.9.0] - 2026-11-25

Gestion de tickets native (IT), gestion transversale des pièces jointes et stockage dédié, portail salarié (`demandeur`) avec comptes locaux, extension SSO Entra ID et connecteur Active Directory (LDAP / LDAPS), escalade et suivi d'incidents de sécurité (72 h DPO/CNIL), statistiques et KPI tickets sans PII, API d'intégration `/v1/tickets*` et passerelle e-mail documentée.

### Mise à jour depuis 0.8.1
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Cette version contient six **migrations** (`0025` à `0030` : tables de tickets, pièces jointes transversales, rôle `demandeur` et `accounts.user_id`, dossier sécurité, compteur de rétrogradations et `accounts.external_uid`, aucune perte de données). Changer `KIKAN_VERSION` dans `.env` pour `0.9.0`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.9.0` sous Linux) ; les quatre images ensemble.
- Les fichiers `docker-compose.yml` et `.env.example` ajoutent les variables optionnelles pour le stockage dédié aux pièces jointes (`KIKAN_ATTACHMENTS_*`) et le connecteur Active Directory (`KIKAN_LDAP_*`) : reporter ces lignes si vous activez l'une de ces fonctions.
- Retour en arrière : restaurer la sauvegarde (la migration `0027` ajoute la valeur `demandeur` au type énuméré PostgreSQL `role`).

### Vérifié
- Intégration continue de `main` verte (`CI`, `CodeQL`, `Dependency Graph` - 49 suites de tests automatisés dont la sauvegarde de bout en bout, tests et build frontend sous Node 24, `pip-audit` vierge sur les dépendances ajoutées).
- Pré-version `0.9.0-rc.1` publiée et validée pour le passage en `0.9.0` (le détail des vérifications manuelles éventuelles n'est pas consigné).
- Images de la `0.9.0` identiques à celles de la `rc.1` sur le plan du code : seul `CHANGELOG.md` change entre les deux.

### Non vérifié en conditions réelles
- Parcours manuel complet dans un navigateur sur préproduction, migration depuis `0.8.1` sur des données de préproduction, connexion à un vrai tenant Microsoft Entra ID (G4b), connexion à un contrôleur de domaine Active Directory réel (G5), stockage distant dédié aux pièces jointes (G3), exécution du workflow n8n sur une vraie boîte mail (G7), validation DPO des durées de conservation par défaut (`retention_tickets_clos_mois`, `retention_tickets_securite_mois`, `retention_stats_tickets_mois`).

### Ajouté
- **Lot G5 (#179) - Connecteur Active Directory local (LDAP / LDAPS)** :
  - **Migration `0030_account_external_uid`** : colonne unique indexée `accounts.external_uid` pour l'identifiant stable Active Directory (`objectGUID`).
  - **Service `backend/app/ldap_auth.py` et administration `/admin/ldap`** (`backend/app/routers/ldap_admin.py`) : dépendances épinglées `ldap3==2.9.1` et `pyasn1==0.6.5` (audit `pip-audit` vierge) ; connexion et secret de bind exclusivement en variables d'environnement (`KIKAN_LDAP_*`), LDAPS/StartTLS obligatoire en production, validation des hôtes via `netguard.py`, échappement RFC 4515, refus des mots de passe vides, bind en deux temps, groupe AD autorisé facultatif, rôle strictement limité à `demandeur`, liaison stable par `external_uid` et journalisation pseudonyme `dem-<id>` sans PII.
  - **Aiguillage strict dans `POST /auth/login`** (`backend/app/routers/auth.py`) : un compte local Kikan est vérifié uniquement en local par `bcrypt` (son mot de passe n'est jamais envoyé à l'annuaire AD).
  - **Interface & documentation** : panneau *Annuaire Active Directory local (LDAP / LDAPS)* dans *Paramétrage > Authentification* (`Parametres.jsx`), `.env.example`, `docker-compose.yml`, `docs/AD-LDAP.md`.
  - **Vérifié** : suite `tests/ldap_check.py` (annuaire `ldap3` simulé sur `kiktest`, migration `0030`), non-régression (`index_check`, `portail_demandeur_check`, `sso_check`), tests et build frontend (`node:24-alpine`), `pip-audit` vierge sur `ldap3==2.9.1` / `pyasn1==0.6.5`.
  - **Non vérifié** : test de bout en bout contre un contrôleur de domaine Active Directory réel.
- **Lot G7 (#182) - API d'intégration `/v1/tickets*` et passerelle e-mail documentée** :
  - **Nouveaux droits de jetons API** (`backend/app/apitoken.py`, `frontend/src/pages/Parametres.jsx`) : `tickets_lecture` (signalé comme droit sensible : accès aux textes libres), `tickets_ecriture`, `tickets_interne`.
  - **Endpoints `/v1/tickets*`** (`backend/app/routers/api_v1.py`, service unique `backend/app/tickets.py` et `backend/app/attachments.py`) : `GET /v1/tickets/natures`, `GET /v1/tickets` (filtres `statut`, `nature`, `criticite`, `modifie_depuis`), `GET /v1/tickets/{reference}`, `PUT /v1/tickets/{id_externe}` (idempotent via `external_links`, `?dry_run=1`, recherche salarié par `email` unique / `matricule` / `id_externe`, `canal = api|email` avec `demandeur_verifie = false` pour `email`), `POST /v1/tickets/{reference}/statut`, `POST /v1/tickets/{reference}/commentaires`, `GET/POST /v1/tickets/{reference}/pieces-jointes`.
  - **Étanchéité sécurité** : sur les tickets `signale` ou `incident`, `titre`, `description`, `commentaires` et `pieces-jointes` sont systématiquement masqués (`texte_masque: true`) ; `ticket_security_details` n'est jamais exposé par `/v1`.
  - **Documentation** : mise à jour de `docs/API.md` et ajout de `docs/TICKETS-EMAIL.md` (exemple de flux n8n boîte mail vers tickets, marqué comme non vérifié sur une vraie boîte).
  - **Vérifié** : suite `tests/api_tickets_check.py`, non-régression sur `kiktest` (`api_check`, `tickets_check`, `attachments_check`, `tickets_securite_check`, `portail_demandeur_check`), tests et build frontend (`node:24-alpine`).
  - **Non vérifié** : exécution réelle du workflow n8n (`docs/TICKETS-EMAIL.md`) sur une boîte aux lettres de production.
- **Lot G4b (#181) - Extension SSO Entra ID pour les salariés (`Kikan.Demandeur`)** :
  - **Rôle `Kikan.Demandeur` et option membre du tenant** (`backend/app/sso.py`, `backend/app/sso_policy.py`, `backend/app/routers/sso.py`) : nouveau rôle d'application configurable `role_demandeur` (`Kikan.Demandeur` par défaut) et option `demandeur_membres_tenant` désactivée par défaut ; priorité conservée à `Kikan.IT` et `Kikan.RH` en cas de cumul ; exigence MFA appliquée comme pour les autres rôles.
  - **Exclusion des invités B2B** (`is_guest`) : rejet systématique des comptes invités (`acct=1`, `userType=guest`, `idtyp=app`, `#EXT#` dans UPN/e-mail) pour le portail salarié.
  - **Liaison stable par `sso_oid` et zéro doublon** : recherche par `sso_oid` en priorité (résiste aux changements d'e-mail), correspondance e-mail uniquement à la première connexion sur une fiche salarié active unique (`0` ou `>= 2` fiches -> refus uniforme), conversion sans doublon d'un compte local `demandeur` existant (`accounts.user_id`), déblocage de `POST /auth/accounts/{id}/lier-sso` pour `demandeur`.
  - **Journalisation RGPD sans PII** : acteur et cible pseudonymes `dem-<id>` dans `AuditLog` (`sso_login_ok`, `sso_compte_cree`, `sso_compte_lie`, `compte_lie_sso`) et absence d'e-mail/UPN salarié dans les refus SSO.
  - **Interface** : réglages `role_demandeur` et `demandeur_membres_tenant` dans `Parametres.jsx` et messages uniformes dans `Login.jsx`.
  - **Vérifié** : extension de la suite `tests/sso_check.py` (pile isolée `kiktest` avec `tests/sso-test.override.yml`), non-régression `portail_demandeur_check`, tests et build frontend (`node:24-alpine`).
  - **Non vérifié** : test de bout en bout contre un vrai tenant Microsoft Entra ID.
- **Lot G6 (#180) - Statistiques et KPI tickets** :
  - **Migration `0029_ticket_stats_retrogradations`** : compteur `nb_retrogradations` sur `ticket_security_details` pour le pilotage sécurité filtrable et conservé après anonymisation.
  - **Endpoint `GET /stats/tickets`** (`backend/app/routers/stats.py`) : réservé exclusivement au rôle `informatique` (`403` pour `rh`, `lecture`, `demandeur`), filtres `entite_id` (sous-entités incluses), `du`/`au`, `nature`, `criticite`, 4 blocs d'indicateurs (activité/backlog, réactivité MTTA/MTTR net/réouvertures, fiabilité du parc matériel rapportée au parc, pilotage sécurité), exports CSV (`;` + BOM UTF-8, anti-injection de formules) et Excel (`.xlsx`), strictement sans donnée nominative (aucune PII).
  - **Rapport mensuel par e-mail (`backend/app/reminders.py`)** : ajout de 3 chiffres globaux tickets du mois écoulé (ouverts, résolus, délai médian de résolution) dans le rapport réservé à l'informatique, sans KPI sécurité ni PII.
  - **Purge RGPD des statistiques anonymes** : réglage `retention_stats_tickets_mois` (60 mois par défaut, 12..120, jamais inférieur à `retention_tickets_clos_mois`), prévisualisation dans `/rgpd/purge-preview` et `/rgpd/etat`, suppression définitive manuelle (`POST /rgpd/purge-stats-tickets`) en respectant l'échéance la plus tardive avec `retention_violations_mois` pour les dossiers avec violation de données.
  - **Interface IT** : onglet `Tickets` intégré dans la page `Statistiques` (`Stats.jsx`, masqué hors rôle `informatique`) et réglage + purge des statistiques anonymes dans `Rgpd.jsx`.
  - **Vérifié** : suite `tests/stats_tickets_check.py`, non-régression sur `kiktest` (`stats_check`, `purge_check`, `mail_check`, `tickets_securite_check`, `portail_demandeur_check`, `index_check`), tests et build frontend (`node:24-alpine`).
  - **Non vérifié** : parcours manuel dans un navigateur réel.
- **Lot G2 (#176) - Événements et escalade en incident de sécurité** :
  - **Migration `0028_tickets_securite`** : table isolée `ticket_security_details` (1-1 avec `tickets`, réservée au rôle `informatique`).
  - **Cycle sécurité (`backend/app/tickets.py`, `/tickets/{id}/securite*`)** : dossier créé dès le signalement (`signale`), transitions `aucun -> signale -> incident / sans_suite`, rétrogradation tracée (refusée tant qu'une violation de données est cochée), aucun retour à `aucun`, alerte e-mail immédiate sans texte libre, suivi 72 h DPO/CNIL (RGPD art. 33) bloquant la clôture tant que `notification_cnil_requise == a_evaluer`, étanchéité complète (`403` pour `demandeur`, `rh` et `lecture`).
  - **Purge RGPD intégrée dès G2** : réglage `retention_violations_mois` (60 mois par défaut, 12..120) ; effacement de `cause_racine`/`actions_correctives` et dates au mois lors de l'anonymisation d'un incident sans violation, conservation documentaire pour les dossiers avec violation de données (tout en coupant les liens comptes/salarié).
  - **Interface IT** : panneau *Sécurité et dossier d'investigation* dans `TicketDetail.jsx` et durée `retention_violations_mois` dans `Rgpd.jsx`.
  - **Vérifié** : suite `tests/tickets_securite_check.py`, non-régression sur `kiktest` (`portail_demandeur_check`, `tickets_check`, `purge_check`, `index_check`), tests et build frontend (`node:24-alpine`).
  - **Non vérifié** : parcours manuel dans un navigateur réel, validation DPO de la durée par défaut (60 mois).
- **Lot G4a (#178) - Portail salarié (rôle `demandeur`) et comptes locaux** :
  - **Migration `0027_role_demandeur_et_user_id`** : ajout de la valeur `demandeur` au type énuméré PostgreSQL `role` (hors transaction) et colonne unique `accounts.user_id` (`FK users.id ON DELETE SET NULL`).
  - **Isolation stricte et refus par défaut** : dépendance unique `demandeur_dep` (filtre SQL `WHERE tickets.user_id = :id`, `user_id` non nul et salarié actif vérifiés à chaque requête, `404` hors périmètre), liste blanche stricte `ALLOWED_FOR_DEMANDEUR` dans `get_current_account` (`403` journalisé pour tout le reste de l'API), portée par entité toujours vide dans `compute_scope`, claim JWT `act` + helper `audit_actor(account)` enregistrant `dem-<id>` dans `AuditLog` (jamais d'identifiant ni d'e-mail salarié).
  - **Portail salarié et provisionnement** : route `GET /mon-espace/materiel` (lecture seule), ouverture sécurisée des routes `/tickets*` au `demandeur` (sans `maj_le`, sans notes internes, booléen sobre `signalement_securite`, reprise auto `en_attente -> en_cours`), provisionnement local unitaire et en lot (`POST /users/{id}/compte-demandeur` et `POST /users/comptes-demandeurs-lot`, bloqué quand le SSO est en mode `secours`), coupure d'accès immédiate au départ (`sorti`), interface dédiée *Mes tickets* / *Mon matériel*.
  - **Purge RGPD intégrée dès G4a** : suppression du compte `demandeur` et de ses `password_reset_tokens` dans la transaction de purge (`purge.py`), de suppression directe (`users.py`) et d'annulation d'import (`import_undo.py`).
  - **Vérifié** : suite `tests/portail_demandeur_check.py` (incluant l'inventaire dynamique de toutes les routes hors liste blanche -> `403`, isolation inter-salariés `404`, `user_id NULL`, passage `sorti`, absence d'identifiant/e-mail dans `AuditLog`, purge du compte), non-régression sur `kiktest`, tests et build frontend (`node:24-alpine`), relecture indépendante sécurité/RGPD.
  - **Non vérifié** : parcours manuel complet dans un navigateur réel, test d'envoi réel du lien d'activation 72 h sur serveur SMTP de production.
- **Lot G3 (#177) - Gestion transversale des pièces jointes et stockage dédié** :
  - **Migration `0026_attachments_et_purge`** : table `attachments` (prête pour les tickets et le futur chantier `C5` sur les actifs) et colonne `type_doc` (`pdf_scelle` | `piece_jointe`) sur `purge_documents`.
  - **Stockage dédié aux pièces jointes (Option 1)** : profil indépendant `KIKAN_ATTACHMENTS_BACKEND` (`inherit`, `local`, `smb`, `webdav`, `sharepoint`, `docuware`) et variables `KIKAN_ATTACHMENTS_*` en environnement uniquement, sans interférer avec le stockage des PDF scellés ; tampon local durable, vérification SHA-256, reprise après panne (`sync_pending_attachments`), supervision et test de connexion dans la page `Stockage`.
  - **Sécurité et quotas (`backend/app/attachments.py`)** : liste blanche stricte par octets magiques (PNG, JPEG, WEBP ré-encodés par Pillow sans EXIF et plafonnés à 25 MP ; PDF `%PDF-` ; TXT/LOG UTF-8 sans octet nul ni contrôle), rejet des SVG, HTML, CSV, archives et exécutables, quotas réglables (`pj_taille_max_mio` 5 Mio par défaut 1..10, 5 fichiers max par ticket, plafond global `pj_plafond_global_mio` 2 Gio + réserve disque sur `/archive` -> `507`), téléchargement sécurisé (`Content-Disposition: attachment`, `nosniff`, `no-store`) et vignettes via `fetchDataUrl` (CSP préservée).
  - **Purge RGPD intégrée dès G3** : anonymisation d'un ticket -> suppression des lignes `attachments` et mise en quarantaine `A_PURGER/` (`type_doc = piece_jointe`) avec restauration explicitement refusée (`409`), puis suppression définitive à l'échéance.
  - **Vérifié** : suite `tests/attachments_check.py`, non-régression sur `kiktest` (`tickets_check`, `storage_check`, `purge_check`, `index_check`), tests et build frontend (`node:24-alpine`), relecture indépendante sécurité/RGPD.
  - **Non vérifié** : test réel contre un partage SMB/WebDAV/SharePoint/DocuWare distant dédié aux PJ, parcours manuel dans un navigateur réel.
- **Lot G1 (#175) - Socle de gestion de tickets natif (IT)** :
  - **Migration `0025_tickets_socle`** : tables `ticket_natures` (catalogue initial de 8 natures), `ticket_compteurs`, `tickets` et `ticket_comments`, avec index sur toutes les clés étrangères et colonnes de filtre.
  - **Service partagé `backend/app/tickets.py` et routes `/tickets*` / `/parametres/tickets`** : réservés au rôle `informatique` (`403` pour `rh` et `lecture`), numérotation atomique `TKT-AAAA-NNNN` sous verrou `SELECT ... FOR UPDATE`, cycle de vie complet avec verrous, pause `en_attente` déduite du MTTR, notes internes IT isolées (aucun e-mail, `maj_publique_le` inchangé), notifications e-mail en tâche de fond sans texte libre avec anti-rafale, clôture automatique des tickets résolus (hors tickets `signale`/`incident`), recherche `Ctrl+K` réservée à l'informatique.
  - **Purge RGPD intégrée dès G1** : durée `retention_tickets_clos_mois` (24 mois par défaut, réglable dans la page RGPD), prévisualisation et anonymisation manuelle des tickets clos (`POST /rgpd/purge-tickets`, référence `ANON-<id>`, textes et liens coupés, commentaires supprimés, dates ramenées au premier du mois, MTTA/MTTR et modèle matériel conservés), anonymisation automatique lors de la purge d'un salarié sorti, de sa suppression directe ou de l'annulation d'un import.
  - **Interface IT** : section `Support > Tickets` dans le menu latéral avec compteur des tickets nouveaux, pages liste et fiche ticket, onglet `Tickets` dans `Paramétrage`, extension de la page `RGPD`.
  - **Vérifié** : suite `tests/tickets_check.py` (38/38), non-régression sur `kiktest` (`index_check`, `scope_check`, `search_check`, `purge_check`, `verrous_check`, `import_annulation_check`), tests et build frontend (`node:24-alpine`, 37/37 + Vite), relecture indépendante sécurité/RGPD.
  - **Non vérifié** : parcours complet dans un navigateur réel, exécution de la suite `run_all.sh` intégrale sous Linux/CI, validation DPO de la durée par défaut (24 mois).

### Modifié
- **Documentation v0.9 et captures d'écran fictives (#191)** : mise à jour de `README.md`, `SPEC.md`, `docs/TICKETS.md`, `docs/SSO.md` et `.env.example` pour l'ensemble des lots v0.9, et ajout de 5 captures d'écran générées sur des données strictement fictives (`@exemple.test`) dans `docs/captures/` (`tickets-liste.png`, `tickets-detail-securite.png`, `tickets-statistiques.png`, `tickets-portail-demandeur.png`, `tickets-portail-materiel.png`).
- **Cadrage de la gestion de tickets native (v0.9)** : spécification détaillée dans [docs/TICKETS.md](docs/TICKETS.md) (rôle `demandeur` et portail salarié, isolation et refus par défaut, niveau de sécurité à un seul champ, pièces jointes, pilotage par l'API `/v1`, tickets par e-mail en brique externe, statistiques réservées à l'informatique, anonymisation et durées de conservation RGPD), cinq diagrammes BPMN 2.0 dans `docs/processus/`, lots G1 à G7 (`#175` à `#182`) ajoutés au SPEC (§13, §14) et au README, évolution prévue mentionnée dans [docs/RGPD.md](docs/RGPD.md). Le cadrage a été relu contre le code existant, sans exécution. **Documentation seule : aucun code, aucune migration, aucun changement de comportement.**
- **Feuille de route du README alignée sur le SPEC** : ajout des lots déjà livrés qui n'y figuraient pas (C6, D5, D6, D7, E9, E10, parcours de départ lots 1 et 1bis), doublon E5 retiré, E3 décrit comme « journal d'audit chaîné », lien vers le projet GitHub [Kikan - feuille de route](https://github.com/users/GabrielFotoPoto/projects/1) qui suit chaque lot (statut, version, PR, vérification, revues sécurité et RGPD). Documentation seule, aucun changement de comportement.
- **Dépendances mises à jour** (chacune testée par la CI avant fusion) : `fastapi` 0.163.1, `pydantic-settings` 2.16.3, `pypdf` 7.1.0, `sqlmodel` 0.0.50 (#173) et image de construction `node:24-alpine` du frontend (nouvelle empreinte, #172). Aucun changement de comportement attendu.

## [0.8.1] - 2026-11-18

Version corrective : une migration d'index (`0024`), des dépendances mises à jour (dont pypdf 7 et uritools 7) et une chaîne de construction du frontend sous Node 24. Les exemples d'import de l'API utilisent des noms fictifs. **Aucune fonction nouvelle.**

### Mise à jour depuis 0.8.0
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Cette version contient une **migration** (`0024`, ajout d'index sur dix clés étrangères, aucune donnée modifiée). Changer `KIKAN_VERSION` dans `.env` pour `0.8.1`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.8.1` sous Linux) ; les quatre images ensemble.
- Les fichiers compose ne changent que pour l'image de développement `axllent/mailpit` (v1.33) et un commentaire d'exemple : remplacer vos copies est facultatif.
- Retour en arrière : restaurer la sauvegarde.

### Vérifié
- Intégration continue de `main` verte à chaque changement fusionné (les 11 contrôles, dont la pile complète de tests et la sauvegarde de bout en bout).
- Pré-version 0.8.1-rc.1 essayée à la main sur une instance de préproduction, validée (ni l'instance utilisée ni le détail des scénarios ne sont consignés).
- Version 0.8.1 déployée sur le serveur de préproduction le 2026-11-23 depuis la 0.8.0 (sauvegarde préalable, migration `0024` appliquée, dix index présents, santé et page d'accueil OK). Parcours non rejoués à la main après ce déploiement.
- Images de la 0.8.1 identiques à celles de la rc.1 sur le plan du code : seul le CHANGELOG change entre les deux.

### Historique Git réécrit (à lire si vous avez cloné le dépôt)
- Le 2026-11-18, l'historique a été réécrit pour retirer d'anciens noms d'organisations qui servaient de données d'exemple et des adresses e-mail personnelles des champs auteur et commiteur. **Le contenu de `main` est inchangé** (même arbre de fichiers), mais **tous les identifiants de commit ont changé** et les étiquettes de version `v0.2.0` à `v0.8.0` ont été recréées sur les nouveaux commits (même contenu pour les fichiers de l'application). Si vous avez un clone ou un fork, refaites un clone (ou `git fetch --all --tags --force` puis `git reset --hard origin/main` si vous n'avez aucun travail local).

### Corrigé
- **Index sur les clés étrangères (migration `0024_index_cles_etrangeres`)** : dix clés étrangères n'avaient aucun index (`users`, `assets`, `applications`, `policies`, `account_scopes`, `api_token_scopes` sur `entite_id` ; `assignments.policy_id` ; `assignment_assets.asset_id` ; `echange_retours.asset_id` ; `besoins.assignment_id`), relevé par une requête de diagnostic sur la base de test. Les colonnes `entite_id` servent au cloisonnement par entité. Migration additive et réversible, aucune donnée modifiée ; les modèles (`index=True`) et la base concordent. Nouvelle suite `tests/index_check.py` (aucune clé étrangère sans index, présence des 10 index, révision). `tests/depart_exception_check.py` cible désormais la révision `0022` au lieu de `-1` (le test ne dépendait pas de la révision de tête). Aucune donnée personnelle nouvelle.

### Modifié
- **Dépendances et actions mises à jour** (chacune testée par la CI avant fusion) : `pypdf` 6.21.4 vers 7.0.1 (lecture et assemblage des chartes), `uritools` 6.1.3 vers 7.0.0 (dépendance indirecte), huit mises à jour Python mineures (`fastapi` 0.162.2, `pydantic` 2.14.3, `SQLAlchemy` 2.1.8, `pyHanko` 0.38.1, `anyio`, `click`, `python-multipart`, `opentelemetry-api`), `vite` 8.3.8 et `@vitejs/plugin-react` 6.3.0, image de développement `mailpit` v1.33, et les actions GitHub `codeql-action` 4.39.3 (`init` et `analyze` ensemble, les deux doivent avoir la même version), `softprops/action-gh-release` 3.0.4 et `docker/login-action` 4.8.0. Aucun changement de comportement attendu.
- **Dependabot ignore les images `python` 3.13 et plus** (`.github/dependabot.yml`) : Python reste en 3.12 tant que la CI, les scans de sécurité et les images ne migrent pas ensemble, par étapes.
- **Registre des traitements RGPD (modèle) à jour pour la 0.8.0** : `docs/modeles/registre-traitements-rgpd.md` décrit la version 0.8.0, le constat de non-restitution (`non_restitue_le`, `motif_non_restitution` en liste fermée, migration `0023`, routes `POST /lifecycle/non-restitue` et `POST /lifecycle/depart/{user_id}/cloturer`), ses destinataires (motif réservé à l'informatique), sa durée de conservation et son effacement par la purge RGPD. Le modèle signale aussi que la purge ignore un salarié `sorti` sans `date_sortie`. Documentation seule, aucun changement de comportement.
- **Exemples de version à jour dans la documentation** : `docs/INSTALLATION.md`, `docs/PUBLIER.md`, `docker-compose.ghcr.yml`, `scripts/update.sh` et le commentaire de `.github/workflows/release.yml` citent la version 0.8.0 en exemple (au lieu de 0.7.0) ; la procédure de publication et le commentaire de `release.yml` utilisent `vX.Y.Z`. Commentaire du CI précisé (le comportement de `node --test` avec un dossier dépend de la version de Node). Aucun changement de comportement.
- **Noms fictifs dans le jeu de démonstration, les exemples d'import et la documentation** : les entités (« Groupe Exemple », « Exemple Nord », « Exemple Sud », « Exemple Est », « Exemple Ouest », « Exemple Services ») et l'application (« ERP Gestion ») remplacent des noms d'organisations réelles. Concerne `scripts/demo_data.py`, les exemples du module d'import, les fichiers de `import-modeles/`, le README, la SPEC et `docs/API.md`. Aucun changement de comportement. Pour obtenir les nouveaux noms sur une instance déjà chargée : `bash scripts/demo.sh effacer` puis `bash scripts/demo.sh charger`. Les 14 captures du guide (`docs/captures/`) qui montraient ces noms, ou des identifiants de comptes de test les contenant, ont été refaites avec le jeu à noms fictifs. Les exemples de clé de rangement documentaire (`docname.py`, `filestore.py`, `docs/DOCUWARE.md`) utilisent désormais des initiales génériques (CMA) plutôt que celles de l'auteur.
- **Chaîne de construction du frontend sous Node 24 (LTS)** : l'étape de build de `frontend/Dockerfile`, le CI et `scripts/securite_scan.sh` passent de Node 20 (fin de vie depuis avril 2026) à Node 24. Aucun changement pour l'utilisateur : l'image finale reste servie par nginx, le code et les dépendances du frontend sont inchangés.

## [0.8.0] - 2026-11-06

### Mise à jour depuis 0.7.1
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Cette version contient une **migration** (`0023`, ajout de colonnes et d'une valeur d'énumération, aucune perte de données). Changer `KIKAN_VERSION` dans `.env` pour `0.8.0`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.8.0` sous Linux) ; les quatre images ensemble.
- Les fichiers compose n'ont pas changé depuis la 0.7.1.
- Retour en arrière : restaurer la sauvegarde (la migration `0023` ne se défait pas si des matériels sont déjà « non restitués »).

### Vérifié
- Pré-version 0.8.0-rc.1 essayée à la main sur la préprod par des testeurs, retours favorables (le détail des scénarios essayés n'est pas consigné).
- Suite de tests complète sur une base de test (hors sauvegarde de bout en bout), et intégration continue de `main` verte.
- Images de la 0.8.0 identiques à celles de la rc.1 sur le plan du code : aucune modification entre les deux.

### Ajouté
- **Agent de relecture de la base de données (`.claude/agents/database-reviewer.md`)** : relecteur PostgreSQL pour Kikan (index, verrous, migrations Alembic, données personnelles dans le schéma, cloisonnement côté application). Adapté de l'agent du dépôt ECC (affaan-m/ECC, licence MIT, lui-même issu des Supabase Agent Skills, MIT) : mentions Supabase retirées, règles de Kikan ajoutées. Il n'interroge que la base de test, en lecture seule. Aucun code applicatif, aucune donnée personnelle.
- **Matériel non restitué et clôture de départ sans matériel (lot 1bis)** :
  - **Migration `0023_materiel_non_restitue`** : valeur `non_restitue` ajoutée au type enum `assetstatus` ; colonnes `non_restitue_le` (date) et `motif_non_restitution` (varchar) ajoutées à la table `assignment_assets` pour tracer l'événement dans l'affectation sans altérer l'intégrité de la charte ou du PDF scellé d'origine. Rétrogradation (downgrade) réversible vérifiant qu'aucun matériel n'est au statut `non_restitue`.
  - **Routes API du cycle de vie** :
    - `POST /lifecycle/non-restitue` : enregistrement du constat de non-restitution par l'informatique pour un salarié en départ (`en_depart`). Motifs en liste fermée (`perte`, `vol`, `refus_de_restituer`, `salarie_injoignable`, `autre`). L'actif passe au statut `non_restitue` et quitte les détentions du salarié. Si aucun matériel ne reste détenu, le salarié passe automatiquement au statut `sorti`. Audit consigné sans nom de salarié ni numéro de série.
    - `POST /lifecycle/depart/{user_id}/cloturer` : clôture du départ sans matériel par les RH ou l'informatique pour un salarié `en_depart` ne détenant aucun matériel (par exemple aucun matériel attribué ou après constat de non-restitution). Transition immédiate vers le statut `sorti`.
  - **Règles de gestion du statut `non_restitue`** :
    - Un matériel non restitué ne peut être ni réaffecté (`POST /assignments`), ni échangé (`POST /assignments/echange`), ni réformé en lot (`POST /assets/reforme-lot`), ni modifié directement vers ou depuis ce statut (`POST /assets`, `PUT /assets/{id}`) sous peine de conflit (`409`).
    - Énumération des statuts de statistiques (`/stats`) complétée avec `non_restitue` (« Non restitué ») et `rendu` (« Rendu »).
  - **Parcours de départ guidé (`GET /parcours/depart/{user_id}`)** :
    - Étape 3 (Restitution) : passe à l'état `fait` avec le détail adapté (« Non restitué (constat) », « Restitué (signé) », mixte ou « Aucun matériel ») lorsque 0 matériel reste affecté.
    - Journal des événements : ajout de l'événement « Constat de non-restitution : <type> » avec date sans divulgation du motif ni données d'identification.
    - Prochaine action : propose l'action `cloturer_depart` (« Clôturer le départ ») dès que le salarié est `en_depart` et ne détient aucun matériel.
    - Motifs de non-restitution réservés au rôle informatique (`materiels_non_restitues` omis pour les rôles RH et lecture).
  - **Interface utilisateur (`/depart/:id` et `/materiel`)** :
    - Formulaire de constat de non-restitution pour l'informatique avec sélection de matériel, choix du motif, case de confirmation explicite et gestion d'erreur accessible (`role="alert"`).
    - Dialogue de confirmation pour la clôture du départ sans matériel (RH et informatique).
    - Affichage de l'encart des matériels non restitués avec motif et date (informatique uniquement).
    - Filtre par statut dans la liste du matériel complété par `non_restitue` avec verrouillage explicatif lors de la consultation.
  - **Cinq questions RGPD (nouvelle donnée : constat de non-restitution)** : 1) *Quelle donnée ?* la date du constat et un motif en liste fermée (`perte`, `vol`, `refus_de_restituer`, `salarie_injoignable`, `autre`, sans texte libre), par matériel, sur la ligne d'affectation du salarié. 2) *Pourquoi ?* tracer qu'un matériel n'a pas été récupéré après un départ (suivi des actifs) et le sortir des rappels et renouvellements. 3) *Qui la voit ?* le motif et la liste des matériels non restitués (avec numéro de série) : l'informatique seule ; l'existence d'un constat (nombre, journal daté sans motif) : les trois rôles dans leur portée d'entité ; les RH voient déjà le numéro de série du matériel encore détenu (décision du parcours de départ) ; jamais de matricule ni d'e-mail. 4) *Combien de temps ?* comme l'affectation du salarié ; l'actif, lui, reste dans l'inventaire. 5) *Comment l'effacer ?* par la purge RGPD du salarié, qui supprime ses lignes d'affectation et donc le constat et le motif (vérifié par `C1bis-8a`) ; aucun numéro de série ni nom de salarié dans l'entrée du journal d'audit.
- Tests : nouvelle suite `tests/depart_exception_check.py` (36 vérifications couvrant les 8 critères d'acceptation du lot 1bis), tests unitaires frontend (`frontend/src/parcours.test.js` à 9 tests, 36 au total), actualisation de `tests/parcours_depart_check.py`.

### Modifié
- **Contrat de `GET /parcours/depart/{user_id}`** : le champ `message_attente` est retiré (il n'avait de sens que tant que la clôture d'un départ n'existait pas) ; le champ `prochaine_action` peut maintenant porter `"vers": null` avec un `action_id` (`cloturer_depart`), pour une action exécutée dans la page. Les champs `materiels_non_restitues` (informatique seule) et `reserves` (« n materiel(s) non restitue(s) ») sont ajoutés.
- **Rapport mensuel par e-mail** : la ligne « Parc » compte les matériels « non restitués », et le compteur « Renouvellements dans les 12 prochains mois » n'inclut plus les matériels non restitués (les autres statuts sont inchangés).
- **Messages d'erreur 409 de la remise et de l'échange** : un matériel non restitué est désigné par son identifiant interne (jamais par son numéro de série) ; le constat de non-restitution ne donne aucun identifiant pour un matériel refusé.

### Corrigé
- **Verrous sur les opérations en lot** : `POST /assets/reforme-lot`, `POST /assets/suppression-lot` et `POST /users/suppression-lot` verrouillent
  maintenant les lignes concernées (ordre des identifiants, comme la remise) avant de décider et d'écrire. Avant, une remise validée au même instant
  pouvait être écrasée (actif réformé alors qu'il est affecté) ou faire échouer la suppression sur la clé étrangère (erreur 500). La simulation ne
  verrouille rien. Nouveaux scénarios dans `tests/verrous_check.py`.
- **Statut du salarié relu après le verrou** : le verrou pris sur le salarié rafraîchit sa fiche (`populate_existing`) ; l'échange de matériel
  revérifie « en poste » après le verrou, la restitution, le constat de non-restitution et la clôture de départ lisent le statut à jour.
- **Mode de production par défaut partout** : la vérification de mise à jour (`À propos`) utilise le même réglage `KIKAN_ENV` que le reste de l'API
  (sans réglage : production, donc HTTPS exigé).
- **Parcours de départ : la pastille n'affiche plus « Parcours terminé » tant que la clôture reste à faire.** Pour un salarié en départ sans matériel, elle indique maintenant « Clôture du départ en attente ». Aucun changement d'API.
- **Un matériel non restitué n'invite plus à le « passer au statut réformé ».** Ce statut est figé : la suppression (unitaire et en lot) répond « se conserve dans l'inventaire », et le bouton *Supprimer* n'est plus proposé pour ce matériel dans la liste. Le refus de suppression (409) est inchangé.

## [0.7.1] - 2026-11-05

Version corrective : les limites de connexion et d'import réglables par `.env` sont enfin transmises à l'API, la documentation est contrôlée et mise à jour, et un modèle de registre des traitements RGPD est fourni. **Aucune migration de base de données** ; **le code de l'application est inchangé** (aucun changement dans les images `api`, `web`, `converter`, `backup` par rapport à la 0.7.0, hors numéro de version).

### Mise à jour depuis 0.7.0
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.7.1`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.7.1` sous Linux) ; les quatre images ensemble.
- **Le correctif des limites est dans `docker-compose.yml`, pas dans les images.** Si vous avez copié les fichiers compose sur votre serveur (installation par images publiées), **remplacez-les par ceux de la 0.7.1** ; sans cela, `KIKAN_LOGIN_MAX_FAILS`, `KIKAN_LOGIN_WINDOW_SEC`, `KIKAN_MAX_IMPORT_MB` et `KIKAN_MAX_IMPORT_ROWS` restent sans effet. Les valeurs par défaut sont inchangées.
- **Aucune migration.** Retour arrière : repasser `KIKAN_VERSION` à `0.7.0` ; aucune restauration n'est nécessaire.

### Corrigé
- **Les limites réglables par `.env` sont enfin transmises à l'API.** `KIKAN_LOGIN_MAX_FAILS`, `KIKAN_LOGIN_WINDOW_SEC` (verrouillage de connexion), `KIKAN_MAX_IMPORT_MB` et `KIKAN_MAX_IMPORT_ROWS` (plafonds d'import) étaient documentées dans `.env.example` et le README mais absentes du service `api` de `docker-compose.yml` : les écrire dans `.env` n'avait aucun effet, seule la valeur par défaut s'appliquait. Elles sont maintenant passées au conteneur, avec les mêmes valeurs par défaut (5 échecs, 900 s, 5 Mo, 20 000 lignes) : **aucun changement de comportement** tant que vous ne les modifiez pas. Elles sont lues au démarrage : relancer l'API (`docker compose up -d`) après un changement. Aucune migration, image `api` inchangée.

### Documentation
- **Contrôle de la documentation (0.7.0)** : versions d'exemple passées de 0.5.0 à 0.7.0 (installation, publication, `update.sh`) ; `.env.example` (clé secrète obligatoire en production) ; SSO décrit en rôles d'application `Kikan.IT` / `Kikan.RH` ; paragraphe SharePoint/DocuWare du README corrigé (dépôt par API déjà géré) ; suppression en lot, suppression des liens externes, import GLPI et parcours de départ ajoutés au guide, à `SECURITY.md` et à la feuille de route ; formulations « infalsifiable », « stockage immuable » et « conformité » ramenées à ce que fait réellement Kikan ; `docs/API.md` (longueurs) ; références à des outils personnels retirées de `SPEC.md`.
- **Modèle de registre des traitements RGPD** ([docs/modeles/registre-traitements-rgpd.md](docs/modeles/registre-traitements-rgpd.md)) : registre de l'article 30 prérempli pour Kikan (quatre traitements, données, destinataires, durées de conservation, sous-traitants, mesures de sécurité, droits des personnes), avec les points à compléter ou à faire valider par le DPO. Relu contre le code et la documentation ; une durée de conservation du journal d'audit et le moyen d'exercer le droit d'accès restent à décider. Lien depuis [docs/RGPD.md](docs/RGPD.md).

### Modifié
- **Publication : commentaire de version exact pour `softprops/action-gh-release`** (`release.yml`, `# v3.0.3` au lieu de `# v3`) : corrige un avertissement de zizmor 1.31.1 qui bloquait les demandes de fusion. Aucun effet sur les images.

### Vérifié
- Intégration continue de chaque PR de la version (#111 à #115) : 11 contrôles réussis.
- `docker compose config` rend les valeurs par défaut des quatre limites (5, 900, 5, 20 000) et applique les surcharges d'un `.env`.
- **Plateforme de développement et préproduction mises à jour en 0.7.1** (via la 0.7.1-rc.1 puis la 0.7.1, sauvegarde faite avant chaque mise à jour, fichiers compose de la préproduction remplacés) : API en mode production, migration `0022` inchangée, données intactes, et les quatre variables visibles dans l'environnement du conteneur `api`.
- **Dans le navigateur, sur la préproduction en 0.7.0** (essai à la main, 2026-11-05) : la suppression de salariés en lot et les filtres de sélection des salariés à l'import GLPI fonctionnent. Le SSO Microsoft 365, la tablette de signature (TLS restreint) et la connexion à GLPI, qui n'avaient pas été retestés depuis la 0.6.1, fonctionnent aussi.

### Resté non vérifié
- **L'effet d'une valeur modifiée** pour les quatre limites : seules les valeurs par défaut ont été vues dans le conteneur démarré, aucune surcharge n'a été essayée de bout en bout.
- Le parcours de départ guidé (`/depart/:id`) et le suffixe `nom-ANNÉE` des doublons de nom de PC contre un vrai GLPI n'ont pas été essayés à la main. Le nettoyage des liens orphelins documenté dans `docs/GLPI.md` n'a pas été exécuté tel quel.

## [0.7.0] - 2026-11-05

Version de fonctionnalités : import GLPI avec le nom du PC comme identifiant interne, suppression de salariés en lot, filtres et sélection en masse des salariés à l'import GLPI, parcours de départ guidé, et une correction qui rend de nouveau réimportables les éléments GLPI supprimés. **Aucune migration de base de données** ; l'API gagne deux routes (compatibles), donc les quatre images sont à mettre à jour ensemble.

### Mise à jour depuis 0.6.1
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.7.0`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.7.0` sous Linux) ; les quatre images ensemble.
- **Aucune migration.** Retour arrière : repasser `KIKAN_VERSION` à `0.6.1` ; aucune restauration n'est nécessaire.
- **Changement de comportement à l'import GLPI.** Par défaut, l'identifiant interne vient maintenant du **nom du PC** GLPI (et non plus du numéro d'inventaire). Les matériels déjà importés ne changent pas. Pour garder l'ancien comportement, choisissez *Numéro d'inventaire* dans *Paramétrage, Intégrations, GLPI, Correspondance des champs* et enregistrez, **avant le prochain import**.
- **Si vous avez supprimé du matériel ou des salariés importés de GLPI avant cette version**, leurs liens GLPI sont restés en base et ces éléments apparaissent « Déjà lié » sans pouvoir être réimportés. La mise à jour ne les nettoie pas : lancez la procédure de [docs/GLPI.md](docs/GLPI.md) (section « Liens orphelins après une suppression »), après la sauvegarde.

### Ajouté
- **GLPI : filtres et sélection en masse des salariés à l'import.** Dans *Paramétrage, onglet Intégrations, section GLPI*, l'aperçu d'import offre désormais pour les salariés les mêmes contrôles que pour le matériel : recherche libre (identifiant GLPI, prénom, nom, e-mail, matricule, sans accent ni casse), filtre par état d'import, filtre par entité GLPI avec *Tous sauf cette entité*, boutons *Cocher les N affichés*, *Décocher les affichés*, *Tout décocher* et *Effacer les filtres*, et compteur *N affichés sur M, K sélectionné(s)*. Les homonymes restent exclus du cochage en masse (ils exigent un choix *lier* ou *créer*) ; les décocher remet leur liste déroulante à *Ne pas importer*. Interface seulement : aucune migration, aucun changement d'API.
- **Suppression de salariés en lot** (rôle informatique) : cases à cocher dans la liste des utilisateurs, *Cocher les N affichés* (jusqu'à 500), puis récapitulatif obligatoire avant la suppression (`POST /users/suppression-lot`, simulation par défaut). Un salarié ayant une affectation de matériel, un accès applicatif ou un besoin est refusé avec le même message que la suppression unitaire (conservation par le statut « sorti », effacement définitif par la purge RGPD) ; un salarié hors périmètre ou inexistant est refusé comme introuvable sans rien révéler. Chaque suppression est journalisée sans aucune donnée personnelle (`users/{id}`, détail « suppression en lot »). Aucune migration.
- **GLPI : correspondance du champ vers l'identifiant interne.** Dans *Paramétrage, onglet Intégrations, section GLPI*, nouveau bloc *Correspondance des champs* permettant de choisir quel champ GLPI alimente l'identifiant interne Kikan (`identifiant_interne`, réglage `glpi_champs`) à l'import : *Nom (nom du PC)* (`name`, **valeur par défaut**), *Numéro d'inventaire* (`otherserial`, comportement des versions précédentes) ou *Numéro de série* (`serial`). Avec *Nom*, si le nom est déjà pris comme identifiant interne (sans tenir compte de la casse), Kikan attribue `nom-ANNÉE` (année en cours), puis `nom-ANNÉE-2`, `-3`, etc. (100 caractères au plus) ; l'aperçu d'import affiche une colonne *ID interne proposé*. Avec *Numéro d'inventaire* ou *Numéro de série*, un doublon reste refusé. Un matériel déjà connu par son numéro de série est lié sans modifier son identifiant interne. L'export vers GLPI est inchangé : l'identifiant interne continue d'être écrit dans le nom et dans le numéro d'inventaire (`otherserial`) des matériels créés. Aucune migration.
- **Parcours de départ guidé en étapes (lot 1)** : nouvelle route `GET /parcours/depart/{user_id}` et page `/depart/:id` (accessible depuis la page *Sorties* via le bouton *Suivre le parcours*). Affiche en lecture seule les étapes du départ (départ déclaré, matériel à récupérer avec numéro de série pour l'identification formelle par les RH ou l'informatique, restitution signée avec signalement d'un éventuel retard après la date de sortie, nombre d'accès applicatifs encore actifs, passage au statut « sorti » avec réserve éventuelle sur les accès restants, et étape « Purge RGPD possible » réservée au rôle informatique), le journal des faits horodatés stockés et l'encart de prochaine action. Composant visuel `EtapesParcours` partagé avec le parcours d'arrivée (`/arrivee/:id`). Aucune écriture en base à la lecture, aucune nouvelle table ni migration, aucune donnée personnelle supplémentaire stockée (5 questions RGPD : données déjà existantes sur le salarié, ses affectations, ses signatures et ses accès ; finalité = suivi coordonné du départ entre RH et informatique ; visibilité = tous les rôles authentifiés dans leur portée d'entité, ni matricule ni e-mail renvoyés, étape de purge réservée à l'informatique ; conservation et effacement = identiques à la fiche salarié, `404` après purge RGPD).
- Tests : nouvelles suites `tests/parcours_depart_check.py` (29 vérifications couvrant les 19 critères d'acceptation du lot 1) et `tests/users_suppression_lot_check.py`, `frontend/src/parcours.test.js` (7 tests unitaires), tests de sélection multiple dans `frontend/src/tableau.test.js` vérifications de correspondance de champ dans `tests/glpi_check.py` et 6 tests unitaires de la sélection des salariés GLPI (`frontend/src/glpiSelection.test.js`).

### Corrigé
- **GLPI : les tableaux de correspondance (champs et entités) s'enregistrent dès le changement.** Jusqu'ici, choisir une valeur dans la liste modifiait seulement le formulaire : sans clic sur *Enregistrer* dans le bloc du haut, l'import utilisait l'ancien réglage sans rien signaler (constaté : *Nom (nom du PC)* choisi mais jamais enregistré, l'import prenait le numéro d'inventaire). Le choix est maintenant enregistré tout de suite, avec un message de confirmation, sans toucher aux autres réglages du formulaire en cours de modification ; *Lire GLPI* refuse de s'exécuter tant que des réglages modifiés ne sont pas enregistrés. Aucune migration.
- **La suppression d'un matériel ou d'un salarié supprime aussi son lien avec GLPI (ou tout système externe).** Jusqu'ici le lien survivait à la fiche : l'élément restait « Déjà lié » dans l'aperçu d'import GLPI et ne pouvait plus être réimporté (l'import le refusait comme « hors périmètre »). Corrigé pour la suppression unitaire et en lot, des matériels et des salariés, et pour l'annulation d'un import. La purge RGPD le faisait déjà pour les salariés. **Les liens déjà orphelins ne sont pas nettoyés par la mise à jour** : après une suppression antérieure, supprimer les lignes de `external_links` dont la fiche n'existe plus (voir la procédure dans la section GLPI de `docs/GLPI.md`). Aucune migration.
- Tests : `tests/glpi_check.py` vérifie qu'un matériel, puis un salarié, supprimés (unitairement et en lot) redeviennent importables.
- **Statistiques : jour de l'organisation.** La période par défaut des statistiques et la date du nom des exports (`kikan-statistiques-AAAA-MM-JJ`) utilisaient la date UTC du serveur : entre minuit et 1 h (2 h l'été) à Paris, elles avaient un jour de retard sur les mouvements comptés à l'heure de Paris. Elles suivent désormais le fuseau de l'organisation (`KIKAN_TIMEZONE`, Europe/Paris par défaut). Les exports de prévisions, de rapports et de revues d'accès ont le même défaut de nom de fichier et ne sont pas traités ici.

### Modifié
- **Publication : délai du job de construction ramené de 45 à 15 minutes** (`release.yml`). Une construction des images dure environ 5 minutes ; un job bloqué (comme celui de la 0.6.0) est maintenant arrêté au bout de 15 minutes au lieu de 45. Aucun effet sur les images.

### Documentation
- **README : Kikan et GLPI, complémentaires.** Nouvelle section sous « Intégrations » (tableau des rôles respectifs de Kikan et de GLPI) et phrase d'introduction ; la colonne GLPI décrit GLPI de base, hors plugins, d'après notre connaissance de l'outil, sans vérification contre un GLPI.

### Vérifié
- Intégration continue de chaque PR de la version (#102 à #109) : 11 contrôles réussis, suite de tests complète comprise.
- Suites `glpi_check`, `users_suppression_lot_check`, `assets_suppression_lot_check` et `scope_check` (inventaire des routes) sans échec sur la pile de test ; tests unitaires de sélection multiple (`tableau.test.js`) et de sélection des salariés GLPI réussis.
- Plateforme de développement et préproduction mises à jour en **0.7.0-rc.3** (aucune migration, API en mode production), sauvegarde faite avant chaque mise à jour.
- **Dans le navigateur, sur la préproduction (0.7.0-rc.3)** : la correspondance des champs GLPI (nom du PC par défaut, enregistrement dès le changement) et l'import qui en découle fonctionnent, constaté par l'utilisateur.

### Resté non vérifié
- Le cas des doublons de nom de PC (`nom-ANNÉE`) n'a été testé que contre le faux GLPI intégré aux tests, pas contre un GLPI réel.
- La suppression de salariés en lot, le parcours de départ et les filtres de sélection des salariés GLPI n'ont pas été essayés à la main dans le navigateur au moment de la rédaction.
- Les deux requêtes de nettoyage des liens orphelins documentées dans `docs/GLPI.md` n'ont pas été exécutées telles quelles : sur la préproduction, les liens ont été supprimés avec les fiches par une autre requête.

## [0.6.1] - 2026-11-04

Version corrective, interface seulement : **aucune migration, aucun changement d'API, aucun point de vigilance à la mise à jour**. Elle traite les appels en double de l'accueil signalés dans les points non vérifiés de la 0.6.0.

### Mise à jour depuis 0.6.0
- Faire une sauvegarde par précaution ([SAUVEGARDE.md](docs/SAUVEGARDE.md)), changer `KIKAN_VERSION` dans `.env` pour `0.6.1`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.6.1` sous Linux) ; les quatre images ensemble. Seul le code de l'interface change.

### Corrigé
- **Accueil : les compteurs ne sont plus chargés plusieurs fois.** À l'ouverture, le menu et le tableau de bord lisaient chacun `/api/stats`, `/api/revues/anomalies` et `/api/renouvellements` (soit 2 appels par route, 3 avec un retour de focus de la fenêtre). Les compteurs viennent maintenant d'un seul chargement partagé (`CompteursProvider`) : 1 appel par route à l'ouverture. Revenir sur l'accueil relit les compteurs si la dernière lecture date de plus de 5 secondes (les chiffres restent à jour), et un second retour plus rapide ne rappelle rien. Interface seulement : aucune migration, aucun changement d'API.
- Tests : 4 tests de la règle de rechargement (`frontend/src/compteurs.test.js`).
- **Construction de l'image web : plus d'émulation pour la compilation du front.** Lors de la publication des versions 0.6.0 et 0.6.1, l'étape `npm ci` en arm64 (sous émulation QEMU) a planté (`Illegal instruction`) et bloqué le job pendant 45 minutes ; la 0.6.0 n'est passée qu'après un relancement. La compilation (`dist`, du JavaScript statique identique pour toutes les architectures) se fait maintenant sur la machine de build (`FROM --platform=$BUILDPLATFORM`). Le contenu de l'image ne change pas.

### Vérifié
- **Dans le navigateur** (plateforme de développement, rôle informatique), avant la fusion : 1 appel par route à l'ouverture au lieu de 2 ; retour sur l'accueil après une absence longue : les compteurs sont relus ; retour rapide : aucun appel.
- Intégration continue de la branche : 11 contrôles réussis.
- **Image web** : construite en local pour `linux/arm64` (l'étape Node tourne sur la machine hôte, 7 secondes) ; l'image obtenue est bien en arm64.

### Resté non vérifié
- **Rôle RH** dans le navigateur (ce rôle ne lit pas `/stats` ni les renouvellements) : pas essayé à la main.
- Aucune installation de production n'a été mise à jour.

## [0.6.0] - 2026-11-03

Version finale : elle reprend tout le contenu de la préversion 0.6.0-rc.1 (ci-dessous) sans autre changement de code. **Une migration de base de données (`0022`)** et **quatre changements qui peuvent empêcher une installation existante de démarrer ou de se connecter** : lisez la liste avant de mettre à jour.

### Mise à jour depuis 0.5.3
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.6.0`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.6.0` sous Linux) ; les quatre images ensemble. Retour arrière : restaurer la sauvegarde (base de données et volumes) ; ne repassez pas `KIKAN_VERSION` à une version antérieure sans restaurer.
- **Vérifiez ces quatre points avant la mise à jour** (détails dans la préversion ci-dessous) :
  1. **`.env`** : sans ligne `KIKAN_ENV` (ou vide) **et** sans `KIKAN_SECRET_KEY` de 32 caractères minimum, l'API ne démarre plus. Un `.env` qui contient `KIKAN_ENV=development` sur un serveur d'exploitation reste en développement : passez-le à `production`.
  2. **Clients TLS anciens** : seules les suites ECDHE avec AES-GCM ou ChaCha20-Poly1305 sont acceptées en TLS 1.2 ; essayez la tablette de signature.
  3. **Partage WebDAV** : les redirections ne sont plus suivies ; `KIKAN_WEBDAV_URL` doit être l'adresse finale.
  4. **Serveurs GLPI et SMTP** : les adresses link-local, multicast, non spécifiées ou de métadonnées cloud sont refusées (les adresses privées restent acceptées).
- Depuis une 0.6.0-rc.1 : aucune migration de plus.

### Vérifié depuis la préversion
- **Mise à jour** de la plateforme de développement vers la 0.6.0-rc.1 (sauvegarde relue avant) : migration `0022` appliquée, table `revoked_tokens` présente, données intactes, démarrage sans erreur.
- **Dans le navigateur** : un seul appel `/auth/me` au chargement ; page À propos (version `0.6.0-rc.1`, mention de Gemini) ; liste du matériel (sélection multiple, filtre « Retours en stock ») ; déconnexion : `POST /auth/logout` répond 204, une ligne est ajoutée à `revoked_tokens` avec une expiration future, puis `/auth/me` répond 401.
- **Mode production par défaut** : l'API démarrée sans `KIKAN_ENV` (copie du `.env` sans cette ligne) tourne en `production`, sans erreur ni avertissement ; `/docs`, `/openapi.json` et `/redoc` répondent 404 ; retour ensuite à la configuration de développement.
- **TLS** (`openssl s_client`) : trois suites CBC ou à échange RSA statique refusées, la suite ECDHE avec AES-GCM acceptée.

### Resté non vérifié
- **Rejeu à la main** d'un jeton copié après déconnexion : le cookie de session est `HttpOnly`, donc illisible depuis la page ; le rejeu est couvert par `session_cookie_check`, pas essayé à la main.
- **Tablette de signature ancienne**, **vrai serveur WebDAV** (Nextcloud, IIS), **vrai nom DNS pointant vers une adresse réservée** : non essayés (redirections et résolution de noms simulées dans les tests).
- **Refus de démarrer en production avec une clé faible** : vérifié par `security_check` (démarrage de l'application dans un sous-processus), pas sur un conteneur réel.
- **Aucune installation de production** n'a été mise à jour : seule la plateforme de développement l'a été.
- **Appels en double** observés sur l'accueil (`/api/stats`, `/api/revues/anomalies`, `/api/renouvellements`, trois fois chacun) : non traités, sans lien avec le lot C.

## [0.6.0-rc.1] - 2026-11-03

Pré-version issue de l'audit du 2026-11-01 (lot C, durcissement). **Une migration de base de données (`0022`)** et **plusieurs changements qui peuvent empêcher une installation existante de démarrer ou de se connecter** (voir ci-dessous) : à essayer sur une copie avant la version finale. Aucun changement d'API.

### Mise à jour depuis 0.5.3
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.6.0-rc.1`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.6.0-rc.1` sous Linux). Les quatre images sont à mettre à jour ensemble ; l'application est brièvement indisponible pendant le redémarrage.
- **Migration `0022`** : crée la table `revoked_tokens` (identifiants de jetons fermés à la déconnexion). Elle ne modifie aucune donnée existante. Retour arrière : restaurer la sauvegarde (base de données et volumes), le plus sûr ; ne repassez pas `KIKAN_VERSION` à une version antérieure sans restaurer.
- **Avant de mettre à jour, vérifiez ces quatre points**, qui sont les ruptures possibles :
  1. **`.env` : `KIKAN_ENV` et `KIKAN_SECRET_KEY`.** Le mode par défaut devient `production`. Sans ligne `KIKAN_ENV` (ou si elle est vide) **et** sans `KIKAN_SECRET_KEY` de 32 caractères minimum, l'API refuse de démarrer (message explicite dans `docker compose logs api`) : définissez la clé. À l'inverse, un `.env` qui contient `KIKAN_ENV=development` sur un serveur d'exploitation reste en développement : passez-le à `production`.
  2. **Clients TLS anciens.** nginx n'accepte plus en TLS 1.2 que des suites ECDHE avec AES-GCM ou ChaCha20-Poly1305 (plus de CBC ni d'échange RSA statique). Les navigateurs et tablettes récents n'y voient rien ; un poste très ancien, ou un outil de supervision ancien, ne pourra plus se connecter. Essayez votre **tablette de signature** après la mise à jour.
  3. **Partage WebDAV.** Les redirections ne sont plus suivies. Si `KIKAN_WEBDAV_URL` redirige (http vers https, barre oblique finale manquante), le dépôt et la lecture échoueront avec « redirigé (HTTP 30x), redirection non suivie » : mettez l'adresse finale.
  4. **Serveurs GLPI et SMTP.** Une adresse link-local, multicast, non spécifiée ou de métadonnées cloud (ou un nom qui y pointe) est refusée. Les adresses privées (`10.x`, `192.168.x`) restent acceptées : peu probable d'être concerné.
- **Sessions ouvertes pendant la mise à jour** : elles continuent de fonctionner, mais ne sont pas révocables à la déconnexion (elles n'ont pas d'identifiant) ; elles expirent normalement.

### Sécurité
- **Déconnexion : le jeton de session est révoqué.** Jusqu'ici la déconnexion effaçait seulement le cookie : un jeton copié avant (journal, proxy, poste partagé) restait valable jusqu'à son expiration, 12 h au plus. Chaque jeton porte maintenant un identifiant aléatoire (`jti`), conservé dans la nouvelle table `revoked_tokens` à la déconnexion et refusé ensuite (401). Les autres sessions du même compte restent ouvertes. La déconnexion répond toujours 204, même sans jeton ou avec un jeton invalide.
- **Migration `0022`** (une table). **Les sessions ouvertes avant la mise à jour n'ont pas d'identifiant** : elles ne sont pas révocables et expirent normalement, mais continuent de fonctionner.
- Les cinq questions : donnée = identifiant aléatoire du jeton et sa date d'expiration (aucune donnée personnelle) ; pourquoi = rendre la déconnexion effective ; qui la voit = personne dans l'interface ; combien de temps = jusqu'à l'expiration du jeton, supprimée à la déconnexion suivante ; effacement = suppression automatique des lignes expirées.
- **TLS : suites de chiffrement restreintes.** nginx acceptait en TLS 1.2 des suites CBC et l'échange de clé RSA statique (sans confidentialité persistante : une clé privée du serveur volée plus tard permettrait de déchiffrer des échanges enregistrés). Seules restent les suites ECDHE avec chiffrement authentifié (AES-GCM, ChaCha20-Poly1305) ; TLS 1.3 est inchangé et les tickets de session sont désactivés. **Compatibilité** : les navigateurs et tablettes récents n'y voient rien ; un très vieux poste ou un outil ancien qui ne sait pas faire d'ECDHE avec GCM ne pourra plus se connecter. Mesuré avec `openssl s_client` sur la pile de développement : les 5 suites CBC et RSA statiques essayées sont refusées, les 3 suites ECDHE essayées passent. Une vérification statique de `frontend/nginx.conf` est ajoutée à `tests/hygiene_check.py`. Aucune migration, aucun changement d'API.
- **WebDAV : les redirections ne sont plus suivies.** Le client WebDAV suivait les redirections HTTP et renvoyait l'en-tête `Authorization` (identifiants ou jeton du partage) au nouvel hôte : un partage mal configuré ou compromis pouvait rediriger vers un autre serveur et recevoir les identifiants. Comme pour SharePoint, DocuWare, GLPI et Microsoft 365, une redirection est maintenant une erreur explicite (« redirigé (HTTP 302), redirection non suivie ») qui invite à corriger `KIKAN_WEBDAV_URL`. **Effet à connaître** : un partage dont l'adresse configurée redirige légitimement (http vers https, barre oblique finale manquante) cessera de fonctionner tant que l'adresse n'est pas corrigée ; la création de dossiers (`MKCOL`) tolère toujours le 301 « existe déjà ». Test : le faux serveur de `documents_check` redirige vers un autre port ; l'ancien code lui envoyait l'en-tête, le nouveau ne lui envoie rien (5 vérifications). Aucune migration, aucun changement d'API.
- **Adresses des serveurs GLPI et SMTP : filtre commun.** Un administrateur (ou un compte informatique détourné) pouvait pointer le connecteur GLPI ou le serveur SMTP vers une adresse interne sensible. GLPI refusait seulement les adresses IP link-local écrites en clair ; SMTP n'avait aucun filtre d'adresse ; aucun des deux ne regardait vers où un **nom** de serveur résout. Un module commun (`netguard`) refuse maintenant les adresses link-local (dont les métadonnées cloud `169.254.169.254`), multicast, non spécifiée, et les adresses de métadonnées Alibaba, Azure et AWS IPv6, qu'elles soient écrites en clair ou obtenues en résolvant le nom (une seule adresse refusée suffit). Contrôle à l'enregistrement du réglage et à chaque envoi de courriel ou connexion GLPI. **Les réseaux privés et le bouclage restent permis** : un GLPI ou un serveur de messagerie interne est le cas normal.
- **Limite connue** : le nom est résolu à nouveau au moment de la connexion ; un attaquant qui maîtrise le DNS pourrait répondre autre chose entre le contrôle et la connexion. Le risque est borné par le fait que seul un compte informatique règle ces adresses. Un nom introuvable n'est pas refusé ici (la connexion échouera avec son propre message).
- Tests : 27 vérifications dans `security_check` (adresses refusées et permises, noms simulés pointant vers une adresse réservée ou privée, refus par l'API GLPI et SMTP). Aucune migration, aucun changement d'API.
- **`KIKAN_ENV` vaut `production` par défaut.** Un `.env` sans cette ligne (ou avec une valeur vide) démarrait en mode développement : clé de session générée au hasard, documentation de l'API exposée. Le défaut est maintenant le mode sûr : l'application refuse de démarrer sans `KIKAN_SECRET_KEY` solide (32 caractères minimum), masque `/docs` et impose le cookie de session sécurisé. `.env.example` est en `production`. En mode développement, un avertissement est écrit au démarrage.
- **À vérifier avant la mise à jour** : si votre `.env` n'a pas de ligne `KIKAN_ENV` et pas de `KIKAN_SECRET_KEY` solide, l'API ne démarrera plus (message explicite dans `docker compose logs api`) : définissez la clé. Si votre `.env` contient `KIKAN_ENV=development` alors que le serveur est en exploitation, passez-le à `production` : ce changement de défaut ne le touche pas. Le poste de développement et la pile de test écrivent `development` explicitement.
- Tests : `security_check` vérifie le défaut en démarrant l'application sans `KIKAN_ENV` (4 vérifications). Aucune migration, aucun changement d'API.

### Modifié
- Mention des IA : le README et la page À propos indiquent que Gemini (Google) a aussi participé, pour des relectures et des pistes d'amélioration, en plus de Claude (Anthropic) pour le développement. Les en-têtes des fichiers ne changent pas (ils décrivent le développement, pas les relectures). Aucune migration.

### Nettoyage
- Analyse `pyflakes` du code et des tests : suppression de 11 imports ou variables inutilisés (`glpi.py`, `reminders.py`, `xlsx_io.py`, `routers/stats.py` et six fichiers de tests). Un seul avertissement subsiste, voulu : `migrations/env.py` importe `app.models` pour enregistrer les tables. Aucun changement de comportement, aucune migration, aucun changement d'API.

### Corrigé
- Tests : `stats_check` calcule « aujourd'hui » à l'heure de l'organisation (Europe/Paris), comme le serveur, et non en UTC. Entre 23 h et minuit UTC, la date du conteneur et celle du serveur différaient et la suite échouait (« période du jour : 2 remises »). Aucun changement pour l'application.

### Non vérifié
- Le lot C a été éprouvé par la suite de tests (pile de test séparée). Seules les suites TLS ont été mesurées sur une instance de développement (`openssl s_client`) ; le reste n'a pas tourné sur une installation réelle ni en production. C'est l'objet de cette pré-version.
- Le comportement avec une tablette de signature ancienne, un vrai serveur WebDAV (Nextcloud, IIS) et un vrai nom DNS pointant vers une adresse réservée n'est pas testé : les redirections WebDAV et la résolution de noms sont simulées dans les tests.
- La déconnexion n'a pas été essayée dans un navigateur (le test de bout en bout passe par l'API).

## [0.5.3] - 2026-11-03

Repérage des matériels revenus en stock et mise au rebut en lot. **Aucune migration de base de données** ; l'API gagne deux routes (compatible), donc les quatre images sont à mettre à jour ensemble.

### Mise à jour depuis 0.5.2
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.5.3`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.5.3` sous Linux).
- **Aucune migration.** Retour arrière : repasser `KIKAN_VERSION` à `0.5.2` ; aucune restauration n'est nécessaire.
- Le repérage des retours en stock se calcule à partir de l'historique des remises : il fonctionne tout de suite sur les matériels déjà revenus en stock, sans rien saisir.

### Ajouté
- **Retours en stock** : la liste du matériel repère les matériels déjà remis, restitués puis remis en stock (pastille « Déjà remis, retour du … » et filtre *Retours en stock*), pour décider de les remettre en circulation ou de les réformer. Calculé à partir de l'historique des remises, sans nouvelle donnée à saisir. Nouvelle route `GET /assets/retours-stock`.
- **Mise au rebut en lot** : *Réformer la sélection* dans la liste du matériel (récapitulatif obligatoire, 500 matériels au plus, un matériel actuellement remis est refusé, une entrée de journal par matériel). Nouvelle route `POST /assets/reforme-lot` (simulation par défaut).

### Corrigé
- Le test de pagination du journal d'audit visait une page vide quand le nombre d'entrées était un multiple de 10 (aucun effet pour les utilisateurs, seulement pour la CI).

## [0.5.2] - 2026-11-03

Correctif du renouvellement : l'ancien matériel remis en stock ne revient plus comme « à renouveler ». **Aucune migration de base de données** et aucun changement d'API ; les quatre images sont à mettre à jour ensemble.

### Mise à jour depuis 0.5.1
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.5.2`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.5.2` sous Linux).
- **Aucune migration.** Retour arrière : repasser `KIKAN_VERSION` à `0.5.1` ; aucune restauration n'est nécessaire.
- Les échéances déjà présentes ne sont pas modifiées : le correctif ne s'applique qu'aux échanges faits après la mise à jour. Un ancien matériel déjà remis en stock avant garde son échéance ; vous pouvez la retirer depuis la page Renouvellements (*Reporter*, puis *aucun renouvellement prévu*).

### Corrigé
- **Renouvellement (échange)** : un ancien matériel remis en stock perd son échéance de renouvellement (« aucun renouvellement prévu »), avec une ligne dans l'historique des reports. Avant, il gardait son échéance et réapparaissait comme à renouveler dans la page Renouvellements, les prévisions et les rappels. Un ancien matériel rendu ou réformé n'est pas touché : il sort déjà de ces listes par son statut.

## [0.5.1] - 2026-11-03

Version de fonctionnalités : mise à jour guidée, aperçu d'import GLPI filtrable et suppression de matériel en lot. **Aucune migration de base de données** ; l'API change de façon compatible (nouvelles routes), donc les quatre images sont à mettre à jour ensemble.

### Mise à jour depuis 0.5.0
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.5.1`, puis `docker compose pull` et `docker compose up -d --no-build` (ou `scripts/update.sh 0.5.1` sous Linux, qui sauvegarde et vérifie à votre place).
- **Aucune migration.** Retour arrière : repasser `KIKAN_VERSION` à `0.5.0` ; aucune restauration n'est nécessaire.
- **Nouveau : la vérification de mise à jour est active par défaut.** Le serveur interroge l'API publique de GitHub (au plus toutes les 6 heures) pour savoir s'il existe une version plus récente, et l'affiche aux comptes informatique (page À propos et tableau de bord). Sur un serveur sans accès à Internet, ou si vous ne le souhaitez pas, mettez `KIKAN_UPDATE_CHECK=false` dans `.env` ; un proxy (`KIKAN_UPDATE_PROXY`) et une autorité interne (`KIKAN_UPDATE_CA_BUNDLE`) sont possibles. La requête ne contient aucune donnée de votre instance (en-têtes fixes) ; GitHub voit seulement l'adresse IP de sortie du serveur.

### Ajouté
- **Mise à jour guidée** : page À propos (vérification de la dernière version publiée, route `GET /apropos/mise-a-jour`, réservée à l'informatique) et script `scripts/update.sh` (Linux) : version validée, refus d'un retour en arrière sans `--forcer-version`, sauvegarde préalable vérifiée (archive non vide et empreinte), confirmation, contrôle de santé de la nouvelle version. Voir [docs/INSTALLATION.md](docs/INSTALLATION.md) §10.
- **Aperçu d'import GLPI** : recherche, filtres par type, état d'import et fabricant (avec « tous sauf ce fabricant »), cases « cocher / décocher les éléments affichés » et « tout décocher », et nombre d'éléments sélectionnés. Le filtrage se fait dans l'interface ; l'API est inchangée.
- **Suppression de matériel en lot** (rôle informatique) : cases à cocher dans la liste du matériel, « cocher tous les résultats » (jusqu'à 500), filtre de type « tous sauf », puis récapitulatif obligatoire avant la suppression. Un matériel déjà remis est refusé (raison affichée), les autres sont supprimés ensemble ; chaque suppression est journalisée. Nouvelle route `POST /assets/suppression-lot` (simulation par défaut).

### Modifié
- Documentation remise à jour après les versions 0.4.1 à 0.5.0 : `SECURITY.md` (plafond des refus 401/403 par couple adresse IP et appelant, compte inconnu journalisé par empreinte, purge des liens externes, nouvelles suites de tests), `docs/RGPD.md`, guide d'utilisation (section 4.1 : tri et pagination des listes ; unicité et longueurs ; journal d'audit), `SPEC.md` (feuille de route : D6, D7, E9, E10 ; date de C2 corrigée ; connecteurs SharePoint et DocuWare), `README.md` (version, structure) et exemples de version (0.5.0). Aucun changement pour l'application.

## [0.5.0] - 2026-11-03

Version finale : elle reprend tout le contenu de la préversion 0.5.0-rc.1 (ci-dessous) sans autre changement de code. Le point qui restait à valider, la migration `0021`, a été appliquée sur la préproduction (recherche de doublons à zéro avant, révision `0021`, quatre index d'unicité présents, démarrage propre). **Une migration de base de données (`0021`)**, voir la mise à jour ci-dessous.

### Mise à jour depuis 0.4.2
- Les consignes de la 0.5.0-rc.1 s'appliquent telles quelles : **sauvegarde avant**, `KIKAN_VERSION=0.5.0`, `docker compose pull` puis `docker compose up -d --no-build`, les quatre images ensemble. La migration `0021` s'arrête sans rien modifier s'il existe des doublons (matricule, numéro de série ou identifiant interne sans tenir compte de la casse, code d'entité) : corrigez-les puis relancez.
- Depuis une 0.5.0-rc.1 : aucune migration de plus.

### Vérifié depuis la préversion
- Migration `0021` appliquée sur la préproduction (1 salarié, 2 matériels, 7 entités), sauvegarde relue avant.
- Resté non vérifié : l'usage de l'application connecté après migration (par exemple le refus `409` d'un numéro de série en double avec une autre casse) et le chargement initial de l'interface (un seul appel `/auth/me`), non couvert par un test automatisé.

## [0.5.0-rc.1] - 2026-11-03

Pré-version issue de l'audit du 2026-11-01 (lots A et B) : intégrité des données, RGPD et journal d'audit. **Une migration de base de données (`0021`)** : à valider sur une copie avant la version finale.

### Mise à jour depuis 0.4.2
- **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)). Changer `KIKAN_VERSION` dans `.env` pour `0.5.0-rc.1`, puis `docker compose pull` et `docker compose up -d --no-build` ; l'application est brièvement indisponible pendant le redémarrage. Les quatre images sont à mettre à jour ensemble.
- **La migration `0021` crée des index d'unicité et s'arrête s'il existe déjà des doublons** (matricule, numéro de série ou identifiant interne sans tenir compte de la casse, code d'entité). Elle liste alors les valeurs en cause, ne modifie ni ne supprime rien, et l'application ne démarre pas : corrigez les doublons (fusion ou renommage) puis relancez. Pour les chercher avant la mise à jour, comptez les valeurs en double de `lower(matricule)` dans `users`, de `lower(numero_serie)` et `lower(identifiant_interne)` dans `assets`, et de `code` dans `entite`.
- Retour arrière : restaurer la sauvegarde. La migration a une procédure `downgrade` (suppression des 4 index) mais le plus sûr reste la restauration.
- Les entrées du journal d'audit déjà enregistrées ne sont pas réécrites : celles qui contiennent une saisie de compte inconnu restent telles quelles.

### Sécurité
- **Unicité garantie par la base** : le matricule, le numéro de série, l'identifiant interne (sans tenir compte de la casse, valeurs vides ignorées) et le code d'entité ont maintenant un index unique. Avant, seule l'application le vérifiait : 20 créations simultanées du même numéro de série en laissaient passer 4. La perdante d'une course reçoit un `409` clair (filet commun dans `main.py`). Le contrôle de doublon applicatif (`409`) ignore aussi la casse, comme les imports et les index.
- **Longueurs maximales** sur les champs texte des salariés, du matériel, des entités et des applications (par exemple matricule 50, nom 200, numéro de série 100, notes 2 000 caractères) : un champ trop long est refusé en `422`. Avant, un prénom de 200 000 caractères et une note de 1 Mo étaient acceptés. La base reste non bornée, donc une donnée existante plus longue n'empêche pas de la lire.
- **Journal d'audit : une rafale de requêtes anonymes ne masque plus les refus d'un compte.** Les refus 401 et 403 partageaient un même plafond par adresse IP (60 par minute) : 60 requêtes anonymes suffisaient à empêcher la journalisation des refus 403 d'un compte connecté qui sondait ses droits, pendant une minute. Le plafond est maintenant par couple (adresse IP, appelant). Un compte peut encore atteindre son propre plafond (60 refus par minute) : il faut surveiller les rafales de 403 dans le journal.

### Corrigé (RGPD)
- **Purge : les liens vers les systèmes externes disparaissent avec le salarié.** La purge supprimait le salarié mais laissait sa ligne de correspondance (`external_links`, GLPI par exemple) : un identifiant externe orphelin restait lié à une personne effacée. Elle est maintenant supprimée dans la même transaction. Les liens du matériel sont conservés (le matériel n'est pas une donnée personnelle).
- **Journal d'audit : la saisie d'un compte inconnu n'est plus conservée.** Un échec de connexion, un verrouillage ou une demande de réinitialisation ignorée enregistrait ce qui avait été tapé, parfois une adresse e-mail de tiers ou un mot de passe saisi dans le mauvais champ. Pour un compte inconnu, le journal garde désormais `inconnu:` suivi d'une empreinte (HMAC avec la clé secrète du serveur) : les tentatives répétées d'une même saisie restent corrélables, sans donnée personnelle. Pour un compte existant, l'identifiant reste journalisé comme avant.
- Les cinq questions : donnée = identifiant saisi (inconnu) et lien externe du salarié ; pourquoi = détecter les attaques, rapprocher les systèmes ; qui la voit = les administrateurs du journal ; combien de temps = empreinte non réversible, lien supprimé à la purge ; effacement = purge RGPD existante.

### Modifié
- Le cookie de session lit sa durée dans le jeton émis (une lecture de moins en base par connexion), `signing.py` n'utilise plus `datetime.utcnow()` (déprécié), l'interface n'appelle plus `/auth/me` deux fois au chargement, et `docs/.DS_Store` n'est plus suivi (`.DS_Store` ajouté à `.gitignore`). L'API ne change pas.

### Tests
- Nouvelle suite `tests/integrite_check.py` (créations simultanées, casse, valeurs vides, modification, longueurs).
- `security_check` : saisie d'un compte inconnu absente du journal, rafale anonyme sans effet sur les refus d'un compte ; `purge_check` : lien externe supprimé à la purge.
- `tests/run_all.sh` recrée l'API au démarrage de chaque passage : les limiteurs en mémoire gardaient les budgets du passage précédent et faisaient échouer des suites relancées dans la minute.

### Non vérifié
- La migration `0021` est testée sur les bases neuves de la pile de test (suite complète et test de sauvegarde-restauration). Sur la base de dev, seule la recherche de doublons a été faite (aucun), en lecture seule : la migration n'y a pas encore été appliquée, et elle n'a pas été éprouvée sur une copie d'une base de production.
- Le comportement du chargement initial de l'interface (un seul appel `/auth/me`) n'est couvert par aucun test automatisé.

## [0.4.2] - 2026-11-02

Journal d'audit paginé et triable, faits par le serveur : toutes les entrées deviennent consultables. Aucune migration de base de données ; l'API change de façon compatible (nouveaux paramètres facultatifs).

### Mise à jour depuis 0.4.1
- **Aucune migration de base de données.** Contrairement à la 0.4.1, **l'API change** (`GET /audit`, voir ci-dessous) : les quatre images sont à mettre à jour ensemble, car la page Journal d'audit de la nouvelle interface s'appuie sur la nouvelle API. Changer `KIKAN_VERSION` dans `.env`, puis `docker compose pull` et `docker compose up -d --no-build` ; l'application est brièvement indisponible pendant le redémarrage. **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)).
- Les appelants existants de `GET /audit` ne sont pas touchés : la réponse reste une liste et, sans nouveau paramètre, le résultat est identique.

### Ajouté
- **Journal d'audit : pagination et tri faits par le serveur.** La page ne chargeait que les 300 dernières entrées, et les plus anciennes étaient inaccessibles alors que le journal ne fait que grossir. Elle affiche maintenant 10, 20 ou 50 lignes à la fois, avec précédent / numéros / suivant, et toutes les entrées sont consultables. Tri par clic sur Date, Compte, Action, Statut ou IP (les valeurs vides toujours en fin de liste). Les filtres Compte et Action, le tri, la taille et la page sont dans l'adresse ; le filtre s'applique aussi avec la touche Entrée.
- **API** : `GET /audit` accepte `offset`, `tri` (`id`, `ts`, `actor`, `action`, `status`, `ip`) et `sens` (`asc`, `desc`), et renvoie le nombre total d'entrées correspondant aux filtres dans l'en-tête `X-Total-Count`. Un tri inconnu, un `offset` négatif ou non numérique sont refusés (422). **Compatible** : la réponse reste une liste, et sans nouveau paramètre le résultat est identique (les `limit` entre 1 et 1000 comme avant, les plus récentes d'abord).
- Nouvelle suite `tests/audit_pagination_check.py` (29 vérifications : pages bout à bout sans trou ni doublon, total, tri, refus des paramètres invalides, injection dans le tri), ajoutée à `tests/run_all.sh`. `pagination()` dans `tableau.js` (2 tests de plus).

### Modifié
- Intégration continue : le travail « Compilation du front » rejoue aussi les tests de la logique de tri et de pagination des listes (`node --test src/*.test.js`). Aucun changement pour l'application.

## [0.4.1] - 2026-11-02

Listes paginées et triables (Matériel, Utilisateurs, Remises), et sélection du matériel à remettre limitée à 20 lignes à la fois. Interface seulement : aucune migration, aucun changement d'API.

### Mise à jour depuis 0.4.0
- **Aucune migration de base de données** et aucun changement d'API : seule l'interface change (le code du serveur est identique à celui de la 0.4.0, mais les quatre images sont republiées en 0.4.1). Changer `KIKAN_VERSION` dans `.env`, puis `docker compose pull` et `docker compose up -d --no-build` ; l'interface est brièvement indisponible pendant le redémarrage. **Faites une sauvegarde avant** ([SAUVEGARDE.md](docs/SAUVEGARDE.md)).
- Au premier affichage, le nombre de lignes par page dépend de l'écran (10 sur téléphone, 20, 50 sur grand écran) ; il se règle ensuite par liste et se mémorise dans le navigateur de chaque utilisateur.

### Ajouté
- **Tri par colonne** sur les pages **Matériel** (id interne, type, marque, modèle, n° de série, statut), **Utilisateurs** (matricule, nom, filiale, service, statut, arrivée) et **Remises** (n°, salarié, statut, remise). Un clic sur l'en-tête trie en croissant, un deuxième en décroissant, un troisième revient à l'ordre par défaut. Le tri ignore la casse et les accents, compare les nombres comme des nombres (PC-2 avant PC-10) et range toujours les valeurs vides en fin de liste. Sur petit écran, la page Matériel (cartes) propose un menu « Trier par ».
- **Pagination** de ces trois listes : plage affichée (« 21-40 sur 300 »), précédent / numéros / suivant et choix du nombre de lignes (10, 20 ou 50). Ordre par défaut : les derniers ajoutés d'abord (les remises, comme avant, par date de remise). La recherche et les filtres portent toujours sur toute la liste et ramènent à la première page.
- **Nombre de lignes adapté à l'écran** : 10 sur téléphone (moins de 720 px), 20 par défaut, 50 sur grand écran (au moins 1400 × 1000 px). Le choix de l'utilisateur prime et est mémorisé dans le navigateur.
- **Vue conservée dans l'adresse** (`tri`, `sens`, `taille`, `page`) : un lien copié ou un retour arrière retrouve la même vue. Le lien d'une étiquette QR (`?asset=ID`) ouvre la page qui contient le matériel.
- **Sélection du matériel en stock** (formulaire de remise et page Renouveler) : recherche sans accent ni casse, 20 lignes à la fois (« Afficher 20 de plus »), et la sélection reste toujours visible en haut avec « Tout désélectionner ». Avec 270 matériels en stock, la liste affichait auparavant 270 cases d'un coup.
- Composants et utilitaires partagés : `tableau.js` (tri et pagination, fonctions pures), `useTableau.js`, `Pagination.jsx`, `ThTri.jsx`, `SelectionMateriel.jsx`. Tests de la logique, sans dépendance : `node --test frontend/src/tableau.test.js`.

### Modifié
- Sur les pages **Matériel** et **Utilisateurs**, l'ordre par défaut est désormais **les derniers ajoutés d'abord** (auparavant l'ordre renvoyé par la base) : un nouvel arrivant ou un nouveau matériel apparaît sur la première page.

### Corrigé
- Page Utilisateurs : un changement de tri ou de page ne remet plus dans la barre de recherche le texte du lien de la palette `Ctrl+K`.

## [0.4.0] - 2026-10-31

Version finale de la refonte de l'interface : elle reprend tout le contenu de la préversion 0.4.0-rc.1 (ci-dessous), dont les points qui restaient à valider ont maintenant été vérifiés : affichage sur un vrai téléphone et vues des rôles RH et lecture dans le navigateur. Aucune migration de base de données.

### Corrigé
- **Page Matériel (rôle lecture ou RH)** : quand aucun matériel n'est visible, le message ne renvoie plus à un formulaire d'ajout que ce rôle n'a pas.

## [0.4.0-rc.1] - 2026-10-31

Préversion à tester : refonte de l'interface (navigation, recherche globale, retours d'action, thème sombre, petits écrans, mode tablette et parcours d'arrivée). Aucune migration de base de données. Pas encore validés : l'affichage sur un vrai téléphone (la capture mobile est simulée) et les vues des rôles RH et lecture dans le navigateur ; la portée par entité est en revanche couverte par les tests.

### Sécurité
- `pypdf` passe de 6.21.3 à 6.21.4 (3 vulnérabilités publiées après la 0.3.4).

### Ajouté
- **Recherche globale (Ctrl+K)** : matériel, salariés, pages et actions selon le rôle. Nouvelle route `GET /search` (tous les rôles) qui **applique la portée par entité**, ignore casse et accents, exige tous les termes et ne renvoie ni notes ni e-mails. Nouvelle suite `tests/search_check.py`, et `/search` rejoint l'inventaire des routes soumises à la portée de `tests/scope_check.py`.
- **Parcours « Nouvel arrivant »** : page `/arrivee/:id` (bouton **Parcours** de la liste des utilisateurs) avec les cinq étapes (fiche, besoins, préparation, remise signée, accès), la prochaine action selon le rôle et un journal. Nouvelle route `GET /arrivee/{id}` : l'avancement est calculé sans rien écrire, visible des **RH** (qui ne peuvent pas lire le suivi des besoins) comme de l'informatique, sans nom de compte ni numéro de série. Nouvelle suite `tests/arrivee_check.py`.
- **Thème clair, sombre ou système** (menu latéral, mémorisé par navigateur), appliqué avant l'affichage par `public/theme-init.js` (la politique de sécurité du contenu interdit les scripts en ligne).
- **Mode tablette de la signature** : toute page `/signer/...` s'affiche sans menu, avec de grandes zones tactiles et un bouton Quitter.
- **Petits écrans** : barre du haut avec recherche et menu, tableaux défilants, matériel en cartes.
- **Filtres de la page Matériel dans l'adresse** (recherche, statut, type, entité) et lien profond `/materiel?asset=<id>`. La page Utilisateurs accepte `?q=`.
- Composants : notifications (`Notifications.jsx`), fenêtre de confirmation (`ConfirmDialog.jsx`), états vide, chargement et erreur (`State.jsx`), palette (`Palette.jsx`), barre latérale par sections (`NavPrincipale.jsx`, structure unique dans `nav.js`) et fil d'Ariane.

### Modifié
- **Navigation** en cinq sections repliables (Administration repliée par défaut) avec compteurs ; chaque tuile du tableau de bord mène à la liste filtrée.
- Les messages de succès et d'erreur de 22 pages deviennent des **notifications** (succès annoncés poliment et retirés au bout de 6 s, erreurs conservées) ; les quatre `window.confirm` deviennent une **fenêtre de confirmation** (la purge RGPD demande de taper `PURGER` et liste les salariés concernés).
- **Accessibilité** : lien d'évitement, anneau de focus visible, zones tactiles de 44 px sur écran tactile, bordures de champs à 3:1 au moins (elles étaient à 1,3:1) et couleur d'avertissement `#8a5100` (6,4:1 au lieu de 4,2).
- Toutes les couleurs de `styles.css` sont des jetons `light-dark()` : une seule définition par couleur pour les thèmes clair et sombre.

### Documentation
- Section « Interface » du README avec neuf captures (`docs/captures/interface-*.png`).

## [0.3.4] - 2026-10-30

Renouvellement du matériel (échange en un seul document signé, page Renouvellements, report d'échéance), bleu du logo partout et licence du logo.

### Mise à jour depuis 0.3.3
- Les migrations 0019 (échange de matériel : type d'affectation, **date de retour par actif**, retours d'échange) et 0020 (historique des reports d'échéance) s'appliquent seules au démarrage de l'API. Les affectations déjà clôturées reçoivent la date de leur clôture comme date de retour.

### Ajouté
- **Renouvellement du matériel d'un salarié en poste (échange)**, réservé à l'informatique : remise du nouveau matériel et restitution de l'ancien **en une seule opération, avec un seul document signé et scellé** (« Accusé d'échange de matériel », un seul numéro). Page `/renouveler` (boutons **Renouveler** sur la page Matériel et sur la page Utilisateurs), signature en une fois sur la tablette (rien ne change avant la signature), **devenir de l'ancien matériel choisi** (rendu, retour en stock, à réformer), **charte annexée au choix** (décochée par défaut), besoins ouverts soldés, motif facultatif, renouvellement **partiel** possible. `POST /assignments/echange`, `GET /assignments/echange/recap`, `GET /assignments/detenteur/{id}`, document `?type=echange`. Nouvelle suite `tests/echange_check.py`.
- La liste des remises affiche le type **échange** et le matériel restitué.
- **Page « Renouvellements »** (informatique) : matériel en stock ou affecté dont l'échéance est dépassée ou proche (horizon : dépassée seulement, 1, 3, 6 ou 12 mois ; filtre d'entité), avec **détenteur**, situation et dernier report ; boutons **Renouveler** et **Reporter**. **Report ou avancement de l'échéance** (ou « aucun renouvellement prévu ») avec **motif facultatif** et historique (`GET /renouvellements`, `POST /renouvellements/{id}/reporter`). Tuile « Échéances de renouvellement dépassées » du tableau de bord. Nouvelle suite `tests/renouvellements_check.py`.

### Modifié
- Un matériel **rendu ou réformé n'est plus à renouveler** : il sort des prévisions, des rappels e-mail et des statistiques d'échéances (un matériel remplacé n'était jusqu'ici plus compté qu'une fois réformé).
- Une restitution est enregistrée **par actif** (date de retour) : les statistiques de mouvements comptent désormais chaque restitution à sa date, y compris pour les restitutions partielles et les échanges ; une affectation ne se clôture que lorsque tout son matériel est parti.
- La resynchronisation du stockage reconnaît le type de document (remise, restitution, échange) d'après ses preuves, et non plus d'après le nom du fichier.

- **Couleur de marque** : retour au **bleu du logo, `#1D428A`**, pour la barre latérale, les boutons, les liens, les chiffres, la couleur du thème du navigateur et le manifeste, **et pour les en-têtes de tableau des PDF et des exports Excel** (rapports, statistiques, prévisions, revue des accès, accusés de remise), qui utilisaient l'ancien `#2b4c7e` : une seule constante (`backend/app/theme.py`) remplace sept valeurs dispersées. Seuls les documents générés après la mise à jour changent ; les PDF déjà scellés ne sont pas modifiés (la 0.3.3 utilisait `#024B8F`, issu de la conversion du quadri C100 M75 J0 N0, qui ne correspondait pas au logo).

### Documentation
- **Licence du logo et du nom** : le code reste en GPL-3.0-or-later ; le logo et le nom « Kikan » ne sont pas couverts par cette licence (tous droits réservés, usage autorisé sans modification pour désigner le projet et utiliser le logiciel tel quel). Section « Logo et nom » du README, politique détaillée dans `docs/logo/LICENCE.md`.

## [0.3.3] - 2026-10-30

Souhaits de matériel avec gamme (les RH sans accès à la page Besoins) et nouveau bleu de marque.

### Mise à jour depuis 0.3.2
- La migration 0018 (gammes) s'applique seule au démarrage de l'API. Les catégories de besoin d'origine reçoivent des gammes par défaut (PC portable : Standard, Haut de gamme ; Smartphone Apple : Normal, Pro, XL), modifiables dans **Paramétrage, Catégories de besoin**.
- **Les RH n'ont plus accès à la page Besoins** (menu, tuile du tableau de bord, liens) ni aux routes de suivi (`GET /besoins`, `/besoins/ouverts`, modification, changement de statut : réponse 403). Elles gardent la création d'un souhait depuis le formulaire d'entrée d'un salarié. Un souhait saisi par erreur se corrige désormais côté informatique.

### Ajouté
- **Gamme souhaitée** sur les besoins : l'informatique définit par catégorie une liste de gammes (10 au plus, par exemple Normal, Pro, XL pour un smartphone Apple ; Standard, Haut de gamme pour un PC portable) ; à l'entrée d'un salarié, les RH choisissent la gamme (facultative) une fois la catégorie cochée. La gamme apparaît sur la page Besoins, à la remise et dans le rappel e-mail. `GET /besoins/choix`, `PUT /parametres/categories-besoin/{id}/gammes`.

### Modifié
- **Couleur de marque** : bleu **#024B8F** (quadri C100 M75 J0 N0) pour la barre latérale, les boutons, les liens et les chiffres (jusqu'ici `#2b4c7e`), et pour la couleur du thème du navigateur et du manifeste.
- Le formulaire d'entrée parle de **matériel souhaité** (et non plus « nécessaire ») ; le compteur « Besoins à traiter » n'est plus renvoyé aux RH (`null`). Le texte de la page Besoins décrit le nouveau rôle des RH.

## [0.3.2] - 2026-10-30

Identité visuelle : logo Kikan par défaut et icône de l'application personnalisable.

### Mise à jour depuis 0.3.1
- Aucune migration de base : l'icône personnalisée est un réglage. Rien à faire ; après la mise à jour, actualisez le navigateur (Cmd + Maj + R) pour voir le nouveau logo d'onglet.
- Sur la page de connexion, l'icône est lisible sans session (seule image publique) : n'y mettez rien de confidentiel.

### Ajouté
- **Icône de l'application** personnalisable (Paramétrage, onglet **Apparence**, informatique) : affichée dans le menu, sur la page de connexion et comme icône d'onglet. PNG ou JPEG (300 Ko, 1000 x 400 px au plus), vérifié par son contenu puis réécrit en PNG sans métadonnées ; jamais de SVG. Lecture publique limitée à cette image (`GET /api/branding`, `/api/branding/icone`) pour la page de connexion ; dépôt et suppression réservés à l'informatique et journalisés (empreinte seulement). Le nom « Kikan » reste celui du produit. Nouvelle suite `tests/branding_check.py`.
- **Logo Kikan** : jeu de favicons par défaut (`frontend/public/` : `favicon.ico`, `favicon.svg`, icônes 192 et 512, `apple-touch-icon`, manifeste web), affiché dans le menu, sur la connexion et la page À propos tant qu'aucune icône n'est déposée ; l'icône personnalisée garde la priorité (onglet compris) et sa suppression rétablit le logo. Logo, README d'accueil soigné et image d'aperçu du dépôt (`docs/logo/kikan-social.png`, à téléverser dans les réglages GitHub) dans `docs/logo/`. Le manifeste web est servi en `application/manifest+json`.

## [0.3.1] - 2026-10-30

Statistiques exportables, prévisions de renouvellement avec budget estimé et page « À propos ».

### Mise à jour depuis 0.3.0
- La migration 0017 (coûts de remplacement) s'applique seule au démarrage de l'API. Sans coût renseigné, la page Prévisions affiche un budget à zéro et le nombre de
  matériels « sans estimation » : renseignez les coûts dans **Paramétrage, Coûts de remplacement**.

### Ajouté
- **Prévisions de renouvellement** (C3) : page Prévisions avec **budget estimé** par mois, année civile, type et entité, sur une période au choix (12 mois par défaut, 60 mois au plus), filtre d'entité, échéances dépassées signalées, matériel sans coût compté à part, export **CSV, Excel et PDF** (`GET /previsions`). Les coûts de remplacement se saisissent par type, avec exception par modèle, dans **Paramétrage, Coûts de remplacement** (`/parametres/couts`, informatique). Aucune donnée de salarié. Nouvelle suite `tests/previsions_check.py`.
- **Statistiques exportables** (C1) : filtres par entité (sous-entités incluses, dans la portée du compte) et par période, bloc « Mouvements de la période » (matériels remis, restitués et achetés, par mois), fenêtre des renouvellements réglable, export **CSV, Excel et PDF** (`GET /stats?format=csv|xlsx|pdf&entite_id=&du=&au=`). Nouvelle suite `tests/stats_check.py`.
- **Page « À propos »** (lien en pied de menu, tous les comptes) : version et date de publication, notes de la version, licence GPL-3.0-or-later et auteur, liens vers le dépôt, composants principaux avec leur version installée et leur licence. Une image construite en local s'annonce « version de développement ». Nouvelle route `GET /apropos` ; la date de publication est transmise aux images par le workflow de publication (`KIKAN_RELEASE_DATE`). Nouvelle suite `tests/apropos_check.py`.

### Modifié
- Le filtre d'entité des statistiques et des prévisions est partagé (`scope.restreindre_entite`) ; `xlsx_io.build_table` accepte des colonnes de montants (nombres, additionnables dans Excel).
- Page Prévisions : tableaux défilants dans leur carte sur petit écran ; champ « Montant » du Paramétrage plus large.
- Le guide d'utilisation gagne des captures (statistiques, prévisions, coûts de remplacement, À propos) et deux sections (6.3 et 6.4).

## [0.3.0] - 2026-10-30

Pilotage, conformité et durcissement : revue des droits d'accès, purge RGPD paramétrable, annulation d'import, session sécurisée, guides.

### Mise à jour depuis 0.2.x
- **Sauvegardez avant** (voir [docs/SAUVEGARDE.md](docs/SAUVEGARDE.md)). Les migrations 0014 à 0016 (suivi de la purge RGPD, lots d'import, revue des accès) s'appliquent seules au
  démarrage de l'API.
- **Tout le monde devra se reconnecter une fois** : la session du navigateur est maintenant un cookie `HttpOnly`. Les scripts qui utilisent un jeton `Authorization: Bearer` et l'API
  d'import par jetons ne changent pas.
- **Durée de conservation RGPD** : la valeur proposée par défaut passe de 36 à **12 mois** (une valeur déjà enregistrée est conservée), avec un **délai de grace de 30 jours** réglable
  avant la suppression définitive des PDF du partage. Vérifiez la page RGPD avant de lancer une purge.
- Un mot de passe initial **généré** (premier démarrage) doit être changé dès la première connexion.
- Si le serveur web répond « 502 » après la mise à jour : `docker compose restart web` (corrigé pour les prochaines recréations de l'API).
- `KIKAN_TSA_URL` (horodatage RFC 3161) se règle désormais dans `.env`.

### Modifié
- **Session du navigateur dans un cookie `HttpOnly`** au lieu de `localStorage` : un script injecté (XSS) ne peut plus lire le jeton. Cookie
  `SameSite=Strict` (et `Secure` en HTTPS), limité à `/api`, plus en-tête `X-Kikan-Request` exigé sur les requêtes qui modifient (CSRF). Nouvelle
  route `POST /auth/logout` qui efface le cookie. Le jeton `Authorization: Bearer` reste accepté pour les scripts, et `/auth/login` le renvoie
  toujours dans sa réponse. Les utilisateurs devront se reconnecter une fois après la mise à jour. Nouvelle suite `tests/session_cookie_check.py`.
- **Les tests ne touchent plus à votre instance** : `tests/run_all.sh` crée sa propre pile (projet Docker `kiktest`, conteneurs, volumes, réseau et
  port 8081 propres, secrets repris de `.env` sans le reste). Avant, le nettoyage des tests effaçait les réglages d'e-mails et de GLPI de la base de
  développement. Noms de conteneurs et port de l'API réglables (`KIKAN_PREFIX`, `KIKAN_API_PORT`).
- La durée de conservation RGPD proposée par défaut passe de 36 à 12 mois (une valeur déjà enregistrée est conservée).
- Le serveur web retrouve l'API après sa recréation (résolution DNS à chaque requête) : plus de « 502 Bad Gateway » jusqu'à son redémarrage.

### Ajouté
- `KIKAN_TSA_URL` (horodatage RFC 3161 des PDF scellés) se règle désormais dans `.env` ; variables `KIKAN_SMB_PORT` et `KIKAN_BACKUP_SMB_ENCRYPT` documentées dans `.env.example`.
- **Guides** : [guide d'installation](docs/INSTALLATION.md) (images publiées ou sources, configuration, HTTPS, sauvegarde, mise à jour, dépannage) et
  [guide d'utilisation](docs/GUIDE-UTILISATEUR.md) (par rôle et par tâche, avec captures). Le jeu de démonstration gagne des cas pour la revue des accès
  (accès de salariés sortis, application arrêtée) et une remise en attente de signature.
- **Jeu de données de démonstration** (`scripts/demo.sh charger | etat | effacer`) : groupe fictif, 52 salariés, 77 matériels, remises signées avec de vrais PDF
  scellés, restitutions, besoins, départs, matériel non restitué ou à renouveler, salariés à purger. Refuse de se charger sur des données réelles ;
  l'effacement ne retire que ce qu'il a créé.
- **Revue périodique des droits d'accès** (C2, ISO 27001 A.5.18) : page Revue des accès (anomalies, rapport « qui a accès à quoi » en Excel et CSV,
  campagnes à la demande décidées par les RH dans leur périmètre et l'informatique), clôture avec rapport PDF scellé, accès retirés passés à non,
  suivi des retraits dans les applications, rappels par e-mail, anomalies sur le tableau de bord. Migration 0016.
- **Annulation d'un import** (A3b) : chaque import réel de la page Import est un lot ; le bouton *Annuler cet import* supprime ce qu'il a créé,
  tout ou rien, et seulement si rien n'en dépend (salarié avec matériel, accès ou besoins, actif remis, entité utilisée, remise signée ou
  restituée, lien GLPI) ; le refus indique ce qui bloque. Migration 0015.
- **Contrôle de sécurité du code** : `scripts/securite_scan.sh` (Bandit, Semgrep, gitleaks, hadolint, actionlint, zizmor, audits de dépendances)
  et skill Claude Code `/kikan-securite` (scans puis relecture avec la liste de contrôle de Kikan). Faux positifs connus justifiés dans le code
  (`# nosec`, `# nosemgrep`), `.gitleaks.toml` et `.hadolint.yaml`.
- **Purge RGPD en deux temps** : durée de conservation (12 mois par défaut) et délai de grace (30 jours par défaut) **réglables** ; bouton réservé
  à l'informatique ; PDF du partage (SMB, WebDAV, volume local) rangés dans `A_PURGER/` puis supprimés par Kikan après le délai de grace, avec remise en place
  possible ; pour SharePoint et DocuWare, liste des documents à supprimer par l'équipe de la GED puis confirmation ; rappel par e-mail si la purge
  n'est pas faite ; journal sans nom ni matricule (nombres et empreintes SHA-256). Migration 0014.

### Corrigé
- **Double clic et appels simultanés** : la remise (actifs), la signature (affectation) et la restitution (salarié) sont verrouillées ; le second
  appel reçoit 409 ou 400 au lieu de créer un doublon. Idée issue d'une relecture externe (PR #12).

### Sécurité
- Chaîne d'approvisionnement : actions GitHub figées sur une empreinte de commit (et contrôle automatique), jetons du dépôt non conservés par les
  checkouts, délai de précaution Dependabot, analyse CodeQL, revue des dépendances, analyse de sécurité des workflows (`actionlint`, `zizmor`),
  `CODEOWNERS`.
- Connexion : l'identifiant est normalisé une fois (espaces, majuscules) pour le limiteur de tentatives, le journal et la recherche du compte : `"Admin "` ne contourne plus la limite de 5 essais.
- Le mot de passe initial **généré** (affiché dans les journaux) impose un changement à la première connexion.
- Journal d'audit : les refus 401/403 sont plafonnés à 60 par minute et par adresse IP ; les écritures authentifiées sont toujours journalisées.
- Images de base (python, postgres, node, nginx) figées par empreinte, mises à jour par Dependabot ; `PATCH` autorisé côté CORS ; exemple de configuration `set_real_ip_from` derrière un reverse-proxy.
- Signalement privé des vulnérabilités activé sur le dépôt (annoncé par `SECURITY.md`). Le dépôt exige désormais que toute action de workflow soit figée sur une empreinte de commit,
  et une règle protège les étiquettes de version `v*` (création réservée aux administrateurs, aucune modification ni suppression).
- Contributions externes relues et reprises : limiteur de connexion et images figées (#36), session en cookie HttpOnly (#37).

## [0.2.0] - 2026-10-29

Identité, intégrations et automatisation.

### Mise à jour depuis 0.1.x
- Les migrations (0011 à 0013 : catégories de besoin, acronyme et compteur de documents des salariés, liens de réinitialisation) s'appliquent
  seules au démarrage de l'API. Les PDF déjà archivés ne sont pas renommés.
- `KIKAN_PUBLIC_URL` (adresse publique en HTTPS) est nécessaire pour le lien « Mot de passe oublié ? » et les liens des e-mails ;
  `KIKAN_TIMEZONE` (Europe/Paris par défaut) fixe le fuseau des dates dans les noms de PDF.

### Ajouté
- **Connexion Microsoft 365 (SSO)** facultative (Entra ID), rôles d'application, comptes de secours, durée de session réglable (B1).
- **Comptes cloisonnés par entité** : les comptes RH et lecture sont globaux ou limités à des entités et leurs sous-entités ; les comptes
  informatique restent globaux (B2).
- **Rappels par e-mail** (renouvellements, départs à venir, matériel non restitué, besoins non traités) et **rapport mensuel**, par un
  serveur SMTP externe (B3, B4).
- **API d'import par jetons** (`/api/v1`) et **connecteur GLPI** (import sur sélection, export des salariés et du matériel avec numéros
  de série) testé contre GLPI 10.0.28, 11.0.12 et 12.0.1 (B5).
- **Stockage des PDF scellés dans SharePoint Online et DocuWare**, outil de copie vers le moteur actif (B6).
- **Besoins de matériel** saisis par les RH, soldés par la remise (B7).
- **Import et export Excel** (B8).
- **Sauvegarde et restauration** chiffrées, planifiables, avec rétention 30 jours plus une par mois sur 12 mois, restauration guidée et
  vérification des empreintes (E7).
- **Nom des PDF scellés** : `AAAA_MM_JJ_NOM_PRENOM_ACR_NNN.pdf` (date de signature, nom et prénom, acronyme de 3 lettres de la fiche salarié, compteur propre au salarié, un par document signé), toujours rangé dans le dossier de l'année. Seuls les nouveaux documents suivent cette règle. L'index DocuWare `cle` reste sans nom ni prénom.
- **Mot de passe oublié** : lien à usage unique (30 minutes) envoyé par e-mail, réponse identique que le compte existe ou non, demandes limitées, sessions révoquées ; commande de secours `python -m app.reset_admin` pour le dernier administrateur.
- **Heure de Paris** dans le nom des PDF (changements d'heure compris, réglable par `KIKAN_TIMEZONE`), **heure de signature** dans la liste des remises, raccourci « Importer un fichier » sur la page Matériel.
- **Catégories de besoin** gérées par l'informatique, cochées par les RH à l'entrée du salarié (sans marque ni modèle).
- **Intégration continue** (GitHub Actions : tests, audit des dépendances, sauvegarde de bout en bout, images), Dependabot, publication des
  images Docker (E5).

### Corrigé
- Le téléchargement d'un PDF scellé propose le nom du fichier rangé (plus `remise_<n°>.pdf`), et la page d'accueil est revalidée par Nginx à
  chaque visite : une mise à jour du front est vue tout de suite.
- `GET /assignments/{id}/document` pouvait renvoyer le PDF de la **restitution** à la place de celui de la **remise** (une affectation porte
  deux signatures après une restitution et aucun ordre n'était imposé). Le choix est désormais déterministe (la remise par défaut) et la
  restitution se lit avec `?type=restitution`. Défaut découvert en rejouant l'enchaînement complet des suites (`tests/run_all.sh`).

### Sécurité
- Cloisonnement par entité vérifié sur chaque route ; un oubli est détecté par un test d'inventaire des routes.
- Le routeur RGPD (qui listait les salariés à purger) est réservé à l'informatique.
- Mot de passe oublié : lien à usage unique dont seule l'empreinte est stockée, réponse identique que le compte existe ou non, envoi en tâche de fond, demandes limitées par adresse IP et par identifiant.

## [0.1.x] - 2026-10

Socle et finitions.

### Ajouté
- Suivi des actifs par salarié et par entité, remises et restitutions **signées à l'écran** (signature manuscrite) et **scellées** (PAdES),
  chartes d'usage, cycle de vie des salariés, purge RGPD, journal d'audit, rôles informatique, RH et lecture, rapports et statistiques.
- Import CSV, modification et suppression protégées, paramétrage (types, services, marques, modèle de PDF), gestion des comptes, accès
  applicatifs dans le document de remise, saisie assistée du matériel.
- Stockage des PDF scellés en local, sur lecteur réseau (SMB) ou partage web (WebDAV), avec tampon local et reprise.
- Migrations Alembic, Docker durci, HTTPS.
