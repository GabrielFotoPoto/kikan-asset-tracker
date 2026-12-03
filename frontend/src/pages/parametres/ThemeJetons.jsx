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

import Glpi from "../Glpi.jsx";
import ParametresJetons from "../ParametresJetons.jsx";

// Theme « Jetons et assistant » : connecteur GLPI (import et export) et jetons d'API donnes aux assistants externes.


// Integrations : connecteur GLPI et jetons d'API.
function Integrations({ setErr, setMsg }) {
  return (
    <>
      <Glpi setErr={setErr} setMsg={setMsg} />
      <ParametresJetons setErr={setErr} setMsg={setMsg} />
    </>
  );
}

// Contenu du theme pour une section ; cle = parametre d'adresse ?onglet=.
export default function ThemeJetons({ cle, setErr, setMsg }) {
  switch (cle) {
    case "integrations": return <Integrations setErr={setErr} setMsg={setMsg} />;
    default: return null;
  }
}
