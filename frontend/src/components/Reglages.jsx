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

import { useId } from "react";

// Ecran Parametrage en « reglages » (charte Clarte, lot 5) : un groupe = un titre au-dessus d'une carte ; une liste de
// proprietes = des lignes « libelle, valeur » en lecture seule (etat d'une configuration, certificat).

export function GroupeReglages({ titre, aide, children, className = "", role }) {
  const id = useId();
  return (
    <section className="k-groupe" aria-labelledby={titre ? id : undefined}>
      {titre && <h3 id={id} className="k-groupe-titre">{titre}</h3>}
      <div className={["card", className].filter(Boolean).join(" ")} role={role}>
        {aide && <p className="k-intro">{aide}</p>}
        {children}
      </div>
    </section>
  );
}

// lignes : [[libelle, valeur], ...] ; une valeur absente (null, undefined, false) n'affiche pas la ligne.
export function ListeProprietes({ lignes }) {
  return (
    <dl className="k-proprietes">
      {lignes.filter(([, valeur]) => valeur !== null && valeur !== undefined && valeur !== false).map(([libelle, valeur]) => (
        <div key={libelle} className="k-propriete">
          <dt>{libelle}</dt>
          <dd>{valeur}</dd>
        </div>
      ))}
    </dl>
  );
}
