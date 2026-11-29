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
import { useAuth } from "../auth.jsx";
import ConfirmButton from "../components/ConfirmButton.jsx";
import { Feedback } from "../components/Notifications.jsx";

const ROLES = [["informatique", "Informatique"], ["rh", "RH"], ["lecture", "Lecture seule"]];
const empty = { username: "", nom_affiche: "", email: "", role: "rh", portee: { globale: false, ids: [] } };

// Portee d'un compte RH ou lecture : toute l'organisation, ou des entites choisies (sous-entites incluses).
function ScopePicker({ value, entites, onChange }) {
  const { globale, ids } = value;
  const toggle = (id) => onChange({ globale: false, ids: ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id] });
  return (
    <div className="scope-picker">
      <label style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}><input type="radio" style={{ width: "auto" }} checked={globale} onChange={() => onChange({ globale: true, ids: [] })} /> Toute l'organisation</label>
      <label style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}><input type="radio" style={{ width: "auto" }} checked={!globale} onChange={() => onChange({ globale: false, ids })} /> Entités choisies (sous-entités incluses)</label>
      {!globale && (
        <div className="muted" style={{ columns: 2, marginLeft: 20 }}>
          {entites.map((e) => (
            <label key={e.id} style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}>
              <input type="checkbox" style={{ width: "auto" }} checked={ids.includes(e.id)} onChange={() => toggle(e.id)} /> {e.nom}
            </label>
          ))}
          {entites.length === 0 && <span>Aucune entité : créez-en dans la page Entités.</span>}
        </div>
      )}
    </div>
  );
}

function scopeLabel(a, entites) {
  if (a.role === "informatique" || a.portee_globale) return "Toute l'organisation";
  if (!a.entites.length) return "Aucune (à définir)";
  return a.entites.map((id) => entites.find((e) => e.id === id)?.nom || "?").join(", ");
}

const fmt = (d) => (d ? d.replace("T", " ").slice(0, 16) : "jamais");

// Gestion des comptes (informatique) : comptes nominatifs, mot de passe provisoire affiche une seule fois.
export default function Comptes() {
  const { user } = useAuth();
  const [items, setItems] = useState([]);
  const [entites, setEntites] = useState([]);
  const [form, setForm] = useState(empty);
  const [editing, setEditing] = useState(null);
  const [secret, setSecret] = useState(null);
  const [linking, setLinking] = useState(null);
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = () => api.get("/auth/accounts").then(setItems).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); api.get("/entites").then(setEntites).catch(() => {}); }, []);

  const clear = () => { setErr(null); setMsg(null); };
  const showSecret = (username, pwd) => { setSecret({ username, pwd }); setCopied(false); };

  const create = async (e) => {
    e.preventDefault();
    clear();
    try {
      const r = await api.post("/auth/accounts", {
        username: form.username, role: form.role,
        nom_affiche: form.nom_affiche || null, email: form.email || null,
        ...(form.role === "informatique" ? {} : { portee_globale: form.portee.globale, entites: form.portee.ids }),
      });
      setForm(empty);
      showSecret(r.username, r.mot_de_passe_provisoire);
      setMsg(`Compte ${r.username} créé.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const update = async (a, patch, okMsg) => {
    clear();
    try {
      await api.put(`/auth/accounts/${a.id}`, patch);
      if (okMsg) setMsg(okMsg);
      setEditing(null);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const reset = async (a) => {
    clear();
    try {
      const r = await api.post(`/auth/accounts/${a.id}/reset-password`, {});
      showSecret(a.username, r.mot_de_passe_provisoire);
      setMsg(`Mot de passe de ${a.username} réinitialisé : ses sessions ouvertes sont fermées.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const link = async (a, upn) => {
    clear();
    try {
      await api.post(`/auth/accounts/${a.id}/lier-sso`, { upn });
      setMsg(`Liaison préparée : la première connexion Microsoft 365 de ${upn} sera rattachée au compte ${a.username}.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const unlink = async (a) => {
    clear();
    try { await api.post(`/auth/accounts/${a.id}/delier-sso`, {}); setMsg(`Compte ${a.username} délié de Microsoft 365.`); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(secret.pwd); setCopied(true); } catch { setCopied(false); }
  };

  const generic = items.find((a) => a.username === "admin" && !a.nom_affiche && a.actif);

  return (
    <div>
      <h1>Comptes</h1>
      <Feedback err={err} msg={msg} />

      {secret && (
        <div className="warn" style={{ marginBottom: 14 }}>
          <p style={{ margin: "0 0 6px" }}>
            Mot de passe provisoire de <b>{secret.username}</b> : il <b>n'est affiché qu'une seule fois</b>. Transmettez-le à la
            personne ; elle devra le remplacer à sa première connexion.
          </p>
          <div className="row">
            <code style={{ fontSize: 18, letterSpacing: 1 }}>{secret.pwd}</code>
            <button className="ghost" onClick={copy}>{copied ? "Copié" : "Copier"}</button>
            <button onClick={() => setSecret(null)}>J'ai noté le mot de passe</button>
          </div>
        </div>
      )}

      {generic && (
        <p className="muted">
          Le compte générique « admin » existe encore. Créez des comptes nominatifs (un par personne), puis désactivez-le
          depuis un autre compte informatique.
        </p>
      )}

      <div className="card">
        <h2>Nouveau compte</h2>
        <form className="grid" onSubmit={create}>
          <label>Identifiant<input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })}
                                  placeholder="prenom.nom" required /></label>
          <label>Nom de la personne<input value={form.nom_affiche} maxLength={120} onChange={(e) => setForm({ ...form, nom_affiche: e.target.value })} /></label>
          <label>E-mail<input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
          <label>Rôle
            <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
              {ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          {form.role !== "informatique" && (
            <div style={{ gridColumn: "1 / -1" }}>
              <strong>Périmètre</strong>
              <ScopePicker value={form.portee} entites={entites} onChange={(portee) => setForm({ ...form, portee })} />
            </div>
          )}
          <div style={{ alignSelf: "end" }}><button type="submit">Créer le compte</button></div>
        </form>
        <p className="muted">Identifiant : 3 à 64 caractères, minuscules, chiffres et . _ - @ (non modifiable ensuite). Un mot de passe provisoire est généré.</p>
      </div>

      <div className="card">
        <table>
          <thead><tr><th>Identifiant</th><th>Nom</th><th>E-mail</th><th>Rôle</th><th>Périmètre</th><th>Origine</th><th>Secours</th><th>État</th><th>Dernière connexion</th><th></th></tr></thead>
          <tbody>
            {items.map((a) => {
              const me = a.username === user.username;
              const edit = editing && editing.id === a.id;
              return (
                <tr key={a.id}>
                  <td>{a.username}{me && <span className="badge" style={{ marginLeft: 6 }}>vous</span>}</td>
                  <td>{edit ? <input aria-label={`Nom de ${a.username}`} value={editing.nom_affiche} onChange={(e) => setEditing({ ...editing, nom_affiche: e.target.value })} /> : (a.nom_affiche || "-")}</td>
                  <td>{edit ? <input aria-label={`E-mail de ${a.username}`} value={editing.email} onChange={(e) => setEditing({ ...editing, email: e.target.value })} /> : (a.email || "-")}</td>
                  <td>
                    {edit ? (
                      <select aria-label={`Rôle de ${a.username}`} value={editing.role} disabled={a.sso_lie} title={a.sso_lie ? "Rôle géré par Microsoft 365" : ""} onChange={(e) => setEditing({ ...editing, role: e.target.value })}>
                        {ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                      </select>
                    ) : (ROLES.find(([v]) => v === a.role)?.[1] || a.role)}
                  </td>
                  <td>
                    {edit && editing.role !== "informatique" ? (
                      <ScopePicker value={editing.portee} entites={entites} onChange={(portee) => setEditing({ ...editing, portee })} />
                    ) : scopeLabel(a, entites)}
                  </td>
                  <td>
                    {a.source_auth === "sso" ? <span className="badge">Microsoft 365</span> : a.source_auth === "ldap" ? <span className="badge">AD / LDAP</span> : a.sso_lie ? <span className="badge">local + Microsoft 365</span> : <span className="badge">local</span>}
                    {a.sso_upn && <div className="muted">{a.sso_upn}{a.sso_lie ? "" : " (liaison en attente)"}</div>}
                  </td>
                  <td>
                    {a.source_auth === "sso" || a.source_auth === "ldap" ? "-" : (
                      <input aria-label={`Compte de secours : ${a.username}`} type="checkbox" checked={a.secours} title="Compte de secours : connexion par mot de passe autorisée quand le SSO est actif"
                             onChange={(e) => update(a, { secours: e.target.checked }, `Compte ${a.username} : secours ${e.target.checked ? "activé" : "retiré"}.`)} />
                    )}
                  </td>
                  <td>
                    <span className={a.actif ? "badge ok" : "badge bad"}>{a.actif ? "actif" : "désactivé"}</span>
                    {a.must_change_password && <span className="badge" style={{ marginLeft: 6 }}>mot de passe à changer</span>}
                  </td>
                  <td>{fmt(a.derniere_connexion)}</td>
                  <td>
                    <div className="row">
                      {edit ? (
                        <>
                          <button onClick={() => update(a, { nom_affiche: editing.nom_affiche, email: editing.email, role: editing.role, ...(editing.role === "informatique" ? {} : { portee_globale: editing.portee.globale, entites: editing.portee.ids }) }, `Compte ${a.username} modifié.`)}>Enregistrer</button>
                          <button className="ghost" onClick={() => setEditing(null)}>Annuler</button>
                        </>
                      ) : (
                        <>
                          <button className="ghost" onClick={() => setEditing({ id: a.id, nom_affiche: a.nom_affiche || "", email: a.email || "", role: a.role, portee: { globale: a.role !== "informatique" && a.portee_globale, ids: a.entites || [] } })}>Modifier</button>
                          {a.source_auth === "local" && <ConfirmButton confirmLabel="Confirmer la réinitialisation" onConfirm={() => reset(a)}>Réinitialiser le mot de passe</ConfirmButton>}
                          {a.source_auth === "local" && !a.sso_lie && (linking && linking.id === a.id ? (
                            <span className="row">
                              <input aria-label={`Compte Microsoft 365 à lier à ${a.username}`} value={linking.upn} placeholder="prenom.nom@domaine" onChange={(e) => setLinking({ ...linking, upn: e.target.value })} />
                              <button onClick={async () => { await link(a, linking.upn); setLinking(null); }}>Lier</button>
                              <button className="ghost" onClick={() => setLinking(null)}>Annuler</button>
                            </span>
                          ) : <button className="ghost" onClick={() => setLinking({ id: a.id, upn: a.sso_upn || "" })}>Lier à Microsoft 365</button>)}
                          {a.source_auth === "local" && (a.sso_lie || a.sso_upn) && (
                            <ConfirmButton confirmLabel="Confirmer" onConfirm={() => unlink(a)}>Délier de Microsoft 365</ConfirmButton>
                          )}
                          {a.actif
                            ? (!me && <ConfirmButton confirmLabel="Confirmer la désactivation" onConfirm={() => update(a, { actif: false }, `Compte ${a.username} désactivé.`)}>Désactiver</ConfirmButton>)
                            : <button className="ghost" onClick={() => update(a, { actif: true }, `Compte ${a.username} réactivé.`)}>Réactiver</button>}
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="muted">
          Les comptes ne se suppriment pas (les journaux d'audit y font référence) : on les désactive. Changer le rôle, réinitialiser
          le mot de passe ou désactiver un compte ferme immédiatement ses sessions ouvertes.
        </p>
      </div>
    </div>
  );
}
