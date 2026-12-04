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

import { api, errorText, fetchDataUrl } from "../api.js";

import { altPageCharte, messageStatutTexte, PHRASE_AIDE_LECTURE, PHRASE_PAGE_SANS_TEXTE, PHRASE_TRONQUE } from "../texteCharte.js";

import Bouton from "./charte/Bouton.jsx";

import { MessageErreur } from "./State.jsx";


// Affiche les pages d'une charte (images rendues par le serveur), page apres page, dans une zone defilable de hauteur bornee
// (classe k-visionneuse : aucun style en ligne). La zone est focusable pour defiler au clavier.
// Sous les images, un bloc repliable natif sert le texte extrait du PDF (aide a la lecture, lot P5-1) : demande au serveur
// a la premiere ouverture seulement. Le texte est rendu en texte React (jamais de HTML injecte).

export default function PolicyViewer({ policyId, nbPages }) {

  const [pages, setPages] = useState([]);
  const [err, setErr] = useState(null);
  const [texte, setTexte] = useState(null);
  const [chargement, setChargement] = useState(false);
  const [errTexte, setErrTexte] = useState(null);

  useEffect(() => {

    let stop = false;
    setPages([]);
    setErr(null);
    setTexte(null);
    setErrTexte(null);
    setChargement(false);
    (async () => {

      for (let n = 1; n <= nbPages; n += 1) {

        try {

          const url = await fetchDataUrl(`/policies/${policyId}/page/${n}`);
          if (stop) return;
          setPages((p) => [...p, url]);
        } catch (ex) {

          if (!stop) setErr(ex.message);
          return;
        }
      }
    })();
    return () => { stop = true; };
  }, [policyId, nbPages]);

  const chargerTexte = async () => {

    setChargement(true);
    setErrTexte(null);
    try {

      setTexte(await api.get(`/policies/${policyId}/texte`));
    } catch (ex) {

      setErrTexte(errorText(ex));
    } finally {

      setChargement(false);
    }
  };

  const onToggle = (e) => {

    if (e.currentTarget.open && !texte && !errTexte && !chargement) chargerTexte();
  };

  const statutTexte = messageStatutTexte(texte?.statut);

  return (
    <>
      <div className="k-visionneuse" tabIndex={0} role="region" aria-label="Pages de la charte, défilable">
        {pages.map((src, i) => (
          <img key={i} src={src} alt={altPageCharte(i + 1, nbPages, texte)} className="k-visionneuse-page" />
        ))}
        {pages.length < nbPages && !err && <p className="muted">Chargement des pages…</p>}
        <MessageErreur>{err}</MessageErreur>
      </div>
      <details className="k-bloc-texte-charte" onToggle={onToggle}>
        <summary>Texte de la charte (aide à la lecture)</summary>
        {chargement && <p role="status">Chargement du texte…</p>}
        {errTexte && (
          <div>
            <p className="k-msg-erreur" role="alert">{`! ${errTexte}`}</p>
            <Bouton petit onClick={chargerTexte}>Réessayer</Bouton>
          </div>
        )}
        {texte && !errTexte && (
          <div>
            <p>{PHRASE_AIDE_LECTURE}</p>
            {texte.tronque && <p className="muted">{PHRASE_TRONQUE}</p>}
            {statutTexte
              ? <p>{statutTexte}</p>
              : texte.pages.map((p) => (
                <div key={p.page} className="k-page-texte">
                  <h3>Page {p.page} sur {texte.nb_pages}</h3>
                  {p.texte
                    ? <div className="k-texte-charte" tabIndex={0} role="region" aria-label={`Texte de la charte, page ${p.page}`} lang="fr">{p.texte}</div>
                    : <p>{PHRASE_PAGE_SANS_TEXTE}</p>}
                </div>
              ))}
          </div>
        )}
      </details>
    </>
  );
}
