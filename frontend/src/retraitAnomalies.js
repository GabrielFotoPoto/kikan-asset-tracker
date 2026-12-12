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


import { compter, pluriel } from "./format.js";

// Les refus ont des motifs differents (deja retire, actif sans anomalie) : on les decompte par motif
// renvoye par l'API, pour ne jamais presenter un acces encore actif comme deja retire.
export function messageRetrait({ retires = [], refuses = [] }) {
  const phrases = [`${compter(retires.length, "accès", "accès")} ${pluriel(retires.length, "retiré")}.`];
  if (refuses.length) {
    const parMotif = new Map();
    for (const r of refuses) {
      const motif = r?.raison || "motif non précisé";
      parMotif.set(motif, (parMotif.get(motif) || 0) + 1);
    }
    const detail = [...parMotif].map(([motif, nb]) => `${motif} (${nb})`).join(", ");
    phrases.push(`${compter(refuses.length, "accès", "accès")} ${pluriel(refuses.length, "non retiré", "non retirés")} : ${detail}.`);
  }
  return phrases.join(" ");
}
