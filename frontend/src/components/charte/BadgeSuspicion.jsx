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

import { etatSuspicion } from "../../support.js";

// Marqueur de suspicion de securite (informatique seulement : le champ est absent de la reponse du portail).
// Le sens ne repose pas sur la couleur : le mot « Suspicion », une icone, et un pointille (posee) ou une bordure pleine (ecartee).
export function IconeSuspicion({ ecartee = false }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round"
         strokeWidth={ecartee ? 1.8 : 1.6}>
      {ecartee
        ? <><circle cx="8" cy="8" r="6" /><path d="m5.3 8.2 1.8 1.8 3.6-3.8" /></>
        : <><path d="M8 1.5 2.5 3.6v4c0 3.2 2.3 5.6 5.5 6.9 3.2-1.3 5.5-3.7 5.5-6.9v-4z" /><path d="M6.3 6.2a1.8 1.8 0 1 1 2.6 1.6c-.5.3-.9.6-.9 1.2" /><path d="M8 11.3v.2" /></>}
    </svg>
  );
}

// <BadgeSuspicion ticket={ticket} /> : rien si le ticket n'a pas de suspicion (ou si le champ est absent).
export default function BadgeSuspicion({ ticket }) {
  const etat = etatSuspicion(ticket);
  if (!etat) return null;
  if (etat.etat === "ecartee") return <span className="k-badge ecartee"><IconeSuspicion ecartee />Suspicion écartée</span>;
  return <span className="k-badge suspicion"><IconeSuspicion />Suspicion : {etat.libelle}</span>;
}
