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
import { Link } from "react-router-dom";
import { api, downloadFile, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import ConfirmButton from "../components/ConfirmButton.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { formaterDate } from "../format.js";
import {
  applicationsDues, badgeEtat, badgeEtatApplication, libellePeriode, messageEncadre, texteEcheance,
} from "../revuePeriode.js";

const row = { display: "flex", flexDirection: "row", alignItems: "center", gap: 8 };
const DEC = { a_traiter: "À traiter", maintenu: "Maintenu", a_retirer: "À retirer" };
const BADGE = { a_traiter: "badge", maintenu: "badge ok", a_retirer: "badge bad" };
const fmt = (d) => String(d || "").replace("T", " ").slice(0, 16);

// Revue periodique des droits d'acces (ISO 27001 A.5.18) : anomalies, rapport "qui a acces a quoi", campagnes de validation, retraits.
export default function Revues() {
  const { user } = useAuth();
  const it = user.role === "informatique";
  const [tab, setTab] = useState("anomalies");
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const go = (t) => { setTab(t); setErr(null); setMsg(null); };
  const tabs = [["anomalies", "Anomalies"], ["acces", "Qui a accès à quoi"], ["revues", "Revues"], ...(it ? [["retraits", "Retraits à confirmer"]] : [])];
  return (
    <div>
      <h1>Revue des accès</h1>
      <p className="muted">
        Contrôle périodique des droits d'accès aux applications (ISO 27001, A.5.18) : repérer les accès qui ne devraient plus exister, faire valider
        chaque accès par les RH de l'entité, puis conserver un rapport scellé de la revue.
      </p>
      <div className="row" style={{ marginBottom: 14 }}>
        {tabs.map(([k, label]) => <button key={k} className={tab === k ? "" : "ghost"} onClick={() => go(k)}>{label}</button>)}
      </div>
      <Feedback err={err} msg={msg} />
      {tab === "anomalies" && <Anomalies setErr={setErr} />}
      {tab === "acces" && <AccesRapport setErr={setErr} />}
      {tab === "revues" && <Campagnes it={it} setErr={setErr} setMsg={setMsg} />}
      {tab === "retraits" && it && <Retraits setErr={setErr} setMsg={setMsg} />}
    </div>
  );
}

function Anomalies({ setErr }) {
  const [data, setData] = useState(null);
  useEffect(() => { api.get("/revues/anomalies").then(setData).catch((e) => setErr(errorText(e))); }, []);
  if (!data) return <p className="muted">Chargement...</p>;
  return (
    <div className="card">
      <h2>Accès à vérifier ({data.count})</h2>
      <p className="muted">Accès actifs d'un salarié sorti ou dont la date de sortie est dépassée, ou vers une application désactivée. Sur votre périmètre.</p>
      {data.count === 0 ? <p className="muted">Aucune anomalie.</p> : (
        <table>
          <thead><tr><th>Matricule</th><th>Salarié</th><th>Entité</th><th>Application</th><th>Anomalie</th></tr></thead>
          <tbody>{data.anomalies.map((a) => (
            <tr key={a.acces_id}><td>{a.matricule || "-"}</td><td>{a.salarie}</td><td>{a.entite || "-"}</td><td>{a.application}</td><td><span className="badge bad">{a.anomalie}</span></td></tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}

function AccesRapport({ setErr }) {
  const [rows, setRows] = useState(null);
  const [ents, setEnts] = useState([]);
  const [apps, setApps] = useState([]);
  const [entite, setEntite] = useState("");
  const [appli, setAppli] = useState("");
  const q = () => { const p = new URLSearchParams(); if (entite) p.set("entite_id", entite); if (appli) p.set("application_id", appli); return p; };
  useEffect(() => { Promise.all([api.get("/entites"), api.get("/applications")]).then(([e, a]) => { setEnts(e); setApps(a); }).catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { api.get("/revues/acces?" + q()).then((r) => setRows(r.rows)).catch((e) => setErr(errorText(e))); }, [entite, appli]);
  const exp = (format) => { const p = q(); p.set("format", format); downloadFile("/revues/acces?" + p, `kikan-acces.${format}`).catch((e) => setErr(errorText(e))); };
  return (
    <div className="card">
      <div className="row" style={{ marginBottom: 10 }}>
        <label style={row}>Entité
          <select style={{ width: "auto" }} value={entite} onChange={(e) => setEntite(e.target.value)}>
            <option value="">Toutes</option>{ents.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </select></label>
        <label style={row}>Application
          <select style={{ width: "auto" }} value={appli} onChange={(e) => setAppli(e.target.value)}>
            <option value="">Toutes</option>{apps.map((a) => <option key={a.id} value={a.id}>{a.nom}</option>)}
          </select></label>
        <button className="ghost" onClick={() => exp("xlsx")}>Exporter (Excel)</button>
        <button className="ghost" onClick={() => exp("csv")}>Exporter (CSV)</button>
      </div>
      {!rows ? <p className="muted">Chargement...</p> : rows.length === 0 ? <p className="muted">Aucun accès.</p> : (
        <table>
          <thead><tr><th>Matricule</th><th>Salarié</th><th>Entité</th><th>Statut</th><th>Application</th><th>Accès</th><th>Précision</th><th>Anomalie</th></tr></thead>
          <tbody>{rows.slice(0, 500).map((r, i) => (
            <tr key={i}><td>{r.matricule || "-"}</td><td>{r.salarie}</td><td>{r.entite || "-"}</td><td>{r.statut_salarie}</td><td>{r.application}</td>
              <td><span className={r.acces === "oui" ? "badge ok" : "badge"}>{r.acces}</span></td><td>{r.note || "-"}</td><td>{r.anomalie ? <span className="badge bad">{r.anomalie}</span> : "-"}</td></tr>
          ))}</tbody>
        </table>
      )}
      {rows && rows.length > 500 && <p className="muted">{rows.length} accès : les 500 premiers sont affichés, l'export contient tout.</p>}
    </div>
  );
}

function Campagnes({ it, setErr, setMsg }) {
  const [list, setList] = useState([]);
  const [sel, setSel] = useState(null);
  const [periodique, setPeriodique] = useState(null);
  const [preselection, setPreselection] = useState(null);
  const load = () => Promise.all([api.get("/revues"), api.get("/revues/periodique")])
    .then(([l, p]) => { setList(l); setPeriodique(p); }).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  if (sel) return <Detail id={sel} it={it} back={() => { setSel(null); load(); }} setErr={setErr} setMsg={setMsg} />;
  const enCours = periodique?.revue_en_cours;
  return (
    <div>
      {periodique && <RevuePeriodique situation={periodique} it={it} />}
      {periodique && periodique.applications.length > 0 && (
        <EcheancesApplications applications={periodique.applications} peutPreselectionner={it && !enCours} onPreselection={(ids) => {
          setPreselection({ ids });
          setTimeout(() => document.getElementById("lancer-revue")?.scrollIntoView({ behavior: "smooth" }), 0);
        }} />
      )}
      {it && periodique && !enCours && (
        <Lancer dateProposee={periodique.date_limite_proposee} preselection={preselection}
          onDone={(id) => { setMsg("Revue lancée."); setPreselection(null); load(); setSel(id); }} setErr={setErr} />
      )}
      <div className="card">
        <h2>Revues</h2>
        {list.length === 0 ? <p className="muted">Aucune revue pour le moment.</p> : (
          <table>
            <thead><tr><th>Revue</th><th>État</th><th>Périmètre</th><th>Échéance</th><th>Accès</th><th>À traiter</th><th>Maintenus</th><th>À retirer</th><th></th></tr></thead>
            <tbody>{list.map((r) => (
              <tr key={r.id}>
                <td>{r.titre}<div className="muted">lancée le {fmt(r.cree_le)} par {r.cree_par}</div></td>
                <td>{r.statut === "cloturee" ? <span className="badge ok">clôturée le {formaterDate(String(r.cloture_le).slice(0, 10))}</span> : <span className="badge">en cours</span>}</td>
                <td>{r.complete ? <span className="badge ok">Complète</span> : <><span className="badge warn">Partielle</span><div className="muted">{r.perimetre_libelle}</div></>}</td>
                <td>{formaterDate(r.echeance)}</td><td>{r.total}</td><td>{r.a_traiter}</td><td>{r.maintenu}</td><td>{r.a_retirer}</td>
                <td><button className="ghost" onClick={() => setSel(r.id)}>Ouvrir</button></td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </div>
  );
}

// Encadre "Revue periodique" (#238) : periode, derniere revue complete, prochaine echeance, etat. Des dates et des durees, tous les roles.
function RevuePeriodique({ situation: s, it }) {
  const badge = badgeEtat(s.etat, s.jours_restants);
  const message = messageEncadre(s);
  const classe = { info: "note-info", warn: "warn", err: "note-err" };
  return (
    <div className="card" aria-labelledby="revue-periodique">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 id="revue-periodique" style={{ margin: 0 }}>Revue périodique</h2>
        <span className={badge.classe}>{badge.texte}</span>
      </div>
      <dl style={{ display: "grid", gridTemplateColumns: "minmax(160px, 220px) 1fr", gap: "6px 12px", fontSize: 13, margin: "10px 0" }}>
        <dt className="muted">Période (selon le SMSI)</dt>
        <dd style={{ margin: 0 }}><strong>{libellePeriode(s.periode_mois)}</strong>{it && <> <Link to="/parametres?onglet=revue-acces">modifier dans Paramétrage</Link></>}</dd>
        <dt className="muted">Dernière revue complète</dt>
        <dd style={{ margin: 0 }}>{s.derniere_complete ? `${s.derniere_complete.titre}, clôturée le ${formaterDate(String(s.derniere_complete.cloture_le).slice(0, 10))}` : "aucune"}</dd>
        <dt className="muted">Prochaine échéance</dt>
        <dd style={{ margin: 0 }}><strong>{texteEcheance(s.echeance)}</strong></dd>
      </dl>
      {message && (
        <div className={classe[message.niveau]}>
          {message.texte}
          {it && message.lancer && <> <button type="button" onClick={() => document.getElementById("lancer-revue")?.scrollIntoView({ behavior: "smooth" })}>Lancer la revue</button></>}
        </div>
      )}
    </div>
  );
}

// Echeances par application (#238, etape 2) : applications actives a periode propre du perimetre. Des noms d'applications et des dates.
function EcheancesApplications({ applications, peutPreselectionner, onPreselection }) {
  const dues = applicationsDues(applications);
  return (
    <div className="card" aria-labelledby="echeances-applications">
      <h2 id="echeances-applications" style={{ marginTop: 0 }}>Échéances par application</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Applications qui ont une période de revue propre (catalogue des applications, page Accès applicatifs). Une application est couverte par une revue
        clôturée qui l'incluait pour toutes les entités (aucune application cochée = toutes).
      </p>
      <table>
        <thead><tr><th>Application</th><th>Période</th><th>Dernière revue la couvrant</th><th>Prochaine échéance</th><th>État</th></tr></thead>
        <tbody>{applications.map((a) => {
          const b = badgeEtatApplication(a.etat, a.jours_restants);
          return (
            <tr key={a.application_id}>
              <td>{a.nom}{!a.acces_actifs && <div className="muted">aucun accès actif</div>}</td>
              <td>{libellePeriode(a.periode_mois)}</td>
              <td>{a.derniere_revue ? `${a.derniere_revue.titre}, ${formaterDate(String(a.derniere_revue.cloture_le).slice(0, 10))}` : "aucune"}</td>
              <td>{a.echeance ? formaterDate(a.echeance) : "dès maintenant"}</td>
              <td><span className={b.classe}>{b.texte}</span></td>
            </tr>
          );
        })}</tbody>
      </table>
      {peutPreselectionner && dues.length > 0 && (
        <div className="row" style={{ marginTop: 10 }}>
          <button type="button" className="ghost" onClick={() => onPreselection(dues)}>Présélectionner les applications dues dans « Lancer une revue » ({dues.length})</button>
        </div>
      )}
    </div>
  );
}

function Lancer({ dateProposee, preselection, onDone, setErr }) {
  const [ents, setEnts] = useState([]);
  const [apps, setApps] = useState([]);
  const [titre, setTitre] = useState(`Revue des accès ${new Date().getFullYear()}`);
  const [echeance, setEcheance] = useState(dateProposee || "");
  const [entIds, setEntIds] = useState([]);
  const [appIds, setAppIds] = useState([]);
  useEffect(() => { Promise.all([api.get("/entites"), api.get("/applications")]).then(([e, a]) => { setEnts(e); setApps(a); }).catch(() => {}); }, []);
  // Preselection des applications dues : toutes les entites (sinon la revue ne couvrirait pas ces applications).
  useEffect(() => { if (preselection) { setAppIds(preselection.ids); setEntIds([]); } }, [preselection]);
  const toggle = (list, set, id) => set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const go = async (e) => {
    e.preventDefault(); setErr(null);
    try { const r = await api.post("/revues", { titre, echeance: echeance || null, entite_ids: entIds, application_ids: appIds }); onDone(r.id); }
    catch (ex) { setErr(errorText(ex)); }
  };
  return (
    <div className="card" id="lancer-revue">
      <h2>Lancer une revue</h2>
      <form onSubmit={go}>
        <div className="grid">
          <label>Titre<input value={titre} maxLength={120} onChange={(e) => setTitre(e.target.value)} /></label>
          <label>Date limite (facultatif, proposée d'après l'échéance périodique)<input type="date" value={echeance} onChange={(e) => setEcheance(e.target.value)} /></label>
        </div>
        <p className="muted">Entités concernées (aucune cochée = toutes, sous-entités comprises) :</p>
        <div className="row">{ents.map((e) => <label key={e.id} style={row}><input type="checkbox" style={{ width: "auto" }} checked={entIds.includes(e.id)} onChange={() => toggle(entIds, setEntIds, e.id)} />{e.nom}</label>)}</div>
        <p className="muted">Applications concernées (aucune cochée = toutes) :</p>
        <div className="row">{apps.map((a) => <label key={a.id} style={row}><input type="checkbox" style={{ width: "auto" }} checked={appIds.includes(a.id)} onChange={() => toggle(appIds, setAppIds, a.id)} />{a.nom}</label>)}</div>
        <p className="muted">
          Une revue <strong>complète</strong> (toutes les entités, et toutes les applications à période globale : aucune case cochée suffit) repousse l'échéance périodique.
          Une application à période propre est couverte par toute revue de <strong>toutes les entités</strong> qui l'inclut.
        </p>
        <div className="row" style={{ marginTop: 10 }}><button type="submit" disabled={!titre.trim()}>Lancer la revue</button></div>
      </form>
    </div>
  );
}

function Detail({ id, it, back, setErr, setMsg }) {
  const { user } = useAuth();
  const canDecide = canWrite(user.role, "revues");
  const [rev, setRev] = useState(null);
  const [data, setData] = useState({ total: 0, lignes: [] });
  const [filtre, setFiltre] = useState("a_traiter");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState([]);
  const [comment, setComment] = useState("");
  const load = async () => {
    // POST : le terme (nom, matricule) reste dans le corps, hors de l'adresse et des journaux d'acces.
    const corps = { limit: 500, q: q.trim(), anomalies: filtre === "anomalies", decision: filtre && filtre !== "anomalies" ? filtre : null };
    const [r, l] = await Promise.all([api.get(`/revues/${id}`), api.post(`/revues/${id}/lignes/recherche`, corps)]);
    setRev(r); setData(l); setPicked([]);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, [filtre, q]);
  const run = async (fn, ok) => { setErr(null); setMsg(null); try { const r = await fn(); if (ok) setMsg(ok(r)); await load(); } catch (e) { setErr(errorText(e)); } };
  const decide = (decision) => run(() => api.post(`/revues/${id}/decisions`, { ids: picked, decision, commentaire: comment || null }), (r) => `${r.mises_a_jour} ligne(s) mise(s) à jour.`);
  const close = () => run(() => api.post(`/revues/${id}/cloturer`, {}), (r) => `Revue clôturée : ${r.acces_retires} accès passé(s) à non, rapport scellé enregistré.`);
  const toggle = (lid) => setPicked(picked.includes(lid) ? picked.filter((x) => x !== lid) : [...picked, lid]);
  if (!rev) return <p className="muted">Chargement...</p>;
  const open = rev.statut === "en_cours";
  return (
    <div>
      <p><button className="ghost" onClick={back}>&lt; Retour aux revues</button></p>
      <div className="card">
        <h2>{rev.titre} {open ? <span className="badge">en cours</span> : <span className="badge ok">clôturée</span>}</h2>
        <p className="muted">Lancée le {fmt(rev.cree_le)} par {rev.cree_par}{rev.echeance ? `, à terminer avant le ${rev.echeance}` : ""}{rev.cloture_le ? `. Clôturée le ${fmt(rev.cloture_le)} par ${rev.cloture_par}` : ""}.</p>
        <p>{rev.total} accès dans votre périmètre : <strong>{rev.a_traiter}</strong> à traiter, {rev.maintenu} maintenu(s), {rev.a_retirer} à retirer, {rev.anomalies} anomalie(s).</p>
        <div className="row">
          {it && open && <ConfirmButton confirmLabel="Confirmer la clôture" onConfirm={close}>Clôturer la revue</ConfirmButton>}
          {it && !open && rev.rapport && <button onClick={() => downloadFile(`/revues/${id}/rapport`, `revue-acces-${id}.pdf`).catch((e) => setErr(errorText(e)))}>Télécharger le rapport scellé (PDF)</button>}
        </div>
        {it && open && <p className="muted">La clôture n'est possible que lorsque tous les accès sont décidés ; les accès "à retirer" passent alors à "non" dans Kikan et un rapport PDF scellé est enregistré.</p>}
        {rev.empreinte && <p className="muted">Empreinte du rapport (SHA-256) : {rev.empreinte}</p>}
      </div>
      <div className="card">
        <div className="row" style={{ marginBottom: 10 }}>
          <label style={row}>Afficher
            <select style={{ width: "auto" }} value={filtre} onChange={(e) => setFiltre(e.target.value)}>
              <option value="a_traiter">À traiter</option><option value="anomalies">Anomalies</option><option value="">Tous</option>
              <option value="maintenu">Maintenus</option><option value="a_retirer">À retirer</option>
            </select></label>
          <input aria-label="Rechercher dans la revue" style={{ width: 220 }} placeholder="Rechercher (nom, matricule, application)" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        {canDecide && open && (
          <div className="row" style={{ marginBottom: 10 }}>
            <input aria-label="Commentaire de la décision (facultatif)" style={{ width: 260 }} maxLength={200} placeholder="Commentaire (facultatif)" value={comment} onChange={(e) => setComment(e.target.value)} />
            <button disabled={!picked.length} onClick={() => decide("maintenu")}>Maintenir ({picked.length})</button>
            <button className="danger" disabled={!picked.length} onClick={() => decide("a_retirer")}>À retirer ({picked.length})</button>
            <button className="ghost" disabled={!picked.length} onClick={() => decide("a_traiter")}>Remettre à traiter</button>
            <button className="ghost" onClick={() => setPicked(picked.length === data.lignes.length ? [] : data.lignes.map((l) => l.id))}>Tout cocher / décocher</button>
          </div>
        )}
        {data.lignes.length === 0 ? <p className="muted">Aucune ligne pour ce filtre.</p> : (
          <table>
            <thead><tr>{canDecide && open && <th></th>}<th>Matricule</th><th>Salarié</th><th>Application</th><th>Précision</th><th>Anomalie</th><th>Décision</th><th>Par</th><th>Commentaire</th></tr></thead>
            <tbody>{data.lignes.map((l) => (
              <tr key={l.id}>
                {canDecide && open && <td><input aria-label={`Sélectionner ${l.salarie || l.matricule || l.id} - ${l.application}`} type="checkbox" style={{ width: "auto" }} checked={picked.includes(l.id)} onChange={() => toggle(l.id)} /></td>}
                <td>{l.matricule || "-"}</td><td>{l.salarie || "-"}</td><td>{l.application}</td><td>{l.note || "-"}</td>
                <td>{l.anomalie ? <span className="badge bad">{l.anomalie}</span> : "-"}</td>
                <td><span className={BADGE[l.decision]}>{DEC[l.decision]}</span></td><td>{l.decide_par || "-"}</td><td>{l.commentaire || "-"}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
        {data.total > data.lignes.length && <p className="muted">{data.total} lignes : les {data.lignes.length} premières sont affichées, affinez le filtre.</p>}
      </div>
    </div>
  );
}

function Retraits({ setErr, setMsg }) {
  const [rows, setRows] = useState([]);
  const [picked, setPicked] = useState([]);
  const load = () => api.get("/revues/retraits").then((r) => { setRows(r); setPicked([]); }).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  const toggle = (id) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);
  const confirm = async () => {
    setErr(null); setMsg(null);
    try { const r = await api.post("/revues/retraits/confirmer", { ids: picked }); setMsg(`${r.confirmes} retrait(s) confirmé(s).`); load(); } catch (e) { setErr(errorText(e)); }
  };
  return (
    <div className="card">
      <h2>Retraits à effectuer dans les applications ({rows.length})</h2>
      <p className="muted">Kikan est un registre : ces accès sont passés à "non" ici, mais le droit doit encore être retiré dans l'application concernée. Confirmez une fois l'action faite.</p>
      {rows.length === 0 ? <p className="muted">Aucun retrait en attente.</p> : (
        <>
          <div className="row" style={{ marginBottom: 10 }}>
            <button disabled={!picked.length} onClick={confirm}>Retiré dans le système ({picked.length})</button>
            <button className="ghost" onClick={() => setPicked(picked.length === rows.length ? [] : rows.map((r) => r.id))}>Tout cocher / décocher</button>
          </div>
          <table>
            <thead><tr><th></th><th>Matricule</th><th>Salarié</th><th>Application</th><th>Revue</th><th>Commentaire</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id}><td><input aria-label={`Sélectionner ${r.salarie || r.matricule || r.id} - ${r.application}`} type="checkbox" style={{ width: "auto" }} checked={picked.includes(r.id)} onChange={() => toggle(r.id)} /></td>
                <td>{r.matricule || "-"}</td><td>{r.salarie || "-"}</td><td>{r.application}</td><td>{r.revue}<div className="muted">clôturée le {fmt(r.cloture_le)}</div></td><td>{r.commentaire || "-"}</td></tr>
            ))}</tbody>
          </table>
        </>
      )}
    </div>
  );
}
