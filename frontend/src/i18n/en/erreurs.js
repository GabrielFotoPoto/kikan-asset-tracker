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
};
