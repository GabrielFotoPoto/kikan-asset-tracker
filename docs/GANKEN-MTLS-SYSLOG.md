# Cadrage - envoi du journal d'audit Kikan vers Ganken en syslog TLS mutuel (mTLS)

Etat : proposition de cadrage, documentation seule (aucun code, aucune dependance, aucun changement de contrat).
Depot : `GabrielFotoPoto/kikan-asset-tracker`, base `main` au contrat `/v1` 1.46.1.
Cible : Ganken, SIEM open source de l'organisation, via un collecteur syslog RFC 5425 en TLS mutuel.
Lot T2 (securite, RGPD) : second avis independant avant fusion.

## 1. Etat actuel prouve

### 1.1 Configuration

- L'export est desactive par defaut (`KIKAN_SIEM_ACTIF=false`) et se configure uniquement par variables
  d'environnement, jamais par l'interface (`backend/app/siem.py:141-171`).
- Variables lues : `KIKAN_SIEM_ACTIF`, `KIKAN_SIEM_HOTE`, `KIKAN_SIEM_PORT`, `KIKAN_SIEM_PROTOCOLE`
  (`udp`, `tcp`, `tls`), `KIKAN_SIEM_CA_BUNDLE`, `KIKAN_SIEM_TIMEOUT_SEC`, `KIKAN_SIEM_QUEUE_MAX`,
  `KIKAN_SIEM_APP_NAME`, `KIKAN_SIEM_HOSTNAME` (`backend/app/siem.py:141-171`,
  `.env.example:245-256`, `docker-compose.yml:81-89`).
- La configuration est chargee une fois a la construction de l'expediteur
  (`backend/app/siem.py:318-320`), au demarrage de l'application (`backend/app/main.py:129`).
  Changer un fichier de certificat impose aujourd'hui un redemarrage.
- Une cible vide ou un protocole invalide desactive l'export avec un avertissement ; le port par defaut
  est 6514 en TLS et 514 en TCP/UDP (`backend/app/siem.py:146-160`).

### 1.2 Format des trames

- Trames syslog RFC 5424 UTF-8 formees par `formater_rfc5424` (`backend/app/siem.py:231-269`),
  facilite `authpriv` (10), severite 4 pour les alertes et 6 sinon, identifiant d'entreprise
  `kikan@32473`, horodatage UTC.
- Parametres structures emis : `id`, `seq`, `hash`, `actor`, `action`, `target`, `status`, `ip`,
  `confirme_par` (`backend/app/siem.py:240-256`). Le champ libre `detail` n'est jamais exporte
  (`backend/app/siem.py:80-92`, `docs/RGPD.md:69`).
- Echappement des parametres structures et nettoyage du message contre l'injection de trames et de CRLF
  (`backend/app/siem.py:118-126`).

### 1.3 Transport et TLS

- UDP : un datagramme par message (RFC 5426) ; TCP : comptage d'octets (RFC 6587) ; TLS : comptage
  d'octets sur TLS (RFC 5425) (`backend/app/siem.py:272-300`).
- Resolution DNS validee puis adresse epinglee par `netguard` (`backend/app/netguard.py:106-172`),
  soumise a `KIKAN_CONNECTEURS_RESEAU_PRIVE`.
- TLS actuel : `ssl.create_default_context(cafile=cfg.ca_bundle or None)`, TLS 1.2 minimum,
  `wrap_socket(..., server_hostname=cfg.hote)` (`backend/app/siem.py:288-296`). Le certificat serveur
  et le nom d'hote sont donc verifies (CA systeme ou `KIKAN_SIEM_CA_BUNDLE`).
- Aucun certificat client n'est charge : `ssl.SSLContext.load_cert_chain` n'est jamais appele dans
  `backend/app/siem.py`. Le TLS actuel est donc unilateral, pas mutuel.
- Une connexion TCP ou TLS est ouverte et fermee pour chaque trame
  (`backend/app/siem.py:286-300`, appel par trame `backend/app/siem.py:560-567`).

### 1.4 Declenchement et reprise

- Une entree d'audit n'est poussee vers l'export qu'apres le commit racine
  (`backend/app/audit_chaine.py:203-238`, `301`) : un rollback n'exporte rien.
- Un fil demon unique `kikan-siem` assure l'envoi ; l'ecriture d'audit et les requetes HTTP ne sont
  jamais bloquees par le SIEM (`backend/app/siem.py:342-347`, `414-435`, `617-659`).
- Source de verite : la table `audit_log`, pas une file memoire. Le curseur persistant
  `siem_derniere_seq` est dans la table `settings`, avec le marqueur `siem_curseur_initialise`
  (`backend/app/siem.py:63-66`, `199-228`). Un second marqueur `siem_exportateur` sert de bail non
  bloquant pour qu'un seul exportateur travaille a la fois (`backend/app/siem.py:349-412`).
- Lecture par lot court d'un prefixe contigu de `chaine_seq`, envoi hors transaction, avancement du
  curseur par comparaison et echange toutes les 10 trames ou chaque seconde environ
  (`backend/app/siem.py:473-576`). Apres une panne avant commit, la reprise peut donc renvoyer au plus
  le dernier lot non acquitte (environ 10 trames ou 1 seconde de debit), a dedoublonner par `seq` cote
  SIEM. La reprise apres echec attend de 30 a 60 secondes (`backend/app/siem.py:71-72`, `647-659`).
- Un rang manquant n'est jamais franchi en silence : attente, puis franchissement avec alerte apres
  60 secondes ou si le trou est couvert par une purge/ancrage connue (`backend/app/siem.py:578-615`).
  Un curseur supprime apres premiere initialisation donne une alerte explicite et une reprise a la
  tete (`backend/app/siem.py:199-228`). La premiere activation part de la tete sans alerte.
- La purge RGPD est gardee par le curseur : seules les entrees de rang inferieur ou egal au curseur
  sont purgees ; un curseur absent, illisible ou incoherent fait refuser la purge en 409
  (`backend/app/purge.py:116-142`, `271-286`, `docs/RGPD.md:69`).

### 1.5 Signal de vie

- Etat expose : `actif`, `protocole`, compteurs `envoyes`, `abandonnes`, `echecs`
  (`backend/app/siem.py:688-697`), integre au rapport d'integrite
  (`backend/app/audit_chaine.py:383`, `489`).
- Limites constatees : pas d'horodatage de dernier envoi reussi, pas de position du curseur ni de
  retard par rapport a la tete, pas de trame de battement de coeur, et le compteur `abandonnes` n'est
  jamais incremente (`backend/app/siem.py:325`, `695`). Les compteurs repartent a zero au redemarrage.
  Les echecs ne sont journalises qu'avec un type d'exception generique, plafonne a un message par
  minute (`backend/app/siem.py:647-657`).

### 1.6 Etat de la verification et du contrat de lecture

- Le seul test TLS reel utilise un serveur local a certificat auto-signe et ne verifie ni certificat
  client, ni rotation, ni revocation (`backend/tests/test_audit_chaine_siem.py:603-669`).
  Aucun essai contre un collecteur Ganken reel n'est trace (`SPEC.md:781`, `SECURITY.md:174`).
- La lecture incrementale `GET /v1/audit?apres_seq=N` existe (contrat 1.46.0/1.46.1,
  `backend/app/routers/api_v1.py:4045-4076`, `backend/app/routers/audit_log.py:101-109`) pour un
  rattrapage par tirage et un dedoublonnage sur `seq`. La lecture elle-meme est tracee et ne renvoie
  ni IP, ni `detail`, ni pseudonyme en clair (`CHANGELOG.md:9`).
- Cote Ganken, le cadrage du projet prevoit un relais par site recevant les sources en syslog TLS
  mutuel sur le port 6514, identite par source. Cet etat n'est pas verifie dans ce depot Kikan et
  reste une question a trancher avec le projet Ganken.

## 2. Options classees

### 2.1 Gains rapides (Kikan seul, sans nouvelle dependance)

1. **Certificat client TLS (mTLS RFC 5425)** : deux variables de chemin en lecture seule,
   `KIKAN_SIEM_CERT_CLIENT` et `KIKAN_SIEM_CLE_CLIENT` (noms a valider), chargees par
   `ctx.load_cert_chain(certfile, keyfile)` avant `wrap_socket`
   (`backend/app/siem.py:288-296`). Le controle serveur actuel (CA, TLS 1.2 minimum, SNI, nom
   d'hote) est conserve sans possibilite de le desactiver.
   - Refus par defaut : un seul des deux chemins renseigne, un fichier absent ou illisible desactive
     l'export avec un avertissement explicite, sans jamais emettre en clair ni en TLS unilateral.
     Aucun nom de fichier sensible ni contenu de cle dans les journaux.
   - Un certificat client absent, expire ou refuse par Ganken fait echouer la poignee de main : aucune
     trame n'est comptee comme envoyee, le curseur n'avance pas, la file persistante `audit_log`
     conserve les evenements et la purge reste gardee.
2. **Verification du nom serveur distinct de l'adresse** : variable facultative
   `KIKAN_SIEM_NOM_SERVEUR` (ou `KIKAN_SIEM_HOTE` porte deja le nom attendu). Le nom verifie reste
   toujours celui du certificat Ganken ; aucune option pour desactiver la verification n'est proposee.
   Recommande si Ganken est joignable par une adresse IP ou un nom interne different de son SAN.
3. **Rangement des certificats et des cles** :
   - CA de Ganken : fichier PEM public dans `./ca/`, monte en lecture seule sur `/ca` dans le
     conteneur (`docker-compose.yml:215-217`), pointe par `KIKAN_SIEM_CA_BUNDLE=/ca/siem-ca.pem`
     (deja prevu, `.env.example:252`). Les fichiers `*.pem` et `*.key` sont ignores par Git
     (`.gitignore:11-15`).
   - Certificat client et cle privee : Docker secrets en lecture seule sous `/run/secrets/`
     (`docker-compose.yml:363-367`), fichiers hotes dans `./secrets/` ignores par Git, comme la cle de
     scellement (`.env.example:117-125`). Seuls les chemins sont dans `.env` et
     `docker-compose.yml` ; jamais le contenu d'une cle dans Git, `.env`, un journal ou une entree
     d'audit. Cle privee sans phrase de passe uniquement si le secret est monte en lecture seule et
     lisible du seul compte du conteneur ; sinon phrase de passe dans un fichier secret distinct, sur
     le modele de la cle de scellement.
   - Rotation simple : remplacer les fichiers/secrets puis redemarrer le service ; documenter la
     procedure (emettre le nouveau certificat avant expiration, conserver l'ancien acceptable cote
     Ganken pendant la bascule, retirer ensuite).
4. **Signal de vie minimal** : ajouter a `etat()` l'horodatage UTC du dernier envoi reussi, le
   curseur courant et le retard (`tete - curseur`), ainsi qu'une categorie d'erreur non sensible
   (`certificat_absent`, `certificat_expire`, `certificat_refuse`, `serveur_non_reconnu`,
   `reseau`). Ces valeurs sont exposees dans le rapport d'integrite existant
   (`backend/app/audit_chaine.py:383`, `489`) et journalisees ; aucun hote, port, chemin de cle ni
   contenu de certificat n'y figure.

### 2.2 Moyen terme

1. **Rotation des certificats sans redemarrage** : recharger le couple certificat client/cle quand
   les fichiers montes changent (controle de date de modification avant chaque nouvelle connexion,
   sous verrou), avec remplacement atomique cote hote et recouvrement des deux certificats pendant
   la rotation. Une cle illisible ou disparue en cours de vie declenche une alerte et laisse la file
   s'accumuler sans perte.
2. **Revocation cote Ganken et diagnostic explicite** : Ganken verifie le certificat client a chaque
   connexion (liste de revocation ou autorite dediee) ; un client revoque recoit un refus de poignee
   de main, Kikan le classe `certificat_refuse`, ne perd rien et alerte. La procedure d'emission,
   d'enrolement et de revocation est ecrite cote Kikan (exploitation) et cote Ganken (PKI du relais).
3. **Reutilisation de connexion TLS** : ouvrir une connexion TLS par lot (ou persistante avec
   reconnexion) au lieu d'une poignee de main par trame
   (`backend/app/siem.py:286-300`, `560-567`). A 1000 trames/s, une poignee de main mTLS par trame
   est couteuse pour Kikan et pour le relais Ganken. La semantique au moins une fois et le curseur
   restent inchanges ; les criteres de tests doivent couvrir la coupure en milieu de lot.
4. **Signal de vie coté SIEM** : trame de battement de coeur periodique (ou alerte de silence cote
   Ganken) et alerte Kikan si le curseur n'a pas avance depuis N minutes alors que la tete est en
   avance. Le delai et le seuil sont a decider ; aucune nouvelle route n'est necessaire si le rapport
   d'integrite existant porte deja l'information.
5. **Rattrapage par tirage avec `GET /v1/audit?apres_seq`** : en complement du poussee syslog, un
   collecteur Ganken peut relire les rangs manquants avec un jeton `audit_lecture` (portee globale)
   et dedoublonner sur `seq`. A cadrer avec la limite connue : chaque lecture ajoute elle-meme une
   entree d'audit, donc le tirage doit etre borne ou suspende une fois la file rattrapee.

### 2.3 Gros chantiers

1. **Accuse de livraison applicatif (RELP sur TLS, RFC 3080/3081, port 2514) ou file de reprise
   Ganken** : RFC 5425 ne donne qu'un accuse de transport ; le curseur Kikan avance apres
   `sendall` accepte par la socket, pas apres acquittement du traitement par Ganken. Pour garantir
   « aucun evenement perdu apres acceptation serveur », il faut un protocole avec acquittement
   applicatif ou une file persistante cote Ganken avec reprise. Aucune bibliotheque n'est proposee
   ici : un choix de dependance eventuel (nom, licence, maintenance, audit) fera l'objet d'une
   demande separee.
2. **Enrolement et cycle de vie des certificats complets** : autorite de certification dediee,
   enrolement initial, duree de validite, renouvellement anticipe, revocation, inventaire et
   surveillance d'expiration. Ce chantier touche aussi Ganken et l'exploitation.
3. **Evolution de la minimisation (effet de la decision DPO)** : retrait ou troncature de l'adresse
   IP dans l'export syslog, ou conservation encadree. Tout changement du format impose de mettre a
   jour les tests, la documentation, le registre RGPD et le contrat de correlation Ganken.

### 2.4 Synthese du comportement en cas d'echec

| Situation | Comportement vise | Preuve attendue |
|---|---|---|
| Certificat client absent ou un seul des deux chemins renseigne | Export refuse au demarrage, avertissement, aucune trame | Journal + `etat()` inactif |
| Certificat client expire ou pas encore valide | Poignee de main TLS refusee, curseur inchange, file `audit_log` conservee, reprise avec attente croissante et alerte | Compteur d'echecs, curseur, aucune perte apres remplacement |
| Serveur non reconnu (CA inconnue ou nom d'hote hors SAN) | Connexion refusee, aucune trame envoyee, curseur inchange, alerte de categorie | Journal sans secret + curseur inchange |
| Client revoque cote Ganken | Refus d'authentification, curseur inchange, file conservee, alerte explicite | Journal + reprise apres nouveau certificat |
| Ganken injoignable ou lent | Ecriture d'audit non bloquee, reprise par curseur, doublons bornes au dernier lot non acquitte de 10 trames ou 1 seconde, dedoublonnage par `seq` | Test de coupure et de reprise |
| Rang manquant (purge ou anomalie) | Attente, puis franchissement avec alerte explicite seulement apres 60 secondes ou purge/ancrage connue | Test de trou et alerte |
| Purge RGPD alors que l'export est en retard | Purge refusee ou limitee au curseur, jamais de suppression d'une entree non exportee | Tests de garde existants |

## 3. Hors perimetre

- Aucun code ni test applicatif modifie dans ce lot : ce document est un cadrage.
- Aucune dependance nouvelle proposee ni ajoutee.
- Aucun changement de l'API Ganken, de l'installation du relais Ganken ou de sa politique de
  conservation ; ces points sont des questions ouvertes a trancher avec le projet Ganken.
- Aucune modification du contrat `/v1`, de l'interface web, du registre RGPD ou de `CHANGELOG.md`
  dans ce lot.
- Aucun outillage de creation, renouvellement ou revocation de PKI.
- Aucun essai contre un Ganken reel.

## 4. Criteres (GIVEN/WHEN/THEN)

Tous deviendront des tests du lot d'implementation (rouge avant, vert apres).

1. **C1 - mTLS nominal**
   GIVEN un export actif avec protocole `tls`, CA Ganken de confiance et couple certificat/cle client
   valide, WHEN une entree d'audit est validee, THEN une trame RFC 5424 part en TLS avec le certificat
   client presente, le certificat serveur Ganken et son nom sont verifies, le curseur avance apres
   envoi reussi et la trame contient `seq` et `hash` sans `detail`.

2. **C2 - Certificat client absent**
   GIVEN `KIKAN_SIEM_ACTIF=true` en TLS avec un seul des deux chemins client renseigne ou un fichier
   manquant, WHEN Kikan lit la configuration, THEN l'export est refuse avec un avertissement
   explicite, aucune connexion ni trame n'est emise et l'etat n'est pas actif.

3. **C3 - Certificat client expire**
   GIVEN un certificat client expire, WHEN l'envoi tente la poignee de main, THEN la connexion est
   refusee, aucune trame n'est comptee comme envoyee, le curseur reste inchange, l'erreur est classe
   `certificat_expire` sans contenu de cle, et les entrees restent dans `audit_log` sans etre purgees.

4. **C4 - Serveur non reconnu**
   GIVEN une autorite de certification absente de la CA de confiance ou un nom d'hote hors du SAN du
   certificat serveur, WHEN l'envoi tente la poignee de main, THEN la connexion est refusee, le
   curseur reste inchange et l'erreur est classee serveur non reconnu (sans confondre avec une cle
   client absente).

5. **C5 - Serveur injoignable ou coupure en cours de lot**
   GIVEN des entrees en attente et un serveur Ganken indisponible ou qui coupe la connexion au milieu
   d'un lot, WHEN l'export reprend, THEN l'ecriture d'audit n'est jamais bloquee, aucun rang n'est
   saute, le curseur n'avance qu'apres un envoi reussi et les doublons eventuels restent bornes au
   dernier lot non acquitte, dedoublonnes par `seq`.

6. **C6 - Rotation du certificat client**
   GIVEN un nouveau couple certificat/cle client depose a la place de l'ancien, WHEN l'export
   reconnecte, THEN le nouveau certificat est presente (sans redemarrage si l'option 2.2.1 est
   retenue, sinon apres redemarrage documente) et aucun evenement n'est perdu ni duplique au-dela de
   la politique de curseur existante.

7. **C7 - Revocation cote serveur**
   GIVEN un certificat client revoque par Ganken, WHEN la poignee de main a lieu, THEN elle echoue,
   le curseur reste inchange, la file est conservee, l'erreur est classee `certificat_refuse` et
   l'evenement est trace sans secret.

8. **C8 - Garde de purge**
   GIVEN un export actif avec des entrees non encore exportees et une purge RGPD demandee, WHEN la
   purge s'execute, THEN elle ne supprime aucune entree de rang superieur au curseur (refus ou limite
   existants) et l'etat le dit.

9. **C9 - Signal de vie exploitable**
   GIVEN un export actif dont le curseur est en retard sur la tete et aucun envoi reussi depuis le
   seuil convenu, WHEN l'etat est lu, THEN le rapport d'integrite expose le dernier envoi reussi, le
   retard et la categorie d'erreur sans hote, port, chemin de cle ni secret.

10. **C10 - Minimisation RGPD**
    GIVEN une entree d'audit contenant `detail` et une adresse IP, WHEN elle est exportee, THEN
    `detail` n'apparait jamais dans la trame et l'adresse IP suit exactement la decision DPO
    (conservee ou retiree), verifiee par un test explicite.

## 5. Alternatives ecartees

- **Relais syslog local (rsyslog ou syslog-ng) sur l'hote** : ajoute un composant a securiser,
  mettre a jour et surveiller, alors que Kikan a deja une file persistante rejouable par curseur.
- **UDP ou TCP en clair** : ni confidentialite ni authentification ; le cadrage Ganken ne tolere le
  clair que par exception sur le meme site avec confiance abaissee, ce qui n'est pas le cas vise.
- **Jeton ou mTLS applicatif hors syslog (HTTPS, agent Wazuh)** : sort du format RFC 5424 attendu
  par Ganken et impose un agent ou un protocole supplementaire.
- **RELP des le premier lot** : meilleur acquittement applicatif mais changement plus lourd et
  disponibilite cote relais Ganken non etablie ; garde comme gros chantier.
- **Cle privee dans `.env`, en base ou dans un volume lisible par tous** : expose le secret dans les
  sauvegardes, les journaux ou les processus ; les secrets Docker en lecture seule suffisent.
- **Desactiver la verification du certificat serveur ou du nom d'hote** : ouvre a l'usurpation de
  Ganken et a l'interception TLS ; refuse par principe.
- **S'appuyer uniquement sur le poussee syslog** : un trou ou une longue panne reste incertain ;
  `GET /v1/audit?apres_seq` est conserve comme rattrapage controle.
- **Nouvelle table file d'attente** : `audit_log` est deja la source de verite persistante et
  chainee ; une seconde file dupliquerait l'etat et compliquerait la garde de purge.
- **Certificat auto-signe cote Ganken sans CA verifiee** : ne permet pas une verification forte du
  serveur ni une revocation propre.

## 6. Les cinq questions RGPD

1. **Quelle donnee part vers Ganken ?** Pour chaque entree d'audit : `id`, horodatage, `actor`
   (compte ou identifiant de jeton), `action`, `target`, `status`, adresse IP, `confirme_par`, numero
   de rang `seq` et empreinte de chainage `hash`. Jamais `detail`, mot de passe, jeton ni corps de
   requete (`backend/app/siem.py:80-92`, `240-256`, `docs/RGPD.md:69`). L'adresse IP est une donnee
   personnelle et merite une decision DPO explicite (voir section 7).
2. **Pourquoi ?** Finalite de securite du traitement (article 32 du RGPD) : detective des acces et
   evenements de securite, correlation et conservation d'une preuve d'integrite cote SIEM. Le
   traitement est facultatif, desactive par defaut et reserve aux installations qui activent Ganken.
3. **Qui la voit ?** L'equipe informatique et securite de l'organisation qui exploite Ganken ;
   dans Kikan, la meme reponse d'integrite existante, aucune interface nouvelle. Les certificats et
   cles de client restent dans des secrets lisibles du seul service et ne sont jamais journalises.
4. **Combien de temps ?** Cote Kikan : conservation du journal d'audit (`retention_audit_mois`,
   reglable de 6 a 120 mois, illimitee par defaut) et purge gardee par le curseur. Cote Ganken : la
   duree de conservation des trames doit etre fixee par l'organisation et son DPO ; le registre
   existant le mentionne deja (`docs/modeles/registre-traitements-rgpd.md:153`). A trancher.
5. **Comment l'effacer ?** Cote Kikan : purge du journal d'audit existante, une fois le curseur
   rattrape, avec ancres signees ; les sauvegardes suivent leur propre expiration. Cote Ganken :
   procedure de purge ou d'anonymisation par source et par periode, a documenter dans le registre
   et a relier aux demandes d'exercice des droits. Un evenement deja recu par Ganken reste jusqu'a
   l'expiration de la conservation Ganken : ce point doit etre connu du DPO.

## 7. Questions qui demandent une decision de l'utilisateur

Chaque question attend une arbitration utilisateur (ou DPO pour celles marquees RGPD) ; la
recommandation n'est pas une decision.

1. **mTLS obligatoire ou TLS unilateral encore accepte pour Ganken ?**
   Recommandation : rendre le certificat client supporte et le configurer pour Ganken (qui exige le
   mTLS), tout en gardant le TLS unilateral existant pour les autres collecteurs deja configures.
   Un seul chemin client renseigne reste refuse, et Ganken refuse naturellement les clients sans
   certificat valide.
2. **Nom d'hote verifie et adresse de connexion differents ?**
   Recommandation : ajouter une variable facultative `KIKAN_SIEM_NOM_SERVEUR` pour que Ganken soit
   joignable par IP ou nom interne tout en verifiant le nom du certificat ; ne jamais desactiver la
   verification.
3. **Emplacement des cles et rotation a chaud ou redemarrage ?**
   Recommandation : Docker secrets en lecture seule pour le certificat client et la cle, CA publique
   dans `./ca` monte sur `/ca`. Livrer d'abord la rotation avec redemarrage documente (gain rapide),
   puis la rotation sans redemarrage en moyen terme si l'exploitation veut eviter toute coupure.
4. **Adresse IP dans l'export syslog (RGPD, decision DPO) ?**
   Recommandation : conserver l'adresse IP, necessaire aux investigations de securite (echecs de
   connexion, brute force, compromission), mais uniquement dans Ganken a acces restreint, avec une
   duree de conservation ecrite et une base legale Art. 32 documentee. Si le DPO refuse, retirer
   l'IP de l'export syslog (comme `GET /v1/audit`) et s'appuyer sur la lecture Kikan tracee.
5. **Duree de conservation et effacement cote Ganken ?**
   Recommandation : ecrire la duree (par exemple 12 mois pour l'archive, a valider selon la
   reglementation et les sauvegardes) dans le registre et la procedure d'effacement, et faire
   figurer la source Kikan dans la fiche de source Ganken.
6. **Gravite et perimetre de l'alerte de vie**
   Recommandation : exposer dernier envoi, retard et categorie d'erreur dans le rapport d'integrite
   existant, alerter apres un seuil a decider (par exemple 15 minutes de retard avec evenements en
   attente) et ne pas ajouter de nouvelle route dans un premier temps.
7. **Livraison : RFC 5425 seul avec rattrapage, ou RELP avec accuse ?**
   Recommandation : commencer par RFC 5425 mTLS avec le mecanisme de curseur existant et le
   rattrapage controle `GET /v1/audit?apres_seq` ; n'engager RELP que si le besoin d'accuse
   applicatif est confirme et que Ganken sait le recevoir.
8. **Gouvernance des certificats**
   Recommandation : autorite interne dediee, duree de validite a fixer avec l'exploitation (une annee
   est gerable sans automatisation, une duree plus courte exige un renouvellement automatise),
   inventaire des certificats et procedure de revocation ecrite.

## 8. Estimation

Estimations cote Kikan uniquement, hors travail Ganken et hors second avis T2.

| Lot | Contenu | Estimation |
|---|---|---|
| Gain rapide 1 | mTLS (certificat client, verification serveur/SNI), refus par defaut, secrets Docker, tests des cas C1 a C4 et C7, documentation | 2,5 a 3 jours |
| Gain rapide 2 | Signal de vie minimal (dernier envoi, retard, categorie d'erreur) et tests C8, C9, C10 | 1 jour |
| Moyen terme | Rotation sans redemarrage, reutilisation de connexion TLS, battement de coeur, tests de coupure en milieu de lot | 3 a 5 jours |
| Rattrapage Ganken | Cadrage et essai du tirage `apres_seq` avec jeton dedie, hors Kikan pour une part | 1 a 2 jours Kikan |
| Gros chantier | RELP avec accuse ou file persistante Ganken, enrolement et revocation complets, evolution RGPD de l'IP | 8 a 15 jours, selon perimetre Ganken |

Premier lot utilisable avec Ganken (mTLS + signal minimal) : environ 4 jours cote Kikan.

## 9. Dependances

Aucune dependance nouvelle n'est proposee : le mTLS, la verification du certificat serveur, le
chargement des fichiers et les tests TLS utilisent la bibliotheque standard Python (`ssl`, `socket`)
deja presente. Le seul point qui pourrait un jour demander une dependance est RELP (gros chantier) :
aucune bibliotheque n'est choisie ici, le choix (nom, licence, maintenance, audit) devra faire l'objet
d'une demande d'accord explicite avant tout ajout.
