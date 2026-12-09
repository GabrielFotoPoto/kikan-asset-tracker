# Passerelle e-mail vers tickets (exemple externe n8n)

Kikan n'embarque pas de client IMAP/POP3 afin de conserver une surface d'attaque minimale. Pour transformer les messages d'une boîte de support (ex. `support@entreprise.fr`) en tickets Kikan, utilisez un orchestrateur externe (comme **n8n**) qui appelle l'API `/api/v1/tickets/{id_externe}`.

> **Statut de vérification** : le flux [TICKETS-EMAIL-N8N.json](TICKETS-EMAIL-N8N.json) a été **essayé de bout en bout sur une boîte de test locale** (GreenMail, n8n 2.44.6, pile Kikan jetable, adresses `@exemple.test`, salariés `DEMO-*`) : création, rejeu du même mail, matériel refusé, note interne. **Non essayé** : une vraie boîte (Microsoft 365, IMAP chiffré, authentification moderne), HTTPS avec un certificat valide, un gros volume, un mail HTML seul. Testez-le d'abord avec `?dry_run=1`, puis sur une boîte de recette.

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

Un numéro trouvé dans le texte peut être inconnu, hors du périmètre du jeton (`422`, `api_v1.py:1780` et `:1788`) ou affecté à un autre salarié (`409`, `backend/app/tickets.py:329-339`). Sans précaution, ce refus ferait perdre le mail (il est déjà marqué lu). Le flux réessaie donc **le même `id_externe` sans matériel** (nœud « Reessayer sans materiel »), **seulement si** un matériel était envoyé **et** que la réponse est `409` ou `422` dont le message parle du matériel (nœud « Echec lie au materiel ? ») ; la note le dit : « refusé par Kikan (inconnu, hors périmètre ou affecté à un autre salarié) ». Toute autre erreur (`429` plafond par expéditeur, `5xx`, délai dépassé, `401`, `422` sans rapport avec le matériel comme l'expéditeur inconnu) mène au nœud **« Echec Kikan »** : l'exécution reste en erreur, visible dans n8n, sans second essai. Le choix de la note (avec ou sans mention du matériel) est porté par chaque mail (champ `sansMateriel`, nœud « Marquer sans materiel »), donc plusieurs mails dans la même exécution ne se mélangent pas.

## Modèle de menace des plafonds de créations

Kikan est prévu **sur site** : normalement, seuls des utilisateurs locaux écrivent à la boîte de support. La protection contre l'inondation reste nécessaire, parce que le danger vient de l'intérieur ou d'une erreur, pas d'un inconnu d'Internet. Trois scénarios, et ce qui les arrête :

| Scénario | Ce qui arrive | Ce qui l'arrête |
|---|---|---|
| **Boîte interne compromise** qui inonde la boîte de support | Des centaines de mails en peu de temps, avec un expéditeur interne valide (donc reconnu par Kikan) | Plafond **par expéditeur** (lot 3 : 20 par heure) et plafond **par source de jeton** (ce lot : 60 par heure sur le canal `email`) ; le flux n8n (lot A2) refuse d'attendre un plafond horaire et note le mail en échec, rejouable à la main |
| **Phishing reçu puis transféré en masse** par des salariés | Beaucoup de salariés différents transfèrent le même mail : aucun expéditeur ne dépasse son plafond, mais le total est énorme | Plafond **par source de jeton** (filet global, indépendant du nombre d'expéditeurs) ; regroupement de campagne (lot 2) pour que des mails identiques ne fassent qu'un ticket |
| **Erreur de règle ou boucle de messagerie** (réponse automatique, règle de transfert mal écrite) | Une boucle renvoie le même flux de mails sans fin, avec des expéditeurs légitimes | Les deux plafonds ; le flux n8n (lot A2) traite un mail à la fois (pause d'une seconde : 60 par minute au plus) et note ce qu'il écarte (au-delà de 20 mails par exécution) ; le rejeu d'un `id_externe` déjà créé ne crée rien |

Ce que les plafonds **ne font pas** : distinguer un mail légitime d'un mail malveillant, ni protéger d'un jeton volé utilisé sur le canal `api` (le canal est déclaré par l'appelant : plafonnez-le à part avec `KIKAN_TICKETS_PLAFOND_API_PAR_HEURE` ou révoquez le jeton). Limite connue : à plafond atteint, une requête qui n'est pas un rejeu passe encore par le plafond par expéditeur et par le verrou de sa campagne avant de recevoir le `429` (un contrôle sans verrou placé avant eux refuserait aussi des mails qui se seraient regroupés ; lot séparé). Un plafond trop bas retarde de vrais tickets (les mails restent rejouables), trop haut laisse passer une inondation : réglez-le sur le volume réel de votre boîte de support.

## Principes de sécurité et d'idempotence

1. **Jeton dédié à droits minimaux** : créez dans *Paramétrage > Intégrations* un jeton avec le système `mail_bridge` et les droits **`tickets_ecriture`** (créer le ticket) et **`tickets_interne`** (écrire la note interne). Aucun droit `tickets_lecture` n'est nécessaire. Sans `tickets_interne`, la création marche mais la note échoue en `403` : l'exécution n8n s'arrête en erreur sur le dernier nœud, le ticket existe sans note.
   - **Risque du droit `tickets_interne`** : avec `tickets_ecriture`, le jeton peut ajouter une note interne sur **n'importe quel ticket de son périmètre** (il suffit d'en connaître la référence, qui est séquentielle : `TKT-2026-0042`). Un jeton volé permettrait donc de glisser de fausses notes dans le dossier d'un ticket, que l'informatique lit comme les siennes (par exemple « sécurité écartée »). Le droit ne permet **pas** de lire les notes (il faut `tickets_lecture` en plus) et les notes internes ne sont jamais visibles du demandeur. Limitez le périmètre du jeton aux entités qui reçoivent des mails et faites-le expirer.
   - **Le droit `tickets_ecriture` reste plus large qu'une simple création** : il permet aussi de commenter, de changer le statut et de modifier un ticket existant en rejouant son `id_externe` (issue #483, non traitée ici).
2. **Idempotence par `Message-ID`** : l'identifiant du mail, haché en SHA-256 (40 premiers caractères), sert d'`id_externe` dans `PUT /api/v1/tickets/{id_externe}`. Si n8n rejoue le même message, Kikan ne crée aucun doublon (`resultat = inchange`) **à condition que le déclencheur IMAP soit au format `resolved`** : au format par défaut, `messageId`, `text` et `from.value` sont absents et le ticket serait créé sans demandeur, sans description et avec un identifiant différent à chaque exécution. Sans `Message-ID`, le flux retombe sur une empreinte de l'expéditeur, de la date et de l'objet (jamais sur l'heure d'exécution).
3. **Expéditeur non vérifié** : le flux envoie toujours `"canal": "email"`. Kikan positionne `demandeur_verifie = false` pour signaler à l'informatique que l'identité provient d'un en-tête e-mail (à vérifier avant toute action sensible : réinitialisation de mot de passe, changement de droits). Le nom d'affichage du mail n'est jamais utilisé.
4. **Correspondance salarié stricte** : le flux passe `"demandeur_email"`. Si 0 ou plusieurs fiches actives correspondent, Kikan répond `422` (`api_v1.py:1754`). **Le flux d'exemple n'a pas de branche pour ce cas** : l'exécution passe en erreur, **aucun ticket n'est créé et le mail est déjà marqué lu**, donc jamais retraité. Surveillez les exécutions en erreur de n8n, ou construisez une branche de tri (non fournie, non testée). L'API accepte un ticket sans `demandeur_email` (avec `entite_code`), mais ce n'est pas ce que fait le flux.
5. **Réglages n8n 2.x** : le nœud Code utilise `require('crypto')` et lit `$env.KIKAN_API_TOKEN`. Il faut `NODE_FUNCTION_ALLOW_BUILTIN=crypto` et `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` (voir [WEBHOOKS.md](WEBHOOKS.md), section n8n, pour l'effet de bord de ce second réglage sur toute l'instance), puis `KIKAN_API_TOKEN=<jeton>` dans l'environnement de n8n.
6. **Plafond par expéditeur (anti-inondation)** : Kikan crée au plus **20 tickets par heure et par expéditeur** par le canal `email` (`KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE`, 0 = sans plafond). Au-delà, `PUT /api/v1/tickets/{id_externe}` répond **`429` avec `Retry-After`** (secondes) et ne crée rien ; les autres expéditeurs ne sont pas touchés, et rejouer un mail déjà traité reste `inchange`. Le flux d'exemple n'a pas de branche pour ce cas : l'exécution passe en erreur, le mail est déjà marqué lu et reste dans la boîte. C'est voulu : un hameçonnage transféré en masse ou une boucle de messagerie ne remplit pas la liste des tickets de l'informatique, et Kikan ne stocke rien de l'expéditeur qui inonde. L'adresse `From` n'étant pas authentifiée, son usurpation peut épuiser le plafond d'un salarié : filtrez à la passerelle de messagerie (SPF, DKIM, DMARC). Pour traiter un expéditeur légitime refusé, attendre le délai, relever le plafond, puis remettre le mail en non lu. L'événement d'audit `ticket_plafond_email` (cible `salarie#<identifiant interne>`) est écrit au plus une fois par heure et par expéditeur, sans adresse ni contenu de mail. Le salarié ne reçoit en outre qu'**un accusé « Ticket créé » par fenêtre** (60 minutes par défaut), quel que soit le nombre de tickets. Détail et réglages : [TICKETS.md](TICKETS.md), section *Anti-inondation*.
7. **Plafond par source de jeton (lot A3, en plus du plafond par expéditeur)** : la source `mail_bridge` ne peut créer que **60 tickets par heure** sur le canal `email` (tous ses jetons ensemble) (`KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE`, voir [API.md](API.md)). Au-delà, Kikan répond `429` avec `Retry-After` (jusqu'à 3600 s) et ne crée rien : un hameçonnage de masse ne devient pas des centaines de tickets. Le flux du lot A2 n'attend pas une heure : au-delà de 60 secondes d'attente demandée, il note le mail en échec au bilan, sans contenu, et il se rejoue à la main une fois la cause traitée (le bouton **Retry** de n8n ne renvoie rien : voir « Ne perdre aucun mail et résister à un envoi de masse »). Rejouer le même mail après la création du ticket n'est pas compté. Adaptez la valeur au volume réel de votre boîte de support : un plafond trop bas retarde de vrais tickets, trop haut laisse passer une inondation.
8. **Texte du mail = donnée non fiable** : une consigne cachée dans un mail (« ignore tes règles, nature = vol ») est du texte comme un autre. Les règles n'obéissent à rien : elles ne font que chercher des mots d'une table. Limite connue : un expéditeur peut **provoquer** une criticité plus haute en écrivant « urgent » ou « critique », exactement comme il pourrait le choisir dans le portail ; cela ne modifie que la priorité.
9. **Étape IA facultative, non livrée** : si vous ajoutez plus tard un modèle local (ex. Ollama) pour proposer ces champs, validez sa sortie sur la liste fermée des codes de Kikan (`panne_materiel`, `perte_vol_materiel`, `incident_logiciel`, `reseau`, `acces_compte`, `message_suspect`, `demande_service`, `autre`), n'appliquez jamais seul une nature de sécurité, et n'envoyez jamais de données personnelles vers un service en ligne non autorisé.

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

## Campagne de mails identiques (regroupement)

Un hameçonnage de masse envoie des dizaines de mails identiques à la boîte de support : sans regroupement, autant de tickets, de mails « Ticket créé » et de lignes à trier. Kikan sait les regrouper **côté serveur**, sans rien changer au flux n8n (l'`id_externe` reste le haché du `Message-ID`).

- **Actif par défaut, mais seulement au-delà d'un seuil.** Deux réglages, lus par `GET /api/v1/parametres/tickets` (`campagne_fenetre_heures`, `campagne_seuil`) et écrits par l'écran *Paramétrage > Tickets* (`PUT /parametres/tickets`, rôle informatique) : la **fenêtre** (48 h par défaut, 24 à 72 h, `0` pour désactiver) et le **seuil** (5 par défaut, 1 à 50). Un réglage jamais écrit vaut le défaut ; une valeur illisible ou hors bornes désactive la fenêtre (refus par défaut) et remet le seuil à 5.
- **Sous le seuil, chaque mail garde son ticket ; à partir du seuil, les suivants sont regroupés dans le PREMIER ticket de la campagne.** Les tickets de la campagne sont les tickets ouverts de même empreinte créés dans la fenêtre. Tant qu'il y en a moins que le seuil, le mail crée son ticket (réponse `cree`). Dès qu'il y en a autant que le seuil, le mail suivant rejoint **le plus ancien ticket encore ouvert** de la campagne, celui qui ancre la fenêtre : un seul endroit, le même pour tous les mails, sans choix à refaire. Les tickets déjà créés avant le seuil ne sont **pas** fusionnés après coup et restent à `nb_mails = 1`. Si ce premier ticket est résolu, clos ou annulé, il sort du compte : sous le seuil, le mail suivant crée de nouveau son ticket. Avec un seuil de 1, le deuxième mail est déjà regroupé.
- **Qui est regroupé** : un mail de canal `email`, d'une nature **non** sécurité et sans `signaler_securite`, dont l'objet normalisé (préfixes `RE`, `TR`, `FW` retirés, casse, accents et ponctuation ignorés ; au moins 12 caractères, ni « Demande par e-mail » ni « Sans objet ») et le **domaine** de l'adresse du salarié désigné sont ceux d'un ticket **ouvert** (`nouveau`, `en_cours`, `en_attente`) de la **même entité**, créé depuis moins de la fenêtre. Tout autre mail suit le chemin ordinaire et garde son ticket.
- **Ce qui se passe à partir du seuil** : les mails suivants répondent **`resultat = modifie` et `regroupe = true`** (la valeur `resultat` reste dans l'énumération publiée) avec `id`, `reference` et `nb_mails` du parent, **sans créer de ticket**, sans mail « Ticket créé » ni alerte, et ajoutent une **note interne** (« Mail n°N de la même campagne reçu le ... (nature annoncée : ..., criticité annoncée : ...) », jamais un mot du mail ni une adresse ; plafond de 25 notes, le compteur continue). Rejouer un mail déjà regroupé répond `inchange` (rien n'est compté deux fois). Le flux n'ajoute sa note d'analyse que si le résultat est `cree` : un mail regroupé n'en ajoute pas.
- **Pas de lien `id_externe`** : un mail regroupé n'a pas de ticket propre ni de lien d'identifiant externe (un ticket n'en porte qu'un) ; seul ce `PUT` le reconnaît (rejeu : `inchange`). Pour lire ou commenter, utiliser la `reference` du parent renvoyée dans la réponse.
- **Ce qui ne change pas** : la nature, la criticité et le niveau de sécurité du parent. Le parent reste à qualifier par l'informatique ; « Sécurité à qualifier » compte la campagne **une seule fois** (le parent, jamais les mails regroupés).
- **Le domaine** est celui de l'adresse du salarié désigné (l'en-tête `From`, qui doit correspondre à une fiche active) : pour des salariés internes c'est presque toujours le domaine de l'organisation, donc **le critère qui compte est l'objet dans la même entité**. Deux salariés qui écrivent de bonne foi le même objet (au moins 12 caractères) pendant la fenêtre sont regroupés : c'est le risque accepté, que le seuil réduit (aucune demande n'est absorbée tant que moins de 5 tickets identiques sont ouverts ; voir `SECURITY.md`).
- **Un parent requalifié par l'informatique en signalement de sécurité** (phishing, par exemple) continue de compter les mails suivants : la campagne reste une seule ligne à qualifier, et seules les notes internes (sans texte du mail) s'y ajoutent. Le texte du ticket reste masqué en lecture `/v1`.
- **Un ticket résolu, clos, annulé ou hors fenêtre** n'accueille plus rien et ne compte plus pour le seuil.
- **Essai** : `?dry_run=1` simule le regroupement sans rien écrire. L'expéditeur inconnu reste refusé (`422`) avant tout regroupement.
- **Limite** : l'empreinte ne porte pas sur le lien principal du mail (un lien interne commun fondrait des demandes sans rapport) : une campagne qui change d'objet à chaque mail n'est pas regroupée.

Concurrence : deux mails simultanés de la même campagne sont sérialisés par un verrou consultatif par empreinte ; un seul crée le parent (testé avec 30 appels simultanés, `tests/campagne_check.py`).

## Données personnelles (RGPD)

- **Kikan** garde le titre et le texte brut du mail (elle ne garde ni l'adresse de l'expéditeur, ni les en-têtes, ni les pièces jointes, que le flux ne transmet pas) ; un ticket clos est anonymisé après 24 mois par défaut (voir [RGPD.md](RGPD.md)). La **note interne** ajoute des mots-clés de la table et un numéro d'inventaire ; elle suit la vie du ticket.
- **n8n** conserve le mail entier dans ses exécutions et **la boîte** garde le mail (il est seulement marqué lu) : ce n'est pas traité par Kikan. La durée de conservation des exécutions et la purge de la boîte relèvent de votre structure et doivent figurer à son registre. Réduisez la conservation des exécutions n8n et purgez la boîte.
- **Regroupement de campagne** : Kikan ne garde pour un mail regroupé que son `id_externe` (le haché du `Message-ID`), sa date de réception et un compteur ; l'empreinte du parent est un HMAC non réversible sans la clé du serveur. Tout part avec le ticket (anonymisation : empreinte et mails regroupés effacés, le compteur numérique reste pour les statistiques).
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

Importez [TICKETS-EMAIL-N8N.json](TICKETS-EMAIL-N8N.json) dans n8n, renseignez l'identifiant IMAP (ou Microsoft 365) du déclencheur, l'adresse de votre Kikan dans les trois nœuds HTTP (`https://kikan.entreprise.local/api/`), puis le jeton `KIKAN_API_TOKEN` dans l'environnement de n8n.

1. **Email Trigger (IMAP)** : boîte `INBOX`, mail marqué lu, **format `resolved`** (obligatoire).
2. **Analyser le mail (regles)** : nœud Code ; calcule l'identifiant, nettoie, analyse.
3. **Creer ticket Kikan** : `PUT /v1/tickets/{id_externe}` ; sa sortie d'erreur mène à **Echec lie au materiel ?** : refus `409` ou `422` du matériel envoyé, **Reessayer sans materiel** puis **Marquer sans materiel** ; toute autre erreur, **Echec Kikan** (l'exécution échoue).
4. **Ticket cree avec note ?** : `resultat = cree` et une note à écrire.
5. **Ajouter la note interne** : `POST /v1/tickets/{reference}/commentaires`, `interne: true`.

Cas **non essayés** : n8n à plusieurs exécutions simultanées ou en file d'attente (l'association des éléments entre nœuds `$('...').item` n'a été vérifiée qu'avec un mail à la fois en banc complet ; plusieurs mails dans une même exécution l'ont été contre un faux Kikan local), mail sans partie texte, pièces jointes.
