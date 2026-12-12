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

import { useMemo, useState } from "react";
import { t, tn } from "../i18n.js";
import { fold } from "../tableau.js";
import Bouton from "./charte/Bouton.jsx";

const PAS = 20;

const libelle = (a) => [a.type, a.marque, a.modele].filter(Boolean).join(" ") || t("materiel.defaut");
const serie = (a) => a.numero_serie || a.identifiant_interne || a.id;

// Liste de materiel a cocher (remise, renouvellement) : une recherche, 20 lignes a la fois ("Afficher plus"), et la selection
// toujours visible en haut, meme si la recherche ou la limite la masquerait. Les derniers ajoutes viennent en premier.
// `choisis` : identifiants coches ; `onBasculer(id)` coche ou decoche ; `onVider()` (facultatif) decoche tout.
export default function SelectionMateriel({ items, choisis, onBasculer, onVider }) {
  const [recherche, setRecherche] = useState("");
  const [limite, setLimite] = useState(PAS);
  const termes = fold(recherche).split(/\s+/).filter(Boolean);

  const selection = useMemo(() => items.filter((a) => choisis.includes(a.id)), [items, choisis]);
  const trouves = useMemo(() => {
    const mots = fold(recherche).split(/\s+/).filter(Boolean);
    return items
      .filter((a) => !choisis.includes(a.id))
      .filter((a) => !mots.length || mots.every((x) => fold([a.type, a.marque, a.modele, a.numero_serie, a.identifiant_interne].filter(Boolean).join(" ")).includes(x)))
      .sort((a, b) => b.id - a.id);
  }, [items, choisis, recherche]);
  const montres = trouves.slice(0, limite);

  const ligne = (a) => (
    <label key={a.id} className="k-case">
      <input type="checkbox" checked={choisis.includes(a.id)} onChange={() => onBasculer(a.id)} />
      <span>{libelle(a)} <span className="k-id muted">{serie(a)}</span></span>
    </label>
  );

  return (
    <div className="k-pile">
      <input className="k-saisie" type="search" value={recherche} placeholder={t("materiel.selection.placeholder")}
             aria-label={t("materiel.selection.aria_recherche")}
             onChange={(e) => { setRecherche(e.target.value); setLimite(PAS); }} />
      {selection.length > 0 && (
        <div className="k-pile k-selection-choisie">
          <div className="k-rangee k-entre">
            <strong>{t("materiel.selection.titre", { n: selection.length })}</strong>
            {onVider && <Bouton variante="discret" onClick={onVider}>{t("materiel.selection.tout_deselectionner")}</Bouton>}
          </div>
          {selection.map(ligne)}
        </div>
      )}
      {items.length === 0 && <p className="muted">{t("materiel.selection.aucun_stock")}</p>}
      {items.length > 0 && trouves.length === 0 && (
        <p className="muted">{termes.length ? t("materiel.selection.aucun_correspond") : t("materiel.selection.tout_selectionne")}</p>
      )}
      {montres.map(ligne)}
      {trouves.length > 0 && (
        <div className="k-rangee">
          <span className="muted" role="status">
            {montres.length < trouves.length
              ? t("materiel.selection.sur_total", { montres: montres.length, total: tn("materiel.nb.materiel", trouves.length) })
              : tn("materiel.nb.materiel", trouves.length)}{" "}
            {t("materiel.selection.en_stock")}{termes.length ? t("materiel.selection.recherche_suffixe") : ""}
          </span>
          {trouves.length > montres.length && (
            <Bouton petit onClick={() => setLimite((n) => n + PAS)}>
              {t("materiel.selection.afficher_plus", { n: Math.min(PAS, trouves.length - montres.length) })}
            </Bouton>
          )}
        </div>
      )}
    </div>
  );
}
