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

// Confirmation prouvee (lot 0c-2) : textes et calculs de la carte rendue par Kikan, de la liste "A valider" et du recu.
// Le serveur fait foi (statut, motif, empreinte, contenu) ; ces fonctions ne font qu'expliquer ce qu'il renvoie.

export const DUREE_CONFIRMATION_MIN = 5;
export const DUREE_DELEGATION_MIN = 30;
export const ALERTE_SECONDES = 60;

// Libelle du bouton = son effet (jamais "OK").
const BOUTONS = {
  "users.creer": "Valider et créer le salarié",
  "users.completer": "Valider et compléter la fiche",
  "assets.creer": "Valider et créer le matériel",
  "assets.modifier": "Valider et modifier le matériel",
  "users.lier": "Valider et lier la fiche salarié",
  "assets.lier": "Valider et lier le matériel",
  "arrivees.creer": "Valider et enregistrer l'arrivée",
  "corrections.salarie": "Valider et corriger la fiche",
  "besoins.creer": "Valider et créer le besoin",
  "statuts.besoin": "Valider et changer le statut",
  "departs.declarer": "Valider et déclarer le départ",
  "clotures.depart": "Valider et clôturer le départ",
  "remises.creer": "Valider et créer la remise",
  "non_restitutions.constater": "Valider et constater la non-restitution",
  "acces.attribuer": "Valider et enregistrer l'accès",
  "retraits_acces.retirer": "Valider et retirer l'accès",
  "echeances.reporter": "Valider et reporter l'échéance",
  "application_creation.creer": "Valider et créer l'application",
  "application_modification.modifier": "Valider et modifier l'application",
  "application_suppression.supprimer": "Valider et supprimer l'application",
  "nature_creation.creer": "Valider et créer la nature",
  "nature_modification.modifier": "Valider et modifier la nature",
  "parametres_tickets.modifier": "Valider et enregistrer les paramètres",
  "liste_creation.creer": "Valider et ajouter au référentiel",
  "liste_modification.modifier": "Valider et modifier le référentiel",
  "liste_suppression.supprimer": "Valider et supprimer du référentiel",
  "categorie_gammes.modifier": "Valider et enregistrer les gammes",
  "fusion_catalogue.fusionner": "Valider et fusionner le catalogue",
  "cout_remplacement.enregistrer": "Valider et enregistrer le coût",
  "cout_suppression.supprimer": "Valider et supprimer le coût",
  "poste_demande_acceptation.accepter": "Valider et accepter la demande de poste",
  "poste_demande_refus.refuser": "Valider et refuser la demande de poste",
  "poste_creation.creer": "Valider et créer le poste",
  "poste_modification.modifier": "Valider et modifier le poste",
  "poste_code.changer": "Valider et changer le code du poste",
  "postes_import.importer": "Valider et importer les postes",
  "icone_modification.modifier": "Valider et enregistrer l'icône",
  "icone_suppression.supprimer": "Valider et supprimer l'icône",
  "pdf_modele.modifier": "Valider et enregistrer le modèle PDF",
  "pdf_logo_modification.modifier": "Valider et enregistrer le logo PDF",
  "pdf_logo_suppression.supprimer": "Valider et supprimer le logo PDF",
  "charte_depot.deposer": "Valider et déposer la charte",
  "charte_archivage.archiver": "Valider et archiver la charte",
  "ticket_securite_niveau.qualifier": "Valider et qualifier la sécurité du ticket",
  "ticket_securite_dossier.modifier": "Valider et mettre à jour le dossier sécurité",
  "stockage_test.tester": "Valider et tester le stockage",
  "stockage_pj_test.tester": "Valider et tester le stockage des pièces jointes",
  "horodatage_test.lancer": "Valider et lancer le test de l'autorité de temps",
  "stockage_sync.lancer": "Valider et déposer les documents en attente",
  "stockage_pj_sync.lancer": "Valider et déposer les pièces jointes en attente",
  "emails_reglages.modifier": "Valider et modifier les rappels",
  "emails_test.envoyer": "Valider et m'envoyer un e-mail de test",
  "emails_cycle.lancer": "Valider et lancer l'envoi des e-mails",
  "import_fichier.importer": "Valider et importer le fichier",
  "import_annulation.annuler": "Valider et annuler l'import",
  "glpi_reglages.modifier": "Valider et modifier le connecteur GLPI",
  "glpi_test.tester": "Valider et tester la connexion à GLPI",
  "glpi_import.lancer": "Valider et importer depuis GLPI",
  "glpi_export.lancer": "Valider et exporter vers GLPI",
  "ldap_test.tester": "Valider et tester l'annuaire LDAP",
  "webhooks_test.tester": "Valider et envoyer un événement de test",
  "sso_test.tester": "Valider et tester la configuration Microsoft 365",
  "revue_creation.lancer": "Valider et lancer la revue des accès",
  "revue_periode.modifier": "Valider et modifier la période de revue",
  "revue_periode_application.modifier": "Valider et modifier la période de l'application",
  "rgpd_conservation.allonger": "Valider et allonger les durées de conservation",
  "entite_creation.creer": "Valider et créer l'entité",
  "salarie_suppression.supprimer": "Valider et supprimer le salarié",
  "salaries_suppression_lot.supprimer": "Valider et supprimer les salariés",
  "materiel_suppression.supprimer": "Valider et supprimer le matériel",
  "materiel_suppression_lot.supprimer": "Valider et supprimer les matériels",
  "materiel_reforme_lot.reformer": "Valider et réformer les matériels",
  "piece_jointe_suppression.supprimer": "Valider et supprimer la pièce jointe",
  "entite_modification.modifier": "Valider et modifier l'entité",
  "jeton_revocation.revoquer": "Valider et révoquer le jeton (définitif)",
  "compte_desactivation.desactiver": "Valider et désactiver le compte",
};

export function libelleBouton(operation) {
  return BOUTONS[operation] || "Valider et enregistrer";
}

// Message de la carte une fois la demande traitee : rien n'a ete ecrit, sauf pour "validee".
const MOTIFS = {
  remplacee: "Cette demande a été remplacée par une demande corrigée : ouvrez la plus récente.",
  delegation_terminee: "La conversation avec l'assistant est terminée : demandez-lui de préparer à nouveau la demande.",
  session_fermee: "Cette demande a été préparée dans une autre session : demandez à l'assistant de la préparer à nouveau.",
  empreinte_differente: "Le contenu a changé depuis son affichage : demandez à l'assistant de la préparer à nouveau.",
  droit_retire: "Vous n'avez plus le droit de faire cette action.",
  perimetre_retire: "Cet élément est hors de votre périmètre.",
  situation_modifiee: "La situation a changé depuis la préparation : demandez à l'assistant de la préparer à nouveau.",
  action_echouee: "L'action a échoué (stockage ou serveur d'e-mails injoignable, par exemple) : vérifiez la configuration à l'écran.",
};

// Etat affiche dans le bandeau de la carte. Classe propre au bandeau (etat-carte), pas les badges generiques : ceux-ci
// prennent la couleur du fond du bandeau et ne s'en distinguent plus (contraste WCAG 1.4.3 et 1.4.11, voir styles.css).
export function etatCarte(statut, motif) {
  switch (statut) {
    case "en_attente":
      return { titre: "En attente de votre décision", classe: "etat-carte en-attente", texte: null };
    case "validee":
      return { titre: "Validée", classe: "etat-carte validee", texte: "Écrit par Kikan au moment du clic." };
    case "refusee":
      return { titre: "Refusée", classe: "etat-carte refusee", texte: "Vous avez refusé cette demande. Rien n'a été écrit." };
    case "expiree":
      return { titre: "Expirée", classe: "etat-carte expiree", texte: "Cette demande a expiré : demandez à l'assistant de la préparer à nouveau. Rien n'a été écrit." };
    case "annulee":
      return { titre: "Annulée", classe: "etat-carte annulee", texte: `${MOTIFS[motif] || "Cette demande a été annulée."} Rien n'a été écrit.` };
    default:
      return { titre: statut || "Inconnue", classe: "etat-carte", texte: "Rien n'a été écrit." };
  }
}

// Une demande en attente dont l'heure d'expiration est passee est montree expiree, sans attendre le serveur.
export function statutAffiche(statut, expireLe, maintenantMs) {
  if (statut !== "en_attente") return statut;
  return secondesRestantes(expireLe, maintenantMs) <= 0 ? "expiree" : statut;
}

// Horodatage du serveur (UTC sans fuseau) en millisecondes.
export function instantUtc(valeur) {
  if (!valeur) return NaN;
  const s = String(valeur).trim().replace(" ", "T");
  return Date.parse(/[zZ]|[+-]\d{2}:?\d{2}$/.test(s) ? s : `${s}Z`);
}

export function secondesRestantes(expireLe, maintenantMs) {
  const fin = instantUtc(expireLe);
  if (Number.isNaN(fin)) return 0;
  return Math.max(0, Math.floor((fin - maintenantMs) / 1000));
}

export function compteARebours(secondes) {
  const s = Math.max(0, Math.floor(secondes));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// Heure locale HH:MM:SS d'un horodatage du serveur.
export function heure(valeur) {
  const t = instantUtc(valeur);
  if (Number.isNaN(t)) return "-";
  const d = new Date(t);
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");
}

export const NON_RENSEIGNE = "non renseigné";

// Caracteres invisibles qui pourraient changer la lecture d'une valeur : controles C0 et C1 (sauts de ligne, tabulations...),
// marques et forcages de sens d'ecriture (U+200E, U+200F, U+061C, U+202A a U+202E, U+2066 a U+2069), espaces et jointures
// sans chasse, separateurs de ligne et de paragraphe, indicateur d'ordre des octets.
const INVISIBLES = /[\u0000-\u001F\u007F-\u009F\u061C\u200B-\u200F\u2028-\u202E\u2060-\u2064\u2066-\u206F\uFEFF]/g;

// Valeur du recapitulatif telle qu'affichee : chaque caractere invisible devient un repere lisible [U+XXXX]. Un assistant ne
// peut ainsi ni retourner visuellement un e-mail ou un numero de serie (U+202E), ni simuler une autre ligne du tableau
// (saut de ligne). Le texte reste brut (jamais interprete comme du HTML) et isole par <bdi> a l'affichage.
export function valeurAffichee(valeur) {
  return String(valeur).replace(INVISIBLES, (c) => `[U+${c.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}]`);
}

// Recapitulatif : modification si le serveur a joint les valeurs actuelles ("avant") ; "valeur" est alors celle que la fiche
// aura REELLEMENT apres le clic. Trois groupes : les champs ecrits, les valeurs proposees que Kikan n'ecrira pas (ignoree,
// toujours visibles), les champs inchanges (repliables).
export function estModification(recapitulatif) {
  return (recapitulatif || []).some((l) => Object.prototype.hasOwnProperty.call(l, "avant"));
}

export function separerChamps(recapitulatif) {
  const changes = [];
  const ignorees = [];
  const inchanges = [];
  for (const l of recapitulatif || []) (l.ignoree ? ignorees : l.avant === l.valeur ? inchanges : changes).push(l);
  return { changes, ignorees, inchanges };
}

// Titre du groupe des valeurs proposees non ecrites : un materiel est lie tel quel ; une fiche salarie n'est que completee.
// Une ligne avec un motif du serveur (e-mail deja utilise par une autre fiche) : titre general, motif sur chaque ligne.
export function titreIgnorees(operation, lignes = []) {
  if (operation === "assets.lier") return "Valeurs proposées non écrites : le matériel existant est lié sans modification";
  return lignes.some((l) => l.motif)
    ? "Valeurs proposées non écrites : la fiche garde sa valeur"
    : "Valeurs proposées non écrites : champ déjà renseigné, la fiche garde sa valeur";
}

export function motifIgnoree(ligne) {
  return ligne.motif || "Champ déjà renseigné";
}

// Empreinte groupee par 4 pour la lecture (forme courte du serveur : 8 premiers ... 4 derniers).
export function empreinteLisible(hex) {
  return String(hex || "").replace(/(.{4})(?=.)/g, "$1 ");
}

const GENRES_CONNECTEURS = new Set(["glpi_reglages", "glpi_test", "glpi_import", "glpi_export", "ldap_test", "sso_test",
  "webhooks_test"]);
const GENRES_EXPLOITATION = new Set(["stockage_test", "horodatage_test", "stockage_pj_test", "stockage_sync", "stockage_pj_sync",
  "emails_reglages", "emails_test", "emails_cycle"]);
const GENRES_LOTS_SUPPRESSION = new Set(["salaries_suppression_lot", "materiel_suppression_lot", "materiel_reforme_lot"]);
const GENRES_PARAMETRAGE = new Set(["application_creation", "application_modification", "application_suppression",
  "nature_creation", "nature_modification", "parametres_tickets", "liste_creation", "liste_modification",
  "liste_suppression", "categorie_gammes", "fusion_catalogue", "cout_remplacement", "cout_suppression",
  "poste_demande_acceptation", "poste_demande_refus", "poste_creation", "poste_modification",
  "poste_code", "postes_import"]);

// Lien vers l'element ecrit (aucune donnee personnelle dans l'adresse : seulement l'identifiant Kikan).
export function lienReference(operation, reference) {
  if (!reference) return null;
  if (operation === "users.creer" || operation === "arrivees.creer") return { to: `/arrivee/${reference}`, texte: "Ouvrir le parcours d'arrivée" };
  if (operation && operation.startsWith("assets.")) return { to: `/materiel?asset=${reference}`, texte: "Ouvrir la fiche du matériel" };
  if (operation && (operation.startsWith("users.") || operation.startsWith("corrections."))) return { to: "/utilisateurs", texte: "Ouvrir la liste des salariés" };
  if (operation === "besoins.creer" || operation === "statuts.besoin") return { to: "/besoins", texte: "Ouvrir la page Besoins" };
  if (operation === "departs.declarer" || operation === "clotures.depart") return { to: `/depart/${reference}`, texte: "Ouvrir le parcours de départ" };
  if (operation === "remises.creer" || operation === "non_restitutions.constater") return { to: "/remises", texte: "Ouvrir la page Remises" };
  if (operation === "acces.attribuer" || operation === "retraits_acces.retirer") return { to: "/acces", texte: "Ouvrir la page Accès" };
  if (operation === "echeances.reporter") return { to: "/materiel?vue=renouvellements", texte: "Ouvrir la vue À renouveler" };
  const genre = String(operation || "").split(".")[0];
  if (genre === "salarie_suppression" || genre === "salaries_suppression_lot") return { to: "/utilisateurs", texte: "Ouvrir la liste des salariés" };
  if (genre === "materiel_suppression" || genre === "materiel_suppression_lot" || genre === "materiel_reforme_lot") {
    return { to: "/materiel", texte: "Ouvrir la liste du matériel" };
  }
  if (genre === "piece_jointe_suppression") return { to: "/tickets", texte: "Ouvrir la liste des tickets" };
  if (genre === "ticket_securite_niveau" || genre === "ticket_securite_dossier") return { to: `/tickets/${reference}`, texte: "Ouvrir le ticket" };
  if (GENRES_EXPLOITATION.has(genre) || GENRES_CONNECTEURS.has(genre)) return { to: "/parametres", texte: "Ouvrir la page Paramétrage" };
  if (genre === "import_fichier" || genre === "import_annulation") return { to: "/import", texte: "Ouvrir la page Import" };
  if (genre === "revue_creation") return { to: "/revues", texte: "Ouvrir la revue des accès" };
  if (genre === "rgpd_conservation") return { to: "/rgpd", texte: "Ouvrir la page RGPD" };
  if (genre === "entite_creation" || genre === "entite_modification") return { to: "/entites", texte: "Ouvrir la page Entités" };
  if (genre === "jeton_revocation") return { to: "/parametres", texte: "Ouvrir la page Paramétrage" };
  if (genre === "compte_desactivation") return { to: "/comptes", texte: "Ouvrir la page Comptes" };
  if (genre === "revue_periode" || genre === "revue_periode_application") return { to: "/parametres", texte: "Ouvrir la page Paramétrage" };
  if (GENRES_PARAMETRAGE.has(genre)) return { to: "/parametres", texte: "Ouvrir la page Paramétrage" };
  return null;
}

const OBJETS = { users: "Salarié", assets: "Matériel", arrivees: "Arrivée", corrections: "Fiche salarié", besoins: "Besoin",
  statuts: "Statut du besoin", departs: "Départ", clotures: "Départ", remises: "Remise",
  non_restitutions: "Non-restitution", acces: "Accès applicatif", retraits_acces: "Accès applicatif", echeances: "Échéance",
  application_creation: "Application", application_modification: "Application", application_suppression: "Application",
  nature_creation: "Nature de ticket", nature_modification: "Nature de ticket", parametres_tickets: "Paramètres des tickets",
  liste_creation: "Élément de référentiel", liste_modification: "Élément de référentiel",
  liste_suppression: "Élément de référentiel", categorie_gammes: "Gammes de la catégorie",
  fusion_catalogue: "Catalogue matériel", cout_remplacement: "Coût de remplacement", cout_suppression: "Coût de remplacement",
  poste_demande_acceptation: "Demande de poste", poste_demande_refus: "Demande de poste",
  poste_creation: "Poste", poste_modification: "Poste", poste_code: "Code du poste", postes_import: "Import de postes",
  ticket_securite_niveau: "Sécurité du ticket", ticket_securite_dossier: "Dossier de sécurité du ticket",
  stockage_test: "Stockage", stockage_pj_test: "Stockage des pièces jointes", horodatage_test: "Autorité de temps", stockage_sync: "Stockage",
  stockage_pj_sync: "Stockage des pièces jointes", emails_reglages: "Rappels par e-mail", emails_test: "E-mail de test",
  emails_cycle: "Envoi des e-mails", import_fichier: "Import", import_annulation: "Import", glpi_reglages: "Connecteur GLPI",
  glpi_test: "Connecteur GLPI", glpi_import: "Import GLPI", glpi_export: "Export GLPI", ldap_test: "Annuaire LDAP",
  sso_test: "Microsoft 365", webhooks_test: "Envoi des webhooks",
  revue_creation: "Revue des accès", revue_periode: "Période de revue", revue_periode_application: "Période de revue",
  rgpd_conservation: "Durées de conservation", entite_creation: "Entité",
  salarie_suppression: "Salarié", salaries_suppression_lot: "Salariés",
  materiel_suppression: "Matériel", materiel_suppression_lot: "Matériels",
  materiel_reforme_lot: "Matériels", piece_jointe_suppression: "Pièce jointe",
  entite_modification: "Entité", jeton_revocation: "Jeton d'API", compte_desactivation: "Compte" };

const RESULTATS = { cree: "créé", modifie: "modifié", supprime: "supprimé", lie: "lié", inchange: "inchangé" };
// Accord du participe avec un objet feminin (une arrivee, une fiche, une remise, une application, une nature, une piece jointe).
const FEMININS = new Set(["arrivees", "corrections", "remises", "non_restitutions",
  "application_creation", "application_modification", "application_suppression",
  "nature_creation", "nature_modification", "entite_creation", "piece_jointe_suppression", "entite_modification"]);
// Recu dont le participe generique ne convient pas (un constat n'est pas "modifie", un retrait ni un report non plus).
const RECUS = { "non_restitutions.constater": "Non-restitution constatée", "retraits_acces.retirer": "Accès applicatif retiré",
  "echeances.reporter": "Échéance reportée", "parametres_tickets.modifier": "Paramètres des tickets enregistrés",
  "categorie_gammes.modifier": "Gammes enregistrées", "fusion_catalogue.fusionner": "Catalogue matériel fusionné",
  "poste_demande_acceptation.accepter": "Demande de poste acceptée",
  "poste_demande_refus.refuser": "Demande de poste refusée",
  "poste_code.changer": "Code du poste modifié",
  "postes_import.importer": "Postes importés",
  "ticket_securite_niveau.qualifier": "Niveau de sécurité du ticket enregistré",
  "ticket_securite_dossier.modifier": "Dossier de sécurité du ticket modifié",
  "stockage_test.tester": "Stockage testé avec succès",
  "stockage_pj_test.tester": "Stockage des pièces jointes testé avec succès",
  "horodatage_test.lancer": "Test de l'autorité de temps lancé (résultat dans l'état du scellement)",
  "stockage_sync.lancer": "Dépôt des documents lancé",
  "stockage_pj_sync.lancer": "Dépôt des pièces jointes lancé",
  "emails_reglages.modifier": "Réglages des rappels modifiés",
  "emails_test.envoyer": "E-mail de test envoyé à l'adresse de votre compte",
  "emails_cycle.lancer": "Envoi des e-mails lancé",
  "import_fichier.importer": "Fichier importé",
  "import_annulation.annuler": "Import annulé",
  "glpi_reglages.modifier": "Réglages du connecteur GLPI modifiés",
  "glpi_test.tester": "Connexion à GLPI réussie",
  "glpi_import.lancer": "Import depuis GLPI lancé",
  "glpi_export.lancer": "Export vers GLPI lancé",
  "ldap_test.tester": "Connexion à l'annuaire LDAP réussie",
  "sso_test.tester": "Configuration Microsoft 365 joignable",
  "webhooks_test.tester": "Événement de test envoyé aux webhooks",
  "revue_creation.lancer": "Revue des accès lancée",
  "revue_periode.modifier": "Période de revue modifiée",
  "revue_periode_application.modifier": "Période de revue de l'application modifiée",
  "rgpd_conservation.allonger": "Durées de conservation allongées",
  "salaries_suppression_lot.supprimer": "Salariés supprimés",
  "materiel_suppression_lot.supprimer": "Matériels supprimés",
  "materiel_reforme_lot.reformer": "Matériels réformés",
  "jeton_revocation.revoquer": "Jeton d'API révoqué",
  "compte_desactivation.desactiver": "Compte désactivé" };

// Actions sous confirmation des lots 1h, 1g, 1f (partie 3) et lots de suppression/reforme (1b) : quand rien n'est cree
// (test, depot, reglage, duree, lot), le serveur renvoie la reference 0 ; le recu ne cite alors aucune reference.
const GENRES_SANS_REFERENCE_NULLE = new Set([...GENRES_EXPLOITATION, ...GENRES_CONNECTEURS, ...GENRES_LOTS_SUPPRESSION,
  "import_fichier", "import_annulation", "revue_creation", "revue_periode", "revue_periode_application", "rgpd_conservation"]);

export function texteRecu(operation, resultat, reference) {
  const genre = String(operation || "").split(".")[0];
  if (GENRES_SANS_REFERENCE_NULLE.has(genre) && (!reference || String(reference) === "0")) {
    return `${RECUS[operation] || "Action effectuée"}.`;
  }
  if (RECUS[operation]) return `${RECUS[operation]} : référence Kikan ${reference}.`;
  const objet = OBJETS[genre] || "Élément";
  const participe = RESULTATS[resultat] || resultat || "enregistré";
  return `${objet} ${FEMININS.has(genre) ? `${participe}e` : participe} : référence Kikan ${reference}.`;
}

// Rapport par ligne d'un retrait direct depuis Anomalies (seule operation qui le renvoie) : identifiants techniques
// des acces et raisons neutres, jamais de donnee de salarie.
export function lignesRapport(retires, refuses) {
  if (!Array.isArray(retires) && !Array.isArray(refuses)) return [];
  const faits = retires || [];
  return [
    faits.length ? `Accès retirés : ${faits.map((id) => `#${id}`).join(", ")}` : "Aucun accès retiré",
    ...(refuses || []).map((r) => `Accès #${r.acces_id} non retiré : ${r.raison}`),
  ];
}

// Fenetre de refus : pas de motif saisi (minimisation), case facultative de signalement.
export const AIDE_SIGNALER = "Cochez si vous n'êtes pas à l'origine de cette demande : l'informatique est alertée et le refus est tracé.";

// Entree "A valider" du menu : pour un compte qui a une confirmation en attente, une delegation active ou au moins un
// assistant a qui confier sa conversation (sans quoi le bouton "Confier" serait introuvable).
export function aValiderVisible(compteur) {
  return Boolean(compteur && ((compteur.en_attente || 0) > 0 || (compteur.delegations_actives || 0) > 0
    || (compteur.assistants_disponibles || 0) > 0));
}

// Liste "A valider" : une demande a quitte la liste (expiree a l'ecran, ou traitee ailleurs) ; le compteur du menu
// doit etre relu tout de suite, sans attendre le delai entre deux lectures.
export function listeADiminue(avant, apres) {
  return avant != null && apres < avant;
}

// Nom accessible du lien "Ouvrir" d'une ligne : numero et operation, jamais de donnee du salarie (minimisation).
export function libelleOuvrir(ligne) {
  return `Ouvrir la demande ${ligne.numero} : ${ligne.libelle}`;
}

// Ligne rouge du journal d'audit : tentative refusee (code 4xx ou 5xx) ou demande signalee par la personne.
export function ligneAuditAlerte(ligne) {
  return (typeof ligne.status === "number" && ligne.status >= 400) || ligne.action === "confirmation_signalee";
}
