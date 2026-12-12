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

// Theme de l'interface : par defaut, Kikan suit le reglage du systeme (color-scheme: light dark et light-dark() dans
// styles.css). Un choix explicite (Mon compte) est memorise par navigateur et rejoue au chargement par
// public/theme-init.js (meme cle, memes valeurs) ; il pose data-theme sur <html>.

import { t } from "./i18n.js";

export const CLE_THEME = "kikan_theme";
export const CHOIX_THEME = [["systeme", "Système"], ["clair", "Clair"], ["sombre", "Nuit"]];
export const choixTheme = () => [
  ["systeme", t("cadre.compte.theme.systeme")],
  ["clair", t("cadre.compte.theme.clair")],
  ["sombre", t("cadre.compte.theme.sombre")],
];
const ATTRIBUT = { clair: "light", sombre: "dark" };

export function lireTheme(stockage = globalThis.localStorage) {
  try {
    const choix = stockage?.getItem(CLE_THEME);
    return ATTRIBUT[choix] ? choix : "systeme";
  } catch {
    return "systeme";
  }
}

export function attributTheme(choix) {
  return ATTRIBUT[choix] || null;
}

export function appliquerTheme(choix, racine = globalThis.document?.documentElement, stockage = globalThis.localStorage) {
  const attribut = attributTheme(choix);
  if (racine) {
    if (attribut) racine.setAttribute("data-theme", attribut);
    else racine.removeAttribute("data-theme");
  }
  try {
    if (attribut) stockage.setItem(CLE_THEME, choix);
    else stockage.removeItem(CLE_THEME);
  } catch { /* navigation privee : le choix n'est pas memorise */ }
}
