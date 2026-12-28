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
// English dictionary (en-GB) : assembles the domains in ./en/. Same keys and {parameters} as fr.js (parity test: i18n.test.js).
// Parametres : {nom}. Pluriel : paire "cle.one" / "cle.other" avec {n} (voir tn() dans ../i18n.js).
import commun from "./en/commun.js";
import cadre from "./en/cadre.js";
import accueil from "./en/accueil.js";
import materiel from "./en/materiel.js";
import comptes from "./en/comptes.js";
import parcours from "./en/parcours.js";
import tickets from "./en/tickets.js";
import fuites from "./en/fuites.js";
import chartes from "./en/chartes.js";
import parametrage from "./en/parametrage.js";
import jetons from "./en/jetons.js";
import exploitation from "./en/exploitation.js";
import erreurs from "./en/erreurs.js";
export default {
  ...commun,
  ...cadre,
  ...accueil,
  ...materiel,
  ...comptes,
  ...parcours,
  ...tickets,
  ...fuites,
  ...chartes,
  ...parametrage,
  ...jetons,
  ...exploitation,
  ...erreurs,
};
