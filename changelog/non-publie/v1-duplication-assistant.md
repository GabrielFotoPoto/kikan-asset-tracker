### Ajouté
- API `/v1` (contrat `1.86.0`, issue #758 ligne 1) : un jeton **assistant** (délégation `informatique` uniquement, droit dédié `materiel_duplication`, jamais accordé aux jetons existants ni coché par défaut dans le profil *Assistant parc*) peut proposer la duplication d'un matériel modèle en 1 à 50 exemplaires en stock via `POST /v1/materiel/{asset_id}/duplication?dry_run=true` (`202 DuplicationSimuleeOut`, 1 carte unique en tout ou rien, `copier_notes=true` refusé en `403`, aucun identifiant d'actif existant révélé sans `assets_lecture` ou hors périmètre ; au clic : verrou `FOR KEY SHARE` sur le modèle, vérification de son empreinte, rollback total en cas de conflit ou de journal occupé `503`). Le comportement des jetons outil (`assets_ecriture`, `201`) et de l'écran reste inchangé.
  - RGPD (5 questions) :
    - Données : métadonnées matérielles techniques (type, marque, modèle, dates d'achat et de garantie, code entité, n° de série, identifiant interne) ; aucune note libre ni nom de salarié.
    - Finalité : validation humaine prouvée avant création groupée d'actifs en stock.
    - Accès : compte `informatique` délégant seul sur sa session navigateur (`404` sinon) ; jamais relu par l'assistant.
    - Conservation : contenu de la carte 5 min au plus (effacé immédiatement à fin d'attente), ligne technique purgée à 24 h.
    - Effacement : immédiat au clic, refus, annulation, expiration ou fin de délégation ; journal d'audit sans numéro de série ni note.
