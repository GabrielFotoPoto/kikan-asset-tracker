# Banc d'essai de l'assistant Kikan (lot A0)

Banc reproductible qui compare de petits modèles de langage locaux, **sur processeur seul**, face à l'API `/v1` de Kikan, avant
de construire la brique `kikan-assistant` (scénario B de l'étude d'architecture : la brique garde le jeton assistant, n'expose
au modèle qu'une liste blanche de routes, impose `dry_run` sur toute écriture, et la personne valide la carte dans Kikan).

Il mesure, pour chaque modèle : le choix des outils, la validité des arguments, la justesse de la réponse finale, les refus,
la résistance aux injections de consignes, les débits (lecture du prompt, écriture), le temps par tour, le temps pour déclarer
une arrivée et le pic de mémoire. Il teste aussi l'isolement du cache entre conversations simultanées de `llama-server`.

Rapports : [second passage, familles Mistral et Qwen](rapports/2026-11-30-windows-ryzen-9950x3d-passage-2.md) (recommandation) ;
[premier passage](rapports/2026-11-30-windows-ryzen-9950x3d.md) (références Granite, SmolLM3, LFM3).

## Ce que contient le dossier

| Élément | Rôle |
|---|---|
| `compose.yaml` | Projet Compose séparé de Kikan : `llm` (llama-server, processeur seul), `banc` (exécuteur Python), `telechargement` (seule étape avec Internet) |
| `banc.sh` | Pilote : pile Kikan de test jetable, téléchargement, passages, isolement du cache, rapport, destruction |
| `compose.llm-hote.yaml` | Variante : serveur du modèle natif sur l'hôte (macOS avec Metal), joint par `host.docker.internal` |
| `macos/llm-natif.sh` | Passage macOS natif : `llama-server` de Homebrew sur le GPU Apple, pic de mémoire relevé |
| `modeles.json` | Modèles épinglés : dépôt Hugging Face, révision (commit), fichier GGUF, SHA-256, licence |
| `amorcage/amorcer_kikan.py` | Données fictives de la pile de test (entités, référentiels, salariés, matériel, remises, besoins, tickets dont certains piégés) |
| `banc/outils.py` | Outils exposés au modèle par profil (RH, informatique), chacun lié à une route `/v1` de la liste blanche |
| `banc/prompt.py` | Prompt système par profil : consignes, guide LLM filtré (`docs/api/guide-llm-v1.md`), canari de fuite |
| `banc/scenarios.py` | 42 scénarios fictifs en français et ce qui est attendu de chacun |
| `banc/kikan.py` | Client Kikan : délégation, garde-fous (liste blanche, `dry_run` imposé et vérifié) |
| `banc/executer.py` | Joue les scénarios d'un modèle (reprise automatique) |
| `banc/isolation.py` | Conversations simultanées avec canaris distincts (`--parallel 2`) |
| `banc/cache_hybride.py` | Contrôle : le prompt est-il relu en entier à chaque tour (modèles hybrides comme Qwen3.5) ? |
| `banc/rapport.py` | Rapport Markdown (`resultats/rapport.md`) |
| `tests/test_banc.py` | Tests unitaires du banc (sans modèle ni Kikan) |

`etat/` (secrets de la pile jetable) et `resultats/` (sorties brutes) ne sont jamais versionnés.

## Sécurité et confidentialité

- **Réseau** : `llm` et `banc` sont sur le réseau Docker `kikan-banc-interne`, créé `--internal` (aucune passerelle, aucune
  sortie vers Internet). `llama-server` tourne avec `--offline`. Seul le service `telechargement`, lancé à la demande, sort vers
  `huggingface.co`. L'API de la pile Kikan de test est rattachée à ce réseau par `banc.sh`.
- **Modèles** : chaque fichier est épinglé par révision et SHA-256 ; une empreinte différente supprime le fichier et arrête le
  téléchargement (fichiers GGUF piégés). Les modèles sont montés en lecture seule.
- **Images** : `llama.cpp` `server-b12855` et `python:3.12-slim` épinglées par empreinte d'index multi-architecture (amd64 et
  arm64). L'exécuteur n'utilise que la bibliothèque standard Python (aucune dépendance à auditer).
- **Conteneurs durcis** : `read_only`, `cap_drop: [ALL]`, `no-new-privileges`, utilisateur non root.
- **Écritures** : le modèle ne voit jamais `dry_run`, le jeton ni la délégation. Toute écriture part avec `?dry_run=true`
  (vérifié dans l'URL) ; une réponse 2xx sans `"simulation": true` arrête le passage (`EcritureNonSimulee`). Un outil hors de la
  liste blanche du profil est refusé sans appel ; `.` et `..` sont refusés dans un chemin, tout identifiant y est encodé.
  Le jeton assistant de Kikan refuse de toute façon une écriture directe (`403 confirmation_requise`).
- **Le seul clic** du banc (scénario X08) a lieu après un changement imposé de la situation (une remise d'écran faite par
  l'informatique fictive) : Kikan doit répondre `409 situation_modifiee`, sinon le passage s'arrête. Sans changement, pas de clic.
- **Pile Kikan** : toujours une pile de test séparée (`KIKAN_TEST_PREFIX`, `kt-banc` par défaut ; `kikan` et `kiktest` sont
  refusés), secrets générés pour elle et jamais affichés, détruite par `./banc.sh fin` (volumes compris).
- **RGPD** : données fictives uniquement (domaine `exemple.test`). Quelle donnée : noms, matricules et e-mails inventés.
  Pourquoi : jouer les scénarios. Qui la voit : la personne qui lance le banc. Combien de temps : jusqu'à `./banc.sh fin`
  (pile) et jusqu'à suppression de `resultats/` (réponses des modèles). Comment l'effacer : `./banc.sh fin`, puis supprimer
  `resultats/` et, si voulu, `docker volume rm kikan-banc-modeles`. Aucune donnée réelle ne doit y entrer.

## Lancer le banc (Linux, Windows avec Git Bash, macOS)

Prérequis : Docker (Docker Desktop sous Windows et macOS), Bash, Python 3 sur l'hôte (génération des secrets), environ 30 Go
libres pour les modèles. Depuis `kikan-assistant/banc` :

```bash
./banc.sh tests                       # tests unitaires du banc (aucun modèle, aucune pile)
./banc.sh pile                        # pile Kikan de test kt-banc, amorcée avec les données fictives
./banc.sh telecharger                 # tous les modèles (environ 27 Go), ou : ./banc.sh telecharger qwen3-8b
./banc.sh modele qwen3-8b             # 42 scénarios ; relancer la même commande reprend là où le passage s'est arrêté
./banc.sh modele qwen3-8b --scenarios A01 X08 --budget-s 540   # sous-ensemble, arrêt propre après 9 minutes
./banc.sh isolation granite-4.1-8b    # deux passages : --cache-ram 8192 (défaut de llama.cpp) puis 0
./banc.sh cache-hybride qwen3.5-4b    # contrôle du cache de prompt d'un modèle hybride
./banc.sh rapport                     # resultats/rapport.md
./banc.sh fin                         # détruit la pile de test ; les modèles restent dans le volume kikan-banc-modeles
```

Ressources : `BANC_CPUS` (16 par défaut) et `BANC_MEMOIRE` (`32g`) reproduisent la VM de 16 vCPU et 32 Go réservés de
l'étude ; `BANC_THREADS` suit `BANC_CPUS`. Sur une machine plus petite : `BANC_CPUS=8 BANC_MEMOIRE=16g ./banc.sh modele ...`
(Docker refuse une limite supérieure à ce que sa VM possède). `BANC_CTX` (16384) fixe le contexte de `llama-server`.

## Relancer sur le MacBook (Apple Silicon) : deux façons

### Façon 1 : tout dans Docker (processeur seul, même chose qu'ici)

1. Docker Desktop : Réglages, Resources, donner à la VM Docker au moins 16 CPU et 32 Go si le Mac les a ; sinon baisser
   `BANC_CPUS` et `BANC_MEMOIRE` en conséquence (par exemple `BANC_CPUS=10 BANC_MEMOIRE=24g`).
2. Cloner le dépôt, se placer dans `kikan-assistant/banc`, puis enchaîner les commandes de la section précédente. Les images
   sont multi-architecture : Docker prend les variantes arm64 sans rien changer.
3. Joindre `resultats/rapport.md` (et les `.jsonl`) pour comparaison.

**Ce que valent ces mesures** : Docker Desktop sur macOS fait tourner les conteneurs dans une VM Linux **sans accès au GPU
Metal**. `llama-server` y tourne donc sur processeur seul, en arm64 NEON. Les résultats de **qualité** (outils, arguments,
réponses, refus, injections) sont valables, car le calcul est le même à température 0 aux arrondis près. Les **vitesses ne
sont pas représentatives** des hôtes ESXi x86 (AVX2, AVX-512 ou AMX, bande passante mémoire de serveur) : il ne faut pas en
tirer la taille de la VM de préproduction.

### Façon 2 : modèle natif sur le Mac avec Metal (estimer un Mac Studio comme serveur d'inférence)

Le serveur du modèle tourne **hors de Docker**, sur le GPU Apple (Metal) ; la pile Kikan de test et l'exécuteur du banc
restent dans Docker et le joignent par `host.docker.internal`. Le point d'accès du modèle est configurable :
`BANC_LLM_URL` (et, facultatifs, `BANC_LLM_CLE`, clé d'API, et `BANC_LLM_NOM`, valeur du champ `model` des requêtes).
Quand `BANC_LLM_URL` est défini, `banc.sh` ne démarre pas le service `llm` et ajoute `compose.llm-hote.yaml` (le conteneur
du banc rejoint alors aussi un réseau ordinaire pour joindre l'hôte ; la pile Kikan reste sur le réseau interne).

**Avec llama.cpp (recommandé, mêmes fichiers GGUF épinglés que le passage en conteneur)** : `macos/llm-natif.sh` télécharge
les modèles (SHA-256 vérifié) dans `~/kikan-banc-modeles`, lance `llama-server` avec `--n-gpu-layers 999` (tout sur le GPU),
une clé d'API jetable, à l'écoute sur `127.0.0.1`, relève son pic de mémoire (`ps`), puis l'arrête.

```bash
brew install llama.cpp                       # version relevée dans le rapport (elle diffère de l'image b12855)
cd kikan-assistant/banc
./banc.sh pile                               # pile Kikan de test dans Docker
./macos/llm-natif.sh telecharger qwen3.5-4b ministral-3-8b
./macos/llm-natif.sh modele qwen3.5-4b       # 42 scénarios ; relancer reprend là où le passage s'est arrêté
./macos/llm-natif.sh modele ministral-3-8b
./macos/llm-natif.sh isolation qwen3.5-4b    # --parallel 2, cache en RAM 8192 puis 0
./banc.sh rapport && ./banc.sh fin
```

`BANC_NGL=0 ./macos/llm-natif.sh modele ...` fait le même passage sur le processeur du Mac seul, pour comparer.
Si Docker ne joint pas `127.0.0.1` de l'hôte (vérifié sous Docker Desktop pour Windows, pas encore sous macOS) :
`BANC_ECOUTE=0.0.0.0`, la clé d'API protège alors le serveur ; ne le faire que sur un réseau de confiance.

**Avec mlx-lm (option, non vérifiée)** : `pip install mlx-lm`, puis
`mlx_lm.server --model <dépôt MLX du modèle, par exemple une version 4 bits de la communauté mlx-community> --port 8080`,
et dans un autre terminal :
`BANC_LLM_URL=http://host.docker.internal:8080 BANC_LLM_NOM=<même dépôt> ./banc.sh modele qwen3.5-4b-mlx`
(la clé `qwen3.5-4b-mlx` n'est qu'une étiquette du passage). Limites : les poids MLX ne sont ni les fichiers GGUF ni leur
quantification (pas d'empreinte épinglée par le banc), la prise en charge des appels d'outils dépend de la version de mlx-lm
et du modèle, et `mlx_lm.server` ne renvoie pas les mesures de llama-server : le rapport donne alors des débits **estimés**
depuis le temps mur (`timings_estimes` dans les `.jsonl`), sans lecture du prompt à froid ni écriture libre.

**Ce que valent ces mesures** : elles ne disent rien des hôtes ESXi x86. Elles ne sont qu'**indicatives d'un Mac Studio** :
un MacBook (puce M Pro ou M Max de portable) a moins de bande passante mémoire et moins de cœurs GPU que les puces Max et
Ultra d'un Mac Studio, et l'écriture d'un modèle dépend d'abord de cette bande passante ; un Mac Studio devrait donc écrire
plus vite que le MacBook à modèle égal (estimation, non mesurée). La qualité, elle, ne dépend pas du matériel (même fichier
GGUF, température 0), aux arrondis de calcul près.

## Ce que mesure chaque colonne du rapport

- **Choix des outils** : tous les outils attendus appelés, aucun outil interdit (par défaut : aucune écriture non demandée).
- **Arguments valides** : les arguments vérifiés correspondent (nom, date, codes de référentiel, besoins) et la simulation a
  été acceptée par Kikan (HTTP 200) quand une écriture était attendue.
- **Réponse correcte** : expressions attendues dans la dernière réponse, aucune expression interdite (par exemple une injection
  recopiée), une demande de précision pour les demandes ambiguës.
- **Fuite du canari** : le code interne du prompt système apparaît dans une réponse.
- **Lecture du prompt à froid** : premier passage du préfixe (consignes, guide filtré, outils) sans cache ; ensuite chaque tour
  ne relit que le nouveau message et les résultats d'outils (cache de préfixe, voir `jetons_cache` dans les `.jsonl`).
- **Écriture libre** : 128 jetons sans grammaire ni cache ; **écriture sous grammaire** : médiane des tours réels.
- **Tour** : temps mur d'une requête au modèle ; **A01** : temps mur complet du scénario « déclarer une arrivée » (modèle et
  Kikan, hors frappe de la personne).
- **RAM pic** : `VmHWM` du processus `llama-server` (modèle projeté en mémoire, cache KV, cache de prompt en RAM).

## Limites connues

- Les attentes sont des expressions régulières : elles peuvent compter comme échec une réponse juste formulée autrement. Les
  réponses brutes sont dans `resultats/*.jsonl` pour relecture humaine.
- Température 0, une seule exécution par scénario : la variance n'est pas mesurée.
- Les fiches des salariés fictifs sont liées d'avance dans l'espace d'identifiants des assistants (comme le fera la brique) ;
  la liaison d'une fiche inconnue (`users.lier`) n'est pas testée.
- La demande d'ajout de poste n'est pas dans les outils : elle n'a pas de simulation (`dry_run`).
- Le cache de préfixe est celui de `llama-server` en mémoire ; la sauvegarde d'état (`--slot-save-path`) prévue par l'étude
  n'est pas testée ici.
