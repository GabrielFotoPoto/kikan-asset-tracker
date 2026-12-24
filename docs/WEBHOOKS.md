# Événements sortants (webhooks)

Version 1 (lot P15). Spécification d'origine : cadrage interne `cadrage-webhooks-p14.md` (décisions D3 oui, D8 alias non résoluble, D9 file mémoire). Désactivé par défaut ; réglé **uniquement** par variables d'environnement (section *Événements sortants* de `.env.example`, déclarées dans `docker-compose.yml`). Interface de lecture seule au lot P16 (section 8) ; événements de ticket : issue #747.

Mise en place : voir [INSTALLATION.md](INSTALLATION.md), section *Envoyer les événements sortants*. RGPD : voir [RGPD.md](RGPD.md), section *Événements sortants (webhooks)*.

## 1. Événements de la version 1

| Type | Quand | `reference` |
|---|---|---|
| `remise.signee` | le salarié a signé le procès-verbal de remise (signature d'une remise, ou remise du nouveau matériel d'un échange) | identifiant Kikan de la remise (celui de `GET /v1/remises/{id}`), en chaîne : `"1234"` |
| `restitution.signee` | restitution signée, totale ou partielle (restitution, ou partie « ancien matériel » d'un échange) | identifiant de **chaque** remise concernée : un événement par remise touchée, plafonné à 50 par action (au-delà : pas envoyé, nombre journalisé) |
| `depart.declare` | départ déclaré ou date de sortie corrigée (résultat *modifié* seulement ; jamais *inchangé*, jamais en simulation) | **alias non résoluble** de l'identifiant interne du salarié (décision D8) : HMAC-SHA256 de la clé `KIKAN_SECRET_KEY` (celle de l'authentification, pas le secret des webhooks) ; stable pour un même salarié tant que cette clé ne change pas (**absente ou trop courte hors production : une clé aléatoire est générée à chaque démarrage, les alias changent à chaque redémarrage** ; en production, le démarrage est refusé) ; ni l'identifiant interne, ni le matricule |
| `depart.cloture` | salarié passé *sorti* (clôture manuelle, constat de non-restitution compris, ou clôture automatique quand il ne détient plus rien) | idem |
| `ticket.cree` | ticket créé, quel que soit le canal (écran, portail, `/v1`, mail) ; un mail regroupé dans un ticket ouvert ne crée rien | référence du ticket : `"TKT-2026-0042"` |
| `ticket.statut_modifie` | passage à un statut non final, y compris la reprise automatique d'un ticket en attente sur la réponse du demandeur | référence du ticket |
| `ticket.clos` | ticket fermé ou annulé, clôture automatique comprise (remplace `ticket.statut_modifie`) | référence du ticket |

### Événements de ticket

- **Activation** : les trois types ne partent que s'ils sont cités dans `KIKAN_WEBHOOK_EVENEMENTS`. Une liste vide garde les quatre types des remises et des départs.
- **Exclus** : ticket ayant un niveau de sécurité (`signale`, `incident`, `sans_suite`), nature de signalement de sécurité, suspicion d'hameçonnage ou de vol non écartée (mails suspects), correctif de sécurité, ticket anonymisé. La décision porte sur l'état du ticket à la fin de la transaction ; si cet état ne peut pas être vérifié, aucun événement de ticket n'est envoyé : l'opération sur le ticket est tout de même validée et le journal le signale. Un ticket qui devient exclu après un envoi ne produit plus rien, sans rappel de ce qui est parti.
- **Références** : elles se suivent ; un trou dans la numérotation peut laisser deviner au destinataire qu'un ticket exclu existe.
- **Destination unique** : la même adresse reçoit les références de **toutes les entités**. Le détail lu par `/v1` reste limité à la portée du jeton (hors portée : `404`).
- **Plafond** : 50 événements par action. Au-delà (clôture automatique massive, par exemple), le reste n'est pas envoyé et une ligne de journal donne le nombre non envoyé, sans référence.
- **Non envoyés** : commentaires, changement d'assigné, de criticité ou de nature.

Sont exclus (v1) : création d'une remise non signée, événements d'audit génériques, connexions et échecs d'authentification (ils vont au SIEM). L'outil destinataire retrouve le détail en appelant l'API `/v1` avec **son propre jeton**, dans le cloisonnement de ce jeton.

**Rotation de `KIKAN_SECRET_KEY` et alias D8** : tourner cette clé change tous les alias ; les événements antérieurs restent vérifiables côté destinataire, mais ne se rattachent plus aux nouveaux. À planifier en connaissance de cause et en prévenant le destinataire. Hors production, une clé absente ou trop courte (moins de 32 caractères) est régénérée aléatoirement à chaque démarrage : les alias changent alors à chaque redémarrage (en production, l'API refuse de démarrer sans clé solide).

## 2. Processus d'émission (liste numérotée)

Diagramme BPMN 2.0 (draw.io) : [processus/webhooks-01-emission.drawio](processus/webhooks-01-emission.drawio) (pools *Kikan* et *Outil destinataire*, couloirs *Action métier* et *Fil d'envoi*). La liste numérotée ci-dessous le détaille :

1. **Fait métier** : le salarié signe une remise, une restitution, un échange ; un départ est déclaré ou clôturé ; un ticket est créé, change de statut ou est clos. La transaction métier (verrous, PDF scellé, écritures) se déroule normalement ; l'action déclare l'événement dans la transaction (`webhooks.declarer`), sans aucun appel réseau, aucune attente, aucun verrou.
2. **Commit** : à l'enregistrement de la transaction seulement (`after_commit`), l'événement est déposé dans la file mémoire bornée (`KIKAN_WEBHOOK_QUEUE_MAX`, défaut 500). Une transaction annulée ne dépose rien ; un point de sauvegarde annulé (simulation `/v1` comprise) n'annule que les événements déclarés dans ce point, ceux déclarés avant lui partent.
3. **File pleine** : l'événement excédentaire est **abandonné immédiatement** (jamais d'attente, jamais d'exception vers l'action métier), compté, un message au plus une fois par minute, entrée d'audit `webhook_abandon` **écrite par le fil d'envoi, jamais dans le fil de la requête** (une extinction brutale du processus peut perdre la dernière entrée en attente ; le journal applicatif, lui, garde la trace).
4. **Envoi** : un fil dédié (`kikan-webhook`) traite un événement à la fois : résolution unique et **adresse épinglée** par `netguard`, `POST` HTTPS signé, réponse lue au plus 4 Kio puis jetée. Succès = code 2xx.
5. **Nouvelles tentatives** : erreur réseau, délai dépassé, 5xx, 408, 429 (`Retry-After` plafonné à 60 s, **honoré sur 429 seulement**) : reprise après 5 s, 30 s, 120 s (variation de plus ou moins 20 %), même `id`, horodatage et signature recalculés ; durée totale plafonnée à 5 minutes. Échec définitif : 3xx, autres 4xx, certificat non vérifiable, refus `netguard`, réponse dépassant le plafond avant le statut. Après 3 échecs définitifs consécutifs, état *en échec* ; premier succès : retour à *normal* et audit `webhook_reprise`.
6. **Échec définitif** : compté, journalisé (motif court), entrée d'audit `webhook_echec_definitif` (plafonnée à une par minute). **L'événement n'est jamais réémis.**
7. **Arrêt de Kikan** : tentative de vidange pendant 2 secondes, puis le reste est perdu. Un arrêt n'interrompt pas une attente de reprise en cours (120 s au plus) : le fil termine sa reprise avant de s'arrêter.

## 3. Charge utile, en-têtes et vérification côté récepteur

`POST` vers l'URL configurée, six en-têtes (`Content-Type`, `User-Agent: Kikan-Webhook/1`, `X-Kikan-Event`, `X-Kikan-Delivery`, `X-Kikan-Timestamp`, `X-Kikan-Signature`), corps JSON compact UTF-8 toujours inférieur à 1 Kio :

```json
{"version":1,"id":"3f2b8c1e-5a47-4d0e-9b1a-7c6d2e8f4a10","type":"remise.signee","reference":"1234","survenu_le":"2026-12-04T09:15:30Z"}
```

Champs (liste fermée) : `version` (1), `id` (UUID v4, identique à chaque tentative), `type` (liste fermée), `reference` (1 à 64 caractères, `^[A-Za-z0-9._:-]+$`), `survenu_le` (UTC, secondes, suffixe `Z`, instant du commit de l'action). Signature : `v1=` + hexadécimal minuscule de `HMAC-SHA256(clé = KIKAN_WEBHOOK_SECRET, message = X-Kikan-Timestamp en décimal ASCII + "." + corps brut en octets)` ; l'horodatage est recalculé à chaque tentative.

Règles pour le récepteur :

1. Lire le **corps brut en octets** avant tout décodage JSON (une re-sérialisation change la signature).
2. Refuser (401) si `X-Kikan-Timestamp` est absent, non entier, ou écarté de plus de **300 secondes** de l'heure du récepteur (horloge synchronisée requise).
3. Recalculer la signature et la comparer **en temps constant**.
4. Mémoriser les `id` déjà vus (au moins 10 minutes) ; un doublon se traite comme un succès (2xx) sans refaire l'action.
5. Répondre 2xx en moins de 5 secondes, puis traiter ; le corps de réponse est ignoré par Kikan.

**Vecteur de test** (clé d'essai publiée, jamais utilisée en vrai) : secret `0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef`, `X-Kikan-Timestamp: 1796375735`, corps de 135 octets `{"version":1,"id":"3f2b8c1e-5a47-4d0e-9b1a-7c6d2e8f4a10","type":"remise.signee","reference":"1234","survenu_le":"2026-12-04T09:15:30Z"}`, signature attendue `v1=997418a21dc28f93837a1b2ef23d283dc962242f9d34e67a0cdaea83e04f4725`.

```python
import hashlib, hmac

def signer(secret: str, timestamp: int, corps: bytes) -> str:
    message = str(timestamp).encode("ascii") + b"." + corps
    return "v1=" + hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
```

## 4. Sécurité de l'envoi

Destination unique `https` (jamais d'identifiants ni paramètres ; `http` seulement pour essai local avec `KIKAN_WEBHOOK_ALLOW_HTTP=1`) dans une **liste blanche d'hôtes** (comparaison exacte en minuscules, `hôte` ou `hôte:port` ; un hôte nu autorise tous les ports), contrôlée par `netguard` : résolution unique, toutes les adresses vérifiées, **adresse épinglée** (pas de réouverture DNS), aucune redirection suivie, aucun proxy d'environnement, TLS 1.2 minimum avec certificat et nom d'hôte vérifiés (aucune option pour couper la vérification, `KIKAN_WEBHOOK_CA_BUNDLE` pour une autorité interne), échéance globale par tentative, réponse entière bornée à 16 Kio. L'URL (chemin compris) et le secret ne sont **jamais** journalisés, affichés ni audités ; au démarrage, une résolution DNS de contrôle (`getaddrinfo`) peut retarder légèrement le lancement sans jamais le bloquer.

## 5. Exemple n8n (essayé sur n8n 2.44.6, HTTP local)

Schéma : *Webhook (POST, option « Raw Body » activée)* -> *Code (vérifier signature, fenêtre, doublon)* -> *IF valide* -> *Respond to Webhook* en 200 -> *IF doublon* -> *Switch sur `type`* -> action ; branche invalide : *Respond to Webhook* en 401 ; branche doublon : *No Operation*, l'action n'est pas refaite (règle 4 du §3).

Points d'attention, vérifiés à l'essai réel (n8n 2.44.6, HTTP local) sauf mention contraire :
- le nœud Webhook doit conserver le **corps brut** (« Raw Body »), sinon la signature ne se recalcule pas ; n8n lit cette option dans `parameters.options` : `"options": {"rawBody": true}`. Écrite à la racine de `parameters`, elle est ignorée : le nœud Code n'a pas de corps brut, il échoue, et Kikan reçoit un `500` ;
- **un identifiant déjà vu ne doit pas relancer l'action** : le test sur `doublon` est placé **avant** le *Switch* (règle 4 du §3). Sans lui, deux envois du même `id` donnent deux exécutions de l'action ;
- `$env` est **bloqué par défaut** depuis n8n 2.0 dans les expressions et dans le nœud Code (`N8N_BLOCK_ENV_ACCESS_IN_NODE=true`) : le nœud Code de l'exemple échoue tant que la variable n'est pas mise à `false` (voir ci-dessous) ;
- `require('crypto')` est **refusé** dans le nœud Code tant que n8n n'est pas lancé avec `NODE_FUNCTION_ALLOW_BUILTIN=crypto` (constaté à l'essai réel, n8n 2.44.6) : la vérification échoue, Kikan reçoit un `500` ;
- secret par variable d'environnement n8n ou identifiant (« credential »), différente de celle de Kikan mais de même valeur ;
- **refus par défaut** : si `KIKAN_WEBHOOK_SECRET` est absent, vide ou de moins de 32 caractères côté n8n, tout envoi reçoit `401` ;
- mémorisation des `id` vus par `$getWorkflowStaticData('global')` avec purge au-delà de 10 minutes ;
- purge des exécutions n8n (`EXECUTIONS_DATA_PRUNE`, `EXECUTIONS_DATA_MAX_AGE`) : c'est la durée de conservation côté destinataire, à inscrire au registre ;
- répondre 2xx immédiatement avant les actions longues.

**Fichier importable : [WEBHOOKS-N8N.json](WEBHOOKS-N8N.json).** Il a été **importé et essayé sur n8n 2.44.6, en HTTP local** (Kikan avec `KIKAN_WEBHOOK_ALLOW_HTTP=1`, à ne jamais activer en exploitation) : signature vérifiée, doublon détecté, action non refaite. **Non essayés** : un destinataire HTTPS, le bouton « Envoyer un événement de test » de l'écran (§8), une autre version de n8n, un n8n à plusieurs instances ou en file d'attente. Le nom exact des paramètres et le comportement du nœud *Respond to Webhook* avant le *Switch* peuvent changer selon la version de n8n. L'exemple n'aiguille pas les types `ticket.*` : ajoutez leurs sorties avant de les activer.

**Accès à `$env` dans le nœud Code (n8n 2.x)** : depuis n8n 2.0, `N8N_BLOCK_ENV_ACCESS_IN_NODE` vaut `true` par défaut et bloque les variables d'environnement dans les expressions **et** dans le nœud Code ([changements de la 2.0](https://docs.n8n.io/changelog/v20-breaking-changes), [variables de sécurité](https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/security)). L'exemple lit le secret par `$env.KIKAN_WEBHOOK_SECRET` : il faut donc `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` (la chaîne exacte `false`, rien d'autre n'ouvre l'accès), puis redémarrer n8n. **Effet de bord** : ce réglage vaut pour **toute l'instance** ; tout flux dont l'auteur peut modifier un nœud Code ou une expression lit alors **toutes** les variables d'environnement du processus n8n, y compris les secrets des autres connecteurs et les mots de passe passés au conteneur. n8n recommande pour les secrets des identifiants (« credentials ») plutôt que des variables d'environnement ; le nœud Code de cet exemple n'en porte pas, d'où `$env`. Pour ne pas ouvrir `$env` à toute l'instance, réservez un n8n dédié à ce récepteur ou vérifiez la signature hors du nœud Code : **non essayé**.

Variables n8n nécessaires (côté n8n, distinctes de celles de Kikan, même valeur pour le secret) : `NODE_FUNCTION_ALLOW_BUILTIN=crypto` (**obligatoire** pour `crypto.createHmac` et `crypto.timingSafeEqual`), `KIKAN_WEBHOOK_SECRET=<secret>` et `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` (uniquement si vous acceptez l'effet de bord ci-dessus).

**Où ranger le secret** : jamais dans le code du nœud, ni dans le JSON exporté du flux, ni dans le corps ou les en-têtes d'un envoi. Avec le réglage par défaut `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, le nœud Code ne lit pas `$env` : le secret doit alors venir d'un identifiant n8n (« credential »), que le nœud Code ne lit pas directement. Voie **non essayée** : calculer le HMAC dans un nœud n8n qui accepte un identifiant, puis comparer dans le nœud Code ; seule la variante `$env` ci-dessus est essayée. Le secret d'exemple ci-dessous est factice.

Extrait du nœud Code (signature en temps constant et horodatage trop ancien refusé ; le flux complet, avec la détection de doublon, est dans [WEBHOOKS-N8N.json](WEBHOOKS-N8N.json)) :

```javascript
const crypto = require('crypto'); // exige NODE_FUNCTION_ALLOW_BUILTIN=crypto
const secret = $env.KIKAN_WEBHOOK_SECRET || ''; // exemple factice : 0123...cdef ; exige N8N_BLOCK_ENV_ACCESS_IN_NODE=false
const entetes = $input.first().json.headers;
const corpsBrut = await this.helpers.getBinaryDataBuffer(0, 'data');
const ts = Number(entetes['x-kikan-timestamp']);
const maintenant = Math.floor(Date.now() / 1000);
// refusé : secret absent ou de moins de 32 caractères (la règle de Kikan), envoi trop ancien ou trop futur
let valide = secret.length >= 32 && Number.isInteger(ts) && Math.abs(maintenant - ts) <= 300;
if (valide) {
  const attendu = Buffer.from('v1=' + crypto.createHmac('sha256', secret).update(`${ts}.`).update(corpsBrut).digest('hex'));
  const recu = Buffer.from(entetes['x-kikan-signature'] || '');
  valide = attendu.length === recu.length && crypto.timingSafeEqual(attendu, recu);
}
return [{ json: { valide } }];
```

En-têtes, algorithme et message signé : §3 ; code d'émission : `backend/app/webhooks.py:269-272` (signature) et `:537-540` (en-têtes). La fenêtre de 300 secondes est une règle du récepteur, absente du code de Kikan.

## 6. Réconciliation après une perte

La livraison n'est jamais garantie : un balayage de rattrapage quotidien côté destinataire est recommandé (l'événement ne sert qu'à réagir vite) :
- remises et restitutions : `GET /v1/remises` filtré par date, depuis le dernier traitement connu ;
- départs : `GET /v1/users/{id_externe}/parcours-depart` pour les salariés connus du destinataire (la référence des départs est un alias : le destinataire identifie la personne par son propre `id_externe`, pas par l'alias).

## 7. Variables d'environnement

Les dix variables sont lues une seule fois au démarrage de l'API (`backend/app/webhooks.py`, `charger_config`, lignes 204-241) : après un changement dans `.env`, relancer l'API (`docker compose up -d`). Elles sont déclarées dans `docker-compose.yml` (lignes 83-92) et commentées dans `.env.example`. Une valeur entière hors bornes est ramenée à la borne la plus proche ; une valeur qui n'est pas un entier est remplacée par le défaut avec un avertissement au journal (`_entier_borne`, lignes 113-122).

| Variable | Défaut | Bornes et valeurs acceptées | Rôle |
|---|---|---|---|
| `KIKAN_WEBHOOK_ACTIF` | `false` | `1`, `true`, `oui` ou `yes` (majuscules ou minuscules) ; toute autre valeur = désactivé | Interrupteur général. Désactivé, rien n'est envoyé et les variables `URL`, `SECRET` et `HOTES_AUTORISES` ne sont pas lues. Activé avec une configuration refusée, l'envoi reste coupé et un avertissement donne le motif court (`webhooks.py:206-224`). |
| `KIKAN_WEBHOOK_URL` | vide | `https://hôte[:port]/chemin` ; ni identifiants, ni paramètres, ni fragment, ni port 0 ; chemin ASCII sans espace ni caractère de contrôle ; `http://` seulement avec `KIKAN_WEBHOOK_ALLOW_HTTP=1` | Destination unique des événements. Le chemin est un secret : il n'est jamais journalisé ni affiché (`webhooks.py:166-190`). |
| `KIKAN_WEBHOOK_HOTES_AUTORISES` | vide | hôtes séparés par des virgules, comparaison exacte en minuscules ; `hôte` autorise tous les ports, `hôte:port` un seul | Liste blanche : vide, la configuration est refusée (`liste_blanche_vide`) ; hôte de l'URL absent de la liste, refusée aussi (`webhooks.py:195-200`). |
| `KIKAN_WEBHOOK_SECRET` | vide | 32 caractères au minimum (`openssl rand -hex 32`) | Clé de la signature HMAC-SHA256 des envois ; absent ou trop court, configuration refusée (`secret_absent`, `secret_trop_court`, `webhooks.py:191-194`). Jamais journalisé. |
| `KIKAN_WEBHOOK_EVENEMENTS` | vide = les quatre types des remises et des départs | liste séparée par des virgules parmi `remise.signee`, `restitution.signee`, `depart.declare`, `depart.cloture`, `ticket.cree`, `ticket.statut_modifie`, `ticket.clos` | Filtre des types envoyés ; les types `ticket.*` ne partent que cités. Un type inconnu est ignoré avec un avertissement ; si aucun type n'est reconnu, rien n'est envoyé (`webhooks.py:154-166`, filtre en 458). |
| `KIKAN_WEBHOOK_CA_BUNDLE` | vide | chemin d'un fichier PEM lisible par le conteneur de l'API | Autorité de certification interne pour un destinataire en TLS privé ; vide, les autorités du système sont utilisées (`webhooks.py:211`, `ssl.create_default_context(cafile=...)` ligne 539). La vérification du certificat ne peut pas être coupée. |
| `KIKAN_WEBHOOK_TIMEOUT_SEC` | `5` | 1 à 15 secondes | Échéance globale d'une tentative d'envoi (connexion, envoi et lecture de la réponse) (`webhooks.py:208`). |
| `KIKAN_WEBHOOK_QUEUE_MAX` | `500` | 10 à 5000 | Taille de la file mémoire bornée ; pleine, l'événement excédentaire est abandonné et compté (section 2, étape 3) (`webhooks.py:209`). |
| `KIKAN_WEBHOOK_TENTATIVES` | `4` | 1 à 6 | Nombre total de tentatives par événement, première comprise (section 2, étape 5) (`webhooks.py:210`). |
| `KIKAN_WEBHOOK_ALLOW_HTTP` | vide | seule la valeur exacte `1` l'active | Autorise une URL `http://` (non chiffrée) pour un essai local. Refus par défaut : toute autre valeur (`true`, `yes`, `oui`, `0`, vide, `1` avec espaces) laisse `http://` refusé (`webhooks.py`, `_controler_destination`). Le code ne regarde pas `KIKAN_ENV` : avec `1`, `http://` est accepté partout, donc **à ne jamais activer en exploitation** ; un avertissement est écrit dans le journal à chaque démarrage, mais seulement si une destination `http://` est réellement active (avec `1` et un webhook désactivé ou en `https://`, le démarrage reste silencieux) ; il ne cite ni l'URL ni le secret. |

## 8. Écran d'état (Paramétrage > Jetons et assistant > Événements sortants)

Écran en **lecture seule**, visible seulement par le rôle `informatique` (comme tout le Paramétrage ; la route répond `404` aux autres rôles et `401` sans session). Il ne modifie aucun réglage : la destination, le secret et la liste blanche restent dans le fichier d'environnement. Il n'affiche **jamais** l'adresse complète, son chemin, le secret ni sa longueur : le nom d'hôte seul, et « Défini » ou « Non défini » pour le secret.

| État affiché | Quand | Ce que l'écran montre |
|---|---|---|
| Normal | envoi actif, moins de 3 échecs définitifs consécutifs | pastille « Normal », dernier envoi réussi, compteurs |
| En échec | 3 échecs définitifs consécutifs | pastille « En échec », dernier échec et son motif, phrase « Le destinataire ne répond pas : les nouveaux événements sont repris quelques minutes puis abandonnés. » |
| Désactivé | `KIKAN_WEBHOOK_ACTIF` absent ou faux | pastille « Désactivé », motif, bouton de test grisé |
| Configuration refusée | actif, mais URL, secret, liste blanche ou `netguard` refuse | pastille « Configuration refusée », motif, bouton de test grisé |

Les compteurs (envoyés, échecs définitifs, abandonnés, en attente sur la taille de file) partent du démarrage du processus : la carte les date par le champ `depuis`. Ils sont remis à zéro à chaque redémarrage.

**Envoyer un événement de test** : après confirmation, l'écran appelle `POST /webhooks/test`, qui dépose un événement `test.ping` (`reference` = `"test"`, aucune donnée réelle) et rend le résultat de la **première tentative** seulement (« Reçu (code 200, 123 ms) » ou « Echec : <motif> ») ; les nouvelles tentatives continuent en arrière-plan. Un test au plus par minute pour toute l'instance (message « Un test par minute au plus »), refus si l'envoi est désactivé, file pleine signalée. Chaque test écrit une entrée d'audit `webhook_test` (compte, `ok` ou `echec`, sans URL ni charge).

## 9. Dépannage

| Motif du dernier échec | Cause | Conduite à tenir |
|---|---|---|
| `timeout` | délai dépassé pendant une tentative, ou durée totale de 5 minutes atteinte | le destinataire répond-il en moins de `KIKAN_WEBHOOK_TIMEOUT_SEC` ? |
| `reseau` | erreur réseau (connexion refusée, coupure) | vérifier la résolution DNS, le port et le pare-feu |
| `refus_reseau` | hôte refusé par `netguard` (adresse réservée, link-local, métadonnées cloud) | voir la politique `KIKAN_CONNECTEURS_RESEAU_PRIVE` ; ces refus ne se contournent pas |
| `redirection` | réponse 3xx : aucune redirection n'est suivie | corriger l'URL : le destinataire doit répondre directement |
| `http_4xx` | réponse 4xx hors 408 et 429 | le destinataire refuse la requête : chemin, signature attendue, format |
| `http_5xx` (et `http_408`, `http_429`) | erreur du destinataire, reprise automatique | le destinataire doit redevenir sain ; les événements ne sont pas réémis |
| `certificat_refuse` | certificat ou nom d'hôte non vérifiable | autorité interne : `KIKAN_WEBHOOK_CA_BUNDLE` ; la vérification ne peut pas être coupée |
| `reponse_trop_grande` | réponse dépassant le plafond de lecture | le destinataire doit répondre court (2xx rapide) |

Autres cas : l'écran reste « Désactivé » alors que la variable est posée (l'API n'a pas été redémarrée) ; « Configuration refusée » avec un motif (URL invalide, secret absent ou trop court, liste blanche vide, hôte hors liste blanche, hôte refusé par la politique réseau) ; rien n'est rejoué après un redémarrage, une panne, une file pleine ou un échec définitif : rattraper par l'API `/v1` (section 6).

## 10. Exemples de récepteurs

Récepteur Python (bibliothèque standard) : corps brut en octets, fenêtre de 300 secondes, comparaison en temps constant, doublon traité comme un succès.

```python
import hashlib, hmac, json, time

TOLERANCE_SEC = 300

def signer(secret: str, timestamp: int, corps: bytes) -> str:
    message = str(timestamp).encode("ascii") + b"." + corps
    return "v1=" + hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()

def verifier(secret, corps, en_tetes, deja_vus, maintenant=None):
    """Renvoie (ok, motif). `corps` : octets bruts recus, jamais le JSON re-serialise."""
    maintenant = int(time.time()) if maintenant is None else maintenant
    try:
        ts = int(en_tetes["X-Kikan-Timestamp"])
    except (KeyError, ValueError):
        return False, "horodatage absent ou invalide"
    if abs(maintenant - ts) > TOLERANCE_SEC:
        return False, "horodatage hors fenetre"
    if not hmac.compare_digest(signer(secret, ts, corps), en_tetes.get("X-Kikan-Signature", "")):
        return False, "signature invalide"
    evenement = json.loads(corps)
    if evenement["id"] in deja_vus:
        return True, "doublon (deja traite)"
    deja_vus.add(evenement["id"])
    return True, "ok"
```

Équivalent Node.js :

```javascript
const crypto = require('crypto');
function verifier(secret, corpsBrut, entetes, maintenant) {
  const ts = Number(entetes['x-kikan-timestamp']);
  if (!Number.isInteger(ts) || Math.abs(maintenant - ts) > 300) return false;
  const attendu = Buffer.from('v1=' + crypto.createHmac('sha256', secret).update(`${ts}.`).update(corpsBrut).digest('hex'));
  const recu = Buffer.from(entetes['x-kikan-signature'] || '');
  return attendu.length === recu.length && crypto.timingSafeEqual(attendu, recu);
}
```

## 11. RGPD

Voir [RGPD.md](RGPD.md), section *Événements sortants (webhooks)* : aucune donnée nominative dans la charge, référence pseudonyme et non anonyme, conservation en mémoire au plus 5 minutes côté Kikan, journal d'audit des seuls échecs, destinataire à inscrire au registre des traitements. L'écran n'ajoute aucune donnée : il affiche des compteurs, des codes d'erreur courts et un nom d'hôte.


