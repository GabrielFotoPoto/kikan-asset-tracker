# Cadrage - retirer l'accès directement depuis Anomalies (issue #558)

Maquette à valider : [retrait-anomalies-558.html](retrait-anomalies-558.html) (autonome, sans script, données fictives). Ce document et la maquette sont la seule livraison de cette PR (documentation, T0) : **rien n'est codé**. Le lot de code (T2, il touche les droits d'accès) démarre après validation de la maquette. Le détail complet (état de l'existant relu dans le code, critères GIVEN/WHEN/THEN, alternatives écartées, 5 questions RGPD, estimation) est dans l'issue #558 ; ce fichier n'en reprend qu'un résumé pour la revue de la maquette.

## Intention

Depuis l'onglet **Anomalies** de Revues (`frontend/src/pages/Revues.jsx:77-90`), qui liste aujourd'hui en lecture seule les accès actifs d'un salarié sorti, d'une date de sortie dépassée ou d'une application désactivée :

- un lien vers la fiche du salarié sur chaque ligne ;
- un bouton **« Retirer l'accès… »** par ligne : après confirmation, l'accès passe à « non » (historique conservé), tracé au journal, et une tâche apparaît dans **Retraits** (même mécanisme qu'une clôture de campagne : `RevueLigne.retrait = a_faire`) ;
- des **cases à cocher** pour un retrait en lot, même confirmation ;
- la même action par l'API `/v1` (`POST /v1/revues/anomalies/retirer`, liste `acces_id`), sur le modèle des autres actions en lot « après validation » (`POST /v1/salaries/suppression-lot`).

## Rôles proposés (à confirmer au cadrage)

`rh` et `informatique`, dans leur périmètre - identique à ce que `POST /users/{user_id}/applications` (acces: false) permet déjà à ces deux rôles sur la fiche du salarié (`backend/app/routers/user_apps.py:34-37`). Le lancement et la clôture d'une campagne entière restent réservés à `informatique` (inchangé, `backend/app/routers/revues.py:178,184,190,260`).

## Hors périmètre

- Fiche du salarié, catalogue des applications, comportement d'une campagne existante.
- Tout « maintenir malgré tout » ou acquittement sans retrait.
- La confirmation « retiré dans le système » elle-même (onglet Retraits existant, inchangé).

## Lot mixte (valide + accès déjà retiré)

Rapport par ligne, pas de tout ou rien : les accès valides sont retirés, celui déjà retiré est listé avec sa raison (état 4 de la maquette). Seul un identifiant inconnu ou hors périmètre refuse tout le lot en `404` neutre, par cohérence avec les suppressions en lot existantes.

## Les 5 questions RGPD (résumé, détail dans l'issue #558)

Aucune donnée nouvelle : réutilise `RevueLigne` et `UserApplication.acces` existants ; mêmes rôles et périmètre que la fiche du salarié et les campagnes ; conservation et purge RGPD inchangées.

## Non vérifié à ce stade

- Rendu contrôlé dans un navigateur sans tête (thème sombre du système) ; le thème clair, 320 px et 200 % n'ont pas été vus à l'écran, ni testés avec un lecteur d'écran réel ou axe.
- Le choix du rôle (`rh` + `informatique` contre `informatique` seul) n'est qu'une proposition de ce cadrage : à trancher avant le lot de code.
- La question technique « nouvelle `RevueAcces` support par retrait direct, ou réutilisation d'une revue ouverte » n'est pas tranchée (notée dans l'issue #558, hors périmètre de cette maquette).
