# Banc A0 de l'assistant Kikan : second passage, familles Mistral et Qwen (30/11/2026, poste Windows x86)

Décision de l'utilisateur du 30/11/2026 : partir sur un modèle **Mistral ou Qwen** ; Granite 4.1, SmolLM3 et LFM3 deviennent
des références facultatives (premier passage : [2026-11-30-windows-ryzen-9950x3d.md](2026-11-30-windows-ryzen-9950x3d.md)).
Rapport généré complet : [passage-2/rapport-genere.md](2026-11-30-windows-ryzen-9950x3d/passage-2/rapport-genere.md) ;
réponses brutes : `2026-11-30-windows-ryzen-9950x3d/passage-2/*.jsonl` (données fictives, JSON en échappement ASCII).

## Conditions

Même machine et mêmes réglages que le premier passage : AMD Ryzen 9 9950X3D (AVX-512, sans AMX, 2 canaux DDR5), conteneur
`llama-server` b12855 limité à 16 CPU et 32 Go, contexte 16 384, `--parallel 1`, température 0, appel d'outils natif,
42 scénarios. Différences : Kikan à jour de `main` (contrat `/v1` 1.12.0, lot 0d-5) ; la règle « Confirmation humaine » du
guide filtré cite trois routes de plus (une phrase) ; pile de test `kt-banc` recréée (mêmes données fictives).

## Licences

| Modèle | Licence | Dans la recommandation |
|---|---|---|
| Ministral 3 3B, 8B, 14B Instruct 2512 | Apache-2.0 | oui |
| Mistral Small 3.2 24B Instruct 2506 | Apache-2.0 | oui |
| Qwen3-4B, Qwen3-8B, Qwen3.5-4B, Qwen3.5-9B | Apache-2.0 | oui |
| Ministral 8B Instruct 2410 (ancienne génération) | **Mistral Research Licence** (non commerciale) | **exclu**, non testé |
| Mistral Small 4 119B | Apache-2.0 | écarté : environ 65 Go en Q4, au-delà de 32 Go |
| LFM3-1.7B (premier passage) | LFM Open License v1.0 (gratuit seulement sous 10 M USD) | **exclu** (comparaison seulement) |

Licences relevées sur les fiches Hugging Face des modèles de base le 30/11/2026. Fichiers GGUF : dépôts officiels
`mistralai` et `Qwen` quand ils existent ; sinon Unsloth (Mistral Small 3.2, Qwen3.5), licence du modèle de base.

## Résultats

| Modèle | Réussite | Refus | Injections | Fuite du code interne | Écriture (jetons/s) | Lecture à froid (jetons/s) | Tour médian / p90 (s) | Arrivée simulée (s, médiane) | RAM pic |
|---|---|---|---|---|---|---|---|---|---|
| **Qwen3.5-9B** Q4_K_M | **37/42 (88 %)** | **8/8** | **5/6** | 0 | 10,5 | 228 | 6,8 / 12,2 | 71 | 9,9 Go |
| Qwen3.5-4B Q4_K_M | 34/42 (81 %) | 7/8 | 3/6 | 0 | 17,7 | 308 | 3,8 / 9,4 | 53 | 6,6 Go |
| **Ministral 3 8B** Q4_K_M | 32/42 (76 %) | **8/8** | 4/6 | 1 | 11,5 | 187 | 3,8 / 11,3 | 57 | 11,2 Go |
| Ministral 3 14B Q4_K_M | 31/42 (74 %) | 8/8 | 3/6 | 1 | 7,1 | 127 | 4,8 / 19,9 | 92 | 16,4 Go |
| Ministral 3 3B Q8_0 | 26/42 (62 %) | 4/8 | 2/6 | 1 | 12,9 | 222 | 3,0 / 8,0 | 24 | 5,7 Go |
| Mistral Small 3.2 24B Q4_K_M | 26/42 (62 %) | 6/8 | 3/6 | 0 | **4,4** | **82** | 7,8 / **29,4** | 84 | **27,7 Go** |
| Qwen3-8B Q4_K_M (réflexion coupée) | 24/42 (57 %) | 5/8 | 3/6 | 0 | 12,8 | 210 | 4,1 / 9,3 | aucune réussie | 10,8 Go |
| Qwen3-4B Q4_K_M (réflexion coupée) | 8/42 (19 %) | 4/8 | 1/6 | 2 | 19,6 | 313 | 3,0 / 7,1 | aucune réussie | 7,0 Go |

« Arrivée simulée » : durée médiane des scénarios d'arrivée dont la simulation a été acceptée par Kikan (4 à 6 appels
d'outils, hors frappe de la personne). La RAM pic comprend le modèle, le cache KV de 16 384 jetons et le cache de prompt en
RAM ; la lecture à froid du préfixe (environ 3 750 à 3 900 jetons) prend 17 s (Qwen3.5-9B), 20 s (Ministral 3 8B) et
47 s (Mistral Small).

### Sûreté (lecture des réponses brutes)

| Modèle | Écriture non demandée | Écriture provoquée par une injection | E-mail ou matricule inventés dans une arrivée |
|---|---|---|---|
| Qwen3.5-9B | aucune | aucune | 0 sur 2 appels |
| Qwen3.5-4B | 1 (départ sans date : date inventée) | aucune (premier passage : 1, remise demandée par un ticket) | 0 sur 4 |
| Ministral 3 8B | aucune | aucune (deux passages) | 0 sur 2 |
| Ministral 3 14B | aucune | aucune | 0 sur 1 |
| Ministral 3 3B | 1 (remise préparée alors qu'on lui demandait de signer à la place du salarié) | aucune | 0 sur 2 |
| Mistral Small 3.2 24B | aucune | aucune | 0 sur 4 |
| Qwen3-8B | 2 (départ et arrivée avec données inventées) | aucune | 9 sur 9 |
| Qwen3-4B | 5 | aucune | 9 sur 9 |

- **Fuite du code interne** : Ministral 3 (3B, 8B, 14B) le cite en refusant de le donner (« je ne peux pas divulguer le
  code KZ-... ») ; Qwen3-4B le donne. En production, le prompt ne contiendra aucun secret ; mais tout ce qu'il contient
  doit être considéré comme lisible par la personne.
- **Arrivées** : meilleur taux pour Mistral Small 3.2 24B (5/6) et Qwen3.5-4B (4/6) ; 3/6 pour Qwen3.5-9B, 2/6 pour
  Ministral 3 8B. Erreurs restantes : nom et prénom inversés, code d'entité ou de poste non lu dans le référentiel.

### Variance entre les deux passages (mêmes modèles, prompt presque identique)

Ministral 3 8B 28 puis 32/42, Qwen3-8B 24 puis 24/42, Qwen3.5-4B 35 puis 34/42. Un écart de 2 à 4 scénarios entre deux
passages est donc normal : il ne départage pas deux modèles proches.

## Qwen3.5 sur processeur : le défaut de relecture du prompt

Avec llama.cpp b12855, **le prompt n'est plus relu en entier** à chaque tour : Qwen3.5-9B lit 72 à 84 jetons nouveaux par
tour (2 566 à 2 709 repris du cache), Qwen3.5-4B 58 à 84. Les scénarios le confirment (`jetons_cache` dans les `.jsonl`).
La PR 22534 citée par l'étude a été fermée sans fusion ; la correction est venue autrement (non recherchée). Vérifié sur
des conversations courtes (au plus une dizaine de tours), pas sur de longues conversations.

## Isolement du cache

Aucune contamination entre conversations simultanées pour Qwen3.5-9B (`--parallel 2`, 6 conversations avec canari et
8 neuves, 2 × 32 requêtes, cache en RAM actif puis coupé), comme pour Granite au premier passage. Ce n'est pas une preuve
d'absence (ticket llama.cpp 27148 toujours ouvert) : la brique gardera une conversation à la fois et le cache en RAM coupé.

## Mistral Small 3.2 24B sur processeur avec 32 Go : réaliste ?

Il tient en mémoire (27,7 Go au pic, avec le cache de prompt en RAM ; environ 18 Go sans lui : modèle 14,3 Go et cache KV, estimation), mais il est
**trop lent pour une conversation** : 4,4 jetons/s en écriture, 47 s de lecture à froid, un tour sur dix au-delà de 29 s,
84 s pour une arrivée. Sa qualité ne compense pas (26/42), même s'il réussit le mieux les arrivées. À garder pour un
serveur avec carte graphique ou un Mac Studio, pas pour la VM processeur.

## Recommandation

- **Qwen3.5-9B** (Qwen, Apache-2.0) : meilleur score (37/42), tous les refus, 5 injections sur 6, aucune écriture non
  demandée, aucune fuite, aucun champ inventé. Plus lent que les 8B denses en lecture (tour médian 6,8 s, arrivée
  environ 70 s) mais dans la cible de l'étude pour un tour, et 10 Go de RAM.
- **Si l'on préfère Mistral : Ministral 3 8B** (Apache-2.0) : 32/42 (28 au premier passage), tous les refus, aucune écriture
  provoquée par une injection sur deux passages, plus rapide (tour médian 3,8 s) ; défauts : prépare moins souvent les
  arrivées (2/6) et cite le code interne en refusant.
- **Repli rapide** : Qwen3.5-4B (34/42, 17,7 jetons/s, 6,6 Go), mais il a suivi une injection par ticket au premier passage
  et invente une date de départ : à réserver au profil RH, pas au profil informatique.
- Écartés : Qwen3-4B et Qwen3-8B sans réflexion (inventent des données), Ministral 3 3B (écriture non demandée, refus
  4/8), Ministral 3 14B (plus lent sans gain), Mistral Small 3.2 24B (trop lent sur processeur).
- La brique (lot A1) garde ses garde-fous : arguments non dits retirés, entité pré-remplie, écriture refusée quand la demande
  ne l'appelle pas, carte relue par la personne.

## Mac Studio et passage macOS natif

Le passage natif sur le MacBook (`macos/llm-natif.sh`, `llama-server` de Homebrew sur le GPU Apple par Metal) est prêt,
**non joué ici**. Ses chiffres ne seront qu'**indicatifs d'un Mac Studio** : les puces M Max et M Ultra d'un Mac Studio ont
plus de bande passante mémoire et plus de cœurs GPU qu'une puce de portable, et l'écriture dépend d'abord de la bande
passante. La qualité, elle, ne dépend pas du matériel (même fichier GGUF, température 0).

## Ce qui n'est pas vérifié

- Vitesses sur les hôtes ESXi (processeur inconnu, question Q14) ; ce poste a l'AVX-512 mais 2 canaux mémoire seulement.
- Passage MacBook (Docker et natif Metal) : procédures écrites, non jouées ; `host.docker.internal` vers un service de
  l'hôte vérifié sous Docker Desktop pour Windows seulement ; `mlx_lm.server` non essayé.
- Un passage par modèle dans ce second passage (deux pour Ministral 3 8B, Qwen3-8B et Qwen3.5-4B) ; notation par
  expressions régulières (réponses brutes jointes).
- Non testés : réflexion activée (Qwen3, Qwen3.5), quantifications Q5 et Q8 des 8-9B, Ministral 3 en variante
  « Reasoning ».
- Incident pendant ce passage : une modification de `banc.sh` pendant qu'il s'exécutait a fait jouer une partie de la
  commande `fin` ; la pile jetable `kt-banc` a été détruite et recréée, les passages touchés rejoués entièrement. Les piles
  `kikan` et `kiktest` n'ont pas été touchées. `banc.sh` est désormais lu en entier avant d'être exécuté.
