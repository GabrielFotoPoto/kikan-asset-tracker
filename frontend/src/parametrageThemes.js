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

import { t } from "./i18n.js";

const CLES_THEMES = ["referentiels", "support", "connexion", "jetons"];

function entreeTheme(cle) {
  return [
    cle,
    getLibelle(cle),
    getResume(cle),
  ];
}

const getLibelle = (cle) => t(`parametrage.theme.${cle}.libelle`);
const getResume = (cle) => t(`parametrage.theme.${cle}.resume`);

// Themes du parametrage : cle, libelle et resume affiches au-dessus des cartes (evalues dans la langue active).
export const THEMES_PARAMETRAGE = CLES_THEMES.map((cle) => {
  const ligne = [cle];
  Object.defineProperty(ligne, 1, { get: () => getLibelle(cle), enumerable: true });
  Object.defineProperty(ligne, 2, { get: () => getResume(cle), enumerable: true });
  ligne.length = 3;
  return ligne;
});

// Sections du parametrage rangees dans chaque theme (cles de parametrage.js).
export const SECTIONS_PAR_THEME = {
  referentiels: ["types", "categories-besoin", "services", "postes", "couts", "marques"],
  support: ["tickets", "revue-acces", "mail", "accueil", "pdf", "etat", "previsions"],
  connexion: ["auth", "apparence"],
  jetons: ["integrations", "evenements-sortants"],
};

// Theme qui porte une section du parametrage ; undefined pour une cle inconnue.
export function themeDeSection(cle) {
  return CLES_THEMES.find((theme) => SECTIONS_PAR_THEME[theme].includes(cle));
}

export const sectionsDuTheme = (theme) => SECTIONS_PAR_THEME[theme] || [];

export const libelleTheme = (theme) => (CLES_THEMES.includes(theme) ? entreeTheme(theme)[1] : "");

export const resumeTheme = (theme) => (CLES_THEMES.includes(theme) ? entreeTheme(theme)[2] : "");

// Theme ouvert par defaut : celui de la premiere section du parametrage.
export const THEME_PAR_DEFAUT = "referentiels";
