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
// Socle i18n de l'interface : francais (defaut et repli) et anglais (en-GB), une seule langue pour toute l'instance.
// La langue est fixee une fois au demarrage (main.jsx), avant le premier rendu : changer de langue = recharger la page.
// Sans dependance : dictionnaires plats (i18n/fr.js, i18n/en.js), formats via Intl.
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";

export const LANGUE_DEFAUT = "fr";
export const DICTIONNAIRES = { fr, en };
// Liste blanche : la langue n'est jamais recopiee telle quelle dans lang, une cle ou un chemin.
const LOCALES = { fr: "fr-FR", en: "en-GB" };

let langue = LANGUE_DEFAUT;

export const langueValide = (valeur) => (typeof valeur === "string" && Object.hasOwn(LOCALES, valeur) ? valeur : LANGUE_DEFAUT);

export function definirLangue(valeur) {
  langue = langueValide(valeur);
  return langue;
}

export const langueActive = () => langue;
export const localeActive = () => LOCALES[langue];

// Attribut lang de la page (RGAA 8.3) : l'index.html statique reste "fr" tant que la langue n'est pas connue.
export function appliquerLangue(doc = globalThis.document) {
  doc.documentElement.lang = langue;
}

// Fabrique un objet Intl par locale active (Intl.NumberFormat et Collator sont couteux a construire).
export function parLocale(fabrique) {
  const memo = new Map();
  return () => {
    const locale = localeActive();
    if (!memo.has(locale)) memo.set(locale, fabrique(locale));
    return memo.get(locale);
  };
}

const lire = (dico, cle) => {
  const valeur = dico && Object.hasOwn(dico, cle) ? dico[cle] : undefined;
  return typeof valeur === "string" && valeur !== "" ? valeur : undefined;
};

// Texte de la langue demandee, sinon du francais, sinon la cle (oubli de developpement, signale par le test de parite).
// Les parametres absents restent tels quels ; le resultat est du texte brut (React echappe, jamais de HTML).
export function traduire(dicos, langueDemandee, cle, params) {
  const texte = lire(dicos[langueDemandee], cle) ?? lire(dicos[LANGUE_DEFAUT], cle) ?? cle;
  return texte.replace(/\{(\w+)\}/g, (brut, nom) => (params && Object.hasOwn(params, nom) ? String(params[nom]) : brut));
}

export const t = (cle, params) => traduire(DICTIONNAIRES, langue, cle, params);

const reglesPluriel = parLocale((locale) => new Intl.PluralRules(locale));

// Pluriel : cle.one ou cle.other selon la langue (en francais 0 et 1 sont au singulier, en anglais seul 1). {n} est fourni.
export function tn(cle, n, params) {
  const categorie = reglesPluriel().select(n) === "one" ? "one" : "other";
  return t(`${cle}.${categorie}`, { n, ...params });
}
