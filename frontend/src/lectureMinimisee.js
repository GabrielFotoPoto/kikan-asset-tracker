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

// Role lecture minimise (RGPD) : le serveur ne lui renvoie ni le service, ni le poste, ni les dates d'arrivee et de sortie
// des salaries (GET /users : backend/app/vue_salarie.py ; autres routes : backend/app/lecture_minimisee.py). Ses ecrans n'en font ni colonne, ni tri, ni ligne : une colonne de tirets
// laisserait croire que la donnee est vide. Refus par defaut, comme le serveur : seuls rh et informatique les voient.
export const voitServiceEtDates = (role) => role === "rh" || role === "informatique";

// Colonnes d'un tableau (composant Tableau de la charte) sans celles que le role ne recoit pas.
export function colonnesPourRole(colonnes, role, clesDetaillees) {
  if (voitServiceEtDates(role)) return colonnes;
  const retirees = new Set(clesDetaillees);
  return colonnes.filter((c) => !retirees.has(c.cle));
}
