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

  // Codes d'erreur serveur - authentification et comptes (lot L15)
  "erreurs.code.mot_de_passe_trop_long": "Mot de passe trop long (72 octets maximum)",
  "erreurs.code.mot_de_passe_trop_court": "Mot de passe trop court (12 caractères minimum)",
  "erreurs.code.csrf_manquant": "En-tête anti-CSRF manquant",
  "erreurs.code.session_invalide": "Token invalide ou expiré",
  "erreurs.code.session_fermee": "Session fermée, reconnectez-vous",
  "erreurs.code.compte_inconnu_ou_desactive": "Compte inconnu ou désactivé",
  "erreurs.code.session_revoquee": "Session révoquée, reconnectez-vous",
  "erreurs.code.changement_mot_de_passe_requis": "Changement de mot de passe requis",
  "erreurs.code.demandeur_sans_fiche_active": "Compte demandeur non rattaché à une fiche salarié active",
  "erreurs.code.portail_suspendu": "Accès portail suspendu (salarié inactif)",
  "erreurs.code.trop_de_tentatives": "Trop de tentatives, réessayez plus tard",
  "erreurs.code.identifiants_invalides": "Identifiants invalides",
  "erreurs.code.connexion_mot_de_passe_secours": "Connexion par mot de passe réservée aux comptes de secours : utilisez Microsoft 365",
  "erreurs.code.trop_de_demandes_instant": "Trop de demandes, réessayez dans un instant",
  "erreurs.code.session_terminee": "Session arrivée à son terme (durée maximale atteinte), reconnectez-vous.",
  "erreurs.code.trop_de_demandes": "Trop de demandes, réessayez plus tard",
  "erreurs.code.lien_reinitialisation_invalide": "Lien invalide ou expiré : refaites une demande de réinitialisation",
  "erreurs.code.entite_inconnue_portee": "Entité inconnue dans la portée",
  "erreurs.code.portee_globale_sans_entites": "Une portée globale n'a pas de liste d'entités",
  "erreurs.code.compte_inactif": "Compte inactif",
  "erreurs.code.ancien_mot_de_passe_incorrect": "Ancien mot de passe incorrect",
  "erreurs.code.nouveau_mot_de_passe_identique": "Le nouveau mot de passe doit être différent de l'ancien",
  "erreurs.code.compte_demandeur_depuis_fiche": "Un compte demandeur se crée depuis la fiche salarié (/users/{id}/compte-demandeur)",
  "erreurs.code.nom_utilisateur_deja_pris": "Nom d'utilisateur déjà pris",
  "erreurs.code.compte_it_portee_globale": "Les comptes informatique sont administrateurs : accès à toute l'organisation",
  "erreurs.code.compte_introuvable": "Compte introuvable",
  "erreurs.code.role_demandeur_non_modifiable": "Le rôle demandeur ne peut pas être modifié depuis cette route",
  "erreurs.code.auto_desactivation_interdite": "Vous ne pouvez pas désactiver votre propre compte",
  "erreurs.code.dernier_compte_it_actif": "Impossible : ce serait le dernier compte informatique actif",
  "erreurs.code.dernier_compte_secours_actif": "Impossible : ce serait le dernier compte de secours actif",
  "erreurs.code.session_changee": "Cette demande ne peut plus aboutir : votre session a changé",
  "erreurs.code.role_gere_externe": "Le rôle de ce compte est géré par Microsoft 365 ou Active Directory",
  "erreurs.code.compte_externe_sans_mot_de_passe": "Ce compte est géré par Microsoft 365 ou Active Directory : pas de mot de passe local",
  "erreurs.code.compte_gere_ldap": "Ce compte est géré par Active Directory (LDAP)",
  "erreurs.code.compte_deja_lie_m365": "Ce compte est déjà lié à un compte Microsoft 365",
  "erreurs.code.upn_deja_associe": "Ce nom d'utilisateur Microsoft est déjà associé à un autre compte",
  "erreurs.code.compte_m365_non_deliable": "Ce compte a été créé par Microsoft 365 : désactivez-le plutôt que de le délier",
  "erreurs.code.compte_non_lie_m365": "Ce compte n'est pas lié à Microsoft 365",

  // Codes d'erreur serveur - SSO et LDAP (lot L15)
  "erreurs.code.sso_non_active": "Connexion Microsoft 365 non activée",
  "erreurs.code.sso_ticket_invalide": "Ticket invalide ou expiré",
  "erreurs.code.sso_mode_local_inconnu": "Mode de connexion locale inconnu",
  "erreurs.code.date_expiration_invalide": "Date d'expiration invalide (AAAA-MM-JJ)",
  "erreurs.code.nom_role_invalide": "Nom de rôle invalide",
  "erreurs.code.sso_aucun_compte_secours": "Mode secours impossible : aucun compte local de secours actif",
  "erreurs.code.ldap_attribut_invalide": "Attribut de correspondance invalide (mail, userPrincipalName ou sAMAccountName)",
  "erreurs.code.ldap_configuration_incomplete": "Activation impossible : configuration LDAP incomplète dans l'environnement",

  // Codes d'erreur serveur - jetons d'API, portee et salaries (lot L15)
  "erreurs.code.jeton_droit_insuffisant": "Droit insuffisant pour ce jeton",
  "erreurs.code.jeton_trop_de_requetes": "Trop de requêtes : réessayez dans une minute",
  "erreurs.code.jeton_api_requis": "Jeton d'API requis",
  "erreurs.code.jeton_api_invalide": "Jeton d'API invalide, révoqué ou expiré",
  "erreurs.code.confirmation_requise": "Confirmation requise : un jeton assistant ne peut pas écrire directement",
  "erreurs.code.entite_introuvable": "Entité introuvable",
  "erreurs.code.utilisateur_introuvable": "Utilisateur introuvable",
  "erreurs.code.affectation_introuvable": "Affectation introuvable",
  "erreurs.code.entite_hors_perimetre": "Entité hors de votre périmètre",
  "erreurs.code.entite_perimetre_requise": "Une entité de votre périmètre est requise",
  "erreurs.code.recherche_salaries_dans_url_interdite": "La recherche de salariés se fait dans le navigateur : le terme ne doit pas figurer dans l'adresse",
  "erreurs.code.entite_inconnue": "Entité inconnue",
  "erreurs.code.salarie_sorti_non_reactivable": "Un salarié sorti ne peut pas être réactivé",
  "erreurs.code.depart_depuis_page_sorties": "Le départ se déclare depuis la page Sorties (restitution du matériel)",

  // Codes d'erreur serveur - delegations et confirmations (lot L15)
  "erreurs.code.assistant_introuvable": "Assistant introuvable",
  "erreurs.code.delegation_introuvable": "Délégation introuvable",
  "erreurs.code.delegation_invalide": "Délégation absente, invalide ou terminée (en-tête X-Kikan-Delegation) : jeton assistant",
  "erreurs.code.confirmation_introuvable": "Confirmation introuvable",
  "erreurs.code.confirmation_trop_en_attente": "Trop de demandes en attente de validation : attendez que la personne les traite ou les refuse",
  "erreurs.code.confirmation_deja_traitee": "Cette demande a déjà été traitée : rien de plus n'a été écrit",
  "erreurs.code.confirmation_expiree": "Cette demande a expiré : demandez à l'assistant de la préparer à nouveau",
  "erreurs.code.confirmation_autre_session": "Cette demande a été préparée dans une autre session : demandez à l'assistant de la préparer à nouveau",
  "erreurs.code.confirmation_delegation_terminee": "La conversation avec l'assistant est terminée : demandez-lui de préparer à nouveau la demande",
  "erreurs.code.confirmation_contenu_modifie": "Le contenu a changé depuis son affichage : rien n'a été écrit, demandez à l'assistant de la préparer à nouveau",
  "erreurs.code.confirmation_droit_retire": "Vous n'avez plus le droit de faire cette action : rien n'a été écrit",
  "erreurs.code.confirmation_hors_perimetre": "Élément hors de votre périmètre : rien n'a été écrit",
  "erreurs.code.confirmation_situation_modifiee": "La situation a changé depuis la préparation : rien n'a été écrit, demandez à l'assistant de la préparer à nouveau",
  "erreurs.code.confirmation_action_echouee": "L'action a échoué (stockage ou serveur d'e-mails injoignable, par exemple) : vérifiez la configuration à l'écran",
  "erreurs.code.session_navigateur_requise": "Action réservée à la session du navigateur",
  "erreurs.code.session_trop_ancienne": "Session trop ancienne : reconnectez-vous",

  // Codes d'erreur serveur - RGPD et purge (lot L15)
  "erreurs.code.rgpd_conservation_stats_inferieure": "La durée de conservation des statistiques de tickets ne peut pas être inférieure à celle des tickets clos",
  "erreurs.code.rgpd_audit_conservation_illimitee": "La conservation du journal d'audit est illimitée (0) : aucune purge possible",
  "erreurs.code.rgpd_quarantaine_non_restaurable": "Les pièces jointes en quarantaine ne peuvent pas être restaurées",
};
