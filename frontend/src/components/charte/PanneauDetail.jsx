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

import { useEffect, useId, useRef } from "react";

// Panneau de detail (inspecteur) : a droite de la liste, non modal, ouvert a la demande. A l'ouverture, le focus va sur
// son titre ; Echap (focus dans le panneau) ou le bouton Fermer le referment et rendent le focus a l'element d'origine.
// A placer dans un conteneur .k-avec-panneau ; sous 960 px, il passe sous la liste.
export default function PanneauDetail({ titre, onFermer, pied, children }) {
  const idTitre = useId();
  const titreRef = useRef(null);
  const origine = useRef(null);
  useEffect(() => {
    origine.current = document.activeElement;
    titreRef.current?.focus();
    // Le focus n'est rendu que s'il etait dans le panneau (perdu avec lui) : quand on ouvre une autre ligne, il reste sur elle.
    return () => {
      const actif = document.activeElement;
      if (origine.current?.isConnected && (!actif || actif === document.body)) origine.current.focus();
    };
  }, []);
  return (
    <aside className="k-panneau" aria-labelledby={idTitre}
           onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onFermer(); } }}>
      <div className="k-panneau-tete">
        <h2 id={idTitre} ref={titreRef} tabIndex={-1}>{titre}</h2>
        <button type="button" className="k-fermer" aria-label="Fermer le panneau" onClick={onFermer}>
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>
        </button>
      </div>
      {children}
      {pied && <div className="k-panneau-pied">{pied}</div>}
    </aside>
  );
}
