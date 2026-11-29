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
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Empty } from "../components/State.jsx";

export default function Departures() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { user } = useAuth();
  const writable = canWrite(user.role, "users"); // RH ou informatique
  const [users, setUsers] = useState([]);
  const [holdings, setHoldings] = useState({});
  const [depId, setDepId] = useState(params.get("user") || "");
  const [depDate, setDepDate] = useState("");
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = async () => {
    const all = await api.get("/users");
    setUsers(all);
    const partants = all.filter((u) => u.statut === "en_depart");
    const h = {};
    await Promise.all(partants.map(async (u) => { h[u.id] = await api.get(`/lifecycle/holdings/${u.id}`); }));
    setHoldings(h);
  };
  useEffect(() => { load().catch((e) => setErr(e.message)); }, []);

  const userParam = params.get("user");
  useEffect(() => { if (userParam) setDepId(userParam); }, [userParam]);

  const actifs = users.filter((u) => u.statut === "actif" || u.statut === "prevu");
  const partants = users.filter((u) => u.statut === "en_depart");

  const declarer = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    if (!depId || !depDate) { setErr("Choisir un salarie et une date de sortie."); return; }
    try {
      const r = await api.post(`/lifecycle/depart/${depId}`, { date_sortie: depDate });
      setMsg(`Depart enregistre. Materiel a recuperer : ${r.materiel_a_recuperer.length}.`);
      setDepId(""); setDepDate("");
      await load();
    } catch (ex) { setErr(ex.message); }
  };

  // La signature se fait sur l'ecran tablette dedie (signature manuscrite de l'employe).
  const restituer = (u) => navigate(`/signer/restitution/${u.id}`);

  return (
    <div>
      <h1>Sorties et restitutions</h1>
      <Feedback err={err} />
      {/* Zone d'annonce toujours presente : un lecteur d'ecran annonce le message de succes des qu'il s'y inscrit. */}
      <div role="status">{msg && <p className="muted">{msg}</p>}</div>

      {writable && (
      <div className="card">
        <h2>Declarer un depart</h2>
        <form className="row" onSubmit={declarer}>
          <label>Salarie
            <select value={depId} onChange={(e) => setDepId(e.target.value)}>
              <option value="">-</option>
              {actifs.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}</option>)}
            </select>
          </label>
          <label>Date de sortie
            <input type="date" value={depDate} onChange={(e) => setDepDate(e.target.value)} />
          </label>
          <div style={{ alignSelf: "end" }}><button type="submit">Enregistrer le depart</button></div>
        </form>
      </div>
      )}

      <div className="card">
        <h2>Departs en cours - materiel a recuperer</h2>
        {partants.length === 0 ? (
          <Empty title="Aucun depart en cours" hint="Les departs declares apparaitront ici avec le materiel a recuperer." />
        ) : (
          <table>
            <thead><tr><th>Salarie</th><th>Date de sortie</th><th>Materiel detenu</th><th></th></tr></thead>
            <tbody>
              {partants.map((u) => {
                const held = holdings[u.id] || [];
                return (
                  <tr key={u.id}>
                    <td>{u.prenom} {u.nom}</td>
                    <td>{u.date_sortie || "-"}</td>
                    <td>
                      {held.length === 0 ? <span className="muted">tout rendu</span> :
                        held.map((a) => <div key={a.id}>{a.type} {a.marque} {a.modele} ({a.numero_serie || a.identifiant_interne})</div>)}
                    </td>
                    <td>
                      <div className="row">
                        <Link to={`/depart/${u.id}`} className="ghost" style={{ padding: "6px 10px" }}>Suivre le parcours</Link>
                        {writable && held.length > 0 &&
                          <button className="ghost" onClick={() => restituer(u)}>Restituer et signer</button>}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
