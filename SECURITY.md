# Sécurité

Ce document décrit le modèle de sécurité de Kikan, ce qui est en place, ce qui est volontairement
laissé en risque accepté, et comment vérifier le tout.

> Kikan manipule des données personnelles (salariés) et produit des documents ayant valeur de
> preuve (remises et restitutions signées). Il doit être déployé **on-premise**, derrière le réseau
> de l'organisation, et jamais exposé directement sur Internet.

## Contrôler la sécurité du code

`bash scripts/securite_scan.sh` (Docker seulement, environ une minute) enchaîne l'hygiène du dépôt, Bandit (Python), Semgrep (Python, JavaScript, React,
Dockerfile), gitleaks (secrets, historique compris), hadolint, actionlint et zizmor (workflows), pip-audit et npm audit. Un faux positif est justifié
dans le code (`# nosec`, `# nosemgrep`) ou dans `.gitleaks.toml` et `.hadolint.yaml`, jamais ignoré en bloc. Le skill de projet **`/kikan-securite`**
(Claude Code, dossier `.claude/skills/`) lance ces scans puis relit les changements avec la liste de contrôle de Kikan (rôles, périmètre par entité,
journal sans donnée personnelle, secrets, fichiers, verrous, tests).

## Signaler une vulnérabilité

Merci d'utiliser le signalement privé de GitHub (onglet **Security** > **Report a vulnerability**
du dépôt) plutôt qu'une issue publique. Décrivez le problème, comment le reproduire et son impact.

## Mesures en place

| Domaine | Mesure |
|---|---|
| Authentification | Jetons JWT (HS256) à durée limitée (4 h par défaut), mots de passe hachés avec bcrypt, 401 systématique sans jeton valide. |
| Secrets | Aucune clé ou mot de passe par défaut : `KIKAN_SECRET_KEY` absente = **refus de démarrer** en mode production, qui est le **mode par défaut** (`KIKAN_ENV` absent, vide ou `production`) : clé de 32 caractères minimum exigée. Une clé aléatoire (sessions perdues au redémarrage) n'est générée qu'avec `KIKAN_ENV=development`, réservé au poste de développement. Le premier compte reçoit un mot de passe aléatoire affiché une seule fois dans les journaux, **à changer dès la première connexion** (changement imposé). `POSTGRES_PASSWORD` est obligatoire. |
| Mots de passe | 12 caractères minimum, 72 octets maximum (limite de bcrypt). Changement par l'utilisateur et réinitialisation par l'informatique : le mot de passe provisoire est généré par le serveur (16 caractères, environ 90 bits), affiché une seule fois, jamais journalisé, et son remplacement est imposé avant tout autre accès (refus côté serveur). Un nouveau mot de passe doit différer de l'ancien. Le dernier compte informatique actif ne peut pas être désactivé ni rétrogradé. |
| Cloisonnement par entité | Comptes RH et lecture globaux ou limités à des entités (sous-entités incluses), comptes informatique toujours globaux. Filtrage côté serveur dans un module unique (`scope.py`) sur toutes les lectures et écritures ; un élément hors périmètre est « introuvable » (404), sans révéler son existence ; la gestion des entités (création, modification, suppression) suit aussi la portée (défense en profondeur, réservée à l'informatique) : seul un compte global crée une entité, une entité hors portée est introuvable (404) et une nouvelle parente hors portée ou inconnue est interdite (403, même message) ; un nouveau compte n'a aucun périmètre par défaut ; le périmètre est relu en base à chaque requête (effet immédiat). Un test d'inventaire des routes (`tests/scope_check.py`) échoue si une route de lecture de données n'est pas filtrée ; seuls les référentiels globaux sans entité (types de matériel, services, catégories de besoin) en sont exemptés, chacun avec son motif ; les suggestions de marques et de modèles, déduites du matériel saisi avec leur nombre d'usages, sont filtrées par périmètre et restent dans l'inventaire. Les inventaires de routes (`tests/scope_check.py`, et `tests/portail_demandeur_check.py` qui vérifie qu'un compte `demandeur` reçoit 403 partout hors de sa liste blanche) déplient les routeurs inclus avec `fastapi.routing.iter_route_contexts` et échouent sous un nombre minimal de routes vues : un changement de FastAPI ne peut plus les vider en silence |
| Chaîne de développement et d'approvisionnement | Intégration continue sur chaque envoi et chaque demande de fusion (tests, audit pip et npm, hygiène : aucun secret ni fichier sensible versionné) ; **toutes les actions GitHub sont figées sur une empreinte de commit** (contrôlé par `tests/hygiene_check.py`, mises à jour proposées par Dependabot avec un délai de précaution de 7 jours) ; les checkouts ne conservent pas le jeton du dépôt ; workflows aux permissions minimales (lecture par défaut, écriture de paquets seulement à la publication) ; analyse de sécurité des workflows (`actionlint`, `zizmor`) ; garde du contrat de l'API `/v1` (`oasdiff`, image figée par empreinte, sans réseau : une rupture du contrat sans changement de version majeure bloque la fusion) ; analyse statique du code (CodeQL, Python et JavaScript) ; revue des dépendances (une demande de fusion qui introduit une dépendance vulnérable de gravité haute est refusée) ; secrets de CI aléatoires et jetables ; `CODEOWNERS` sur les chemins sensibles |
| Horloge du serveur | Contrôle de dérive SNTP facultatif (`backend/app/horloge.py`), **désactivé et sans serveur par défaut**. Un datagramme de 48 octets par serveur et par intervalle, **au plus 3 par serveur** (un par adresse résolue essayée, la suivante seulement si la précédente reste muette), sans donnée de Kikan, via `netguard` (anti-SSRF, épinglage DNS, réponse lue seulement depuis l'adresse interrogée). Réponse refusée si elle n'est pas liée à la requête (champ d'émission), si le serveur est non synchronisé, en alarme ou en refus, ou si le délai aller-retour est hors borne ; un serveur malveillant ne peut que fausser l'écart affiché, jamais l'heure du serveur Kikan (jamais réglée). Résultat réservé à l'informatique, absent de `/health`, sans nom de serveur dans `/v1`. |
| Horodatage RFC 3161 | Facultatif, **désactivé par défaut** (aucune `KIKAN_TSA_URL` = aucun envoi). Seule l'empreinte SHA-256 de la signature CMS du PDF part chez l'autorité (jamais le document) avec l'adresse IP du serveur. Connexion par `netguard` (`backend/app/horodatage.py`) : adresse IP littérale et noms contrôlés (link-local, multicast, métadonnées cloud refusés ; politique `KIKAN_CONNECTEURS_RESEAU_PRIVE`), adresse validée épinglée, TLS vérifié, **aucune redirection suivie, aucun proxy d'environnement**, réponse lue **jusqu'à sa fin** et bornée (256 Kio), **une échéance de 5 s** par requête (résolution comprise) et **8 s au total** par scellement ou essai. **Jeton validé avant incorporation** : statut et nonce, empreinte (algorithme et valeur) identique à celle envoyée, signature du jeton, usage étendu « horodatage » du certificat ; TSTInfo **sans champ inconnu ni octet en trop** (ré-encodage DER identique), heure en **UTC avec suffixe Z** (RFC 3161, 2.4.2), **un seul** attribut *signing-certificate* v1 ou v2 (choix de prudence propre à Kikan : le RFC 5035 admet leur coexistence) ; lecture des ancres sous l'échéance, échéance contrôlée à la fin (un calcul synchrone n'est pas interruptible) ; la **chaîne vers des ancres de confiance n'est vérifiée que si `KIKAN_TSA_CA_BUNDLE` est renseigné** ; révocation, politique de l'autorité et écart d'heure ne sont **jamais** vérifiés, et trois limites du contrôle du jeton sont acceptées : le ré-encodage DER du TSTInfo ne détecte pas du BER imbriqué dans les champs de type ANY (asn1crypto conserve leur contenu), la précision *accuracy* (millis et micros) n'est pas contrôlée dans 1..999, le champ facultatif *tsa* n'est pas comparé au nom du certificat signataire ; le jeton est accepté d'une autorité configurée par l'informatique (relation de confiance par configuration) (limites écrites dans [INSTALLATION.md](docs/INSTALLATION.md)). **Repli propre** : autorité injoignable, trop lente, réponse ou jeton invalide = PDF scellé sans horodatage (jamais de remise bloquée), signalé dans l'état (écran, `/v1/parametres/etat` sans adresse) ; pause de 60 s après un échec, un seul scellement à la fois tant que l'état n'est pas connu bon, un succès antérieur à un échec n'efface pas la pause. Essai à la demande réservé à `informatique` (route interne et `/v1` sous confirmation prouvée, **lancé après le clic, hors de tout verrou**), tracé, sur une empreinte aléatoire, limité à un toutes les 10 s et un seul à la fois (quota commun). |
| Sauvegarde | Archive chiffrée par clé publique (`age`) : le serveur ne peut pas déchiffrer ses propres sauvegardes, la clé privée reste hors du serveur ; manifeste d'empreintes SHA-256 vérifié avant toute restauration ; dépôt relu et comparé ; restauration qui refuse d'écraser sans `--force` et ne remplace jamais le `.env` ; conteneur de sauvegarde en lecture seule sur les volumes, sans port ni privilège superflu ; état de la sauvegarde lu par l'application (jamais de déclenchement depuis l'interface) avec alerte quand elle est ancienne ou en échec |
| SharePoint et DocuWare | Secrets (secret client Entra, compte de service DocuWare) uniquement dans l'environnement ; certificat toujours vérifié, HTTPS obligatoire ; jeton renouvelé une fois s'il est rejeté, nouvelle tentative après limitation de débit ; adresse de téléchargement Graph appelée sans en-tête d'autorisation, redirections inattendues refusées ; seuls les PDF scellés partent (les chartes restent en local) ; champs d'index nominatifs envoyés seulement s'ils sont associés explicitement ; même vérification d'empreinte à chaque dépôt et lecture que SMB et WebDAV ; copie vers un autre moteur sans suppression et avec contrôle d'empreinte |
| API d'import et GLPI | Jetons d'API hachés (SHA-256), jamais réaffichés, expirables (730 jours au plus), révocables, limités à des droits et à un périmètre d'entités ; ils n'ouvrent que `/api/v1` (un jeton de session n'y est pas accepté et inversement) ; débit limité par jeton ; jamais de suppression ni d'écrasement, modifications locales détectées ; journal sans jeton ni contenu. Connecteur GLPI : jetons GLPI uniquement dans l'environnement (jamais en base ni affichés), HTTPS exigé en production, redirections refusées, adresses de serveur refusées (link-local dont les métadonnées cloud, multicast, non spécifiée, y compris par résolution du nom ; réseaux privés permis par défaut via `KIKAN_CONNECTEURS_RESEAU_PRIVE=autoriser` ou refusés avec `refuser` ; adresse IP résolue épinglée à la connexion sans seconde résolution DNS, en conservant SNI et vérification du certificat), relecture de GLPI au moment de l'application (le client ne fournit que sa sélection), erreurs sans jeton |
| Jeton assistant (LLM) | Un assistant ne fait que **proposer** : toute écriture `/v1` sans simulation est refusée (`403 confirmation_requise`, contrôle à l'authentification et répété dans le code d'écriture), et c'est le clic de la personne qui délègue, dans Kikan, qui écrit ; aucun jeton ne valide jamais. Au clic, la situation vue à la simulation est relue sous verrou (valeurs de la fiche à corriger, statut qu'aura une arrivée, compté au jour de l'organisation) : si elle a changé, rien n'est écrit (`409`, `situation_modifiee`) ; une nouvelle proposition sur la même fiche remplace la précédente quelle que soit la route (`PUT`, `PATCH`, arrivée). Routes de la carte et de la liste « A valider » réservées à la session du navigateur (cookie, tout en-tête `Authorization` refusé), lectures comprises. Contenu normalisé avant l'empreinte et l'affichage (caractères invisibles et marques bidirectionnelles refusés, graphie du référentiel) : la carte montre ce qui sera écrit, champ par champ selon l'effet réel (une liaison de matériel ne change que l'`id_externe` ; une fiche salarié n'est que complétée, une valeur déjà renseignée est montrée « non écrite »). La délégation, le jeton et le compte sont relus sous le verrou du compte au moment d'enregistrer la proposition (`401` s'ils ont été révoqués depuis l'authentification de la requête). Délégation terminée et contenu effacé dans la même transaction à la déconnexion, à la révocation des sessions ou du jeton ; une seule délégation active par compte et par jeton. Identifiants externes propres à chaque personne qui délègue (pas d'oracle de périmètre entre collègues d'un même jeton). Plafonds : 20 confirmations (délégations et jetons actifs seulement) et 10 demandes de poste en attente par personne (`429`), comptés sous verrou du demandeur. Une demande de poste d'un assistant est au nom de la personne : elle ne la valide pas elle-même, seul son assistant la relit, et elle peut la retirer elle-même (« Annuler ma demande ») pour libérer son plafond (`tests/confirmation_check.py`, `tests/confirmation_durcissement_check.py`). Garde-fous DPO sur `/v1` (contrats 1.32.0 et 1.33.0) : `PUT /v1/rgpd/retention` refuse toujours `retention_audit_mois=0` / illimitée (`422`, durées bornées 6 à 120 mois uniquement) et trace toute tentative refusée (`422`, `api_rgpd_conservation_refusee`) sans donnée personnelle ; `GET /v1/comptes` exclut les comptes du portail `demandeur` de la liste et de `X-Total-Count` (et `POST /v1/comptes/{account_id}/desactiver` renvoie `404` neutre sur un identifiant de demandeur) ; `GET /v1/audit` masque tout pseudonyme stable `dem-<id>` de compte demandeur par la valeur fixe non corrélable `demandeur` dans `actor`, `target` et lors du tri `tri=actor` (sans révéler d'ordre relatif ni permettre le recoupement avec `/v1/comptes/{id}/desactiver`, l'écran interne restant inchangé) ; et `GET /v1/apropos/mise-a-jour` lit le cache seul (`etat="inconnu"` si vide ou périmé, zéro requête sortante). |
| Besoins de matériel | Les RH ne peuvent que **créer** un souhait (formulaire d'entrée), filtré par périmètre (404 hors périmètre) ; liste, modification et statuts réservés à l'informatique (lecture seule pour le rôle lecture), compteur masqué aux RH ; la catégorie doit exister dans la liste (pas de création par les RH) et la gamme être l'une de celles de la catégorie ; texte nettoyé et borné ; « satisfait » uniquement par une remise, vérifiée avant toute création (un besoin d'un autre salarié ou clos fait échouer la remise entière) ; une remise, un changement de statut ou une correction verrouille et relit le besoin en base avant de l'écrire (pas d'écriture perdue entre deux opérations simultanées, `tests/besoins_concurrence_check.py`) ; besoins purgés avec le salarié ; journal sans le texte des précisions |
| E-mails | Désactivés par défaut. Serveur SMTP externe uniquement, refus des adresses de serveur link-local, multicast, non spécifiée et de métadonnées cloud (et réseaux privés / bouclage si `KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser`) à l'enregistrement et à chaque envoi, avec épinglage de l'adresse IP résolue pour la connexion SMTP / STARTTLS / SSL ; mot de passe SMTP en variable d'environnement (jamais en base, jamais affiché) ; vérification du certificat par défaut ; destinataires limités aux comptes Kikan et à une adresse de liste fixée par l'administrateur (pas de saisie libre) ; en-têtes protégés contre l'injection de saut de ligne (données saisies nettoyées) ; contenu limité au strict nécessaire, sans lien à jeton ni mot de passe ; envois tracés sans contenu ; un seul cycle à la fois (verrou PostgreSQL) et plafond d'envois par cycle ; un serveur SMTP en panne n'affecte pas l'API |
| Force brute | Verrouillage temporaire (15 min) après 5 échecs par couple compte + adresse IP (`KIKAN_LOGIN_MAX_FAILS`), limite par IP (`KIKAN_LOGIN_MAX_FAILS_IP`, 30) et plafond global temporaire par compte toutes IP confondues (`KIKAN_LOGIN_MAX_FAILS_COMPTE`, 20 sur `KIKAN_LOGIN_COMPTE_WINDOW_SEC`, 5 min par défaut). Compteurs partagés en base PostgreSQL (`login_attempts`, clés hachées en HMAC-SHA-256 sans identifiant ni IP en clair, purge automatique des lignes expirées) entre toutes les instances de l'API. Une seule IP s'arrête à 5 échecs et ne peut pas bloquer l'administrateur depuis une autre adresse. Limite assumée du plafond global par compte : un attaquant qui dispose d'une douzaine d'adresses peut le maintenir et empêcher la connexion locale du compte visé tant que l'attaque dure (le verrouillage cesse au plus 5 minutes après son arrêt ; les réponses 429 ne le prolongent pas ; la connexion Microsoft 365 et les jetons `/v1` ne passent pas par ce plafond). Si la base de compteurs est momentanément indisponible, la connexion n'est ni bloquée ni ouverte en grand : le limiteur retombe sur la mémoire du processus ; un succès réinitialise les compteurs du compte. Temps de réponse et comportement uniformes que le compte existe ou non. |
| Disponibilité (base de données) | Le nombre de requêtes servies en même temps est égal au nombre de connexions du pool principal (`KIKAN_DB_POOL_SIZE` + `KIKAN_DB_MAX_OVERFLOW`, 15 par défaut) : les suivantes attendent leur tour sans bloquer de fil d'exécution, puis reçoivent `503` avec `Retry-After` après `KIKAN_DB_POOL_TIMEOUT` secondes (30 par défaut) au lieu d'une erreur 500. Le journal d'audit et les lectures courtes des tâches de fond (e-mails) passent par un petit pool séparé et borné (`KIKAN_DB_ANNEXE_POOL_SIZE`, 3, sans débordement) : une requête n'emprunte jamais une seconde connexion au pool principal, ce qui interbloquait le service à partir de 15 requêtes simultanées. L'audit reste écrit dans sa propre transaction (refus, simulation et erreur compris). Débit de `/v1` : 300 requêtes par minute et par jeton (`429` avec `Retry-After: 60`). Vérifié par `tests/pool_check.py` (rafales de 30 et 100 requêtes simultanées). |
| Autorisations | Rôles `informatique`, `rh`, `lecture` appliqués côté serveur sur chaque routeur (jamais seulement dans l'interface). Minimisation des réponses par rôle : les notes libres d'un matériel ne sont envoyées qu'au rôle `informatique` (`backend/app/notes_materiel.py`, point de passage unique de `/assets`, `/assets/{id}` et `/lifecycle/holdings/{id}`) ; pour les autres rôles le champ est absent, ni vide ni `null`, pour ne pas révéler qu'une note existe (`tests/notes_materiel_check.py`) ; `GET /users` ne renvoie la fiche complète qu'à l'informatique, `rh` reçoit les seuls champs affichés (e-mail, acronyme, compteur de documents et dates techniques absents) ; `GET /users/{id}` est complète pour informatique et rh ; le rôle `lecture` (et par défaut tout autre rôle) ne reçoit, en liste comme en fiche, que identifiant, matricule, nom, prénom, entité et statut, sans service, poste ni dates d'arrivée et de sortie (`backend/app/vue_salarie.py`, `tests/users_minimisation_check.py`, `tests/lecture_minimisation_check.py`). |
| Connexion Microsoft 365 | Facultative, activable seulement après un test de connexion réussi de l'administrateur et en présence d'un compte local de secours. OpenID Connect, code d'autorisation avec PKCE ; un seul tenant (émetteur et `tid` fixés) ; jeton RS256 uniquement, signature par les clés du tenant, public, expiration, `nonce` vérifiés ; `state` à usage unique lié au navigateur par un cookie (HttpOnly, SameSite, Secure) ; adresse de retour fixée par la configuration ; aucune redirection suivie lors des appels sortants ; découverte et clés refusées si elles sortent de l'autorité configurée. Rôle issu des rôles d'application Entra et resynchronisé à chaque connexion ; MFA exigible ; session remise par un ticket à usage unique de 60 secondes (jamais de jeton dans l'adresse). Secret du client uniquement dans l'environnement. Les refus d'accès (rôle, MFA, compte) ne comptent pas dans la limitation de tentatives ; les échecs de protocole oui. |
| Sessions | Le jeton de session du navigateur est dans un **cookie `HttpOnly`, `SameSite=Strict`, `Secure` en HTTPS** (limité à `/api`) : le JavaScript ne le voit jamais, une faille XSS ne peut donc pas le voler. Toute requête qui modifie et s'appuie sur ce cookie doit porter l'en-tête `X-Kikan-Request: 1` (protection CSRF en plus de `SameSite`). À la déconnexion, le jeton est **révoqué** (voir les limites ci-dessous). Un jeton passé en `Authorization: Bearer` reste accepté pour les scripts. Chaque compte porte une version de session portée par le jeton : changement de mot de passe, réinitialisation, changement de rôle et désactivation révoquent immédiatement les sessions ouvertes (sans attendre l'expiration). Identifiants normalisés (minuscules, caractères restreints) et uniques sans tenir compte de la casse, y compris pour le verrouillage des tentatives. |
| Icône publique | `GET /api/branding` et `/api/branding/icone` sont lisibles sans session (page de connexion) : c'est la seule image servie ainsi. Dépôt réservé à l'informatique ; image PNG ou JPEG vérifiée par son contenu, bornée (300 Ko, 1000 x 400 px), réécrite en PNG sans métadonnées, jamais de SVG ; le journal ne contient que son empreinte. |
| Minimisation pour le rôle `lecture` | Service, poste et dates d'arrivée et de sortie des salariés retirés de toutes les réponses lisibles par `lecture` (règle unique `backend/app/lecture_minimisee.py`, refus par défaut). Parcours de départ sans date ni nombre de jours de retard ; parcours d'arrivée et récapitulatifs de remise en `404` (même corps qu'une ressource inexistante) ; besoins sans date d'arrivée ni date souhaitée (qui vaut la date d'arrivée par défaut), triés par nom ; rapports et revue des accès sans service, exports compris, et `?service=` refusé (`400`, message neutre) ; statistiques par service où aucune ligne publiée, regroupement compris, ne compte moins de 5 salariés détenteurs, et sans répartition par service avec un filtre par entité (pas de déduction par soustraction) (`tests/lecture_routes_check.py`). |
| Échange de matériel | Réservé à l'informatique (écran de préparation compris : il expose les accès applicatifs et le matériel du salarié). Une seule transaction : verrous sur le salarié puis sur tout le matériel concerné dans l'ordre des identifiants (pas d'interblocage), second échange simultané refusé (409) ; l'ancien matériel doit être détenu par ce salarié, le nouveau ni affecté ni réformé ; signataire déduit de la fiche ; aucun statut ne change sans signature valide ; empreintes du modèle de PDF, de la charte et des accès contrôlées comme pour une remise ; journal sans nom (nombres seulement). |
| Renouvellements | Page, liste et report d'échéance réservés à l'informatique (la liste expose le détenteur du matériel). Report : date non passée, matériel en stock ou affecté seulement, verrou sur le matériel, historique des reports en base ; le **motif** (texte libre nettoyé et borné à 200 caractères) n'est jamais écrit dans le journal d'audit, qui ne reçoit que les dates. |
| Journal d'audit | Toute écriture, tout refus d'accès (401/403) et toute connexion (réussie, échouée, bloquée) sont journalisés (compte, action, statut, IP) et **chaînés cryptographiquement par HMAC-SHA-256** (`audit_log.chaine_seq`, `chaine_precedent`, `chaine_empreinte`, sérialisés par verrou consultatif de rang 8) avec points d'ancrage signés lors des purges RGPD (`audit_ancres`) et export SIEM syslog RFC 5424 facultatif (UDP, TCP, TLS, métadonnées minimisées sans `detail`). Les refus 401/403 sont plafonnés à 60 par minute et par couple (adresse IP, appelant) : un client anonyme ne peut pas remplir la table, et sa rafale ne masque pas les refus d'un compte connecté, qui garde son propre plafond de 60 par minute ; les écritures authentifiées sont toujours journalisées. Pour un compte inconnu, la saisie n'est jamais conservée : le journal garde `inconnu:` suivi d'une empreinte (HMAC avec la clé secrète du serveur), qui permet de reconnaître des tentatives répétées sans donnée personnelle. Aucun corps de requête n'est enregistré (pas de mot de passe ni de donnée personnelle). Consultable et vérifiable (`GET /audit/integrite`, `GET /v1/audit/integrite`, `python -m app.audit_chaine`) par l'informatique (pagination et tri faits par le serveur), sans endpoint de modification ni de suppression unitaire. |
| Événements sortants (webhooks) | Désactivés par défaut ; configuration par variables d'environnement seulement ; destinataire unique en HTTPS dans une liste blanche d'hôtes ; contrôle par `netguard` (adresse épinglée, aucune redirection suivie, aucun proxy d'environnement, délai total et taille bornés) ; charge utile limitée à cinq champs fixes, sans donnée nominative ; signature HMAC-SHA256 avec horodatage (fenêtre de rejeu conseillée 300 s) ; nouvelles tentatives plafonnées. |
| Transport | HTTPS obligatoire (TLS 1.2/1.3) ; en TLS 1.2, uniquement des suites ECDHE (confidentialité persistante) avec chiffrement authentifié (AES-GCM, ChaCha20-Poly1305), sans CBC ni échange RSA statique, tickets de session désactivés : le port HTTP redirige vers HTTPS, HSTS activé. Certificat auto-signé généré au premier démarrage, remplaçable par celui de l'organisation. |
| En-têtes | `Content-Security-Policy` stricte (`default-src 'self'`, `script-src 'self'`, aucun script inline), `X-Frame-Options: DENY`, `Permissions-Policy`, version des serveurs masquée côté Nginx ; en défense en profondeur hors Nginx (port 8080 ou proxy tiers), l'API pose aussi `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` et `Cache-Control: no-store` par défaut (sans écraser un `Cache-Control` défini par une route). |
| Entrées | Requêtes SQL paramétrées (ORM). Middleware ASGI indépendant de Nginx (`LimiteCorpsMiddleware`) plafonnant chaque corps HTTP (`Content-Length` et lecture en flux, `413` neutre avant toute écriture temporaire, réglable via `KIKAN_MAX_BODY_MB`, `KIKAN_MAX_IMPORT_MB`, `KIKAN_MAX_CHARTE_MB`). Les réponses d'erreur de validation (`422`) retirent systématiquement les champs `input` et `url` afin de ne jamais refléter un mot de passe, un secret ou une donnée personnelle. Texte utilisateur échappé dans les PDF. Cellules des exports CSV neutralisées contre l'injection de formules (`=`, `+`, `-`, `@`). Imports plafonnés (5 Mo, 20 000 lignes). |
| CORS | Liste blanche d'origines (`KIKAN_CORS_ORIGINS`), **vide par défaut en production** (`localhost` uniquement en mode `development`), jamais `*`. |
| Conteneurs | API en utilisateur non privilégié, système de fichiers en lecture seule, toutes les capacités Linux retirées, `no-new-privileges`. Base de données sans port publié. Ports publiés sur `127.0.0.1` par défaut. |
| Signature | Clé privée du certificat de scellement en mode `0600`, hors de l'image et du dépôt (volume dédié). PDF scellé PAdES : toute modification invalide la signature. Certificat auto-signé par défaut, remplaçable par un certificat d'AC avec sa chaîne (`kikan-chain.pem`, facultatif), embarquée dans chaque PDF : la chaîne est vérifiée maillon par maillon (signature de chaque AC, période de validité, aucun certificat en trop, aucune clé privée dans le fichier) ; invalide, elle est ignorée sans bloquer le scellement et signalée dans les journaux et dans l'état du scellement, sans jamais citer la clé ni le contenu du fichier. Procédure : [docs/INSTALLATION.md](docs/INSTALLATION.md) (étape 8). |
| Stockage des documents | Dépôt sur lecteur réseau (SMB 3, chiffrement activé par défaut) ou partage WebDAV (HTTPS obligatoire, certificat toujours vérifié sans aucune option pour le désactiver, HTTP refusé sauf autorisation explicite, redirections jamais suivies : les identifiants du partage ne partent pas vers un autre hôte). Dépôt toujours vérifié par empreinte SHA-256 puis relu ; empreinte recontrôlée à chaque lecture (un fichier altéré sur le partage est refusé et journalisé). Clés de stockage strictement filtrées (pas de `..` ni de chemin absolu). Identifiants du partage uniquement dans l'environnement, jamais en base ni dans les journaux. Signature jamais bloquée par une panne du partage (dépôt différé, repris ensuite). |
| Signature manuscrite | L'image reçue du navigateur est traitée comme non fiable : PNG uniquement, taille et dimensions vérifiées avant décodage (bombes de décompression refusées), trace réel exigé, ré-encodage sans métadonnées. Le nom du signataire est déduit de la fiche du salarié (jamais fourni par le client), l'acceptation est obligatoire et une remise ne se signe qu'une fois. L'image n'est stockée que dans le PDF scellé : la base ne garde que ses empreintes, le nombre de traits et la durée du tracé. |
| Chartes deposees | Le fichier est traité comme non fiable : format reconnu par son contenu (pas par l'extension), taille et pages plafonnées, PDF reconstruit (pages seules, sans JavaScript, action, lien ni annotation) puis contrôlé par un second moteur ; Markdown rendu avec balises échappées. Les documents Word sont convertis par un service dédié **sans accès à Internet** (réseau Docker interne), en lecture seule, non privilégié, une conversion à la fois, avec délai maximal et sans suivre de redirection HTTP ; archives piégées (taille décompressée `KIKAN_MAX_DOCX_DECOMPRESSE_MO`, 50 Mo par défaut, ratio `KIKAN_MAX_ZIP_RATIO`, 100 par défaut, lecture réelle en flux contre les en-têtes falsifiés) et macros refusées avant conversion. Empreinte de la charte recontrôlée à chaque lecture et avant chaque signature. Dépôt réservé à l'informatique, versions jamais supprimées. |
| Import CSV et Excel | Réservé à l'informatique (écriture et lecture des modèles). Simulation sans écriture ; l'import réel exige l'empreinte du fichier simulé et refuse tout fichier en erreur (tout ou rien). Fichiers binaires, trop gros (5 Mo) ou trop longs (20 000 lignes) refusés ; colonnes obligatoires vérifiées ; textes importés jamais interprétés (échappés à l'affichage, formules neutralisées à l'export). Chaque ligne est contrôlée contre le périmètre du compte (défense en profondeur : l'informatique est toujours globale) : une entité hors périmètre, ou absente pour un compte limité, met la ligne en erreur avec son motif ; un salarié, un matériel ou une application hors périmètre y est « inconnu », comme un élément inexistant ; l'import des entités est refusé ligne par ligne à toute portée limitée (même motif pour chaque ligne, sans dire si l'entité existe) ; l'entité parente d'une entité importée est contrôlée par la même fonction qu'à l'écran (parente existante, pas d'entité sa propre parente, pas de boucle). Journal : type, compteurs et empreinte, jamais le contenu. |
| Modification et suppression | Un élément ayant un historique (salarié affecté, actif remis, entité ou application utilisée) ne peut pas être supprimé : refus explicite (409) plutôt qu'une perte de traçabilité. Les statuts d'actif et de salarié liés aux documents signés (affecté, rendu, sorti) ne se saisissent pas à la main. Suppression d'un salarié réservée à l'informatique ; elle est aussi refusée s'il a un besoin de matériel. Suppression en lot (`POST /users/suppression-lot`, `POST /assets/suppression-lot`) : 500 éléments au plus, informatique seul, simulation par défaut, mêmes refus qu'à l'unité, hors périmètre = introuvable. La suppression d'un matériel ou d'un salarié supprime aussi ses liens externes (GLPI, API). Le journal des modifications liste les champs changés, jamais les valeurs (données personnelles). |
| Classeurs Excel | Un classeur est un fichier non fiable : archive vérifiée avant lecture (nombre d'entrées, taille décompressée plafonnée par `KIKAN_MAX_XLSX_DECOMPRESSE_MO`, 40 Mo par défaut, ratio maximal `KIKAN_MAX_ZIP_RATIO`, 100 par défaut, lecture réelle en flux contre les en-têtes falsifiés, macros, liens externes refusés), XML lu avec defusedxml (bombes d'entités), lecture en mode lecture seule et valeurs uniquement (les formules ne sont jamais évaluées), anciens formats et classeurs chiffrés refusés. À l'export, toute cellule texte est écrite comme du texte : un contenu commençant par `=`, `+`, `-` ou `@` ne s'exécute jamais à l'ouverture. |
| Paramétrage | Page et routes réservées à l'informatique. Le logo du modèle de PDF est une image non fiable : PNG ou JPEG reconnus par leur contenu, taille et dimensions vérifiées avant décodage (bombes de décompression refusées), ré-encodage en PNG sans métadonnées. Textes du modèle échappés dans le PDF. Le modèle utilisé est figé dans chaque document signé (empreinte enregistrée). Fusions et changements tracés (noms de champs et empreintes, jamais de contenu). Les réglages qui conditionnent la valeur probante (signature manuscrite obligatoire, certificat, stockage) ne sont pas modifiables depuis l'interface. |
| Accès dans l'accusé de remise | Option réservée à l'informatique. La liste des accès est calculée par le serveur au moment de la signature (jamais fournie par le client) et figée dans le PDF scellé ; l'écran de signature en transmet l'empreinte et le serveur refuse de signer si elle a changé (le salarié signe ce qu'il a vu). Nombre d'accès et empreinte enregistrés avec la signature ; textes échappés dans le PDF. |
| Revue des droits d'accès | Lecture dans le périmètre du compte (404 hors périmètre) ; décisions réservées aux comptes RH (dans leur périmètre) et informatique ; lancement, clôture et rapport réservés à l'informatique. Clôture seulement si tout est décidé ; rapport PDF **scellé** et vérifié par empreinte à chaque lecture, ne désignant les personnes que par leur matricule ; journal sans nom ni commentaire ; rappels par e-mail en nombres seulement. |
| Purge RGPD | Déclenchée par un bouton réservé à l'informatique, jamais automatiquement ; durée de conservation et délai de grace réglables ; PDF du partage placés en quarantaine puis supprimés après le délai, avec remise en place possible ; SharePoint et DocuWare : Kikan ne supprime rien, il liste ; journal sans nom ni matricule (nombres et empreintes SHA-256) ; les liens du salarié vers les systèmes externes (GLPI...) sont supprimés avec lui, ceux du matériel sont conservés. |
| Annulation d'import | Réservée à l'informatique ; tout ou rien ; refusée si un élément créé par l'import est déjà utilisé (salarié avec matériel, actif remis, remise signée...), avec la liste de ce qui bloque ; journalisée. Un compte limité n'annule qu'un lot entièrement dans son périmètre : sinon refus complet (`409`), sans détail sur ce qui est hors périmètre et sans annulation partielle. |
| Production | `KIKAN_ENV=production` (valeur par défaut) masque la documentation interactive (`/docs`, `/redoc`, `/openapi.json` : `404`, vérifié par `tests/openapi_v1_check.py` sur une API de test relancée en production), laisse la liste CORS vide par défaut et impose le cookie de session `Secure`. Le contrat publié de l'API `/v1` (`docs/api/openapi-v1.json`) ne contient ni serveur, ni exemple, ni adresse, ni donnée personnelle (contrôlé par le même test). |
| Dépendances | Versions figées et auditées avec `pip-audit` et `npm audit` (aucune vulnérabilité connue à la date de la dernière vérification). |

## Ordre des verrous (interblocages PostgreSQL)

Deux transactions qui prennent les mêmes verrous de lignes dans des ordres différents peuvent s'attendre mutuellement : PostgreSQL en annule une (`40P01`) et l'utilisateur voit une erreur `500` ou un refus trompeur. Kikan impose donc **un ordre unique**, du haut vers le bas, jamais en sens inverse. La source de référence est le commentaire de `backend/app/ordre_verrous.py`.

| Rang | Verrou | Prise |
|---|---|---|
| 1 | Verrou consultatif de brique (`pg_advisory_xact_lock`) : `4_100_831` pour comptes, jetons et entités ; une clé propre pour les connecteurs, l'exploitation, les revues et le RGPD, le paramétrage et les lots d'intégration | une seule clé par opération |
| 2 | Ligne `ApiToken` | révocation d'un jeton, ouverture d'une délégation |
| 3 | Lignes `User` (salarié visé) | par identifiant croissant ; sert de portail pour tout ce qui concerne ce salarié |
| 4 | Lignes `Account` | **toujours en une seule requête** `ORDER BY accounts.id` : le compte de la personne, le compte de connexion du salarié visé, les comptes informatique actifs que l'on retire |
| 5 | Lignes `PasswordResetToken` d'un compte | **après** son compte : désactivation, suppression, réinitialisation par lien (`POST /auth/reset`), demande de lien (`POST /auth/forgot`) |
| 6 | Lignes `Confirmation` | par identifiant croissant ; le crochet `_fin_automatique_des_delegations` les prend après les comptes |
| 7 | Lignes métier : `Asset`, `AssignmentAsset`, `Assignment`, `Besoin`, `Ticket`, `RevueAcces`, `Application`, `Setting`... | par identifiant croissant ; la ligne `RevueAcces` vient après les comptes ; `POST /assignments/{id}/sign` verrouille `User` (rang 3) puis `Asset` (`ORDER BY id`), `AssignmentAsset` et `Assignment` avant de recontrôler l'état |
| 8 | Verrou consultatif de la chaîne d'audit (`pg_advisory_xact_lock(4_100_841)`) | **feuille stricte** : pris uniquement par `audit_chaine.ecrire_entree` (après `flush` des écritures métier et des crochets) et `purge.purger_audit` (après la suppression des lignes, pour ne pas bloquer le journal pendant la partie longue) ; aucun verrou de rang 1 à 7 n'est jamais acquis après lui, et aucun appel à `audit()` sur le pool annexe n'est fait avant le `commit` d'une transaction tenant ce verrou |

Les verrous de rang 1 à 4 sont pris **avant** la ligne `Confirmation` au clic (`confirmations.valider`) pour tout genre dont l'action peut désactiver ou supprimer un compte ou révoquer un jeton : comptes et entités, départs, clôtures, remises, constats de non-restitution, suppressions de salariés, annulation d'un import. Les autres genres ne touchent à aucun compte : leur ligne `Confirmation` est la seule verrouillée. La lecture qui permet de les déterminer (appartenance, périmètre, `404` neutres) se fait sans verrou, puis chaque action relit et recontrôle l'état sous verrou.

**Limites connues.** Un compte de connexion rattaché à un salarié *pendant* l'attente du verrou est verrouillé à son tour, après les autres (seule entorse à l'ordre, fenêtre très étroite). Les chemins qui prennent des actifs avant le compte d'un salarié (restitution, constat de non-restitution) tiennent d'abord la ligne `User` de ce salarié : deux opérations sur des salariés différents ne partagent ni actif ni compte.

**Précisions de relecture.**
- Le verrou consultatif `4_100_831` est pris **en premier et une seule fois** par transaction (il est ré-entrant : un second appel dans la même transaction ne bloque pas). Il ne sérialise que les clics `/v1` des comptes, jetons et entités entre eux ; l'écran (`PUT /auth/accounts/{id}`, révocation d'un jeton) et les départs ne le prennent pas : leur sûreté repose sur l'ordre des verrous de ligne ci-dessus, qui est le même partout.
- Tous les endroits qui verrouillent des lignes `ApiToken`, `User`, `Account`, `PasswordResetToken`, `Confirmation` ou `RevueAcces` ont été relevés : écran des comptes, révocation et ouverture de délégation, départs, clôtures, remises, suppression de salariés (écran, `/v1`, lot, purge RGPD, annulation d'un import), réinitialisation de mot de passe (par lien et par demande), crochet `_fin_automatique_des_delegations`, clôture et décisions de revue (`RevueAcces`, rang 7). La purge RGPD et l'annulation d'un import prenaient les comptes un à un : elles passent désormais par `ordre_verrous.verrouiller_salaries_et_comptes`.
- **Hors de l'ordre, faute d'effet pratique** : la connexion SSO ou LDAP d'un compte demandeur supprime ses liens de réinitialisation dans la même écriture que la mise à jour du compte (le compte est écrit avant ses liens) ; `change_token_usage` et `change_token_mode` lisent le jeton sans verrou et ne verrouillent aucun compte. À reprendre si l'un de ces chemins devait verrouiller un compte avant un lien.
- **Table feuille `revoked_tokens` (`auth.revoquer_jeton` et `auth.purger_jetons_revoques`)** : lors d'une déconnexion (`POST /auth/logout`, unique appelant de `auth.revoquer_jeton`, sans verrou en amont), les éventuelles délégations actives liées au `jti` sont fermées en premier (`confirmations.fermer_delegations_pour_jti`, rangs 4 `Account` puis 6 `Confirmation`, avec relecture des délégations une fois le compte verrouillé), avant la purge bornée en une requête SQL (`DELETE ... WHERE jti IN (SELECT ... ORDER BY expire_le, jti LIMIT 500 FOR UPDATE SKIP LOCKED)`) et l'insertion idempotente (`INSERT ... ON CONFLICT (jti) DO NOTHING`). Aucun verrou global ni verrou de rang supérieur n'est pris ; `revoked_tokens` reste une table feuille. `auth.revoquer_jeton` ne fait rien (ni purge, ni écriture, ni accès à la base) pour un jeton absent, invalide ou expiré, et `POST /auth/logout` rejoue une fois une erreur de base (interblocage, délai de verrou) avant de répondre `503` avec le cookie effacé. La même requête bornée `LIMIT 500 FOR UPDATE SKIP LOCKED` est aussi exécutée toutes les 5 minutes par `auth.purger_jetons_revoques` dans le planificateur (`reminders.tick`, sous le verrou consultatif `reminders.LOCK_KEY` en multi-instances), dans une transaction courte et isolée sur la seule table feuille `revoked_tokens`, sans aucun verrou de rang inférieur. Les autres fermetures de session (changement de mot de passe, désactivation, révocation d'un jeton API) passent par le crochet `before_flush` de `confirmations.py`, sous l'ordre déjà tenu par leur appelant.

**Pour ajouter un verrou** : se placer dans ce tableau, ne jamais verrouiller un rang plus haut après un rang plus bas, trier les identifiants quand il y en a plusieurs, relire l'état après le verrou (`populate_existing`), et ajouter un test d'ordre (`backend/tests/test_ordre_verrous_confirmations.py`) et, si deux requêtes peuvent se croiser, un essai déterministe comme `tests/verrous_departs_check.py` ou `tests/multi_instances_check.py`.

## Déploiement en production : liste de contrôle

1. Copier `.env.example` en `.env` et renseigner **`POSTGRES_PASSWORD`** et **`KIKAN_SECRET_KEY`**
   (`python -c "import secrets; print(secrets.token_urlsafe(48))"`), puis `KIKAN_ENV=production`.
2. Premier démarrage : récupérer le mot de passe initial (`docker compose logs api | grep "COMPTE INITIAL"`),
   se connecter, puis le changer depuis **Mon compte**. Créer ensuite des comptes **nominatifs** (un par personne).
3. Tablette de signature sur le réseau local : définir `KIKAN_BIND` (adresse IP du serveur) et
   `KIKAN_TLS_SAN` (ex. `DNS:kikan.exemple.local,IP:192.168.1.10`) **avant** le premier démarrage, ou monter le
   certificat de l'organisation (`kikan.crt` et `kikan.key`) dans le volume `kikan_webcerts`. Un certificat
   auto-signé affiche un avertissement tant que son certificat n'est pas installé comme approuvé sur la tablette.
4. Ne jamais publier le port de l'API (8080) ni celui de la base hors de la machine.
5. Mettre en place la **sauvegarde chiffrée** et la tester en restaurant (voir [docs/SAUVEGARDE.md](docs/SAUVEGARDE.md)).
6. Un pare-feu doit limiter l'accès aux seules machines de l'informatique et des RH.
7. Renseigner `KIKAN_PUBLIC_URL` (adresse HTTPS) pour les liens des e-mails et « Mot de passe oublié ? ». Le détail pas à pas est dans le [guide d'installation](docs/INSTALLATION.md).

## Risques acceptés et limites connues

- **Texte de la charte (aide à la lecture, `GET /policies/{id}/texte`) et PDFium** : PDFium ouvre un PDF déposé et n'est pas
  thread-safe. Mesures : (1) l'**extraction du texte tourne dans un sous-processus** (`backend/app/charte_texte_worker.py`,
  `python -I`) à **délai dur de 10 s de bout en bout** (horloge, démarrage compris, puis arrêt effectif du processus ; même limite de temps
  processeur sous Linux), **espace d'adressage limité à 1 Go** (Linux), **environnement réduit** (aucun secret de l'API), PDF sur
  l'entrée standard, **sortie lue par blocs et refusée au-delà de 16 Mo** (processus tué, sortie d'erreur jetée), puis **revalidée
  par le parent** (nombre de pages cohérent, une entrée par page, bornes par page et au total) ; **deux traitements au plus** à la
  fois, attente d'une place bornée à 2 s puis **503 neutre avec `Retry-After`** sur toutes les routes (gestionnaire global de
  `ServiceSature` : jamais un 400/422 de dépôt ni un 500) ; le **contrôle de rendu au dépôt** (`check_renders`) tourne dans le même
  sous-processus et sous les mêmes places : chaque étape occupe un fil **13 s au plus** (2 s d'attente d'une place + 10 s d'échéance + **une seule
  seconde** partagée pour récolter le processus tué et fermer sa sortie) et jamais plus de deux places de traitement. Sous Linux le
  sous-processus a son **propre groupe de processus**, tué en entier à l'arrêt (aucun fils orphelin). **La place n'est rendue que
  lorsque le processus est confirmé mort (`poll()` non nul), en un seul point du code (`_PlaceTraitement.rendre_si_mort`), quelle que soit la sortie (normale, délai, exception de kill, wait, poll, lecture ou de fil)** : s'il reste bloqué après le kill, un fil de fond le récolte puis rend la place, et
  entre-temps les requêtes suivantes reçoivent le 503 neutre (pas d'accumulation de processus). Un échec de l'arrêt (kill qui lève) ne court-circuite pas la récolte ; si le fil de fond ne peut pas démarrer, une dernière récolte directe de 1 s est tentée (jusqu'à 14 s pour cette étape dans ce cas extrême) et, si le processus reste vivant, **la place n'est jamais rendue** (fail-closed : l'extraction reste en 503 jusqu'au redémarrage de l'API plutôt que d'accumuler des processus) ; Un dépôt par l'écran enchaîne
  **deux étapes** (contrôle de rendu, puis, après l'enregistrement, extraction pour l'avertissement, abandonnée sans erreur si les
  places sont saturées) : **26 s au plus** de traitement PDFium par dépôt écran, 13 s pour un dépôt `/v1` (sans avertissement) ; (2) le **seul usage de PDFium qui reste dans le processus de l'API** (rendu des pages en image,
  aperçus du modèle) passe par un **verrou unique** à attente bornée de 5 s (503) ; (3) fichier source limité à `KIKAN_MAX_CHARTE_MB` (10 Mo par défaut) ; PDF normalisé
  (celui du contrôle de rendu et de l'extraction, qu'un petit Word peut rendre plus gros) refusé au-delà de **60 Mo**, la limite du
  convertisseur ; 60 pages, 20 000 caractères par page, 400 000 au total. **Limite connue (non recodée)** : le PDF entier est
  lu en mémoire par la requête **avant** qu'elle obtienne une place de traitement (la lecture sert aussi à vérifier son empreinte) :
  jusqu'à 60 Mo par requête en attente, soit au plus quelques centaines de Mo pour les requêtes simultanées de l'API (places HTTP
  bornées, `db.py`) pendant au plus 2 s d'attente ; ces routes sont réservées au rôle informatique (texte, dépôt) ou aux comptes
  autorisés à voir la charte (pages) et le PDF vient d'un dépôt de ce rôle ; (4) la connexion à la base est rendue au pool avant
  la lecture du stockage et l'extraction. **Modèle de menace** : le PDF vient d'un dépôt réservé au rôle informatique, reconstruit
  (pages seules) puis contrôlé à l'entrée ; l'attaquant visé est un PDF piégé déposé par erreur ou par un compte informatique
  compromis, qui chercherait à saturer le serveur (temps, mémoire, places de traitement). **Limites** : la durée d'un rendu de page
  dans le processus de l'API n'est pas interruptible (seule l'attente du verrou est bornée ; ce rendu existait avant ce lot) ; la limite mémoire et le
  temps processeur du sous-processus ne s'appliquent pas sous Windows (seul le délai dur s'applique) ; sans isolation par
  conteneur ou profil seccomp dédié, un défaut de mémoire de PDFium dans ce sous-processus s'exécuterait avec les droits de
  l'API (sans ses secrets d'environnement) ; le **texte extrait peut différer de ce que voit la personne** (texte blanc sur blanc,
  texte masqué ou superposé dans la zone visible, police mal encodée) : il n'est qu'une aide à la lecture, le PDF signé fait foi, et
  l'interface et la documentation le disent ; le texte est rendu échappé, jamais en HTML.
- **Révocation des jetons de session** : la **déconnexion révoque le jeton** (identifiant `jti` conservé dans la table
  `revoked_tokens` jusqu'à l'expiration du jeton, puis purgé) : une copie faite avant ne sert plus. Désactiver le compte,
  changer son mot de passe ou son rôle invalide tous ses jetons (le compte est revérifié à chaque requête). Limite : les
  sessions ouvertes **avant** la mise à jour qui introduit la révocation (migration `0022`) n'ont pas d'identifiant ; elles
  ne sont pas révocables individuellement et expirent d'elles-mêmes (durée de vie courte).
- **Surcharge de la base** : au-delà de 15 requêtes servies en même temps (valeur par défaut), les suivantes attendent ; une requête garde sa place jusqu'à la fin de ses tâches de fond (envoi d'e-mail compris : un serveur SMTP lent allonge cette durée) ou d'un téléchargement lent, et 15 requêtes longues simultanées (import, PDF) font attendre les autres (puis `503` après 30 s). Une requête abandonnée par son client pendant l'attente d'une place est quand même servie ensuite. Le débit `/v1` est limité par jeton (300 par minute), pas par adresse : plusieurs jetons, ou les sessions du navigateur, ne sont pas plafonnés ensemble. Une ligne d'audit dont l'écriture échoue (base indisponible, pool annexe saturé plus de 30 s) est perdue et signalée dans les journaux du conteneur (« Echec d'ecriture du journal d'audit »), comme avant.
- **Limiteur de tentatives de connexion** : désormais partagé en base PostgreSQL (`login_attempts`, clés HMAC-SHA-256) entre les instances de l'API, avec repli en mémoire si la base est indisponible. Les compteurs de débit `/v1` et de plafonnement des refus d'audit restent en mémoire par processus.
- **Pas d'authentification multifacteur en local.** Le SSO Microsoft 365 (facultatif) délègue la MFA au tenant ; les comptes
  locaux sont alors un secours. Une MFA locale (TOTP) reste prévue pour ces comptes de secours (E1).
- **SSO : session ouverte non révoquée par Entra.** Retirer quelqu'un d'Entra ne ferme pas sa session Kikan en cours ; elle expire
  (durée réglable de 30 minutes à 12 heures). Désactiver le compte dans Kikan la coupe aussitôt. Penser au renouvellement du secret
  du client Microsoft (24 mois au maximum) : un secret expiré arrête la connexion SSO (les comptes de secours restent utilisables).
- **Certificats auto-signés** (TLS et scellement des PDF) : valides techniquement, affichés « non approuvés » tant
  que la racine de l'organisation n'est pas installée sur les postes. Le certificat de scellement se remplace par un certificat
  d'AC avec sa chaîne (procédure dans [docs/INSTALLATION.md](docs/INSTALLATION.md), étape 8) ; la révocation du certificat
  (CRL, OCSP) n'est pas embarquée dans le PDF, et la validation à long terme demande l'horodatage (`KIKAN_TSA_URL`).
- **Horloge du serveur : détection, pas preuve.** Le contrôle de dérive SNTP (`KIKAN_HORLOGE_SERVEURS`) signale une horloge fausse, mais ne remplace pas une preuve de date opposable (horodatage RFC 3161 par une autorité tierce, facultatif). Il est inactif tant qu'aucun serveur n'est indiqué, ne règle jamais l'horloge, ne bloque rien, et le protocole NTP n'est pas authentifié : un attaquant placé sur le réseau entre Kikan et le serveur de temps peut fausser l'écart affiché (d'où l'usage de plusieurs serveurs, dont la médiane est retenue, de préférence internes).
- **Clé privée du scellement non chiffrée** dans son volume (protégée par les droits `0600`). Un coffre ou un HSM est
  recommandé pour un usage à forte valeur probante.
- **Journal d'audit chaîné (HMAC-SHA-256) et export SIEM : limites résiduelles** : chaque entrée est chaînée par HMAC-SHA-256 (`KIKAN_AUDIT_HMAC_KEY`, ou clé dédiée dérivée de `KIKAN_SECRET_KEY`) et les purges RGPD consignent un point d'ancrage signé (`audit_ancres`). Toute modification, insertion ou suppression intermédiaire est détectée (`GET /audit/integrite`, `GET /v1/audit/integrite`, `python -m app.audit_chaine`). Limites connues : (1) un administrateur qui possède à la fois l'accès complet à la base **et** la clé HMAC (`KIKAN_AUDIT_HMAC_KEY` / `KIKAN_SECRET_KEY`) peut recalculer la chaîne ; (2) sans export externe, une troncature propre des toutes dernières entrées (en queue de table) reste indétectable localement ; (3) l'export SIEM syslog RFC 5424 fonctionne au mieux (file bornée en mémoire, asynchrone, non bloquant) afin qu'une panne SIEM ne bloque jamais Kikan : les événements perdus en cas de saturation ou de panne sont comptabilisés et signalés. (4) la purge RGPD scelle l'état de la tête de chaîne au moment où elle est faite (ancre signée) mais ne vérifie pas les lignes qu'elle supprime : une altération survenue dans la fenêtre purgée n'est plus détectable ensuite (lancer `python -m app.audit_chaine` avant une purge pour la contrôler) ; (5) si toutes les lignes chaînées sont supprimées alors qu'il reste des lignes antérieures à la migration `0040` (ou qu'aucune purge n'a laissé d'ancre), l'état redevient `non_chaine` sans alerte : relever de temps en temps `dernier_seq` (`GET /audit/integrite`) et le comparer, comme la troncature de queue, au dernier numéro reçu par le SIEM (champ `seq`) ; (6) pendant une mise à jour où deux versions de l'API écrivent en même temps, une ligne écrite par l'ancienne version est signalée `ligne_non_chainee` (fausse alerte : redémarrer proprement toutes les instances) ; (7) la vérification relit tout le journal (coût proportionnel à sa taille) : elle n'est pas faite à chaque requête ; (8) l'export SIEM d'une entrée annulée n'a jamais lieu, mais l'annulation d'un point de sauvegarde peut priver le SIEM d'entrées déjà validées dans la même transaction (la base reste la référence). Pour une preuve renforcée contre un administrateur local, activer l'export SIEM en TLS (`KIKAN_SIEM_PROTOCOLE=tls`) vers un collecteur indépendant. Changer la clé HMAC invalide la vérification des empreintes antérieures : archiver et vérifier la chaîne avant toute rotation.
- **Événements sortants (webhooks) : limites résiduelles** : livraison non garantie (file mémoire, perte à l'arrêt, à la saturation ou après épuisement des tentatives, signalées par compteur et journal d'audit) ; le secret et l'URL (dont le chemin peut être secret) sont dans l'environnement du conteneur : protéger `.env` ; le récepteur doit lui-même vérifier la signature, la fenêtre et l'identifiant d'événement, sinon le rejeu reste possible de son côté ; un destinataire compromis apprend les types et références d'événements, rien de plus ; la liste blanche ne remplace pas la politique `KIKAN_CONNECTEURS_RESEAU_PRIVE`.
- **Analyse des images de conteneurs à titre informatif** : Trivy tourne dans la CI mais ne bloque pas la publication ; les images de base sont figées par empreinte et mises à jour par Dependabot. La limitation de débit porte sur la connexion, le mot de passe oublié et l'API d'import, pas sur le reste de l'API.
- **La signature manuscrite est une donnée personnelle** : elle figure dans le PDF scellé, donc dans le stockage choisi (volume,
  partage SMB ou WebDAV). Protéger l'accès à ce stockage et appliquer la durée de rétention RGPD (purge : [docs/RGPD.md](docs/RGPD.md)).
- **Les sauvegardes conservent les données purgées jusqu'à leur expiration** (30 jours, puis une par mois pendant un an) : c'est une limite
  assumée et à documenter auprès du DPO. Après une restauration, relancer la purge pour retirer de nouveau les salariés arrivés à échéance.
- **Unicité du numéro de série et de l'identifiant interne sur toute la base** : un refus de doublon (`409` sur les routes internes, ligne en erreur à l'import,
  résultat `refuse` sur `/api/v1`) indique à un appelant limité à une entité qu'un matériel portant cette valeur existe ailleurs. Le refus ne
  reprend que la valeur saisie, jamais l'identifiant, l'entité ni la fiche du matériel existant (`tests/perimetre_parc_check.py`). Aujourd'hui,
  seuls l'informatique (globale) et les jetons d'API peuvent créer du matériel. Sur `/api/v1`, le motif est le même texte neutre, que la
  valeur soit prise dans le périmètre de l'appelant ou ailleurs, sans identifiant ni entité de la fiche existante : « Numéro de série déjà
  utilisé », « Identifiant interne déjà utilisé », et pour un salarié « Matricule déjà utilisé » ou « E-mail déjà utilisé »
  (`tests/perimetre_parc_check.py`, `tests/api_check.py`).
- **Journaux d'accès et identifiants externes** : un `id_externe` figure dans le chemin des routes `/v1` (`PUT /v1/users/{id_externe}`)
  et peut être nominatif (adresse e-mail, nom) si le système appelant le choisit ainsi. Kikan n'écrit que le **gabarit de la
  route** dans le journal d'audit (conservation longue) et dans le journal d'accès du conteneur API, sans chaîne de requête, y
  compris pour un chemin écrit avec plusieurs barres en tête (`//v1/...`) ; le gabarit retenu est celui de la méthode HTTP. Le
  journal d'accès de **Nginx** (conteneur `web`, sortie standard, format `combined`) garde en revanche le chemin complet. À
  traiter à l'installation, au choix : (1) un format sans chemin pour `/api/v1/`, par exemple
  `map $uri $kikan_uri { ~^/api/v1/ "/api/v1/..."; default $uri; }` puis
  `log_format kikan '$remote_addr - [$time_local] "$request_method $kikan_uri" $status $body_bytes_sent';` et
  `access_log /dev/stdout kikan;` dans `frontend/nginx.conf` ; (2) une rotation courte des journaux Docker
  (`logging: driver: json-file, options: {max-size: "10m", max-file: "3"}` dans un `docker-compose.override.yml`) ; (3) des
  identifiants externes non nominatifs côté système appelant (numéro RH, identifiant technique), ce qui reste la meilleure
  pratique. Les journaux Docker ne sont pas purgés par Kikan.
- **Recherche hors de l'adresse** : un terme de recherche nominatif (nom, prénom, matricule) ne passe jamais dans l'adresse d'une
  route interne, où il finirait dans les journaux d'accès (Nginx, uvicorn) et l'historique du navigateur. Recherche dans une revue
  d'accès : `POST /revues/{id}/lignes/recherche`, terme dans le corps (une lecture : mêmes droits qu'un `GET`, pas de ligne
  d'audit). Liste des salariés : recherche faite dans le navigateur sur la liste déjà autorisée ; `GET /users?q=` est refusé
  (`400`). Liste des tickets (informatique) : `POST /tickets/recherche`, terme dans le corps (une lecture, pas de ligne d'audit) ;
  `GET /tickets?q=` est refusé (`400`). Testé avec un serveur uvicorn réel (`tests/revue_check.py`, `tests/tickets_recherche_check.py`)
  et dans le navigateur (`02-postes-salaries.spec.js`, `15-support.spec.js`).
  Reste connu : `GET /search?q=` (palette Ctrl K, remplacé par `POST /palette` dans une PR en cours) et `GET /v1/users?recherche=`
  (contrat `/v1` : chaîne de requête retirée du journal d'uvicorn, gardée par Nginx, voir le point précédent).
- **Assistant : refus d'unicité** : un assistant (comme tout jeton) apprend qu'un matricule, un e-mail ou un numéro de série existe
  ailleurs quand Kikan refuse un doublon (texte neutre ci-dessus), simulation comprise ; c'est la contrepartie de l'unicité sur
  toute la base. Exception : l'e-mail ou le matricule d'une fiche rattachée à un compte Kikan est refusé avant tout contrôle
  d'unicité (`PATCH /v1/users`), même réponse que la valeur soit libre ou prise. Les `id_externe`, eux, sont propres à chaque
  personne qui délègue et ne révèlent plus rien.
- **Unicité de l'e-mail d'un salarié** : le matricule a un index unique en base (sans casse) ; l'e-mail n'en a pas, car des
  doublons anciens peuvent exister. Toute écriture d'un e-mail ou d'un matricule de salarié (écran, imports CSV et GLPI,
  `PUT /v1/users`, lot `/v1`, arrivée et correction `/v1`, clic de confirmation) prend d'abord le même verrou consultatif de
  transaction (`integration.verrouiller_identifiants`, une fois pour tout le lot, dans un ordre fixe : pas d'interblocage), puis
  vérifie que la valeur est libre : deux écritures simultanées passent l'une après l'autre et la seconde est refusée, ignorée ou
  liée à la fiche existante. Un e-mail inchangé n'est pas contrôlé (un doublon ancien reste modifiable). Une écriture faite
  hors de l'application (SQL direct, restauration) n'est pas couverte. Prévu plus tard : un index unique sur `lower(email)`, après avoir traité les doublons existants,
  repérés par `SELECT lower(email), count(*), array_agg(id) FROM users WHERE email IS NOT NULL AND email <> '' GROUP BY lower(email)
  HAVING count(*) > 1;`.
- **Double clic et appels simultanés** : remise, signature et restitution verrouillent les lignes concernées (`SELECT ... FOR UPDATE`) ; le second appel
  reçoit 409 ou 400 et ne crée ni doublon ni second PDF (`tests/verrous_check.py`).
- **Service de conversion Word** : LibreOffice traite des fichiers déposés par l'informatique. Il est isolé (aucun réseau externe,
  aucun secret, système de fichiers en lecture seule) ; une faille de LibreOffice resterait donc confinée à ce conteneur.
  Maintenir l'image à jour (`docker compose build --pull converter`) et la retirer si les chartes Word ne sont pas utilisées.
- **Adresses des serveurs GLPI, SMTP, SIEM et des webhooks** : le filtre (`backend/app/netguard.py`) refuse les adresses link-local, multicast,
  non spécifiée et de métadonnées cloud ; par défaut (`KIKAN_CONNECTEURS_RESEAU_PRIVE=autoriser`), il permet les réseaux privés et le bouclage (cas normal d'un GLPI, relais SMTP, collecteur SIEM ou destinataire de webhook interne), et `KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser` les rejette pour un déploiement vers des serveurs externes. L'adresse IP résolue et vérifiée est épinglée pour la connexion directe (GLPI sans proxy, SMTP et SIEM UDP/TCP/TLS), empêchant le changement d'adresse DNS entre le contrôle et l'appel. Lorsque `KIKAN_GLPI_PROXY` est défini, la résolution finale dépend du proxy configuré par l'administrateur. Seul un compte informatique règle GLPI et SMTP, et seul `.env` règle le SIEM.
- **Identifiants du partage dans `.env`** (SMB ou WebDAV) : utiliser un compte de service dédié, limité au seul
  dossier de Kikan, et protéger le fichier `.env` (droits restreints, sauvegardes chiffrées).
- **En-tête `X-Real-IP` et `KIKAN_TRUSTED_PROXIES`** : `client_ip()` (seule lecture de l'adresse du client) n'accepte `X-Real-IP` que si l'adresse IP de l'en-tête est valide et provient d'un proxy de confiance. Par défaut (variable vide), c'est le **seul conteneur `web`** de la pile (nginx), retrouvé par son nom dans le DNS de Docker. `none` ignore toujours `X-Real-IP` ; une liste d'adresses, de CIDR ou de noms est aussi acceptée ; `reseaux-prives` rétablit l'ancien défaut.
  - **Ce qui est fermé** : avec l'ancien défaut (réseaux privés), la passerelle Docker (la machine hôte par le port `127.0.0.1:8080`) et les autres conteneurs de la pile pouvaient poser `X-Real-IP`, donc se faire passer pour l'adresse autorisée d'un jeton local s'ils en avaient le secret. C'est désormais ignoré ; `tests/proxy_confiance_check.sh` le vérifie sur une pile complète.
  - **Avertissement au démarrage** si la configuration est trop large (réseau qui contient la passerelle Docker, ou plus large qu'un `/24` en IPv4 ou un `/64` en IPv6).
  - **Conséquence si nginx n'est pas reconnu** (conteneur renommé, nginx sur une autre machine) : toutes les IP clientes deviennent celle de Nginx et la limite de connexion par IP devient globale ; les jetons locaux sont refusés (échec sûr). Indiquer alors le nom ou l'adresse exacte du proxy.
  - **Risque résiduel** : un nom résolu par le DNS de Docker ne peut être usurpé que par qui pilote Docker sur l'hôte (déjà maître de la pile). En production, ne jamais exposer le port `8080` hors de la machine.

## Vérifier la sécurité

**Le plus simple** : `bash tests/run_all.sh` rejoue toutes les suites (la liste ci-dessous détaille les principales) (`--avec-sauvegarde` ajoute la sauvegarde de bout en bout). Il crée sa **propre pile de test**
(projet Docker `kiktest`, conteneurs `kiktest-*`, port 8081, base à part) : les tests créent des données marquées `ZZ…` et effacent des réglages (e-mails, GLPI...), donc ils ne
doivent **jamais** viser votre instance. La CI GitHub fait de même à chaque envoi.

Les commandes suivantes détaillent chaque suite à la main ; elles s'exécutent dans le conteneur de l'API : remplacez `kikan-api` par **`kiktest-api`** (pile de test),
jamais par le conteneur de votre instance.

```bash
# Tests offensifs : jetons falsifiés, contournement de rôles, injections, force brute, CORS, audit...
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/security_check.py

# Non-régression fonctionnelle des flux métier (remise signée, départ, RGPD, import...)
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/functional_smoke.py

# Audit des dépendances Python (le même contrôle existe côté front avec `npm audit`)
docker run --rm -v "$PWD/backend/requirements.txt:/r.txt:ro" -v "$PWD/tests/audit_deps.py:/a.py:ro" python:3.12-slim python /a.py
# ... et des dépendances de test (pytest), jamais installées dans l'image de production
docker run --rm -v "$PWD/backend/requirements-dev.txt:/r.txt:ro" -v "$PWD/tests/audit_deps.py:/a.py:ro" python:3.12-slim python /a.py

# Tests unitaires du backend (pytest, sans base ni réseau) : nommage des PDF, bornes de longueur, garde des serveurs sortants (netguard)
bash tests/run_all.sh pytest_backend

# Intégrité des données : unicité garantie par la base (créations simultanées, casse, valeurs vides), longueurs maximales
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/integrite_check.py

# Journal d'audit : pagination (limit, offset, X-Total-Count), tri sur 6 colonnes, refus des paramètres invalides, injection dans le tri
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/audit_pagination_check.py

# Journal d'audit chaîné (HMAC-SHA-256), /audit/integrite, /v1/audit/integrite, concurrence sans interblocage et export SIEM
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/audit_chaine_check.py

# Cloisonnement par entité : étanchéité de chaque route pour des comptes RH et lecture limités, inventaire des routes
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/scope_check.py

# Périmètre sur le parc : suggestions de marques et de modèles, import CSV et annulation d'un lot, gestion des entités, hiérarchie importée, refus de doublon sans détail
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/perimetre_parc_check.py

# Sauvegarde et restauration de bout en bout (depuis la machine hote ; restauration dans des conteneurs jetables)
python tests/backup_check.py

# SharePoint et DocuWare : faux services intégrés (une exécution par moteur ; voir l'en-tête du script)
docker compose -f docker-compose.yml -f tests/storage-sharepoint.override.yml up -d api
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/documents_check.py

# API d'import par jetons : droits, périmètre, idempotence, conflits, simulation, débit
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/api_check.py

# Concurrence /v1 : rafales de 30 et 100 requêtes simultanées sans 5xx ni interblocage du pool, connexions bornées, une ligne
# d'audit par requête (succès, simulation annulée, refus 403, erreur 422)
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/pool_check.py

# Couverture de l'API /v1 : toute route de l'application a un équivalent /v1, une exclusion justifiée ou un lot (docs/API.md)
docker exec -i kikan-api sh -c 'cat > /tmp/kikan-couverture-v1.yml' < docs/api/couverture-v1.yml
docker exec -i kikan-api python - < tests/api_couverture_check.py

# Contrat OpenAPI /v1 : fichier commite identique a l'export, droits et erreurs documentes, ni exemple ni URL ni donnee personnelle ;
# relance avec KIKAN_ENV=production (tests/production.override.yml) : /openapi.json, /docs et /redoc repondent 404
docker exec -i kikan-api sh -c 'cat > /tmp/kikan-openapi-v1.json' < docs/api/openapi-v1.json
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/openapi_v1_check.py

# Référentiels /v1 : droit referentiels_lecture (403), type inconnu (404), périmètre des entités, version, ETag et 304, aucun jeton dans le journal
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/referentiels_check.py

# Mode strict des jetons : valeur hors référentiel refusée (liste inchangée), injection de libellé, jeton souple conservé
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/mode_strict_check.py

# Jeton assistant et confirmation prouvée : délégation, simulation, clic, refus, rejeu, autre compte, audit à deux identités
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/confirmation_check.py

# Durcissement de l'assistant : demande de poste au nom du délégant, journal sans id_externe, contenu normalisé (BiDi refusé),
# opération lier, pas d'oracle de périmètre, plafonds, fin des délégations à la déconnexion et aux révocations
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/confirmation_durcissement_check.py

# Connecteur GLPI : faux GLPI intégré (voir docs/GLPI.md pour la version contre un vrai GLPI)
docker compose -f docker-compose.yml -f tests/glpi-test.override.yml up -d api
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/glpi_check.py

# Besoins de matériel : souhaits RH et gammes, suivi réservé à l'informatique, cycle de vie, solde par la remise, purge
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/besoins_check.py

# E-mails : faux serveur SMTP, destinataires cloisonnés, doublons, pannes, planificateur
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/mail_check.py

# Signature manuscrite : images invalides ou piégées, nom non falsifiable, preuves, PDF scellé, restitution
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/signature_check.py

# Autocomplétion : recherche (casse, accents), classement, graphie canonique à la saisie et à l'import
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/catalogue_check.py

# Accès applicatifs dans l'accusé de remise : option, instantané figé, empreinte, preuve
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/acces_pdf_check.py

# Connexion Microsoft 365 : faux fournisseur d'identité (jetons hostiles, état, rejeu, rôles, liaison, secours). Prérequis : tests/sso-test.override.yml
docker compose -f docker-compose.yml -f tests/sso-test.override.yml up -d api
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/sso_check.py
docker compose up -d --force-recreate api

# Comptes : identifiant, mot de passe provisoire, changement imposé, révocation des sessions, garde-fous, audit
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/accounts_check.py

# Paramétrage : types, services, fusion, modèle de PDF et logo (image piégée), état du scellement, rôles, audit
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/parametres_check.py

# Modification et suppression : refus des suppressions utilisées, cohérence des statuts, hiérarchie, doublons, rôles, audit
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/crud_check.py

# Import et export Excel : équivalence avec le CSV, classeurs piégés (ZIP, XML, macros, liens), formules, export
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/xlsx_check.py

# Import CSV : simulation, tout ou rien, empreinte, encodages, fichiers hostiles, rôles, audit
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/import_check.py

# Chartes : fichiers hostiles (PDF piégé, bombe ZIP, macros), Word, Markdown, portées, annexe signée, altération
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/policy_check.py

# Stockage SMB et WebDAV : dépôt, relecture, intégrité, purge (serveurs de test jetables)
docker compose -f tests/storage-test-servers.yml up -d
#   puis, pour chaque backend, configurer l'API (voir tests/storage-test.override.yml) et lancer :
docker exec -i -e TEST_EXPECT_BACKEND=smb -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/storage_check.py
# Garde-fous : mauvais mot de passe, partage inexistant (délai), HTTP refusé, certificat inconnu...
docker exec -i kikan-api python - < tests/storage_guards.py
docker compose -f tests/storage-test-servers.yml down -v

# Verrous contre la double signature / double affectation / double restitution, et purge RGPD (quarantaine, GED, rappels)
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/verrous_check.py
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/purge_check.py
# Annulation d'un import (lots, garde-fous, ordre inverse)
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/import_annulation_check.py
# Revue des droits d'acces (anomalies, perimetre par entite, decisions, cloture scellee, retraits, rappels)
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/revue_check.py

# Mot de passe oublié : lien à usage unique, expiration, limitation, comptes SSO (prérequis : tests/reset-test.override.yml)
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/reset_check.py
# Session en cookie HttpOnly : attributs, CSRF, déconnexion, jeton Bearer toujours accepté
docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD='...' kikan-api python - < tests/session_cookie_check.py

# Schéma de la base : aucune dérive entre le modèle et les migrations
docker compose exec api alembic check

# Nettoyage des données de test : UNIQUEMENT sur la pile de test (le script efface aussi des réglages)
docker exec -i kiktest-db psql -U kikan -d kikan < tests/cleanup_test_data.sql
```

### Installation neuve vérifiée

Lors de la v0.1, les tests de sécurité et de non-régression ont été rejoués avec succès sur une **installation neuve**
en `KIKAN_ENV=production`, faite à partir d'un clone du dépôt en suivant le README : migrations appliquées depuis une
base vide, mot de passe initial aléatoire affiché une seule fois (y compris après un redémarrage), HTTPS et certificat
générés, `/docs` masqué, conteneurs non-root en lecture seule, refus de démarrer sans `POSTGRES_PASSWORD`.

Relancer ces vérifications après chaque mise à jour de dépendances : une montée de version peut introduire une
régression silencieuse (exemple rencontré : SQLModel exigeant des dates avec fuseau horaire).
