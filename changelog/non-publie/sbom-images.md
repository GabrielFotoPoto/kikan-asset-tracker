### Ajouté

- CI, job `images` : production d'une nomenclature CycloneDX (SBOM) de chacune des quatre images `kikan-api`, `kikan-web`, `kikan-converter` et `kikan-backup` avec Trivy, déposée en artefact `sbom-images` (quatre fichiers JSON) ; une installation impossible de Trivy reste non bloquante et signale l'absence de fichiers. Aucune nouvelle action ni dépendance, permissions inchangées (`contents: read`).
