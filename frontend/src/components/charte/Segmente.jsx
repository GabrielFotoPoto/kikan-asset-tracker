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

// Controle segmente : choix exclusif entre 2 a 5 options courtes, effet immediat (theme, vue, filtre).
// Groupe de boutons a etat (aria-pressed), nomme par `libelle`. Pour plus d'options, utiliser une liste deroulante.
export default function Segmente({ libelle, options, valeur, onChange, className = "" }) {
  return (
    <div className={("k-segmente " + className).trim()} role="group" aria-label={libelle}>
      {options.map(([v, texte]) => (
        <button key={v} type="button" aria-pressed={valeur === v} onClick={() => onChange(v)}>{texte}</button>
      ))}
    </div>
  );
}
