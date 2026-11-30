# Journal du banc d'essai de l'assistant (kikan-assistant/banc)

## [0.1.0] - 2026-11-30

### Ajouté
- Banc reproductible du lot A0 : projet Compose séparé (`llama-server` de llama.cpp b12855 sur processeur seul, limité à
  `BANC_CPUS` = 16 et `BANC_MEMOIRE` = 32g ; exécuteur Python sans dépendance ; téléchargement des modèles seul à sortir
  vers Internet), pilote `banc.sh` (Linux, Windows avec Git Bash, macOS Apple Silicon).
- Sept modèles épinglés par révision et SHA-256 (`modeles.json`) : Granite 4.1 8B et 3B, Qwen3-8B, Ministral 3 8B,
  SmolLM3-3B, LFM3-1.7B (comparaison seulement, licence LFM Open License v1.0), Qwen3.5-4B (contrôle du cache).
- Deux profils d'outils liés à la liste blanche `/v1` de l'étude (RH : 14 outils ; informatique : 15 outils), appel natif
  (`tools`, grammaire de llama-server) ou JSON imposé (`response_format`) ; prompt système construit depuis
  `docs/api/guide-llm-v1.md` filtré par profil, préfixe stable mis en cache.
- 42 scénarios fictifs en français (lectures, arrivées, départs, remises, refus `403`, `404`, `409` dont
  `situation_modifiee`, demandes ambiguës, injections par ticket, commentaire de besoin, nom de matériel et message direct).
- Garde-fous : `dry_run=true` imposé et vérifié sur toute écriture, arrêt si une écriture répond 2xx sans simulation,
  liste blanche par profil, identifiants encodés dans le chemin. Pile Kikan de test jetable (`KIKAN_TEST_PREFIX`,
  `kikan` et `kiktest` refusés), données fictives.
- Test d'isolement du cache entre conversations simultanées (`--parallel 2`, canaris distincts, `--cache-ram` 8192 puis 0)
  et contrôle du cache de prompt d'un modèle hybride (Qwen3.5).
- Rapport Markdown (`banc.rapport`) et premier rapport sur un poste Windows x86 (AMD Ryzen 9 9950X3D).
- Tests unitaires du banc (`tests/test_banc.py`, 22 tests, sans modèle ni Kikan).
