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

import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Feedback } from "../components/Notifications.jsx";
import { SECTIONS_PARAMETRAGE, adresseSection, libelleSection, sectionDeAdresse } from "../parametrage.js";
import { themeDeSection } from "../parametrageThemes.js";
import ThemeConnexion from "./parametres/ThemeConnexion.jsx";
import ThemeJetons from "./parametres/ThemeJetons.jsx";
import ThemeReferentiels from "./parametres/ThemeReferentiels.jsx";
import ThemeSupport from "./parametres/ThemeSupport.jsx";

// Ecran du parametrage qui porte chaque section : rangee declaree une seule fois dans parametrageThemes.js et testee
// (parametrageThemes.test.js) ; chaque theme vit dans son fichier (pages/parametres/Theme*.jsx).
const THEMES = {
  referentiels: ThemeReferentiels,
  support: ThemeSupport,
  connexion: ThemeConnexion,
  jetons: ThemeJetons,
};

// Contenu de chaque section ; cle = parametre d'adresse ?onglet=.
function ContenuSection({ cle, setErr, setMsg }) {
  const Theme = THEMES[themeDeSection(cle)];
  return Theme ? <Theme cle={cle} setErr={setErr} setMsg={setMsg} /> : null;
}

// Parametrage en « reglages » (charte Clarte) : liste des sections a gauche (au-dessus sous 760 px), section choisie a droite.
// La section vient de l'adresse (?onglet=), que la palette et les liens d'autres ecrans visent.
export default function Parametres() {
  const { search } = useLocation();
  const tab = sectionDeAdresse(search);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const effacer = () => { setErr(null); setMsg(null); };

  return (
    <div>
      <div className="k-entete-page"><h1>Paramétrage</h1></div>
      <Feedback err={err} msg={msg} />
      <div className="k-reglages">
        <nav className="k-reglages-liste" aria-label="Sections du paramétrage">
          <ul>
            {SECTIONS_PARAMETRAGE.map(([k, label]) => (
              <li key={k}>
                <Link to={adresseSection(k)} aria-current={tab === k ? "page" : undefined} onClick={effacer}>{label}</Link>
              </li>
            ))}
          </ul>
        </nav>
        <div className="k-reglages-contenu">
          <h2 className="k-titre-section">{libelleSection(tab)}</h2>
          <ContenuSection key={tab} cle={tab} setErr={setErr} setMsg={setMsg} />
        </div>
      </div>
    </div>
  );
}
