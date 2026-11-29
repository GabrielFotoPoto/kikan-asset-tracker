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

// Translitteration commune (meme table que backend/app/accents.py, LIGATURES) : ligatures et lettres que NFD ne decompose pas
// (oe, ae, eszett, o barre, l barre...) developpees, puis accents retires. Casse conservee.
const LIGATURES = {
  "\u0153": "oe", "\u0152": "OE", "\u00e6": "ae", "\u00c6": "AE", "\u00df": "ss", "\u1e9e": "SS", "\u00f8": "o", "\u00d8": "O",
  "\u0142": "l", "\u0141": "L", "\u0111": "d", "\u0110": "D", "\u0131": "i", "\u00fe": "th", "\u00de": "TH",
};
const MOTIF_LIGATURES = new RegExp("[" + Object.keys(LIGATURES).join("") + "]", "g");

export const translitterer = (v) =>
  String(v || "").replace(MOTIF_LIGATURES, (c) => LIGATURES[c]).normalize("NFD").replace(/[\u0300-\u036f]/g, "");

// Acronyme propose (comme backend/app/docname.py acronyme_defaut) : initiale du prenom + 2 premieres lettres du nom, X en complement.
const lettres = (v) => translitterer(v).toUpperCase().replace(/[^A-Z]/g, "");
export const acronymePropose = (prenom, nom) => (lettres(prenom).slice(0, 1) + lettres(nom).slice(0, 2)).padEnd(3, "X").slice(0, 3);
