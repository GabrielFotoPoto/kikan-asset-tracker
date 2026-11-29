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

// Carte de chiffre cle : un nombre, son libelle et, si vers est donne, un lien vers la liste correspondante.
// alerte : le nombre passe en rouge ET l'aide le dit en mots (jamais la seule couleur). A poser dans <ul className="k-chiffres">.
export default function CarteChiffre({ valeur, libelle, aide, vers, alerte = false }) {
  const classes = alerte ? "k-chiffre alerte" : "k-chiffre";
  const contenu = (
    <>
      <span className="k-chiffre-n">{valeur}</span>
      <span className="k-chiffre-l">{libelle}</span>
      {aide && <span className="k-chiffre-aide">{aide}</span>}
    </>
  );
  return <li>{vers ? <Link to={vers} className={classes}>{contenu}</Link> : <div className={classes}>{contenu}</div>}</li>;
}
