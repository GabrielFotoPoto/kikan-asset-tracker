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

import { useCallback, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Onglets from "../components/charte/Onglets.jsx";
import { FournisseurCartesModifiees } from "../components/parametres/CarteParametre.jsx";
import { t } from "../i18n.js";
import { adresseSection, adresseTheme, libelleSection, vueDeAdresse } from "../parametrage.js";
import { estSurSentinelle, useGardeModifications } from "../useGardeModifications.js";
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
  const confirm = useConfirm();
  const { theme, section } = vueDeAdresse(search);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const effacer = () => { setErr(null); setMsg(null); };

  // Brouillons des cartes : ils ne vivent que dans la page, un changement de theme ou de section les perdrait sans
  // avertissement. Chaque carte signale son etat (CarteParametre) ; quitter demande alors confirmation.
  const cartesModifiees = useRef(new Set());
  const [modifie, setModifie] = useState(false);
  const signaler = useCallback((cle, etat) => {
    if (etat) cartesModifiees.current.add(cle);
    else cartesModifiees.current.delete(cle);
    setModifie(cartesModifiees.current.size > 0);
  }, []);
  const confirmation = () => confirm({
    title: t("parametrage.page.quitter_titre"),
    message: t("parametrage.page.quitter_message"),
    confirmLabel: t("parametrage.page.quitter_confirmer"),
  });
  // Garde des saisies aussi contre les sorties du navigateur lui-meme (F5, fermeture, boutons precedent / suivant) :
  // la meme confirmation que pour les clics internes (useGardeModifications).
  useGardeModifications({ modifie, confirmer: confirmation });
  const quitter = async (adresse) => {
    if (modifie && !(await confirmation())) return;
    effacer();
    // Deja sur la section visee : rien a empiler ni remplacer. vueDeAdresse lit une requete ("?..."), pas une
    // adresse complete : la partie apres "?" de l'adresse visee.
    const interrogation = adresse.indexOf("?");
    const sectionVisee = vueDeAdresse(interrogation === -1 ? "" : adresse.slice(interrogation)).section;
    if (sectionVisee === section) return;
    // Sortie interne pendant la garde : remplacer la sentinelle d'historique au lieu d'empiler, sinon le bouton
    // precedent resterait deux fois sur la meme adresse.
    naviguer(adresse, { replace: estSurSentinelle() });
  };
  // Ctrl clic, clic du milieu, etc. : le navigateur ouvre le lien comme d'habitude, sans quitter la page.
  const suivre = (e, adresse) => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button !== 0) return;
    e.preventDefault();
    quitter(adresse);
  };
  // Sortie depuis une carte vers une adresse hors Parametrage (ex. /import?source=edr) :
  // ne passe pas par vueDeAdresse (qui renverrait la section par defaut et bloquerait la navigation).
  const quitterVers = async (adresse) => {
    if (modifie && !(await confirmation())) return;
    effacer();
    naviguer(adresse, { replace: estSurSentinelle() });
  };
  const suivreVers = (e, adresse) => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button !== 0) return;
    e.preventDefault();
    quitterVers(adresse);
  };

  return (
    <div>
      <div className="k-entete-page"><h1>{t("parametrage.page.titre")}</h1></div>
      <Feedback err={err} msg={msg} />
      <Onglets libelle={t("parametrage.page.themes_libelle")} options={THEMES_PARAMETRAGE.map(([cle, libelle]) => [cle, libelle])}
               valeur={theme} onChange={(th) => quitter(adresseTheme(th))} idPrefix="themes-parametrage" />
      <p className="k-theme-resume">{resumeTheme(theme)}</p>
      <div className="k-reglages" role="tabpanel" id="themes-parametrage-panneau" aria-labelledby={`themes-parametrage-tab-${theme}`}>
        <nav className="k-reglages-liste" aria-label={t("parametrage.page.sections_aria", { theme: libelleTheme(theme) })}>
          <ul>
            {sectionsDuTheme(theme).map((k) => (
              <li key={k}>
                <Link to={adresseSection(k)} aria-current={section === k ? "page" : undefined}
                      onClick={(e) => suivre(e, adresseSection(k))}>{libelleSection(k)}</Link>
              </li>
            ))}
          </ul>
        </nav>
        <div className="k-reglages-contenu">
          <h2 className="k-titre-section">{libelleSection(section)}</h2>
          <div className="k-cartes-parametres">
            <FournisseurCartesModifiees signaler={signaler} suivreLien={suivreVers}>
              <ContenuSection key={section} cle={section} setErr={setErr} setMsg={setMsg} />
            </FournisseurCartesModifiees>
          </div>
        </div>
      </div>
    </div>
  );
}
