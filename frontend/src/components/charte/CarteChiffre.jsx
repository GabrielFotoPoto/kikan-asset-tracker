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

import { Link } from "react-router-dom";
import { pourcentageAnneau } from "../../iconesMenu.js";

// Carte de chiffre cle : un nombre, son libelle et, si vers est donne, un lien vers la liste correspondante.
// alerte : le nombre passe en rouge ET l'aide le dit en mots (jamais la seule couleur).
// Ordre DOM = ordre de lecture (libelle, puis nombre) ; le nombre est affiche en premier par la propriete CSS order.
// anneau : { pct, ton } optionnel ("brand" ou "accent") affiche un anneau SVG de ratio pilote par classe CSS (.k-arc-N, sans style inline).
export default function CarteChiffre({ valeur, libelle, aide, vers, alerte = false, anneau = null }) {
  const classes = ["k-chiffre", alerte && "alerte", anneau && "avec-anneau"].filter(Boolean).join(" ");
  const p = anneau ? pourcentageAnneau(anneau.pct) : null;
  const tonArc = anneau?.ton === "accent" ? "accent" : "brand";
  const texte = (
    <>
      <span className="k-chiffre-l">{libelle}</span>
      <span className="k-chiffre-n">{valeur}</span>
      {aide && <span className="k-chiffre-aide">{aide}</span>}
    </>
  );
  const contenu = anneau ? (
    <>
      <span className="k-chiffre-corps">{texte}</span>
      <svg className="k-anneau" viewBox="0 0 56 56" aria-hidden="true" focusable="false">
        <circle className="k-anneau-piste" cx="28" cy="28" r="24" />
        <circle className={`k-anneau-arc ${tonArc} k-arc-${p}`} cx="28" cy="28" r="24" pathLength="100" transform="rotate(-90 28 28)" />
        <text className="k-anneau-pct" x="28" y="32" textAnchor="middle">{p}%</text>
      </svg>
      <span className="visually-hidden">{`, ${p} %`}</span>
    </>
  ) : texte;
  return <li>{vers ? <Link to={vers} className={classes}>{contenu}</Link> : <div className={classes}>{contenu}</div>}</li>;
}
