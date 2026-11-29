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
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useCompteurs } from "../compteurs.jsx";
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

  useEffect(() => {
    let vivant = true;
    const lire = () => api.get("/confirmations")
      .then((l) => { if (vivant) { setLignes(l); setErr(null); } })
      .catch((e) => { if (vivant) setErr(errorText(e)); });
    lire();
    recharger();
    const relecture = setInterval(lire, RELECTURE_MS);
    const horloge = setInterval(() => setMaintenant(Date.now()), 1000);
    return () => { vivant = false; clearInterval(relecture); clearInterval(horloge); };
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
      <h2>A valider</h2>
      <Feedback err={err} />
      <p className="muted">
        Actions proposees par un assistant qui agit pour vous et qui attendent votre decision. Seules les votres apparaissent ici.
        Chacune expire {DUREE_CONFIRMATION_MIN} minutes apres sa preparation ; passe ce delai, demandez a l'assistant de la preparer a nouveau.
      </p>
      <div className="card">
        {lignes === null ? <Loading label="Chargement des demandes" />
          : visibles.length === 0 ? (
            <Empty title="Rien a valider" hint="Quand un assistant prepare une action pour vous, elle apparait ici et dans la conversation." />
          ) : (
            <>
              <table>
                <thead><tr><th>Operation</th><th>Entite</th><th>Propose par</th><th>Preparee a</th><th>Expire dans</th><th></th></tr></thead>
                <tbody>{visibles.map((l) => {
                  const restantes = secondesRestantes(l.expire_le, maintenant);
                  return (
                    <tr key={l.id}>
                      <td>{l.libelle}<div className="muted">{l.numero}</div></td>
                      <td>{l.entite || "-"}</td>
                      <td>{l.propose_par || "-"}</td>
                      <td>{heure(l.cree_le)}</td>
                      <td><span className={restantes <= ALERTE_SECONDES ? "compte-rebours alerte" : "compte-rebours"}>{compteARebours(restantes)}</span></td>
                      <td><Link to={`/confirmations/${l.id}`} aria-label={libelleOuvrir(l)}>Ouvrir</Link></td>
                    </tr>
                  );
                })}</tbody>
              </table>
              <p className="muted" style={{ fontSize: 12 }}>Pas de nom de salarie dans cette liste : le detail complet ne s'affiche qu'en ouvrant la demande.</p>
            </>
          )}
      </div>
    </div>
  );
}
