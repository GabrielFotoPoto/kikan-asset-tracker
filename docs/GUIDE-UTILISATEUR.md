# Guide d'utilisation

Ce guide explique Kikan **par tâche et par rôle**. Il suppose que Kikan est installé (voir le [guide d'installation](INSTALLATION.md)).
Les captures viennent du **jeu de données de démonstration** (personnes et matériel fictifs).

## 1. À quoi sert Kikan

Kikan garde la trace de **qui détient quel matériel** (ordinateurs portables, smartphones) et **quels accès** il a, de l'arrivée au départ,
avec une **preuve** : chaque remise et chaque restitution est signée à l'écran par le salarié, puis le PDF est **scellé** (signature électronique de l'organisation).
Il intègre également un **module de tickets de support** (incidents, demandes, événements de sécurité) accompagné d'un **portail salarié** dédié.
Le tout est tracé dans un journal d'audit, pour faciliter la démarche ISO 27001.

Principe à retenir : **ce qui a une histoire ne se supprime pas** ; on le désactive, on le passe en « sorti » ou en « réformé ». La suppression définitive des salariés
partis et l'anonymisation des anciens tickets se font par une **purge RGPD** encadrée (voir la section 7).

## 2. Les quatre rôles

| Rôle | Pour qui | Ce qu'il peut faire |
|---|---|---|
| **informatique** | l'équipe informatique | tout : matériel, remises, restitutions, signatures, **tickets et statistiques de tickets**, entités, import, paramétrage, comptes (dont comptes portail salariés), stockage, sauvegarde, RGPD, journal d'audit |
| **rh** | le service RH | entrées et départs des salariés, **souhaits de matériel** à l'entrée, puis ajout et correction sur la page **Besoins** de leur périmètre tant que l'informatique ne les a pas pris en charge, accès applicatifs, décisions de la revue des accès ; lecture du reste (sans accès au module Tickets) |
| **lecture** | contrôle, direction | consulter et exporter, sans rien modifier (sans accès au module Tickets). Des salariés, ne voit que le nom, le prénom, le matricule, l'entité et le statut : ni service, ni poste, ni dates d'arrivée et de sortie |
| **demandeur** | tout salarié actif | **portail salarié** uniquement : ouvrir et suivre **ses propres tickets** (*Mes tickets*), consulter **son matériel affecté** (*Mon matériel*), gérer *Mon compte* et consulter *À propos*. Aucun accès au reste de Kikan (refus par défaut) |

Les comptes **RH** et **lecture** peuvent être **limités à des entités** (par exemple une seule filiale) : ils ne voient alors que les salariés, le matériel et les accès de ces
entités et de leurs sous-entités. Ce qui est hors de leur périmètre n'apparaît tout simplement pas. Les comptes **informatique** voient toujours tout. Les comptes **demandeur** sont strictement isolés sur leur propre fiche salarié (le passage d'un salarié au statut « sorti » coupe immédiatement l'accès au portail).

## 3. Se connecter

![Écran de connexion](captures/guide-connexion.png)

- Saisissez votre **identifiant** et votre **mot de passe** (12 caractères minimum pour un compte local). Selon la configuration de votre organisation :
  - **Microsoft 365 (SSO Entra ID)** : un bouton de connexion dédié apparaît (utilisable pour l'informatique, les RH et le portail salarié).
  - **Active Directory local (LDAP / LDAPS)** : pour le portail salarié (`demandeur`), saisissez directement votre identifiant et mot de passe d'entreprise dans le formulaire de connexion.
  - **Compte local** : pour un salarié sans annuaire, l'informatique crée son compte portail (depuis *Utilisateurs*) avec un **mot de passe provisoire** affiché une seule fois, à changer dès la première connexion (l'API `POST /users/{id}/compte-demandeur` propose aussi un mode `lien` par e-mail valable 72 heures par défaut, réglable de 24 à 168 heures dans *Paramétrage > Connexion et annuaire > Authentification*).
- **Mot de passe oublié ?** (si le lien est proposé) : réservé aux comptes du **portail salarié** à mot de passe local. Saisissez l'adresse e-mail de votre fiche salarié ou votre identifiant ; un lien valable 30 minutes par défaut (réglable de 5 à 60 minutes dans *Paramétrage > Connexion et annuaire > Authentification*), à usage unique, est envoyé à l'adresse de votre fiche. Un changement ne vaut que pour les nouveaux liens et les nouvelles autorisations, à une exception près : pour une fiche « prévu » dont la fenêtre est encore ouverte, déplacer la date d'arrivée la recalcule avec le réglage du jour. **Une adresse changée sur la fiche ne sert qu'une fois confirmée par l'informatique** : dans *Comptes*, le compte porte la pastille *Adresse à confirmer* ; ouvrez-le, vérifiez l'adresse auprès du salarié, puis **Confirmer cette adresse**. D'ici là, aucun lien n'est envoyé ; la connexion par mot de passe ne change pas.
  Pour un compte informatique, RH ou lecture, demandez à l'informatique de réinitialiser votre mot de passe (page *Comptes*). Gardez au moins **deux comptes informatique locaux** : l'un peut toujours réinitialiser l'autre.
- **Changer son mot de passe** : menu **Mon compte** (comptes locaux uniquement). Vos autres sessions ouvertes sont alors fermées.
- Un identifiant inconnu, un mot de passe faux ou un compte désactivé donnent le même message, « Identifiant ou mot de passe incorrect. » : l'écran ne révèle jamais si un compte existe.
- La durée d'une session est réglable (4 heures par défaut) ; passé ce délai, il suffit de se reconnecter. Après 5 échecs de connexion, elle est suspendue 15 minutes.

## 4. Se repérer

Le menu de gauche est organisé en **5 espaces** selon votre rôle :

- **Aujourd'hui** : écran d'accueil opérationnel (anciennement *Tableau de bord*) ;
- **Parc** : *Matériel* en quatre vues (sélecteur en haut de page) : *Inventaire*, *À renouveler* (informatique, avec compteur de retard), *Prévisions* et *Changements EDR* (informatique, avec compteur) ; puis *Besoins* (compteur pour informatique et lecture), *Remises*, *Rapports et statistiques* ;
- **Personnes** : *Salariés* (compteur des arrivées prévues pour informatique et RH), *Entités*, *Accès et revues* (compteur d'anomalies), *Départs* (compteur des départs en cours pour informatique et RH), *Chartes* ;
- **Support** (informatique uniquement) : accès direct aux tickets de support avec compteur des tickets ouverts ;
- **Administration** (informatique uniquement, replié par défaut) : *Paramétrage*, *Comptes*, *RGPD*, *Import*, *Journal d'audit*, *Stockage et sauvegarde*.

Lorsque vous repliez un espace (*Parc*, *Personnes* ou *Administration*), une pastille sur son titre agrège les compteurs actifs de ses pages (en rouge si l'une d'elles porte une alerte). En haut de chaque écran, la **barre d'outils** rappelle où vous êtes (fil d'Ariane) et porte le bouton **Rechercher ou aller à…** (palette de commande, voir 4.2). Pour un salarié (`demandeur`), l'interface se réduit au portail (*Mes tickets*, *Mon matériel*, *Mon compte*, *À propos*). Pour les autres rôles, l'écran d'accueil **Aujourd'hui** résume la situation :

![Écran d'accueil Aujourd'hui](captures/interface-tableau-de-bord.png)

- une **phrase de résumé** calculée à partir des compteurs du jour (sans IA), qui signale ce qui demande une action ou confirme que tout est à jour ;
- le champ central **« Que voulez-vous faire ? »** : tapez quelques lettres pour retrouver directement une page, une action autorisée pour votre rôle, un matériel, un salarié ou (pour l'informatique) un ticket. Les résultats proviennent du même moteur serveur que la palette Ctrl K, sans jamais placer le terme cherché dans l'adresse. Appuyer sur Entrée dans le champ vide ouvre la palette complète ;
- les **actions fréquentes** adaptées à votre rôle : *Préparer une arrivée*, *Ouvrir un ticket*, *Remettre du matériel* et *Déclarer un départ* pour l'informatique ; *Préparer une arrivée*, *Saisir un besoin*, *Déclarer un départ* et *Examiner les accès* pour les RH ; aucune action pour un compte **lecture** ;
- les cartes **À traiter** (ou **Pour consulter** en lecture seule) : seules les rubriques non nulles apparaissent (**validations en attente**, **tickets à traiter**, **besoins à préparer**, **renouvellements en retard**, **anomalies d'accès**, **départs en cours**), chacune dotée d'un bouton d'action direct. Lorsqu'il n'y a rien à traiter, l'écran affiche l'état **« Tout est à jour »** ;
- l'**État du parc** : nombre de salariés (avec les départs en cours), de matériels, de matériels affectés et en stock (avec le ratio rapporté au parc) ; chaque tuile mène à la liste concernée ;
- la liste des **départs à suivre** : elle affiche par défaut jusqu'à 50 **salariés en départ** (triés par date de sortie) et propose de basculer vers les **sortis récents** (durée réglable dans *Paramétrage, Support et conformité, Page d'accueil* : 90 jours par défaut, 50 au plus) ou d'ouvrir **Voir toutes les sorties** pour la liste complète. Un clic ou la touche Entrée sur une ligne ouvre son **panneau de détail** à droite (statut, matricule, date de sortie, lien vers le parcours de départ) ; Échap ou le bouton × le referme (capture ci-dessous). Pour un compte **lecture**, la liste n'a pas de date de sortie, n'affiche pas le sélecteur et se trie par nom ;
- pour l'informatique, une **alerte** si la dernière sauvegarde est ancienne ou a échoué.

![Panneau de détail d'un départ](captures/charte-panneau-detail.png)

### 4.1 Thème clair ou Nuit

Par défaut, Kikan **suit le réglage de votre ordinateur** (clair le jour, sombre le soir si votre système bascule). Le thème sombre s'appelle **Nuit** (palette bleu nuit à surfaces et filets opaques). Pour imposer un thème, ouvrez **Mon compte**, rubrique **Apparence**, et choisissez *Système*, *Clair* ou *Nuit*. Le choix vaut pour ce navigateur.

![Mon compte : apparence et raccourcis](captures/charte-mon-compte.png)

### 4.2 Palette de commande et raccourcis clavier

**Ctrl K** (Cmd K sur Mac), ou le bouton **Rechercher ou aller à…** de la barre d'outils, ouvre la palette : tapez quelques lettres pour aller à une **page**, lancer une **action** (« Ajouter un salarié », « Créer un ticket »...), ou retrouver un **matériel**, un **salarié** ou, pour l'informatique, un **ticket**. Les flèches parcourent la liste, Entrée ouvre, Échap ferme.

La palette ne propose que ce que **votre compte** a le droit de faire et de voir : la liste est calculée par le serveur selon votre rôle et votre périmètre d'entités. Un compte RH n'y voit donc ni les actions de l'informatique ni le matériel d'une autre filiale ; un compte en lecture seule n'y voit aucune action. Ce que vous tapez n'apparaît jamais dans l'adresse de la page.

| Raccourci | Effet | Où |
|---|---|---|
| **Ctrl K** (Cmd K) | Ouvrir la palette de commande | Partout (sauf le portail salarié) |
| **Ctrl Entrée** (Cmd Entrée) | Valider le formulaire en cours, comme son bouton principal | Partout, quand le curseur est dans un formulaire. Jamais pour confirmer une suppression : visez le bouton |
| **Échap** | Fermer la palette, une fenêtre, une feuille ou un panneau de détail | Partout |
| **↑ ↓ Début Fin**, **Entrée** | Parcourir une liste et ouvrir la ligne choisie | Dans une liste qui a le focus (par exemple *Départs à suivre*) |
| **J / K**, **E**, **R** | Ligne suivante / précédente, modifier, actualiser | Seulement dans une liste qui a le focus, jamais pendant une saisie |

![Palette de commande](captures/interface-recherche-globale.png)

Les raccourcis d'**une seule lettre** se désactivent dans **Mon compte**, rubrique **Raccourcis clavier** (utile avec un logiciel de saisie vocale ou un lecteur d'écran qui utilise ces touches).

### 4.3 Trier et paginer les listes

Les listes **Matériel**, **Utilisateurs**, **Remises** et le **Journal d'audit** affichent leurs lignes par pages :

- **Trier** : cliquez sur l'en-tête d'une colonne. Un premier clic trie en croissant, un deuxième en décroissant, un troisième revient à l'ordre par défaut (les derniers ajoutés d'abord ; pour les remises, par date de remise). Le tri ignore la casse et les accents, place PC-2 avant PC-10 et met toujours les valeurs vides à la fin. Sur petit écran (cartes, sans en-têtes), un menu **Trier par** et un bouton de sens les remplacent.
- **Paginer** : la barre sous la liste donne la plage affichée (« 21-40 sur 300 »), permet de passer de page en page et de choisir **10, 20 ou 50 lignes par page**. Au premier affichage, ce nombre dépend de l'écran (10 sur téléphone, 20 par défaut, 50 sur grand écran) ; votre choix est ensuite mémorisé dans votre navigateur.
- **Densité d'affichage** : au-dessus de chaque liste, le sélecteur **Confortable / Compact** (accessible au clavier) règle la hauteur des lignes (**Confortable** à 60 px par défaut pour aérer la lecture, **Compact** à 40 px pour afficher davantage de lignes d'un coup). Votre préférence est mémorisée uniquement dans votre navigateur (`localStorage`) ; rien n'est transmis ni enregistré sur le serveur.
- **Rechercher et filtrer** : la recherche et les filtres portent sur toute la liste, pas seulement sur la page affichée, et ramènent à la première page.
- **Partager une vue** : le tri, la page, la taille et les filtres sont dans l'adresse du navigateur. Copier le lien, ou revenir en arrière, retrouve la même vue. Exception : dans **Utilisateurs**, le nom cherché n'est jamais mis dans l'adresse (donnée personnelle) ; la recherche se fait dans votre navigateur, sur la liste de votre périmètre.

Dans le **Journal d'audit**, le tri et la pagination sont faits par le serveur : toutes les entrées restent consultables, quelle que soit la taille du journal. Les filtres **Compte** et **Action** s'appliquent aussi avec la touche Entrée.

## 5. Le quotidien

### 5.1 Un salarié arrive (RH)

Page **Utilisateurs**, bouton **Ajouter un salarié…** : la fiche s'ouvre dans une **feuille** au-dessus de la liste (Ctrl Entrée enregistre, Échap ferme sans enregistrer).

![Page Utilisateurs](captures/guide-utilisateurs.png)

1. Renseignez le matricule, le nom, le prénom, l'e-mail, la **filiale / entité**, le service, le **poste**, la date d'arrivée. Le statut est « actif » ou « prévu » (arrivée à venir).
   Le **poste** se choisit dans une **liste fermée** gérée par l'informatique (section 7.5) : tapez quelques lettres dans le filtre (libellé ou alias, par exemple « silo » ou « cariste »), puis choisissez. *Aucun poste* est permis. Un poste désactivé reste affiché « (desactive) » sur les fiches qui le portent, mais n'est plus proposé. Tant que la liste est vide, le champ affiche « Aucun poste parametre ». La colonne **Poste** de la liste des salariés affiche le libellé.
   **Poste absent de la liste ?** Le lien *Demander un nouveau poste* ouvre une fenêtre, sans quitter la fiche : libellé proposé et motif facultatif (200 caractères, **jamais de nom de salarié** : décrivez le besoin). La fenêtre signale tout de suite un poste qui existe déjà (libellé ou alias) ou une demande déjà en attente. La demande n'ajoute rien à la liste : enregistrez la fiche sans poste, puis revenez-y une fois le poste créé. La partie **Vos demandes** montre le statut de vos demandes et le commentaire de l'informatique ; tant qu'une demande est en attente, le bouton **Annuler ma demande** la retire (après confirmation), y compris une demande faite pour vous par votre assistant. Quand votre demande est traitée, Kikan vous **prévient** à votre page suivante (notification en bas à droite) et par **e-mail** si l'envoi est configuré et que votre compte a une adresse : libellé, acceptée ou refusée, commentaire éventuel, rien sur un salarié.

   ![Demander un nouveau poste depuis la fiche salarié](captures/demande-poste.png)

   ![Notification : demande de poste traitée](captures/notification-demande-poste.png)

   ![Fiche salarié : champ Poste (filtre et liste fermée)](captures/fiche-salarie-poste.png)
2. Cochez dans **Matériel souhaité** ce dont le salarié a besoin (par exemple « PC portable avec pavé numérique », « Smartphone Apple »). Vous exprimez un **souhait**, pas un choix de matériel :
   l'informatique retiendra le modèle exact selon le stock. Quand une catégorie propose des **gammes**, un menu apparaît une fois la case cochée : choisissez-en une (**Standard** ou **Haut de gamme**
   pour un PC portable ; **Normal**, **Pro** ou **XL** pour un smartphone Apple) ou laissez « non précisée ». Cela crée automatiquement les **besoins** que l'informatique verra dans sa file de préparation.
   Les catégories et leurs gammes sont gérées par l'informatique (Paramétrage).

   ![Matériel souhaité et gamme, à l'entrée d'un salarié](captures/besoins-saisie-rh.png)
3. **Ajouter**. Pour corriger une fiche, ouvrez-la (clic ou Entrée sur sa ligne) puis **Modifier…**. Pour ajouter un besoin oublié ou corriger un souhait après la création, voir *Ajouter ou corriger les besoins d'un arrivant (RH)* ci-dessous.

L'**acronyme** à trois lettres (proposé à partir du prénom et du nom, modifiable) sert à nommer les PDF du salarié.

**Synthèse, filtres et dernière activité** :

- **Trois tuiles de chiffres** en haut de la page (*Actifs*, *Arrivées prévues*, *Départs à suivre*) indiquent l'effectif rapporté au nombre de salariés présents (`N / total`) avec un anneau de proportion (masqué sur téléphone pour tenir sur trois colonnes). Un clic sur une tuile filtre la liste sur ce statut ; un second clic retire le filtre.
- **Barre de recherche et filtres** : par défaut, les salariés **sortis** sont masqués (ils restent consultables sur la page *Sorties*). Sur grand écran, des puces permettent de filtrer directement par **entité** et le bouton **Filtres** ouvre le panneau complémentaire (**Service** et case **Afficher les salariés sortis**) ; sur téléphone, **Filtres** ouvre une **feuille** dédiée avec un aperçu en direct du nombre de résultats (*Afficher N résultats*). Une pastille sur le bouton indique le nombre de filtres actifs, et des **puces supprimables** rappellent chaque filtre choisi.
- **Colonne « Dernière activité Kikan »** (rôles **informatique** et **RH** uniquement ; totalement absente pour le rôle **lecture**) : indique la date du dernier événement Kikan lié au salarié (remise, retour, constat, signature, ticket, besoin, accès applicatif ou connexion portail), ou *Pas encore* en l'absence d'événement, sans jamais en exposer le contenu (infobulle *« Date du dernier événement Kikan, sans contenu »*).

**Première connexion par l'annuaire** (rôle **informatique**, si LDAP ou Microsoft 365 est actif) : la fiche d'un salarié pas encore rattaché indique *Permise jusqu'au ...* ou *À valider par l'informatique*. Un salarié refusé voit le même message qu'un inconnu. Pour l'autoriser : **Filtres**, case **Première connexion à valider**, ouvrez la fiche, vérifiez la personne, puis **Autoriser la première connexion…** (7 jours par défaut, réglable de 1 à 30 jours dans *Paramétrage > Connexion et annuaire > Authentification*, une seule connexion ; changer ce réglage ou le délai initial ne modifie jamais les délais déjà posés sur les fiches existantes). En lot : cochez les fiches, même bouton ; le résultat donne le nombre de salariés autorisés et ignorés. Changer ou vider l'e-mail ou le matricule déjà saisi d'un salarié pas encore rattaché le fait passer *À valider* ; de même si vous remplissez l'un d'eux alors qu'il a déjà un compte du portail.

![Première connexion à valider sur la fiche d'un salarié](captures/personnes-premiere-connexion.png)

**Fiche 360° d'un salarié** : un clic ou **Entrée** sur une ligne (la liste se parcourt aux flèches) ouvre sa fiche à droite de la liste, en onglets : **Résumé** et **Matériel** pour tous les rôles, plus **Accès** et **Parcours** pour les rôles RH et informatique et **Tickets** pour l'informatique seulement (les onglets se parcourent aux flèches gauche/droite). Échap referme la fiche. Le pied porte l'**action principale** selon l'état : *Continuer l'arrivée* (prévu), *Suivre le départ* (en départ), *Remettre du matériel* (actif, informatique) ou *Modifier la fiche* (actif, RH), plus **Modifier…** quand l'action principale est autre. Le statut s'affiche en toutes lettres (*Prévu*, *Actif*, *En départ*, *Sorti*) et le matricule en chasse fixe. L'onglet Résumé ne montre que ce que le serveur renvoie déjà au rôle : courriel et acronyme pour l'informatique seulement, service, poste et dates d'arrivée et de sortie pour l'informatique et les RH. Pour l'informatique, l'onglet Résumé porte aussi, en texte rouge discret, **Supprimer le salarié…** (confirmation par saisie du matricule). Les comptes en **lecture** voient les mêmes informations que dans la liste, sans e-mail ni action : leur liste n'a que les colonnes Matricule, Nom, Filiale et Statut (ni service, ni poste, ni date d'arrivée, ni dernière activité Kikan, et pas de tri sur ces champs), et leur fiche se limite au matricule, à l'entité et au statut.

![Fiche d'un salarié ouverte à côté de la liste](captures/personnes-utilisateurs-inspecteur.png)

La recherche (nom, prénom ou matricule, sans tenir compte des accents) et les filtres s'exécutent dans votre navigateur : ni le nom cherché ni les filtres de la liste ne sont envoyés dans une adresse. Sur un téléphone, la liste devient une pile de cartes et le tri se choisit dans le menu **Trier par**.

Pour le rôle **informatique**, la liste permet aussi la **sélection multiple** (une case par ligne et *Tout cocher (N)*, jusqu'à 500) : *Supprimer la sélection…* ouvre une fenêtre de confirmation avec le récapitulatif et demande de taper `SUPPRIMER` avant d'effacer les fiches sans historique (une fiche ayant une affectation, un accès applicatif ou un besoin est refusée et se conserve via le statut « sorti » puis la purge RGPD). *Créer les comptes portail* crée en une fois les comptes des salariés actifs cochés (200 au plus) : les mots de passe provisoires s'affichent **une seule fois** dans une feuille, à noter avant de la fermer.

**Parcours d'arrivée** (bouton *Parcours d'arrivée* de la fiche ; les comptes **lecture** n'y ont pas accès) : la page dit en une phrase où en est l'arrivée (« 3 étapes sur 5 sont faites. »), propose la **prochaine action** dans un encadré avec son bouton, puis montre les cinq étapes en **frise verticale** (étape en cours entourée d'orange), le matériel demandé avec son statut en toutes lettres et le journal du parcours. Même vue pour les RH et l'informatique.

![Parcours d'arrivée en frise](captures/interface-parcours-arrivee.png)

#### Ajouter ou corriger les besoins d'un arrivant (RH)

Depuis le **parcours d'arrivée** du salarié (bouton *Parcours d'arrivée* de sa fiche, ou *Saisir les besoins* dans la prochaine action), le lien
**Ajouter ou corriger les besoins** ouvre la page **Besoins** filtrée sur cet arrivant, le salarié déjà choisi dans le formulaire
(le bouton *Besoins* de la fiche du salarié y mène aussi).

- **Ajouter le besoin** : catégorie, gamme, quantité, date souhaitée (par défaut la date d'arrivée) et précisions facultatives.
- **Modifier** et **Annuler le besoin…** (confirmé dans une fenêtre) restent possibles **tant que le besoin est en demande**. Dès que l'informatique l'a
  pris en charge (« en préparation »), il n'est plus modifiable par les RH : demandez la correction à l'informatique.
- Vous ne voyez que les besoins des salariés de **votre périmètre** ; ni le compte informatique qui les traite, ni la remise qui les solde.

![Page Besoins vue par un compte RH, filtrée sur un arrivant](captures/besoins-rh.png)

### 5.2 Suivre les besoins de matériel (informatique)

Page **Besoins** (informatique ; lecture seule pour le rôle lecture, sans la date d'arrivée ni la date souhaitée, et triée par nom du salarié ; pour les RH, ajout et correction des besoins en demande de leur périmètre, voir ci-dessus) : un besoin passe par **Demande**, **En préparation**, **Satisfait** (ou **Annulé**), statut toujours écrit en toutes lettres dans sa pastille. La **gamme** souhaitée figure sous le matériel. Sur un écran étroit (téléphone), chaque besoin devient une carte.

![Besoins à traiter, avec la gamme souhaitée](captures/besoins-file-informatique.png)

- Les besoins viennent des **souhaits** exprimés par les RH à l'entrée d'un salarié ; l'informatique peut aussi en déclarer, modifier (catégorie, gamme, quantité) ou annuler.
- L'**informatique** le prend en charge (« en préparation ») puis le **solde en faisant la remise** : à la création d'une remise, les besoins ouverts du salarié sont proposés d'office et se
  solderont avec elle (section 5.4).
- Des **rappels par e-mail** préviennent des besoins non traités avant une arrivée.

### 5.3 Ajouter du matériel (informatique)

Page **Matériel** : le bouton **Ajouter du matériel…**, en haut à droite, ouvre une **feuille** (fenêtre qui monte du bas) avec le formulaire ; **Importer un fichier**, à côté, reprend un parc existant.

![Page Matériel](captures/guide-materiel.png)

- **Consulter** : un clic sur une ligne, ou **Entrée** sur la ligne qui a le focus (flèches pour passer d'une ligne à l'autre), ouvre l'**inspecteur** à droite de la liste : toutes les informations du matériel et ses actions (**Modifier…**, **Renouveler** pour un matériel affecté, **Supprimer…**). **Échap** ou le bouton **×** le referme et rend le focus à la ligne. Le lien d'une étiquette QR (`?asset=`) ouvre directement l'inspecteur du matériel.
- **Modifier…** ouvre la même feuille, déjà remplie ; **Ctrl Entrée** enregistre, **Échap** ferme sans enregistrer.
- **Dupliquer…** (inspecteur, informatique seulement) crée de 1 à 50 exemplaires d'un même modèle : la feuille rappelle ce qui est copié (type, marque, modèle, date d'achat, fin de garantie, entité ; statut *En stock*) et ce qui ne l'est pas (n° de série, id interne, id externe, échéance de renouvellement, affectation, historique, tickets). Saisissez un n° de série **ou** un id interne par ligne ; avec une douchette, **Entrée** passe à la ligne suivante (sur la dernière, elle ne crée rien : cliquez sur **Créer**). **Copier aussi les notes** est décoché par défaut, car une note peut contenir des informations personnelles. Tout ou rien : une ligne vide ou une valeur déjà utilisée (« Déjà utilisé par … ») bloque toute la création et chaque ligne fautive est signalée. Ensuite, la liste se filtre sur les nouveaux matériels (bouton *Retirer le filtre* pour revenir à tout le parc). Par l'API : `POST /v1/materiel/{asset_id}/duplication` (jeton outil, droit `assets_ecriture`).
- Le **statut** est toujours écrit en toutes lettres (*En stock*, *Affecté*, *Rendu*, *Réformé*, *Non restitué*), la couleur ne fait que le souligner ; l'identifiant interne et le numéro de série sont en chasse fixe, plus faciles à relire caractère par caractère.
- Sur un écran étroit, chaque ligne devient une carte et le tri se choisit dans le menu **Trier par**.

![Inspecteur d'un matériel](captures/parc-materiel-inspecteur.png)

![Feuille d'ajout d'un matériel](captures/parc-materiel-feuille.png)

- Les champs **Type**, **Marque** et **Modèle** proposent des suggestions pendant la saisie (insensibles à la casse et aux accents) ; une valeur nouvelle est acceptée.
- Un matériel porte un **identifiant interne**, un **numéro de série**, des dates (achat, fin de garantie, **échéance de renouvellement**), un statut et une entité.
- **Obligatoire** : le **type** (premier champ du formulaire), et le **numéro de série** ou l'**identifiant interne**. Un formulaire incomplet est refusé, à l'écran comme par le serveur, avec la liste de ce qui manque ; l'entité reste facultative. Les imports (fichier, GLPI, API `/v1`) gardent leurs propres règles.
- L'identifiant interne et le numéro de série sont **uniques**, majuscules et minuscules confondues (une valeur vide n'est pas comparée). Il en va de même du **matricule** d'un salarié et du **code** d'une entité : un doublon est refusé avec un message clair, même si deux personnes saisissent la même valeur au même instant. Les champs texte ont une longueur maximale (par exemple 200 caractères pour un nom, 2 000 pour une note) ; un texte trop long est refusé.
- Les statuts **affecté**, **rendu** et **non restitué** viennent des remises, restitutions et constats de départ : on ne les saisit pas directement. Un matériel qui a déjà été remis ne se supprime pas ; on le passe en **réformé** (un matériel non restitué ne peut être ni réaffecté ni réformé tant qu'il n'est pas retrouvé).
- **Sélection multiple** : une case par ligne, *Tout cocher (N)* (jusqu'à 500) et le filtre de type *Tous sauf ce type*. *Supprimer la sélection…* ouvre d'abord une fenêtre de confirmation avec le récapitulatif (ce qui serait supprimé, ce qui est refusé et pourquoi) ; *Réformer la sélection…* fonctionne de la même façon. La suppression d'un seul matériel (*Supprimer…* dans l'inspecteur) passe par la même fenêtre, le focus de départ sur *Annuler*.
- **Retours en stock** : un matériel qui a déjà été remis, puis restitué et remis en stock, porte la pastille *Déjà remis, retour du …*. La case *Seulement les retours en stock*, dans la barre de filtres de la liste (visible par tous les rôles qui voient le matériel), les isole pour décider, matériel par matériel ou en lot, de les remettre en circulation ou de les réformer. Ce repérage est calculé à partir de l'historique des remises : il n'y a rien à saisir, et la pastille disparaît quand le matériel repart ou est réformé.
- **Changements EDR** (vue *Changements EDR* sous *Parc > Matériel*, réservée au rôle `informatique`) : rassemble les propositions calculées à partir de la source EDR (vues *À valider* avec filtres par genre et catégorie, et *Vus par Kikan seulement*). Rien n'est écrit dans une fiche sans validation : les nouvelles machines et les noms changés s'acceptent à l'unité ou par lot (200 lignes au plus, type et entité choisis pour les créations ; en mode API, la fenêtre de confirmation propose l'option facultative *Compléter marque et modèle*, traitée par paquets de 25 au plus avec progression à l'écran ; si l'EDR est injoignable ou renvoie 429, aucune fiche n'est créée dans le paquet en erreur et l'écran précise ce qui est déjà créé et ce qui ne l'est pas, en proposant de réessayer ou de décocher l'option ; en cas de coupure sans réponse claire du serveur, l'écran indique que le résultat de ce paquet est inconnu et recharge la liste pour vérification ; un identifiant hors format ne déclenche aucun appel et une réponse sans marque ni modèle crée la fiche avec un avertissement sur la ligne ; pour les renommages, la confirmation affiche l'identifiant interne actuel qui sera remplacé et précise qu'un suffixe est ajouté si le nom est déjà pris, puis l'identifiant réellement enregistré est affiché, jamais pour un mobile) ; les séries apparues ou changées, les rattachements à confirmer (sans modifier aucun champ de la fiche) et les séries en double (choix explicite de la fiche candidate, sans valeur par défaut) s'acceptent un par un. La sélection rapide ne coche jamais un serveur, une machine virtuelle, un mobile sans série ni une machine *À classer*. Les gestes *Ignorer* et *Plus tard* masquent une proposition (rétablissable depuis la liste des décisions) tant que sa valeur proposée ne change pas. Si une fiche ou une valeur a changé depuis l'affichage (409), rien n'est écrit pour la ligne et elle est réaffichée avec sa valeur actuelle. Lorsque la source est désactivée, un message le signale sans appel ; lorsqu'elle est injoignable, la dernière copie reste visible avec sa date et un avertissement.
- **Encart « Vu par l'EDR »** (inspecteur d'un matériel, réservé au rôle `informatique`) : affiche les informations techniques lues par la source EDR (nom d'hôte, numéro de série, système et version, dernière vue) avec la date de lecture, sans modifier la fiche Kikan.

![Écran Changements EDR](captures/edr-changements-a-valider.png)

![Confirmation de création avec option Compléter marque et modèle](captures/edr-changements-confirm-marque.png)

![Bilan d'import EDR avec un conflit](captures/edr-changements-bilan-conflit.png)

![Encart Vu par l'EDR dans l'inspecteur d'un matériel](captures/edr-vu-par-edr.png)

### 5.4 Remettre du matériel (informatique)

Page **Remises**, bouton **Nouvelle remise…** en haut à droite : le formulaire s'ouvre dans une **feuille** au-dessus de la liste (Ctrl Entrée crée l'affectation, Échap ferme sans rien créer). Le bouton *Remettre le matériel* de la page **Besoins** et le bouton *Ouvrir la remise* de la prochaine action d'un **parcours d'arrivée** ouvrent la même feuille, le salarié déjà choisi. Si le lien désigne un salarié hors de votre périmètre, ou s'il est mal formé, la page s'ouvre simplement, sans feuille ni message.

![Page Remises](captures/guide-remises.png)

1. Choisissez le **salarié**. Ses **besoins ouverts** apparaissent et sont cochés d'office : ils seront soldés par la remise.
2. Choisissez la **charte jointe** : « Automatique » applique la charte de son entité (ou de l'entité parente, ou la charte globale) ; la charte retenue s'affiche sous le champ.
3. Cochez le **matériel en stock** à remettre (la recherche porte sur le type, la marque, le modèle et le numéro de série), puis **Créer l'affectation**.
4. Dans la liste des **affectations**, une remise qui attend la signature porte la pastille **Non signée** et le bouton **Signer** ; le statut s'écrit en toutes lettres (*En cours*, *Restituée*, *Échange*) et le numéro de la remise en chasse fixe. Sur un téléphone, chaque remise devient une carte et le tri se choisit dans le menu **Trier par**.

![Feuille Nouvelle remise : besoins ouverts proposés et matériel en stock](captures/besoins-remise-solde.png)

**La signature** se fait avec le salarié, de préférence sur une **tablette** :

![Écran de signature](captures/guide-signature.png)

1. L'écran rappelle le salarié (nom repris de sa fiche, **non modifiable**), le matériel remis (numéro de série et identifiant interne en chasse fixe) et la charte. Sur tablette, le menu disparaît et les boutons grandissent ; une seule action principale, **Valider et signer**.
2. Le salarié coche **« Je reconnais avoir reçu le matériel ci-dessus »**, **signe dans le cadre** (le bouton *Effacer* recommence), puis **Valider et signer**.
3. Kikan produit le **PDF**, y insère la signature, la date et l'heure, le salarié et le compte qui conduit la remise, puis le **scelle**. Une remise ne se signe **qu'une seule fois**.
4. Le bouton **PDF scellé** de la liste affiche ou télécharge le document.

**Lire la charte avec un lecteur d'écran** : sous les pages de la charte (écran de signature, renouvellement, aperçu de *Chartes*), le bloc **Texte de la charte (aide à la lecture)** s'ouvre au clavier (Entrée ou Espace) et donne le texte de la charte page par page. Ce texte est **extrait automatiquement** du PDF pour faciliter la lecture : **le document signé est le PDF de la charte** (pages affichées au-dessus, jointes au document signé), et c'est lui qui fait foi en cas de différence. Limites : l'ordre des tableaux et des colonnes suit celui du PDF ; le texte peut contenir du texte masqué (invisible à l'écran) ou omettre du texte visible ; un PDF numérisé (image) n'a pas de texte, l'écran le dit et il faut alors lire les pages en images. Pour qu'une charte soit lisible, déposez de préférence un export PDF depuis Word ou un fichier Markdown : à l'envoi d'un PDF sans texte sélectionnable, Kikan affiche un avertissement (le dépôt n'est pas bloqué).

![Aperçu d'une charte avec le bloc « Texte de la charte » ouvert](captures/cycle-chartes-texte.png)

En thème **Nuit** : ![Même écran en thème Nuit](captures/cycle-chartes-texte-sombre.png)

Le nom du fichier suit toujours le même modèle, sans hasard : **`AAAA_MM_JJ_NOM_PRENOM_ACR_NNN.pdf`** (date de signature, nom, prénom, acronyme, compteur propre au salarié), rangé dans le dossier de l'année.

### 5.5 Un salarié part (RH ou informatique)

Page **Sorties** :

![Page Sorties](captures/guide-sorties.png)

1. **Déclarer un départ…** (bouton en haut à droite) ouvre une **feuille** : choisissez le salarié et la **date de sortie** (RH ou informatique), puis **Enregistrer le départ** (ou Ctrl Entrée). Le salarié passe « en départ » ; des **rappels** préviennent avant la date, puis si du matériel n'est pas revenu.
2. À la restitution, **Restituer et signer** (RH ou informatique) ouvre l'écran de signature : le salarié reconnaît avoir **restitué** le matériel listé. Un PDF scellé de **restitution** est produit.
3. Le matériel repasse « rendu » et le salarié passe **« sorti »**. Il n'est pas supprimé : il sera purgé plus tard (section 7).

Tant que du matériel n'est pas revenu, le salarié reste affiché dans **Départs en cours - matériel à récupérer** et les rappels continuent. Un compte **lecture** voit cette liste sans la colonne *Date de sortie*.

Le bouton **Suivre le parcours** de la liste (adresse `/depart/:id`) ouvre le **parcours de départ guidé en étapes** : il rassemble sur une seule page en lecture seule l'avancement du départ (départ déclaré, matériel à récupérer avec son numéro de série pour l'identifier formellement à la remise en main propre, restitution signée, nombre d'accès applicatifs encore actifs, passage au statut « sorti » et, pour l'informatique uniquement, la date à partir de laquelle la purge RGPD sera possible), le journal des faits horodatés et le bouton vers la prochaine action.

En haut, une phrase dit l'avancement (« 2 étapes sur 6 sont faites. »), soulignée par une barre ; juste en dessous, l'encadré **Prochaine action** porte le bouton à utiliser. Les étapes forment une **frise verticale** : une coche pour une étape faite, l'étape en cours entourée d'orange, qui agit (RH, informatique) écrit dans une pastille. Le parcours d'arrivée (section 5.1) suit la même présentation. Un compte **lecture** voit le parcours sans date de sortie ni service, et un retard sans nombre de jours (« en retard »).

![Parcours de départ en frise](captures/cycle-parcours-depart.png)

#### Cas particuliers : matériel non restitué et clôture sans matériel

- **Matériel non restitué (informatique)** : en cas de perte, de vol, de refus de restituer ou de salarié injoignable, l'informatique peut enregistrer un **constat de non-restitution** depuis le parcours de départ (`/depart/:id`), bouton **Constater une non-restitution…** : une **feuille** s'ouvre, vous cochez les matériels concernés, choisissez le motif dans la liste fermée (*perte*, *vol*, *refus de restituer*, *salarié injoignable*, *autre*), cochez la confirmation (action irréversible) et validez. Échap ferme la feuille sans rien enregistrer. Le matériel passe au statut **non restitué** et sort des détentions du salarié. Ce statut bloque toute réaffectation ou réforme directe. Le motif reste confidentiel : seule l'informatique y a accès. Si tous les matériels restants sont constatés non restitués, le salarié passe automatiquement au statut **sorti**.
- **Clôture du départ sans matériel (RH ou informatique)** : lorsqu'un salarié part sans détenir aucun matériel (par exemple un collaborateur disposant uniquement d'accès applicatifs), le bouton **Clôturer le départ…** dans le parcours de départ ouvre une feuille de confirmation ; **Clôturer le départ** y passe directement le salarié au statut **sorti** à sa date de sortie (RH et informatique).
- **Comptes à désactiver (informatique)** : un départ ne désactive et ne modifie aucun compte `informatique`, `rh` ou `lecture`. En haut de **Sorties**, l'informatique seule voit ceux qui sont encore actifs et dont l'e-mail ou le nom d'utilisateur Microsoft 365 est l'adresse d'une fiche en départ (information, avec la date) ou, la date atteinte ou le salarié sorti, en avertissement. Désactivez-les dans **Comptes** (**Ouvrir Comptes**) : la ligne disparaît. Une personne sans fiche, ou à l'adresse différente, n'est pas signalée.

![Feuille du constat de non-restitution](captures/cycle-parcours-depart-constat.png)

### 5.6 Accès aux applications (RH et informatique)

Page **Accès et revues**, vue *Accès applicatifs* (bascule en haut de page, l'adresse garde la vue ouverte) : choisissez un **salarié** pour voir ses **accès accordés**, avec une précision (profil, droits) ; cochez ou décochez puis **Enregistrer** sur la ligne de l'application. Plus bas, le **catalogue des applications** (informatique) : **Ajouter une application…** ouvre une feuille, chaque ligne a **Modifier…** et **Supprimer…**. Les applications peuvent être
propres à une entité. Une application sans accès peut être supprimée ; sinon on la **désactive**. Un accès qui est retiré passe à « non » (l'historique est conservé).

![Catalogue des applications et période de revue](captures/acces-catalogue-periode-revue.png)

### 5.7 Renouveler le matériel d'un salarié en poste (informatique)

L'informatique décide du renouvellement, **avant ou après l'échéance** : la date de renouvellement n'est qu'un repère (vue *À renouveler* de la page Matériel, section 6.4, et vue *Prévisions* ; rappels). Pour renouveler, un seul geste remet le nouveau
matériel **et** récupère l'ancien, avec **un seul document signé**.

1. Lancez l'opération depuis la vue **À renouveler** de la page **Matériel** (bouton **Renouveler**) ou la vue *Inventaire* de la même page (bouton **Renouveler** de l'inspecteur d'un matériel affecté : le salarié est reconnu automatiquement).
2. À gauche, **cochez le matériel à récupérer** et choisissez son **devenir** : *Rendu* (à traiter ensuite), *Retour en stock* ou *À réformer*. À droite, **cochez le nouveau matériel** en stock (recherche par type, marque, modèle ou série).
3. Au besoin : soldez les **besoins ouverts** du salarié, **joignez la charte** (case décochée par défaut : le salarié l'a déjà signée à son arrivée) et indiquez un **motif** (facultatif).

   ![Préparation d'un renouvellement](captures/echange-preparation.png)
4. **Continuer vers la signature** : l'écran récapitule le matériel remis et le matériel restitué. Le salarié coche la déclaration et **signe sur la tablette**, puis **Valider l'échange**.

   ![Signature d'un échange](captures/echange-signature.png)
5. Rien ne change tant que l'échange n'est pas validé. À la validation, le nouveau matériel passe **affecté**, l'ancien prend le devenir choisi, et Kikan produit le **PDF scellé** (un seul numéro de document).

   ![Accusé d'échange de matériel](captures/echange-document.png)

Le renouvellement peut être **partiel** : le salarié garde ce que vous ne cochez pas (son smartphone, par exemple), et seule l'affectation entièrement rendue est clôturée. Dans la liste des remises, l'échange apparaît avec le
badge **échange** et la liste du matériel restitué ; le bouton **PDF scellé** ouvre l'accusé d'échange. Réservé à un salarié **en poste** (statut actif).

### 5.8 Suivre les tickets de support (informatique)

Page **Tickets** (section *Support*, réservée au rôle `informatique` ; aucun accès pour les rôles `rh` et `lecture`) :

![Liste des tickets IT](captures/tickets-liste.png)

- Les **5 chiffres** en haut résument l'activité en cours : *Nouveaux*, *En cours*, *En attente*, *Sécurité à qualifier* et *Délai cible dépassé* (en rouge, avec une phrase qui le dit, dès qu'il y en a un).
- Les filtres portent sur le statut, la nature, la criticité, le niveau de sécurité et la recherche par référence, titre ou salarié.
- Statut, criticité et niveau de sécurité s'écrivent en toutes lettres dans un badge coloré ; la référence (`TKT-2026-0004`) est en chasse fixe. Un clic ou **Entrée** sur une ligne ouvre la fiche (la liste se parcourt aux flèches, **R** l'actualise). Sur téléphone, chaque ticket devient une carte.

**Créer un ticket côté informatique** (bouton **Nouveau ticket…**, ou *Créer un ticket* dans la palette Ctrl K) : le formulaire s'ouvre dans une **feuille** ; **Ctrl Entrée** crée le ticket et ouvre sa fiche, **Échap** ferme sans rien créer.

![Création d'un ticket IT avec filtrage du matériel par salarié](captures/tickets-creation-materiel.png)

- **Cohérence salarié / matériel** : dès qu'un salarié est sélectionné, le menu *Matériel concerné* propose par défaut **uniquement le matériel actuellement affecté à ce salarié** (et se vide automatiquement si vous changez de salarié).
- Pour les cas légitimes hors affectation (matériel tout juste rendu, matériel en préparation pour un arrivant, perte/vol ou matériel partagé), cochez explicitement **Autre matériel (hors affectation)** pour rouvrir tout le parc ; cet usage est contrôlé côté serveur et tracé dans le journal d'audit.
- Sans salarié sélectionné (ticket interne IT), l'ensemble du parc reste proposé librement.

**Traiter un ticket et gérer un événement de sécurité** :

![Fiche ticket IT avec dossier d'investigation sécurité et pièce jointe](captures/tickets-detail-securite.png)

- **Fiche en deux colonnes** : à gauche la description et les échanges, à droite les informations et la qualification (nature, criticité qualifiée), le dossier de sécurité et les pièces jointes. Sur un écran étroit, les colonnes passent l'une sous l'autre.
- **Proposition de l'IA locale** (ticket venu d'un mail, si le flux sur site l'envoie) : une carte sous l'en-tête montre la valeur actuelle et la valeur proposée de la nature, de la criticité et du titre, cochées d'avance. **Appliquer** écrit les champs cochés, **Écarter** ferme la proposition, **Rétablir l'ancien titre** annule un titre appliqué. Rien ne change sans ce geste ; une nature de sécurité se qualifie dans le bloc Sécurité.
- **Cycle de vie** : une seule action principale selon l'état (*Prendre en charge*, *Marquer résolu*, *Reprendre en cours*, *Fermer définitivement*), à côté des actions secondaires *Mettre en attente* (le temps d'attente est déduit du MTTR net), *Réouvrir* ou **Annuler le ticket…**, qui demande confirmation (un ticket annulé ne se modifie plus). *Marquer résolu* déclenche la clôture automatique après 7 jours par défaut (réglable, sauf tickets de sécurité).
- **Échanges et pièces jointes** : choisissez **Réponse publique** (visible par le salarié) ou **Note interne IT** (strictement invisible du salarié) au-dessus du champ, puis **Ctrl Entrée** ou le bouton. Une note interne se reconnaît à son fond **et** à la mention « Note interne IT - invisible du salarié ». Jusqu'à **5 pièces jointes par ticket par défaut**, maximum réglable de 1 à 20 dans *Paramétrage > Support et conformité > Tickets* (PNG, JPEG, WEBP réencodés sans métadonnées EXIF, PDF, TXT, LOG) ; baisser le réglage n'efface pas les fichiers déjà joints et ne refuse que les nouveaux ajouts ; **Supprimer…** passe par la fenêtre de confirmation commune.
- **Événement et incident de sécurité** : un ticket signalé peut être qualifié en **Incident** ou classé **Sans suite**. Le dossier d'investigation (IT uniquement) suit la sous-catégorie, le confinement, la cause racine, les actions correctives et, en cas de **violation potentielle de données personnelles**, le délai indicatif de **72 h DPO / CNIL (RGPD art. 33)**. Le détail complet est dans [TICKETS.md](TICKETS.md).
- **Correctif de sécurité** : dans **Cybersécurité > Vulnérabilités**, **Importer un avis CERT-FR** demande une référence ou un lien, montre l'aperçu de l'avis, puis **Créer le ticket**. L'avis reste sur le ticket ; **Actualiser** montre ce qui a changé et ne l'applique qu'après accord. Dans la **Fiche du correctif**, *Exploitation* active fait proposer l'importance « Critique », sans changer votre choix. L'import est désactivé par défaut (*Paramétrage > Support*) : sans lui, le ticket garde la référence et le lien.

- **Veille du CERT-FR** (désactivée par défaut) : dans *Paramétrage > Support*, carte des correctifs, **Proposer les nouveaux avis** s'active une fois l'import des avis enregistré. Kikan lit alors les avis publics toutes les 6 heures par défaut et les propose dans **Cybersécurité > Vulnérabilités** (`/vulnerabilites`, ancienne adresse `/tickets?vue=avis` redirigée) : **Créer le ticket**, **Écarter** (un ou plusieurs), **Rétablir** depuis « Avis écartés ». Aucun ticket n'est créé sans vous. L'accueil signale les avis à valider et une veille sans lecture depuis 48 heures par défaut. Sous l'interrupteur, trois durées se règlent : intervalle entre deux lectures (1 à 24 heures), signalement sur l'accueil (24 à 168 heures, plus que l'intervalle) et conservation des avis traités (30 à 365 jours, 90 par défaut ; la réduire demande confirmation, les avis plus anciens étant effacés). Les tickets de type correctif créés se suivent aussi dans **Cybersécurité > Correctifs** (`/correctifs`) et restent filtrables dans **Support > Tickets**.

  ![Vue des avis à valider](captures/tickets-avis-a-valider.png)

  ![Aperçu d'un avis avant la création du ticket](captures/tickets-correctif-apercu.png)

  ![Ticket de correctif avec l'avis importé et la fiche](captures/tickets-correctif-avis.png)

### 5.9 Portail salarié : Mes tickets et Mon matériel (demandeur)

Les salariés actifs disposant d'un accès portail (compte local, Microsoft 365 ou Active Directory local) arrivent dans un espace simplifié, limité à **Mes tickets**, **Mon matériel**, **Mon compte** et **À propos**. Sur un téléphone, le menu s'ouvre par le bouton **Menu** en haut de l'écran.

![Portail salarié - Mes tickets](captures/tickets-portail-demandeur.png)

- **Ouvrir un ticket** (bouton **Ouvrir un ticket…**, formulaire dans une feuille) : choisissez la nature, l'urgence ressentie, éventuellement un matériel parmi **vos actifs actuellement affectés**, décrivez le besoin et cochez si nécessaire la case d'événement de sécurité ; **Ctrl Entrée** envoie le ticket. Sur téléphone, vos tickets s'affichent en cartes.

![Portail salarié - Ouvrir un ticket](captures/tickets-portail-nouveau.png)

- **Suivre et répondre** : consultez l'avancement, ajoutez des précisions ou une pièce jointe (même nombre maximal par ticket que la fiche informatique, réglé dans *Paramétrage > Support et conformité > Tickets*), annulez un ticket encore *Nouveau* (**Annuler le ticket…**, après confirmation), ou confirmez la clôture / rouvrez un ticket *Résolu*. Les notes internes IT ne sont jamais visibles (le serveur ne les envoie pas au portail).

![Portail salarié - fiche d'un ticket](captures/support-portail-ticket.png)

- **Mon matériel** : liste en lecture seule du matériel qui vous est actuellement affecté, avec son identifiant, la date de remise et un bouton **Signaler un problème** qui ouvre la feuille *Ouvrir un ticket*, le matériel déjà choisi.

![Portail salarié - Mon matériel](captures/tickets-portail-materiel.png)

### 5.10 Valider une action préparée par un assistant (RH et informatique)

Un **assistant** (programme d'IA relié à Kikan par un jeton « assistant », voir 7.4) peut lire et **préparer** une action pour vous, par
exemple la création de la fiche d'un salarié qui arrive. Il **n'écrit jamais rien lui-même** : Kikan enregistre ce qu'il propose et
attend **votre clic**, sous votre session.

- **À valider** : l'entrée apparaît en haut du menu dès qu'une demande vous attend, qu'une conversation avec un assistant est ouverte
  ou qu'un assistant vous est disponible ; le compteur rouge n'apparaît que s'il y a une demande à traiter. La liste ne montre que **vos** demandes : opération, entité, assistant, heure de préparation et temps
  restant. Aucun nom ni champ du salarié n'y figure : le détail s'affiche en ouvrant la demande.

![Menu latéral avec l'entrée À valider et son compteur rouge](captures/confirmation-menu-a-valider.png)

![Liste À valider](captures/confirmation-a-valider.png)

- **Confier la conversation à un assistant** : en haut de la page, le bloc **Votre assistant** (voir [GUIDE-ASSISTANT-IA.md](GUIDE-ASSISTANT-IA.md),
  section 4). **Confier à un assistant**, choisissez l'un de **vos** assistants, **Générer le code**, puis **Copier le code** et collez-le
  dans l'assistant. Le code n'est affiché **qu'une fois** : ne partagez pas votre écran à ce moment. La délégation dure **30 minutes au
  plus** (jamais au-delà de votre session) ; le temps restant s'affiche, **Mettre fin** l'arrête et annule les demandes en attente de
  cet assistant. Pour continuer après l'échéance, confiez de nouveau la conversation (nouveau code).

![Choix de l'assistant](captures/delegation-assistant-choix.png)

![Délégation active et temps restant](captures/delegation-assistant-active.png)

- **La carte** (bouton *Ouvrir*, page `/confirmations/...`) : cadre bleu et bandeau **« Recapitulatif Kikan »**. Son contenu vient de
  Kikan, jamais du texte de l'assistant. Tous les champs sont affichés, même ceux laissés vides (« non renseigne »). Pour une
  modification, un tableau **avant / après** surligne les champs que Kikan écrira réellement ; les champs inchangés sont repliés.
  Une fiche existante retrouvée et **liée** n'est jamais écrasée : un matériel lié garde tous ses champs (seul l'identifiant externe
  change) ; une fiche salarié n'est que complétée, et une valeur déjà renseignée que l'assistant proposait autrement figure dans
  le tableau **Valeurs proposees non ecrites** (valeur conservée, proposition). Un caractère
  invisible glissé dans une valeur (retour à la ligne, inversion du sens d'écriture) est montré tel quel, par exemple `[U+202E]` :
  une adresse e-mail ou un numéro de série ne peut pas être maquillé à l'écran.
- **Valider** : le bouton dit ce qu'il fait (« Valider et creer le salarie »). Kikan écrit **exactement** ce récapitulatif au moment du
  clic, puis la carte devient un **reçu** : référence Kikan, qui a validé et quand, qui a proposé. Un double clic n'écrit qu'une fois.
- **Délai** : une demande expire **5 minutes** après sa préparation (compte à rebours, en rouge la dernière minute). Passé ce délai, ou
  si le contenu, vos droits ou votre périmètre ont changé entre-temps, rien n'est écrit : demandez à l'assistant de la préparer à nouveau.
- **Refuser** : aucun motif à saisir. Cochez **« Je n'ai pas demande cette action »** si vous n'êtes pas à l'origine de la demande :
  l'informatique est alertée et le refus est tracé.
- Une demande traitée (validée, refusée, expirée, annulée) **n'affiche plus le détail des champs** : Kikan efface son contenu.
- Une demande n'existe que pour vous : pour tout autre compte, même informatique, son adresse affiche **« Page introuvable »**, comme une
  adresse qui n'existe pas.

![Carte de confirmation en attente](captures/confirmation-carte.png)

![Carte de modification : avant / après, champs inchangés repliés](captures/confirmation-modification.png)

![Reçu après validation](captures/confirmation-recu.png)

![Fenêtre de refus avec case de signalement](captures/confirmation-refus.png)

Côté informatique, le **Journal d'audit** montre les deux identités : *Compte* (`api:<nom de l'assistant>`, qui a proposé) et
**Confirmé par** (le compte qui a cliqué). Filtre *Confirmé par* et case *Seulement les écritures confirmées* ; les tentatives refusées
et les refus signalés portent un badge rouge **Alerte**.

![Journal d'audit : colonne Confirmé par](captures/confirmation-journal.png)

Le panneau **Reçus**, en haut du *Journal d'audit*, relit ce même journal comme des **reçus lisibles** des demandes d'assistant : une
ligne par demande (type, action, cible, compte technique), son résultat en toutes lettres (*Simulé, rien écrit*, *Demande préparée*,
*Confirmé par ...*, *Refusé*...), la date et l'**empreinte** du journal (8 caractères) avec celle de l'entrée précédente. Ces empreintes
sont les valeurs réelles de la chaîne : on ne peut ni retirer ni modifier un reçu sans la casser. Le bouton **Vérifier la chaîne**
interroge le serveur et affiche l'état en toutes lettres, avec son icône : **Chaîne vérifiée** ou **Chaîne rompue** (avec la première
entrée en cause). Aucun secret et aucun contenu de jeton n'y figure : seulement le compte technique de l'assistant.

![Panneau Reçus des demandes d'assistant](captures/recus-assistant.png)

### 5.11 Machines virtuelles (informatique)

La page **Machines virtuelles** (menu Parc) liste les machines par source, avec leur état, leur système et leur mémoire. Ouvrez une ligne pour lire la fiche et écrire une note. Une machine marquée **disparue** peut être supprimée depuis sa fiche ; supprimer une source efface toutes ses machines et leurs notes, après confirmation.

![Page Machines virtuelles](captures/machines-virtuelles.png)

**Importer** (onglet *Importer*) : déposez l'export VMware `.xlsx` (onglet `vInfo`) ou un CSV au modèle Kikan, relisez l'aperçu puis **Valider l'import**. Rien n'est écrit avant.

- La **source** (un vCenter) est reconnue d'un import à l'autre ; au premier, donnez-lui un nom.
- Laissez coché **« Ce fichier contient toute la source »** seulement si c'est vrai : les machines absentes sont alors marquées disparues (jamais supprimées).
- Un nom déjà connu avec un autre identifiant est un **doublon** : choisissez *Même VM* (note gardée), *Nouvelle VM* ou *Ignorer*. Sans choix, la ligne n'est pas importée.
- Si beaucoup de machines disparaissent, cochez la confirmation après avoir vérifié que l'export est complet (un compte en lecture limitée sur le vCenter ne voit qu'une partie des machines).

- Seule la colonne `VM` est indispensable : sans elle, le refus la nomme. Les autres colonnes manquantes sont listées dans l'aperçu et les champs correspondants ne changent pas ; les colonnes en plus ou dans un autre ordre ne gênent pas.

**Fichier CSV** : le lien *Télécharger le modèle CSV* donne les colonnes `nom` (seule obligatoire), `identifiant`, `type` (`vm` ou `conteneur`), `etat` (`marche`, `arret`, `suspendue`), `systeme`, `vcpu`, `ram_go`, `hote`, `grappe`, `gabarit` (`oui` pour un modèle, ignoré). Séparateur `;` ou `,`. Gardez la même source d'un import à l'autre : un CSV ne la reconnaît pas tout seul.

**Hyper-V** : sur un serveur Hyper-V, avec un compte autorisé à lire les machines, lancez `scripts/export_hyperv.ps1 -Sortie machines.csv`, puis importez `machines.csv`. Le script ne fait que lire (aucune machine n'est démarrée, arrêtée ni modifiée), ne demande aucun mot de passe et n'écrit que ce fichier. En grappe, il interroge tous les nœuds ; si l'un ne répond pas, il n'écrit rien.

Pour essayer sans donnée réelle : `python backend/tests/export_vmware_fictif.py essai.xlsx 200` fabrique un export entièrement fictif.

Les machines disparues sont effacées après 12 mois, durée réglable à l'écran **RGPD** avec les autres durées ; la page l'affiche sous le tableau des sources.

![Aperçu d'un import](captures/machines-virtuelles-import.png)

## 6. Contrôler et rendre compte

| Page | Pour quoi faire |
|---|---|
| **Rapports et statistiques** | deux vues d'une même page (bascule en haut, l'adresse garde la vue : `/statistiques?vue=rapports`, l'ancienne adresse `/rapports` y redirige) : vue **Rapports**, la photo des **détentions à l'instant T** (qui détient quoi), filtrable par entité et service, exportable en **CSV, Excel ou PDF** ; pour un compte **lecture**, sans la colonne Service (écran et exports) ; vue **Statistiques**, répartition du parc par entité, service, modèle ; **renouvellements à venir** ; filtres par **entité** et par **période** ; vue **Tickets** (informatique uniquement : backlog, MTTA/MTTR, fiabilité par modèle, sécurité) ; export **CSV, Excel et PDF** (section 6.3) ; pour un compte **lecture**, chaque ligne de la répartition par service compte au moins 5 salariés (les petits services sont regroupés dans « Autres services (regroupés) »), et cette répartition n'est pas donnée avec un filtre par entité |
| **Matériel, vue À renouveler** (informatique) | matériel **à renouveler** (échéance dépassée ou proche) avec son détenteur ; boutons **Renouveler** et **Reporter** (section 6.4) |
| **Matériel, vue Prévisions** | **échéances de renouvellement** et **budget estimé** par mois, année, type et entité, sur la période de votre choix (fenêtre par défaut réglable dans Paramétrage, Prévisions et renouvellements : 12 mois par défaut) ; export **CSV, Excel et PDF** (section 6.2) |
| **Accès et revues** | une page, deux vues (bascule en haut de page, l'adresse garde la vue ouverte) : *Accès applicatifs* - accès d'un salarié et catalogue des applications (section 5.6) ; *Revue des accès* - anomalies d'accès, rapport « qui a accès à quoi » (sans le service pour un compte **lecture**) et **campagnes de revue** (section 6.1) |
| **À propos** (lien en bas du menu, tous les comptes) | version de Kikan et date de publication, licence, auteur, composants et licences tierces |
| **Journal d'audit** (informatique) | qui a fait quoi et quand : connexions, écritures, refus. Jamais de mot de passe ni de contenu personnel inutile : pour un compte inconnu, seule une empreinte est gardée, pas ce qui a été saisi. Liste paginée et triable (section 4.3), filtres **Compte**, **Confirmé par** et **Action** ; sur téléphone, chaque entrée devient une carte et le tri se choisit dans *Trier par*. En haut, le panneau **Reçus** présente les demandes d'assistant comme des reçus lisibles, avec leurs empreintes et le bouton **Vérifier la chaîne** (section 5.10) |

### 6.1 Revue des droits d'accès

Exigence de revue périodique de l'ISO 27001 (A.5.18). Voir le détail dans [REVUE-ACCES.md](REVUE-ACCES.md). Les quatre vues (**Anomalies**, **Qui a accès à quoi**, **Revues**, **Retraits à confirmer**) se choisissent par le contrôle segmenté sous le titre ; états et décisions s'affichent en toutes lettres (*À traiter*, *Maintenu*, *À retirer*).

![Anomalies d'accès](captures/revue-anomalies.png)

1. **Anomalies** : accès actifs d'un salarié **sorti**, dont la date de sortie est **dépassée**, ou vers une application **désactivée**. À corriger sans attendre une campagne.
2. **Lancer une revue** (informatique) : titre, date limite, entités et applications. Une ligne est créée pour chaque accès actif.
3. **Décider** (RH dans leur périmètre, informatique) : cochez des lignes (la case de l'en-tête coche toute la liste affichée), puis **Maintenir** ou **À retirer** (commentaire facultatif).

   ![Une revue en cours](captures/revue-campagne.png)

4. **Clôturer la revue…** (informatique) une fois tout décidé, après confirmation : les accès « à retirer » passent à « non » dans Kikan, un **rapport PDF scellé** est enregistré, et les retraits deviennent des tâches.
5. **Retraits à confirmer** : Kikan est un registre ; une fois le droit retiré dans l'application concernée, l'informatique le confirme.

**Période de la revue** : l'encadré **Revue périodique** (onglet Revues) indique la période fixée par votre SMSI, la dernière revue **complète** et la
prochaine échéance, avec un état (a jour, bientot due, en retard, revue en cours). Seule une revue **complète** (toutes les entités et toutes les
applications à période globale : aucune case cochée suffit) repousse l'échéance. L'informatique règle la période (1, 3, 6 ou 12 mois, 12 par défaut) dans
**Paramétrage, section Revue des accès** : une fenêtre de confirmation montre l'avant et l'après, et une référence facultative de la décision SMSI est
gardée dans le journal d'audit. La même section permet aussi de régler les **délais des revues et rappels** : préavis avant échéance (1 à 90 jours, 7 par défaut ; strictement inférieur au délai de date limite et plafonné au calcul à la moitié de la période), délai de rappel des retraits à confirmer (1 à 30 jours, 7 par défaut), délai de date limite proposé au lancement (7 à 90 jours, 30 par défaut), durée de signalement d'un allongement de période (30 à 180 jours, 30 par défaut) et délai anti-rafale de l'alerte de rapport altéré (1 à 24 heures, 24 par défaut). Modifier ces délais est tracé au journal d'audit sans déclencher d'alerte d'allongement de période. Une application peut avoir sa **propre période**, plus courte ou plus longue (colonne *Période de revue* du catalogue, page
*Accès applicatifs* : choisissez la valeur puis **Appliquer** ; mêmes confirmation et audit) : ses échéances apparaissent sous l'encadré (**Échéances par application**), et l'informatique peut
présélectionner les applications dues au lancement d'une revue. Détail : [REVUE-ACCES.md](REVUE-ACCES.md#période-de-la-revue-périodique) et
[période propre à une application](REVUE-ACCES.md#période-propre-à-une-application).

![Encadré Revue périodique](captures/revue-periodique.png)

### 6.2 Prévisions de renouvellement et budget

La vue **Prévisions** de la page **Matériel** répond à « combien faudra-t-il prévoir, et quand ? ».

![Prévisions de renouvellement](captures/previsions.png)

1. **Choisir** l'entité (ses sous-entités sont comprises) et la période des échéances. Sans choix : du mois en cours à la fenêtre par défaut réglée (12 mois par défaut) ; la période maximale est réglable de 12 à 120 mois (60 par défaut).
2. **Lire** le budget estimé, le nombre de matériels à renouveler, puis le détail par **mois**, **année**, **type** et **entité**.
3. **Exporter** (boutons **CSV**, **Excel** et **PDF**) : dans Excel, les montants restent des nombres, additionnables.

Le budget est la somme des **coûts de remplacement** des matériels dont l'échéance de renouvellement tombe dans la période (matériel réformé exclu). Ces coûts
sont saisis par l'informatique dans **Paramétrage, Coûts de remplacement** : un montant par type, et si besoin une exception pour un modèle précis (marque et modèle).
Un matériel **sans coût** n'est pas dans le total : la page indique combien ils sont, pour que le budget ne paraisse pas plus bas qu'il ne l'est. Les **échéances déjà
dépassées** avant la période (matériel non renouvelé) sont signalées à part. Aucune donnée de salarié n'apparaît dans cette page.

![Coûts de remplacement dans le Paramétrage](captures/couts-remplacement.png)

### 6.3 Rapports et statistiques : filtrer et exporter

La destination **Rapports et statistiques** (espace Parc) réunit deux vues : **Rapports** (détentions à l'instant T) et **Statistiques** (chiffres du parc), basculées par le contrôle segmenté en haut de page ; l'adresse garde la vue ouverte (`?vue=rapports`), et l'ancienne adresse `/rapports` redirige vers la vue Rapports.

Sur la vue **Rapports**, l'export **PDF** des détentions s'arrête au bout de **45 s**, soit au-delà d'environ **14 000 lignes** selon la machine et sa charge. Kikan affiche alors « PDF trop long à produire : aucun fichier n'a été remis. Choisissez Excel ou CSV, ou filtrez par entité ». Mesures de décembre 2026, données fictives :

| Lignes | PDF, premier essai | PDF, second essai | CSV et Excel, second essai |
|---|---|---|---|
| 14 000 | 35,7 s | 27,0 s | - |
| 16 000 | refusé | 34,5 s | - |
| 20 000 | refusé | - | - |
| 25 000 | - | refusé à 45,0 s | 3,1 s et 5,1 s |

Sur la vue **Statistiques**, choisissez une **entité** (ses sous-entités sont comprises) et, si vous le souhaitez, une **période**. Les répartitions (modèles, entités, services,
âge moyen) décrivent toujours le parc **à ce jour** ; la période sert aux **mouvements** (matériels remis, restitués et achetés, mois par mois) et à la fenêtre des
renouvellements. Les boutons **Exporter CSV, Excel ou PDF** reprennent ce qui est affiché. Un compte limité à certaines entités ne voit et n'exporte que son périmètre.
Les chiffres clés sont en cartes ; chaque répartition est un tableau (libellé, nombre et une barre proportionnelle au plus grand nombre), lisible aussi sans la barre.

![Statistiques filtrées par période](captures/statistiques-filtres.png)

Pour le rôle **informatique**, un contrôle segmenté **Parc matériel / Tickets** sous le titre donne accès à la vue **Tickets**, qui regroupe des indicateurs agrégés sans donnée nominative, filtrables par entité, période, nature et criticité (avec export CSV et Excel) : **activité et backlog** (criticité, ancienneté, évolution mensuelle, canal), **réactivité et qualité** (MTTA médiane, MTTR net médian, réouvertures), **fiabilité du parc matériel** (pannes par nature et par modèle) et **pilotage sécurité** (signalements, escalades, délai de qualification).

L'**évolution mensuelle** s'affiche comme une **courbe** : tickets **créés** (trait plein à ronds) et **résolus** (pointillé à carrés), mois par mois. Le contrôle **Graphique / Tableau** bascule vers le tableau des mêmes valeurs, l'équivalent accessible complet de la courbe (il reprend exactement les données du graphique).

![Statistiques - vue Tickets](captures/tickets-statistiques.png)

![Statistiques - évolution mensuelle en tableau](captures/tickets-statistiques-tableau.png)

### 6.4 Renouvellements (informatique)

La vue **À renouveler** de la page **Matériel** liste le matériel **en stock ou affecté** dont l'échéance de renouvellement est **dépassée** ou proche, avec son **détenteur** : un tableau de bord de décision pour l'informatique, qui est **seule à décider** du renouvellement. Choisissez un **horizon**
dans le contrôle segmenté (*Dépassées* seulement ou un horizon en mois : *1 mois*, *3 mois*, *6 mois*, *12 mois*, plus l'horizon maximal réglé s'il diffère) et, si besoin, une entité. L'horizon par défaut et l'horizon maximal se règlent dans Paramétrage, Prévisions et renouvellements (3 et 24 mois par défaut). La carte **« Échéances de renouvellement dépassées »** du tableau de bord y mène ; en haut de la page, trois chiffres clés (dépassées, ce mois-ci, à venir) résument l'horizon choisi. La pastille de chaque échéance dit l'écart en toutes lettres (*Dépassée de 12 j*, *Dans 40 j*).

![Page Renouvellements](captures/renouvellements.png)

- **Renouveler** (matériel détenu) ouvre l'échange (section 5.7) : le nouveau matériel est remis et l'ancien récupéré en une seule opération, avec un seul document signé.
- **Reporter…** ouvre une feuille : l'échéance n'est qu'un repère. Vous pouvez la **repousser** (le matériel peut encore servir) ou l'**avancer**, avec une nouvelle date (aujourd'hui ou plus tard, dans la limite de l'échéance maximale réglée : 60 mois, soit 5 ans, par défaut) et, si vous le souhaitez, un **motif** ; **Enregistrer** (ou Ctrl Entrée) valide, **Échap** ferme sans rien changer. *Aucun renouvellement prévu* supprime l'échéance.

  ![Report d'une échéance dans une feuille](captures/parc-renouvellements-report.png)
  Le dernier report et son motif restent affichés sous l'échéance ; le journal d'audit ne garde que les dates.
- Un matériel **rendu ou réformé** n'apparaît plus : il n'est plus à renouveler, et il sort aussi des prévisions et des rappels.

### 6.5 À propos

Le lien **À propos**, en bas du menu, donne la **version** de Kikan et sa date de publication (avec un lien vers les notes de la version), la **licence** (GPL v3), l'auteur, le lien
du code source et du signalement d'un problème, ainsi que les **composants** utilisés avec leur version et leur licence. Une installation construite en local indique « version de
développement » : le numéro n'est renseigné que sur les images publiées. Utile pour un signalement ou avant une mise à jour.

![Page À propos](captures/a-propos.png)

## 7. Administration (informatique)

| Page | Pour quoi faire |
|---|---|
| **Entités** | le groupe et ses filiales (parent, activation) : **Ajouter une entité…** et **Modifier…** ouvrent une feuille. Une entité utilisée se désactive, elle ne se supprime pas (**Supprimer…** la refuse) |
| **Chartes** | **Déposer une charte…** ouvre une feuille : portée (globale ou par entité), titre, fichier (Word, PDF ou Markdown). Une nouvelle version **archive** l'ancienne : la feuille l'annonce et demande **Confirmer le remplacement** ; les documents déjà signés ne changent pas. **Archiver…** passe par une fenêtre de confirmation |
| **Import** | onglets en haut de page : **Reprise de données** (par défaut : reprise de l'existant par **CSV ou Excel**, dans l'ordre entités, applications, salariés, matériel, affectations, accès ; **Choisir un fichier…** lance la **simulation**, l'import réel « tout ou rien » suit et peut être annulé tant que rien n'est utilisé) et **EDR** (`/import?source=edr` : synchronisation manuelle par l'API, import CSV EDR avec aperçu, confirmation de remplacement et état en lecture seule ; un import EDR ne s'annule pas) |
| **Paramétrage** | présenté en **réglages** : la liste des sections à gauche (au-dessus sur téléphone), le contenu de la section choisie à droite, par groupes ; l'adresse garde la section ouverte (`?onglet=`). Renommer un élément, modifier un poste ou traiter une demande de poste se font dans une **feuille** ; les fusions, envois immédiats, imports GLPI, révocations de jeton et la désactivation du SSO demandent confirmation. Sections : types et services, **postes** (liste fermée, section 7.5), catégories de besoin et **gammes proposées aux RH**, **coûts de remplacement** (budget des prévisions), **tickets** (clôture auto, délais cibles, pièces jointes, natures), **revue des accès** (période de la revue périodique), **apparence** (icône de l'application), fusion des marques et modèles, **modèle de PDF** (logo, mentions), **E-mails** (SMTP, rappels, rapport mensuel), **prévisions et renouvellements** (durées des prévisions, statistiques et renouvellements), **intégrations** (jetons d'API dont droits tickets, GLPI), **authentification** (Microsoft 365 et Active Directory local LDAP/LDAPS) |
| **Comptes** | **Nouveau compte…** ouvre une feuille : identifiant, nom, e-mail, rôle et **périmètre** (RH, lecture). Le mot de passe provisoire s'affiche ensuite **une seule fois**, dans une feuille que seul **J'ai noté le mot de passe** ferme (Échap ne la ferme pas). Un clic ou **Entrée** sur une ligne ouvre l'**inspecteur** du compte : détail, interrupteur **Compte de secours**, **Modifier…**, **Réinitialiser le mot de passe…**, **Lier à Microsoft 365…**, **Délier de Microsoft 365…**, **Désactiver…** (chacune de ces actions demande confirmation) ou **Réactiver**. Les comptes portail `demandeur` locaux se créent depuis la page **Utilisateurs** (unitaire ou en lot) |
| **Stockage et sauvegarde** | une page, deux vues (bascule en haut de page, l'adresse garde la vue ouverte) : *Stockage* - où sont rangés les PDF scellés (et profil dédié aux pièces jointes des tickets), test de connexion (résultat écrit **OK** ou **Échec**), copie vers un nouveau moteur (**Copier maintenant…**, après confirmation) ; *Sauvegarde* - état de la dernière sauvegarde chiffrée (badge **À jour** ou **À vérifier**) et l'alerte du tableau de bord |
| **RGPD** | durées de conservation (salariés sortis, tickets clos, violations de données, statistiques tickets, machines virtuelles disparues) et **purge** (section 7.1) |

![Import : imports réalisés et annulation](captures/import-annulation.png)

![Import : onglet EDR (source désactivée : import CSV, état et sources)](captures/import-edr.png)

### 7.1 Purge RGPD

Les salariés sortis et les anciens tickets sont conservés pendant des durées **réglables** (12 mois après sortie, 30 jours de délai de grâce, 24 mois pour les tickets clos, 60 mois pour les dossiers violation de données et 60 mois pour les statistiques anonymes par défaut). La page **RGPD** :

![Page RGPD](captures/rgpd-purge.png)

1. **Prévisualiser** la liste des salariés (ou tickets clos / statistiques) dont la durée est atteinte, puis **Purger (n)…** (action volontaire de l'informatique, jamais automatique, confirmée en tapant `PURGER`). Un encadré **À traiter** en haut de la page résume ce qui attend.
2. À la purge d'un salarié sorti, ses données et son compte portail disparaissent de Kikan et ses tickets sont anonymisés. Ses **PDF scellés** (et les **pièces jointes** des tickets anonymisés) vont dans le dossier **`A_PURGER`** du partage, puis sont **supprimés définitivement** après le **délai de grâce** réglable (30 jours par défaut) ; d'ici là, « Remettre à l'origine » récupère un PDF scellé en cas d'erreur (les pièces jointes en quarantaine ne sont pas restaurables).
3. **SharePoint et DocuWare** : Kikan **ne supprime rien** ; il liste les documents à faire supprimer par l'équipe de la GED, qui confirme ensuite.
4. Un **rappel par e-mail** prévient si la purge n'a pas été faite à l'échéance (et un rappel quotidien suit le délai de 72 h DPO / CNIL sur les incidents avec violation potentielle sans notification DPO).

Le détail (règles d'anonymisation, durées, traçabilité, sauvegardes, limites) est dans [RGPD.md](RGPD.md).

### 7.2 E-mails

Dans **Paramétrage, E-mails** : serveur SMTP, expéditeur, adresse de liste, **rappels** (renouvellements, départs, matériel non restitué, besoins, purge, revue des accès, avec cadences de relance réglables : 1 à 180 jours pour les renouvellements, 30 par défaut - si cette cadence dépasse le délai d'alerte, un seul rappel part avant l'échéance ; un matériel en retard continue d'être relancé ; 1 à 30 jours pour les départs, besoins et revue des accès, 7 par défaut ; 1 à 12 heures pour la relance d'alerte DPO 72 h, 12 par défaut) et **rapport mensuel**.
Chaque personne ne reçoit que ce qui concerne son périmètre.

**Anti-inondation** : pour qu'une rafale de messages (hameçonnage transféré en masse, boîte compromise, boucle de messagerie) ne noie ni les salariés ni l'informatique, Kikan limite les envois. Un salarié reçoit **au plus un accusé « Ticket créé » par heure** (ses autres tickets restent visibles dans son portail). Une même alerte n'est envoyée qu'une fois par ticket et par destinataire toutes les 10 minutes. Les alertes de sécurité (signalement, incident confirmé) ont leur **propre quota**, séparé des autres alertes : une rafale de messages courants ne masque jamais un incident. Un même expéditeur ne peut créer qu'un nombre limité de tickets par e-mail par heure ; au-delà, la passerelle reçoit une erreur `429` et aucun ticket n'est créé. Les plafonds se règlent dans `.env` (voir [TICKETS.md](TICKETS.md), section *Anti-inondation*) ; un dépassement est tracé au plus une fois par heure dans le journal d'audit, sans adresse ni contenu.

![Réglages des e-mails](captures/emails-reglages.png)

### 7.3 Personnaliser l'icône de l'application

**Paramétrage, section Apparence** (informatique) : choisissez une image **PNG ou JPEG** (300 Ko au plus, de préférence carrée, 256 x 256 px conseillé, fond transparent). Kikan la vérifie et la
réencode, puis l'affiche **à côté du nom dans le menu** (sur une pastille claire), **au-dessus de la connexion** et comme **icône de l'onglet** du navigateur. Les deux aperçus montrent le rendu
avant de quitter la page. **Supprimer l'icône** revient au **logo Kikan** par défaut (le carré bleu au K blanc et à la pastille orange). Le nom « Kikan » ne change pas.

![Onglet Apparence : aperçus de l'icône (ici le logo Kikan par défaut)](captures/icone-apparence.png)

L'icône de la page de connexion est lisible **sans être connecté** : n'y mettez rien de confidentiel.

![Page de connexion avec le logo Kikan par défaut](captures/icone-connexion.png)

**Langue de l'application** (informatique) : sous l'icône, la carte *Langue de l'application* propose **Français** (par défaut) ou **English**. C'est **une seule langue pour toute l'instance** :
le choix s'applique à tous les comptes, il n'existe pas de réglage par personne ni par navigateur. Un message de confirmation précède le changement, puis la page se recharge (les modifications non
enregistrées de l'écran sont perdues). L'interface, les messages d'erreur et les e-mails envoyés par Kikan suivent la langue choisie ; la version anglaise est en anglais britannique (en-GB : dates, nombres et tri).
Restent **toujours en français** : les PDF (remises, rapports) et les chartes, le journal d'audit, les en-têtes des exports, les messages de l'API `/v1` et cette documentation. Les **données saisies**
(noms, désignations, titres, notes) ne sont jamais traduites. Quelques messages d'erreur rares s'affichent encore en français en mode anglais. Le texte anglais n'a pas été relu par l'équipe.

### 7.4 Paramétrage des tickets, de l'authentification (SSO / AD LDAP) et des intégrations

L'écran **Paramétrage** range ses seize sections en **quatre thèmes** (Référentiels métier, Support et conformité, Connexion et annuaire, Jetons et assistant) : les onglets du haut changent de thème, la liste de gauche ouvre une section du thème. Une carte s'enregistre seule avec son bouton **Enregistrer**, actif seulement si quelque chose a changé, et revient à l'état enregistré avec **Annuler** ; quitter une section ou un thème dont une carte est modifiée demande confirmation (*Modifications non enregistrées : quitter sans enregistrer ?*) et répondre **Annuler** garde la saisie. La même garde couvre le navigateur lui-même : recharger la page (F5), fermer l'onglet ou utiliser le bouton **précédent** pendant qu'une carte est modifiée demande confirmation (pour le rechargement et la fermeture, la question vient du navigateur et son texte n'est pas personnalisable) ; répondre **Annuler** garde la page et la saisie sur place, et sans aucune modification le navigateur sort sans question. Les quatre cartes d'**E-mails** partagent un même réglage : enregistrer l'une n'envoie et ne reprend que ses propres champs, les brouillons des autres cartes restent en place. La section **Page d'accueil** règle la durée des **sortis récents** (7 à 365 jours, 90 par défaut) : la liste et son texte suivent la valeur enregistrée.

- **Regroupement des mails d'une même campagne** : deux champs, *Regroupement des mails d'une même campagne* (Désactivé, 24, 48 ou 72 heures ; 48 par défaut) et *Seuil de regroupement* (5 par défaut, 1 à 50). Sous le seuil, chaque mail identique (même objet, même entité, même domaine d'expéditeur) garde son ticket ; à partir du seuil, les mails suivants sont regroupés dans le premier ticket de la campagne. Dans la liste des tickets, un badge **« 37 mails »** s'affiche à côté du titre ; la fiche montre un encadré **Campagne** ; la carte *Sécurité à qualifier* précise « dont 1 campagne de 37 mails ». Les signalements de sécurité gardent toujours leur propre ticket. Détail : [TICKETS-EMAIL.md](TICKETS-EMAIL.md).

  ![Fiche d'un ticket qui regroupe une campagne](captures/tickets-detail-campagne.png)

- **Suspicion de sécurité (mail vers ticket)** : quand l'analyse du mail repère un hameçonnage ou un vol, le ticket est compté dans le chiffre **Sécurité à qualifier** de la page Tickets, **sans** niveau de sécurité : pas d'alerte e-mail, pas de masquage du texte. À vous de la vérifier : qualifiez le ticket (section Sécurité de la fiche) ou, si c'est une fausse alerte, écartez la suspicion (passer le ticket en « Signalé », y compris en choisissant une nature de sécurité, efface aussi la suspicion : la décision est prise) : elle ne reviendra pas avec les mails suivants de la même campagne. Le salarié n'en voit rien.
  - **Dans la liste**, la colonne **Sécurité** porte un badge ambre à bordure en pointillé et à icône de bouclier, « Suspicion : Hameçonnage » ou « Suspicion : Vol ». Il se pose à côté de « Signalé » sans le remplacer, y compris sur le ticket parent d'une campagne.

    ![Liste des tickets avec les badges de suspicion](captures/suspicion-liste.png)

  - **Dans la fiche**, le même badge est dans l'en-tête, et la carte **Sécurité et dossier d'investigation** montre un encadré d'attention avec le bouton **Écarter la suspicion** (informatique seulement, absent d'un ticket clos).

    ![Fiche d'un ticket suspect](captures/suspicion-fiche.png)

  - **Confirmation** : une fenêtre demande de confirmer, sans motif à saisir (le focus est sur *Annuler*) ; l'action est enregistrée au journal d'audit. Le message « Suspicion écartée. » est annoncé aux lecteurs d'écran.

    ![Confirmation avant d'écarter la suspicion](captures/suspicion-confirmation.png)

  - **Une fois écartée**, la suspicion reste visible : badge neutre à coche « Suspicion écartée » dans la liste, encadré neutre « Écartée par l'informatique » dans la fiche, sans bouton (on ne la repose pas à la main). La date et l'auteur de l'écartement ne sont pas affichés : l'API ne les fournit pas encore (voir la section Suspicion de [TICKETS.md](TICKETS.md)).

    ![Fiche d'un ticket dont la suspicion est écartée](captures/suspicion-ecartee.png)

  - **Filtrer la liste par suspicion** : le champ **Suspicion**, à côté de **Sécurité**, propose *Toutes*, *Active* (hameçonnage ou vol), *Hameçonnage*, *Vol* et *Écartée*. Il se combine avec les autres filtres (par exemple *Active* avec le statut *Nouveau*). Un ticket classé *Incident* ou *Sans suite* n'a plus de suspicion : un choix de suspicion (*Active*, *Hameçonnage*, *Vol* ou *Écartée*) avec l'un de ces deux niveaux ne montre donc aucun ticket, et la liste vide le dit.

    ![Liste des tickets filtrée sur la suspicion active](captures/suspicion-filtre.png)

    ![Aucun ticket : suspicion active et niveau Incident](captures/suspicion-filtre-vide.png)
- **Onglet Tickets** : règle la clôture automatique après résolution (7 jours par défaut, 0 pour désactiver, jamais appliquée aux tickets de sécurité), la taille max par pièce jointe, le plafond global et le **nombre maximal de pièces jointes par ticket** (1 à 20, 5 par défaut), les délais cibles indicatifs par criticité, le regroupement des mails d'une même campagne (fenêtre et seuil, voir plus haut) et le catalogue des natures (avec bascule *Auto-sécurité*).

![Paramétrage - section Tickets](captures/parametrage-tickets.png)

- **Onglet Authentification** : regroupe le SSO **Microsoft 365 (Entra ID)** (y compris le rôle applicatif `Kikan.Demandeur` pour le portail salarié, voir [SSO.md](SSO.md)) et le connecteur **Active Directory local (LDAP / LDAPS)** réservé au portail `demandeur` (attribut de correspondance, groupe AD autorisé et test de connexion ; hôte, Base DN et secret restent dans `.env`, voir [AD-LDAP.md](AD-LDAP.md)).

![Paramétrage - section Authentification (Microsoft 365 et Active Directory local)](captures/parametrage-ad-ldap.png)

- **Onglet Intégrations** : regroupe le connecteur **GLPI**, le bloc **Durées des jetons et de l'assistant** (validité d'une confirmation 1 à 60 min / 5 par défaut, durée maximale d'une délégation 5 à 240 min / 30 par défaut, délai de relecture d'une délégation finie 1 à 60 min / 10 par défaut, conservation technique des lignes expirées 1 à 168 h / 24 par défaut, durée maximale d'un jeton 1 à 365 j / 365 par défaut et durée proposée à la création 1 à la durée max / 90 par défaut, appliquées uniquement aux nouveaux objets) et les **jetons d'accès à l'API `/v1`** (réservés au rôle `informatique`, voir [API.md](API.md), [TICKETS-EMAIL.md](TICKETS-EMAIL.md) et [GUIDE-ASSISTANT-IA.md](GUIDE-ASSISTANT-IA.md)). Le bouton **Nouveau jeton…** ouvre un assistant guidé en **5 questions** accompagné d'un **score de préparation** (sur 7 points) et d'une étape finale de **Vérification avant création** :
  1. **Quel rôle voulez-vous lui donner ?** : nom du jeton, système d'origine, choix parmi **4 profils** (*Assistant parc*, *Assistant RH*, *Lecteur d'audit*, *Sur mesure*) et **usage** (*Assistant qui agit pour une personne connectée*, avec choix des rôles autorisés à déléguer `RH`, `informatique`, `lecture` et durées réglables de confirmation et de délégation, ou *Outil automatique* d'import/inventaire).
  2. **Sur quel périmètre peut-il agir ?** : *Toute l'organisation* ou sélection d'entités (pour un assistant, seule l'intersection avec le périmètre de la personne connectée s'applique).
  3. **Que peut-il faire ?** : **3 cartes de permissions** résument les droits par famille métier : **Lecture** (cyan), **Actions avec votre confirmation** ou **Actions d'écriture directe** (jaune) et **Jamais autorisé** (rouge, opérations hors API pour tout jeton). L'accordéon **Personnaliser** permet d'ajuster chaque droit domaine par domaine : l'interface n'y propose que les droits utilisables sur `/api/v1` pour cet usage et ces rôles (*Écrire les tickets* est absent pour un assistant, et les 24 actions que `/api/v1` refuse en `403` aux jetons *outil* ne sont pas proposées aux outils par l'interface, même si l'API d'enregistrement `POST /integrations/tokens` accepte tout droit connu). Pour un jeton *outil*, **Valeurs hors référentiel** propose deux boutons radio : **Strict (recommandé)** par défaut (toute valeur absente des référentiels est refusée) ou **Souple** (ajoute les services et types inconnus) ; pour un *assistant*, le mode strict est imposé et le choix *Souple* n'est pas proposé.
  4. **Où est-il hébergé ?** : **En local** (présélectionné, lié obligatoirement à une liste d'adresses IP ou plages CIDR autorisées) ou **Externe** (encadré rappelant l'avis préalable du DPO, liste d'adresses facultative).
  5. **Combien de temps doit-il fonctionner ?** : durées proposées selon le réglage (par défaut 30 jours, **90 jours** recommandé, 1 an / **365 jours** maximum) ou autre durée jusqu'au maximum réglé (plafond absolu 365 jours). L'échéance ne se prolonge jamais : à son terme, créez un nouveau jeton puis révoquez l'ancien.

  À l'étape **Vérification avant création**, le bandeau **Aperçu seulement** rappelle que rien n'est encore enregistré ; la zone **Essayer avant de créer** (*Simuler une action permise* / *Simuler une action interdite*) affiche l'effet exact avec des pastilles portant toujours **une icône et un mot explicite** (*Aperçu seulement*, *Simulation*, *Nécessite votre confirmation*, *Refusé*), jamais la couleur seule. Après clic sur **Créer le jeton**, la clé secrète est affichée **une seule fois**. Dans le tableau **Jetons existants**, chaque ligne permet d'ouvrir les 3 cartes via **Voir les droits…**, et sur un jeton actif de modifier le mode (*Passer en souple…* / *Passer en strict…* pour un outil), de convertir définitivement un outil en assistant (*Exiger la validation humaine…*), de resserrer à sens unique son accès réseau (*Restreindre…*, sans possibilité de repasser d'un jeton local à externe) ou de le **Révoquer…** immédiatement.

![Paramétrage - jeton assistant](captures/parametrage-jeton-assistant.png)

![Paramétrage - section Intégrations (GLPI et jetons d'accès API)](captures/parametrage-integrations.png)

![Tableau des jetons existants avec un jeton assistant actif](captures/parametrage-jetons-existants.png)

![Fenêtre de confirmation de révocation d'un jeton](captures/parametrage-jeton-revocation.png)

- **Source d'inventaire et de vulnérabilités (EDR)** (dans **Paramétrage > Intégrations**) : active la source, choisit le mode (**fichier CSV** ou **connecteur API** en lecture seule, dont les identifiants et l'hôte autorisé restent dans `.env`), règle les fréquences, durées de conservation, plafonds, types de matériel suivis, correspondances d'unités d'organisation et suivi du dernier utilisateur, teste la connexion API (**Tester la connexion**) et supprime une source enregistrée (**Supprimer…**). Les lancements manuels (synchronisation API, import CSV, état détaillé et bilan des unités d'organisation) se font depuis **Administration > Import, onglet EDR** (`/import?source=edr`) ; si des réglages sont modifiés sans être enregistrés, le lien vers Import demande confirmation (*Quitter sans enregistrer ?*).

- **Section Événements sortants** : état des webhooks en **lecture seule** (pastille *Normal*, *En échec*, *Désactivé* ou *Configuration refusée* ; nom d'hôte du destinataire seul ; secret « Défini » ou « Non défini » ; événements envoyés ; dernier envoi réussi ; dernier échec et son motif ; compteurs depuis le démarrage de Kikan). Le bouton **Envoyer un événement de test** demande confirmation, envoie un événement « test » signé qui ne contient aucune donnée réelle (un test par minute au plus) et annonce le résultat. Aucun réglage sur cet écran : la destination, le secret et la liste blanche se modifient dans le fichier d'environnement, puis Kikan redémarre (voir [WEBHOOKS.md](WEBHOOKS.md)). Les événements ne sont pas rejoués après un redémarrage ou une panne : prévoir un rattrapage par l'API.

![Paramétrage - section Événements sortants](captures/webhooks-etat-normal.png)

### 7.5 Postes (informatique)

**Paramétrage, section Postes** : la liste des postes proposés dans la fiche salarié. Elle est **propre à votre installation** : Kikan est livré **sans aucun poste**. C'est une liste **fermée** : un poste absent ne se crée ni à la saisie ni par l'API.

![Onglet Postes sur une installation neuve : liste vide](captures/parametrage-postes-vide.png)

- **Ajouter** : saisissez le **libellé** ; le **code** est proposé (majuscules sans accents, mots reliés par `-`, 30 caractères au plus) et reste modifiable avant de cliquer *Ajouter*. Les **alias** (séparés par des virgules) sont les autres noms du poste (« Cariste » pour « Conducteur d'engins ») : ils servent à la recherche. Un libellé, un code ou un alias déjà porté par un autre poste actif est refusé (comparaison sans accents ni casse).
- **Rechercher** sur le libellé, le code ou un alias ; cochez *Afficher les postes désactivés* pour les voir (grisés).
- **Modifier** change le libellé et les alias. **Désactiver** retire le poste des choix sans toucher aux fiches qui le portent ; **Réactiver** le remet. Il n'y a pas de suppression.
- La colonne **Salariés** donne seulement un nombre, jamais de nom.

![Onglet Postes : liste avec un poste désactivé](captures/parametrage-postes.png)

**Changer le code** : le code sert aux échanges avec les autres outils (API, imports, futur script Active Directory). Le changer est réservé au rôle informatique : saisissez le nouveau code, puis *Changer le code...* ; la fenêtre de confirmation annonce **combien de salariés** seront mis à jour. Après confirmation, tous les salariés rattachés prennent le nouveau code et **l'ancien code devient un alias** : un outil qui l'envoie encore est toujours reconnu. Le journal d'audit garde l'ancien et le nouveau code, l'auteur et le nombre de salariés.

![Changement de code : confirmation avec le nombre de salariés concernés](captures/parametrage-postes-changement-code.png)

**Demandes d'ajout** (sous la liste) : les demandes des RH, des comptes informatique et des outils (« jeton : nom du jeton », jamais sa valeur). *Accepter...* ouvre un petit formulaire prérempli (libellé corrigeable, code proposé, alias, commentaire) et crée le poste ; *Refuser...* demande un commentaire court facultatif, visible du demandeur (même avertissement : pas de nom de salarié). **On ne traite pas sa propre demande** : un autre compte informatique doit le faire (règle appliquée par le serveur). Acceptation et refus sont tracés dans le journal d'audit (sans le motif). Le **plafond de demandes en attente** par demandeur ou jeton outil se règle juste au-dessus (1 à 50, **10 par défaut**) ; baisser le plafond n'efface aucune demande en cours. La **durée de conservation** des demandes de poste se règle dans la page *RGPD* (1 à 60 mois, **12 mois par défaut**, baisse confirmée avec comptage).

![Demandes d'ajout : acceptation avec libellé, code et alias](captures/parametrage-postes-demandes.png)

**Importer une liste de postes (CSV)** : pour la première installation (30 à 80 postes fournis par les RH). Fichier CSV tel qu'Excel l'enregistre (**UTF-8**, avec ou sans BOM, ou **Windows-1252**, alors signalé dans le rapport : les accents sont conservés dans les deux cas), séparateur **point-virgule**, une ligne d'en-tête `code;libelle;alias`, alias séparés par des virgules ; un code vide est proposé depuis le libellé. Choisissez le fichier, puis **Simuler** : chaque ligne est annoncée « a creer », « déjà présent, ignoré » (code déjà connu, même désactivé) ou « refuse » avec le motif (code invalide, libellé ou alias déjà pris, y compris par une ligne précédente du fichier). **Importer N postes** crée seulement les lignes « a creer » : l'import **ne modifie ni ne désactive jamais** un poste existant, et il est refusé si le fichier a changé depuis la simulation. Le fichier ne contient aucune donnée personnelle ; l'import est tracé dans le journal (nombres seulement).

![Import CSV : simulation avant import (à créer, déjà présent, refusé)](captures/parametrage-postes-import.png)

## 8. Je veux...

| Je veux... | Où | Qui |
|---|---|---|
| enregistrer l'arrivée d'un salarié | Utilisateurs, Ajouter un salarié… | RH |
| valider ou refuser une action préparée par un assistant | À valider, puis Ouvrir (section 5.10) | RH, informatique |
| signaler qu'il lui faut un PC ou un téléphone | cases « Matériel souhaité » et gamme, au formulaire d'entrée | RH |
| remettre un PC et le faire signer | Remises, puis Signer | informatique |
| renouveler le matériel d'un salarié (remettre du neuf, récupérer l'ancien) | Matériel (À renouveler ou inspecteur), bouton Renouveler | informatique |
| retrouver le PDF d'une remise | Remises, bouton « PDF scellé » | informatique, RH, lecture |
| déclarer un départ | Sorties, Déclarer un départ | RH, informatique |
| suivre l'avancement d'un départ | Sorties, Suivre le parcours (lecture seule) | tous |
| récupérer le matériel d'un partant | Sorties, Restituer et signer | RH, informatique |
| constater du matériel non restitué (perte, vol, refus, injoignable) | Parcours de départ | informatique |
| clôturer le départ d'un salarié sans matériel | Parcours de départ | RH, informatique |
| savoir qui détient quoi aujourd'hui | Rapports et statistiques, vue Rapports | tous |
| connaître les matériels à renouveler | vue À renouveler de Matériel, Rapports et statistiques (vue Statistiques), vue Prévisions de Matériel ou rappels e-mail | informatique |
| chiffrer le budget de renouvellement | vue Prévisions de Matériel (coûts à renseigner dans Paramétrage, Coûts de remplacement) | tous (coûts : informatique) |
| donner ou retirer un accès applicatif | Accès et revues, vue Accès applicatifs | RH, informatique |
| repérer les accès à retirer | Accès et revues, vue Revue des accès, onglet Anomalies | tous |
| ouvrir ou suivre un ticket de support (salarié) | Portail salarié : Mes tickets / Mon matériel | demandeur |
| créer ou traiter un ticket IT (avec filtrage matériel / sécurité) | Tickets (Support) | informatique |
| consulter les KPI des tickets (MTTA, MTTR, fiabilité, sécurité) | Rapports et statistiques, vue Statistiques puis vue Tickets | informatique |
| donner accès au portail salarié (compte local, SSO ou AD/LDAP) | Utilisateurs (compte local) ou Paramétrage, Authentification | informatique |
| configurer les natures, délais cibles ou jetons API tickets | Paramétrage, sections Tickets et Intégrations | informatique |
| reprendre mon parc existant | Import (simulation puis import réel) | informatique |
| corriger un import raté | Import, « Annuler cet import » | informatique |
| importer depuis GLPI (avec filtres et correspondance des champs) | Paramétrage, Intégrations, GLPI (voir [GLPI.md](GLPI.md)) | informatique |
| supprimer plusieurs salariés ou matériels d'un coup | Utilisateurs ou Matériel, cocher puis Supprimer la sélection… (taper `SUPPRIMER`) | informatique |
| créer le compte d'une nouvelle personne | Comptes | informatique |
| limiter un compte à une filiale | Comptes, périmètre | informatique |
| changer mon mot de passe | Mon compte | tous |
| supprimer les données d'un ancien salarié | RGPD, Prévisualiser puis Purger | informatique |
| vérifier que la sauvegarde tourne | tableau de bord ou vue Sauvegarde de la page Stockage et sauvegarde | informatique |
| comprendre une action passée | Journal d'audit | informatique |

## 9. Bon à savoir

- **On ne modifie pas une preuve** : un PDF scellé ne se change pas. Pour corriger une erreur de saisie, on corrige la fiche ; pour un PDF erroné, on refait l'opération de façon traçable.
- **Les refus sont expliqués** : « utilisé par 3 salariés... » indique précisément ce qui empêche une suppression.
- **Les listes sont souples** : une valeur nouvelle (type, marque, service) saisie ou importée s'ajoute sans bloquer.
- **Rien n'est supprimé en silence** : l'archivage, la désactivation et la purge laissent une trace dans le journal d'audit.
- **Besoin d'aide ?** Contactez l'informatique ; pour un problème technique, voir le [dépannage](INSTALLATION.md#11-dépannage).
