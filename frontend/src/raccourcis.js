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

// Raccourcis clavier de la charte : Ctrl K (palette), Ctrl Entree (valider le formulaire courant) et Echap partout ;
// touches d'une seule lettre (J, K, E, R) seulement dans une liste qui a le focus, desactivables dans Mon compte
// (WCAG 2.1.4). Fonctions pures : les composants (Palette, Tableau, App) s'y appuient.

export const CLE_LETTRES = "kikan_raccourcis_lettres";
const EVENEMENT_LETTRES = "kikan-raccourcis-lettres";

const SANS_SAISIE = new Set(["button", "checkbox", "radio", "submit", "reset", "range", "color", "file", "image"]);

// Champ ou le clavier sert a ecrire : une lettre tapee y reste une lettre, jamais un raccourci.
export function estSaisie(el) {
  if (!el || !el.tagName) return false;
  const balise = el.tagName.toLowerCase();
  if (balise === "textarea" || balise === "select") return true;
  if (balise === "input") return !SANS_SAISIE.has((el.type || "text").toLowerCase());
  return el.isContentEditable === true;
}

const avecCommande = (e) => (e.ctrlKey || e.metaKey) && !e.altKey;

export function estOuverturePalette(e) {
  return avecCommande(e) && !e.shiftKey && (e.key || "").toLowerCase() === "k";
}

export function estValidation(e) {
  return avecCommande(e) && e.key === "Enter";
}

// Ctrl Entree : { form, bouton } a valider, ou null. Meme regle que la touche Entree native : le formulaire qui contient
// l'element actif, par son bouton d'envoi, et rien si ce bouton manque ou est desactive (un traitement en cours ou une
// saisie incomplete le desactivent). Une touche maintenue ne renvoie pas le formulaire. Un formulaire marque
// data-ctrl-entree="non" (confirmation de suppression) n'est jamais valide au clavier sans viser son bouton.
export function validationClavier(e) {
  if (!estValidation(e) || e.repeat || !e.target || typeof e.target.closest !== "function") return null;
  const form = e.target.closest("form");
  if (!form || form.getAttribute?.("data-ctrl-entree") === "non") return null;
  const bouton = form.querySelector?.('button[type="submit"], button:not([type]), input[type="submit"]');
  return bouton && !bouton.disabled ? { form, bouton } : null;
}

const FLECHES = { ArrowDown: "suivant", ArrowUp: "precedent", Home: "premier", End: "dernier", Enter: "ouvrir" };
const LETTRES = { j: "suivant", k: "precedent", e: "modifier", r: "actualiser" };

// Action demandee dans une liste qui a le focus, ou null. Les lettres seules ne valent que si elles sont activees.
export function actionListe(e, { lettres }) {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (FLECHES[e.key] && !e.shiftKey) return FLECHES[e.key];
  if (!lettres || e.shiftKey || estSaisie(e.target)) return null;
  return LETTRES[e.key] || null;
}

// Rang de la ligne visee : borne aux extremites (pas de retour en boucle, la position reste previsible).
export function rangSuivant(action, rang, total) {
  if (total <= 0) return -1;
  if (action === "premier") return 0;
  if (action === "dernier") return total - 1;
  if (action === "suivant") return Math.min(rang + 1, total - 1);
  if (action === "precedent") return Math.max(rang - 1, 0);
  return rang;
}

export function lettresActives(stockage = globalThis.localStorage) {
  try {
    return stockage?.getItem(CLE_LETTRES) !== "non";
  } catch {
    return true;
  }
}

export function enregistrerLettres(actives, stockage = globalThis.localStorage) {
  try {
    if (actives) stockage.removeItem(CLE_LETTRES);
    else stockage.setItem(CLE_LETTRES, "non");
  } catch { /* navigation privee : le choix vaut pour cette page seulement */ }
  globalThis.dispatchEvent?.(new Event(EVENEMENT_LETTRES));
}

export function surChangementLettres(rappel) {
  globalThis.addEventListener?.(EVENEMENT_LETTRES, rappel);
  return () => globalThis.removeEventListener?.(EVENEMENT_LETTRES, rappel);
}

// Libelle lisible d'un raccourci selon la plate-forme (Cmd sur Mac).
export function libelleTouche(touches, plateforme = globalThis.navigator?.platform || "") {
  return /Mac/i.test(plateforme) ? touches.replace(/^Ctrl\b/, "Cmd") : touches;
}
