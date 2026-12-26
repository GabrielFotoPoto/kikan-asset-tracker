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
  ALERTE_SECONDES, DUREE_CONFIRMATION_MIN, DUREE_DELEGATION_MIN, compteARebours, heure, libelleOuvrir, listeADiminue, secondesRestantes,
} from "../confirmations.js";
import { t } from "../i18n.js";

const RELECTURE_MS = 15000;

// Liste personnelle "A valider" (lot 0c-2) : seulement les demandes dont vous etes le delegant, en attente. Minimisation :
// operation, entite, assistant, heures ; jamais de nom ni de champ du salarie (le detail ne s'affiche que sur la carte).
export default function AValider() {
  const { recharger } = useCompteurs();
  const [lignes, setLignes] = useState(null);
  const [durees, setDurees] = useState({
    confirmation_validite_min: DUREE_CONFIRMATION_MIN,
    delegation_duree_max_min: DUREE_DELEGATION_MIN,
  });
  const [maintenant, setMaintenant] = useState(Date.now());
  const [err, setErr] = useState(null);
  const dureeConfirmationMin = durees.confirmation_validite_min ?? DUREE_CONFIRMATION_MIN;
  const dureeDelegationMin = durees.delegation_duree_max_min ?? DUREE_DELEGATION_MIN;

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
    api.get("/confirmations/durees")
      .then((d) => { if (vivant.current && d) setDurees(d); })
      .catch(() => {});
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
      <h1>{t("parcours.avalider.titre")}</h1>
      <Feedback err={err} />
      <DelegationAssistant enAttente={visibles.length} dureeDelegationMin={dureeDelegationMin} surChangement={surChangementDelegation} />
      <h2 id="demandes-a-valider">{t("parcours.avalider.sous_titre")}</h2>
      <p className="muted">
        {t("parcours.avalider.intro", { minutes: dureeConfirmationMin })}
      </p>
      <div className="card">
        {lignes === null ? <Loading label={t("parcours.avalider.chargement")} />
          : visibles.length === 0 ? (
            <Empty title={t("parcours.avalider.vide_titre")} hint={t("parcours.avalider.vide_aide")} />
          ) : (
            <>
              <div className="k-defile" tabIndex={0} role="region" aria-label={t("parcours.avalider.aria_liste")}>
                <table>
                  <caption className="visually-hidden">{t("parcours.avalider.aria_liste")}</caption>
                  <thead>
                    <tr>
                      <th scope="col">{t("parcours.avalider.colonne.operation")}</th>
                      <th scope="col">{t("parcours.avalider.colonne.entite")}</th>
                      <th scope="col">{t("parcours.avalider.colonne.propose_par")}</th>
                      <th scope="col">{t("parcours.avalider.colonne.preparee_a")}</th>
                      <th scope="col">{t("parcours.avalider.colonne.expire_dans")}</th>
                      <th scope="col"><span className="visually-hidden">{t("parcours.avalider.colonne.action")}</span></th>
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
                        <td><span className={imminent ? "compte-rebours alerte" : "compte-rebours"}>{compteARebours(restantes)}{imminent ? t("parcours.avalider.imminent") : ""}</span></td>
                        <td><Link className="lien-texte" to={`/confirmations/${l.id}`} aria-label={libelleOuvrir(l)}>{t("parcours.avalider.ouvrir")}</Link></td>
                      </tr>
                    );
                  })}</tbody>
                </table>
              </div>
              <p className="muted note-petite">{t("parcours.avalider.note_minimisation")}</p>
            </>
          )}
      </div>
    </div>
  );
}
