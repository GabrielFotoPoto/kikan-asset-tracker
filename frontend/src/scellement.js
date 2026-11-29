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

// Ligne « Chaine de certification » de l'ecran Etat du scellement, a partir du champ `chaine` de GET /parametres/etat.
// Une chaine invalide est ignoree par le serveur (PDF scelles avec le certificat seul) : elle est signalee comme une alerte.

export function ligneChaine(chaine) {
  if (!chaine) return null;
  if (chaine.etat === "absente") return { texte: "absente", alerte: false };
  if (chaine.etat === "valide") {
    const n = Number(chaine.certificats) || 0;
    return { texte: `presente (${n} certificat${n > 1 ? "s" : ""})`, alerte: false };
  }
  return { etiquette: "invalide", texte: chaine.message || "motif non precise", alerte: true };
}
