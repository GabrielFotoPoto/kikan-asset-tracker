# Kikan API v1 : guide compact pour LLM (contrat 1.11.0)

Derive du contrat docs/api/openapi-v1.json par `scripts/export_openapi_v1.py --guide` : ne pas modifier a la main. Detail : openapi-v1.json ; explications : docs/API.md.

## Regles

- Jeton : en-tete `Authorization: Bearer kik_...` ; chaque route exige le droit indique ; `GET /v1/me` donne les droits, le perimetre et `api_version`.
- Perimetre : un objet hors du perimetre du jeton repond 404 (refuse dans un lot) ; son existence n'est jamais revelee.
- Simulation : `?dry_run=true` sur une ecriture ; la reponse annonce le resultat, rien n'est ecrit (`id` null). Simuler d'abord, ecrire ensuite.
- Idempotence : `id_externe` est la cle ; renvoyer le meme element ne cree jamais de doublon. Jamais de suppression ; `PUT` n'ecrase jamais (une fiche salarie n'est que completee) : `resultat` vaut cree, modifie, inchange, lie, conflit ou refuse (motif dans `message`).
- Salaries : `GET /v1/users?recherche=` (nom, prenom, matricule, e-mail, sans accents ni casse ; plusieurs resultats = homonymes a departager par matricule, e-mail ou `entite_code`), puis `GET /v1/users/{id_externe}`. Correction explicite : `PATCH /v1/users/{id_externe}` (droit users_correction) remplace seulement les champs envoyes (null efface), statut seulement entre prevu et actif (sinon 409).
- Arrivee : `POST /v1/arrivees` (droit arrivees_ecriture) cree en une seule operation la fiche (`date_arrivee` future = prevu) et ses `besoins` (`categorie` lue dans `GET /v1/referentiels/categories-besoin`). Rejouer le meme `id_externe` repond inchange. Personne deja connue : 409 (matricule ou e-mail pris ; meme nom et prenom sauf `homonyme` creer), la lier par `PUT /v1/users/{id_externe}`. Suivi : `GET /v1/users/{id_externe}/arrivee`.
- Besoins : `GET /v1/besoins` (droit besoins_lecture ; filtres `statut`, dont ouverts, et `salarie_id_externe`). Un besoin seul : `POST /v1/besoins` (droit besoins_ecriture, `id_externe` du besoin = cle, `salarie_id_externe`, `categorie` et `gamme` lues dans `GET /v1/referentiels/categories-besoin`, champ `gammes`), cree en demande. Statut : `POST /v1/besoins/{id}/statut` (droit besoins_statut, `id` Kikan du besoin) : demande <-> en_preparation, ou annule ; jeton assistant : regles du role de la personne (rh : annuler un besoin encore en demande seulement) ; satisfait ne resulte que d'une remise ; refus lie au role = 403, refus lie a l'etat du besoin = 409.
- Depart : `POST /v1/users/{id_externe}/depart` (droit depart_ecriture, `date_sortie`) : le salarie passe en_depart ; meme date = inchange, autre date = correction ; deja sorti = 409. A recuperer : `GET /v1/users/{id_externe}/materiel-detenu` (droit assets_lecture) ; suivi : `GET /v1/users/{id_externe}/parcours-depart` (droit users_lecture). La restitution est signee dans Kikan par le salarie, jamais par l'API ; la derniere restitution cloture le depart. Cloture sans materiel : `POST /v1/users/{id_externe}/depart/cloture` (droit depart_ecriture), le salarie passe sorti sans retour : jeton assistant seulement (validation humaine), un jeton outil recoit 403 ; materiel encore affecte ou salarie pas en depart = 409.
- Remises : `GET /v1/remises` (droit remises_lecture ; filtres `salarie_id_externe`, `materiel_id` = detenteur d'un materiel, `statut`) et `GET /v1/remises/{id}` (`id` Kikan) : materiel et son `etat` (detenu, rendu, non_restitue), `signee`, `besoins_soldes`, `documents`. PDF scelle : `GET /v1/remises/{id}/document?type=remise|restitution|echange` (droit documents_lecture, distinct). Creer une remise a signer : `POST /v1/remises` (droit remises_ecriture, `id_externe` = cle, `salarie_id_externe`, `materiel_ids` et `besoin_ids` Kikan) ; constat definitif : `POST /v1/remises/{id}/non-restitution` (`materiel_ids`, `motif`, salarie en depart ; peut cloturer le depart). Ces deux ecritures : informatique seulement, jeton assistant sous validation humaine ; un jeton outil recoit 403. La signature et la restitution signee se font dans Kikan, jamais par l'API.
- Lots : 100 elements au plus ; listes paginees par `limit` et `offset`.
- Referentiels : lire `GET /v1/referentiels/{type}` avant d'ecrire et envoyer le `code` tel quel (service, type, nature, entite_code) ; garder l'`ETag` et le renvoyer dans `If-None-Match` : 304 sans corps tant que la liste n'a pas change.
- Postes : liste fermee geree par l'informatique, jamais creee par l'API ; envoyer `code_poste` lu dans `GET /v1/referentiels/postes`. Un code de poste peut changer : l'ancien reste dans `alias` et reste accepte. Poste absent : `POST /v1/referentiels/postes/demandes` (202, `id`), puis relire `GET /v1/referentiels/postes/demandes/{id}` (en_attente, acceptee avec `code_poste`, refusee avec `commentaire`) ; jamais de nom de salarie dans `motif`.
- Mode strict : avec un jeton strict, un `service`, un `type` ou un `code_poste` absent du referentiel est refuse (`resultat` refuse, `message` "Valeur hors referentiel : service") et la liste ne change pas ; avec un jeton souple, un service ou un type inconnu est ajoute, un `code_poste` inconnu est ignore (`champs_ignores`). Envoyer seulement des codes lus dans le referentiel.
- Erreurs : corps `{"detail": ...}` ; 401 jeton, 403 droit (ou ticket de securite, ou entite nommee hors perimetre), 404 introuvable ou hors perimetre, 409 conflit d'etat, 413 fichier trop gros, 422 donnees invalides, 429 plus de 300 requetes par minute, 503 service surcharge : attendre le delai de l'en-tete `Retry-After` (secondes) puis reessayer ; avant de rejouer une ecriture sans `id_externe` (statut, commentaire), relire l'etat : elle a pu aboutir.
- Tickets de securite (`niveau_securite` signale ou incident) : texte masque en lecture, ecritures refusees (403) ; les laisser a l'interface informatique.
- Jeton assistant (`GET /v1/me` : `usage` assistant) : chaque requete porte aussi `X-Kikan-Delegation: kdg_...`, delegation emise par Kikan quand la personne connectee confie la conversation (30 min au plus, fin a sa deconnexion) ; sans elle, 401. Droits et perimetre = ceux du jeton ET de cette personne. Ses `id_externe` lui sont propres (ceux d'un collegue ou d'un autre systeme n'y existent pas : retrouver la fiche par matricule, e-mail ou numero de serie). Demande de poste : faite pour cette personne, relue seulement par elle, 10 en attente au plus (429).
- Confirmation humaine (jeton assistant) : aucune ecriture directe (403 `confirmation_requise`), ni lot, ni ticket. `PUT /v1/users/{id_externe}`, `PATCH /v1/users/{id_externe}`, `PUT /v1/assets/{id_externe}`, `POST /v1/arrivees`, `POST /v1/besoins`, `POST /v1/besoins/{id}/statut`, `POST /v1/users/{id_externe}/depart`, `POST /v1/users/{id_externe}/depart/cloture`, `POST /v1/remises` ou `POST /v1/remises/{id}/non-restitution` avec `?dry_run=true` renvoie `confirmation` (`id`, `empreinte`, `expire_le` 5 min, `recapitulatif`) ; dire a la personne de valider la carte dans Kikan, puis relire `GET /v1/confirmations/{id}` : `validee` (avec `reference`), `refusee`, `expiree` ou `annulee` (`motif`). Corriger = simuler a nouveau (l'ancienne est annulee). Un jeton ne valide jamais ; reprise = relire le statut, jamais reecrire. Le contenu est normalise avant le recapitulatif (espaces reduits, graphie du referentiel) ; caractere invisible ou de controle = `refuse`. Fiche existante retrouvee : operation `users.lier` (seuls ses champs vides sont completes, une valeur deja renseignee n'est jamais ecrasee) ou `assets.lier` (materiel lie sans modification) ; la carte montre ce qui sera reellement ecrit. 20 confirmations en attente au plus par personne (429).
- Hors API, jamais par machine : authentification humaine, signature du salarie, portail salarie, creation de jeton (docs/api/couverture-v1.yml, statut exclusion).

## Objets

Entrees (* = requis, =valeur par defaut) :
- ArriveeIn : id_externe*:str, nom*:str, prenom*:str, date_arrivee*:date, matricule:str?, email:str?, service:str?, entite_code:str?, code_poste:str?, acronyme:str?, homonyme:creer?, besoins:[BesoinSouhaiteIn]
- AssetBatch : items*:[AssetIn]
- AssetIn : id_externe*:str, type*:str, marque:str?, modele:str?, numero_serie:str?, identifiant_interne:str?, date_achat:date?, fin_garantie:date?, echeance_renouvellement:date?, entite_code:str?, notes:str?
- AssetPut : id_externe:str?, type*:str, marque:str?, modele:str?, numero_serie:str?, identifiant_interne:str?, date_achat:date?, fin_garantie:date?, echeance_renouvellement:date?, entite_code:str?, notes:str?
- BesoinCreationIn : id_externe*:str, salarie_id_externe*:str, categorie*:str, gamme:str?, quantite:int=1, commentaire:str?, date_souhaitee:date?
- BesoinSouhaiteIn : categorie*:str, gamme:str?, quantite:int=1, commentaire:str?, date_souhaitee:date?
- CorrectionIn : nom:str?, prenom:str?, matricule:str?, email:str?, service:str?, entite_code:str?, code_poste:str?, date_arrivee:date?, acronyme:str?, statut:prevu|actif?
- DemandePosteIn : libelle*:str, motif:str?
- DepartIn : date_sortie*:date
- NonRestitutionIn : materiel_ids*:[int], motif*:perte|vol|refus_de_restituer|salarie_injoignable|autre
- RemiseIn : id_externe*:str, salarie_id_externe*:str, materiel_ids*:[int], besoin_ids:[int]
- StatutBesoinIn : statut*:demande|en_preparation|satisfait|annule
- TicketCommentIn : contenu*:str, interne:bool, auteur_type:demandeur|it="demandeur"
- TicketPut : nature_code*:str, titre*:str, description:str?, criticite:str="moyenne", canal:str="api", signaler_securite:bool, demandeur_email:str?, demandeur_matricule:str?, demandeur_id_externe:str?, asset_id_externe:str?, asset_identifiant:str?, materiel_hors_affectation:bool, entite_code:str?
- TicketStatutIn : statut*:str
- UserBatch : items*:[UserIn]
- UserIn : id_externe*:str, matricule:str?, nom:str?, prenom:str?, email:str?, service:str?, date_arrivee:date?, entite_code:str?, code_poste:str?, homonyme:str?
- UserPut : id_externe:str?, matricule:str?, nom:str?, prenom:str?, email:str?, service:str?, date_arrivee:date?, entite_code:str?, code_poste:str?, homonyme:str?

Sorties (tous les champs sont presents ; ? = peut etre null) :
- ArriveeOut : simulation:bool, resultat:cree|inchange, id:int?, id_externe:str, statut:str, besoins:[int], champs_ignores:[str]?, confirmation:ConfirmationProposeeOut?
- AssetOut : id:int, id_externe:str?, type:str?, marque:str?, modele:str?, numero_serie:str?, identifiant_interne:str?, statut:str, entite_code:str?
- BesoinCreeOut : simulation:bool, resultat:cree|inchange, id:int?, id_externe:str, statut:demande|en_preparation|satisfait|annule, date_souhaitee:date?, confirmation:ConfirmationProposeeOut?
- BesoinOut : id:int, id_externe:str?, salarie_id_externe:str?, entite_code:str?, categorie:str, gamme:str?, quantite:int, commentaire:str?, date_souhaitee:date?, statut:demande|en_preparation|satisfait|annule, cree_le:date-time, maj_le:date-time
- BesoinParcoursOut : id:int, categorie:str, gamme:str?, quantite:int, statut:demande|en_preparation|satisfait|annule
- ChampRecapitulatif : champ:str, libelle:str, valeur:str?
- ClotureOut : simulation:bool, resultat:modifie, id_externe:str, statut:sorti, statut_precedent:en_depart, date_sortie:date?, confirmation:ConfirmationProposeeOut?
- CommentaireCreeOut : id:int, interne:bool, cree_le:date-time
- CommentaireOut : id:int, interne:bool, contenu:str, cree_le:date-time
- ConfirmationProposeeOut : id:str, statut:en_attente, operation:str, empreinte:str, expire_le:date-time, recapitulatif:[ChampRecapitulatif]
- ConfirmationStatutOut : id:str, operation:str, statut:en_attente|validee|refusee|expiree|annulee, motif:str?, expire_le:date-time, resultat:cree|modifie|lie?, reference:str?
- CorrectionOut : simulation:bool, resultat:modifie|inchange, id:int, id_externe:str, champs:[str], champs_ignores:[str]?, confirmation:ConfirmationProposeeOut?
- DemandePosteDetailOut : id:int, libelle_propose:str, statut:en_attente|acceptee|refusee, cree_le:date-time, traite_le:date-time?, code_poste:str?, commentaire:str?
- DemandePosteOut : id:int, statut:en_attente
- DepartOut : simulation:bool, resultat:modifie|inchange, id_externe:str, statut:en_depart, statut_precedent:str, date_sortie:date, nb_materiels_detenus:int, confirmation:ConfirmationProposeeOut?
- ElementReferentiel : code:str, libelle:str, alias:[str], gammes:[str]
- EtapeDepartOut : cle:depart|materiel|restitution|acces|sorti, titre:str, qui:str, etat:fait|courante|a_venir|sans_objet, detail:str, retard_jours:int?
- EtapeParcoursOut : cle:fiche|besoins|preparation|remise|acces, titre:str, qui:str, etat:fait|en_cours|a_faire, detail:str
- JournalParcoursOut : quand:str, texte:str
- LotOut : simulation:bool, resume:{str:int}, resultats:[ResultatElement]
- MaterielDetenuOut : id:int, id_externe:str?, type:str?, marque:str?, modele:str?, numero_serie:str?, identifiant_interne:str?
- MaterielRemiseOut : id:int, id_externe:str?, type:str?, marque:str?, modele:str?, numero_serie:str?, identifiant_interne:str?, etat:detenu|rendu|non_restitue
- MeOut : nom:str, source:str, droits:[str], expire_le:date, perimetre:global|[str], api_version:str, usage:outil|assistant
- NatureOut : code:str, libelle:str, signale_securite:bool
- NonRestitutionOut : simulation:bool, resultat:modifie, id:int, materiel_ids:[int], statut_salarie_precedent:en_depart, statut_salarie:en_depart|sorti, cloture_du_depart:bool, confirmation:ConfirmationProposeeOut?
- ParcoursArriveeOut : id_externe:str, statut:str, date_arrivee:date?, etapes:[EtapeParcoursOut], etape_courante:str?, prochaine_action:ProchaineActionOut?, besoins:[BesoinParcoursOut], journal:[JournalParcoursOut]
- ParcoursDepartOut : id_externe:str, statut:str, date_sortie:date?, etapes:[EtapeDepartOut], etape_courante:str?, prochaine_action:ProchaineActionOut?, nb_materiels_detenus:int, acces_restants:int, reserves:[str], journal:[JournalParcoursOut]
- PieceJointeOut : id:int, nom:str, mime_type:str, taille:int, cree_le:date-time
- ProchaineActionOut : etape:str, qui:rh|informatique|rh_ou_informatique, texte:str
- ReferentielOut : type:str, version:str, elements:[ElementReferentiel]
- RemiseCreeeOut : simulation:bool, resultat:cree|inchange, id:int?, id_externe:str, signee:False, materiel_ids:[int], besoins_soldes:[int], charte_jointe:bool, confirmation:ConfirmationProposeeOut?
- RemiseOut : id:int, id_externe:str?, salarie_id_externe:str?, entite_code:str?, type:remise|echange, statut:en_cours|restitue, signee:bool, date_remise:date-time, date_signature:date-time?, date_restitution:date-time?, charte_jointe:bool, materiels:[MaterielRemiseOut], besoins_soldes:[int], documents:[remise|restitution|echange]
- ResultatElement : id_externe:str?, resultat:cree|modifie|inchange|lie|conflit|refuse, id:int?, message:str?, champs_ignores:[str]?, confirmation:ConfirmationProposeeOut?
- StatutBesoinOut : simulation:bool, resultat:modifie, id:int, statut:demande|en_preparation|satisfait|annule, statut_precedent:demande|en_preparation|satisfait|annule, confirmation:ConfirmationProposeeOut?
- TicketDetailOut : id:int, reference:str, id_externe:str?, entite_code:str?, nature_code:str, criticite:str, statut:str, canal:str, demandeur_verifie:bool, niveau_securite:str, texte_masque:bool, titre:str?, description:str?, cree_le:date-time, resolu_le:date-time?, ferme_le:date-time?, maj_le:date-time, maj_publique_le:date-time?, commentaires:[CommentaireOut]
- TicketEcritureOut : simulation:bool, resultat:cree|modifie|inchange, id:int?, reference:str?, id_externe:str, canal:str, demandeur_verifie:bool
- TicketOut : id:int, reference:str, id_externe:str?, entite_code:str?, nature_code:str, criticite:str, statut:str, canal:str, demandeur_verifie:bool, niveau_securite:str, texte_masque:bool, titre:str?, description:str?, cree_le:date-time, resolu_le:date-time?, ferme_le:date-time?, maj_le:date-time, maj_publique_le:date-time?
- UserDetailOut : id:int, id_externe:str?, matricule:str?, nom:str, prenom:str, email:str?, service:str?, statut:str, entite_code:str?, code_poste:str?, date_arrivee:date?, date_sortie:date?, acronyme:str?
- UserOut : id:int, id_externe:str?, matricule:str?, nom:str, prenom:str, email:str?, service:str?, statut:str, entite_code:str?, code_poste:str?

## Routes

METHODE chemin | droit | entree | sortie | erreurs : role

- POST /v1/arrivees | arrivees_ecriture | ?dry_run:bool=false ArriveeIn | 200 ArriveeOut | 401 403 409 422 429 503 : Declarer une arrivee : fiche du salarie et besoins de materiel, en une seule operation. Idempotent par id_externe : renvoyer la meme arrivee repond inchange sans rien ecrire. Une personne deja connue n'est jamais liee ici (matricule ou e-mail pris : 409 ; meme nom et prenom dans le perimetre : 409 sauf homonyme = creer). Jeton assistant : ?dry_run=true seulement, puis confirmation.
- GET /v1/assets | assets_lecture | ?limit:int=100 (1-500) ?offset:int=0 | 200 [AssetOut] | 401 403 422 429 503 : Lister le materiel du perimetre (pagine)
- POST /v1/assets/_batch | assets_ecriture | ?dry_run:bool=false AssetBatch | 200 LotOut | 401 403 422 429 503 : Creer ou mettre a jour du materiel par lot (100 au plus, idempotent par id_externe)
- PUT /v1/assets/{id_externe} | assets_ecriture | ?dry_run:bool=false AssetPut | 200 ResultatElement | 401 403 422 429 503 : Creer ou mettre a jour un materiel (idempotent par id_externe)
- GET /v1/besoins | besoins_lecture | ?limit:int=100 (1-500) ?offset:int=0 ?statut:demande|en_preparation|satisfait|annule|ouverts? ?salarie_id_externe:str? | 200 [BesoinOut] | 401 403 404 422 429 503 : Lister les besoins de materiel du perimetre (pagine, filtres). statut : demande, en_preparation, satisfait, annule, ou ouverts (demande et en_preparation). salarie_id_externe : besoins d'un seul salarie (404 s'il est inconnu ou hors perimetre). Ordre : identifiant croissant.
- POST /v1/besoins | besoins_ecriture | ?dry_run:bool=false BesoinCreationIn | 200 BesoinCreeOut | 401 403 404 409 422 429 503 : Declarer un besoin de materiel pour un salarie du perimetre. Idempotent par id_externe du besoin : le renvoyer repond inchange sans rien ecrire. Le besoin est cree en demande ; une arrivee avec ses besoins passe par POST /v1/arrivees. Jeton assistant : ?dry_run=true seulement, puis confirmation.
- POST /v1/besoins/{besoin_id}/statut | besoins_statut | ?dry_run:bool=false StatutBesoinIn | 200 StatutBesoinOut | 401 403 404 409 422 429 503 : Changer le statut d'un besoin de materiel. Jeton outil : demande <-> en_preparation, ou annule. Jeton assistant : regles du role de la personne (rh : annuler un besoin encore en demande seulement). satisfait ne resulte que d'une remise (409). Jeton assistant : ?dry_run=true seulement, puis confirmation.
- GET /v1/confirmations/{confirmation_id} | tout jeton | - | 200 ConfirmationStatutOut | 401 404 422 429 503 : Statut d'une confirmation proposee par ce jeton assistant dans cette conversation (relire apres le clic). Jeton assistant et meme delegation que la simulation. Ne revele jamais qui a clique ni le contenu ; une reprise apres coupure relit ce statut (meme reference), jamais de seconde ecriture.
- GET /v1/me | tout jeton | - | 200 MeOut | 401 422 429 503 : Identite, droits et perimetre du jeton
- POST /v1/referentiels/postes/demandes | postes_demande | DemandePosteIn | 202 DemandePosteOut | 401 403 409 422 429 503 : Demander l'ajout d'un poste absent du referentiel (la liste ne change qu'apres validation par l'informatique)
- GET /v1/referentiels/postes/demandes/{demande_id} | postes_demande | - | 200 DemandePosteDetailOut | 401 403 404 422 429 503 : Statut d'une demande d'ajout de poste faite par ce jeton (un jeton n'est pas prevenu : il relit). Jeton assistant : seulement les demandes faites pour la personne qui a delegue la conversation.
- GET /v1/referentiels/{type} | referentiels_lecture | - | 200 ReferentielOut | 304 401 403 404 422 429 503 : Valeurs autorisees d'un referentiel (actives seulement), a lire avant d'ecrire. Envoyer l'ETag recu dans If-None-Match : 304 sans corps tant que la liste n'a pas change.
- GET /v1/remises | remises_lecture | ?limit:int=100 (1-500) ?offset:int=0 ?salarie_id_externe:str? ?materiel_id:int? ?statut:en_cours|restitue? | 200 [RemiseOut] | 401 403 404 422 429 503 : Lister les remises de materiel du perimetre (pagine, filtres). salarie_id_externe : remises d'un seul salarie (404 s'il est inconnu ou hors perimetre) ; materiel_id : remises qui portent ce materiel (son detenteur : etat detenu) ; statut : en_cours ou restitue. Ordre : identifiant croissant.
- POST /v1/remises | remises_ecriture | ?dry_run:bool=false RemiseIn | 200 RemiseCreeeOut | 401 403 404 409 422 429 503 : Creer une remise de materiel a signer (la signature du salarie se fait dans Kikan). Le materiel passe affecte, les besoins designes sont soldes, la charte de l'entite est jointe. Idempotent par id_externe. Reserve a l'informatique : jeton assistant (?dry_run=true puis confirmation par la personne) ; un jeton outil recoit 403.
- GET /v1/remises/{remise_id} | remises_lecture | - | 200 RemiseOut | 401 403 404 422 429 503 : Lire une remise de materiel
- GET /v1/remises/{remise_id}/document | documents_lecture | ?type:remise|restitution|echange="remise" | 200 ? | 401 403 404 422 429 500 503 : PDF scelle d'une remise, de sa restitution ou d'un echange (signe par le salarie dans Kikan). type : remise (par defaut), restitution ou echange (voir documents de la remise). Document signe : droit documents_lecture, distinct de la lecture des remises. Chaque lecture est tracee.
- POST /v1/remises/{remise_id}/non-restitution | remises_ecriture | ?dry_run:bool=false NonRestitutionIn | 200 NonRestitutionOut | 401 403 404 409 422 429 503 : Constater la non-restitution de materiel d'une remise (perte, vol, refus...) : definitif. Salarie en depart seulement. Le materiel passe non_restitue ; s'il ne detient plus rien, son depart se cloture (sorti, acces coupe). Reserve a l'informatique : jeton assistant (?dry_run=true puis confirmation par la personne) ; un jeton outil recoit 403.
- GET /v1/tickets | tickets_lecture | ?statut:str? ?nature:str? ?criticite:str? ?modifie_depuis:date-time? ?limit:int=100 (1-500) ?offset:int=0 | 200 [TicketOut] | 401 403 422 429 503 : Lister les tickets du perimetre (pagine, filtres)
- GET /v1/tickets/natures | tickets_lecture | - | 200 [NatureOut] | 401 403 422 429 503 : Natures de ticket actives
- PUT /v1/tickets/{id_externe} | tickets_ecriture | ?dry_run:bool=false TicketPut | 200 TicketEcritureOut | 401 403 404 409 422 429 503 : Creer un ticket ou modifier sa nature, sa criticite ou son materiel (idempotent par id_externe). Un ticket existant ferme, annule ou de securite (signale, incident) n'est pas modifie : resultat inchange.
- GET /v1/tickets/{reference} | tickets_lecture | - | 200 TicketDetailOut | 401 403 404 422 429 503 : Lire un ticket et ses commentaires
- POST /v1/tickets/{reference}/commentaires | tickets_ecriture | TicketCommentIn | 201 CommentaireCreeOut | 401 403 404 409 422 429 503 : Ajouter un commentaire (interne : droit tickets_interne en plus)
- GET /v1/tickets/{reference}/pieces-jointes | tickets_lecture | - | 200 [PieceJointeOut] | 401 403 404 422 429 503 : Lister les pieces jointes d'un ticket (liste vide pour un ticket de securite)
- POST /v1/tickets/{reference}/pieces-jointes | tickets_ecriture | multipart file*:fichier | 201 PieceJointeOut | 401 403 404 409 413 422 429 503 : Joindre un fichier a un ticket
- POST /v1/tickets/{reference}/statut | tickets_ecriture | TicketStatutIn | 200 TicketOut | 401 403 404 409 422 429 503 : Changer le statut d'un ticket
- GET /v1/users | users_lecture | ?limit:int=100 (1-500) ?offset:int=0 ?recherche:str? | 200 [UserOut] | 401 403 422 429 503 : Lister ou rechercher les salaries du perimetre (pagine). recherche : nom, prenom, nom complet, matricule ou e-mail, sans accents ni casse ; plusieurs resultats = homonymes, a departager par matricule, e-mail ou entite_code.
- POST /v1/users/_batch | users_ecriture | ?dry_run:bool=false UserBatch | 200 LotOut | 401 403 422 429 503 : Creer ou mettre a jour des salaries par lot (100 au plus, idempotent par id_externe)
- GET /v1/users/{id_externe} | users_lecture | - | 200 UserDetailOut | 401 403 404 422 429 503 : Lire un salarie par son id_externe
- PATCH /v1/users/{id_externe} | users_correction | ?dry_run:bool=false CorrectionIn | 200 CorrectionOut | 401 403 404 409 422 429 503 : Corriger une fiche salarie : chaque champ envoye remplace sa valeur, un champ absent n'est pas touche. PUT /v1/users/{id_externe} ne fait que completer les champs vides ; PATCH remplace (null efface un champ facultatif). Statut seulement entre prevu et actif. Jeton assistant : ?dry_run=true seulement, puis confirmation.
- PUT /v1/users/{id_externe} | users_ecriture | ?dry_run:bool=false UserPut | 200 ResultatElement | 401 403 422 429 503 : Creer ou mettre a jour un salarie (idempotent par id_externe)
- GET /v1/users/{id_externe}/arrivee | users_lecture | - | 200 ParcoursArriveeOut | 401 403 404 422 429 503 : Parcours d'arrivee d'un salarie : etapes, prochaine action, besoins, journal
- POST /v1/users/{id_externe}/depart | depart_ecriture | ?dry_run:bool=false DepartIn | 200 DepartOut | 401 403 404 409 422 429 503 : Declarer le depart d'un salarie (ou corriger sa date de sortie). Le salarie passe en_depart. Redeclarer la meme date repond inchange ; une autre date la corrige. Salarie deja sorti : 409. Le materiel detenu est a recuperer (restitution signee dans Kikan). Jeton assistant : ?dry_run=true seulement, puis confirmation.
- POST /v1/users/{id_externe}/depart/cloture | depart_ecriture | ?dry_run:bool=false | 200 ClotureOut | 401 403 404 409 422 429 503 : Cloturer le depart d'un salarie qui ne detient plus de materiel : il passe sorti. Sans retour possible : le salarie passe sorti et son acces a Kikan est coupe. Geste humain : jeton assistant seulement (?dry_run=true puis confirmation par la personne) ; un jeton outil recoit 403. Le depart se cloture aussi tout seul a la derniere restitution signee.
- GET /v1/users/{id_externe}/materiel-detenu | assets_lecture | - | 200 [MaterielDetenuOut] | 401 403 404 422 429 503 : Materiel encore affecte a un salarie (a recuperer a son depart)
- GET /v1/users/{id_externe}/parcours-depart | users_lecture | - | 200 ParcoursDepartOut | 401 403 404 422 429 503 : Parcours de depart d'un salarie : etapes, prochaine action, materiel et acces restants, journal

## Valeurs possibles

- canal (TicketDetailOut, TicketOut) : portail, it, api, email
- criticite (TicketDetailOut, TicketOut) : faible, moyenne, haute, critique
- niveau_securite (TicketDetailOut, TicketOut) : aucun, signale, incident, sans_suite
- operation (ConfirmationProposeeOut, ConfirmationStatutOut) : users.creer, users.completer, users.lier, assets.creer, assets.modifier, assets.lier, arrivees.creer, corrections.salarie, besoins.creer, statuts.besoin, departs.declarer, clotures.depart, remises.creer, non_restitutions.constater
- statut (TicketDetailOut, TicketOut) : nouveau, en_cours, en_attente, resolu, ferme, annule
- statut (ParcoursArriveeOut, ParcoursDepartOut, UserDetailOut, UserOut) : prevu, actif, en_depart, sorti
- statut (AssetOut) : stock, affecte, rendu, reforme, non_restitue
- type (ReferentielOut) : services, types-materiel, categories-besoin, natures-ticket, entites, postes
