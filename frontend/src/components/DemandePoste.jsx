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
import { t } from "../i18n.js";
import { Donnee } from "../donnee.js";
import {
  MAX_LIBELLE, MAX_MOTIF, STATUTS_DEMANDE, annulable, avertissementMotif, compteurMotif, demandeEnAttente, posteExistant,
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
  const blocage = existant ? t("parcours.demande_poste.existe_deja", { libelle: existant.libelle, code: existant.code })
    : doublon ? t("parcours.demande_poste.deja_en_attente") : null;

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
      title: t("parcours.demande_poste.annuler_titre"),
      message: t("parcours.demande_poste.annuler_message", { libelle: d.libelle_propose }),
      confirmLabel: t("parcours.demande_poste.annuler_confirm"),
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
        <h2 id="demande-poste-titre">{t("parcours.demande_poste.titre")}</h2>
        {envoyee && (
          <p role="status" className="ok-msg">{t("parcours.demande_poste.envoyee", { libelle: envoyee })}</p>
        )}
        <label>{t("parcours.demande_poste.champ_libelle")}
          <input value={libelle} maxLength={MAX_LIBELLE} required autoFocus aria-invalid={!!blocage}
                 onChange={(e) => { setLibelle(e.target.value); setEnvoyee(null); }} />
        </label>
        {blocage && <p className="err" role="alert">{blocage}</p>}
        <label>{t("parcours.demande_poste.champ_motif", { max: MAX_MOTIF })}
          <textarea value={motif} maxLength={MAX_MOTIF} rows={3} aria-describedby="demande-poste-aide"
                    onChange={(e) => setMotif(e.target.value)} />
          <span className="muted" aria-live="polite">{compteurMotif(motif)}</span>
        </label>
        <p id="demande-poste-aide" className="muted">{avertissementMotif()}</p>
        <p className="muted">
          {t("parcours.demande_poste.aide")}
        </p>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="row">
          <button type="submit" disabled={!libelle.trim() || !!blocage}>{t("parcours.demande_poste.envoyer")}</button>
          <button type="button" className="ghost" onClick={fermer}>{t("parcours.demande_poste.fermer")}</button>
        </div>
        <h3 className="sans-marge-bas">{t("parcours.demande_poste.vos_demandes")}</h3>
        {miennes.length === 0 ? <p className="muted">{t("parcours.demande_poste.aucune")}</p> : (
          <div className="k-defile" tabIndex={0} role="region" aria-label={t("parcours.demande_poste.aria_liste")}>
            <table>
              <caption className="visually-hidden">{t("parcours.demande_poste.aria_liste")}</caption>
              <thead><tr><th scope="col">{t("parcours.demande_poste.col_libelle")}</th><th scope="col">{t("parcours.demande_poste.col_statut")}</th><th scope="col">{t("parcours.demande_poste.col_le")}</th><th scope="col">{t("parcours.demande_poste.col_commentaire")}</th><th scope="col"><span className="visually-hidden">{t("parcours.demande_poste.col_action")}</span></th></tr></thead>
              <tbody>
                {miennes.map((d) => (
                  <tr key={d.id}>
                    <td><Donnee>{d.libelle_propose}</Donnee></td>
                    <td><span className="badge">{STATUTS_DEMANDE[d.statut] || d.statut}</span></td>
                    <td>{formaterDate(d.traite_le || d.cree_le)}</td>
                    <td>{d.statut === "acceptee"
                      ? <>{t("parcours.demande_poste.acceptee_poste", { code: d.code_poste })}{d.commentaire && <> - <Donnee>{d.commentaire}</Donnee></>}</>
                      : (d.commentaire ? <Donnee>{d.commentaire}</Donnee> : "-")}</td>
                    <td>{annulable(d) && (
                      <button type="button" className="ghost" aria-label={t("parcours.demande_poste.aria_annuler", { libelle: d.libelle_propose })} onClick={() => annuler(d)}>
                        {t("parcours.demande_poste.annuler_bouton")}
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
