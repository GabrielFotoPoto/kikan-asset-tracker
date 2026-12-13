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

import { useEffect, useId, useRef, useState } from "react";
import { messagePlafondRecherche } from "../api.js";
import { creerSequenceur, etatSaisieChoix, recherchePossible } from "../choixRecherche.js";
import { compter } from "../format.js";

// Meme cle de comparaison que le serveur : sans accents, sans casse, espaces uniques.
export const fold = (s) =>
  (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/\s+/g, " ").trim();

// Classement local (listes courtes) : commence par, puis contient ; a egalite, ordre alphabetique.
function rankLocal(items, value, limit = 20) {
  const q = fold(value);
  return items
    .map((nom) => ({ nom, key: fold(nom) }))
    .filter((x) => !q || x.key.includes(q))
    .sort((a, b) => (b.key.startsWith(q) - a.key.startsWith(q)) || a.nom.localeCompare(b.nom))
    .slice(0, limit)
    .map((x) => ({ nom: x.nom }));
}

/**
 * Saisie assistee. Source des suggestions : `fetcher(q)` (serveur, renvoie [{nom, count}])
 * ou `items` (liste locale de noms). La valeur reste libre : une valeur inedite est acceptee.
 *
 * Mode `choix` : la valeur doit etre une suggestion. `fetcher(q)` renvoie [{id, nom, ...}] (aucun appel sous 2 caracteres), le
 * choix remonte par `onChoisir(item)` ; `onChange(texte)` signale seulement la frappe (le parent annule alors le choix en cours).
 * `messages` : textes deja traduits { court, indisponible, aucun } affiches sous le champ.
 */
// id : a relier a un <label htmlFor> place hors du composant (un <label> qui engloberait la liste capterait ses clics).
export default function Autocomplete({ id, value, onChange, fetcher, items, placeholder, nouveau = "Nouvelle valeur", required, disabled, className, choix = false, onChoisir, messages = {} }) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [list, setList] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [active, setActive] = useState(-1);
  const [erreur, setErreur] = useState(false);
  const [plafond, setPlafond] = useState(null);
  const focused = useRef(false);
  const timer = useRef(null);
  const sequence = useRef(creerSequenceur()).current;
  const latest = useRef({ fetcher, items });
  latest.current = { fetcher, items };

  const search = (q, delay = 150) => {
    clearTimeout(timer.current);
    sequence.invalider();
    timer.current = setTimeout(async () => {
      const mine = sequence.demarrer();
      if (choix && !recherchePossible(q)) { setList([]); setLoaded(false); setErreur(false); setPlafond(null); return; }
      try {
        const { fetcher: f, items: local } = latest.current;
        const res = f ? await f(q) : rankLocal(local || [], q);
        if (sequence.courante(mine)) { setList(res); setLoaded(true); setErreur(false); setPlafond(null); setActive(-1); }
      } catch (ex) {
        if (sequence.courante(mine)) {
          setList([]);
          setLoaded(true);
          setErreur(true);
          setPlafond(ex?.status === 429 ? { secondes: ex.retryAfter ?? null } : null);
        }
      }
    }, delay);
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  // Les listes locales changent quand le serveur repond : on recalcule si le champ est actif.
  useEffect(() => { if (focused.current) search(value, 0); }, [items]);

  const pick = (item) => {
    if (choix) onChoisir(item); else onChange(item.nom);
    setOpen(false); setActive(-1);
  };

  const onKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!open) { setOpen(true); search(value, 0); return; }
      setActive((a) => Math.min(a + 1, list.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === "Enter" && open && active >= 0 && list[active]) {
      e.preventDefault();  // ne valide pas le formulaire : on choisit la suggestion
      pick(list[active]);
    } else if (e.key === "Escape" && open && list.length > 0) {
      e.preventDefault();  // ferme la liste seulement ; sans liste visible, Echap ferme la feuille qui contient le champ
      setOpen(false);
    }
  };

  const typed = value || "";
  const etat = choix ? etatSaisieChoix({ texte: typed, charge: loaded, erreur, plafond: Boolean(plafond), nb: list.length }) : "";
  const messageStatut = etat === "plafond"
    ? messagePlafondRecherche(plafond?.secondes)
    : (etat ? messages[etat] : (!choix && plafond ? messagePlafondRecherche(plafond.secondes) : ""));
  const near = !choix && typed.trim() && loaded && !plafond ? list.find((s) => fold(s.nom) === fold(typed) && s.nom !== typed) : null;
  const isNew = !choix && typed.trim() && loaded && !plafond && !list.some((s) => fold(s.nom) === fold(typed));

  return (
    <div className="ac-wrap">
      <input
        id={id}
        className={className}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={typed}
        placeholder={placeholder}
        required={required}
        disabled={disabled}
        onFocus={() => { focused.current = true; setOpen(true); search(typed, 0); }}
        onBlur={() => { focused.current = false; setTimeout(() => setOpen(false), 120); }}
        onChange={(e) => { onChange(e.target.value); if (choix) { setList([]); setLoaded(false); } setOpen(true); search(e.target.value); }}
        onKeyDown={onKeyDown}
      />
      {open && list.length > 0 && (
        <ul id={listId} role="listbox" className="ac-list">
          {list.map((s, i) => (
            <li
              key={choix ? s.id : s.nom}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className="ac-item"
              // le champ garde le focus a l'appui ; le choix attend le relachement, donc reste annulable (RGAA 13.11)
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(list[i])}
              onMouseEnter={() => setActive(i)}
            >
              <span>{s.nom}</span>
              {s.count != null && <span className="muted">{compter(s.count, "matériel")}</span>}
            </li>
          ))}
        </ul>
      )}
      {messageStatut && <small className="muted" role="status">{messageStatut}</small>}
      {near && !open && (
        <small className="muted">Proche de <b>{near.nom}</b> : <button type="button" className="lien" onClick={() => pick(near)}>utiliser {near.nom}</button></small>
      )}
      {isNew && !open && <small className="muted">{nouveau} : elle sera ajoutée au catalogue.</small>}
    </div>
  );
}
