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
import { api, errorText } from "../api.js";
import { formaterDate } from "../format.js";
import {
  AVERTISSEMENT_MOTIF, MAX_LIBELLE, MAX_MOTIF, STATUTS_DEMANDE, annulable, compteurMotif, demandeEnAttente, posteExistant,
} from "../postes.js";
import { useConfirm } from "./ConfirmDialog.jsx";

// Fenetre « Demander un nouveau poste » (lot 0b-2), ouverte depuis la fiche salarie. La demande n'ajoute rien a la liste :
// le poste apparait apres validation par l'informatique. Elle ne memorise pas le salarie concerne (minimisation).
export default function DemandePoste({ postes, onClose }) {
  const ref = useRef(null);
  const [libelle, setLibelle] = useState("");
  const [motif, setMotif] = useState("");
  const [miennes, setMiennes] = useState([]);
  const [envoyee, setEnvoyee] = useState(null);
  const [err, setErr] = useState(null);
  const confirm = useConfirm();

  const charger = () => api.get("/postes/demandes/miennes").then(setMiennes).catch(() => {});
  useEffect(() => {
    ref.current?.showModal();
    charger();
  }, []);

  const existant = posteExistant(postes, libelle);
  const doublon = !existant && demandeEnAttente(miennes, libelle);
  const blocage = existant ? `Ce poste existe déjà : ${existant.libelle} (${existant.code}).`
    : doublon ? "Une demande est déjà en attente pour ce libellé." : null;

  const envoyer = async (e) => {
    e.preventDefault();
    setErr(null);
    try {
      await api.post("/postes/demandes", { libelle, motif: motif || null });
      setEnvoyee(libelle.trim());
      setLibelle(""); setMotif("");
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const annuler = async (d) => {
    const ok = await confirm({
      title: "Annuler cette demande ?",
      message: `La demande « ${d.libelle_propose} » sera retirée : l'informatique ne la traitera pas.`,
      confirmLabel: "Oui, annuler ma demande",
      danger: true,
    });
    if (!ok) return;
    setErr(null);
    try {
      await api.post(`/postes/demandes/${d.id}/annuler`, {});
      setEnvoyee(null);
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const fermer = () => {
    ref.current?.close();
    onClose();
  };

  return (
    <dialog ref={ref} className="confirm" aria-labelledby="demande-poste-titre"
            onCancel={(e) => { if (e.target !== e.currentTarget) return; e.preventDefault(); fermer(); }}>
      <form onSubmit={envoyer}>
        <h2 id="demande-poste-titre">Demander un nouveau poste</h2>
        {envoyee && (
          <p role="status" className="ok-msg">Demande envoyée : « {envoyee} ». Elle est en attente de validation par l'informatique.</p>
        )}
        <label>Libellé proposé
          <input value={libelle} maxLength={MAX_LIBELLE} required autoFocus aria-invalid={!!blocage}
                 onChange={(e) => { setLibelle(e.target.value); setEnvoyee(null); }} />
        </label>
        {blocage && <p className="err" role="alert">{blocage}</p>}
        <label>Motif (facultatif, 200 caractères au plus)
          <textarea value={motif} maxLength={MAX_MOTIF} rows={3} aria-describedby="demande-poste-aide"
                    onChange={(e) => setMotif(e.target.value)} />
          <span className="muted" aria-live="polite">{compteurMotif(motif)}</span>
        </label>
        <p id="demande-poste-aide" className="muted">{AVERTISSEMENT_MOTIF}</p>
        <p className="muted">
          La demande n'ajoute rien à la liste : le poste apparaîtra après validation par l'informatique.
          En attendant, la fiche peut être enregistrée sans poste.
        </p>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="row">
          <button type="submit" disabled={!libelle.trim() || !!blocage}>Envoyer la demande</button>
          <button type="button" className="ghost" onClick={fermer}>Fermer</button>
        </div>
        <h3 className="sans-marge-bas">Vos demandes</h3>
        {miennes.length === 0 ? <p className="muted">Aucune demande.</p> : (
          <div className="k-defile" tabIndex={0} role="region" aria-label="Vos demandes de poste">
            <table>
              <caption className="visually-hidden">Vos demandes de poste</caption>
              <thead><tr><th scope="col">Libellé</th><th scope="col">Statut</th><th scope="col">Le</th><th scope="col">Commentaire</th><th scope="col"><span className="visually-hidden">Action</span></th></tr></thead>
              <tbody>
                {miennes.map((d) => (
                  <tr key={d.id}>
                    <td>{d.libelle_propose}</td>
                    <td><span className="badge">{STATUTS_DEMANDE[d.statut] || d.statut}</span></td>
                    <td>{formaterDate(d.traite_le || d.cree_le)}</td>
                    <td>{d.statut === "acceptee" ? `Poste ${d.code_poste}${d.commentaire ? ` - ${d.commentaire}` : ""}` : d.commentaire || "-"}</td>
                    <td>{annulable(d) && (
                      <button type="button" className="ghost" aria-label={`Annuler ma demande : ${d.libelle_propose}`} onClick={() => annuler(d)}>
                        Annuler ma demande
                      </button>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </form>
    </dialog>
  );
}
