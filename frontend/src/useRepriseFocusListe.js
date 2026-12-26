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

import { useEffect, useRef, useState } from "react";

// Apres une action qui retire une ligne ou la fiche, le titre de la liste reprend le focus perdu sur body
// une fois le rechargement termine, meme en echec (l'erreur reste affichee).
export function useRepriseFocusListe(titreRef, recharger) {
  const [repere, setRepere] = useState(0);
  const reprendre = useRef(false);
  useEffect(() => {
    if (!reprendre.current) return;
    reprendre.current = false;
    if (document.activeElement === document.body) titreRef.current?.focus();
  }, [repere, titreRef]);
  return async () => {
    try {
      await recharger();
    } finally {
      reprendre.current = true;
      setRepere((n) => n + 1);
    }
  };
}
