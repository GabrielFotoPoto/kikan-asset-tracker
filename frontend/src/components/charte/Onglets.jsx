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

// Onglets d'un panneau (fiche 360° d'un salarié, lot D3) : tablist ARIA avec roving tabindex, navigation au clavier
// par Flèche gauche/droite, Origine et Fin (même motif que Segmente). Seuls les onglets permis sont rendus par
// l'appelant : un onglet non permis n'existe pas dans la page.
// options : [valeur, libellé] ; idPrefix : prefixe des id (tab et panneau) pour aria-controls / aria-labelledby.
export default function Onglets({ libelle, options, valeur, onChange, idPrefix }) {
  const surTouche = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(e.key)) return;
    const boutons = [...e.currentTarget.querySelectorAll('[role="tab"]')];
    const index = boutons.findIndex((b) => b.getAttribute("aria-selected") === "true");
    if (index < 0 || boutons.length === 0) return;
    let suivant = index;
    if (e.key === "ArrowRight") suivant = (index + 1) % boutons.length;
    else if (e.key === "ArrowLeft") suivant = (index - 1 + boutons.length) % boutons.length;
    else if (e.key === "Home") suivant = 0;
    else suivant = boutons.length - 1;
    e.preventDefault();
    boutons[suivant].focus();
    onChange(options[suivant][0]);
  };
  return (
    <div className="k-onglets" role="tablist" aria-label={libelle} onKeyDown={surTouche}>
      {options.map(([v, texte]) => (
        <button key={v} type="button" role="tab" id={`${idPrefix}-tab-${v}`}
                aria-selected={valeur === v} aria-controls={`${idPrefix}-panneau`}
                tabIndex={valeur === v ? 0 : -1} onClick={() => onChange(v)}>
          {texte}
        </button>
      ))}
    </div>
  );
}
