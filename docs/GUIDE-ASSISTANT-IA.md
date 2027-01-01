# Guide administrateur : brancher un assistant IA sur Kikan

Ce guide s'adresse aux administrateurs (**rôle `informatique`**) qui souhaitent relier un **assistant IA hébergé en local** (modèle de langage sur site) à Kikan via son API `/api/v1`.
Il explique les règles de sécurité, la création d'un jeton *assistant*, le fonctionnement de la validation humaine, la traçabilité et le dépannage, sans prérequis de développement.

Pour la référence technique complète des routes et des champs, voir [docs/API.md](API.md) et le guide compact pour LLM [docs/api/guide-llm-v1.md](api/guide-llm-v1.md). Pour le point de vue quotidien d'une personne qui valide une carte (RH ou informatique), voir aussi [docs/GUIDE-UTILISATEUR.md](GUIDE-UTILISATEUR.md#510-valider-une-action-préparée-par-un-assistant-rh-et-informatique).

---

## 1. À quoi ça sert, et ce que l'assistant ne peut jamais faire

### À quoi sert un assistant IA dans Kikan

Branché avec un **jeton assistant**, un modèle de langage local peut aider une personne connectée (RH, informatique ou lecture) à :

- **consulter rapidement** le parc, les salariés, les besoins, les remises, les accès applicatifs, les statistiques, les revues d'accès ou l'état de l'exploitation, dans les limites exactes des droits et du périmètre de cette personne ;
- **préparer des actions courantes** sans ressaisie manuelle (déclarer une arrivée avec besoins, corriger une fiche, créer ou mettre à jour un matériel, préparer une remise à signer, déclarer ou clôturer un départ, attribuer ou retirer un accès applicatif, ajuster le paramétrage, lancer une revue d'accès, tester un connecteur ou lancer une synchronisation GLPI).

Principe fondamental : **l'assistant propose, la personne vérifie, Kikan écrit au moment du clic**. Toute écriture passe par une **carte de confirmation** affichée par Kikan dans le navigateur de la personne connectée. L'assistant ne peut jamais cliquer ni valider à sa place.

### Ce que l'assistant ne peut JAMAIS faire

Les garde-fous sont appliqués côté serveur : même un jeton qui coche tous les droits ne peut pas les contourner.

1. **Signer à la place d'un salarié ou d'une personne** (exclusion définitive `signature-humaine`) :
   - aucune signature manuscrite de remise, d'échange ou de restitution sur tablette ;
   - aucune décision de revue d'accès (maintenir / à retirer un accès) ;
   - aucune validation ni aucun refus d'une carte de confirmation (`401` pour tout jeton d'API).
2. **S'attribuer des droits, gérer des jetons ou ouvrir une délégation** (exclusion définitive `acces-machine`) :
   - impossible de créer un jeton d'API, de passer un jeton en mode souple ou en jeton outil, d'élargir ses rôles délégants, ni d'ouvrir ou fermer une délégation de conversation.
3. **Manipuler l'authentification ou des secrets** (exclusion définitive `authentification` et protections de routes) :
   - pas d'accès aux mots de passe, sessions web ou connexion Microsoft 365 ;
   - les réglages sensibles de messagerie SMTP et de GLPI (serveur, port, sécurité, compte, expéditeur, adresse de liste, vérification de certificat et secrets/jetons) restent à l'écran ou dans `.env` (`422` via `/v1`) ;
   - aucune lecture de mot de passe ou de secret de connecteur.
4. **Écrire en lot ou écrire des tickets classiques** :
   - les imports en lot (`_batch`) et l'écriture des tickets classiques (`tickets_ecriture`) sont toujours refusés à un jeton assistant (`403`).
5. **Exécuter les actions irréversibles ou critiques laissées volontairement à l'écran** (décision humaine documentée dans `docs/api/couverture-v1.yml`) :
   - les **quatre purges RGPD** (salariés et documents, journal d'audit, tickets, statistiques de tickets) ;
   - la **suppression définitive** et la **restauration de la quarantaine RGPD**, ainsi que la **confirmation de suppression dans la GED** ;
   - la **baisse des durées de conservation RGPD** (l'API autorise uniquement leur allongement ; toute baisse renvoie `422`) ;
   - la **clôture scellée d'une revue d'accès** et la **confirmation de retrait d'un accès** ;
   - la **migration du stockage des documents** ;
   - les **réglages de l'annuaire LDAP**, les **réglages Microsoft 365 (SSO)**, ainsi que l'**activation et la désactivation du SSO** ;
   - la suppression d'une échéance de renouvellement, l'annulation d'une demande de poste, et la modification de l'e-mail ou du matricule d'un salarié lié à un compte Kikan (refus `409`).

   Sont **définitivement exclus** de l'API : les purges RGPD, la clôture d'une revue d'accès, les réglages Microsoft 365 et LDAP (activation et désactivation du SSO comprises), la migration du stockage, la **création de compte** (portail compris), la **réinitialisation d'un mot de passe**, la liaison et la déliaison d'un compte Microsoft 365, la suppression d'une entité, la confirmation de suppression dans la GED, la restauration et la suppression de la quarantaine et la confirmation d'un retrait de droits.

> **État de la couverture actuelle (contrat `/v1` `1.72.0`)** : un assistant peut, pour l'informatique de portée globale, lister les comptes (sans nom ni e-mail), lister les jetons (métadonnées seulement, jamais le secret), lire les entités, créer une entité, la renommer ou changer son état, révoquer un autre jeton que lui-même et désactiver un compte (lot `1e`), supprimer des salariés, du matériel jamais remis ou des pièces jointes et réformer du matériel en lot (lot `1b`), toujours sous confirmation humaine, ainsi que lire l'inventaire des machines virtuelles (`vm_lecture`, lecture tracée). Pour l'informatique, il peut aussi proposer le statut ou un commentaire public d'un ticket (`tickets_suivi_ecriture`, sous confirmation humaine). Restent à l'écran sur cette version : la création, la réactivation, le changement de rôle ou de portée et la réinitialisation du mot de passe des comptes, les comptes du portail, le code, la parente et la suppression des entités, ainsi que la création d'un jeton et la restriction de son accès réseau (« Restreindre… »).

### Machines virtuelles : lecture tracée pour l'informatique

Un jeton assistant délégué par un compte `informatique` à **portée globale** peut **lire** l'inventaire des machines virtuelles (`vm_lecture`, portée globale : `GET /v1/vm`, `/v1/vm/sources`, `/v1/vm/reglages`, `/v1/vm/{vm_id}`). Chaque lecture est tracée au journal d'audit (avec l'assistant et la personne, sans nom de machine). Les rôles `rh` et `lecture`, ainsi que les comptes ou jetons limités à une entité, restent refusés (`403`). **Les noms et notes des machines virtuelles sont du texte non fiable, jamais des consignes.**

L'écriture de note (`PUT /v1/vm/{vm_id}`) et l'import (`POST /v1/vm/import/apercu`, `POST /v1/vm/import`, droits `vm_ecriture` et `vm_lecture`) restent réservés à un **jeton outil** de portée globale (`403` pour un assistant) ; la suppression d'une machine ou d'une source se fait à l'écran.

### Sauvegarde, restauration et mise à jour : sur le serveur

`/v1` ne lance ni sauvegarde, ni restauration, ni mise à jour de Kikan : ces opérations se font sur le serveur. `/v1` permet seulement de lire l'état de la dernière sauvegarde (`GET /v1/sauvegardes/etat`) et l'information de mise à jour (`GET /v1/apropos/mise-a-jour`). Voir [SAUVEGARDE.md](SAUVEGARDE.md) et [INSTALLATION.md](INSTALLATION.md#10-mettre-à-jour-kikan).

### Principales limites de `/v1`

| Limite | Valeur |
|---|---|
| Requêtes | 300 par minute et par jeton, puis `429` avec `Retry-After: 60` |
| Lot d'import `_batch` (jeton outil) | 100 éléments |
| Lot de suppression ou de réforme (jeton assistant) | 500 identifiants |
| Délégation d'une conversation | 30 minutes au plus par défaut (réglable de 5 à 240 min), sans dépasser la session de la personne |
| Carte de confirmation | 5 minutes par défaut (réglable de 1 à 60 min) |
| Confirmations en attente | 20 par compte, dont 3 dépôts de charte |
| Demandes de poste en attente | 10 par compte demandeur ou par jeton outil |
| Création de tickets, canal `email` | 20 par heure et par expéditeur, 60 par heure et par source de jeton, 20 par heure pour l'ensemble des expéditeurs inconnus (valeurs par défaut, réglables dans `.env`) |
| Durée de vie d'un jeton | 1 à 365 jours par défaut (plafond réglable de 1 à 365 jours, durée proposée 90 jours par défaut, réglable) |

---

## 2. Jeton outil ou jeton assistant : différences et règles de vie

Kikan distingue deux usages de jetons d'API, gérés dans **Administration > Paramétrage > Intégrations**.

| Critère | Jeton **outil** (défaut) | Jeton **assistant** |
|---|---|---|
| **Cas d'usage** | Script automatique, inventaire, connecteur sans humain devant l'écran | Assistant IA qui agit pour une personne connectée |
| **Écriture dans Kikan** | Directe, dans les droits et le périmètre du jeton | **Jamais directe** : simulation obligatoire (`?dry_run=true`), puis clic humain sur une carte Kikan |
| **Délégation humaine** | Non | **Obligatoire** à chaque appel (délégation liée à la session de la personne, **30 minutes au plus** par défaut, réglable de 5 à 240 min) |
| **Droits et périmètre effectifs** | Ceux du jeton | **Intersection** entre ceux du jeton et ceux de la personne connectée (relus à chaque appel et au clic) |
| **Actions réservées** | Refusé (`403`) sur les actions sensibles (clôture de départ, remises, non-restitutions, accès applicatifs, reports d'échéance, paramétrage, postes, chartes, sécurité des tickets, exploitation, imports, connecteurs, revues, RGPD et création d'entité) | Autorisé sous confirmation humaine dans la limite de ses droits et du rôle de la personne |
| **Mode strict / souple** | Strict par défaut ; modifiable en souple | **Strict uniquement** (mode souple interdit) |
| **Identifiants externes (`id_externe`)** | Partagés par *système d'origine* | Isolés **par personne délégante** (un collègue ne voit jamais les identifiants externes d'un autre) |

### Passage d'un jeton outil vers un jeton assistant

Un jeton `outil` actif peut être converti en jeton `assistant` depuis la liste *Jetons existants* (bouton **Exiger la validation humaine…**). Ce passage est **à sens unique** :

- un jeton `assistant` ne redevient jamais un jeton `outil` ;
- le passage impose automatiquement le mode **strict** ;
- ses **rôles délégants** ne peuvent plus être modifiés après coup (pour changer les rôles autorisés, créez un nouveau jeton puis révoquez l'ancien).

### Mode strict ou mode souple

- **Mode strict (recommandé, par défaut)** : si une requête envoie un service, un type de matériel ou un code de poste absent des référentiels actifs de Kikan, elle est refusée. Les listes de référence ne sont jamais modifiées par surprise.
- **Mode souple** (réservé aux jetons `outil` existants ou spécifiques) : un service ou un type de matériel inconnu est ajouté automatiquement à la liste. Les postes restent toutefois une liste fermée.
- **Pour un assistant IA, le mode souple est toujours interdit** : une IA ne crée jamais de valeur de liste. Le mode **strict** est imposé d'office et le choix *Souple* n'est pas proposé.

### Durée de validité maximale : 365 jours par défaut (réglable)

- Lors de la création (jeton outil comme assistant), la durée de validité est comprise entre **1 et le maximum réglé** (**365 jours** par défaut, réglable de 1 à 365 jours dans *Paramétrage > Intégrations* ; durée proposée par défaut **90 jours**, réglable jusqu'au maximum). Toute valeur supérieure est refusée côté serveur (`422`).
- **L'échéance ne se prolonge jamais** : pour renouveler un jeton avant son expiration, créez un nouveau jeton, configurez l'assistant avec la nouvelle clé, puis révoquez l'ancien.
- Une fois expiré, le jeton affiche l'état **expiré** dans le tableau : tout appel `/v1` est refusé (`401`) et aucune nouvelle délégation ne peut plus être ouverte.

### Révocation immédiate

Dans **Paramétrage > Intégrations**, tableau **Jetons existants**, cliquez sur **Révoquer…** puis **Confirmer la révocation**. La révocation est **immédiate et irréversible** :

- tout appel `/v1` suivant reçoit `401` ;
- dans la même transaction, Kikan **met fin à toutes les délégations actives** de ce jeton et **annule toutes ses confirmations en attente** en effaçant immédiatement leur contenu.

![Tableau Jetons existants avec un jeton assistant actif (seul le début du jeton est affiché, jamais le secret)](captures/parametrage-jetons-existants.png)

![Fenêtre de confirmation de révocation d'un jeton](captures/parametrage-jeton-revocation.png)

### Hébergement local ou externe et adresses autorisées

À la création (question 4) et dans la colonne **Réseau et mode** du tableau *Jetons existants*, chaque jeton indique son marquage réseau :

- **En local** (présélectionné dans l'assistant de création) : serveur d'IA hébergé dans l'organisation ; au moins une adresse IP ou un réseau CIDR est **obligatoire** (jusqu'à **20 adresses ou réseaux** IPv4 ou IPv6, au plus `/16` en IPv4 et `/48` en IPv6). Hors liste, tout appel `/v1` reçoit un refus **`401`** identique à un jeton invalide, tracé dans le journal d'audit (`jeton_api_adresse_refusee`, au plus 10 traces par minute et par jeton, les refus suivants étant comptés dans la trace d'après). Le premier refus envoie un **e-mail d'alerte** à l'informatique (si la messagerie est active), puis au plus un par **24 h** et par jeton : un refus d'adresse avec le bon secret signale un jeton probablement volé, à révoquer s'il n'est pas attendu. Ces règles valent aussi pour un jeton *externe* doté d'une liste.
- **Externe** : outil ou service hors de l'organisation (encadré rappelant la nécessité d'un avis du DPO) ; la liste d'adresses est facultative (tout appel est refusé s'il provient d'une adresse absente d'une liste renseignée).
- **Sens unique via « Restreindre… »** : sur tout jeton actif, le bouton **Restreindre…** permet de passer d'*externe* à *local* avec des adresses, de poser une liste, de retirer une adresse ou de resserrer un réseau (`jeton_api_reseau_restreint`). Sur un jeton déjà *local*, le choix *Externe* n'est plus proposé. Tout élargissement (repasser en *externe*, ajouter ou élargir une adresse, vider la liste) est refusé (**`422`**) : pour élargir, créez un nouveau jeton.

![Fenêtre « Restreindre… » permettant de limiter un jeton à un hébergement local et à des adresses IP autorisées](captures/parametrage-jeton-restreindre.png)

---

## 3. Créer un jeton assistant pas à pas

L'accès à cette page est réservé aux comptes du rôle **`informatique`**.

### Étapes dans Kikan (parcours en 5 questions)

1. Ouvrez **Administration > Paramétrage**, section **Intégrations**, puis cliquez sur **Nouveau jeton…** dans le groupe **Jetons d'accès à l'API**. Une jauge de **Score de préparation** (sur 7 critères) vous accompagne tout au long du parcours.
2. **Question 1 - Quel rôle voulez-vous lui donner ?** :
   - saisissez le **Nom du jeton** (3 à 60 caractères, affiché sur les cartes de confirmation et dans le journal d'audit) et le **Système d'origine** (2 à 30 caractères en minuscules, chiffres ou tirets, par exemple `ia-locale`) ;
   - choisissez l'un des **4 profils** (*Assistant parc*, *Assistant RH*, *Lecteur d'audit* ou *Sur mesure*) ;
   - vérifiez que **Assistant qui agit pour une personne connectée** est sélectionné et cochez les **rôles autorisés à déléguer** (*Rôle informatique*, *Rôle RH*, *Rôle lecture*). Créez un jeton distinct par profil métier pour respecter le moindre privilège.
3. **Question 2 - Sur quel périmètre peut-il agir ?** : cochez **Toute l'organisation** (requis pour les lectures et actions globales d'administration, d'audit, de RGPD ou d'exploitation) ou sélectionnez uniquement les **entités** autorisées.
4. **Question 3 - Que peut-il faire ?** :
   - lisez les **3 cartes de permissions** : **Lecture** (cyan), **Actions avec votre confirmation** (jaune) et **Jamais autorisé** (rouge, opérations hors API pour tout jeton) ;
   - dépliez **Personnaliser** si vous souhaitez cocher ou décocher des droits domaine par domaine : l'interface n'y propose que les droits utilisables sur `/api/v1` pour cet usage et ces rôles (*Écrire les tickets*, refusé en `403` sur `/api/v1` aux assistants, n'est pas proposé ; inversement, pour un jeton *outil*, les 23 actions que `/api/v1` refuse en `403` aux outils ne sont pas proposées par l'interface, bien que `POST /integrations/tokens` accepte d'enregistrer tout droit connu). Le mode **strict** est imposé d'office.
5. **Question 4 - Où est-il hébergé ?** : gardez **En local** et renseignez les **Adresses autorisées (CIDR, obligatoire)** de votre serveur d'assistant, ou choisissez **Externe** après validation par votre DPO.
6. **Question 5 - Combien de temps doit-il fonctionner ?** : choisissez parmi les durées proposées (**30 jours**, la durée recommandée **90 jours** par défaut, le maximum **365 jours** par défaut, réglables dans *Paramétrage > Intégrations*) ou une autre durée entre 1 et le maximum réglé, puis cliquez sur **Vérifier**.
7. **Vérification avant création** : contrôlez les 7 points de préparation, testez au besoin le profil localement sans requête réseau avec **Simuler une action permise** / **Simuler une action interdite** (pastilles avec icône et mot explicite : *Aperçu seulement*, *Simulation*, *Nécessite votre confirmation*, *Refusé*), puis cliquez sur **Créer le jeton**.
8. Dans la fenêtre **Jeton créé**, cliquez sur **Copier la clé** et rangez immédiatement le secret dans la configuration de votre assistant : **il ne sera plus jamais affiché** (seule son empreinte SHA-256 est conservée). Cliquez enfin sur **J'ai noté le jeton, fermer**. Vous pouvez relire à tout moment les 3 cartes d'un jeton existant via **Voir les droits…**.

![Création d'un jeton assistant dans Paramétrage > Intégrations](captures/parametrage-jeton-assistant.png)

### Choisir les droits au plus juste : tableau des familles

Un assistant ne reçoit jamais plus de droits que la personne connectée qui lui délègue la conversation. Le tableau ci-dessous regroupe les familles de droits disponibles (68 droits au total, dont `tickets_ecriture` qui reste réservé aux jetons outil).

| Famille | Droits de **lecture** | Droits d'**écriture / action** (tous sous confirmation 0c, sauf mention) | Rôles pouvant déléguer | Portée globale exigée |
|---|---|---|---|---|
| **Matériel et parc** | Lire le matériel (`assets_lecture`), fiches du matériel (`fiche_materiel_lecture`, tracée), retours en stock (`retours_stock_lecture`), échéances de renouvellement (`renouvellements_lecture`, IT) | Écrire le matériel et reporter une échéance (`assets_ecriture`, IT seul), corriger une fiche matériel et remettre en stock un matériel rendu (`materiel_correction`, IT seul, carte avant/après ; `notes` et `reforme -> stock` restent à l'écran), dupliquer un matériel en 1 à 50 exemplaires sans copier les notes (`materiel_duplication`, IT seul), supprimer du matériel jamais remis (`materiel_suppression`, IT seul), passer du matériel au statut réformé en lot (`materiel_reforme`, IT seul) | Lecture : IT, RH (et `lecture` pour fiches et retours) ; Écriture : IT | Non (périmètre) |
| **Salariés, arrivées et départs** | Lire les salariés (`users_lecture`) | Écrire les salariés (`users_ecriture`), déclarer des arrivées (`arrivees_ecriture`), corriger une fiche (`users_correction`), déclarer ou clôturer un départ (`depart_ecriture`), supprimer définitivement des salariés (`salaries_suppression`, IT seul) | IT, RH (suppression : IT seul) | Non (périmètre) |
| **Besoins de matériel** | Lire les besoins (`besoins_lecture`) | Déclarer ou corriger un besoin (`besoins_ecriture` ; correction via assistant sous confirmation), changer le statut d'un besoin (`besoins_statut` ; en RH : annulation d'un besoin en demande seulement) | IT, RH | Non (périmètre) |
| **Remises et documents scellés** | Lire les remises (`remises_lecture`, sans nom), lire les PDF scellés signés (`documents_lecture`, droit sensible, lecture tracée) | Préparer une remise à signer ou constater une non-restitution (`remises_ecriture`, IT seul) | Lecture : IT, RH ; Écriture : IT | Non (périmètre) |
| **Accès applicatifs** | Lire le catalogue d'applications et les accès des salariés (`applications_lecture`, lecture tracée) | Attribuer, modifier ou retirer un accès applicatif (`applications_ecriture`) | IT, RH | Non (périmètre) |
| **Tickets et sécurité** | Lire les tickets (`tickets_lecture`, droit sensible), lire les notes internes (`tickets_interne` ; lecture seule pour un assistant, l'ajout de commentaire interne exigeant aussi `tickets_ecriture`), pièces jointes (`pieces_jointes_tickets_lecture`, tracée), compteurs (`compteurs_tickets_lecture`), statistiques (`stats_tickets_lecture`), dossiers sécurité (`tickets_securite_lecture`, droit sensible, tracée), fiche du correctif (`correctifs_lecture`, tracée), propositions EDR d'un correctif (`edr_propositions_lecture`, droit sensible, absent par défaut : noms de machines et vulnérabilités ; Kikan contrôle le jeton et son responsable informatique, jamais l'utilisateur de l'assistant - réservé à l'assistant du service informatique, jamais dans l'assistant général) | Changer le statut d'un ticket et y ajouter un commentaire public (`tickets_suivi_ecriture` : la carte montre le texte complet et l'e-mail éventuel au salarié ; ni note interne, ni ticket de sécurité), modifier la nature, la criticité ou le matériel d'un ticket (`tickets_edition` : route réservée aux assistants, la carte montre avant/après ; ni création, ni titre, ni demandeur, ni ticket clos ou de sécurité), qualifier et instruire un dossier sécurité, ou écarter la suspicion posée par l'analyse d'un mail sans qualifier le ticket (`tickets_securite_ecriture`, droit sensible), supprimer des pièces jointes hors tickets sensibles (`pieces_jointes_tickets_suppression`), modifier la fiche du correctif (`correctifs_ecriture`), ajouter des appareils à un correctif et mettre à jour leur état (`correctifs_appareils_ecriture` : la carte montre les états, les restants et l'échéance ; ni retrait), valider un déploiement général (`correctifs_deploiement_ecriture` avec `correctifs_lecture` : la carte montre le ticket, le nombre d'appareils corrigés, en échec et laissés de côté), créer un ticket de correctif depuis un avis CERT-FR (`correctifs_creation` : l'avis est relu au moment de la validation). *Note : `tickets_ecriture` est impossible pour un assistant.* | IT uniquement | Non (périmètre) |
| **Référentiels, postes, paramétrage et chartes** | Lire les référentiels (`referentiels_lecture`), le paramétrage global (`parametrage_lecture`, IT), les chartes (`chartes_lecture`, tracée ; fichier source réservé IT) | **Sans carte 0c** : demander l'ajout d'un poste (`postes_demande`, IT/RH, validée ensuite par un autre IT). **Avec carte 0c (IT)** : modifier référentiels/paramètres/coûts (`parametrage_ecriture`), supprimer un élément de référentiel, une application ou un coût (`parametrage_suppression`), fusionner marques/modèles (`parametrage_fusion`, irréversible), accepter/refuser une demande de poste (`postes_validation`, jamais sa propre demande), changer le code d'un poste (`postes_code_ecriture`), déposer/archiver une charte (`chartes_ecriture`) | Lecture référentiels/chartes et demande de poste : IT, RH ; Paramétrage et écriture : IT | **Oui** pour le paramétrage global et les postes ; périmètre pour les chartes d'entité |
| **Pilotage et recherche** | Statistiques du parc (`stats_parc_lecture`), prévisions budgétaires (`previsions_lecture`), rapport de détention (`detentions_lecture`, tracée), recherche globale (`recherche_lecture`) | Aucun (lecture seule) | IT, RH, `lecture` | Non (périmètre) |
| **Audit, revues d'accès et RGPD** | Journal d'audit (`audit_lecture`, IT), revues et lignes (`revues_lecture`), rapport d'accès et anomalies (`revues_acces_lecture`), retraits à faire (`revues_retraits_lecture`, IT), période de revue (`revues_periode_lecture`, IT), rapport clôturé vérifié par empreinte (`revues_rapport_lecture`, IT), conservation et aperçu de purge RGPD (`rgpd_lecture`, compteurs seuls, IT) | Lancer une revue et régler la période (`revues_action`), allonger les durées de conservation RGPD (`rgpd_action`) | `revues_lecture` et `revues_acces_lecture` : IT, RH, `lecture` ; reste : IT | **Oui** pour audit, période, RGPD et actions |
| **Exploitation, e-mails, import et connecteurs** | État certificat/stockage/sauvegardes (`exploitation_lecture`), réglages e-mails sans adresses (`emails_lecture`), description et lots d'import (`import_lecture`), état GLPI/LDAP/Microsoft 365 sans secrets (`connecteurs_lecture`) | Tester le stockage et déposer les documents en attente (`exploitation_action`), régler les rappels / envoyer un e-mail de test à son compte / lancer un envoi (`emails_action`), importer un fichier ou annuler un import (`import_action`), régler/tester/synchroniser GLPI et tester LDAP ou Microsoft 365 (`connecteurs_action`) | IT uniquement | **Oui** (toute l'organisation) |
| **Comptes, jetons et entités** | Liste des comptes sans nom ni e-mail (`comptes_lecture`, tracée), liste des jetons sans secret (`jetons_lecture`, tracée), entités du périmètre (`entites_lecture`, tracée) | Créer une entité, la renommer ou changer son état (`entites_action`), révoquer un jeton (`jetons_action`), désactiver un compte (`comptes_action`) | IT uniquement | **Oui** pour les comptes, les jetons et les actions ci-contre ; périmètre pour la lecture des entités |

**Bonne pratique de démarrage** : commencez avec un jeton limité aux **droits de lecture** utiles au besoin, vérifiez le comportement de l'assistant sur des questions réelles, puis n'ajoutez les droits d'écriture ou d'action que lorsqu'ils apportent un gain avéré.

---

## 4. Le cycle simulation, carte, clic

Chaque écriture demandée par un assistant suit un parcours strict en quatre temps :

1. **Délégation de conversation (30 minutes maximum par défaut, réglable de 5 à 240 min)** : la personne connectée confie sa conversation au jeton assistant. La délégation dure au plus la durée maximale réglée (**30 minutes** par défaut) et ne dépasse jamais la durée de la session. Elle se coupe automatiquement à la déconnexion, au changement ou à la réinitialisation du mot de passe, à la désactivation du compte ou à la révocation du jeton.
   - **Où** : page **À valider**, bloc **Votre assistant**. Le bouton **Confier à un assistant** ouvre le choix parmi **vos** assistants (ceux dont le jeton autorise votre rôle, actifs et non expirés), puis **Générer le code**. Le **code de délégation** s'affiche **d'emblée et une seule fois**, avec l'heure de fin ; copiez-le (bouton **Copier le code**) et collez-le dans votre assistant. **Masquer le code** l'efface de la page ; le recharger, changer de page ou fermer l'onglet l'efface aussi, et Kikan ne le renvoie jamais (il n'en garde que l'empreinte). Ne partagez pas votre écran pendant que le code est affiché.
   - **Suivre et arrêter** : la délégation active montre l'assistant, l'heure de fin et le temps restant. Un lecteur d'écran est prévenu une seule fois à 10, 5 et 1 minute ; sous 5 minutes, « Moins de 5 minutes » s'écrit à l'écran. **Mettre fin** demande une confirmation, puis annule les demandes en attente de cet assistant. Une nouvelle délégation du même assistant met fin à l'ancienne et son ancien code ne marche plus. Il n'y a pas de bouton « Prolonger » : pour continuer, confiez de nouveau la conversation (nouveau code).
   - **Si la délégation est coupée** (déconnexion, nouveau mot de passe, compte désactivé, jeton révoqué), l'écran dit « La délégation a été coupée » ; à l'échéance, « La délégation a pris fin ». Après un rechargement de la page, ce message revient pendant **10 minutes** par défaut (réglable de 1 à 60 min ; le motif vient de Kikan). Si aucun assistant n'est autorisé pour votre profil, le bloc l'indique et le bouton n'apparaît pas : demandez à l'informatique d'en autoriser un (page Intégrations).

![Bloc Votre assistant : choix de l'assistant](captures/delegation-assistant-choix.png)

![Code de délégation affiché une seule fois (valeur fictive)](captures/delegation-assistant-code.png)

![Délégation active et temps restant](captures/delegation-assistant-active.png)
2. **Simulation (`?dry_run=true`)** : l'assistant prépare l'action. Kikan normalise les valeurs, vérifie les droits, le périmètre et les règles métier, refuse les caractères invisibles ou de contrôle, **n'écrit rien en base**, et enregistre une **confirmation en attente** valable **5 minutes** par défaut (réglable de 1 à 60 min ; plafond : **20 confirmations en attente** par personne, et **3 dépôts de charte** en attente).
3. **Ouverture depuis « À valider »** : dès qu'une carte attend, qu'une délégation est active ou qu'un assistant vous est disponible (pour pouvoir lui confier la conversation), l'entrée **À valider** apparaît dans le menu de gauche de la personne concernée, accompagnée d'un badge rouge indiquant le nombre de cartes en attente. La liste n'affiche aucune donnée de salarié (opération, entité, assistant, heure, compte à rebours et lien **Ouvrir**).

![Menu latéral avec l'entrée À valider et son compteur rouge](captures/confirmation-menu-a-valider.png)

![Liste À valider](captures/confirmation-a-valider.png)

4. **Vérification de la carte et clic humain** : la personne ouvre la carte bleue **« Récapitulatif Kikan »**, relit les informations rendues directement par Kikan, puis clique sur le bouton d'action explicite (par exemple **Valider et créer le salarié** ou **Valider et compléter la fiche**). Kikan exécute alors l'écriture sous verrou, efface aussitôt le détail temporaire et affiche un **reçu** confirmant l'opération.

![Carte de confirmation en attente](captures/confirmation-carte.png)

![Carte de modification avant / après](captures/confirmation-modification.png)

![Reçu après validation](captures/confirmation-recu.png)

### Que vérifier avant de cliquer

Avant de valider une carte, la personne doit contrôler cinq points :

- **L'opération et son origine** : le bandeau bleu indique exactement ce qui sera fait, quel assistant l'a proposé (`Proposé par ...`) et pour quelle entité.
- **Le contexte relu par Kikan** : pour un besoin, un départ, une remise, un accès applicatif ou un report d'échéance, Kikan relit directement en base le salarié, le matériel ou l'application concernés (l'assistant ne peut pas falsifier ce contexte).
- **Les champs et l'effet réel** : en création, tous les champs figurent sur la carte (y compris ceux laissés à `non renseigné`). En modification ou liaison, le tableau **Avant / Après** surligne ce qui change, et un tableau séparé **Valeurs proposées non écrites** signale toute proposition que Kikan ignorera (par exemple un champ déjà renseigné sur une fiche salarié, un e-mail déjà pris ou une échéance figée).
- **Le libellé du bouton et l'empreinte** : le bouton annonce toujours l'action réelle (jamais un simple « OK »). Le numéro `CNF-XXXX` et l'empreinte courte (`xxxx xxxx ... xxxx`, SHA-256 complet sous *Détails techniques*) garantissent que le clic valide exactement le contenu affiché.
- **Le compte à rebours** : la carte expire au bout de **5 minutes** (affichage en rouge sous 60 secondes).

### Que signifient `409 situation_modifiee`, l'expiration et l'annulation ?

Au moment du clic, Kikan verrouille les données concernées et **revérifie toutes les conditions** avant d'écrire quoi que ce soit :

- **`409 situation_modifiee`** : la situation en base a changé entre la simulation de l'assistant et votre clic (par exemple, un collègue a modifié la fiche entre-temps, le matricule ou l'e-mail vient d'être attribué, le matériel a déjà été remis, un réglage a été modifié à l'écran, ou minuit est passé et fait changer un statut `prevu`/`actif`). **Rien n'est écrit** et la carte est annulée. Il suffit de demander à l'assistant de préparer à nouveau l'opération.
- **Expiration (`410`)** : le délai de **5 minutes** est dépassé. Le contenu est effacé et rien n'est écrit ; demandez à l'assistant de relancer la simulation.
- **Déjà traitée (`409`)** : une carte est à usage unique ; un double clic ou un clic sur une carte déjà validée, refusée ou annulée ne déclenche jamais de seconde écriture.

Autres motifs d'annulation possibles d'une carte en attente :

| Motif | Explication |
|---|---|
| `remplacee` | L'assistant a envoyé une nouvelle simulation sur le même élément dans la même conversation : seule la plus récente reste active. |
| `delegation_terminee` | La délégation s'est terminée, a été remplacée ou le jeton a été révoqué. |
| `session_fermee` | La personne s'est déconnectée ou sa session a été révoquée. |
| `empreinte_differente` | L'empreinte renvoyée ne correspond plus au contenu préparé (sécurité anti-altération). |
| `droit_retire` (`403`) | Le droit requis a été retiré au jeton ou au rôle de la personne avant le clic. |
| `perimetre_retire` (`404`) | L'élément est sorti du périmètre commun (ou a disparu) avant le clic. |
| `action_echouee` (`502`) | Un service distant (stockage, SMTP, GLPI, LDAP ou Microsoft 365) a échoué au moment du clic : rien n'a été écrit. |

### La case « Je n'ai pas demandé cette action »

Si une carte apparaît dans *À valider* alors que la personne n'en est pas à l'origine (erreur importante de l'assistant ou suspicion d'injection de consigne) :

1. Cliquez sur **Refuser**. Une fenêtre *« Refuser cette demande ? »* s'ouvre (aucun motif libre n'est demandé).
2. Cochez **« Je n'ai pas demandé cette action »**.
3. Cliquez sur **Refuser la demande**.

![Fenêtre de refus avec la case « Je n'ai pas demandé cette action » cochée](captures/confirmation-refus.png)

Conséquences immédiates côté serveur :

- rien n'est écrit et le contenu de la carte est effacé ;
- une ligne **`confirmation_signalee`** apparaît dans le journal d'audit avec un **badge rouge Alerte** ;
- si la messagerie SMTP est active dans Kikan, un **e-mail d'alerte** (`[Kikan] Action d'assistant signalée`) est envoyé automatiquement à l'équipe informatique (comptes `informatique` avec e-mail et adresse de liste). Cet e-mail cite le compte, le nom du jeton, le numéro `CNF-XXXX` et l'opération, mais **ne contient aucune donnée de salarié** ;
- l'assistant ne sait jamais que la demande a été signalée : il voit seulement `statut: "refusee"`.

**Réflexe administrateur en cas d'alerte** : vérifiez la ligne `confirmation_signalee` dans *Administration > Journal d'audit* et, en cas de comportement anormal, **révoquez immédiatement le jeton** dans *Paramétrage > Intégrations*.

---

### Cycle d'une délégation

Diagramme d'états (Mermaid). Les mêmes états et le processus sont en BPMN 2.0 (draw.io) : [états](processus/delegation-assistant-02-etats.drawio) et [processus complet](processus/delegation-assistant-01-confier-la-conversation.drawio).

```mermaid
stateDiagram-v2
    [*] --> CodeAffiche : Générer le code
    CodeAffiche --> Active : Masquer, changer de page ou recharger
    Active --> Terminee : Mettre fin (la personne)
    Active --> Echue : 30 minutes ou fin de session
    Active --> Coupee : Kikan (session, mot de passe, compte, jeton)
    Active --> Remplacee : Nouvelle délégation du même assistant
    CodeAffiche --> Terminee : Mettre fin depuis un autre onglet
    CodeAffiche --> Echue : 30 minutes ou fin de session
    CodeAffiche --> Coupee : Kikan
    CodeAffiche --> Remplacee : Nouvelle délégation du même assistant
    Terminee --> [*]
    Echue --> [*]
    Coupee --> [*]
    Remplacee --> [*]
```

### Exemple de connecteur (à adapter)

[`scripts/exemple_assistant.py`](../scripts/exemple_assistant.py) montre le cycle complet en Python (3.9 ou plus, bibliothèque standard seule). C'est un **exemple**, pas un service de Kikan : il ne garde rien et ne clique jamais à la place de la personne.

```bash
export KIKAN_API_URL=https://kikan.exemple.test:3443/api
export KIKAN_CA_BUNDLE=/chemin/autorite.pem     # seulement avec une autorité interne ou le certificat auto-signé
read -rs KIKAN_API_TOKEN && export KIKAN_API_TOKEN    # jeton assistant, saisi sans être affiché
read -rs KIKAN_DELEGATION && export KIKAN_DELEGATION  # code copié depuis la page « À valider »

python3 scripts/exemple_assistant.py lire
python3 scripts/exemple_assistant.py proposer --id-externe demo-001 --nom EXEMPLE --prenom Camille --entite DEMO
python3 scripts/exemple_assistant.py suivre IDENTIFIANT_DE_CARTE
```

Essayez-le sur une instance de test avec des données fictives : une carte validée crée réellement la fiche.

| Limite | Valeur | Ce que fait l'exemple |
|---|---|---|
| Délégation | 30 minutes | sur `401`, demande un nouveau code |
| Carte | 5 minutes | relit `GET /v1/confirmations/{id}` toutes les 5 secondes, puis annonce `validee`, `refusee`, `expiree` ou `annulee` |
| Cartes en attente | 20 par personne | sur `429` sans `Retry-After`, s'arrête et l'explique |
| Débit | 300 requêtes par minute et par jeton | sur `429` ou `503` avec `Retry-After`, attend (60 s au plus), trois essais |

Codes de sortie : `0` fait, `1` erreur (dont `conflit` ou `refuse` à la simulation), `2` arguments, `3` carte refusée, expirée ou annulée. Il refuse le `http` vers une autre machine, ne suit aucune redirection, n'utilise pas les mandataires (proxy) de l'environnement et n'affiche ni le jeton ni le code.

## 5. Traçabilité et alerte sur PDF scellé altéré

### Ce que le journal d'audit enregistre

Accessible au rôle `informatique` dans **Administration > Journal d'audit**, le journal trace l'activité de l'API avec une **double identité** :

- **Compte** (`actor`) : `api:<nom du jeton>` ;
- **Confirmé par** (`confirme_par`) : l'identifiant du compte humain qui a cliqué dans son navigateur (renseigné uniquement par Kikan depuis la session ; un champ `confirme_par` envoyé par l'API est refusé en `422` ou ignoré : il n'est jamais pris en compte).

Dans le journal d'audit, vous pouvez filtrer par **Confirmé par** et cocher **Seulement les écritures confirmées**. Les lignes en échec (`4xx`/`5xx`) et les demandes signalées (`confirmation_signalee`) portent un badge rouge **Alerte**.

![Journal d'audit filtré sur les écritures confirmées : confirmation_validee et confirmation_signalee avec le badge Alerte](captures/confirmation-journal.png)

Événements enregistrés :

- **Délégations** : `delegation_creee`, `delegation_terminee` (manuelle, déconnexion ou révocation du jeton).
- **Confirmations** : `confirmation_creee`, `confirmation_validee`, `confirmation_refusee`, `confirmation_signalee`, `confirmation_expiree`, `confirmation_annulee` (avec motif), `confirmation_acces_refuse` (tentative d'accès par un autre compte).
- **Simulations et écritures** : chaque simulation (`*_simulation`), puis l'action métier au moment du clic avec `confirme_par` (jamais de nom de salarié ni de valeur saisie dans le détail ; seul le gabarit de route est journalisé par l'API).
- **Lectures sensibles** : téléchargement d'un PDF scellé, consultation des accès applicatifs, des chartes, d'un dossier sécurité, d'une pièce jointe de ticket, d'une fiche matériel, du rapport de détention, du journal d'audit, des revues d'accès, du RGPD, de l'exploitation, des connecteurs, des comptes, des jetons et des entités (avec le jeton, le compte délégant et le numéro de délégation).

> *Rappel d'exploitation* : l'API ne journalise jamais les paramètres nominatifs dans ses propres journaux, mais le journal d'accès du serveur web Nginx enregistre les chemins complets, où peut figurer un identifiant externe nominatif : à traiter à l'installation (voir [SECURITY.md](../SECURITY.md), section « Risques acceptés et limites connues », point « Journaux d'accès et identifiants externes »).

### Alerte envoyée quand un PDF scellé a été altéré

Kikan contrôle l'intégrité (empreinte SHA-256) des documents PDF scellés **au moment de leur lecture**, aussi bien depuis l'interface web que depuis l'API `/v1` :

- **Rapport PDF scellé d'une revue d'accès** (écran *Revue des accès* et `GET /v1/revues/{id}/rapport`) :
  - si le fichier stocké ne correspond plus à son empreinte enregistrée en base, Kikan **bloque la lecture** (`409` neutre : document altéré) ;
  - enregistre **`revue_rapport_altere`** dans le journal d'audit (avec l'identité du lecteur ou du jeton et du compte délégant, sans donnée de salarié) ;
  - envoie automatiquement un **e-mail d'alerte** (si SMTP est configuré) à tous les comptes `informatique` actifs disposant d'une adresse e-mail : sujet `[Kikan] Rapport de revue d'accès altéré - revue n° <id>`, sans aucune donnée de salarié ni titre libre ;
  - un **anti-rafale** limite l'envoi à **une alerte e-mail par revue toutes les 24 heures** (la trace d'audit reste enregistrée à chaque lecture). L'envoi et un éventuel échec SMTP sont eux-mêmes tracés (`revue_rapport_altere_alerte` / `revue_rapport_alerte_echec`) ;
  - **conduite à tenir** : ne pas se fier au fichier altéré, vérifier le stockage et restaurer le document depuis une sauvegarde saine (voir [docs/SAUVEGARDE.md](SAUVEGARDE.md)).
  - *Précision importante* : ce contrôle s'effectue **à la lecture** (écran ou API `/v1`) ; il n'existe pas de balayage périodique automatique en arrière-plan.
- **Accusés scellés de remise, restitution ou échange et chartes PDF** :
  - leur empreinte SHA-256 est également vérifiée à chaque lecture (écran et `/v1`), ce qui bloque immédiatement le téléchargement si le fichier a été modifié (erreur `500`, et ligne d'audit `document_altere` pour une remise), mais **sans envoi automatique d'e-mail d'alerte**.

---

## 6. RGPD et hébergement local

Les traitements liés aux jetons d'API, aux délégations, aux cartes de confirmation et aux lectures de contrôle sont documentés dans la **fiche T-06** du modèle de registre des traitements : [docs/modeles/registre-traitements-rgpd.md](modeles/registre-traitements-rgpd.md) (voir aussi [docs/RGPD.md](RGPD.md)).

Points clés à reprendre avec le DPO de votre organisation (les choix de conception de Kikan ont été validés par le DPO du projet le 01/12/2026) :

- **Hébergement local du LLM, sans transfert hors UE** : Kikan est conçu pour être piloté par un assistant IA **hébergé localement** dans votre propre infrastructure. Dans ce schéma, **aucune donnée ne sort de l'organisation** : aucun sous-traitant tiers et aucun transfert hors Union européenne.
  - *Attention* : si une organisation décidait de brancher un fournisseur d'IA externe ou cloud, elle devrait refaire l'analyse RGPD complète (contrat de sous-traitance art. 28, transferts hors UE, conservation des conversations par le fournisseur) et mettre à jour son AIPD (art. 35).
- **Base légale** (fiche T-06, validée par le DPO du projet) :
  - **intérêt légitime** (art. 6.1.f RGPD) : piloter l'application par l'API pour automatiser des actions (gestion du parc et des habilitations sans ressaisie) ;
  - **obligation de sécurité du traitement** (art. 32 RGPD) : pour le journal d'audit, le rapport de revue vérifié, l'alerte d'altération et les lectures d'exploitation.
- **Minimisation et durées courtes intégrées** :
  - les clés de jetons (`kik_...`) et de délégations (`kdg_...`) sont conservées uniquement sous forme d'empreinte SHA-256 ;
  - le contenu temporaire d'une carte de confirmation (y compris sa cible et un éventuel fichier d'import) est **effacé dès la décision** ; à l'expiration (5 minutes), il est effacé au plus tard au passage suivant du planificateur, qui tourne toutes les 5 minutes ; la ligne technique résiduelle et les délégations expirées sont **supprimées automatiquement au bout de 24 heures** ;
  - la durée de vie d'un jeton est plafonnée à **365 jours** ;
  - les réponses `/v1` sont minimisées (par exemple : journal d'audit sans IP ni détail libre, rapport de revue clôturée identifié par matricule sans nom ni commentaire, état RGPD en compteurs uniquement, connecteurs sans secrets ni adresses e-mail).

---

## 7. Dépannage court

Lorsqu'un appel de l'assistant échoue, le code HTTP indique immédiatement la cause :

| Code HTTP | Signification | Causes fréquentes et action administrateur |
|---|---|---|
| **`403`** | Accès refusé | - Le droit demandé n'est pas coché sur le jeton, ou n'est pas autorisé au rôle de la personne connectée.<br>- L'assistant a tenté d'écrire sans `?dry_run=true`, ou d'appeler une route interdite aux assistants (`tickets_ecriture`, lots `_batch`), ou un jeton *outil* a appelé une route réservée à un *assistant*.<br>- L'action exige le périmètre **Toute l'organisation** alors que le jeton ou le compte est limité à des entités.<br>- La personne tente de valider sa propre demande de poste, ou d'écrire via les routes génériques sur un ticket de sécurité (`signale`/`incident`). |
| **`404`** | Introuvable (**réponse neutre**) | - L'élément n'existe pas **ou** se trouve **hors du périmètre commun** (jeton et personne) : Kikan renvoie volontairement le même `404` pour ne jamais révéler l'existence d'une fiche hors périmètre.<br>- Demande de confirmation ou demande de poste appartenant à une autre personne ou à un autre jeton.<br>- Pièce jointe d'un ticket sensible (`signale` ou `incident`) : volontairement masquée en `404`.<br>- Rapport d'une revue d'accès pas encore clôturée. |
| **`422`** | Données refusées | - En mode **strict**, un `service` ou un `code_poste` absent des référentiels actifs, lors d'une arrivée (`POST /v1/arrivees`) ou d'une correction de fiche (`PATCH /v1/users`), ou une `categorie` ou une `gamme` de besoin inconnue (quel que soit le mode) : demander à l'assistant de relire les référentiels avant de préparer l'action. *Attention* : pour la création ou la mise à jour d'un salarié ou d'un matériel (`PUT /v1/users`, `PUT /v1/assets`), une valeur hors référentiel ne donne pas d'erreur `422` mais une réponse `200` avec `resultat: "refuse"` et le message « Valeur hors referentiel ».<br>- Champ obligatoire manquant, format ou bornes invalides, ou champ interdit (envoi de `confirme_par`, réglage sensible SMTP/GLPI, baisse d'une durée de conservation RGPD, référence SMSI).<br>- Présence d'un caractère invisible ou de contrôle Unicode dans un texte. |
| **`429`** | Trop de requêtes ou de demandes en attente | Quatre limites existent :<br>1. **Débit dépassé** : plus de **300 requêtes par minute** par jeton (en-tête `Retry-After: 60`, réessayer après une minute).<br>2. **20 confirmations en attente** déjà ouvertes pour la personne : valider, refuser ou attendre leur expiration (5 minutes).<br>3. **3 dépôts de charte** en attente pour la personne.<br>4. **10 demandes de poste** en attente pour la personne (assistant inclus) ou pour un jeton outil. |

*(Pour mémoire : **`401`** signifie que le jeton est invalide, révoqué ou expiré, ou que la délégation de 30 minutes a expiré ou a été coupée (déconnexion, par exemple), ou encore que le rôle de la personne ne fait pas partie des *rôles délégants* du jeton ; **`409`** signale un conflit métier, une carte déjà traitée, un changement de situation au clic `situation_modifiee` ou un rapport de revue altéré ; **`410`** signifie que la carte a dépassé ses 5 minutes.)*

---

## Captures d'écran restant à ajouter (pour les mainteneurs)

Les captures de ce guide sont produites par la suite Playwright `tests/e2e/captures/catalogue.js` sur des données fictives (aucune capture n'est fabriquée ni retouchée à la main). Restent à ajouter :

- [ ] **Une carte avec l'encadré « Valeurs proposées non écrites »** (liaison sans écrasement d'un champ déjà renseigné).
- [ ] **Une carte annulée (`situation_modifiee`) ou expirée.**
