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

import { useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { MAX_EXEMPLAIRES, ajusterLignes, corpsDuplication, ligneSuivante, nombreExemplaires, refusParLigne } from "../dupliquer.js";
import { t, tn } from "../i18n.js";
import { identifiantMateriel } from "../parc.js";
import Bouton from "./charte/Bouton.jsx";
import Champ from "./charte/Champ.jsx";
import Feuille from "./charte/Feuille.jsx";

const COLONNES = ["numero_serie", "identifiant_interne"];

// Feuille « Dupliquer » d'un materiel (issue #554, maquette validee) : 1 a 50 exemplaires, un numero de serie ou un id interne
// par ligne, tout ou rien (le serveur refuse tout tant qu'une ligne est invalide et motive chaque ligne). Douchette : Entree
// passe a la ligne suivante et ne cree rien sur la derniere. onCrees recoit les identifiants des materiels crees.
export default function DupliquerMateriel({ modele, onFermer, onCrees }) {
  return (
    <Feuille ouverte={Boolean(modele)} onFermer={onFermer}
             titre={modele ? t("materiel.dupliquer.titre", { id: identifiantMateriel(modele) }) : ""}>
      {modele && <FormulaireDuplication modele={modele} onFermer={onFermer} onCrees={onCrees} />}
    </Feuille>
  );
}

function FormulaireDuplication({ modele, onFermer, onCrees }) {
  const [saisieN, setSaisieN] = useState("1");
  const [lignes, setLignes] = useState(() => ajusterLignes([], 1));
  const [copierNotes, setCopierNotes] = useState(false);
  const [refus, setRefus] = useState(null);       // { detail, parLigne } : refus du serveur, par ligne
  const [erreur, setErreur] = useState(null);     // autre erreur (droit, modele disparu, valeur prise a l'instant)
  const champs = useRef({});
  const enCours = useRef(false);   // le bouton reste actif pendant l'envoi (focus conserve) : la reference bloque le double clic
  const id = identifiantMateriel(modele);

  const changerNombre = (valeur) => {
    setSaisieN(valeur);
    const n = nombreExemplaires(valeur);
    if (n !== null) setLignes((cur) => ajusterLignes(cur, n));
  };
  const changerLigne = (rang, colonne, valeur) => {
    setLignes((cur) => cur.map((l, i) => (i === rang ? { ...l, [colonne]: valeur } : l)));
    // La correction d'une valeur efface son erreur : le serveur la rejugera a l'envoi.
    setRefus((cur) => {
      if (!cur?.parLigne[rang + 1]?.[colonne]) return cur;
      const parLigne = { ...cur.parLigne, [rang + 1]: { ...cur.parLigne[rang + 1], [colonne]: undefined } };
      return { ...cur, parLigne };
    });
  };
  const surEntree = (e, rang, colonne) => {
    if (e.key !== "Enter" || e.ctrlKey || e.metaKey || e.nativeEvent.isComposing) return;   // Ctrl Entree valide la feuille (App)
    e.preventDefault();
    const suivante = ligneSuivante(rang, lignes.length);
    if (suivante !== null) champs.current[`${suivante}-${colonne}`]?.focus();
  };
  const surEntreeNombre = (e) => {
    if (e.key !== "Enter" || e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    champs.current["0-numero_serie"]?.focus();
  };

  const soumettre = async (e) => {
    e.preventDefault();
    if (enCours.current) return;
    enCours.current = true;
    setRefus(null); setErreur(null);
    try {
      const r = await api.post(`/assets/${modele.id}/duplication`, corpsDuplication(lignes, copierNotes));
      onCrees(r.crees.map((c) => c.id));
    } catch (ex) {
      const parLigne = refusParLigne(ex);
      setRefus(parLigne);
      if (!parLigne) setErreur(errorText(ex));
      else {
        const premiere = Math.min(...Object.keys(parLigne.parLigne).map(Number));
        const colonne = parLigne.parLigne[premiere].numero_serie ? "numero_serie" : "identifiant_interne";
        requestAnimationFrame(() => champs.current[`${premiere - 1}-${colonne}`]?.focus());
      }
    } finally { enCours.current = false; }
  };

  const nbLignesRefusees = refus ? Object.values(refus.parLigne).filter((l) => COLONNES.some((c) => l[c])).length : 0;
  return (
    <form className="k-formulaire" onSubmit={soumettre}>
      <Champ libelle={t("materiel.dupliquer.nombre.libelle")} type="number" min={1} max={MAX_EXEMPLAIRES} inputMode="numeric"
             value={saisieN} onChange={(e) => changerNombre(e.target.value)} onKeyDown={surEntreeNombre}
             onBlur={() => setSaisieN(String(lignes.length))}
             aide={t("materiel.dupliquer.nombre.aide", { max: MAX_EXEMPLAIRES })} />
      <div className="note-info" role="note">
        <p><strong>{t("materiel.dupliquer.copie.titre", { id })}</strong><br />{t("materiel.dupliquer.copie.contenu")}</p>
        <p><strong>{t("materiel.dupliquer.non_copie.titre")}</strong><br />{t("materiel.dupliquer.non_copie.contenu")}</p>
      </div>
      <div className="k-champ">
        <label className="k-case">
          <input type="checkbox" checked={copierNotes} onChange={(e) => setCopierNotes(e.target.checked)} aria-describedby="dupliquer-notes-aide" />
          {t("materiel.dupliquer.notes.libelle")}
        </label>
        <span id="dupliquer-notes-aide" className="k-aide">{t("materiel.dupliquer.notes.aide")}</span>
      </div>
      <div className="k-defile">
        <table className="k-tableau">
          <caption className="k-aide">{t("materiel.dupliquer.tableau.legende")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("materiel.dupliquer.colonne.rang")}</th>
              <th scope="col">{t("materiel.dupliquer.colonne.serie")}</th>
              <th scope="col">{t("materiel.dupliquer.colonne.interne")}</th>
            </tr>
          </thead>
          <tbody>
            {lignes.map((ligne, rang) => (
              <tr key={rang}>
                <td>{rang + 1}</td>
                {COLONNES.map((colonne) => {
                  const message = refus?.parLigne[rang + 1]?.[colonne];
                  const idErreur = `dupliquer-${rang}-${colonne}-erreur`;
                  return (
                    <td key={colonne}>
                      <input className="k-saisie" autoComplete="off" spellCheck={false} ref={(el) => { champs.current[`${rang}-${colonne}`] = el; }} value={ligne[colonne]}
                             aria-label={t(colonne === "numero_serie" ? "materiel.dupliquer.champ.serie" : "materiel.dupliquer.champ.interne", { n: rang + 1 })}
                             aria-invalid={message ? true : undefined} aria-describedby={message ? idErreur : undefined}
                             onChange={(e) => changerLigne(rang, colonne, e.target.value)} onKeyDown={(e) => surEntree(e, rang, colonne)} />
                      {message && <p id={idErreur} className="k-msg-erreur">{`! ${message}`}</p>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {nbLignesRefusees > 0 && (
        <p className="k-msg-erreur" role="alert">
          {`! ${tn("materiel.dupliquer.erreurs.titre", nbLignesRefusees)}. ${t("materiel.dupliquer.erreurs.corps")}`}
        </p>
      )}
      {erreur && <p className="k-msg-erreur" role="alert">{`! ${erreur}`}</p>}
      <div className="k-rangee fin">
        <Bouton onClick={onFermer}>{t("materiel.dupliquer.annuler")}</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">{tn("materiel.dupliquer.creer", lignes.length)}</Bouton>
      </div>
    </form>
  );
}
