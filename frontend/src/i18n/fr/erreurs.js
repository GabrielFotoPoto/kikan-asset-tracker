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
};
