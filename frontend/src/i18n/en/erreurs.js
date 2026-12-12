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

  // Server error codes - authentication and accounts (L15)
  "erreurs.code.mot_de_passe_trop_long": "Password is too long (72 bytes maximum)",
  "erreurs.code.mot_de_passe_trop_court": "Password is too short (12 characters minimum)",
  "erreurs.code.csrf_manquant": "Missing anti-CSRF header",
  "erreurs.code.session_invalide": "Invalid or expired session",
  "erreurs.code.session_fermee": "Session closed, sign in again",
  "erreurs.code.compte_inconnu_ou_desactive": "Unknown or disabled account",
  "erreurs.code.session_revoquee": "Session revoked, sign in again",
  "erreurs.code.changement_mot_de_passe_requis": "Password change required",
  "erreurs.code.demandeur_sans_fiche_active": "Requester account is not linked to an active employee record",
  "erreurs.code.portail_suspendu": "Portal access suspended (inactive employee)",
  "erreurs.code.trop_de_tentatives": "Too many attempts, try again later",
  "erreurs.code.identifiants_invalides": "Invalid credentials",
  "erreurs.code.connexion_mot_de_passe_secours": "Password sign-in is restricted to fallback accounts: use Microsoft 365",
  "erreurs.code.trop_de_demandes_instant": "Too many requests, try again in a moment",
  "erreurs.code.session_terminee": "Session has reached its maximum duration, sign in again.",
  "erreurs.code.trop_de_demandes": "Too many requests, try again later",
  "erreurs.code.lien_reinitialisation_invalide": "Invalid or expired link: request a new password reset",
  "erreurs.code.entite_inconnue_portee": "Unknown entity in scope",
  "erreurs.code.portee_globale_sans_entites": "A global scope cannot have a list of entities",
  "erreurs.code.compte_inactif": "Inactive account",
  "erreurs.code.ancien_mot_de_passe_incorrect": "Current password is incorrect",
  "erreurs.code.nouveau_mot_de_passe_identique": "The new password must differ from the current one",
  "erreurs.code.compte_demandeur_depuis_fiche": "A requester account must be created from the employee record (/users/{id}/compte-demandeur)",
  "erreurs.code.nom_utilisateur_deja_pris": "Username already taken",
  "erreurs.code.compte_it_portee_globale": "IT accounts are administrators: access to the whole organisation",
  "erreurs.code.compte_introuvable": "Account not found",
  "erreurs.code.role_demandeur_non_modifiable": "The requester role cannot be changed from this route",
  "erreurs.code.auto_desactivation_interdite": "You cannot disable your own account",
  "erreurs.code.dernier_compte_it_actif": "Cannot proceed: this would be the last active IT account",
  "erreurs.code.dernier_compte_secours_actif": "Cannot proceed: this would be the last active fallback account",
  "erreurs.code.session_changee": "This request can no longer complete: your session has changed",
  "erreurs.code.role_gere_externe": "This account's role is managed by Microsoft 365 or Active Directory",
  "erreurs.code.compte_externe_sans_mot_de_passe": "This account is managed by Microsoft 365 or Active Directory: no local password",
  "erreurs.code.compte_gere_ldap": "This account is managed by Active Directory (LDAP)",
  "erreurs.code.compte_deja_lie_m365": "This account is already linked to a Microsoft 365 account",
  "erreurs.code.upn_deja_associe": "This Microsoft username is already linked to another account",
  "erreurs.code.compte_m365_non_deliable": "This account was created by Microsoft 365: disable it instead of unlinking it",
  "erreurs.code.compte_non_lie_m365": "This account is not linked to Microsoft 365",

  // Server error codes - SSO and LDAP (L15)
  "erreurs.code.sso_non_active": "Microsoft 365 sign-in is not enabled",
  "erreurs.code.sso_ticket_invalide": "Invalid or expired sign-in ticket",
  "erreurs.code.sso_mode_local_inconnu": "Unknown local sign-in mode",
  "erreurs.code.date_expiration_invalide": "Invalid expiry date (YYYY-MM-DD)",
  "erreurs.code.nom_role_invalide": "Invalid role name",
  "erreurs.code.sso_aucun_compte_secours": "Fallback mode unavailable: no active local fallback account",
  "erreurs.code.ldap_attribut_invalide": "Invalid matching attribute (mail, userPrincipalName or sAMAccountName)",
  "erreurs.code.ldap_configuration_incomplete": "Cannot enable: LDAP configuration is incomplete in the environment",

  // Server error codes - API tokens, scope and employees (L15)
  "erreurs.code.jeton_droit_insuffisant": "Insufficient permission for this API token",
  "erreurs.code.jeton_trop_de_requetes": "Too many requests: try again in a minute",
  "erreurs.code.jeton_api_requis": "API token required",
  "erreurs.code.jeton_api_invalide": "Invalid, revoked or expired API token",
  "erreurs.code.confirmation_requise": "Confirmation required: an assistant token cannot write directly",
  "erreurs.code.entite_introuvable": "Entity not found",
  "erreurs.code.utilisateur_introuvable": "Employee not found",
  "erreurs.code.affectation_introuvable": "Assignment not found",
  "erreurs.code.entite_hors_perimetre": "Entity outside your scope",
  "erreurs.code.entite_perimetre_requise": "An entity within your scope is required",
  "erreurs.code.recherche_salaries_dans_url_interdite": "Employee search runs in the browser: the search term must not appear in the URL",
  "erreurs.code.entite_inconnue": "Unknown entity",
  "erreurs.code.salarie_sorti_non_reactivable": "A leaver cannot be reactivated",
  "erreurs.code.depart_depuis_page_sorties": "Departures must be declared from the Leavers page (equipment return)",

  // Server error codes - delegations and confirmations (L15)
  "erreurs.code.assistant_introuvable": "Assistant not found",
  "erreurs.code.delegation_introuvable": "Delegation not found",
  "erreurs.code.delegation_invalide": "Missing, invalid or ended delegation (X-Kikan-Delegation header): assistant token",
  "erreurs.code.confirmation_introuvable": "Confirmation not found",
  "erreurs.code.confirmation_trop_en_attente": "Too many requests awaiting approval: wait for the user to approve or reject them",
  "erreurs.code.confirmation_deja_traitee": "This request has already been processed: nothing further was written",
  "erreurs.code.confirmation_expiree": "This request has expired: ask the assistant to prepare it again",
  "erreurs.code.confirmation_autre_session": "This request was prepared in another session: ask the assistant to prepare it again",
  "erreurs.code.confirmation_delegation_terminee": "The conversation with the assistant has ended: ask it to prepare the request again",
  "erreurs.code.confirmation_contenu_modifie": "The content changed since it was displayed: nothing was written, ask the assistant to prepare it again",
  "erreurs.code.confirmation_droit_retire": "You no longer have permission to perform this action: nothing was written",
  "erreurs.code.confirmation_hors_perimetre": "Item outside your scope: nothing was written",
  "erreurs.code.confirmation_situation_modifiee": "The situation changed since preparation: nothing was written, ask the assistant to prepare it again",
  "erreurs.code.confirmation_action_echouee": "The action failed (for example, unreachable storage or email server): check the configuration on screen",
  "erreurs.code.session_navigateur_requise": "Action restricted to browser sessions",
  "erreurs.code.session_trop_ancienne": "Session too old: sign in again",

  // Server error codes - GDPR and purge (L15)
  "erreurs.code.rgpd_conservation_stats_inferieure": "The retention period for ticket statistics cannot be shorter than for closed tickets",
  "erreurs.code.rgpd_audit_conservation_illimitee": "Audit log retention is unlimited (0): no purge possible",
  "erreurs.code.rgpd_quarantaine_non_restaurable": "Quarantined attachments cannot be restored",
};
