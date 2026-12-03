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
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Feedback } from "../components/Notifications.jsx";
import Onglets from "../components/charte/Onglets.jsx";
import { adresseSection, adresseTheme, libelleSection, vueDeAdresse } from "../parametrage.js";
import { THEMES_PARAMETRAGE, libelleTheme, resumeTheme, sectionsDuTheme, themeDeSection } from "../parametrageThemes.js";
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

// Parametrage en « reglages » (charte Clarte) : les quatre themes en onglets, le resume du theme ouvert, la liste de ses
// sections a gauche (au-dessus sous 760 px) et leurs cartes alignees a droite. Le theme vient de l'adresse (?theme=) et la
// section de ?onglet=, que la palette et les liens d'autres ecrans visent ; ?onglet= seul impose le theme de sa section.
export default function Parametres() {
  const { search } = useLocation();
  const naviguer = useNavigate();
  const { theme, section } = vueDeAdresse(search);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const effacer = () => { setErr(null); setMsg(null); };

  return (
    <div>
      <div className="k-entete-page"><h1>Paramétrage</h1></div>
      <Feedback err={err} msg={msg} />
      <Onglets libelle="Thèmes du paramétrage" options={THEMES_PARAMETRAGE.map(([cle, libelle]) => [cle, libelle])}
               valeur={theme} onChange={(t) => { effacer(); naviguer(adresseTheme(t)); }} idPrefix="themes-parametrage" />
      <p className="k-theme-resume">{resumeTheme(theme)}</p>
      <div className="k-reglages" role="tabpanel" id="themes-parametrage-panneau" aria-labelledby={`themes-parametrage-tab-${theme}`}>
        <nav className="k-reglages-liste" aria-label={`Sections du paramétrage : ${libelleTheme(theme)}`}>
          <ul>
            {sectionsDuTheme(theme).map((k) => (
              <li key={k}>
                <Link to={adresseSection(k)} aria-current={section === k ? "page" : undefined} onClick={effacer}>{libelleSection(k)}</Link>
              </li>
            ))}
          </ul>
        </nav>
        <div className="k-reglages-contenu">
          <h2 className="k-titre-section">{libelleSection(section)}</h2>
          <div className="k-cartes-parametres">
            <ContenuSection key={section} cle={section} setErr={setErr} setMsg={setMsg} />
          </div>
        </div>
      </div>
    </div>
  );
}
