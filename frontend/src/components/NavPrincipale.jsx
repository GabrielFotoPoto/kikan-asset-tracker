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

import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { ACCUEIL, A_VALIDER, SECTIONS, badgeSection, libelleEntree, libelleSection, sectionDe, visible } from "../nav.js";
import { t } from "../i18n.js";
import { aValiderVisible } from "../confirmations.js";
import { useCompteurs } from "../compteurs.jsx";
import IconeMenu from "./charte/IconeMenu.jsx";

const CLE = "kikan_nav";

const lire = () => {
  try { return JSON.parse(localStorage.getItem(CLE)) || {}; } catch { return {}; }
};
const ecrire = (pref) => {
  try { localStorage.setItem(CLE, JSON.stringify(pref)); } catch { /* navigation privee : le repli n'est pas memorise */ }
};

export default function NavPrincipale({ role, introuvable }) {
  const { pathname } = useLocation();
  const { valeurs: compteurs } = useCompteurs();
  const [pref, setPref] = useState(lire);
  const actuelle = !introuvable && sectionDe(pathname)?.section.id;

  const ouverte = (s) => (pref[s.id] !== undefined ? pref[s.id] : !s.replie);

  // Arriver sur une page d'une section repliee (lien, palette, adresse) ouvre cette section.
  useEffect(() => {
    const s = SECTIONS.find((x) => x.id === actuelle && !x.direct);
    if (s && !ouverte(s)) {
      const suivant = { ...pref, [s.id]: true };
      setPref(suivant); ecrire(suivant);
    }
  }, [actuelle]);
  const basculer = (s) => {
    const suivant = { ...pref, [s.id]: !ouverte(s) };
    setPref(suivant); ecrire(suivant);
  };

  return (
    <nav aria-label={t("cadre.app.navigation_principale")}>
      <ul>
        <li>
          <NavLink to={ACCUEIL.to} end className="k-espace-lien">
            <IconeMenu to={ACCUEIL.to} />
            <span className="k-libelle-menu">{ACCUEIL.label}</span>
          </NavLink>
        </li>
        {aValiderVisible(compteurs.confirmations) && (
          <li>
            <NavLink to={A_VALIDER.to} className="k-espace-lien">
              <IconeMenu to={A_VALIDER.to} />
              <span className="k-libelle-menu">{A_VALIDER.label}</span>
              {compteurs.confirmations.en_attente > 0 && (
                <span className="k-nb-menu alerte">
                  {compteurs.confirmations.en_attente}
                  <span className="visually-hidden"> {t("cadre.nav.badge_a_valider")}</span>
                </span>
              )}
            </NavLink>
          </li>
        )}
        {SECTIONS.map((s) => {
          const items = s.items.filter((i) => visible(i, role));
          if (!items.length) return null;
          const iconeEspace = `espace:${s.id}`;
          if (s.direct && items.length === 1) {
            const cible = items[0];
            const n = cible.badge ? compteurs[cible.badge] : 0;
            return (
              <li key={s.id}>
                <NavLink to={cible.to} className="k-espace-lien">
                  <IconeMenu to={iconeEspace} />
                  <span className="k-libelle-menu">{libelleSection(s)}</span>
                  {n > 0 && (
                    <span className={cible.alerte ? "k-nb-menu alerte" : "k-nb-menu"}>
                      {n}
                      <span className="visually-hidden"> {t("cadre.nav.badge_a_traiter")}</span>
                    </span>
                  )}
                </NavLink>
              </li>
            );
          }
          const id = "nav-" + s.id;
          const estOuverte = ouverte(s);
          const estCourante = actuelle === s.id;
          const badgeEspace = !estOuverte ? badgeSection(items, compteurs) : null;
          return (
            <li key={s.id} className="k-section">
              <button
                type="button"
                className={estCourante && !estOuverte ? "k-section-titre k-espace-courant" : "k-section-titre"}
                aria-expanded={estOuverte}
                aria-controls={estOuverte ? id : undefined}
                onClick={() => basculer(s)}
              >
                <IconeMenu to={iconeEspace} />
                <span className="k-libelle-menu">{libelleSection(s)}</span>
                {badgeEspace && (
                  <span className={badgeEspace.alerte ? "k-nb-menu alerte" : "k-nb-menu"}>
                    {badgeEspace.total}
                    <span className="visually-hidden"> {t("cadre.nav.badge_a_traiter")}</span>
                  </span>
                )}
                <span aria-hidden="true" className="k-chevron">{"▾"}</span>
              </button>
              {estOuverte && (
                <ul id={id} className="k-section-items">
                  {items.map((i) => {
                    const n = i.badge ? compteurs[i.badge] : 0;
                    return (
                      <li key={i.to}>
                        <NavLink to={i.to}>
                          <IconeMenu to={i.to} />
                          <span className="k-libelle-menu">{libelleEntree(i)}</span>
                          {n > 0 && (
                            <span className={i.alerte ? "k-nb-menu alerte" : "k-nb-menu"}>
                              {n}
                              <span className="visually-hidden"> {t("cadre.nav.badge_a_traiter")}</span>
                            </span>
                          )}
                        </NavLink>
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          );
        })}
        <li className="k-section">
          <NavLink to="/compte" className="k-espace-lien">
            <IconeMenu to="/compte" />
            <span className="k-libelle-menu">{t("cadre.nav.mon_compte")}</span>
          </NavLink>
        </li>
      </ul>
    </nav>
  );
}
