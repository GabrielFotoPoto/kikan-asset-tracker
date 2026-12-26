### Ajouté
- Lecture des machines virtuelles (`GET /v1/vm`, `/v1/vm/sources`, `/v1/vm/reglages`, `/v1/vm/{vm_id}`, droit `vm_lecture`) ouverte aux jetons assistant délégués par un compte `informatique` à portée globale, avec traçabilité dans le journal d'audit ; l'écriture de note et l'import (`vm_ecriture`) restent réservés aux jetons outil.
