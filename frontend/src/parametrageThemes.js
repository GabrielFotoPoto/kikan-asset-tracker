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

// Thematiques de l'ecran Parametrage (refonte Nuit, lot E1) : les sections du parametrage (?onglet=) rangees en quatre
// themes lisibles, un theme par fichier de cartes (pages/parametres/Theme*.jsx). Logique d'affichage pure, testee
// (parametrageThemes.test.js) : aucune section du parametrage n'est orpheline ni rangee deux fois.

// Themes du parametrage : cle, libelle et resume affiches au-dessus des cartes.
export const THEMES_PARAMETRAGE = [
  ["referentiels", "Référentiels métier", "Types, catégories, services, postes, marques et coûts que Kikan propose partout."],
  ["support", "Support et conformité", "Tickets, revue des accès, e-mails, documents et scellement."],
  ["connexion", "Connexion et annuaire", "Comment les personnes se connectent à Kikan, et l'icône de l'application."],
  ["jetons", "Jetons et assistant", "Le connecteur GLPI, l'accès limité donné aux assistants externes et les événements envoyés à d'autres outils."],
];

// Sections du parametrage rangees dans chaque theme (cles de parametrage.js).
export const SECTIONS_PAR_THEME = {
  referentiels: ["types", "categories-besoin", "services", "postes", "couts", "marques"],
  support: ["tickets", "revue-acces", "mail", "pdf", "etat"],
  connexion: ["auth", "apparence"],
  jetons: ["integrations", "evenements-sortants"],
};

// Theme qui porte une section du parametrage ; undefined pour une cle inconnue.
export function themeDeSection(cle) {
  return THEMES_PARAMETRAGE.map(([theme]) => theme).find((theme) => SECTIONS_PAR_THEME[theme].includes(cle));
}

export const sectionsDuTheme = (theme) => SECTIONS_PAR_THEME[theme] || [];

export const libelleTheme = (theme) => THEMES_PARAMETRAGE.find(([cle]) => cle === theme)?.[1] || "";

export const resumeTheme = (theme) => THEMES_PARAMETRAGE.find(([cle]) => cle === theme)?.[2] || "";

// Theme ouvert par defaut : celui de la premiere section du parametrage.
export const THEME_PAR_DEFAUT = "referentiels";
