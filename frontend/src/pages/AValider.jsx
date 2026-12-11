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

import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useCompteurs } from "../compteurs.jsx";
import DelegationAssistant from "../components/DelegationAssistant.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Empty, Loading } from "../components/State.jsx";
import {
  ALERTE_SECONDES, DUREE_CONFIRMATION_MIN, compteARebours, heure, libelleOuvrir, listeADiminue, secondesRestantes,
} from "../confirmations.js";

const RELECTURE_MS = 15000;

// Liste personnelle "A valider" (lot 0c-2) : seulement les demandes dont vous etes le delegant, en attente. Minimisation :
// operation, entite, assistant, heures ; jamais de nom ni de champ du salarie (le detail ne s'affiche que sur la carte).
export default function AValider() {
  const { recharger } = useCompteurs();
  const [lignes, setLignes] = useState(null);
  const [maintenant, setMaintenant] = useState(Date.now());
  const [err, setErr] = useState(null);

  const vivant = useRef(true);
  const lire = useCallback(() => api.get("/confirmations")
    .then((l) => { if (vivant.current) { setLignes(l); setErr(null); } })
    .catch((e) => { if (vivant.current) setErr(errorText(e)); }), []);
  // Une delegation ouverte ou terminee change la liste (demandes annulees) et le badge du menu : relecture tout de suite.
  const surChangementDelegation = useCallback(() => { lire(); recharger(true); }, [lire, recharger]);

  useEffect(() => {
    vivant.current = true;
    lire();
    recharger();
    const relecture = setInterval(lire, RELECTURE_MS);
    const horloge = setInterval(() => setMaintenant(Date.now()), 1000);
    return () => { vivant.current = false; clearInterval(relecture); clearInterval(horloge); };
  }, []);

  const visibles = (lignes || []).filter((l) => secondesRestantes(l.expire_le, maintenant) > 0);
  const nombrePrecedent = useRef(null);
  useEffect(() => {
    if (lignes === null) return;
    if (listeADiminue(nombrePrecedent.current, visibles.length)) recharger(true);
    nombrePrecedent.current = visibles.length;
  }, [lignes, visibles.length]);
  return (
    <div>
      <h1>À valider</h1>
      <Feedback err={err} />
      <DelegationAssistant enAttente={visibles.length} surChangement={surChangementDelegation} />
      <h2 id="demandes-a-valider">Demandes à valider</h2>
      <p className="muted">
        Actions proposées par un assistant qui agit pour vous et qui attendent votre décision. Seules les vôtres apparaissent ici.
        Chacune expire {DUREE_CONFIRMATION_MIN} minutes après sa préparation ; passé ce délai, demandez à l'assistant de la préparer à nouveau.
      </p>
      <div className="card">
        {lignes === null ? <Loading label="Chargement des demandes" />
          : visibles.length === 0 ? (
            <Empty title="Rien à valider" hint="Quand un assistant prépare une action pour vous, elle apparaît ici et dans la conversation." />
          ) : (
            <>
              <div className="k-defile" tabIndex={0} role="region" aria-label="Demandes à valider">
                <table>
                  <caption className="visually-hidden">Demandes à valider</caption>
                  <thead>
                    <tr>
                      <th scope="col">Opération</th>
                      <th scope="col">Entité</th>
                      <th scope="col">Proposé par</th>
                      <th scope="col">Préparée à</th>
                      <th scope="col">Expire dans</th>
                      <th scope="col"><span className="visually-hidden">Action</span></th>
                    </tr>
                  </thead>
                  <tbody>{visibles.map((l) => {
                    const restantes = secondesRestantes(l.expire_le, maintenant);
                    const imminent = restantes <= ALERTE_SECONDES;
                    return (
                      <tr key={l.id}>
                        <td>{l.libelle}<div className="muted">{l.numero}</div></td>
                        <td>{l.entite || "-"}</td>
                        <td>{l.propose_par || "-"}</td>
                        <td>{heure(l.cree_le)}</td>
                        <td><span className={imminent ? "compte-rebours alerte" : "compte-rebours"}>{compteARebours(restantes)}{imminent ? " (imminent)" : ""}</span></td>
                        <td><Link className="lien-texte" to={`/confirmations/${l.id}`} aria-label={libelleOuvrir(l)}>Ouvrir</Link></td>
                      </tr>
                    );
                  })}</tbody>
                </table>
              </div>
              <p className="muted note-petite">Pas de nom de salarié dans cette liste : le détail complet ne s'affiche qu'en ouvrant la demande.</p>
            </>
          )}
      </div>
    </div>
  );
}
