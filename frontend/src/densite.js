/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

// Densite d'affichage des listes : Confortable (60 px) par defaut ou Compact (40 px).
// Preference purement locale au navigateur (localStorage), aucune donnee envoyee ni stockee cote serveur.

export const CLE_DENSITE = "kikan_densite";
export const DENSITE_CONFORTABLE = "confortable";
export const DENSITE_COMPACT = "compact";
export const DENSITE_DEFAUT = DENSITE_CONFORTABLE;
export const CHOIX_DENSITE = [
  [DENSITE_CONFORTABLE, "Confortable"],
  [DENSITE_COMPACT, "Compact"],
];
export const HAUTEURS_LIGNE_PX = {
  [DENSITE_CONFORTABLE]: 60,
  [DENSITE_COMPACT]: 40,
};

const VALEURS_VALIDES = new Set([DENSITE_CONFORTABLE, DENSITE_COMPACT]);
const abonnes = new Set();

function stockageParDefaut() {
  try {
    return typeof window !== "undefined" ? window.localStorage : undefined;
  } catch {
    return undefined;
  }
}

export function estDensiteValide(valeur) {
  return typeof valeur === "string" && VALEURS_VALIDES.has(valeur);
}

export function lireDensite(stockage = stockageParDefaut()) {
  try {
    const valeur = stockage?.getItem(CLE_DENSITE);
    return estDensiteValide(valeur) ? valeur : DENSITE_DEFAUT;
  } catch {
    return DENSITE_DEFAUT;
  }
}

export function appliquerAttributDensite(choix, racine = globalThis.document?.documentElement) {
  if (!racine) return;
  if (choix === DENSITE_COMPACT) racine.setAttribute("data-densite", DENSITE_COMPACT);
  else racine.removeAttribute("data-densite");
}

export function enregistrerDensite(
  choix,
  stockage = stockageParDefaut(),
  racine = globalThis.document?.documentElement,
) {
  if (!estDensiteValide(choix)) return lireDensite(stockage);
  try {
    stockage?.setItem(CLE_DENSITE, choix);
  } catch {
    /* navigation privee ou stockage bloque : le choix s'applique tout de meme a la page courante */
  }
  appliquerAttributDensite(choix, racine);
  for (const rappel of [...abonnes]) rappel(choix);
  return choix;
}

export function surChangementDensite(rappel) {
  abonnes.add(rappel);
  const surStorage = (e) => {
    if (!e || e.key === null || e.key === CLE_DENSITE) {
      const nouvelle = lireDensite();
      appliquerAttributDensite(nouvelle);
      rappel(nouvelle);
    }
  };
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("storage", surStorage);
  }
  return () => {
    abonnes.delete(rappel);
    if (typeof window !== "undefined" && typeof window.removeEventListener === "function") {
      window.removeEventListener("storage", surStorage);
    }
  };
}
