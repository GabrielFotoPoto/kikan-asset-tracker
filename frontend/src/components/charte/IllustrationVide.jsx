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

import { definitionIllustrationVide } from "../../illustrationsVide.js";

// Illustration SVG au trait en ligne (currentColor) pour les etats vides. Toujours decorative : le titre et la phrase suivent.
export default function IllustrationVide({ nom = "vide", className = "" }) {
  const def = definitionIllustrationVide(nom);
  const classes = ["k-vide-illu", className].filter(Boolean).join(" ");
  return (
    <svg
      className={classes}
      viewBox={def.viewBox}
      fill="none"
      stroke="currentColor"
      strokeWidth={def.strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {def.formes.map(([Tag, attrs], idx) => <Tag key={idx} {...attrs} />)}
    </svg>
  );
}
