# Revue périodique des droits d'accès

Page **Revue des accès** (menu de gauche). Elle répond à l'exigence de **revue périodique des droits d'accès** de l'ISO 27001 (A.5.18) :
repérer les accès qui ne devraient plus exister, les faire valider par les RH de chaque entité, et conserver une **preuve scellée**.

Tous les rôles consultent la page **dans leur périmètre** (comptes limités à des entités : voir [Cloisonnement par entité](../README.md#cloisonnement-par-entité)).

![Anomalies d'accès détectées](captures/revue-anomalies.png)

## Les quatre onglets

| Onglet | Pour qui | Contenu |
|---|---|---|
| **Anomalies** | tous | accès actifs d'un salarié **sorti**, d'un salarié dont la **date de sortie est dépassée**, ou vers une **application désactivée**. Le nombre apparaît aussi sur le tableau de bord. |
| **Qui a accès à quoi** | tous | tous les accès, avec filtres par entité et par application ; export **Excel** et **CSV** (les cellules sont protégées contre l'injection de formules). |
| **Revues** | tous (lancer : informatique) | les campagnes de validation. |
| **Retraits à confirmer** | informatique | les accès retirés dans Kikan et qui restent à retirer dans l'application concernée. |

## Déroulement d'une revue

1. **Lancer** (informatique) : titre, date limite facultative, entités et applications concernées (rien de coché = tout). Une ligne est créée pour
   **chaque accès actif**, avec son éventuelle anomalie. Une seule revue peut être en cours à la fois.
2. **Décider** (RH dans leur périmètre, informatique) : cocher des lignes puis **Maintenir** ou **À retirer**, avec un commentaire facultatif.
   Un RH ne voit et ne décide que sur les accès des salariés de ses entités ; hors périmètre, la ligne n'existe pas (404). Le rôle *lecture* consulte seulement.
   Une décision se corrige tant que la revue est en cours (*Remettre à traiter*).
   La recherche des lignes (nom, prénom, matricule, application) ne tient compte ni des accents ni de la casse : « operateur » trouve « Opérateur ».
3. **Clôturer** (informatique) : possible uniquement quand **toutes** les lignes sont décidées. À la clôture :
   - les accès « à retirer » passent à **non** dans Kikan (la ligne et son historique sont conservés) ;
   - un **rapport PDF scellé** (signature PAdES, comme les remises) est enregistré dans le stockage actif, avec son empreinte SHA-256 ;
   - les retraits deviennent des tâches.

   Si une décision, un accès à retirer ou une autre donnée du rapport (nom d'une entité, modèle de PDF) change pendant la clôture, ou si un salarié de la revue est
   purgé, elle est refusée (409) et rien n'est écrit : vérifier les décisions, puis relancer. Elle est refusée de même (401 ou 403) si le compte qui clôture est
   désactivé, change de rôle ou se déconnecte avant la fin.
4. **Confirmer les retraits** (informatique) : Kikan est un **registre**, il ne coupe pas le droit dans l'application. Une fois l'action faite dans l'application
   (annuaire, ERP...), cocher *Retiré dans le système*. La confirmation est journalisée.

Le rapport scellé reprend le périmètre, les dates, les relecteurs et chaque décision. Il désigne les personnes **par leur matricule** (jamais le nom).
Il se télécharge depuis la revue clôturée (informatique) ; Kikan vérifie son empreinte à chaque téléchargement.

![Une revue en cours : les accès à retirer sont décidés](captures/revue-campagne.png)

*Captures réalisées avec le jeu de données de démonstration.*

## Période de la revue périodique

L'ISO 27001 demande de revoir les droits d'accès **à intervalles réguliers** ; l'intervalle est fixé par votre SMSI. Kikan le règle dans
**Paramétrage, onglet Revue des accès** (rôle informatique seulement) : **1, 3, 6 ou 12 mois**, **12 mois par défaut** (le comportement d'avant ce réglage).

![Paramétrage, onglet Revue des accès : période et historique](captures/parametrage-revue-acces.png)

- **Revue complète** : une revue de **toutes les entités** et de **toutes les applications qui suivent la période globale** (aucune case cochée suffit ;
  cocher au moins toutes ces applications aussi). Les applications qui ont une **période propre** n'en font pas partie (voir ci-dessous). Une revue
  **partielle** (une entité, quelques applications) reste utile mais **ne repousse pas l'échéance**. Le caractère complet d'une revue est évalué avec le
  catalogue actuel : une application ajoutée depuis, et non cochée, rend partielle une revue qui cochait toutes les applications une à une.
- **Échéance** : date de **clôture de la dernière revue complète** + la période, en **mois calendaires** (15/09 + 3 mois = 15/12 ; 31/08 + 6 mois = 28/02,
  le jour manquant est ramené au dernier jour du mois). Sans aucune revue complète clôturée, la revue est à lancer dès maintenant.
- **Aperçu** : avant d'enregistrer, l'écran donne l'échéance et l'état qui résulteraient de la période choisie.
- **Confirmation** : *Enregistrer* ouvre une fenêtre avant / après (période, prochaine échéance, état). Raccourcir peut rendre la revue **en retard
  immédiatement** (avertissement rouge) ; allonger la retarde (avertissement orange). L'échéance est recalculée tout de suite ; une revue en cours
  n'est pas modifiée (sa date limite reste la même).
- **Référence de la décision SMSI** (facultative, 100 caractères au plus, sans nom de personne) : conservée **uniquement dans le journal d'audit**.
- **Conflit** : si un autre compte a changé la valeur depuis l'affichage, l'enregistrement est refusé (409) et l'écran se recharge avec la valeur à jour.
- **Historique** : l'onglet montre les 5 dernières modifications (date, compte, ancienne et nouvelle valeur, référence), extraites du journal d'audit.

  ![Fenêtre de confirmation : avant / après et référence SMSI](captures/parametrage-revue-acces-confirmation.png)

- **Droits** : pour les rôles *rh* et *lecture*, l'onglet n'existe pas (le Paramétrage leur est déjà fermé) et la route `/parametres/revue-acces` répond **404**,
  comme une route inconnue. Un jeton d'API est refusé (401), comme sur toute route interne : aucun droit de jeton ne permet de changer la période.

Sur la page **Revue des accès**, onglet **Revues**, l'encadré **Revue périodique** (tous les rôles : une durée et des dates, aucune donnée personnelle)
donne la période, la dernière revue complète, la prochaine échéance et l'état : **a jour**, **bientot due** (7 jours ou moins par défaut, réglable dans *Paramétrage, Revue des accès* et plafonné à la moitié de la période), **en retard** (avec le nombre
de jours), **revue en cours**, ou **aucune revue complete**. En retard, un bouton *Lancer la revue* (informatique) descend au formulaire. Au lancement, la
**date limite est proposée** : l'échéance si elle est à venir, sinon aujourd'hui + 30 jours par défaut (réglable de 7 à 90 jours dans *Paramétrage, Revue des accès*, toujours modifiable). La liste des revues indique pour
chacune **Complete** ou **Partielle** (avec les applications et entités retenues).

![Encadré Revue périodique et colonne Périmètre](captures/revue-periodique.png)

## Période propre à une application

Une application critique peut être revue **plus souvent** que les autres, et une application jugée peu sensible par le SMSI **moins souvent** : la colonne
**Période de revue** du **catalogue des applications** (page *Accès applicatifs*, rôle informatique) propose **Globale** (par défaut : la période de
Paramétrage s'applique) ou **1, 3, 6 ou 12 mois**, plus courte ou plus longue que la période globale.
Choisir une valeur dans la liste ne fait rien à lui seul : le bouton **Appliquer** de la ligne ouvre la fenêtre de confirmation.

![Catalogue des applications : colonne Période de revue](captures/acces-catalogue-periode-revue.png)

![Fenêtre de confirmation : la période d'une application passe de 12 à 3 mois](captures/acces-periode-revue-confirmation.png)

- **Revue couvrant une application** : une revue clôturée de **toutes les entités** qui inclut cette application (aucune application cochée, ou elle
  parmi les cochées). Une revue limitée à une entité ne la couvre pas : elle ne dit rien des accès des autres entités.
- **Échéance d'une application** : clôture de la **dernière revue qui la couvrait** + sa période propre, en mois calendaires. Elle est à lancer dès
  maintenant si aucune revue ne l'a jamais couverte.
- **Sortie du cycle global** : une application à période propre ne compte plus pour la revue complète ; une revue de toutes les entités et de toutes les
  autres applications repousse donc l'échéance globale. Repasser l'application à *Globale* la remet dans le cycle global.
- **Mêmes règles que la période globale** : liste fermée (toute autre valeur : 422), fenêtre de confirmation avant / après (période, échéance, état,
  avertissement en cas d'allongement ou de retard immédiat), **référence facultative de la décision SMSI**, refus **409** si un autre compte a changé la
  valeur depuis l'affichage, **audit**. Le formulaire du catalogue (nom, description, entité, active) ne change jamais la période.
- **Droits** : rôle informatique seulement ; pour *rh* et *lecture*, `GET` et `PUT /parametres/revue-acces/applications/{id}` répondent **404** ; un jeton
  d'API est refusé (401).

Page **Revue des accès**, onglet **Revues** : sous l'encadré *Revue périodique*, le tableau **Échéances par application** liste les applications **actives**
à période propre **de votre périmètre** (catalogue commun et applications de vos entités) : période, dernière revue la couvrant, prochaine échéance et
état (*a jour*, *bientot due*, *en retard*, *revue en cours* si la revue en cours la couvre, *aucune revue la couvrant*). Une application sans accès actif
est signalée (« aucun accès actif ») et ne déclenche pas de rappel. Pour l'informatique, sans revue en cours, le bouton **Préselectionner les applications
dues dans « Lancer une revue »** coche ces applications (et aucune entité, pour qu'elles soient couvertes) dans le formulaire de lancement.

![Échéances par application et présélection](captures/revue-echeances-applications.png)

## Rappels par e-mail

Réglage *Paramétrage, E-mails*, case *Revue des droits d'accès* (active par défaut, informatique et adresse de liste ; dates, nombres et noms
d'applications seulement, jamais de nom de salarié ni de matricule) :
- **revue périodique à lancer** : « revue périodique des droits d'accès due le JJ/MM/AAAA (période : N mois) », à partir de **7 jours avant l'échéance par défaut** (préavis réglable de 1 à 90 jours dans *Paramétrage, Revue des accès*, plafonné à la moitié de la période),
  puis « en retard depuis le JJ/MM/AAAA », relancé chaque semaine par défaut (cadence réglable de 1 à 30 jours dans *Paramétrage, E-mails*) jusqu'au lancement. Une revue en cours suspend ce rappel ;
- une revue en cours dont **l'échéance approche** (7 jours par défaut, même préavis réglable) ou est dépassée avec des accès à traiter ;
- des **retraits non confirmés** depuis plus de 7 jours par défaut (délai réglable de 1 à 30 jours dans *Paramétrage, Revue des accès*) ;
- **applications dues** (période propre) : « revue des droits d'acces due pour 2 application(s) : Paie (en retard depuis le JJ/MM/AAAA), ERP (due le
  JJ/MM/AAAA, dans 6 jour(s)) (page Revue des acces) », à partir de 7 jours avant l'échéance par défaut (même préavis réglable, plafonné à la moitié de la période propre) de chaque application ayant des accès actifs, relancé chaque
  semaine par défaut (cadence réglable de 1 à 30 jours) ; une application couverte par la revue en cours n'y figure pas ;
- **allongement de la période** : une ligne, une seule fois, dans le récapitulatif suivant des **autres** comptes informatique (pas de leur auteur) :
  « periode de revue des droits d'acces allongee le JJ/MM/AAAA : 3 mois -> 12 mois (journal d'audit) ». Le nom du compte n'y figure pas : il est dans
  le journal d'audit. Un allongement non signalé dans les 30 jours par défaut (durée réglable de 30 à 180 jours dans *Paramétrage, Revue des accès*) ne l'est plus. Même règle pour la période **effective** d'une application (la
  période globale quand elle est sur *Globale*) : « periode de revue des droits d'acces de l'application ERP allongee le JJ/MM/AAAA : 1 mois -> 12 mois
  (journal d'audit) ».

## Traçabilité

Le journal d'audit enregistre le lancement, les décisions (nombre et choix), la clôture (empreinte du rapport) et les confirmations de retrait, sans nom
ni commentaire. Un changement de période est tracé sous l'action `revue_periode_modifiee`, cible `reglage/revue_acces`, détail
« 12 mois -> 3 mois ; reference : ... » (compte auteur et date comme pour toute action). La période d'une application est tracée sous l'action
`revue_periode_application_modifiee`, cible `applications/{id}`, détail « globale -> 1 mois ; reference : ... » ou « 1 mois -> globale ». La conservation
suit le réglage du journal d'audit (page RGPD).

## Rapport scellé altéré

À chaque lecture du rapport (bouton *Rapport* de l'écran ou `GET /v1/revues/{revue_id}/rapport`), Kikan relit le PDF scellé et le compare
à l'empreinte enregistrée à la clôture. S'ils diffèrent, le PDF a été modifié ou remplacé dans le stockage :
- l'appelant reçoit un `409` neutre (« Le rapport stocké ne correspond plus à son empreinte : document altéré »), sans contenu ni mention de
  l'alerte ;
- le journal d'audit enregistre la détection : action `revue_rapport_altere`, cible `revues/{id}`, statut `409`, auteur = compte de l'écran
  ou jeton (`api:<nom>`) ; pour un jeton assistant, le détail donne le compte délégant et la délégation. Aucun nom, matricule ni titre ;
- les comptes **informatique** actifs munis d'une adresse (les mêmes que pour les alertes de sécurité des tickets) reçoivent un e-mail
  « [Kikan] Rapport de revue d'accès altéré - revue n° N » : numéro de la revue, date et heure de détection (fuseau de l'organisation) et lien
  vers la page *Revue des accès*, sans titre libre ni donnée de salarié. Un message par compte, aucun ne voit les autres adresses ;
- **anti-rafale** : une seule alerte par revue toutes les 24 heures par défaut (délai réglable de 1 à 24 heures dans *Paramétrage, Revue des accès*), même si un client relit le rapport en boucle (chaque détection reste
  tracée). L'envoi est tracé `revue_rapport_altere_alerte` (nombre de destinataires seulement), un échec d'envoi `revue_rapport_alerte_echec`
  (type d'erreur seulement). Il faut que les e-mails soient activés et configurés (*Paramétrage, E-mails*).

Que faire : restaurer le PDF d'origine depuis une sauvegarde (son empreinte figure dans le journal, action `revue_cloturee`), puis chercher
dans le journal d'audit qui a eu accès au stockage.

## Limites à connaître

- Le rapport scellé est une **preuve** : il est conservé avec les autres PDF scellés (stockage choisi, sauvegardes). Il ne contient que des matricules, mais un matricule
  reste un identifiant : à mentionner dans le registre des traitements.
- La purge RGPD d'un salarié supprime ses lignes de revue en base ; elle n'efface pas les rapports scellés déjà produits (pièces d'audit).
- Les relecteurs sont des **comptes Kikan** (RH, informatique). Un responsable d'équipe sans compte ne peut pas relire : les RH valident pour son entité.

## Tests

`tests/revue_check.py` (anomalies, rapport, droits, cloisonnement, décisions, clôture scellée, retraits, rappels, purge RGPD ; période : 404 pour *rh* et
*lecture*, 401 pour un jeton d'API, 422 hors liste, 409, audit, revue complète ou partielle, rappels à J-7 et en retard, signalement d'un allongement ;
période d'application : mêmes contrôles, contrainte de la base, revue couvrante, sortie du cycle global, revue en cours, cloisonnement, rappels),
`backend/tests/test_revue_periode.py` (mois calendaires, fin de mois, année bissextile, états), `tests/revue_cloture_concurrence_check.py` et `backend/tests/test_revue_cloture_rapport.py` (modifications pendant la clôture) et `frontend/src/revuePeriode.test.js` ; voir [SECURITY.md](../SECURITY.md).
