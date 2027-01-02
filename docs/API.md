# API d'import de Kikan (`/api/v1`)

Cette API permet à un **outil externe** (inventaire, script, connecteur maison) d'envoyer du matériel et des salariés vers
Kikan, **sans compte humain**. Elle s'authentifie par **jeton**, ne supprime jamais rien et ne crée pas de remises signées.

**Version courante du contrat `/v1` : 1.103.0** (constante `API_V1_VERSION`, `backend/app/routers/api_v1.py:85` ; distincte de la version de l'application ; historique dans le `CHANGELOG`).

Ce document explique les règles techniques. Pour mettre en place un assistant IA local en tant qu'administrateur (sans prérequis de développement), voir le [guide administrateur assistant IA](GUIDE-ASSISTANT-IA.md). **Le détail des champs (entrées et sorties), des droits et des erreurs de chaque route est dans
le contrat OpenAPI [`docs/api/openapi-v1.json`](api/openapi-v1.json)** (voir [Contrat OpenAPI](#contrat-openapi-détail-des-champs)).

## Principes

> **RGPD** : les traitements faits par l'API (jetons d'outil et d'assistant, délégations, confirmations, lectures du journal, des revues, du rapport par matricule, du RGPD et de l'exploitation) sont décrits dans la fiche T-06 du [modèle de registre des traitements](modeles/registre-traitements-rgpd.md). Base légale (intérêt légitime), assistant hébergé localement (aucun transfert hors UE, aucun sous-traitant) et durée maximale d'un jeton (365 jours) : choix validés par le DPO du projet le 01/12/2026. Chaque organisation reprend la fiche avec son DPO si son usage diffère.

- **Jetons** : créés par l'informatique dans *Paramétrage, onglet Intégrations*. Chaque jeton a un **nom**, un **système
  d'origine** (identifiant court, ex. `inventaire`), des **droits** (`assets_lecture`, `assets_ecriture`, `users_lecture`,
  `users_ecriture`, `tickets_lecture`, `tickets_ecriture`, `tickets_creation`, `tickets_proposition`, `tickets_interne`, `referentiels_lecture`, `postes_demande`), un **périmètre** (toute l'organisation ou des entités et leurs sous-entités) et une **date d'expiration**
  (**365 jours au plus** par défaut, réglable de 1 à 365 jours dans *Paramétrage > Jetons et assistant*, pour un jeton outil comme pour un assistant ; au-delà, refus `422` citant le maximum réglé ;
  l'échéance ne se prolonge pas : créer un nouveau jeton puis révoquer l'ancien). Il est affiché **une seule fois** ; Kikan n'en conserve que l'empreinte SHA-256. Il est révocable à tout moment.
  `tickets_lecture` est un droit sensible (accès aux textes libres des tickets du périmètre) ; sur les routes génériques `/v1/tickets*`, les tickets de sécurité (`signale` ou `incident`) ne renvoient toutefois jamais leur texte libre ni leur dossier `ticket_security_details` (qui relève des droits dédiés `tickets_securite_lecture` et `tickets_securite_ecriture`).
- **Un jeton n'ouvre que `/api/v1`.** Les pages de l'application, les comptes, les documents signés et les paramètres lui sont
  fermés ; inversement, un jeton de session n'est pas accepté ici.
- **Idempotence** : chaque élément porte un `id_externe` (son identifiant dans le système d'origine). Renvoyer le même élément
  ne crée jamais de doublon.
- **Jamais de suppression**, jamais de changement du statut d'un matériel ni du statut d'un salarié. Un matériel importé arrive
  **en stock** ; l'affectation passe par une remise signée dans Kikan.
- **Jamais d'écrasement** :
  - un **matériel** ou un **salarié** déjà connu (même numéro de série, même matricule ou même e-mail) est **lié** au lieu d'être
    dupliqué, sans être modifié ;
  - un matériel lié n'est mis à jour que s'il n'a pas été **modifié à la main dans Kikan** depuis la dernière synchronisation
    (sinon : `conflit`) ;
  - une fiche salarié n'est jamais écrasée : seuls ses champs **vides** sont complétés, les différences sont signalées
    (`champs_ignores`) ;
  - un **homonyme** (même nom et prénom qu'un salarié existant) n'est ni lié ni dupliqué sans décision : ajoutez
    `"homonyme": "lier"` ou `"homonyme": "creer"`.
- **Périmètre** : un jeton limité à des entités doit préciser `entite_code` pour chaque élément ; un élément hors périmètre est refusé
  sans rien révéler.
- **Pagination** : les listes se lisent par pages avec `limit` et `offset` ; une page qui contient `limit` éléments peut avoir une suite (relire avec `offset` augmenté de `limit` jusqu'à une page plus courte). `GET /v1/comptes` et `GET /v1/jetons` renvoient en plus le total avant pagination dans l'en-tête `X-Total-Count` (exposé en CORS aux origines autorisées), le corps restant un tableau.
- **Débit** : 300 requêtes par minute et par jeton (réponse `429` avec `Retry-After: 60` au-delà) ; 100 éléments au plus par lot.
- **Création de tickets par e-mail** : au plus 20 par heure et par expéditeur (`canal = email`, réglable : `KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE`) ; au-delà, `PUT /v1/tickets/{id_externe}` répond `429` avec `Retry-After` (secondes) sans rien créer. Un ticket déjà créé (même `id_externe`) reste `inchange`.
- **Plafond de créations de tickets** (`PUT /v1/tickets/{id_externe}`, lot A3) : **60 créations par heure et par source de jeton sur le canal `email`** (`KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE`), pas de plafond par défaut sur le canal `api` (`KIKAN_TICKETS_PLAFOND_API_PAR_HEURE`, `0` = aucun). Le compte est lu en base (tickets créés sur la dernière heure par la **source** du jeton, canal du ticket) : il survit à un redémarrage. Au-delà, `429` avec `Retry-After` = secondes avant que assez de créations sortent de l'heure pour qu'une nouvelle passe (une heure au plus), et **aucun ticket n'est créé**. **Rejouer un `id_externe` déjà créé** n'est ni compté ni refusé (`200`, `resultat: inchange`) : il ne crée rien, et le refuser empêcherait un flux de terminer un mail dont le ticket existe. Une simulation (`dry_run`) n'est pas comptée mais est refusée quand le plafond est atteint. Deux jetons de la même source partagent le même compte ; deux sources distinctes sont indépendantes ; un ticket supprimé ou purgé ne compte plus. **Le canal est déclaré par l'appelant** : le plafond protège le flux de messagerie, pas un jeton volé utilisé sur le canal `api` (plafonnez-le à part ou révoquez le jeton). Le refus est tracé au plus **une fois par heure, source et canal (et par processus API)** (`ticket_creation_plafond_refusee`, identifiant du jeton, canal, plafond, nombre de refus non tracés ; jamais d'adresse, de sujet ni de texte).
- **Suspicion de sécurité** (`PUT /v1/tickets/{id_externe}`, champ `suspicion_securite`, contrat `1.40.0`) : sur le canal `email`, à la création seulement, `aucune` (défaut), `phishing` ou `vol`. Le ticket compte dans `securite_a_qualifier` (`GET /v1/tickets/compteurs`) **sans niveau de sécurité** : ni alerte, ni masquage, ni dossier. Ignorée sur un ticket existant (un rejeu ne l'efface ni ne la change), `422` sur le canal `api` ou hors liste. Un jeton outil ne l'efface jamais : seule l'informatique le fait (`DELETE /tickets/{id}/securite/suspicion`, hors `/v1`) ou la qualifie. L'informatique l'écarte par l'état `ecartee` (non acceptée en entrée, donc contrat inchangé) : les mails suivants de la campagne ne la font pas revenir. La valeur n'est pas relue par `/v1` (aucun champ dans les lectures de tickets).
- **Surcharge** : toutes les connexions à la base occupées pendant 30 s (réglable) : `503` avec `Retry-After` (secondes). Réessayer après ce délai ; une écriture par `id_externe` se rejoue sans doublon, une écriture sans `id_externe` (statut, commentaire) se relit avant d'être rejouée.
- Toute utilisation est tracée dans le journal d'audit (nom du jeton, compteurs), jamais le contenu des messages ni le jeton.
- **Pas de champ `code` sur `/v1`** (langue de l'instance, issue #539) : les erreurs de `/v1` gardent le corps `{"detail": "texte français"}` du contrat, quelle que soit la langue de l'instance. Hors `/v1` (l'API de l'interface), une erreur dont le message est enregistré porte en plus un champ `code` à côté du `detail` : `{"detail": "texte français", "code": "…"}` (`backend/app/main.py:188-197`). Le `code` est **stable** (minuscules, chiffres et `_`, `backend/app/codes_erreurs.py:34`), **technique** (jamais une valeur saisie ni un identifiant) et absent quand le message n'est pas enregistré (les erreurs de validation `422` n'en portent pas, `backend/app/main.py:186`). Un client se fie à `detail` pour le texte français et à `code` pour le traduire ; il ne doit pas supposer que `code` est présent.
- **Écritures simultanées** (contrat `1.61.0`, seule exception à la règle précédente) : quand PostgreSQL annule une écriture pour interblocage (`40P01`) ou échec de sérialisation (`40001`), la réponse est `409` `{"detail": "Une autre modification était en cours, réessayez", "code": "modification_concurrente"}`, sur `/v1` comme hors `/v1`, rien n'est écrit et Kikan ne réessaie pas de lui-même : l'appelant renvoie la même requête. Dans un lot (`_batch`), seuls les éléments touchés portent `resultat: "refuse"`, ce `message` et ce `code` ; les autres sont traités normalement. Au clic de confirmation, la demande reste `en_attente` et peut être validée de nouveau. Si une route valide en plusieurs transactions, seule la transaction annulée n'est pas écrite.

## Authentification

```
Authorization: Bearer kik_...
X-Kikan-Delegation: kdg_...      (jeton assistant seulement, voir plus bas)
```

## Résultat par élément

| `resultat` | Signification |
|---|---|
| `cree` | Nouvel élément créé |
| `lie` | Élément déjà connu dans Kikan : lié à l'identifiant externe, sans modification (ou champs vides complétés pour un salarié) |
| `modifie` | Élément lié mis à jour (matériel non modifié localement) |
| `inchange` | Rien à faire |
| `conflit` | Non appliqué : modifié dans Kikan depuis la dernière synchronisation, numéro de série ou salarié déjà lié à un autre identifiant externe, homonyme sans décision |
| `refuse` | Non appliqué : donnée invalide, entité inconnue ou hors périmètre, identifiant interne déjà utilisé… |

Un refus d'unicité donne le même `message` quelle que soit l'entité de la fiche qui porte déjà la valeur, sans son `id` ni son entité :
`Numéro de série déjà utilisé`, `Identifiant interne déjà utilisé` (matériel), `Matricule déjà utilisé`, `E-mail déjà utilisé` (salarié,
valeur d'une fiche hors du périmètre du jeton ; dans le périmètre, la fiche est liée). Le jeton n'apprend donc pas dans quelle entité elle se trouve.

## Points d'entrée

| Méthode et chemin | Droit | Rôle |
|---|---|---|
| `GET /v1/me` | tout jeton | Nom, système, droits effectifs (hors droits réservés à l'assistant pour un outil ; intersection avec le rôle pour un assistant), expiration et périmètre du jeton, version du contrat (`api_version`), `usage` (`outil` ou `assistant`) |
| `GET /v1/confirmations/{confirmation_id}` | tout jeton (assistant) | Statut d'une confirmation proposée par ce jeton dans cette conversation : `en_attente`, `validee` (avec `reference`), `refusee`, `expiree`, `annulee` (voir [Jeton assistant](#jeton-assistant-et-confirmation-humaine-contrat-150-lot-0c-1)) |
| `GET /v1/assets?limit=100&offset=0` | `assets_lecture` | Matériel du périmètre (500 par page au plus) |
| `PUT /v1/assets/{id_externe}` | `assets_ecriture` | Crée, lie ou met à jour un matériel |
| `PATCH /v1/materiel/{asset_id}` | `materiel_correction` | Correction explicite d'une fiche matériel (y compris saisie manuelle) et remise en stock (`rendu -> stock`) : informatique, jeton assistant seulement sous confirmation avant/après (`403` pour un jeton outil ; `reforme -> stock` et `notes` restent à l'écran ; `PUT /v1/assets/{id_externe}` inchangé) |
| `POST /v1/assets/_batch` | `assets_ecriture` | Idem, jusqu'à 100 matériels |
| `POST /v1/materiel/{asset_id}/duplication` | `assets_ecriture` ou `materiel_duplication` | Duplique un matériel en 1 à 50 exemplaires (contrat 1.42.0, issue #554 ; assistant sous carte : contrat 1.86.0, issue #758) : copie type, marque, modèle, date d'achat, fin de garantie et entité, statut `stock` ; `numero_serie` et `identifiant_interne` sont fournis par exemplaire (l'un des deux au moins), jamais copiés : id externe, échéance, affectation, historique, tickets. Tout ou rien : une ligne vide, une valeur déjà utilisée ou saisie deux fois répond `422` avec `lignes: [{ligne, champ, erreur}]` et rien n'est créé ; un détenteur hors périmètre (ou sans `assets_lecture` pour un assistant) n'est pas nommé. Jeton outil (`assets_ecriture`) : écriture directe (`201`), `copier_notes` permis. Jeton assistant (`materiel_duplication`, `informatique`, `?dry_run=true`) : `202` avec 1 carte unique de lot, `copier_notes=true` refusé (`403`), matériel hors périmètre : `404` uniforme |
| `GET /v1/users?limit=100&offset=0&recherche=` | `users_lecture` | Salariés du périmètre ; `recherche` (2 caractères au moins) : nom, prénom, nom complet, matricule ou e-mail, sans accents ni casse |
| `GET /v1/users/{id_externe}` | `users_lecture` | Fiche d'un salarié, avec `date_arrivee`, `date_sortie`, `acronyme` (`404` inconnu ou hors périmètre) |
| `GET /v1/users/{id_externe}/arrivee` | `users_lecture` | Parcours d'arrivée : étapes, étape courante, prochaine action, besoins, journal |
| `PUT /v1/users/{id_externe}` | `users_ecriture` | Crée ou lie un salarié, complète ses champs vides |
| `PATCH /v1/users/{id_externe}` | `users_correction` | Correction explicite : remplace les champs envoyés (voir [Arrivée et correction](#arrivée-et-correction-dun-salarié-contrat-180-lot-0d-1)) |
| `POST /v1/arrivees` | `arrivees_ecriture` | Arrivée : fiche du salarié et besoins de matériel en une seule opération |
| `GET /v1/besoins?statut=&salarie_id_externe=&limit=100&offset=0` | `besoins_lecture` | Besoins de matériel du périmètre (voir [Besoins](#besoins-de-matériel-contrat-190-lot-0d-2)) |
| `POST /v1/besoins` | `besoins_ecriture` | Déclare un besoin pour un salarié du périmètre, idempotent par `id_externe` du besoin |
| `PUT /v1/besoins/{besoin_id}` | `besoins_ecriture` | Corrige un besoin ouvert (`categorie`, `gamme`, `quantite`, `commentaire`, `date_souhaitee`, contrat 1.84.0 ; jeton assistant seulement, `403` pour un jeton outil ; `rh` : `demande` seul ; `informatique` : `demande` ou `en_preparation`) |
| `POST /v1/besoins/{besoin_id}/statut` | `besoins_statut` | Change le statut d'un besoin (`demande`, `en_preparation`, `annule` ; `satisfait` : `409`) |
| `POST /v1/users/{id_externe}/depart` | `depart_ecriture` | Déclare le départ d'un salarié (`date_sortie`), ou corrige sa date (voir [Départ](#départ-dun-salarié-contrat-1100-lot-0d-3)) |
| `GET /v1/users/{id_externe}/materiel-detenu` | `assets_lecture` | Matériel encore affecté au salarié, à récupérer |
| `GET /v1/users/{id_externe}/parcours-depart` | `users_lecture` | Parcours de départ : étapes, étape courante, prochaine action, matériel et accès restants, journal |
| `POST /v1/users/{id_externe}/depart/cloture` | `depart_ecriture` | Clôture d'un départ sans matériel : le salarié passe `sorti` (jeton assistant seulement, `403` pour un jeton outil) |
| `GET /v1/remises?salarie_id_externe=&materiel_id=&statut=&limit=100&offset=0` | `remises_lecture` | Remises de matériel du périmètre, matériel et son état, signature, besoins soldés, documents (voir [Remises](#remise-et-restitution-hors-signature-contrat-1110-lot-0d-4)) |
| `GET /v1/remises/{remise_id}` | `remises_lecture` | Une remise (identifiant Kikan) |
| `GET /v1/remises/{remise_id}/document?type=remise` | `documents_lecture` | PDF scellé de la remise, de sa restitution ou d'un échange (droit distinct, lecture tracée) |
| `POST /v1/remises` | `remises_ecriture` | Remise à signer (informatique, jeton assistant seulement ; `403` pour un jeton outil) |
| `POST /v1/remises/{remise_id}/non-restitution` | `remises_ecriture` | Constat définitif de non-restitution (informatique, jeton assistant seulement ; `403` pour un jeton outil) |
| `GET /v1/applications?actif=&limit=100&offset=0` | `applications_lecture` | Catalogue des applications du périmètre (commun et entités), `id` à envoyer pour un accès (voir [Accès applicatifs](#accès-applicatifs-et-report-déchéance-contrat-1120-lot-0d-5)) |
| `GET /v1/applications/{application_id}` | `applications_lecture` | Une application du catalogue |
| `GET /v1/vm?source_id=&disparue=&limit=100&offset=0` | `vm_lecture` | Machines virtuelles (sans la note), jeton outil ou assistant `informatique` à portée globale, lecture tracée (voir [Machines virtuelles](#machines-virtuelles-contrat-1490-lot-a1)) |
| `GET /v1/vm/sources` | `vm_lecture` | Sources et nombres de machines et de disparues (outil ou assistant `informatique` à portée globale, lecture tracée) |
| `GET /v1/vm/{vm_id}` | `vm_lecture` | Fiche d'une machine, note comprise (outil ou assistant `informatique` à portée globale, lecture tracée) |
| `PUT /v1/vm/{vm_id}` | `vm_ecriture` | Écrit la note seule (`{"note": "..."}` ou `null`) ; jeton outil ; `?dry_run=true` simule |
| `GET /v1/vm/reglages` | `vm_lecture` | Conservation des machines disparues (mois ; outil ou assistant `informatique` à portée globale, lecture tracée) |
| `POST /v1/vm/import/apercu` | `vm_ecriture` | Aperçu de l'import d'un export VMware, sans écriture |
| `POST /v1/vm/import` | `vm_ecriture` | Import après aperçu, sans aucune suppression |
| `GET /v1/users/{id_externe}/applications` | `applications_lecture` | Accès applicatifs d'un salarié (accordés, refusés ou retirés ; lecture tracée) |
| `POST /v1/users/{id_externe}/applications` | `applications_ecriture` | Accorde, modifie ou enregistre comme refusé l'accès à une application (RH ou informatique, jeton assistant seulement ; `403` pour un jeton outil) |
| `DELETE /v1/acces-applicatifs/{acces_id}` | `applications_ecriture` | Retire un accès (RH ou informatique, jeton assistant seulement ; `403` pour un jeton outil) |
| `POST /v1/assets/{id_externe}/report-echeance` | `assets_ecriture` | Reporte, avance ou retire l'échéance de renouvellement d'un matériel (informatique, jeton assistant seulement ; `403` pour un jeton outil) |
| `POST /v1/users/_batch` | `users_ecriture` | Idem, jusqu'à 100 salariés |
| `GET /v1/referentiels/{type}` | `referentiels_lecture` | Valeurs autorisées d'un référentiel : `services`, `types-materiel`, `categories-besoin`, `natures-ticket`, `entites`, `postes` (voir ci-dessous) |
| `POST /v1/referentiels/postes/demandes` | `postes_demande` | Demande l'ajout d'un poste absent : `202 {id, statut}` ; la liste ne change qu'après validation par l'informatique (voir ci-dessous) |
| `GET /v1/referentiels/postes/demandes/{demande_id}` | `postes_demande` | Statut d'une demande **faite par ce jeton** (`404` sinon) |
| `GET /v1/tickets/natures` | `tickets_lecture` | Catalogue des natures actives |
| `GET /v1/tickets` | `tickets_lecture` | Tickets du périmètre (filtres `statut`, `nature`, `criticite`, `type_ticket`, `modifie_depuis`) |
| `GET /v1/tickets/{reference}` | `tickets_lecture` | Détail d'un ticket et commentaires publics (+ internes si `tickets_interne`) |
| `PUT /v1/tickets/{id_externe}` | `tickets_ecriture` ou `tickets_creation` | Crée ou met à jour un ticket de façon idempotente (`?dry_run=1` supporté). Un mail de canal `email` d'une campagne déjà ouverte (même objet, même domaine d'expéditeur, même entité, fenêtre de 48 h par défaut, **à partir de 5 tickets identiques ouverts** : réglages `campagne_fenetre_heures` et `campagne_seuil` de `GET /v1/parametres/tickets`) répond `resultat: modifie` et `regroupe: true` avec `id`, `reference` et `nb_mails` du ticket parent, sans créer de ticket (champs ajoutés au contrat 1.37.0, aucune valeur d'énumération nouvelle) ; le rejouer répond `inchange`. `tickets_creation` (contrat 1.41.0, issue #483) crée seulement : un jeton qui ne porte que ce droit reçoit `403` s'il rejoue `PUT` sur un `id_externe` déjà lié à un ticket (avec ou sans `?dry_run=1`), et n'a accès à aucune autre route d'écriture des tickets (statut, commentaires, pièces jointes) ; jamais proposé à un jeton assistant (refusé `422` à la création) |
| `PATCH /v1/tickets/{reference}` | `tickets_edition` (jeton assistant seulement) | Modifie la nature, la criticité ou le matériel d'un ticket ouvert et non sécurité par sa référence (`409` si clos/annulé, `403` si sécurité ou jeton outil, `404` si ticket ou matériel hors portée sans écho). `?dry_run=true` obligatoire, puis validation humaine sous carte avant/après (contrat `1.95.0`) |
| `PUT /v1/tickets/{reference}/proposition` | `tickets_proposition` (jeton outil seulement) | Dépose la proposition de l'IA locale : `nature_code`, `criticite`, `titre`, `modele`, ou `{"indisponible": true}`. **Ne modifie jamais le ticket** : une personne applique ou écarte à l'écran. Seuls les tickets créés par le même système que le jeton sont visés (`404` sinon). Une valeur hors liste, une nature inactive ou avec suivi de correctif, un titre de plus de 200 caractères sont ignorés (`champs_ignores`) ; `422` si rien n'est valable. `resultat` : `enregistree`, ou `inchange` (ticket clos, de sécurité, proposition déjà traitée, ou `indisponible` alors qu'une proposition attend) ; contrat `1.60.0` |
| `POST /v1/tickets/{reference}/statut` | `tickets_ecriture` (jeton outil) ou `tickets_suivi_ecriture` (jeton assistant) | Fait évoluer le statut (mêmes transitions que l'interface IT). Jeton assistant : `?dry_run=true`, puis validation humaine (contrat `1.72.0`) ; un jeton outil écrit directement et `dry_run` est ignoré |
| `POST /v1/tickets/{reference}/commentaires` | `tickets_ecriture` (+ `tickets_interne`), ou `tickets_suivi_ecriture` (jeton assistant) | Ajoute un commentaire public ou une note interne (`interne: true`). Jeton assistant : commentaire public seulement, `?dry_run=true`, puis validation humaine (contrat `1.72.0`) |
| `GET /v1/tickets/{reference}/pieces-jointes` | `tickets_lecture` | Liste les pièces jointes (vide pour les tickets `signale`/`incident`) |
| `POST /v1/tickets/{reference}/pieces-jointes` | `tickets_ecriture` | Dépose une pièce jointe (mêmes contrôles et quotas que l'interface, dont le nombre maximal par ticket réglé `pj_max_par_ticket`) |
| `GET /v1/tickets/{reference}/securite` | `tickets_securite_lecture` | Dossier d'investigation sécurité d'un ticket du périmètre (informatique, minimisé sans identifiant de compte, lecture tracée ; contrat `1.17.0`, lot 1c) |
| `POST /v1/tickets/{reference}/securite/niveau` | `tickets_securite_ecriture` | Qualifie ou escalade le niveau de sécurité d'un ticket du périmètre (informatique, jeton assistant sous confirmation prouvée 0c ; `403` pour un jeton outil) |
| `DELETE /v1/tickets/{reference}/securite/suspicion` | `tickets_securite_ecriture` | Écarte la suspicion de sécurité (`phishing` ou `vol`) d'un ticket du périmètre, sans le qualifier : état `ecartee` au clic de la personne (informatique, jeton assistant sous confirmation prouvée 0c, `?dry_run=true` ; `403` pour un jeton outil). Sans suspicion active : `resultat: inchange`, `confirmation: null`. Suspicion déjà écartée ou ticket qualifié avant le clic : `409`, rien d'écrit (contrat `1.92.0`) |
| `PUT /v1/tickets/{reference}/securite` | `tickets_securite_ecriture` | Met à jour le dossier d'investigation sécurité d'un ticket `signale` ou `incident` (informatique, jeton assistant sous confirmation prouvée 0c ; `403` pour un jeton outil) |
| `GET /v1/tickets/{reference}/correctif` | `correctifs_lecture` | Fiche du correctif d'un ticket en suivi (`404` hors suivi), lecture tracée ; lien et textes masqués (`texte_masque: true`) sur un ticket de sécurité |
| `PUT /v1/tickets/{reference}/correctif` | `correctifs_ecriture` | Modifie la fiche (partiel, `null` efface, `?dry_run=true` supporté) ; la réponse ne rend aucune valeur de la fiche. Jeton outil en direct, jeton assistant (informatique) sous confirmation prouvée 0c ; `403` sur un ticket de sécurité, `409` s'il est fermé ou annulé |
| `GET /v1/tickets/{reference}/correctif/appareils` | `correctifs_lecture` | Appareils d'un ticket de correctif (état, cause, action, motif, date de revue), sans le technicien, lecture tracée ; masqués sur un ticket de sécurité |
| `GET /v1/edr/reglages` | `edr_lecture` (jeton outil, portée globale) | Lit les réglages globaux de la source EDR ; la liste `comptes_ignores` n'est pas renvoyée sur `/v1` (consultable à l'écran uniquement ; contrat `1.103.0`) |
| `PUT /v1/edr/reglages` | `edr_ecriture` (jeton outil, portée globale) | Modifie les réglages globaux de la source EDR (`?dry_run=true` valide sans écrire ; baisse de conservation et activation du suivi du dernier utilisateur refusées `422` : à l'écran) ; `comptes_ignores` reste accepté en entrée (absent = liste inchangée) mais n'est pas renvoyé dans la réponse `/v1`, simulation comprise (contrat `1.103.0`) |
| `GET /v1/edr/changements` | `edr_changements_lecture` (jeton outil, portée globale) | Changements proposés par l'EDR, calculés comme à l'écran, limités à six genres (`nouvelle_machine`, `nom_change`, `serie_changee`, `rattachement`, `serie_double`, `plus_vue`) : `genre`, `categorie`, `inclure_masquees`, `limit` (100, 500 au plus), `offset` ; `total` et nombres par genre et par catégorie sur l'ensemble filtré ; un nom de mobile peut contenir un nom de personne ; ni identifiant de la source EDR, ni empreinte, ni dernier utilisateur, ni unité d'organisation ; lecture tracée avant l'envoi ; droit refusé `422` à la création ou conversion d'un jeton assistant, `403` aux jetons assistant existants, restreints ou sans le droit, `422` sur un paramètre invalide. Aucune écriture : accepter, ignorer et reporter restent à l'écran (contrat `1.102.0`) |
| `GET /v1/tickets/{reference}/correctif/propositions-edr` | `edr_propositions_lecture` (jeton assistant informatique seulement) | Propositions EDR d'un ticket de correctif (noms de machines et vulnérabilités, pagination et plafond, lecture tracée avant l'envoi) ; refusé `403` aux jetons outil, `404` sans le droit ou si le responsable perd le rôle informatique ; réservé à l'assistant du service informatique (contrat `1.96.0`) |
| `POST /v1/tickets/{reference}/correctif/appareils` | `correctifs_ecriture` (jeton outil) ou `correctifs_appareils_ecriture` (jeton assistant) | Ajoute des appareils (`asset_ids`, `identifiants`, `libelle`, `pilote` ; `?dry_run=true`) ; les nombres et les numéros de ligne ne sont rendus qu'avec `correctifs_lecture`. Jeton assistant : validation humaine (contrat `1.71.0`) |
| `PUT /v1/tickets/{reference}/correctif` (« non concerné ») | `correctifs_ecriture` et `tickets_ecriture` | Résout le ticket dans la même écriture ; `403` sans le droit de statut ou avec un jeton assistant, `409` s'il reste des appareils (contrat `1.62.0`) |
| `PUT` et `DELETE /v1/tickets/{reference}/correctif/appareils/{ligne_id}` | `correctifs_ecriture` (`PUT` d'un jeton assistant : `correctifs_appareils_ecriture`) | Marque pilote, résultat cas par cas (relance, prise en charge, cause, action, exception, non concerné ; contrat `1.62.0`), ou retrait d'une ligne (jamais par un assistant) |
| `POST /v1/tickets/{reference}/correctif/deploiement` | `correctifs_ecriture` (jeton outil) ou `correctifs_deploiement_ecriture` (jeton assistant), plus `correctifs_lecture` | Déploiement général avec échecs et nombre de corrigés attendu (`409` s'il diffère). Jeton assistant : validation humaine sous carte (`?dry_run=true`, `409` si la liste ou le statut du ticket change avant validation) ; contrat `1.97.0` |
| `GET /v1/correctifs/avis?statut=a_valider` | `correctifs_lecture` | Avis CERT-FR proposés par la veille (ou `statut=ecarte`), lecture seule, sans aucun compte ; titre et résumé sont du texte externe non fiable (contrat `1.52.0`) ; valider un avis reste un geste à l'écran |
| `POST /v1/correctifs/apercu` | `correctifs_lecture` | Ce qu'un avis CERT-FR importerait (référence ou lien), sans rien écrire ; import désactivé : aucun appel sortant. Jeton outil ou assistant (contrat `1.55.0`, assistant `1.94.0`) |
| `PUT /v1/correctifs/{id_externe}` | `correctifs_ecriture` (jeton outil) ou `correctifs_creation` (jeton assistant) | Crée de façon idempotente un ticket de correctif depuis un avis ; portée globale requise (`404` sinon), plafond de créations de tickets, `?dry_run=true` sans appel sortant. Jeton assistant : validation humaine sous carte (contrat `1.94.0`) |
| `POST /v1/tickets/{reference}/correctif/actualisation` | `correctifs_ecriture` | Relit l'avis et montre les différences, puis les applique sur `appliquer: true` avec l'`empreinte` reçue ; `403` sur un ticket de sécurité, `409` s'il est clos, sans référence, import désactivé ou avis changé ; `?dry_run=true` n'écrit jamais. Jeton outil (contrat `1.55.0`). Jeton assistant (informatique, contrat `1.93.0`) : `?dry_run=true` et `appliquer: false` obligatoires (`403` sinon) ; s'il y a des différences, la réponse porte une `confirmation` dont la carte liste les champs de l'avis qui changent ; au clic, Kikan relit l'avis et ne l'écrit que s'il est toujours celui de la carte (`409` sinon, rien d'écrit). Le corps n'accepte ni adresse ni référence d'avis : celle de la fiche du ticket fait foi |
| `GET /v1/materiel/catalogue/marques` | `assets_lecture` | Marques distinctes du matériel visible dans le périmètre (contrat `1.13.0`, lot 1a) |
| `GET /v1/materiel/catalogue/modeles?marque=` | `assets_lecture` | Modèles distincts du matériel visible dans le périmètre |
| `POST /v1/applications`, `PUT /v1/applications/{application_id}` | `parametrage_ecriture` | Crée ou modifie une application du catalogue (informatique, portée globale, assistant sous validation humaine) |
| `DELETE /v1/applications/{application_id}` | `parametrage_suppression` | Supprime une application inutilisée (informatique, portée globale, assistant sous validation humaine) |
| `POST /v1/tickets/natures`, `PUT /v1/tickets/natures/{nature_id}` | `parametrage_ecriture` | Crée ou modifie une nature de ticket (informatique, portée globale, assistant sous validation humaine) |
| `GET /v1/parametres/tickets` | `parametrage_lecture` | Lit les paramètres globaux des tickets (portée globale), dont `pj_max_par_ticket` (nombre maximal de pièces jointes par ticket, 1 à 20, 5 par défaut) |
| `PUT /v1/parametres/tickets` | `parametrage_ecriture` | Modifie les paramètres globaux des tickets (informatique, portée globale, assistant sous validation humaine) ; `pj_max_par_ticket` règle le nombre maximal de pièces jointes par ticket (1 à 20, 5 par défaut ; un champ absent laisse la valeur inchangée ; contrat `1.79.0`) ; `correctif_veille_certfr` active la veille CERT-FR (`422` sans l'import, coupée avec lui ; contrat `1.58.0`) ; `correctif_veille_mots` filtre les avis par produits suivis (contrat `1.63.0`), rendu en lecture aux seuls jetons portant `parametrage_ecriture` (`null` sinon) ; `correctif_veille_intervalle_heures` (1 à 24, 6 par défaut), `correctif_veille_alerte_heures` (24 à 168 et supérieur à l'intervalle, 48 par défaut) et `correctif_veille_conservation_jours` (30 à 365, 90 par défaut ; **allonger seulement par `/v1`** : une baisse efface des avis et se fait à l'écran, `422`, à la demande comme au clic de validation) règlent les durées de la veille (`422` hors bornes ; contrat `1.68.0`) |
| `GET /v1/parametres/previsions` | `parametrage_lecture` | Lit les durées de prévisions et de statistiques : période maximale des prévisions, fenêtre par défaut sans dates et bornes (portée globale ; contrat `1.78.0`) |
| `PUT /v1/parametres/previsions` | `parametrage_ecriture` | Modifie la période maximale des prévisions (12 à 120 mois, 60 par défaut) et la fenêtre par défaut des prévisions et statistiques (1 à 60 mois, 12 par défaut) ; `422` hors bornes ou fenêtre par défaut supérieure au maximum ; informatique, portée globale, assistant sous validation humaine ; trace `api_parametres_previsions` (contrat `1.78.0`) |
| `GET /v1/parametres/renouvellements` | `parametrage_lecture` | Lit les durées de renouvellement : échéance maximale à la saisie, horizon par défaut et maximal de la liste, bornes (portée globale ; contrat `1.78.0`) |
| `PUT /v1/parametres/renouvellements` | `parametrage_ecriture` | Modifie l'échéance maximale de renouvellement (12 à 120 mois, 60 par défaut), l'horizon par défaut (1 à 12 mois, 3 par défaut) et l'horizon maximal de la liste (12 à 60 mois, 24 par défaut) ; `422` hors bornes ou horizon par défaut supérieur au maximum ; informatique, portée globale, assistant sous validation humaine ; trace `api_parametres_renouvellements` (contrat `1.78.0`) |
| `GET /v1/parametres/accueil` | `parametrage_lecture` | Lit la durée des sortis récents de la page d'accueil : 7 à 365 jours, 90 par défaut (portée globale ; contrat `1.76.0`) |
| `PUT /v1/parametres/accueil` | `parametrage_ecriture` | Modifie la durée des sortis récents de la page d'accueil (7 à 365 jours, 90 par défaut ; `422` hors bornes ; informatique, portée globale, assistant sous validation humaine ; trace `api_parametres_accueil` ; contrat `1.76.0`) |
| `POST/PUT /v1/parametres/{types,services,categories-besoin}` | `parametrage_ecriture` | Ajoute ou modifie un élément de référentiel avec renommage en cascade (informatique, portée globale, assistant sous 0c) |
| `DELETE /v1/parametres/{types,services,categories-besoin}/{item_id}` | `parametrage_suppression` | Supprime un élément de référentiel inutilisé (informatique, portée globale, assistant sous 0c) |
| `PUT /v1/parametres/categories-besoin/{item_id}/gammes` | `parametrage_ecriture` | Définit les gammes d'une catégorie de besoin (informatique, portée globale, assistant sous 0c) |
| `GET /v1/parametres/marques`, `GET /v1/parametres/modeles?marque=` | `parametrage_lecture` | Liste globale des marques/modèles et compteurs de matériels (portée globale) |
| `POST /v1/parametres/marques/fusion`, `POST /v1/parametres/modeles/fusion` | `parametrage_fusion` | Fusion irréversible de marques ou modèles (informatique, portée globale, assistant sous 0c) |
| `GET /v1/parametres/couts` | `parametrage_lecture` | Liste globale des coûts de remplacement estimés (portée globale) |
| `PUT /v1/parametres/couts` | `parametrage_ecriture` | Crée ou met à jour un coût de remplacement (informatique, portée globale, assistant sous 0c) |
| `DELETE /v1/parametres/couts/{cout_id}` | `parametrage_suppression` | Supprime un coût de remplacement (informatique, portée globale, assistant sous 0c) |

**Technicien déclaré** : un jeton qui porte `correctifs_ecriture` peut donner `technicien_id`, y compris celui du technicien qui a pris l'appareil, et noter alors son résultat : c'est voulu, pour qu'un outil écrive au nom de la personne. Le droit est donc à réserver à un outil de confiance. Le journal d'audit nomme toujours le jeton (`api:<nom du jeton>`) comme auteur, quel que soit le technicien déclaré. Sans `technicien_id`, un jeton sans compte reçoit `409` sur un appareil pris.

Ajoutez `?dry_run=1` à une écriture pour une **simulation** : le résultat annonce ce qui serait fait, rien n'est écrit.

### Référentiels (`/v1/referentiels/{type}`)

Une brique, ou un assistant, lit les valeurs autorisées **avant d'écrire**, puis envoie le `code` tel quel (`service`, `type`, nature, `entite_code`).

- **Types** : `services`, `types-materiel`, `categories-besoin`, `natures-ticket`, `entites`, `postes` (contrat 1.2.0). Un autre type répond `404`.
- **Réponse par défaut** (`GET /v1/referentiels/{type}`) : `{"type": "services", "version": "...", "elements": [{"code": "...", "libelle": "...", "alias": [], "gammes": []}]}`. Valeurs **actives** seulement. Pour les listes de paramétrage (services, types, catégories), le code est le nom de la valeur ; pour les natures, leur code ; pour les entités, leur code, et **seulement celles du périmètre du jeton** (sous-entités comprises) ; pour les postes, leur code (`[A-Z0-9-]`, 30 caractères au plus). `alias` n'est rempli que pour les postes : autres noms du poste et **anciens codes**. `gammes` (contrat 1.9.0) n'est rempli que pour les catégories de besoin : gammes proposées, à envoyer dans le champ `gamme` d'un besoin.
- **Liste complète (`GET /v1/referentiels/{type}/complet`, contrat 1.82.0)** : pour `services`, `types-materiel`, `categories-besoin` et `postes`, renvoie aussi les valeurs désactivées ainsi que `id`, `actif` et `utilise` (nombre d'actifs, de salariés ou de besoins ; sans donnée personnelle). Exige `referentiels_lecture`, `parametrage_lecture` et la portée globale (`403` sinon, contrôlé avant le type et avant l'ETag `304` ; `422` pour `natures-ticket` et `entites`). Dans le contrat OpenAPI, `x-kikan-droits-cumules` annonce ces deux droits requis simultanément (ET), tandis que `x-kikan-droit` reste sur la première garde par compatibilité. **Jetons déjà émis** : un jeton `informatique` à portée globale portant déjà `referentiels_lecture` et `parametrage_lecture` accède à `/complet` ; les jetons `rh` ou à portée limitée reçoivent `403`.
- **Contrat OpenAPI (`x-kikan-droits-cumules`, contrat 1.83.0)** : les routes exigeant toujours plusieurs droits simultanément (`GET /v1/referentiels/{type}/complet`, `POST /v1/vm/import/apercu`, `POST /v1/vm/import`, `POST /v1/edr/import/apercu`, `POST /v1/edr/import`) annoncent l'ensemble de leurs droits requis dans `x-kikan-droits-cumules` (ET), tout en conservant `x-kikan-droit` sur la première garde par compatibilité. Les routes à second droit conditionnel (`PUT /v1/tickets/{id_externe}`, `POST /v1/tickets/{reference}/commentaires`, `PUT /v1/parametres/accueil`, ainsi que `POST /v1/tickets/{reference}/correctif/deploiement` qui exige `correctifs_lecture` en plus de `correctifs_ecriture` pour un outil ou `correctifs_deploiement_ecriture` pour un assistant) ne portent pas `x-kikan-droits-cumules` et décrivent le cas dans leur documentation.
- **Version et ETag** : `version` est l'empreinte du contenu renvoyé ; elle change à chaque modification de la liste (ajout, renommage, désactivation, ordre) et elle est reprise dans l'en-tête `ETag` (ETag distinct entre `GET /v1/referentiels/{type}` et `GET /v1/referentiels/{type}/complet`). Renvoyez-la dans `If-None-Match` : `304` sans corps tant que la liste n'a pas changé. Une liste revenue à un état antérieur retrouve sa version antérieure. Les réponses restent `Cache-Control: no-store` (pas de cache partagé) : c'est le client qui garde l'ETag.
- **Codes** : `200`, `304`, `401` sans jeton valide, `403` sans le droit requis ou hors portée globale pour `/complet` (contrôlé avant le type et avant l'ETag), `404` type inconnu, `422` `/complet` sur `natures-ticket` ou `entites`, `429` débit.
- **Données** : noms de listes de paramétrage et codes d'entité seulement ; aucune donnée personnelle. Sur `GET /v1/referentiels/{type}`, aucun identifiant interne ni compteur d'usage ; sur `GET /v1/referentiels/{type}/complet` (`informatique`, portée globale), `id`, `actif` et `utilise` sont renvoyés (toujours sans donnée personnelle).
- **Postes (lot 0b-2)** : liste **fermée**, gérée par le rôle informatique dans *Paramétrage > Postes* ; une installation neuve n'a aucun poste. Un outil ne crée jamais de poste. Le code d'un poste peut changer (rôle informatique seulement, après confirmation du nombre de salariés concernés) : les salariés rattachés suivent et **l'ancien code reste dans `alias`**, pour qu'un outil qui l'envoie encore soit reconnu. Relisez le référentiel quand l'`ETag` change et passez au nouveau code.

### Demandes d'ajout de poste (`/v1/referentiels/postes/demandes`, contrat 1.4.0)

Un outil (ou un assistant) qui rencontre un poste absent de la liste **le demande**, il ne le crée jamais.

- `POST /v1/referentiels/postes/demandes` (droit `postes_demande`), corps `{"libelle": "...", "motif": "..."}` (libellé 100 caractères, motif facultatif 200 caractères, caractères de contrôle refusés, **jamais de nom de salarié** : décrivez le besoin) : `202 {"id": 12, "statut": "en_attente"}` ; `409` si un poste actif (libellé, code ou alias, sans accents ni casse) ou une demande en attente porte déjà ce libellé ; `422` si invalide. La demande ne mémorise aucun salarié.
- **Un jeton n'est pas prévenu** du traitement : il relit `GET /v1/referentiels/postes/demandes/{id}` -> `{id, libelle_propose, statut, cree_le, traite_le, code_poste, commentaire}` ; `statut` vaut `en_attente`, `acceptee` (le `code_poste` créé est alors à envoyer dans les fiches), `refusee` (avec le `commentaire` de l'informatique) ou `annulee` (retirée dans Kikan par la personne pour qui elle a été faite). Un jeton ne lit que ses propres demandes : une autre répond `404`, comme une demande inexistante ou purgée.
- **Validation** : rôle `informatique` seulement, dans *Paramétrage > Postes* ; personne ne traite sa propre demande (`403` côté serveur). Une demande faite par un jeton est **rattachée à un compte**, qui en est le demandeur : celui qui a délégué la conversation (jeton assistant) ou celui qui a créé le jeton (jeton outil). Ce compte ne la valide pas lui-même, ni à la simulation ni au clic (`403`) ; il la voit comme la sienne, peut l'annuler et est prévenu du traitement (notification et e-mail). Si le créateur du jeton a été supprimé, la demande n'est rattachée à personne. Le plafond de demandes en attente reste compté par jeton outil (confirmé par l'utilisateur le 30/11/2026). Accepter crée le poste (libellé corrigeable, code proposé, alias). Aucune route `/v1` ne valide (décision du 2026-11-29 ; voir la couverture, lot 1a, et la confirmation humaine de 0c).
- **Profils de jetons** (un assistant par profil, chacun avec son jeton) : **aucun jeton ne valide jamais** une demande, même un jeton qui a tous les droits (profil DSI) ; aucun droit de validation n'existe. Un profil RH limité reçoit seulement `postes_demande` et `referentiels_lecture` : il demande un poste, relit sa demande et lit les référentiels, et tout le reste lui est refusé (`403`). Les droits restent séparés pour composer ces profils.
- **Conservation** : durée réglable de 1 à 60 mois dans l'écran RGPD (`retention_demandes_poste_mois`, **12 mois par défaut** ; allongement seul via `PUT /v1/rgpd/retention`, baisse confirmée à l'écran avec comptage). Une demande traitée est purgée `N` mois après traitement (repli sur la création si date de traitement absente) ; une demande en attente est purgée `max(N, 12)` mois après création. Plafond de demandes en attente réglable de 1 à 50 via `GET/PUT /v1/parametres/postes/reglages` (10 par défaut).
- **Attribuer le droit** : case « Lire les referentiels » de l'écran *Paramétrage > Intégrations*, **cochée par défaut** à la création d'un jeton (un outil lit les valeurs autorisées avant d'écrire ; aucune donnée personnelle). La liste des jetons affiche le droit sous ce libellé.

### Hébergement des jetons : local ou externe, adresses autorisées

Chaque jeton a un **hébergement** (*Paramétrage > Intégrations*) :

- **Externe** (par défaut, et pour tous les jetons créés avant la migration `0038`) : outil ou service hors de
  l'organisation. Une liste d'adresses est facultative ; si elle existe, le jeton est refusé hors liste.
- **Local** : brique d'IA hébergée par l'organisation. La liste d'adresses est **obligatoire** (contrôlée par l'écran et
  par une contrainte de base) et le jeton n'est accepté que depuis ces adresses.

Règles :

- **Adresses** : IPv4 ou IPv6, adresse seule ou réseau CIDR, 20 au plus, au plus un `/16` en IPv4 et un `/48` en IPv6
  (un jeton se lie à un serveur, pas à un réseau entier). Elles sont normalisées (`10.0.0.12` devient `10.0.0.12/32`).
- **Refus hors liste** : `401` avec **exactement** la réponse d'un jeton invalide (rien ne dit que le jeton est bon), avant
  tout usage (le compteur d'utilisation ne bouge pas). Chaque refus est tracé (`jeton_api_adresse_refusee`, identifiant du
  jeton, adresse vue, statut `401`), au plus 10 fois par minute et par jeton pour qu'un jeton volé rejoué en boucle ne
  remplisse pas le journal ; les refus au-delà sont comptés et cités dans la trace suivante. Le premier refus envoie un
  e-mail à l'informatique (si les e-mails sont actifs), puis au plus un par 24 h et par jeton : un refus d'adresse avec le
  bon secret signale un jeton probablement copié.
- **Adresse du client** : celle que détermine Kikan pour tout le reste (`auth.client_ip`) :
  - l'en-tête `X-Real-IP`, que le nginx de Kikan **écrase à chaque requête** avec l'adresse qu'il voit ;
  - accepté seulement si la connexion vient d'un proxy de confiance (`KIKAN_TRUSTED_PROXIES`) :
    - **vide (défaut)** : le seul conteneur `web` de la pile, dont l'adresse est demandée au DNS de Docker par son nom
      (en arrière-plan : adresse connue redemandée au plus toutes les 30 secondes, adresse inconnue au plus toutes les
      2 secondes, si bien qu'un conteneur `web` recréé avec une autre adresse est retrouvé seul ; une requête n'attend jamais
      le DNS plus de 0,5 seconde ; nom introuvable ou DNS trop lent = personne de confiance) ;
    - `none` : jamais ;
    - une liste d'adresses, de réseaux CIDR ou de noms d'hôte (ex. `web,192.168.1.10`) ;
    - `reseaux-prives` : l'ancien défaut (RFC 1918 et ULA), à ne garder que le temps d'une migration ;
  - `X-Forwarded-For` et `Forwarded` ne sont **jamais** lus : uvicorn tourne avec `--no-proxy-headers` et nginx ne relaie
    plus le `X-Forwarded-For` du client.
  - **Ce que cela ferme** : auparavant, le défaut faisait confiance à tous les réseaux privés. La machine hôte, par le port publié `127.0.0.1:${KIKAN_API_PORT}` (vue depuis la passerelle Docker), et les autres conteneurs de la
    pile pouvaient alors choisir l'adresse vue par Kikan (liste d'un jeton, limite des connexions, journal). Désormais, un
    `X-Real-IP` venu d'ailleurs que de nginx est ignoré : l'adresse retenue est celle de la connexion.
  - **Avertissement au démarrage** : si un réseau de confiance contient la passerelle Docker, ou est plus large qu'un `/24`
    (IPv4) ou un `/64` (IPv6), l'API l'écrit dans ses journaux (`KIKAN_TRUSTED_PROXIES trop large`), sans bloquer.
  - **Un proxy de l'hôte placé devant le port de l'API** (rare : l'interface passe par `web`) : indiquez son adresse telle
    que l'API la voit, c'est-à-dire la passerelle Docker (`docker network inspect <projet>_default`). C'est un risque
    accepté et signalé au démarrage : tout processus de l'hôte peut alors choisir son adresse.
- **Derrière un autre reverse proxy** (équilibreur, proxy d'entreprise), nginx ne voit que l'adresse de ce proxy, sauf
  configuration `set_real_ip_from` (voir `frontend/nginx.conf`). N'inscrivez **jamais** l'adresse d'un proxy ou de la
  passerelle Docker dans la liste d'un jeton : tout client passant par ce proxy serait accepté.
- **Modification** : à l'écran seulement, après confirmation, et **seulement pour restreindre** (tracé
  `jeton_api_reseau_restreint`, avant et après) :
  - externe vers local, avec des adresses ;
  - retrait d'une adresse ;
  - réseau remplacé par une adresse ou un réseau qu'il contient.

  Repasser en externe, ajouter ou élargir une adresse, ou vider la liste élargirait l'accès : `422`, créez un nouveau jeton.
- **Par l'API** : aucune route `/v1` ne modifie l'hébergement ni les adresses d'un jeton. `GET /v1/jetons` montre
  l'hébergement et `restreint_par_ip` (oui ou non), jamais la liste des adresses (minimisation).
- **Actions qui produisent un secret** (création de comptes demandeurs, réinitialisation d'un mot de passe) : elles restent à
  l'écran (exclusions `decision-ecran`, décision du 2026-12-23) : aucun jeton ne les appelle.

### Mode strict des jetons

Chaque jeton a un **mode** :

- **strict** (défaut d'un jeton créé après cette version) : un `service` ou un `code_poste` (salarié) ou un `type` (matériel) qui n'est pas une valeur **active** du référentiel est **refusé** : `resultat: refuse`, `message: "Valeur hors referentiel : service"` (ou `... : type`). Rien n'est écrit, la liste ne change pas, aucune fiche ni aucun lien n'est créé. La casse et les accents sont ignorés (`compta` retrouve `Compta`, `telephonie` retrouve `Téléphonie`, avec la graphie du référentiel), un champ absent ou blanc est accepté. Vaut aussi en simulation (`dry_run`) et pour compléter une fiche déjà liée. Une valeur avec un caractère de contrôle (retour à la ligne, NUL...) ou de plus de 100 caractères ne peut pas figurer dans un référentiel : refusée de la même façon (plus de 100 caractères : `422` dès la validation) ;
- **souple** (les jetons créés avant cette version, par la migration `0031`, et `mode_strict: false` à la création) : comportement historique, une valeur inconnue est ajoutée à la liste. Exception : les **postes** forment une liste fermée, un `code_poste` inconnu est seulement ignoré (`champs_ignores`).

Le mode se choisit à la création (`mode_strict` dans le corps de `POST /integrations/tokens`, `true` par défaut) : dans l'écran *Paramétrage > Intégrations*, boutons radio « Valeurs hors referentiel », **Strict** présélectionné, avec sous chaque choix une phrase qui explique la différence (reprise en infobulle). La liste des jetons affiche le mode dans la colonne **Mode** (pastille `strict` ou `souple`, infobulle explicative).

**Le mode reste modifiable** sans recréer le jeton : bouton « Passer en souple » ou « Passer en strict » dans la colonne *Mode*, avec une fenêtre de confirmation (passer en souple est signalé comme un risque : l'outil pourra créer des valeurs). Route interne `PUT /integrations/tokens/{token_id}/mode`, corps `{"mode_strict": true|false}` et rien d'autre (tout autre champ, ou une valeur qui n'est pas un booléen JSON, donne `422`) :

- réservée au rôle `informatique`, contrôlée côté serveur : `403` pour les autres rôles (même pour un jeton inconnu, pour ne pas révéler son existence), `401` pour tout jeton d'API (un jeton ne change ni son mode ni celui d'un autre : il n'ouvre que `/v1`), `404` pour un jeton inconnu, `409` pour un jeton révoqué ;
- un changement est tracé dans le journal (`jeton_api_mode_modifie` : nom du jeton, ancien et nouveau mode ; jamais le jeton ni son empreinte) ; renvoyer le mode actuel ne change rien et n'écrit rien au journal ;
- elle ne fait pas partie de `/v1` (exclusion `acces-machine` de `docs/api/couverture-v1.yml`) : le contrat `/v1` ne change pas. Le connecteur GLPI n'est pas concerné (il n'utilise pas de jeton). Bonne pratique d'un outil ou d'un assistant : lire `GET /v1/referentiels/{type}` et n'envoyer que des `code` qui y figurent.

### Jeton assistant et confirmation humaine (contrat 1.6.0, lot 0c-1)

Un **jeton assistant** sert à un assistant (un modèle de langage, un par profil : RH, informatique) qui agit **pour une personne
connectée**. Il ne fait que **proposer** : toute écriture attend le **clic de cette personne dans Kikan**, sur une carte rendue par
Kikan, et c'est **Kikan qui écrit** au moment du clic. Aucun jeton ne valide jamais, même un jeton qui a tous les droits.

**Usage du jeton** (`usage` dans la liste des jetons et dans `GET /v1/me`) :

- `outil` (défaut) : écrit directement dans ses droits compatibles outil et son périmètre. Les **30 droits réservés à l'assistant** (`applications_ecriture`, `chartes_ecriture`, `comptes_action`, `connecteurs_action`, `correctifs_appareils_ecriture`, `correctifs_creation`, `correctifs_deploiement_ecriture`, `edr_propositions_lecture`, `emails_action`, `entites_action`, `exploitation_action`, `import_action`, `jetons_action`, `materiel_correction`, `materiel_duplication`, `materiel_reforme`, `materiel_suppression`, `parametrage_ecriture`, `parametrage_fusion`, `parametrage_suppression`, `pieces_jointes_tickets_suppression`, `postes_code_ecriture`, `postes_validation`, `remises_ecriture`, `revues_action`, `rgpd_action`, `salaries_suppression`, `tickets_edition`, `tickets_securite_ecriture`, `tickets_suivi_ecriture`) sont **refusés à la création** d'un jeton outil (`422`) et **retirés des droits effectifs à l'usage** (`403` uniforme, y compris sur `GET /v1/me`). Un jeton outil créé avant ce durcissement qui détiendrait encore l'un de ces droits reste lisible sans erreur dans la liste des jetons (`GET /integrations/tokens`, `GET /v1/jetons`), conserve ses droits de lecture et d'écriture compatibles outil, et réactive ces droits sous validation humaine s'il est converti en `assistant` ;
- `assistant` : choisi à la création (`"usage": "assistant", "roles_delegants": ["rh"]` dans `POST /integrations/tokens`) ou par
  passage d'un outil existant (`PUT /integrations/tokens/{token_id}/usage`, corps `{"usage": "assistant", "roles_delegants": [...]}`,
  rôle `informatique`, tracé `jeton_api_usage_modifie`). **Sens unique** : un assistant ne redevient jamais outil (`422`), ses rôles
  ne s'élargissent pas (`409`) : créer un nouveau jeton. **Mode souple interdit** (`422`) : le passage impose le mode strict.
  `roles_delegants` indique quels rôles peuvent confier une conversation au jeton. Les rôles `rh` et `informatique` sont
  sélectionnables. Le rôle `lecture` est aussi sélectionnable dès qu'un droit de lecture complémentaire ou de lecture des
  revues d'accès (`revues_lecture`, `revues_acces_lecture`) est attribué au jeton.

**Délégation de conversation.** La personne connectée confie la conversation au jeton : `POST /delegations` `{"token_id": 12}`
(route interne, **session du navigateur seulement** : cookie de session et en-tête `X-Kikan-Request: 1` ; un jeton présenté en
`Authorization` est refusé `401`, sans en-tête anti-CSRF `403`). Réponse `201 {"id", "delegation": "kdg_...", "expire_le"}` : le
secret n'est montré qu'ici et Kikan n'en garde que l'empreinte. Durée : **30 minutes au plus** par défaut (réglable de 5 à 240 minutes), jamais au-delà de la session ; la
délégation cesse à la déconnexion, à la révocation des sessions du compte (changement ou réinitialisation du mot de passe,
compte désactivé, rôle venu de Microsoft 365 ou d'Active Directory modifié), à la révocation du jeton ou par « Mettre fin »
(`POST /delegations/{id}/terminer`, `204`) : dans tous ces cas, ses confirmations en attente sont annulées et leur contenu effacé
**dans la même transaction**, sans attendre leur expiration. Une seule délégation par compte et par jeton est active (une nouvelle
termine la précédente, même pour deux ouvertures simultanées). Un jeton qui n'est pas un assistant utilisable par ce rôle répond
`404`, comme un jeton inconnu ; un compte `demandeur` reçoit le `404` neutre du portail (corps `Not Found`, identique à une route inconnue). Ce n'est pas le jeton de session de la personne (pas de « token passthrough ») et il ne sert à rien sans le jeton.

**Appels `/v1` d'un jeton assistant** : chaque requête porte `Authorization: Bearer kik_...` **et** `X-Kikan-Delegation: kdg_...` ;
sans délégation valide, de ce jeton, `401`. Les **droits effectifs** sont l'intersection des droits du jeton et de ceux du rôle de la
personne (`rh` : `assets_lecture`, `users_lecture`, `users_ecriture`, `referentiels_lecture`, `postes_demande`,
`arrivees_ecriture`, `users_correction`, `besoins_lecture`, `besoins_ecriture`, `besoins_statut`, `depart_ecriture` ; `informatique` : tous) ; le **périmètre effectif** est l'intersection du périmètre du jeton et de celui de la personne, relus à chaque requête.
`GET /v1/me` renvoie ces droits et ce périmètre effectifs.

**Identifiants externes propres à la personne.** Un même jeton assistant sert plusieurs personnes du même rôle, aux périmètres
différents. Ses `id_externe` sont donc rangés dans un espace **propre à chaque personne qui délègue** (source du jeton et compte) :
l'`id_externe` d'un collègue, ou d'un autre système, n'existe pas pour elle. Sans cela, un `id_externe` déjà employé par Alice dans
son entité répondait « Element hors perimetre » à l'assistant de Bob, alors qu'un identifiant inconnu répondait `cree` : Bob
apprenait qu'il existait. Pour retrouver une fiche existante, l'assistant envoie un matricule, un e-mail ou un numéro de série :
dans le périmètre, résultat `lie` ; hors périmètre, le refus d'unicité au texte neutre (`Matricule déjà utilisé`...), déjà commun à
tous les jetons. Les jetons `outil` gardent l'espace de leur source.

**Une source par périmètre (recommandation).** Deux jetons `outil` de la même source partagent le même espace d'`id_externe`,
même avec des périmètres différents : un `id_externe` déjà employé par l'un hors du périmètre de l'autre répond `409` à ce
dernier (« Identifiant externe déjà utilisé » pour un besoin, refus d'unicité pour un salarié ou un matériel), ce qui lui apprend
que l'identifiant existe ailleurs. Donnez donc une **source distincte à chaque jeton dont le périmètre est limité** (par exemple
`sirh-nord` et `sirh-sud` plutôt que `sirh` pour les deux) ; réservez une source partagée aux jetons de même périmètre. Ce
comportement est connu et non corrigé dans le code (relectures de sécurité des lots 0d-1 et 0d-2).

**Écritures.** Un jeton assistant n'écrit jamais directement : sans simulation, `403` avec un `detail` qui commence par
`confirmation_requise`. Seules huit écritures sont **confirmables**, une à la fois : `PUT /v1/users/{id_externe}`,
`PUT /v1/assets/{id_externe}`, depuis le contrat 1.8.0 `POST /v1/arrivees` et `PATCH /v1/users/{id_externe}`, depuis le contrat
1.9.0 `POST /v1/besoins` et `POST /v1/besoins/{besoin_id}/statut`, depuis le contrat 1.10.0 `POST /v1/users/{id_externe}/depart`
et `POST /v1/users/{id_externe}/depart/cloture`, avec `?dry_run=true`. Les lots (`_batch`), les écritures de tickets et toute route `/v1` future sont
refusés (`403 confirmation_requise`) tant qu'ils ne sont pas confirmables ; le même refus est répété dans le code des écritures
(défense en profondeur). Exception : `POST /v1/referentiels/postes/demandes` reste permis, car c'est déjà une demande que
l'informatique valide : elle est enregistrée **au nom de la personne qui délègue** (et du jeton), cette personne ne peut donc pas la
valider elle-même (`403`, même pour un compte informatique), et seul son assistant la relit
(`GET /v1/referentiels/postes/demandes/{id}` : `404` pour la demande d'un collègue, comme pour une demande inconnue). Le journal
trace la personne et la délégation (`poste_demande`, « pour alice, delegation 12 »). Au plus **10 demandes en attente par défaut** (plafond réglable de 1 à 50 dans *Paramétrage > Postes* ou `PUT /v1/parametres/postes/reglages`) par
personne (y compris par son assistant), ou par jeton outil : au-delà, `429` au texte neutre. La personne peut retirer une
demande en attente, y compris celle de son assistant (bouton *Annuler ma demande* dans Kikan, `POST /postes/demandes/{id}/annuler`
de l'API interne) : elle passe au statut `annulee` et ne compte plus dans le plafond.

La simulation d'un résultat `cree`, `modifie` ou `lie` renvoie, en plus du résultat habituel, un objet `confirmation` :

```json
{"id_externe": "rh-0412", "resultat": "cree", "id": null,
 "confirmation": {"id": "8f2c...", "statut": "en_attente", "operation": "users.creer",
                  "empreinte": "3f9a1c42...d815", "expire_le": "2026-11-29T13:07:11",
                  "recapitulatif": [{"champ": "nom", "libelle": "Nom", "valeur": "FICTIF"}, "..."]}}
```

- `operation` : `users.creer`, `users.completer`, `users.lier`, `assets.creer`, `assets.modifier` ou `assets.lier` (`lier` :
  fiche existante retrouvée par matricule, e-mail ou numéro de série et rattachée à l'`id_externe` ; un matériel lié n'est pas
  modifié, une fiche salarié liée voit seulement ses champs vides complétés, jamais une valeur déjà renseignée écrasée). La carte
  de la personne montre cet effet réel : la valeur de chaque champ après le clic, et à part les valeurs proposées qui ne seront
  pas écrites ;
- **contenu normalisé avant tout** : espaces, tabulations et sauts de ligne réduits à un espace, bordures retirées ; un caractère
  invisible ou de contrôle (catégories Unicode C : contrôle C0 et C1, format comme les marques bidirectionnelles U+202A-U+202E et
  U+2066-U+2069, espace sans chasse, U+FEFF, usage privé) est **refusé** (`resultat` `refuse`, `message` « Caracteres invisibles ou
  de controle refuses : champ ») ; `service`, `type`, `code_poste`, `marque` et `modele` prennent la graphie du référentiel (code du
  poste, par exemple). L'empreinte, le contenu stocké, le récapitulatif de l'assistant et la carte portent ce contenu normalisé :
  la personne voit exactement ce que Kikan écrira, sans texte qui s'affiche autrement qu'il n'est écrit ;
- `empreinte` : SHA-256 du JSON canonique de l'opération, de sa cible (`id_externe`), du contenu normalisé et de la version du
  contrat ; la personne valide exactement ce contenu ;
- **5 minutes** par défaut (réglable de 1 à 60 minutes) pour cliquer ; une nouvelle simulation du même élément (même cible) dans la même conversation **remplace** la
  précédente (annulée, motif `remplacee`), quelle que soit la route : un `PUT` puis un `PATCH` de la même fiche ne s'empilent pas ;
- un résultat `inchange`, `conflit` ou `refuse` ne crée aucune confirmation ;
- au plus **20 confirmations en attente** par personne (donc par délégation) : au-delà, `429` au texte neutre ; corriger une
  confirmation en attente (même cible) reste possible.

L'assistant dit à la personne de valider la carte dans Kikan, puis relit `GET /v1/confirmations/{id}` (même jeton, même délégation ;
sinon `404`) : `statut` vaut `en_attente`, `validee` (avec `resultat` et `reference`, l'identifiant Kikan de l'élément écrit),
`refusee` (décision de la personne), `expiree` ou `annulee` (`motif` : `remplacee`, `delegation_terminee`, `session_fermee`,
`empreinte_differente`, `droit_retire`, `perimetre_retire`, `situation_modifiee`). Il n'apprend jamais qui a cliqué ni si la
personne a signalé l'action. Une reprise après coupure relit ce statut (même `reference`) : jamais de seconde écriture.

Un exemple de ce cycle, à adapter, est dans [`scripts/exemple_assistant.py`](../scripts/exemple_assistant.py) (voir le [guide](GUIDE-ASSISTANT-IA.md#exemple-de-connecteur-à-adapter)).

**Le clic** (routes internes de la personne, utilisées par l'interface de 0c-2 ; **session du navigateur seulement**, lectures
comprises : cookie de session, tout en-tête `Authorization` est refusé `401`, y compris le jeton de session de la personne) :

| Route | Rôle | Réponses |
|---|---|---|
| `GET /confirmations` | Liste « A valider » : ses propres confirmations en attente (opération, entité, assistant, heures ; **aucune donnée du salarié**) | `200` |
| `GET /confirmations/compteur` | Badge et entrée du menu : `{"en_attente": n, "delegations_actives": n, "assistants_disponibles": n}` (l'entrée « À valider » reste visible dès qu'un des trois est non nul) | `200` |
| `GET /confirmations/durees` | Durées actives de confirmation et de délégation affichées sur l'écran « À valider » : `{"confirmation_validite_min": n, "delegation_duree_max_min": n}` | `200` |
| `GET /delegations/assistants` | Ses assistants disponibles pour son rôle (rh, informatique, lecture) : `[{"id", "nom"}]`, **rien d'autre** (ni droits, ni entités, ni échéance) ; jetons révoqués, expirés ou désactivés absents. Un compte `demandeur` reçoit le `404` neutre du portail (corps `Not Found`, identique à une route inconnue) | `200`, `401`, `404` |
| `GET /delegations` | Ses délégations en cours : `[{"id", "assistant": {"id", "nom"}, "expire_le"}]`, **jamais le code** (seule l'empreinte est stockée) ; jamais celles d'un autre compte. Un compte `demandeur` reçoit le `404` neutre du portail (corps `Not Found`, identique à une route inconnue) | `200`, `401`, `404` |
| `GET /delegations/terminees` | Ses délégations finies depuis le délai de relecture configuré (10 minutes par défaut, réglable de 1 à 60 minutes), la plus récente d'abord : `[{"id", "assistant": {"id", "nom"}, "motif", "fin_le"}]`, **jamais le code**. `motif` : `terminee` (la personne a mis fin), `expiree` (heure de fin atteinte), `coupee` (Kikan : session fermée, compte désactivé, sessions révoquées, jeton révoqué) ; une délégation remplacée par une nouvelle du même assistant n'y figure pas. Sert à redire « La délégation a pris fin » après un rechargement. Jamais celles d'un autre compte ; un compte `demandeur` reçoit le `404` neutre du portail | `200`, `401`, `404` |
| `GET /confirmations/{id}` | Carte : récapitulatif **stocké par Kikan** (tous les champs, valeurs actuelles `avant` pour une modification ou une liaison, `id_externe` actuel lu dans le lien réel), empreinte complète et courte, assistant, heures ; hors attente, sans le détail des champs | `200`, `404` |
| `POST /confirmations/{id}/valider` | Clic, corps `{"empreinte": "<empreinte affichée>"}` ; renvoie le reçu (`reference`, `valide_par`, `valide_le`) | `200`, `401`, `403`, `404`, `409`, `410` |
| `POST /confirmations/{id}/refuser` | Refus sans motif saisi ; `{"signaler": true}` = « Je n'ai pas demandé cette action » : alerte par e-mail à l'informatique | `200`, `403`, `404`, `409`, `410` |

Au clic, Kikan verrouille la ligne (`SELECT ... FOR UPDATE`, usage unique) puis relit tout : compte = délégant (sinon `404`,
identique à un identifiant inconnu, quel que soit le rôle, même informatique), même session (`jti`), délégation active,
non expirée (`410`), non consommée (`409`), empreinte envoyée et recalculée identiques à celle stockée, droits du jeton et du rôle
**maintenant** (`403` si retirés), puis exécute l'opération stockée en mode strict dans le périmètre commun **maintenant** (`404`
hors périmètre) ; si le résultat n'est pas celui affiché (un matricule pris entre-temps, par exemple), rien n'est écrit (`409`).
Sauf `409` « déjà traitée » et `410` sur une confirmation déjà expirée, chaque refus **annule** la confirmation (motif ci-dessus) :
l'assistant doit la préparer à nouveau. Un second clic simultané attend le verrou puis reçoit `409` : une seule écriture.

**Interface (lot 0c-2).** Page `/confirmations/{id}` : carte rendue par Kikan (cadre bleu, bandeau « Recapitulatif Kikan »), tous
les champs, tableau avant / après pour une modification, bouton dont le libellé dit l'effet (« Valider et creer le salarie »), compte
à rebours, verrou du double clic côté navigateur en plus du verrou du serveur, refus avec la case « Je n'ai pas demande cette
action », reçu après validation ; une demande traitée n'affiche que l'opération, l'assistant, l'heure, le numéro et l'empreinte
courte. Pour un autre compte ou un identifiant inconnu, la même page « Page introuvable ». Liste `/a-valider` et entrée de menu
avec compteur (`GET /confirmations/compteur`), visible seulement avec une demande en attente ou une délégation active. Journal
d'audit : colonne et filtre *Confirme par*. Paramétrage, Intégrations : usage *Outil* / *Assistant* et rôles délégants
(`POST /integrations/tokens`, `PUT /integrations/tokens/{id}/usage`). Un message d'assistant affiché dans Kikan sera toujours du
texte brut : il ne peut ni dessiner la carte ni un bouton. Voir [GUIDE-UTILISATEUR.md](GUIDE-UTILISATEUR.md#510-valider-une-action-préparée-par-un-assistant-rh-et-informatique).

**Journal d'audit occupé.** La validation d'une carte et l'ouverture d'une délégation écrivent leur trace avec l'action :
journal occupé, elles répondent `503` (`journal_occupe`, avec `Retry-After`), rien n'est enregistré et la carte reste à valider.
Les écritures de la fiche et des appareils d'un correctif aboutissent même journal occupé : leur trace est mise en file avec l'écriture, puis versée au journal.

La correction de l'entité, de l'e-mail ou du matricule d'une fiche par `/v1` suit la même règle : journal occupé, `503` `journal_occupe` et la fiche est inchangée.
Les imports par jeton d'outil (`PUT /v1/assets/{id_externe}`, `PUT /v1/users/{id_externe}` et les lots `_batch`) écrivent aussi leur trace avec les données : journal occupé plus de 2 secondes, `503` et rien n'est écrit. Le connecteur renvoie alors le même envoi : la clé `id_externe` évite tout doublon.
La création d'un ticket et l'effacement d'une suspicion par `PUT /v1/tickets/{id_externe}` aboutissent même journal occupé : leur trace est posée en file dans la transaction du ticket puis versée une seule fois.
La proposition, le refus, le signalement, la fin d'une délégation et les essais d'un service externe aboutissent : leur trace
rejoint le journal environ une seconde après (détail dans SECURITY.md).

**Journal d'audit à deux identités.** Nouvelle colonne `confirme_par` : le compte qui a cliqué, rempli **uniquement par Kikan**
depuis la session ; `actor` reste `api:<nom du jeton>`. Le `detail` de chaque trace d'écriture d'un jeton (acteur `api` ou `api:<nom>`, clic et tâche lancée par le clic compris) se termine par `jeton=<id>`, l'identifiant du jeton ; une valeur `jeton=` située ailleurs dans le `detail` n'en tient pas lieu. Événements : `confirmation_creee`, `api_users_import` ou
`api_assets_import`, `api_arrivees_import`, `api_corrections_import`, `api_besoins_import`, et pour un statut de besoin
`api_besoin_statut`, un départ `api_depart`, une clôture `api_depart_cloture` (mêmes actions que les routes directes) (avec `confirme_par`), `confirmation_validee`, `confirmation_refusee`, `confirmation_signalee`,
`confirmation_expiree`, `confirmation_annulee`, `confirmation_acces_refuse`, `delegation_creee`, `delegation_terminee`. Le détail
ne contient que l'opération, l'empreinte courte, la référence et des comptes, jamais une valeur saisie ni un nom de salarié.
`GET /audit` accepte `confirme_par=<compte>` et `confirmees=true` (seulement les lignes confirmées). Un champ `confirme_par`
envoyé par une brique dans un corps `/v1` est refusé (`422`).

**Données (RGPD).** Le contenu d'une confirmation (identité du futur salarié, par exemple) **et sa cible** (`id_externe`, qui
peut être nominatif) n'existent que tant qu'elle est en attente : ils sont **effacés** à la validation, au refus, à l'annulation
(fin de délégation, déconnexion, révocation comprises) et à l'expiration (planificateur toutes les 5 minutes, et à la lecture) ;
la ligne restante (opération, empreinte, statut, référence, comptes) est supprimée après la conservation technique configurée (**24 heures** par défaut, réglable de 1 à 168 heures) suivant sa création, les
délégations après cette même durée suivant leur expiration (sans jamais purger une ligne encore valide ou encore lisible dans le délai de relecture). Le journal d'audit et le journal d'accès du conteneur API n'enregistrent, pour
`/v1`, que le **gabarit de la route** (`PUT /v1/users/{id_externe}`), jamais le chemin réel ni la chaîne de requête ; le journal
d'accès de Nginx, lui, garde le chemin complet (voir SECURITY.md, « Journaux d'accès »). La purge RGPD d'un salarié n'a rien à effacer ici. La suppression
d'un compte ou d'un jeton supprime ses délégations et confirmations.

### Arrivée et correction d'un salarié (contrat 1.8.0, lot 0d-1)

**Arrivée** (`POST /v1/arrivees`, droit `arrivees_ecriture`) : une seule opération crée la fiche et ses besoins de matériel souhaités.

```json
{"id_externe": "SIRH-2026-118", "nom": "Martin", "prenom": "Camille", "date_arrivee": "2026-12-14",
 "entite_code": "NORD", "service": "Comptabilité", "code_poste": "COMPTABLE", "matricule": "00118",
 "besoins": [{"categorie": "PC portable", "gamme": "Pro"}, {"categorie": "Smartphone", "quantite": 1}]}
```

- `nom`, `prenom`, `date_arrivee` obligatoires. Une date future donne le statut `prevu`, aujourd'hui ou passée `actif`. `acronyme` (3 lettres) est facultatif : par défaut, l'initiale du prénom et deux lettres du nom.
- `besoins` (20 au plus) : `categorie` lue dans `GET /v1/referentiels/categories-besoin`, `gamme` parmi celles de la catégorie, `quantite` de 1 à 20, `commentaire` (200 caractères, sans donnée personnelle), `date_souhaitee` (par défaut la date d'arrivée). Une catégorie ou une gamme hors liste refuse **toute** l'arrivée (`422`), rien n'est écrit. Les besoins créés sont en `demande`, l'informatique les traite comme ceux de l'interface.
- **Reprise** : renvoyer le même `id_externe` répond `resultat: inchange` avec l'identifiant de la fiche, sans rien écrire (aucun besoin en double).
- **Personne déjà connue** : une arrivée ne lie jamais une fiche existante. Matricule ou e-mail déjà pris : `409` (« Matricule déjà utilisé », même message que la fiche soit dans le périmètre ou non). Même nom et même prénom dans le périmètre : `409`, sauf `homonyme: "creer"` (seconde fiche). Un homonyme hors du périmètre est ignoré (son existence n'est pas révélée). Pour lier une fiche existante : `PUT /v1/users/{id_externe}`.
- Entité : obligatoire pour un jeton limité à des entités ; inconnue ou hors périmètre, `403` avec le même message. Mode strict : un `service` ou un `code_poste` hors référentiel donne `422`.

**Correction explicite** (`PATCH /v1/users/{id_externe}`, droit `users_correction`) : chaque champ **envoyé** remplace la valeur de la fiche, même déjà renseignée ; `null` efface un champ facultatif ; un champ absent n'est pas touché. `PUT /v1/users/{id_externe}` reste inchangé : il ne fait que compléter les champs vides. Champs : `nom`, `prenom` (jamais vides), `matricule`, `email`, `service`, `entite_code`, `code_poste`, `date_arrivee`, `acronyme`, `statut`. Le statut ne passe qu'entre `prevu` et `actif` : un salarié en départ ou sorti n'est jamais réactivé ici (`409`), le départ suit son propre parcours. L'**e-mail et le matricule d'un salarié rattaché à un compte Kikan** (connexion Microsoft 365, LDAP ou portail, qui retrouvent la fiche par ces valeurs) ne se changent pas par l'API (`409`) : à faire dans l'interface. `acronyme` ne peut pas être `null`. Réponse : `resultat` (`modifie` ou `inchange`) et `champs`, les **noms** des champs qui changent (jamais leurs valeurs, de même dans le journal d'audit).

**Droits séparés** : `arrivees_ecriture` n'ouvre ni la correction ni la complétion ; `users_ecriture` (compléter) n'ouvre pas la correction, qui peut écraser une valeur. Un jeton existant ne gagne aucun pouvoir : les deux droits sont à cocher explicitement (Paramétrage > Intégrations). Pour un jeton assistant, ils font partie des droits des rôles `rh` et `informatique`.

**Jeton assistant** : `POST /v1/arrivees?dry_run=true` et `PATCH /v1/users/{id_externe}?dry_run=true` renvoient une `confirmation` (opérations `arrivees.creer` et `corrections.salarie`). La carte montre aussi les valeurs calculées par Kikan (acronyme par défaut, statut à la création, date souhaitée par défaut de chaque besoin) et une ligne par besoin (« Besoin 1 : PC portable, gamme Pro, quantité 1, souhaité le 2026-12-14 ») ; pour une correction, la valeur actuelle et la nouvelle valeur de chaque champ. Kikan écrit au clic, avec la même fonction que la route, après avoir relu sous verrou la situation de la simulation : si la fiche a changé entre-temps (n'importe quelle valeur montrée sur la carte, même un champ que la correction ne touche pas), si le statut à la création n'est plus celui de la carte (minuit passé, compté au jour de l'organisation) ou si un matricule ou un e-mail a été pris, rien n'est écrit (`annulee`, `situation_modifiee`) : demander à l'assistant de préparer à nouveau.

### Besoins de matériel (contrat 1.9.0, lot 0d-2)

**Lecture** (`GET /v1/besoins`, droit `besoins_lecture`) : besoins des salariés du périmètre, par identifiant croissant (500 par page
au plus). Filtres : `statut` (`demande`, `en_preparation`, `satisfait`, `annule`, ou `ouverts` = `demande` et `en_preparation`) et
`salarie_id_externe` (un salarié inconnu ou hors périmètre répond `404`, comme un salarié inexistant). Chaque besoin donne son
identifiant Kikan `id`, son `id_externe` pour ce jeton (`null` s'il a été saisi dans l'interface ou par un autre système),
`salarie_id_externe` (`null` si le salarié n'est pas lié pour ce jeton), `entite_code`, `categorie`, `gamme`, `quantite`,
`commentaire`, `date_souhaitee`, `statut`, `cree_le`, `maj_le`. Ni nom de salarié, ni identifiant interne du salarié, ni nom de
compte (auteur, personne qui a traité), ni remise : `GET /v1/users/{id_externe}` donne la fiche à qui a `users_lecture`, et
`PUT /v1/users/{id_externe}` lie une fiche par son matricule ou son e-mail. Le `commentaire` est une précision sur le matériel :
par consigne de saisie, il ne contient aucune donnée personnelle (ni nom, ni santé, ni situation personnelle).

**Déclaration** (`POST /v1/besoins`, droit `besoins_ecriture`) : un besoin seul pour un salarié du périmètre ; une arrivée avec ses
besoins passe par `POST /v1/arrivees`.

```json
{"id_externe": "SIRH-B-2026-0412", "salarie_id_externe": "SIRH-2026-118", "categorie": "PC portable", "gamme": "Pro",
 "quantite": 1, "date_souhaitee": "2026-12-14", "commentaire": "Clavier numérique"}
```

- `categorie` lue dans `GET /v1/referentiels/categories-besoin`, `gamme` parmi le champ `gammes` de la catégorie : hors liste, `422`,
  rien n'est écrit (un besoin ne crée jamais de valeur de liste, quel que soit le mode du jeton). `date_souhaitee` : par défaut la date
  d'arrivée du salarié. Le besoin est créé en `demande`.
- **Reprise** : renvoyer le même `id_externe` répond `inchange` avec l'identifiant du besoin, sans rien écrire ; un `id_externe` déjà
  utilisé pour un besoin hors du périmètre répond `409`, sans détail.
- Comme dans l'interface, aucun contrôle sur le statut du salarié (un besoin peut être déclaré pour un salarié en départ).

**Statut** (`POST /v1/besoins/{besoin_id}/statut`, droit `besoins_statut`, `{"statut": "en_preparation"}`), `besoin_id` = `id`
Kikan du besoin :

| Qui | Transitions permises |
|---|---|
| Jeton outil | celles de l'informatique : `demande` <-> `en_preparation`, et `annule` depuis l'un ou l'autre |
| Jeton assistant | celles du **rôle de la personne qui délègue**, relu au clic : informatique comme ci-dessus ; `rh` : seulement `annule`, et seulement pour un besoin encore en `demande` |

`satisfait` ne résulte que d'une remise : demandé ici, `409`. Un besoin clos (`satisfait`, `annule`) ne change plus ; demander le
statut actuel répond aussi `409`. **Mêmes codes qu'à l'écran Besoins** : un refus lié au **rôle** de la personne (un RH qui demande
autre chose qu'une annulation) répond `403`, un refus lié à l'**état** du besoin (`satisfait`, clos, déjà ce statut, déjà pris en
charge pour un RH) `409`. Besoin inexistant ou d'un salarié hors périmètre : `404`, même message. Au clic d'une confirmation, un
refus lié au rôle (rôle de la personne changé depuis la simulation) donne `403` `droit_retire`. Réponse :
`statut`, `statut_precedent`. Une écriture de statut n'a pas d'`id_externe` : avant de la rejouer, relire le besoin.

**Droits séparés** : `besoins_lecture`, `besoins_ecriture` et `besoins_statut` n'ouvrent qu'eux-mêmes. Un jeton existant ne gagne
rien : ils se cochent dans Paramétrage > Intégrations. Pour un jeton assistant, ils font partie des droits des rôles `rh` (qui lit
les besoins de son périmètre, comme à l'écran depuis #266) et `informatique`.

**Jeton assistant** : `POST /v1/besoins?dry_run=true`, `PUT /v1/besoins/{besoin_id}?dry_run=true` (contrat 1.84.0, opération `besoins_correction.besoin` ; réservé aux jetons assistants, `403` pour un jeton outil) et `POST /v1/besoins/{besoin_id}/statut?dry_run=true` renvoient une
`confirmation` (opérations `besoins.creer`, `besoins_correction.besoin` et `statuts.besoin`). Pour une correction, la réponse reste minimale (`simulation`, `resultat`, `id`, `statut`, `champs`, `confirmation`), la carte montre le salarié et l'avant/après de chaque champ réellement modifié, et l'empreinte couvre tous les champs du besoin au clic. La carte, rendue par Kikan pour la personne, nomme d'abord le
salarié (relu dans son périmètre ; jamais renvoyé à l'assistant), puis, pour un statut, le besoin visé et son statut de départ
(dans la confirmation et son empreinte). Comme pour l'arrivée, la situation vue à la simulation (fiche que désigne
`salarie_id_externe`, statut de départ) est revue au clic sous verrou : si elle a changé, rien n'est écrit. Kikan
écrit au clic, avec la même fonction que la route et les règles du rôle de la personne ; si la situation a changé entre-temps (besoin
pris en charge par l'informatique avant qu'un RH ne l'annule, par exemple), rien n'est écrit (`annulee`, `situation_modifiee`).

**Purge RGPD** : la purge d'un salarié supprime ses besoins et leurs identifiants externes (l'`id_externe` redevient libre).

### Départ d'un salarié (contrat 1.10.0, lot 0d-3)

Le salarié est désigné par son `id_externe` ; inconnu ou hors périmètre : `404`, même message. Les règles sont celles de l'écran
Sorties (une seule fonction, `depart_service`, appelée par l'interface et par `/v1`).

**Déclaration** (`POST /v1/users/{id_externe}/depart`, droit `depart_ecriture`, `{"date_sortie": "2026-12-31"}`) : le salarié passe
`en_depart`. Renvoyer la même date répond `inchange`, rien n'est écrit ; une autre date **corrige** la date de sortie d'un départ en
cours. Un salarié déjà `sorti` ne repart pas : `409`. Réponse : `resultat`, `statut`, `statut_precedent`, `date_sortie`,
`nb_materiels_detenus` (ni nom, ni identifiant interne du salarié).

**Matériel détenu** (`GET /v1/users/{id_externe}/materiel-detenu`, droit `assets_lecture`, comme la lecture du matériel) : matériel
encore affecté, par identifiant croissant : `id`, `id_externe` du matériel pour ce jeton (`null` s'il n'est pas lié), `type`,
`marque`, `modele`, `numero_serie`, `identifiant_interne`. C'est la liste que l'écran affiche et que la clôture contrôle.

**Parcours** (`GET /v1/users/{id_externe}/parcours-depart`, droit `users_lecture`, comme le parcours d'arrivée) : `statut`,
`date_sortie`, cinq étapes (`depart`, `materiel`, `restitution`, `acces`, `sorti` ; état `fait`, `courante`, `a_venir`,
`sans_objet` ; `retard_jours` pour une restitution en retard), `etape_courante`, `prochaine_action` (`etape`, `qui`, `texte`),
`nb_materiels_detenus`, `acces_restants`, `reserves` (salarié sorti : accès à retirer, matériel non restitué) et les 12 derniers
événements du `journal`. Par minimisation, ni l'étape « purge RGPD possible » ni les motifs de non-restitution, réservés à l'écran
de l'informatique, ni le nom du salarié.

**Restitution** : elle reste signée par le salarié sur la tablette, avec un témoin connecté (exclusion `signature-humaine`) ; la
dernière restitution, ou le dernier constat de non-restitution, clôture le départ tout seul.

**Clôture** (`POST /v1/users/{id_externe}/depart/cloture`, droit `depart_ecriture`, sans corps) : pour un départ sans matériel, ou
dont tout le matériel a été traité, le salarié passe `sorti`, **sans retour possible**, et son accès à Kikan est coupé.

| Qui | Déclaration | Clôture |
|---|---|---|
| Jeton outil | oui | **non** : `403` (geste humain), même en simulation |
| Jeton assistant | règles du rôle de la personne (`rh` ou `informatique`), sous confirmation | idem, sous confirmation |
| Écran (rôles `rh`, `informatique`) | oui | oui |

Refus liés à l'**état** (`409`) : salarié pas `en_depart`, matériel encore affecté (« il reste N matériel(s) affecté(s) »).

**Jeton assistant** : `?dry_run=true` sur l'une ou l'autre écriture renvoie une `confirmation` (opérations `departs.declarer` et
`clotures.depart`). La carte nomme d'abord le salarié (relu par Kikan dans le périmètre de la personne, jamais renvoyé à
l'assistant), puis le statut et la date de sortie actuels et la nouvelle date (déclaration), ou la date de sortie et le nouveau statut
`sorti` (clôture). La situation vue à la simulation (fiche désignée, statut, date de sortie) est revue au clic sous verrou : un départ
corrigé, déclaré ou clôturé entre-temps, ou du matériel remis avant le clic d'une clôture, et rien n'est écrit (`annulee`,
`situation_modifiee`). Le départ est un objet métier distinct de la fiche : une nouvelle simulation de départ ou de clôture remplace
la précédente du même salarié, mais pas une correction de sa fiche en attente.

**Droit** : `depart_ecriture` n'ouvre que la déclaration et la clôture. Un jeton existant ne gagne rien : la case se coche dans
Paramétrage > Intégrations. Pour un jeton assistant, il fait partie des droits des rôles `rh` et `informatique`.

**Purge RGPD** : une fiche purgée répond `404` sur les quatre routes (son `id_externe` est supprimé avec elle).

### Remise et restitution hors signature (contrat 1.11.0, lot 0d-4)

Une remise est désignée par son identifiant Kikan (`id`) ; inexistante ou d'un salarié hors périmètre : `404`, même message. Les
règles sont celles de l'écran Remises (une seule fonction, `remise_service`, appelée par l'interface et par `/v1`). La signature du
salarié sur la tablette, le témoin connecté, la restitution signée et l'échange restent dans Kikan (exclusion `signature-humaine`).

**Lecture** (`GET /v1/remises`, `GET /v1/remises/{remise_id}`, droit `remises_lecture`) : `id`, `id_externe` de la remise pour ce
jeton (`null` si elle a été créée ailleurs), `salarie_id_externe` (jamais le nom ni l'identifiant interne du salarié),
`entite_code`, `type` (`remise` ou `echange`), `statut` (`en_cours`, `restitue`), `signee`, `date_remise`, `date_signature`,
`date_restitution`, `charte_jointe`, `materiels` (`id`, `id_externe`, `type`, `marque`, `modele`, `numero_serie`,
`identifiant_interne`, `etat` au titre de cette remise : `detenu`, `rendu` ou `non_restitue`), `besoins_soldes` et `documents`
disponibles. Filtres : `salarie_id_externe` (`404` s'il est inconnu ou hors périmètre), `materiel_id` (le détenteur d'un matériel :
la remise où il est `detenu`), `statut`. Ni motif de non-restitution, ni notes du matériel (réservés à l'écran de l'informatique).

**Document scellé** (`GET /v1/remises/{remise_id}/document?type=remise|restitution|echange`, droit `documents_lecture`) : le PDF tel
qu'il a été signé, contrôlé par son empreinte (`500` si le stockage a été altéré). Droit **distinct** de la lecture des remises : le
PDF porte le nom et la signature du salarié. Nom de fichier neutre (`remise_42.pdf`), `Cache-Control: no-store`,
`X-Content-Type-Options: nosniff` ; chaque lecture est tracée (`api_remise_document`, cible `remises/{id}`, adresse IP ; pour un
jeton assistant, le compte qui a délégué la conversation et le numéro de la délégation).

**Création d'une remise à signer** (`POST /v1/remises`, droit `remises_ecriture`) :
`{"id_externe": "...", "salarie_id_externe": "...", "materiel_ids": [12], "besoin_ids": [7]}`. Le matériel (identifiants Kikan, en
stock, du périmètre) passe `affecte`, les besoins désignés passent `satisfait`, la charte qui s'applique à l'entité du salarié est
jointe d'office. La remise attend la signature du salarié dans Kikan (`signee: false`). Idempotente par `id_externe` : la renvoyer
répond `inchange`, avec l'état réel de la remise déjà enregistrée (`signee: true` si le salarié l'a signée depuis). Refus : salarié `sorti`, matériel déjà affecté, réformé ou non restitué, besoin déjà clos (`409`) ; salarié ou
matériel inconnu ou hors périmètre (`404`) ; besoin inconnu ou d'un autre salarié (`422`, `400` à l'écran).

**Constat de non-restitution** (`POST /v1/remises/{remise_id}/non-restitution`, droit `remises_ecriture`) :
`{"materiel_ids": [12], "motif": "perte"}` (motifs : `perte`, `vol`, `refus_de_restituer`, `salarie_injoignable`, `autre`). Salarié en départ seulement
(`409` sinon) ; matériel encore détenu au titre de cette remise (`409` sinon). Le matériel passe `non_restitue`, **définitivement** ;
si le salarié ne détient plus rien, son départ se clôture (`cloture_du_depart: true`, salarié `sorti`, accès coupé).

| Qui | Lecture des remises | PDF scellé | Création, constat |
|---|---|---|---|
| Jeton outil | `remises_lecture` | `documents_lecture` | **non** : `403`, même en simulation |
| Jeton assistant (rôle `informatique`) | oui | oui | sous confirmation |
| Jeton assistant (rôle `rh`) | oui | oui | **non** : `403`, comme à l'écran |
| Écran | tous les rôles | tous les rôles | informatique |

**Jeton assistant** : `?dry_run=true` renvoie une `confirmation` (opérations `remises.creer` et `non_restitutions.constater`). La
carte nomme le salarié, décrit le matériel et les besoins soldés (relus par Kikan dans le périmètre de la personne, jamais renvoyés à
l'assistant) ; pour un constat, elle annonce le motif et si le départ se clôturera. La situation vue à la simulation (statut du
salarié, matériel et son statut, besoins et leur statut, charte ; matériel détenu pour un constat) est revue au clic sous verrou :
matériel remis ailleurs, besoin pris en charge, restitution signée entre-temps, et rien n'est écrit (`annulee`,
`situation_modifiee`). Remplacement par objet métier : une nouvelle simulation de la même remise (même `id_externe`) ou d'un
constat sur la même remise remplace la précédente ; création et constat ont chacun leur espace.

**Droits** : `remises_lecture`, `remises_ecriture` et `documents_lecture` sont nouveaux ; un jeton existant ne gagne rien (cases dans
Paramétrage > Intégrations). Pour un jeton assistant : rôle `informatique`, les trois ; rôle `rh`, la lecture des remises et des
documents (comme à l'écran Remises), jamais `remises_ecriture`.

**Purge RGPD** : les remises d'un salarié purgé disparaissent avec lui (`404`, absentes des listes) ; leur `id_externe` est supprimé.

### Accès applicatifs et report d'échéance (contrat 1.12.0, lot 0d-5)

Les règles sont celles des écrans Accès et Renouvellements : une seule fonction (`acces_service`, `echeance_service`) appelée par
l'interface et par `/v1`, règles pures dans `acces_regles` et `echeance_regles`.

**Catalogue** (`GET /v1/applications`, `GET /v1/applications/{application_id}`, droit `applications_lecture`) : `id`, `nom`,
`description`, `entite_code` (`null` pour le catalogue commun), `actif`. Catalogue commun et applications des entités du
périmètre ; une application d'une autre entité répond `404`, comme une application inexistante.

**Accès d'un salarié** (`GET /v1/users/{id_externe}/applications`, droit `applications_lecture`) : `id` (identifiant Kikan de
l'accès), `application_id`, `application_nom`, `application_active`, `acces` (`false` : enregistré comme refusé ou retiré, la
ligne reste), `note` (niveau, texte libre), `date_maj`. Ni le compte qui a attribué l'accès, ni d'autre donnée du salarié. Chaque
lecture est tracée (`api_acces_lecture`, cible `users/{id}`, adresse IP ; pour un jeton assistant, le compte qui a délégué la
conversation et le numéro de la délégation).

**Accorder ou modifier** (`POST /v1/users/{id_externe}/applications`, droit `applications_ecriture`) :
`{"application_id": 7, "acces": true, "note": "profil standard"}`. Une ligne par salarié et par application : la renvoyer la
modifie (`modifie`, avec `acces_precedent`) ; même accès et même note : `inchange`, rien n'est écrit. **Salarié sorti** : aucun
accès ne lui est accordé (`409`, « Ce salarié est sorti : aucun accès ne peut lui être accordé »), à l'écran Accès comme par
`/v1` ; l'enregistrer comme refusé (`acces: false`) et le retrait restent permis. L'import d'un historique (Import > Accès
applicatifs) n'applique pas cette règle : un salarié déjà sorti peut y arriver avec ses accès, et la revue des accès le signale.
Salarié ou application inconnus ou hors périmètre : `404`. `note` : 200 caractères au plus, espaces et sauts de ligne réduits
(aussi à l'écran) ; un caractère invisible ou de contrôle est refusé (`422`). Ne jamais mettre de mot de passe dans `note`.

**Retirer** (`DELETE /v1/acces-applicatifs/{acces_id}`, droit `applications_ecriture`) : la ligne est supprimée, quel que soit le
statut du salarié (un départ se termine par le retrait de ses accès). Réponse `200` (et non `204`) : `resultat: "supprime"`,
`salarie_id_externe`, `application_id`, `acces` avant le retrait. L'application est relue sous verrou partagé, comme pour
l'attribution : un accès qui pointe vers une application hors du périmètre répond `404`, comme un accès inexistant (aussi à
l'écran). Un accès déjà retiré entre la carte et le clic annule la confirmation avec le motif générique `perimetre_retire`
(élément disparu), rien n'est écrit.

**Report d'échéance** (`POST /v1/assets/{id_externe}/report-echeance`, droit `assets_ecriture`) :
`{"echeance": "2028-01-31", "motif": "matériel en bon état"}`. Plus tard (report) ou plus tôt (avancement) ; ni passée, ni au-delà
de l'échéance maximale réglée (5 ans par défaut, réglable de 12 à 120 mois ; `422`, `400` à l'écran : même règle) ; même échéance ou matériel rendu, réformé ou non restitué : `409`. L'historique
garde l'ancienne échéance, la nouvelle, le motif et l'auteur (`api:<jeton>`) ; le journal d'audit ne garde que les dates, jamais
le motif. Un assistant informatique peut aussi envoyer `echeance: null` avec un `motif` obligatoire pour retirer l'échéance :
la réponse est `202` (`RetraitEcheanceSimuleOut`, sans champ `echeance`, avec `simulation: true`, `resultat: "modifie"`, `id`,
`id_externe`, `echeance_precedente` et `confirmation`), sous carte de validation affichant l'ancienne date, le motif et
« Plus de suivi de renouvellement ». Un report vers une date garde exactement sa réponse `200` (`ReportEcheanceOut`, `echeance`
non nullable). Un champ `echeance` omis ou un motif vide est refusé en `422` ; un jeton outil qui envoie `null` reçoit toujours
`403`.

| Qui | Catalogue, accès en lecture | Accorder, modifier, retirer un accès | Report d'échéance |
|---|---|---|---|
| Jeton outil | `applications_lecture` | **non** : `403`, même en simulation | **non** : `403`, même en simulation |
| Jeton assistant (rôle `informatique`) | oui | sous confirmation | sous confirmation |
| Jeton assistant (rôle `rh`) | oui | sous confirmation, comme à l'écran Accès | **non** : `403` (`assets_ecriture`), comme à l'écran |
| Écran | tous les rôles | rh, informatique | informatique |

**Jeton assistant** : `?dry_run=true` renvoie une `confirmation` (opérations `acces.attribuer`, `retraits_acces.retirer`,
`echeances.reporter`). La carte nomme le salarié et l'application, ou décrit le matériel (relus par Kikan dans le périmètre de la
personne, jamais renvoyés à l'assistant), puis l'accès et le niveau actuels et proposés, ou l'échéance actuelle et la nouvelle. La
situation vue à la simulation (salarié : statut, entité, nom ; application : nom, active, entité ; accès actuel ; matériel : statut,
entité, description, échéance) est revue au clic sous verrou, relue en base : si elle a changé, rien n'est écrit (`annulee`,
`situation_modifiee`). Ordre des verrous : salarié, application (verrou partagé), ligne d'accès ; matériel pour un report.
Remplacement par objet métier : une nouvelle simulation sur le même accès (même salarié, même application), le même retrait ou le
même matériel remplace la précédente ; attribution, retrait et report ont chacun leur espace (un report ne remplace pas une
modification du matériel en attente). Après le clic, `GET /v1/confirmations/{id}` renvoie `resultat` (`cree`, `modifie`, `lie`,
énumération publiée inchangée ; `null` pour un retrait) et le champ facultatif `effet` (contrat `1.12.0`) : ce que Kikan a
écrit, `supprime` compris. Valeurs définies à un seul endroit (`backend/app/resultats.py`), d'où le contrat dérive ces deux
énumérations.

**Droits** : `applications_lecture` et `applications_ecriture` sont nouveaux ; un jeton existant ne gagne rien (cases dans
Paramétrage > Intégrations). `assets_ecriture` existait (matériel) ; pour un jeton outil, il n'ouvre pas le report d'échéance.

**Purge RGPD** : les accès d'un salarié purgé sont supprimés avec lui (`404` ensuite) ; aucun identifiant externe nouveau (un accès
est désigné par son identifiant Kikan).

### Paramétrage, postes, apparence et chartes (contrats 1.13.0 à 1.15.0, lot 1a)

Les routes de paramétrage global sont réservées au rôle **informatique en portée globale** (`403` pour `rh` ou une portée limitée).
Toutes leurs écritures exigent un jeton **assistant** sous confirmation humaine prouvée (0c) : un jeton **outil** reçoit `403`, même avec `?dry_run=true`.

- **Droits dédiés** : `parametrage_lecture`, `parametrage_ecriture`, `parametrage_suppression`, `parametrage_fusion` (partie 1),
  `postes_validation` (accepter ou refuser une demande de poste, jamais sa propre demande), `postes_code_ecriture` (changement de code d'un poste avec mise à jour en cascade des salariés, partie 2), `chartes_lecture` (`rh` et `informatique`, filtré par périmètre) et `chartes_ecriture` (`informatique` dans le périmètre, partie 3).
- **Postes (`/v1/parametres/postes*`)** :
  - `GET /v1/parametres/postes/demandes` (`postes_validation`) : demandes en attente et traitées (jeton assistant délégué par un compte informatique en portée globale, jeton outil refusé `403`) ;
  - `POST /v1/parametres/postes/demandes/{demande_id}/accepter` et `/refuser` (`postes_validation`) : interdit sur sa propre demande à la simulation comme au clic (`403`), notification e-mail au demandeur après validation ;
  - `POST /v1/parametres/postes`, `PUT /v1/parametres/postes/{poste_id}` (`parametrage_ecriture`) : création et modification (libellé, alias, actif) ;
  - `PUT /v1/parametres/postes/{poste_id}/code` (`postes_code_ecriture`) : changement de code avec verrouillage des salariés concernés (`salaries` facultatif en entrée, ensemble et nombre contrôlés sous verrou au clic : `409 situation_modifiee` si modifiés), ancien code conservé en alias ;
  - `POST /v1/parametres/postes/import` (`parametrage_ecriture`) : import CSV en création seulement (`fichier` base64 ou `contenu` texte, jamais les deux ; caractères invisibles `C*` refusés `422` ; carte détaillant les postes à créer et les lignes refusées avec plafond ; empreinte vérifiée entre simulation et clic).
- **Habillage, langue et modèle PDF (`/v1/branding*`, `/v1/parametres/icone`, `/v1/parametres/langue`, `/v1/parametres/pdf*`)** :
  - `GET /v1/branding` et `GET /v1/branding/icone` : accessibles à tout jeton authentifié (empreinte courte et PNG de l'icône, `404` si absente ; `GET /v1/branding` renvoie aussi `langue`, `fr` ou `en`) ;
  - `PUT /v1/parametres/langue` (`parametrage_ecriture`, corps `{"langue": "fr" | "en"}`) : langue de toute l'instance (interface et mails ; les PDF, les chartes, le journal d'audit et les messages de cette API restent en français), sous confirmation prouvée, idempotent (`inchange` si la langue est déjà celle-là), `422` hors liste ;
  - `PUT /v1/parametres/icone` (`parametrage_ecriture`) et `DELETE /v1/parametres/icone` (`parametrage_suppression`) : définition / suppression de l'icône (PNG/JPEG nettoyé en PNG), idempotent si l'image est déjà en place ou absente ;
  - `GET /v1/parametres/pdf`, `GET /v1/parametres/pdf/logo`, `GET /v1/parametres/pdf/apercu?format=png|pdf` (`parametrage_lecture`, portée globale) : réglages texte + `inclure_acces`, logo PNG (`404` si absent) et aperçu factice non signé ;
  - `PUT /v1/parametres/pdf`, `POST /v1/parametres/pdf/logo` (`parametrage_ecriture`) et `DELETE /v1/parametres/pdf/logo` (`parametrage_suppression`) : sous confirmation prouvée avec empreinte d'état (vérifiée au clic).
- **Chartes informatiques (`/v1/chartes*`)** :
  - `GET /v1/chartes` et `GET /v1/chartes/{policy_id}/fichier` (PDF normalisé) : droit `chartes_lecture` (`rh` et `informatique`), filtrées par périmètre (`404` hors périmètre) ; la liste est minimisée (sans le nom du compte déposant) et chaque téléchargement vérifie le SHA-256 et est tracé (`api_charte_lecture`) ;
  - `GET /v1/chartes/{policy_id}/source` (fichier d'origine PDF, Markdown ou DOCX non nettoyé) : réservé au rôle `informatique` via un jeton **assistant** (`403` pour un jeton outil ou le rôle `rh`, qui utilisent `/fichier`) ;
  - `POST /v1/chartes` et `POST /v1/chartes/{policy_id}/archiver` (`chartes_ecriture`, rôle `informatique`, jeton assistant sous confirmation prouvée) : dépôt (PDF, DOCX ou Markdown jusqu'à 10 Mo en base64, normalisé et validé en simulation sans écriture disque ; au plus 3 dépôts en attente simultanés par compte) et archivage ; une charte globale exige la portée globale (`403` en portée limitée), une charte d'entité exige une entité du périmètre (`404` hors périmètre).

### Machines virtuelles (contrat 1.49.0, lot A1)

Les machines virtuelles n'appartiennent à aucune entité : les routes `/v1/vm` exigent un jeton à **portée globale** (`403` sinon), avec `vm_lecture` ou `vm_ecriture`. La lecture (`GET /v1/vm`, `GET /v1/vm/sources`, `GET /v1/vm/reglages`, `GET /v1/vm/{vm_id}`, droit `vm_lecture`, lecture tracée) est ouverte aux jetons outil et aux jetons assistant délégués par un compte `informatique` à portée globale. `PUT /v1/vm/{vm_id}` n'accepte que `note` (2000 caractères au plus, tout autre champ refusé en `422`) ; l'écriture (`PUT` et `POST /v1/vm/import*`) reste réservée aux jetons outil (`403` pour un assistant). La réponse de `PUT` ne porte que `id`, `note` et `simulation`. La suppression d'une machine disparue ou d'une source se fait à l'écran seulement.

**Import (lot A2)** : `POST /v1/vm/import/apercu` puis `POST /v1/vm/import` (droits `vm_ecriture` **et** `vm_lecture`, portée globale). Corps JSON : `fichier` (export VMware `.xlsx`, onglet `vInfo`, ou CSV au modèle Kikan depuis le contrat 1.56.0, en base64, 2 Mo au plus), `source_id` ou `source_nom` (inutiles si la source est reconnue), `complet` (vrai par défaut : les absentes sont marquées disparues), `decisions` (`[{"cle", "choix": "meme" | "nouvelle" | "ignorer", "vm_id"}]`), `confirmer_disparitions`, et pour l'import `attendu` (l'`empreinte` rendue par l'aperçu, `409` sinon). Un jeton auquel manque l'un des deux droits reçoit `403`. Les avertissements sur le matériel restent à l'écran. Une colonne `VM` absente donne un `422` qui la nomme ; les colonnes facultatives absentes sont listées dans `colonnes_absentes`. `GET /v1/vm/reglages` (`vm_lecture`) lit la conservation des disparues ; elle se règle avec les autres durées (`PUT /v1/rgpd/retention`, champ `retention_vm_disparues_mois`, allongement seulement, ou à l'écran RGPD).

### Lectures complémentaires (contrat 1.16.0, lot 1d)

Chaque route exige un droit dédié à sélectionner dans *Paramétrage > Intégrations*. Les jetons outil utilisent leurs
droits explicites et leur périmètre. Pour un assistant, ces droits et ce périmètre sont intersectés avec ceux de la personne
qui délègue. Le rôle `lecture` peut déléguer uniquement les lectures du tableau qui le mentionnent.

| Route | Droit du jeton | Rôles délégants | Données |
|---|---|---|---|
| `GET /v1/materiel/{asset_id}` | `fiche_materiel_lecture` | informatique, RH, lecture | Fiche par identifiant Kikan, lecture tracée |
| `GET /v1/materiel/retours-stock` | `retours_stock_lecture` | informatique, RH, lecture | Identifiants des matériels restitués encore en stock |
| `GET /v1/renouvellements` | `renouvellements_lecture` | informatique | Matériel et échéances, filtre `horizon_mois` de 0 à l'horizon maximal réglé (24 par défaut, réglable de 12 à 60 mois ; horizon par défaut 3 mois, réglable de 1 à 12 mois) |
| `GET /v1/tickets/{reference}/pieces-jointes/{pj_id}` | `pieces_jointes_tickets_lecture` | informatique | Téléchargement tracé, nom neutre, `nosniff`. Ticket sensible exclu |
| `GET /v1/tickets/compteurs` | `compteurs_tickets_lecture` | informatique | Compteurs agrégés du périmètre (calculés par la base en une requête, sans charger les tickets) |
| `GET /v1/stats` | `stats_parc_lecture` | informatique, RH, lecture | Statistiques agrégées du parc |
| `GET /v1/stats/tickets` | `stats_tickets_lecture` | informatique | Statistiques agrégées, filtres `nature` et `criticite` |
| `GET /v1/previsions` | `previsions_lecture` | informatique, RH, lecture | Budget agrégé et volumes de renouvellement ; fenêtre par défaut sans dates réglable (12 mois par défaut), période maximale réglable (60 mois par défaut) |
| `GET /v1/rapports/detentions` | `detentions_lecture` | informatique, RH, lecture | Matériel détenu et nom du détenteur, lecture tracée |
| `POST /v1/recherche` | `recherche_lecture` | informatique, RH, lecture | Matériel, salariés et tickets non sensibles, ces derniers avec `tickets_lecture` |

Statistiques et prévisions acceptent `entite_id`, `du` et `au`. Renouvellements et rapport acceptent `entite_id`.
Un objet ou une entité inconnue ou hors périmètre donne la même réponse `404`. Un droit manquant ou un rôle insuffisant
donne `403`. Une valeur invalide donne `422`.

La fiche, les retours en stock et les statistiques du parc réservent les dates individuelles et la ventilation par service
aux assistants informatique et RH. Les notes libres, le poste, le matricule et les dates nominatives sont exclus de ces
lectures complémentaires. Le renouvellement omet le détenteur et l'historique de report. Le rapport exige que le détenteur
et le matériel soient tous deux dans le périmètre. Les agrégats sont renvoyés en JSON.

Envoyer `{"q": "exemple fictif", "limit": 5}` dans le corps de la recherche. Le terme contient 2 à 80 caractères.
`limit` est le maximum par catégorie (de 1 à 10). Il s'agit d'une lecture pour les deux types de jeton. Le terme ne figure
ni dans l'adresse, ni dans l'audit, ni dans la réponse de validation. Les fichiers sont renvoyés avec
`Content-Type: application/octet-stream` et `Cache-Control: no-store`.

### Lectures de données personnelles tracées (contrats 1.65.0 à 1.67.0)

`GET /v1/users`, `GET /v1/users/{id_externe}`, `.../arrivee`, `.../materiel-detenu`, `.../parcours-depart` et
`POST /v1/recherche` (1.65.0), puis `GET /v1/besoins`, `/v1/remises`, `/v1/remises/{remise_id}`,
`/v1/referentiels/postes/demandes/{demande_id}`, `/v1/parametres/postes/demandes`, `/v1/vm`, `/v1/vm/sources`, `/v1/vm/reglages`, `/v1/vm/{vm_id}`, `/v1/tickets`,
`/v1/tickets/{reference}` et `.../pieces-jointes` (1.66.0) laissent **une entrée de journal par appel** (par page demandée pour
une liste, réponse vide comprise), écrite une fois la réponse prête et **avant son envoi** : pas de trace, pas de donnée.

- `actor` `api:<nom du jeton>` ; actions `api_salaries_lus`, `api_salarie_lu`, `api_arrivee_lue`, `api_materiel_detenu_lu`,
  `api_parcours_depart_lu`, `api_recherche_lue`, `api_besoins_lus`, `api_remises_lues`, `api_remise_lue`,
  `api_demande_poste_lue`, `api_demandes_postes_lues`, `api_vm_liste_lue`, `api_vm_sources_lues`, `api_vm_reglages_lus`, `api_vm_lue`, `api_tickets_lus`, `api_ticket_lu`,
  `api_ticket_pieces_lues` ; adresse IP de l'appelant.
- `target` l'objet lu (`users/<id>`, `remises/<id>`, `poste_demandes/<id>`, `vm/<id>`, `tickets/<id>`, identifiants internes),
  vide pour une liste ou une recherche.
- `detail` : `jeton=<id> lignes=N filtre=oui|non ids=<identifiants internes des salariés>` (au-delà de 50 : `premier..dernier` ;
  aucun : `ids=aucun`), puis le compte délégant et la délégation pour un assistant. `lignes` compte les éléments rendus (pour la
  recherche : matériel, salariés et tickets). Jamais de nom, de matricule, d'e-mail, d'`id_externe` ni de terme cherché.
- Journal occupé : la trace attend dans la file d'attente et la lecture aboutit. Ni le journal ni la file ne peuvent
  l'enregistrer : `503` avec `Retry-After`, aucune donnée (exception ci-dessous).
- **Exception, `GET /v1/audit/integrite`** (depuis 1.67.0) : ni journal ni file, le rapport est rendu (`200`) et l'entrée est
  comptée perdue (`attente.perdues`, visible dans l'alerte). Ce contrôle sert justement quand le journal va mal et ne porte
  aucune donnée personnelle. Limite : le rapport compte la file d'attente ; file illisible (table verrouillée), `503` avec
  `Retry-After`, sans rien compter.
- Un refus (`403`, `404`, `429`) ne laisse pas d'entrée de lecture. La trace dit « réponse produite », pas « reçue » : un échec
  après elle (sérialisation, coupure du réseau) la laisse au journal.

`ids` ne porte que des salariés : il vaut `aucun` pour une demande de poste, une machine virtuelle ou un ticket sans salarié.

Depuis 1.67.0, les lectures qui étaient déjà tracées suivent la même règle (documents de remise, pièces jointes, chartes, accès
d'un salarié, dossier de sécurité et correctif d'un ticket, fiche matériel, rapports, journal d'audit, revues, RGPD, exploitation,
comptes, jetons, entités, simulation d'annulation d'import, aperçus GLPI) : **une seule entrée**, avec l'adresse IP, avant l'envoi,
sinon `503` sans donnée (sauf le contrôle d'intégrité, ci-dessus) (aucun octet d'un fichier). Leur `detail` commence par `jeton=<id>`, suivi de ce qu'elles notaient déjà,
puis du compte délégant et de la délégation. `lectures_regles.LECTURES_A_TRACER` est vide et la CI refuse qu'elle se remplisse.
D'autres lectures restent sans trace par choix
(`lectures_regles.LECTURES_SANS_TRACE`, motifs en commentaire), dont les listes de matériel (les lectures `/v1/vm*` sont toutes tracées).

### Journal d'audit et revues d'accès en lecture (contrat 1.18.0, lot 1f partie 1)

Lectures seules, chacune avec un droit dédié à cocher dans *Paramétrage > Intégrations* (jamais coché par défaut). Elles
appellent les mêmes fonctions que les écrans Journal, Revue des accès et Paramétrage, puis retirent ce dont une machine n'a
pas besoin. Pour un assistant, droits et périmètre sont intersectés avec ceux de la personne qui délègue.

| Route | Droit du jeton | Rôles délégants | Données |
|---|---|---|---|
| `GET /v1/audit` | `audit_lecture` | informatique | Journal paginé (`action` = début de l'action, `confirmees`, `limit` de 1 à 1000, `offset`, `tri`, `sens`), portée globale, **lecture incrémentale pour un SIEM** (`apres_seq`, contrat `1.46.1`) : les entrées de rang de chaîne supérieur par rang croissant, chacune avec `chaine_seq` et `chaine_empreinte` (HMAC, non réversible), `dernier_seq` à redonner dans `apres_seq` pour continuer et `a_suite` ; dédoublonner sur `chaine_seq` ; sans filtre `action`, la première entrée rendue doit avoir le rang `apres_seq + 1`, sinon il y a un trou (purge RGPD du journal ou perte), que le collecteur doit signaler ; `tri`, `sens` et `offset` sont refusés avec `apres_seq` (422), `apres_seq` va de 0 à 9223372036854775807 ; la lecture de la page est elle-même tracée (une entrée par appel, lue à l'appel suivant) ; pseudonymes `dem-<id>` des demandeurs masqués en `demandeur` (`actor`, `target` et tri `tri=actor`, contrat `1.33.0`), **lecture toujours tracée** |
| `GET /v1/audit/integrite` | `audit_lecture` | informatique | Vérification de l'intégrité de la chaîne HMAC-SHA-256 (`ok` / `rupture` ; `non_chaine` reste au contrat mais n'est plus renvoyé : une chaîne sans origine est une `rupture`), compteurs, identifiant technique de première rupture éventuelle, nombre de reprises déclarées après une rupture et identifiant de la dernière (`reprises`, `derniere_reprise_id`, contrat `1.53.0` ; après une reprise, le statut reste `rupture` avec le motif `rupture_reconnue` ; lancer une reprise n'a pas de route, c'est une commande du serveur) et état synthétique de l'export SIEM (sans hôte, port, secret ni donnée personnelle), portée globale, **lecture toujours tracée** (contrat `1.31.0`, signal de vie SIEM etendu contrat `1.47.0` : dernier envoi reussi, curseur, retard, categorie d'erreur et alerte de retard, sans hote, port, chemin ni secret) |
| `GET /v1/revues` | `revues_lecture` | informatique, RH, lecture | Revues visibles et compteurs du périmètre |
| `GET /v1/revues/{revue_id}` | `revues_lecture` | informatique, RH, lecture | Une revue et ses compteurs du périmètre |
| `POST /v1/revues/{revue_id}/lignes/recherche` | `revues_lecture` | informatique, RH, lecture | Lignes filtrées (`q`, `decision`, `anomalies`, `limit`, `offset` dans le corps), lecture tracée |
| `GET /v1/revues/acces` | `revues_acces_lecture` | informatique, RH, lecture | Qui a accès à quoi, paginé (`entite_id`, `application_id`, `limit` de 1 à 1000, `offset` ; `count` = total correspondant aux filtres), JSON seulement, lecture tracée |
| `GET /v1/revues/anomalies` | `revues_acces_lecture` | informatique, RH, lecture | Accès actifs d'un salarié sorti, d'une date de sortie dépassée ou d'une application désactivée, lecture tracée |
| `GET /v1/revues/periodique` | `revues_lecture` | informatique, RH, lecture | Période, dernière revue complète, échéances (aucune donnée personnelle ; seules les revues du périmètre du compte sont visibles) |
| `GET /v1/revues/retraits` | `revues_retraits_lecture` | informatique | Retraits d'accès à faire dans les applications, du périmètre, lecture tracée |
| `GET /v1/parametres/revue-acces` | `revues_periode_lecture` | informatique | Réglage de la période de revue, aperçu et historique, portée globale |
| `GET /v1/parametres/revue-acces/applications/{application_id}` | `revues_periode_lecture` | informatique | Période propre d'une application, portée globale |

- **Refus** : droit absent ou rôle délégant non autorisé `403` ; journal et période en portée limitée `403` ; revue,
  entité ou application inconnue ou hors périmètre : la même réponse `404` (une revue sans ligne dans le périmètre est
  introuvable) ; valeur invalide `422`.
- **Minimisation** : le journal ne renvoie ni l'adresse IP ni le détail (texte libre, compte délégant), ne se filtre pas
  par compte (un nom de compte n'a rien à faire dans l'adresse) et remplace tout pseudonyme stable `dem-<id>` d'un compte
  demandeur par la valeur fixe non corrélable `demandeur` dans `actor`, `target` et la clé de tri `tri=actor` (contrat
  `1.33.0`, l'écran interne *Journal* restant inchangé) ; `GET /v1/audit/integrite` ne renvoie aucune donnée
  personnelle ni détail d'infrastructure SIEM (ni hôte, ni port, ni clé) ; les revues ne donnent pas le compte qui les a lancées ou
  clôturées ; les lignes ne donnent ni précision, ni commentaire, ni compte du réviseur ; le rapport des accès ne donne ni
  précision ni compte qui a attribué l'accès, et le service du salarié n'est visible que des assistants informatique et RH ;
  les retraits ne donnent pas le commentaire ; l'historique de la période ne donne pas le compte qui l'a changée.
- **Traces** : `api_journal_audit_lu`, `api_journal_audit_integrite_lue`, `api_revue_lignes_lues` (cible `revues/{id}`), `api_revue_acces_lu`,
  `api_revue_anomalies_lues`, `api_revue_retraits_lus`. Identifiants techniques seulement ; pour un assistant, le compte
  délégant et la délégation, comme les autres lectures `/v1`. Le terme de recherche des lignes ne figure ni dans l'adresse,
  ni dans l'audit, ni dans la réponse de validation (`422` neutre).
- **Hors de cette partie** : le rapport d'une revue et les lectures RGPD sont couverts par la partie 2 (ci-dessous) ; les
  écritures (lancement d'une revue, période, conservation) sont couvertes, sous confirmation prouvée (0c), par les parties
  suivantes ; la clôture
  d'une revue, la confirmation des retraits, les purges, la quarantaine et la confirmation GED restent à l'écran. La décision de revue reste exclue de l'API (attestation humaine).

### Rapport de revue et RGPD en lecture (contrat 1.19.0, lot 1f partie 2)

| Route | Droit du jeton | Rôles délégants | Données |
|---|---|---|---|
| `GET /v1/revues/{revue_id}/rapport` | `revues_rapport_lecture` | informatique | Revue clôturée : PDF scellé relu et comparé à son empreinte, puis lignes du périmètre en JSON (`limit` de 1 à 1000, `offset`), lecture tracée. PDF altéré : `409` neutre, détection tracée (`revue_rapport_altere`) et alerte e-mail aux comptes informatique, une fois par revue et par 24 h ([REVUE-ACCES.md](REVUE-ACCES.md)) |
| `GET /v1/rgpd/retention` | `rgpd_lecture` | informatique | Durées de conservation, portée globale, lecture tracée ; `retention_reprise_audit_appliquee_mois` (contrat 1.57.0) : durée réellement appliquée à la trace d'une reprise, la plus longue de sa durée réglée et de celle du journal, `0` si le journal est illimité |
| `GET /v1/rgpd/etat` | `rgpd_lecture` | informatique | Réglages et compteurs de la purge, portée globale, lecture tracée |
| `GET /v1/rgpd/purge-audit/etat` | `rgpd_lecture` | informatique | Dernière exécution et prochaine échéance de la purge du journal d'audit, portée globale, lecture tracée, aucune donnée personnelle ; droit ou portée insuffisants : 404 |
| `GET /v1/rgpd/purge-preview` | `rgpd_lecture` | informatique | Aperçu de la purge : réglages et comptes par catégorie, portée globale, lecture tracée |
| `GET /v1/rgpd/documents` | `rgpd_lecture` | informatique | Documents des salariés purgés en attente de suppression, paginés, portée globale, lecture tracée |

- **Refus** : droit absent, rôle délégant `rh` ou `lecture` : `403` ; RGPD en portée limitée : `403` ; revue inconnue, hors
  périmètre ou sans ligne dans le périmètre : même `404` ; revue non clôturée : `404` ; PDF stocké altéré : `409` sans
  contenu ; stockage indisponible : `503`.
- **Rapport** : les mêmes contrôles que l'écran (`revues.rapport_verifie`) ; les lignes sont désignées par matricule comme
  dans le PDF, sans nom, précision, commentaire ni compte du réviseur. Le PDF scellé, qui contient ces textes et comptes,
  reste à l'écran.
- **Aperçu de la purge** : une lecture pure, sans aucun effet (le test le vérifie) ; seulement des réglages et des comptes
  (salariés, tickets clos, tickets statistiques, entrées du journal, date limite du journal), jamais de liste, de nom, de
  matricule ni de référence de ticket.
- **Documents** : sans la référence de stockage, dont le nom de fichier contient le nom du salarié (elle reste à l'écran
  RGPD pour l'équipe de la GED).
- **Traces** : `api_revue_rapport_lu` (cible `revues/{id}`), `api_rgpd_retention_lue`, `api_rgpd_etat_lu`,
  `api_rgpd_apercu_purge_lu`, `api_rgpd_documents_lus`, avec des identifiants techniques seulement.

### Exploitation en lecture (contrat 1.20.0, lot 1h partie 1)

Lectures seules, rôle délégant `informatique`, portée globale (`403` sinon), droits dédiés jamais cochés par défaut. Mêmes
fonctions que les écrans Paramétrage, Stockage, E-mails, Sauvegardes et À propos, puis minimisation : aucune réponse ne
contient de secret, d'adresse e-mail, de serveur, de compte, de chemin ni de message d'erreur libre.

| Route | Droit du jeton | Données |
|---|---|---|
| `GET /v1/parametres/etat` | `exploitation_lecture` | Certificat de scellement (`certificat_etat` : `present` ou `absent`, jamais créé par la lecture ; auto-signé, validité, jours restants, empreinte), état et nombre de certificats de la chaîne, autorité de temps configurée (booléen), horloge du serveur (`horloge` : état du contrôle de dérive, écart, seuil, date), horodatage RFC 3161 (`horodatage` : `desactive`, `invalide`, `non_verifie`, `ok` ou `repli`, motif court, date de la dernière tentative, nombre de PDF scellés sans horodatage ; sans adresse), signature manuscrite obligatoire, moteur de stockage, limites |
| `GET /v1/stockage/etat` | `exploitation_lecture` | Moteurs actifs et comptes de documents et de pièces jointes, volume, plafond, espace libre |
| `GET /v1/sauvegardes/etat` | `exploitation_lecture` | Dernier succès, âge, taille, conservation, durée, dernier échec, alerte |
| `GET /v1/emails/config` | `emails_lecture` | Réglages des e-mails et des rappels sans serveur, compte, expéditeur ni adresse de liste ; mot de passe et lien seulement signalés comme définis ; dernière erreur seulement signalée |
| `GET /v1/emails/apercu` | `emails_lecture` | Nombre de destinataires et d'éléments par type de rappel, nombre de destinataires du rapport, sans rien envoyer |
| `GET /v1/apropos` | `exploitation_lecture` | Version, licence et liens, sans version de Python ni des composants |
| `GET /v1/apropos/mise-a-jour` | `exploitation_lecture` | État en cache seul (`etat` : `inconnu`, `a_jour`, `disponible`, `erreur` ou `desactive`, contrat 1.32.0) ; aucune requête sortante n'est déclenchée par l'API (si le cache est vide ou périmé, renvoie `etat="inconnu"` sans appel vers GitHub) |

- **Retiré par rapport à l'écran** : sujet et émetteurs du certificat, adresse de l'autorité de temps, message de la chaîne ;
  réglages de connexion du stockage (site, partage, chemin) ; nom du fichier, destination et message de la sauvegarde ;
  serveur, compte, expéditeur, adresse de liste et texte de la dernière erreur des e-mails ; adresses des destinataires de
  l'aperçu ; versions de Python et des composants.
- **Traces** : `api_etat_certificat_lu`, `api_etat_stockage_lu`, `api_etat_sauvegarde_lu`, `api_config_emails_lue`,
  `api_apercu_emails_lu`, `api_apropos_lu`, `api_mise_a_jour_lue`, sans cible ni détail (pour un assistant : compte délégant
  et délégation).
- **Hors de cette partie** : toute action ou écriture (test et synchronisation du stockage, réglages et test des
  e-mails, exécution d'un cycle), couverte plus loin sous confirmation prouvée (0c) ; aucune route ne lance une sauvegarde ni
  une mise à jour (elles se font sur le serveur) ; la migration du stockage reste à l'écran.
  `GET /v1/apropos` est réservé à l'informatique, alors que l'écran À propos est ouvert à tous les comptes.
### Import et connecteurs en lecture (contrat 1.21.0, lot 1g partie 1)

Lectures seules, rôle délégant `informatique`, droits dédiés jamais cochés par défaut, portée globale exigée (`403` sinon)
sauf pour la description des imports. Mêmes fonctions que les écrans Import, GLPI, Annuaire LDAP et Connexion Microsoft 365,
puis minimisation. **Aucune de ces routes ne joint LDAP, GLPI ni Microsoft 365, ni ne résout un nom** : la lecture GLPI ne
vérifie pas l'adresse du serveur (l'écran la résout dans le DNS).

| Route | Droit du jeton | Données |
|---|---|---|
| `GET /v1/import/specs` | `import_lecture` | Fichiers d'import : ordre conseillé, colonnes, aide et exemples fictifs |
| `GET /v1/import/modeles/{kind}?format=csv\|xlsx` | `import_lecture` | Modèle CSV ou Excel prêt à remplir (contrat 1.82.0 ; mêmes colonnes et exemples fictifs que `/v1/import/specs`, aucune donnée réelle ; `404` si `kind` inconnu ; un jeton déjà émis avec `import_lecture` peut le télécharger) |
| `GET /v1/import/lots?limit=30` | `import_lecture` | Derniers imports réels (`limit` de 1 à 200), sans compte importateur ni annulateur, lecture tracée |
| `GET /v1/import/lots/{lot_id}/annulation` | `import_lecture` | Simulation de l'annulation sans aucune écriture : comptes et motifs de blocage, lecture tracée ; import inconnu `404` |
| `GET /v1/sso/etat` | `connecteurs_lecture` | Connexion Microsoft 365 : configurée, secret présent, variables manquantes, réglages, actif, dernier test (date, rôle, MFA, récent), comptes de secours, avertissement d'expiration |
| `GET /v1/glpi/config` | `connecteurs_lecture` | Réglages GLPI sans l'adresse du serveur ; jetons seulement signalés comme définis ; `configure` = réglages complets |
| `GET /v1/glpi/historique` | `connecteurs_lecture` | 50 dernières synchronisations : sens, dates, comptes par résultat, erreur oui ou non |
| `GET /v1/ldap/etat` | `connecteurs_lecture` | Annuaire : configuré, variables manquantes, port, TLS, mot de passe présent, autorité de certification définie, délai, réglages (groupe seulement signalé) |
| `GET /v1/webhooks/etat` | `connecteurs_lecture` | Événements sortants : état, compteurs depuis le démarrage, destination et secret seulement signalés comme définis, jamais l'hôte, l'URL, son chemin ni le secret (contrat 1.36.0) |

- **Retiré par rapport à l'écran** : identifiants de tenant et de client (même tronqués), adresses publique, de redirection et
  d'autorité, compte et adresse e-mail du dernier test, blocages propres au compte connecté (SSO) ; adresse du serveur et
  vérification de l'adresse (GLPI) ; compte qui a lancé et texte de l'erreur (historique GLPI) ; serveurs, base, DN de service,
  chemin du certificat et DN du groupe (LDAP) ; hôte de destination des événements sortants (webhooks) ; comptes importateur et annulateur (imports). Aucun secret n'est lu en clair.
- **Traces** : `api_imports_lus`, `api_etat_sso_lu`, `api_config_glpi_lue`,
  `api_historique_glpi_lu`, `api_etat_ldap_lu`, `api_etat_webhooks_lu`, sans détail (pour un assistant : compte délégant et
  délégation). La
  description des imports, statique, n'est pas tracée. La simulation d'annulation (`api_import_annulation_simulee`, cible
  `lot/{id}`) suit les lectures tracées avant l'envoi (`jeton=<id>`, adresse IP).
- **Hors de cette partie** : import d'un fichier, annulation d'un import, réglages, tests de connexion, aperçus et
  synchronisations GLPI, couverts plus loin sous confirmation prouvée (0c) ; les réglages Microsoft 365 et annuaire LDAP
  restent à l'écran.
### Actions d'exploitation sous confirmation prouvée (contrat 1.22.0, lot 1h partie 2)

Chaque action passe par la confirmation prouvée (0c) : un jeton **assistant**, délégué par un compte `informatique` de
portée globale, simule avec `?dry_run=true` ; la simulation n'a aucun effet (ni écriture, ni connexion au stockage ou au
serveur d'e-mails) et ouvre une carte ; Kikan agit **au clic** de la personne, après avoir relu la situation sous verrou
(`409 situation_modifiee` si elle a changé, sans aucun effet) ; un second clic reçoit `409`. Un jeton **outil** reçoit `403`,
même en simulation ; un rôle `rh` ou `lecture`, ou une portée limitée, aussi. Droits dédiés jamais cochés par défaut.

| Route | Droit du jeton | Action au clic |
|---|---|---|
| `POST /v1/stockage/test` | `exploitation_action` | Écrit, relit et supprime un fichier de test sur le stockage des documents |
| `POST /v1/parametres/horodatage/essai` | `exploitation_action` | Horodate une empreinte aléatoire (aucun document) chez l'autorité de temps configurée, **après le clic** (le reçu dit « lancé », le bilan se lit dans l'état et la trace `api_horodatage_test_termine`) ; la simulation répond `409` si aucune autorité n'est configurée ; `429` si un essai a eu lieu depuis moins de 10 s ; l'adresse de l'autorité n'est jamais rendue |
| `POST /v1/stockage/pieces-jointes/test` | `exploitation_action` | Idem sur le stockage des pièces jointes |
| `POST /v1/stockage/sync` | `exploitation_action` | Dépose les documents et pièces jointes en attente (lancé après le clic) |
| `POST /v1/stockage/pieces-jointes/sync` | `exploitation_action` | Dépose les pièces jointes en attente (lancé après le clic) |
| `PUT /v1/emails/config` | `emails_action` | Modifie les réglages des rappels et du rapport (champs envoyés seulement) |
| `POST /v1/emails/test` | `emails_action` | Envoie un e-mail de test **à l'adresse du compte qui valide** |
| `POST /v1/emails/executer` | `emails_action` | Lance un cycle d'envoi des rappels et, au choix, du rapport (lancé après le clic) |

- **Réponse de la simulation** : `resultat` (`modifie` : confirmation ouverte ; `inchange` : rien à faire, par exemple aucun
  dépôt en attente ou un stockage local, sans confirmation), `operation`, `apercu` (contenu de la carte : moteur et comptes en
  attente, réglages des rappels, options et nombre de destinataires du cycle) et `confirmation`.
- **Jamais manipulés par l'API** : serveur, port, sécurité, compte, expéditeur, adresse de liste et vérification du
  certificat des e-mails (`422` si envoyés) ; le mot de passe SMTP n'est jamais lu ni écrit par Kikan (il vient de
  l'environnement). Aucune adresse de test n'est acceptée : l'e-mail part à l'adresse du compte de la personne qui clique
  (`409` à la simulation si ce compte n'a pas d'adresse).
- **Échec au clic** (stockage ou serveur d'e-mails injoignable) : `502`, confirmation `annulee` avec le motif
  `action_echouee`, sans texte d'erreur ni serveur ; trace `api_<action>_echec`.
- **Dépôts et cycle d'e-mails** : ils ouvrent leurs propres transactions, comme à l'écran ; ils partent en tâche de fond
  juste après le clic. Leur bilan est tracé (`api_stockage_sync_termine`, `api_emails_cycle_termine`, compteurs seulement :
  `en_attente`, `deposes`, `echecs` ; `rappels envoyes=N, echecs=M`) et se lit ensuite dans l'état du stockage ou la dernière
  exécution des e-mails. **Jamais deux à la fois** : deux confirmations validées coup sur coup ne lancent qu'un dépôt (verrou
  consultatif ; le second s'arrête et trace « un autre depot etait en cours ») et qu'un cycle (verrou du planificateur).
- **Ordre au clic des actions immédiates** (tests, e-mail de test, réglages) : l'action a lieu dans la transaction de la
  confirmation, puis la confirmation est enregistrée validée. Les réglages sont écrits dans cette même transaction (tout ou
  rien), après verrouillage des lignes de réglage dans l'ordre où l'écran les écrit : un enregistrement simultané à l'écran
  attend au lieu d'être écrasé. Si l'enregistrement de la confirmation échouait après l'envoi de l'e-mail de test (base
  indisponible), le message serait parti et la carte resterait en attente : un nouveau clic enverrait un second message à
  la même adresse. C'est le moindre mal : valider avant d'agir ferait perdre le `502 action_echouee` immédiat.
- **Traces** : `api_<action>_simulation`, puis au clic `api_<action>` avec `confirme_par`, et `confirmation_validee`.
- **Écartée** : `POST /storage/migrer` (copie de tous les documents vers un autre moteur et réécriture de leurs références,
  sans retour arrière simple, dans une requête longue) reste à l'écran.

### Import et connecteurs : actions sous confirmation prouvée (contrat 1.23.0, lot 1g partie 2)

Même modèle que les actions d'exploitation : jeton **assistant** délégué par un compte `informatique` de portée globale,
`?dry_run=true` sans effet, carte rendue par Kikan, clic de la personne ; relecture sous verrou au clic (`409
situation_modifiee`), rejeu `409`, service injoignable au clic `502` (motif `action_echouee`, sans texte d'erreur). Un jeton
outil reçoit `403`, même en simulation ; un rôle `rh` ou `lecture`, ou une portée limitée, aussi. Droits `import_action` et
`connecteurs_action`, jamais cochés par défaut.

| Route | Droit | Effet |
|---|---|---|
| `POST /v1/import/{kind}` | `import_action` | Importe un fichier CSV ou Excel (`fichier` en base64, 2 Mo au plus ; `strict` tout ou rien) |
| `POST /v1/import/lots/{lot_id}/annuler` | `import_action` | Annule un import (supprime ce qu'il a créé), avec les mêmes blocages que l'écran |
| `PUT /v1/glpi/config` | `connecteurs_action` | Correspondances et activation du connecteur GLPI (champs envoyés seulement) |
| `POST /v1/glpi/tester` | `connecteurs_action` | Teste la connexion à GLPI, au clic seulement |
| `POST /v1/glpi/import/apercu` | `connecteurs_action` | **Lecture** (sans confirmation) : ce que GLPI propose, états et identifiants techniques |
| `POST /v1/glpi/import/appliquer` | `connecteurs_action` | Importe depuis GLPI les éléments choisis (lancé juste après le clic) |
| `POST /v1/glpi/export/apercu` | `connecteurs_action` | **Lecture** (sans confirmation) : ce qui serait exporté, états et identifiants Kikan |
| `POST /v1/glpi/export/appliquer` | `connecteurs_action` | Exporte vers GLPI les salariés choisis et leur matériel (lancé juste après le clic) |
| `POST /v1/ldap/test` | `connecteurs_action` | Teste la connexion de service à l'annuaire, au clic seulement |
| `POST /v1/sso/tester-config` | `connecteurs_action` | Vérifie que Microsoft 365 est joignable, au clic seulement |
| `POST /v1/webhooks/test` | `connecteurs_action` | Envoie un événement `test.ping` (aucune donnée réelle), au clic seulement ; un test par minute (contrat 1.36.0) |

- **Import d'un fichier** : la simulation est celle de l'écran (rien n'est validé). La carte ne montre que des comptes
  (lignes lues, créées, ignorées, refusées) et l'empreinte SHA-256 ; l'assistant reçoit aussi les numéros des lignes
  refusées, sans leur message (il peut citer une valeur). Le clic importe exactement le fichier simulé ; si le résultat
  diffère (une entité créée entre-temps, par exemple), rien n'est écrit (`409`). `inchange` sans confirmation si rien n'est
  à créer, ou en tout-ou-rien avec des lignes refusées.
- **Connexions sortantes** : les aperçus d'import et d'export GLPI, et la simulation d'un import ou d'un export GLPI,
  lisent GLPI (lecture seule), comme l'écran le fait pour construire son aperçu ; aucune écriture dans GLPI ni dans Kikan
  avant le clic. Les tests de GLPI, de l'annuaire et de Microsoft 365 ne se connectent qu'au clic.
- **Synchronisations GLPI** : au clic, Kikan relit GLPI et compare la situation des éléments choisis (`409` si elle a
  changé, `502` si GLPI est injoignable) ; l'import ou l'export part ensuite juste après le clic, par les fonctions de
  l'écran, et son bilan va dans l'historique GLPI. L'export n'envoie que ce que l'écran envoie.
- **Jamais par l'API** : jetons GLPI, adresse du serveur et vérification du certificat (`422`), mot de passe de liaison
  LDAP, secret client Microsoft (dans l'environnement). **Restent à l'écran** les réglages de l'annuaire LDAP (activation,
  attribut, groupe) et de la connexion Microsoft 365 (réglages, activation, désactivation) : ils changent la façon dont les
  personnes se connectent à Kikan et peuvent verrouiller ou ouvrir un accès.
- **Minimisation** : réponses, cartes et traces sans nom, identifiant de connexion, e-mail, matricule, serveur, DN, tenant
  ni texte d'erreur ; traces `api_<action>_simulation`, `api_<action>` au clic (avec `confirme_par`), `import_reel`,
  `import_annule`, `glpi_import` (scellée avant validation, acteur = jeton et `confirme_par` = personne qui a validé ;
  si le journal est bloqué, rien n'est importé et `api_glpi_import_termine` indique `echec`), `api_glpi_import_termine`
  et `api_glpi_export_termine` (compteurs seulement).
- **Traces au clic** : `import_reel`, `import_annule`, `glpi_reglages` et `api_<essai>_reussi` ne sont écrites qu'**après** la validation de la confirmation. Un clic refusé (`409 situation_modifiee`, par exemple) ne laisse aucune trace d'import ou d'annulation qui n'a pas eu lieu.
- **Aperçus GLPI** : chaque aperçu lit GLPI. Pour qu'un assistant qui relit en boucle ne charge pas le serveur GLPI, la réponse minimisée est gardée **30 secondes** par sens (import, export). L'écran, lui, lit toujours GLPI. La limite générale de 300 requêtes par minute et par jeton s'applique aussi.
- **Une seule synchronisation GLPI à la fois** : deux confirmations validées coup sur coup ne lancent qu'une synchronisation (verrou consultatif). La seconde s'arrête et trace « une autre synchronisation GLPI etait en cours ». Au clic, les réglages GLPI sont verrouillés dans l'ordre où l'écran les écrit, et un enregistrement simultané à l'écran attend au lieu d'être écrasé.

### Revues d'accès et RGPD : écritures sous confirmation prouvée (contrat 1.24.0, lot 1f partie 3)

Seules les écritures **réversibles** sont ouvertes à l'API, toutes sous confirmation prouvée (0c) : jeton **assistant**
délégué par un compte `informatique` de portée globale, `?dry_run=true` sans aucune écriture, carte rendue par Kikan, clic
de la personne. Au clic, Kikan relit la situation sous verrou et la compare **avant** toute écriture (`409
situation_modifiee`, sans trace) ; la trace est écrite après la comparaison, dans la même transaction ; un second clic
reçoit `409`. Un jeton outil reçoit `403`, même en simulation ; un rôle `rh` ou `lecture`, ou une portée limitée, aussi.
Droits `revues_action` et `rgpd_action`, jamais cochés par défaut.

| Route | Droit | Effet au clic |
|---|---|---|
| `POST /v1/revues` | `revues_action` | Lance une revue des accès (`echeance`, `entite_ids`, `application_ids`) ; titre fixé par Kikan, au nom de la personne qui clique |
| `PUT /v1/parametres/revue-acces` | `revues_action` | Change la période de la revue (1, 3, 6 ou 12 mois) ; un allongement est signalé sur la carte et aux comptes informatique, comme à l'écran |
| `PUT /v1/parametres/revue-acces/applications/{application_id}` | `revues_action` | Change la période propre d'une application (`null` : période globale) |
| `PUT /v1/rgpd/retention` | `rgpd_action` | **Allonge** des durées de conservation (champs envoyés seulement ; `retention_audit_mois` borné de 6 à 120 mois, `0`/illimitée refusé en `422` par `/v1`, contrat 1.32.0 ; `retention_reprise_audit_mois`, durée de la trace d'une reprise du journal, borné de 12 à 120 mois, contrat 1.53.0). L'aperçu donne aussi la durée appliquée à cette trace (1.57.0) |

- **Aucun texte libre de l'assistant** : le titre d'une revue est fixé par Kikan (« Revue des accès du JJ/MM/AAAA ») ; la
  référence SMSI d'un changement de période n'est pas acceptée par l'API (`422`), elle se saisit à l'écran.
- **Allongement seulement et journal d'audit borné** : une baisse de durée de conservation rendrait des données purgeables plus
  tôt ; elle se fait à l'écran RGPD (`422` par l'API). De même, `PUT /v1/rgpd/retention` refuse toujours `retention_audit_mois = 0`
  (illimitée) ou hors bornes `6..120` mois (`422`) ; la conservation illimitée du journal d'audit reste réservée à l'écran RGPD.
  Toute tentative refusée (`422`) est tracée dans le journal d'audit (`api_rgpd_conservation_refusee`, motif technique fixe, sans donnée personnelle, contrat `1.33.0`).
- **Restent à l'écran** (non exposées) : les purges (`/rgpd/purge*`), la suppression et la restauration de la quarantaine,
  la confirmation de suppression dans la GED, la clôture d'une revue (PDF scellé au nom d'une personne, accès retirés), la
  confirmation des retraits et les décisions de revue (attestations humaines).
- **Traces** : `api_<genre>_simulation`, `api_rgpd_conservation_refusee` (en cas de refus `422` sur `/v1/rgpd/retention`), puis au clic `revue_lancee`, `revue_periode_modifiee` (historique de l'écran),
  `rgpd_retention` avec `confirme_par`, et `api_<genre>`.
- **Allongement de période** : un allongement validé par l'API est signalé aux autres comptes informatique comme à l'écran. Il est enregistré au nom de la personne qui a cliqué, qui est exclue du signalement.
- **Verrous** : au clic, les lignes des durées de conservation sont verrouillées dans l'ordre où l'écran les écrit. Un enregistrement simultané à l'écran attend donc au lieu d'être écrasé. La période de revue verrouille déjà sa ligne, avec la même fonction qu'à l'écran.

### Comptes, jetons et entités (contrat 1.26.0, lot 1e partie 1)

Mêmes fonctions que les écrans Comptes, Intégrations et Entités, puis liste blanche de champs. Droits dédiés, rôle
`informatique` seulement, jamais cochés par défaut. Chaque lecture est tracée ; pour un assistant, avec le compte délégant et
la délégation.

| Route | Droit | Portée | Champs renvoyés |
|---|---|---|---|
| `GET /v1/comptes` | `comptes_lecture` | globale (sinon `403`) | Paginé en SQL par `id` croissant (`limit` de 1 à 1000, défaut 200 ; `offset` ; total dans l'en-tête `X-Total-Count`, contrat 1.30.0) : `id`, `role`, `actif`, `portee_globale`, `entites` (identifiants). Les comptes du portail (`demandeur`) sont exclus de la liste et de `X-Total-Count` (contrat 1.32.0) |
| `GET /v1/jetons` | `jetons_lecture` | globale (sinon `403`) | Paginé en SQL par `id` décroissant (`limit` de 1 à 1000, défaut 200 ; `offset` ; total dans l'en-tête `X-Total-Count`, contrat 1.30.0) : `id`, `nom`, `usage` (`outil` ou `assistant`), `mode_strict`, `droits`, `expire_le`, `revoque`, `cree_le`, `cree_par_account_id`, `hebergement` (`local` ou `externe`, contrat 1.29.0), `restreint_par_ip` (oui ou non ; jamais la liste) |
| `GET /v1/entites` | `entites_lecture` | périmètre du jeton | `id`, `code`, `nom`, `code_parent`, `actif` |
| `GET /v1/entites/{entite_id}` | `entites_lecture` | périmètre du jeton ; `404` identique hors périmètre et inexistante | idem |
| `POST /v1/entites` | `entites_action` | globale ; jeton assistant, confirmation prouvée | carte : `code`, `nom`, `code_parent`, `actif` |

- **Jamais par l'API** : aucun compte du portail (`demandeur`) n'est exposé par `/v1/comptes` ni ciblable par `/v1` (`404` neutre) ;
  pour un compte d'administration ou de lecture, jamais l'identifiant de connexion, le nom, l'e-mail, le MFA, le mot de passe, la dernière
  connexion ni le lien SSO ; pour un jeton, jamais le secret, le préfixe ni l'empreinte.
- **Créer une entité** : jeton **assistant** délégué par un compte `informatique` de portée globale, `?dry_run=true` sans
  effet, carte rendue par Kikan, clic de la personne. Mêmes contrôles que l'écran (code libre `409`, parente inconnue ou
  boucle `422`). Au clic, Kikan relit la situation sous verrou (code toujours libre, même parente) et la compare **avant**
  d'écrire (`409 situation_modifiee`, sans trace) ; la trace `entite_creee` est écrite après la comparaison, dans la même
  transaction ; un second clic reçoit `409`. Un jeton outil reçoit `403`, même en simulation.
- **Restent à l'écran** : création de comptes, réactivation, rôles, portées, comptes du portail, SSO, code, parente et
  suppression d'entités. Aucune route `/v1` ne crée un jeton ni ne change ses droits ou ceux d'un autre jeton.

### Comptes, jetons et entités : actions qui retirent un accès ou n'en changent aucun (contrat 1.28.0, lot 1e partie 2)

Même règle que la création d'une entité : jeton **assistant** délégué par un compte `informatique` de portée globale,
`?dry_run=true` sans effet, carte rendue par Kikan (identifiants techniques, nom du jeton ou code d'entité, jamais un nom de
personne), clic de la personne. Au clic, Kikan relit la situation sous verrou et la compare **avant** d'écrire (`409
situation_modifiee`, sans trace) ; la trace est écrite après la comparaison, dans la même transaction ; un second clic reçoit
`409`. Un jeton outil reçoit `403`, même en simulation. Droits jamais cochés par défaut.

| Route | Droit | Effet au clic |
|---|---|---|
| `POST /v1/jetons/{token_id}/revoquer` | `jetons_action` | Révoque le jeton, **définitivement** ; ses délégations sont terminées et leurs confirmations en attente annulées. Le jeton est refusé (`401`) dès la requête suivante |
| `POST /v1/comptes/{account_id}/desactiver` | `comptes_action` | Désactive un compte `informatique`, `rh` ou `lecture` ; ses sessions sont révoquées et ses délégations terminées |
| `PATCH /v1/entites/{entite_id}` | `entites_action` | Change le nom (`nom`) et l'état (`actif`) d'une entité ; un champ absent reste inchangé |

- **Un jeton ne se révoque pas lui-même** (`409`) : révoquer le jeton appelant terminerait la délégation qui porte la
  confirmation, qui serait annulée au moment même où la personne la valide. Pour couper ce jeton, utilisez l'écran
  Intégrations ou terminez la délégation.
- **Désactivation** : jamais son propre compte (`409`), jamais le dernier compte `informatique` actif ni le dernier compte de
  secours quand le SSO est actif (`409`, même contrôle qu'à l'écran), jamais un compte du portail (`404` neutre, identique à un
  identifiant inexistant, contrat 1.32.0). Un compte déjà
  désactivé reçoit `409` : **aucune réactivation par l'API**.
- **Entité** : ni code ni parente (`422`), car ils changent le périmètre de comptes existants. L'état d'une entité n'entre
  pas dans le calcul des périmètres : la désactiver ne retire ni n'élargit la visibilité de personne ; elle n'est plus
  proposée dans le référentiel `entites` des formulaires. Sans changement, la réponse est `inchange`, sans confirmation.
- **Traces** : `api_<genre>_simulation`, puis au clic `jeton_api_revoque`, `compte_modifie` (cible `comptes/{id}`) ou
  `modification` (cible `entites/{id}`) avec `confirme_par`, et `api_<genre>`.

### Suppressions et réforme : actions sous confirmation prouvée (contrat 1.27.0, lot 1b)

Six routes de suppression ou de réforme, réservées à un jeton **assistant** délégué par un compte `informatique`, dans son **périmètre effectif** (portée globale ou limitée à des entités), sous confirmation humaine prouvée (0c) : `?dry_run=true` sans effet, carte rendue par Kikan, clic de la personne. Un jeton **outil** reçoit `403`, même en simulation ; les rôles `rh` et `lecture` reçoivent `403` (droits jamais effectifs pour ces rôles). Quatre droits dédiés (`salaries_suppression`, `materiel_suppression`, `materiel_reforme`, `pieces_jointes_tickets_suppression`), jamais cochés par défaut.

| Route | Droit | Effet |
|---|---|---|
| `DELETE /v1/salaries/{user_id}` | `salaries_suppression` | Supprime définitivement un salarié sans historique (`409` si affectations, accès ou besoins) |
| `POST /v1/salaries/suppression-lot` | `salaries_suppression` | Supprime définitivement jusqu'à 500 salariés sans historique (les salariés avec historique sont listés dans `refuses`) |
| `DELETE /v1/materiel/{asset_id}` | `materiel_suppression` | Supprime définitivement un matériel jamais remis (`409` si déjà remis ou non restitué) |
| `POST /v1/materiel/suppression-lot` | `materiel_suppression` | Supprime définitivement jusqu'à 500 matériels jamais remis |
| `POST /v1/materiel/reforme-lot` | `materiel_reforme` | Passe jusqu'à 500 matériels au statut `reforme` (refuse affecté, déjà réformé, non restitué) |
| `DELETE /v1/tickets/{reference}/pieces-jointes/{pj_id}` | `pieces_jointes_tickets_suppression` | Supprime définitivement une pièce jointe d'un ticket ouvert non sensible (`409` si fermé/annulé) |

- **Périmètre et anti-énumération** : un élément inexistant ou hors périmètre renvoie le même `404` uniforme. Pour les trois routes de lot, **un seul identifiant inexistant ou hors périmètre fait refuser tout le lot avec le même `404` uniforme**, sans rien écrire ni créer de confirmation (ne révèle jamais quels identifiants existent ailleurs).
- **Lots sans effet** : si tous les éléments d'un lot sont refusés pour un motif métier (historique, déjà remis, déjà réformé...), la simulation répond `200` avec `resultat: "inchange"` et la liste `refuses`, sans créer de confirmation.
- **Tickets sensibles** : `DELETE /v1/tickets/{reference}/pieces-jointes/{pj_id}` renvoie `404` uniforme sur tout ticket `signale` ou `incident`, en cohérence avec la lecture des pièces jointes.
- **Concurrence et intégrité (TOCTOU)** : au clic, les lignes ciblées sont verrouillées (`SELECT ... FOR UPDATE`, dans l'ordre croissant des identifiants pour les lots) et la situation complète est relue et comparée à l'empreinte d'état de la simulation avant toute écriture (`409 situation_modifiee` si un état ou un historique a changé ; `404 perimetre_retire` si un élément est sorti du périmètre). Rejeu d'une carte déjà traitée : `409`.
- **Fichiers et traces post-commit** : la simulation ne touche jamais aux fichiers ni aux pièces jointes. La suppression physique d'une pièce jointe de ticket et la mise en quarantaine des pièces jointes des tickets d'un salarié supprimé, ainsi que les traces métier (`suppression`, `modification`, `pj_suppression` avec `confirme_par`), ne s'exécutent qu'**après** le `commit` de la validation (aucune trace ni opération sur fichier après un `409`).
- **Minimisation RGPD** : les réponses, cartes et traces ne contiennent jamais de nom, prénom, e-mail, matricule ni nom de fichier libre (`display_name`) ; seuls figurent les identifiants techniques, codes d'entité, statuts, compteurs, types MIME, tailles et empreintes SHA-256 (lots plafonnés à 25 lignes sur la carte avec « + N autres »).

### Tickets (`/v1/tickets*`)

- **Champs de `PUT /v1/tickets/{id_externe}`** : `nature_code`, `titre` (200 car. max), `description` (5 000 car. max), `criticite` (`faible`, `moyenne`, `haute`, `critique`), `canal` (`api` par défaut ou `email`), `signaler_securite` (booléen), `entite_code`, un identifiant salarié au plus (`demandeur_email`, `demandeur_matricule` ou `demandeur_id_externe`), un identifiant matériel au plus (`asset_id_externe` ou `asset_identifiant`) et `materiel_hors_affectation` (booléen, `false` par défaut).
- **Cohérence salarié / matériel** : si un salarié et un matériel sont fournis (à la création ou à la mise à jour) et que ce matériel est actuellement affecté à un autre salarié, la requête est refusée (`409`) sauf si `materiel_hors_affectation: true` est envoyé explicitement (tracé en audit avec identifiants techniques uniquement). Un matériel non affecté (stock, rendu) ou affecté au salarié lui-même est accepté sans ce drapeau.
- **Demandeur par e-mail** : exige une fiche salarié active **unique** dans le périmètre (0 ou plusieurs fiches -> `422`).
- **Commentaires (`POST /v1/tickets/{reference}/commentaires`)** : accepte `contenu` (4 000 car. max), `interne` (booléen, `false` par défaut, exige `tickets_interne` si `true`) et `auteur_type` (`"demandeur"` par défaut, ou `"it"`). Sur un commentaire public (`interne: false`), `auteur_type: "it"` notifie le salarié (si son e-mail est renseigné) et compte la première réponse (`premiere_reponse_le`, MTTA) ; `auteur_type: "demandeur"` notifie l'assigné IT (ou, si le ticket n'est pas assigné, tous les comptes `informatique` actifs disposant d'une adresse e-mail), ne compte pas la première réponse, et repasse automatiquement un ticket `en_attente` au statut `en_cours` (comme sur le portail salarié).
- **Canal `email`** : marque automatiquement `demandeur_verifie = false` (expéditeur non vérifié ; voir [TICKETS-EMAIL.md](TICKETS-EMAIL.md)).
- **Statut et commentaire par un assistant (contrat `1.72.0`, #743)** : droit dédié `tickets_suivi_ecriture` (informatique ; `tickets_ecriture` ne suffit pas). `?dry_run=true` répond `202` (les jetons outil gardent `200` et `201`) avec `{simulation, resultat, reference, confirmation}`, ni titre, ni salarié, ni texte (seul le statut actuel du ticket est rendu, dans le récapitulatif et le `409` de transition), et n'écrit rien. La personne valide la carte dans Kikan : elle est l'auteur, le salarié voit « Support informatique », et l'e-mail au salarié part après le clic seulement. `interne: true` ou `auteur_type: "demandeur"` répond `403` (`auteur_type` omis vaut `"it"`). Caractères invisibles ou de contrôle, hors saut de ligne : `422`. Ticket de sécurité : `403` à la simulation. Statut, niveau de sécurité, entité, salarié ou présence de son e-mail changés entre la carte et le clic : `409 situation_modifiee`.
- **Appareils et déploiement général d'un correctif par un assistant (contrat `1.73.0` / `1.97.0`, #756)** : droit dédié `correctifs_appareils_ecriture` pour `POST .../correctif/appareils` (une carte par lot, 500 appareils au plus) et `PUT .../correctif/appareils/{ligne_id}` (une carte par ligne) ; droit dédié `correctifs_deploiement_ecriture` (avec `correctifs_lecture`) pour `POST .../correctif/deploiement` (déploiement général sous carte, montrant le ticket, le nombre d'appareils corrigés, en échec et laissés de côté, et l'effet sur les restants). `?dry_run=true` répond `202` avec `{simulation, resultat, reference, confirmation}`, ni titre, ni matériel, ni nombre ; `resultat: "inchange"` et `confirmation: null` si rien ne changerait. Un matériel inconnu ou hors périmètre répond `404` sans les valeurs saisies (`422` pour un jeton outil). `technicien_id` d'une autre personne : `403` ; la personne qui valide est le technicien. La carte, rendue par Kikan dans le périmètre commun au jeton et à la personne, montre les états, les restants et l'échéance. Ticket de sécurité : `403`. Situation changée entre la carte et le clic : `409 situation_modifiee` ; matériel sorti du périmètre : `404 perimetre_retire`.
- **Sécurité (`GET /v1/tickets/{reference}/securite`, `POST /v1/tickets/{reference}/securite/niveau`, `PUT /v1/tickets/{reference}/securite`, contrat `1.17.0`, lot 1c)** : sur les routes génériques `/v1/tickets*`, les tickets de niveau `signale` ou `incident` masquent systématiquement `titre`, `description`, `commentaires` et `pieces-jointes` (`texte_masque: true`), et les écritures `POST /v1/tickets/{reference}/statut`, `POST /v1/tickets/{reference}/commentaires` et `POST /v1/tickets/{reference}/pieces-jointes` renvoient `403`. Le dossier d'investigation (`ticket_security_details`) et la qualification du niveau de sécurité sont accessibles uniquement via les 3 routes dédiées sous `/v1/tickets/{reference}/securite*`, avec les droits sensibles dédiés `tickets_securite_lecture` (lecture, rôle `informatique`, filtré par périmètre avec `404` hors périmètre, sortie minimisée sans `qualifie_par_account_id` ni `escalade_par_account_id`, chaque lecture tracée `api_ticket_securite_lecture`) et `tickets_securite_ecriture` (rôle `informatique`, réservé à un jeton **assistant** sous confirmation humaine prouvée 0c avec empreinte d'état sous verrou `SELECT ... FOR UPDATE` ; un jeton **outil** ou le rôle `rh` reçoit `403`, même en simulation).

### Champs d'un matériel

`type` (obligatoire, la liste des types s'enrichit comme à l'import), `marque`, `modele`, `numero_serie`, `identifiant_interne`,
`date_achat`, `fin_garantie`, `echeance_renouvellement` (AAAA-MM-JJ), `entite_code`, `notes`. Tout autre champ est refusé (`422`).

**`echeance_renouvellement`** (lot 0d-5) : écrite **à la création seulement**, ni passée, ni au-delà de l'échéance maximale réglée (5 ans par défaut, réglable de 12 à 120 mois ; `PUT` : `422` ;
`_batch` : élément `refuse` avec le même message, le reste du lot passe). Sur un matériel existant, elle n'est **jamais écrite**
par `PUT /v1/assets/{id_externe}` ni `_batch` : une valeur différente est signalée (`champs_ignores: ["echeance_renouvellement"]`)
et la changer passe par `POST /v1/assets/{id_externe}/report-echeance` (règles, historique, audit) ou par l'écran
Renouvellements. **Matériel rendu, réformé ou non restitué** : plus modifié par `PUT` ni `_batch` (`refuse`, « Matériel rendu,
réformé ou non restitué : non modifié (à traiter dans Kikan) ») ; un renvoi sans changement reste `inchange`.

### Champs d'un salarié

`matricule`, `nom`, `prenom` (obligatoires pour créer), `email`, `service`, `date_arrivee` (une date future donne le statut
« prévu »), `entite_code`, `code_poste`, `homonyme` (`lier` ou `creer`).

**`code_poste`** (contrat 1.3.0, lot 0b-2) : code d'un poste **actif** lu dans `GET /v1/referentiels/postes`. Un ancien code, un alias ou le libellé du poste est aussi accepté (sans accents ni casse) et enregistré sous le **code actuel**. Un poste inconnu ou désactivé n'est jamais créé : avec un jeton **strict**, l'élément est refusé (`message: "Valeur hors referentiel : code_poste"`) ; avec un jeton **souple**, le champ est ignoré (`champs_ignores: ["code_poste"]`) et le reste est écrit. Comme les autres champs, il ne remplit qu'une fiche **sans poste** : un poste différent déjà présent n'est jamais écrasé (`champs_ignores`). `GET /v1/users` renvoie `code_poste` (null si aucun). 100 caractères au plus en entrée (un code fait 30 caractères au plus).

### Unicité et longueurs maximales

- **Unicité** garantie par la base de données : le `matricule` d'un salarié, le `numero_serie` et l'`identifiant_interne` d'un matériel (sans tenir compte de la casse, valeurs vides ignorées) et le `code` d'une entité ne peuvent pas être utilisés deux fois. Un doublon, y compris issu de deux requêtes simultanées, reçoit un `409`.
- **Longueurs maximales** (caractères) : salarié `matricule` 50, `nom` 200, `prenom` 200, `email` 200, `service` 100 ; matériel `type`, `marque`, `modele`, `numero_serie`, `identifiant_interne` 100 et `notes` 500 par l'API (2 000 dans l'interface), `id_externe` et `entite_code` 100 ; entité `code` 50 et `nom` 200 ; application `nom` 200 et `description` 2 000. Un champ trop long est refusé (`422`).

## Exemples

```bash
TOKEN=kik_xxxxxxxx
URL=https://kikan.entreprise.local/api

# Qui suis-je ?
curl -s -H "Authorization: Bearer $TOKEN" $URL/v1/me

# Simulation puis import d'un lot de matériels
curl -s -X POST "$URL/v1/assets/_batch?dry_run=1" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{
  "items": [
    {"id_externe": "INV-1001", "type": "PC portable", "marque": "Dell", "modele": "Latitude 5540",
     "numero_serie": "ABC123", "entite_code": "NORD"},
    {"id_externe": "INV-1002", "type": "Smartphone", "marque": "Samsung", "modele": "Galaxy A55",
     "numero_serie": "XYZ789", "entite_code": "NORD"}
  ]}'

# Un salarié
curl -s -X PUT "$URL/v1/users/RH-42" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"matricule": "00042", "nom": "Martin", "prenom": "Camille", "email": "camille.martin@entreprise.local", "entite_code": "NORD"}'
```

Réponse d'un lot :

```json
{"simulation": true, "resume": {"cree": 2},
 "resultats": [{"id_externe": "INV-1001", "resultat": "cree", "id": null},
               {"id_externe": "INV-1002", "resultat": "cree", "id": null}]}
```

## Contrat OpenAPI (détail des champs)

Le fichier [`docs/api/openapi-v1.json`](api/openapi-v1.json) est le **contrat de référence** de `/v1` : chaque route avec ses
paramètres, le corps attendu, les **champs de chaque réponse** (modèles de sortie), le **droit exigé** (extension `x-kikan-droit`)
et les erreurs documentées (`401`, `403`, dont le refus d'écriture sur un ticket de sécurité, `404`, `409`, `413`, `422`, `429`, `503`).
Il est **généré depuis le code**, ne décrit que les chemins `/v1`, ne contient ni serveur, ni exemple, ni adresse, et il est
**joint à chaque version GitHub**.

- **Version du contrat** : `info.version` du fichier (aujourd'hui `1.79.0`), aussi renvoyée par `GET /v1/me` (`api_version`). Elle
  est distincte de la version de l'application et suit le versionnement sémantique : version **majeure** pour une rupture (champ
  retiré, type changé, route retirée), **mineure** pour un ajout compatible, **corrective** pour la documentation seule.
  La constante est `API_V1_VERSION` dans `backend/app/routers/api_v1.py`.
- **Garde en CI** (tâche « Contrat API v1 », `scripts/contrat_api_v1.py`) : **oasdiff** compare le fichier de la demande de fusion à
  celui de la branche cible. Une rupture sans montée de la version majeure, ou un ajout (route, paramètre, champ) sans montée de la
  version mineure, fait échouer la CI. Le changement de la seule documentation (titre, description) n'exige rien ; une liste blanche
  étroite et documentée (`CHANGEMENTS_SANS_EFFET_CLIENT` dans `scripts/contrat_api_v1.py`) peut aussi écarter un changement de
  description OpenAPI sans effet client (ex. ajout de `"format": "binary"` par `fastapi` 0.165.2 sur la pièce jointe multipart). Pour la rejouer
  en local : `git show origin/main:docs/api/openapi-v1.json > /tmp/base.json`, puis
  `python scripts/contrat_api_v1.py /tmp/base.json docs/api/openapi-v1.json` (Docker requis) ; `--auto-test` vérifie la garde
  elle-même sur des copies fabriquées. oasdiff (licence Apache-2.0, source officielle `github.com/oasdiff/oasdiff`) tourne dans
  son image Docker officielle `tufin/oasdiff`, figée par empreinte dans le script, sans accès réseau ; Dependabot ne la met pas à
  jour : changer la version et l'empreinte à la main, après un délai de précaution de 7 jours.
- **Mettre à jour le fichier** après toute modification d'une route `/v1`, puis le commiter avec le code :
  ```bash
  docker exec -i kikan-api python - < scripts/export_openapi_v1.py > docs/api/openapi-v1.json
  ```
  `tests/openapi_v1_check.py` (lancé par `tests/run_all.sh`) échoue si le fichier commité diffère de l'export
  (« relancez l'export »), si une route `/v1` n'est pas décrite, si une opération n'a pas de modèle de sortie, si le droit déclaré
  ne correspond pas au droit exigé par le code, si le `403` des tickets de sécurité n'est pas documenté, ou si le document contient
  un exemple, une URL, une adresse e-mail ou IP. Il compare aussi les champs réels de `GET /v1/me` et `GET /v1/tickets/natures`
  au contrat.
- **Guide compact pour LLM** : [`docs/api/guide-llm-v1.md`](api/guide-llm-v1.md), dérivé du même contrat par
  `docker exec -i kikan-api python - --guide < scripts/export_openapi_v1.py > docs/api/guide-llm-v1.md`. Il donne en tête les
  règles transverses (jeton, périmètre et `404`, `dry_run`, `id_externe` idempotent, erreurs, tickets de sécurité, jeton
  assistant et confirmation humaine, routes exclues), puis chaque objet une fois, puis **une ligne par route** (méthode, chemin, droit, entrée,
  sortie, codes d'erreur, rôle) et les valeurs possibles. À donner à un assistant à la place du contrat complet : environ
  **2 000 tokens au lieu d'environ 20 000** (estimation : caractères divisés par 4, affichée par le test). `tests/openapi_v1_check.py`
  échoue s'il n'est pas à jour (« relancez l'export »), s'il manque une route, un droit ou une règle, ou s'il dépasse 20 % du
  contrat.
- **Documentation interactive** : en développement, l'API expose `/docs`, `/redoc` et `/openapi.json`. En **production**, ces trois
  adresses répondent `404` (vérifié par `tests/openapi_v1_check.py`, rejoué en mode production par `tests/run_all.sh`) : le
  fichier commité fait alors foi.

## Couverture des routes de l'application

**Objectif.** Un assistant (LLM) doit pouvoir piloter **l'entièreté de Kikan** par `/v1`, sans connexion MCP : un appel HTTP
décrit par l'OpenAPI coûte moins de tokens que des schémas d'outils MCP chargés à chaque conversation. L'API vise donc une
couverture totale, administration comprise, hors décisions laissées à une personne (`decision-ecran`). Deux limites ne bougent pas : un LLM ne **signe jamais** à la place d'un salarié et ne
**s'attribue jamais de droits** ; toute écriture à effet de bord d'une brique passera par une confirmation humaine prouvée côté
serveur (sous-lot 0c : l'écriture n'a lieu qu'après le clic d'un humain connecté sur une carte rendue par Kikan).

Le fichier [`docs/api/couverture-v1.yml`](api/couverture-v1.yml) dit, pour **chaque route de l'application** (celles de l'interface),
si une brique peut faire la même chose par `/v1`. Il mesure le chemin vers une API complète et sert de garde-fou : une route
ajoutée à l'application sans y être déclarée fait échouer les tests.

Chaque entrée a pour clé `METHODE /chemin`, exactement comme FastAPI la déclare, et **un seul** statut :

| Statut | Forme | Sens |
|---|---|---|
| `v1` | `v1: "PUT /v1/users/{id_externe}"` | Un équivalent `/v1` existe ; le test vérifie que cette cible existe bien. |
| `exclusion` | `exclusion: {categorie: authentification, motif: "..."}` | La route ne sera jamais exposée en `/v1`, pour le motif indiqué. |
| `a_couvrir` | `a_couvrir: {lot: "0d-3"}` | Dette déclarée : la route sera couverte dans le lot indiqué, qui doit figurer dans la clé `lots`. |

Une clé `note` facultative précise un équivalent partiel, un choix de classement ou le risque de la route. Les routes à risque
élevé (suppressions, comptes et rôles, jetons, entités, tickets de sécurité, revues d'accès) portent une note « Risque
élevé » : par `/v1`, elles exigent un droit dédié et la confirmation humaine de 0c.

**Comptes et mots de passe : à l'écran** (décision du 2026-12-23, qui remplace l'accord sous conditions du 2026-11-28). Un
assistant ne crée pas de compte et ne réinitialise pas de mot de passe. Quatre routes produisent un mot de passe provisoire :
création d'un compte (`POST /auth/accounts`), réinitialisation du mot de passe par l'informatique
(`POST /auth/accounts/{account_id}/reset-password`) et les deux routes de compte du portail
(`POST /users/{user_id}/compte-demandeur`, `POST /users/comptes-demandeurs-lot`). Elles sont des exclusions `decision-ecran` :
aucune n'a d'équivalent `/v1`.

**Création de jeton : exclue dans tous les cas.** `POST /integrations/tokens` est une exclusion (catégorie `acces-machine`) : une IA
ne fabrique jamais de nouvel accès machine, même locale, même avec confirmation. Un jeton se crée uniquement par un humain dans
l'interface. Il en va de même du changement de mode (`PUT /integrations/tokens/{token_id}/mode`, exclusion `acces-machine`) : passer
un jeton en souple élargit un accès machine, ce qu'une IA ne fait jamais. La liste des jetons (`GET /integrations/tokens`, métadonnées seulement) et leur révocation
(`POST /integrations/tokens/{token_id}/revoquer`, action défensive) sont couvertes par `GET /v1/jetons` (droit `jetons_lecture`)
et `POST /v1/jetons/{token_id}/revoquer` (droit `jetons_action`, confirmation humaine prouvée).

**Décisions de revue d'accès : humaines.** `POST /revues/{revue_id}/decisions` est une exclusion `signature-humaine` : une décision
de revue est une attestation du réviseur (ISO 27001, A.5.18). Les lectures des revues (liste, accès, anomalies, rapport,
retraits, période) et leur lancement sont couverts (lot 1f) ; la clôture (PDF scellé au nom d'une personne) est une
exclusion `decision-ecran`, comme la confirmation des retraits. Un assistant peut retirer un accès sous confirmation
humaine, mais la confirmation que le retrait est fait reste à l'écran.

**Règle des exclusions.** Une exclusion se limite à ce qu'une machine ne doit jamais faire, ou qui n'a pas de sens par API. Les
catégories forment une liste fermée :

| Catégorie | Contenu |
|---|---|
| `authentification` | connexion par mot de passe, session web, connexion Microsoft 365, son propre mot de passe : une brique s'authentifie par jeton |
| `signature-humaine` | signature du salarié (remise, restitution, échange) et écrans de la tablette qui la précèdent, décision de revue d'accès (attestation du réviseur) : valeur de preuve, geste humain |
| `portail-salarie` | libre-service du salarié connecté, sur son propre espace |
| `technique` | sonde de disponibilité |
| `acces-machine` | création d'un jeton d'API ou changement de son mode : une IA ne fabrique jamais de nouvel accès machine et n'élargit pas celui d'un jeton |
| `suppression-ecran` | suppression définitive d'une machine virtuelle ou d'une source (liste fermée de deux routes) |
| `decision-ecran` | décision laissée à une personne, à l'écran (liste fermée dans le test) : purges RGPD, clôture d'une revue d'accès, réglages Microsoft 365 et annuaire LDAP, activation et désactivation du SSO, migration du stockage, création de compte, réinitialisation d'un mot de passe, liaison et déliaison d'un compte Microsoft 365, suppression d'une entité, confirmation GED, restauration et suppression de la quarantaine, confirmation d'un retrait de droits |

Toute autre route a un équivalent `/v1`. Une route sans équivalent ni exclusion serait `a_couvrir` : il n'y en a aucune.

**Lots.** La clé `lots` du fichier associe chaque code de lot à son objet ; un lot entièrement couvert en est retiré.

| Lot | Objet |
|---|---|
| `0d-1` à `0d-5` | métier : salariés et arrivée, besoins RH, sortie, remise et restitution hors signature, accès applicatifs et report d'échéance ; **tous couverts** (contrats 1.8.0 à 1.12.0), retirés du fichier |
| `1a-referentiels-et-parametrage` | référentiels et catalogues en écriture, coûts, paramètres des tickets, postes, modèle PDF, habillage, chartes ; **couvert** (contrats 1.13.0 à 1.15.0), retiré du fichier |
| `1b-suppressions-et-reforme` | suppression de salariés, de matériels et de pièces jointes, réforme en lot ; **couvert** (contrat 1.27.0), retiré du fichier |
| `1c-tickets-securite` | dossier et qualification des tickets de sécurité ; **couvert** (contrat 1.17.0), retiré du fichier |
| `1d-lectures-statistiques-et-recherche` | lectures complémentaires (fiche matériel, retours en stock, renouvellements, pièce jointe), statistiques, prévisions, rapports, recherche ; **couvert** (contrat 1.16.0), retiré du fichier |
| `1e-comptes-jetons-et-entites` | comptes, rôles, comptes du portail, jetons d'API, entités et périmètres ; lectures des comptes, des jetons et des entités et création d'une entité **couvertes** (contrat 1.26.0, partie 1) ; révocation d'un jeton, désactivation d'un compte, nom et état d'une entité **couverts** (contrat 1.28.0, partie 2) ; la création de compte, le mot de passe, les comptes du portail, la liaison et déliaison SSO et la suppression d'entité sont exclus (à l'écran) ; lot retiré du fichier |
| `1f-rgpd-audit-et-revues` | journal d'audit, RGPD (conservation, purges, quarantaine), revues d'accès ; lectures **couvertes** (contrats 1.18.0 et 1.19.0, parties 1 et 2) et écritures réversibles **couvertes** (contrat 1.24.0, partie 3) ; les quatre purges, la clôture d'une revue, la suppression et la restauration de la quarantaine, la confirmation GED et la confirmation des retraits sont exclues (à l'écran) ; lot retiré du fichier |
| `1g-import-et-connecteurs` | import CSV, GLPI, annuaire LDAP, réglages de la connexion Microsoft 365 ; lectures **couvertes** (contrat 1.21.0, partie 1) et actions **couvertes** sous confirmation prouvée (contrat 1.23.0, partie 2) ; réglages de l'annuaire LDAP et de Microsoft 365, activation et désactivation du SSO exclus (à l'écran) ; lot retiré du fichier |
| `1h-exploitation` | stockage des documents, e-mails, sauvegardes, état du certificat, mise à jour ; lectures **couvertes** (contrat 1.20.0, partie 1) et actions **couvertes** sous confirmation prouvée (contrat 1.22.0, partie 2) ; migration du stockage exclue (à l'écran) ; lot retiré du fichier |

Les lots `1x` viennent après le lot 0 : ils supposent la confirmation prouvée (0c) en place.

### Événements sortants (webhooks) : état et essai couverts (contrat 1.36.0, lot P16b)

`GET /webhooks/etat` et `POST /webhooks/test` (lot P16a, rôle `informatique` à l'écran) ont chacune leur pendant `/v1`,
sur le modèle de l'annuaire LDAP et de l'e-mail de test : `GET /v1/webhooks/etat` (droit `connecteurs_lecture`, portée
globale, lecture tracée) et `POST /v1/webhooks/test` (droit `connecteurs_action`, jeton assistant sous confirmation
prouvée, jeton outil refusé `403`). La simulation n'envoie rien ; au clic, l'envoi passe par la fonction de l'écran et un
échec du destinataire est un échec d'action neutre (`502 action_echouee`). Même limite que l'écran : un test par minute
pour toute l'instance (`429` à la simulation si un test vient d'être fait, avec l'en-tête `Retry-After`).

Le réglage (URL, secret, liste blanche d'hôtes) reste dans l'environnement : aucune route `/v1` ne le modifie. Les deux
routes sont déclarées en `v1` dans [`docs/api/couverture-v1.yml`](api/couverture-v1.yml) ; la catégorie `technique` reste
réservée aux sondes de santé et ce lot ne change pas le seuil `a_couvrir`.

**État au contrat 1.63.0** : aucune entrée `a_couvrir`, seuil à 0. Les décisions laissées à une personne (catégorie `decision-ecran`) sont des exclusions et ne sont plus comptées.

**Seuil.** `seuil_a_couvrir` est le nombre maximal d'entrées `a_couvrir`. Il ne doit **jamais augmenter** : quand un lot couvre des
routes, il passe leurs entrées en `v1` et baisse le seuil dans la même demande de fusion. Les routes `/v1` elles-mêmes et les pages
de documentation générées par FastAPI (`/docs`, `/redoc`, `/openapi.json`) ne figurent pas dans le fichier.

**Contrôle.** `tests/api_couverture_check.py` (lancé par `tests/run_all.sh`) relève toutes les routes réelles de l'application, y
compris celles générées par programme, et échoue si :

- une route n'est pas déclarée ;
- une entrée vise une route qui n'existe plus ;
- une cible `v1` n'existe pas (chemin ou méthode) ;
- le nombre d'entrées `a_couvrir` dépasse le seuil ;
- une entrée est mal formée (aucun statut ou plusieurs, catégorie inconnue, motif vide, lot absent de la clé `lots`, clé en double).

Le test vérifie d'abord le vérificateur lui-même sur une application et un fichier fictifs, puis affiche les totaux
(`v1`, `exclusion`, `a_couvrir` et seuil). Pour le lancer seul : `bash tests/run_all.sh api_couverture_check`.

**Ajouter une route à l'application** : ajouter son entrée dans `docs/api/couverture-v1.yml` dans la même demande de fusion. Une
exclusion n'est admise que dans les catégories ci-dessus et se justifie en revue ; une route laissée `a_couvrir` fait monter
le compte, donc exige de couvrir une autre route, ou une décision explicite de relever le seuil.
