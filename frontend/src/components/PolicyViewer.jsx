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
import { api, fetchDataUrl } from "../api.js";
import Bouton from "./charte/Bouton.jsx";
import { MessageErreur } from "./State.jsx";
import {
  MESSAGE_TRONQUE, PHRASE_AIDE, TITRE_BLOC, altPage, empreinteCourte, messagePage, messageStatut, repereTexte,
} from "../texteCharte.js";

// Affiche les pages d'une charte (images rendues par le serveur), page apres page, dans une zone defilable de hauteur bornee
// (classe k-visionneuse : aucun style en ligne). La zone est focusable pour defiler au clavier.
// Sous les pages, un bloc repliable natif donne le texte extrait du PDF (aide a la lecture, lecteurs d'ecran) : il n'est
// demande a l'API qu'a la premiere ouverture. Le texte est non fiable : rendu uniquement comme enfant React (echappe).
export default function PolicyViewer({ policyId, nbPages }) {
  const [pages, setPages] = useState([]);
  const [err, setErr] = useState(null);
  const [texte, setTexte] = useState(null);          // reponse de GET /policies/{id}/texte
  const [etatTexte, setEtatTexte] = useState("ferme"); // ferme | chargement | erreur | ok
  const courante = useRef(policyId);

  useEffect(() => {
    let stop = false;
    setPages([]);
    setErr(null);
    setTexte(null);
    setEtatTexte("ferme");
    courante.current = policyId;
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
    const id = policyId;
    setEtatTexte("chargement");
    try {
      const reponse = await api.get(`/policies/${id}/texte`);
      if (courante.current !== id) return;
      setTexte(reponse);
      setEtatTexte("ok");
    } catch {
      if (courante.current === id) setEtatTexte("erreur");  // message neutre : le detail de l'API n'est pas affiche
    }
  };

  const auBasculement = (e) => {
    if (e.currentTarget.open && etatTexte === "ferme") chargerTexte();
  };

  return (
    <>
      <div className="k-visionneuse" tabIndex={0} role="region" aria-label="Pages de la charte, défilable">
        {pages.map((src, i) => (
          <img key={i} src={src} alt={altPage(i + 1, nbPages, texte)} className="k-visionneuse-page" />
        ))}
        {pages.length < nbPages && !err && <p className="muted">Chargement des pages…</p>}
        <MessageErreur>{err}</MessageErreur>
      </div>
      <details className="k-charte-texte-bloc" key={policyId} onToggle={auBasculement}>
        <summary>{TITRE_BLOC}</summary>
        {etatTexte === "chargement" && <p role="status" className="muted">Chargement du texte…</p>}
        {etatTexte === "erreur" && (
          <div>
            <MessageErreur>Le texte de la charte n'a pas pu être chargé.</MessageErreur>
            <Bouton onClick={chargerTexte}>Réessayer</Bouton>
          </div>
        )}
        {etatTexte === "ok" && texte && <TexteCharte texte={texte} nbPages={nbPages} />}
      </details>
    </>
  );
}

function TexteCharte({ texte, nbPages }) {
  const remplacement = messageStatut(texte);
  return (
    <div lang="fr">
      <p className="muted">{PHRASE_AIDE}</p>
      {remplacement && <p>{remplacement}</p>}
      {!remplacement && texte.pages.map((p) => (
        <div key={p.page}>
          <p className="k-charte-texte-repere">{repereTexte(p.page, nbPages)}</p>
          {messagePage(p)
            ? <p className="muted">{messagePage(p)}</p>
            : <div className="k-texte-charte" tabIndex={0} role="region" aria-label={`Texte de la charte, page ${p.page}`}>{p.texte}</div>}
        </div>
      ))}
      {!remplacement && texte.tronque && <p className="muted">{MESSAGE_TRONQUE}</p>}
      {texte.sha256 && <p className="muted">Empreinte du document : {empreinteCourte(texte.sha256)}</p>}
    </div>
  );
}
