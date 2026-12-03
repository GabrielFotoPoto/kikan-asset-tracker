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

const TONS_VALIDES = new Set(["info", "attention", "danger", "ok", "neutre"]);

// Carte d'attention teintee avec bouton d'action direct (accueil). Le ton teinte la surface ; le libelle et l'aide
// expriment toujours l'etat en mots (la couleur n'est jamais seule porteuse d'information). Ordre DOM = ordre de lecture
// (libelle, puis nombre) ; le nombre est affiche en premier par la propriete CSS order. A poser dans <ul className="k-attention">.
export default function CarteAttention({ valeur, libelle, aide, action, vers, ton = "neutre" }) {
  const classeTon = TONS_VALIDES.has(ton) && ton !== "neutre" ? ` ${ton}` : "";
  return (
    <li className={`k-carte-attention${classeTon}`}>
      <span className="k-attention-l">{libelle}</span>
      <span className="k-attention-n">{valeur}</span>
      {aide && <span className="k-attention-aide">{aide}</span>}
      <Link to={vers} className="k-btn k-btn-principal k-attention-action">
        {action}
        <span className="visually-hidden"> : {libelle}</span>
      </Link>
    </li>
  );
}
