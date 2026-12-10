# Rapport d'audit RGAA 4.1.2 - modèle vierge (Kikan)

> **Modèle vierge : aucun résultat d'audit n'est prérempli.** Ce fichier est un gabarit à copier puis à compléter
> pendant l'exécution du protocole [AUDIT-RGAA-PROTOCOLE.md](AUDIT-RGAA-PROTOCOLE.md). Tant que l'audit n'est pas
> exécuté et validé par un humain, l'application reste déclarée **non conforme** au RGAA 4.1.2 (état actuel de
> [ACCESSIBILITE.md](ACCESSIBILITE.md)).
>
> **Règle RGPD** : le rapport, ses captures et ses transcriptions d'annonces ne doivent contenir **aucune donnée réelle** :
> uniquement le jeu de démonstration fictif (`DEMO-*`, `@exemple.test`, `ZZ-TEST-*`), aucun nom de salarié réel, aucune
> adresse réelle, aucun jeton, aucun mot de passe. Relire chaque preuve avant versionnement.
>
> **Règle de statut** : « partiellement conforme » seulement si l'audit exécuté le justifie (taux de conformité calculé
> sur l'échantillon selon la méthodologie RGAA). Jamais « totalement conforme » sans audit complet des 106 critères sur
> l'échantillon. Les critères non évalués par un humain restent notés non évalués (`NT`), acceptés comme tels (décision
> du 2026-12-04) et jamais marqués conformes, sans changer le statut « non conforme ». En cas de doute, « non conforme ».

Copier ce fichier vers `docs/audit/<date>-audit-rgaa.md` (ou un emplacement choisi par l'organisme) pour l'exécution réelle.
Ne pas modifier ce modèle avec des résultats.

## 1. Identification de l'audit

| Champ | Valeur (à compléter) |
|---|---|
| Organisme exploitant l'instance | [à compléter] |
| URL de l'instance auditée | [à compléter] |
| Version de Kikan auditée (version + commit) | [à compléter] |
| Auditeur(s) (humain / bot, rôle) | [à compléter] |
| Date(s) d'exécution | [à compléter] |
| Référentiel | RGAA 4.1.2 (106 critères, 13 thèmes) |
| Échantillon audité | [à compléter : reprendre la section 3 du protocole, ou justifier tout écart] |
| Environnement | [à compléter : pile jetable `kike2e` ou préfixe unique, `bash tests/e2e/run_e2e.sh --accessibilite --garder`, jeu de démonstration fictif] |
| Outils et versions | [à compléter : axe-core 4.14.0, Playwright (image figée), NVDA x.y + Firefox x.y, NVDA x.y + Chrome x.y, VoiceOver iOS x.y + Safari, TalkBack x.y + Chrome Android, validateur HTML le cas échéant] |
| Thèmes et largeurs testés | [à compléter : clair / Nuit ; 1440 px / 390 px / 320 px ; zoom 200 % ; espacements 1.4.12] |

## 2. Synthèse par thème (à compléter après exécution)

Compter les critères par statut sur l'échantillon. `C` = conforme, `NC` = non conforme, `NA` = non applicable (justifié),
`NT` = non testé (avec raison). Un critère `NT` interdit de revendiquer une conformité complète.

| Thème | Critères | C | NC | NA | NT | Taux de conformité du thème (C / (C + NC)) |
|---|---|---|---|---|---|---|
| 1 Images | 9 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 2 Cadres | 2 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 3 Couleurs | 3 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 4 Multimédia | 13 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 5 Tableaux | 8 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 6 Liens | 2 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 7 Scripts | 5 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 8 Éléments obligatoires | 10 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 9 Structure | 4 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 10 Présentation | 14 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 11 Formulaires | 13 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 12 Navigation | 11 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| 13 Consultation | 12 | [ ] | [ ] | [ ] | [ ] | [à compléter] |
| **Total** | **106** | [ ] | [ ] | [ ] | [ ] | [à compléter] |

Taux de conformité global (méthodologie RGAA : critères conformes / critères applicables testés, sur l'échantillon) :
[à compléter]. Ce taux ne peut être calculé que si tous les critères applicables sont testés (`NT` = 0 sur les applicables).

## 3. Grille de résultats détaillée

Reprendre la grille des 106 critères du protocole (section 2) et remplacer chaque `non testé` par le statut réel, avec la
preuve et l'exécutant. Ne pas inventer de couverture : chaque « couvert par » cite un fichier existant du dépôt.

| Critère | Écran(s) / état(s) | Exécutant (bot / humain) | Statut | Preuve (capture, extrait de rapport, transcription, mesure) | Commentaire |
|---|---|---|---|---|---|
| [numéro] | [à compléter] | [à compléter] | [non testé / conforme / non conforme / non applicable] | [à compléter] | [à compléter] |

## 4. Non-conformités relevées (à compléter)

Gravité : `bloquant` (empêche l'accès ou la fonction), `majeur` (gêne forte, contournement difficile), `mineur` (gêne
limitée, contournement possible). Une non-conformité par ligne ; regrouper les écrans si la cause est unique.

| # | Critère RGAA | Écran / état | Gravité | Description du défaut | Preuve (données fictives uniquement) | Correctif proposé | Lot pressenti | Statut du correctif |
|---|---|---|---|---|---|---|---|---|
| 1 | [à compléter] | [à compléter] | [à compléter] | [à compléter] | [à compléter] | [à compléter] | [P5 / P4a / P4b / autre] | [à faire / en cours / corrigé / vérifié] |

## 5. Non applicables justifiés (à compléter)

Chaque `NA` doit être justifié par l'absence du type de contenu dans **tout** l'échantillon, vérifiée par lecture du code
et des écrans. Le protocole signale des non applicables probables (cadres, CAPTCHA, multimédia, plan du site, mouvement
d'appareil) : les confirmer ou les infirmer, ne pas les reprendre sans vérification.

| Critère | Justification du non applicable | Vérification effectuée (fichier, écran, date) |
|---|---|---|
| [numéro] | [à compléter] | [à compléter] |

## 6. Contenus non accessibles, dérogations et limites (à compléter)

Reprendre sans les contredire les limites connues de [ACCESSIBILITE.md](ACCESSIBILITE.md) :

- Signature manuscrite sur canevas : nécessite un pointage ; alternative intégrée (mode confirmation,
  `KIKAN_SIGNATURE_MANUSCRITE_OBLIGATOIRE=false`), moins probante ; choix relève de l'organisme et du DPO.
  [à compléter : résultat de l'audit de l'alternative]
- Documents PDF (remise, échange, restitution, quatre rapports) et exports `.xlsx` : PDF balisés PDF/UA-1 et vérifiés en
  CI par veraPDF (neuf échantillons fictifs), exports `.xlsx` avec objet tableau, titre et langue (`build_table`), mais
  audit humain incomplet pour les PDF et absent pour les classeurs ; informations consultables dans les écrans HTML.
  [à compléter : résultat 13.3 / 13.4]
- Pages de connexion Microsoft 365 / Entra ID (SSO) : hors périmètre applicatif (éditeur tiers, tenant).
  [à compléter : signalement à l'organisme le cas échéant]
- Contenus non accessibles pour charge disproportionnée ou dérogation : [à compléter, motivé selon l'article 47 et le
  décret d'application ; ne pas inventer de dérogation].

## 7. Ce qui n'est pas vérifié (à compléter honnêtement)

Lister explicitement tout ce qui n'a pas été testé, simulé ou seulement partiellement vérifié. Ne jamais présenter comme
validé ce qui ne l'est pas. [à compléter]

## 8. Modèle de déclaration d'accessibilité (à compléter par l'organisme)

Ce modèle reprend la structure de [ACCESSIBILITE.md](ACCESSIBILITE.md) sans la contredire. Il engage l'organisme qui
exploite l'instance, pas le projet open source en tant que tel. Adapter les champs entre crochets.

---

### Déclaration d'accessibilité de [Nom de l'organisme]

`[Nom de l'organisme]` s'engage à rendre son service de suivi du parc informatique et des remises signées (**Kikan**,
accessible à l'adresse `[URL de l'instance]`) accessible conformément à l'article 47 de la loi n° 2005-102 du 11 février 2005.

#### État de conformité

L'application **Kikan** est **[à compléter : non conforme / partiellement conforme / totalement conforme]** avec le
référentiel général d'amélioration de l'accessibilité (**RGAA**, version 4.1.2).

- Tant qu'un audit manuel complet des 106 critères sur l'échantillon n'a pas été exécuté et validé, le statut reste
  **non conforme** (état actuel documenté dans `docs/ACCESSIBILITE.md` du dépôt).
- **Partiellement conforme** : uniquement si l'audit exécuté le justifie ; indiquer alors le taux de conformité
  `[à compléter] %` et la date de l'audit `[à compléter]`.
- **Totalement conforme** : uniquement si tous les critères applicables sont conformes sur l'échantillon audité ;
  indiquer la date et l'auditeur. [à compléter le cas échéant]

#### Résultats des tests

[À compléter : audit automatique axe-core (date, version, périmètre, violations), tests clavier et statiques, audit manuel
(date, auditeur, échantillon, combinaisons de lecteurs d'écran). Reprendre les résultats réels du rapport, sans inventer.]

#### Contenus non accessibles

[À compléter : reprendre la section 6 du présent rapport, avec les alternatives proposées (mode confirmation pour la
signature, écrans HTML équivalents pour les PDF/XLSX), les dérogations motivées le cas échéant, et les contenus hors
périmètre (SSO Microsoft).]

#### Établissement de cette déclaration

- Date : `[à compléter]`
- Méthode : audit RGAA 4.1.2 sur l'échantillon `[à compléter]`, protocole `docs/AUDIT-RGAA-PROTOCOLE.md` du dépôt Kikan.
- Auditeur : `[à compléter]`
- Version de Kikan : `[à compléter]`

#### Retour d'information et contact

Si vous n'arrivez pas à accéder à un contenu ou à une fonctionnalité de Kikan, vous pouvez contacter le responsable de
l'instance pour être orienté vers une alternative accessible ou obtenir le contenu sous une autre forme :

- **Contact accessibilité / support interne** : `[adresse e-mail ou canal de contact de l'organisme]`
- **Signalement d'un défaut logiciel sur le projet open source Kikan** : [Issues GitHub du projet](https://github.com/GabrielFotoPoto/kikan-asset-tracker/issues)
  (ne jamais y inclure de données personnelles ni d'informations internes à votre organisation).

#### Voie de recours (France)

Si vous constatez un défaut d'accessibilité vous empêchant d'accéder à un contenu ou une fonctionnalité du service déployé
par un organisme soumis à l'obligation légale, que vous le signalez à cet organisme et que vous ne parvenez pas à obtenir
de réponse satisfaisante, vous êtes en droit de saisir le **Défenseur des droits** :

- Écrire un message au Défenseur des droits : https://formulaire.defenseurdesdroits.fr/
- Contacter le délégué du Défenseur des droits dans votre région : https://www.defenseurdesdroits.fr/carte-des-delegues
- Envoyer un courrier gratuit (sans affranchissement) : *Défenseur des droits - Libre réponse 71120 - 75342 Paris CEDEX 07*.

---

## 9. Validation

| Rôle | Nom | Date | Signature / feu vert |
|---|---|---|---|
| Auditeur humain | [à compléter] | [à compléter] | [à compléter] |
| Relecture bot (le cas échéant) | [à compléter] | [à compléter] | [à compléter] |
| Décision de publication de la déclaration (organisme / DPO) | [à compléter] | [à compléter] | [à compléter] |
| Feu vert de fusion / publication (Codync, pour le dépôt) | [à compléter] | [à compléter] | [à compléter] |
