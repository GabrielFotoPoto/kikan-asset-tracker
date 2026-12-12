/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */
// Domaine "erreurs" : cles "erreurs.*" seulement (socle L14 + codes des lots L15 a L17).
export default {
  // Messages client (api.js)
  "erreurs.api.erreur_http": "Erreur {status}",
  "erreurs.api.session_prolongee": "Session déjà prolongée.",
  "erreurs.api.session_expiree": "Session expirée, reconnectez-vous.",
  "erreurs.api.image_illisible": "Lecture de l'image impossible",

  // Libelles de champs (422 Pydantic et focus erreur)
  "erreurs.champ.username": "Identifiant",
  "erreurs.champ.password": "Mot de passe",
  "erreurs.champ.ancien_mot_de_passe": "Ancien mot de passe",
  "erreurs.champ.nouveau_mot_de_passe": "Nouveau mot de passe",
  "erreurs.champ.confirmation": "Confirmation du mot de passe",
  "erreurs.champ.email": "E-mail",
  "erreurs.champ.nom_affiche": "Nom de la personne",
  "erreurs.champ.matricule": "Matricule",
  "erreurs.champ.prenom": "Prénom",
  "erreurs.champ.nom": "Nom",
  "erreurs.champ.service": "Service",
  "erreurs.champ.entite": "Filiale / entité",
  "erreurs.champ.numero_serie": "N° de série",
  "erreurs.champ.identifiant_interne": "Id interne",
  "erreurs.champ.type": "Type",
  "erreurs.champ.marque": "Marque",
  "erreurs.champ.modele": "Modèle",
  "erreurs.champ.titre": "Titre",
  "erreurs.champ.description": "Description",
  "erreurs.champ.criticite": "Criticité",
  "erreurs.champ.securite": "Sécurité",
  "erreurs.champ.application": "Application",
  "erreurs.champ.niveau": "Niveau / précision",
  "erreurs.champ.code": "Code",
  "erreurs.champ.libelle": "Libellé",
  "erreurs.champ.date_sortie": "Date de sortie",
  "erreurs.champ.upn": "Compte Microsoft 365",

  // Validation 422 Pydantic
  "erreurs.validation.generique": "La saisie est refusée, vérifiez les champs.",
  "erreurs.validation.champ_phrase": "{champ} : {phrase}",
  "erreurs.validation.obligatoire": "champ obligatoire.",
  "erreurs.validation.trop_court": "est trop court.",
  "erreurs.validation.trop_court_n": "doit contenir au moins {n} caractères.",
  "erreurs.validation.trop_long": "est trop long.",
  "erreurs.validation.trop_long_n": "doit contenir au plus {n} caractères.",
  "erreurs.validation.format_invalide": "n'est pas au format attendu.",
  "erreurs.validation.entier": "doit être un nombre entier.",
  "erreurs.validation.superieur_egal": "doit être supérieur ou égal à un nombre.",
  "erreurs.validation.superieur_egal_n": "doit être supérieur ou égal à {n}.",
  "erreurs.validation.superieur": "doit être supérieur à un nombre.",
  "erreurs.validation.superieur_n": "doit être supérieur à {n}.",
  "erreurs.validation.inferieur_egal": "doit être inférieur ou égal à un nombre.",
  "erreurs.validation.inferieur_egal_n": "doit être inférieur ou égal à {n}.",
  "erreurs.validation.inferieur": "doit être inférieur à un nombre.",
  "erreurs.validation.inferieur_n": "doit être inférieur à {n}.",
  "erreurs.validation.booleen": "doit être vrai ou faux.",
  "erreurs.validation.valeur_non_autorisee": "n'est pas une valeur autorisée.",

  // Codes d'erreur serveur (socle commun L14)
  "erreurs.code.introuvable": "Ressource introuvable",
  "erreurs.code.authentification_requise": "Authentification requise",
  "erreurs.code.droits_insuffisants": "Droits insuffisants",
  "erreurs.code.service_surcharge": "Service momentanément surchargé : réessayez dans quelques secondes",
  "erreurs.code.service_sature": "Service momentanément saturé, réessayez dans un instant.",
  "erreurs.code.valeur_deja_utilisee": "Cette valeur est déjà utilisée (un autre enregistrement vient de la prendre)",

  // Codes d'erreur serveur - Lot L16 (materiel, personnes, postes)
  // Remises, echanges et signatures (assignments.py)
  "erreurs.code.affectation_introuvable": "Affectation introuvable",
  "erreurs.code.materiel_sans_detenteur": "Ce matériel n'est détenu par aucun salarié",
  "erreurs.code.document_scelle_introuvable": "Document scellé introuvable",
  "erreurs.code.remise_salarie_sorti": "Ce salarié est sorti : aucun matériel ne peut lui être remis",
  "erreurs.code.remise_actif_requis": "Au moins un actif est requis",
  "erreurs.code.besoin_inconnu_ou_autre_salarie": "Besoin inconnu ou d'un autre salarié",
  "erreurs.code.charte_inconnue_ou_archivee": "Charte inconnue ou archivée",
  "erreurs.code.aucune_charte_applicable": "Aucune charte ne s'applique à ce salarié",
  "erreurs.code.echange_salarie_non_actif": "L'échange concerne un salarié en poste (statut actif)",
  "erreurs.code.echange_meme_materiel": "Un même matériel ne peut pas être remis et restitué dans le même échange",
  "erreurs.code.echange_devenirs_contradictoires": "Deux devenirs différents ont été indiqués pour le même matériel",
  "erreurs.code.remise_acces_modifies": "Les accès applicatifs ont changé depuis l'affichage : rechargez l'écran avant de signer",
  "erreurs.code.remise_deja_signee": "Cette remise est déjà signée",
  "erreurs.code.remise_non_signable_materiel_modifie": "Cette remise ne peut plus être signée : tout ou partie du matériel a déjà été restitué ou modifié",
  "erreurs.code.document_integrite_non_verifiee": "Intégrité du document non vérifiée (empreinte différente)",
  "erreurs.code.actif_deja_affecte": "Ce matériel est déjà affecté",
  "erreurs.code.actif_reforme_remise_impossible": "Ce matériel est réformé : il ne peut pas être remis",
  "erreurs.code.materiel_non_restitue_remise_impossible": "Ce matériel est non restitué : il ne peut pas être remis",
  "erreurs.code.materiel_non_detenu_par_salarie": "Ce matériel n'est pas détenu par ce salarié",
  "erreurs.code.besoin_deja_clos": "Ce besoin est déjà clos",
  "erreurs.code.signature_format_png_attendu": "Format attendu : PNG",
  "erreurs.code.signature_manquante": "Signature manquante",
  "erreurs.code.signature_image_trop_volumineuse": "Image de signature trop volumineuse",
  "erreurs.code.signature_image_illisible": "Image de signature illisible",
  "erreurs.code.signature_dimensions_trop_grandes": "Dimensions de la signature trop grandes",
  "erreurs.code.signature_dimensions_trop_petites": "Dimensions de la signature trop petites",
  "erreurs.code.signature_vide_ou_trop_courte": "Signature vide ou trop courte",
  "erreurs.code.signature_acceptation_requise": "L'acceptation du document est requise",
  "erreurs.code.signature_manuscrite_obligatoire": "La signature manuscrite est obligatoire",

  // Parc materiel et duplication (assets.py)
  "erreurs.code.actif_introuvable": "Actif introuvable",
  "erreurs.code.entite_hors_perimetre": "Entité hors de votre périmètre",
  "erreurs.code.entite_perimetre_requise": "Une entité de votre périmètre est requise",
  "erreurs.code.entite_inconnue": "Entité inconnue",
  "erreurs.code.materiel_statut_parcours_dedies": "Le statut affecté, rendu ou non restitué s'obtient par les parcours dédiés",
  "erreurs.code.materiel_affecte_liberation_par_restitution": "Cet actif est affecté : il se libère par la restitution du salarié",
  "erreurs.code.materiel_non_restitue_statut_fige": "Cet actif est non restitué : son statut ne peut pas être modifié manuellement",
  "erreurs.code.materiel_type_manquant": "Champs obligatoires manquants : type",
  "erreurs.code.materiel_identifiant_manquant": "Champs obligatoires manquants : numéro de série ou identifiant interne",
  "erreurs.code.materiel_type_et_identifiant_manquants": "Champs obligatoires manquants : type ; numéro de série ou identifiant interne",
  "erreurs.code.duplication_source_sans_type": "Ce matériel n'a pas de type : complétez-le avant de le dupliquer.",
  "erreurs.code.duplication_valeur_prise": "Une valeur vient d'être utilisée par une autre saisie : relancez la duplication.",

  // Postes et demandes d'ajout de poste (postes.py)
  "erreurs.code.poste_introuvable": "Poste introuvable",
  "erreurs.code.demande_introuvable": "Demande introuvable",
  "erreurs.code.postes_refus_inattendu": "Refus inattendu : consultez le journal du serveur",
  "erreurs.code.poste_libelle_texte_attendu": "Libellé : texte attendu",
  "erreurs.code.poste_libelle_caracteres_controle": "Libellé : caractères de contrôle refusés",
  "erreurs.code.poste_libelle_obligatoire": "Libellé : obligatoire",
  "erreurs.code.poste_libelle_trop_long": "Libellé : 100 caractères maximum",
  "erreurs.code.poste_code_texte_attendu": "Code : texte attendu",
  "erreurs.code.poste_code_caracteres_controle": "Code : caractères de contrôle refusés",
  "erreurs.code.poste_code_obligatoire": "Code : obligatoire",
  "erreurs.code.poste_code_trop_long": "Code : 30 caractères maximum",
  "erreurs.code.poste_code_format_invalide": "Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus",
  "erreurs.code.poste_code_non_proposable": "Code impossible à proposer depuis ce libellé : saisissez-le",
  "erreurs.code.poste_alias_liste_attendue": "Alias : liste attendue",
  "erreurs.code.poste_alias_texte_attendu": "Alias : texte attendu",
  "erreurs.code.poste_alias_caracteres_controle": "Alias : caractères de contrôle refusés",
  "erreurs.code.poste_alias_obligatoire": "Alias : obligatoire",
  "erreurs.code.poste_alias_trop_long": "Alias : 50 caractères maximum",
  "erreurs.code.poste_alias_trop_nombreux": "Alias : 20 au plus",
  "erreurs.code.poste_motif_texte_attendu": "Motif : texte attendu",
  "erreurs.code.poste_motif_caracteres_controle": "Motif : caractères de contrôle refusés",
  "erreurs.code.poste_motif_trop_long": "Motif : 200 caractères maximum",
  "erreurs.code.poste_commentaire_texte_attendu": "Commentaire : texte attendu",
  "erreurs.code.poste_commentaire_caracteres_controle": "Commentaire : caractères de contrôle refusés",
  "erreurs.code.poste_commentaire_trop_long": "Commentaire : 200 caractères maximum",
  "erreurs.code.poste_code_identique": "Le nouveau code est identique au code actuel",
  "erreurs.code.poste_changement_code_confirmation_requise": "Confirmation requise : indiquez le nombre de salariés annoncé par l'aperçu",
  "erreurs.code.poste_inconnu_ou_desactive": "Poste inconnu ou désactivé : choisissez un poste de la liste (Paramétrage > Postes)",
  "erreurs.code.poste_trop_de_demandes": "Trop de demandes en attente : attendez leur traitement avant d'en faire une autre",
  "erreurs.code.poste_demande_deja_en_attente": "Une demande est déjà en attente pour ce libellé",
  "erreurs.code.poste_demande_deja_traitee": "Demande déjà traitée",
  "erreurs.code.poste_code_deja_utilise": "Ce code est déjà utilisé par un autre poste",
  "erreurs.code.poste_nom_deja_porte": "Ce libellé ou cet alias est déjà porté par un autre poste actif",
  "erreurs.code.poste_salaries_modifies": "Le nombre de salariés concernés a changé : confirmez de nouveau",
  "erreurs.code.poste_existe_deja": "Ce poste existe déjà",
  "erreurs.code.postes_import_source_requise": "Transmettre le fichier (fichier) ou son texte (contenu), l'un des deux",
  "erreurs.code.postes_import_fichier_modifie": "Le fichier a changé depuis la simulation : simulez de nouveau",
  "erreurs.code.postes_import_base64_invalide": "Fichier mal transmis (base64 invalide)",
  "erreurs.code.postes_import_octets_trop_gros": "Fichier trop gros : 400000 octets au plus",
  "erreurs.code.fichier_vide": "Fichier vide",
  "erreurs.code.postes_import_caracteres_trop_gros": "Fichier trop gros : 200000 caractères au plus",
  "erreurs.code.postes_import_entete_invalide": "En-tête attendue : code;libelle;alias",
  "erreurs.code.postes_import_trop_de_lignes": "Trop de lignes : 1000 au plus",
  "erreurs.code.postes_import_fichier_illisible": "Fichier illisible : enregistrez-le au format CSV UTF-8",

  // Besoins materiels (besoins.py)
  "erreurs.code.besoin_introuvable": "Besoin introuvable",
  "erreurs.code.besoin_statut_inconnu": "Statut inconnu",
  "erreurs.code.besoin_non_modifiable": "Ce besoin n'est plus modifiable",
  "erreurs.code.besoin_pris_en_charge": "Ce besoin est pris en charge par l'informatique : il n'est plus modifiable par les RH",
  "erreurs.code.besoin_clos": "Ce besoin est clos",
  "erreurs.code.besoin_deja_ce_statut": "Le besoin a déjà ce statut",
  "erreurs.code.besoin_satisfait_par_remise": "Le statut satisfait ne résulte que d'une remise",
  "erreurs.code.besoin_categorie_inconnue": "Catégorie de besoin inconnue : choisissez une catégorie de la liste",
  "erreurs.code.besoin_gamme_inconnue": "Gamme inconnue pour cette catégorie : choisissez une gamme de la liste",

  // Catalogue d'applications (applications.py)
  "erreurs.code.application_introuvable": "Application introuvable",
  "erreurs.code.nom_obligatoire": "Le nom est obligatoire",
  "erreurs.code.application_deja_presente": "Cette application existe déjà",

  // Entites (entites.py)
  "erreurs.code.entite_introuvable": "Entité introuvable",
  "erreurs.code.entite_code_et_nom_obligatoires": "Le code et le nom sont obligatoires",
  "erreurs.code.entite_propre_parent": "Une entité ne peut pas être son propre parent",
  "erreurs.code.entite_boucle_hierarchie": "Cette parente créerait une boucle dans la hiérarchie des entités",
  "erreurs.code.entite_parente_inconnue": "Entité parente inconnue",

  // Previsions de renouvellement (previsions.py)
  "erreurs.code.date_debut_apres_fin": "La date de début est postérieure à la date de fin",
  "erreurs.code.previsions_periode_trop_longue": "La période ne peut pas dépasser 60 mois",

  // Departs et restitutions (lifecycle.py)
  "erreurs.code.utilisateur_introuvable": "Utilisateur introuvable",
  "erreurs.code.restitution_aucun_materiel": "Aucun matériel à restituer pour ce salarié",
  "erreurs.code.depart_salarie_deja_sorti": "Ce salarié est déjà sorti : son départ ne peut pas être redéclaré",
  "erreurs.code.depart_cloture_salarie_non_en_depart": "Le salarié doit être en cours de départ pour être clôturé",
  "erreurs.code.depart_salarie_non_en_depart": "Le salarié doit être en cours de départ",
  "erreurs.code.non_restitution_motif_invalide": "Motif invalide : doit être parmi perte, vol, destruction, litige, autre",
  "erreurs.code.materiel_non_detenu_ou_deja_traite": "Matériel non détenu par ce salarié ou déjà traité",
  "erreurs.code.depart_cloture_materiel_restant": "Impossible de clôturer : du matériel est encore affecté à ce salarié",

  // Portail salarie et comptes demandeurs (portail.py)
  "erreurs.code.salarie_introuvable": "Salarié introuvable",
  "erreurs.code.portail_creation_locale_desactivee_sso": "Création de compte demandeur local désactivée : le SSO est actif en mode secours",
  "erreurs.code.portail_salarie_non_actif": "Le salarié n'est pas actif",
  "erreurs.code.portail_salarie_deja_compte": "Ce salarié possède déjà un compte",
  "erreurs.code.portail_email_ou_matricule_requis": "Le salarié doit avoir une adresse e-mail ou un matricule",
  "erreurs.code.portail_identifiant_deja_utilise": "Cet identifiant de connexion est déjà utilisé par un autre compte",
  "erreurs.code.portail_mode_provisionnement_invalide": "Mode de provisionnement invalide (mot_de_passe ou lien)",
  "erreurs.code.portail_envoi_lien_impossible": "Envoi du lien impossible : vérifiez l'e-mail du salarié, le SMTP et KIKAN_PUBLIC_URL",

  // Regles communes d'unicite et de suppression protegee (rules.py)
  "erreurs.code.numero_serie_deja_utilise": "Ce numéro de série est déjà utilisé",
  "erreurs.code.identifiant_interne_deja_utilise": "Cet identifiant interne est déjà utilisé",
  "erreurs.code.code_entite_deja_utilise": "Ce code d'entité est déjà utilisé",
  "erreurs.code.matricule_deja_utilise": "Ce matricule est déjà utilisé",
  "erreurs.code.email_deja_utilise": "Cette adresse e-mail est déjà utilisée",
  "erreurs.code.suppression_actif_non_restitue": "Suppression impossible : un matériel non restitué se conserve dans l'inventaire (son statut est figé).",
  "erreurs.code.suppression_actif_deja_remis": "Suppression impossible : un matériel déjà remis se conserve ; passez-le au statut réformé.",
  "erreurs.code.suppression_application_utilisee": "Suppression impossible : cette application a des accès attribués. Désactivez-la plutôt que de la supprimer.",
  "erreurs.code.suppression_entite_utilisee": "Suppression impossible : cette entité est encore rattachée à des données. Désactivez-la plutôt que de la supprimer.",
  "erreurs.code.suppression_salarie_utilise": "Suppression impossible : un salarié avec historique se conserve (statut sorti via la page Sorties) ; son effacement définitif relève de la purge RGPD.",
  "erreurs.code.suppression_element_utilise": "Suppression impossible : cet élément est encore utilisé. Désactivez-le plutôt que de le supprimer.",
};
