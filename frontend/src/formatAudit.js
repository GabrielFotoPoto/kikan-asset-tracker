/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

/**
 * Formateur d'affichage des colonnes « Action » et « Détail » du journal d'audit (critère RGAA 13.5, lot P5-14
 * et lot T1 pour les libellés d'action).
 * Le format stocké ne change pas : toute la transformation se fait ici, à l'affichage seulement.
 * Fonctions pures avec repli : une action ou une chaîne non reconnue est rendue telle quelle (jamais perdue ni
 * tronquée) et les valeurs ne sont jamais interprétées comme du HTML.
 */

// Libellés français des clés réellement écrites par les appels audit(...) du backend (inventaire).
// Une clé absente de cette liste garde son nom brut ; la valeur n'est jamais traduite ni interprétée.
const LIBELLES_CLES = {
  a_creer: "à créer",
  abandonnes: "abandonnés",
  actif: "actif",
  apres: "après",
  asset_id: "identifiant matériel",
  attribut: "attribut",
  canal: "canal",
  criticite: "criticité",
  cloture_auto: "clôture automatique",
  erreurs: "erreurs",
  format: "format",
  groupe: "groupe",
  id_externe: "identifiant externe",
  ignores: "ignorés",
  jeton: "jeton",
  lignes: "lignes",
  maj: "mise à jour",
  mime: "type MIME",
  mode: "mode",
  motif: "motif",
  nature: "nature",
  niveau: "niveau",
  pages: "pages",
  portee: "portée",
  pj_max_par_ticket: "nombre max de pièces jointes par ticket",
  refuses: "refusés",
  sha256: "empreinte SHA-256",
  size: "taille",
  tentatives: "tentatives",
  type: "type",
  user_id: "identifiant utilisateur",
  version: "version",
  violation: "violation",
};

// Libellés français des actions écrites par le backend (inventaire, appels audit/audit_scelle/
// audit_en_file/audit_lecture/écritures en session). Une action absente garde son code brut. Les codes ne changent pas :
// le filtre, le tri, la chaîne d'audit et les exports continuent de travailler sur le code stocké.
const LIBELLES_ACTIONS = Object.freeze({
  acces_applicatif: "Accès applicatif modifié",
  acces_applicatif_retrait: "Accès applicatif retiré",
  api_acces_applicatif: "Accès applicatif modifié",
  api_acces_applicatif_retrait: "Accès applicatif retiré",
  api_acces_lecture: "Accès applicatifs d'un salarié lus",
  api_apercu_emails_lu: "Aperçu des e-mails lu",
  api_application_creation: "Application créée",
  api_application_modification: "Application modifiée",
  api_application_suppression: "Application supprimée",
  api_apropos_lu: "Informations sur l'application lues",
  api_arrivee: "Arrivée d'un salarié enregistrée",
  api_arrivees_import: "Arrivée d'un salarié enregistrée",
  api_arrivee_lue: "Arrivée d'un salarié lue",
  api_assets_import: "Matériels enregistrés",
  api_assets_simulation: "Simulation : enregistrement des matériels",
  api_besoin: "Besoin enregistré",
  api_besoin_statut: "Statut du besoin modifié",
  api_besoins_import: "Besoin enregistré",
  api_besoins_lus: "Besoins lus",
  api_categorie_gammes: "Gammes de la catégorie modifiées",
  api_catalogue_fusion: "Catalogue fusionné",
  api_charte_archivage: "Charte archivée",
  api_charte_depot: "Charte déposée",
  api_charte_lecture: "Charte lue",
  api_compte_desactivation: "Compte désactivé",
  api_comptes_lus: "Comptes lus",
  api_config_emails_lue: "Configuration des e-mails lue",
  api_corrections_import: "Salarié corrigé",
  api_cout_remplacement: "Coût de remplacement enregistré",
  api_cout_remplacement_suppression: "Coût de remplacement supprimé",
  api_demande_poste_lue: "Demande de poste lue",
  api_demandes_postes_lues: "Demandes de poste lues",
  api_depart: "Départ de salarié enregistré",
  api_depart_cloture: "Départ clôturé",
  api_echeance_report: "Échéance reportée",
  api_emails_cycle: "Cycle d'envoi d'e-mails lancé",
  api_emails_reglages: "Réglages d'e-mails modifiés",
  api_emails_test: "Test d'envoi d'e-mail",
  api_emails_test_echec: "Échec du test d'envoi d'e-mail",
  api_entite_creation: "Entité créée",
  api_entite_lue: "Entité lue",
  api_entite_modification: "Entité modifiée",
  api_entites_lues: "Entités lues",
  api_etat_certificat_lu: "État du certificat lu",
  api_etat_sauvegarde_lu: "État de la sauvegarde lu",
  api_etat_stockage_lu: "État du stockage lu",
  api_fiche_materiel_lue: "Fiche de matériel lue",
  api_fusion_marques: "Marques fusionnées",
  api_fusion_modeles: "Modèles fusionnés",
  api_glpi_export: "Export GLPI",
  api_glpi_import: "Import GLPI",
  api_glpi_reglages: "Réglages GLPI modifiés",
  api_glpi_test: "Test de connexion GLPI",
  api_horodatage_test: "Test d'horodatage",
  api_icone_modification: "Icône modifiée",
  api_icone_suppression: "Icône supprimée",
  api_import_annulation: "Import annulé",
  api_import_annulation_simulee: "Simulation : annulation d'import",
  api_import_fichier: "Fichier importé",
  api_jeton_revocation: "Jeton API révoqué",
  api_jetons_lus: "Jetons API lus",
  api_journal_audit_integrite_lue: "Intégrité du journal d'audit lue",
  api_journal_audit_lu: "Journal d'audit lu",
  api_langue_modification: "Langue modifiée",
  api_ldap_test: "Test de connexion LDAP",
  api_materiel_correction: "Matériel corrigé",
  api_materiel_detenu_lu: "Matériel détenu par un salarié lu",
  api_materiel_duplication: "Matériel dupliqué",
  api_materiel_duplication_simulation: "Simulation : duplication d'un matériel",
  api_materiel_reforme_lot: "Matériels réformés en lot",
  api_materiel_suppression: "Matériel supprimé",
  api_materiel_suppression_lot: "Matériels supprimés en lot",
  api_mise_a_jour_lue: "Mise à jour de l'application lue",
  api_nature_ticket_creation: "Nature de ticket créée",
  api_nature_ticket_modification: "Nature de ticket modifiée",
  api_non_restitution: "Non-restitution enregistrée",
  api_parametrage_creation: "Création dans un référentiel",
  api_parametrage_modification: "Modification dans un référentiel",
  api_parametrage_suppression: "Suppression dans un référentiel",
  api_parametres_tickets: "Paramètres des tickets modifiés",
  api_parametres_previsions: "Durées de prévisions et de statistiques modifiées",
  api_parametres_renouvellements: "Durées de renouvellement modifiées",
  api_parametres_accueil: "Durée des sortis récents modifiée",
  api_parcours_depart_lu: "Parcours de départ lu",
  api_pdf_logo_modification: "Logo PDF modifié",
  api_pdf_logo_suppression: "Logo PDF supprimé",
  api_pdf_modele: "Modèle PDF modifié",
  api_piece_jointe_suppression: "Pièce jointe supprimée",
  api_piece_jointe_ticket_lue: "Pièce jointe de ticket lue",
  api_poste_code_change: "Code du poste modifié",
  api_poste_creation: "Poste créé",
  api_poste_demande_acceptee: "Demande de poste acceptée",
  api_poste_demande_refusee: "Demande de poste refusée",
  api_poste_modification: "Poste modifié",
  api_postes_import: "Postes importés",
  api_rapport_detentions_lu: "Rapport des détentions lu",
  api_recherche_lue: "Recherche transversale lue",
  api_remise: "Remise enregistrée",
  api_remise_document: "Document de remise lu",
  api_remise_lue: "Remise lue",
  api_remises_lues: "Remises lues",
  api_retrait_anomalies: "Retrait d'accès en anomalie exécuté",
  api_revue_acces_lu: "Revue des accès lue",
  api_revue_anomalies_lues: "Anomalies de revue lues",
  api_revue_creation: "Revue des accès lancée",
  api_revue_lignes_lues: "Lignes de revue lues",
  api_revue_periode: "Période de revue modifiée",
  api_revue_periode_application: "Période de revue de l'application modifiée",
  api_revue_rapport_lu: "Rapport de revue lu",
  api_revue_retraits_lus: "Retraits de revue lus",
  api_rgpd_apercu_purge_lu: "Aperçu de la purge RGPD lu",
  api_rgpd_conservation: "Durées de conservation RGPD allongées",
  api_rgpd_documents_lus: "Documents RGPD lus",
  api_rgpd_etat_lu: "État RGPD lu",
  api_rgpd_purge_audit_etat_lu: "État de la purge du journal d'audit lu",
  api_rgpd_retention_lue: "Rétention RGPD lue",
  api_salarie_lu: "Salarié lu",
  api_salarie_suppression: "Salarié supprimé",
  api_salaries_lus: "Salariés lus",
  api_salaries_suppression_lot: "Salariés supprimés en lot",
  api_sso_test: "Test de connexion SSO",
  api_stockage_pj_sync: "Synchronisation du stockage des pièces jointes",
  api_stockage_pj_test: "Test de stockage des pièces jointes",
  api_stockage_sync: "Synchronisation du stockage",
  api_stockage_test: "Test de stockage",
  api_ticket_correctif_appareil_maj: "Appareil d'un ticket de correctif mis à jour par l'API",
  api_ticket_correctif_appareils_ajout: "Appareils ajoutés à un ticket de correctif par l'API",
  api_ticket_correctif_appareils_lecture: "Correctifs des appareils d'un ticket lus",
  api_ticket_correctif_creation: "Ticket de correctif créé depuis un avis par un assistant",
  api_ticket_correctif_lecture: "Fiche de correctif d'un ticket lue",
  api_ticket_correctif_avis_actualisation: "Avis de correctif actualisé sur proposition d'un assistant",
  api_ticket_correctif_maj: "Fiche de correctif d'un ticket modifiée",
  api_ticket_edition: "Ticket modifié (nature, criticité ou matériel) par un assistant",
  api_ticket_commentaire: "Commentaire de ticket proposé par un assistant",
  api_ticket_lu: "Ticket lu",
  api_ticket_pieces_lues: "Pièces jointes d'un ticket lues",
  api_ticket_securite_lecture: "Dossier de sécurité d'un ticket lu",
  api_ticket_securite_maj: "Dossier de sécurité d'un ticket modifié",
  api_ticket_securite_niveau: "Niveau de sécurité d'un ticket modifié",
  api_ticket_securite_suspicion: "Suspicion de sécurité d'un ticket écartée par un assistant",
  api_ticket_statut: "Statut de ticket proposé par un assistant",
  api_tickets_lus: "Tickets lus",
  api_user_correction: "Salarié corrigé",
  api_users_import: "Salariés enregistrés",
  api_users_simulation: "Simulation : enregistrement des salariés",
  api_vm_import: "Machines virtuelles importées",
  api_vm_liste_lue: "Liste des machines virtuelles lue",
  api_vm_lue: "Machine virtuelle lue",
  api_vm_note: "Note de machine virtuelle modifiée",
  api_vm_reglages_lus: "Réglages de conservation des machines virtuelles lus",
  api_vm_sources_lues: "Sources de machines virtuelles lues",
  api_webhooks_test: "Test de webhook",
  application_creation: "Application créée",
  application_suppression: "Application supprimée",
  audit_attente_alteree: "Entrée d'audit en attente altérée",
  audit_attente_deja_au_journal: "Entrée d'audit déjà au journal",
  audit_chaine_activee: "Chaînage du journal d'audit activé",
  audit_chaine_reprise: "Reprise du chaînage du journal d'audit",
  audit_perte: "Entrée d'audit perdue",
  audit_purge: "Journal d'audit purgé",
  audit_purge_refusee: "Purge du journal d'audit refusée",
  besoin_cree: "Besoin créé",
  besoin_modifie: "Besoin modifié",
  besoin_statut: "Statut du besoin modifié",
  besoins_soldes: "Besoins soldés",
  certfr_avis_ecarte: "Avis CERT-FR écarté",
  certfr_avis_retabli: "Avis CERT-FR rétabli",
  certfr_avis_ticket_existant: "Avis CERT-FR associé à un ticket existant",
  charte_archivee: "Charte archivée",
  charte_deposee: "Charte déposée",
  compte_cree: "Compte créé",
  compte_delie_sso: "Compte délié du SSO",
  compte_lie_sso: "Compte lié au SSO",
  compte_modifie: "Compte modifié",
  compte_portail_desactive: "Compte portail désactivé",
  confirmation_acces_refuse: "Accès à une confirmation d'un autre compte refusé",
  confirmation_annulee: "Confirmation annulée",
  confirmation_creee: "Demande de confirmation préparée",
  confirmation_expiree: "Confirmation expirée",
  confirmation_validee: "Confirmation validée",
  constat_non_restitution: "Non-restitution constatée",
  delegation_creee: "Délégation créée",
  delegation_terminee: "Délégation terminée",
  durees_jetons_assistant_reglages: "Durées des jetons et de l'assistant modifiées",
  depart_cloture: "Départ clôturé",
  depart_declare: "Départ déclaré",
  depot_differe: "Dépôt différé",
  document_altere: "Document altéré",
  duplication_materiel: "Matériel dupliqué",
  durees_connexion_reglages: "Durées de connexion modifiées",
  echange: "Échange de matériel enregistré",
  echeance_reportee: "Échéance reportée",
  entite_creation: "Entité créée",
  entite_creee: "Entité créée",
  entite_suppression: "Entité supprimée",
  fusion_marques: "Marques fusionnées",
  fusion_modeles: "Modèles fusionnés",
  glpi_export: "Export GLPI",
  glpi_export_apercu: "Aperçu de l'export GLPI",
  glpi_import: "Import GLPI",
  glpi_import_apercu: "Aperçu de l'import GLPI",
  glpi_reglages: "Réglages GLPI modifiés",
  glpi_test: "Test de connexion GLPI",
  horodatage_essai: "Essai d'horodatage",
  import_annulation_refusee: "Annulation d'import refusée",
  import_annule: "Import annulé",
  import_reel: "Import exécuté",
  import_refuse: "Import refusé",
  import_simulation: "Simulation d'import",
  jeton_api_adresse_refusee: "Adresse réseau refusée pour un jeton API",
  jeton_api_cree: "Jeton API créé",
  jeton_api_mode_modifie: "Mode du jeton API modifié",
  jeton_api_reseau_restreint: "Restriction réseau du jeton API modifiée",
  jeton_api_revoque: "Jeton API révoqué",
  jeton_api_usage_modifie: "Usage du jeton API modifié",
  ldap_compte_cree: "Compte LDAP créé",
  ldap_compte_lie: "Compte LDAP lié",
  ldap_refuse: "Connexion LDAP refusée",
  ldap_reglages: "Réglages LDAP modifiés",
  login_bloque: "Connexion bloquée",
  login_echec: "Échec de connexion",
  login_local_refuse: "Connexion par mot de passe refusée",
  login_ok: "Connexion réussie",
  logout: "Déconnexion",
  mail_execution_manuelle: "Exécution manuelle des e-mails",
  mail_reglages: "Réglages de messagerie modifiés",
  mail_test: "Test d'envoi d'e-mail",
  materiel_creation: "Matériel créé",
  modification: "Modification enregistrée",
  mot_de_passe_change: "Mot de passe modifié",
  mot_de_passe_reinitialise: "Mot de passe réinitialisé",
  mot_de_passe_reinitialise_console: "Mot de passe réinitialisé en console",
  mot_de_passe_reinitialise_par_lien: "Mot de passe réinitialisé par lien",
  notifications_plafond: "Plafond de notifications atteint",
  parametrage: "Paramétrage modifié",
  pj_ajout: "Pièce jointe ajoutée",
  pj_depot_differe: "Dépôt de pièce jointe différé",
  pj_suppression: "Pièce jointe supprimée",
  portail_compte_cree: "Compte portail créé",
  portail_mail_activation_echec: "Échec de l'envoi du lien d'activation du portail",
  poste_code_change: "Code du poste modifié",
  poste_demande: "Demande de poste créée",
  poste_demande_acceptee: "Demande de poste acceptée",
  poste_demande_annulee: "Demande de poste annulée",
  poste_demande_refusee: "Demande de poste refusée",
  postes_demandes_purge: "Purge des demandes de poste",
  postes_import: "Postes importés",
  premiere_liaison_a_valider: "Première liaison à valider",
  premiere_liaison_annulee: "Première liaison annulée",
  premiere_liaison_autorisee: "Première liaison autorisée",
  purge_chartes_orphelines: "Purge des chartes orphelines",
  rappels_envoyes: "Rappels envoyés",
  rapport_mensuel_envoye: "Rapport mensuel envoyé",
  recherche_plafond: "Plafond de recherches atteint",
  remise_creation: "Remise créée",
  remise_signee: "Remise signée",
  reset_demande: "Réinitialisation demandée",
  reset_demande_ignoree: "Demande de réinitialisation ignorée",
  reset_lien_refuse: "Lien de réinitialisation refusé",
  reset_mail_echec: "Échec de l'envoi du lien de réinitialisation",
  revue_cloturee: "Revue des accès clôturée",
  revue_decision: "Décision de revue enregistrée",
  revue_delais_modifies: "Délais de revue des accès modifiés",
  revue_lancee: "Revue des accès lancée",
  revue_periode_application_modifiee: "Période de revue de l'application modifiée",
  revue_periode_modifiee: "Période de revue modifiée",
  revue_rapport_alerte_echec: "Échec de l'alerte de rapport de revue altéré",
  revue_rapport_altere: "Rapport de revue altéré",
  revue_rapport_altere_alerte: "Alerte de rapport de revue altéré",
  revue_retrait_anomalie: "Retrait d'accès en anomalie",
  revue_retrait_confirme: "Retrait d'accès confirmé",
  rgpd_document_absent: "Document RGPD absent",
  rgpd_document_non_deplace: "Document RGPD non déplacé",
  rgpd_document_non_restaure: "Document RGPD non restauré",
  rgpd_document_non_supprime: "Document RGPD non supprimé",
  rgpd_document_restaure: "Document RGPD restauré",
  rgpd_document_supprime: "Document RGPD supprimé",
  rgpd_ged_confirme: "Présence du document en GED confirmée",
  rgpd_purge: "Purge RGPD exécutée",
  rgpd_purge_stats_tickets: "Purge des statistiques de tickets",
  rgpd_purge_tickets: "Purge des tickets",
  rgpd_purge_violations: "Purge des dossiers de violation RGPD",
  rgpd_retention: "Durées de conservation RGPD modifiées",
  session_prolongation_refusee: "Prolongation de session refusée",
  session_prolongee: "Session prolongée",
  salarie_creation: "Salarié créé",
  sso_active: "SSO activé",
  sso_compte_cree: "Compte créé via SSO",
  sso_compte_lie: "Compte lié au SSO",
  sso_desactive: "SSO désactivé",
  sso_login_ok: "Connexion SSO réussie",
  sso_refuse: "Connexion SSO refusée",
  sso_refuse_test: "Test de connexion SSO refusé",
  sso_reglages: "Réglages SSO modifiés",
  sso_role_modifie: "Rôle du compte modifié via SSO",
  sso_test_ok: "Test de connexion SSO réussi",
  stockage_copie: "Copie vers le stockage",
  stockage_pj_sync: "Synchronisation du stockage des pièces jointes",
  stockage_pj_sync_demande: "Synchronisation du stockage des pièces jointes demandée",
  stockage_sync: "Synchronisation du stockage",
  stockage_sync_demande: "Synchronisation du stockage demandée",
  suppression: "Suppression enregistrée",
  ticket_commentaire: "Commentaire ajouté au ticket",
  ticket_correctif_avis_actualisation: "Avis de correctif actualisé sur un ticket",
  ticket_correctif_avis_import: "Avis de correctif importé sur un ticket",
  ticket_correctif_fiche: "Fiche de correctif modifiée",
  ticket_correctif_importance: "Importance du correctif modifiée",
  ticket_creation: "Ticket créé",
  ticket_creation_plafond_refusee: "Création de ticket refusée (plafond atteint)",
  ticket_mail_echec: "Échec de l'envoi d'e-mail de ticket",
  ticket_maj: "Ticket modifié",
  ticket_materiel_hors_affectation: "Matériel hors affectation signalé sur un ticket",
  ticket_nature_creation: "Nature de ticket créée",
  ticket_nature_maj: "Nature de ticket modifiée",
  ticket_plafond_email: "Plafond d'e-mails atteint pour un expéditeur",
  ticket_plafond_email_inconnu: "Plafond d'e-mails atteint pour un expéditeur inconnu",
  ticket_proposition_ia_recue: "Proposition IA reçue sur un ticket",
  ticket_regroupement: "Mails regroupés dans un ticket",
  ticket_securite_lecture: "Dossier de sécurité d'un ticket lu",
  ticket_securite_maj: "Dossier de sécurité d'un ticket modifié",
  ticket_securite_niveau: "Niveau de sécurité d'un ticket modifié",
  ticket_statut: "Statut du ticket modifié",
  ticket_suspicion_effacee: "Suspicion effacée sur un ticket",
  tickets_cloture_auto: "Clôture automatique des tickets",
  tickets_parametres_maj: "Paramètres des tickets modifiés",
  previsions_parametres_maj: "Durées de prévisions et de statistiques modifiées",
  renouvellements_parametres_maj: "Durées de renouvellement modifiées",
  vm_import: "Machines virtuelles importées",
  vm_purge: "Purge des machines virtuelles",
  edr_import: "Inventaire EDR importé (CSV)",
  api_edr_import: "Inventaire EDR importé par /v1 (CSV)",
  api_edr_import_simulation: "Aperçu d'import EDR par /v1",
  edr_reglages: "Réglages de la source EDR modifiés",
  api_edr_reglages: "Réglages de la source EDR modifiés par /v1",
  edr_source_suppression: "Source EDR supprimée",
  edr_purge: "Purge des machines EDR disparues",
  webhook_config_refusee: "Configuration de webhook refusée",
  webhook_test: "Test de webhook",
});

// Référentiels paramétrables du /v1 : slug technique -> nom français court.
const REFERENTIELS = Object.freeze({
  types: "un type de matériel",
  services: "un service",
  categories_besoin: "une catégorie de besoin",
});

function libelleBaseAction(action) {
  if (Object.hasOwn(LIBELLES_ACTIONS, action)) return LIBELLES_ACTIONS[action];
  return libelleDynamique(action);
}

function libelleDynamique(action) {
  const glpi = /^api_glpi_(.+)_apercu$/.exec(action);
  if (glpi) {
    if (glpi[1] === "import") return "Aperçu de l'import GLPI";
    if (glpi[1] === "export") return "Aperçu de l'export GLPI";
    return `Aperçu GLPI : ${glpi[1]}`;
  }
  const referentiel = /^api_parametrage_([a-z0-9_]+)_(creation|modification|suppression)(_simulation)?$/.exec(action);
  if (referentiel) {
    const verbe = { creation: "Création", modification: "Modification", suppression: "Suppression" }[referentiel[2]];
    const nom = Object.hasOwn(REFERENTIELS, referentiel[1]) ? ` d'${REFERENTIELS[referentiel[1]]}` : ` dans le référentiel « ${referentiel[1]} »`;
    const libelle = `${verbe}${nom}`;
    return referentiel[3] ? `Simulation : ${libelle}` : libelle;
  }
  if (action.startsWith("api_") && action.endsWith("_simulation")) {
    const base = libelleBaseAction(action.slice(0, -"_simulation".length));
    return base ? `Simulation : ${base}` : null;
  }
  if (action.startsWith("api_") && action.endsWith("_echec")) {
    const base = libelleBaseAction(action.slice(0, -"_echec".length));
    return base ? `Échec : ${base}` : null;
  }
  if (action.startsWith("api_") && action.endsWith("_termine")) {
    const base = libelleBaseAction(action.slice(0, -"_termine".length));
    return base ? `Action terminée : ${base}` : null;
  }
  if (action.startsWith("api_") && action.endsWith("_import")) {
    const base = action.slice(0, -"_import".length);
    const libelle = libelleBaseAction(base);
    if (libelle) return `Import : ${libelle}`;
  }
  const http = /^([A-Z]+)\s+(\/\S*)$/.exec(action);
  if (http) return `Requête ${http[1]} sur ${http[2]}`;
  return null;
}

export function libelleAction(action) {
  if (typeof action !== "string" || action === "") return action;
  if (Object.hasOwn(LIBELLES_ACTIONS, action)) return LIBELLES_ACTIONS[action];
  const libelle = libelleDynamique(action);
  return libelle ?? action;
}

// Transition complète « ancien->nouveau » (avec ou sans espaces) : les deux côtés doivent être non vides.
// Les codes à underscore (en_cours) s'écrivent avec des espaces à l'affichage. L'écriture d'un jeton /v1 la fait suivre de « jeton=<id> ».
const TRANSITION = /^(\S+)\s*->\s*(\S+)(?:\s+jeton=(\d+))?$/;
// Transition d'un champ « cle=ancien->nouveau » : le libellé de la clé précède la phrase.
const TRANSITION_FIELD = /^([a-z_][a-z0-9_]*)=(\S+)\s*->\s*(\S+)$/;
const lisible = (cote) => cote.replace(/_/g, " ");
// Valeurs de statut connues, affichées avec leurs accents français ; le code stocké en base ne change pas.
const VALEURS_LISIBLES = { resolu: "résolu", ferme: "fermé", annule: "annulé" };
const valeurAffichee = (valeur) => VALEURS_LISIBLES[valeur] || lisible(valeur);
// Élision de la préposition « de » devant une voyelle : « de en cours » s'écrit « d'en cours ».
const DEVANT_VOYELLE = /^[aeiou]/i;
// Paire « cle=valeur » : clé en minuscules et valeur sans espace, virgule ni point-virgule (mots collés et codes).
const PAIRE = /(^|\s)([a-z_][a-z0-9_]*)=([^\s,;]+)/g;

export function detailAudit(texte) {
  if (typeof texte !== "string") return "";
  const chaine = texte.trim();
  if (!chaine) return "";
  const champ = TRANSITION_FIELD.exec(chaine);
  if (champ) {
    const avant = valeurAffichee(champ[2]);
    const transition = `${DEVANT_VOYELLE.test(avant) ? "d'" : "de "}${avant} à ${valeurAffichee(champ[3])}`;
    return `${LIBELLES_CLES[champ[1]] || champ[1]} : ${transition}`;
  }
  const transition = TRANSITION.exec(chaine);
  if (transition) {
    const avant = valeurAffichee(transition[1]);
    const jeton = transition[3] ? ` ${LIBELLES_CLES.jeton} : ${transition[3]}` : "";
    return `${DEVANT_VOYELLE.test(avant) ? "d'" : "de "}${avant} à ${valeurAffichee(transition[2])}${jeton}`;
  }
  return chaine.replace(PAIRE, (tout, espace, cle, valeur) => `${espace}${LIBELLES_CLES[cle] || cle} : ${valeur}`);
}
