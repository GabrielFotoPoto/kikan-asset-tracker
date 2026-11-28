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
| Conservation des violations de données | 60 mois | 12 à 120 mois | durée propre aux dossiers d'incident avec violation potentielle (art. 33.5, à valider avec le DPO) |
| Conservation des statistiques de tickets | 60 mois | 12 à 120 mois | suppression définitive des tickets anonymisés (ne peut pas être inférieure à la conservation des tickets clos) |
| Conservation du journal d'audit | 0 (illimitée) | 0 ou 6 à 120 mois | durée au-delà de laquelle les entrées du journal d'audit peuvent être purgées manuellement (0 = illimitée ; modifier la durée ne supprime rien) |

Rien n'est codé en dur : ces six valeurs se modifient à tout moment, et chaque changement est journalisé. Le délai de grâce s'applique aux
documents purgés **à partir de la modification**. Le rappel par e-mail se règle dans *Paramétrage, E-mails* (actif par défaut, relance toutes les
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

Le journal ne conserve pas non plus ce qu'une personne a tapé en se connectant avec un compte inconnu (parfois l'adresse d'un tiers ou un mot
de passe saisi dans le mauvais champ) : il garde `inconnu:` suivi d'une empreinte non réversible, qui permet de reconnaître des tentatives
répétées sans donnée personnelle. La purge d'un salarié supprime aussi sa ligne de correspondance avec un système externe (GLPI par exemple).
Les entrées de journal enregistrées avant cette protection ne sont pas réécrites.

Le journal d'audit n'est plus strictement en ajout seul : lorsque le réglage *Conservation du journal d'audit* est fixé entre 6 et 120 mois (par défaut `0` = illimitée), une purge manuelle réservée au rôle `informatique` (`POST /rgpd/purge-audit`, après prévisualisation dans `GET /rgpd/purge-preview` et confirmation) supprime définitivement les entrées antérieures à la date limite recalculée côté serveur en UTC. La suppression et l'enregistrement de l'entrée `audit_purge` (nombre d'entrées supprimées et date limite, sans donnée personnelle) s'exécutent dans la même transaction. Les sauvegardes conservent les entrées purgées jusqu'à leur expiration ; les PDF scellés des remises ne sont pas concernés par cette purge. Si un journal chaîné est mis en place (E3, #164), la purge devra être adaptée pour ne pas casser le chaînage.

## Registre des traitements

Un **modèle de registre des activités de traitement** (article 30 du RGPD), prérempli avec ce que fait Kikan (finalités, données, destinataires, durées, mesures de sécurité), est fourni dans [modeles/registre-traitements-rgpd.md](modeles/registre-traitements-rgpd.md). À compléter par votre organisation et à faire valider par son DPO.

## Points à valider avec le DPO

Le tableau ci-dessous regroupe les arbitrages ouverts avant le passage en production. Aucune décision n'est préremplie : la dernière colonne est réservée au DPO (ou au responsable de traitement).

| Point à trancher | Proposition par défaut | Argument | Impact technique dans Kikan | Décision DPO / date |
|---|---|---|---|---|
| **Conservation du journal d'audit (`audit_log`)** | 12 mois glissants (ou 24 mois si exigence d'audit ISO 27001 / sécurité interne) | Recommandation CNIL usuelle de 6 à 12 mois pour les journaux techniques d'accès et de sécurité ; le journal Kikan ne stocke aucun nom de salarié ni mot de passe (comptes IT/RH, pseudonymes `dem-<id>` et empreintes non réversibles `inconnu:...`), mais conserve les identifiants de comptes internes et adresses IP | **Réglage existant** : `retention_audit_mois` dans la page *RGPD* (`0` = illimitée par défaut, sinon `6` à `120` mois) avec purge manuelle confirmée (`POST /rgpd/purge-audit`) | |
| **Analyse d'impact (AIPD, art. 35 RGPD)** | Non requise par défaut (décision motivée à consigner au registre), sauf si l'organisation juge au moins deux critères CNIL/G29 réunis | Critères à évaluer : aucune donnée sensible (art. 9), aucun profilage ni décision automatisée, pas de surveillance systématique des salariés, signature manuscrite non biométrique (image insérée dans le PDF scellé uniquement, non utilisée pour identifier). Points d'attention à apprécier par le DPO : vulnérabilité du lien employeur/salarié (critère G29), présence des constats de non-restitution (liste fermée, réservée IT) et des tickets sécurité / violations (art. 33.5) | **Aucun impact technique** si non requise ; si une AIPD est décidée, aucune modification bloquante a priori mais des mesures complémentaires (durées, cloisonnement, chiffrement de clé de scellement) pourront être priorisées selon ses conclusions | |
| **Durée de conservation des sauvegardes** | 30 jours glissants + 1re sauvegarde de chaque mois sur 12 mois (environ 42 archives chiffrées `age`) | Compromis standard entre capacité de reprise après sinistre/altération silencieuse et minimisation. Les sauvegardes contiennent encore les données déjà purgées dans Kikan jusqu'à expiration de l'archive (à mentionner au registre ; en cas de restauration, la purge est relancée) | **Réglage existant** : `KIKAN_BACKUP_KEEP_DAYS` (défaut `30`) et `KIKAN_BACKUP_KEEP_MONTHS` (défaut `12`) dans `.env` ; modifiable sans développement | |
| **Base légale - T-01 (Cycle de vie salariés et besoins matériel)** | Intérêt légitime (art. 6.1.f) et/ou exécution du contrat de travail (art. 6.1.b) | Dotation des outils de travail à l'embauche, suivi des mouvements et récupération du patrimoine matériel au départ | **Réglage existant** : durée après sortie réglable dans la page *RGPD* (`12 mois` par défaut) ; mention à figer dans le registre et la notice d'information | |
| **Base légale - T-02 (Remises, échanges, restitutions signées et chartes)** | Intérêt légitime (art. 6.1.f) | Protection du patrimoine informatique, preuve de remise/restitution et opposabilité de la charte informatique (ISO 27001 A.5.9 à A.5.11) ; non-restitution limitée à une liste fermée sans texte libre | **Réglage existant** : conservation après sortie (`12 mois`), délai de grâce quarantaine (`30 jours`), signature manuscrite désactivable (`KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE`) | |
| **Base légale - T-03 (Droits d'accès applicatifs et revues périodiques)** | Intérêt légitime (art. 6.1.f) et sécurité des traitements (art. 32) | Maîtrise des habilitations applicatives, détection des comptes orphelins après départ et preuve de revue périodique (ISO 27001 A.5.15 / A.5.18) | **Réglage existant** : données purgées avec la fiche salarié (sauf rapports PDF de clôture déjà scellés) | |
| **Base légale - T-04 (Comptes Kikan, authentification SSO/LDAP et audit)** | Intérêt légitime (art. 6.1.f) et sécurité des traitements (art. 32) | Contrôle d'accès à l'outil, cloisonnement par entité et traçabilité des opérations sensibles | **Réglage existant** pour les comptes (désactivation/suppression, TTL session) ; **à coder** pour la purge du journal d'audit selon la ligne 1 | |
| **Base légale - T-05 (Tickets d'assistance, portail salarié et violations art. 33.5)** | Intérêt légitime (art. 6.1.f) pour le support ; obligation légale (art. 6.1.c + art. 33.5) pour la documentation des violations de données | Gestion du support informatique interne ; notification à la CNIL sous 72 h par le responsable de traitement (art. 33.1), documentation interne de toute violation (art. 33.5) | **Réglage existant** : page *RGPD* (`24 mois` tickets clos, `60 mois` violations de données et statistiques anonymes, rappel 72 h DPO/CNIL) | |

## Limites à connaître

- **Les sauvegardes** (30 jours, puis une par mois pendant un an) contiennent encore les données purgées jusqu'à leur expiration. À mentionner dans
  le registre des traitements. Après une restauration, relancer la purge.
- Pendant le délai de grace, le nom du fichier en quarantaine contient encore le nom du salarié (il est identique à celui d'origine).
- Les chartes d'usage et les autres documents de l'organisation ne sont pas concernés.

## Tickets et pièces jointes (v0.9)

Les tickets, leurs pièces jointes et leurs statistiques anonymes sont intégrés à la page *RGPD* en trois étapes manuelles réservées au rôle `informatique` :

1. **Purge d'un salarié sorti (`POST /rgpd/purge`)** : avant de supprimer la fiche du salarié, Kikan supprime son compte portail `demandeur` et anonymise tous ses tickets (ouverts ou clos).
2. **Purge des tickets clos (`POST /rgpd/purge-tickets`)** : anonymise les tickets fermés ou annulés dont la durée *Conservation des tickets clos* (24 mois par défaut) est échue, et efface au passage les champs textuels (`cause_racine`, `actions_correctives`) et dates exactes des dossiers de violation de données dont la durée dédiée (60 mois par défaut) est échue.
   - **Effet de l'anonymisation** : suppression des commentaires et des liens externes (`external_links`), mise en quarantaine (`A_PURGER/`) des pièces jointes (soumises au même délai de grâce avant suppression définitive ; contrairement aux PDF scellés, une pièce jointe en quarantaine ne peut pas être restaurée, refus `409`), effacement des textes libres (`titre`, `description`), coupure des liens nominatifs et matériel (`user_id`, comptes, `asset_id`, `assignment_id`), remplacement de la référence par `ANON-<id>` et arrondi des dates au premier du mois. Les métriques anonymes précalculées (`mtta_sec`, `mttr_sec`, nature, criticité, compteurs sécurité) sont conservées.
   - **Exception violation de données (art. 33.5)** : sur un dossier sans violation potentielle, `cause_racine` et `actions_correctives` sont effacés dès l'anonymisation ; sur un incident avec violation potentielle, ils sont conservés jusqu'à l'échéance de *Conservation des violations de données* (60 mois par défaut).
3. **Purge des statistiques de tickets (`POST /rgpd/purge-stats-tickets`)** : supprime définitivement les lignes de tickets anonymisées (et leur dossier sécurité) une fois échue la *Conservation des statistiques de tickets* (60 mois par défaut, prolongée jusqu'à l'échéance violation le cas échéant).

Chaque opération est tracée dans le journal d'audit (`rgpd_purge`, `rgpd_purge_tickets`, `rgpd_purge_violations`, `rgpd_purge_stats_tickets`) par compteurs uniquement, sans donnée personnelle. En complément des rappels RGPD hebdomadaires, un rappel pour le suivi du délai de 72 h DPO / CNIL (article 33) est envoyé au plus une fois par jour au cycle quotidien des rappels (si l'envoi d'e-mails est configuré), aux comptes informatique destinataires des rappels, pour chaque incident non clos avec violation potentielle sans date de notification DPO ; pas de second envoi dans les 12 h.

## Tests

`tests/purge_check.py` (réglages, quarantaine, suppression, restauration, GED, rappels), `tests/tickets_check.py` (anonymisation, purge tickets clos, violations et statistiques), `tests/attachments_check.py` (quarantaine et suppression des pièces jointes) et `tests/verrous_check.py` (double clic) ; voir
[SECURITY.md](../SECURITY.md).
