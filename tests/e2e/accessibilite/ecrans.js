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
// contraire a celui du systeme). Ecrans non couverts (etat particulier) : signature en cours, parcours de depart ;
// voir tests/e2e/README.md.
import { ticketIncident } from "../captures/catalogue.js";
import { apiGet } from "../lib/session.js";

const ONGLETS_PARAMETRAGE = [
  "Types d'actifs", "Categories de besoin", "Services", "Postes", "Couts de remplacement", "Marques et modeles", "Tickets",
  "Revue des acces", "E-mails", "Integrations", "Apparence", "Modele de PDF", "Authentification", "Etat du scellement",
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
  await page.getByRole("checkbox", { name: "Selectionner les lignes de la page" }).check();
  await page.getByRole("button", { name: "Supprimer la selection..." }).click();
  await page.getByRole("alertdialog").waitFor();
}

async function ouvrirMenuMobile(page) {
  await page.getByRole("button", { name: "Menu" }).click();
}

function nomFichier(texte) {
  return texte.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

export const ECRANS = [
  { nom: "connexion", chemin: "/", sansSession: true },
  { nom: "tableau-de-bord", chemin: "/" },
  { nom: "entites", chemin: "/entites" },
  { nom: "utilisateurs", chemin: "/utilisateurs" },
  { nom: "materiel", chemin: "/materiel" },
  { nom: "acces", chemin: "/acces" },
  { nom: "besoins", chemin: "/besoins" },
  { nom: "tickets", chemin: "/tickets" },
  { nom: "ticket-detail", chemin: ticketIncident },
  { nom: "remises", chemin: "/remises" },
  { nom: "chartes", chemin: "/chartes" },
  { nom: "sorties", chemin: "/sorties" },
  { nom: "rapports", chemin: "/rapports" },
  { nom: "statistiques", chemin: "/statistiques" },
  { nom: "previsions", chemin: "/previsions" },
  { nom: "renouvellements", chemin: "/renouvellements" },
  { nom: "revues", chemin: "/revues" },
  { nom: "rgpd", chemin: "/rgpd" },
  { nom: "import", chemin: "/import" },
  ...ONGLETS_PARAMETRAGE.map((onglet) => ({ nom: `parametrage-${nomFichier(onglet)}`, chemin: "/parametres", onglet })),
  { nom: "comptes", chemin: "/comptes" },
  { nom: "stockage", chemin: "/stockage" },
  { nom: "sauvegarde", chemin: "/sauvegarde" },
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
  { nom: "portail-390px-menu", chemin: "/mes-tickets", session: "demandeur", largeur: 390, preparer: ouvrirMenuMobile },
];
