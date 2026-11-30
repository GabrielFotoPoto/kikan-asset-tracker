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

import { statut } from "../../statuts.js";

// Badge de statut : libelle toujours ecrit, ton de couleur en renfort (neutre, info, ok, attention, danger).
// <BadgeStatut domaine="materiel" code="affecte" /> ou <BadgeStatut ton="attention">Libellé libre</BadgeStatut>.
export default function BadgeStatut({ domaine, code, ton, children }) {
  const connu = domaine ? statut(domaine, code) : null;
  const tonFinal = ton || connu?.ton || "neutre";
  return <span className={tonFinal === "neutre" ? "k-badge" : `k-badge ${tonFinal}`}>{children ?? connu?.libelle}</span>;
}
