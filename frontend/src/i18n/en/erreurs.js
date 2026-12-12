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
// Domain "erreurs": "erreurs.*" keys only (L14 foundation + L15-L17 error codes).
export default {
  // Client messages (api.js)
  "erreurs.api.erreur_http": "Error {status}",
  "erreurs.api.session_prolongee": "Session already extended.",
  "erreurs.api.session_expiree": "Session expired, sign in again.",
  "erreurs.api.image_illisible": "Unable to read image",

  // Field labels (Pydantic 422 and error focus)
  "erreurs.champ.username": "Username",
  "erreurs.champ.password": "Password",
  "erreurs.champ.ancien_mot_de_passe": "Current password",
  "erreurs.champ.nouveau_mot_de_passe": "New password",
  "erreurs.champ.confirmation": "Password confirmation",
  "erreurs.champ.email": "Email",
  "erreurs.champ.nom_affiche": "Person's name",
  "erreurs.champ.matricule": "Employee ID",
  "erreurs.champ.prenom": "First name",
  "erreurs.champ.nom": "Last name",
  "erreurs.champ.service": "Department",
  "erreurs.champ.entite": "Subsidiary / entity",
  "erreurs.champ.numero_serie": "Serial number",
  "erreurs.champ.identifiant_interne": "Internal ID",
  "erreurs.champ.type": "Type",
  "erreurs.champ.marque": "Make",
  "erreurs.champ.modele": "Model",
  "erreurs.champ.titre": "Title",
  "erreurs.champ.description": "Description",
  "erreurs.champ.criticite": "Criticality",
  "erreurs.champ.securite": "Security",
  "erreurs.champ.application": "Application",
  "erreurs.champ.niveau": "Level / details",
  "erreurs.champ.code": "Code",
  "erreurs.champ.libelle": "Label",
  "erreurs.champ.date_sortie": "Departure date",
  "erreurs.champ.upn": "Microsoft 365 account",

  // Pydantic 422 validation
  "erreurs.validation.generique": "The input was rejected. Check the fields.",
  "erreurs.validation.champ_phrase": "{champ}: {phrase}",
  "erreurs.validation.obligatoire": "required field.",
  "erreurs.validation.trop_court": "is too short.",
  "erreurs.validation.trop_court_n": "must contain at least {n} characters.",
  "erreurs.validation.trop_long": "is too long.",
  "erreurs.validation.trop_long_n": "must contain at most {n} characters.",
  "erreurs.validation.format_invalide": "is not in the expected format.",
  "erreurs.validation.entier": "must be a whole number.",
  "erreurs.validation.superieur_egal": "must be greater than or equal to a number.",
  "erreurs.validation.superieur_egal_n": "must be greater than or equal to {n}.",
  "erreurs.validation.superieur": "must be greater than a number.",
  "erreurs.validation.superieur_n": "must be greater than {n}.",
  "erreurs.validation.inferieur_egal": "must be less than or equal to a number.",
  "erreurs.validation.inferieur_egal_n": "must be less than or equal to {n}.",
  "erreurs.validation.inferieur": "must be less than a number.",
  "erreurs.validation.inferieur_n": "must be less than {n}.",
  "erreurs.validation.booleen": "must be true or false.",
  "erreurs.validation.valeur_non_autorisee": "is not an allowed value.",

  // Server error codes (L14 common foundation)
  "erreurs.code.introuvable": "Not found",
  "erreurs.code.authentification_requise": "Authentication required",
  "erreurs.code.droits_insuffisants": "Insufficient permissions",
  "erreurs.code.service_surcharge": "Service temporarily overloaded: try again in a few seconds",
  "erreurs.code.service_sature": "Service temporarily busy, try again in a moment.",
  "erreurs.code.valeur_deja_utilisee": "This value is already in use (another record has just taken it)",

  // Server error codes - Lot L16 (equipment, people, job roles)
  // Handovers, exchanges and signatures (assignments.py)
  "erreurs.code.affectation_introuvable": "Assignment not found",
  "erreurs.code.materiel_sans_detenteur": "This equipment is not held by any employee",
  "erreurs.code.document_scelle_introuvable": "Sealed document not found",
  "erreurs.code.remise_salarie_sorti": "This employee has left: no equipment can be handed over to them",
  "erreurs.code.remise_actif_requis": "At least one piece of equipment is required",
  "erreurs.code.besoin_inconnu_ou_autre_salarie": "Unknown need or belongs to another employee",
  "erreurs.code.charte_inconnue_ou_archivee": "Unknown or archived policy",
  "erreurs.code.aucune_charte_applicable": "No policy applies to this employee",
  "erreurs.code.echange_salarie_non_actif": "Exchanges apply to active employees only",
  "erreurs.code.echange_meme_materiel": "The same equipment cannot be handed over and returned in the same exchange",
  "erreurs.code.echange_devenirs_contradictoires": "Two different outcomes were specified for the same equipment",
  "erreurs.code.remise_acces_modifies": "Application access has changed since display: reload the screen before signing",
  "erreurs.code.remise_deja_signee": "This handover is already signed",
  "erreurs.code.remise_non_signable_materiel_modifie": "This handover can no longer be signed: all or part of the equipment has already been returned or modified",
  "erreurs.code.document_integrite_non_verifiee": "Document integrity check failed (fingerprint mismatch)",
  "erreurs.code.actif_deja_affecte": "This equipment is already assigned",
  "erreurs.code.actif_reforme_remise_impossible": "This equipment is decommissioned: it cannot be handed over",
  "erreurs.code.materiel_non_restitue_remise_impossible": "This equipment was not returned: it cannot be handed over",
  "erreurs.code.materiel_non_detenu_par_salarie": "This equipment is not held by this employee",
  "erreurs.code.besoin_deja_clos": "This need is already closed",
  "erreurs.code.signature_format_png_attendu": "Expected format: PNG",
  "erreurs.code.signature_manquante": "Signature missing",
  "erreurs.code.signature_image_trop_volumineuse": "Signature image is too large",
  "erreurs.code.signature_image_illisible": "Unable to read signature image",
  "erreurs.code.signature_dimensions_trop_grandes": "Signature dimensions are too large",
  "erreurs.code.signature_dimensions_trop_petites": "Signature dimensions are too small",
  "erreurs.code.signature_vide_ou_trop_courte": "Signature is empty or too short",
  "erreurs.code.signature_acceptation_requise": "Document acceptance is required",
  "erreurs.code.signature_manuscrite_obligatoire": "Handwritten signature is required",

  // Equipment estate and duplication (assets.py)
  "erreurs.code.actif_introuvable": "Equipment not found",
  "erreurs.code.entite_hors_perimetre": "Entity outside your scope",
  "erreurs.code.entite_perimetre_requise": "An entity within your scope is required",
  "erreurs.code.entite_inconnue": "Unknown entity",
  "erreurs.code.materiel_statut_parcours_dedies": "Assigned, returned and not returned statuses are set through their dedicated workflows",
  "erreurs.code.materiel_affecte_liberation_par_restitution": "This equipment is assigned: it is released by returning it from the employee",
  "erreurs.code.materiel_non_restitue_statut_fige": "This equipment is marked as not returned: its status cannot be changed manually",
  "erreurs.code.materiel_type_manquant": "Missing required fields: type",
  "erreurs.code.materiel_identifiant_manquant": "Missing required fields: serial number or internal ID",
  "erreurs.code.materiel_type_et_identifiant_manquants": "Missing required fields: type; serial number or internal ID",
  "erreurs.code.duplication_source_sans_type": "This equipment has no type: fill it in before duplicating.",
  "erreurs.code.duplication_valeur_prise": "A value has just been used by another entry: run the duplication again.",

  // Job roles and job role requests (postes.py)
  "erreurs.code.poste_introuvable": "Job role not found",
  "erreurs.code.demande_introuvable": "Request not found",
  "erreurs.code.postes_refus_inattendu": "Unexpected rejection: check the server log",
  "erreurs.code.poste_libelle_texte_attendu": "Label: text expected",
  "erreurs.code.poste_libelle_caracteres_controle": "Label: control characters are not allowed",
  "erreurs.code.poste_libelle_obligatoire": "Label: required",
  "erreurs.code.poste_libelle_trop_long": "Label: 100 characters maximum",
  "erreurs.code.poste_code_texte_attendu": "Code: text expected",
  "erreurs.code.poste_code_caracteres_controle": "Code: control characters are not allowed",
  "erreurs.code.poste_code_obligatoire": "Code: required",
  "erreurs.code.poste_code_trop_long": "Code: 30 characters maximum",
  "erreurs.code.poste_code_format_invalide": "Invalid code: uppercase letters, digits and - only, 30 characters maximum",
  "erreurs.code.poste_code_non_proposable": "Cannot suggest a code from this label: enter one manually",
  "erreurs.code.poste_alias_liste_attendue": "Aliases: list expected",
  "erreurs.code.poste_alias_texte_attendu": "Alias: text expected",
  "erreurs.code.poste_alias_caracteres_controle": "Alias: control characters are not allowed",
  "erreurs.code.poste_alias_obligatoire": "Alias: required",
  "erreurs.code.poste_alias_trop_long": "Alias: 50 characters maximum",
  "erreurs.code.poste_alias_trop_nombreux": "Aliases: 20 maximum",
  "erreurs.code.poste_motif_texte_attendu": "Reason: text expected",
  "erreurs.code.poste_motif_caracteres_controle": "Reason: control characters are not allowed",
  "erreurs.code.poste_motif_trop_long": "Reason: 200 characters maximum",
  "erreurs.code.poste_commentaire_texte_attendu": "Comment: text expected",
  "erreurs.code.poste_commentaire_caracteres_controle": "Comment: control characters are not allowed",
  "erreurs.code.poste_commentaire_trop_long": "Comment: 200 characters maximum",
  "erreurs.code.poste_code_identique": "The new code is identical to the current code",
  "erreurs.code.poste_changement_code_confirmation_requise": "Confirmation required: enter the number of employees shown in the preview",
  "erreurs.code.poste_inconnu_ou_desactive": "Unknown or inactive job role: choose a job role from the list (Settings > Job roles)",
  "erreurs.code.poste_trop_de_demandes": "Too many pending requests: wait for them to be processed before submitting another",
  "erreurs.code.poste_demande_deja_en_attente": "A request is already pending for this label",
  "erreurs.code.poste_demande_deja_traitee": "Request already processed",
  "erreurs.code.poste_code_deja_utilise": "This code is already used by another job role",
  "erreurs.code.poste_nom_deja_porte": "This label or alias is already used by another active job role",
  "erreurs.code.poste_salaries_modifies": "The number of affected employees has changed: confirm again",
  "erreurs.code.poste_existe_deja": "This job role already exists",
  "erreurs.code.postes_import_source_requise": "Provide either the file (fichier) or its text (contenu), not both",
  "erreurs.code.postes_import_fichier_modifie": "The file has changed since simulation: run the simulation again",
  "erreurs.code.postes_import_base64_invalide": "Corrupted file upload (invalid base64)",
  "erreurs.code.postes_import_octets_trop_gros": "File too large: 400,000 bytes maximum",
  "erreurs.code.fichier_vide": "Empty file",
  "erreurs.code.postes_import_caracteres_trop_gros": "File too large: 200,000 characters maximum",
  "erreurs.code.postes_import_entete_invalide": "Expected header: code;libelle;alias",
  "erreurs.code.postes_import_trop_de_lignes": "Too many rows: 1,000 maximum",
  "erreurs.code.postes_import_fichier_illisible": "Unreadable file: save it as UTF-8 CSV",

  // Equipment needs (besoins.py)
  "erreurs.code.besoin_introuvable": "Need not found",
  "erreurs.code.besoin_statut_inconnu": "Unknown status",
  "erreurs.code.besoin_non_modifiable": "This need can no longer be edited",
  "erreurs.code.besoin_pris_en_charge": "This need is being handled by IT: it can no longer be edited by HR",
  "erreurs.code.besoin_clos": "This need is closed",
  "erreurs.code.besoin_deja_ce_statut": "This need already has this status",
  "erreurs.code.besoin_satisfait_par_remise": "Fulfilled status is only set through a handover",
  "erreurs.code.besoin_categorie_inconnue": "Unknown need category: choose a category from the list",
  "erreurs.code.besoin_gamme_inconnue": "Unknown tier for this category: choose a tier from the list",

  // Application catalogue (applications.py)
  "erreurs.code.application_introuvable": "Application not found",
  "erreurs.code.nom_obligatoire": "Name is required",
  "erreurs.code.application_deja_presente": "This application already exists",

  // Entities (entites.py)
  "erreurs.code.entite_introuvable": "Entity not found",
  "erreurs.code.entite_code_et_nom_obligatoires": "Code and name are required",
  "erreurs.code.entite_propre_parent": "An entity cannot be its own parent",
  "erreurs.code.entite_boucle_hierarchie": "This parent would create a loop in the entity hierarchy",
  "erreurs.code.entite_parente_inconnue": "Unknown parent entity",

  // Renewal forecasts (previsions.py)
  "erreurs.code.date_debut_apres_fin": "The start date is after the end date",
  "erreurs.code.previsions_periode_trop_longue": "The period cannot exceed 60 months",

  // Departures and returns (lifecycle.py)
  "erreurs.code.utilisateur_introuvable": "Employee not found",
  "erreurs.code.restitution_aucun_materiel": "No equipment to return for this employee",
  "erreurs.code.depart_salarie_deja_sorti": "This employee has already left: their departure cannot be declared again",
  "erreurs.code.depart_cloture_salarie_non_en_depart": "The employee must be leaving to close their departure",
  "erreurs.code.depart_salarie_non_en_depart": "The employee must be leaving",
  "erreurs.code.non_restitution_motif_invalide": "Invalid reason: must be one of perte, vol, destruction, litige, autre",
  "erreurs.code.materiel_non_detenu_ou_deja_traite": "Equipment not held by this employee or already processed",
  "erreurs.code.depart_cloture_materiel_restant": "Cannot close departure: equipment is still assigned to this employee",

  // Employee portal and requester provisioning (portail.py)
  "erreurs.code.salarie_introuvable": "Employee not found",
  "erreurs.code.portail_creation_locale_desactivee_sso": "Local requester account creation is disabled: SSO is active in fallback mode",
  "erreurs.code.portail_salarie_non_actif": "The employee is not active",
  "erreurs.code.portail_salarie_deja_compte": "This employee already has an account",
  "erreurs.code.portail_email_ou_matricule_requis": "The employee must have an email address or an employee ID",
  "erreurs.code.portail_identifiant_deja_utilise": "This username is already used by another account",
  "erreurs.code.portail_mode_provisionnement_invalide": "Invalid provisioning mode (mot_de_passe or lien)",
  "erreurs.code.portail_envoi_lien_impossible": "Unable to send link: check the employee's email, SMTP settings and KIKAN_PUBLIC_URL",

  // Shared uniqueness and protected deletion rules (rules.py)
  "erreurs.code.numero_serie_deja_utilise": "This serial number is already in use",
  "erreurs.code.identifiant_interne_deja_utilise": "This internal ID is already in use",
  "erreurs.code.code_entite_deja_utilise": "This entity code is already in use",
  "erreurs.code.matricule_deja_utilise": "This employee ID is already in use",
  "erreurs.code.email_deja_utilise": "This email address is already in use",
  "erreurs.code.suppression_actif_non_restitue": "Cannot delete: equipment marked as not returned is kept in the inventory (its status is locked).",
  "erreurs.code.suppression_actif_deja_remis": "Cannot delete: equipment that has already been handed over is kept; set its status to decommissioned instead.",
  "erreurs.code.suppression_application_utilisee": "Cannot delete: this application has assigned access. Deactivate it rather than deleting it.",
  "erreurs.code.suppression_entite_utilisee": "Cannot delete: this entity is still linked to records. Deactivate it rather than deleting it.",
  "erreurs.code.suppression_salarie_utilise": "Cannot delete: an employee with history should be kept (Left status, Leavers page); permanent erasure is handled by GDPR purge.",
  "erreurs.code.suppression_element_utilise": "Cannot delete: this item is still in use. Deactivate it rather than deleting it.",
};
