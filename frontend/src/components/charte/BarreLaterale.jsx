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

import { useRef } from "react";
import { t } from "../../i18n.js";

// Barre laterale de la coque : marque, navigation a sections (enfants) et pied (compte). Translucide quand le navigateur
// sait flouter, opaque sinon (styles.css). Sous 760 px, elle devient une barre du haut et le bouton Menu ouvre son corps ;
// Echap le referme et rend le focus au bouton Menu.
// Avec "entete", la tete (marque + bouton Menu) devient le <header> de la page (repere banner, portail salarie) : un <header>
// dans un <aside> n'est pas un banner, la barre est donc un <div> et son <nav> garde son propre repere. Sans "entete"
// (gestion), le banner est deja la barre d'outils : la barre reste un <aside>.
export default function BarreLaterale({ icone, sousTitre, ouvert, onBasculer, onFermer, entete = false, children }) {
  const boutonRef = useRef(null);
  const Barre = entete ? "div" : "aside";
  const Tete = entete ? "header" : "div";
  return (
    <Barre className={ouvert ? "k-laterale ouvert" : "k-laterale"} aria-label={entete ? undefined : t("cadre.app.menu")}
           onKeyDown={(e) => {
             if (ouvert && e.key === "Escape") {
               e.stopPropagation();
               (onFermer || onBasculer)();
               boutonRef.current?.focus();
             }
           }}>
      <Tete className="k-laterale-tete">
        <div className="k-marque">
          <img className="brand-icon" src={icone} alt="" />
          <span>
            <span className="k-marque-nom">Kikan</span>
            <span className="k-marque-sous">{sousTitre}</span>
          </span>
        </div>
        <button ref={boutonRef} type="button" className="k-bouton-menu" aria-label={t("cadre.app.menu")} aria-expanded={ouvert} aria-controls="menu-principal" onClick={onBasculer}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
        </button>
      </Tete>
      <div id="menu-principal" className="k-laterale-corps">{children}</div>
    </Barre>
  );
}
