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

import { STATUT_TICKET_LABELS } from "./format.js";
import { langueActive, t } from "./i18n.js";

export const DUREE_CONFIRMATION_MIN = 5;
export const DUREE_DELEGATION_MIN = 30;
export const ALERTE_SECONDES = 60;

// Libelle du bouton = son effet (jamais "OK").
const OPERATIONS_BOUTONS = new Set([
  "users.creer", "users.completer", "assets.creer", "assets.modifier", "users.lier", "assets.lier",
  "arrivees.creer", "corrections.salarie", "besoins.creer", "statuts.besoin", "departs.declarer", "clotures.depart",
  "remises.creer", "non_restitutions.constater", "echanges_preparations.creer", "restitutions_preparations.creer", "acces.attribuer", "retraits_acces.retirer", "echeances.reporter",
  "application_creation.creer", "application_modification.modifier", "application_suppression.supprimer",
  "nature_creation.creer", "nature_modification.modifier", "parametres_tickets.modifier",
  "parametres_previsions.modifier", "parametres_renouvellements.modifier",
  "parametres_accueil.modifier",
  "liste_creation.creer", "liste_modification.modifier", "liste_suppression.supprimer",
  "categorie_gammes.modifier", "fusion_catalogue.fusionner",
  "cout_remplacement.enregistrer", "cout_suppression.supprimer",
  "poste_demande_acceptation.accepter", "poste_demande_refus.refuser",
  "poste_creation.creer", "poste_modification.modifier", "poste_code.changer", "postes_import.importer",
  "icone_modification.modifier", "icone_suppression.supprimer",
  "pdf_modele.modifier", "pdf_logo_modification.modifier", "pdf_logo_suppression.supprimer",
  "charte_depot.deposer", "charte_archivage.archiver",
  "ticket_securite_niveau.qualifier", "ticket_securite_dossier.modifier", "ticket_correctif.modifier",
  "ticket_correctif_creation.creer",
  "ticket_securite_suspicion.ecarter", "ticket_correctif_avis.actualiser",
  "ticket_statut.modifier", "ticket_commentaire.ajouter", "ticket_edition.modifier",
  "ticket_correctif_appareils_ajout.ajouter", "ticket_correctif_appareil_maj.modifier", "ticket_correctif_deploiement.deployer",
  "stockage_test.tester", "stockage_pj_test.tester", "horodatage_test.lancer",
  "stockage_sync.lancer", "stockage_pj_sync.lancer",
  "emails_reglages.modifier", "emails_test.envoyer", "emails_cycle.lancer",
  "import_fichier.importer", "import_annulation.annuler",
  "glpi_reglages.modifier", "glpi_test.tester", "glpi_import.lancer", "glpi_export.lancer",
  "ldap_test.tester", "webhooks_test.tester", "sso_test.tester",
  "revue_creation.lancer", "revue_periode.modifier", "revue_periode_application.modifier",
  "rgpd_conservation.allonger", "entite_creation.creer",
  "salarie_suppression.supprimer", "salaries_suppression_lot.supprimer",
  "materiel_suppression.supprimer", "materiel_suppression_lot.supprimer", "materiel_reforme_lot.reformer",
  "materiel_correction.modifier", "materiel_duplication.creer",
  "piece_jointe_suppression.supprimer", "entite_modification.modifier",
  "jeton_revocation.revoquer", "compte_desactivation.desactiver", "langue_modification.modifier",
]);

export function libelleBouton(operation) {
  return OPERATIONS_BOUTONS.has(operation)
    ? t(`exploitation.confirmations.btn.${operation}`)
    : t("exploitation.confirmations.btn.defaut");
}

// Message de la carte une fois la demande traitee : rien n'a ete ecrit, sauf pour "validee".
const MOTIFS_CONNUS = new Set([
  "remplacee", "delegation_terminee", "session_fermee", "empreinte_differente",
  "droit_retire", "perimetre_retire", "situation_modifiee", "action_echouee",
]);

// Etat affiche dans le bandeau de la carte. Classe propre au bandeau (etat-carte), pas les badges generiques : ceux-ci
// prennent la couleur du fond du bandeau et ne s'en distinguent plus (contraste WCAG 1.4.3 et 1.4.11, voir styles.css).
export function etatCarte(statut, motif) {
  switch (statut) {
    case "en_attente":
      return { titre: t("exploitation.confirmations.etat.en_attente.titre"), classe: "etat-carte en-attente", texte: null };
    case "validee":
      return {
        titre: t("exploitation.confirmations.etat.validee.titre"),
        classe: "etat-carte validee",
        texte: t("exploitation.confirmations.etat.validee.texte"),
      };
    case "refusee":
      return {
        titre: t("exploitation.confirmations.etat.refusee.titre"),
        classe: "etat-carte refusee",
        texte: t("exploitation.confirmations.etat.refusee.texte"),
      };
    case "expiree":
      return {
        titre: t("exploitation.confirmations.etat.expiree.titre"),
        classe: "etat-carte expiree",
        texte: t("exploitation.confirmations.etat.expiree.texte"),
      };
    case "annulee": {
      const texteMotif = MOTIFS_CONNUS.has(motif)
        ? t(`exploitation.confirmations.motif.${motif}`)
        : t("exploitation.confirmations.motif.defaut");
      return {
        titre: t("exploitation.confirmations.etat.annulee.titre"),
        classe: "etat-carte annulee",
        texte: `${texteMotif} ${t("exploitation.confirmations.rien_ecrit")}`,
      };
    }
    default:
      return {
        titre: statut || t("exploitation.confirmations.etat.inconnue"),
        classe: "etat-carte",
        texte: t("exploitation.confirmations.rien_ecrit"),
      };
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
  const tMs = instantUtc(valeur);
  if (Number.isNaN(tMs)) return "-";
  const d = new Date(tMs);
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");
}

export const NON_RENSEIGNE = "non renseigné";
export const nonRenseigne = () => t("exploitation.confirmations.non_renseigne");

// Caracteres invisibles qui pourraient changer la lecture d'une valeur : categories Unicode C* (controles C0/C1,
// format dont BiDi, sans chasse, BOM, trait d'union conditionnel U+00AD, prives, non attribues) plus les caracteres
// hors C* partages avec backend/app/confirmation_regles.py (INVISIBLES_HORS_C).
const INVISIBLES = /[\p{C}\u034F\u115F\u1160\u17B4-\u17B5\u2028\u2029\u2800\u3164\uFE00-\uFE0D\uFFA0\u{E0100}-\u{E01EF}]/gu;

// Valeur du recapitulatif telle qu'affichee : chaque caractere invisible devient un repere lisible [U+XXXX]. Un assistant ne
// peut ainsi ni retourner visuellement un e-mail ou un numero de serie (U+202E), ni simuler une autre ligne du tableau
// (saut de ligne). Le texte reste brut (jamais interprete comme du HTML) et isole par <bdi> a l'affichage.
// sauts : un texte libre (commentaire de ticket) garde ses sauts de ligne, tout le reste reste visible.
export function valeurAffichee(valeur, { sauts = false } = {}) {
  return String(valeur).replace(INVISIBLES, (c) => (sauts && c === "\n" ? c : `[U+${c.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}]`));
}

// Statuts de ticket et etats d'appareil traduits a l'affichage seulement : le contenu signe garde les codes.
const OPERATIONS_APPAREILS = new Set(["ticket_correctif_appareils_ajout.ajouter", "ticket_correctif_appareil_maj.modifier", "ticket_correctif_deploiement.deployer"]);
const OPERATIONS_STATUT_TICKET = new Set(["ticket_statut.modifier", "ticket_commentaire.ajouter", "ticket_edition.modifier", ...OPERATIONS_APPAREILS]);
const CHAMPS_STATUT_TICKET = new Set(["statut", "statut_precedent", "statut_ticket"]);
const CLES_APPAREIL = { etat: "etat", etat_avant: "etat", cause: "cause", antecedent: "antecedent" };

export function valeurRecap(operation, champ, valeur) {
  if (OPERATIONS_STATUT_TICKET.has(operation) && CHAMPS_STATUT_TICKET.has(champ) && Object.hasOwn(STATUT_TICKET_LABELS, valeur)) {
    return t(`materiel.statut.ticket.${valeur}`);
  }
  if (OPERATIONS_APPAREILS.has(operation) && Object.hasOwn(CLES_APPAREIL, champ) && valeur) {
    return t(`tickets.appareils.${CLES_APPAREIL[champ]}.${valeur}`);
  }
  if (operation === "echeances.reporter" && champ === "echeance" && valeur === "Plus de suivi de renouvellement") {
    return t("exploitation.confirmations.echeance_retiree");
  }
  if (operation === "ticket_edition.modifier" && champ === "materiel_precedent" && valeur === "materiel hors perimetre") {
    return t("exploitation.confirmations.materiel_hors_perimetre");
  }
  return valeur;
}

// Recapitulatif : modification si le serveur a joint les valeurs actuelles ("avant") ; "valeur" est alors celle que la fiche
// aura REELLEMENT apres le clic. Trois groupes : les champs ecrits, les valeurs proposees que Kikan n'ecrira pas (ignoree,
// toujours visibles), les champs inchanges (repliables).
export function estModification(recapitulatif) {
  return (recapitulatif || []).some((l) => Object.prototype.hasOwnProperty.call(l, "avant"));
}

export function separerChamps(recapitulatif) {
  const contexte = [];
  const changes = [];
  const ignorees = [];
  const inchanges = [];
  for (const l of recapitulatif || []) {
    if (l.contexte) contexte.push(l);
    else (l.ignoree ? ignorees : l.avant === l.valeur ? inchanges : changes).push(l);
  }
  return { contexte, changes, ignorees, inchanges };
}

// Titre du groupe des valeurs proposees non ecrites : un materiel est lie tel quel ; une fiche salarie n'est que completee.
// Une ligne avec un motif du serveur (e-mail deja utilise par une autre fiche) : titre general, motif sur chaque ligne.
export function titreIgnorees(operation, lignes = []) {
  if (operation === "assets.lier") return t("exploitation.confirmations.ignorees_assets_lier");
  return lignes.some((l) => l.motif)
    ? t("exploitation.confirmations.ignorees_avec_motif")
    : t("exploitation.confirmations.ignorees_deja_renseigne");
}

export function motifIgnoree(ligne) {
  return ligne.motif || t("exploitation.confirmations.champ_deja_renseigne");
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
  "nature_creation", "nature_modification", "parametres_tickets", "parametres_previsions",
  "parametres_renouvellements", "parametres_accueil", "liste_creation", "liste_modification",
  "liste_suppression", "categorie_gammes", "fusion_catalogue", "cout_remplacement", "cout_suppression",
  "poste_demande_acceptation", "poste_demande_refus", "poste_creation", "poste_modification",
  "poste_code", "postes_import"]);

// Lien vers l'element ecrit (aucune donnee personnelle dans l'adresse : seulement l'identifiant Kikan).
export function lienReference(operation, reference) {
  if (!reference) return null;
  if (operation === "users.creer" || operation === "arrivees.creer") return { to: `/arrivee/${reference}`, texte: t("exploitation.confirmations.lien.arrivee") };
  if (operation && (operation.startsWith("assets.") || operation === "materiel_correction.modifier")) return { to: `/materiel?asset=${reference}`, texte: t("exploitation.confirmations.lien.fiche_materiel") };
  if (operation && (operation.startsWith("users.") || operation.startsWith("corrections."))) return { to: "/utilisateurs", texte: t("exploitation.confirmations.lien.salaries") };
  if (operation === "besoins.creer" || operation === "statuts.besoin") return { to: "/besoins", texte: t("exploitation.confirmations.lien.besoins") };
  if (operation === "departs.declarer" || operation === "clotures.depart") return { to: `/depart/${reference}`, texte: t("exploitation.confirmations.lien.depart") };
  if (operation === "remises.creer" || operation === "non_restitutions.constater" || operation === "echanges_preparations.creer" || operation === "restitutions_preparations.creer") return { to: "/remises", texte: t("exploitation.confirmations.lien.remises") };
  if (operation === "acces.attribuer" || operation === "retraits_acces.retirer") return { to: "/acces", texte: t("exploitation.confirmations.lien.acces") };
  if (operation === "echeances.reporter") return { to: "/materiel?vue=renouvellements", texte: t("exploitation.confirmations.lien.renouvellements") };
  const genre = String(operation || "").split(".")[0];
  if (genre === "salarie_suppression" || genre === "salaries_suppression_lot") return { to: "/utilisateurs", texte: t("exploitation.confirmations.lien.salaries") };
  if (genre === "materiel_suppression" || genre === "materiel_suppression_lot" || genre === "materiel_reforme_lot"
    || genre === "materiel_duplication") {
    return { to: "/materiel", texte: t("exploitation.confirmations.lien.liste_materiel") };
  }
  if (genre === "piece_jointe_suppression") return { to: "/tickets", texte: t("exploitation.confirmations.lien.tickets") };
  if (genre === "ticket_securite_niveau" || genre === "ticket_securite_dossier" || genre === "ticket_securite_suspicion" || genre === "ticket_correctif"
    || genre === "ticket_correctif_creation" || genre === "ticket_correctif_avis"
    || genre === "ticket_statut" || genre === "ticket_commentaire" || genre === "ticket_edition"
    || genre === "ticket_correctif_appareils_ajout" || genre === "ticket_correctif_appareil_maj" || genre === "ticket_correctif_deploiement") return { to: `/tickets/${reference}`, texte: t("exploitation.confirmations.lien.ticket") };
  if (GENRES_EXPLOITATION.has(genre) || GENRES_CONNECTEURS.has(genre)) return { to: "/parametres", texte: t("exploitation.confirmations.lien.parametres") };
  if (genre === "import_fichier" || genre === "import_annulation") return { to: "/import", texte: t("exploitation.confirmations.lien.import") };
  if (genre === "revue_creation") return { to: "/revues", texte: t("exploitation.confirmations.lien.revues") };
  if (genre === "rgpd_conservation") return { to: "/rgpd", texte: t("exploitation.confirmations.lien.rgpd") };
  if (genre === "entite_creation" || genre === "entite_modification") return { to: "/entites", texte: t("exploitation.confirmations.lien.entites") };
  if (genre === "jeton_revocation") return { to: "/parametres", texte: t("exploitation.confirmations.lien.parametres") };
  if (genre === "compte_desactivation") return { to: "/comptes", texte: t("exploitation.confirmations.lien.comptes") };
  if (genre === "revue_periode" || genre === "revue_periode_application") return { to: "/parametres", texte: t("exploitation.confirmations.lien.parametres") };
  if (GENRES_PARAMETRAGE.has(genre)) return { to: "/parametres", texte: t("exploitation.confirmations.lien.parametres") };
  return null;
}

const OBJETS_CONNUS = new Set([
  "users", "assets", "arrivees", "corrections", "besoins", "statuts", "departs", "clotures", "remises",
  "non_restitutions", "acces", "retraits_acces", "echeances",
  "application_creation", "application_modification", "application_suppression",
  "nature_creation", "nature_modification", "parametres_tickets", "parametres_previsions", "parametres_renouvellements",
  "parametres_accueil",
  "liste_creation", "liste_modification", "liste_suppression", "categorie_gammes",
  "fusion_catalogue", "cout_remplacement", "cout_suppression",
  "poste_demande_acceptation", "poste_demande_refus", "poste_creation", "poste_modification", "poste_code", "postes_import",
  "ticket_securite_niveau", "ticket_securite_dossier", "ticket_securite_suspicion", "ticket_correctif", "ticket_correctif_creation", "ticket_correctif_avis", "ticket_statut", "ticket_commentaire", "ticket_edition",
  "ticket_correctif_appareils_ajout", "ticket_correctif_appareil_maj", "ticket_correctif_deploiement",
  "stockage_test", "stockage_pj_test", "horodatage_test", "stockage_sync", "stockage_pj_sync",
  "emails_reglages", "emails_test", "emails_cycle", "import_fichier", "import_annulation",
  "glpi_reglages", "glpi_test", "glpi_import", "glpi_export", "ldap_test", "sso_test", "webhooks_test",
  "revue_creation", "revue_periode", "revue_periode_application", "rgpd_conservation", "entite_creation",
  "salarie_suppression", "salaries_suppression_lot", "materiel_suppression", "materiel_suppression_lot",
  "materiel_reforme_lot", "materiel_correction", "materiel_duplication", "piece_jointe_suppression", "entite_modification", "jeton_revocation", "compte_desactivation",
]);

const RESULTATS_CONNUS = new Set(["cree", "modifie", "supprime", "lie", "inchange"]);
// Accord du participe avec un objet feminin (une arrivee, une fiche, une remise, une application, une nature, une piece jointe).
const FEMININS = new Set(["arrivees", "corrections", "remises", "non_restitutions",
  "application_creation", "application_modification", "application_suppression",
  "nature_creation", "nature_modification", "entite_creation", "piece_jointe_suppression", "entite_modification"]);
// Recu dont le participe generique ne convient pas (un constat n'est pas "modifie", un retrait ni un report non plus).
const RECUS_CONNUS = new Set([
  "non_restitutions.constater", "retraits_acces.retirer", "echeances.reporter", "parametres_tickets.modifier",
  "parametres_previsions.modifier", "parametres_renouvellements.modifier",
  "parametres_accueil.modifier",
  "categorie_gammes.modifier", "fusion_catalogue.fusionner",
  "poste_demande_acceptation.accepter", "poste_demande_refus.refuser", "poste_code.changer", "postes_import.importer",
  "ticket_securite_niveau.qualifier", "ticket_securite_dossier.modifier", "ticket_correctif.modifier",
  "ticket_correctif_creation.creer",
  "ticket_securite_suspicion.ecarter", "ticket_correctif_avis.actualiser",
  "ticket_statut.modifier", "ticket_commentaire.ajouter", "ticket_edition.modifier",
  "ticket_correctif_appareils_ajout.ajouter", "ticket_correctif_appareil_maj.modifier", "ticket_correctif_deploiement.deployer",
  "stockage_test.tester", "stockage_pj_test.tester", "horodatage_test.lancer", "stockage_sync.lancer", "stockage_pj_sync.lancer",
  "emails_reglages.modifier", "emails_test.envoyer", "emails_cycle.lancer",
  "import_fichier.importer", "import_annulation.annuler",
  "glpi_reglages.modifier", "glpi_test.tester", "glpi_import.lancer", "glpi_export.lancer", "ldap_test.tester",
  "sso_test.tester", "webhooks_test.tester",
  "revue_creation.lancer", "revue_periode.modifier", "revue_periode_application.modifier", "rgpd_conservation.allonger",
  "salaries_suppression_lot.supprimer", "materiel_suppression_lot.supprimer", "materiel_reforme_lot.reformer",
  "materiel_duplication.creer",
  "jeton_revocation.revoquer", "compte_desactivation.desactiver",
]);

// Actions sous confirmation des lots 1h, 1g, 1f (partie 3) et lots de suppression/reforme (1b) : quand rien n'est cree
// (test, depot, reglage, duree, lot), le serveur renvoie la reference 0 ; le recu ne cite alors aucune reference.
const GENRES_SANS_REFERENCE_NULLE = new Set([...GENRES_EXPLOITATION, ...GENRES_CONNECTEURS, ...GENRES_LOTS_SUPPRESSION,
  "import_fichier", "import_annulation", "revue_creation", "revue_periode", "revue_periode_application", "rgpd_conservation"]);

export function texteRecu(operation, resultat, reference) {
  const genre = String(operation || "").split(".")[0];
  if (GENRES_SANS_REFERENCE_NULLE.has(genre) && (!reference || String(reference) === "0")) {
    const action = RECUS_CONNUS.has(operation)
      ? t(`exploitation.confirmations.recu.${operation}`)
      : t("exploitation.confirmations.recu.defaut");
    return t("exploitation.confirmations.recu_sans_ref", { action });
  }
  if (RECUS_CONNUS.has(operation)) {
    return t("exploitation.confirmations.recu_avec_ref", { action: t(`exploitation.confirmations.recu.${operation}`), reference });
  }
  const objet = OBJETS_CONNUS.has(genre)
    ? t(`exploitation.confirmations.objet.${genre}`)
    : t("exploitation.confirmations.objet.defaut");
  const accord = FEMININS.has(genre) ? "f" : "m";
  const participe = RESULTATS_CONNUS.has(resultat)
    ? t(`exploitation.confirmations.resultat.${resultat}.${accord}`)
    : (resultat ? (FEMININS.has(genre) && langueActive() === "fr" ? `${resultat}e` : resultat) : t(`exploitation.confirmations.resultat.defaut.${accord}`));
  return t("exploitation.confirmations.recu_objet_ref", { objet, participe, reference });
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
export const aideSignaler = () => t("exploitation.confirmations.aide_signaler");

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
  return t("exploitation.confirmations.ouvrir_demande", { numero: ligne.numero, libelle: ligne.libelle });
}

// Ligne rouge du journal d'audit : tentative refusee (code 4xx ou 5xx) ou demande signalee par la personne.
export function ligneAuditAlerte(ligne) {
  return (typeof ligne.status === "number" && ligne.status >= 400) || ligne.action === "confirmation_signalee";
}
