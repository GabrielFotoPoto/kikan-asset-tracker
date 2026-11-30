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

// Feuille : fenetre modale qui monte du bas, pour une tache courte qui suspend l'ecran (confirmation attendue,
// saisie rapide). Element <dialog> natif : focus piege, reste de la page inerte, Echap ferme, focus rendu au declencheur.
// Le contenu est un formulaire : Ctrl Entree le valide (App), le bouton principal est de type submit.
// echapFerme={false} : Echap ne ferme pas (contenu montre une seule fois, mots de passe provisoires par exemple).
export default function Feuille({ ouverte, titre, onFermer, echapFerme = true, children }) {
  const ref = useRef(null);
  const idTitre = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (ouverte && !d.open) d.showModal();
    if (!ouverte && d.open) d.close();
  }, [ouverte]);
  // Le <dialog> reste dans la page, ferme : close() rend le focus au declencheur (un demontage ne le ferait pas).
  return (
    <dialog ref={ref} className="k-feuille" aria-labelledby={idTitre}
            onCancel={(e) => {
              // L'evenement cancel de React remonte : celui d'une fenetre ouverte dans la feuille ne la ferme pas.
              if (e.target !== e.currentTarget) return;
              e.preventDefault();
              if (echapFerme) onFermer();
            }}>
      {ouverte && (
        <>
          <span className="k-poignee" aria-hidden="true" />
          <div className="k-feuille-corps">
            <h2 id={idTitre}>{titre}</h2>
            {children}
          </div>
        </>
      )}
    </dialog>
  );
}
