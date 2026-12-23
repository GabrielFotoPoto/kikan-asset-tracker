### Corrigé

- **Deux écritures en masse au même moment** (renommage d'un type, fusion de marques, lot de matériels, import d'affectations, réforme, suppression, remise, annulation d'un import) : plus d'erreur `500` due à un interblocage ou à une ligne supprimée entre-temps.
- **Fiche enregistrée pendant le renommage de son service** : refus (`409`) au lieu de recréer l'ancien service. Le refus d'un renommage de service porte son propre code (`service_salaries_modifies`).
