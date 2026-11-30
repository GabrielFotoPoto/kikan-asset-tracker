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
import { useSearchParams } from "react-router-dom";
import { api, downloadFile } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { ErrorState, Loading } from "../components/State.jsx";
import { libelleCanalTicket } from "../format.js";

const CRITICITES = [
  ["faible", "Faible"],
  ["moyenne", "Moyenne"],
  ["haute", "Haute"],
  ["critique", "Critique"],
];

const SOUS_CAT_LABELS = {
  phishing: "Phishing / hameçonnage",
  perte_vol_materiel: "Perte ou vol de matériel",
  malware: "Malware / rançongiciel",
  acces_non_autorise: "Accès non autorisé",
  fuite_donnees: "Fuite de données",
  autre: "Autre",
};

function Bars({ items, label, value }) {
  const max = Math.max(1, ...items.map((i) => i[value]));
  return (
    <table>
      <tbody>
        {items.map((it, idx) => (
          <tr key={idx}>
            <td style={{ width: "45%" }}>{label(it)}</td>
            <td>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <div style={{ height: 14, width: `${(it[value] / max) * 100}%`, minWidth: 2, background: "var(--brand)", borderRadius: 3 }} />
                <span className="muted">{it[value]}</span>
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function fmtH(v) {
  return v === null || v === undefined ? "-" : `${v} h`;
}

function StatsTickets({ entites }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  const [natures, setNatures] = useState([]);
  const [entiteId, setEntiteId] = useState("");
  const [du, setDu] = useState("");
  const [au, setAu] = useState("");
  const [nature, setNature] = useState("");
  const [criticite, setCriticite] = useState("");

  const query = (fmt) => {
    const p = new URLSearchParams({ format: fmt });
    if (entiteId) p.set("entite_id", entiteId);
    if (du) p.set("du", du);
    if (au) p.set("au", au);
    if (nature) p.set("nature", nature);
    if (criticite) p.set("criticite", criticite);
    return `/stats/tickets?${p}`;
  };

  useEffect(() => {
    api.get("/tickets/natures").then((r) => setNatures(Array.isArray(r) ? r : [])).catch(() => {});
  }, []);

  useEffect(() => {
    setErr(null);
    api.get(query("json")).then(setData).catch((e) => setErr(e.message));
  }, [entiteId, du, au, nature, criticite]);

  const dl = async (fmt) => {
    setErr(null);
    try { await downloadFile(query(fmt), `kikan-statistiques-tickets.${fmt}`); } catch (e) { setErr(e.message); }
  };

  const resetFilters = () => {
    setEntiteId(""); setDu(""); setAu(""); setNature(""); setCriticite("");
  };

  const filtres = (
    <div className="card">
      <div className="row">
        <label>Filiale / entité (sous-entités incluses)
          <select value={entiteId} onChange={(e) => setEntiteId(e.target.value)}>
            <option value="">toutes</option>
            {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </select>
        </label>
        <label>Période : du
          <input type="date" value={du} max={au || undefined} onChange={(e) => setDu(e.target.value)} />
        </label>
        <label>au
          <input type="date" value={au} min={du || undefined} onChange={(e) => setAu(e.target.value)} />
        </label>
        <label>Nature
          <select value={nature} onChange={(e) => setNature(e.target.value)}>
            <option value="">toutes</option>
            {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
          </select>
        </label>
        <label>Criticité
          <select value={criticite} onChange={(e) => setCriticite(e.target.value)}>
            <option value="">toutes</option>
            {CRITICITES.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
          </select>
        </label>
        {(entiteId || du || au || nature || criticite) && (
          <button className="ghost" onClick={resetFilters}>Effacer les filtres</button>
        )}
        <button onClick={() => dl("csv")}>Exporter CSV</button>
        <button onClick={() => dl("xlsx")}>Exporter Excel</button>
      </div>
      <p className="muted">
        Indicateurs agrégés strictement sans donnée nominative (réservé au rôle informatique). Le stock ouvert décrit l'instant présent.
      </p>
    </div>
  );

  if (!data) {
    return (
      <div>
        {filtres}
        {err ? <ErrorState message={err} onRetry={() => { setErr(null); api.get(query("json")).then(setData).catch((e) => setErr(e.message)); }} /> : <Loading />}
      </div>
    );
  }

  const { activite: a, reactivite: r, fiabilite_parc: f, securite: sec } = data;
  const stockCrit = CRITICITES.map(([k, lbl]) => ({ label: lbl, count: a.stock_ouvert.par_criticite[k] || 0 }));
  const stockAnc = [
    { label: "Moins de 24 h", count: a.stock_ouvert.par_anciennete.moins_24h || 0 },
    { label: "1 à 7 jours", count: a.stock_ouvert.par_anciennete["1_7j"] || 0 },
    { label: "Plus de 7 jours", count: a.stock_ouvert.par_anciennete.plus_7j || 0 },
  ];

  return (
    <div>
      <Feedback err={err} />
      {filtres}

      <div className="tiles">
        <div className="card tile"><div className="n">{a.crees}</div><div className="l">Tickets créés</div></div>
        <div className="card tile"><div className="n">{a.resolus}</div><div className="l">Tickets résolus</div></div>
        <div className="card tile"><div className="n">{a.stock_ouvert.total}</div><div className="l">Stock ouvert actuel</div></div>
        <div className="card tile"><div className="n">{fmtH(r.mttr_heures.mediane)}</div><div className="l">MTTR net médian</div></div>
      </div>

      <div className="card">
        <h2>1. Activité et backlog</h2>
        <p className="muted">
          Fermés : {a.fermes} - Annulés : {a.annules} - Stock ouvert : {a.stock_ouvert.total}
        </p>
        <div className="row" style={{ alignItems: "flex-start" }}>
          <div style={{ flex: 1, minWidth: "min(100%, 260px)" }}>
            <h3>Stock ouvert par criticité</h3>
            <Bars items={stockCrit} value="count" label={(i) => i.label} />
          </div>
          <div style={{ flex: 1, minWidth: "min(100%, 260px)" }}>
            <h3>Stock ouvert par ancienneté</h3>
            <Bars items={stockAnc} value="count" label={(i) => i.label} />
          </div>
        </div>
        {a.evolution_mensuelle.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <h3>Évolution mensuelle</h3>
            <table>
              <thead><tr><th>Mois</th><th>Créés</th><th>Résolus</th></tr></thead>
              <tbody>
                {a.evolution_mensuelle.map((m) => (
                  <tr key={m.mois}><td>{m.mois}</td><td>{m.crees}</td><td>{m.resolus}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {a.par_canal.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <h3>Répartition par canal</h3>
            <Bars items={a.par_canal} value="count" label={(i) => libelleCanalTicket(i.canal)} />
          </div>
        )}
      </div>

      <div className="card">
        <h2>2. Réactivité et qualité</h2>
        <div className="tiles">
          <div className="card tile"><div className="n">{fmtH(r.mtta_heures.mediane)}</div><div className="l">MTTA médiane (moy. {fmtH(r.mtta_heures.moyenne)})</div></div>
          <div className="card tile"><div className="n">{fmtH(r.mttr_heures.mediane)}</div><div className="l">MTTR net médian (moy. {fmtH(r.mttr_heures.moyenne)})</div></div>
          <div className="card tile"><div className="n">{r.reouvertures.taux_pourcent}%</div><div className="l">Réouvertures ({r.reouvertures.tickets_reouverts} / {r.reouvertures.tickets_resolus})</div></div>
        </div>
      </div>

      <div className="card">
        <h2>3. Fiabilité du parc matériel</h2>
        <h3>Répartition par nature</h3>
        {f.par_nature.length === 0 ? <p className="muted">Aucun ticket sur la période.</p> : (
          <Bars items={f.par_nature} value="count" label={(i) => i.libelle} />
        )}
        <h3 style={{ marginTop: 14 }}>Modèles les plus touchés (pannes matériel)</h3>
        {f.top_materiels.length === 0 ? <p className="muted">Aucune panne matériel sur la période.</p> : (
          <table>
            <thead><tr><th>Type</th><th>Marque</th><th>Modèle</th><th>Incidents</th><th>Parc</th><th>Taux</th></tr></thead>
            <tbody>
              {f.top_materiels.map((m, idx) => (
                <tr key={idx}>
                  <td>{m.type}</td><td>{m.marque}</td><td>{m.modele}</td>
                  <td>{m.incidents}</td><td>{m.parc}</td>
                  <td>{m.taux_pourcent !== null ? `${m.taux_pourcent}%` : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h2>4. Pilotage sécurité</h2>
        <div className="tiles">
          <div className="card tile"><div className="n">{sec.signales_total}</div><div className="l">Signalés (dem. {sec.par_origine.demandeur} / IT {sec.par_origine.informatique})</div></div>
          <div className="card tile"><div className="n">{sec.escalades_incident}</div><div className="l">Escalades en incident</div></div>
          <div className="card tile"><div className="n">{sec.taux_sans_suite_pourcent}%</div><div className="l">Classes sans suite ({sec.classes_sans_suite})</div></div>
          <div className="card tile"><div className="n">{sec.violations_potentielles}</div><div className="l">Violations potentielles</div></div>
        </div>
        <p className="muted">
          Délai moyen de qualification : {fmtH(sec.qualification_moyenne_heures)} - Rétrogradations : {sec.retrogradations}
        </p>
        {sec.par_sous_categorie.length > 0 && (
          <div style={{ marginTop: 10 }}>
            <h3>Répartition par sous-catégorie</h3>
            <Bars items={sec.par_sous_categorie} value="count" label={(i) => SOUS_CAT_LABELS[i.sous_categorie] || i.sous_categorie} />
          </div>
        )}
      </div>
    </div>
  );
}

export default function Stats() {
  const { user } = useAuth();
  const isIt = user?.role === "informatique";
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedTab = searchParams.get("tab") === "tickets" ? "tickets" : "parc";
  const tab = isIt ? requestedTab : "parc";

  const [s, setS] = useState(null);
  const [err, setErr] = useState(null);
  const [entites, setEntites] = useState([]);
  const [entiteId, setEntiteId] = useState("");
  const [du, setDu] = useState("");
  const [au, setAu] = useState("");

  const query = (fmt) => {
    const p = new URLSearchParams({ format: fmt });
    if (entiteId) p.set("entite_id", entiteId);
    if (du) p.set("du", du);
    if (au) p.set("au", au);
    return `/stats?${p}`;
  };
  useEffect(() => { api.get("/entites").then(setEntites).catch(() => {}); }, []);
  useEffect(() => {
    if (tab !== "parc") return;
    setErr(null);
    api.get(query("json")).then(setS).catch((e) => setErr(e.message));
  }, [entiteId, du, au, tab]);

  const dl = async (fmt) => {
    setErr(null);
    try { await downloadFile(query(fmt), `kikan-statistiques.${fmt}`); } catch (e) { setErr(e.message); }
  };

  const switchTab = (next) => {
    const p = new URLSearchParams(searchParams);
    if (next === "tickets") p.set("tab", "tickets");
    else p.delete("tab");
    setSearchParams(p, { replace: true });
  };

  const tabBar = isIt && (
    <div className="row" style={{ marginBottom: 14 }}>
      <button className={tab === "parc" ? "" : "ghost"} onClick={() => switchTab("parc")}>Parc matériel</button>
      <button className={tab === "tickets" ? "" : "ghost"} onClick={() => switchTab("tickets")}>Tickets</button>
    </div>
  );

  if (tab === "tickets") {
    return (
      <div>
        <h1>Statistiques</h1>
        {tabBar}
        <StatsTickets entites={entites} />
      </div>
    );
  }

  const filtres = (
    <div className="card">
      <div className="row">
        <label>Filiale / entité (sous-entités incluses)
          <select value={entiteId} onChange={(e) => setEntiteId(e.target.value)}>
            <option value="">toutes</option>
            {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </select>
        </label>
        <label>Période : du
          <input type="date" value={du} max={au || undefined} onChange={(e) => setDu(e.target.value)} />
        </label>
        <label>au
          <input type="date" value={au} min={du || undefined} onChange={(e) => setAu(e.target.value)} />
        </label>
        {(du || au) && <button className="ghost" onClick={() => { setDu(""); setAu(""); }}>Effacer la période</button>}
        <button onClick={() => dl("csv")}>Exporter CSV</button>
        <button onClick={() => dl("xlsx")}>Exporter Excel</button>
        <button onClick={() => dl("pdf")}>Exporter PDF</button>
      </div>
      <p className="muted">
        Les répartitions décrivent le parc à ce jour ; la période porte sur les mouvements (remises, restitutions, achats)
        et sur la fenêtre des renouvellements (sans période : 12 mois à partir d'aujourd'hui).
      </p>
    </div>
  );

  if (!s) return (
    <div><h1>Statistiques</h1>{tabBar}{filtres}
      {err ? <ErrorState message={err} onRetry={() => { setErr(null); api.get(query("json")).then(setS).catch((e) => setErr(e.message)); }} /> : <Loading />}</div>
  );
  const ren = s.renouvellements;
  const mv = s.mouvements;

  return (
    <div>
      <h1>Statistiques du parc</h1>
      {tabBar}
      <Feedback err={err} />
      {filtres}
      <div className="tiles">
        <div className="card tile"><div className="n">{s.actifs_total}</div><div className="l">Actifs au total</div></div>
        <div className="card tile"><div className="n">{s.taux_equipement.pourcentage}%</div><div className="l">Salariés actifs équipés</div></div>
        <div className="card tile"><div className="n">{s.age_moyen_annees ?? "-"}</div><div className="l">Âge moyen du parc (ans)</div></div>
        <div className="card tile"><div className="n">{ren.count}</div><div className="l">Renouvellements du {ren.du} au {ren.au}</div></div>
      </div>

      {mv && (
        <div className="card">
          <h2>Mouvements de la période</h2>
          <p>{mv.remis} matériel(s) remis - {mv.restitues} restitué(s) - {mv.achetes} acheté(s)</p>
          {mv.par_mois.length > 0 && (
            <table>
              <thead><tr><th>Mois</th><th>Remis</th><th>Restitués</th><th>Achetés</th></tr></thead>
              <tbody>
                {mv.par_mois.map((m) => (
                  <tr key={m.mois}><td>{m.mois}</td><td>{m.remis}</td><td>{m.restitues}</td><td>{m.achetes}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      <div className="card">
        <h2>Modèles les plus distribués</h2>
        {s.top_modeles.length === 0 ? <p className="muted">Aucun actif affecté.</p> :
          <Bars items={s.top_modeles} value="count" label={(i) => `${i.type} ${i.marque} ${i.modele}`} />}
      </div>

      <div className="card">
        <h2>Répartition par entité</h2>
        {s.par_entite.length === 0 ? <p className="muted">-</p> :
          <Bars items={s.par_entite} value="count" label={(i) => i.entite} />}
      </div>

      <div className="card">
        <h2>Répartition par service</h2>
        {s.par_service_masque ? <p className="muted">{s.par_service_masque}.</p> : s.par_service.length === 0 ? <p className="muted">-</p> :
          <Bars items={s.par_service} value="count" label={(i) => i.service} />}
      </div>

      <div className="card">
        <h2>Renouvellements du {ren.du} au {ren.au}</h2>
        {ren.count === 0 ? <p className="muted">Aucun.</p> : (
          <table>
            <thead><tr><th>Id interne</th><th>Type</th><th>Marque</th><th>Modèle</th><th>Échéance</th></tr></thead>
            <tbody>
              {ren.items.map((r) => (
                <tr key={r.id}>
                  <td>{r.identifiant_interne || "-"}</td><td>{r.type}</td>
                  <td>{r.marque}</td><td>{r.modele}</td><td>{r.echeance}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
