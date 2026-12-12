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

// Logique pure de la feuille « Dupliquer » (materiel) : le serveur (backend/app/duplication_materiel.py) reste seul juge des lignes.
export const MAX_EXEMPLAIRES = 50;

const LIGNE_VIDE = { numero_serie: "", identifiant_interne: "" };

// Nombre saisi ramene entre 1 et 50 ; null tant que la saisie n'est pas un entier (le champ se vide ou se tape).
export function nombreExemplaires(saisie) {
  const n = Number.parseInt(saisie, 10);
  return Number.isInteger(n) ? Math.min(MAX_EXEMPLAIRES, Math.max(1, n)) : null;
}

// Les lignes deja saisies sont gardees ; on ajoute des lignes vides ou on retire les dernieres.
export function ajusterLignes(lignes, n) {
  return Array.from({ length: n }, (_, i) => lignes[i] || { ...LIGNE_VIDE });
}

// Corps de la requete : valeurs rognees, vide = absent ; les notes ne sont copiees que si la case est cochee.
export function corpsDuplication(lignes, copierNotes) {
  const propre = (v) => v.trim() || null;
  return {
    exemplaires: lignes.map((l) => ({ numero_serie: propre(l.numero_serie), identifiant_interne: propre(l.identifiant_interne) })),
    copier_notes: Boolean(copierNotes),
  };
}

// Rang (depuis 0) de la ligne ou va le curseur apres Entree (douchette) ; null sur la derniere : Entree ne cree rien.
export const ligneSuivante = (rang, total) => (rang + 1 < total ? rang + 1 : null);

// Refus par ligne du serveur (422 avec "lignes") : { detail, parLigne: { 3: { numero_serie: "..." } } } ; null pour toute autre erreur.
export function refusParLigne(ex) {
  let corps;
  try { corps = JSON.parse(ex.message); } catch { return null; }
  if (!corps || !Array.isArray(corps.lignes)) return null;
  const parLigne = {};
  for (const e of corps.lignes) {
    if (!e || !Number.isInteger(e.ligne) || typeof e.erreur !== "string") continue;
    (parLigne[e.ligne] ||= {})[e.champ === "identifiant_interne" ? "identifiant_interne" : "numero_serie"] = e.erreur;
  }
  return { detail: typeof corps.detail === "string" ? corps.detail : "", parLigne };
}

// Identifiants des materiels crees, portes par l'adresse (?nouveaux=12,13) : valeurs non numeriques ignorees.
export function idsNouveaux(valeur) {
  return (valeur || "").split(",").map((v) => Number(v)).filter((n) => Number.isInteger(n) && n > 0);
}
export const adresseNouveaux = (ids) => ids.join(",");
