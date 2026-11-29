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
import ConfirmButton from "../components/ConfirmButton.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { formaterDate } from "../format.js";
import { avertissementApplication, badgeEtatApplication, cleChoix, libellePeriode, libellePeriodeApplication } from "../revuePeriode.js";

const emptyApp = { nom: "", description: "", entite_id: "", actif: true };
const PERIODES = [1, 3, 6, 12];

function BadgeApplication({ etat }) {
  const b = badgeEtatApplication(etat.etat, etat.jours_restants);
  return <span className={b.classe}>{b.texte}</span>;
}

const echeanceTexte = (e) => (e ? formaterDate(e) : "dès maintenant");

export default function Acces() {
  const { user } = useAuth();
  const writable = canWrite(user.role, "users"); // RH ou informatique
  const [users, setUsers] = useState([]);
  const [apps, setApps] = useState([]);
  const [entites, setEntites] = useState([]);
  const [appForm, setAppForm] = useState(emptyApp);
  const [appEditing, setAppEditing] = useState(null);
  const isIT = user.role === "informatique";
  const confirm = useConfirm();
  const [periodeGlobale, setPeriodeGlobale] = useState(null);
  const [userId, setUserId] = useState("");
  const [state, setState] = useState({}); // application_id -> {acces, note, id}
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  useEffect(() => {
    Promise.all([api.get("/users"), api.get("/applications"), api.get("/entites")])
      .then(([u, a, e]) => { setUsers(u); setApps(a); setEntites(e); })
      .catch((e) => setErr(e.message));
    if (isIT) api.get("/revues/periodique").then((p) => setPeriodeGlobale(p.periode_mois)).catch((e) => setErr(errorText(e)));
  }, []);

  const loadAcces = async (uid) => {
    setMsg(null);
    if (!uid) { setState({}); return; }
    const rows = await api.get(`/users/${uid}/applications`);
    const m = {};
    for (const r of rows) m[r.application_id] = { acces: r.acces, note: r.note || "", id: r.id };
    setState(m);
  };
  useEffect(() => { loadAcces(userId).catch((e) => setErr(e.message)); }, [userId]);

  // --- Catalogue des applications (informatique) ---
  const reloadApps = () => api.get("/applications").then(setApps);
  const entiteNom = (id) => entites.find((e) => e.id === id)?.nom || "Toutes";
  const cancelApp = () => { setAppEditing(null); setAppForm(emptyApp); };
  const startEditApp = (a) => {
    setAppEditing(a);
    setAppForm({ nom: a.nom, description: a.description || "", entite_id: a.entite_id ?? "", actif: a.actif });
    setErr(null); setMsg(null);
  };
  const submitApp = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    const payload = { ...appForm, description: appForm.description || null, entite_id: appForm.entite_id ? Number(appForm.entite_id) : null };
    try {
      if (appEditing) {
        await api.put(`/applications/${appEditing.id}`, payload);
        setMsg(`Application ${appForm.nom} modifiée.`);
      } else {
        await api.post("/applications", payload);
        setMsg(`Application ${appForm.nom} ajoutée.`);
      }
      cancelApp();
      await reloadApps();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const removeApp = async (a) => {
    setErr(null); setMsg(null);
    try {
      await api.del(`/applications/${a.id}`);
      setMsg(`Application ${a.nom} supprimée.`);
      if (appEditing && appEditing.id === a.id) cancelApp();
      await reloadApps();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Periode de revue propre a une application (#238, etape 2) : apercu, confirmation avant / apres, reference SMSI, 409 si change.
  const changerPeriode = async (a, valeur) => {
    setErr(null); setMsg(null);
    const choix = valeur === "globale" ? null : Number(valeur);
    let vue;
    try { vue = await api.get(`/parametres/revue-acces/applications/${a.id}`); } catch (e) { setErr(errorText(e)); return; }
    if (choix === vue.periode_mois) return;
    const avant = vue.apercu[cleChoix(vue.periode_mois)];
    const apres = vue.apercu[cleChoix(choix)];
    const alerte = avertissementApplication(vue, choix);
    const derniere = vue.derniere_revue ? `${vue.derniere_revue.titre}, clôturée le ${formaterDate(String(vue.derniere_revue.cloture_le).slice(0, 10))}` : "aucune";
    const saisie = { reference: "" };
    const ok = await confirm({
      title: `Période de revue de ${a.nom} : ${libellePeriodeApplication(vue.periode_mois, vue.periode_globale)} -> ${libellePeriodeApplication(choix, vue.periode_globale)} ?`,
      message: (
        <ul className="muted" style={{ paddingLeft: 18, margin: "6px 0" }}>
          <li>Période propre : l'échéance part de la dernière revue clôturée qui couvrait cette application pour toutes les entités ({derniere}).</li>
          <li>Une application à période propre sort du cycle global : une revue complète n'a plus besoin de la cocher.</li>
          <li>Globale : l'application suit la période réglée dans Paramétrage et la revue complète.</li>
        </ul>
      ),
      details: (
        <>
          <table style={{ marginBottom: 8 }}>
            <thead><tr><th></th><th>Avant</th><th>Après</th></tr></thead>
            <tbody>
              <tr><td>Période</td><td>{libellePeriodeApplication(vue.periode_mois, vue.periode_globale)}</td><td>{libellePeriodeApplication(choix, vue.periode_globale)}</td></tr>
              <tr><td>Prochaine échéance</td><td>{echeanceTexte(avant.echeance)}</td><td>{echeanceTexte(apres.echeance)}</td></tr>
              <tr><td>État</td><td><BadgeApplication etat={avant} /></td><td><BadgeApplication etat={apres} /></td></tr>
            </tbody>
          </table>
          {alerte && <p className={alerte.niveau === "err" ? "err" : "warn"}>{alerte.texte}</p>}
          <label>
            <span>Référence de la décision SMSI (facultatif, {vue.reference_max} caractères au plus)</span>
            <input maxLength={vue.reference_max} placeholder="ex. PSSI v4, section 5.18" autoComplete="off" onChange={(e) => { saisie.reference = e.target.value; }} />
            <span className="muted">Ne pas indiquer de nom de personne. Cette référence est conservée dans le journal d'audit.</span>
          </label>
        </>
      ),
      confirmLabel: "Confirmer le changement",
      danger: alerte?.niveau === "err",
    });
    if (!ok) return;
    try {
      const d = await api.put(`/parametres/revue-acces/applications/${a.id}`, { periode_mois: choix, periode_actuelle: vue.periode_mois, reference: saisie.reference.trim() || null });
      setMsg(`Période de revue de ${a.nom} enregistrée : ${libellePeriodeApplication(d.periode_mois, d.periode_globale)}. Prochaine échéance : ${echeanceTexte(d.apercu[cleChoix(d.periode_mois)].echeance)}.`);
    } catch (e) { setErr(errorText(e)); } // 409 : valeur changee entre-temps, la liste rechargee montre la valeur a jour
    await reloadApps();
  };

  const setField = (appId, field, value) =>
    setState((s) => ({ ...s, [appId]: { ...(s[appId] || { acces: false, note: "" }), [field]: value } }));

  const save = async (appId) => {
    setErr(null); setMsg(null);
    const cur = state[appId] || { acces: false, note: "" };
    try {
      await api.post(`/users/${userId}/applications`, {
        application_id: appId, acces: !!cur.acces, note: cur.note || null,
      });
      setMsg("Accès enregistré.");
      await loadAcces(userId);
    } catch (e) { setErr(errorText(e)); }
  };

  return (
    <div>
      <h1>Accès applicatifs</h1>
      <Feedback err={err} msg={msg} />

      {isIT && (
        <div className="card">
          <h2>Catalogue des applications</h2>
          <form className="grid" onSubmit={submitApp}>
            <label>Nom<input value={appForm.nom} onChange={(e) => setAppForm({ ...appForm, nom: e.target.value })} required /></label>
            <label>Description<input value={appForm.description} onChange={(e) => setAppForm({ ...appForm, description: e.target.value })} /></label>
            <label>Entité concernée
              <select value={appForm.entite_id} onChange={(e) => setAppForm({ ...appForm, entite_id: e.target.value })}>
                <option value="">Toutes</option>
                {entites.map((x) => <option key={x.id} value={x.id}>{x.nom}</option>)}
              </select>
            </label>
            <label className="check"><input type="checkbox" checked={appForm.actif} onChange={(e) => setAppForm({ ...appForm, actif: e.target.checked })} /><span>Active</span></label>
            <div className="row" style={{ alignSelf: "end" }}>
              <button type="submit">{appEditing ? "Enregistrer" : "Ajouter"}</button>
              {appEditing && <button type="button" className="ghost" onClick={cancelApp}>Annuler</button>}
            </div>
          </form>
          {apps.length > 0 && (
            <table style={{ marginTop: 12 }}>
              <thead><tr><th>Application</th><th>Description</th><th>Entité</th><th>Active</th><th>Période de revue</th><th></th></tr></thead>
              <tbody>
                {apps.map((a) => (
                  <tr key={a.id}>
                    <td>{a.nom}</td><td>{a.description || "-"}</td><td>{entiteNom(a.entite_id)}</td><td>{a.actif ? "oui" : "non"}</td>
                    <td>
                      <select aria-label={`Période de revue de ${a.nom}`} style={{ width: "auto" }} value={cleChoix(a.revue_periode_mois)}
                        disabled={periodeGlobale === null} onChange={(e) => changerPeriode(a, e.target.value)}>
                        <option value="globale">{periodeGlobale === null ? "Globale" : libellePeriodeApplication(null, periodeGlobale)}</option>
                        {PERIODES.map((p) => <option key={p} value={String(p)}>{libellePeriodeApplication(p, periodeGlobale)}</option>)}
                      </select>
                    </td>
                    <td>
                      <div className="row">
                        <button className="ghost" onClick={() => startEditApp(a)}>Modifier</button>
                        <ConfirmButton onConfirm={() => removeApp(a)}>Supprimer</ConfirmButton>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {apps.length > 0 && (
            <p className="muted">
              « Globale » suit la période de revue réglée dans Paramétrage, Revue des accès{periodeGlobale ? ` (actuellement ${libellePeriode(periodeGlobale)})` : ""}.
              Une période propre, plus courte ou plus longue, remplace la période globale pour cette application ; chaque changement est confirmé et tracé dans le journal d'audit.
            </p>
          )}
        </div>
      )}

      <div className="card">
        <label style={{ maxWidth: 360 }}>Salarié
          <select value={userId} onChange={(e) => setUserId(e.target.value)}>
            <option value="">-</option>
            {users.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}</option>)}
          </select>
        </label>
      </div>

      {userId && (
        <div className="card">
          <h2>Applications</h2>
          {apps.length === 0 && <p className="muted">Aucune application dans le catalogue.</p>}
          <table>
            <thead><tr><th>Application</th><th>Accès</th><th>Note (niveau)</th>{writable && <th></th>}</tr></thead>
            <tbody>
              {apps.map((a) => {
                const cur = state[a.id] || { acces: false, note: "" };
                return (
                  <tr key={a.id}>
                    <td>{a.nom}</td>
                    <td>
                      <input aria-label={`Accès à ${a.nom}`} type="checkbox" checked={!!cur.acces} disabled={!writable}
                        onChange={(e) => setField(a.id, "acces", e.target.checked)} />
                    </td>
                    <td>
                      <input aria-label={`Note (niveau) pour ${a.nom}`} value={cur.note} disabled={!writable} placeholder="ex: admin, mêmes droits que..."
                        onChange={(e) => setField(a.id, "note", e.target.value)} style={{ width: "100%" }} />
                    </td>
                    {writable && <td><button className="ghost" onClick={() => save(a.id)}>Enregistrer</button></td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
