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

// Catalogue cote interface des jetons d'API (/v1), parcours en 5 questions, score de preparation et simulation.
// POST /integrations/tokens accepte d'enregistrer tout droit de DROITS, mais les routes /v1 controlent seules l'usage,
// le profil (PROFIL_OUTIL) et les roles delegants ; l'interface ne propose que les droits reellement exercables sur /v1
// (parite verifiee automatiquement par jetons.test.js et backend/tests/test_jetons_catalogue.py).

import { t, tn } from "./i18n.js";
import { MOTIF_SOURCE_JETON } from "./motifs.js";

const REGEX_SOURCE_JETON = new RegExp(`^${MOTIF_SOURCE_JETON}$`, "v");

export const DOMAINES_DROITS = [
  { id: "salaries", nom: "Salariés" },
  { id: "materiel", nom: "Matériel" },
  { id: "remises", nom: "Remises et chartes" },
  { id: "tickets", nom: "Tickets" },
  { id: "acces", nom: "Accès applicatifs et revues" },
  { id: "journal", nom: "Journal et rapports" },
  { id: "parametrage", nom: "Paramétrage et exploitation" },
];

const INFO = ["informatique"];
const RH_INFO = ["rh", "informatique"];
const TOUS_ROLES = ["rh", "informatique", "lecture"];

const lecture = (cle, domaine, rolesAssistant, libelle, court = libelle) => ({
  cle, domaine, genre: "lecture", modeAssistant: "lecture", outilPermis: true, rolesAssistant, libelle, court,
});

const actionMixte = (cle, domaine, rolesAssistant, libelle, court = libelle) => ({
  cle, domaine, genre: "action", modeAssistant: "confirmation", outilPermis: true, rolesAssistant, libelle, court,
});

// Droits non proposes aux jetons outil par l'interface : toutes leurs routes /v1 refusent un jeton outil en 403
// (garde directe `not auth.assistant` dans api_v1.py ou refus du profil `PROFIL_OUTIL` dans les regles metier).
const actionAssistant = (cle, domaine, rolesAssistant, libelle, court = libelle) => ({
  cle, domaine, genre: "action", modeAssistant: "confirmation", outilPermis: false, rolesAssistant, libelle, court,
});

// Les 70 permissions exactes de backend/app/apitoken.py (DROITS), reparties dans les 7 domaines metier.
export const CATALOGUE_DROITS = [
  // 1. Salaries (9)
  lecture("users_lecture", "salaries", RH_INFO, "Lire les salariés"),
  lecture("besoins_lecture", "salaries", RH_INFO, "Lire les besoins de matériel du périmètre", "Lire les besoins"),
  actionMixte("users_ecriture", "salaries", RH_INFO, "Écrire les salariés"),
  actionMixte("arrivees_ecriture", "salaries", RH_INFO,
    "Déclarer des arrivées (fiche du salarié et besoins de matériel)", "Déclarer des arrivées"),
  actionMixte("users_correction", "salaries", RH_INFO,
    "Corriger les fiches salariés (remplace les valeurs, y compris déjà renseignées)", "Corriger les salariés"),
  actionMixte("besoins_ecriture", "salaries", RH_INFO,
    "Déclarer des besoins de matériel pour un salarié", "Déclarer des besoins"),
  actionMixte("besoins_statut", "salaries", RH_INFO,
    "Changer le statut des besoins (prise en charge, retour en demande, annulation)", "Changer le statut des besoins"),
  actionMixte("depart_ecriture", "salaries", RH_INFO,
    "Déclarer les départs ; les clôturer seulement avec un jeton assistant", "Déclarer les départs"),
  actionAssistant("salaries_suppression", "salaries", INFO,
    "Supprimer définitivement des salariés (unitaire ou en lot) : informatique, jeton assistant seulement",
    "Supprimer des salariés"),

  // 2. Materiel (9)
  lecture("assets_lecture", "materiel", RH_INFO, "Lire le matériel"),
  lecture("fiche_materiel_lecture", "materiel", TOUS_ROLES, "Lire les fiches du matériel (lecture tracée)", "Lire les fiches matériel"),
  lecture("retours_stock_lecture", "materiel", TOUS_ROLES, "Lire les retours en stock"),
  lecture("renouvellements_lecture", "materiel", INFO, "Lire les échéances de renouvellement (informatique)", "Lire les renouvellements"),
  actionMixte("assets_ecriture", "materiel", INFO, "Écrire le matériel"),
  actionAssistant("materiel_correction", "materiel", INFO,
    "Corriger la fiche d'un matériel (y compris saisie à la main) et remettre en stock un matériel rendu : informatique, jeton assistant seulement (validé dans Kikan)",
    "Corriger le matériel"),
  actionAssistant("materiel_duplication", "materiel", INFO,
    "Créer jusqu'à 50 exemplaires en stock à partir d'un matériel modèle, sans copier les notes : informatique, jeton assistant seulement (validé dans Kikan)",
    "Dupliquer du matériel"),
  actionAssistant("materiel_reforme", "materiel", INFO,
    "Passer du matériel au statut réformé en lot : informatique, jeton assistant seulement", "Réformer du matériel"),
  actionAssistant("materiel_suppression", "materiel", INFO,
    "Supprimer définitivement du matériel jamais remis (unitaire ou en lot) : informatique, jeton assistant seulement",
    "Supprimer du matériel"),
  // Lecture VM : ouverte aux assistants informatique a portee globale (tracee) ; ecriture VM reste au jeton outil.
  lecture("vm_lecture", "materiel", INFO,
    "Lire les machines virtuelles (informatique, portée globale, lecture tracée)", "Lire les machines virtuelles"),
  {
    cle: "vm_ecriture",
    domaine: "materiel",
    genre: "action",
    modeAssistant: "interdit",
    outilPermis: true,
    rolesAssistant: [],
    libelle: "Écrire la note des machines virtuelles et les importer, avec la lecture (jeton outil, portée globale)",
    court: "Noter les machines virtuelles",
  },
  // Droits EDR : jamais delegues a un assistant (carte d'attaque critique), jeton outil a portee globale uniquement.
  {
    cle: "edr_lecture",
    domaine: "materiel",
    genre: "lecture",
    modeAssistant: "interdit",
    outilPermis: true,
    rolesAssistant: [],
    libelle: "Lire les réglages et sources EDR (jeton outil, portée globale)",
    court: "Lire les sources EDR",
  },
  {
    cle: "edr_ecriture",
    domaine: "materiel",
    genre: "action",
    modeAssistant: "interdit",
    outilPermis: true,
    rolesAssistant: [],
    libelle: "Importer des fichiers CSV EDR et modifier les réglages (jeton outil, portée globale)",
    court: "Gérer les sources EDR",
  },
  {
    cle: "edr_changements_lecture",
    domaine: "materiel",
    genre: "lecture",
    modeAssistant: "interdit",
    outilPermis: true,
    rolesAssistant: [],
    libelle: "Lire les changements proposés par l'EDR : noms de machines (un nom de mobile peut contenir un nom de personne) et numéros de série (jeton outil, portée globale, lecture tracée)",
    court: "Lire les changements EDR",
  },

  // 3. Remises et chartes (5)
  lecture("remises_lecture", "remises", RH_INFO,
    "Lire les remises de matériel du périmètre (sans le nom du salarié)", "Lire les remises"),
  lecture("documents_lecture", "remises", RH_INFO,
    "Lire les PDF scellés signés (remises, restitutions, échanges) : droit sensible, nom et signature du salarié",
    "Lire les documents signés"),
  lecture("chartes_lecture", "remises", RH_INFO,
    "Lire les chartes informatiques du périmètre et télécharger leur PDF normalisé (fichier source réservé à un assistant informatique ; lecture tracée)",
    "Lire les chartes"),
  actionAssistant("remises_ecriture", "remises", INFO,
    "Créer des remises à signer et constater une non-restitution (informatique ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Créer des remises"),
  actionAssistant("chartes_ecriture", "remises", INFO,
    "Déposer ou archiver une charte informatique (informatique ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Gérer les chartes"),

  // 4. Tickets (14)
  lecture("tickets_lecture", "tickets", INFO, "Lire les tickets (droit sensible : textes libres)", "Lire les tickets"),
  lecture("tickets_interne", "tickets", INFO,
    "Lire les notes internes des tickets (et en ajouter pour un jeton outil doté aussi d'Écrire les tickets)",
    "Lire les notes internes"),
  lecture("pieces_jointes_tickets_lecture", "tickets", INFO,
    "Télécharger les pièces jointes de tickets (informatique, lecture tracée)", "Lire les pièces jointes"),
  lecture("compteurs_tickets_lecture", "tickets", INFO, "Lire les compteurs de tickets (informatique)", "Lire les compteurs de tickets"),
  lecture("stats_tickets_lecture", "tickets", INFO, "Lire les statistiques des tickets (informatique)", "Lire les statistiques des tickets"),
  lecture("tickets_securite_lecture", "tickets", INFO,
    "Lire les dossiers d'investigation sécurité des tickets (droit sensible : informatique uniquement, lecture tracée)",
    "Lire la sécurité des tickets"),
  lecture("correctifs_lecture", "tickets", INFO,
    "Lire la fiche des tickets de correctif de sécurité (droit sensible : lien, analyse, contournement ; lecture tracée) et les avis publics du CERT-FR proposés par la veille",
    "Lire les fiches et avis de correctif"),
  {
    cle: "edr_propositions_lecture",
    domaine: "tickets",
    genre: "lecture",
    modeAssistant: "direct",
    outilPermis: false,
    rolesAssistant: INFO,
    libelle: "Lire les propositions EDR des tickets de correctif (noms de machines et vulnérabilités : droit sensible, informatique uniquement, lecture tracée ; Kikan contrôle le jeton, pas l'utilisateur de l'assistant : réservé à l'assistant du service informatique, jamais dans l'assistant général)",
    court: "Lire les propositions EDR",
  },
  {
    cle: "tickets_ecriture",
    domaine: "tickets",
    genre: "action",
    modeAssistant: "interdit",
    outilPermis: true,
    rolesAssistant: INFO,
    libelle: "Écrire les tickets",
    court: "Écrire les tickets",
  },
  actionAssistant("tickets_suivi_ecriture", "tickets", INFO,
    "Changer le statut et commenter publiquement les tickets (informatique, jeton assistant seulement, chaque action validée dans Kikan)",
    "Suivre les tickets"),
  actionAssistant("tickets_edition", "tickets", INFO,
    "Modifier la nature, la criticité ou le matériel d'un ticket (informatique, jeton assistant seulement, chaque action validée dans Kikan)",
    "Modifier les tickets"),
  {
    cle: "tickets_proposition",
    domaine: "tickets",
    genre: "action",
    modeAssistant: "interdit",
    outilPermis: true,
    rolesAssistant: INFO,
    libelle: "Proposer la nature, la criticité et le titre d'un ticket qu'il a créé, sans le modifier (IA locale)",
    court: "Proposer une qualification",
  },
  {
    cle: "tickets_creation",
    domaine: "tickets",
    genre: "action",
    modeAssistant: "interdit",
    outilPermis: true,
    rolesAssistant: INFO,
    libelle: "Créer un ticket (sans le modifier, ni son statut, ses commentaires ou ses pièces jointes)",
    court: "Créer un ticket",
  },
  actionMixte("correctifs_ecriture", "tickets", INFO,
    "Modifier la fiche des tickets de correctif de sécurité, dont l'importance qui fixe l'échéance ; actualiser l'avis CERT-FR copié sur le ticket", "Modifier les fiches de correctif"),
  actionAssistant("correctifs_appareils_ecriture", "tickets", INFO,
    "Ajouter des appareils aux tickets de correctif et mettre à jour leur état (informatique, jeton assistant seulement, chaque action validée dans Kikan)",
    "Suivre les appareils"),
  actionAssistant("correctifs_deploiement_ecriture", "tickets", INFO,
    "Valider le déploiement général d'un ticket de correctif (informatique, jeton assistant seulement, chaque action validée dans Kikan)",
    "Déploiement général"),
  actionAssistant("correctifs_creation", "tickets", INFO,
    "Créer un ticket de correctif depuis un avis public du CERT-FR (informatique, portée globale, jeton assistant seulement, chaque action validée dans Kikan)",
    "Créer des correctifs depuis un avis"),
  actionAssistant("tickets_securite_ecriture", "tickets", INFO,
    "Qualifier et instruire les dossiers sécurité des tickets, écarter une suspicion (droit sensible, informatique ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Qualifier la sécurité des tickets"),
  actionAssistant("pieces_jointes_tickets_suppression", "tickets", INFO,
    "Supprimer définitivement des pièces jointes de tickets (hors tickets sensibles) : informatique, jeton assistant seulement",
    "Supprimer des pièces jointes"),

  // 5. Acces applicatifs et revues (8)
  lecture("applications_lecture", "acces", RH_INFO,
    "Lire le catalogue des applications et les accès applicatifs des salariés du périmètre (lecture tracée)",
    "Lire les accès applicatifs"),
  actionAssistant("applications_ecriture", "acces", RH_INFO,
    "Attribuer, modifier et retirer les accès applicatifs (RH ou informatique ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Gérer les accès applicatifs"),
  lecture("revues_lecture", "acces", TOUS_ROLES, "Lire les revues d'accès et leurs lignes (lecture tracée)", "Lire les revues d'accès"),
  lecture("revues_acces_lecture", "acces", TOUS_ROLES,
    "Lire le rapport des accès et les anomalies (noms des salariés, lecture tracée)", "Lire le rapport des accès"),
  lecture("revues_retraits_lecture", "acces", INFO,
    "Lire les retraits d'accès à faire (informatique, lecture tracée)", "Lire les retraits d'accès"),
  lecture("revues_periode_lecture", "acces", INFO,
    "Lire le réglage de la période de revue (informatique, portée globale)", "Lire la période de revue"),
  lecture("revues_rapport_lecture", "acces", INFO,
    "Lire le rapport d'une revue clôturée, vérifié contre son empreinte (informatique, lecture tracée)",
    "Lire les rapports de revue"),
  actionAssistant("revues_action", "acces", INFO,
    "Lancer une revue des accès et régler sa période : informatique, portée globale, jeton assistant seulement",
    "Gérer les revues"),

  // 6. Journal et rapports (7)
  lecture("recherche_lecture", "journal", TOUS_ROLES,
    "Rechercher le matériel et les salariés (tickets avec le droit Lire les tickets)", "Rechercher dans le parc"),
  lecture("stats_parc_lecture", "journal", TOUS_ROLES, "Lire les statistiques du parc"),
  lecture("previsions_lecture", "journal", TOUS_ROLES, "Lire les prévisions budgétaires agrégées", "Lire les prévisions"),
  lecture("detentions_lecture", "journal", TOUS_ROLES,
    "Lire le rapport de détention (noms des détenteurs, lecture tracée)", "Lire le rapport de détention"),
  lecture("audit_lecture", "journal", INFO,
    "Lire le journal d'audit et vérifier son intégrité (informatique, portée globale, lecture tracée)",
    "Lire et vérifier le journal d'audit"),
  lecture("rgpd_lecture", "journal", INFO,
    "Lire la conservation RGPD, l'état et l'aperçu de la purge (comptes seulement, informatique, portée globale)",
    "Lire l'état RGPD"),
  actionAssistant("rgpd_action", "journal", INFO,
    "Allonger les durées de conservation RGPD : informatique, portée globale, jeton assistant seulement",
    "Allonger la conservation RGPD"),

  // 7. Parametrage et exploitation (22)
  lecture("referentiels_lecture", "parametrage", RH_INFO,
    "Lire les référentiels (services, types de matériel, catégories de besoin, natures de ticket, entités du périmètre, postes)",
    "Lire les référentiels"),
  {
    cle: "postes_demande",
    domaine: "parametrage",
    genre: "action",
    modeAssistant: "demande",
    outilPermis: true,
    rolesAssistant: RH_INFO,
    libelle: "Demander l'ajout d'un poste (la liste ne change qu'après validation par l'informatique)",
    court: "Demander un poste",
  },
  actionAssistant("postes_validation", "parametrage", INFO,
    "Lister les demandes de poste et les accepter ou refuser, jamais sa propre demande (informatique, portée globale ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Valider les demandes de poste"),
  actionAssistant("postes_code_ecriture", "parametrage", INFO,
    "Changer le code d'un poste avec mise à jour en cascade des salariés (informatique, portée globale ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Changer le code d'un poste"),
  lecture("parametrage_lecture", "parametrage", INFO,
    "Lire le paramétrage global : paramètres des tickets, marques, modèles, coûts de remplacement, icône et modèle PDF (informatique, portée globale)",
    "Lire le paramétrage"),
  actionAssistant("parametrage_ecriture", "parametrage", INFO,
    "Modifier les référentiels, postes, gammes, applications, natures et paramètres de tickets, coûts, icône et modèle PDF (informatique, portée globale ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Modifier le paramétrage"),
  actionAssistant("parametrage_suppression", "parametrage", INFO,
    "Supprimer des éléments de référentiels, applications, coûts, icône ou modèle PDF (informatique, portée globale ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Supprimer du paramétrage"),
  actionAssistant("parametrage_fusion", "parametrage", INFO,
    "Fusionner des marques ou modèles du catalogue matériel, irréversible (informatique, portée globale ; refusé en 403 aux jetons outil sur /v1, non proposé aux outils par l'interface)",
    "Fusionner le catalogue"),
  lecture("entites_lecture", "parametrage", INFO,
    "Lister et lire les entités du périmètre : informatique, lecture tracée", "Lire les entités"),
  actionAssistant("entites_action", "parametrage", INFO,
    "Créer une entité, la renommer ou changer son état (ni code ni parente) : informatique, portée globale, jeton assistant seulement",
    "Créer des entités"),
  lecture("comptes_lecture", "parametrage", INFO,
    "Lister les comptes, minimisés (identifiant technique, rôle, actif, portée ; ni nom ni e-mail) : informatique, portée globale, lecture tracée",
    "Lire les comptes"),
  actionAssistant("comptes_action", "parametrage", INFO,
    "Désactiver un compte (jamais le sien ni le dernier compte informatique ; pas de réactivation) : informatique, portée globale, jeton assistant seulement",
    "Désactiver des comptes"),
  lecture("jetons_lecture", "parametrage", INFO,
    "Lister les jetons d'API, métadonnées seulement (jamais le secret ni le préfixe) : informatique, portée globale, lecture tracée",
    "Lire les jetons"),
  actionAssistant("jetons_action", "parametrage", INFO,
    "Révoquer un jeton d'API (définitif ; jamais le jeton appelant) : informatique, portée globale, jeton assistant seulement",
    "Révoquer des jetons"),
  lecture("exploitation_lecture", "parametrage", INFO,
    "Lire l'état du certificat, du stockage, des sauvegardes et la version (informatique, portée globale)",
    "Lire l'état d'exploitation"),
  actionAssistant("exploitation_action", "parametrage", INFO,
    "Tester le stockage et déposer les documents en attente : informatique, portée globale, jeton assistant seulement",
    "Agir sur le stockage"),
  lecture("emails_lecture", "parametrage", INFO,
    "Lire les réglages des e-mails et l'aperçu des rappels, sans adresses (informatique, portée globale)",
    "Lire les réglages e-mails"),
  actionAssistant("emails_action", "parametrage", INFO,
    "Régler les rappels, envoyer un e-mail de test à son propre compte et lancer un envoi : informatique, portée globale, jeton assistant seulement",
    "Agir sur les e-mails"),
  lecture("import_lecture", "parametrage", INFO,
    "Lire la description des imports, les derniers imports et simuler leur annulation (informatique)",
    "Lire les imports"),
  actionAssistant("import_action", "parametrage", INFO,
    "Importer un fichier et annuler un import : informatique, portée globale, jeton assistant seulement",
    "Importer"),
  lecture("connecteurs_lecture", "parametrage", INFO,
    "Lire l'état de GLPI, de l'annuaire LDAP et de la connexion Microsoft 365, sans secret ni adresse (informatique, portée globale)",
    "Lire l'état des connecteurs"),
  actionAssistant("connecteurs_action", "parametrage", INFO,
    "Régler, tester et synchroniser GLPI, tester l'annuaire LDAP et Microsoft 365 : informatique, portée globale, jeton assistant seulement",
    "Agir sur les connecteurs"),
];

const DROIT_PAR_CLE = new Map(CATALOGUE_DROITS.map((d) => [d.cle, d]));
const DOMAINE_PAR_ID = new Map(DOMAINES_DROITS.map((d) => [d.id, d.nom]));

export const droitLibelle = (cle) => {
  const d = DROIT_PAR_CLE.get(cle);
  return d ? t(`jetons.droit.${cle}.libelle`) : cle;
};

export const droitCourt = (cle) => {
  const d = DROIT_PAR_CLE.get(cle);
  if (!d) return cle;
  return d.court !== d.libelle ? t(`jetons.droit.${cle}.court`) : t(`jetons.droit.${cle}.libelle`);
};

export const domainesDroits = () => DOMAINES_DROITS.map((d) => ({ ...d, nom: t(`jetons.domaine.${d.id}`) }));

export const DROITS_API = CATALOGUE_DROITS.map((d) => (
  d.court !== d.libelle ? [d.cle, d.libelle, d.court] : [d.cle, d.libelle]
));

// Actions reservees a un humain dans l'interface Kikan (docs/api/couverture-v1.yml : exclu / hors /v1).
export const INTERDICTIONS_PERMANENTES = [
  { domaine: "salaries", cle: "compte_portail", court: "Créer un compte du portail salarié" },
  { domaine: "remises", cle: "signer_remise", court: "Signer une remise, une restitution ou un échange" },
  { domaine: "acces", cle: "decider_revue", court: "Décider une ligne de revue d'accès" },
  { domaine: "acces", cle: "cloturer_revue", court: "Clôturer une revue d'accès" },
  { domaine: "acces", cle: "valider_confirmation", court: "Valider ou refuser une carte de confirmation" },
  { domaine: "journal", cle: "purger_rgpd", court: "Purger définitivement (RGPD)" },
  { domaine: "parametrage", cle: "creer_jeton", court: "Créer ou modifier un jeton d'API" },
  { domaine: "parametrage", cle: "creer_compte", court: "Créer un compte, réinitialiser un mot de passe ou modifier la connexion" },
];

export const DROITS_PAR_DEFAUT = ["assets_lecture", "assets_ecriture", "referentiels_lecture"];

export const AIDE_REFERENTIELS = "Un outil lit les valeurs autorisées avant d'écrire. Aucune donnée personnelle.";

// 4 profils proposes a la question 1 de l'assistant de creation (maquette Nuit).
export const PROFILS_JETON = {
  parc: {
    id: "parc",
    titre: "Assistant parc",
    description: "Remet et renouvelle le matériel",
    usage: "assistant",
    roles: ["informatique"],
    globale: false,
    droits: [
      "assets_lecture", "fiche_materiel_lecture", "retours_stock_lecture", "renouvellements_lecture",
      "referentiels_lecture", "remises_lecture", "chartes_lecture", "tickets_lecture", "users_lecture",
      "assets_ecriture", "materiel_reforme", "remises_ecriture", "besoins_statut", "postes_demande",
    ],
  },
  rh: {
    id: "rh",
    titre: "Assistant RH",
    description: "Prépare les arrivées et départs",
    usage: "assistant",
    roles: ["rh"],
    globale: false,
    droits: [
      "users_lecture", "besoins_lecture", "remises_lecture", "chartes_lecture", "applications_lecture",
      "referentiels_lecture", "arrivees_ecriture", "depart_ecriture", "besoins_ecriture", "applications_ecriture",
    ],
  },
  audit: {
    id: "audit",
    titre: "Lecteur d'audit",
    description: "Consulte, n'écrit jamais",
    usage: "assistant",
    roles: ["informatique"],
    globale: true,
    droits: [
      "audit_lecture", "revues_lecture", "revues_acces_lecture", "revues_rapport_lecture", "rgpd_lecture",
      "stats_parc_lecture", "detentions_lecture", "users_lecture", "assets_lecture", "comptes_lecture",
    ],
  },
  mesure: {
    id: "mesure",
    titre: "Sur mesure",
    description: "Vous choisissez chaque droit",
    usage: "assistant",
    roles: ["informatique"],
    globale: false,
    droits: [],
  },
};

export const MODES = {
  strict: {
    titre: "Strict (recommandé)",
    aide: "Une valeur absente des listes (service, type de matériel) est refusée : la liste ne change jamais.",
  },
  souple: {
    titre: "Souple",
    aide: "Une valeur inconnue est ajoutée à la liste (comportement des jetons créés avant cette version).",
  },
};

export const AIDE_MODIFICATION = "Le mode reste modifiable après la création, depuis la liste des jetons.";

export const DUREE_MAX_JOURS = 365;
export const DUREE_PAR_DEFAUT_JOURS = 90;
export const LIBELLE_DUREE = `Durée de validité (jours, ${DUREE_MAX_JOURS} au plus)`;
export const AIDE_DUREE = "L'échéance ne se prolonge pas : à son terme, créez un nouveau jeton puis révoquez l'ancien.";

export const DUREES_PROPOSEES = [
  { cle: "30", jours: 30, titre: "30 jours", aide: "Essai ou mission courte." },
  { cle: "90", jours: 90, titre: "90 jours", aide: "Recommandé." },
  { cle: "365", jours: 365, titre: "1 an (365 jours)", aide: "Maximum autorisé. Au-delà de 90 jours, le score baisse." },
  { cle: "autre", jours: null, titre: "Autre durée (1 à 365 jours)", aide: "Choisissez le nombre exact de jours." },
];

function bornesDurees(durees) {
  const maxJours = Number.isInteger(durees?.jeton_duree_max_jours) && durees.jeton_duree_max_jours >= 1
    ? Math.min(DUREE_MAX_JOURS, durees.jeton_duree_max_jours)
    : DUREE_MAX_JOURS;
  const brutDefaut = Number.isInteger(durees?.jeton_duree_defaut_jours) && durees.jeton_duree_defaut_jours >= 1
    ? durees.jeton_duree_defaut_jours
    : DUREE_PAR_DEFAUT_JOURS;
  const defautJours = Math.min(brutDefaut, maxJours);
  const confMin = Number.isInteger(durees?.confirmation_validite_min) && durees.confirmation_validite_min >= 1
    ? durees.confirmation_validite_min
    : 5;
  const delegMin = Number.isInteger(durees?.delegation_duree_max_min) && durees.delegation_duree_max_min >= 1
    ? durees.delegation_duree_max_min
    : 30;
  return { maxJours, defautJours, confMin, delegMin };
}

export const cleMode = (strict) => t(strict ? "jetons.mode.strict" : "jetons.mode.souple");

export const modeJeton = (m) => ({
  titre: t(`jetons.mode.${m}.titre`),
  aide: t(`jetons.mode.${m}.aide`),
});

export const profilJeton = (id) => {
  const p = PROFILS_JETON[id] || PROFILS_JETON.mesure;
  return { ...p, titre: t(`jetons.profil.${p.id}.titre`), description: t(`jetons.profil.${p.id}.description`) };
};

export const dureesProposees = (durees = null) => {
  const { maxJours, defautJours } = bornesDurees(durees);
  const candidats = [...new Set([30, defautJours, maxJours].filter((j) => j >= 1 && j <= maxJours))].sort((a, b) => a - b);
  const options = candidats.map((jours) => {
    const cle = String(jours);
    if (jours === 365 && maxJours === 365) {
      return {
        cle,
        jours,
        titre: t("jetons.duree.365.titre"),
        aide: tn("jetons.duree.max.aide", defautJours),
      };
    }
    const titre = tn("jetons.commun.jours", jours);
    let aide;
    if (jours === defautJours) {
      aide = t("jetons.duree.90.aide");
    } else if (jours === maxJours) {
      aide = tn("jetons.duree.max.aide", defautJours);
    } else {
      aide = t("jetons.duree.30.aide");
    }
    return { cle, jours, titre, aide };
  });
  options.push({
    cle: "autre",
    jours: null,
    titre: tn("jetons.duree.autre.titre", maxJours),
    aide: t("jetons.duree.autre.aide"),
  });
  return options;
};

export const usageJeton = (u) => ({
  titre: t(`jetons.usage.${u}.titre`),
  aide: t(`jetons.usage.${u}.aide`),
});

export const rolesDelegants = () => ROLES_DELEGANTS.map(([r]) => [r, t(`jetons.role.${r}`)]);

export const hebergementJeton = (h) => ({
  titre: t(`jetons.heberg.${h}.titre`),
  aide: t(`jetons.heberg.${h}.aide`),
});

export const aideModification = () => t("jetons.aide.modification");
export const aideDuree = () => t("jetons.duree.aide");
export const aideAssistant = (durees = null) => {
  const { confMin, delegMin } = bornesDurees(durees);
  return tn("jetons.aide.assistant", confMin, { delegMin });
};
export const aideSensUnique = () => t("jetons.aide.sens_unique");
export const aideAdresses = () => t("jetons.aide.adresses");
export const conversionSansDroit = () => t("jetons.conversion_sans_droit");

export const libelleDroits = (droits) => (droits || []).map((cle) => droitCourt(cle)).join(", ");

export function confirmationMode(nom, versStrict) {
  if (versStrict) {
    return {
      title: t("jetons.confirm_mode.strict.titre", { nom }),
      message: t("jetons.confirm_mode.strict.msg", { aide: t("jetons.mode.strict.aide") }),
      confirmLabel: t("jetons.confirm_mode.strict.btn"),
      danger: false,
    };
  }
  return {
    title: t("jetons.confirm_mode.souple.titre", { nom }),
    message: t("jetons.confirm_mode.souple.msg", { aide: t("jetons.mode.souple.aide") }),
    confirmLabel: t("jetons.confirm_mode.souple.btn"),
    danger: true,
  };
}

export const USAGES = {
  assistant: {
    titre: "Assistant qui agit pour une personne connectée",
    aide: "toute écriture attend la validation de cette personne dans Kikan.",
  },
  outil: {
    titre: "Outil automatique (import, inventaire)",
    aide: "écrit directement, dans ses droits et son périmètre.",
  },
};

export const ROLES_DELEGANTS = [
  ["rh", "Rôle RH"],
  ["informatique", "Rôle informatique"],
  ["lecture", "Rôle lecture (lectures complémentaires)"],
];

export const AIDE_ASSISTANT = "L'assistant ne voit et ne propose que ce que le jeton et la personne ont le droit de faire, dans leurs deux "
  + "périmètres. Confirmation valable 5 minutes, délégation 30 minutes au plus (fixés, non réglables). Un jeton ne peut jamais valider.";

export const AIDE_SENS_UNIQUE = "Un jeton « outil » peut passer en « assistant » ; l'inverse est impossible (créer un nouveau jeton). "
  + "Les jetons existants restent « outil ».";

// Vrai si l'interface ne propose pas ce droit pour cet usage et ces roles delegants :
// POST /integrations/tokens accepte tout DROITS, mais /v1 refuse en 403 toutes les routes de ce droit pour cet usage/role.
export function droitImpossible(cle, usage, roles = null) {
  const droit = DROIT_PAR_CLE.get(cle);
  if (!droit) return true;
  if (usage === "outil") return !droit.outilPermis;
  if (usage === "assistant") {
    if (droit.modeAssistant === "interdit") return true;
    if (Array.isArray(roles) && roles.length > 0) {
      return !roles.some((r) => droit.rolesAssistant.includes(r));
    }
    return false;
  }
  return false;
}

export const droitsAttribuables = (usage = "assistant", roles = null) => CATALOGUE_DROITS.filter(
  (d) => !droitImpossible(d.cle, usage, roles),
);

export const nbDroitsAttribuables = (usage = "assistant", roles = null) => droitsAttribuables(usage, roles).length;

export const droitsUtilisables = (droits, usage, roles = null) => (droits || []).filter(
  (cle) => !droitImpossible(cle, usage, roles),
);

export function libelleDroit(cle, libelle, usage) {
  const droit = DROIT_PAR_CLE.get(cle);
  if (cle === "tickets_interne" && usage === "assistant" && !libelle) {
    return t("jetons.droit.tickets_interne_assistant");
  }
  const base = libelle || (droit ? droitLibelle(cle) : cle);
  if (usage !== "assistant") return base;
  if (droit?.modeAssistant === "confirmation") return t("jetons.droit.suffixe_validation", { libelle: base });
  if (droit?.modeAssistant === "interdit") return t("jetons.droit.suffixe_interdit_assistant", { libelle: base });
  return base;
}

export function libelleCaseDroit(droit, usage) {
  if (droit.cle === "tickets_interne" && usage === "outil") {
    return t("jetons.droit.tickets_interne_outil_case");
  }
  const court = droitCourt(droit.cle);
  if (usage === "assistant" && droit.modeAssistant === "confirmation") {
    return t("jetons.droit.suffixe_validation", { libelle: court });
  }
  if (usage === "assistant" && droit.modeAssistant === "demande") {
    return t("jetons.droit.suffixe_demande", { libelle: court });
  }
  return court;
}

// Regroupe une liste d'elements { domaine, court } par domaine dans l'ordre metier.
function grouperParDomaine(elements) {
  const parDomaine = new Map();
  for (const el of elements) {
    const liste = parDomaine.get(el.domaine) || [];
    liste.push(el.court);
    parDomaine.set(el.domaine, liste);
  }
  return DOMAINES_DROITS
    .filter((d) => parDomaine.has(d.id))
    .map((d) => ({ id: d.id, nom: t(`jetons.domaine.${d.id}`), droits: parDomaine.get(d.id) }));
}

export function cartesPermissions(droits, usage = "assistant", roles = null) {
  const effectifs = new Set(droitsUtilisables(droits, usage, roles));
  const outilEcritNotesInternes = usage === "outil"
    && effectifs.has("tickets_interne")
    && effectifs.has("tickets_ecriture");
  const lectures = [];
  const actions = [];
  for (const d of CATALOGUE_DROITS) {
    if (!effectifs.has(d.cle)) continue;
    const traduit = { ...d, libelle: droitLibelle(d.cle), court: droitCourt(d.cle) };
    if (d.cle === "tickets_interne" && outilEcritNotesInternes) {
      actions.push({ ...traduit, genre: "action", court: t("jetons.droit.tickets_interne_action") });
    } else if (d.genre === "lecture") {
      lectures.push(traduit);
    } else {
      actions.push(traduit);
    }
  }
  const interdits = INTERDICTIONS_PERMANENTES.map((i) => ({ ...i, court: t(`jetons.interdit.${i.cle}`) }));
  return {
    lecture: { total: lectures.length, groupes: grouperParDomaine(lectures), droits: lectures },
    action: { total: actions.length, groupes: grouperParDomaine(actions), droits: actions },
    jamais: {
      groupes: grouperParDomaine(interdits),
      droits: interdits,
    },
  };
}

export function formulairePourUsage(form, usage) {
  const versAssistant = usage === "assistant";
  const roles = versAssistant ? (form.roles?.length ? form.roles : ["informatique"]) : [];
  const baseDroits = versAssistant
    ? form.droits
    : (form.profil && form.profil !== "mesure" ? DROITS_PAR_DEFAUT : form.droits);
  return {
    ...form,
    usage,
    profil: versAssistant ? form.profil : "mesure",
    roles,
    strict: versAssistant ? true : form.strict,
    droits: droitsUtilisables(baseDroits, usage, versAssistant ? roles : null),
  };
}

export function appliquerProfilJeton(form, idProfil) {
  const profil = PROFILS_JETON[idProfil] || PROFILS_JETON.mesure;
  return {
    ...form,
    profil: profil.id,
    usage: profil.usage,
    roles: [...profil.roles],
    globale: Boolean(profil.globale),
    entites: profil.globale ? [] : form.entites,
    strict: true,
    droits: [...profil.droits],
  };
}

export function formulaireInitialJeton(durees = null) {
  const { defautJours } = bornesDurees(durees);
  return appliquerProfilJeton({
    etape: 1,
    nom: "",
    source: "api",
    profil: "parc",
    usage: "assistant",
    roles: ["informatique"],
    droits: [],
    globale: false,
    entites: [],
    strict: true,
    hebergement: "local",
    ips: "",
    dureeChoix: String(defautJours),
    jours: defautJours,
  }, "parc");
}

export const adressesDepuisTexte = (texte) => String(texte || "").split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);

export const joursValides = (jours, maxJours = DUREE_MAX_JOURS) => {
  const n = Number(jours);
  return Number.isInteger(n) && n >= 1 && n <= maxJours;
};

function lectureExigeDroitComplementaire(usage, roles, droits) {
  if (usage !== "assistant" || !(roles || []).includes("lecture")) return false;
  return !CATALOGUE_DROITS.some(
    (d) => d.rolesAssistant.includes("lecture") && (droits || []).includes(d.cle),
  );
}

// Calcul des 7 points de verification et du score de preparation (0 a 100 %).
export function verifierPreparationJeton(form, durees = null) {
  const { maxJours, defautJours } = bornesDurees(durees);
  const nom = String(form.nom || "").trim();
  const source = String(form.source || "api").trim();
  const roles = form.usage === "assistant" ? (form.roles || []) : null;
  const effectifs = droitsUtilisables(form.droits, form.usage, roles);
  const nb = effectifs.length;
  const actions = effectifs.filter((cle) => DROIT_PAR_CLE.get(cle)?.genre === "action");
  const ips = adressesDepuisTexte(form.ips);
  const dureeOk = joursValides(form.jours, maxJours);
  const roleOk = nom.length >= 3 && nom.length <= 60
    && REGEX_SOURCE_JETON.test(source) && source.length >= 2 && source.length <= 30
    && (form.usage !== "assistant" || roles.length > 0);
  const perimOk = Boolean(form.globale || (form.entites && form.entites.length > 0));
  const droitsRequisOk = nb >= 1 && !lectureExigeDroitComplementaire(form.usage, roles, effectifs);
  const reseauRequisOk = form.hebergement !== "local" || ips.length > 0;

  const items = [
    {
      id: "role",
      libelle: t("jetons.verif.role"),
      ok: roleOk,
      requis: true,
    },
    {
      id: "perim",
      libelle: t("jetons.verif.perim"),
      ok: perimOk,
      requis: true,
    },
    {
      id: "droits",
      libelle: t("jetons.verif.droits", { nb }),
      ok: droitsRequisOk && nb <= 20,
      requis: !droitsRequisOk,
    },
    {
      id: "confirm",
      libelle: form.usage === "assistant"
        ? t("jetons.verif.confirm_assistant")
        : t("jetons.verif.confirm_outil"),
      ok: form.usage === "assistant" || (Boolean(form.strict) && actions.length === 0),
      requis: false,
    },
    {
      id: "heberg",
      libelle: t("jetons.verif.heberg"),
      ok: form.hebergement === "local",
      requis: false,
    },
    {
      id: "reseau",
      libelle: t("jetons.verif.reseau"),
      ok: ips.length > 0,
      requis: form.hebergement === "local" && ips.length === 0,
    },
    {
      id: "duree",
      libelle: t("jetons.verif.duree", {
        defaut: tn("jetons.commun.jours", defautJours),
        max: tn("jetons.commun.jours", maxJours),
      }),
      ok: dureeOk && Number(form.jours) <= defautJours,
      requis: !dureeOk,
    },
  ];

  const nbValides = items.filter((x) => x.ok).length;
  const score = Math.round((nbValides / items.length) * 100);
  const requisOk = roleOk && perimOk && droitsRequisOk && reseauRequisOk && dureeOk;
  let mot = t("jetons.verif.mot_incomplet");
  if (requisOk && score >= 85) mot = t("jetons.verif.mot_pret");
  else if (requisOk && score >= 60) mot = t("jetons.verif.mot_presque");

  return { items, nbValides, score, mot, requisOk };
}

export function erreurEtapeJeton(form, etape, durees = null) {
  const { maxJours } = bornesDurees(durees);
  const nom = String(form.nom || "").trim();
  const source = String(form.source || "api").trim();
  if (etape === 1) {
    if (nom.length < 3 || nom.length > 60) {
      return t("jetons.err.nom");
    }
    if (!REGEX_SOURCE_JETON.test(source) || source.length < 2 || source.length > 30) {
      return t("jetons.err.source");
    }
    if (form.usage === "assistant" && (!form.roles || form.roles.length === 0)) {
      return t("jetons.err.roles");
    }
  }
  if (etape === 2 && !form.globale && (!form.entites || form.entites.length === 0)) {
    return t("jetons.err.perimetre");
  }
  if (etape === 3) {
    const roles = form.usage === "assistant" ? form.roles : null;
    const effectifs = droitsUtilisables(form.droits, form.usage, roles);
    if (effectifs.length === 0) {
      return t("jetons.err.droits_vide");
    }
    if (lectureExigeDroitComplementaire(form.usage, form.roles, effectifs)) {
      return t("jetons.err.droits_lecture");
    }
  }
  if (etape === 4 && form.hebergement === "local" && adressesDepuisTexte(form.ips).length === 0) {
    return t("jetons.err.ips");
  }
  if (etape === 5 && !joursValides(form.jours, maxJours)) {
    return tn("jetons.err.duree", maxJours);
  }
  return null;
}

export function simulerActionJeton(form, cas, durees = null) {
  const { confMin, delegMin } = bornesDurees(durees);
  if (cas === "interdit") {
    return {
      pastilles: [
        { genre: "simulation", texte: t("jetons.sim.pastille_simulation") },
        { genre: "refus", texte: t("jetons.sim.pastille_refus_interdit") },
      ],
      action: t("jetons.interdit.purger_rgpd"),
      domaine: t("jetons.domaine.journal"),
      message: t("jetons.sim.msg_interdit"),
    };
  }
  const cartes = cartesPermissions(form.droits, form.usage, form.usage === "assistant" ? form.roles : null);
  const premiere = cartes.action.droits[0];
  if (!premiere) {
    return {
      pastilles: [
        { genre: "simulation", texte: t("jetons.sim.pastille_simulation") },
        { genre: "refus", texte: t("jetons.sim.pastille_refus_droit") },
      ],
      action: null,
      domaine: null,
      message: t("jetons.sim.msg_lecture"),
    };
  }
  const nomDomaine = t(`jetons.domaine.${premiere.domaine}`) || DOMAINE_PAR_ID.get(premiere.domaine) || premiere.domaine;
  if (form.usage === "assistant") {
    return {
      pastilles: [
        { genre: "simulation", texte: t("jetons.sim.pastille_simulation") },
        { genre: "confirm", texte: t("jetons.sim.pastille_confirm") },
        { genre: "apercu", texte: t("jetons.sim.pastille_apercu") },
      ],
      action: premiere.court,
      domaine: nomDomaine,
      message: tn("jetons.sim.msg_assistant", confMin, { delegMin }),
    };
  }
  return {
    pastilles: [
      { genre: "simulation", texte: t("jetons.sim.pastille_simulation") },
      { genre: "apercu", texte: t("jetons.sim.pastille_apercu") },
    ],
    action: premiere.court,
    domaine: nomDomaine,
    message: t("jetons.sim.msg_outil", { mode: cleMode(form.strict) }),
  };
}

export const HEBERGEMENTS = {
  local: {
    titre: "En local",
    aide: "Sur votre réseau, lié aux adresses IP ou plages CIDR autorisées. Recommandé.",
  },
  externe: {
    titre: "Externe",
    aide: "Hors de votre réseau ou chez un prestataire tiers. Nécessite l'avis du DPO.",
  },
};

export const AIDE_ADRESSES = "Adresses IP ou réseaux autorisés, séparés par des virgules ou des espaces (ex. 192.0.2.10, "
  + "192.0.2.0/28, fd00::12). Obligatoire pour un jeton local. Une fois enregistrés, l'hébergement et les adresses ne peuvent "
  + "qu'être restreints : pour élargir, créez un nouveau jeton.";

export const libelleReseau = (jeton) => {
  const heb = jeton.hebergement === "local"
    ? t("jetons.heberg.local_court")
    : jeton.hebergement === "externe"
      ? t("jetons.heberg.externe_court")
      : jeton.hebergement;
  return jeton.ips_autorisees?.length
    ? t("jetons.reseau.avec_ips", { hebergement: heb, ips: jeton.ips_autorisees.join(", ") })
    : t("jetons.reseau.toute_adresse", { hebergement: heb });
};

export const confirmationReseau = (nom) => ({
  title: t("jetons.confirm_reseau.titre", { nom }),
  message: t("jetons.confirm_reseau.msg"),
  confirmLabel: t("jetons.confirm_reseau.btn"),
});

export const CONVERSION_SANS_DROIT = "Ce jeton n'aurait plus aucun droit utilisable par un assistant : créez plutôt un nouveau jeton assistant.";

// Passage outil -> assistant d'un jeton existant : seuls les droits compatibles avec un assistant (selon les roles possibles) comptent.
export function bilanConversion(droits) {
  const utilisables = droitsUtilisables(droits, "assistant", ["informatique"]);
  const perdus = (droits || []).filter((d) => !utilisables.includes(d));
  return { possible: utilisables.length > 0, perdus };
}

// Roles delegants reellement autorises par le serveur pour convertir un jeton existant (integrations._verifier_usage).
export function rolesDelegantsPermis(droits) {
  const utilisables = droitsUtilisables(droits, "assistant", ["informatique"]);
  return rolesDelegants().filter(([role]) => {
    if (role !== "lecture") return true;
    return CATALOGUE_DROITS.some((d) => d.rolesAssistant.includes("lecture") && utilisables.includes(d.cle));
  });
}

export const libelleRoles = (roles) => (roles || [])
  .map((r) => (["rh", "informatique", "lecture"].includes(r) ? t(`jetons.role_court.${r}`) : r))
  .join(", ");

export function confirmationUsage(nom, etaitSouple, droitsPerdus = []) {
  const perdus = droitsPerdus.length
    ? t("jetons.confirm_usage.perdus", { droits: libelleDroits(droitsPerdus) }) : "";
  return {
    title: t("jetons.confirm_usage.titre", { nom }),
    message: t("jetons.confirm_usage.msg", {
      aide: t("jetons.usage.assistant.aide"),
      suite: etaitSouple ? t("jetons.confirm_usage.suite_strict") : t("jetons.confirm_usage.suite_point"),
      perdus,
    }),
    confirmLabel: t("jetons.confirm_usage.btn"),
    danger: false,
  };
}
