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

import { usePalette } from "./Palette.jsx";

// Boutons de la barre du haut sur petit ecran (masques sur grand ecran par le CSS) : recherche et menu.
// recherche={false} : gabarit sans palette Ctrl+K (portail salarie).
export default function BarreMobile({ ouvert, onBasculer, recherche = true }) {
  const { ouvrir } = usePalette();
  return (
    <div className="sidebar-actions">
      {recherche && (
        <button type="button" className="icone" aria-label="Rechercher" onClick={ouvrir}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
        </button>
      )}
      <button type="button" className="icone" aria-label="Menu" aria-expanded={ouvert} aria-controls="menu-principal" onClick={onBasculer}>
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
      </button>
    </div>
  );
}
