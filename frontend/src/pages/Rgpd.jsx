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
import { canWrite, useAuth } from "../auth.jsx";
import { formaterDate } from "../format.js";
import { Feedback } from "../components/Notifications.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";

const row = { display: "flex", flexDirection: "row", alignItems: "center", gap: 8 };
const num = { width: 90 };

// Purge RGPD : duree de conservation et delai de grace (reglages), salaries a purger, quarantaine des PDF du partage, liste pour la GED.
export default function Rgpd() {
  const { user } = useAuth();
  const confirm = useConfirm();
  const writable = canWrite(user.role, "entites"); // informatique
  const [reg, setReg] = useState({
    mois: 12, delai_grace_jours: 30,
    retention_tickets_clos_mois: 24, retention_violations_mois: 60, retention_stats_tickets_mois: 60,
    retention_audit_mois: 0,
  });
  const [etat, setEtat] = useState(null);
  const [preview, setPreview] = useState(null);
  const [docs, setDocs] = useState([]);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = async () => {
    const [r, e, d] = await Promise.all([api.get("/rgpd/retention"), api.get("/rgpd/etat"), api.get("/rgpd/documents")]);
    setReg(r); setEtat(e); setDocs(d.documents);
  };
  useEffect(() => { if (writable) load().catch((e) => setErr(errorText(e))); }, [writable]);

  const run = async (fn, ok) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (ok) setMsg(ok(r)); await load(); } catch (e) { setErr(errorText(e)); }
  };

  const save = () => run(
    () => api.put("/rgpd/retention", {
      mois: Number(reg.mois),
      delai_grace_jours: Number(reg.delai_grace_jours),
      retention_tickets_clos_mois: Number(reg.retention_tickets_clos_mois ?? 24),
      retention_violations_mois: Number(reg.retention_violations_mois ?? 60),
      retention_stats_tickets_mois: Number(reg.retention_stats_tickets_mois ?? 60),
      retention_audit_mois: Number(reg.retention_audit_mois ?? 0),
    }),
    () => "Réglages enregistrés.");
  const doPurgeAudit = async () => {
    if (!preview || !preview.retention_audit_mois || !preview.audit_count) return;
    const ok = await confirm({
      title: `Purger ${preview.audit_count} entrée(s) du journal d'audit ?`,
      message: (
        <>
          Les entrées antérieures au {formaterDate(preview.audit_date_limite)} seront supprimées définitivement (la date limite est recalculée au moment de la purge).{" "}
          <strong>Action irréversible.</strong> Les PDF scellés des remises ne sont pas concernés.
        </>
      ),
      confirmLabel: "Purger le journal d'audit", danger: true, requireText: "PURGER",
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-audit", {});
      setPreview(null);
      return r;
    }, (r) => `${r.supprimees} entrée(s) du journal d'audit supprimée(s) (antérieures au ${formaterDate(r.date_limite)}).`);
  };
  const doPurgeTickets = async () => {
    if (!preview || !preview.tickets_clos_count) return;
    const ok = await confirm({
      title: `Anonymiser ${preview.tickets_clos_count} ticket(s) clos ?`,
      message: <>Les textes libres et commentaires seront effacés et les liens salariés/actifs coupés. <strong>Action irréversible.</strong></>,
      confirmLabel: "Anonymiser les tickets", danger: true,
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-tickets", { ids: preview.tickets_clos.map((t) => t.id) });
      setPreview(null);
      return r;
    }, (r) => `${r.anonymises} ticket(s) clos anonymisé(s).`);
  };
  const doPurgeStatsTickets = async () => {
    if (!preview || !preview.tickets_stats_count) return;
    const ok = await confirm({
      title: `Supprimer ${preview.tickets_stats_count} ticket(s) anonymisé(s) échu(s) ?`,
      message: <>Les lignes statistiques anonymes arrivées à échéance seront supprimées définitivement. <strong>Action irréversible.</strong></>,
      confirmLabel: "Supprimer définitivement", danger: true,
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-stats-tickets", { ids: preview.tickets_stats.map((t) => t.id) });
      setPreview(null);
      return r;
    }, (r) => `${r.supprimes} ticket(s) anonymisé(s) supprimé(s).`);
  };
  const doPreview = () => run(async () => { setPreview(await api.get("/rgpd/purge-preview")); });
  const doPurge = async () => {
    if (!preview || preview.count === 0) return;
    const ok = await confirm({
      title: `Purger ${preview.count} salarié(s) sorti(s) ?`,
      message: (
        <>
          Leurs données seront supprimées de Kikan. <strong>Cette action est irréversible.</strong>{" "}
          Les PDF du partage passent en quarantaine {reg.delai_grace_jours} jour(s) ; ceux de la GED sont à faire supprimer par l'équipe de la GED.
        </>
      ),
      details: (
        <ul className="confirm-list">
          {preview.candidats.map((c) => (
            <li key={c.id}><strong>{c.prenom} {c.nom}</strong><span className="muted">Sorti le {c.date_sortie}</span></li>
          ))}
        </ul>
      ),
      confirmLabel: "Purger définitivement", danger: true, requireText: "PURGER",
    });
    if (!ok) return;
    run(async () => { const r = await api.post("/rgpd/purge", { ids: preview.candidats.map((c) => c.id) }); setPreview(null); return r; },
      (r) => `${r.count} salarié(s) purge(s), ${r.documents} document(s) suivi(s)` + (r.en_attente ? `, ${r.en_attente} à réessayer (partage indisponible).` : "."));
  };
  const retry = () => run(() => api.post("/rgpd/purge", { ids: [] }), (r) => `${r.deplaces} document(s) rangé(s) en quarantaine, ${r.en_attente} encore en attente.`);
  const suppr = async () => {
    const ok = await confirm({
      title: "Supprimer définitivement les PDF en quarantaine ?",
      message: <>Seuls les PDF dont le délai de grâce est écoulé sont supprimés. <strong>Cette action est irréversible.</strong></>,
      confirmLabel: "Supprimer définitivement", danger: true,
    });
    if (!ok) return;
    run(() => api.post("/rgpd/quarantaine/supprimer", {}), (r) => `${r.supprimes} document(s) supprimé(s)` + (r.echecs ? `, ${r.echecs} échec(s)` : "") + ".");
  };
  const restore = (d) => run(() => api.post("/rgpd/quarantaine/restaurer", { ids: [d.id] }), () => "Document remis à son emplacement d'origine.");
  const confirmGed = async () => {
    const ids = ged.map((d) => d.id);
    const ok = await confirm({
      title: `Confirmer la suppression de ${ids.length} document(s) de la GED ?`,
      message: "Confirmez seulement si l'équipe de la GED a bien supprimé ces documents de son côté.",
      confirmLabel: "Oui, ils sont supprimés",
    });
    if (!ok) return;
    run(() => api.post("/rgpd/ged/confirmer", { ids }), (r) => `${r.confirmes} document(s) confirmé(s).`);
  };
  const copy = () => navigator.clipboard?.writeText(ged.map((d) => `${d.moteur}\t${d.reference}\t${d.echeance}`).join("\n")).then(() => setMsg("Liste copiée."));

  if (!writable) return <div><h1>Rétention RGPD</h1><p className="muted">Réservé au rôle informatique.</p></div>;

  const quarantaine = docs.filter((d) => d.statut === "quarantaine");
  const attente = docs.filter((d) => d.statut === "a_deplacer");
  const ged = docs.filter((d) => d.statut === "ged_a_supprimer");
  const echus = quarantaine.filter((d) => d.echu).length;

  return (
    <div>
      <h1>Rétention RGPD</h1>
      <p className="muted">
        Un salarié sorti est conservé jusqu'à sa date de sortie + la durée de conservation. La purge supprime ses données de Kikan ; ses PDF scellés
        vont dans le dossier A_PURGER du partage (quarantaine) puis sont supprimés après le délai de grâce. SharePoint et DocuWare : Kikan liste les
        documents, l'équipe de la GED les supprime.
      </p>
      <Feedback err={err} msg={msg} />

      <div className="card">
        <h2>Réglages</h2>
        <div className="row">
          <label style={row}>Conservation après sortie
            <input type="number" min="0" max="240" value={reg.mois} onChange={(e) => setReg({ ...reg, mois: e.target.value })} style={num} /> mois</label>
          <label style={row}>Délai de grâce avant suppression des PDF
            <input type="number" min="0" max="365" value={reg.delai_grace_jours} onChange={(e) => setReg({ ...reg, delai_grace_jours: e.target.value })} style={num} /> jours</label>
          <label style={row}>Conservation des tickets clos
            <input type="number" min="0" max="120" value={reg.retention_tickets_clos_mois ?? 24} onChange={(e) => setReg({ ...reg, retention_tickets_clos_mois: e.target.value })} style={num} /> mois</label>
          <label style={row}>Dossiers violation de données (DPO)
            <input type="number" min="12" max="120" value={reg.retention_violations_mois ?? 60} onChange={(e) => setReg({ ...reg, retention_violations_mois: e.target.value })} style={num} /> mois</label>
          <label style={row}>Statistiques anonymes (tickets)
            <input type="number" min="12" max="120" value={reg.retention_stats_tickets_mois ?? 60} onChange={(e) => setReg({ ...reg, retention_stats_tickets_mois: e.target.value })} style={num} /> mois</label>
          <label style={row}>Conservation du journal d'audit
            <input type="number" min="0" max="120" value={reg.retention_audit_mois ?? 0} onChange={(e) => setReg({ ...reg, retention_audit_mois: e.target.value })} style={num} /> mois (0 = illimitée, sinon 6 à 120)</label>
          <button onClick={save}>Enregistrer</button>
        </div>
        <p className="muted">Modifier la durée ne supprime rien : la purge se lance uniquement par le bouton. Le délai de grâce s'applique aux PDF purgés à partir de maintenant. Le rappel par e-mail se règle dans Paramétrage, E-mails.</p>
      </div>

      {etat && (etat.candidats > 0 || echus > 0 || etat.ged_echus > 0 || etat.a_deplacer > 0 || etat.tickets_clos > 0 || etat.tickets_stats > 0 || etat.audit > 0) && (
        <div className="card">
          <h2>À traiter</h2>
          <ul>
            {etat.candidats > 0 && <li>{etat.candidats} salarié(s) à purger.</li>}
            {etat.tickets_clos > 0 && <li>{etat.tickets_clos} ticket(s) clos à anonymiser.</li>}
            {etat.tickets_stats > 0 && <li>{etat.tickets_stats} ticket(s) anonymisé(s) échu(s) à supprimer.</li>}
            {etat.audit > 0 && <li>{etat.audit} entrée(s) du journal d'audit à purger.</li>}
            {echus > 0 && <li>{echus} document(s) en quarantaine dont le délai de grâce est écoulé.</li>}
            {etat.ged_echus > 0 && <li>{etat.ged_echus} document(s) à faire supprimer par l'équipe de la GED.</li>}
            {etat.a_deplacer > 0 && <li>{etat.a_deplacer} document(s) pas encore rangés en quarantaine (partage indisponible).</li>}
          </ul>
        </div>
      )}

      <div className="card">
        <h2>1. Salariés à purger</h2>
        <div className="row" style={{ marginBottom: 12 }}>
          <button className="ghost" onClick={doPreview}>Prévisualiser</button>
          {preview && preview.count > 0 && <button className="ghost" onClick={doPurge}>Purger ({preview.count})</button>}
          {preview && preview.tickets_clos_count > 0 && <button className="ghost" onClick={doPurgeTickets}>Anonymiser tickets clos ({preview.tickets_clos_count})</button>}
          {preview && preview.tickets_stats_count > 0 && <button className="ghost" onClick={doPurgeStatsTickets}>Supprimer stats tickets échues ({preview.tickets_stats_count})</button>}
          {preview && preview.retention_audit_mois > 0 && preview.audit_count > 0 && <button className="ghost" onClick={doPurgeAudit}>Purger le journal d'audit ({preview.audit_count})</button>}
          {attente.length > 0 && <button className="ghost" onClick={retry}>Réessayer le rangement ({attente.length})</button>}
        </div>
        {preview && (
          preview.count === 0 ? <p className="muted">Aucun salarié à purger pour l'instant.</p> : (
            <table>
              <thead><tr><th>Matricule</th><th>Salarié</th><th>Date de sortie</th><th>Échéance de conservation</th></tr></thead>
              <tbody>
                {preview.candidats.map((c) => (
                  <tr key={c.id}><td>{c.matricule || "-"}</td><td>{c.prenom} {c.nom}</td><td>{c.date_sortie}</td><td>{c.suppression_prevue}</td></tr>
                ))}
              </tbody>
            </table>
          )
        )}
        {preview && preview.tickets_clos_count > 0 && (
          <div style={{ marginTop: 14 }}>
            <h3>Tickets clos à anonymiser ({preview.tickets_clos_count})</h3>
            <table>
              <thead><tr><th>Référence</th><th>Statut</th><th>Clôture le</th><th>Échéance</th></tr></thead>
              <tbody>
                {preview.tickets_clos.map((t) => (
                  <tr key={t.id}><td>{t.reference}</td><td>{t.statut}</td><td>{t.ferme_le || "-"}</td><td>{t.suppression_prevue || "-"}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {preview && preview.tickets_stats_count > 0 && (
          <div style={{ marginTop: 14 }}>
            <h3>Statistiques tickets anonymes échues ({preview.tickets_stats_count})</h3>
            <table>
              <thead><tr><th>Référence</th><th>Mois de création</th><th>Échéance</th></tr></thead>
              <tbody>
                {preview.tickets_stats.map((t) => (
                  <tr key={t.id}><td>{t.reference}</td><td>{t.cree_le || "-"}</td><td>{t.suppression_prevue || "-"}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {preview && (
          <div style={{ marginTop: 14 }}>
            <h3>Journal d'audit</h3>
            {preview.retention_audit_mois === 0 ? (
              <p className="muted">Conservation illimitée (0) : aucune entrée à purger.</p>
            ) : preview.audit_count === 0 ? (
              <p className="muted">Aucune entrée antérieure au {formaterDate(preview.audit_date_limite)} (conservation : {preview.retention_audit_mois} mois).</p>
            ) : (
              <p className="muted">
                {preview.audit_count} entrée(s) antérieure(s) au {formaterDate(preview.audit_date_limite)} (conservation : {preview.retention_audit_mois} mois).
              </p>
            )}
          </div>
        )}
      </div>

      <div className="card">
        <h2>2. Quarantaine du partage (dossier A_PURGER)</h2>
        {quarantaine.length === 0 ? <p className="muted">Aucun document en quarantaine.</p> : (
          <>
            <div className="row" style={{ marginBottom: 12 }}>
              <button className="ghost" disabled={echus === 0} onClick={suppr}>Supprimer définitivement les documents échus ({echus})</button>
            </div>
            <table>
              <thead><tr><th>Type</th><th>Emplacement</th><th>Suppression possible le</th><th></th></tr></thead>
              <tbody>
                {quarantaine.map((d) => (
                  <tr key={d.id}>
                    <td>{d.type_doc === "piece_jointe" ? "Pièce jointe" : "PDF scellé"}</td>
                    <td>{d.moteur}</td>
                    <td>{d.echeance} {d.echu && <span className="badge bad">échu</span>}</td>
                    <td>
                      {d.type_doc === "piece_jointe"
                        ? <span className="muted">Non restaurable</span>
                        : <button className="ghost" onClick={() => restore(d)}>Remettre à l'origine</button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>

      <div className="card">
        <h2>3. Documents à faire supprimer par l'équipe de la GED</h2>
        {ged.length === 0 ? <p className="muted">Aucun document en attente.</p> : (
          <>
            <div className="row" style={{ marginBottom: 12 }}>
              <button className="ghost" onClick={copy}>Copier la liste</button>
              <button onClick={confirmGed}>La GED a supprimé ces documents ({ged.length})</button>
            </div>
            <table>
              <thead><tr><th>GED</th><th>Référence</th><th>À supprimer avant le</th></tr></thead>
              <tbody>
                {ged.map((d) => (
                  <tr key={d.id}><td>{d.moteur}</td><td>{d.reference}</td><td>{d.echeance} {d.echu && <span className="badge bad">échu</span>}</td></tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
    </div>
  );
}
