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

// Barre laterale de la coque : marque, navigation a sections (enfants) et pied (compte). Translucide quand le navigateur
// sait flouter, opaque sinon (styles.css). Sous 760 px, elle devient une barre du haut et le bouton Menu ouvre son corps.
export default function BarreLaterale({ icone, sousTitre, ouvert, onBasculer, children }) {
  return (
    <aside className={ouvert ? "k-laterale ouvert" : "k-laterale"} aria-label="Menu">
      <div className="k-laterale-tete">
        <div className="k-marque">
          <img className="brand-icon" src={icone} alt="" />
          <span>
            <span className="k-marque-nom">Kikan</span>
            <span className="k-marque-sous">{sousTitre}</span>
          </span>
        </div>
        <button type="button" className="k-bouton-menu" aria-label="Menu" aria-expanded={ouvert} aria-controls="menu-principal" onClick={onBasculer}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
        </button>
      </div>
      <div id="menu-principal" className="k-laterale-corps">{children}</div>
    </aside>
  );
}
