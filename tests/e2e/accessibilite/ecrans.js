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
// principale), sansSession (ecran vu avant connexion). Ecrans non couverts (etat particulier) : portail salarie, signature
// en cours, parcours d'arrivee et de depart, fenetres de confirmation ; voir tests/e2e/README.md.
import { ticketIncident } from "../captures/catalogue.js";

const ONGLETS_PARAMETRAGE = [
  "Types d'actifs", "Categories de besoin", "Services", "Postes", "Couts de remplacement", "Marques et modeles", "Tickets",
  "Revue des acces", "E-mails", "Integrations", "Apparence", "Modele de PDF", "Authentification", "Etat du scellement",
];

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
];
