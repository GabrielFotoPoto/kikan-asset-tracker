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

// Pastille d'etat (charte Nuit, lot E2) : associe toujours une icone explicite et un mot lisible, jamais la couleur seule.

const ICONES_PAR_GENRE = {
  apercu: "oeil",
  simulation: "fiole",
  confirm: "main",
  refus: "interdit",
};

export function IconeEtat({ nom, className = "k-ic-etat" }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {nom === "oeil" && (
        <>
          <path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12z" />
          <circle cx="12" cy="12" r="2.8" />
        </>
      )}
      {nom === "main" && (
        <path d="M8 12V6.5a1.5 1.5 0 0 1 3 0V11M11 10V5a1.5 1.5 0 0 1 3 0v6M14 10.5V7a1.5 1.5 0 0 1 3 0v8.5a5.5 5.5 0 0 1-5.5 5.5h-.5A5.5 5.5 0 0 1 6 15.5V13a1.5 1.5 0 0 1 3 0" />
      )}
      {nom === "interdit" && (
        <>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M6 6l12 12" />
        </>
      )}
      {nom === "fiole" && (
        <path d="M9.5 3.5h5M10.5 3.5v5.2L5.8 17a2.2 2.2 0 0 0 2 3.3h8.4a2.2 2.2 0 0 0 2-3.3l-4.7-8.3V3.5M8.5 14h7" />
      )}
      {nom === "ok" && <path d="M5 12.5l4.5 4.5L19 7.5" />}
      {nom === "info" && (
        <>
          <circle cx="12" cy="12" r="9" />
          <path d="M12 11v5M12 8h.01" />
        </>
      )}
      {nom === "plus" && <path d="M12 5v14M5 12h14" />}
    </svg>
  );
}

export default function PastilleEtat({ genre = "apercu", children }) {
  const icone = ICONES_PAR_GENRE[genre] || "info";
  return (
    <span className={`k-etat-chip ${genre}`}>
      <IconeEtat nom={icone} />
      <span>{children}</span>
    </span>
  );
}
