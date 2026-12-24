# Cadrage - envoi du journal d'audit Kikan vers Ganken en syslog TLS mutuel (mTLS)

Version 2 du 18/12/2026 : decisions de l'utilisateur (section 7) et second avis T2 integres.
Etat : cadrage, documentation seule (aucun code applicatif, aucune dependance ajoutee, aucun changement de contrat).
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
- Defaut bloquant identifie au second avis et confirme dans le code : apres `wrap_socket`, le code fait
  `sendall(charge)` puis ferme sans lire d'alerte (`backend/app/siem.py:291-296`). En TLS 1.3, un
  serveur qui refuse le certificat client envoie son alerte apres la fin cote client ; `sendall`
  reussit, `close()` ne lit pas l'alerte, aucune erreur n'est levee, le curseur avance
  (`backend/app/siem.py:567-576`) et la purge peut supprimer des entrees jamais recues
  (`backend/app/purge.py:274-282`).
- Une connexion TCP ou TLS est ouverte et fermee pour chaque trame
  (`backend/app/siem.py:286-300`, appel par trame `backend/app/siem.py:560-567`).
- Aucune verification de revocation en ligne (CRL ou OCSP) n'est faite pour le certificat serveur :
  seule la chaine, la date de validite et le nom d'hote sont controles par le contexte TLS standard.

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
  SIEM. La reprise apres echec attend 30 s au premier echec, puis 60 s plafonne (doublement plafonne a
  60 s) (`backend/app/siem.py:71-72`, `647-659`).
- **Depuis le point 14 (voir 2.2, points 3 et 4)** : en mode TLS par lot (`KIKAN_SIEM_TLS_PAR_LOT=true`,
  eteint par defaut pour conserver le mode TLS historique sur les collecteurs existants), le curseur
  n'avance plus par 10 trames mais une fois le lot entier envoye et la fermeture `close_notify`
  verifiee ; les doublons apres une coupure peuvent donc atteindre un lot (100 trames, `LOT_MAX`).
  Par defaut (`KIKAN_SIEM_TLS_PAR_LOT=false`), UDP, TCP et TLS historique sont inchanges.
- Un rang manquant n'est jamais franchi en silence : attente, puis franchissement apres 60 secondes ou
  si le trou est couvert par une purge ancree et signee. Une trame de MSGID `trou-export` (cause, rangs,
  nombre d'entrees non envoyees, sans donnee personnelle) part d'abord vers le SIEM. Une entree dont la
  signature est fausse, ou qui ne suit pas la derniere entree exportee, arrete l'export jusqu'a une
  reprise du journal (`docs/INSTALLATION.md`, *Reprise de la purge du journal d'audit*). La position
  signee est gardee dans `settings` (`siem_point_exporte`) et fait foi sur le curseur.
  Un curseur supprime est repris de cette position ; si elle manque aussi, la perte est annoncee au SIEM.
  La premiere activation part de la tete sans alerte.
- La purge RGPD est gardee par le curseur : seules les entrees de rang inferieur ou egal au curseur
  sont purgees ; un curseur absent, illisible ou incoherent fait refuser la purge en 409
  (`backend/app/purge.py:116-142`, `271-286`, `docs/RGPD.md:69`).
- Limite identifiee au second avis : cette garde n'est active que si `siem.charger_config().actif` est
  vrai (`backend/app/purge.py:271-272`). Si l'export est demande actif mais que sa configuration est
  invalide (secret ou certificat manquant, configuration incomplete), `actif` devient faux, la purge
  n'est plus gardee et peut supprimer des entrees de rang superieur au curseur
  (`backend/app/purge.py:283-285`).

### 1.5 Signal de vie

- Etat expose : `actif`, `protocole`, compteurs `envoyes`, `abandonnes`, `echecs`
  (`backend/app/siem.py:688-697`), integre au rapport d'integrite
  (`backend/app/audit_chaine.py:383`, `489`).
- Limites constatees avant le lot Gain rapide 2 : pas d'horodatage de dernier envoi reussi, pas de position du curseur ni de
  retard par rapport a la tete, pas de trame de battement de coeur, et le compteur `abandonnes` n'est
  jamais incremente (`backend/app/siem.py:325`, `695`). Les compteurs repartent a zero au redemarrage.
  Les echecs ne sont journalises qu'avec un type d'exception generique, plafonne a un message par
  minute (`backend/app/siem.py:647-657`), sans classement par `SSLError.reason`.
- **Livre par le lot Gain rapide 2** : `etat()` expose `dernier_envoi_reussi` (horodatage UTC ISO 8601),
  `curseur`, `retard` (`tete - curseur`), `categorie_erreur` (non sensible), `alerte_retard` et
  `seuil_retard_sec` ; le seuil `KIKAN_SIEM_ALERTE_RETARD_SEC` est parametrable (0 a 86400 s, 900 par
  defaut). Ces valeurs sont reprises dans le rapport d'integrite existant (`GET /audit/integrite` et
  `GET /v1/audit/integrite`, contrat `/v1` 1.47.0) et journalisees sans hote, port, chemin ni secret.

### 1.6 Etat de la verification et du contrat de lecture

- Le seul test TLS reel utilise un serveur local a certificat auto-signe, sans exigence de certificat
  client, et ne verifie ni refus client en TLS 1.3, ni rotation, ni revocation
  (`backend/tests/test_audit_chaine_siem.py:603-669`). Aucun essai contre un collecteur Ganken reel
  n'est trace (`SPEC.md:781`, `SECURITY.md:174`).
- La lecture incrementale `GET /v1/audit?apres_seq=N` existe (contrat 1.46.0/1.46.1,
  `backend/app/routers/api_v1.py:4045-4076`, `backend/app/routers/audit_log.py:101-109`) pour un
  rattrapage par tirage et un dedoublonnage sur `seq`. La lecture elle-meme est tracee et ne renvoie
  ni IP, ni `detail`, ni pseudonyme en clair (`CHANGELOG.md:9`).
- Cote Ganken, le cadrage du projet prevoit un relais par site recevant les sources en syslog TLS
  mutuel sur le port 6514, identite par source. Cet etat n'est pas verifie dans ce depot Kikan ; les
  points d'integration a confirmer avec Ganken sont listes en section 7 apres les decisions.

## 2. Options classees

### 2.1 Gains rapides (Kikan seul, sans nouvelle dependance)

1. **Certificat client TLS (mTLS RFC 5425), drapeau mTLS obligatoire et controle serveur** :
   - deux variables de chemin en lecture seule, `KIKAN_SIEM_CERT_CLIENT` et
     `KIKAN_SIEM_CLE_CLIENT`, et un drapeau `KIKAN_SIEM_MTLS_OBLIGATOIRE`
     (defaut `false` pour ne pas casser les collecteurs TLS simple existants ; `true` recommande pour
     Ganken, coherent avec la decision 1).
   - En `tls`, si le drapeau est vrai et un chemin manque, ou si un seul des deux chemins est
     renseigne, l'export est refuse au demarrage avec un avertissement explicite, sans aucune
     connexion ni trame ; aucun TLS unilateral silencieux n'est possible quand Ganken est configure
     ainsi. Sans drapeau et sans chemin, le TLS simple existant reste disponible pour les autres
     collecteurs.
   - Le drapeau mTLS n'a de sens qu'en `tls` : `KIKAN_SIEM_MTLS_OBLIGATOIRE=true` avec
     `KIKAN_SIEM_PROTOCOLE=udp` ou `tcp` fait refuser la configuration au demarrage avec un
     avertissement explicite, sans aucune connexion ni trame (C3b).
   - Le contexte TLS (CA, certificat client, cle) est charge et valide une fois a la construction de
     l'expediteur, pas a chaque trame : le code actuel construit deja son contexte par trame
     (`backend/app/siem.py:289-291`) ; le lot doit le construire au demarrage, verifier
     l'appariement cle/certificat et refuser au demarrage un fichier absent, illisible, une cle non
     appariee ou un certificat invalide. Le contexte est reutilise pour chaque connexion.
   - Le controle serveur actuel est conserve sans possibilite de le desactiver : CA de confiance, TLS
     1.2 minimum, SNI et verification du nom d'hote (`backend/app/siem.py:289-291`). Le nom verifie
     peut differer de l'adresse de connexion via `KIKAN_SIEM_NOM_SERVEUR` facultatif.
   - Profil de certificat client exige : usage etendu `clientAuth`, usage `digitalSignature`, cle RSA
     d'au moins 2048 bits ou ECDSA P-256, signature SHA-256 ou mieux, duree de validite maximale d'un
     an recommandee (a parametrer par l'autorite), sujet ou CN stable servant d'identite de source
     dans la fiche de source Ganken. Autorite de certification interne dediee ou AC externe acceptee
     (decision 8) ; la CA de confiance vient de `KIKAN_SIEM_CA_BUNDLE` ou du dossier `/ca`.
   - Aucun nom de fichier sensible ni contenu de cle dans les journaux ; seuls les chemins sont dans
     `.env` et `docker-compose.yml`.
2. **Detection du refus de certificat client en TLS 1.3 (solution sans nouvelle dependance)** :
   - Apres `sendall`, lire de maniere bornee ce que le serveur renvoie avant de considerer la trame
     comme envoyee, afin de capter l'alerte post-handshake emise en TLS 1.3 quand le certificat
     client est refuse. La fenetre de lecture est bornee par une duree dediee et courte,
     `KIKAN_SIEM_FENETRE_ALERTE_MS` (entier de 10 a 1000 ms, defaut 50 ms), et non par
     `KIKAN_SIEM_TIMEOUT_SEC`, qui reste le delai de connexion et d'envoi. Choix du lot 1 : avec une
     connexion par trame et 50 ms par defaut, le debit est plafonne autour de 20 trames/s, tres
     au-dessus du debit habituel du journal d'audit, sans developper des maintenant la reutilisation
     de connexion par lot (2.2.3). Augmenter la valeur si le RTT vers Ganken depasse 50 ms, la
     baisser si le debit doit etre plus eleve ; le debit est verifie par C16. Une alerte lue leve une
     erreur classee par `SSLError.reason`
     (`CERTIFICATE_REQUIRED`, `CERTIFICATE_UNKNOWN`, `UNKNOWN_CA`, `BAD_CERTIFICATE`,
     `CERTIFICATE_EXPIRED`, `HANDSHAKE_FAILURE`, etc.). Une fermeture TCP (FIN ou RST) ou un
     `close_notify` sans alerte recu avant la fin de la fenetre est un echec (C9b). Si l'echeance
     expire sans alerte ni fermeture, la trame est tenue pour transmise selon le contrat au moins une
     fois.
   - En cas d'alerte, aucune trame n'est comptee comme envoyee, le curseur n'avance pas, la file
     persistante `audit_log` conserve les evenements et la purge reste gardee. Le test doit echouer
     avec le code actuel (C9).
   - Alternatives ecartees par defaut : plafonner TLS 1.2 maximum pour rendre le refus synchrone
     (perd TLS 1.3 et depend du serveur) et RELP (nouvelle dependance soumise a l'accord explicite de
     l'utilisateur, non retenue d'office).
3. **Rangement des certificats et des cles, rotation et revocation** :
   - CA de Ganken (ou AC externe) : fichier PEM public dans `./ca/`, monte en lecture seule sur `/ca`
     dans le conteneur (`docker-compose.yml:215-217`), pointe par
     `KIKAN_SIEM_CA_BUNDLE=/ca/siem-ca.pem` (deja prevu, `.env.example:252`). Les fichiers `*.pem` et
     `*.key` sont ignores par Git (`.gitignore:11-15`).
   - Certificat client et cle privee : Docker secrets en lecture seule sous `/run/secrets/`
     (`kikan-siem-client.pem` et `kikan-siem-client.key`), montes par l'exploitant (par exemple via une
     surcharge Compose dediee ; `docker-compose.yml` ne les rend pas obligatoires tant que l'export est
     desactive), fichiers hotes dans `./secrets/` ignores par Git, comme la cle de scellement
     (`.env.example:117-125`). Les variables `KIKAN_SIEM_CERT_CLIENT` et `KIKAN_SIEM_CLE_CLIENT`
     designent ces deux chemins dans `.env` ; seuls les chemins figurent dans `.env` et la surcharge ;
     jamais le contenu d'une cle dans Git, `.env`, un journal ou une entree
     d'audit. La cle privee est sans phrase de passe, fournie par un secret Docker monte en lecture
     seule pour le seul conteneur, comme les autres secrets ; la phrase de passe est ecartee pour le
     lot 1 (section 5).
   - Rotation dans le premier lot : remplacer les secrets hotes puis recreer le conteneur (les
     secrets Docker sont immuables par service : mise a jour du secret et `up -d --force-recreate`,
     ou remplacement des fichiers et redemarrage) ; conserver l'ancien certificat acceptable cote
     Ganken pendant la bascule, retirer ensuite. Un secret Docker monte en fichier unique garde
     l'ancien inode dans le conteneur : ce mecanisme ne permet pas une rotation a chaud, contrairement
     a un dossier monte (voir 2.2.1).
   - Revocation du certificat client : verifiee cote Ganken (CRL, OCSP ou autorite dediee) ; un client
     revoque recoit un refus de poignee de main ou une alerte TLS lue par la solution du point 2,
     classe `certificat_refuse`, sans perte ni avancement du curseur.
   - Revocation du certificat serveur : le controle standard verifie chaine, validite et nom, pas de
     CRL/OCSP en ligne ; elle repose sur des certificats serveur de courte duree et le remplacement
     de la CA ou du bundle de confiance. Une verification CRL/OCSP est ecartee (non fournie par
     `ssl` par defaut sans mecanisme supplementaire, et une reponse en ligne peut bloquer l'envoi) ;
     elle pourra etre etudiee separement si Ganken l'exige.
4. **Signal de vie minimal parametrable** : ajouter a `etat()` l'horodatage UTC du dernier envoi
   reussi, le curseur courant, le retard (`tete - curseur`), ainsi qu'une categorie d'erreur non
   sensible (`certificat_absent`, `cle_non_appariee`, `certificat_client_expire`,
   `certificat_refuse`, `ac_inconnue`, `nom_serveur_invalide`, `certificat_serveur_expire`,
   `reseau`, `autre`, puis `fermeture_prematuree` et `fermeture_non_confirmee`). Ces valeurs sont exposees dans le rapport d'integrite existant
   (`backend/app/audit_chaine.py:383`, `489`) et journalisees ; aucun hote, port, chemin de cle ni
   contenu de certificat n'y figure. Le seuil d'alerte `KIKAN_SIEM_ALERTE_RETARD_SEC` est
   parametrable, avec 900 secondes (15 minutes) par defaut (decision 6).
5. **Garde de purge independante de l'etat runtime de l'export** : faire appliquer la garde des que
   l'export est demande actif (`KIKAN_SIEM_ACTIF=true`), meme si une configuration invalide rend
   l'expediteur inactif (`actif=false`). Dans ce cas, la purge est refusee en 409 avec le motif
   `garde_syslog` (`backend/app/purge.py:116-142`) et rien n'est supprime ; sinon la purge reste
   limitee au curseur comme aujourd'hui (`backend/app/purge.py:271-286`). La decision doit etre
   independante du seul `actif` pour eviter qu'un secret manquant ouvre la purge.

### 2.2 Moyen terme

1. **Rotation des certificats sans redemarrage** : un secret Docker monte en fichier unique ne voit
   pas un fichier remplace cote hote (ancien inode conserve dans le conteneur). Une rotation a chaud
   exige un dossier monte en lecture seule (par exemple un bind mount de dossier dedie) dont Kikan
   detecterait le changement avant une nouvelle connexion, ou un mecanisme d'orchestration ; ce
   mecanisme n'est pas verifie et reste hors du premier lot. Une cle illisible ou disparue en cours
   de vie declenche une alerte et laisse la file s'accumuler sans perte.
2. **Revocation complete et diagnostic explicite** : procedures d'emission, d'enrolement et de
   revocation ecrites cote Kikan (exploitation) et cote Ganken (PKI du relais) ; le controle de
   revocation du certificat serveur (CRL/OCSP) suivant la politique de l'organisation est etudie
   avec Ganken si les certificats serveur ne sont pas de courte duree.
3. **Reutilisation de connexion TLS** : ouvrir une connexion TLS par lot (ou persistante avec
   reconnexion) au lieu d'une poignee de main par trame
   (`backend/app/siem.py:286-300`, `560-567`). A 1000 trames/s, une poignee de main mTLS par trame
   est couteuse pour Kikan et pour le relais Ganken. La lecture bornee apres `sendall` (2.1.2) devient
   moins penalisante par lot, et la semantique au moins une fois et le curseur restent inchanges ; les
   tests doivent couvrir la coupure en milieu de lot.
   - **Livre (point 14)** : reglage opt-in `KIKAN_SIEM_TLS_PAR_LOT` (defaut `false` : le mode TLS
     historique a une connexion par trame sans attente de `close_notify` est conserve par defaut pour
     ne pas bloquer les collecteurs existants qui gardent la connexion ouverte). Quand
     `KIKAN_SIEM_TLS_PAR_LOT=true` est active pour un collecteur valide : une connexion TLS par lot
     (100 entrees au plus, ordre de `seq` garde). La fenetre d'alerte est lue apres la poignee de
     main, avant toute trame (aucune trame ne part si le refus du certificat client arrive dans
     cette fenetre), puis apres la derniere trame. La connexion est ensuite close en ordre (RFC 5425
     section 4.4) : `close_notify`, puis attente du `close_notify` cote collecteur pendant
     `KIKAN_SIEM_TIMEOUT_SEC`. Une fin TCP sans `close_notify` (`SSLEOFError`), un reset ou un delai
     depasse (`fermeture_non_confirmee`) est un echec (jamais valide), et un arret demande pendant la
     fermeture empeche l'avancement du curseur et la prise en compte du succes. Le curseur n'avance
     qu'apres cela : une coupure, une alerte, un collecteur qui ferme sans `close_notify` ou ne
     repond pas, un arret ou la perte du bail renvoie tout le lot (doublons possibles, 100 au plus, a
     dedoublonner par `seq`). Apres un lot entame et non abouti, les lots sont reduits de moitie
     (taille doublee apres 10 succes, seuil double apres chaque agrandissement rate, pleine une fois
     la file vide), pour qu'un relais qui limite le nombre de messages par connexion ne bloque pas
     l'export ; un echec de connexion avant la premiere trame ne reduit pas la taille du lot.
     **Limites** : ce n'est pas un accuse applicatif (2.3.1) ; **meme un `close_notify` recu ne
     prouve pas la reception complete ni l'enregistrement du lot par le collecteur** (un collecteur
     qui ferme spontanement pendant `unwrap()` ou qui perd ensuite des trames deja lues reste
     possible). La garantie porte uniquement sur les coupures detectees (EOF sans `close_notify`,
     reset, alerte TLS, delai depasse), sans promettre plus ; un collecteur qui ne repond pas au
     `close_notify` bloque l'export en mode par lot (`fermeture_non_confirmee`, alerte de retard et
     attente de reprise borneee).
4. **Signal de vie coté SIEM** : trame de battement de coeur periodique (ou alerte de silence cote
   Ganken) et alerte Kikan si le curseur n'a pas avance depuis le seuil parametrable et que la tete
   est en avance. Le delai est parametrable (decision 6) ; aucune nouvelle route n'est necessaire si
   le rapport d'integrite existant porte deja l'information.
   - **Livre (point 14)** : sans evenement a envoyer, Kikan emet toutes les
     `KIKAN_SIEM_SIGNAL_VIE_SEC` secondes (300 par defaut, 0 = desactive, 86400 au plus) la trame
     `<86>1 <horodatage UTC> <hote> <application> <pid> signal-vie [kikan@32473 intervalle="300"
     curseur="N"] signal de vie`. Elle se reconnait a son MSGID `signal-vie` (trait d'union), ne
     porte ni `seq`, ni acteur, ni cible, ni adresse IP, et ne compte pas comme un envoi reussi :
     l'alerte de retard de Kikan reste inchangee. Cote SIEM (hors de ce depot) : alerter si aucune
     trame de la source n'arrive pendant deux intervalles.
5. **Rattrapage par tirage avec `GET /v1/audit?apres_seq`** : en complement de l'envoi syslog, un
   collecteur Ganken peut relire les rangs manquants. Le droit `audit_lecture` est global (portee
   complete du journal) : privilege large a justifier, avec un jeton dedie, stocke en secret, limite
   au collecteur, trace et renouvele regulierement, ou a restreindre par portee si le contrat le permet.
   A cadrer avec la limite connue : chaque lecture ajoute elle-meme une entree d'audit, donc le
   tirage doit etre borne ou suspende une fois la file rattrapee.

### 2.3 Gros chantiers

1. **Accuse de livraison applicatif (RELP sur TLS, RFC 3080/3081, port 2514) ou file de reprise
   Ganken** : RFC 5425 ne donne qu'un accuse de transport ; le curseur Kikan avance apres
   `sendall` accepte par la socket, pas apres acquittement du traitement par Ganken. Pour garantir
   « aucun evenement perdu apres acceptation serveur », il faut un protocole avec acquittement
   applicatif ou une file persistante cote Ganken avec reprise. RELP ou toute autre bibliotheque
   reste une nouvelle dependance soumise a l'accord explicite de l'utilisateur (nom, licence,
   maintenance, audit) et n'est pas retenue d'office (decision 7).
   Risque accepte pour le lot 1 : sans accuse applicatif, un relais peut fermer legitimement la
   connexion apres avoir recu une trame (FIN, RST ou `close_notify` sans alerte avant la fin de la
   fenetre). Ce cas est traite comme un echec (C9b), pas comme une confirmation ; raison : ne jamais
   avancer le curseur ni purger sur une fermeture non confirmee. Les trames restent dans `audit_log`
   et sont renvoyees avec l'attente de 30 s puis 60 s plafonnee (doublons bornes, dedoublonnes par
   `seq`) ; la reutilisation de connexion par lot (2.2.3) ou RELP avec accuse (soumis a accord)
   levera cette limite.
2. **Enrolement et cycle de vie des certificats complets** : autorite de certification interne dediee
   ou externe (decision 8), enrolement initial, duree de validite, renouvellement anticipe,
   revocation, inventaire et surveillance d'expiration. Ce chantier touche aussi Ganken et
   l'exploitation.
3. **Minimisation RGPD** : l'adresse IP est conservee par decision (decision 4). Un retrait ou une
   troncature ulterieure ne se ferait que sur nouvelle decision DPO, avec mise a jour des tests, de la
   documentation, du registre RGPD et du contrat de correlation Ganken.

### 2.4 Synthese du comportement en cas d'echec

| Situation | Comportement vise | Preuve attendue |
|---|---|---|
| Certificat client absent, chemin incomplet ou drapeau mTLS vrai sans chemin | Export refuse au demarrage, avertissement, aucune trame ; purge refusee (garde active) | Journal + `etat()` inactif |
| Certificat client expire ou pas encore valide | Poignee de main ou alerte TLS refusee, curseur inchange, file `audit_log` conservee, reprise apres 30 s puis 60 s plafonnee et alerte | Compteur d'echecs, curseur, aucune perte apres remplacement |
| Cle non appariee au certificat client | Refus a la validation de configuration, aucune connexion, aucune trame | Journal + `etat()` inactif |
| CA serveur inconnue | Connexion refusee, curseur inchange, alerte `ac_inconnue` | Journal sans secret + curseur inchange |
| Nom d'hote hors du SAN du certificat serveur | Connexion refusee, curseur inchange, alerte `nom_serveur_invalide` (distincte de `ac_inconnue`) | Journal sans secret + curseur inchange |
| Drapeau mTLS vrai avec `udp` ou `tcp` | Refus au demarrage, aucune connexion ni trame | Journal + `etat()` inactif |
| Certificat serveur expire | Connexion refusee, curseur inchange, alerte `certificat_serveur_expire` | Journal sans secret + curseur inchange |
| Certificat client refuse en TLS 1.3 | Alerte post-handshake lue apres `sendall` (ou apres un envoi que la coupure a fait echouer), curseur inchange, file conservee, alerte `certificat_refuse` | Test serveur TLS 1.3 `CERT_REQUIRED` |
| Fermeture TCP (FIN ou RST) ou `close_notify` sans alerte avant la fin de la fenetre | Echec, curseur inchange, file conservee, nouvel essai | Test C9b |
| Client revoque cote Ganken | Refus d'authentification, curseur inchange, file conservee, alerte `certificat_refuse` | Journal + reprise apres nouveau certificat |
| Ganken injoignable ou lent | Ecriture d'audit non bloquee, reprise par curseur, doublons bornes au dernier lot non acquitte (lot entier en TLS si `KIKAN_SIEM_TLS_PAR_LOT=true`, 10 trames ou 1 seconde sinon), dedoublonnage par `seq` | Test de coupure et de reprise |
| Rang manquant (purge ou anomalie) | Attente, puis franchissement avec alerte explicite seulement apres 60 secondes ou purge/ancrage connue | Test de trou et alerte |
| Purge RGPD alors que l'export est en retard, actif ou demande actif mais en configuration invalide | Purge refusee ou limitee au curseur, jamais de suppression d'une entree non exportee | Tests de garde existants et nouveau cas |

## 3. Hors perimetre

- Aucun code ni test applicatif modifie dans ce lot : ce document est un cadrage (hors correction
  documentaire de `SECURITY.md`).
- Aucune dependance nouvelle proposee ni ajoutee ; RELP reste soumis a l'accord explicite de
  l'utilisateur.
- Aucun changement de l'API Ganken, de l'installation du relais Ganken ou de sa politique de
  conservation ; les points d'integration Ganken restent a confirmer avec ce projet.
- Aucune modification du contrat `/v1`, de l'interface web ou du registre RGPD dans ce lot.
- Aucun outillage de creation, renouvellement ou revocation de PKI.
- Aucun essai contre un Ganken reel.

## 4. Criteres (GIVEN/WHEN/THEN)

Tous deviendront des tests du lot d'implementation (rouge avant, vert apres). Le test C9 doit echouer
avec le code actuel. Les certificats d'essai sont generes dans les tests (C17).

1. **C1 - mTLS nominal avec serveur exigeant le client**
   GIVEN un export actif en `tls` avec drapeau mTLS, CA Ganken de confiance et couple
   certificat/cle client valide, WHEN une entree d'audit est validee, THEN un serveur de test en
   `ssl.CERT_REQUIRED` (CA client de confiance) recoit la trame RFC 5424 avec le certificat client
   presente, le certificat serveur et son nom sont verifies, le curseur avance apres envoi reussi et
   la trame contient `seq` et `hash` sans `detail`.

2. **C2 - TLS simple conserve pour les autres collecteurs**
   GIVEN un export actif en `tls` sans certificat client et avec le drapeau mTLS a `false`, WHEN une
   entree est validee vers un serveur TLS unilateral de confiance, THEN la trame part et le curseur
   avance ; necessiter un certificat n'est pas impose a ces collecteurs.

3. **C3 - Certificat client absent ou configuration incomplete**
   GIVEN `KIKAN_SIEM_ACTIF=true` en `tls` avec un seul des deux chemins client, un fichier manquant,
   ou le drapeau mTLS vrai sans les deux chemins, WHEN Kikan charge la configuration, THEN l'export
   est refuse avec un avertissement explicite, aucune connexion ni trame n'est emise et l'etat n'est
   pas actif.

3b. **C3b - Drapeau mTLS incompatible avec `udp` ou `tcp`**
    GIVEN `KIKAN_SIEM_MTLS_OBLIGATOIRE=true` avec `KIKAN_SIEM_PROTOCOLE=udp` ou `tcp`, WHEN Kikan
    charge la configuration, THEN l'export est refuse au demarrage avec un avertissement explicite,
    aucune connexion ni trame n'est emise et l'etat n'est pas actif.

4. **C4 - Certificat client expire ou pas encore valide**
   GIVEN un certificat client expire ou pas encore valide, WHEN l'envoi tente la connexion, THEN la
   connexion ou l'alerte TLS est refusee, aucune trame n'est comptee comme envoyee, le curseur reste
   inchange, l'erreur est classee `certificat_client_expire` sans contenu de cle et les entrees
   restent dans `audit_log`.

5. **C5 - Cle non appariee au certificat client**
   GIVEN une cle privee qui ne correspond pas au certificat client, WHEN Kikan charge la
   configuration, THEN l'export est refuse au demarrage avec une erreur classee `cle_non_appariee`,
   aucune connexion n'est tentee et le journal ne contient aucun secret.

6. **C6 - AC serveur inconnue**
   GIVEN une autorite de certification serveur absente de la CA de confiance, WHEN l'envoi tente la
   poignee de main, THEN la connexion est refusee, le curseur reste inchange et l'erreur est classee
   `ac_inconnue`.

7. **C7 - Mauvais nom SAN distinct de l'AC inconnue**
   GIVEN une CA de confiance correcte mais un nom d'hote hors du SAN du certificat serveur, WHEN
   l'envoi tente la poignee de main, THEN la connexion est refusee, le curseur reste inchange et
   l'erreur est classee `nom_serveur_invalide`, distincte de `ac_inconnue`.

7b. **C7b - Nom verifie distinct de l'adresse (`KIKAN_SIEM_NOM_SERVEUR`)**
    GIVEN un certificat serveur dont le SAN contient `siem.exemple.test` et une adresse de connexion
    differente, WHEN `KIKAN_SIEM_NOM_SERVEUR=siem.exemple.test`, THEN la connexion est acceptee, la
    trame part et le curseur avance ; WHEN le nom indique n'est pas dans le SAN, THEN la connexion
    est refusee avec `nom_serveur_invalide` et le curseur reste inchange.

8. **C8 - Certificat serveur expire**
   GIVEN un certificat serveur expire emis par une CA de confiance, WHEN l'envoi tente la poignee de
   main, THEN la connexion est refusee, le curseur reste inchange et l'erreur est classee
   `certificat_serveur_expire`.

9. **C9 - Refus de certificat client en TLS 1.3 detecte (echoue avec le code actuel)**
   GIVEN un serveur TLS 1.3 local qui exige le certificat client (`CERT_REQUIRED` avec une CA qui ne
   signe pas le certificat presente) et un export actif, WHEN une entree est envoyee, THEN l'alerte
   post-handshake est lue de facon bornee apres `sendall`, aucune trame n'est comptee comme envoyee,
   le curseur reste inchange, l'erreur est classee `certificat_refuse` par `SSLError.reason` et les
   entrees restent dans `audit_log` sans etre purgees ; avec le code actuel, `sendall` reussit, le
   curseur avance et le test echoue.

9b. **C9b - Fermeture prematuree sans alerte**
    GIVEN un serveur local qui accepte la connexion puis ferme (FIN ou RST) ou envoie un
    `close_notify` sans alerte juste apres `sendall`, WHEN la fenetre d'alerte s'execute, THEN si la
    fermeture survient avant la fin de la fenetre l'envoi est un echec, aucune trame n'est comptee
    comme envoyee, le curseur reste inchange et les entrees restent dans `audit_log`.

10. **C10 - Serveur injoignable ou coupure en cours de lot**
    GIVEN des entrees en attente et un serveur Ganken indisponible ou qui coupe la connexion au
    milieu d'un lot, WHEN l'export reprend, THEN l'ecriture d'audit n'est jamais bloquee, aucun rang
    n'est saute, le curseur n'avance qu'apres un envoi reussi, la reprise attend 30 s puis 60 s
    plafonne et les doublons eventuels restent bornes au dernier lot non acquitte, dedoublonnes par
    `seq`.

11. **C11 - Rotation du certificat client par remplacement et redemarrage**
    GIVEN un nouveau couple certificat/cle client monte a la place de l'ancien et le service recree
    ou redemarre selon la procedure documentee, WHEN l'export reprend, THEN le nouveau certificat
    est presente au serveur de test et aucun evenement n'est perdu ni duplique au-dela de la
    politique de curseur existante. Une rotation a chaud sans redemarrage n'est testee que si le
    mecanisme de dossier monte est retenu et valide.

12. **C12 - Revocation cote serveur**
    GIVEN un certificat client revoque par Ganken, WHEN la connexion a lieu, THEN elle echoue ou
    l'alerte TLS 1.3 est detectee, le curseur reste inchange, la file est conservee, l'erreur est
    classee `certificat_refuse` et l'evenement est trace sans secret.

13. **C13 - Garde de purge meme en configuration d'export invalide**
    GIVEN `KIKAN_SIEM_ACTIF=true` avec un secret ou certificat client manquant (export inactif) ou
    avec un export actif en retard, et des entrees non exportees, WHEN une purge RGPD est demandee,
    THEN la purge est refusee en 409 (motif `garde_syslog`) ou limitee au curseur, aucune entree de
    rang superieur au curseur n'est supprimee et l'etat le dit.

14. **C14 - Signal de vie exploitable et parametrable**
    GIVEN un export actif dont le curseur est en retard sur la tete et aucun envoi reussi depuis le
    seuil `KIKAN_SIEM_ALERTE_RETARD_SEC` (900 s par defaut, valeur surchargee testee), WHEN l'etat
    est lu, THEN le rapport d'integrite expose le dernier envoi reussi, le retard et la categorie
    d'erreur sans hote, port, chemin de cle ni secret, et signale le retard au-dela du seuil.

15. **C15 - Minimisation RGPD**
    GIVEN une entree d'audit contenant `detail` et une adresse IP, WHEN elle est exportee, THEN
    `detail` n'apparait jamais dans la trame et l'adresse IP est presente comme decide (decision 4),
    verifie par un test explicite.

16. **C16 - Debit mesurable avec la fenetre d'alerte dediee**
    GIVEN 20 entrees en attente et un serveur local qui garde la connexion ouverte sans alerte,
    WHEN l'export s'execute avec `KIKAN_SIEM_FENETRE_ALERTE_MS=50` (defaut) et
    `KIKAN_SIEM_TIMEOUT_SEC=3`, THEN les 20 trames sont envoyees et le curseur avance en moins de
    4 secondes (au moins 5 trames/s), sans attendre le delai de 3 secondes par trame.

17. **C17 - Donnees d'essai**
    GIVEN les tests mTLS, WHEN leurs certificats et cles d'essai sont generes, THEN ils sont
    ephemeres dans le dossier temporaire du test, avec des sujets `ZZ-TEST` (CA, serveur, client),
    aucune donnee reelle ni secret versionne, et le dossier est supprime apres le test.

## 5. Alternatives ecartees

- **Relais syslog local (rsyslog ou syslog-ng) sur l'hote** : ajoute un composant a securiser,
  mettre a jour et surveiller, alors que Kikan a deja une file persistante rejouable par curseur.
- **UDP ou TCP en clair** : ni confidentialite ni authentification ; le cadrage Ganken ne tolere le
  clair que par exception sur le meme site avec confiance abaissee, ce qui n'est pas le cas vise.
- **Jeton ou mTLS applicatif hors syslog (HTTPS, agent Wazuh)** : sort du format RFC 5424 attendu
  par Ganken et impose un agent ou un protocole supplementaire.
- **TLS 1.2 maximum pour rendre le refus client synchrone** : ecarte par defaut car il perd TLS 1.3
  et depend de la configuration du serveur ; retenu seulement si Ganken l'impose.
- **Phrase de passe de la cle privee client** : ecartee du lot 1 ; le secret Docker est monte en
  lecture seule pour le seul conteneur, comme les autres secrets ; l'utilisateur pourra revenir sur
  ce choix.
- **RELP des le premier lot** : meilleur acquittement applicatif mais nouvelle dependance soumise a
  l'accord explicite de l'utilisateur et disponibilite cote relais Ganken non etablie ; garde comme
  gros chantier, non retenu d'office.
- **Verification CRL/OCSP en ligne du certificat serveur cote Kikan** : non fournie par `ssl` par
  defaut sans mecanisme supplementaire et bloquante si l'autorite est indisponible ; repose sur des
  certificats courts et la rotation de la CA.
- **Rotation a chaud par remplacement d'un secret Docker fichier unique** : le conteneur garde
  l'ancien inode ; une rotation a chaud demande un dossier monte et un test dedie.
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
   personnelle : sa conservation est decidee (decision 4) et documentee dans le registre.
2. **Pourquoi ?** Finalite de securite du traitement : detective des acces et evenements de securite,
   correlation et conservation d'une preuve d'integrite cote SIEM. L'article 32 du RGPD impose des
   mesures de securite ; la base legale est l'interet legitime (6.1.f) ou une obligation legale
   (6.1.c) a confirmer par le DPO, pas l'article 32 lui-meme. Le traitement est facultatif, desactive
   par defaut et reserve aux installations qui activent Ganken.
3. **Qui la voit ?** L'equipe informatique et securite de l'organisation qui exploite Ganken ;
   dans Kikan, la meme reponse d'integrite existante, aucune interface nouvelle. Les certificats et
   cles de client restent dans des secrets lisibles du seul service et ne sont jamais journalises.
   Le jeton de lecture `audit_lecture` du rattrapage est global et doit rester dedie, trace et
   regulierement renouvele.
4. **Combien de temps ?** Cote Kikan : conservation du journal d'audit (`retention_audit_mois`,
   12 mois sur une installation neuve, une installation existante garde son reglage ; reglable de 6 a
   120 mois, ou 0 = illimitee) et purge gardee par le curseur. Cote Ganken : la
   duree de conservation des trames est parametrable (decision 5) et fixee par l'organisation et son
   DPO ; le registre existant le mentionne deja (`docs/modeles/registre-traitements-rgpd.md:153`) et
   doit etre precise avec la valeur retenue.
5. **Comment l'effacer ?** Cote Kikan : purge du journal d'audit existante, une fois le curseur
   rattrape, avec ancres signees ; les sauvegardes suivent leur propre expiration. Cote Ganken :
   procedure de purge ou d'anonymisation par source et par periode, parametree et documentee dans le
   registre et reliee aux demandes d'exercice des droits. Un evenement deja recu par Ganken reste
   jusqu'a l'expiration de la conservation Ganken : ce point doit etre connu du DPO.

## 7. Decisions prises (18/12/2026) et parametres

Les huit points de la section 7 de la version 1 ont ete tranches par l'utilisateur le 18/12/2026 ;
ses mots figurent entre guillemets, suivis de leur traduction en parametres.

1. **mTLS et TLS simple** - utilisateur : « ok pour les 2 mTLS et TLS ». Decision : les deux sont
   supportes. Les collecteurs existants gardent le TLS unilateral ; Ganken utilise le mTLS avec le
   drapeau parametrable `KIKAN_SIEM_MTLS_OBLIGATOIRE` (recommande `true` pour Ganken, defaut `false`
   pour ne pas casser les collecteurs TLS simple). Un seul chemin client renseigne reste refuse, et
   avec le drapeau vrai l'absence des deux chemins est refusee au demarrage.
2. **Nom d'hote verifie distinct de l'adresse** - utilisateur : « ok ». Decision : variable
   facultative `KIKAN_SIEM_NOM_SERVEUR` ; la verification du certificat serveur et du nom n'est
   jamais desactivable.
3. **Emplacement des cles et rotation** - utilisateur : « ok ». Decision : Docker secrets en lecture
   seule pour le certificat client et la cle, CA publique dans `./ca` monte sur `/ca`. Premier lot :
   rotation par remplacement des secrets et recreation ou redemarrage documente (un secret Docker en
   fichier unique garde l'ancien inode). Rotation a chaud : moyen terme, mecanisme de dossier monte a
   valider par un test, non verifie a ce stade.
4. **Adresse IP dans l'export syslog (DPO)** - utilisateur : « ok pour la garder ». Decision :
   l'adresse IP est conservee dans les trames, acces restreint dans Ganken, duree de conservation et
   base legale (6.1.f ou 6.1.c, avec l'article 32 comme mesure) ecrites dans le registre. Aucun
   retrait de l'IP n'est planifie.
5. **Conservation et effacement cote Ganken** - utilisateur : « oui avec parametrage possible ».
   Decision : la duree de conservation des trames est parametrable dans la configuration Ganken
   (valeur par defaut a valider par le DPO, par exemple 12 mois pour l'archive) ; la procedure
   d'effacement ou d'anonymisation par source est parametree et documentee, et la source Kikan figure
   dans la fiche de source Ganken.
6. **Gravite et perimetre de l'alerte de vie** - utilisateur : « ok, la aussi parametrable ».
   Decision : le rapport d'integrite expose dernier envoi reussi, curseur, retard et categorie
   d'erreur ; le seuil `KIKAN_SIEM_ALERTE_RETARD_SEC` est parametrable, defaut 900 secondes.
   Aucune nouvelle route dans un premier temps ; le battement de coeur periodique reste une option
   parametrable en moyen terme.
7. **Livraison et protocole** - utilisateur : « ok, la aussi parametrable ». Decision : RFC 5425 en
   mTLS est retenu par defaut, avec le mecanisme de curseur existant et le rattrapage controle
   `GET /v1/audit?apres_seq` (jeton dedie, trace et renouvele). Le protocole d'envoi reste
   parametrable (`KIKAN_SIEM_PROTOCOLE` existant). RELP est une nouvelle dependance soumise a
   l'accord explicite de l'utilisateur : non retenue d'office, etudiee seulement si le besoin
   d'accuse applicatif est confirme et que Ganken sait le recevoir.
8. **Gouvernance des certificats** - utilisateur : « ok, avec possibilite d'utiliser une autorite de
   certification externe ». Decision : AC interne dediee ou AC externe possible ; la CA de confiance
   est fournie par `KIKAN_SIEM_CA_BUNDLE` ou `/ca`. Profil client exige : `clientAuth`,
   `digitalSignature`, RSA d'au moins 2048 bits ou ECDSA P-256, SHA-256 ou mieux, duree maximale
   recommandee d'un an (parametrable par l'autorite), sujet ou CN stable relie a la fiche de source
   Ganken. Inventaire des certificats, renouvellement avant expiration et procedure de revocation
   ecrits.

Points d'integration a confirmer avec le projet Ganken (pas des decisions utilisateur) : port du
relais (6514 dans son cadrage), correspondance entre le sujet du certificat client et l'identite de
source de la fiche de source, nom et valeur par defaut du parametre de conservation, droits du jeton
de rattrapage et comportement reel du relais en TLS 1.3 avec un client refuse.

## 8. Estimation

Estimations cote Kikan uniquement, hors travail Ganken et hors second avis T2.

| Lot | Contenu | Estimation |
|---|---|---|
| Gain rapide 1 | mTLS (certificat client, drapeau, verification serveur/SNI, nom distinct), chargement et validation au demarrage, lecture bornee de l'alerte TLS 1.3, refus par defaut, secrets Docker, garde de purge corrigee, tests C1 a C13, documentation | 3,5 a 4,5 jours |
| Gain rapide 2 | Signal de vie minimal parametrable et tests C14, C15 | 1 jour |
| Moyen terme | Rotation sans redemarrage par dossier monte (a valider), reutilisation de connexion TLS, battement de coeur, tests de coupure en milieu de lot | 3 a 5 jours |
| Rattrapage Ganken | Cadrage et essai du tirage `apres_seq` avec jeton dedie, hors Kikan pour une part | 1 a 2 jours Kikan |
| Gros chantier | RELP avec accuse ou file persistante Ganken (soumis a l'accord explicite pour toute dependance), enrolement et revocation complets | 8 a 15 jours, selon perimetre Ganken |

Premier lot utilisable avec Ganken (mTLS, detection TLS 1.3, garde de purge, signal minimal) :
environ 5 a 6 jours cote Kikan.

## 9. Dependances

Aucune dependance nouvelle n'est proposee : le mTLS, la verification du certificat serveur, la
lecture bornee de l'alerte TLS, le chargement des fichiers et les tests TLS utilisent la
bibliotheque standard Python (`ssl`, `socket`, selecteurs) deja presente. RELP (gros chantier) reste
soumis a l'accord explicite de l'utilisateur : aucune bibliotheque n'est choisie ici, le choix (nom,
licence, maintenance, audit) devra faire l'objet d'une demande d'accord explicite avant tout ajout.
La verification CRL/OCSP du certificat serveur n'est pas retenue dans ce lot.
