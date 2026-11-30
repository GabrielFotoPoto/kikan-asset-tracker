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
import { actionListe, lettresActives, rangSuivant, surChangementLettres } from "../../raccourcis.js";

// Tableau de la charte (legende attendue : elle nomme le tableau et sa zone de defilement). colonnes : [{ cle, titre, rendu?(ligne), classe? }]. Avec onOuvrir, la liste devient navigable
// au clavier : une seule ligne dans l'ordre de tabulation (tabindex mobile), fleches, Debut, Fin, Entree pour ouvrir, et
// J / K / E / R (suivante, precedente, modifier, actualiser) quand la liste a le focus et que les lettres sont actives.
export default function Tableau({ legende, colonnes, lignes, cleLigne = (l) => l.id, onOuvrir, onModifier, onActualiser, vide = "Aucune ligne." }) {
  const navigable = typeof onOuvrir === "function";
  const [rang, setRang] = useState(0);
  const [lettres, setLettres] = useState(lettresActives);
  const corps = useRef(null);
  useEffect(() => surChangementLettres(() => setLettres(lettresActives())), []);
  useEffect(() => { if (rang >= lignes.length) setRang(Math.max(lignes.length - 1, 0)); }, [lignes.length, rang]);

  const surTouche = (e) => {
    if (e.target.tagName !== "TR") return; // un bouton ou un lien d'une cellule garde ses propres touches
    const action = actionListe(e, { lettres });
    if (!action) return;
    const ligne = lignes[rang];
    if (action === "ouvrir") { if (ligne) onOuvrir(ligne); }
    else if (action === "modifier") { if (!onModifier || !ligne) return; onModifier(ligne); }
    else if (action === "actualiser") { if (!onActualiser) return; onActualiser(); }
    else {
      const suivant = rangSuivant(action, rang, lignes.length);
      setRang(suivant);
      corps.current?.querySelectorAll("tr")[suivant]?.focus();
    }
    e.preventDefault();
  };

  if (!lignes.length) return <p className="muted">{vide}</p>;
  return (
    <div className="k-defile" {...(navigable || !legende ? {} : { tabIndex: 0, role: "region", "aria-label": legende })}>
      <table className="k-tableau">
        <caption className={legende ? undefined : "visually-hidden"}>{legende}</caption>
        <thead>
          <tr>{colonnes.map((c) => <th key={c.cle} scope="col" className={c.classe}>{c.titre}</th>)}</tr>
        </thead>
        <tbody ref={corps} onKeyDown={navigable ? surTouche : undefined}>
          {lignes.map((l, i) => (
            <tr key={cleLigne(l)} tabIndex={navigable ? (i === rang ? 0 : -1) : undefined}
                onFocus={navigable ? () => setRang(i) : undefined}
                onClick={navigable ? () => { setRang(i); onOuvrir(l); } : undefined}>
              {colonnes.map((c) => <td key={c.cle} className={c.classe}>{c.rendu ? c.rendu(l) : l[c.cle]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
