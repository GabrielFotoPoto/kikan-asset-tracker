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

// Controle segmente : choix exclusif entre 2 a 5 options courtes, effet immediat (theme, vue, filtre, densite).
// Groupe de boutons a etat (aria-pressed), nomme par `libelle` ; navigable par Tab et Fleches gauche/droite.
export default function Segmente({ libelle, options, valeur, onChange, className = "" }) {
  const surTouche = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft" && e.key !== "Home" && e.key !== "End") return;
    const boutons = [...e.currentTarget.querySelectorAll("button")];
    const index = boutons.indexOf(e.target);
    if (index < 0 || boutons.length === 0) return;
    let suivant = index;
    if (e.key === "ArrowRight") suivant = (index + 1) % boutons.length;
    else if (e.key === "ArrowLeft") suivant = (index - 1 + boutons.length) % boutons.length;
    else if (e.key === "Home") suivant = 0;
    else if (e.key === "End") suivant = boutons.length - 1;
    e.preventDefault();
    boutons[suivant].focus();
  };
  return (
    <div className={("k-segmente " + className).trim()} role="group" aria-label={libelle} onKeyDown={surTouche}>
      {options.map(([v, texte]) => (
        <button key={v} type="button" aria-pressed={valeur === v} onClick={() => onChange(v)}>{texte}</button>
      ))}
    </div>
  );
}
