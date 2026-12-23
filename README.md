<p align="center">
  <img src="docs/logo/kikan.svg" alt="Logo Kikan" width="140" height="140">
</p>

<h1 align="center">Kikan</h1>

<p align="center">
  <b>機器管理</b> &middot; Suivi des actifs, remises et restitutions <b>signées et scellées</b>, gestion de tickets et portail salarié
</p>

<p align="center">
  <a href="https://github.com/GabrielFotoPoto/kikan-asset-tracker/actions/workflows/ci.yml"><img src="https://github.com/GabrielFotoPoto/kikan-asset-tracker/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/GabrielFotoPoto/kikan-asset-tracker/releases/latest"><img src="https://img.shields.io/github/v/release/GabrielFotoPoto/kikan-asset-tracker?color=1d428a&label=version" alt="Dernière version"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-GPL--3.0--or--later-d86018" alt="Licence GPL v3"></a>
  <img src="https://img.shields.io/badge/d%C3%A9ploiement-Docker%20%C2%B7%20on--premise-1d428a" alt="Déploiement Docker on-premise">
</p>

<p align="center">
  <a href="docs/INSTALLATION.md">Installer</a> &middot;
  <a href="docs/GUIDE-UTILISATEUR.md">Guide d'utilisation</a> &middot;
  <a href="CHANGELOG.md">Journal des changements</a> &middot;
  <a href="SPEC.md">Spécification</a> &middot;
  <a href="SECURITY.md">Sécurité</a>
</p>

---

**Kikan** (機器管理, *kiki-kanri*, « gestion des équipements ») est une application de
**suivi des actifs** (PC, smartphones...) par utilisateur et par entité, avec **remise, échange et
restitution de matériel signés et scellés** (sans papier), **gestion de tickets native** (support IT,
incidents de sécurité et **portail salarié**), gestion et **revue des accès applicatifs**, import de
l'existant, reporting, prévisions budgétaires, rappels et purge RGPD. Pour les petites structures, Kikan
couvre le suivi du parc et le support sans outil tiers ; il peut aussi se connecter à **GLPI** pour
compléter un inventaire technique existant ([voir ci-dessous](#kikan-et-glpi--complémentaires-pas-concurrents)).

Elle soutient plusieurs contrôles de l'ISO/IEC 27001:2022 :
A.5.9 (inventaire des actifs), A.5.10 (usage acceptable), A.5.11 (restitution des actifs),
A.5.18 (droits d'accès), A.6.8 (signalement des événements de sécurité) et A.5.24 à A.5.27
(gestion et suivi des incidents de sécurité).

> Remarque : un logiciel n'est pas « certifié ISO 27001 ». Kikan *facilite* la conformité du
> SMSI d'une organisation, il ne la remplace pas.

## Fonctionnalités

La dernière version publiée figure dans les [versions GitHub](https://github.com/GabrielFotoPoto/kikan-asset-tracker/releases) et dans le [CHANGELOG](CHANGELOG.md), qui détaille chaque mise à jour.

**Cycle de vie du matériel et des salariés**
- **Cycle de vie du salarié** : formulaire d'entrée (RH) avec le **matériel souhaité** à cocher (et la gamme à préciser), départ avec liste automatique du matériel à récupérer et rappels, passage en « sorti » une fois tout rendu.
- **Besoins de matériel** : souhaits exprimés par les RH (catégorie et **gamme**), préparés par l'informatique qui choisit le matériel exact, **soldés automatiquement par la remise** ; rappels avant les arrivées.
- **Remise signée** : accusé PDF (matériel + charte informatique annexée), **signature manuscrite sur tablette**, puis **scellement PAdES** (certificat de l'organisation, horodatage RFC 3161 optionnel). Document scellé : toute modification invalide la signature (PAdES) ; nom de fichier lisible et sans hasard (`AAAA_MM_JJ_NOM_PRENOM_ACR_NNN.pdf`).
- **Restitution signée** (A.5.11), avec la même signature, conduite par l'informatique ou les RH.
- **Renouvellement du matériel** d'un salarié en poste : l'informatique remet le nouveau matériel et récupère l'ancien **en une seule opération**, avec **un seul document signé et scellé** (« accusé d'échange »). Devenir de l'ancien matériel choisi à l'échange (rendu, retour en stock, à réformer), charte annexée au choix, lien conservé entre ancien et nouveau matériel. L'échéance de renouvellement n'est qu'un repère : l'informatique décide quand renouveler (avant ou après) et peut **reporter** une échéance avec un motif ; une page **Renouvellements** liste le matériel à renouveler, en retard ou à venir, avec son détenteur.
- **Accès applicatifs** (A.5.18) : catalogue d'applications, attribution par salarié avec précision de niveau.
- **Revue périodique des droits d'accès** : anomalies (accès d'un salarié sorti, application désactivée), rapport « qui a accès à quoi », campagnes de validation par les RH, clôture avec **rapport PDF scellé**, suivi des retraits : voir [docs/REVUE-ACCES.md](docs/REVUE-ACCES.md).

**Support, tickets et portail salarié**
- **Tickets natifs (IT)** : ouverture, qualification (nature, criticité), cycle de vie complet (`nouveau`, `en_cours`, `en_attente`, `resolu`, `ferme`, `annule`), contrôle de cohérence salarié / matériel, notes internes IT, recherche `Ctrl+K`, notifications e-mail sans texte libre, clôture automatique des tickets résolus, et API d'intégration `/api/v1/tickets*` (avec passerelle e-mail documentée dans [docs/TICKETS-EMAIL.md](docs/TICKETS-EMAIL.md)).
- **Événements et incidents de sécurité** (ISO 27001 A.6.8, A.5.24 à A.5.27) : signalement, escalade en incident, dossier d'investigation isolé réservé à l'informatique, suivi et rappel quotidien 72 h DPO/CNIL (RGPD art. 33), alerte e-mail immédiate.
- **Hameçonnage de masse** (non publié, milestone 0.14) : mails identiques d'une campagne regroupés dans un seul ticket (compteur, seuil et fenêtre réglables), plafonds de créations de tickets par expéditeur et par jeton (`429` avec `Retry-After`), anti-inondation des accusés et des alertes, suspicion de sécurité (hameçonnage ou vol) comptée dans « Sécurité à qualifier » avec badge, écartement confirmé et filtre « Suspicion » pour l'informatique : voir [docs/TICKETS.md](docs/TICKETS.md), [docs/TICKETS-EMAIL.md](docs/TICKETS-EMAIL.md) et le [guide d'utilisation](docs/GUIDE-UTILISATEUR.md).
- **Pièces jointes transversales** : liste blanche par octets magiques (PNG/JPEG/WEBP ré-encodés sans EXIF, PDF, TXT/LOG), quotas, profil de stockage indépendant (`KIKAN_ATTACHMENTS_BACKEND`) et quarantaine `A_PURGER/`.
- **Portail salarié (`demandeur`)** : 4e rôle strictement isolé (*Mes tickets*, *Mon matériel*), accessible par **comptes locaux** (provisionnement unitaire ou en lot), **SSO Microsoft 365 / Entra ID** (`Kikan.Demandeur`, invités B2B exclus) ou **Active Directory local (LDAP / LDAPS)** ([docs/AD-LDAP.md](docs/AD-LDAP.md)) ; coupure d'accès immédiate au départ, journalisation pseudonyme `dem-<id>`.
- **Correctifs de sécurité** (non publié) : tickets avec échéance, fiche du correctif et création depuis un avis CERT-FR (référence ou lien, aperçu, copie de l'avis, *Actualiser* sur accord). L'appel sortant est **désactivé par défaut** ; voir [docs/TICKETS.md](docs/TICKETS.md), section 18.
- **Statistiques et KPI tickets** : onglet `Tickets` dans *Statistiques* réservé à l'informatique (activité, backlog, MTTA/MTTR net, réouvertures, fiabilité du parc, pilotage sécurité), exports CSV et Excel sans PII, 3 chiffres globaux dans le rapport mensuel IT.

**Organisation et comptes**
- **Multi-entités / filiales** : salariés, matériel et applications rattachés à une entité ; comptes RH et lecture **cloisonnés par entité** (sous-entités comprises), comptes informatique globaux.
- **Authentification** : rôles informatique, RH, lecture et **demandeur** (portail salarié) ; connexion **Microsoft 365** (option, `Kikan.IT`, `Kikan.RH`, `Kikan.Demandeur`) avec comptes de secours ; **Active Directory local (LDAP / LDAPS)** pour le portail salarié ; **mot de passe oublié** par e-mail ; limitation des tentatives ; session en **cookie HttpOnly**.

**Reprise, échanges et intégrations**
- **Import CSV et Excel** de l'existant (entités, applications, salariés, matériel, affectations, accès), simulation, rapport par ligne, import « tout ou rien » et **annulation d'un import**.
- **Connecteur GLPI** (import sur sélection, export des salariés et du matériel avec numéros de série) et **API d'intégration par jetons** (`/api/v1` : matériel, salariés, tickets).
- **Stockage des PDF scellés et des pièces jointes** : volume local, partage **SMB**, **WebDAV**, **SharePoint Online** ou **DocuWare**, avec vérification d'empreinte et profil indépendant pour les pièces jointes (`KIKAN_ATTACHMENTS_BACKEND`).

**Pilotage et conformité**
- **Reporting** « qui détient quoi » à l'instant T, export **CSV, Excel et PDF** ; **statistiques** de parc (modèles, répartition, renouvellements à venir, mouvements), filtrables par entité et par période, exportables en CSV, Excel et PDF ; **prévisions de renouvellement** avec **budget estimé** (par mois, année, type et entité), à partir d'un coût de remplacement par type saisi dans le Paramétrage.
- **Rappels et rapport mensuel par e-mail** (renouvellements, départs, matériel non restitué, besoins, purge, revue des accès), selon le périmètre de chacun.
- **Rétention RGPD** : durée de conservation et délai de grace **réglables**, purge par l'informatique, quarantaine des PDF du partage avant suppression et liste pour la GED : voir [docs/RGPD.md](docs/RGPD.md).
- **Journal d'audit chaîné (HMAC-SHA-256)** de toutes les écritures et des refus d'accès, paginé et triable, vérifiable depuis l'interface, l'API `/v1` ou en ligne de commande (compatible avec la purge RGPD par points d'ancrage signés), avec **export SIEM syslog RFC 5424** facultatif (UDP, TCP, TLS), sans donnée personnelle superflue (une saisie de compte inconnu n'est pas conservée).
- **Sauvegarde chiffrée** nocturne (base, PDF scellés, certificat de scellement ; clé privée chiffrée conservée en secret hors archive) et restauration testée : voir [docs/SAUVEGARDE.md](docs/SAUVEGARDE.md).

**Pour démarrer et évaluer**
- **Jeu de données de démonstration** (`scripts/demo.sh`), **guides** d'[installation](docs/INSTALLATION.md) et d'[utilisation](docs/GUIDE-UTILISATEUR.md), scan de sécurité du code (`scripts/securite_scan.sh`) et intégration continue.

## Documentation

| Pour... | Lire |
|---|---|
| **installer** Kikan, le configurer, le sauvegarder et le mettre à jour | [Guide d'installation](docs/INSTALLATION.md) |
| **utiliser** Kikan (RH, informatique, lecture, demandeur) : arrivées, remises signées, départs, tickets, portail salarié, revue des accès, purge | [Guide d'utilisation](docs/GUIDE-UTILISATEUR.md) |
| **brancher un assistant IA local** : jeton assistant, droits au plus juste, confirmation humaine, traçabilité, RGPD | [Guide administrateur assistant IA](docs/GUIDE-ASSISTANT-IA.md) |
| comprendre la sécurité, le RGPD et la mise en production | [SECURITY.md](SECURITY.md), [RGPD](docs/RGPD.md), [modèle de registre des traitements](docs/modeles/registre-traitements-rgpd.md) |
| connaître l'état d'accessibilité (RGAA / WCAG), l'inventaire audité et le modèle de déclaration | [Accessibilité](docs/ACCESSIBILITE.md) |
| brancher Microsoft 365, Active Directory, GLPI, SharePoint, DocuWare, l'API, les tickets | [SSO](docs/SSO.md), [AD / LDAP](docs/AD-LDAP.md), [GLPI](docs/GLPI.md), [SharePoint](docs/SHAREPOINT.md), [DocuWare](docs/DOCUWARE.md), [API](docs/API.md), [Tickets](docs/TICKETS.md), [Passerelle e-mail](docs/TICKETS-EMAIL.md) |
| sauvegarder et restaurer | [Sauvegarde](docs/SAUVEGARDE.md) |

## Pile technique

- **Front** : React (Vite), servi par Nginx (reverse-proxy `/api`).
- **Back** : FastAPI (Python), SQLModel.
- **Base** : PostgreSQL.
- **Signature PDF** : pyHanko (PAdES) ; **génération PDF** : ReportLab.
- Déploiement **on-premise**, entièrement conteneurisé (`docker compose`).

## Démarrage rapide

Prérequis : Docker et Docker Compose.

```bash
cp .env.example .env        # puis renseigner POSTGRES_PASSWORD et KIKAN_SECRET_KEY
docker compose up --build
```

- Interface : **https://localhost:3443** (certificat auto-signé : avertissement du navigateur à accepter
  en local). Le port `http://localhost:3000` redirige vers HTTPS.
- API en direct (développement, machine locale uniquement) : http://localhost:8080
  (documentation interactive : http://localhost:8080/docs, masquée en production).

### Premier compte

Au premier démarrage, un compte **informatique** est créé (identifiant `admin` par défaut). Son mot de passe est
**aléatoire** : il est affiché une seule fois dans les journaux.

```bash
docker compose logs api | grep "COMPTE INITIAL"
```

Connectez-vous, puis changez-le depuis **Mon compte** et créez des comptes nominatifs. Vous pouvez aussi fixer
vous-même `KIKAN_ADMIN_USER` et `KIKAN_ADMIN_PASSWORD` dans `.env` avant le premier démarrage.

### Mot de passe perdu ou oublié

- **Libre-service (portail salarié seulement)** : l'écran de connexion propose « Mot de passe oublié ? » dès que le serveur e-mail est actif
  (Paramétrage > E-mails) et que `KIKAN_PUBLIC_URL` est renseignée. L'utilisateur reçoit, à l'adresse de son compte, un lien
  valable 30 minutes et à usage unique ; le nouveau mot de passe révoque ses sessions ouvertes. Le message affiché est le même
  que le compte existe ou non, et les demandes sont limitées. Les comptes informatique, RH et lecture ne reçoivent pas de lien.
- **Par un administrateur** : page Comptes > « Réinitialiser le mot de passe » (mot de passe provisoire affiché une fois). Gardez au moins deux comptes informatique locaux.
- **Plus aucun administrateur ne peut se connecter** : depuis le serveur,
  `docker compose exec api python -m app.reset_admin <identifiant> [--activer]` génère un mot de passe provisoire
  (changement imposé à la première connexion ; `--activer` réactive un compte désactivé).

> **Sécurité** : `KIKAN_SECRET_KEY` (clé de signature des sessions, 32 caractères minimum) et `POSTGRES_PASSWORD`
> sont à définir dans `.env`, qui ne doit jamais être commité. Avec `KIKAN_ENV=production`, l'application refuse
> de démarrer sans clé solide (c'est le mode par défaut si `KIKAN_ENV` est absent). Voir [SECURITY.md](SECURITY.md) pour la liste de contrôle de mise en production,
> les risques acceptés et les tests de sécurité.

### Proxies de confiance (`KIKAN_TRUSTED_PROXIES`)

Par défaut, l'API n'accepte l'en-tête `X-Real-IP` (pour l'audit, la limitation de débit par IP et les jetons liés à des adresses) que depuis le **seul conteneur `web`** de la pile (le nginx de Kikan, retrouvé par son nom dans le DNS de Docker), et uniquement si la valeur est une adresse IP valide. La variable `.env` `KIKAN_TRUSTED_PROXIES` permet de changer ce choix :

- **vide (défaut, recommandé)** : le conteneur `web` seul ; la machine hôte (port local de l'API) et les autres conteneurs ne peuvent plus choisir l'adresse vue par Kikan ;
- **`none`** : ignore toujours `X-Real-IP` (utilise uniquement l'adresse directe du pair) ;
- **liste** (séparée par des virgules) d'adresses, de réseaux CIDR ou de noms (ex. `web,192.168.1.10`) : n'accepte `X-Real-IP` que depuis ceux-là ;
- **`reseaux-prives`** : ancien défaut (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`), trop large, à ne garder que le temps d'une migration.

Une configuration trop large (réseau qui contient la passerelle Docker, ou plus large qu'un `/24`) est signalée dans les journaux de l'API au démarrage. **Attention** : si nginx n'est plus reconnu comme proxy (conteneur renommé, nginx sur une autre machine), toutes les requêtes sont vues avec l'adresse de nginx et la limite de tentatives par IP devient globale ; indiquez alors son nom ou son adresse exacte. Détails dans [docs/API.md](docs/API.md) (« Adresse du client ») et [SECURITY.md](SECURITY.md).

### Tablette de signature sur le réseau local

Par défaut l'interface n'est publiée que sur la machine locale. Pour l'ouvrir au réseau de l'organisation,
définir dans `.env` `KIKAN_BIND` (adresse IP du serveur) et `KIKAN_TLS_SAN` (ex. `DNS:kikan.exemple.local,IP:192.168.1.10`)
avant le premier démarrage, ou monter le certificat de l'organisation dans le volume `kikan_webcerts`.

## Jeu de données de démonstration

Pour montrer ou essayer Kikan sans saisir de données : `bash scripts/demo.sh charger` (environ 10 secondes) crée un groupe fictif, **Groupe Exemple** et ses
filiales (Exemple Nord, Exemple Sud, Exemple Est, Exemple Ouest, Exemple Services), 52 salariés, 77 matériels (PC et smartphones), 6 applications et leurs accès, **49 remises signées avec de vrais
PDF scellés**, des restitutions, des besoins ouverts, des départs à venir, du matériel non restitué, du matériel à renouveler, 3 salariés sortis à purger (page RGPD), **8 tickets fictifs** (dont un incident de sécurité avec pièce jointe) et un **compte portail salarié** (`DEMO-0001`).
L'import des entités est un lot que l'on retrouve sur la page Import.

- **Sécurité** : le chargement **refuse** si la base contient déjà autre chose que des données de démonstration (salariés, matériel ou entités réels). À utiliser
  sur une instance vide ou de test, jamais sur vos données. Tout est marqué `DEMO-` et fictif (adresses en `@exemple.test`).
- `bash scripts/demo.sh etat` compte les éléments de démonstration ; `bash scripts/demo.sh effacer` retire **tout ce que le jeu a créé et seulement cela**, PDF scellés compris.
- Pour viser une autre pile : `KIKAN_PREFIX=<nom> bash scripts/demo.sh charger` (par défaut `kikan` ; la pile de test de `tests/run_all.sh` est `kiktest`).
- Les identifiants de l'administrateur sont lus dans `.env` (`KIKAN_ADMIN_PASSWORD`) ou dans la variable d'environnement du même nom (utile si vous avez changé le mot de passe).

## Interface

![Écran Aujourd'hui et navigation en 5 espaces](docs/captures/interface-tableau-de-bord.png)

- **Navigation** : cinq espaces (Aujourd'hui, Parc, Personnes, Support en accès direct pour l'informatique, Administration repliée par défaut pour l'informatique), compteurs à côté des entrées qui demandent
  une action (besoins à traiter, renouvellements en retard, arrivées prévues, départs en cours, anomalies d'accès, tickets ouverts), pastille agrégée sur les espaces repliés et fil d'Ariane. Le repli est mémorisé par navigateur ; arriver sur une page d'un espace
  replié l'ouvre. Chaque tuile de l'écran Aujourd'hui mène à la liste déjà filtrée.
- **Palette de commande (Ctrl K, Cmd K sur Mac)** : pages, actions, matériel, salariés et tickets (pour le rôle `informatique`). **Tout est filtré par le serveur** (`POST /palette`, route interne) :
  seules les pages et actions permises au rôle sont envoyées, la recherche **respecte le périmètre d'entités du compte** et ne renvoie ni notes ni e-mails ; le terme cherché voyage dans le corps
  de la requête, jamais dans l'adresse. Champ en *combobox*, liste en *listbox*, nombre de résultats annoncé aux lecteurs d'écran.
- **Charte « Clarté »** : thème qui suit le réglage du système (choix possible dans *Mon compte*), barre latérale à sections et barre d'outils translucides avec repli opaque, raccourcis
  **Ctrl K**, **Ctrl Entrée** (valider) et **Échap** partout, lettres seules (J, K, E, R) seulement dans une liste qui a le focus et désactivables. Jetons, composants et règles d'usage :
  skill [`kikan-charte`](.claude/skills/kikan-charte/SKILL.md) ; contrastes des jetons vérifiés par un test (`frontend/src/contrastes.test.js`, WCAG 2.2 AA en clair et en sombre).

![Recherche globale](docs/captures/interface-recherche-globale.png)

- **Matériel** : recherche et filtres (statut, type, entité) **dans l'adresse** : copiez le lien pour retrouver la même vue. Liste navigable au clavier (Entrée ouvre
  l'**inspecteur** à côté de la liste), ajout et modification dans une **feuille**, statuts en libellés et identifiants en chasse fixe. `/materiel?asset=<id>` ouvre
  l'inspecteur de l'actif.

![Recherche et filtres du matériel](docs/captures/interface-materiel-filtres.png)
![Matériel en thème sombre, inspecteur fermé](docs/captures/parc-materiel-sombre.png)

- **Retours d'action** : notifications en bas à droite (succès annoncés poliment aux lecteurs d'écran et retirés au bout de 6 s, erreurs conservées jusqu'à leur
  fermeture) et fenêtre de confirmation à la place des boîtes du navigateur ; la purge RGPD demande de taper `PURGER`.

![Notification d'erreur](docs/captures/interface-notification-erreur.png)
![Fenêtre de confirmation](docs/captures/interface-confirmation.png)

- **Utilisateurs** : liste navigable au clavier ; Entrée ouvre la **fiche du salarié** à côté de la liste, ajout et modification dans une **feuille**, statuts en libellés
  et matricules en chasse fixe. La recherche (nom, prénom, matricule) se fait dans le navigateur : le nom cherché ne part jamais dans une adresse. Les comptes en lecture
  voient la fiche sans e-mail ni action. *Entités* et *Accès applicatifs* : ajout et modification en feuille ; *Revue des accès* : vues en contrôle segmenté.

![Fiche d'un salarié à côté de la liste](docs/captures/personnes-utilisateurs-inspecteur.png)

- **Thème** : clair, sombre ou système (menu latéral, mémorisé par navigateur). Les couleurs sont définies une seule fois avec `light-dark()` dans `frontend/src/styles.css`.

![Thème sombre](docs/captures/interface-theme-sombre.png)

- **Petits écrans** : barre du haut avec recherche et menu, tableaux défilants ; les listes du parc (matériel, besoins, renouvellements, prévisions), des personnes, du cycle de vie (remises, sorties, chartes, parcours), du support (tickets, portail salarié) et de l'administration (comptes, journal d'audit, imports, statistiques) passent en cartes. **Signature sur tablette** : toute page `/signer/...` passe en mode
  plein écran sans menu, avec de grandes zones tactiles.

![Matériel sur téléphone](docs/captures/interface-mobile.png)
![Signature en mode tablette](docs/captures/interface-signature-tablette.png)

- **Parcours « Nouvel arrivant »** : bouton **Parcours d'arrivée** de la fiche d'un salarié (prévu ou actif). Cinq étapes (fiche, besoins, préparation, remise signée, accès)
  en **frise verticale**, une phrase d'avancement, la prochaine action dans un encadré et un journal, **identiques pour les RH et l'informatique** (`GET /arrivee/{id}`) : les RH y voient
  l'avancement sans jamais voir le matériel choisi ni un numéro de série. Une remise créée directement, sans besoin saisi, rend les deux premières étapes sans objet.
  Le **parcours de départ** (`/depart/{id}`) suit la même présentation ; le constat de non-restitution et la clôture sans matériel s'y font dans une feuille.

![Parcours d'arrivée d'un salarié](docs/captures/interface-parcours-arrivee.png)
![Parcours de départ sur téléphone](docs/captures/cycle-parcours-depart-mobile.png)
![Sorties en thème sombre](docs/captures/cycle-sorties-sombre.png)
![Chartes informatiques](docs/captures/cycle-chartes.png)

- **Tickets et portail salarié** : création dans une **feuille** (*Nouveau ticket…*, *Ouvrir un ticket…* ; le lien *Signaler un problème* de *Mon matériel* l'ouvre, le matériel déjà choisi),
  liste parcourue au clavier (Entrée ouvre la fiche), fiche en deux colonnes (description et échanges ; informations, sécurité, pièces jointes), une seule action principale,
  note interne IT distinguée par un fond **et** une mention écrite, référence du ticket en chasse fixe.

![Fiche ticket en thème sombre](docs/captures/support-ticket-sombre.png)
![Portail salarié sur téléphone](docs/captures/support-portail-mobile.png)

- **Pilotage et administration** : *Paramétrage* présenté en **réglages** (sections à gauche, groupes à droite), *Comptes* avec un **inspecteur** à côté de la liste
  et le mot de passe provisoire montré une seule fois dans une feuille, *Statistiques* en chiffres clés et répartitions lisibles sans la barre (vue *Tickets* par un
  contrôle segmenté), *Journal d'audit* en cartes sur téléphone, avec un badge **Alerte** sur les refus. Aucun style en ligne ne reste dans ces écrans.

![Inspecteur d'un compte](docs/captures/pilotage-comptes-inspecteur.png)
![Statistiques en thème sombre](docs/captures/pilotage-statistiques-sombre.png)

- **Accessibilité** (audit automatisé axe-core WCAG 2.2 AA sur 128 écrans et états en thèmes clair et sombre, `0` violation ; déclaration RGAA honnête et limites non vérifiées dans [docs/ACCESSIBILITE.md](docs/ACCESSIBILITE.md)) : lien d'évitement, titre d'onglet propre à chaque écran, anneau de focus visible partout, zones tactiles de 44 px minimum sur écran tactile, contrastes mesurés, repères `<main>` partout, `aria-current`, `aria-expanded`, zones annoncées (`role="status"`, `role="alert"`), régions défilables accessibles au clavier et fenêtres natives `<dialog>` sans aucun style en ligne. Aucune dépendance ajoutée pour l'interface.

## Rôles

| Rôle | Droits |
|---|---|
| **informatique** | Tout : tickets, incidents de sécurité, matériel, remises, restitutions, signatures, entités, import, paramétrage, RGPD, comptes, journal d'audit. |
| **rh** | Cycle de vie des salariés (entrées, départs, **souhaits de matériel** à l'entrée, correction des besoins en demande de leur périmètre), restitutions, accès applicatifs. Pas d'accès aux tickets. Lecture du reste. |
| **lecture** | Consultation et export uniquement (hors module tickets). |

> **Notes libres du matériel** : seul le rôle `informatique` les lit ; pour `rh` et `lecture`, la liste, la fiche du matériel et le matériel détenu par un salarié arrivent sans le champ `notes` (filtré par le serveur). Voir [docs/RGPD.md](docs/RGPD.md#notes-libres-du-matériel).
> **Fiches salariés** : la liste `GET /users` n'envoie jamais la fiche complète : `informatique` et `rh` reçoivent les champs affichés (nom, prénom, matricule, entité, service, poste, statut, dates d'arrivée et de sortie), sans e-mail, acronyme ni champs techniques (l'informatique les voit à l'ouverture d'un salarié) ; `lecture` reçoit encore moins : nom, prénom, matricule, entité et statut, sans service, poste ni dates. La fiche d'un salarié (`GET /users/{id}`) est complète pour `informatique` et `rh` (formulaire de modification), réduite aux champs de sa liste pour `lecture`. Voir [docs/RGPD.md](docs/RGPD.md#fiches-salariés-minimisation-par-rôle).
| **demandeur** | Portail salarié uniquement : ses propres tickets (ouverture, commentaires publics, pièces jointes) et son matériel affecté en lecture seule. Refus par défaut sur le reste de l'API. |

> La connexion **Microsoft 365 (Entra ID)**, facultative, attribue le rôle à partir des **rôles d'application** Entra `Kikan.IT` (informatique), `Kikan.RH` (rh) et `Kikan.Demandeur` (portail salarié, ou option membres du tenant hors invités) ;
> voir la section « Connexion Microsoft 365 » et [docs/SSO.md](docs/SSO.md). Un **Active Directory local (LDAP / LDAPS)** peut également authentifier les salariés sur le portail `demandeur` ([docs/AD-LDAP.md](docs/AD-LDAP.md)). Le rôle *lecture* se crée dans la page Comptes.

## Tickets, sécurité et portail salarié

Kikan intègre une gestion de tickets native pour les équipes informatiques et leurs salariés : ouverture depuis l'interface IT, le **portail salarié** (`demandeur`) ou l'API `/api/v1/tickets*` (passerelle e-mail documentée dans [docs/TICKETS-EMAIL.md](docs/TICKETS-EMAIL.md)), lien contrôlé entre salarié et matériel détenu, **pièces jointes** sur profil de stockage dédié, escalade en **incident de sécurité** (dossier d'investigation isolé et suivi du délai 72 h DPO/CNIL), statistiques/KPI sans PII et purge RGPD dédiée. Spécification complète dans [docs/TICKETS.md](docs/TICKETS.md). Toutes les captures ci-dessous reposent exclusivement sur des données fictives (`@exemple.test`).

![Liste des tickets IT et section Support](docs/captures/tickets-liste.png)
![Fiche ticket IT avec dossier sécurité et pièces jointes](docs/captures/tickets-detail-securite.png)
![Onglet KPI Tickets dans Statistiques](docs/captures/tickets-statistiques.png)
![Portail salarié : Mes tickets](docs/captures/tickets-portail-demandeur.png)
![Portail salarié : Mon matériel](docs/captures/tickets-portail-materiel.png)

## Signature manuscrite

À la remise, l'informatique ouvre l'**écran de signature** (bouton « Signer » de la page Remises ; « Restituer et
signer » pour une sortie), pensé pour une tablette. L'écran affiche le récapitulatif (salarié, matériel, charte), le
nom du salarié **repris de sa fiche et non modifiable**, une case d'acceptation obligatoire et le cadre de signature.
La signature est insérée dans le PDF, avec le nom, la date et l'heure (UTC) et le compte qui conduit la remise
(témoin), puis le tout est scellé.

- L'image est traitée comme une donnée non fiable : PNG uniquement, taille et dimensions bornées, trace réel exigé
  (signature vide ou réduite à un point refusée), protection contre les images piégées, ré-encodage sans métadonnées.
- La signature n'est conservée **que dans le PDF scellé** (donc supprimée avec lui par la purge RGPD) ; la base ne
  garde que des empreintes, le nombre de traits et la durée du tracé comme éléments de preuve.
- Une remise ne se signe qu'une seule fois.
- Par défaut la signature manuscrite est **obligatoire**. `KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE=false` autorise une
  simple confirmation (méthode `confirmation`, moins probante).

## Chartes informatiques

La charte est un **fichier déposé par l'informatique** (page **Chartes**) : document **Word (.docx)**, **PDF** ou
**Markdown**. Elle est **globale** (toutes les entités) ou **propre à une entité** ; une entité sans charte propre
hérite de celle de son entité parente, puis de la charte globale. Pour la mettre à jour, il suffit de déposer le
nouveau fichier : l'ancienne version est **archivée et conservée** (jamais supprimée), les documents déjà signés ne
changent pas.

- À la création d'une remise, la charte applicable au salarié est **jointe d'office** (un autre choix ou « aucune
  charte » est possible). À la signature, le serveur relit la charte, contrôle son empreinte et l'**annexe au PDF
  avant le scellement** ; la version et l'empreinte sont enregistrées comme preuve. L'écran de signature affiche la
  charte page par page.
- Les fichiers sont conservés dans le stockage choisi (volume, SMB ou WebDAV), avec le fichier d'origine.
- Un fichier déposé est une donnée non fiable : il est reconstruit en PDF propre (sans JavaScript, lien, action ni
  annotation) et contrôlé par un second moteur. Le Markdown accepte titres, listes, **gras** et *italique*.
- Les documents Word sont convertis par un **service isolé** (`converter`, LibreOffice) sans accès à Internet. S'il
  est arrêté, le dépôt Word est refusé avec un message clair (PDF et Markdown restent possibles). Pour s'en passer :
  retirer le service `converter` de `docker-compose.yml` et vider `KIKAN_WORD_CONVERTER_URL`.
- Limites : `KIKAN_MAX_CHARTE_MB` (10 Mo), 60 pages. Le texte Markdown est rendu avec les polices standard du PDF
  (lettres accentuées courantes, pas les emojis).

## Connexion Microsoft 365 (option)

La connexion par Microsoft 365 (Entra ID) est **facultative** : tant qu'elle n'est pas activée, Kikan fonctionne en connexion
locale. Procédure complète dans [`docs/SSO.md`](docs/SSO.md).

- **Principe** : OpenID Connect (code d'autorisation avec PKCE) côté serveur, **un seul tenant**, MFA du tenant. Le rôle vient des
  **rôles d'application** Entra `Kikan.IT`, `Kikan.RH` et `Kikan.Demandeur` (noms modifiables, ou option membres du tenant hors invités B2B pour le portail salarié), attribués à vos groupes ; toute autre personne est refusée.
- **Comptes** : nominatifs, créés à la première connexion d'un membre autorisé (identifiant stable Entra, jamais l'e-mail), rôle
  **resynchronisé à chaque connexion**. Un compte local existant se lie explicitement (page Comptes), jamais par e-mail.
- **Configuration** : `.env` (`KIKAN_PUBLIC_URL`, `KIKAN_SSO_TENANT_ID`, `KIKAN_SSO_CLIENT_ID`, `KIKAN_SSO_CLIENT_SECRET`) ; le secret
  n'est jamais stocké en base ni affiché. Puis **Paramétrage, Authentification** : test de la configuration, test de connexion,
  réglages (mode de connexion par mot de passe, création automatique des comptes, MFA exigée, noms des rôles, durée de session) et activation.
- **Garde-fous** : l'activation exige un test de connexion réussi de l'administrateur qui l'active et au moins un **compte local de
  secours** (case « Secours » de la page Comptes). Désactiver le SSO rend aussitôt la connexion par mot de passe.
- **Session** : durée réglable de 30 minutes à 12 heures (toutes connexions). Retirer quelqu'un d'Entra n'interrompt pas sa session
  ouverte (limite documentée) ; désactiver son compte dans Kikan la coupe immédiatement.

## Connexion Active Directory local (LDAP / LDAPS, option)

Pour ouvrir le **portail salarié (`demandeur`)** sans Microsoft 365, Kikan propose un connecteur Active Directory sur site (procédure complète dans [docs/AD-LDAP.md](docs/AD-LDAP.md)) :

- **Périmètre strict** : la connexion LDAP ne donne jamais accès aux rôles `informatique`, `rh` ni `lecture` ; elle est réservée au portail `demandeur` (avec filtrage facultatif par groupe AD).
- **Sécurité** : **LDAPS ou StartTLS** obligatoire en production (LDAP en clair refusé), mot de passe du compte de liaison uniquement dans `.env` (`KIKAN_LDAP_BIND_PASSWORD`), liaison stable par identifiant externe (`external_uid`), réponses uniformes `401` et plancher de latence adaptatif.

## Comptes

La page **Comptes** (informatique) gère les comptes des équipes informatique, RH, lecture seule ainsi que les comptes **demandeur** (portail salarié). Les salariés peuvent disposer d'un compte portail (créé localement unitairement ou en lot, ou automatiquement via Microsoft 365 / Active Directory) ; la **signature d'une remise ou d'une restitution sur tablette** reste conduite par l'informatique ou les RH sans que le salarié ait besoin de se connecter. Comptes **nominatifs** : identifiant (3 à 64 caractères, minuscules,
chiffres et `. _ - @`, unique sans tenir compte de la casse, non modifiable), nom, e-mail, rôle.

- **Création et réinitialisation** : le serveur génère un **mot de passe provisoire** (`XXXX-XXXX-XXXX-XXXX`), affiché
  **une seule fois** à l'administrateur (jamais relu, jamais journalisé). La personne doit le remplacer à sa première
  connexion : tant que ce n'est pas fait, un écran dédié est seul accessible et le serveur refuse tout le reste.
- **Sessions révoquées aussitôt** quand le mot de passe change ou est réinitialisé, quand le rôle change ou que le compte
  est désactivé.
- **Désactiver, réactiver, changer le rôle** ; pas de suppression (les journaux d'audit citent l'identifiant). On ne peut
  ni désactiver son propre compte ni retirer le dernier compte informatique actif.
- La **dernière connexion** de chaque compte est affichée, pour repérer les comptes dormants.
- Le compte générique `admin` du premier démarrage se remplace par des comptes nominatifs, puis se désactive.

### Cloisonnement par entité

Les comptes **RH** et **lecture** sont **globaux** ou **limités à une ou plusieurs entités** (leurs sous-entités sont
incluses) ; les comptes **informatique** (administrateurs) voient toujours tout. Le filtrage est fait **côté serveur**
sur chaque lecture et chaque écriture : un élément hors périmètre est « introuvable » (404). Un nouveau compte RH ou
lecture n'a **aucun périmètre** tant qu'un administrateur n'en définit pas un. Les données sans entité ne sont visibles
que des comptes globaux ; les listes de types et de services et la charte globale restent communes, tandis que les suggestions
de marques et de modèles ne reprennent que le matériel du périmètre du compte.
Les pages d'administration (comptes, paramétrage, stockage, journal d'audit, RGPD, import) sont réservées à l'informatique.

![Création d'un compte avec choix du périmètre](docs/captures/comptes-perimetre-creation.png)

![Liste des comptes et de leurs périmètres](docs/captures/comptes-liste-perimetres.png)

![Un compte RH limité à une entité ne voit que ses salariés](docs/captures/rh-perimetre-limite.png)

![Compte sans périmètre : message explicatif](docs/captures/compte-sans-perimetre.png)

*Captures réalisées avec des données de démonstration fictives.*

## Revue des droits d'accès

Page **Revue des accès** : anomalies (accès actif d'un salarié sorti ou d'une application désactivée, affichées aussi sur le tableau de bord), rapport
« qui a accès à quoi » exportable (Excel, CSV), et **campagnes de revue** à la demande : l'informatique lance, les **RH décident dans leur périmètre**
(maintenir ou retirer), l'informatique clôture. À la clôture, les accès à retirer passent à « non » (historique conservé), un **rapport PDF scellé** est
enregistré et les retraits sont suivis jusqu'à leur confirmation dans l'application concernée. **Période de la revue périodique** réglable (1, 3, 6 ou
12 mois, 12 par défaut) : seule une revue complète repousse l'échéance. Rappel par e-mail (revue périodique à lancer, échéance, retraits en attente,
allongement de la période). Détail : [docs/REVUE-ACCES.md](docs/REVUE-ACCES.md).

## Besoins de matériel

Les **RH** expriment un **souhait** à l'arrivée d'un salarié, depuis le formulaire d'entrée : elles cochent une catégorie (par exemple
« PC portable avec pavé numérique », « Smartphone Apple ») et, si la catégorie en propose, précisent la **gamme** (Standard ou Haut de
gamme pour un PC ; Normal, Pro ou XL pour un smartphone Apple). Elles ne choisissent **pas** le matériel définitif : l'**informatique**
retient le matériel exact selon le stock, le prépare puis le remet. Sur la page **Besoins**, limitée à leur périmètre, les RH ajoutent un besoin
oublié, le corrigent ou l'annulent **tant qu'il est en demande** ; la prise en charge et le solde restent à l'informatique, et les RH ne voient
ni le compte informatique qui traite ni la remise.

- **Un besoin** : un salarié, une catégorie (liste du Paramétrage : les RH ne créent pas de catégories), une **gamme** facultative parmi celles
  de la catégorie, une quantité, des précisions courtes et une date souhaitée (par défaut, la date d'arrivée).
- **Gammes** : l'informatique les définit par catégorie (**Paramétrage, Catégories de besoin**, 10 au plus, séparées par des virgules) ;
  sans gamme définie, la catégorie n'en propose pas. Les catégories d'origine reçoivent des gammes par défaut, modifiables.
- **Quatre statuts** : `demande`, `en préparation`, `satisfait`, `annulé`, gérés par l'informatique (lecture seule pour le rôle lecture).
  **« Satisfait » ne s'obtient que par une remise** : à la création d'une remise, les besoins ouverts du salarié sont proposés (cochés
  d'office, gamme comprise) et soldés avec elle.
- **Cloisonnement** : une RH ne crée un souhait que pour un salarié de son périmètre.
- **Tableau de bord** : compteur « Besoins à traiter » (informatique et lecture, pas les RH). **E-mail** (Paramétrage, onglet E-mails) :
  rappel hebdomadaire à l'informatique pour les arrivées proches dont le besoin n'est pas traité (gamme indiquée).
- Un salarié qui a des besoins ne se supprime pas ; la purge RGPD les supprime avec lui. Les créations, changements de statut et
  soldes sont tracés dans le journal d'audit (jamais le texte des précisions).

![Une RH coche le matériel souhaité et précise la gamme](docs/captures/besoins-saisie-rh.png)

![L'informatique définit les gammes de chaque catégorie](docs/captures/besoins-gammes.png)

![L'informatique voit tous les besoins, avec la gamme, et les prend en charge](docs/captures/besoins-file-informatique.png)

![À la création d'une remise, les besoins ouverts sont proposés et soldés](docs/captures/besoins-remise-solde.png)

![Compteur du tableau de bord](docs/captures/besoins-tableau-de-bord.png)

## Intégrations : API d'import et GLPI

**Paramétrage, onglet Intégrations** (informatique). Tout est facultatif.

- **API d'intégration par jetons** (`/api/v1`, documentation : [docs/API.md](docs/API.md)) : un outil externe envoie du matériel,
  des salariés ou des tickets vers Kikan avec un **jeton** (affiché une seule fois, empreinte seule conservée, expiration obligatoire, droits et
  périmètre limités, débit limité). Idempotente, avec simulation (`?dry_run=1`) et lots ; **jamais de suppression, jamais d'écrasement**,
  les éléments déjà connus (même numéro de série, matricule ou e-mail) sont **liés** et non dupliqués. Contrat OpenAPI versionné,
  généré depuis le code et joint à chaque version : [docs/api/openapi-v1.json](docs/api/openapi-v1.json) (détail des champs et des droits) ;
  guide compact pour un assistant (LLM), une ligne par route, dix fois plus court : [docs/api/guide-llm-v1.md](docs/api/guide-llm-v1.md).
- **Connecteur GLPI** (documentation : [docs/GLPI.md](docs/GLPI.md)) : à la demande, Kikan **importe** ce qui existe dans GLPI après votre
  sélection (ordinateurs et téléphones avec leur **numéro de série**, utilisateurs) et **exporte** vers GLPI les salariés et leur
  matériel affecté avec les numéros de série (de quoi créer ensuite des tickets d'assistance). La source de vérité des salariés reste
  Kikan. Testé contre de vrais GLPI **10.0.28, 11.0.12 et 12.0.1** (API REST historique) ; jetons dans le `.env`, jamais affichés.

![Connecteur GLPI : réglages](docs/captures/glpi-reglages.png)

![Import : Kikan propose, vous choisissez](docs/captures/glpi-import.png)

![Export : salariés et matériel avec numéros de série](docs/captures/glpi-export.png)

### Kikan et GLPI : complémentaires, pas concurrents

Kikan **peut fonctionner seul** pour les petites structures grâce à sa **gestion de tickets native** (support IT, incidents de sécurité et portail salarié), ou **compléter GLPI** dans les organisations qui utilisent déjà GLPI pour l'inventaire technique par agent et leur support existant. Les deux outils se parlent par le connecteur ci-dessus.

| | Kikan | GLPI |
|---|---|---|
| **Cœur de métier** | Remise, échange et restitution **signés et scellés**, gestion de tickets et incidents de sécurité, revue des accès applicatifs, purge RGPD | Tickets d'assistance, inventaire technique, parc, licences et contrats |
| **Inventaire** | Saisi, importé (CSV, Excel, GLPI) ou envoyé par l'API ; tout type d'actif (liste de types paramétrable) | Inventaire automatique par agent, parc complet |
| **Preuve de remise** | Signature manuscrite sur tablette, PDF scellé, charte annexée, archivage dans votre GED | Pas de remise signée et scellée native à notre connaissance |
| **Public** | RH, informatique, lecture et **salariés (`demandeur`)** ; chaque RH voit son périmètre d'entités | Équipes informatique, support et demandeurs |
| **Tickets, supervision** | Tickets natifs, portail salarié et incidents de sécurité (ISO 27001 / 72 h DPO) ; pas de supervision réseau | Oui |

En pratique : Kikan tient le **qui détient quoi, avec preuve**, le support IT / sécurité, la relation RH et informatique, et la démarche de conformité (ISO 27001, RGPD) ; si GLPI est déjà en place pour l'inventaire par agent ou le support, le connecteur synchronise les salariés et leur matériel. La colonne GLPI décrit GLPI de base, hors plugins, d'après notre connaissance de l'outil.

![Jetons de l'API d'import](docs/captures/api-jetons.png)

## E-mails : rappels et rapport mensuel

Kikan peut envoyer des e-mails automatiques par **le serveur SMTP de votre entreprise** (aucun serveur de messagerie n'est
embarqué). Tout est facultatif et désactivé par défaut : **Paramétrage, onglet E-mails** (informatique).

- **Serveur** : nom, port, sécurité (aucune pour un relais interne, STARTTLS ou SSL), identifiant éventuel, adresse d'expédition.
  Le **mot de passe SMTP**, s'il en faut un, se règle par la variable `KIKAN_SMTP_PASSWORD` du fichier `.env` : il n'est
  jamais stocké en base ni affiché. Une **adresse de liste** (ex. `informatique@...`) peut s'ajouter aux comptes destinataires.
- **Rappels automatiques** (un récapitulatif par personne et par jour, à l'heure choisie) : renouvellements de matériel
  (informatique et liste), départs à venir avec du matériel encore détenu, matériel non restitué après la date de sortie,
  besoins de matériel non traités pour des arrivées proches (informatique et liste), et **rappel quotidien 72 h DPO** pour tout incident de sécurité avec violation potentielle non encore notifiée.
  Un rappel déjà envoyé n'est renvoyé qu'à l'échéance de relance. Une RH ne reçoit que les salariés de son périmètre.
- **Notifications de tickets** : vers **le salarié** (s'il a une adresse e-mail) lors de l'ouverture d'un ticket par l'informatique ou l'API `/api/v1`, d'une réponse publique de l'informatique (jamais pour une note interne) et du passage à résolu ; vers **l'informatique** lors d'une réponse d'un salarié (portail ou `/api/v1` : à l'assigné IT si actif avec e-mail, sinon à tous les comptes `informatique` actifs) et en alerte immédiate à tous les comptes `informatique` actifs lors d'un signalement ou d'une escalade en incident de sécurité (portail, IT ou `/api/v1`). Aucun titre ni texte libre n'est envoyé par e-mail (minimisation RGPD).
- **Rapport mensuel** : parc, remises et restitutions du mois, matériel non restitué, renouvellements et 3 indicateurs globaux de tickets ; envoyé à
  l'informatique et à la liste avec un lien vers les rapports (variable `KIKAN_PUBLIC_URL`). Une pièce jointe Excel ou PDF est
  possible mais désactivée par défaut, car rien de sensible ne doit circuler par e-mail sans nécessité.
- **Contrôles** : message de test, aperçu de ce qui serait envoyé, envoi immédiat des rappels ou du rapport, dernier résultat
  et dernière erreur. Les envois sont tracés dans le journal d'audit (jamais le contenu des messages).
- **Essayer sans risque** : `docker compose --profile mail-test up -d mailpit` lance un faux serveur de messagerie local
  (serveur `mailpit`, port `1025`, sécurité « aucune ») dont les messages se lisent sur http://127.0.0.1:8025 ; rien ne sort de
  la machine. Arrêt : `docker compose --profile mail-test rm -sf mailpit`.

![Paramétrage des e-mails](docs/captures/emails-reglages.png)

![Aperçu des envois : chaque destinataire ne reçoit que son périmètre](docs/captures/emails-apercu.png)

![Récapitulatif reçu (ici dans Mailpit)](docs/captures/emails-recapitulatif-recu.png)

## Modification et suppression

Les pages Entités, Utilisateurs, Matériel et Accès applicatifs (catalogue) offrent **Modifier…** (formulaire
pré-rempli dans une feuille) et **Supprimer…** (fenêtre de confirmation commune, focus de départ sur *Annuler*). Principe : **ce qui a une histoire ne se supprime pas, on le
désactive ou on l'archive** (traçabilité ISO 27001).

| Élément | Suppression autorisée si | Sinon |
|---|---|---|
| Entité | aucun salarié, actif, application, charte ni entité fille | la désactiver |
| Salarié (informatique seule) | aucune affectation, aucun accès, aucun besoin | statut « sorti » via la page Sorties ; effacement définitif par la purge RGPD |
| Actif | jamais remis | statut « réformé » |
| Application | aucun accès attribué | la désactiver |

Le refus indique précisément ce qui bloque (« utilisé par 3 salariés... »). Règles de cohérence : les statuts
« affecté » et « rendu » d'un actif viennent de la remise et de la restitution, jamais d'une saisie ; un salarié passe
« sorti » uniquement par le départ (restitution signée) et n'est pas réactivé ; renommer le code d'une entité met à
jour ses filiales ; les boucles de parenté, les codes, matricules, numéros de série et identifiants internes en double
sont refusés. Le journal d'audit conserve les **noms des champs modifiés**, jamais leurs valeurs.

## Saisie assistée du matériel

Dans le formulaire matériel, **Type, Marque et Modèle** (et **Service** sur la fiche salarié) proposent des suggestions pendant
la saisie : recherche partielle **insensible à la casse et aux accents** (« lenovo » trouve « Lénovo »), valeurs qui commencent
par la saisie d'abord, puis celles qui la contiennent, puis les plus utilisées, avec le nombre de matériels concernés.
Navigation au clavier (flèches, Entrée, Échap) et au doigt.

- Les **modèles sont filtrés par la marque choisie** ; si le type est renseigné, les modèles déjà vus avec ce type passent en premier
  (classement seulement, jamais un blocage).
- Une valeur **inédite** est acceptée et ajoutée au catalogue ; un rappel « Nouvelle marque » ou « Proche de Dell » s'affiche.
- **Graphie canonique** : à l'enregistrement (formulaire, API et import), une marque ou un modèle qui ne diffère d'une entrée
  existante que par la casse, les accents ou les espaces reprend la graphie la plus utilisée (la ponctuation reste significative :
  « T14 » et « T-14 » sont distincts). Les données déjà saisies ne sont pas modifiées : l'outil de fusion du Paramétrage sert à les nettoyer.

Le catalogue est déduit du matériel saisi (pas de table dédiée), donc toujours cohérent avec la fusion.

## Paramétrage

La page **Paramétrage** (informatique) regroupe :

- **Types d'actifs** et **services** : listes qui alimentent les menus du matériel et des fiches salariés (ajout,
  renommage, activation, suppression si inutilisé). Les listes sont **souples** : une valeur nouvelle saisie ou importée
  s'ajoute à la liste sans jamais bloquer, et une valeur qui ne diffère que par la casse ou les accents reprend la graphie
  de la liste (« telephonie » retrouve « Téléphonie »). L'unicité suit la même règle : ajouter ou renommer une entrée en
  « Telephonie » quand « Téléphonie » existe est refusé. Des doublons créés avant cette règle restent en place et
  modifiables (aucune migration) ; un doublon inutilisé se supprime depuis la liste.
  Renommer met à jour tout le matériel ou toutes les fiches concernés.
- **Coûts de remplacement** : montant estimé en euros par type de matériel, avec exception possible pour un modèle précis ; il chiffre le budget de la page **Prévisions**. Un coût suit le renommage de son type.
- **Marques et modèles** : outil de **fusion** des variantes (Dell, DELL, Dell Technologies) vers un nom unique, avec
  détection des variantes probables, aperçu du nombre de matériels touchés et confirmation. Opération atomique, tracée.
- **Accès applicatifs dans l'accusé de remise** (option) : case à cocher « Inclure les accès applicatifs » dans l'onglet
  Modèle de PDF (désactivée par défaut). L'accusé comporte alors une section **Accès applicatifs accordés** (accès accordés sur
  des applications actives, avec leur niveau), **figée au moment de la signature**, et la déclaration signée le mentionne.
  L'écran de signature affiche la même liste et en transmet l'empreinte : si les accès changent entre l'affichage et la
  signature, celle-ci est refusée (rechargement), de sorte que le salarié signe exactement ce qu'il a vu. Le nombre d'accès et
  l'empreinte de la liste sont enregistrés avec la signature. Sans effet sur la restitution.
- **Apparence** : **icône de l'application** (PNG ou JPEG, 300 Ko, ré-encodée par le serveur) affichée dans le menu, sur la page de connexion et comme icône d'onglet ; sans icône déposée, le **logo Kikan** s'affiche. Elle est servie sans connexion (page de connexion) : n'y mettez rien de confidentiel.
- **Modèle de PDF** : nom de l'organisation, **logo** (PNG ou JPEG, 300 Ko, 1000 x 400 px, ré-encodé par le serveur),
  mentions légales et pied de page, appliqués à l'accusé de remise, à l'accusé de restitution et au rapport PDF, avec un
  aperçu. Le modèle en vigueur est **figé dans chaque document signé** et son empreinte est enregistrée avec la
  signature : le modifier ne change aucun document existant.
- **État du scellement** (lecture seule) : certificat (sujet, validité, empreinte), autorité de temps, signature
  manuscrite obligatoire, stockage et limites. Ces réglages restent dans le déploiement (`.env`), car ils touchent à la
  valeur probante des documents. Le certificat auto-signé se remplace par un certificat d'AC avec sa chaîne, embarquée dans
  chaque PDF scellé (procédure dans [docs/INSTALLATION.md](docs/INSTALLATION.md), étape 8).

Les chartes, les applications, le stockage, la rétention RGPD et les comptes ont leur propre page.

## Import de l'existant

Page **Import** (informatique) : choix du type de fichier, aide colonne par colonne, **modèle CSV téléchargeable**
(aussi dans [`import-modeles/`](import-modeles/)), puis dépôt du fichier.

1. Le fichier est d'abord **simulé** : rien n'est écrit. Le rapport indique les lignes lues, à créer, ignorées et en
   erreur (avec le numéro de ligne et le problème), et le détail ligne par ligne.
2. Le bouton **Importer pour de bon** n'est actif que si la simulation est sans erreur (**tout ou rien**). L'import
   réel traite exactement le fichier simulé (contrôle par empreinte SHA-256).
3. Les erreurs se téléchargent en CSV pour corriger le fichier source.

L'import **ne fait que créer** : un élément déjà présent (même code d'entité, matricule, application ou accès) est
ignoré, ce qui permet de rejouer un fichier sans doublon. Format : UTF-8 avec ou sans BOM, ou Windows-1252 (les deux
enregistrements CSV d'Excel ; un fichier lu en Windows-1252 est signalé dans le rapport, un fichier qui n'est ni l'un ni l'autre est
refusé, jamais lu avec des caractères remplacés par « � »), séparateur `;` ou `,` (détectés), en-têtes reconnues **sans tenir compte des accents ni de la casse** (`Libellé`, `LIBELLE` et `libelle`
désignent la même colonne : les fichiers déjà préparés et les macros Excel restent importables si la graphie des en-têtes
change), dates `AAAA-MM-JJ`, booléens `oui/non`. Ordre conseillé : entités, applications, utilisateurs,
matériel, affectations, accès. Plafonds : `KIKAN_MAX_IMPORT_MB` (5 Mo), `KIKAN_MAX_IMPORT_ROWS` (20 000 lignes).
Chaque simulation et chaque import sont tracés dans le journal d'audit (type, compteurs, empreinte, sans contenu).
**Annuler un import** : chaque import réel est enregistré comme un lot (carte *Imports réalisés*, bouton *Annuler cet import*). L'annulation supprime
ce que l'import a créé, **tout ou rien**, et seulement si rien n'en dépend : salarié avec du matériel, des accès ou des besoins, actif remis, entité
utilisée par d'autres fiches, remise déjà signée ou restituée, élément lié à GLPI. Le refus indique ce qui bloque. Les actifs d'un import d'affectations
reprennent leur statut d'avant. Les imports de l'API et de GLPI ne sont pas concernés.

![Page Import : imports réalisés et bouton d'annulation](docs/captures/import-annulation.png)

*Capture réalisée avec des données de démonstration.*
**Excel (.xlsx)** : la page Import accepte aussi un classeur, avec le même parcours (simulation, tout ou rien,
empreinte). Première feuille visible, en-têtes en ligne 1, lignes vides ignorées (les numéros de ligne du rapport restent ceux
du classeur), dates Excel et nombres convertis (un matricule 1001 reste « 1001 »). Les formules ne sont jamais évaluées : on lit
la valeur enregistrée par Excel, et une formule sans valeur enregistrée est signalée en erreur. Des **modèles Excel** (listes
déroulantes, colonnes au format texte, feuille d'aide) sont téléchargeables, et le **rapport de détention** s'exporte en Excel
(en-têtes, filtre, dates typées, contenu toujours écrit comme du texte). Refusés : `.xls`, classeurs protégés par mot de passe,
macros, liens externes, archives piégées.

## Stockage des documents (PDF scellés)

Les remises et restitutions signées sont des PDF scellés, rangés **par année** (`AAAA/...`). Cinq emplacements
sont possibles (un seul actif à la fois), choisis dans `.env` avec `KIKAN_STORAGE_BACKEND` :

| Valeur | Emplacement | Variables principales |
|---|---|---|
| `local` (défaut) | volume Docker du serveur | aucune |
| `smb` | **lecteur réseau** Windows ou Samba (`\\serveur\partage`), SMB 3 chiffré, sans montage | `KIKAN_SMB_SERVER`, `KIKAN_SMB_SHARE`, `KIKAN_SMB_PATH`, `KIKAN_SMB_USER`, `KIKAN_SMB_PASSWORD`, `KIKAN_SMB_DOMAIN` |
| `webdav` | **partage de fichiers web** (HTTPS, WebDAV) | `KIKAN_WEBDAV_URL`, `KIKAN_WEBDAV_USER` et `KIKAN_WEBDAV_PASSWORD` (ou `KIKAN_WEBDAV_TOKEN`), `KIKAN_WEBDAV_CA_BUNDLE` |
| `sharepoint` | **SharePoint Online** (Microsoft Graph, permission `Sites.Selected` limitée à un site) : [docs/SHAREPOINT.md](docs/SHAREPOINT.md) | `KIKAN_SHAREPOINT_TENANT_ID`, `_CLIENT_ID`, `_CLIENT_SECRET`, `_SITE`, `_LIBRARY`, `_FOLDER` |
| `docuware` | **DocuWare** (armoire et champs d'index, compte de service) : [docs/DOCUWARE.md](docs/DOCUWARE.md) | `KIKAN_DOCUWARE_URL`, `_USER`, `_PASSWORD`, `_CABINET`, `_FIELDS` |

**SharePoint et DocuWare ne reçoivent que les PDF scellés** (remises et restitutions) ; les chartes restent dans le volume local de Kikan, et les **pièces jointes des tickets** utilisent un profil de stockage indépendant (`KIKAN_ATTACHMENTS_BACKEND`) : par défaut (`inherit`) elles suivent le moteur principal, sauf SharePoint ou DocuWare, auquel cas elles basculent en local (un moteur dédié SharePoint ou DocuWare reste toutefois utilisable s'il est configuré explicitement).
Ces deux moteurs sont testés contre de faux services (dépôt, relecture, gros fichiers, jeton expiré, panne) mais **pas encore sur un vrai
tenant** : le bouton *Tester la connexion* de la vue Stockage valide votre configuration en quelques secondes.

Fonctionnement, pensé pour ne jamais perdre une preuve :

- Le PDF est **toujours écrit d'abord en local**, puis déposé sur le partage, **relu et vérifié** (empreinte SHA-256).
  Le tampon local n'est purgé qu'après ce dépôt vérifié.
- Si le partage est **indisponible**, la signature (ou la clôture d'une revue d'accès) réussit quand même : le document reste en local et sera déposé
  plus tard, automatiquement au démarrage de l'API ou depuis la vue **Stockage** (« Reprendre les dépôts en attente »).
  **Un seul dépôt à la fois** (écran, démarrage ou action `/v1` validée, documents, pièces jointes et copie vers le stockage actif) : un second dépôt
  lancé pendant le premier ne part pas (message « un dépôt est déjà en cours » à l'écran, tour passé au démarrage).
- À chaque lecture, l'empreinte est comparée à celle enregistrée à la signature : un fichier **altéré sur le partage
  est détecté** (lecture refusée et alerte dans le journal d'audit).
- La vue **Stockage** de la page *Stockage et sauvegarde* (rôle informatique) affiche l'emplacement actif et ses réglages non secrets, le nombre de documents par
  emplacement, permet de tester la connexion, de reprendre les dépôts en attente et de **copier vers le stockage actif** les documents
  rangés ailleurs (simulation d'abord, empreinte vérifiée, rien n'est supprimé de l'ancien emplacement).

![SharePoint Online : réglages, documents et test de dépôt](docs/captures/stockage-sharepoint.png)

![DocuWare : armoire, champs d'index associés et test de dépôt](docs/captures/stockage-docuware.png)

*Captures réalisées avec de faux services de démonstration.*
- La purge RGPD range les PDF du partage dans le dossier `A_PURGER`, puis les supprime à l'issue du délai de grace (voir [docs/RGPD.md](docs/RGPD.md)).

Pour un WebDAV avec un certificat d'autorité interne, déposer le certificat (PEM) dans `./ca/` et définir
`KIKAN_WEBDAV_CA_BUNDLE=/ca/mon-autorite.pem`. L'HTTP simple est refusé par défaut, et la vérification du
certificat du serveur ne peut pas être désactivée. **Les redirections ne sont jamais suivies** (elles enverraient les identifiants du partage à un autre serveur) : l'adresse `KIKAN_WEBDAV_URL` doit être l'adresse finale, en `https://` et avec sa barre oblique finale si le serveur l'exige ; sinon l'erreur « redirigé (HTTP 30x), redirection non suivie » s'affiche.

Changer d'emplacement : les nouveaux documents vont vers l'emplacement actif ; les anciens restent lisibles tant que
les variables de leur emplacement d'origine sont conservées dans `.env`. Le passage de `local` vers `smb` ou `webdav`
est automatique (les documents locaux sont déposés au démarrage).
**Attention : ne supprimez ni ne déplacez jamais un partage tant que des documents y sont référencés** (la page
Stockage indique leur nombre par emplacement) : ils ne seraient plus lisibles.

Si le nom du serveur ou du partage est faux, l'opération est abandonnée au bout de `KIKAN_STORAGE_DEADLINE_SEC`
(30 s par défaut) avec un message explicite, et la signature reste possible (dépôt différé).

SharePoint et DocuWare : un partage WebDAV (par exemple SharePoint sur site) ou un lecteur réseau SMB fonctionnent
directement. Le dépôt par l'API de SharePoint Online et de DocuWare est géré : voir [docs/SHAREPOINT.md](docs/SHAREPOINT.md) et [docs/DOCUWARE.md](docs/DOCUWARE.md).
Alternative sans code : monter le partage sur le serveur Docker (volume `cifs`) et laisser `KIKAN_STORAGE_BACKEND=local`.

## Sauvegarde et restauration

Une sauvegarde **chiffrée** (outil `age`, clé publique : le serveur ne contient rien qui permette de déchiffrer) de la **base**, des
**PDF scellés locaux**, des **clés et du certificat de scellement**, du certificat HTTPS et du **`.env`**, vers un **partage réseau SMB**
ou un dossier. Planifiée **chaque nuit** ; rétention **30 jours, plus la première sauvegarde de chaque mois pendant 12 mois** ; chaque dépôt
est relu et comparé par empreinte. Mode d'emploi complet, planification Windows et Linux, reprise après sinistre et liste de contrôle
trimestrielle : [docs/SAUVEGARDE.md](docs/SAUVEGARDE.md).

```bash
docker compose --profile backup run --rm -v ./cles:/keys backup keygen --out /keys   # une fois : la clé PRIVÉE va hors du serveur
docker compose --profile backup run --rm backup backup                               # une sauvegarde (à planifier toutes les nuits)
scripts/restore.sh <archive> <cle-privee>   # ou scripts\restore.ps1 : restauration guidée, avec sauvegarde de sécurité et vérification
```

- La **restauration refuse d'écraser** sans confirmation, vérifie le manifeste (empreintes) **avant** de toucher à quoi que ce soit, puis
  **relit chaque PDF scellé** pour comparer son empreinte à celle enregistrée à la signature.
- La vue **Sauvegarde** de la page *Stockage et sauvegarde* (informatique) affiche la dernière sauvegarde ; le **tableau de bord alerte** si elle date de plus de
  36 h ou si la dernière tentative a échoué. Kikan ne déclenche rien lui-même.
- Testé de bout en bout (`python tests/backup_check.py`) : sauvegarde, restauration dans une instance vierge, mauvaise clé, archive
  altérée, PDF altéré ou manquant, rétention, partage Samba.
- Les documents rangés sur un stockage externe (SMB, WebDAV, SharePoint, DocuWare) relèvent de la sauvegarde de ces services.

![État de la sauvegarde](docs/captures/sauvegarde-etat.png)

![Alerte du tableau de bord quand la dernière tentative a échoué](docs/captures/sauvegarde-alerte.png)

## Migrations de la base de données

Le schéma est géré par **Alembic** (`backend/migrations/`). Au démarrage, l'API applique automatiquement les
migrations en attente. Une base créée avant Alembic est reprise sans toucher à ses données.

Après une modification de `backend/app/models.py`, générer la migration correspondante (le conteneur est en lecture
seule : on monte le dossier des migrations), relire le fichier créé, puis redémarrer :

```bash
docker compose run --rm --no-deps -v "$PWD/backend/migrations:/app/migrations" api alembic revision --autogenerate -m "description du changement"
docker compose up --build -d api
```

Vérifier qu'aucune dérive n'existe entre le modèle et la base : `docker compose exec api alembic check`
(« No new upgrade operations detected » attendu).

## Structure du projet

```
backend/              API FastAPI
  app/
    main.py           application, journal d'audit, planificateur des rappels
    models.py         modele de donnees (SQLModel)
    db.py             connexion et application des migrations au demarrage
    auth.py           authentification (cookie de session ou jeton), mots de passe, limitation des tentatives
    scope.py          cloisonnement par entite (portee des comptes)
    audit.py          journal d'audit
    rules.py          regles de modification et de suppression protegee
    signing.py        scellement PAdES
    pdfgen.py         generation des PDF
    pdf_template.py   modele de PDF (logo, mentions, pied de page)
    docname.py        nom des PDF scelles (AAAA_MM_JJ_NOM_PRENOM_ACR_NNN)
    signature_image.py  controle et traitement de la signature manuscrite
    charte.py         chartes deposees : validation, normalisation PDF, portees, annexe
    docx_convert.py   appel du service de conversion Word
    filestore.py      stockage des PDF scelles : local, SMB, WebDAV (+ storage_sharepoint.py, storage_docuware.py)
    purge.py          purge RGPD : quarantaine, suppression, liste pour la GED
    revue_acces.py    revue periodique des droits d'acces
    import_undo.py    lots d'import et annulation
    importer.py       lecture CSV (encodage, separateur) ; xlsx_io.py : classeurs Excel
    catalogs.py       listes souples (types d'actifs, services) ; asset_catalog.py : marques et modeles
    acces_remise.py   acces applicatifs dans l'accuse de remise
    mailer.py         envoi des e-mails ; reminders.py : rappels et rapport mensuel
    sso.py            connexion Microsoft 365 ; sso_policy.py : reglages et regles de connexion locale
    ldap_auth.py      connecteur Active Directory local (LDAP / LDAPS) pour le portail demandeur
    tickets.py        logique metier des tickets (numerotation, transitions, securite, cloture auto, purge RGPD)
    detentions.py     service partage de lecture du materiel actuellement detenu par un salarie
    attachments.py    pieces jointes des tickets (magic bytes, quotas, quarantaine et purge)
    parcours.py       parcours guide d'arrivee et de depart
    integration.py    moteur d'import/export des integrations ; apitoken.py : jetons de l'API ; glpi.py : connecteur GLPI
    netguard.py       protection SSRF sur les appels sortants ; appsettings.py : reglages en base ; theme.py : personnalisation
    reset_admin.py    commande de secours (mot de passe provisoire) ; audit_reprise.py : reprise de la purge du journal
    routers/          endpoints (entites, users, assets, assignments, lifecycle, besoins, revues, import_data, reports,
                      rgpd, stats, applications, user_apps, parametres, parcours, policies, auth, sso, ldap_admin,
                      tickets, portail, audit_log, mail_admin, storage_admin, backup_admin, integrations, glpi_admin,
                      api_v1, search, arrivee, apropos, branding, previsions, renouvellements)
backend/migrations/   migrations Alembic du schema
converter/            service isole de conversion Word vers PDF (LibreOffice, sans Internet)
frontend/             application React (Vite + Nginx, HTTPS)
backup/               outil de sauvegarde et de restauration chiffrees (age, SMB)
scripts/              restore.sh / restore.ps1, demo.sh (jeu de demonstration), securite_scan.sh (scan de securite)
import-modeles/       modeles CSV pour la reprise de l'existant
docs/                 guides et documentation par sujet ; docs/captures : illustrations
tests/                suites de test (securite, fonctionnel, scenarios), run_all.sh, hygiene_check.py
.github/              integration continue, CodeQL, publication des images, Dependabot, CODEOWNERS
.claude/skills/       skill de projet /kikan-securite
SPEC.md               cahier des charges detaille
SECURITY.md           modele de securite et liste de controle de production
docker-compose.yml    pile complete ; docker-compose.ghcr.yml : images publiees
```

## Feuille de route

Détail et origine de chaque point dans [SPEC.md](SPEC.md) (section 13). Le suivi lot par lot (statut, version de livraison,
PR, vérification, revues sécurité et RGPD) est dans le projet GitHub
[Kikan - feuille de route](https://github.com/users/GabrielFotoPoto/projects/1) ; les points restant à faire y sont des issues.

- **v0.1.x - combler les écarts avec le SPEC (prioritaire)** : signature manuscrite à l'écran (A1, **fait**), gestion des
  chartes d'usage (A2, **fait**), page d'import CSV (A3, **fait**), annulation d'un import (A3b, **fait**), modification et suppression dans l'interface (A4, **fait**), interface de
  paramétrage (A5, **fait**), gestion des comptes (A6, **fait**), accès applicatifs dans le document de remise (A7, **fait**), autocomplétion des
  modèles (A8, **fait**).
- **v0.2 - identité, intégrations, automatisation** : SSO Microsoft 365 / Entra ID (B1, **fait**, à valider sur votre tenant), comptes cloisonnés par
  entité (B2, **fait**), rappels par e-mail (B3, **fait**), rapport mensuel automatique (B4, **fait**), connecteur GLPI et API d'import (B5, **fait**), dépôt via l'API
  SharePoint Online et DocuWare (B6, **fait**), besoins matériels exprimés par les RH avec leur gamme (B7, **fait**), import et export Excel (B8, **fait**).
- **v0.3 - pilotage** : revue périodique des droits d'accès (C2, **fait**), statistiques exportables (C1, **fait**), prévision des
  renouvellements (C3, **fait**), renouvellement du matériel d'un salarié en poste par échange (C6, **fait**), étiquettes et QR codes (C4, **abandonné**), pièces jointes au matériel (C5, **abandonné**).
- **v0.4 - montée en échelle** : personnalisation de l'apparence (D5, **fait**), listes triables et paginées (D6, **fait**), journal d'audit
  paginé côté serveur (D7, **fait**), multi-organisations (D1), interface multilingue (D2), API publique (D3, **fait**), webhooks (D4, **fait** : socle, état à l'écran, envoi de test et exemple n8n ; essai avec un destinataire HTTPS réel et d'autres versions de n8n non fait).
- **Sécurité et exploitation, en continu** : révocation des sessions (E4, **fait**), intégration continue, Dependabot et images
  publiées (E5, **fait**), sauvegarde et restauration (E7, **fait**), intégrité des données (E9, **fait**), durcissement du journal et de la
  purge RGPD (E10, **fait**), MFA locale (E1), certificat de scellement reconnu et clé dans un coffre (E2 ; la chaîne de certification embarquée et la procédure de remplacement sont **faites**), journal d'audit chaîné (E3, **fait**),
  tests unitaires et d'interface (E6, **fait**), accessibilité (E8 ; thèmes clair et sombre, audit automatisé axe-core WCAG 2.2 AA bloquant sur 128 écrans et états et déclaration d'accessibilité sont **faits**, voir [docs/ACCESSIBILITE.md](docs/ACCESSIBILITE.md) ; l'audit manuel complet RGAA 4.1 et les essais avec lecteur d'écran ne sont **plus prévus** : décision du 2026-12-11, l'acquis est gardé et maintenu par les contrôles automatiques, sans démarche de conformité complète).
- **Parcours guidés** (SPEC §6.3bis) : parcours de départ guidé (lot 1, **fait**), matériel non restitué et clôture de départ sans matériel (lot 1bis, **fait**).
- **v0.9 - gestion de tickets native et portail salarié** (milestone `v0.9 - Tickets`, détail dans [docs/TICKETS.md](docs/TICKETS.md)) : socle tickets natif IT (G1, `#175`, **fait**), événements et escalade en incident de sécurité (G2, `#176`, **fait**), gestion transversale des pièces jointes et stockage dédié (G3, `#177`, **fait**), portail salarié `demandeur` et comptes locaux (G4a, `#178`, **fait**), extension SSO Entra ID pour les salariés (G4b, `#181`, **fait**), statistiques et KPI (G6, `#180`, **fait**), API d'intégration tickets et passerelle e-mail documentée (G7, `#182`, **fait**), connecteur Active Directory local LDAPS (G5, `#179`, **fait**). Chaque lot livre sa propre purge RGPD.

## Contributions IA

![Claude](https://img.shields.io/badge/Claude-orange) ![Mistral](https://img.shields.io/badge/Mistral-yellow) ![Gemini](https://img.shields.io/badge/Gemini-blue) ![ChatGPT / Codex](https://img.shields.io/badge/ChatGPT%20%2F%20Codex-green) ![Qwen](https://img.shields.io/badge/Qwen-purple) ![MiniMax](https://img.shields.io/badge/MiniMax-pink) ![DeepSeek](https://img.shields.io/badge/DeepSeek-blueviolet) ![IA-Locale](https://img.shields.io/badge/IA-Locale-lightgrey)

**Kikan est conçu et dirigé par son auteur.** Conception, architecture, cadrage de chaque lot et de ses critères, choix de sécurité et de RGPD, arbitrages, validation et fusion sont des décisions humaines. L'intelligence artificielle aide à développer, mais le plus important est ce que l'auteur a en tête : c'est lui qui décide de ce qui est construit et pourquoi.

L'auteur pilote pour cela plusieurs modèles, comme une équipe outillée où chacun a un rôle :

| Famille de modèles | Rôle dans le projet |
|---|---|
| **Claude** (Anthropic : Opus, Sonnet, Fable) | développement, tests, documentation, relecture |
| **Mistral** (Vibe) | développement, tests et interface (journal, paramétrage, webhooks, accessibilité), du 30 novembre au 4 décembre 2026 (bots Mistral retirés le 7 décembre 2026) |
| **Gemini** (Google) | développement, tests et documentation (code des lots, i18n, journal chaîné, guide assistant IA), relectures de code et second avis (Gemini-Neon) que l'auteur examine puis reprend ou écarte (par exemple l'issue n° 70) |
| **ChatGPT / Codex** | développement, tests et documentation (routes /v1, interface, activité des salariés, PDF accessible), relectures et second avis (ChatGPT-6-2 Sol/Astra, Codex Astra) |
| **Qwen** (Alibaba) | tests (tests de traduction i18n, PR n° 604) |
| **MiniMax** | développement, tests et documentation (webhooks : routes et écran, tests unitaires et e2e, exemple n8n ; tests i18n) |
| **DeepSeek** (4.1 Flash) | développement, tests et documentation (purge du journal d'audit planifiée et état, badges de la section Contributions IA) |
| **IA-Locale** (modèle Ollama local) | développement et tests (avertissement journalisé quand une variable d'environnement entière est ramenée à ses bornes) |

Tout est relu, et les fusions se font sous le contrôle de l'auteur (voir [AGENTS.md](AGENTS.md) et [docs/METHODE-DEV.md](docs/METHODE-DEV.md)). Chaque commit porte une ligne `Co-authored-by:` par IA qui y a contribué, avec le nom exact du modèle ; les adresses sont en liste fermée (Claude `noreply@anthropic.com`, Codex `noreply@openai.com`, Qwen Code `qwen-coder@alibabacloud.com`) ; toute autre IA utilise `<modele>@ia.invalid`, jamais une adresse `users.noreply.github.com`, inventée sur un vrai domaine ou privée. L'auteur du commit reste l'auteur humain. Les commits antérieurs à cette règle peuvent ne pas porter toutes ces mentions.

## Développement et intégration continue

- **Méthode et revue des PR** : consignes du projet dans [AGENTS.md](AGENTS.md) (importées par [CLAUDE.md](CLAUDE.md)), niveaux de risque `T0`/`T1`/`T2` et répartition des rôles dans [docs/METHODE-DEV.md](docs/METHODE-DEV.md), modèle de PR dans [.github/pull_request_template.md](.github/pull_request_template.md) et première passe mécanique locale ou CI par `python3 scripts/revue_mecanique.py --base origin/main` (testée par `python3 tests/revue_mecanique_check.py`).
- **Tests** : `bash tests/run_all.sh` rejoue toutes les suites dans une **pile de test séparée** (projet `kiktest`, jamais votre instance) ; `python tests/hygiene_check.py` vérifie les
  règles du dépôt. Toute route ajoutée à l'application doit être déclarée dans [docs/api/couverture-v1.yml](docs/api/couverture-v1.yml)
  (équivalent `/v1`, exclusion justifiée ou lot de couverture), sinon `tests/api_couverture_check.py` échoue : voir
  [docs/API.md](docs/API.md#couverture-des-routes-de-lapplication). Les **tests unitaires du backend** (fonctions pures, sans base ni réseau) sont dans
  `backend/tests/` et se lancent avec pytest : `cd backend && pip install -r requirements.txt -r requirements-dev.txt && python -m pytest`
  (`requirements-dev.txt` n'entre jamais dans l'image de production) ; `tests/run_all.sh` les rejoue dans un conteneur jetable tiré de l'image de
  l'API de test (`bash tests/run_all.sh pytest_backend` pour eux seuls). Les **tests navigateur** (Playwright, parcours principaux : connexion, parc,
  salariés et Postes, tickets, jetons d'intégration, scellement, droits, clavier et accessibilité) tournent sur une pile jetable à part : `bash tests/e2e/run_e2e.sh`
  (et `bash tests/e2e/run_e2e.sh --accessibilite` pour l'audit axe-core WCAG 2.2 AA en clair et sombre) ;
  `bash tests/e2e/run_e2e.sh --captures` régénère à la demande 108 des 110 captures de `docs/captures` sur le jeu de démonstration fictif (seules 2 vues externes restent manuelles),
  à relire avant toute copie (mode d'emploi : [tests/e2e/README.md](tests/e2e/README.md)). **GitHub Actions** les rejoue à chaque envoi et à chaque demande de fusion, avec l'audit des dépendances, la
  sauvegarde de bout en bout, la construction des images, **CodeQL**, la revue des dépendances et l'analyse de sécurité des workflows ; **Dependabot** propose les mises à jour chaque semaine.
- **Versions et images Docker prêtes à l'emploi** : une étiquette `vX.Y.Z` publie quatre images sur le GitHub Container Registry
  (`kikan-api`, `kikan-web`, `kikan-converter`, `kikan-backup`) et crée la version GitHub ; installation sans compilation avec
  `docker-compose.ghcr.yml`. Procédure, réglages GitHub recommandés : [docs/PUBLIER.md](docs/PUBLIER.md). Historique : [CHANGELOG.md](CHANGELOG.md).

## Licence

Ce projet est distribué sous licence **GNU General Public License v3.0** (voir [LICENSE](LICENSE)).

Copyright (C) 2026 Gabriel Chollet.

Ce programme est un logiciel libre : vous pouvez le redistribuer et/ou le modifier selon les
termes de la GPLv3. Il est distribué dans l'espoir qu'il sera utile, mais SANS AUCUNE GARANTIE.

### Logo et nom

Le **code** de Kikan est distribué sous GPL-3.0-or-later. Le **logo Kikan** (`docs/logo/`, `frontend/public/`) et le **nom « Kikan »** ne sont
**pas** couverts par cette licence : © 2026 Gabriel Chollet, tous droits réservés. Vous pouvez les utiliser, **sans modification**, pour désigner
ce projet (lien, article, présentation, installation et utilisation du logiciel tel quel). Toute version modifiée ou dérivée doit utiliser un autre
nom et un autre logo. Détail : [docs/logo/LICENCE.md](docs/logo/LICENCE.md).
