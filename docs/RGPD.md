# Purge RGPD

Kikan conserve les données d'un salarié sorti pendant une durée **réglable**, puis les purge. La purge est lancée par un **bouton réservé à
l'informatique** (page *RGPD*), jamais automatiquement ; un **rappel par e-mail** prévient si elle n'est pas faite à l'échéance.

## Réglages (page RGPD)

![Page RGPD : réglages, salariés à purger, quarantaine du partage, documents de la GED](captures/rgpd-purge.png)

*Capture réalisée avec des données de démonstration.*

| Réglage | Par défaut | Plage | Rôle |
|---|---|---|---|
| Conservation après sortie | 12 mois | 0 à 240 mois | un salarié sorti est purgeable à partir de *date de sortie + cette durée* |
| Délai de grâce | 30 jours | 0 à 365 jours | temps pendant lequel un PDF ou une pièce jointe rangé en quarantaine reste avant suppression définitive |
| Conservation des tickets clos | 24 mois | 0 à 120 mois | un ticket fermé ou annulé est anonymisable à partir de *date de fermeture + cette durée* |
| Conservation des violations de données | 60 mois | 12 à 120 mois | durée propre aux dossiers d'incident avec violation potentielle (art. 33.5, à définir par votre organisation et son DPO) |
| Conservation des statistiques de tickets | 60 mois | 12 à 120 mois | suppression définitive des tickets anonymisés (ne peut pas être inférieure à la conservation des tickets clos) |
| Conservation du journal d'audit | 12 sur une installation neuve (une installation existante garde son réglage) | 0 ou 6 à 120 mois | durée au-delà de laquelle les entrées du journal d'audit peuvent être purgées manuellement (0 = illimitée ; modifier la durée ne supprime rien) |
| Conservation des machines virtuelles disparues | 12 mois | 1 à 120 mois | une machine disparue d'un import est effacée, note comprise, par la purge **automatique** passé ce délai |

Rien n'est codé en dur : ces six valeurs se modifient à tout moment, et chaque changement est journalisé. Le délai de grâce s'applique aux
documents purgés **à partir de la modification**. Les échéances de conservation des fiches, documents en quarantaine et tickets sont évaluées sur le jour local de l'organisation (`KIKAN_TIMEZONE`, `Europe/Paris` par défaut), tandis que les horodatages techniques - notamment l'expiration des jetons d'API et la date limite de purge du journal d'audit - restent évalués en UTC. Le rappel par e-mail se règle dans *Paramétrage, E-mails* (actif par défaut, relance toutes les
semaines).

## Déroulement

1. **Prévisualiser** : la liste des salariés dont la conservation est échue. Seuls ceux de la liste affichée sont purgés.
2. **Purger** : les données du salarié (fiche, remises, signatures, besoins, liens vers les systèmes externes comme GLPI) sont supprimées de Kikan, de façon irréversible. Les liens du matériel sont conservés : le matériel n'est pas une donnée personnelle. Les PDF scellés
   sont suivis dans la même transaction : il n'y a jamais de PDF oublié sans trace.
3. **Partage SMB, WebDAV ou volume local** : chaque PDF est copié dans le dossier `A_PURGER/` du même moteur, relu et comparé par empreinte
   SHA-256, puis l'original est supprimé. Si le partage est indisponible, le rangement est **réessayé** (bouton *Réessayer le rangement*).
4. **Suppression définitive** : une fois le délai de grace écoulé, le bouton *Supprimer définitivement les documents échus* efface les PDF.
   Pendant le délai, *Remettre à l'origine* replace un PDF à son emplacement (erreur de date de sortie, par exemple).
5. **SharePoint et DocuWare** : Kikan **ne supprime rien** dans ces GED. Il liste les documents (moteur, référence, échéance) ; l'équipe de la GED
   les supprime, puis l'informatique clique sur *La GED a supprimé ces documents*. *Copier la liste* facilite l'envoi à l'équipe de la GED.

## Dernière activité des salariés

| Question | Règle |
|---|---|
| Quelle donnée ? | La date locale du dernier événement Kikan lié au salarié, ou `null` si aucun événement n'est conservé. Le calcul à la lecture prend le plus récent des horodatages de remise de matériel, de retour d'un actif, de constat de non-restitution, de signature, de création ou de mise à jour publique d'un ticket, de création d'un besoin, de mise à jour d'un accès applicatif et de dernière connexion du compte portail lié. Le jour suit `KIKAN_TIMEZONE`. |
| Pourquoi ? | Repérer les fiches dormantes dans la liste des salariés. |
| Qui la voit ? | Les rôles informatique et RH, pour les fiches de leur périmètre d'entités, dans la liste interne `GET /users`. Lorsque le dernier ticket (y compris de sécurité) ou la dernière connexion du compte portail est l'événement le plus récent, le RH en voit la date dans ce champ malgré l'absence de droit de lecture des tickets. Les accès applicatifs comptent même avec `acces = false` et les besoins comptent même s'ils sont annulés. Le champ est absent pour le rôle lecture, le portail salarié et `/v1`. |
| Combien de temps ? | Aucune conservation propre. La date dépend des sources encore présentes, avec leurs durées de conservation respectives. |
| Comment l'effacer ? | Lorsque la fiche est supprimée ou purgée, la liste ne renvoie plus cette date. Retirer ou anonymiser une source la retire du calcul. |

Le calcul utilise les événements métier, à l'exclusion du journal d'audit et de la date de modification technique de la fiche. La date n'est inscrite ni dans les journaux, ni dans les URL, ni dans les captures.

## Rappels par e-mail

Aux destinataires informatique, un message regroupe (nombres seulement, aucun nom) :

- les salariés à purger ;
- les documents en quarantaine dont le délai de grace est écoulé ;
- les documents à faire supprimer par l'équipe de la GED (échéance dépassée) ;
- les documents qui n'ont pas pu être rangés en quarantaine.

## Traçabilité

Le journal d'audit enregistre la purge (nombre de salariés et de documents), chaque déplacement ou suppression, la confirmation de la GED et les
changements de réglage, **sans nom ni matricule**. Pour chaque PDF supprimé, il garde son **empreinte SHA-256** : on peut prouver qu'un document a
existé sans conserver de donnée personnelle.

Un accès applicatif attribué, modifié, retiré, importé ou annulé laisse au journal les **identifiants techniques** du salarié et de
l'application, l'accès avant et après, et le fait que la note a changé (jamais son texte). Un changement en masse est résumé par application,
200 salariés au plus par entrée ; le journal n'a pas de recherche par salarié dans ce détail. La **purge RGPD d'un salarié** supprime aussi ses
accès **sans ajouter ses identifiants au journal** ; ceux des entrées précédentes ne renvoient alors plus à aucune fiche et disparaissent avec
la purge du journal.

**Exports faits à l'écran** : chaque fichier de données personnelles remis à un compte laisse une entrée, pour savoir **qui a sorti des données
personnelles**.

| Action au journal | Fichier | Cible |
|---|---|---|
| `export_detentions` | détentions (CSV, Excel, PDF) | - |
| `export_acces` | « Qui a accès à quoi » (CSV, Excel) | - |
| `export_revue_rapport` | PDF scellé d'une revue des accès | `revues/<id>` |
| `export_remise_document` | PDF signé d'une remise, d'une restitution ou d'un échange | `remises/<id>` |

- **Contenu** : le compte, le format, le nombre de lignes (0 pour un export vide, 1 pour un PDF de remise), la portée du compte (`globale`, `aucune`
  ou les identifiants d'entités) et `filtre=oui` ou `non`. Jamais un nom, un matricule, ni la valeur d'un filtre. L'adresse IP n'y est pas.
- **Nombre de lignes d'un rapport de revue** : celui noté au journal à la clôture (`revue_cloturee`), jamais lu dans le PDF, dont le titre et les
  commentaires sont saisis. Si cette entrée manque (journal purgé), l'export porte `lignes=inconnu`.
- **Sens** : l'entrée est écrite une fois le fichier généré, juste avant l'envoi. Elle prouve que le fichier a été produit pour ce compte, pas que
  le téléchargement est allé au bout. Une génération qui échoue ne laisse pas d'entrée.
- **Pas de trace, pas de fichier** : si l'entrée ne peut pas être écrite, la réponse est `503` et aucun octet du fichier ne part. La limite est
  de 45 s depuis l'arrivée de la requête, génération comprise, sous les 60 s où nginx coupe : pas d'entrée pour un fichier jamais reçu.
- **PDF des détentions trop long** : la production s'arrête à cette limite, avec un message qui conseille Excel, CSV ou le filtre par entité
  (mesures dans le [guide utilisateur](GUIDE-UTILISATEUR.md), section 6.3). Un journal bloqué garde son propre message.
- **Limites** : l'affichage d'une page n'est pas un export et n'est pas tracé, même si ses données peuvent être copiées. Les pièces jointes des
  tickets ne le sont pas non plus à l'écran : la même adresse sert à les afficher. Le CSV des erreurs d'import est fabriqué dans le navigateur avec le
  résultat déjà affiché : le serveur ne voit pas ce téléchargement ; il ne contient que les numéros de ligne et les messages d'erreur du
  fichier envoyé par la même personne.
- **Conservation, accès et effacement** : ceux du journal d'audit, comme toute autre entrée.

Le journal ne conserve pas non plus ce qu'une personne a tapé en se connectant avec un compte inconnu (parfois l'adresse d'un tiers ou un mot
de passe saisi dans le mauvais champ) : il garde `inconnu:` suivi d'une empreinte non réversible, qui permet de reconnaître des tentatives
répétées sans donnée personnelle. La purge d'un salarié supprime aussi sa ligne de correspondance avec un système externe (GLPI par exemple).
Les entrées de journal enregistrées avant cette protection ne sont pas réécrites.

Le journal d'audit est **chaîné par HMAC-SHA-256** (`audit_log.chaine_seq`, `chaine_precedent`, `chaine_empreinte`) et reste compatible avec la purge RGPD : lorsque le réglage *Conservation du journal d'audit* est fixé entre 6 et 120 mois (12 mois sur une installation neuve ; `0` = illimitée), une purge manuelle réservée au rôle `informatique` (`POST /rgpd/purge-audit`, après prévisualisation dans `GET /rgpd/purge-preview` et confirmation) supprime définitivement les entrées antérieures à la date limite recalculée côté serveur en UTC. Si des lignes chaînées en tête du journal sont supprimées, un **point d'ancrage signé** est consigné dans `audit_ancres` (date limite, nombre de lignes purgées, dernier rang et empreinte purgés, chaîne des ancres, aucune donnée personnelle) dans la même transaction que la suppression et la trace `audit_purge` : la vérification d'intégrité (`GET /audit/integrite`, `GET /v1/audit/integrite`, `python -m app.audit_chaine`) reste ainsi valide après purge et ne renvoie aucune donnée personnelle. Les sauvegardes conservent les entrées purgées jusqu'à leur expiration ; les PDF scellés des remises ne sont pas concernés par cette purge. Lorsque l'export SIEM syslog RFC 5424 est activé dans `.env` (`KIKAN_SIEM_ACTIF=true`), seules les métadonnées minimisées sont transmises (`id`, `ts`, `actor`, `action`, `target`, `status`, `ip`, `confirme_par`, `seq`, `hash`), à l'exclusion du champ `detail`, des mots de passe, jetons et corps de requête ; la durée de conservation côté SIEM relève de la politique de l'organisation et de son DPO. Sans événement à envoyer, l'export émet un signal de vie toutes les `KIKAN_SIEM_SIGNAL_VIE_SEC` secondes (300 par défaut, `0` pour le désactiver) : intervalle, curseur `chaine_seq` et en-tête syslog seulement, aucune donnée personnelle. Les rangs qu'il n'a pas pu envoyer sont annoncés par une trame `trou-export` : cause, rangs et nombre d'entrées, aucune donnée personnelle ; après une reprise du journal, la purge attend que cette annonce soit partie (HTTP 409). Tant que l'export SIEM est actif, la purge du journal d'audit est en outre limitée au dernier rang `chaine_seq` déjà exporté (curseur `siem_derniere_seq`) : les entrées antérieures à la date limite mais de rang supérieur sont conservées, et la réponse comme l'entrée `audit_purge` indiquent que la purge est limitée par l'export syslog ; un curseur absent, illisible ou incohérent (négatif ou supérieur à la dernière séquence du journal) fait refuser la purge (HTTP 409, rien n'est supprimé, refus par défaut). La suppression se fait par lots de 1000 entrées au plus (`LOT_PURGE_AUDIT`), chaque lot dans sa propre transaction : le verrou de chaîne (`4_100_841`) est pris d'abord, comme pour l'écriture d'audit, avant toute lecture ou suppression. Les lignes sans rang purgeables et antérieures à la chaîne sont supprimées d'abord, par `id` (aucune ancre tant qu'il en reste : `verifier_chaine` les exige avant la chaîne) ; les lots chaînés ne sont ensuite traités que s'il ne reste aucune ligne sans rang et suivent un préfixe continu de `chaine_seq` : la purge s'arrête au premier rang non purgeable (date ou curseur SIEM) ou discontinu au lieu de laisser un trou, et chaque lot chaîné consigne l'ancre signée de son dernier `chaine_seq` supprimé dans la même transaction, puis validation. Le verrou n'est tenu que le temps d'un lot, ce qui laisse les écritures d'audit concurrentes aboutir entre les lots ; une interruption entre deux lots laisse la chaîne vérifiable. S'il reste une ligne sans rang non purgeable, la purge chaînée est suspendue sans erreur et la réponse l'indique (`purge_chaine_suspendue: true`, `raison_suspension_chaine: "ligne_sans_rang"`) ; elle reprend à la purge suivante une fois cette ligne éligible. Une ligne sans rang ou aux données de chaînage incomplètes, située après le début de la chaîne, est une rupture : la purge ne la supprime jamais, pour ne pas en effacer la trace. Si les ancres de purge ou, à défaut, l'origine signée ne sont pas vérifiables (clé HMAC changée comprise), rien n'est supprimé (`raison_suspension_chaine: "origine_absente"`). Dans ces deux cas, les entrées échues sont conservées au-delà de la durée prévue tant que la rupture n'est pas analysée : traiter l'alerte sans attendre. La durée d'attente du verrou et sa durée de détention sont mesurées par lot. Le test de concurrence PostgreSQL réel (`tests/purge_audit_concurrence_check.py`, lancé par `tests/run_all.sh`) vérifie les écritures parallèles, la chaîne, l'absence d'interblocage et rapporte ces deux mesures. La purge du journal d'audit peut aussi être **planifiée la nuit** : désactivée par défaut, elle s'active dans les réglages RGPD (`purge_audit_planifiee`) avec la durée de conservation existante (`retention_audit_mois` ; `0` = rétention illimitée, rien n'est purgé). Elle s'exécute dans le planificateur existant de l'API (`reminders.tick`, passage toutes les 5 minutes), une fois par jour local à partir de 03:00 (heure de l'organisation), avec l'acteur système `systeme` dans `audit_purge` ; la purge manuelle garde le compte administrateur demandeur. Elle réutilise `purger_audit` (mêmes lots courts, mêmes ancres, même garde du curseur syslog, chaîne vérifiable) et un verrou consultatif de session dédié (`pg_try_advisory_lock(4_100_842)`, connexion hors pool) partagé par les purges manuelle et planifiée, qui empêche deux purges de se chevaucher sans bloquer les écritures d'audit. L'entrée finale `audit_purge` donne le total supprimé, la limite et les ancres, sans donnée personnelle ; pour la purge manuelle, l'acteur tracé reste le compte administrateur qui l'a demandée. Sans export SIEM actif, seule la limite de date s'applique. Pour une purge planifiée réussie, la trace `audit_purge` et le marqueur du jour (`purge_audit_dernier_jour`) sont validés par le même commit : une interruption avant ce commit ne laisse aucune trace partielle et le même jour ne peut pas produire deux traces. Un refus (409) est isolé sans arrêter le planificateur et sans rien supprimer : le jour est explicitement marqué traité (pas de nouvelle tentative le même jour), le refus est journalisé dans les logs (`kikan.purge`) et dans le journal d'audit par une entrée `audit_purge_refusee` de l'acteur `systeme` (sans donnée personnelle), validés ensemble ; le motif est explicite par cas (`RefusPurgeAudit.motif` : `garde_syslog` pour la garde du curseur syslog, `retention_illimitee` si la conservation passe à 0 entre les deux lectures, `refusee` sinon), sans déduire la cause du seul statut 409. L'état de la purge est visible dans la page RGPD (carte « Purge planifiée du journal d'audit ») et lisible par l'API : `GET /rgpd/purge-audit/etat` pour le rôle `informatique` (404 hors droits) et `GET /v1/rgpd/purge-audit/etat` (droit `rgpd_lecture`, portée globale, lecture tracée, 404 hors droit ou portée limitée). Il contient seulement la dernière exécution (date UTC, mode `manuelle` ou `planifiee`, nombre de lignes purgées, issue et motif d'arrêt éventuel comme `garde_syslog` ou `ligne_sans_rang`), la prochaine exécution prévue (prochain 03:00 heure locale converti en UTC, ou `null` si la planification est désactivée ou la rétention illimitée), le réglage actif et `retention_audit_mois` : aucun compte, acteur, cible, adresse IP ni texte libre. L'état de la purge est visible dans la page RGPD (carte « Purge planifiée du journal d'audit ») et lisible par l'API : `GET /rgpd/purge-audit/etat` pour le rôle `informatique` (404 hors droits) et `GET /v1/rgpd/purge-audit/etat` (droit `rgpd_lecture`, portée globale, lecture tracée, 404 hors droit ou portée limitée). Il contient seulement la dernière exécution (date UTC, mode `manuelle` ou `planifiee`, nombre de lignes purgées, issue et motif d'arrêt éventuel comme `garde_syslog` ou `ligne_sans_rang`), la prochaine exécution prévue (03:00 heure locale converti en UTC : aujourd'hui tant que le marqueur `purge_audit_dernier_jour` du jour est absent, y compris après 03:00, puis le lendemain une fois le jour marqué traité ; `null` si la planification est désactivée ou la rétention illimitée), le réglage actif et `retention_audit_mois` : aucun compte, acteur, cible, adresse IP ni texte libre. À la lecture, la date est parsée en date ISO naïve valide (toute date corrompue ou texte libre invalide neutralise la dernière exécution), les types de `mode`, `lignes_purgees` et `issue` sont validés strictement (valeur invalide neutralisée) et un `motif` non textuel ou inconnu (par exemple une liste) est remplacé par `null` sans erreur.

La purge contrôle d'abord tout le journal et se suspend si elle trouve une rupture : les entrées échues sont alors conservées. Pour la relancer, l'informatique déclare une **reprise** sur le serveur (`python -m app.audit_reprise`, voir [INSTALLATION.md](INSTALLATION.md)). La **trace de cette reprise** (identifiant du compte déclaré, date, motif, état constaté) sert à prouver pourquoi des entrées d'un journal abîmé ont été effacées. Elle est conservée **5 ans par défaut, réglable** de 12 à 120 mois (page *RGPD* ou `PUT /v1/rgpd/retention`, `retention_reprise_audit_mois`), et **jamais moins que le journal lui-même** : ce plancher est calculé à chaque purge. Avec un journal illimité (`0`), rien n'est purgé, trace comprise. À l'échéance, la trace est effacée ; il ne reste qu'une ancre signée, sans donnée personnelle, qui indique qu'une rupture a été reconnue. Le motif est un texte libre de 10 à 200 caractères : **aucune donnée personnelle ne doit y figurer**. Les entrées antérieures à la reprise partent à leur date ou, comme cette date n'est pas prouvée, au plus tard quand la reprise atteint elle-même la durée du journal.

**File d'attente du journal d'audit** (`audit_attente`) : 1. *Quelle donnée* : exactement celle d'une entrée du journal (date, compte, action, cible, statut, adresse IP, détail, compte qui a confirmé), et une signature. 2. *Pourquoi* : ne pas perdre la trace quand le journal ne peut pas être écrit tout de suite. 3. *Qui la voit* : personne à l'écran ni par l'API, qui ne donnent que des nombres et des dates (rôle `informatique`, ou droit `audit_lecture`) ; les personnes qui administrent la base. 4. *Combien de temps* : jusqu'au versement, quelques secondes en temps normal ; au plus la durée du journal. Une ligne modifiée en base reste jusqu'à cette échéance ; datée dans le futur en base, elle reste jusqu'à effacement par un administrateur de la base. 5. *Comment l'effacer* : au versement, puis comme toute entrée du journal ; la purge du journal efface aussi les lignes échues de la file (avec un export SIEM actif, seulement les lignes modifiées : les autres sont versées avant d'être purgées). Les sauvegardes de la base contiennent la file.

## Journaux de connexion : activité et identifiant SSO (UPN)

Cette section **documente l'existant** (décision du DPO du projet du 12/12/2026) : aucune donnée nouvelle n'est collectée.

- **Ce que le journal d'audit enregistre à une connexion** : la date (UTC), l'adresse IP, l'action, le compte, et pour une connexion Microsoft 365 d'un compte opérateur (`informatique`, `rh`, `lecture`) le **nom d'utilisateur Microsoft (UPN)** dans le champ `detail` (action `sso_login_ok`, `backend/app/routers/sso.py:316`). Le même UPN apparaît dans l'action `sso_test_ok` du test de connexion (`backend/app/routers/sso.py:299`), dans `compte_lie_sso` quand l'informatique lie un compte (`backend/app/routers/auth.py:879`), et dans le détail d'un refus pour absence de MFA d'un opérateur, sous l'acteur `anonyme` (`backend/app/routers/sso.py:293` et `:300`). La date de dernière connexion est aussi gardée sur le compte (`derniere_connexion`, `backend/app/routers/sso.py:140`).
- **Compte demandeur** : jamais d'UPN au journal, seulement le pseudonyme `dem-<identifiant>` et le détail `demandeur` (`backend/app/routers/sso.py:314`, `backend/app/auth.py:320-324`).
- **Connexion LDAP** : le journal garde le compte, l'adresse IP et le détail `ldap` (`backend/app/routers/auth.py:284`). **L'UPN et le DN ne sont pas journalisés** pour LDAP : seul le SSO Microsoft 365 trace l'UPN. Une identité acceptée par l'annuaire mais refusée par Kikan est tracée sous le pseudonyme du compte qui lui est lié, sinon sous l'acteur `anonyme` (`backend/app/routers/auth.py:277`).
- **Échecs en rafale** : au-delà de 60 échecs par minute et par adresse, ou 120 toutes adresses confondues, seul le premier échec de chaque compte existant est encore détaillé ; les autres sont comptés dans une entrée `connexion_echecs_total` sans adresse IP ni identifiant (`backend/app/echecs_connexion.py`). Avec LDAP, un identifiant d'annuaire (matricule ou e-mail) qui désigne un compte demandeur par une seule fiche présente (salarié non sorti) est journalisé sous son pseudonyme `dem-<identifiant>`, jamais tel que saisi ; il l'était sous une empreinte `inconnu:` s'il différait du nom du compte. **Limite connue (exactitude)** : une saisie égale au nom d'un compte Kikan est toujours notée sous ce compte, actif ou non, quelle que soit la personne qui la fait : l'entrée dit quel compte a été visé, pas qui a essayé. Un arrêt brutal perd ce qui n'est pas encore écrit (total et premiers échecs de compte). Moins d'adresses IP sont donc conservées ; aucune donnée nouvelle.
- **Finalité** : non-répudiation et sécurité du traitement (art. 32) : savoir qui s'est connecté, quand, et par quel annuaire (SSO Microsoft 365, LDAP ou mot de passe local), pour imputer les actions d'administration et repérer une intrusion.
- **Base légale** : celle du registre existant (fiche **T-04**), intérêt légitime (art. 6.1.f) et sécurité du traitement (art. 32).
- **Qui la voit** : le rôle `informatique` seul lit le journal (`backend/app/routers/audit_log.py:35-37`). `GET /v1/audit` ne renvoie ni adresse IP ni détail, donc pas d'UPN (fiche T-06), et l'export SIEM facultatif exclut `detail` (voir *Traçabilité*).
- **Durée de conservation** : celle du journal d'audit déjà décrite plus haut (réglage `retention_audit_mois` : 12 mois sur une installation neuve, 6 à 120 mois, ou `0` = illimitée, valeur que garde une installation antérieure sans réglage).
- **Effacement** : la purge du journal (`POST /rgpd/purge-audit` manuelle, rôle `informatique`, ou purge planifiée nocturne activée dans les réglages RGPD), limitée au dernier rang déjà exporté vers le SIEM lorsqu'il est actif (curseur `siem_derniere_seq`, refus HTTP 409 si le curseur est absent) ; le journal est chaîné, donc ses entrées ne sont pas réécrites une à une. Les sauvegardes gardent les entrées purgées jusqu'à leur expiration.
- **Champ `code` des erreurs** : le champ technique `code` ajouté aux erreurs hors `/v1` (langue de l'instance, issue #539, `backend/app/main.py:188-197`) est une valeur statique choisie dans un registre (`backend/app/codes_erreurs.py`), **sans donnée personnelle**, sans valeur saisie ni identifiant, et n'est pas stocké.

**Lectures de données personnelles par l'API `/v1`** (salariés : liste, fiche, parcours d'arrivée et de départ, matériel détenu,
recherche ; remises, besoins, demandes de postes, machines virtuelles (liste, sources, réglages et fiche), tickets et liste de leurs pièces jointes ; et les lectures déjà tracées : documents, pièces jointes,
chartes, accès, rapports, journal, revues, RGPD, exploitation, comptes, jetons, entités) :
1. *Quelle donnée* : nom et identifiant du jeton, adresse IP de l'appelant, compte délégant et délégation pour un assistant,
identifiants internes des salariés lus et de l'objet lu (pseudonymes, donc données personnelles), nombre d'éléments, présence d'un filtre.
Jamais de nom, de matricule, d'e-mail, d'identifiant externe ni de terme cherché. 2. *Pourquoi* : savoir qui a consulté quoi, le
prouver et détecter un abus (art. 5.2 et 32). 3. *Qui la voit* : le rôle `informatique` ; `GET /v1/audit` ne donne ni adresse IP
ni détail ; l'export SIEM, s'il est activé, reçoit l'action, la cible et l'adresse IP, sans le détail. 4. *Combien de temps* :
celui du journal d'audit (réglage `retention_audit_mois` : 12 mois sur une installation neuve ; une installation existante garde son réglage). 5. *Comment l'effacer* : purge du journal ; pas de
retrait ligne à ligne. Après la purge d'un salarié, son identifiant interne ne renvoie plus à une personne.
Les listes de matériel (renouvellements compris) et les écrans de machines virtuelles ne sont pas tracés, alors qu'un nom de poste peut
rappeler une personne ; les lectures `/v1/vm*` sont toutes tracées.

## Registre des traitements

Un **modèle de registre des activités de traitement** (article 30 du RGPD), prérempli avec ce que fait Kikan (finalités, données, destinataires, durées, mesures de sécurité), est fourni dans [modeles/registre-traitements-rgpd.md](modeles/registre-traitements-rgpd.md). À compléter par votre organisation et à faire valider par son DPO. La fiche **T-06** couvre l'API `/v1` (jetons d'outil et d'assistant, lectures de contrôle, rapport de revue par matricule, alerte de rapport altéré). Ses choix de conception ont été validés par le DPO du projet le 01/12/2026 : base légale de l'intérêt légitime (piloter l'application pour automatiser des actions), assistant hébergé localement sans transfert hors UE ni sous-traitant, matricule dans le rapport `/v1`, jetons d'outil tenus par l'informatique, durée maximale d'un jeton de 365 jours. Votre organisation reprend la fiche avec son DPO si son usage diffère.

## Paramètres à définir par chaque organisation

> **Position du DPO du projet (2026-11-28)** : toutes les durées doivent être paramétrables pour s'adapter à chaque structure.

Kikan fournit des valeurs par défaut raisonnables mais n'impose pas de politique juridique : chaque point ci-dessous relève du **responsable de traitement et de son DPO** dans l'organisation qui déploie Kikan.

| Paramètre | Valeur par défaut dans Kikan | Où le régler | Décision et éléments d'appréciation (responsable de traitement et DPO) |
|---|---|---|---|
| **Conservation du journal d'audit (`audit_log`)** | `12` mois sur une installation neuve. Une installation existante garde ce qu'elle avait, soit `0` (illimitée) sans réglage enregistré : **pour appliquer 12 mois, l'informatique le règle elle-même** | Page *RGPD* (`retention_audit_mois`, `0` ou `6` à `120` mois) + purge manuelle confirmée (`POST /rgpd/purge-audit`) ; par l'API `/v1` (`PUT /v1/rgpd/retention`), seules les durées bornées (`6` à `120` mois) sont acceptées (`0`/illimitée ou baisse refusé en `422` et tracé sans donnée personnelle) | À définir par chaque organisation et son DPO (ex. 6 à 12 mois selon recommandation CNIL usuelle, ou 24 mois pour un besoin d'audit ISO 27001). Le journal ne stocke aucun nom de salarié ni mot de passe (comptes internes, pseudonymes `dem-<id>` à l'écran interne, empreintes `inconnu:...`), mais conserve les identifiants de comptes internes et adresses IP. Par l'API `/v1` (`GET /v1/audit`, contrat `1.33.0`), tout pseudonyme `dem-<id>` est remplacé par la valeur fixe non corrélable `demandeur` (champs `actor`, `target` et tri `tri=actor`). |
| **Conservation de la trace d'une reprise du journal d'audit** | `60` mois (5 ans), ou la durée du journal si elle est plus longue | Page *RGPD* (`retention_reprise_audit_mois`, `12` à `120` mois) ; par l'API `/v1`, allongement seulement. L'écran et `/v1` donnent la durée réellement appliquée (`retention_reprise_audit_appliquee_mois`, `0` : illimitée) | Le défaut de 5 ans a été validé par le DPO du projet. Durée à confirmer par chaque organisation : assez longue pour justifier l'effacement d'entrées d'un journal abîmé, sans dépasser ce besoin. |
| **Analyse d'impact (AIPD, art. 35 RGPD)** | Non requise par défaut (proposition motivée à consigner au registre), sauf si l'organisation juge au moins deux critères CNIL/G29 réunis | Registre des traitements (`docs/modeles/registre-traitements-rgpd.md`) | À évaluer et décider par chaque organisation et son DPO. Critères par défaut : aucune donnée sensible (art. 9), aucun profilage ni décision automatisée, pas de surveillance systématique des salariés, signature manuscrite non biométrique (image insérée dans le PDF scellé uniquement, non utilisée pour identifier). Points d'attention à apprécier : vulnérabilité du lien employeur/salarié (critère G29), présence des constats de non-restitution (liste fermée, réservée IT) et des tickets sécurité / violations (art. 33.5). Un assistant conversationnel hébergé hors de l'organisation (au lieu de l'hébergement local prévu par Kikan) impose de refaire cette analyse. |
| **Durée de conservation des sauvegardes** | `30` jours glissants + 1re sauvegarde de chaque mois sur `12` mois (environ 42 archives chiffrées `age`) | `.env` : `KIKAN_BACKUP_KEEP_DAYS` (défaut `30`) et `KIKAN_BACKUP_KEEP_MONTHS` (défaut `12`) | À définir par chaque organisation et son DPO selon le compromis reprise après sinistre / minimisation. Les sauvegardes contiennent encore les données déjà purgées dans Kikan jusqu'à expiration de l'archive (à mentionner au registre ; en cas de restauration, la purge est relancée). |
| **Base légale - T-01 (Cycle de vie salariés et besoins matériel)** | Proposition par défaut : intérêt légitime (art. 6.1.f) et/ou exécution du contrat de travail (art. 6.1.b) ; durée après sortie `12 mois` | Page *RGPD* (`retention_apres_sortie_mois`, `0` à `240` mois) et registre des traitements | À définir par chaque organisation et son DPO (dotation des outils de travail à l'embauche, suivi des mouvements et récupération du patrimoine matériel au départ ; mention à figer dans le registre et la notice d'information). |
| **Base légale - T-02 (Remises, échanges, restitutions signées et chartes)** | Proposition par défaut : intérêt légitime (art. 6.1.f) ; conservation après sortie `12 mois`, délai de grâce `30 jours` | Page *RGPD* (`retention_apres_sortie_mois`, `purge_delai_grace_jours`) et `.env` (`KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE`) | À définir par chaque organisation et son DPO (protection du patrimoine informatique, preuve de remise/restitution et opposabilité de la charte informatique, ISO 27001 A.5.9 à A.5.11 ; non-restitution limitée à une liste fermée sans texte libre). |
| **Base légale - T-03 (Droits d'accès applicatifs et revues périodiques)** | Proposition par défaut : intérêt légitime (art. 6.1.f) et sécurité des traitements (art. 32) | Page *RGPD* (lignes purgées avec la fiche salarié ; rapports PDF de clôture scellés conservés selon politique interne) | À définir par chaque organisation et son DPO (maîtrise des habilitations applicatives, détection des comptes orphelins après départ et preuve de revue périodique, ISO 27001 A.5.15 / A.5.18). |
| **Base légale - T-04 (Comptes Kikan, authentification SSO/LDAP et audit)** | Proposition par défaut : intérêt légitime (art. 6.1.f) et sécurité des traitements (art. 32) ; audit `12` mois sur une installation neuve (une installation existante garde son réglage) | Page *Comptes* (désactivation/suppression), `.env` (TTL session), page *RGPD* (`retention_audit_mois`) | À définir par chaque organisation et son DPO (contrôle d'accès à l'outil, cloisonnement par entité et traçabilité des opérations sensibles). |
| **Base légale - T-05 (Tickets d'assistance, portail salarié et violations art. 33.5)** | Proposition par défaut : intérêt légitime (art. 6.1.f) pour le support ; obligation légale (art. 6.1.c + art. 33.5) pour la documentation des violations de données | Page *RGPD* (`retention_tickets_clos_mois` défaut `24`, `retention_violations_mois` défaut `60`, `retention_stats_tickets_mois` défaut `60`) | À définir par chaque organisation et son DPO (gestion du support informatique interne ; notification à la CNIL sous 72 h par le responsable de traitement art. 33.1, documentation interne de toute violation art. 33.5). |

## Limites à connaître

- **Les sauvegardes** (30 jours, puis une par mois pendant un an) contiennent encore les données purgées jusqu'à leur expiration. À mentionner dans
  le registre des traitements. Après une restauration, relancer la purge.
- Pendant le délai de grace, le nom du fichier en quarantaine contient encore le nom du salarié (il est identique à celui d'origine).
- Les chartes d'usage et les autres documents de l'organisation ne sont pas concernés.
- Le texte de la charte lu à l'écran (aide à la lecture) est dérivé du PDF de la charte à chaque lecture et n'est jamais conservé : il disparaît avec la charte (sauvegardes et purge comprises), sans aucune donnée personnelle de la personne qui le lit.

## Notes libres du matériel

Le champ `notes` d'un matériel est un texte libre (2 000 caractères à l'écran, 500 par l'API `/v1`) : il peut contenir, malgré la consigne, une donnée personnelle (nom d'un salarié, circonstance d'un incident). Il n'est donc **lu que par le rôle `informatique`**, qui gère le parc et seul l'écrit. Pour les rôles `rh` et `lecture`, la liste du matériel, la fiche d'un matériel et le matériel détenu par un salarié (écran des départs) arrivent **sans le champ** : ni valeur vide ni `null`, une note masquée et une absence de note donnent la même réponse. Le contrat `/v1` (`AssetOut`), l'état des remises (CSV, PDF, Excel), le récapitulatif de remise, les documents signés et la recherche globale ne l'ont jamais porté. La note est conservée tant que le matériel existe ; elle s'efface en vidant le champ dans la fiche ou en supprimant le matériel (elle reste dans les sauvegardes jusqu'à leur expiration).

## Fiches salariés : minimisation par rôle

| Lecture | `informatique` | `rh` | `lecture` |
|---|---|---|---|
| Liste `GET /users` | champs affichés | champs affichés | champs minimaux |
| Fiche `GET /users/{id}` | fiche complète | fiche complète (pour la modifier) | champs minimaux |
| Tableau de bord `GET /accueil` (départs bornés à 50) | champs accueil détaillés (`date_sortie` incluse) | champs accueil détaillés (`date_sortie` incluse) | champs accueil minimaux (sans `date_sortie`, tri par nom, sans *Sortis récents*) |

**Champs affichés** (`informatique` et `rh`) : identifiant, matricule, nom, prénom, entité, service, poste, statut, dates d'arrivée et de sortie (ce que montrent les écrans Utilisateurs, Tableau de bord, Sorties, Remises, Accès et Besoins). **Champs minimaux** (`lecture`, et par défaut tout rôle autre que `informatique` et `rh`) : identifiant, matricule, nom, prénom, entité, statut ; ni service, ni poste, ni dates d'arrivée et de sortie. Sur `GET /accueil`, les listes de départs (bornées à 50 lignes côté serveur) ne renvoient que les champs utiles à l'écran (`id`, `nom`, `prenom`, `matricule`, `statut`, plus `date_sortie` pour `rh` et `informatique` uniquement, toujours sous-ensembles des vues `/users`), et les clés de compteurs ou de sorties non autorisées au rôle sont absentes de la réponse. Les écrans du rôle `lecture` n'ont ni colonne, ni tri, ni ligne de fiche pour ces champs (Utilisateurs, Tableau de bord « Départs à suivre » trié par nom, Sorties). Les autres routes qui renvoient encore ces champs au rôle `lecture` (parcours de départ et d'arrivée, besoins, rapports, revue des accès, récapitulatifs de remise, statistiques par service) sont fermées par une seconde PR. **Retirés** de la liste pour tous les rôles : e-mail, acronyme, compteur de documents, dates de création et de modification de la fiche (ils ne sont pas lus en base). L'informatique voit l'e-mail et l'acronyme dans le panneau de détail d'un salarié, lus un salarié à la fois (`GET /users/{id}`) ; si cette lecture échoue, le panneau le dit au lieu d'afficher un champ vide. La liste du matériel `GET /assets` ne porte pas non plus les dates de création et de modification. Un champ retiré est **absent** de la réponse (ni vide ni `null`). Le périmètre ne change pas : hors périmètre, `404` comme un salarié inexistant ; une écriture refusée au rôle reste `403`. Le formulaire de modification relit toujours la fiche complète (`GET /users/{id}`) avant de s'ouvrir, pour qu'un enregistrement n'efface jamais un champ absent de la liste. Aucune donnée nouvelle n'est collectée ; la fiche est conservée et effacée comme avant (purge RGPD des salariés sortis, suppression par l'informatique). Les listes de saisie qui ne servent qu'à ces champs (services `GET /users/catalogue/services`, postes `GET /postes`) sont réservées à `rh` et `informatique`.

## Machines virtuelles (lots A1 et A2)

Caractéristiques des machines (nom, identifiants, état, système, vCPU, mémoire, hôte, grappe) et une note libre ; un nom ou une note peut désigner une personne. Finalité : inventaire et correctifs. Accès : rôle informatique, jetons outil à portée globale (`vm_lecture` ou `vm_ecriture`) et jetons assistant délégués par un compte informatique à portée globale (`vm_lecture` uniquement, lecture tracée). Journal : identifiants et nombres, jamais de nom ni de note. Effacement : suppression d'une machine disparue ou d'une source avec toutes ses machines. Import d'un export VMware : seules les colonnes d'inventaire sont lues (ni adresses, ni annotations, ni disques), le fichier n'est pas conservé, l'historique ne garde que l'auteur et des nombres. Conservation : les machines disparues sont purgées automatiquement, note comprise, après 12 mois (réglable de 1 à 120 sur la page ; par l'API, allongement seulement).

## Source d'inventaire et de vulnérabilités (EDR, lot E1)

Socle désactivé par défaut (`edr_actif = 0`, aucun appel réseau). Minimisation stricte : seules les données techniques utiles au rapprochement (`id_edr`, `nom_hote`, `numero_serie`, `uuid_materiel`, `os_nom`, `derniere_vue_le`, `disparue_le`, CVE et logiciels/versions) sont prévues dans les tables tampons (`edr_sources`, `edr_machines`, `edr_machine_cves`, `edr_machine_logiciels`) ; aucune adresse IP, adresse MAC, compte utilisateur, alerte ou détection n'est collectée ni stockée.

Les cinq questions :
1. **Quelle donnée** : identifiants techniques de machines (`nom_hote` pouvant parfois contenir un nom de salarié, `numero_serie`, `uuid_materiel`, `os_nom`), liste de logiciels/versions et CVE associées, dates de dernière vue et de disparition. Aucun utilisateur connecté, IP ni MAC.
2. **Pourquoi** : rapprocher plus vite le parc des avis CERT-FR (gestion des vulnérabilités, ISO 27001 A.8.8).
3. **Qui la voit** : uniquement le rôle `informatique` (dans les lots suivants, avec cloisonnement par entité) ; aucune route exposée dans le lot E1.
4. **Combien de temps** : conservation réglable d'une machine absente avant purge, **30 jours par défaut** (bornes `7` à `365` jours ; valeur illisible = `365` jours pour éviter tout effacement prématuré).
5. **Comment l'effacer** : purge automatique planifiée (`reminders.tick` -> `edr_socle.purger_disparues`, trace d'audit `edr_purge` scellée dans la même transaction avec des nombres uniquement, sans nom de machine ni CVE) et suppression en cascade lors de la suppression de la source.

## Demandes d'ajout de poste (lot 0b-2)

**Mail d'expéditeur inconnu** : 1. *Donnée* : l'adresse annoncée par un expéditeur sans fiche salarié. 2. *Finalité* : permettre à l'informatique de qualifier le ticket et de répondre. 3. *Qui la voit* : l'informatique (note interne du ticket ; jetons `tickets_lecture` + `tickets_interne`) ; jamais un journal, l'audit ni le portail. 4. *Conservation* : celle du ticket ; l'empreinte HMAC du plafond est purgée après une heure. 5. *Effacement* : anonymisation du ticket clos (notes supprimées).

Une demande d'ajout de poste garde le libellé proposé, un motif court (200 caractères, avec l'avertissement « ne pas indiquer de nom de salarié »), le compte ou le jeton demandeur, la décision, le commentaire du validateur et le compte validateur ; **aucun salarié**. Elle est visible du rôle informatique et de son demandeur (un jeton ne lit que les siennes). Une demande **traitée** est effacée **automatiquement 12 mois après son traitement** par le planificateur (passage toutes les 5 minutes, entrée d'audit `postes_demandes_purge` avec le seul nombre) ; une demande en attente reste jusqu'à son traitement. La notification et l'e-mail au demandeur ne contiennent que le libellé, la décision et le commentaire.

## Rôle lecture : service, poste et dates retirés des autres écrans

En plus de la fiche salarié (`GET /users`, section plus haut), le rôle `lecture` ne reçoit le service, le poste et les dates d'arrivée et de sortie par aucune autre route. La règle est unique côté serveur (`backend/app/lecture_minimisee.py`, refus par défaut : seuls `informatique` et `rh` les reçoivent). Un champ retiré est **absent** de la réponse.

| Écran ou route | Rôle `lecture` | `rh` et `informatique` |
|---|---|---|
| Parcours de départ `GET /parcours/depart/{id}` | sans service ni date de sortie ; « Départ déclaré » sans date ; retard dit sans nombre de jours (`en_retard`) | inchangé (date, `retard_jours`) |
| Parcours d'arrivée, récapitulatifs de remise et de restitution | `404`, comme une ressource inexistante | inchangé |
| Besoins `GET /besoins`, `GET /besoins/ouverts/{id}` | sans date d'arrivée ni date souhaitée (qui vaut la date d'arrivée par défaut) ; tri par nom du salarié | inchangé |
| Rapports `GET /reports/holdings` (JSON, CSV, Excel, PDF) | sans colonne Service ; `?service=` refusé (`400`, « Paramètre non pris en charge ») | inchangé |
| Revue des accès `GET /revues/acces` (JSON, CSV, Excel) | sans service ; anomalie « date de sortie dépassée » gardée | inchangé |
| Statistiques `GET /stats` (écran et exports) | aucune ligne par service sous 5 salariés détenteurs, regroupement « Autres services (regroupés) » compris ; pas de répartition par service avec `?entite_id=` | inchangé |

Le nombre de jours de retard est retiré parce qu'avec la date du jour il redonne la date de sortie ; la date souhaitée d'un besoin est retirée parce qu'elle vaut la date d'arrivée quand les RH ne la saisissent pas, et la liste des besoins est triée par nom pour que l'ordre ne trahisse aucune des deux dates. Le seuil de 5 salariés détenteurs évite qu'un petit service rende une personne reconnaissable à travers un comptage : il s'applique à chaque ligne publiée, regroupement compris, et la somme des lignes reste le total, si bien qu'aucune ligne masquée ne se déduit par soustraction ; la répartition par service n'est pas donnée avec un filtre par entité, pour qu'une comparaison entre deux périmètres ne redonne pas les comptes d'une autre entité. Aucune donnée nouvelle n'est collectée ; conservation et effacement inchangés. L'API `/v1` (jetons) n'est pas concernée.

## Tickets et pièces jointes (v0.9)

Les tickets, leurs pièces jointes et leurs statistiques anonymes sont intégrés à la page *RGPD* en trois étapes manuelles réservées au rôle `informatique` :

1. **Purge d'un salarié sorti (`POST /rgpd/purge`)** : avant de supprimer la fiche du salarié, Kikan supprime son compte portail `demandeur` et anonymise tous ses tickets (ouverts ou clos).
2. **Purge des tickets clos (`POST /rgpd/purge-tickets`)** : anonymise les tickets fermés ou annulés dont la durée *Conservation des tickets clos* (24 mois par défaut) est échue, et efface au passage les champs textuels (`cause_racine`, `actions_correctives`) et dates exactes des dossiers de violation de données dont la durée dédiée (60 mois par défaut) est échue.
   - **Effet de l'anonymisation** : suppression des commentaires et des liens externes (`external_links`), mise en quarantaine (`A_PURGER/`) des pièces jointes (soumises au même délai de grâce avant suppression définitive ; contrairement aux PDF scellés, une pièce jointe en quarantaine ne peut pas être restaurée, refus `409`), effacement des textes libres (`titre`, `description`), coupure des liens nominatifs et matériel (`user_id`, comptes, `asset_id`, `assignment_id`), remplacement de la référence par `ANON-<id>` et arrondi des dates au premier du mois. Les métriques anonymes précalculées (`mtta_sec`, `mttr_sec`, nature, criticité, compteurs sécurité) sont conservées.
   - **Exception violation de données (art. 33.5)** : sur un dossier sans violation potentielle, `cause_racine` et `actions_correctives` sont effacés dès l'anonymisation ; sur un incident avec violation potentielle, ils sont conservés jusqu'à l'échéance de *Conservation des violations de données* (60 mois par défaut).
   - **Fiche du correctif** (`ticket_correctifs` : lien et titre de l'avis, applicabilité, analyse, contournement, correctif publié ou non) : aucune donnée personnelle attendue (l'écran demande de ne nommer ni personne ni appareil), visible du seul rôle `informatique` et des jetons `/v1` portant `correctifs_lecture`. À l'anonymisation, le lien et les textes sont effacés, l'applicabilité revient à sa valeur par défaut et l'échéance est ramenée au premier du mois ; la ligne disparaît avec la purge des statistiques.
   - **Copie dans une confirmation d'assistant** : une modification de la fiche proposée par un assistant garde le lien et les textes proposés dans la confirmation en attente. **L'anonymisation du ticket** (purge, suppression du salarié) annule aussitôt les confirmations en attente qui le visent, toutes opérations confondues, et efface leur contenu dans la même transaction ; un clic ensuite est refusé. Si une autre opération tient la confirmation à cet instant, c'est elle qui l'efface ; si cette opération échoue, le délai ci-dessous s'applique. Sans anonymisation, la confirmation est valable 5 minutes par défaut (réglable de 1 à 60 minutes dans *Paramétrage > Jetons et assistant*). Son contenu est effacé à la validation, au refus, au remplacement ou à la fin de la délégation ; si personne n'agit, à la première lecture après l'échéance ou au passage suivant du planificateur (toutes les 5 minutes). Si Kikan est arrêté ou son planificateur coupé, l'effacement attend le premier passage après la reprise. Il reste ensuite une ligne technique (opération, statut, empreinte SHA-256, numéro interne du ticket) conservée 24 heures par défaut (réglable de 1 à 168 heures, sans jamais purger une ligne encore valide ni dans le délai de relecture des délégations), et dans le journal d'audit l'opération, le nom des champs et le début de l'empreinte, jamais le lien ni les textes.
   - **Appareils d'un correctif** (`ticket_correctif_appareils`) : 1. *Quelle donnée* : matériel concerné ou ligne libre, marque pilote, résultat, date, compte du technicien ; et, pour le traitement cas par cas, date de relance, cause (liste fermée), action faite, motif, date de revue, mémoire d'un échec ou d'une régression (textes libres : l'écran demande de n'y nommer personne) ; aucun nom de salarié recopié. 2. *Pourquoi* : suivre le déploiement d'un correctif et le prouver. 3. *Qui la voit* : rôle `informatique` (selon son périmètre d'entités) et jetons `/v1` portant `correctifs_lecture`, sans le technicien. 4. *Combien de temps* : durée de conservation du ticket. 5. *Comment l'effacer* : retrait d'une ligne ; à l'anonymisation du ticket, les lignes et le nom de l'outil sont supprimés et seuls trois nombres restent (appareils, corrigés, corrigés à temps).
   - **Proposition de l'IA locale** (`ticket_propositions_ia`) : 1. *Quelle donnée* : nature, criticité et titre proposés (le titre peut reprendre un nom venu du mail), nom du modèle, ancien titre après application, compte ayant décidé. 2. *Pourquoi* : qualifier plus vite et savoir qui a appliqué. 3. *Qui la voit* : rôle `informatique` à l'écran ; jamais le portail salarié ni les lectures `/v1`. 4. *Combien de temps* : durée de conservation du ticket. 5. *Comment l'effacer* : l'anonymisation du ticket supprime la ligne, ancien titre compris. Kikan n'appelle pas l'IA ; le journal ne porte aucun texte proposé.
3. **Purge des statistiques de tickets (`POST /rgpd/purge-stats-tickets`)** : supprime définitivement les lignes de tickets anonymisées (et leur dossier sécurité ainsi que l'éventuelle ligne technique `ticket_correctifs` par cascade `ON DELETE CASCADE`) une fois échue la *Conservation des statistiques de tickets* (60 mois par défaut, prolongée jusqu'à l'échéance violation le cas échéant). Les notes internes d'historique d'importance d'un ticket de correctif sont supprimées dès l'anonymisation du ticket comme tous les autres commentaires.

Chaque opération est tracée dans le journal d'audit (`rgpd_purge`, `rgpd_purge_tickets`, `rgpd_purge_violations`, `rgpd_purge_stats_tickets`) par compteurs uniquement, sans donnée personnelle. En complément des rappels RGPD hebdomadaires, un rappel pour le suivi du délai de 72 h DPO / CNIL (article 33) est envoyé au plus une fois par jour au cycle quotidien des rappels (si l'envoi d'e-mails est configuré), aux comptes informatique destinataires des rappels, pour chaque incident non clos avec violation potentielle sans date de notification DPO ; pas de second envoi dans les 12 h.

**Recherche dans les tickets** : le terme cherché (souvent le nom d'un salarié) part dans le corps de `POST /tickets/recherche`, jamais dans l'adresse : il n'apparaît ni dans les journaux d'accès (Nginx, uvicorn) ni dans l'historique du navigateur, et n'est pas inscrit au journal d'audit (une lecture). `GET /tickets?q=` est refusé (`400`). Le contrat `/v1` n'a pas de recherche de tickets par terme (`GET /v1/tickets` filtre par statut, nature, criticité et date de modification).

## Horodatage RFC 3161 des PDF scellés (facultatif)

Désactivé par défaut : sans `KIKAN_TSA_URL`, aucun envoi (voir [INSTALLATION.md](INSTALLATION.md)). Activé, chaque PDF scellé envoie son empreinte à l'autorité d'horodatage choisie par l'organisme.

Les cinq questions :
1. **Quelle donnée** : l'empreinte SHA-256 de la signature CMS du PDF (ni le document, ni donnée personnelle directe) et l'adresse IP du serveur Kikan, vues par l'autorité ; côté Kikan, l'état (statut, motif court, date de la dernière tentative, nombre de PDF scellés sans horodatage).
2. **Pourquoi** : obtenir une preuve de date opposable d'un tiers sur les documents scellés (remises, restitutions).
3. **Qui la voit** : l'autorité d'horodatage (empreinte et IP du serveur) ; l'état est visible de l'informatique (écran, `GET /parametres/etat`) et des jetons d'API à portée globale (`GET /v1/parametres/etat`, sans adresse de l'autorité). Rien dans `/health`.
4. **Combien de temps** : côté Kikan, l'état est en mémoire, perdu au redémarrage ; l'essai à la demande laisse une entrée du journal d'audit (`horodatage_essai`, sans adresse) soumise à la conservation du journal. Côté autorité : selon sa politique (à vérifier par l'organisme avec son DPO).
5. **Comment l'effacer** : vider `KIKAN_TSA_URL` et redémarrer l'API arrête tout envoi ; les jetons déjà incorporés aux PDF font partie des documents scellés et ne s'effacent pas sans les supprimer (durées de la section *Purge*).

En cas d'indisponibilité de l'autorité, le PDF est scellé sans horodatage (repli) et rien n'est envoyé pendant 60 secondes après un échec.

## Horloge du serveur : contrôle de dérive SNTP

Kikan peut comparer l'horloge de son serveur à celle de serveurs de temps (SNTP, voir [INSTALLATION.md](INSTALLATION.md)). **Désactivé par défaut, aucun serveur préconfiguré** : tant que `KIKAN_HORLOGE_SERVEURS` est vide, aucun paquet n'est envoyé. Ce contrôle ne remplace pas une preuve de date opposable (horodatage RFC 3161, facultatif).

Les cinq questions :
1. **Quelle donnée** : l'écart mesuré (en ms), l'état, la date de la mesure et le nom des serveurs interrogés (configuration de l'administrateur). Aucune donnée de salarié.
2. **Pourquoi** : détecter une horloge fausse, qui fausserait les dates des remises, du journal d'audit et du scellement.
3. **Qui la voit** : l'informatique (rubrique *État du scellement* de *Paramétrage*, `GET /parametres/etat`) et les jetons d'API à portée globale avec le droit d'exploitation en lecture (`GET /v1/parametres/etat`, sans nom de serveur). Rien dans `/health`, ni pour les rôles rh, lecture et demandeur. Côté serveur de temps : l'adresse IP source du serveur Kikan (adresse d'une machine, non d'une personne ; avec un serveur public, l'adresse IP publique de l'organisme). Le paquet NTP standard de 48 octets ne contient aucune donnée de Kikan.
4. **Combien de temps** : la dernière mesure seulement, en mémoire (aucune table), perdue au redémarrage. La mesure n'écrit aucune entrée dans le journal d'audit.
5. **Comment l'effacer** : vider `KIKAN_HORLOGE_SERVEURS` et redémarrer l'API.

Flux sortant : UDP, port 123 par défaut (modifiable par serveur, `hôte[:port]`), un datagramme par serveur et par intervalle, **au plus 3 par serveur** (un par adresse résolue essayée, la suivante seulement si la précédente reste muette), via la garde réseau (`netguard`). À inscrire dans le registre des traitements de l'organisme si elle active la fonction.

## Événements sortants (webhooks)

> **Événements sortants (webhooks).** Désactivés par défaut, ils se règlent seulement par variables d'environnement (`KIKAN_WEBHOOK_*`), jamais depuis l'interface. Quand ils sont actifs, Kikan envoie à une seule adresse HTTPS choisie par l'informatique, et située dans une liste blanche d'hôtes, un message signé qui contient uniquement : le type d'événement (remise signée, restitution signée, départ déclaré ou clôturé ; et, seulement s'ils sont activés par leur nom, ticket créé, statut de ticket modifié, ticket clos), un identifiant de référence, l'heure et un identifiant aléatoire. **Aucun nom, e-mail, matricule, texte libre ni valeur de statut n'est envoyé** (pour un ticket, le type dit seulement qu'il a été créé, a changé de statut ou a été clos). Les tickets de sécurité, les mails suspects, les correctifs de sécurité et les tickets anonymisés sont exclus. L'identifiant de référence est pseudonyme, pas anonyme : il permet de retrouver la personne à qui dispose d'un accès à l'API `/v1`. Kikan ne conserve rien : les messages restent en mémoire au plus cinq minutes (nouvelles tentatives comprises) et sont perdus à l'arrêt ; seuls les échecs sont inscrits au journal d'audit, sans le message ni l'adresse. L'outil destinataire (par exemple n8n) devient un destinataire de données personnelles : l'organisme l'inscrit à son registre des traitements et règle la durée de conservation de ses propres journaux d'exécution. Pour ne plus rien envoyer : `KIKAN_WEBHOOK_ACTIF=false`, puis redémarrer.

Les cinq questions :
1. **Quelle donnée** : le type d'événement ; l'identifiant de référence (identifiant Kikan d'une remise ou d'une restitution, ou, pour un départ, un alias HMAC non résoluble de l'identifiant interne du salarié, stable pour un même salarié tant que `KIKAN_SECRET_KEY` ne change pas ; pour un ticket, sa référence `TKT-AAAA-NNNN`) ; l'horodatage ; un identifiant aléatoire d'événement. Pas de nom, prénom, e-mail, matricule, entité, titre, description ni statut. La référence est pseudonyme, pas anonyme.
2. **Pourquoi** : faire réagir un autre outil de l'organisme (automatisation, messagerie d'équipe, outil de gestion) sans qu'il interroge Kikan en boucle. Finalité unique : automatisation des opérations d'exploitation.
3. **Qui la voit** : le seul destinataire désigné par l'informatique (une URL, liste blanche d'hôtes, TLS obligatoire), les personnes qui administrent cet outil et ses journaux d'exécution, et les équipements réseau sur le chemin. Dans Kikan, l'audit des ruptures ne contient ni la charge ni l'adresse.
4. **Combien de temps** : rien en base ; en mémoire au plus cinq minutes par événement (nouvelles tentatives comprises), perdu à l'arrêt ; compteurs remis à zéro au redémarrage. Les entrées d'audit d'échec suivent la conservation du journal d'audit. Côté destinataire : à fixer par l'organisme (pour n8n : purge des exécutions, variables `EXECUTIONS_DATA_PRUNE` et `EXECUTIONS_DATA_MAX_AGE`, à vérifier dans la version utilisée).
5. **Comment l'effacer** : `KIKAN_WEBHOOK_ACTIF=false` (ou retirer la variable) et redémarrer : plus aucun envoi et mémoire vidée ; la purge d'un salarié ne fait rien de plus (aucune donnée conservée côté Kikan) ; les événements déjà reçus par le destinataire ne sont pas rappelables.

Événements de ticket, deux limites à connaître :
- les références se suivent : un trou peut révéler au destinataire l'existence d'un ticket exclu (sécurité, mail suspect, correctif) ;
- un ticket devenu sensible après coup : ce qui est parti reste chez le destinataire, plus rien n'est envoyé ensuite.

Processus de bout en bout (diagramme BPMN 2.0 : [processus/webhooks-01-emission.drawio](processus/webhooks-01-emission.drawio) ; détail en liste numérotée) :
1. Événement métier : signature de remise, restitution (une par remise concernée, plafond de 50 par action), échange (remise et restitution), déclaration ou clôture de départ (résultat modifié seulement, jamais une simulation) ; si activés, création, changement de statut et clôture d'un ticket non exclu (état relu avant la validation de la transaction).
2. Mise en attente dans la transaction (`session.info`) : aucun appel réseau, aucune attente, aucun verrou ; une transaction annulée (rollback) ou une simulation (`dry_run`) oublie tout ; un point de sauvegarde annulé n'oublie que les événements déclarés dans ce point, les faits déclarés avant lui restent commités et partent.
3. Au `after_commit` seulement : dépôt dans la file mémoire bornée (file pleine : abandon compté, jamais d'exception ni d'attente).
4. Fil d'envoi dédié : POST signé (HMAC-SHA256, horodatage recalculé à chaque tentative), réponse 2xx = succès.
5. Échec reprenable (réseau, délai, 5xx, 408, 429) : nouvelles tentatives 5 s, 30 s, 120 s, durée totale plafonnée à 5 minutes ; échec définitif (3xx, autres 4xx, refus réseau, événement invalide) : compté.
6. Ruptures seulement au journal d'audit (`webhook_echec_definitif`, `webhook_abandon`, `webhook_reprise`, `webhook_config_refusee`), plafonnées à une entrée par minute et par action, sans la charge, l'URL ni le secret ; l'organisme inscrit le destinataire à son registre.

## Règle de première connexion

Chaque fiche salarié porte une date limite de première connexion par l'annuaire (LDAP ou Microsoft 365) : voir [AD-LDAP.md](AD-LDAP.md), section 1.

Les cinq questions :
1. **Quelle donnée** : une date par fiche (`users.premiere_liaison_jusqu_au`) et une marque oui ou non (`premiere_liaison_autorisee` : la date vient d'une autorisation de l'informatique), sans autre information sur la personne.
2. **Pourquoi** : ne rattacher une fiche à une identité de l'annuaire que pendant une période courte ou après vérification par l'informatique.
3. **Qui la voit** : le rôle `informatique` seul, dans la page *Utilisateurs* et seulement si LDAP ou Microsoft 365 est actif : fiche liée ou non, date en cours, à valider ou non. `rh` et `lecture` ne reçoivent rien (`403` sur le filtre et l'autorisation) ; la date ne sort pas de `/v1`.
4. **Combien de temps** : jusqu'à la première connexion ou la déclaration du départ, qui l'effacent ; une date dépassée reste sur la fiche sans effet.
5. **Comment l'effacer** : avec la fiche (suppression ou purge RGPD). Le journal d'audit garde les traces `premiere_liaison_a_valider` (cible : la fiche ; adresse IP, comme tout refus), `premiere_liaison_autorisee` (auteur, fiche, date) et `premiere_liaison_annulee` (fiche ; autorisation annulée ou délai arrêté par un changement d'e-mail ou de matricule), sans nom ni e-mail.

## Veille CERT-FR (avis proposés)

**Désactivée par défaut** (réglage `correctif_veille_certfr`, informatique seule), activable seulement avec l'import des avis (`correctif_import_certfr`) ; couper l'import la coupe. Active, Kikan lit les deux flux RSS publics du CERT-FR (avis et alertes) toutes les 6 heures par défaut (réglable de 1 à 24 heures) sur l'adresse réglée, sans compte ni identifiant : seuls sortent l'adresse IP du serveur et l'agent générique « Kikan » (et la référence de l'avis quand une personne crée le ticket). Source : CERT-FR, Licence ouverte 2.0.

Les cinq questions :
1. **Quelle donnée** : des avis publics (référence, type, titre, résumé, date de publication) et, pour un avis traité, le compte qui a décidé et la date de la décision.
2. **Pourquoi** : proposer à l'informatique les nouveaux avis à traiter et savoir qui a décidé.
3. **Qui la voit** : le rôle `informatique` à l'écran ; par `/v1`, les jetons portant `correctifs_lecture`, sans le compte.
4. **Combien de temps** : un avis écarté (ou devenu un ticket) est supprimé, même veille désactivée, à la fin de la durée de conservation comptée depuis la décision : 90 jours par défaut, réglable de 30 à 365 jours par le rôle `informatique` (`correctif_veille_conservation_jours`) ; un avis non traité reste. Réduire la durée efface les avis plus anciens à la purge suivante : cela se fait à l'écran, après confirmation ; par `/v1`, la durée ne peut que s'allonger. Une valeur enregistrée illisible vaut 365 jours ; chaque changement est tracé avec l'ancienne et la nouvelle valeur.
5. **Comment l'effacer** : purge automatique ; à la suppression d'un compte, la référence à ce compte est mise à vide. Le journal d'audit garde l'auteur et la référence de l'avis (écarter, rétablir, ticket créé ou rejoint), jamais le titre.

**Produits suivis** (`correctif_veille_mots`) : des noms de produits du parc, pas une donnée personnelle. **Quelle donnée** : 0 à 50 mots saisis par l'informatique. **Pourquoi** : ne proposer que les avis utiles. **Qui la voit** : le rôle `informatique` ; par `/v1`, les jetons portant `parametrage_ecriture` ; jamais dans les journaux techniques, et l'audit ne garde que le nombre de mots. **Combien de temps** : tant que le réglage les porte. **Comment l'effacer** : vider la liste. Les mots ne quittent pas le serveur : le filtre s'applique après la lecture du flux.

Processus : [processus/correctifs-01-veille-certfr.drawio](processus/correctifs-01-veille-certfr.drawio). États d'un avis : [TICKETS.md](TICKETS.md), section 17.

## Import d'un avis CERT-FR sur un ticket de correctif

**Désactivé par défaut** (réglage `correctif_import_certfr`). À la demande d'un technicien seulement, Kikan lit l'avis demandé sur l'adresse réglée (`cert.cyber.gouv.fr` par défaut) : seuls sortent la référence de l'avis, l'adresse IP du serveur et l'agent générique « Kikan ». Source : CERT-FR, Licence ouverte 2.0.

Les cinq questions :
1. **Quelle donnée** : sur le ticket de correctif, la référence, le lien, une copie de l'avis public (texte), sa date et le niveau d'exploitation saisi. Aucune donnée personnelle nouvelle ; la copie ne porte pas le nom de qui l'a importée.
2. **Pourquoi** : traiter le correctif avec le contenu de l'avis, même si la page change ou disparaît.
3. **Qui la voit** : le rôle `informatique` ; par `/v1`, les jetons portant `correctifs_lecture` (masqué sur un ticket de sécurité).
4. **Combien de temps** : comme le ticket.
5. **Comment l'effacer** : l'anonymisation du ticket vide la référence, le lien, la copie, sa date et l'exploitation. Le journal d'audit garde l'auteur et la référence de l'avis.

Processus : [processus/correctifs-03-import-avis.drawio](processus/correctifs-03-import-avis.drawio).

## Tests

`tests/purge_check.py` (réglages, quarantaine, suppression, restauration, GED, rappels), `tests/tickets_check.py` (anonymisation, purge tickets clos, violations et statistiques), `tests/attachments_check.py` (quarantaine et suppression des pièces jointes) et `tests/verrous_check.py` (double clic) ; voir
[SECURITY.md](../SECURITY.md).
