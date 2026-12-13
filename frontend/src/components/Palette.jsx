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
import { api, messagePlafondRecherche } from "../api.js";
import { useAuth } from "../auth.jsx";
import { annonceResultats, groupesPalette, optionSuivante } from "../palette.js";
import { estOuverturePalette, libelleTouche } from "../raccourcis.js";
import { t } from "../i18n.js";

// Palette de commande (Ctrl K) et champ central de l'accueil : pages, actions et recherche viennent toutes de
// POST /palette, deja filtrees par le serveur selon le role et le perimetre du compte (rien n'est ajoute ici).
// Le terme part dans le corps de la requete, jamais dans l'adresse.
const PaletteContext = createContext({ ouvrir() {} });
export const usePalette = () => useContext(PaletteContext);

const DELAI_MS = 150;

// Noyau partage entre la palette Ctrl K et le champ central « Que voulez-vous faire ? » de l'accueil.
export function useRecherchePalette({ active, initialiserVide = true, prefixeId = "pal", surAvantNavigation } = {}) {
  const navigate = useNavigate();
  const [saisie, setSaisie] = useState("");
  const [reponse, setReponse] = useState(null);
  const [plafond, setPlafond] = useState(null);
  const [chargement, setChargement] = useState(false);
  const [actif, setActif] = useState(0);
  const requete = useRef(0);
  const entreeEnAttente = useRef(false);  // Entree tapee avant la reponse du terme courant : jouee a son arrivee

  const terme = saisie.trim();
  const doitChercher = Boolean(active) && (initialiserVide || terme.length > 0);

  const reinitialiser = useCallback(() => {
    requete.current += 1;
    entreeEnAttente.current = false;
    setSaisie("");
    setReponse(null);
    setPlafond(null);
    setChargement(false);
    setActif(0);
  }, []);

  // Une requete par pause de frappe ; une reponse arrivee apres une plus recente est ignoree.
  useEffect(() => {
    if (!doitChercher) {
      requete.current += 1;
      entreeEnAttente.current = false;
      setChargement(false);
      if (!terme && !initialiserVide) { setReponse(null); setPlafond(null); }
      return undefined;
    }
    const n = ++requete.current;
    setChargement(true);
    const minuteur = setTimeout(() => {
      api.post("/palette", { q: terme, limit: 5 })
        .then((r) => { if (n === requete.current) { setPlafond(null); setReponse(r); } })
        .catch((ex) => {
          if (n === requete.current) {
            setPlafond(ex?.status === 429 ? { secondes: ex.retryAfter ?? null } : null);
            setReponse({ pages: [], actions: [], resultats: {} });
          }
        })
        .finally(() => { if (n === requete.current) setChargement(false); });
    }, terme ? DELAI_MS : 0);
    return () => clearTimeout(minuteur);
  }, [terme, doitChercher, initialiserVide]);

  const groupes = groupesPalette(reponse);
  const aplati = groupes.flatMap((g) => g.items);

  const choisir = useCallback((item) => {
    if (!item) return;
    surAvantNavigation?.();
    navigate(item.vers, item.etat ? { state: item.etat } : undefined);
  }, [navigate, surAvantNavigation]);

  useEffect(() => {
    setActif(0);
    if (entreeEnAttente.current && !chargement) {
      entreeEnAttente.current = false;
      choisir(aplati[0]);
    }
  }, [reponse, chargement]);

  useEffect(() => {
    if (!active || !aplati.length) return;
    document.getElementById(`${prefixeId}-opt-${actif}`)?.scrollIntoView({ block: "nearest" });
  }, [actif, aplati.length, prefixeId, active]);

  const surTouche = (e, { surEntreeVide, surEchap } = {}) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActif((i) => optionSuivante(i, aplati.length, 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActif((i) => optionSuivante(i, aplati.length, -1));
    } else if (e.key === "Home" && e.ctrlKey) {
      e.preventDefault();
      setActif(0);
    } else if (e.key === "End" && e.ctrlKey) {
      e.preventDefault();
      setActif(Math.max(aplati.length - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (!terme && surEntreeVide) {
        surEntreeVide();
        return;
      }
      // Pendant la recherche, la liste affichee est celle du terme precedent : on attend la bonne.
      if (chargement) entreeEnAttente.current = true;
      else choisir(aplati[actif]);
    } else if (e.key === "Escape" && surEchap) {
      surEchap(e);
    }
  };

  return {
    saisie,
    setSaisie,
    terme,
    reponse,
    messagePlafond: plafond ? messagePlafondRecherche(plafond.secondes) : "",
    chargement,
    attente: chargement && !reponse,
    actif,
    setActif,
    groupes,
    aplati,
    choisir,
    surTouche,
    reinitialiser,
  };
}

// Liste d'options regroupees partagee entre la palette modale et le champ central de l'accueil.
export function ListeResultatsPalette({
  idListe,
  prefixeId,
  groupes,
  actif,
  surSurvol,
  surChoix,
  etiquetteListe = t("cadre.palette.etiquette_liste"),
}) {
  let rangGlobal = -1;
  return (
    <div id={idListe} role="listbox" aria-label={etiquetteListe} className="palette-liste">
      {groupes.map((g) => (
        <div key={g.label} role="group" aria-labelledby={`${prefixeId}-g-${g.label}`}>
          <div id={`${prefixeId}-g-${g.label}`} className="palette-groupe" role="presentation">{g.label}</div>
          {g.items.map((it) => {
            rangGlobal += 1;
            const i = rangGlobal;
            return (
              <div
                key={it.cle}
                id={`${prefixeId}-opt-${i}`}
                role="option"
                aria-selected={i === actif}
                className="palette-option"
                onMouseDown={(e) => e.preventDefault()}
                onMouseMove={() => surSurvol(i)}
                onClick={() => surChoix(it)}
              >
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
  );
}

// Champ central « Que voulez-vous faire ? » de l'ecran Aujourd'hui : reutilise POST /palette sans nouvel endpoint.
export function RecherchePaletteIntegree({
  id = "accueil-recherche",
  placeholder = t("cadre.palette.accueil_placeholder"),
  etiquette = t("cadre.palette.accueil_etiquette"),
}) {
  const { user } = useAuth();
  const { ouvrir } = usePalette();
  const [ouvert, setOuvert] = useState(false);
  const conteneurRef = useRef(null);
  const prefixeId = "accueil-pal";
  const idListe = `${prefixeId}-liste`;

  const fermerListe = useCallback(() => { setOuvert(false); }, []);

  const {
    saisie, setSaisie, terme, reponse, messagePlafond, chargement, attente, actif, setActif, groupes, aplati, choisir, surTouche,
  } = useRecherchePalette({
    active: ouvert,
    initialiserVide: false,
    prefixeId,
    surAvantNavigation: fermerListe,
  });

  const listeVisible = ouvert && terme.length > 0;

  const surPerteFocus = (e) => {
    if (!e.relatedTarget || !conteneurRef.current?.contains(e.relatedTarget)) {
      setOuvert(false);
    }
  };

  return (
    <div className="k-hero" ref={conteneurRef} onBlur={surPerteFocus}>
      <label htmlFor={id} className="visually-hidden">{etiquette}</label>
      <div className="k-hero-champ">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
          <circle cx="11" cy="11" r="7" />
          <path d="m20 20-3.5-3.5" />
        </svg>
        <input
          id={id}
          type="text"
          role="combobox"
          aria-expanded={listeVisible}
          aria-controls={idListe}
          aria-autocomplete="list"
          aria-activedescendant={listeVisible && aplati.length ? `${prefixeId}-opt-${actif}` : undefined}
          autoComplete="off"
          spellCheck="false"
          maxLength={80}
          placeholder={placeholder}
          value={saisie}
          onFocus={() => { if (terme.length > 0) setOuvert(true); }}
          onChange={(e) => {
            const valeur = e.target.value;
            setSaisie(valeur);
            setOuvert(valeur.trim().length > 0);
          }}
          onKeyDown={(e) => surTouche(e, {
            surEntreeVide: ouvrir,
            surEchap: (ev) => {
              if (listeVisible) {
                ev.stopPropagation();
                setOuvert(false);
              }
            },
          })}
        />
        <kbd className="k-touche" aria-hidden="true">{libelleTouche("Ctrl K")}</kbd>
      </div>
      <div className="k-hero-pop" hidden={!listeVisible}>
        <ListeResultatsPalette
          idListe={idListe}
          prefixeId={prefixeId}
          groupes={groupes}
          actif={actif}
          surSurvol={setActif}
          surChoix={choisir}
          etiquetteListe={t("cadre.palette.etiquette_liste_recherche")}
        />
        {!aplati.length && !attente && <div className="palette-vide">{messagePlafond || annonceResultats(0, terme)}</div>}
        <div className="palette-pied">
          <span><kbd>{"↑"}</kbd> <kbd>{"↓"}</kbd> {t("cadre.palette.pied_parcourir")}</span>
          <span><kbd>{t("cadre.palette.touche_entree")}</kbd> {t("cadre.palette.pied_ouvrir")}</span>
          <span><kbd>{t("cadre.palette.touche_echap")}</kbd> {t("cadre.palette.pied_fermer")}</span>
          {user?.role !== "informatique" && <span className="palette-portee">{t("cadre.palette.portee_limitee")}</span>}
        </div>
      </div>
      <div role="status" aria-live="polite" className="visually-hidden">
        {listeVisible && reponse && !chargement ? (messagePlafond || annonceResultats(aplati.length, terme)) : ""}
      </div>
    </div>
  );
}

export function PaletteProvider({ children }) {
  const { user } = useAuth();
  const [ouverte, setOuverte] = useState(false);
  const dialogRef = useRef(null);
  const champRef = useRef(null);

  const fermer = useCallback(() => { dialogRef.current?.close(); setOuverte(false); }, []);

  const {
    saisie, setSaisie, terme, reponse, messagePlafond, chargement, attente, actif, setActif, groupes, aplati, choisir, surTouche, reinitialiser,
  } = useRecherchePalette({
    active: ouverte,
    initialiserVide: true,
    prefixeId: "pal",
    surAvantNavigation: fermer,
  });

  const ouvrir = useCallback(() => {
    reinitialiser();
    setOuverte(true);
  }, [reinitialiser]);

  useEffect(() => {
    const surToucheGlobale = (e) => { if (estOuverturePalette(e)) { e.preventDefault(); ouvrir(); } };
    window.addEventListener("keydown", surToucheGlobale);
    return () => window.removeEventListener("keydown", surToucheGlobale);
  }, [ouvrir]);

  useEffect(() => {
    const d = dialogRef.current;
    if (ouverte && d && !d.open) { d.showModal(); champRef.current?.focus(); }
  }, [ouverte]);

  return (
    <PaletteContext.Provider value={{ ouvrir }}>
      {children}
      {ouverte && (
        <dialog
          ref={dialogRef}
          className="palette"
          aria-label={t("cadre.palette.dialog_label")}
          onCancel={(e) => { e.preventDefault(); fermer(); }}
          onClick={(e) => { if (e.target === e.currentTarget) fermer(); }}
        >
          <div className="palette-champ">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
            <input
              ref={champRef}
              type="text"
              role="combobox"
              aria-label={t("cadre.palette.champ_label")}
              aria-expanded={aplati.length > 0}
              aria-controls="pal-liste"
              aria-autocomplete="list"
              aria-activedescendant={aplati.length ? "pal-opt-" + actif : undefined}
              autoComplete="off"
              spellCheck="false"
              placeholder={t("cadre.palette.champ_placeholder")}
              value={saisie}
              maxLength={80}
              onChange={(e) => setSaisie(e.target.value)}
              onKeyDown={(e) => surTouche(e)}
            />
            <kbd aria-hidden="true">{t("cadre.palette.touche_echap")}</kbd>
          </div>
          <ListeResultatsPalette
            idListe="pal-liste"
            prefixeId="pal"
            groupes={groupes}
            actif={actif}
            surSurvol={setActif}
            surChoix={choisir}
            etiquetteListe={t("cadre.palette.etiquette_liste")}
          />
          {!aplati.length && !attente && <div className="palette-vide">{messagePlafond || annonceResultats(0, terme)}</div>}
          {/* Zone presente des l'ouverture et vide jusqu'a la premiere reponse : l'annonce suivante est bien lue. */}
          <div role="status" className="visually-hidden">{reponse && !chargement ? (messagePlafond || annonceResultats(aplati.length, terme)) : ""}</div>
          <div className="palette-pied">
            <span><kbd>{"↑"}</kbd> <kbd>{"↓"}</kbd> {t("cadre.palette.pied_parcourir")}</span>
            <span><kbd>{t("cadre.palette.touche_entree")}</kbd> {t("cadre.palette.pied_ouvrir")}</span>
            <span><kbd>{t("cadre.palette.touche_echap")}</kbd> {t("cadre.palette.pied_fermer")}</span>
            {user.role !== "informatique" && <span className="palette-portee">{t("cadre.palette.portee_limitee")}</span>}
          </div>
        </dialog>
      )}
    </PaletteContext.Provider>
  );
}
