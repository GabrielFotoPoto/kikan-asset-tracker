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

// Lecture des jetons de couleur de styles.css et calcul des contrastes WCAG 2.2, pour le test de la charte
// (contrastes.test.js). Jamais importe par l'application : outil de verification seulement.

const THEMES = { clair: 0, sombre: 1 };

// Jetons du bloc :root : nom -> [valeur claire, valeur sombre] (texte brut, var() non resolus).
export function lireJetons(css) {
  const sansCommentaires = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const debut = sansCommentaires.indexOf(":root {");
  const racine = sansCommentaires.slice(debut, sansCommentaires.indexOf("}", debut));
  const jetons = {};
  for (const [, nom, valeur] of racine.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    const ld = valeur.trim().match(/^light-dark\((.+)\)$/);
    jetons[nom] = ld ? coupeEnDeux(ld[1]) : [valeur.trim(), valeur.trim()];
  }
  return jetons;
}

// "rgba(1, 2, 3, 0.5), #fff" -> ["rgba(1, 2, 3, 0.5)", "#fff"] : la virgule de separation est hors parentheses.
function coupeEnDeux(texte) {
  let profondeur = 0;
  for (let i = 0; i < texte.length; i += 1) {
    if (texte[i] === "(") profondeur += 1;
    else if (texte[i] === ")") profondeur -= 1;
    else if (texte[i] === "," && profondeur === 0) return [texte.slice(0, i).trim(), texte.slice(i + 1).trim()];
  }
  throw new Error(`light-dark sans deux valeurs : ${texte}`);
}

// Couleur [r, g, b, alpha] d'un jeton dans un theme, alias var(--x) suivis.
export function couleur(jetons, nom, theme) {
  const brut = jetons[nom]?.[THEMES[theme]];
  if (brut === undefined) throw new Error(`jeton inconnu : ${nom}`);
  const alias = brut.match(/^var\((--[\w-]+)\)$/);
  if (alias) return couleur(jetons, alias[1], theme);
  return analyser(brut);
}

export function analyser(texte) {
  const hex = texte.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (hex) {
    const h = hex[1].length === 3 ? [...hex[1]].map((c) => c + c).join("") : hex[1];
    return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)).concat(1);
  }
  const rgba = texte.match(/^rgba?\(\s*(\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\s*\)$/);
  if (rgba) return [Number(rgba[1]), Number(rgba[2]), Number(rgba[3]), rgba[4] === undefined ? 1 : Number(rgba[4])];
  throw new Error(`couleur non reconnue : ${texte}`);
}

// Couleur translucide posee sur un fond opaque (alpha compose).
export function composer([r, g, b, a], [fr, fg, fb]) {
  return [r * a + fr * (1 - a), g * a + fg * (1 - a), b * a + fb * (1 - a), 1];
}

function luminance([r, g, b]) {
  const canal = (v) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b);
}

export function ratio(a, b) {
  const [l1, l2] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (l1 + 0.05) / (l2 + 0.05);
}

// Contraste d'une paire de jetons ; un fond translucide est compose sur `sous` (le pire fond vu au travers).
export function contraste(jetons, avant, fond, theme, sous = null) {
  let f = couleur(jetons, fond, theme);
  if (f[3] < 1) {
    if (!sous) throw new Error(`fond translucide ${fond} sans fond de reference`);
    f = composer(f, couleur(jetons, sous, theme));
  }
  return ratio(couleur(jetons, avant, theme), f);
}
