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

import { pourcentageAnneau } from "../../iconesMenu.js";

// Tuile de synthese par statut (charte Nuit, liste des salaries) : un filtre declenchable (aria-pressed), le grand
// chiffre sur son denominateur ("n sur N", lu dans cet ordre), une phrase d'aide et un anneau SVG de ratio pilote par
// classe CSS (.k-arc-N, aucun style inline : CSP stricte). L'anneau est masque aux lecteurs d'ecran comme sous
// 640 px (la feuille de style le retire pour que les trois tuiles tiennent sur trois colonnes) : le chiffre reste
// l'information. ton : "brand" (bonne nouvelle) ou "accent" (point a surveiller).
export default function TuileSynthese({ statut, libelle, n, sur, pct, ton, aide, appuye = false, onBascule }) {
  const p = pourcentageAnneau(pct);
  return (
    <button type="button" className="k-tuile" data-statut={statut}
            aria-pressed={appuye ? "true" : "false"} onClick={onBascule}>
      <span className="k-tuile-corps">
        <span className="k-tuile-libelle">{libelle}</span>
        <span className="k-tuile-nombres">
          <b>{n}</b>
          <span className="k-tuile-sur"><span className="visually-hidden"> sur {sur}</span><span aria-hidden="true">{`/ ${sur}`}</span></span>
        </span>
        {aide && <span className="k-tuile-aide">{aide}</span>}
      </span>
      <svg className="k-anneau" viewBox="0 0 56 56" aria-hidden="true" focusable="false">
        <circle className="k-anneau-piste" cx="28" cy="28" r="24" />
        <circle className={`k-anneau-arc ${ton === "accent" ? "accent" : "brand"} k-arc-${p}`} cx="28" cy="28" r="24"
                pathLength="100" transform="rotate(-90 28 28)" />
        <text className="k-anneau-pct" x="28" y="32" textAnchor="middle">{`${p}%`}</text>
      </svg>
      <span className="visually-hidden">{`, soit ${p} % des salariés présents`}</span>
    </button>
  );
}
