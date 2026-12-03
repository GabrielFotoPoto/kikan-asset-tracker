/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

import { GroupeReglages } from "../Reglages.jsx";

// Carte d'un reglage de l'ecran Parametrage : un titre, une phrase d'aide et le contenu du reglage, dans le cadre
// commun de la charte. Un theme en aligne plusieurs ; chaque carte est l'unite de reglage de la page (lot E1, PR 2 :
// elle porte son bouton « Enregistrer » et son etat enregistre / non enregistre). Rendu identique a GroupeReglages.
export default function CarteParametre({ titre, aide, children, className, role }) {
  return (
    <GroupeReglages titre={titre} aide={aide} className={className} role={role}>
      {children}
    </GroupeReglages>
  );
}
