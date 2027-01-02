# Registre des activités de traitement (Article 30 du RGPD) - Application Kikan

> **Modèle fourni avec Kikan (version 0.8.0).** Ce document décrit ce que fait Kikan ; il n'a pas de valeur juridique tant que l'organisation ne l'a pas complété, adapté à son déploiement et fait **valider par son DPO ou son juriste**. Les mentions `[À compléter…]`, `[À décider…]` et `[À vérifier…]` sont à traiter avant usage ; supprimez les rubriques des intégrations que vous n'activez pas (GLPI, SMTP, SharePoint, DocuWare, SSO, API). Les durées de conservation indiquées sont les valeurs **par défaut** de Kikan, réglables dans la page *RGPD*. Kikan n'est pas « certifié RGPD » ni « certifié ISO 27001 » : il facilite la conformité du traitement de l'organisation, qui reste responsable de traitement.

> **Objet du document** : Ce registre recense l'ensemble des traitements de données à caractère personnel mis en œuvre au sein de l'application **Kikan** (*suivi du parc informatique, remise/échange/restitution de matériel signés sur tablette, gestion des accès applicatifs et conformité ISO 27001*), conformément à l'article 30 du Règlement (UE) 2016/679 (RGPD), en s'inspirant des rubriques du modèle de registre de la CNIL.
>
> **Note d'adaptation** : Les mentions entre crochets `[À compléter par l'organisation]` doivent être renseignées par le responsable de traitement ou le DPO de l'entité qui déploie Kikan.
>
> **Mise à jour API `/v1` (contrat `1.20.0`)** : fiche **T-06** ajoutée (jetons d'outil et d'assistant, délégations, confirmations, lectures du journal, des revues, du rapport par matricule, du RGPD et de l'exploitation) ; compléments dans T-03, T-04 et les sections 4, 5 et 6. Les choix de conception de Kikan pour l'API (base légale, hébergement local de l'assistant, matricule dans le rapport `/v1`, jetons d'outil, durée maximale des jetons) ont été **validés par le DPO du projet le 01/12/2026**. Ce registre reste un **modèle** : il ne contient aucune donnée d'une organisation réelle, et l'organisation qui déploie Kikan (responsable de traitement) le reprend avec son DPO, en particulier si elle s'écarte de ces choix.

---

## 1. Identification générale

| Rubrique | Valeur |
|---|---|
| **Nom du logiciel / Système** | **Kikan** (Asset & Access Tracker - hébergement *on-premise*) |
| **Responsable de traitement** | `[Nom de l'organisation / Groupe et filiales]` |
| **Représentant légal** | `[Nom, Prénom, Fonction]` |
| **Délégué à la Protection des Données (DPO)** | `[Nom / Coordonnées du DPO ou Référent RGPD]` |
| **Service gestionnaire (Exploitation)** | Direction / Service Informatique (rôle `informatique`) |
| **Services métiers utilisateurs** | Service Ressources Humaines (rôle `rh`), Service Informatique (`informatique`), Direction / RSSI / Audit (rôle `lecture`) |
| **Mode d'hébergement** | Interne (*On-premise*, conteneurs Docker : `web`, `api`, `db`, `converter`), non exposé sur Internet |
| **Version de Kikan décrite** | 0.8.0 |
| **Date de mise à jour du registre** | `[JJ mois AAAA]` |
| **Analyse d'impact (AIPD)** | `[À définir par votre organisation et son DPO : non jugée nécessaire par défaut car traitement d'outils de travail sans donnée sensible, sans surveillance systématique ni profilage ; à justifier ou à réaliser selon votre contexte]` |

---

## 2. Vue synthétique des fiches de traitement dans Kikan

| Réf. | Intitulé du traitement | Finalité principale | Base légale (Art. 6 RGPD) | Réf. ISO 27001:2022 |
|---|---|---|---|---|
| **T-01** | Gestion du cycle de vie des salariés (Entrée, mobilité, départ) | Identifier les collaborateurs par entité/service, exprimer les besoins de matériel à l'arrivée et préparer la récupération au départ | Intérêt légitime (Art. 6.1.f) / Exécution du contrat de travail (Art. 6.1.b) | A.6.1, A.6.5 |
| **T-02** | Remise, échange et restitution de matériel avec signature électronique (PAdES) | Attribuer le matériel informatique, recueillir l'acceptation de la charte IT et constituer la preuve de remise/échange/restitution | Intérêt légitime (Art. 6.1.f) - Protection des actifs et preuve d'opposabilité | A.5.9, A.5.10, A.5.11 |
| **T-03** | Gestion des droits d'accès applicatifs et campagnes de revue périodique | Tenir le registre des habilitations applicatives par salarié et conduire les revues périodiques de conformité | Intérêt légitime (Art. 6.1.f) - Sécurité du SI et contrôle des accès | A.5.15, A.5.18 |
| **T-04** | Gestion des comptes d'accès à Kikan, authentification et journalisation d'audit | Contrôler l'accès à l'application Kikan (SSO / comptes locaux), cloisonner les droits par entité et tracer les opérations sensibles | Intérêt légitime (Art. 6.1.f) - Sécurité et traçabilité du traitement (Art. 32 RGPD) | A.5.16, A.8.5, A.8.15 |
| **T-05** | Tickets d'assistance, portail salarié et documentation des violations de données (art. 33.5) | Assurer le support informatique interne via le portail salarié ou l'API `/v1`, suivre les incidents de sécurité et documenter les violations de données personnelles | Intérêt légitime (Art. 6.1.f) pour le support ; Obligation légale (Art. 6.1.c + Art. 33.5) pour les violations de données | A.5.24, A.5.25, A.5.26, A.5.28 |
| **T-06** | Accès par l'API `/v1` (jetons d'outil et d'assistant) et lectures de contrôle | Alimenter et lire Kikan depuis des systèmes de l'organisation ou un assistant conversationnel agissant pour une personne connectée ; lire le journal, les revues, le rapport de revue par matricule, l'état RGPD et l'exploitation | Intérêt légitime (Art. 6.1.f) et sécurité du traitement (Art. 32), validé par le DPO du projet le 01/12/2026 | A.5.15, A.8.2, A.8.15, A.8.16 |

---

## 3. Fiches détaillées des activités de traitement

### Fiche T-01 : Gestion du cycle de vie des salariés et des besoins matériels

#### 3.1.1 Finalités et base légale
- **Finalités** :
  - Enregistrer l'arrivée prévue ou effective d'un collaborateur (`prevu`, `actif`) afin d'anticiper son équipement informatique.
  - Exprimer les souhaits de matériel à l'embauche (catégorie et gamme souhaitée) et suivre le parcours d'arrivée (`/arrivee/:id`).
  - Synchroniser le référentiel des salariés avec l'outil de gestion de parc **GLPI** ou par import CSV/Excel contrôlé.
  - Déclarer le départ d'un collaborateur (`en_depart`), suivre le parcours de départ (`/depart/:id`), déclencher les alertes de récupération du matériel et passer le collaborateur au statut `sorti`.
  - Clôturer un départ sans matériel à récupérer (`POST /lifecycle/depart/{user_id}/cloturer`, rôles `rh` et `informatique`) : le salarié `en_depart` qui ne détient plus aucun matériel passe au statut `sorti`.
- **Base légale** :
  - **Intérêt légitime de l'employeur** (Art. 6.1.f RGPD) : bonne organisation matérielle de l'entreprise, dotation des outils de travail et préservation du patrimoine informatique lors des départs.
  - **Exécution du contrat de travail** (Art. 6.1.b RGPD) : fourniture des moyens nécessaires à l'exercice des fonctions.

#### 3.1.2 Catégories de personnes concernées
- Salariés, futurs embauchés (statut `prevu`), stagiaires, alternants et prestataires équipés par l'organisation ou ses filiales.

#### 3.1.3 Catégories de données personnelles traitées
| Catégorie | Champs dans Kikan (`users`, `besoins`, `external_links`) | Caractère obligatoire / facultatif |
|---|---|---|
| **Identité professionnelle** | `nom`, `prenom`, `acronyme` (3 lettres générées pour le nommage des PDF), `matricule` | Nom et prénom obligatoires ; matricule facultatif |
| **Coordonnées professionnelles** | `email` professionnel | Facultatif |
| **Rattachement organisationnel** | `entite_id` (filiale / entité), `service` (département) | Facultatif (recommandé pour le cloisonnement par entité) |
| **Cycle de vie contractuel** | `statut` (`prevu`, `actif`, `en_depart`, `sorti`), `date_arrivee`, `date_sortie` | Statut obligatoire ; dates selon l'événement. `date_sortie` est facultative et n'est pas renseignée par la clôture de départ : sans elle, la durée de conservation après sortie ne court pas (voir section 4) |
| **Première connexion au portail** | `premiere_liaison_jusqu_au` (date limite de rattachement à l'annuaire), `premiere_liaison_autorisee` (autorisation donnée par l'informatique, oui ou non) | Automatique ; effacée à la première connexion ou au départ déclaré |
| **Besoins d'équipement** | `type` (catégorie de matériel), `gamme`, `quantite`, `commentaire`, `date_souhaitee`, `statut` du besoin | Lié au souhait d'entrée |
| **Identifiants techniques tiers** | `externe_id` (identifiant utilisateur dans GLPI si le connecteur GLPI est utilisé) | Automatique si synchro GLPI |

> **Données sensibles (Art. 9 RGPD)** : **Aucune**. Kikan ne traite ni NIR (numéro de sécurité sociale), ni donnée de santé, ni donnée personnelle privée (pas d'adresse postale ni de téléphone personnel).

#### 3.1.4 Destinataires habilités
- **Service RH** (rôle `rh`) : lecture et écriture limitées aux salariés de son **périmètre d'entités** (`account_scopes`). Dans les parcours guidés (`/depart/:id`), le matricule et l'e-mail sont masqués par minimisation.
- **Service Informatique** (rôle `informatique`) : accès global pour la préparation du matériel, la gestion du parc et la purge RGPD. Seul rôle autorisé à enregistrer un constat de non-restitution (voir fiche T-02).
- **Direction / RSSI / Contrôle interne** (rôle `lecture`) : consultation en lecture seule, limitée à son périmètre d'entités.

---

### Fiche T-02 : Remise, échange (renouvellement) et restitution de matériel signés sur tablette

#### 3.2.1 Finalités et base légale
- **Finalités** :
  - Tracer les équipements informatiques (`assets`) confiés à chaque salarié (ordinateurs, smartphones, écrans, accessoires).
  - Recueillir sur tablette la **signature manuscrite** du salarié lors de la remise initiale, du renouvellement (échange en un seul acte) et de la restitution de départ.
  - Annexer et rendre opposable la **Charte informatique** en vigueur au moment de la remise.
  - Générer un **document PDF scellé cryptographiquement (PAdES)** avec horodatage RFC 3161 et faisceau de preuves.
  - Constater qu'un matériel n'a pas pu être récupéré au départ d'un salarié (`POST /lifecycle/non-restitue`, rôle `informatique` seul, salarié `en_depart`) : le matériel passe au statut `non_restitue`, sort des détentions du salarié, des rappels et des renouvellements, mais reste dans l'inventaire. Si le salarié ne détient plus rien, il passe au statut `sorti`.
- **Base légale** :
  - **Intérêt légitime de l'employeur** (Art. 6.1.f RGPD) : traçabilité du patrimoine matériel (ISO 27001 A.5.9 / A.5.11) et preuve de prise de connaissance des règles d'usage sécurité (A.5.10).

#### 3.2.2 Catégories de données personnelles traitées
| Catégorie | Données enregistrées (`assignments`, `signatures`, PDF scellés) | Détail de minimisation dans Kikan |
|---|---|---|
| **Détention de matériel** | Liste des actifs affectés (`type`, `marque`, `modele`, `numero_serie`, `identifiant_interne`), `date_remise`, `date_retour`, `date_restitution` | Les statistiques et prévisions budgétaires (`/previsions`) n'exposent aucune donnée de salarié |
| **Signature manuscrite** | Image PNG du tracé apposé au doigt ou au stylet sur la tablette | **Non stockée en base de données** : l'image est assainie (sans métadonnées), insérée uniquement dans le PDF scellé, puis détruite de la mémoire. La base ne conserve que le nombre de traits, la durée en ms et l'empreinte SHA-256. Ces éléments servent de preuve de l'acte de signature ; ils ne sont pas utilisés pour identifier ou authentifier la personne (pas de traitement biométrique) |
| **Faisceau de preuves (`audit_json`)** | Nom et prénom du signataire (déduits de sa fiche, jamais saisis librement), compte témoin (admin IT ou RH connecté), adresse IP du terminal de signature, User-Agent, horodatage UTC / TSA, empreintes SHA-256 du document, de la charte et des accès | Figé à la signature ; toute modification ultérieure du PDF invalide le sceau PAdES |
| **Constat de non-restitution** *(version 0.8.0, migration `0023`)* | Sur la ligne d'affectation (`assignment_assets`) : `non_restitue_le` (date et heure du constat) et `motif_non_restitution` (liste fermée : `perte`, `vol`, `refus_de_restituer`, `salarie_injoignable`, `autre` ; **aucun texte libre**) | Une donnée par matériel concerné. Le PDF scellé d'origine n'est pas modifié. Le motif (`refus_de_restituer`, `salarie_injoignable`) décrit un comportement du salarié : il est réservé à l'informatique et n'est affiché ni aux rôles `rh` et `lecture` ni dans l'entrée datée du parcours de départ (le code du motif figure toutefois dans le journal d'audit, rattaché à un identifiant technique de salarié et non à son nom) |
| **Document PDF scellé** | Fichier nommé `AAAA_MM_JJ_NOM_PRENOM_ACR_NNN.pdf` stocké dans le moteur configuré (`local`, `smb`, `webdav`, `sharepoint` ou `docuware`) | Empreinte SHA-256 vérifiée à chaque dépôt et à chaque lecture |

#### 3.2.3 Destinataires et stockage externe éventuel
- **Interne** : Service Informatique, Service RH (dans son périmètre d'entités), Rôle Lecture (dans son périmètre).
- **Constat de non-restitution** : le motif et la liste des matériels non restitués (avec numéro de série) sont visibles du rôle `informatique` seul. Les rôles `rh` et `lecture` (dans leur périmètre) voient seulement l'existence d'un constat (nombre de matériels, entrée datée du parcours de départ sans motif). Le matricule et l'e-mail ne sont jamais affichés dans ce parcours.
- **Moteur de stockage documentaire configuré** (un seul actif à la fois) :
  - *Volume local Docker*, *Partage réseau SMB 3* ou *WebDAV interne* ;
  - Ou *SharePoint Online* (Microsoft Graph API, permission restreinte `Sites.Selected`) ;
  - Ou *DocuWare* (API REST ; aucune donnée nominative n'est transmise dans les champs d'index sans association explicite par l'administrateur).

---

### Fiche T-03 : Gestion des accès applicatifs et campagnes de revue des droits (ISO 27001 A.5.18)

#### 3.3.1 Finalités et base légale
- **Finalités** :
  - Documenter les applications métier auxquelles chaque salarié est habilité (`user_applications`), avec le niveau de profil/droits attendu.
  - Détecter automatiquement les anomalies d'accès (accès restés actifs pour un salarié `sorti`, dont la date de sortie est dépassée, ou vers une application désactivée).
  - Organiser des campagnes périodiques de revue des droits d'accès (`revues_acces`, `revue_lignes`), recueillir les décisions (« Maintenir » / « À retirer »), suivre la confirmation des retraits par l'IT et produire un **rapport de clôture PDF scellé**.
- **Base légale** :
  - **Intérêt légitime** (Art. 6.1.f RGPD) et **obligation de sécurité des traitements** (Art. 32 RGPD) : maîtrise des habilitations d'accès aux systèmes d'information contenant des données de l'entreprise.

#### 3.3.2 Catégories de données personnelles traitées
- **Habilitations (`user_applications`)** : identifiant du salarié (`user_id`), application (`application_id`), statut d'accès (`acces` oui/non), précision/profil (`note`), auteur de l'attribution (`attribue_par`), date de mise à jour (`date_maj`).
- **Campagnes de revue (`revue_lignes` et rapport PDF scellé)** :
  - En base pendant la campagne : `user_id`, `matricule`, `entite_id`, `application`, `decision`, `commentaire`, `decide_par`, `decide_le`, `retrait_par`, `retrait_le`.
  - **Minimisation dans le rapport PDF scellé de clôture** : le rapport PDF scellé ne mentionne les salariés **que par leur matricule** (jamais leur nom ni leur prénom), ce qui permet de conserver la preuve d'audit ISO 27001 même après la purge RGPD du salarié.
  - **Rapport lu par l'API `/v1`** (`GET /v1/revues/{revue_id}/rapport`, voir fiche T-06) : mêmes lignes que le PDF, désignées par **matricule**, sans nom, précision, commentaire ni compte du réviseur, et seulement après vérification de l'empreinte du PDF scellé. Le matricule reste un identifiant indirect ; son maintien dans le rapport `/v1` a été validé par le DPO du projet le 01/12/2026.
  - **Intégrité du rapport** : un PDF scellé altéré n'est plus servi (`409`) ; la détection est tracée et l'informatique reçoit une alerte e-mail sans donnée de salarié (une par revue et par 24 h).

---

### Fiche T-04 : Gestion des comptes d'accès à Kikan, authentification et journal d'audit

#### 3.4.1 Finalités et base légale
- **Finalités** :
  - Gérer les comptes nominatifs des opérateurs de l'application (équipes Informatique, RH, Lecture seule). *Note : les salariés équipés ne disposent pas de compte de connexion à Kikan.*
  - Authentifier les opérateurs via **SSO Microsoft 365 (Entra ID)** (OpenID Connect + PKCE) ou par mot de passe local (comptes de secours *break-glass*).
  - Tracer les connexions, échecs d'authentification, refus d'accès (401/403) et actions d'écriture dans un journal d'audit (`audit_log`) dont la durée de conservation est paramétrable dans la page *RGPD* (`retention_audit_mois` : `12` mois sur une installation neuve, `6` à `120` mois ou `0` = illimitée, valeur que garde une installation antérieure sans réglage ; purge manuelle confirmée).
- **Base légale** :
  - **Intérêt légitime** (Art. 6.1.f RGPD) et **sécurité du traitement** (Art. 32 RGPD) : imputabilité des actions d'administration et détection des tentatives d'intrusion.

#### 3.4.2 Catégories de données personnelles traitées
| Catégorie | Champs dans Kikan (`accounts`, `audit_log`, `reminder_sent`) | Mesures de minimisation (Privacy by Design) |
|---|---|---|
| **Identité du compte opérateur** | `username`, `nom_affiche`, `email`, `role` (`informatique`, `rh`, `lecture`), `portee_globale`, `account_scopes` | Comptes strictement nominatifs |
| **Données d'authentification** | `hashed_password` (bcrypt), `sso_oid` (identifiant immuable Entra ID), `sso_upn`, `derniere_connexion`, `token_epoch` | Mot de passe jamais stocké en clair ; jetons de réinitialisation et d'API stockés uniquement sous forme d'empreinte SHA-256 |
| **Journal d'audit (`audit_log`)** | `ts` (horodatage UTC), `actor` (identifiant du compte), `action`, `target`, `status` (code HTTP), `ip` (adresse IP), `detail` | **Zéro donnée personnelle de salarié dans le journal** : lors d'une création, modification, suppression en lot ou purge RGPD, seuls l'identifiant technique (`users/{id}`), les noms des colonnes modifiées, des compteurs chiffrés et les empreintes SHA-256 des PDF sont journalisés |
| **Tentatives sur compte inconnu** | `actor` sous la forme `inconnu:<empreinte_HMAC_12_car>` | Si un utilisateur saisit par erreur un nom, un e-mail tiers ou un mot de passe dans le champ identifiant, **la chaîne saisie n'est jamais enregistrée** : seule une empreinte HMAC irréversible est tracée |
| **Activité et identifiant SSO (UPN) des connexions** *(documentation de l'existant, décision du DPO du 12/12/2026)* | Dans `audit_log` : `ts`, `ip`, `actor` (compte), `action` (`sso_login_ok`, `sso_test_ok`, `compte_lie_sso`, `login_ok`), `detail` = UPN Microsoft d'un compte opérateur (SSO seulement ; LDAP : `detail` = `ldap`, sans UPN) ; `derniere_connexion` sur le compte | Finalité : non-répudiation et sécurité (qui s'est connecté, quand, par quel annuaire), base légale de la fiche (art. 6.1.f et 32) ; **aucune donnée nouvelle** ; compte demandeur : pseudonyme `dem-<id>`, jamais d'UPN ; lecture réservée au rôle `informatique`, `detail` exclu de `GET /v1/audit` et du SIEM ; conservation = celle d'`audit_log` (`retention_audit_mois`) ; effacement = purge du journal (`POST /rgpd/purge-audit`). Le champ technique `code` des erreurs hors `/v1` ne contient aucune donnée personnelle |
| **Rappels par e-mail (`reminder_sent`)** | `kind`, `cle`, `destinataire` (e-mail de l'opérateur), `envoye_le` | Les e-mails de rappel RGPD et de revue ne contiennent que des **compteurs**, jamais de noms de salariés |
| **Exports de données personnelles faits à l'écran** | Dans `audit_log` : `ts`, `actor` (compte), `action` (`export_detentions`, `export_acces`, `export_revue_rapport`, `export_remise_document`), `target` (identifiant technique de la revue ou de la remise), `detail` (format, nombre de lignes, filtre actif ou non, identifiants des entités du compte) | Finalité : savoir quel compte a sorti des données personnelles (Art. 32). Ni nom, ni matricule, ni valeur de filtre, ni adresse IP. Lecture : rôle `informatique`, et jetons autorisés à lire le journal (`GET /v1/audit`, sans `detail`) ; si l'envoi au SIEM est activé, `actor`, `action`, `target` et `status` partent au collecteur, sans `detail`. Conservation et effacement : ceux du journal (`retention_audit_mois`). Sans trace possible, l'export est refusé (`503`) |
| **Traces de l'API `/v1`** | `actor` = `api:<nom du jeton>`, compte délégant et numéro de délégation pour un assistant, `confirme_par` pour une écriture confirmée ; lectures du journal, des revues, du rapport, du RGPD et de l'exploitation (actions `api_*`) | Gabarit de route seulement, aucune donnée de salarié ; le journal lu par l'API (`GET /v1/audit`) ne donne ni adresse IP ni détail (fiche T-06) |
| **Alerte de rapport de revue altéré** | `revue_rapport_altere` (revue, compte ou jeton, statut `409`), `revue_rapport_altere_alerte` (nombre de destinataires), `revue_rapport_alerte_echec` (type d'erreur) | Ni nom, ni matricule, ni titre, ni adresse ; e-mail aux comptes informatique limité au numéro de revue, à la date et à un lien |
| **Chaînage du journal d'audit** *(contrat `/v1` `1.31.0`, migration `0040`)* | `chaine_seq`, `chaine_precedent`, `chaine_empreinte` sur `audit_log` ; table `audit_ancres` (compteurs et empreintes à chaque purge du journal) ; vérification `GET /audit/integrite`, `GET /v1/audit/integrite` | Aucune donnée personnelle ajoutée : numéros et empreintes HMAC-SHA-256 seulement ; les colonnes suivent la conservation de `audit_log`, les ancres ne contiennent ni compte, ni adresse, ni détail ; la vérification renvoie des compteurs et l'identifiant technique de la première rupture |
| **Reprise de la purge du journal après une rupture** *(contrat `/v1` `1.53.0`, sans migration)* | Entrée `audit_chaine_reprise` de `audit_log` : identifiant du compte `informatique` **déclaré** par l'opérateur, date, motif (10 à 200 caractères), état constaté (type de rupture, identifiant technique, compteurs) | Finalité : prouver pourquoi des entrées d'un journal abîmé ont été effacées. Commande du serveur seulement ; **ne mettre aucune donnée personnelle dans le motif** (rappelé à la saisie) ; visible du rôle `informatique` ; le motif n'est transmis ni à `/v1` ni au SIEM, l'identifiant du compte déclaré l'est (champ `target`) |
| **Transmission du journal à un SIEM** *(facultative, désactivée par défaut, `KIKAN_SIEM_ACTIF`)* | Pour chaque entrée : `id`, `ts`, `actor` (identifiant du compte ou du jeton), `action`, `target`, `status`, `ip`, `confirme_par`, numéro et empreinte de chaînage ; **jamais** `detail`, mot de passe, jeton ni corps de requête | **Transfert à un destinataire** : le collecteur SIEM de l'organisation, configuré par l'administrateur système dans `.env` seulement (jamais par l'interface), en TLS de préférence ; à mentionner dans la section destinataires et à rattacher à la base légale de la fiche (sécurité du traitement, Art. 32) ; la durée de conservation et l'effacement côté SIEM relèvent de l'organisation, car la purge de `audit_log` n'efface pas les trames déjà transmises |

---

### Fiche T-05 : Tickets d'assistance, portail salarié et documentation des violations de données (art. 33.5)

#### 3.5.1 Finalités et base légale
- **Finalités** :
  - Recueillir et traiter les demandes d'assistance informatique des salariés via le portail salarié (rôle `demandeur`) ou via l'API d'intégration `/v1`.
  - Suivre les échanges (commentaires publics, notes internes IT), pièces jointes, statuts et indicateurs de support (MTTA / MTTR).
  - Qualifier les incidents de sécurité (`signale` / `incident`) et tenir la documentation interne des violations de données personnelles (analyse de cause racine, actions correctives, suivi de notification à la CNIL sous 72 h par le responsable de traitement).
- **Base légale proposée** `[À définir par votre organisation et son DPO - durées réglables dans la page RGPD : retention_tickets_clos_mois, retention_violations_mois, retention_stats_tickets_mois]` :
  - **Intérêt légitime** (Art. 6.1.f RGPD) pour le support informatique interne et le maintien en condition opérationnelle des outils de travail.
  - **Obligation légale** (Art. 6.1.c et Art. 33.5 RGPD) pour la documentation interne de toute violation de données personnelles et le suivi de notification à l'autorité de contrôle (Art. 33.1).

#### 3.5.2 Personnes concernées
- Salariés actifs demandeurs d'assistance (disposant d'un compte portail `demandeur` local, SSO ou LDAP), et opérateurs informatiques traitant les tickets.

#### 3.5.3 Catégories de données personnelles traitées
| Catégorie | Champs dans Kikan (`tickets`, `ticket_comments`, `attachments`, `ticket_security_details`) | Mesures de minimisation (Privacy by Design) |
|---|---|---|
| **Demandeur et rattachement** | `user_id`, `entite_id`, `asset_id`, `assignment_id`, `canal`, `demandeur_verifie` | Un salarié `demandeur` n'accède qu'à ses propres tickets et son propre matériel ; son compte portail est supprimé lors de sa purge RGPD |
| **Contenu des tickets et échanges** | `reference`, `titre`, `description`, `nature_code`, `criticite`, `statut`, commentaires publics et notes internes (`interne = true`) | Consigne d'éviter toute donnée personnelle superflue ou sensible dans les textes libres ; notes internes invisibles du demandeur ; noms d'auteurs IT anonymisés en « Support informatique » côté portail |
| **Fiche du correctif** | `ticket_correctifs` : `lien`, `titre`, `applicabilite`, `analyse`, `contournement`, `correctif_disponible` | Aucune donnée personnelle attendue (consigne à l'écran) ; rôle `informatique` seul ; textes et lien effacés à l'anonymisation du ticket |
| **Appareils d'un correctif** | `ticket_correctif_appareils` : matériel ou `libelle`, `pilote`, `etat`, `resultat_le`, compte du technicien ; `ticket_correctifs.outil` | Aucun nom de salarié recopié ; rôle `informatique` seul (périmètre d'entités) ; lignes et outil supprimés à l'anonymisation du ticket, seuls des nombres restent |
| **Regroupement de campagne (mails identiques)** | `tickets.empreinte_campagne` (HMAC non réversible sans la clé du serveur, effacé à la résolution, à la clôture et à l'anonymisation), `tickets.nb_mails` (compteur), `ticket_mails_regroupes` (`id_externe` haché du mail, système, date de réception ; ni expéditeur, ni objet, ni texte) | Actif par défaut à partir de 5 tickets identiques (fenêtre 48 h, réglable, désactivable) ; aucune adresse, aucun objet ni texte écrits pour regrouper ni dans le journal d'audit ; lignes supprimées avec l'anonymisation du ticket parent ; `nb_mails` visible de l'informatique et des jetons `tickets_lecture` seulement |
| **Suspicion de sécurité (mail vers ticket)** | `tickets.suspicion_securite` (`aucune`, `phishing`, `vol` : une catégorie par ticket, distincte du niveau de sécurité) | Posée à la création par l'analyse d'un mail (canal e-mail, jeton outil) ; compte dans « Sécurité à qualifier » sans niveau, alerte ni masquage ; lue par l'informatique seulement ; remise à `aucune` à la qualification, au passage en « signalé » par une modification du ticket, et pour les tickets existants par la migration `0044` (ancienne valeur gardée dans le journal d'audit à chaque fois, entrée chaînée, sans donnée personnelle), à l'effacement (`DELETE /tickets/{id}/securite/suspicion`) et à l'anonymisation du ticket ; aucune adresse ni objet dans le journal d'audit |
| **Anti-inondation des notifications (compteurs techniques, migration `0043`)** | Tables `echeance_notification` (clé opaque `cle`, fin de fenêtre `expire_le`) et `compteur_envoi` (`categorie`, `fenetre_debut`, `nombre`) | Clé = condensat HMAC-SHA-256 (clé secrète applicative) : jamais d'adresse, d'objet ni de texte de mail, non ré-identifiable sans la clé de l'installation ; aucune route ne les expose ; une heure pour un seau, 60 min (réglable) à 24 h pour une échéance ; purge par lots bornés au planificateur ; entrées d'audit `ticket_plafond_email`, `ticket_creation_plafond_refusee` et `notifications_plafond` sans adresse (identifiant interne `salarie#N`, jeton ou catégorie) |
| **Pièces jointes** | Fichiers déposés (`display_name`, `mime_type`, `size_bytes`, `sha256`, `storage_ref`) | Formats restreints (PNG, JPEG, WEBP ré-encodés sans EXIF, PDF, TXT/LOG ; blocage SVG/HTML/JS/archives/exécutables), plafond 5 PJ/ticket et taille bornée, téléchargement forcé en `attachment` + `nosniff` |
| **Tickets sécurité et violations (`ticket_security_details`)** | `niveau_securite` (`signale`, `incident`, `sans_suite`), `sous_categorie`, `violation_potentielle`, `cause_racine`, `actions_correctives`, dates de notification DPO / CNIL | Accès strictement réservé au rôle `informatique` ; texte libre, commentaires, pièces jointes et dossier sécurité totalement masqués sur l'API `/v1` (`texte_masque: true`, écritures refusées en `403`) |

#### 3.5.4 Destinataires habilités et cloisonnement
- **Service Informatique** (rôle `informatique`) : accès complet aux tickets, notes internes et dossiers sécurité, avec cloisonnement par entité si le compte n'a pas la portée globale.
- **Salarié demandeur** (rôle `demandeur`) : accès strictement limité par liste blanche (`ALLOWED_FOR_DEMANDEUR`) à ses propres tickets (sans notes internes ni dossier sécurité) et à son propre matériel.
- **Rôles `rh` et `lecture`** : aucun accès aux tickets (`403` sur toutes les routes `/tickets/*`).
- **Systèmes externes (`/v1`)** : accès limité au périmètre d'entités et aux droits du jeton (`tickets_lecture`, `tickets_ecriture`, `tickets_interne`) ; masquage complet et blocage en écriture (`403`) des tickets `signale` et `incident`.

#### 3.5.5 Durées de conservation et mesures de sécurité
- **Tickets clos (`ferme` ou `annule`)** : **24 mois par défaut** (réglable de 0 à 120 mois dans la page *RGPD*), puis anonymisation (`POST /rgpd/purge-tickets` : suppression des commentaires et liens externes, mise en quarantaine `A_PURGER/` des pièces jointes sans restauration possible, effacement des textes libres et liens nominatifs, référence remplacée par `ANON-<id>`). La purge d'un salarié sorti anonymise immédiatement tous ses tickets.
- **Violations de données (art. 33.5)** : **60 mois par défaut** (réglable de 12 à 120 mois dans la page *RGPD*) pour la conservation des champs d'analyse (`cause_racine`, `actions_correctives`) et dates exactes sur les dossiers avec violation potentielle ; rappel quotidien de suivi du délai de 72 h si la notification DPO n'est pas renseignée.
- **Statistiques anonymes de tickets** : **60 mois par défaut** (réglable de 12 à 120 mois, jamais inférieur à la durée des tickets clos), puis suppression définitive (`POST /rgpd/purge-stats-tickets`).
- **Sécurité et traçabilité** : journalisation des actions et purges par compteurs ou pseudonyme `dem-<id>` sans donnée personnelle de salarié ; notifications e-mail sans titre ni texte du ticket.

---

### Fiche T-06 : Accès par l'API `/v1`, jetons d'outil et d'assistant, lectures de contrôle (journal, revues, RGPD, exploitation)

> **Ajoutée pour l'API `/v1` (contrat `1.20.0`, publiée avec la 0.10.0-rc.3).** Les choix de cette fiche ont été **validés par le DPO du projet le 01/12/2026** pour la conception de Kikan. L'organisation qui déploie Kikan reste responsable de traitement : elle reprend la fiche avec son DPO et la modifie si son usage diffère (autre hébergement de l'assistant, autres jetons, autre durée).

#### 3.6.1 Finalités et base légale
- **Finalités** :
  - Permettre à des **systèmes de l'organisation** (outil de gestion de parc, annuaire, scripts) de lire et d'alimenter Kikan sans saisie manuelle, avec un **jeton d'outil** nominatif, expirable et limité à des droits et à un périmètre d'entités.
  - Permettre à un **assistant conversationnel** (LLM) d'agir **pour une personne connectée** qui lui confie la conversation : **jeton d'assistant** et **délégation** de 30 minutes au plus par défaut (réglable de 5 à 240 min). L'assistant n'écrit jamais seul : chaque écriture est une **confirmation** que la personne valide d'un clic dans Kikan.
  - Donner aux équipes informatique des **lectures de contrôle** :
    - le journal d'audit (`GET /v1/audit`) ;
    - les revues d'accès, leurs retraits et leur période (`GET /v1/revues*`) ;
    - le **rapport d'une revue clôturée vérifié contre l'empreinte du PDF scellé**, lignes désignées par **matricule** (`GET /v1/revues/{revue_id}/rapport`) ;
    - la conservation et l'état de la purge RGPD, en comptes seulement (`GET /v1/rgpd/*`) ;
    - l'état d'exploitation : certificat, stockage, sauvegardes, e-mails, version (`GET /v1/parametres/etat`, `/v1/stockage/etat`, `/v1/sauvegardes/etat`, `/v1/emails/*`, `/v1/apropos*`).
  - Faire **agir** l'assistant sur l'exploitation et les connecteurs, toujours après le clic d'une personne : tests et dépôts du stockage, réglages des rappels, e-mail de test, cycle d'envoi, import d'un fichier et son annulation, réglages, tests, import et export GLPI, tests de l'annuaire LDAP et de Microsoft 365 (détail en 3.6.7).
  - Tracer chaque lecture et chaque écriture faite par l'API (imputabilité), et alerter l'informatique si un rapport scellé de revue est trouvé altéré.
- **Base légale** (validé par le DPO du projet le 01/12/2026) :
  - **Intérêt légitime** (Art. 6.1.f RGPD) : piloter l'application par l'API dans le but d'automatiser des actions (gestion du parc et des habilitations sans ressaisie). Intérêt poursuivi : gagner en performance et en souplesse, pour toute l'équipe et pour l'entreprise qui utilise ces interconnexions. Les garanties qui limitent l'atteinte aux personnes concernées (droits et périmètre de chaque jeton, durée limitée, aucun texte libre sensible, traces) sont décrites en 3.6.3 à 3.6.6.
  - **Obligation de sécurité du traitement** (Art. 32 RGPD) pour le journal d'audit, le rapport de revue vérifié, l'alerte d'altération et les lectures d'exploitation.
  - **Assistant conversationnel** : le choix de conception de Kikan est un assistant **hébergé localement**, dans l'infrastructure de l'organisation : **aucun transfert hors UE, aucun sous-traitant** (validé par le DPO du projet le 01/12/2026). Une installation qui changerait d'hébergement (fournisseur externe, cloud) doit refaire l'analyse (sous-traitance art. 28, transferts hors UE, conservation des conversations chez le fournisseur) et mettre à jour son AIPD.

#### 3.6.2 Personnes concernées
- **Salariés** dont les données sont lues ou écrites par l'API, dans les limites des droits du jeton : identité professionnelle, matériel, accès applicatifs, matricule dans le rapport de revue.
- **Opérateurs Kikan** : créateurs des jetons, personnes qui délèguent une conversation et valident les confirmations. Ils apparaissent dans le journal d'audit.
- **Hébergement des jetons** (migration `0038`) :
  - un jeton peut être lié à des adresses IP ; c'est obligatoire pour un jeton « local », la brique d'IA de l'organisation ;
  - ces adresses sont celles de **serveurs**, pas de personnes : elles ne sont pas des données personnelles ;
  - en revanche, un appel refusé hors liste trace l'adresse vue, qui peut être celle du poste d'une personne : c'est une
    donnée personnelle indirecte, conservée comme le reste du journal d'audit (`retention_audit_mois`), au plus 10 traces par
    minute et par jeton.

#### 3.6.3 Catégories de données personnelles traitées
| Catégorie | Données (tables ou réponses `/v1`) | Mesures de minimisation |
|---|---|---|
| **Jetons d'API** (`api_tokens`) | Nom du jeton, préfixe, droits, usage (`outil` ou `assistant`), rôles délégants, portée, date d'expiration, compte créateur (`cree_par`, `cree_par_account_id`) | Jeton stocké uniquement sous forme d'empreinte SHA-256 ; durée de vie 1 à 365 jours par défaut (plafond et durée proposée de 90 jours réglables dans *Paramétrage > Intégrations*), sans prolongation ; droits sensibles jamais cochés par défaut |
| **Délégations** (`api_delegations`) | Compte qui délègue, jeton, session (`jti`, version de session), dates de création, d'expiration et de fin, motif de fin (terminée, coupée, remplacée : aucune donnée de personne) | Secret stocké sous forme d'empreinte ; 30 minutes au plus par défaut (réglable de 5 à 240 min), jamais au-delà de la session ; motif de fin lisible 10 minutes par défaut (réglable de 1 à 60 min) ; **supprimées 24 h par défaut (réglable de 1 à 168 h) après expiration** |
| **Confirmations** (`confirmations`) | Opération, cible (`id_externe`, qui peut être nominatif), contenu normalisé (peut contenir l'identité d'un futur salarié), empreinte, statut, comptes | Contenu **et cible effacés** dès que la confirmation n'est plus en attente (validité 5 minutes par défaut, réglable de 1 à 60 min ; si personne n'agit, effacement à la première lecture après l'échéance ou au passage suivant du planificateur toutes les 5 minutes ; si Kikan est arrêté ou son planificateur coupé, au premier passage après la reprise) ; ligne **supprimée 24 h par défaut (réglable de 1 à 168 h) après sa création** |
| **Traces des lectures de données personnelles** (contrats `1.65.0` à `1.67.0` : lectures déjà tracées (documents, journal, revues, RGPD, comptes, etc.), salariés, parcours, matériel détenu, recherche, remises, besoins, demandes de postes, détail d'une machine virtuelle, tickets, liste des pièces jointes) | Nom et identifiant du jeton, adresse IP de l'appelant, compte délégant et délégation, identifiants internes des salariés lus et de l'objet lu (pseudonymes), nombre d'éléments, présence d'un filtre ; une entrée par appel | Jamais de nom, de matricule, d'e-mail, d'identifiant externe ni de terme cherché ; au-delà de 50 salariés, seuls le premier et le dernier identifiant. Sans trace, la donnée n'est pas rendue (`503`). `GET /v1/audit` ne donne ni adresse IP ni détail ; l'export SIEM facultatif reçoit l'adresse IP et la cible, sans détail. Durée et effacement : ceux du journal d'audit |
| **Lectures et écritures `/v1`** (réponses) | Selon le droit : salariés, matériel, accès, tickets, besoins, postes, chartes. Chaque famille a sa liste de champs fermée (`*_regles.py`) | Les champs de chaque réponse sont choisis par le serveur. Pas de texte libre sensible (dossiers sécurité, commentaires des revues), pas de note libre pour les rôles qui ne la voient pas à l'écran |
| **Journal d'audit lu par l'API** (`GET /v1/audit`, droit `audit_lecture`) | Horodatage, compte ou jeton auteur, action, cible technique, statut | **Sans adresse IP ni détail libre** ; portée globale exigée |
| **Rapport de revue par matricule** (`GET /v1/revues/{revue_id}/rapport`, droit `revues_rapport_lecture`) | Matricule, application, entité (identifiant), anomalie (libellé fixe), décision, date de décision | **Ni nom, ni précision, ni commentaire, ni compte du réviseur.** Le matricule est un identifiant indirect, gardé parce que le PDF scellé désigne les salariés par matricule : il permet de rapprocher une ligne du PDF. Choix accepté pour le projet (#322, choix (a)) à condition que ce registre le mentionne, puis validé par le DPO du projet le 01/12/2026 |
| **Lectures RGPD** (`GET /v1/rgpd/*`, droit `rgpd_lecture`) | Durées de conservation, comptes de la purge par catégorie, documents à supprimer (statut, moteur, échéance, empreinte) | **Comptes seulement** : jamais la liste nominative des salariés à purger, ni la référence de stockage d'un document (son nom de fichier contient le nom du salarié) |
| **Lectures d'exploitation** (`/v1/parametres/etat`, `/v1/stockage/etat`, `/v1/sauvegardes/etat`, `/v1/emails/*`, `/v1/apropos*`, droits `exploitation_lecture` et `emails_lecture`) | État technique, réglages des rappels, nombre de destinataires des rappels | **Aucune adresse e-mail**, ni serveur, ni compte SMTP, ni chemin, ni message d'erreur libre, ni version de composant |
| **Changements proposés par l'EDR** (`GET /v1/edr/changements`, droit `edr_changements_lecture`) | Noms de machines (un nom de mobile peut contenir un nom de personne), numéros de série, système, fiche matériel concernée, compteurs par genre et catégorie | Jeton outil à portée globale uniquement (`422` pour un assistant), lecture seule tracée avant l'envoi ; ni identifiant de source EDR, ni empreinte, ni dernier utilisateur, ni unité d'organisation |
| **Traces de l'API** (`audit_log`) | `actor` = `api:<nom du jeton>` ; pour un assistant, le détail donne le compte délégant et le numéro de délégation ; écriture confirmée : `confirme_par` (compte qui a cliqué) | Gabarit de la route seulement (`PUT /v1/users/{id_externe}`), jamais le chemin réel ni la chaîne de requête ; aucune donnée de salarié |
| **Alerte de rapport altéré** (`revue_rapport_altere`, `revue_rapport_altere_alerte`, e-mail) | Identifiant de la revue, compte ou jeton qui lisait, date ; e-mail : numéro de revue, date, lien | Aucun nom, matricule ni titre de revue ; une alerte par revue et par 24 h |

#### 3.6.4 Destinataires habilités
- **Systèmes et assistants porteurs d'un jeton** : seulement les droits cochés sur le jeton et son périmètre d'entités. Un jeton d'assistant n'a que les droits **communs** au jeton et au rôle de la personne qui délègue (table rôle -> droits).
- **Lectures de contrôle** (journal, rapport de revue, RGPD, exploitation) : réservées au rôle délégant `informatique` (`403` pour `rh` et `lecture`) ; journal, RGPD et exploitation exigent la portée globale.
- **Revues d'accès et anomalies** (`revues_lecture`, `revues_acces_lecture`) : rôles délégants `informatique`, `rh` et `lecture`, dans leur périmètre, comme à l'écran ; retraits et période (`revues_retraits_lecture`, `revues_periode_lecture`) : `informatique`.
- **Jeton d'outil sans délégation** (choix (b) de #322, accepté) : il lit ce que ses droits permettent, sans lien à un rôle humain. Seul un compte `informatique` crée un jeton et coche ses droits. Principe validé par le DPO du projet le 01/12/2026 : la liste des jetons d'outil autorisés et de leurs droits est celle de la page *Intégrations*, tenue par l'informatique ; chaque création et chaque révocation est tracée.
- **Assistant conversationnel** : hébergé localement par conception, il reçoit les réponses de l'API lues pendant la conversation, sans les transmettre hors de l'organisation. Voir la section 5.

#### 3.6.5 Durées de conservation
- **Jetons** : jusqu'à expiration (1 à 365 jours après la création, plafond et défaut de 90 jours réglables) ou révocation par l'informatique.
- **Délégations** : 30 minutes au plus par défaut (réglable de 5 à 240 min), supprimées 24 h par défaut (réglable de 1 à 168 h) après expiration.
- **Confirmations** : contenu effacé dès la décision (validité 5 minutes par défaut, réglable de 1 à 60 min ; si personne n'agit, effacement à la première lecture après l'échéance ou au passage suivant du planificateur toutes les 5 minutes ; si Kikan est arrêté ou son planificateur coupé, au premier passage après la reprise), ligne supprimée 24 h par défaut (réglable de 1 à 168 h) après création. Cela vaut aussi pour le **fichier d'import** gardé dans la confirmation (2 Mo au plus).
- **Traces `/v1` et alertes** : selon le journal d'audit (`retention_audit_mois`, section 4).
- **E-mails d'alerte** : selon la politique de la messagerie de l'organisation `[À compléter par l'organisation]`.

#### 3.6.6 Mesures de sécurité
- Refus par défaut : chaque route exige un droit précis ; hors périmètre ou inconnu, même `404` sans révéler l'existence.
- Assistant : aucune écriture sans clic humain (`403 confirmation_requise`), empreinte de l'opération recalculée au clic, droits et périmètre revérifiés au moment du clic.
- Débit limité par jeton (`429` avec `Retry-After`) ; jetons expirables et révocables ; journal de chaque lecture sensible.
- Rapport de revue relu et comparé à l'empreinte du PDF scellé à chaque lecture. S'il a été altéré : `409` neutre, trace et alerte e-mail à l'informatique.
- Contrat versionné (`docs/api/openapi-v1.json`) contrôlé en intégration continue (aucune rupture sans version majeure).


#### 3.6.7 Actions sous confirmation prouvée (lots 1h et 1g)

> **Base légale** : la même que pour la fiche, **validée par le DPO du projet le 01/12/2026**. Intérêt légitime (Art. 6.1.f RGPD) : piloter l'application par l'API dans le but d'automatiser des actions. Assistant conversationnel **hébergé localement**, sans transfert hors UE ni sous-traitant. Toutes ces actions passent par la confirmation prouvée :
> - l'assistant, délégué par un compte `informatique` de portée globale, simule (`?dry_run=true`) ;
> - la personne valide d'un clic dans Kikan ;
> - Kikan relit la situation sous verrou avant d'agir.
>
> Un jeton d'outil, sans délégation, ne peut pas agir (`403`).

| Action (route `/v1`) | Finalité | Données traitées | Destinataires | Traces |
|---|---|---|---|---|
| **Test du stockage** (`POST /v1/stockage/test`, `/v1/stockage/pieces-jointes/test`) | Vérifier que le stockage des documents ou des pièces jointes répond | Aucune donnée personnelle : un fichier de test écrit, relu puis supprimé | Stockage configuré (interne, ou GED de la section 5) | `api_stockage_test_simulation`, `api_stockage_test` au clic, `api_stockage_test_echec` en cas d'échec, sans chemin ni texte d'erreur |
| **Dépôt des documents en attente** (`POST /v1/stockage/sync`, `/v1/stockage/pieces-jointes/sync`) | Déposer sur le stockage distant les PDF scellés et pièces jointes restés dans le tampon local | Documents existants (PDF scellés nominatifs, pièces jointes), sans nouvelle donnée ; la carte et la réponse ne montrent que le moteur et des comptes | Stockage configuré (section 5) | `api_stockage_sync_termine` en compteurs (`en_attente`, `deposes`, `echecs`) ; un seul dépôt à la fois |
| **Réglages des rappels par e-mail** (`PUT /v1/emails/config`) | Adapter les rappels et le rapport mensuel (activation, heure, délais, pièce jointe) | Réglages seulement. Serveur, compte, expéditeur, adresses et certificat restent à l'écran (`422`) | Aucun | `mail_reglages` (noms des champs modifiés), écrite après la validation |
| **E-mail de test** (`POST /v1/emails/test`) | Vérifier l'envoi des e-mails | Adresse e-mail du **compte qui valide** (jamais une adresse fournie par l'assistant) | Ce compte, via le relais SMTP de l'organisation | `api_emails_test`, ou `api_emails_test_echec`, sans adresse |
| **Cycle d'envoi des e-mails** (`POST /v1/emails/executer`) | Envoyer tout de suite les rappels (et le rapport) au lieu d'attendre l'heure réglée | Celles des rappels existants (fiche T-04) ; la carte ne montre que le nombre de destinataires | Comptes destinataires des rappels, adresse de liste | `api_emails_cycle_termine` en compteurs (`envoyes`, `echecs`) ; un seul cycle à la fois |
| **Import d'un fichier** (`POST /v1/import/{kind}`) | Charger des entités, du matériel, des salariés, des affectations ou des accès sans ressaisie | Contenu du fichier (2 Mo au plus), qui peut contenir des salariés (nom, prénom, matricule, e-mail). Il est **gardé dans la confirmation** jusqu'à la décision, puis effacé ; la carte et l'assistant ne voient que des comptes, des numéros de ligne et l'empreinte du fichier | Base Kikan, dans le **périmètre de la personne qui valide** (comme à l'écran) | `import_simulation`, `import_reel` après la validation (comptes et début de l'empreinte), `import_refuse` |
| **Annulation d'un import** (`POST /v1/import/lots/{lot_id}/annuler`) | Défaire un import erroné tant que rien n'en dépend | Identifiants techniques de ce que l'import a créé ; la carte ne montre que des comptes | Base Kikan | `import_annule` (comptes) après la validation ; quarantaine des PDF de tickets purgés comme à l'écran |
| **Réglages GLPI** (`PUT /v1/glpi/config`) | Ajuster les correspondances (types, entités, champs, profil) et l'activation du connecteur | Réglages seulement. Adresse du serveur, jetons et certificat restent à l'écran (`422`) | Aucun | `glpi_reglages` (noms des champs), écrite après la validation |
| **Test GLPI, LDAP, Microsoft 365** (`POST /v1/glpi/tester`, `/v1/ldap/test`, `/v1/sso/tester-config`) | Vérifier qu'un connecteur répond | Aucune donnée de salarié ; connexion avec les secrets de l'environnement, jamais renvoyés | Serveur GLPI, annuaire LDAP ou Microsoft Entra ID de l'organisation (section 5) | `api_<test>_reussi` après la validation, ou échec neutre (`502 action_echouee`), sans serveur, DN, tenant ni texte d'erreur |
| **Aperçus GLPI** (`POST /v1/glpi/import/apercu`, `/v1/glpi/export/apercu`, lectures sans confirmation) | Montrer ce qu'un import ou un export GLPI ferait | Lecture de GLPI ; l'assistant ne reçoit que des états et des identifiants techniques, sans nom, identifiant de connexion, e-mail ni matricule | Serveur GLPI (lecture seule) | `api_glpi_import_apercu`, `api_glpi_export_apercu` ; réponse gardée 30 s pour ne pas charger GLPI |
| **Import et export GLPI** (`POST /v1/glpi/import/appliquer`, `/v1/glpi/export/appliquer`) | Synchroniser le matériel et les salariés choisis avec GLPI | Import : matériel et salariés venus de GLPI (fiche T-01). Export : identifiant de connexion, nom, prénom, matricule, e-mail et matériel des salariés choisis, comme à l'écran | Serveur GLPI de l'organisation (section 5) | `glpi_import` (scellée avant validation, acteur = jeton, `confirme_par` = personne qui a validé, compteurs seulement ; rien d'importé si journal bloqué), `api_glpi_import_termine`, `api_glpi_export_termine` en compteurs, historique GLPI au nom de la personne qui a validé ; une seule synchronisation à la fois |

- **Restent à l'écran**, décision humaine : migration du stockage, réglages de l'annuaire LDAP et de la connexion Microsoft 365, activation et désactivation du SSO.
- **Durée** : le contenu d'une confirmation, dont le fichier d'import, est effacé dès la décision (validité 5 minutes par défaut, réglable de 1 à 60 min ; si personne n'agit, effacement à la première lecture après l'échéance ou au passage suivant du planificateur toutes les 5 minutes ; si Kikan est arrêté ou son planificateur coupé, au premier passage après la reprise). La ligne est supprimée 24 h par défaut (réglable de 1 à 168 h) après sa création. Les traces suivent le journal d'audit.

---

## 4. Durées de conservation et politique de purge RGPD

Kikan intègre un moteur dédié de purge RGPD (page `/rgpd`, module `backend/app/purge.py`), paramétrable sans modification du code.

| Catégorie de données | Durée de conservation active / intermédiaire | Modalités de purge dans Kikan |
|---|---|---|
| **Salarié en poste (`prevu`, `actif`, `en_depart`)** | Toute la durée de présence dans l'organisation | - (Suppression directe bloquée par garde-fou si le salarié possède un historique de matériel, d'accès ou de besoin) |
| **Salarié ayant quitté l'organisation (`sorti`)** | **`retention_apres_sortie_mois`** à compter de `date_sortie` `[À décider : la purge ignore un salarié `sorti` sans `date_sortie`, et la clôture de départ ne la renseigne pas ; voir la note sous le tableau]` (**12 mois par défaut**, réglable de 0 à 240 mois) | À l'échéance, le salarié remonte dans la prévisualisation de purge (`/rgpd`) et dans les rappels e-mail hebdomadaires. La purge (validée par l'IT) **supprime définitivement** la fiche salarié, ses besoins, ses affectations (dont le constat de non-restitution et son motif), ses signatures en base, ses accès applicatifs, ses lignes de revue et ses liens externes (GLPI) |
| **Matériel non restitué (`non_restitue`)** *(0.8.0)* | Le constat (date, motif) suit la durée de l'affectation du salarié ; **le matériel lui-même reste dans l'inventaire** (statut figé, non réaffectable) | La purge RGPD du salarié supprime ses lignes d'affectation, donc la date et le motif du constat. L'actif subsiste sans lien avec le salarié, sans donnée personnelle |
| **Documents PDF scellés (remise, échange, restitution)** - *Stockage local, SMB ou WebDAV* | Durée de conservation du salarié sorti + **délai de grâce en quarantaine** (`purge_delai_grace_jours`, **30 jours par défaut**, réglable de 0 à 365 jours) | Lors de la purge du salarié, ses PDF sont déplacés dans le dossier de quarantaine `A_PURGER/` (pour permettre une restauration en cas d'erreur sur la date de sortie). Une fois le délai de grâce écoulé, l'action *Supprimer définitivement les documents échus* efface les fichiers PDF et ne conserve que leur empreinte SHA-256 anonyme dans le journal |
| **Documents PDF scellés** - *SharePoint Online ou DocuWare* | Durée de conservation du salarié sorti | Kikan ne supprime pas directement dans la GED externe : il génère la liste des références échues (`ged_a_supprimer`) à transmettre à l'administrateur de la GED, puis enregistre la confirmation de suppression |
| **Rapports PDF scellés de revue des accès (`/revues`)** | Durée de conservation probatoire ISO 27001 `[ex. 3 à 5 ans selon politique interne]` | Les lignes individuelles en base (`revue_lignes`) sont supprimées lors de la purge RGPD du salarié ; le rapport PDF scellé de campagne ne contient que des matricules (sans nom ni prénom) |
| **Journal d'audit (`audit_log`)** : compte opérateur, action, adresse IP, horodatage | `[À définir par votre organisation et son DPO - réglage retention_audit_mois dans la page RGPD : 12 mois sur une installation neuve, 6 à 120 mois ou 0 = illimitée ; une installation antérieure sans réglage reste à 0]`. *Il ne contient aucun nom de salarié : les demandeurs y apparaissent sous un pseudonyme (`dem-<id>`), ce qui reste une donnée personnelle pseudonymisée ; il contient aussi les identifiants des comptes opérateurs et des adresses IP.* | Purge manuelle réservée au rôle `informatique` (`POST /rgpd/purge-audit`, après prévisualisation dans `GET /rgpd/purge-preview` et confirmation) ou purge planifiée nocturne (heure locale réglable de 0 à 23 h, 3 h par défaut, `purge_audit_heure`) ; trace l'opération (`audit_purge`, compteur et date limite UTC, sans donnée personnelle) dans la même transaction. Si réglé à `0`, conservation sans limite à justifier (preuve et sécurité, ISO 27001 A.8.15). |
| **Demandes d'ajout de poste (`poste_demandes`)** | **Données** : libellé proposé, motif court (texte libre de 200 caractères pouvant contenir un nom malgré la consigne), compte ou jeton demandeur, décision, commentaire et compte validateur. **Finalité** : enrichissement contrôlé de la liste fermée des postes. **Qui la voit** : rôle `informatique` et demandeur (un jeton ne lit que les siennes). **Conservation** : **`retention_demandes_poste_mois`** (**12 mois par défaut**, réglable de 1 à 60 mois sur la page RGPD ; allongement seul par `/v1`) : `N` mois après la date de traitement (`traite_le`, repli sur `cree_le` si vide) pour une demande traitée, et `max(N, 12)` mois après création (`cree_le`) pour une demande en attente. | **Effacement** : purge automatique par le planificateur toutes les 5 minutes (`postes_demandes_purge`, compteur seul dans le journal) ; baisse de durée confirmée à l'écran avec comptage exact des demandes concernées (et part en attente). |
| **Trace d'une reprise du journal d'audit** : compte déclaré, date, motif, état constaté | **5 ans par défaut, réglable** (`retention_reprise_audit_mois`, 12 à 120 mois), jamais moins que le journal d'audit ; sans limite si le journal est illimité (`0`) | Effacée par la purge du journal à l'échéance ; reste une ancre signée sans donnée personnelle qui signale la rupture reconnue |
| **Jetons d'API (`api_tokens`)** *(API `/v1`)* | Jusqu'à l'expiration choisie à la création (1 à 365 jours par défaut, 90 par défaut, plafond et défaut réglables) ou la révocation | Révocation immédiate par l'informatique (page *Intégrations*) ; la suppression d'un jeton supprime ses délégations et confirmations. Plafond absolu validé par le DPO du projet le 01/12/2026 : **365 jours**, appliquée par le serveur à la création et à toute écriture ; les jetons plus longs créés avant cette version ont été ramenés par la migration `0037` (voir le CHANGELOG) |
| **Délégations et confirmations de l'assistant (`api_delegations`, `confirmations`)** | Délégation : 30 minutes au plus par défaut (réglable de 5 à 240 min) ; confirmation : valable 5 minutes par défaut (réglable de 1 à 60 min), contenu effacé au plus tard au passage suivant du planificateur si personne n'agit | Contenu et cible d'une confirmation effacés dès la décision ; lignes supprimées automatiquement après la conservation réglée (24 h par défaut, réglable de 1 à 168 h ; planificateur toutes les 5 minutes). Le journal d'audit n'est pas concerné |
| **Comptes opérateurs Kikan (`accounts`)** | Tant que l'opérateur est habilité | Désactivation immédiate (`actif = false`, révocation instantanée des sessions via `token_epoch`) au départ ou changement de fonction de l'opérateur |
| **Jetons révoqués (`revoked_tokens`) et liens de réinitialisation (`password_reset_tokens`)** | Durée de vie du jeton (30 min par défaut pour la réinitialisation, réglable de 5 à 60 min ; 72 h par défaut pour l'activation portail, réglable de 24 à 168 h ; 4 h par défaut pour la session, plus la tolérance d'horloge) | Purge automatique des jetons expirés : pour `revoked_tokens`, par lots bornés de 500 lignes toutes les 5 minutes via le planificateur (`reminders.tick`) et à chaque déconnexion d'un jeton valide (seul le `jti` aléatoire et son expiration sont conservés, aucune donnée personnelle) |
| **Sauvegardes chiffrées (`age`)** | **30 jours** (sauvegardes quotidiennes) + **12 mois** (1ère sauvegarde de chaque mois) par défaut `[À définir par votre organisation et son DPO - réglages KIKAN_BACKUP_KEEP_DAYS et KIKAN_BACKUP_KEEP_MONTHS dans .env]` | Rotation automatique par le service de sauvegarde. *Note : en cas de restauration d'une sauvegarde antérieure à une purge, relancer la purge sur la page `/rgpd`. Les sauvegardes contiennent encore les données purgées jusqu'à leur expiration.* |

> **Point à trancher (version 0.8.0)** : la purge sélectionne les salariés `sorti` dont `date_sortie` plus la durée de conservation est échue ; sans `date_sortie`, le salarié n'est jamais proposé à la purge. Ni la déclaration de départ, ni le constat de non-restitution, ni la clôture de départ n'imposent cette date. L'organisation doit soit rendre la saisie de `date_sortie` obligatoire dans sa procédure RH, soit contrôler régulièrement les salariés `sorti` sans date.

---

## 5. Sous-traitants, destinataires externes et transferts hors UE

Par conception, Kikan fonctionne en **circuit fermé (*on-premise*)** sans télémétrie ni dépendance cloud obligatoire. Des flux externes n'existent que si l'organisation active explicitement certaines intégrations :

| Tiers / Système | Rôle | Données transmises | Localisation / Transfert hors UE |
|---|---|---|---|
| **Hébergeur de l'infrastructure interne** | Hébergement des conteneurs Docker et de la base PostgreSQL | Toutes les données de l'application | `[Interne / France / UE - Aucun transfert hors UE]` |
| **Serveur de fichiers interne (SMB / WebDAV)** | Stockage des PDF scellés et des sauvegardes chiffrées | PDF scellés (nom, prénom, matériel, signature manuscrite), archives chiffrées `age` | `[Interne / France / UE - Aucun transfert hors UE]` |
| **GLPI (interne)** *(si activé)* | Import (sur sélection) du matériel et des salariés depuis GLPI, et export vers GLPI des salariés et du matériel créés dans Kikan | Import : nom, prénom, e-mail, matricule, entité, matériel. Export : identifiant de connexion, nom, prénom, matricule, e-mail, matériel et numéro de série | `[Interne - Aucun transfert hors UE]` |
| **API d'intégration (`/v1`) et imports CSV / Excel** *(si utilisés)* | Lecture et alimentation de Kikan par un système de l'organisation (jeton d'outil nominatif, expirable, limité à des droits et à un périmètre) ou par un fichier importé par l'informatique | Selon les droits du jeton ou le fichier : nom, prénom, matricule, e-mail, entité, matériel, accès, tickets | `[Système émetteur interne ; fichiers importés à ne pas conserver hors Kikan]` |
| **Assistant conversationnel (LLM)** *(si un jeton d'assistant est utilisé)* | Agit pour une personne connectée (fiche T-06) : lit par l'API, propose des écritures que la personne valide dans Kikan | Les réponses de l'API lues pendant la conversation, selon les droits communs au jeton et au rôle (par exemple fiches salariés, matériel, matricules d'un rapport de revue) | Hébergement local dans l'infrastructure de l'organisation, choix de conception de Kikan validé par le DPO du projet le 01/12/2026 : **aucun transfert hors UE, aucun sous-traitant**. Une installation qui changerait d'hébergement refait l'analyse (contrat de sous-traitance art. 28, conservation des conversations, garanties de transfert hors UE) et met à jour son AIPD |
| **Relais SMTP** *(si activé)* | Envoi des rappels et du rapport mensuel | E-mail des opérateurs Kikan, compteurs d'alertes | `[Serveur de messagerie de l'organisation]` |
| **Destinataire des événements sortants (webhook, par exemple n8n)** *(si activé, désactivé par défaut, `KIKAN_WEBHOOK_ACTIF`)* | Reçoit un message signé (HMAC-SHA256) quand une remise est signée, un matériel restitué, un départ déclaré ou clôturé : automatisation des opérations d'exploitation, sans interrogation en boucle de Kikan | Type d'événement, identifiant de référence **pseudonyme** (identifiant Kikan de la remise ou de la restitution, ou alias HMAC non résoluble du salarié pour un départ), horodatage, identifiant aléatoire : **aucun nom, prénom, e-mail, matricule, texte libre ni statut** ; la référence ne désigne la personne qu'avec un accès à l'API `/v1` à portée suffisante | `[Adresse HTTPS unique choisie par l'informatique, dans une liste blanche d'hôtes, TLS obligatoire]` ; rien conservé côté Kikan (mémoire au plus cinq minutes) ; durée de conservation des journaux d'exécution du destinataire à régler par l'organisation (pour n8n : `EXECUTIONS_DATA_PRUNE`, `EXECUTIONS_DATA_MAX_AGE`) |
| **Microsoft Entra ID (Microsoft 365)** *(si SSO ou SharePoint activé)* | Authentification OIDC des opérateurs RH/IT et/ou dépôt des PDF scellés sur SharePoint Online | Identité des comptes opérateurs (`oid`, `upn`, nom, e-mail) ; PDF scellés si moteur SharePoint actif | Hébergement selon la région du tenant Microsoft 365 de l'organisation (clauses contractuelles types / DPA Microsoft) |
| **DocuWare** *(si activé)* | Archivage GED des PDF scellés | PDF scellés + métadonnées techniques (aucun index nominatif sans configuration explicite) | Selon l'hébergement DocuWare de l'organisation (On-premise ou Cloud UE) |
| **Autorité d'horodatage RFC 3161 (TSA)** *(si configurée, désactivée par défaut)* | Horodatage cryptographique des PDF scellés (preuve de date opposable) | L'empreinte SHA-256 de la signature CMS du PDF (hash non réversible ; ni le document ni donnée personnelle directe) et l'adresse IP du serveur Kikan (une machine) ; repli : si l'autorité est injoignable, le PDF est scellé sans horodatage | Autorité choisie par l'organisme (voir INSTALLATION.md et RGPD.md) |
| **Serveurs de temps (SNTP)** *(si `KIKAN_HORLOGE_SERVEURS` est renseignée, désactivé par défaut et aucun serveur préconfiguré)* | Contrôle de dérive de l'horloge du serveur Kikan (état `ok` ou `derive`, `horloge.py:224`) : une horloge fausse fausserait les dates des remises, du journal d'audit et du scellement | Un datagramme UDP SNTP standard de 48 octets, sans aucune donnée de Kikan ni de salarié ; le serveur de temps voit seulement l'adresse IP source du serveur Kikan (une machine ; avec un serveur public, l'adresse IP publique de l'organisme) | Serveurs choisis par l'administrateur (5 au plus, `hôte[:port]`, port 123 par défaut) ; flux contrôlé par la garde réseau (`netguard`) ; rien conservé côté Kikan hors la dernière mesure en mémoire |

**Fiche du contrôle de dérive de l'horloge (SNTP)** *(à inscrire au registre de l'organisme seulement si elle active la fonction ; détail dans [RGPD.md](../RGPD.md), section *Horloge du serveur*)* :

1. **Quelle donnée** : l'écart mesuré (en millisecondes), l'état, la date de la mesure et le nom des serveurs interrogés (configuration de l'administrateur). Aucune donnée de salarié (`backend/app/horloge.py`, `etat()`).
2. **Pourquoi** : détecter une horloge serveur fausse, qui fausserait les dates des remises, du journal d'audit et du scellement. Ce contrôle ne remplace pas une preuve de date opposable (horodatage RFC 3161, facultatif).
3. **Qui la voit** : l'informatique (*État du scellement* de *Paramétrage*, `GET /parametres/etat`, `routers/parametres.py:470`) et les jetons d'API à portée globale avec le droit d'exploitation en lecture (`GET /v1/parametres/etat`, sans nom de serveur) ; rien dans `/health`, ni pour les rôles rh, lecture et demandeur. Côté serveur de temps : l'adresse IP source du serveur Kikan.
4. **Combien de temps** : la dernière mesure seulement, en mémoire (aucune table), perdue au redémarrage ; la mesure n'écrit aucune entrée dans le journal d'audit (`horloge.py:37`).
5. **Comment l'effacer** : vider `KIKAN_HORLOGE_SERVEURS` et redémarrer l'API ; il n'y a rien d'autre à purger.

**Fiche du suivi facultatif du dernier utilisateur EDR** *(à inscrire au registre de l'organisme et informer préalablement les salariés - ainsi que les représentants du personnel si le DPO le juge nécessaire - avant d'activer l'option ; désactivée par défaut ; détail dans [RGPD.md](../RGPD.md), section *Source d'inventaire et de vulnérabilités (EDR)*)* :

1. **Quelle donnée** : identifiant technique Kikan du salarié actif reconnu comme dernier utilisateur d'un matériel (`edr_suivi.dernier_utilisateur_id`), date de première observation (`dernier_utilisateur_premiere_vue_le`) et date de dernière observation (`dernier_utilisateur_derniere_vue_le`). Une seule valeur par matériel, sans historique ni compteur de lectures, gardée uniquement tant qu'elle diffère de l'attributaire. Le texte brut reçu de l'EDR (`sam_account_name`, `last_user`, `display_name`), les comptes techniques ignorés, inconnus, homonymes ou salariés sortis ne sont jamais stockés, journalisés ni exposés dans `/v1`.
2. **Pourquoi** : tenir l'attribution du matériel informatique à jour en proposant à l'informatique d'ouvrir le parcours habituel de remise ou d'échange dans *Changements EDR* (intérêt légitime, Art. 6.1.f RGPD ; ISO 27001 A.5.9). Ni surveillance, ni mesure de présence, ni temps de travail ; aucune affectation n'est modifiée automatiquement par l'EDR.
3. **Qui la voit** : uniquement le rôle `informatique`, dans son périmètre d'entités (`404` neutre hors droits). Jamais exposée aux rôles `rh`, `lecture`, `demandeur` ni sur aucune route `/v1` ; la liste `comptes_ignores` des réglages EDR n'est pas non plus renvoyée sur `/v1`.
4. **Combien de temps** : au plus `30` jours après la dernière observation (réglable de `1` à `30` jours, défaut `30`), ou effacement immédiat dès que l'attribution concorde, que l'option est coupée, que le salarié est supprimé/purgé/sorti, ou que son compte est ajouté à la liste des comptes techniques ignorés.
5. **Comment l'effacer** : coupure de l'option dans *Source EDR* ou via `PUT /v1/edr/reglages` (effacement immédiat de toutes les observations et décisions associées), purge automatique planifiée (`edr_socle.purger_dernier_utilisateur_expire`), et effacement/purge RGPD du salarié (`edr_socle.effacer_dernier_utilisateur_salaries` + clé étrangère `ON DELETE SET NULL`).

---

## 6. Mesures de sécurité techniques et organisationnelles (Article 32 du RGPD)

### 6.1 Confidentialité et contrôle d'accès
- **Cloisonnement strict par entité (`scope.py`)** : les comptes RH et Lecture peuvent être restreints à une ou plusieurs filiales (et leurs sous-entités). Toute tentative d'accès à un salarié hors périmètre renvoie une erreur `404` identique à un identifiant inexistant (aucune fuite d'existence ni énumération).
- **Authentification robuste** : support du SSO Microsoft 365 (OIDC + PKCE + MFA du tenant, rôles d'application Entra `Kikan.IT` et `Kikan.RH`, attribués à des groupes), mots de passe locaux hachés en `bcrypt` (12 caractères min., remplacement obligatoire du mot de passe provisoire), verrouillage anti-force brute par couple `(compte, IP)`.
- **Protection des sessions** : jetons JWT stockés dans un cookie `HttpOnly`, `SameSite=Strict`, `Secure`, avec protection CSRF par en-tête `X-Kikan-Request: 1` et révocation immédiate en base (`revoked_tokens` et `token_epoch`).
- **Chiffrement des flux** : HTTPS obligatoire (TLS 1.2/1.3 avec suites ECDHE AEAD uniquement, HSTS activé), SMB 3 chiffré par défaut, WebDAV/SharePoint/DocuWare en HTTPS avec vérification stricte des certificats.

### 6.2 Intégrité et valeur probante
- **Scellement PAdES-B / PAdES-B-T** via `pyHanko` : chaque PDF signé (remise, échange, restitution, clôture de revue d'accès) est scellé cryptographiquement.
- **Contrôle d'intégrité continu** : l'empreinte SHA-256 de chaque PDF est enregistrée en base et recalculée à chaque dépôt et à chaque lecture ; un fichier altéré sur le stockage est immédiatement rejeté et signalé dans le journal d'audit. Pour le rapport scellé d'une revue d'accès, l'informatique reçoit aussi une alerte e-mail (une par revue et par 24 h, sans donnée de salarié).
- **Verrous transactionnels (`SELECT ... FOR UPDATE`)** : protection contre les accès concurrents et doubles soumissions lors des remises, échanges, restitutions, constats de non-restitution, clôtures de départ, opérations en lot et purges.

### 6.3 Minimisation et protection de la vie privée dès la conception (*Privacy by Design*)
- **Absence de stockage de l'image de signature en base** : l'image PNG du tracé manuscrit est intégrée au PDF scellé à la volée et n'est jamais conservée dans PostgreSQL.
- **Constat de non-restitution minimisé** : motif en liste fermée sans texte libre, réservé à l'informatique côté serveur (la route et le champ `materiels_non_restitues` sont omis pour `rh` et `lecture`), entrée d'audit limitée à l'identifiant technique, au nombre de matériels et au code du motif (ni nom de salarié, ni numéro de série).
- **Journal d'audit anonymisé vis-à-vis des salariés** : aucune opération (modification de fiche, suppression unitaire ou en lot, échange, constat de non-restitution, clôture de départ, rapport de revue, purge RGPD) n'inscrit le nom, le prénom, l'e-mail ou le matricule d'un salarié dans `audit_log`.
- **Champs libres** : les commentaires (besoins, lignes de revue d'accès, note d'accès applicatif, motif de report) sont du texte libre où une donnée superflue peut être saisie. Consigne aux utilisateurs : ne saisir que le nécessaire, jamais de donnée de santé, de situation personnelle ou d'appréciation sur la personne.
- **Hachage HMAC des identifiants inconnus** : les erreurs de saisie à la connexion sont transformées en `inconnu:<HMAC>` pour éviter toute collecte accidentelle de données personnelles ou de mots de passe dans les journaux.
- **Isolation du convertisseur de documents** : le conteneur LibreOffice (`converter`) utilisé pour convertir les chartes Word en PDF s'exécute sans accès réseau externe (`internal: true`), en lecture seule et sans privilèges.

### 6.4 Disponibilité et résilience
- **Sauvegardes chiffrées par clé publique (`age`)** : les sauvegardes automatiques (base PostgreSQL, PDF locaux, certificats, configuration) sont chiffrées avec une clé publique `age` dont la clé privée est détenue hors du serveur. L'intégrité est contrôlée par manifeste SHA-256 avant toute restauration.
- **Tampon local résilient** : en cas d'indisponibilité temporaire du partage externe (SMB, WebDAV, SharePoint, DocuWare), le PDF scellé est conservé en sécurité dans le tampon local et synchronisé ultérieurement sans perte de preuve.

---

## 7. Exercice des droits des personnes concernées (Articles 15 à 22 du RGPD)

Les salariés peuvent exercer leurs droits auprès de `[Adresse e-mail / contact RGPD ou RH de l'organisation]` :

| Droit RGPD | Modalités pratiques de réponse via Kikan |
|---|---|
| **Droit à l'information (Art. 13 & 14)** | Mention d'information RGPD intégrée à la Charte informatique annexée aux remises et/ou au livret d'accueil RH `[À vérifier par le DPO]`. |
| **Droit d'accès (Art. 15)** | Les RH (dans leur périmètre) ou l'IT consultent la fiche du salarié (page *Utilisateurs*), son matériel affecté, ses accès applicatifs (page *Accès applicatifs*) et ses accusés PDF scellés (page *Remises*), puis lui transmettent l'extraction. Kikan ne propose pas d'export dédié par salarié `[À vérifier avant d'indiquer un autre moyen]`. Si l'option facultative *Suivi du dernier utilisateur (EDR)* est activée, toute observation portant sur ce salarié (`edr_suivi.dernier_utilisateur_id`) doit également lui être remise : lorsqu'elle est encore sous le seuil de jours réglé (donc non affichée dans *Changements EDR*), l'administrateur la relève en lecture seule directement en base via `SELECT asset_id, dernier_utilisateur_premiere_vue_le, dernier_utilisateur_derniere_vue_le FROM edr_suivi WHERE dernier_utilisateur_id = <id_salarie>;`. |
| **Droit de rectification (Art. 16)** | Modification directe de la fiche salarié (nom, prénom, e-mail, service, entité, dates) par les RH ou l'IT dans la page *Utilisateurs*. *(Un PDF scellé antérieur reste figé en tant que preuve datée ; la fiche active reflète la rectification).* |
| **Droit à l'effacement (Art. 17)** | - **Fiche créée par erreur sans historique** : suppression immédiate unitaire ou en lot depuis la page *Utilisateurs* (rôle `informatique`).<br>- **Salarié ayant détenu du matériel ou des accès** : limitation du traitement pendant la période de conservation probatoire (statut `sorti`), puis effacement complet (base + PDF) via la **Purge RGPD** (`/rgpd`). |
| **Droit à la limitation et d'opposition (Art. 18 & 21)** | Traitement géré manuellement par le service RH / IT après instruction de la demande par le DPO. |
