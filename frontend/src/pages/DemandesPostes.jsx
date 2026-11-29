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
import { api, errorText } from "../api.js";
import { formaterDate } from "../format.js";
import {
  AVERTISSEMENT_MOTIF, MAX_CODE, MAX_LIBELLE, MAX_MOTIF, STATUTS_DEMANDE, codeValide, compteurMotif, lireAlias, proposerCode,
} from "../postes.js";

// Parametrage > Postes : demandes d'ajout (lot 0b-2). Accepter cree le poste (libelle corrigeable, code propose, alias) ;
// refuser accepte un commentaire visible du demandeur. Sa propre demande ne se traite pas (regle appliquee par le serveur).
export default function DemandesPostes({ setErr, setMsg, onPosteCree }) {
  const [demandes, setDemandes] = useState(null);
  const [action, setAction] = useState(null);   // { id, type: "accepter" | "refuser", libelle, code, codeSaisi, alias, commentaire }

  const charger = () => api.get("/parametres/postes/demandes").then(setDemandes).catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); }, []);

  const ouvrir = (d, type) => setAction({ id: d.id, type, libelle: d.libelle_propose, code: "", codeSaisi: false, alias: "", commentaire: "" });
  const code = action && (action.codeSaisi ? action.code : proposerCode(action.libelle));

  const valider = async (d) => {
    setErr(null); setMsg(null);
    try {
      if (action.type === "accepter") {
        if (!codeValide(code)) { setErr("Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus."); return; }
        const r = await api.post(`/parametres/postes/demandes/${d.id}/accepter`, {
          libelle: action.libelle, code, alias: lireAlias(action.alias), commentaire: action.commentaire || null,
        });
        setMsg(`Demande acceptée : poste ${r.code_poste} créé. Le demandeur est prévenu.`);
        onPosteCree();
      } else {
        await api.post(`/parametres/postes/demandes/${d.id}/refuser`, { commentaire: action.commentaire || null });
        setMsg(`Demande refusée : ${d.libelle_propose}. Le demandeur est prévenu.`);
      }
      setAction(null);
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  if (!demandes) return null;
  const { en_attente: attente, traitees } = demandes;
  const miennes = attente.filter((d) => d.la_mienne).length;

  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>Demandes d'ajout <span className="badge">{attente.length} en attente</span></h2>
      {miennes > 0 && <p className="muted">dont {miennes} de vous (un autre compte informatique doit la traiter)</p>}
      <p className="muted">
        Une demande n'ajoute rien tant qu'elle n'est pas acceptée. Accepter crée le poste (actif). On ne traite pas sa propre demande.
        Les demandes traitées sont effacées 12 mois après leur traitement.
      </p>
      {attente.length === 0 ? <p className="muted">Aucune demande en attente.</p> : (
        <table>
          <thead><tr><th>Reçue le</th><th>Libellé proposé</th><th>Motif</th><th>Demandée par</th><th>Statut</th><th></th></tr></thead>
          <tbody>
            {attente.map((d) => (
              <tr key={d.id}>
                <td>{formaterDate(d.cree_le)}</td>
                <td>{d.libelle_propose}</td>
                <td>{d.motif || "-"}</td>
                <td>{d.la_mienne ? `vous (${d.demande_par})` : d.demande_par}</td>
                <td><span className="badge">{STATUTS_DEMANDE[d.statut]}</span></td>
                <td>
                  {d.la_mienne ? (
                    <span className="muted">Votre demande : un autre compte informatique doit la traiter.</span>
                  ) : action && action.id === d.id ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: 6, minWidth: "min(100%, 280px)" }}>
                      {action.type === "accepter" && (
                        <>
                          <label>Libellé<input value={action.libelle} maxLength={MAX_LIBELLE}
                                                onChange={(e) => setAction({ ...action, libelle: e.target.value })} /></label>
                          <label>Code<input value={code} maxLength={MAX_CODE}
                                             onChange={(e) => setAction({ ...action, code: e.target.value.toUpperCase(), codeSaisi: true })} /></label>
                          <label>Alias (séparés par des virgules)<input value={action.alias}
                                             onChange={(e) => setAction({ ...action, alias: e.target.value })} /></label>
                        </>
                      )}
                      <label>Commentaire (facultatif, visible du demandeur)
                        <textarea rows={2} maxLength={MAX_MOTIF} value={action.commentaire}
                                  onChange={(e) => setAction({ ...action, commentaire: e.target.value })} />
                        <span className="muted">{compteurMotif(action.commentaire)}</span>
                      </label>
                      <span className="muted">{AVERTISSEMENT_MOTIF}</span>
                      <div className="row">
                        <button onClick={() => valider(d)}>{action.type === "accepter" ? "Créer le poste" : "Refuser la demande"}</button>
                        <button className="ghost" onClick={() => setAction(null)}>Annuler</button>
                      </div>
                    </div>
                  ) : (
                    <div className="row">
                      <button className="ghost" onClick={() => ouvrir(d, "accepter")}>Accepter...</button>
                      <button className="ghost" onClick={() => ouvrir(d, "refuser")}>Refuser...</button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <h3>Traitées (12 derniers mois)</h3>
      {traitees.length === 0 ? <p className="muted">Aucune demande traitée.</p> : (
        <table>
          <thead><tr><th>Reçue le</th><th>Libellé proposé</th><th>Demandée par</th><th>Statut</th><th>Traitée par</th><th>Le</th><th>Commentaire</th></tr></thead>
          <tbody>
            {traitees.map((d) => (
              <tr key={d.id}>
                <td>{formaterDate(d.cree_le)}</td>
                <td>{d.libelle_propose}</td>
                <td>{d.demande_par}</td>
                <td><span className="badge">{STATUTS_DEMANDE[d.statut]}</span></td>
                <td>{d.traite_par || "-"}</td>
                <td>{formaterDate(d.traite_le)}</td>
                <td>{[d.code_poste && `Créé : ${d.code_poste}`, d.commentaire].filter(Boolean).join(" - ") || "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
