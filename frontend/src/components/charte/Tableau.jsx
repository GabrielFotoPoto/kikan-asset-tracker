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

import { useEffect, useRef, useState } from "react";
import {
  CHOIX_DENSITE,
  DENSITE_COMPACT,
  appliquerAttributDensite,
  enregistrerDensite,
  lireDensite,
  surChangementDensite,
} from "../../densite.js";
import { actionListe, lettresActives, rangSuivant, surChangementLettres } from "../../raccourcis.js";
import ThTri from "../ThTri.jsx";
import Segmente from "./Segmente.jsx";

// Un clic sur une commande d'une cellule (case, bouton, lien) garde son effet et n'ouvre pas la ligne.
const COMMANDE = "input, button, a, select, textarea, label";

// Tableau de la charte (legende attendue : elle nomme le tableau et sa zone de defilement ; legendeMasquee la reserve aux
// lecteurs d'ecran quand un titre visible la precede deja).
// colonnes : [{ cle, titre, rendu?(ligne), classe?, triable? }]. Options :
// - onOuvrir : liste navigable au clavier (tabindex mobile, fleches, Debut, Fin, Entree pour ouvrir, J / K / E / R quand
//   la liste a le focus et que les lettres sont actives) ;
// - tri { tri, sens, onTri } : en-tetes triables (bouton et aria-sort) pour les colonnes triable ;
// - selection { choisis (Set d'ids), basculer(ligne), cocherTout(valeur), libelle(ligne) } : colonne de cases a cocher ;
// - ligneActive : id de la ligne ouverte dans un panneau (mise en relief et aria-current) ; idLigne(ligne) : id du <tr> ;
// - decritPar : id (ou liste d'ids) transmis a aria-describedby sur la <table> (ex. note de troncature) ;
// - empilable : sous 760 px, chaque ligne devient une carte (titre de colonne devant chaque valeur), sans defilement lateral ;
// - outils : controles supplementaires affiches a cote du selecteur de densite (Confortable 60 px / Compact 40 px).
export default function Tableau({
  legende, colonnes, lignes, cleLigne = (l) => l.id, onOuvrir, onModifier, onActualiser, vide = "Aucune ligne.",
  tri, selection, ligneActive, idLigne, decritPar, empilable = false, legendeMasquee = false, outils,
}) {
  const navigable = typeof onOuvrir === "function";
  const [rang, setRang] = useState(0);
  const [lettres, setLettres] = useState(lettresActives);
  const [densite, setDensite] = useState(lireDensite);
  const corps = useRef(null);
  useEffect(() => surChangementLettres(() => setLettres(lettresActives())), []);
  useEffect(() => {
    appliquerAttributDensite(lireDensite());
    return surChangementDensite(setDensite);
  }, []);
  useEffect(() => { if (rang >= lignes.length) setRang(Math.max(lignes.length - 1, 0)); }, [lignes.length, rang]);

  const surTouche = (e) => {
    if (e.target.tagName !== "TR") return; // un bouton ou un lien d'une cellule garde ses propres touches
    const action = actionListe(e, { lettres });
    if (!action) return;
    const ligne = lignes[rang];
    if (action === "ouvrir") { if (ligne) onOuvrir(ligne); }
    else if (action === "modifier") { if (!onModifier || !ligne) return; onModifier(ligne); }
    else if (action === "actualiser") { if (!onActualiser) return; onActualiser(); }
    else {
      const suivant = rangSuivant(action, rang, lignes.length);
      setRang(suivant);
      corps.current?.querySelectorAll("tr")[suivant]?.focus();
    }
    e.preventDefault();
  };
  const surClic = (e, l, i) => {
    if (e.target.closest(COMMANDE)) return;
    setRang(i);
    onOuvrir(l);
  };

  if (!lignes.length) return <p className="muted">{vide}</p>;
  const toutCoche = selection && lignes.every((l) => selection.choisis.has(cleLigne(l)));
  const classes = [
    "k-tableau",
    densite === DENSITE_COMPACT && "k-tableau-compact",
    empilable && "k-empilable",
  ].filter(Boolean).join(" ");
  return (
    <>
      <div className="k-outils-tableau">
        {outils}
        <Segmente
          libelle="Densité des lignes"
          options={CHOIX_DENSITE}
          valeur={densite}
          onChange={enregistrerDensite}
        />
      </div>
      <div className="k-defile" {...(navigable || !legende ? {} : { tabIndex: 0, role: "region", "aria-label": legende })}>
        <table className={classes} aria-describedby={decritPar || undefined}>
          <caption className={legende && !legendeMasquee ? undefined : "visually-hidden"}>{legende}</caption>
        <thead>
          <tr>
            {selection && (
              <th scope="col" className="k-col-case">
                <input type="checkbox" className="k-coche" aria-label="Sélectionner les lignes de la page" checked={toutCoche}
                       onChange={() => selection.cocherTout(!toutCoche)} />
              </th>
            )}
            {colonnes.map((c) => (tri && c.triable
              ? <ThTri key={c.cle} cle={c.cle} tri={tri.tri} sens={tri.sens} onTri={tri.onTri} infoBulle={c.infoBulle} classe={c.classe}>{c.titre}</ThTri>
              : <th key={c.cle} scope="col" className={c.classe} title={c.infoBulle || undefined}>{c.titre}</th>))}
          </tr>
        </thead>
        <tbody ref={corps} onKeyDown={navigable ? surTouche : undefined}>
          {lignes.map((l, i) => {
            const cle = cleLigne(l);
            const active = ligneActive !== undefined && ligneActive === cle;
            return (
              <tr key={cle} id={idLigne ? idLigne(l) : undefined} className={active ? "k-ligne-active" : undefined}
                  aria-current={active ? "true" : undefined}
                  tabIndex={navigable ? (i === rang ? 0 : -1) : undefined}
                  onFocus={navigable ? (e) => { if (e.target === e.currentTarget) setRang(i); } : undefined}
                  onClick={navigable ? (e) => surClic(e, l, i) : undefined}>
                {selection && (
                  <td className="k-col-case">
                    <input type="checkbox" className="k-coche" aria-label={`Sélectionner ${selection.libelle(l)}`}
                           checked={selection.choisis.has(cle)} onChange={() => selection.basculer(l)} />
                  </td>
                )}
                {colonnes.map((c) => (
                  <td key={c.cle} className={c.classe} data-titre={empilable ? c.titre : undefined}>
                    {/* Empilable : une seule boite de valeur, pour que le titre de colonne et la valeur forment deux colonnes. */}
                    {empilable ? <div className="k-valeur">{c.rendu ? c.rendu(l) : l[c.cle]}</div> : (c.rendu ? c.rendu(l) : l[c.cle])}
                  </td>
                ))}
              </tr>
            );
          })}
          </tbody>
        </table>
      </div>
    </>
  );
}
