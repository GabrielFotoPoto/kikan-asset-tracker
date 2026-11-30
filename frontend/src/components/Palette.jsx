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

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { annonceResultats, groupesPalette, optionSuivante } from "../palette.js";
import { estOuverturePalette } from "../raccourcis.js";

// Palette de commande (Ctrl K) : pages, actions et recherche viennent toutes de POST /palette, deja filtrees par le
// serveur selon le role et le perimetre du compte (rien n'est ajoute ici). Le terme part dans le corps de la requete,
// jamais dans l'adresse. Fenetre <dialog> native : focus piege, Echap, focus rendu. Champ en combobox, liste en listbox,
// option active par aria-activedescendant, nombre de resultats annonce dans une zone role="status".
const PaletteContext = createContext({ ouvrir() {} });
export const usePalette = () => useContext(PaletteContext);

const DELAI_MS = 150;

export function PaletteProvider({ children }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [ouverte, setOuverte] = useState(false);
  const [saisie, setSaisie] = useState("");
  const [reponse, setReponse] = useState(null);
  const [chargement, setChargement] = useState(false);
  const [actif, setActif] = useState(0);
  const dialogRef = useRef(null);
  const champRef = useRef(null);
  const requete = useRef(0);
  const entreeEnAttente = useRef(false);  // Entree tapee avant la reponse du terme courant : jouee a son arrivee

  const ouvrir = useCallback(() => { setSaisie(""); setReponse(null); setActif(0); entreeEnAttente.current = false; setOuverte(true); }, []);
  const fermer = useCallback(() => { dialogRef.current?.close(); setOuverte(false); }, []);

  useEffect(() => {
    const surTouche = (e) => { if (estOuverturePalette(e)) { e.preventDefault(); ouvrir(); } };
    window.addEventListener("keydown", surTouche);
    return () => window.removeEventListener("keydown", surTouche);
  }, [ouvrir]);

  useEffect(() => {
    const d = dialogRef.current;
    if (ouverte && d && !d.open) { d.showModal(); champRef.current?.focus(); }
  }, [ouverte]);

  // Une requete par pause de frappe ; une reponse arrivee apres une plus recente est ignoree.
  useEffect(() => {
    if (!ouverte) return undefined;
    const n = ++requete.current;
    setChargement(true);
    const minuteur = setTimeout(() => {
      api.post("/palette", { q: saisie.trim(), limit: 5 })
        .then((r) => { if (n === requete.current) setReponse(r); })
        .catch(() => { if (n === requete.current) setReponse({ pages: [], actions: [], resultats: {} }); })
        .finally(() => { if (n === requete.current) setChargement(false); });
    }, saisie ? DELAI_MS : 0);
    return () => clearTimeout(minuteur);
  }, [saisie, ouverte]);

  const groupes = groupesPalette(reponse);
  const aplati = groupes.flatMap((g) => g.items);
  useEffect(() => {
    setActif(0);
    if (entreeEnAttente.current && !chargement) { entreeEnAttente.current = false; choisir(aplati[0]); }
  }, [reponse, chargement]);
  useEffect(() => { document.getElementById("pal-opt-" + actif)?.scrollIntoView({ block: "nearest" }); }, [actif, aplati.length]);

  const choisir = (item) => {
    if (!item) return;
    fermer();
    navigate(item.vers, item.etat ? { state: item.etat } : undefined);
  };
  const surChamp = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setActif((i) => optionSuivante(i, aplati.length, 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActif((i) => optionSuivante(i, aplati.length, -1)); }
    else if (e.key === "Home" && e.ctrlKey) { e.preventDefault(); setActif(0); }
    else if (e.key === "End" && e.ctrlKey) { e.preventDefault(); setActif(Math.max(aplati.length - 1, 0)); }
    else if (e.key === "Enter") {
      e.preventDefault();
      // Pendant la recherche, la liste affichee est celle du terme precedent : on attend la bonne.
      if (chargement) entreeEnAttente.current = true; else choisir(aplati[actif]);
    }
  };

  const attente = chargement && !reponse;
  let rangGlobal = -1;
  return (
    <PaletteContext.Provider value={{ ouvrir }}>
      {children}
      {ouverte && (
        <dialog ref={dialogRef} className="palette" aria-label="Palette de commande"
                onCancel={(e) => { e.preventDefault(); fermer(); }}
                onClick={(e) => { if (e.target === e.currentTarget) fermer(); }}>
          <div className="palette-champ">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
            <input ref={champRef} type="text" role="combobox" aria-label="Rechercher une page, une action, du matériel ou un salarié"
                   aria-expanded={aplati.length > 0} aria-controls="pal-liste" aria-autocomplete="list"
                   aria-activedescendant={aplati.length ? "pal-opt-" + actif : undefined} autoComplete="off" spellCheck="false"
                   placeholder="Page, action, matériel ou salarié" value={saisie} maxLength={80}
                   onChange={(e) => setSaisie(e.target.value)} onKeyDown={surChamp} />
            <kbd aria-hidden="true">Échap</kbd>
          </div>
          <div id="pal-liste" role="listbox" aria-label="Résultats" className="palette-liste">
            {groupes.map((g) => (
              <div key={g.label} role="group" aria-labelledby={"pal-g-" + g.label}>
                <div id={"pal-g-" + g.label} className="palette-groupe" role="presentation">{g.label}</div>
                {g.items.map((it) => {
                  rangGlobal += 1;
                  const i = rangGlobal;
                  return (
                    <div key={it.cle} id={"pal-opt-" + i} role="option" aria-selected={i === actif} className="palette-option"
                         onMouseMove={() => setActif(i)} onClick={() => choisir(it)}>
                      <span>
                        <strong>{it.titre}{it.id && <> <span className="k-id">{it.id}</span></>}</strong>
                        {it.sous && <small>{it.sous}</small>}
                      </span>
                      <small>{it.indice}</small>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
          {!aplati.length && !attente && <div className="palette-vide">{annonceResultats(0, saisie.trim())}</div>}
          {/* Zone presente des l'ouverture et vide jusqu'a la premiere reponse : l'annonce suivante est bien lue. */}
          <div role="status" className="visually-hidden">{reponse && !chargement ? annonceResultats(aplati.length, saisie.trim()) : ""}</div>
          <div className="palette-pied">
            <span><kbd>{"↑"}</kbd> <kbd>{"↓"}</kbd> parcourir</span>
            <span><kbd>Entrée</kbd> ouvrir</span>
            <span><kbd>Échap</kbd> fermer</span>
            {user.role !== "informatique" && <span className="palette-portee">Limité à votre périmètre</span>}
          </div>
        </dialog>
      )}
    </PaletteContext.Provider>
  );
}
