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

// Action destructive en deux temps : un premier clic (bouton discret) arme le bouton, un second (rouge) confirme.
// Le bouton d'origine disparait quand il est arme : le focus passe sur la confirmation, puis revient au declencheur
// apres l'action ou l'annulation, s'il existe encore (sans cela il retombe en haut de la page pour le clavier et les lecteurs d'ecran).
export default function ConfirmButton({ children, confirmLabel = "Confirmer la suppression", onConfirm, disabled }) {
  const [armed, setArmed] = useState(false);
  const confirmation = useRef(null);
  const declencheur = useRef(null);
  const rendreFocus = useRef(false);

  useEffect(() => {
    if (armed) confirmation.current?.focus();
    else if (rendreFocus.current) { rendreFocus.current = false; declencheur.current?.focus(); }
  }, [armed]);

  const annuler = () => { rendreFocus.current = true; setArmed(false); };

  if (!armed) {
    return <button type="button" ref={declencheur} className="ghost" disabled={disabled} onClick={() => setArmed(true)}>{children}</button>;
  }
  return (
    <span className="row" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); annuler(); } }}>
      <button type="button" ref={confirmation} className="danger" onClick={() => { rendreFocus.current = true; setArmed(false); onConfirm(); }}>{confirmLabel}</button>
      <button type="button" className="ghost" onClick={annuler}>Annuler</button>
    </span>
  );
}
