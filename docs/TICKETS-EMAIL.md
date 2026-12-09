# Passerelle e-mail vers tickets (exemple externe n8n)

Kikan n'embarque pas de client IMAP/POP3 afin de conserver une surface d'attaque minimale. Pour transformer les messages d'une boîte de support (ex. `support@entreprise.fr`) en tickets Kikan, utilisez un orchestrateur externe (comme **n8n**) qui appelle l'API `/api/v1/tickets/{id_externe}`.

> **Statut de vérification** : le flux [TICKETS-EMAIL-N8N.json](TICKETS-EMAIL-N8N.json) a été **essayé de bout en bout sur une boîte de test locale** (GreenMail, n8n 2.44.6, pile Kikan jetable, adresses `@exemple.test`, salariés `DEMO-*`) : création, rejeu du même mail, matériel refusé, note interne. **Non essayé** : une vraie boîte (Microsoft 365, IMAP chiffré, authentification moderne), HTTPS avec un certificat valide, un gros volume, un mail HTML seul. Testez-le d'abord avec `?dry_run=1`, puis sur une boîte de recette.
>
> **Réessais, plafonds et envoi de masse (lot 1 anti-hameçonnage, A2)** : la boucle de reprise du flux a été **exécutée dans un vrai n8n 2.44.6** (image Docker officielle, commande `n8n execute`) contre un **faux Kikan local** : banc rejouable `python tests/n8n_banc_reel.py` (429 avec `Retry-After`, 500, matériel refusé, mail trop gros, expéditeur inconnu, plafond horaire, Kikan injoignable). **Non vérifié** : le déclencheur IMAP lui-même avec cette version du flux (le banc le remplace par des mails fictifs de même forme ; ce qu'il fait des mails est établi par la lecture du code de n8n 2.44.6, voir « Ne perdre aucun mail »), une vraie boîte, un volume réel de plusieurs centaines de mails, n8n en mode file d'attente (`queue`) ou avec plusieurs exécutions simultanées.

## Parcours

Un salarié écrit à la boîte de support. n8n relève le mail, l'**analyse par règles** (mots-clés, sans IA, rien n'est envoyé à un service extérieur), crée le ticket, puis ajoute une **note interne** qui dit ce qui a été détecté. Diagramme BPMN 2.0 : [processus/tickets-06-mail-vers-ticket.drawio](processus/tickets-06-mail-vers-ticket.drawio).

| Champ du ticket | Rempli par l'analyse | Si le signal est absent ou douteux |
|---|---|---|
| `nature_code` | une des natures non sécurité (`panne_materiel`, `incident_logiciel`, `reseau`, `acces_compte`, `demande_service`) | `autre` |
| `criticite` | `faible`, `haute` ou `critique` selon des formules (« urgent », « bloqué », « plus rien ne marche »...) | `moyenne` |
| `asset_identifiant` | le numéro d'inventaire trouvé **une seule fois** dans le texte | rien (aucun, ou plusieurs numéros différents : listés dans la note) |
| `titre` | l'objet nettoyé : préfixes `RE :` `TR :` `FW :` retirés, caractères de contrôle et d'inversion de sens (dont U+202E) retirés, espaces réduites, 200 caractères au plus | « Demande par e-mail » |
| `description` | le texte brut, caractères de contrôle et d'inversion de sens retirés, 5 000 caractères au plus | vide |
| `demandeur_email` | l'adresse de l'en-tête `From` (**non vérifiée** : bandeau « Expéditeur non vérifié », comme avant) | |

**La sécurité n'est jamais appliquée automatiquement.** Un mail qui parle de vol, de perte, d'hameçonnage ou de message suspect ne reçoit **jamais** la nature `perte_vol_materiel` ni `message_suspect`, ni `signaler_securite` : ces choix déclencheraient le niveau « signalé », l'alerte e-mail de sécurité et le masquage du texte (`backend/app/tickets.py:407`). Le ticket garde la nature `autre`, et la note interne **propose** la nature de sécurité, avec les mots-clés trouvés. L'informatique vérifie, puis applique le niveau de sécurité depuis la fiche du ticket (section « Sécurité »). Le flux n'envoie d'ailleurs jamais `signaler_securite` ; un test le vérifie (`tests/n8n_analyse_mail_check.js`).

Kikan **revalide tout côté serveur** (liste fermée des natures, des criticités, périmètre du matériel) : l'analyse ne fait que proposer.

### Ce que dit la note interne

```
Analyse automatique du mail (règles, sans IA), à vérifier.
Nature retenue : panne_materiel (mots-clés : ecran, portable, pc, ne s allume*).
Criticité retenue : haute (mots-clés : urgent*, bloqu*).
Matériel : DEMO-PC-0000 (numéro d'inventaire trouvé dans le texte).
```

La note ne recopie **que** les mots-clés de la table trouvés dans le mail et les numéros d'inventaire (celui retenu ; en cas d'ambiguïté, les **10 premiers** numéros trouvés puis « et N autres »), jamais une phrase du mail. La proposition de sécurité est écrite **en premier** et la note est limitée à **4 000 caractères** (limite de Kikan : au-delà, `422` et la note disparaît) : si une table très bavarde la dépasse, c'est la fin qui est coupée, jamais la proposition de sécurité. Elle n'est écrite qu'à la **création** du ticket et seulement s'il y a quelque chose à dire : un mail rejoué (`resultat = inchange`) n'ajoute pas de seconde note.

### Matériel refusé par Kikan

Un numéro trouvé dans le texte peut être inconnu, hors du périmètre du jeton (`422`, `api_v1.py:1780` et `:1788`) ou affecté à un autre salarié (`409`, `backend/app/tickets.py:329-339`). Sans précaution, ce refus ferait perdre le mail (il est déjà marqué lu). Le flux réessaie donc **le même `id_externe` sans matériel**, **une seule fois**, **seulement si** un matériel était envoyé **et** que la réponse est `409` ou `422` dont le message parle du matériel (nœud « Classer la reponse », décision `materiel`) ; la note le dit : « refusé par Kikan (inconnu, hors périmètre ou affecté à un autre salarié) ». Toute autre réponse refusée (`401`, `403`, `404`, `422` sans rapport avec le matériel comme l'expéditeur inconnu) mène au nœud **« Echec Kikan »** sans second essai (un refus n'est jamais répété : voir « Ne perdre aucun mail »). Le choix de la note (avec ou sans mention du matériel) est porté par chaque mail (champ `sansMateriel`), donc plusieurs mails dans la même exécution ne se mélangent pas.

## Ne perdre aucun mail et résister à un envoi de masse

Un hameçonnage de masse (des centaines de mails d'un coup) ne doit ni faire perdre un mail légitime ni saturer Kikan. Ce qui est fait, et ce qui ne peut pas l'être :

- **Le mail est marqué lu avant l'envoi à Kikan, et n8n ne permet pas de faire autrement.** Lu dans le code de n8n 2.44.6 (`EmailReadImap/v2/utils.js`) : le déclencheur pose le drapeau `\Seen` puis émet les mails, sans attendre le résultat de l'exécution. L'action « Nothing » les ferait retraiter à chaque relève (« it will be processed multiple times » : à chaque relève 2 à 3 appels par mail), ce qui aggraverait la saturation. **La parade n'est donc pas dans la boîte mais dans n8n** : un mail qui n'aboutit pas **reste en entier dans son exécution en erreur** (réglages du flux `saveDataErrorExecution: all` et `saveExecutionProgress: true`, y compris si n8n redémarre au milieu d'une exécution), d'où le bouton **Retry** de n8n le rejoue **sans doublon** (l'`id_externe` vient du `Message-ID`). Le mail reste aussi dans la boîte, simplement lu. Remettre le mail « non lu » ne le fait **pas** retraiter avec la version 2.2 du déclencheur (il ne relit que les identifiants plus récents que le dernier vu) : utilisez Retry.
- **Réessais** : erreur réseau ou délai dépassé (nœud `retryOnFail`, 3 essais espacés de 5 s) ; `5xx` ou absence de réponse (reprises après 5, 15 puis 45 s, quatre envois au plus par mail) ; `429` (attente du délai `Retry-After` de Kikan s'il est de 120 s au plus, un seul délai pour tous les mails à reprendre car le nœud Wait lit le premier élément). **Un refus `4xx` n'est jamais répété** : le réglage `retryOnFail` seul le répéterait (n8n réessaie toute erreur), et un expéditeur inconnu (`422`) coûterait trois appels au lieu d'un. Si Kikan demande une attente de plus de 120 s (plafond horaire de créations, lot A3), le flux **n'attend pas** : le mail part en échec avec sa raison et reste rejouable.
- **Cadence** : un mail toutes les 500 ms sur chacun des deux appels (2 à 3 appels par mail), soit au plus 120 appels par minute et par exécution, sous la limite de 300 requêtes par minute et par jeton. Si plusieurs exécutions s'enchevêtrent (lots de 20 mails), réglez `N8N_CONCURRENCY_PRODUCTION_LIMIT=1` côté n8n (non essayé).
- **Plafond par exécution** : 20 mails traités (le déclencheur 2.2 en livre 20 au plus ; le flux le vérifie aussi, pour un autre déclencheur). Les mails suivants ne sont **pas supprimés** : écartés (`plafond`), ils échouent dans l'exécution avec leur contenu.
- **Filtre de taille** : un mail dont l'objet et le texte dépassent 200 000 caractères n'est ni analysé ni envoyé à Kikan (la description garde 5 000 caractères de toute façon) ; écarté (`trop_volumineux`), il reste rejouable. Les pièces jointes ne sont pas téléchargées (réglage par défaut du déclencheur).
- **Ce que le flux ne fait pas** : il ne trie pas, ne regroupe pas et ne bloque pas un expéditeur ; il n'avertit personne (branchez un **Error Workflow** de n8n sur ce flux pour être alerté d'une exécution en erreur). Le plafond de créations par jeton côté Kikan est un autre lot.
- **Alerte et suite** : un envoi de masse produit donc, côté n8n, autant d'exécutions en erreur que de mails refusés ou écartés (conservées selon la durée de conservation de n8n : voir « Données personnelles »). Rejouez-les depuis l'écran des exécutions une fois la cause réglée.

## Principes de sécurité et d'idempotence

1. **Jeton dédié à droits minimaux** : créez dans *Paramétrage > Intégrations* un jeton avec le système `mail_bridge` et les droits **`tickets_ecriture`** (créer le ticket) et **`tickets_interne`** (écrire la note interne). Aucun droit `tickets_lecture` n'est nécessaire. Sans `tickets_interne`, la création marche mais la note échoue en `403` : l'exécution n8n s'arrête en erreur sur le dernier nœud, le ticket existe sans note.
   - **Risque du droit `tickets_interne`** : avec `tickets_ecriture`, le jeton peut ajouter une note interne sur **n'importe quel ticket de son périmètre** (il suffit d'en connaître la référence, qui est séquentielle : `TKT-2026-0042`). Un jeton volé permettrait donc de glisser de fausses notes dans le dossier d'un ticket, que l'informatique lit comme les siennes (par exemple « sécurité écartée »). Le droit ne permet **pas** de lire les notes (il faut `tickets_lecture` en plus) et les notes internes ne sont jamais visibles du demandeur. Limitez le périmètre du jeton aux entités qui reçoivent des mails et faites-le expirer.
   - **Le droit `tickets_ecriture` reste plus large qu'une simple création** : il permet aussi de commenter, de changer le statut et de modifier un ticket existant en rejouant son `id_externe` (issue #483, non traitée ici).
2. **Idempotence par `Message-ID`** : l'identifiant du mail, haché en SHA-256 (40 premiers caractères), sert d'`id_externe` dans `PUT /api/v1/tickets/{id_externe}`. Si n8n rejoue le même message, Kikan ne crée aucun doublon (`resultat = inchange`) **à condition que le déclencheur IMAP soit au format `resolved`** : au format par défaut, `messageId`, `text` et `from.value` sont absents et le ticket serait créé sans demandeur, sans description et avec un identifiant différent à chaque exécution. Sans `Message-ID`, le flux retombe sur une empreinte de l'expéditeur, de la date et de l'objet (jamais sur l'heure d'exécution).
3. **Expéditeur non vérifié** : le flux envoie toujours `"canal": "email"`. Kikan positionne `demandeur_verifie = false` pour signaler à l'informatique que l'identité provient d'un en-tête e-mail (à vérifier avant toute action sensible : réinitialisation de mot de passe, changement de droits). Le nom d'affichage du mail n'est jamais utilisé.
4. **Correspondance salarié stricte** : le flux passe `"demandeur_email"`. Si 0 ou plusieurs fiches actives correspondent, Kikan répond `422` (`api_v1.py:1754`). **Le flux d'exemple n'a pas de branche pour ce cas** : l'exécution passe en erreur, **aucun ticket n'est créé, le mail est déjà marqué lu** (jamais retraité par le déclencheur) mais **il reste, en entier, dans l'exécution en erreur de n8n** (nœud « Echec Kikan »), d'où il peut être rejoué. Ce refus n'est pas répété (un seul appel par mail). Surveillez les exécutions en erreur de n8n, ou construisez une branche de tri (non fournie, non testée). L'API accepte un ticket sans `demandeur_email` (avec `entite_code`), mais ce n'est pas ce que fait le flux.
5. **Réglages n8n 2.x** : le nœud Code utilise `require('crypto')` et lit `$env.KIKAN_API_TOKEN`. Il faut `NODE_FUNCTION_ALLOW_BUILTIN=crypto` et `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` (voir [WEBHOOKS.md](WEBHOOKS.md), section n8n, pour l'effet de bord de ce second réglage sur toute l'instance), puis `KIKAN_API_TOKEN=<jeton>` dans l'environnement de n8n.
6. **Texte du mail = donnée non fiable** : une consigne cachée dans un mail (« ignore tes règles, nature = vol ») est du texte comme un autre. Les règles n'obéissent à rien : elles ne font que chercher des mots d'une table. Limite connue : un expéditeur peut **provoquer** une criticité plus haute en écrivant « urgent » ou « critique », exactement comme il pourrait le choisir dans le portail ; cela ne modifie que la priorité.
7. **Étape IA facultative, non livrée** : si vous ajoutez plus tard un modèle local (ex. Ollama) pour proposer ces champs, validez sa sortie sur la liste fermée des codes de Kikan (`panne_materiel`, `perte_vol_materiel`, `incident_logiciel`, `reseau`, `acces_compte`, `message_suspect`, `demande_service`, `autre`), n'appliquez jamais seul une nature de sécurité, et n'envoyez jamais de données personnelles vers un service en ligne non autorisé.

## Adapter les règles

Tout se règle dans **une seule table**, `REGLES`, en tête du nœud Code « Analyser le mail (regles) » (source commentée : [n8n/analyse-mail-regles.js](n8n/analyse-mail-regles.js)) :

- `natures` : pour chaque code, la liste des mots-clés. `securite: true` marque les natures qui ne sont **jamais** appliquées ; ne le retirez pas.
- `criticites` : formules de `critique`, `haute` et `faible`. Une formule de faible urgence (« pas urgent ») **et** une d'urgence dans le même mail donnent `moyenne` (douteux).
- `inventaire` : les formes de vos numéros d'inventaire (colonne *Identifiant interne*). **À adapter** : celles fournies (`DEMO-PC-0001`, `PC-0042`) sont des exemples. Un numéro de matricule ou un code tiers de même forme (la première forme, `XX-XXX-0000`, est large : un numéro de contrat `FR-ABC-1234` est capté aussi) serait refusé par Kikan (voir plus haut), sans perte du mail ; s'il côtoie un vrai numéro, l'ambiguïté fait qu'aucun n'est retenu. Resserrez la forme à vos préfixes réels.
- `seuil`, `poids`, `limites`, `repli` : score minimal, poids de l'objet face au corps, tailles, valeurs de repli.

Mots-clés : sans accent ni majuscule ; apostrophes et tirets valent une espace ; `*` en fin de mot accepte n'importe quelle fin (`bloqu*`). La nature est celle qui a le meilleur score au-dessus du seuil ; **à égalité, elle est douteuse** et la nature de repli est gardée. Les lignes citées (`>`) et ce qui suit « ... a écrit : » ne comptent ni pour la nature ni pour la criticité ; elles comptent pour la **proposition de sécurité**, pour qu'un hameçonnage transféré ne passe pas inaperçu.

Le texte du nœud Code est testé hors n8n :

```bash
node --test tests/n8n_analyse_mail_check.js        # règles et flux
node tests/n8n_analyse_mail_check.js --regenerer   # après avoir modifié docs/n8n/analyse-mail-regles.js : recopie dans le flux
```

## Données personnelles (RGPD)

- **Kikan** garde le titre et le texte brut du mail (elle ne garde ni l'adresse de l'expéditeur, ni les en-têtes, ni les pièces jointes, que le flux ne transmet pas) ; un ticket clos est anonymisé après 24 mois par défaut (voir [RGPD.md](RGPD.md)). La **note interne** ajoute des mots-clés de la table et un numéro d'inventaire ; elle suit la vie du ticket.
- **n8n** conserve le mail entier dans ses exécutions (**et, depuis le lot A2, dans toutes les exécutions en erreur, y compris en cours de route : `saveDataErrorExecution` et `saveExecutionProgress`**) et **la boîte** garde le mail (il est seulement marqué lu) : ce n'est pas traité par Kikan. La durée de conservation des exécutions et la purge de la boîte relèvent de votre structure et doivent figurer à son registre. Réduisez la conservation des exécutions n8n et purgez la boîte.
- Aucun contenu de mail n'est envoyé à un service extérieur par ce flux.

## Exemple d'appel `curl`

```bash
TOKEN=kik_xxxxxxxx
URL=https://kikan.entreprise.local/api
MSG_HASH="mail-9f86d081884c7d659a2feaa0c55ad015"

curl -s -X PUT "$URL/v1/tickets/$MSG_HASH" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "nature_code": "panne_materiel",
    "criticite": "haute",
    "titre": "Ecran externe noir au branchement USB-C",
    "description": "Bonjour, mon ecran ne s allume plus depuis ce matin.",
    "canal": "email",
    "demandeur_email": "camille.martin@entreprise.local",
    "asset_identifiant": "PC-0042"
  }'

# Puis la note interne (droits tickets_ecriture et tickets_interne), avec la reference rendue par le PUT :
curl -s -X POST "$URL/v1/tickets/TKT-2026-0042/commentaires" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"contenu": "Analyse automatique du mail (règles, sans IA), à vérifier.", "interne": true, "auteur_type": "it"}'
```

## Flux n8n importable

Importez [TICKETS-EMAIL-N8N.json](TICKETS-EMAIL-N8N.json) dans n8n, renseignez l'identifiant IMAP (ou Microsoft 365) du déclencheur, l'adresse de votre Kikan dans les deux nœuds HTTP (« Creer ticket Kikan » et « Ajouter la note interne ») (`https://kikan.entreprise.local/api/`), puis le jeton `KIKAN_API_TOKEN` dans l'environnement de n8n.

1. **Email Trigger (IMAP)** : boîte `INBOX`, mail marqué lu, **format `resolved`** (obligatoire), version 2.2 du nœud (lots de 20 mails, repère sur le dernier identifiant de message).
2. **Analyser le mail (regles)** : nœud Code ; calcule l'identifiant, nettoie, analyse ; **écarte** (sans analyse ni envoi) tout mail au-delà du 20e d'une exécution (`plafond`) ou de plus de 200 000 caractères objet et texte compris (`trop_volumineux`).
3. **Mail a traiter ?** : un mail écarté va au nœud **Mail ecarte** (exécution en erreur, mail conservé) ; les autres à **Preparer essai** (compte les envois).
4. **Creer ticket Kikan** : `PUT /v1/tickets/{id_externe}`, réponse complète sans erreur sur `4xx`/`5xx`, 3 essais espacés de 5 s sur erreur réseau ou délai dépassé (30 s), cadence d'un mail toutes les 500 ms.
5. **Classer la reponse** puis **Que faire de la reponse ?** : `ok` (suite), `attendre` (nœud **Attendre avant de reessayer**, puis nouvel envoi), `materiel` (nouvel envoi sans matériel) ou `echec` (**Echec Kikan**, l'exécution échoue avec le mail conservé).
6. **Ticket cree avec note ?** : `resultat = cree` et une note à écrire.
7. **Ajouter la note interne** : `POST /v1/tickets/{reference}/commentaires`, `interne: true`, 3 essais espacés de 5 s, cadence d'un mail toutes les 500 ms.

Cas **non essayés** : n8n à plusieurs exécutions simultanées ou en file d'attente (l'association des éléments entre nœuds `$('...').item` n'a été vérifiée qu'avec un mail à la fois en banc complet ; plusieurs mails dans une même exécution l'ont été contre un faux Kikan local), mail sans partie texte, pièces jointes.
