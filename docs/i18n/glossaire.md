# Glossaire et conventions de traduction (français vers anglais britannique, en-GB)

Source : issue #539 (milestone 0.16) et ses commentaires. Ce fichier est la référence commune des lots L4 à L19 : un terme du tableau se traduit toujours de la même façon, dans l'interface comme dans les mails. En cas de doute sur un terme absent d'ici, choisir le plus courant en anglais britannique, l'ajouter au glossaire dans la même PR (une ligne) et le signaler dans la description.

## 1. Décisions qui cadrent le travail

- Deux langues seulement : français (`fr`, langue par défaut et de repli) et anglais (`en`, en-GB).
- Une seule langue pour toute l'instance (réglage d'administration), pas de choix par utilisateur.
- L'anglais n'est pas testé en usage par l'équipe : il est proposé, les retours éventuels seront traités. Le seul test exigé est la **parité des clés** entre `fr` et `en`. Pas d'e2e ni de capture en anglais.
- Traduits : l'interface (décor de la page d'audit compris) et les mails.
- **Restent en français dans tous les cas** : les PDF et les chartes (donc pas de lots L20 à L22), le contenu du journal d'audit, les en-têtes d'export (CSV, XLSX), les messages de l'API `/v1`, la documentation (`docs/`, `README.md`), les logs serveur et les scripts.
- Les données saisies (noms, désignations, titres, notes, contenu des chartes) ne sont jamais traduites : les afficher dans `<Donnee>` (`frontend/src/donnee.js`, livré avec la PR #556), qui pose `lang="fr"` quand l'interface est en anglais.
- Aucun changement en français : en `fr`, chaque texte reste identique, octet pour octet, à celui d'aujourd'hui (les e2e et les captures sont en français et ne doivent pas bouger).

## 2. Conventions techniques

**Interface** (`frontend/src/`)
- `t("domaine.cle", { nom })` pour un texte, `tn("domaine.cle", n)` pour un pluriel (deux clés : `domaine.cle.one` et `domaine.cle.other`, avec `{n}` dans le texte). En français 0 et 1 sont au singulier, en anglais seul 1 : « 0 résultat » devient « 0 results ».
- Un fichier de dictionnaire par domaine, dans les deux langues : `i18n/fr/<domaine>.js` et `i18n/en/<domaine>.js`. Un lot écrit uniquement dans son domaine : `cadre` (L4), `accueil` (L5), `materiel` (L6), `comptes` (L7), `parcours` (L8), `tickets` (L9), `chartes` (L10), `parametrage` (L11), `jetons` (L12), `exploitation` (L13), `erreurs` (L14 à L17). `commun` est fermé : ne pas y ajouter de clé, répéter le mot dans son domaine.
- Clés : `domaine.ecran.element` en minuscules sans accent, par exemple `materiel.liste.titre`, `tickets.detail.bouton_fermer`. Le test refuse une clé qui ne commence pas par le nom de son domaine, une clé en double et toute différence entre `fr` et `en` (clés et paramètres `{nom}`).
- Paramètres `{nom}` identiques dans les deux langues ; le texte reste du texte brut (React échappe, jamais de HTML dans une valeur). Une phrase qui contient un lien ou une mise en forme se coupe en plusieurs clés.
- Remplacer `compter()` et `pluriel()` de `format.js` (mots français) par `tn()` dans les écrans traduits. Dates et heures : `formaterDate`, `formaterDateHeure` (`JJ/MM/AAAA`, 24 h, identiques en en-GB), `formaterDateLongue`, `formaterMontant` (euro conservé : `1 234,50 €` en français, `€1,234.50` en anglais) ; ne jamais écrire `fr-FR` en dur. Tri : `collateur()` de `tableau.js`, ou `localeCompare(b, localeActive())`.
- Libellés construits à partir d'un code du serveur (statuts, rôles) : une clé par code, avec repli sur le code comme aujourd'hui (voir `statuts.js` et `format.js`).

**Serveur (mails)** (`backend/app/`, PR #557)
- `tr("domaine.cle", langue, **params)`, `trn(...)`, `tr_instance(session, ...)`. Textes dans `textes/fr/<domaine>.py` et `textes/en/<domaine>.py`, domaines `mails_securite` (L18) et `mails_exploitation` (L19). Les domaines `pdf_*` ne servent plus (PDF en français).
- Un mail en français reste identique octet pour octet à l'actuel ; le lien est identique dans les deux langues.

## 3. Style de l'anglais britannique

- Orthographe britannique : organisation, authorise, cancelled, centre, licence (nom), catalogue, colour, behaviour. Date `04/03/2026`, heure sur 24 h, pas de `AM`/`PM`.
- Casse de phrase : « Equipment returned », pas « Equipment Returned ». Les majuscules françaises des libellés ne se copient pas.
- Ponctuation anglaise : pas d'espace avant `:`, `?`, `!`, `;`. Points de suspension `...` (trois points, comme dans le code). Apostrophe et guillemets droits. **Jamais de tiret cadratin ni demi-cadratin** (règle du dépôt) : utiliser « - ».
- Adresse directe : « you » (français « vous »). Boutons : verbe à l'impératif court (« Save », « Cancel », « Delete... »). Messages d'erreur : une phrase factuelle, sans « please » systématique.
- Garder tels quels : Kikan, Microsoft 365, Active Directory, LDAP, SSO, API, GLPI, n8n, PDF, CSV, XLSX, PAdES. RGPD devient **GDPR**.
- Anglais court : un libellé de bouton ou de colonne ne doit pas dépasser le français de plus de 30 % environ (la mise en page est dessinée pour le français).

## 4. Termes métier

### Cœur du produit
| Français | Anglais | Remarque |
|---|---|---|
| Kikan | Kikan | nom du produit |
| matériel (un équipement suivi) | equipment | *asset* dans le code, mais « equipment » à l'écran ; ne pas dire *hardware* |
| parc (de matériel) | equipment estate | menu « Parc » : **Equipment** ; « parc » seul : *estate* |
| type de matériel | equipment type | |
| numéro de série | serial number | |
| marque / modèle | make / model | |
| remise (de matériel) | handover | « remise signée » : *signed handover* |
| restitution, restituer | return | « Non restitué » : *Not returned* ; « Rendu » : *Returned* |
| affecter, affectation | assign, assignment | « Affecté » : *Assigned* |
| échange (de matériel) | exchange | |
| réformer, réformé | decommission, decommissioned | |
| en stock | in stock | |
| besoin (de matériel) | need | menu « Besoins » : **Needs** ; statut « Demande » : *Requested* ; « En préparation » : *Being prepared* ; « Satisfait » : *Fulfilled* |
| renouvellement, renouveler | renewal, renew | |
| échéance (de renouvellement) | renewal date | « échéance dépassée » : *overdue* |
| prévisions | forecasts | budget estimé : *estimated budget* ; coût de remplacement : *replacement cost* |
| poste (code ZZ.., fonction) | job role | à ne pas confondre avec *workstation* |
| catégorie | category | |
| service | department | |
| application, accès applicatif | application, application access | |

### Personnes et rôles
| Français | Anglais | Remarque |
|---|---|---|
| salarié | employee | menu « Salariés » : **Employees** |
| entité | entity | menu « Entités » : **Entities** ; « périmètre » : *scope* |
| arrivée, arrivant | arrival, joiner | |
| départ, sortant | departure, leaver | menu « Départs » : **Departures** ; « Sorti » : *Left* ; « En départ » : *Leaving* ; « Prévu » : *Expected* ; « Actif » : *Active* |
| sortis récents | recently left | liste de la page d'accueil, durée réglable |
| page d'accueil | home page | section du paramétrage |
| compte | account | menu « Comptes » : **Accounts** |
| rôle | role | |
| informatique (rôle) | IT | |
| rh (rôle) | HR | |
| lecture (rôle) | read-only | « profil lecture » : *read-only role* |
| demandeur (rôle) | requester | « portail salarié » : *employee portal* ; « Mes tickets » : *My tickets* ; « Mon matériel » : *My equipment* |
| mot de passe | password | « Se connecter » : *Sign in* ; « Se déconnecter » : *Sign out* ; « Connexion de secours » : *Fallback sign-in* |
| authentification multifacteur | multi-factor authentication (MFA) | |

### Chartes, accès et revues
| Français | Anglais | Remarque |
|---|---|---|
| charte (informatique) | policy | menu « Chartes » : **Policies** ; le contenu déposé n'est pas traduit |
| signer, signature | sign, signature | « signé » : *signed* |
| scellement, scellé | sealing, sealed | |
| horodatage | timestamp | |
| empreinte | fingerprint | *hash* si le texte français dit « sha256 » |
| revue d'accès, revue des accès | access review | menu « Accès et revues » : **Access and reviews** |
| période de revue des droits d'accès | access rights review period | titre de section Paramétrage : **Access rights review period** |
| campagne (de revue) | review campaign | « En cours » : *In progress* ; « Clôturée » : *Closed* |
| anomalie | anomaly | |
| maintenu | kept | décision de revue ; « À traiter » : *To review* |
| retrait, retirer (un accès) | removal, remove | « À retirer » : *To remove* |
| attestation | attestation | |

### Tickets et support
| Français | Anglais | Remarque |
|---|---|---|
| ticket | ticket | menu « Tickets » : **Tickets** |
| nouveau / en cours / en attente | new / in progress / on hold | |
| résolu / fermé / annulé | resolved / closed / cancelled | |
| criticité : faible, moyenne, haute, critique | criticality: low, medium, high, critical | |
| sécurité : aucun, signalé, incident, sans suite | security: none, reported, incident, no further action | |
| hameçonnage | phishing | « Vol » : *Theft* |
| suspicion | suspicion | « écartée » : *dismissed* |
| canal : portail, IT, API, e-mail | channel: portal, IT, API, email | |
| pièce jointe | attachment | |
| commentaire | comment | |
| e-mail | email | |

### API, jetons, assistants
| Français | Anglais | Remarque |
|---|---|---|
| jeton (d'API) | API token | |
| jeton outil | tool token | |
| jeton assistant | assistant token | |
| assistant (IA) | assistant | |
| délégation | delegation | « Confier à un assistant » : *Hand over to an assistant* ; « Mettre fin » : *End* |
| droit (d'un jeton) | permission | |
| révoquer, révoqué | revoke, revoked | |
| expirer, expiré, échéance (d'un jeton) | expire, expired, expiry date | |
| confirmation (d'une action préparée) | confirmation | menu « À valider » : **To approve** |
| webhook | webhook | |

### Administration et exploitation
| Français | Anglais | Remarque |
|---|---|---|
| Aujourd'hui (accueil) | Today | |
| Paramétrage | Settings | |
| Administration | Administration | |
| journal d'audit | audit log | contenu non traduit ; le décor de la page (titres, filtres, boutons) l'est |
| rapports et statistiques | reports and statistics | |
| purge RGPD | GDPR purge | |
| conservation | retention | |
| import (de données) | import | « lot d'import » : *import batch* |
| stockage et sauvegarde | storage and backup | « restauration » : *restore* |
| à propos | about | |
| intégration | integration | |
| palette de commande | command palette | |
| thème clair / Nuit | light theme / Night | « Nuit » reste un nom propre de thème |
| lignes par page | rows per page | |
| état vide | empty state | « Aucun résultat » : *No results* |
| envoi (de mail, titre de section Paramétrage) | Delivery | section e-mail de Paramétrage |

### Mots d'interface courants (domaine `commun`, déjà fournis par L1 : ne pas ajouter de clé)
Annuler : Cancel. Enregistrer : Save. Fermer : Close. Supprimer : Delete. Modifier : Edit. Ajouter : Add. Rechercher : Search. Chargement... : Loading... Oui / Non : Yes / No. « {n} résultat(s) » : « {n} result(s) ».

## 5. Procédure d'un lot d'interface

1. Lister les textes de l'écran : nœuds JSX, attributs (`placeholder`, `title`, `aria-label`, `alt`), modules JS de libellés du lot.
2. Les ranger dans `i18n/fr/<domaine>.js` (texte français **identique** à l'actuel) et `i18n/en/<domaine>.js` (anglais selon ce glossaire), mêmes clés, mêmes paramètres.
3. Remplacer les textes par `t(...)` / `tn(...)`, envelopper les données saisies dans `<Donnee>`.
4. Lancer `npm test` dans `frontend` (parité) et `npx vite build` ; vérifier qu'en français rien ne change (les tests existants qui lisent les sources et les e2e restent verts).
5. CHANGELOG à jour, PR structurée (Intention, Hors périmètre, Critères GIVEN/WHEN/THEN, Vérifié, Non vérifié) ; niveau T1 sauf lots T2 de #539 (second avis indépendant requis).
