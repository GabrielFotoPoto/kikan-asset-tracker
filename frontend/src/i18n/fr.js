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
// Dictionnaire francais : langue par defaut et langue de repli. Assemble les domaines de ./fr/ (une cle = "domaine.element").
// Parametres : {nom}. Pluriel : paire "cle.one" / "cle.other" avec {n} (voir tn() dans ../i18n.js).
import commun from "./fr/commun.js";
import cadre from "./fr/cadre.js";
import accueil from "./fr/accueil.js";
import materiel from "./fr/materiel.js";
import comptes from "./fr/comptes.js";
import parcours from "./fr/parcours.js";
import tickets from "./fr/tickets.js";
import fuites from "./fr/fuites.js";
import chartes from "./fr/chartes.js";
import parametrage from "./fr/parametrage.js";
import jetons from "./fr/jetons.js";
import exploitation from "./fr/exploitation.js";
import erreurs from "./fr/erreurs.js";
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
