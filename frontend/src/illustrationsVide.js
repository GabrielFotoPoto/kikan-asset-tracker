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

// Traces SVG au trait (currentColor, sans remplissage ni style en ligne) pour les etats vides (charte Nuit, lot A2).
// Module pur sans JSX pour etre verifie directement par node --test.
export const ILLUSTRATIONS_VIDE = {
  vide: {
    viewBox: "0 0 88 88",
    strokeWidth: "2.2",
    formes: [
      ["circle", { cx: "38", cy: "38", r: "22" }],
      ["path", { d: "M54 54l18 18" }],
      ["circle", { cx: "38", cy: "32", r: "6" }],
      ["path", { d: "M26 49c2-6 7-9 12-9s10 3 12 9" }],
    ],
  },
  boite: {
    viewBox: "0 0 64 64",
    strokeWidth: "2.2",
    formes: [
      ["path", { d: "M10 22l22-10 22 10v22L32 54 10 44z" }],
      ["path", { d: "M10 22l22 10 22-10M32 32v22" }],
    ],
  },
  ticket: {
    viewBox: "0 0 64 64",
    strokeWidth: "2.2",
    formes: [
      ["path", { d: "M8 24v-6a4 4 0 0 1 4-4h40a4 4 0 0 1 4 4v6a6 6 0 0 0 0 12v6a4 4 0 0 1-4 4H12a4 4 0 0 1-4-4v-6a6 6 0 0 0 0-12z" }],
      ["path", { d: "M40 16v32" }],
    ],
  },
  courbe: {
    viewBox: "0 0 64 64",
    strokeWidth: "2.2",
    formes: [
      ["path", { d: "M8 8v48h48" }],
      ["path", { d: "M14 44l12-12 10 8 16-22" }],
      ["circle", { cx: "52", cy: "18", r: "3" }],
    ],
  },
  recu: {
    viewBox: "0 0 64 64",
    strokeWidth: "2.2",
    formes: [
      ["path", { d: "M14 8h36v48l-6-4-6 4-6-4-6 4-6-4-6 4z" }],
      ["path", { d: "M22 20h20M22 29h20M22 38h12" }],
    ],
  },
  ok: {
    viewBox: "0 0 72 72",
    strokeWidth: "2.4",
    formes: [
      ["circle", { cx: "36", cy: "36", r: "26" }],
      ["path", { d: "M24 37l8 8 16-18" }],
    ],
  },
};

export const NOMS_ILLUSTRATIONS_VIDE = Object.keys(ILLUSTRATIONS_VIDE);

export function definitionIllustrationVide(nom = "vide") {
  return ILLUSTRATIONS_VIDE[nom] || ILLUSTRATIONS_VIDE.vide;
}

function estVide(valeur) {
  if (valeur === null || valeur === undefined || typeof valeur === "boolean") return true;
  return typeof valeur === "string" && valeur.trim() === "";
}

// Garantit au plus une action de sortie dans un etat vide (prop action prioritaire, sinon premier enfant exploitable).
export function actionUniqueEtatVide(action, enfants) {
  if (!estVide(action)) return action;
  const liste = Array.isArray(enfants) ? enfants : [enfants];
  for (const enfant of liste) {
    if (!estVide(enfant)) return enfant;
  }
  return null;
}
