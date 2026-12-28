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

// Compteurs du menu et du tableau de bord (besoins a traiter, anomalies d'acces, echeances depassees) : une seule source,
// partagee, pour ne pas charger les memes donnees deux fois a l'ouverture ni a chaque retour de focus.

export const DELAI_MIN_MS = 5000;

// Un rechargement demande moins de DELAI_MIN_MS apres le precedent est ignore (les donnees viennent d'etre lues), sauf s'il
// est force apres une action qui change un compteur (validation, refus, expiration d'une demande).
// `forcer === true` strictement : le minuteur et l'evenement focus passent d'autres arguments, qui ne forcent rien.
export function fautRecharger(dernier, maintenant, delai = DELAI_MIN_MS, forcer = false) {
  return forcer === true || dernier == null || maintenant - dernier >= delai;
}

const CLES_ACCUEIL = ["besoins", "retard", "arrivees", "departs"];
// Le serveur n'envoie ces cles que s'il y a quelque chose a signaler : leur absence vaut « plus rien ».
const CLES_SIGNALEMENT = ["avis_a_valider", "fuites_a_valider", "veille_jours_sans_lecture"];

// Fusionne la reponse de GET /accueil/compteurs dans l'etat courant sans inventer les cles omises par le serveur
// (`besoins` absent pour rh ; `retard` absent pour rh et lecture ; `arrivees` et `departs` absents pour lecture).
export function appliquerCompteursAccueil(courant, reponse) {
  if (!reponse || typeof reponse !== "object") return courant;
  const suivant = { ...courant };
  for (const cle of CLES_SIGNALEMENT) delete suivant[cle];
  for (const cle of [...CLES_ACCUEIL, ...CLES_SIGNALEMENT]) {
    if (typeof reponse[cle] === "number" && Number.isFinite(reponse[cle])) suivant[cle] = reponse[cle];
  }
  return suivant;
}
