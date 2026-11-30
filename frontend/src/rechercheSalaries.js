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

// Recherche d'un salarie par nom, prenom ou matricule, faite dans le navigateur sur la liste deja autorisee par le serveur
// (GET /users, perimetre applique cote serveur) : le terme ne passe ni dans l'adresse ni dans les journaux d'acces.
// Sans casse ni accents, chaque mot de la saisie doit se trouver dans le nom, le prenom ou le matricule.
export function filtrerSalaries(salaries, saisie) {
  const termes = fold(saisie).split(/\s+/).filter(Boolean);
  if (!termes.length) return salaries;
  return salaries.filter((s) => {
    const meule = fold([s.nom, s.prenom, s.matricule].filter(Boolean).join(" "));
    return termes.every((t) => meule.includes(t));
  });
}
