/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Ecrans audites par axe-core, chacun en theme clair puis sombre, sur le jeu de demonstration fictif.
// Champs : nom (fichier du rapport), chemin (adresse, ou fonction async (page) => adresse), onglet (bouton de la zone
// principale), sansSession (ecran vu avant connexion), session ("demandeur" : portail salarie), largeur (fenetre etroite,
// en px), preparer (async (page) => {...} : ouvrir une fenetre...), themeChoisi (theme impose par le selecteur du menu,
// contraire a celui du systeme), simuler (async (page) => {...} : reponses simulees posees avant le chargement, voir
// simulations.js). Signature et parcours de depart : premiers elements du jeu de demonstration (cycleDeVie) ;
// voir tests/e2e/README.md.
import {
  departEnCours, ficheSuspecte, filtrerSuspicion, listeSuspecte, ouvrirConfirmationSuspicion, remiseNonSignee, ticketAppareils, ticketCampagne, ticketIncident,
  feuilleImportAvis, relireAvis, ticketCorrectif,
} from "../captures/catalogue.js";
import { apiGet } from "../lib/session.js";
import {
  ID_CONFIRMATION_SIMULEE, simulerAProposMaj, simulerAValider, simulerAccueilRole, simulerCarteConfirmation,
  simulerDemandePoste, simulerGlpi, simulerMaterielVide, simulerMotDePasseProvisoire, simulerNotification, simulerPremiereConnexion,
  simulerOubliMotDePasse, simulerRetraits, simulerRevueEnCours, simulerSsoActif, simulerTicketsVide,
  simulerWebhooks, simulerApercuCertFr, simulerAvisImporte, simulerVeille, simulerVeilleEnEchec, simulerPropositionIa, simulerChangementsEdr,
} from "./simulations.js";

// Sections du parametrage : libelle (nom du rapport) et cle de l'adresse (/parametres?onglet=cle, liens de la liste des sections).
const SECTIONS_PARAMETRAGE = [
  ["Types d'actifs", "types"], ["Catégories de besoin", "categories-besoin"], ["Services", "services"], ["Postes", "postes"],
  ["Coûts de remplacement", "couts"], ["Marques et modèles", "marques"], ["Tickets", "tickets"], ["Revue des accès", "revue-acces"],
  ["E-mails", "mail"], ["Page d'accueil", "accueil"], ["Intégrations", "integrations"], ["Événements sortants", "evenements-sortants"],
  ["Apparence", "apparence"], ["Modèle de PDF", "pdf"],
  ["Authentification", "auth"], ["État du scellement", "etat"], ["Prévisions et renouvellements", "previsions"],
];

// Fiche d'arrivee d'un salarie prevu du jeu de demonstration (a defaut, le premier salarie).
async function arriveePrevue(page) {
  const salaries = await apiGet(page.request, "/users");
  const cible = salaries.find((u) => u.statut === "prevu") || salaries[0];
  if (!cible) throw new Error("aucun salarie dans le jeu de demonstration");
  return `/arrivee/${cible.id}`;
}

// Fenetre de confirmation commune ouverte (apercu de suppression en lot, jamais confirme : le contexte est ferme apres).
// Toute la page est cochee : une seule ligne peut etre un materiel deja remis, refuse sans fenetre.
async function apercuSuppressionLot(page) {
  await page.getByRole("checkbox", { name: "Sélectionner les lignes de la page" }).check();
  await page.getByRole("button", { name: "Supprimer la sélection…" }).click();
  await page.getByRole("alertdialog").waitFor();
}

// Tableaux a champs par ligne : remplis pour que chaque champ ait un nom accessible verifie (#268).
async function accesDunSalarie(page) {
  await page.getByRole("combobox", { name: "Salarié", exact: true }).selectOption({ index: 1 });
  await page.getByRole("table", { name: /^Applications de / }).waitFor();
}

// Comptes (lot 5) : la ligne ouvre l'inspecteur, « Modifier… » ouvre la feuille de modification.
async function compteOuvert(page) {
  await page.getByRole("table", { name: "Comptes" }).getByRole("row").nth(1).click();
  await page.getByRole("button", { name: "Modifier…", exact: true }).waitFor();
}

async function compteEnModification(page) {
  await compteOuvert(page);
  await page.getByRole("button", { name: "Modifier…", exact: true }).click();
  await page.getByRole("dialog", { name: /^Modifier le compte/ }).waitFor();
}

async function compteNouveau(page) {
  await page.getByRole("button", { name: "Nouveau compte…" }).click();
  await page.getByRole("dialog", { name: "Nouveau compte" }).waitFor();
}

async function rgpdApercu(page) {
  await page.getByRole("button", { name: "Prévisualiser" }).click();
  await page.getByRole("heading", { name: "Journal d'audit", level: 3 }).waitFor();
}

async function revueOuverte(page) {
  await page.getByRole("button", { name: "Ouvrir", exact: true }).first().click();
  await page.getByRole("heading", { name: /Revue fictive/ }).waitFor();
}

// Statistiques > Tickets (refonte Nuit, lot F) : la bascule montre le tableau, equivalent accessible complet de la courbe.
async function vueTableauEvolution(page) {
  await page.getByRole("group", { name: "Affichage de l'évolution mensuelle" }).getByRole("button", { name: "Tableau" }).click();
  await page.getByRole("table", { name: "Évolution mensuelle des tickets" }).waitFor();
}

async function glpiLu(page) {
  await page.getByRole("button", { name: "Tester la connexion" }).click();
  await page.getByRole("heading", { name: "Correspondance des entités" }).waitFor();
  await page.getByRole("button", { name: "Lire GLPI" }).click();
  await page.getByRole("checkbox", { name: "Importer a.exemple" }).waitFor();
  await page.getByRole("button", { name: "Préparer l'export" }).click();
  await page.getByRole("checkbox", { name: "Exporter Alice Exemple" }).waitFor();
}

// Parametrage > Postes (lot 5) : « Modifier… » ouvre la feuille de modification du premier poste du jeu de demonstration.
async function feuilleModificationPoste(page) {
  await page.getByRole("button", { name: /^Modifier le poste / }).first().click();
  await page.getByRole("dialog", { name: /^Modifier le poste / }).waitFor();
}

async function ouvrirMenuMobile(page) {
  await page.getByRole("button", { name: "Menu" }).click();
}

// Etats du socle de la charte (lot 4) : palette ouverte avec resultats, feuille ouverte, panneau de detail ouvert.
async function paletteOuverte(page) {
  await page.getByRole("button", { name: "Rechercher ou aller à…" }).click();
  await page.getByRole("combobox", { name: /Rechercher une page/ }).fill("ma");
  await page.getByRole("option").first().waitFor();
}

async function feuilleMotDePasse(page) {
  await page.getByRole("button", { name: "Changer le mot de passe…" }).click();
  await page.getByRole("dialog", { name: "Changer le mot de passe" }).waitFor();
}

async function panneauDepart(page) {
  const ligne = page.getByRole("table", { name: /Salariés en départ/ }).locator("tbody tr").first();
  await ligne.click();
  await page.getByRole("button", { name: "Fermer le panneau" }).waitFor();
}

// Etats du domaine Parc (lot 5) : inspecteur d'un materiel, feuille d'ajout, feuille de report d'une echeance.
async function inspecteurMateriel(page) {
  await page.getByRole("table", { name: /Matériel, page affichée/ }).locator("tbody tr").first().click();
  await page.getByRole("button", { name: "Fermer le panneau" }).waitFor();
}

async function feuilleAjoutMateriel(page) {
  await page.getByRole("button", { name: "Ajouter du matériel…" }).click();
  await page.getByRole("dialog", { name: "Ajouter du matériel" }).waitFor();
}

async function feuilleDuplicationMateriel(page) {
  await inspecteurMateriel(page);
  await page.getByRole("button", { name: "Dupliquer…" }).click();
  await page.getByRole("dialog", { name: /^Dupliquer / }).waitFor();
  await page.getByLabel("Nombre d'exemplaires").fill("3");
}

async function feuilleReport(page) {
  await page.getByRole("button", { name: "12 mois" }).click();
  await page.getByRole("button", { name: "Reporter…" }).first().click();
  await page.getByRole("dialog", { name: /Reporter l'échéance/ }).waitFor();
}

// Etats du domaine Personnes (lot 5) : inspecteur d'un salarie, feuille d'ajout, feuille d'ajout d'une entite,
// detail d'une revue simulee en mobile.
async function inspecteurSalarie(page) {
  await page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr").first().click();
  await page.getByRole("button", { name: "Fermer le panneau" }).waitFor();
}

// Fiche 360° d'un salarié (lot D3) : onglet Matériel ouvert (chargé à la demande), audité comme le Résumé.
async function ficheSalarieMateriel(page) {
  await page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr").first().click();
  await page.getByRole("tab", { name: "Matériel" }).click();
  await page.getByRole("tabpanel").waitFor();
}

async function feuilleAjoutSalarie(page) {
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
  await page.getByRole("dialog", { name: "Ajouter un salarié" }).waitFor();
}

async function feuilleAjoutEntite(page) {
  await page.getByRole("button", { name: "Ajouter une entité…" }).click();
  await page.getByRole("dialog", { name: "Ajouter une entité" }).waitFor();
}

async function feuilleFiltresUtilisateurs(page) {
  await page.getByRole("button", { name: /^Filtres/ }).click();
  await page.getByRole("dialog", { name: "Filtres" }).waitFor();
}

async function filtresUtilisateursActifs(page) {
  await page.getByRole("button", { name: /^Filtres/ }).click();
  const panneau = page.locator("#panneau-filtres-salaries");
  await panneau.waitFor();
  await panneau.getByLabel("Afficher les salariés sortis").check();
  await page.locator(".k-puces-liste").waitFor();
}

async function fichePremiereConnexion(page) {
  await page.getByRole("button", { name: /^Filtres/ }).click();
  await page.getByLabel("Première connexion à valider").check();
  await page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr").first().click();
  await page.getByRole("button", { name: "Autoriser la première connexion…" }).waitFor();
}

async function confirmationPremiereConnexion(page) {
  await fichePremiereConnexion(page);
  await page.getByRole("button", { name: "Autoriser la première connexion…" }).click();
  await page.getByRole("dialog", { name: "Autoriser la première connexion ?" }).waitFor();
}

// Etats du domaine Cycle de vie (lot 5) : feuilles de creation, de depot et de constat (adresses : catalogue.js).
async function feuilleNouvelleRemise(page) {
  await page.getByRole("button", { name: "Nouvelle remise…" }).click();
  await page.getByRole("dialog", { name: "Nouvelle remise" }).waitFor();
}

async function feuilleDepart(page) {
  await page.getByRole("button", { name: "Déclarer un départ…" }).click();
  await page.getByRole("dialog", { name: "Déclarer un départ" }).waitFor();
}

async function feuilleCharte(page) {
  await page.getByRole("button", { name: "Déposer une charte…" }).click();
  await page.getByRole("dialog", { name: "Déposer une charte" }).waitFor();
}

async function feuilleConstat(page) {
  await page.getByRole("button", { name: "Constater une non-restitution…" }).click();
  await page.getByRole("dialog", { name: "Constater une non-restitution" }).waitFor();
}

// Etats du domaine Support et portail (lot 5) : feuilles de creation (informatique et portail), fiche d'un ticket du portail.
async function feuilleNouveauTicket(page) {
  await page.getByRole("button", { name: "Nouveau ticket…" }).click();
  await page.getByRole("dialog", { name: "Nouveau ticket" }).waitFor();
}

async function feuilleTicketPortail(page) {
  await page.getByRole("button", { name: "Ouvrir un ticket…" }).click();
  await page.getByRole("dialog", { name: "Ouvrir un ticket" }).waitFor();
}

async function simulerFuitesPanneau(page) {
  await page.route("**/api/fuites-fournisseurs/propositions*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        veille: { active: true, source_url: "https://frenchbreaches.com/feed.xml", intervalle_heures: 6, ignorees: 0, entrees_manquees: false, alerte_panne: false },
        compteurs: { a_valider: 1, ecarte: 0, ticket_cree: 0 },
        total: 1,
        lignes: [{
          id: 1,
          titre: "Incident fournisseur ZZ-TEST",
          niveau: "credible",
          confirme: false,
          mention_niveau: "Revendication, non confirmée",
          publie_le: "2026-12-28T07:00:00Z",
          lu_le: "2026-12-28T08:00:00Z",
          fournisseur_touche: "Alpha ZZ-TEST",
          fournisseur_id: 1,
          lien: "https://frenchbreaches.com/article-zz-test",
          statut: "a_valider",
          traite_le: null,
          ticket_id: null,
        }],
      }),
    });
  });
}

async function feuilleCreationTicketFuites(page) {
  await page.getByRole("button", { name: "Créer un ticket" }).first().click();
  await page.getByRole("dialog", { name: "Créer un ticket depuis cette proposition" }).waitFor();
}

async function deploiementOuvert(page) {
  await page.getByRole("button", { name: "Déploiement général terminé" }).click();
  await page.getByLabel("Outil utilisé").waitFor();
}

async function ticketDuPortail(page) {
  const { items } = await apiGet(page.request, "/tickets");
  if (!items?.length) throw new Error("aucun ticket pour le salarie du portail dans le jeu de demonstration");
  return `/mes-tickets/${items[0].id}`;
}

// Etats d'authentification, confirmations prouvees, demande de poste et notification (cloture #166).
async function oubliMotDePasse(page) {
  await page.getByRole("button", { name: "Mot de passe oublié ?" }).click();
  await page.getByRole("button", { name: "Envoyer le lien" }).waitFor();
}

async function fenetreDemandePoste(page) {
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
  await page.getByRole("button", { name: "Demander un nouveau poste" }).click();
  await page.getByRole("dialog", { name: "Demander un nouveau poste" }).waitFor();
  await page.getByRole("button", { name: /^Annuler ma demande :/ }).waitFor();
}

async function deplierDetailsConfirmation(page) {
  await page.locator("section.carte-kikan").waitFor();
  await page.locator("details").filter({ hasText: /^Champs inchangés/ }).locator("summary").click();
  await page.locator("details").filter({ hasText: "Détails techniques" }).locator("summary").click();
}

async function carteConfirmationVisible(page) {
  await page.locator("section.carte-kikan").waitFor();
}

async function notificationVisible(page) {
  await page.locator(".toast").first().waitFor();
}

async function densiteCompacte(page) {
  await page.getByRole("group", { name: "Densité des lignes" }).first().getByRole("button", { name: "Compact" }).click();
}

async function filtrerUtilisateursVide(page) {
  await page.getByLabel("Rechercher un salarié").fill("zzz-introuvable-a2");
  await page.locator(".state-empty.k-vide").waitFor();
}

async function champCentralOuvert(page) {
  await page.getByRole("combobox", { name: /Que voulez-vous faire/ }).fill("ma");
  await page.getByRole("listbox", { name: "Résultats de la recherche" }).getByRole("option").first().waitFor();
}

async function assistantJetonQ1(page) {
  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  await page.getByRole("dialog", { name: "Nouveau jeton" }).waitFor();
}

async function assistantJetonQ3(page) {
  await assistantJetonQ1(page);
  const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
  await feuille.getByLabel("Nom du jeton").fill("Assistant parc fictif");
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.locator("details.k-acc-droits > summary").click();
  await feuille.locator("details.k-droits-dom > summary").first().click();
}

async function assistantJetonVerification(page) {
  await assistantJetonQ1(page);
  const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
  await feuille.getByLabel("Nom du jeton").fill("Assistant parc fictif");
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByLabel("Adresses autorisées (CIDR, obligatoire)").fill("192.0.2.10");
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByRole("button", { name: "Vérifier" }).click();
  await feuille.getByRole("button", { name: /Simuler une action permise/ }).click();
  await feuille.getByRole("region", { name: "Résultat de la simulation" }).waitFor();
}

// Ligatures developpees avant le retrait des accents (comme backend/app/accents.py) : un nom de fichier reste lisible.
const LIGATURES = { "\u0153": "oe", "\u0152": "OE", "\u00e6": "ae", "\u00c6": "AE", "\u00df": "ss", "\u1e9e": "SS", "\u00f8": "o", "\u00d8": "O", "\u0142": "l", "\u0141": "L", "\u0111": "d", "\u0110": "D", "\u0131": "i", "\u00fe": "th", "\u00de": "TH" };

function nomFichier(texte) {
  return texte.replace(/[\u0153\u0152\u00e6\u00c6\u00df\u1e9e\u00f8\u00d8\u0142\u0141\u0111\u0110\u0131\u00fe\u00de]/g, (c) => LIGATURES[c]).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

export const ECRANS = [
  { nom: "404", chemin: "/adresse-inconnue" },
  { nom: "connexion", chemin: "/", sansSession: true },
  { nom: "tableau-de-bord", chemin: "/" },
  { nom: "accueil-informatique-tout-a-jour", chemin: "/", simuler: simulerAccueilRole("informatique", { toutAJour: true }) },
  { nom: "accueil-rh", chemin: "/", simuler: simulerAccueilRole("rh") },
  { nom: "accueil-rh-tout-a-jour", chemin: "/", simuler: simulerAccueilRole("rh", { toutAJour: true }) },
  { nom: "accueil-lecture", chemin: "/", simuler: simulerAccueilRole("lecture") },
  { nom: "accueil-lecture-tout-a-jour", chemin: "/", simuler: simulerAccueilRole("lecture", { toutAJour: true }) },
  { nom: "accueil-champ-central", chemin: "/", preparer: champCentralOuvert },
  { nom: "entites", chemin: "/entites" },
  { nom: "utilisateurs", chemin: "/utilisateurs" },
  { nom: "utilisateurs-compact", chemin: "/utilisateurs", preparer: densiteCompacte },
  { nom: "materiel", chemin: "/materiel" },
  { nom: "materiel-compact", chemin: "/materiel", preparer: densiteCompacte },
  { nom: "acces", chemin: "/acces" },
  { nom: "besoins", chemin: "/besoins" },
  { nom: "tickets", chemin: "/tickets" },
  { nom: "tickets-avis", chemin: "/vulnerabilites", simuler: simulerVeille },
  { nom: "tickets-avis-echec", chemin: "/vulnerabilites", simuler: simulerVeilleEnEchec },
  { nom: "fuites-fournisseurs", chemin: "/fuites-fournisseurs" },
  { nom: "fuites-fournisseurs-panneau", chemin: "/fuites-fournisseurs", simuler: simulerFuitesPanneau, preparer: feuilleCreationTicketFuites },
  { nom: "accueil-veille", chemin: "/", simuler: simulerVeilleEnEchec },
  { nom: "ticket-detail", chemin: ticketIncident },
  { nom: "ticket-detail-campagne", chemin: ticketCampagne },
  { nom: "ticket-proposition-ia", chemin: ticketIncident, simuler: simulerPropositionIa },
  { nom: "ticket-correctif-apercu", chemin: "/vulnerabilites", simuler: simulerApercuCertFr, preparer: feuilleImportAvis },
  { nom: "ticket-correctif-avis", chemin: ticketCorrectif, simuler: simulerAvisImporte },
  { nom: "ticket-correctif-differences", chemin: ticketCorrectif, simuler: simulerAvisImporte, preparer: relireAvis },
  { nom: "ticket-correctif-appareils", chemin: ticketAppareils, preparer: deploiementOuvert },
  { nom: "remises", chemin: "/remises" },
  { nom: "chartes", chemin: "/chartes" },
  { nom: "sorties", chemin: "/sorties" },
  { nom: "rapports", chemin: "/statistiques?vue=rapports" },
  { nom: "statistiques", chemin: "/statistiques" },
  { nom: "previsions", chemin: "/materiel?vue=previsions" },
  { nom: "renouvellements", chemin: "/materiel?vue=renouvellements" },
  { nom: "revues", chemin: "/acces?vue=revues" },
  { nom: "rgpd", chemin: "/rgpd" },
  { nom: "import", chemin: "/import" },
  ...SECTIONS_PARAMETRAGE.map(([libelle, cle]) => ({ nom: `parametrage-${nomFichier(libelle)}`, chemin: `/parametres?onglet=${cle}` })),
  { nom: "comptes", chemin: "/comptes" },
  { nom: "stockage", chemin: "/stockage" },
  { nom: "sauvegarde", chemin: "/stockage?vue=sauvegarde" },
  { nom: "journal", chemin: "/journal" },
  { nom: "mon-compte", chemin: "/compte" },
  { nom: "a-propos", chemin: "/a-propos" },
  { nom: "a-valider", chemin: "/a-valider" },
  // Ecrans a etat particulier (#166, lot des gains rapides)
  { nom: "renouveler", chemin: "/renouveler" },
  { nom: "arrivee", chemin: arriveePrevue },
  { nom: "dialogue-suppression-lot", chemin: "/materiel", preparer: apercuSuppressionLot },
  { nom: "tableau-de-bord-390px-menu", chemin: "/", largeur: 390, preparer: ouvrirMenuMobile },
  { nom: "materiel-320px", chemin: "/materiel", largeur: 320 },
  { nom: "tableau-de-bord-theme-choisi", chemin: "/", themeChoisi: true },
  { nom: "portail-mes-tickets", chemin: "/mes-tickets", session: "demandeur" },
  { nom: "portail-mon-materiel", chemin: "/mon-materiel", session: "demandeur" },
  // Marqueur de suspicion : badges de la liste, fiche suspecte et confirmation, fiche dont la suspicion est ecartee (cree des tickets fictifs)
  { nom: "tickets-suspicion", chemin: listeSuspecte },
  { nom: "tickets-suspicion-filtre", chemin: listeSuspecte, preparer: filtrerSuspicion("active") },
  { nom: "tickets-suspicion-filtre-vide", chemin: listeSuspecte, preparer: filtrerSuspicion("active", "incident") },
  { nom: "ticket-detail-suspicion", chemin: ficheSuspecte("anna") },
  { nom: "ticket-detail-suspicion-confirmation", chemin: ficheSuspecte("lucas"), preparer: ouvrirConfirmationSuspicion },
  { nom: "ticket-detail-suspicion-ecartee", chemin: ficheSuspecte("marc") },
  // Tableaux a champs par ligne, remplis (donnees de demonstration ou reponses simulees fictives)
  { nom: "acces-salarie", chemin: "/acces", preparer: accesDunSalarie },
  { nom: "comptes-modification", chemin: "/comptes", preparer: compteEnModification },
  // Domaine Pilotage et administration (lot 5 de la charte) : inspecteur, feuilles, vues et petits ecrans
  { nom: "pilotage-comptes-inspecteur", chemin: "/comptes", preparer: compteOuvert },
  { nom: "pilotage-comptes-nouveau", chemin: "/comptes", preparer: compteNouveau },
  { nom: "pilotage-comptes-390px", chemin: "/comptes", largeur: 390 },
  { nom: "pilotage-statistiques-tickets", chemin: "/statistiques", onglet: "Tickets" },
  { nom: "pilotage-statistiques-courbe-320px", chemin: "/statistiques?tab=tickets", largeur: 320 },
  { nom: "pilotage-statistiques-tableau", chemin: "/statistiques?tab=tickets", preparer: vueTableauEvolution },
  { nom: "pilotage-statistiques-tableau-320px", chemin: "/statistiques?tab=tickets", largeur: 320, preparer: vueTableauEvolution },
  { nom: "pilotage-statistiques-320px", chemin: "/statistiques", largeur: 320 },
  { nom: "pilotage-rgpd-apercu", chemin: "/rgpd", preparer: rgpdApercu },
  { nom: "pilotage-journal-320px", chemin: "/journal", largeur: 320 },
  { nom: "pilotage-rapports-320px", chemin: "/statistiques?vue=rapports", largeur: 320 },
  { nom: "revue-en-cours", chemin: "/acces?vue=revues", onglet: "Revues", simuler: simulerRevueEnCours, preparer: revueOuverte },
  { nom: "revue-retraits", chemin: "/acces?vue=revues", onglet: "Retraits à confirmer", simuler: simulerRetraits },
  { nom: "parametrage-glpi-apercus", chemin: "/parametres?onglet=integrations", simuler: simulerGlpi, preparer: glpiLu },
  { nom: "pilotage-parametrage-feuille-poste", chemin: "/parametres?onglet=postes", preparer: feuilleModificationPoste },
  { nom: "pilotage-parametrage-320px", chemin: "/parametres?onglet=mail", largeur: 320 },
  { nom: "portail-390px-menu", chemin: "/mes-tickets", session: "demandeur", largeur: 390, preparer: ouvrirMenuMobile },
  // Socle de la charte « Clarte » (lot 4)
  { nom: "charte-palette-ouverte", chemin: "/", preparer: paletteOuverte },
  { nom: "charte-feuille-mot-de-passe", chemin: "/compte", preparer: feuilleMotDePasse },
  { nom: "charte-panneau-detail", chemin: "/", preparer: panneauDepart },
  { nom: "charte-mon-compte-320px", chemin: "/compte", largeur: 320 },
  // Domaine Parc (lot 5)
  { nom: "parc-materiel-inspecteur", chemin: "/materiel", preparer: inspecteurMateriel },
  { nom: "parc-materiel-feuille-ajout", chemin: "/materiel", preparer: feuilleAjoutMateriel },
  { nom: "parc-materiel-feuille-duplication", chemin: "/materiel", preparer: feuilleDuplicationMateriel },
  { nom: "parc-renouvellements-feuille-report", chemin: "/materiel?vue=renouvellements", preparer: feuilleReport },
  { nom: "parc-besoins-320px", chemin: "/besoins", largeur: 320 },
  { nom: "parc-previsions-320px", chemin: "/materiel?vue=previsions", largeur: 320 },
  // Domaine Personnes (lot 5)
  { nom: "personnes-utilisateurs-inspecteur", chemin: "/utilisateurs", preparer: inspecteurSalarie },
  { nom: "personnes-utilisateurs-fiche-materiel", chemin: "/utilisateurs", preparer: ficheSalarieMateriel },
  { nom: "personnes-utilisateurs-feuille-ajout", chemin: "/utilisateurs", preparer: feuilleAjoutSalarie },
  { nom: "personnes-utilisateurs-390px-filtres", chemin: "/utilisateurs", largeur: 390, preparer: feuilleFiltresUtilisateurs },
  { nom: "personnes-utilisateurs-puces-actives", chemin: "/utilisateurs", preparer: filtresUtilisateursActifs },
  { nom: "personnes-premiere-connexion-fiche", chemin: "/utilisateurs", simuler: simulerPremiereConnexion, preparer: fichePremiereConnexion },
  { nom: "personnes-premiere-connexion-confirmation", chemin: "/utilisateurs", simuler: simulerPremiereConnexion, preparer: confirmationPremiereConnexion },
  { nom: "personnes-premiere-connexion-390px-filtres", chemin: "/utilisateurs", largeur: 390, simuler: simulerPremiereConnexion, preparer: feuilleFiltresUtilisateurs },
  { nom: "personnes-utilisateurs-320px", chemin: "/utilisateurs", largeur: 320 },
  { nom: "personnes-entites-feuille-ajout", chemin: "/entites", preparer: feuilleAjoutEntite },
  { nom: "personnes-acces-salarie-320px", chemin: "/acces", largeur: 320, preparer: accesDunSalarie },
  { nom: "personnes-revue-en-cours-320px", chemin: "/acces?vue=revues", onglet: "Revues", largeur: 320, simuler: simulerRevueEnCours, preparer: revueOuverte },
  // Domaine Cycle de vie (lot 5)
  { nom: "cycle-remises-feuille", chemin: "/remises", preparer: feuilleNouvelleRemise },
  { nom: "cycle-remises-320px", chemin: "/remises", largeur: 320 },
  { nom: "cycle-sorties-feuille", chemin: "/sorties", preparer: feuilleDepart },
  { nom: "cycle-sorties-320px", chemin: "/sorties", largeur: 320 },
  { nom: "cycle-chartes-feuille", chemin: "/chartes", preparer: feuilleCharte },
  { nom: "cycle-depart", chemin: departEnCours },
  { nom: "cycle-depart-constat", chemin: departEnCours, preparer: feuilleConstat },
  { nom: "cycle-depart-320px", chemin: departEnCours, largeur: 320 },
  { nom: "cycle-arrivee-320px", chemin: arriveePrevue, largeur: 320 },
  { nom: "cycle-signature", chemin: remiseNonSignee },
  { nom: "cycle-signature-320px", chemin: remiseNonSignee, largeur: 320 },
  // Domaine Support et portail (lot 5)
  { nom: "support-tickets-feuille", chemin: "/tickets", preparer: feuilleNouveauTicket },
  { nom: "support-tickets-320px", chemin: "/tickets", largeur: 320 },
  { nom: "support-ticket-detail-320px", chemin: ticketIncident, largeur: 320 },
  { nom: "support-ticket-campagne-320px", chemin: ticketCampagne, largeur: 320 },
  { nom: "support-ticket-appareils-320px", chemin: ticketAppareils, largeur: 320 },
  { nom: "support-ticket-proposition-ia-320px", chemin: ticketIncident, simuler: simulerPropositionIa, largeur: 320 },
  { nom: "support-portail-feuille", chemin: "/mes-tickets", session: "demandeur", preparer: feuilleTicketPortail },
  { nom: "support-portail-ticket", chemin: ticketDuPortail, session: "demandeur" },
  { nom: "support-portail-ticket-320px", chemin: ticketDuPortail, session: "demandeur", largeur: 320 },
  { nom: "support-portail-mes-tickets-320px", chemin: "/mes-tickets", session: "demandeur", largeur: 320 },
  { nom: "support-portail-mon-materiel-320px", chemin: "/mon-materiel", session: "demandeur", largeur: 320 },
  // Cloture de l'audit #166 : authentification, confirmations prouvees, demande de poste, A propos et vues mobiles (320 px)
  { nom: "auth-connexion-320px", chemin: "/", sansSession: true, largeur: 320 },
  { nom: "auth-connexion-oubli", chemin: "/", sansSession: true, simuler: simulerOubliMotDePasse, preparer: oubliMotDePasse },
  { nom: "auth-connexion-sso-erreur", chemin: "/?sso_erreur=mfa", sansSession: true, simuler: simulerSsoActif },
  { nom: "auth-reinitialisation-sans-jeton", chemin: "/reinitialisation", sansSession: true },
  { nom: "auth-reinitialisation-formulaire", chemin: "/reinitialisation?token=jetonfictif00000000000000000000", sansSession: true },
  { nom: "auth-reinitialisation-320px", chemin: "/reinitialisation?token=jetonfictif00000000000000000000", sansSession: true, largeur: 320 },
  { nom: "auth-sso-retour-erreur", chemin: "/sso", sansSession: true },
  { nom: "auth-mot-de-passe-provisoire", chemin: "/", simuler: simulerMotDePasseProvisoire },
  { nom: "auth-mot-de-passe-provisoire-320px", chemin: "/", largeur: 320, simuler: simulerMotDePasseProvisoire },
  { nom: "confirmations-a-valider-rempli", chemin: "/a-valider", simuler: simulerAValider },
  { nom: "confirmations-a-valider-320px", chemin: "/a-valider", largeur: 320, simuler: simulerAValider },
  { nom: "confirmations-carte", chemin: `/confirmations/${ID_CONFIRMATION_SIMULEE}`, simuler: simulerCarteConfirmation, preparer: deplierDetailsConfirmation },
  { nom: "confirmations-carte-320px", chemin: `/confirmations/${ID_CONFIRMATION_SIMULEE}`, largeur: 320, simuler: simulerCarteConfirmation, preparer: carteConfirmationVisible },
  { nom: "confirmations-introuvable", chemin: "/confirmations/00000000000000000000000000000000" },
  { nom: "personnes-demande-poste", chemin: "/utilisateurs", simuler: simulerDemandePoste, preparer: fenetreDemandePoste },
  { nom: "personnes-demande-poste-320px", chemin: "/utilisateurs", largeur: 320, simuler: simulerDemandePoste, preparer: fenetreDemandePoste },
  { nom: "a-propos-maj", chemin: "/a-propos", simuler: simulerAProposMaj },
  { nom: "a-propos-320px", chemin: "/a-propos", largeur: 320, simuler: simulerAProposMaj },
  { nom: "charte-notification", chemin: "/", simuler: simulerNotification, preparer: notificationVisible },
  { nom: "tableau-de-bord-320px", chemin: "/", largeur: 320 },
  { nom: "personnes-entites-320px", chemin: "/entites", largeur: 320 },
  { nom: "parc-renouvellements-320px", chemin: "/materiel?vue=renouvellements", largeur: 320 },
  { nom: "parc-renouveler-320px", chemin: "/renouveler", largeur: 320 },
  { nom: "cycle-chartes-320px", chemin: "/chartes", largeur: 320 },
  { nom: "pilotage-rgpd-320px", chemin: "/rgpd", largeur: 320 },
  { nom: "pilotage-import-320px", chemin: "/import", largeur: 320 },
  { nom: "pilotage-parametrage-integrations-320px", chemin: "/parametres?onglet=integrations", largeur: 320 },
  // Evenements sortants (lot P16b) : etats de l'envoi, lecture en echec et vue 320 px (reponses simulees fictives)
  { nom: "parametrage-webhooks-normal", chemin: "/parametres?onglet=evenements-sortants", simuler: simulerWebhooks("normal") },
  { nom: "parametrage-webhooks-en-echec", chemin: "/parametres?onglet=evenements-sortants", simuler: simulerWebhooks("en_echec") },
  { nom: "parametrage-webhooks-desactive", chemin: "/parametres?onglet=evenements-sortants", simuler: simulerWebhooks("desactive") },
  { nom: "parametrage-webhooks-configuration-refusee", chemin: "/parametres?onglet=evenements-sortants", simuler: simulerWebhooks("configuration_refusee") },
  { nom: "parametrage-webhooks-erreur-lecture", chemin: "/parametres?onglet=evenements-sortants", simuler: simulerWebhooks("erreur") },
  { nom: "parametrage-webhooks-320px", chemin: "/parametres?onglet=evenements-sortants", largeur: 320, simuler: simulerWebhooks("normal") },
  { nom: "pilotage-parametrage-postes-320px", chemin: "/parametres?onglet=postes", largeur: 320 },
  { nom: "pilotage-stockage-320px", chemin: "/stockage", largeur: 320 },
  { nom: "pilotage-sauvegarde-320px", chemin: "/stockage?vue=sauvegarde", largeur: 320 },
  // Etats vides illustres (charte Nuit, lot A2)
  { nom: "vide-materiel", chemin: "/materiel", simuler: simulerMaterielVide },
  { nom: "vide-utilisateurs-filtre-320px", chemin: "/utilisateurs", largeur: 320, preparer: filtrerUtilisateursVide },
  { nom: "vide-tickets", chemin: "/tickets", simuler: simulerTicketsVide },
  { nom: "vide-portail-mes-tickets", chemin: "/mes-tickets", session: "demandeur", simuler: simulerTicketsVide },
  // Assistant de creation de jeton en 5 questions (charte Nuit, lot E2)
  { nom: "parametrage-jeton-assistant-q1", chemin: "/parametres?onglet=integrations", preparer: assistantJetonQ1 },
  { nom: "parametrage-jeton-assistant-q3", chemin: "/parametres?onglet=integrations", preparer: assistantJetonQ3 },
  { nom: "parametrage-jeton-assistant-verif", chemin: "/parametres?onglet=integrations", preparer: assistantJetonVerification },
  { nom: "parametrage-jeton-assistant-320px", chemin: "/parametres?onglet=integrations", largeur: 320, preparer: assistantJetonQ3 },
  // Changements EDR (PR 3/10)
  { nom: "parc-changements-edr", chemin: "/materiel?vue=changements-edr", simuler: simulerChangementsEdr },
];
