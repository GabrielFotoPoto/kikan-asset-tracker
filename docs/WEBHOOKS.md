# Événements sortants (webhooks)

Version 1 (lot P15). Spécification d'origine : cadrage interne `cadrage-webhooks-p14.md` (décisions D3 oui, D8 alias non résoluble, D9 file mémoire). Désactivé par défaut ; réglé **uniquement** par variables d'environnement (section *Événements sortants* de `.env.example`, déclarées dans `docker-compose.yml`). Interface de lecture seule prévue au lot P16 ; tickets au lot P15c/v2.

Mise en place : voir [INSTALLATION.md](INSTALLATION.md), section *Envoyer les événements sortants*. RGPD : voir [RGPD.md](RGPD.md), section *Événements sortants (webhooks)*.

## 1. Événements de la version 1

| Type | Quand | `reference` |
|---|---|---|
| `remise.signee` | le salarié a signé le procès-verbal de remise (signature d'une remise, ou remise du nouveau matériel d'un échange) | identifiant Kikan de la remise (celui de `GET /v1/remises/{id}`), en chaîne : `"1234"` |
| `restitution.signee` | restitution signée, totale ou partielle (restitution, ou partie « ancien matériel » d'un échange) | identifiant de **chaque** remise concernée : un événement par remise touchée, plafonné à 50 par action (au-delà : journalisé, pas envoyé) |
| `depart.declare` | départ déclaré ou date de sortie corrigée (résultat *modifié* seulement ; jamais *inchangé*, jamais en simulation) | **alias non résoluble** de l'identifiant interne du salarié (décision D8) : HMAC-SHA256 de la clé `KIKAN_SECRET_KEY` (celle de l'authentification, pas le secret des webhooks) ; stable pour un même salarié tant que cette clé ne change pas (**absente ou trop courte hors production : une clé aléatoire est générée à chaque démarrage, les alias changent à chaque redémarrage** ; en production, le démarrage est refusé) ; ni l'identifiant interne, ni le matricule |
| `depart.cloture` | salarié passé *sorti* (clôture manuelle, constat de non-restitution compris, ou clôture automatique quand il ne détient plus rien) | idem |

Sont exclus (v1) : création d'une remise non signée, événements d'audit génériques, connexions et échecs d'authentification (ils vont au SIEM). L'outil destinataire retrouve le détail en appelant l'API `/v1` avec **son propre jeton**, dans le cloisonnement de ce jeton.

**Rotation de `KIKAN_SECRET_KEY` et alias D8** : tourner cette clé change tous les alias ; les événements antérieurs restent vérifiables côté destinataire, mais ne se rattachent plus aux nouveaux. À planifier en connaissance de cause et en prévenant le destinataire. Hors production, une clé absente ou trop courte (moins de 32 caractères) est régénérée aléatoirement à chaque démarrage : les alias changent alors à chaque redémarrage (en production, l'API refuse de démarrer sans clé solide).

## 2. Processus d'émission (liste numérotée)

Diagramme BPMN 2.0 (draw.io) : [processus/webhooks-01-emission.drawio](processus/webhooks-01-emission.drawio) (pools *Kikan* et *Outil destinataire*, couloirs *Action métier* et *Fil d'envoi*). La liste numérotée ci-dessous le détaille :

1. **Fait métier** : le salarié signe une remise, une restitution, un échange ; un départ est déclaré ou clôturé. La transaction métier (verrous, PDF scellé, écritures) se déroule normalement ; l'action déclare l'événement dans la transaction (`webhooks.declarer`), sans aucun appel réseau, aucune attente, aucun verrou.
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

## 5. Exemple n8n (non essayé dans ce lot)

Schéma : *Webhook (POST, option « Raw Body » activée)* -> *Code (vérifier signature, fenêtre, doublon)* -> *IF valide* -> *Switch sur `type`* -> action ; branche invalide : *Respond to Webhook* en 401.

Points d'attention connus, à vérifier à l'essai réel (lot P16b) :
- le nœud Webhook doit conserver le **corps brut** (« Raw Body »), sinon la signature ne se recalcule pas ;
- autoriser `crypto` dans le nœud Code (`NODE_FUNCTION_ALLOW_BUILTIN=crypto`) ;
- secret par variable d'environnement n8n ou identifiant (« credential »), différente de celle de Kikan mais de même valeur ;
- mémorisation des `id` vus par `$getWorkflowStaticData('global')` avec purge au-delà de 10 minutes ;
- purge des exécutions n8n (`EXECUTIONS_DATA_PRUNE`, `EXECUTIONS_DATA_MAX_AGE`) : c'est la durée de conservation côté destinataire, à inscrire au registre ;
- répondre 2xx immédiatement avant les actions longues.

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
| `KIKAN_WEBHOOK_EVENEMENTS` | vide = les quatre types | liste séparée par des virgules parmi `remise.signee`, `restitution.signee`, `depart.declare`, `depart.cloture` | Filtre des types envoyés. Un type inconnu est ignoré avec un avertissement ; si aucun type n'est reconnu, rien n'est envoyé (`webhooks.py:151-163`, filtre en 444). |
| `KIKAN_WEBHOOK_CA_BUNDLE` | vide | chemin d'un fichier PEM lisible par le conteneur de l'API | Autorité de certification interne pour un destinataire en TLS privé ; vide, les autorités du système sont utilisées (`webhooks.py:211`, `ssl.create_default_context(cafile=...)` ligne 539). La vérification du certificat ne peut pas être coupée. |
| `KIKAN_WEBHOOK_TIMEOUT_SEC` | `5` | 1 à 15 secondes | Échéance globale d'une tentative d'envoi (connexion, envoi et lecture de la réponse) (`webhooks.py:208`). |
| `KIKAN_WEBHOOK_QUEUE_MAX` | `500` | 10 à 5000 | Taille de la file mémoire bornée ; pleine, l'événement excédentaire est abandonné et compté (section 2, étape 3) (`webhooks.py:209`). |
| `KIKAN_WEBHOOK_TENTATIVES` | `4` | 1 à 6 | Nombre total de tentatives par événement, première comprise (section 2, étape 5) (`webhooks.py:210`). |
| `KIKAN_WEBHOOK_ALLOW_HTTP` | vide | seule la valeur exacte `1` l'active | Autorise une URL `http://` (non chiffrée) pour un essai local. Refus par défaut : toute autre valeur (`true`, `yes`, `oui`, `0`, vide, `1` avec espaces) laisse `http://` refusé (`webhooks.py`, `_controler_destination`). Le code ne regarde pas `KIKAN_ENV` : avec `1`, `http://` est accepté partout, donc **à ne jamais activer en exploitation** ; un avertissement est écrit dans le journal à chaque démarrage, mais seulement si une destination `http://` est réellement active (avec `1` et un webhook désactivé ou en `https://`, le démarrage reste silencieux) ; il ne cite ni l'URL ni le secret. |

