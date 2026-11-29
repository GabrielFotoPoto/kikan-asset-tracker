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

// Catalogue des captures de docs/captures produites automatiquement, sur le jeu de demonstration fictif (scripts/demo_data.py).
// Une entree = un fichier docs/captures/<nom>.png. Champs :
//   chemin   adresse a ouvrir (ou fonction async (page) => adresse, pour un identifiant connu seulement a l'execution)
//   onglet   bouton d'onglet a cliquer apres le chargement (Parametrage, Statistiques)
//   cadre    "page" (fenetre entiere, menu compris : defaut), "contenu" (zone principale seule) ou un selecteur CSS
//   hauteur  hauteur de la fenetre (defaut 900) ; largeur idem (defaut 1440)
//   theme    "light" (defaut) ou "dark"
//   sansSession  page vue avant connexion
//   preparer async (page) => {...} : action avant la capture (ouvrir une fenetre, saisir une recherche...)
// Les captures non listees ici (portail salarie, signature en cours, echange, GLPI, SharePoint, DocuWare, e-mails recus,
// alerte de sauvegarde...) demandent un etat particulier : elles restent manuelles pour l'instant (voir tests/e2e/README.md).
import { apiGet } from "../lib/session.js";

export async function ticketIncident(page) {
  const { items } = await apiGet(page.request, "/tickets?niveau_securite=incident");
  if (!items?.length) throw new Error("aucun ticket incident dans le jeu de demonstration");
  return `/tickets/${items[0].id}`;
}

export const CAPTURES = [
  // Guide utilisateur
  { nom: "guide-connexion", chemin: "/", sansSession: true, cadre: ".login-wrap .card" },
  { nom: "icone-connexion", chemin: "/", sansSession: true, cadre: ".login-wrap .card" },
  { nom: "interface-tableau-de-bord", chemin: "/", hauteur: 1296 },
  { nom: "guide-tableau-de-bord", chemin: "/", cadre: "contenu" },
  { nom: "guide-utilisateurs", chemin: "/utilisateurs", cadre: "contenu" },
  { nom: "guide-materiel", chemin: "/materiel", cadre: "contenu" },
  { nom: "guide-remises", chemin: "/remises", cadre: "contenu" },
  { nom: "guide-sorties", chemin: "/sorties", cadre: "contenu" },
  { nom: "besoins-file-informatique", chemin: "/besoins", cadre: "contenu" },
  { nom: "tickets-liste", chemin: "/tickets", hauteur: 1296 },
  { nom: "tickets-detail-securite", chemin: ticketIncident, hauteur: 1650 },
  { nom: "revue-anomalies", chemin: "/revues", cadre: "contenu" },
  { nom: "previsions", chemin: "/previsions", cadre: "contenu" },
  { nom: "renouvellements", chemin: "/renouvellements", cadre: "contenu" },
  { nom: "statistiques-filtres", chemin: "/statistiques", cadre: "contenu" },
  { nom: "tickets-statistiques", chemin: "/statistiques", onglet: "Tickets", cadre: "contenu" },
  {
    nom: "parametrage-postes", chemin: "/parametres", onglet: "Postes", cadre: "contenu",
    preparer: async (page) => {
      await page.getByLabel("Afficher les postes desactives").check();  // le jeu de demonstration en compte un
    },
  },
  { nom: "couts-remplacement", chemin: "/parametres", onglet: "Couts de remplacement", cadre: "contenu" },
  { nom: "a-propos", chemin: "/a-propos", cadre: "contenu" },
  { nom: "import-annulation", chemin: "/import", cadre: "contenu" },
  { nom: "rgpd-purge", chemin: "/rgpd", hauteur: 1500 },
  { nom: "emails-reglages", chemin: "/parametres", onglet: "E-mails", cadre: "contenu" },
  { nom: "icone-apparence", chemin: "/parametres", onglet: "Apparence", cadre: "contenu" },
  { nom: "parametrage-tickets", chemin: "/parametres", onglet: "Tickets", hauteur: 1400 },
  { nom: "parametrage-ad-ldap", chemin: "/parametres", onglet: "Authentification", cadre: "contenu" },
  { nom: "parametrage-integrations", chemin: "/parametres", onglet: "Integrations", cadre: "contenu" },

  // README et documents techniques
  { nom: "interface-theme-sombre", chemin: "/", theme: "dark" },
  { nom: "interface-materiel-filtres", chemin: "/materiel?statut=stock", cadre: "contenu" },
  { nom: "interface-mobile", chemin: "/materiel", largeur: 390, hauteur: 844 },
  {
    nom: "interface-recherche-globale", chemin: "/",
    preparer: async (page) => {
      await page.keyboard.press("Control+k");
      await page.keyboard.type("Martin");
      await page.waitForTimeout(400);  // resultats de la recherche (requete differee a la frappe)
    },
  },
  { nom: "comptes-liste-perimetres", chemin: "/comptes", cadre: "contenu" },
  { nom: "sauvegarde-etat", chemin: "/sauvegarde", cadre: "contenu" },
];
