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

import { forwardRef } from "react";
import { libelleTouche } from "../../raccourcis.js";

// Bouton de la charte. variante : principal (une seule action principale par zone), secondaire, danger (confirmation finale
// de suppression), danger-discret (declencheur de suppression ouvrant confirmation), discret (action de faible poids,
// presentee comme un lien). raccourci : texte affiche ("Ctrl Entrée") et annonce par aria-keyshortcuts ; le raccourci
// lui-meme est gere ailleurs (App, Palette, Tableau).
const CLAVIER = { Ctrl: "Control", "Entrée": "Enter", "Échap": "Escape" };
const versAria = (raccourci) => raccourci.split(" ").map((t) => CLAVIER[t] || t).join("+");

const Bouton = forwardRef(function Bouton({ variante = "secondaire", petit = false, raccourci, className = "", type = "button", children, ...reste }, ref) {
  const classes = ["k-btn", `k-btn-${variante}`, petit && "k-btn-petit", className].filter(Boolean).join(" ");
  return (
    <button ref={ref} type={type} className={classes} aria-keyshortcuts={raccourci ? versAria(raccourci) : undefined} {...reste}>
      {children}
      {raccourci && <kbd className="k-touche" aria-hidden="true">{libelleTouche(raccourci)}</kbd>}
    </button>
  );
});

export default Bouton;
