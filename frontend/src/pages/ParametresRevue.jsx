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
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { formaterDate, formaterDateHeure } from "../format.js";
import { avertissementChangement, badgeEtat, libellePeriode, texteEcheance } from "../revuePeriode.js";

const choixStyle = (sel) => ({
  display: "flex", flexDirection: "row", alignItems: "center", gap: 6, border: "1px solid var(--line)", borderRadius: 8,
  padding: "8px 12px", cursor: "pointer", fontWeight: sel ? 600 : 400, background: sel ? "var(--surface-2)" : "transparent",
});

function Badge({ etat }) {
  const b = badgeEtat(etat.etat, etat.jours_restants);
  return <span className={b.classe}>{b.texte}</span>;
}

// Parametrage > Revue des acces (#238) : periode de la revue periodique des droits d'acces, avec confirmation avant / apres et historique.
export default function ParametresRevue({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [choix, setChoix] = useState(null);
  const charger = () => api.get("/parametres/revue-acces")
    .then((d) => { setData(d); setChoix(d.situation.periode_mois); })
    .catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); }, []);
  if (!data) return <p className="muted">Chargement...</p>;

  const s = data.situation;
  const actuelle = s.periode_mois;
  const apercu = data.apercu[String(choix)];
  const derniere = s.derniere_complete ? `Derniere revue complete cloturee le ${formaterDate(String(s.derniere_complete.cloture_le).slice(0, 10))}` : "Aucune revue complete cloturee";

  const enregistrer = async () => {
    const saisie = { reference: "" };
    const avant = data.apercu[String(actuelle)];
    const apres = data.apercu[String(choix)];
    const alerte = avertissementChangement(actuelle, choix, avant, apres);
    const ok = await confirm({
      title: `${choix < actuelle ? "Raccourcir" : "Allonger"} la periode de revue : ${libellePeriode(actuelle)} -> ${libellePeriode(choix)} ?`,
      message: (
        <ul className="muted" style={{ paddingLeft: 18, margin: "6px 0" }}>
          <li>L'echeance est recalculee tout de suite a partir de la derniere revue complete{s.derniere_complete ? ` (${formaterDate(String(s.derniere_complete.cloture_le).slice(0, 10))})` : ""}.</li>
          <li>Une revue en cours n'est pas modifiee : sa date limite reste la meme.</li>
          <li>Les rappels prennent la nouvelle periode des le prochain envoi.</li>
        </ul>
      ),
      details: (
        <>
          <table style={{ marginBottom: 8 }}>
            <thead><tr><th></th><th>Avant</th><th>Apres</th></tr></thead>
            <tbody>
              <tr><td>Periode</td><td>{libellePeriode(actuelle)}</td><td>{libellePeriode(choix)}</td></tr>
              <tr><td>Prochaine echeance</td><td>{texteEcheance(avant.echeance)}</td><td>{texteEcheance(apres.echeance)}</td></tr>
              <tr><td>Etat</td><td><Badge etat={avant} /></td><td><Badge etat={apres} /></td></tr>
            </tbody>
          </table>
          {alerte && <p className={alerte.niveau === "err" ? "err" : "warn"}>{alerte.texte}</p>}
          <label>
            <span>Reference de la decision SMSI (facultatif, {data.reference_max} caracteres au plus)</span>
            <input maxLength={data.reference_max} placeholder="ex. PSSI v4, section 5.18" autoComplete="off" onChange={(e) => { saisie.reference = e.target.value; }} />
            <span className="muted">Ne pas indiquer de nom de personne. Cette reference est conservee dans le journal d'audit.</span>
          </label>
        </>
      ),
      confirmLabel: "Confirmer le changement",
      danger: alerte?.niveau === "err",
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      const d = await api.put("/parametres/revue-acces", { periode_mois: choix, periode_actuelle: actuelle, reference: saisie.reference.trim() || null });
      setData(d); setChoix(d.situation.periode_mois);
      setMsg(`Periode de revue enregistree : ${libellePeriode(d.situation.periode_mois)}. Prochaine echeance : ${texteEcheance(d.situation.echeance)}.`);
    } catch (e) {
      // 409 : un autre compte a change la valeur entre-temps ; on recharge la valeur a jour.
      setErr(errorText(e));
      charger();
    }
  };

  return (
    <>
      <div className="card">
        <h3>Periode de revue des droits d'acces</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Intervalle maximal entre deux revues completes des droits d'acces (ISO 27001, A.5.18), a fixer selon votre SMSI.
          L'echeance se calcule a partir de la cloture de la derniere revue complete (toutes entites, toutes les applications a periode globale), en mois calendaires.
          Une revue partielle ne la repousse pas. Une application peut avoir sa propre periode, plus courte ou plus longue (catalogue des applications,
          page Acces applicatifs) : elle sort alors du cycle global. Reserve au role informatique ; chaque modification est tracee dans le journal d'audit.
        </p>
        <div className="row" role="radiogroup" aria-label="Periode de revue" style={{ margin: "8px 0 12px" }}>
          {data.periodes.map((p) => (
            <label key={p} style={choixStyle(p === choix)}>
              <input type="radio" name="periode-revue" style={{ width: "auto" }} checked={p === choix} onChange={() => setChoix(p)} />
              {libellePeriode(p)}{p === s.periode_defaut ? " - par defaut" : ""}
            </label>
          ))}
        </div>
        <p className="muted">
          {derniere} : avec {libellePeriode(choix)}, prochaine echeance {apercu.echeance ? `le ${formaterDate(apercu.echeance)}` : "des maintenant"} <Badge etat={apercu} />
        </p>
        <div className="row" style={{ marginTop: 10 }}>
          <button disabled={choix === actuelle} onClick={enregistrer}>Enregistrer</button>
          <span className="muted">Valeur actuelle : <strong>{libellePeriode(actuelle)}</strong>.</span>
        </div>
      </div>
      <div className="card">
        <h3>Historique des modifications</h3>
        <p className="muted" style={{ marginTop: 0 }}>Extrait du journal d'audit (5 dernieres modifications de ce reglage). Le journal complet est dans Administration, Journal d'audit.</p>
        {data.historique.length === 0 ? <p className="muted">Aucune modification : la periode par defaut s'applique.</p> : (
          <table>
            <thead><tr><th>Date</th><th>Compte</th><th>Ancienne valeur</th><th>Nouvelle valeur</th><th>Reference SMSI</th></tr></thead>
            <tbody>{data.historique.map((h, i) => (
              <tr key={i}>
                <td>{formaterDateHeure(h.le)}</td><td>{h.compte}</td>
                <td>{h.ancienne ? libellePeriode(h.ancienne) : "-"}</td><td>{h.nouvelle ? libellePeriode(h.nouvelle) : "-"}</td><td>{h.reference || "-"}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </>
  );
}
