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

import { fold } from "./tableau.js";

// Recherche pour choisir un salarie ou un materiel : une suggestion renvoie un id, jamais un texte libre. Le terme part dans
// le corps de POST /palette (jamais dans l'adresse), limite au seul groupe utile, sans tickets.
export const MIN_CARACTERES_CHOIX = 2;
export const SUGGESTIONS_MAX = 10;

// Meme regle que le serveur (recherche.termes_de) : au moins 2 caracteres hors espaces, accents et casse ignores.
export const recherchePossible = (texte) => fold(texte).replace(/\s/g, "").length >= MIN_CARACTERES_CHOIX;

// Ordre des recherches : seule la plus recente peut afficher ses suggestions ; invalider() ecarte aussi celle encore en vol.
export function creerSequenceur() {
  let n = 0;
  return { demarrer: () => ++n, invalider: () => { n += 1; }, courante: (id) => id === n };
}

export const corpsRechercheChoix = (groupe, texte) => ({ q: String(texte ?? "").trim(), groupes: [groupe], limit: SUGGESTIONS_MAX });

export const libelleSalarieChoix = (u) => {
  const nom = [u.prenom, u.nom].filter(Boolean).join(" ");
  return u.matricule ? `${nom} (${u.matricule})` : nom;
};

// Le choix reste valable tant que le texte du champ est celui de la suggestion choisie.
export const choixCorrespond = (texte, choix) => Boolean(choix) && texte === choix.libelle;

// Message sous le champ : "court" (moins de 2 caracteres, aucun appel), "plafond" (429 limite atteinte),
// "indisponible" (autre erreur de recherche), "aucun" (rien trouve), sinon vide. Une panne n'empeche jamais de creer un ticket.
export function etatSaisieChoix({ texte, charge, erreur, plafond = false, nb }) {
  if (!String(texte ?? "").trim()) return "";
  if (!recherchePossible(texte)) return "court";
  if (!charge) return "";
  if (plafond) return "plafond";
  if (erreur) return "indisponible";
  return nb === 0 ? "aucun" : "";
}
