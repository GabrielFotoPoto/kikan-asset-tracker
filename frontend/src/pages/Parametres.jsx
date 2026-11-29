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
import { api, downloadFile, errorText, fetchDataUrl } from "../api.js";
import { ICONE_DEFAUT, brandingChanged, iconUrl } from "../branding.js";
import ConfirmButton from "../components/ConfirmButton.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { formaterDate, formaterDateHeure } from "../format.js";
import { MOTIF_SOURCE_JETON } from "../motifs.js";
import { ligneChaine } from "../scellement.js";
import {
  AIDE_ASSISTANT, AIDE_MODIFICATION, AIDE_REFERENTIELS, AIDE_SENS_UNIQUE, CONVERSION_SANS_DROIT, DROITS_API, DROITS_PAR_DEFAUT, MODES,
  ROLES_DELEGANTS, SOUPLE_INTERDIT, USAGES, bilanConversion, cleMode, confirmationMode, confirmationUsage, creationPossible,
  droitImpossible, droitsUtilisables, formulairePourUsage, libelleDroit, libelleDroits, libelleRoles,
} from "../jetons.js";
import Glpi from "./Glpi.jsx";
import ParametresPostes from "./ParametresPostes.jsx";
import ParametresRevue from "./ParametresRevue.jsx";
import { Feedback } from "../components/Notifications.jsx";

const TABS = [
  ["types", "Types d'actifs"],
  ["categories-besoin", "Catégories de besoin"],
  ["services", "Services"],
  ["postes", "Postes"],
  ["couts", "Coûts de remplacement"],
  ["marques", "Marques et modèles"],
  ["tickets", "Tickets"],
  ["revue-acces", "Revue des accès"],
  ["mail", "E-mails"],
  ["integrations", "Intégrations"],
  ["apparence", "Apparence"],
  ["pdf", "Modèle de PDF"],
  ["auth", "Authentification"],
  ["etat", "État du scellement"],
];

// Liste de parametrage (types d'actifs, services) : ajout, renommage, activation, suppression protegee.
function ListEditor({ kind, label, help, setErr, setMsg }) {
  const [items, setItems] = useState([]);
  const [nom, setNom] = useState("");
  const [editing, setEditing] = useState(null);

  const load = () => api.get(`/parametres/${kind}`).then(setItems).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, [kind]);

  const add = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.post(`/parametres/${kind}`, { nom, actif: true });
      setNom("");
      setMsg(`${label} ajouté.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const save = async (item, patch) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put(`/parametres/${kind}/${item.id}`, { nom: item.nom, actif: item.actif, ...patch });
      if (r.mis_a_jour) setMsg(`Renommé : ${r.mis_a_jour} fiche(s) mise(s) à jour.`);
      setEditing(null);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const remove = async (item) => {
    setErr(null); setMsg(null);
    try { await api.del(`/parametres/${kind}/${item.id}`); setMsg(`${item.nom} supprimé.`); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <div className="card">
      <p className="muted" style={{ marginTop: 0 }}>{help}</p>
      <form className="row" onSubmit={add} style={{ marginBottom: 12 }}>
        <input aria-label={`Nouveau ${label.toLowerCase()}`} value={nom} maxLength={100} placeholder={`Nouveau ${label.toLowerCase()}`} onChange={(e) => setNom(e.target.value)} required />
        <button type="submit">Ajouter</button>
      </form>
      <table>
        <thead><tr><th>Nom</th><th>Actif</th><th>Utilisé par</th><th></th></tr></thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.id}>
              <td>
                {editing && editing.id === it.id
                  ? <input value={editing.nom} maxLength={100} aria-label={`Nom de ${it.nom}`} onChange={(e) => setEditing({ ...editing, nom: e.target.value })} />
                  : it.nom}
              </td>
              <td><input type="checkbox" aria-label={`Actif : ${it.nom}`} checked={it.actif} onChange={(e) => save(it, { actif: e.target.checked })} /></td>
              <td>{it.utilise}</td>
              <td>
                <div className="row">
                  {editing && editing.id === it.id ? (
                    <>
                      <button onClick={() => save(it, { nom: editing.nom })}>Enregistrer</button>
                      <button className="ghost" onClick={() => setEditing(null)}>Annuler</button>
                    </>
                  ) : (
                    <>
                      <button className="ghost" onClick={() => setEditing({ id: it.id, nom: it.nom })}>Renommer</button>
                      <ConfirmButton onConfirm={() => remove(it)}>Supprimer</ConfirmButton>
                    </>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {items.length === 0 && <p className="muted">Liste vide : elle se remplit aussi toute seule à la saisie et à l'import.</p>}
    </div>
  );
}

// Cle de rapprochement : "Dell", "DELL" et "dell." sont probablement la meme marque.
const proche = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

// Gammes proposees aux RH pour chaque categorie de besoin (ex. Normal, Pro, XL), separees par des virgules.
function Gammes({ setErr, setMsg }) {
  const [cats, setCats] = useState([]);
  const [saisie, setSaisie] = useState({});
  const load = () => api.get("/parametres/categories-besoin").then((c) => {
    setCats(c); setSaisie(Object.fromEntries(c.map((x) => [x.id, (x.gammes || []).join(", ")])));
  }).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  const save = async (c) => {
    setErr(null); setMsg(null);
    try {
      const gammes = saisie[c.id].split(",").map((g) => g.trim()).filter(Boolean);
      await api.put(`/parametres/categories-besoin/${c.id}/gammes`, { gammes });
      setMsg(`Gammes de « ${c.nom} » enregistrées.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };
  return (
    <div className="card">
      <h2>Gammes proposées aux RH</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Quand les RH cochent une catégorie à l'arrivée d'un salarié, elles peuvent préciser une gamme parmi celles-ci (10 au plus par catégorie,
        séparées par des virgules). Exemples : <i>Normal, Pro, XL</i> pour un smartphone Apple ; <i>Standard, Haut de gamme</i> pour un PC portable.
        Laisser vide : aucune gamme n'est proposée.
      </p>
      <table>
        <thead><tr><th>Catégorie</th><th>Gammes</th><th></th></tr></thead>
        <tbody>
          {cats.map((c) => (
            <tr key={c.id}>
              <td>{c.nom}{!c.actif && <span className="muted"> (désactivée)</span>}</td>
              <td><input aria-label={`Gammes pour ${c.nom}`} style={{ minWidth: "min(100%, 320px)" }} value={saisie[c.id] ?? ""} maxLength={300} placeholder="ex. Normal, Pro, XL" onChange={(e) => setSaisie({ ...saisie, [c.id]: e.target.value })} /></td>
              <td><button className="ghost" onClick={() => save(c)}>Enregistrer</button></td>
            </tr>
          ))}
          {cats.length === 0 && <tr><td colSpan={3} className="muted">Aucune catégorie.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

// Apparence : icone de l'application (menu, page de connexion, onglet du navigateur).
function Apparence({ setErr, setMsg }) {
  const [hash, setHash] = useState(null);
  const load = () => api.get("/branding").then((b) => setHash(b.icone || null)).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  const url = iconUrl(hash);          // icone personnalisee (ou null)
  const apercu = url || ICONE_DEFAUT; // ce qui s'affiche reellement

  const pick = (e) => {
    const file = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!file) return;
    setErr(null); setMsg(null);
    if (file.size > 300000) { setErr("Image trop volumineuse (300 Ko maximum)."); return; }
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await api.put("/parametres/icone", { image: reader.result });
        setMsg("Icône enregistrée.");
        brandingChanged();
        load();
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };
  const remove = async () => {
    setErr(null); setMsg(null);
    try { await api.del("/parametres/icone"); setMsg("Icône supprimée."); brandingChanged(); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <div className="card">
      <p className="muted" style={{ marginTop: 0 }}>
        Icône de l'application : affichée à côté du nom dans le menu, au-dessus du formulaire de connexion et dans l'onglet du navigateur.
        Sans icône déposée, c'est le logo Kikan qui s'affiche.
        Image PNG ou JPEG, 300 Ko au plus, de préférence carrée (256 x 256 px conseillé) avec un fond transparent. L'icône du menu est posée
        sur un fond clair ; la page de connexion l'affiche sans connexion, ne mettez donc rien de confidentiel dans l'image.
      </p>
      <div className="row" style={{ alignItems: "center", marginBottom: 12 }}>
        <input type="file" accept="image/png,image/jpeg" aria-label="Icône de l'application (PNG ou JPEG)" onChange={pick} />
        {url && <ConfirmButton onConfirm={remove}>Supprimer l'icône</ConfirmButton>}
      </div>
      <div className="row" style={{ alignItems: "center", gap: 24 }}>
        <div>
          <div className="muted">Menu</div>
          <div style={{ background: "var(--brand)", padding: 14, borderRadius: 8, display: "inline-flex", gap: 10, alignItems: "center", color: "#fff" }}>
            <img className="brand-icon" src={apercu} alt="Icône actuelle dans le menu" /><b>Kikan</b>
          </div>
        </div>
        <div>
          <div className="muted">Connexion</div>
          <img src={apercu} alt="Icône actuelle sur la page de connexion" style={{ width: 64, height: 64, objectFit: "contain", border: "1px solid var(--line)", borderRadius: 8, background: "var(--card)" }} />
        </div>
      </div>
      {!url && <p className="muted">Aucune icône personnalisée : le logo Kikan par défaut est utilisé.</p>}
    </div>
  );
}

// Couts de remplacement estimes (previsions de renouvellement) : un montant par type, exception possible par modele.
function Couts({ setErr, setMsg }) {
  const vide = { type: "", marque: "", modele: "", montant: "" };
  const [couts, setCouts] = useState([]);
  const [types, setTypes] = useState([]);
  const [f, setF] = useState(vide);
  const eur = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });

  const load = () => {
    api.get("/parametres/couts").then(setCouts).catch((e) => setErr(errorText(e)));
    api.get("/parametres/types").then((t) => setTypes(t.filter((x) => x.actif))).catch(() => {});
  };
  useEffect(() => { load(); }, []);

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.put("/parametres/couts", { type: f.type, marque: f.marque || null, modele: f.modele || null, montant: f.montant });
      setMsg("Coût enregistré.");
      setF({ ...vide, type: f.type });
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const remove = async (c) => {
    setErr(null); setMsg(null);
    try { await api.del(`/parametres/couts/${c.id}`); setMsg("Coût supprimé."); load(); } catch (ex) { setErr(errorText(ex)); }
  };
  const sansCout = types.filter((t) => t.utilise > 0 && !couts.some((c) => !c.modele && c.type.toLowerCase() === t.nom.toLowerCase()));

  return (
    <div className="card">
      <p className="muted" style={{ marginTop: 0 }}>
        Coût de remplacement estimé, en euros, utilisé par la page Prévisions pour chiffrer le budget. Un montant par type de matériel ;
        pour un modèle précis qui coûte autrement, ajoutez une exception avec sa marque et son modèle (elle l'emporte sur le type).
        Enregistrer à nouveau le même type (ou le même modèle) remplace le montant.
      </p>
      <form className="row" onSubmit={save} style={{ marginBottom: 12 }}>
        <select value={f.type} aria-label="Type de matériel" onChange={(e) => setF({ ...f, type: e.target.value })} required>
          <option value="">Type...</option>
          {types.map((t) => <option key={t.id} value={t.nom}>{t.nom}</option>)}
        </select>
        <input aria-label="Marque (exception)" value={f.marque} maxLength={100} placeholder="Marque (exception)" onChange={(e) => setF({ ...f, marque: e.target.value })} />
        <input aria-label="Modèle (exception)" value={f.modele} maxLength={100} placeholder="Modèle (exception)" onChange={(e) => setF({ ...f, modele: e.target.value })} />
        <input aria-label="Montant en euros" type="number" min="0" max="1000000" step="0.01" style={{ minWidth: 150 }} value={f.montant} placeholder="Montant (EUR)" onChange={(e) => setF({ ...f, montant: e.target.value })} required />
        <button type="submit">Enregistrer</button>
      </form>
      {sansCout.length > 0 && (
        <p className="muted">Types utilisés sans coût : {sansCout.map((t) => t.nom).join(", ")}. Leur matériel n'entre pas dans le budget.</p>
      )}
      <table>
        <thead><tr><th>Type</th><th>Exception (marque / modèle)</th><th>Montant</th><th>Matériels concernés</th><th></th></tr></thead>
        <tbody>
          {couts.map((c) => (
            <tr key={c.id}>
              <td>{c.type}</td>
              <td>{c.modele ? `${c.marque} ${c.modele}` : <span className="muted">tout le type</span>}</td>
              <td>{eur.format(c.montant)}</td>
              <td>{c.utilise}</td>
              <td><ConfirmButton confirmLabel="Confirmer la suppression du coût" onConfirm={() => remove(c)}>Supprimer</ConfirmButton></td>
            </tr>
          ))}
          {couts.length === 0 && <tr><td colSpan={5} className="muted">Aucun coût renseigné.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function MergeTool({ setErr, setMsg }) {
  const [mode, setMode] = useState("marques");
  const [marques, setMarques] = useState([]);
  const [marque, setMarque] = useState("");
  const [rows, setRows] = useState([]);
  const [picked, setPicked] = useState([]);
  const [cible, setCible] = useState("");
  const [apercu, setApercu] = useState(null);

  const loadMarques = () => api.get("/parametres/marques").then(setMarques).catch((e) => setErr(errorText(e)));
  useEffect(() => { loadMarques(); }, []);

  const loadRows = async () => {
    setPicked([]); setCible(""); setApercu(null);
    if (mode === "marques") { setRows(marques); return; }
    if (!marque) { setRows([]); return; }
    try { setRows(await api.get(`/parametres/modeles?marque=${encodeURIComponent(marque)}`)); } catch (ex) { setErr(errorText(ex)); }
  };
  useEffect(() => { loadRows(); }, [mode, marque, marques]);

  const groups = {};
  for (const r of rows) (groups[proche(r.nom)] ||= []).push(r);
  const suspects = Object.values(groups).filter((g) => g.length > 1);

  const select = (g) => {
    setPicked(g.map((x) => x.nom));
    setCible([...g].sort((a, b) => b.count - a.count)[0].nom);
    setApercu(null);
  };
  const toggle = (n) => { setPicked((p) => (p.includes(n) ? p.filter((x) => x !== n) : [...p, n])); setApercu(null); };

  const body = (dry) => ({ sources: picked, cible, apercu: dry, ...(mode === "modeles" ? { marque } : {}) });
  const run = async (dry) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post(`/parametres/${mode}/fusion`, body(dry));
      if (dry) { setApercu(r); return; }
      setMsg(`Fusion terminée : ${r.materiels} matériel(s) rattaché(s) à ${r.cible}.`);
      setPicked([]); setCible(""); setApercu(null);
      if (mode === "marques") loadMarques(); else loadRows();
    } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <div className="card">
      <p className="muted" style={{ marginTop: 0 }}>
        Regroupez les variantes d'une même marque ou d'un même modèle (ex. Dell, DELL, Dell Technologies) sous un nom unique.
        Tout le matériel concerné est mis à jour, en une seule opération.
      </p>
      <div className="row" style={{ marginBottom: 12 }}>
        <button className={mode === "marques" ? "" : "ghost"} onClick={() => { setMode("marques"); setMarque(""); }}>Marques</button>
        <button className={mode === "modeles" ? "" : "ghost"} onClick={() => setMode("modeles")}>Modèles</button>
        {mode === "modeles" && (
          <select value={marque} aria-label="Marque dont regrouper les modèles" onChange={(e) => setMarque(e.target.value)}>
            <option value="">Choisir la marque...</option>
            {marques.map((m) => <option key={m.nom} value={m.nom}>{m.nom} ({m.count})</option>)}
          </select>
        )}
      </div>

      {suspects.length > 0 && (
        <div className="warn" style={{ marginBottom: 12 }}>
          <b>Variantes probables :</b>
          {suspects.map((g, i) => (
            <div key={i} className="row" style={{ marginTop: 6 }}>
              <span>{g.map((x) => `${x.nom} (${x.count})`).join("  /  ")}</span>
              <button className="ghost" onClick={() => select(g)}>Sélectionner</button>
            </div>
          ))}
        </div>
      )}

      <table>
        <thead><tr><th></th><th>{mode === "marques" ? "Marque" : "Modèle"}</th><th>Matériels</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.nom}>
              <td><input type="checkbox" aria-label={`Sélectionner ${r.nom}`} checked={picked.includes(r.nom)} onChange={() => toggle(r.nom)} /></td>
              <td>{r.nom}</td><td>{r.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="muted">{mode === "modeles" && !marque ? "Choisissez une marque." : "Aucune valeur."}</p>}

      {picked.length > 0 && (
        <div style={{ marginTop: 14 }}>
          <label style={{ maxWidth: 360 }}>Nom retenu
            <input value={cible} maxLength={100} onChange={(e) => { setCible(e.target.value); setApercu(null); }} />
          </label>
          <div className="row" style={{ marginTop: 10 }}>
            <button className="ghost" disabled={!cible.trim()} onClick={() => run(true)}>Aperçu</button>
            {apercu && <ConfirmButton confirmLabel={`Fusionner ${apercu.materiels} matériel(s)`} onConfirm={() => run(false)}>Fusionner</ConfirmButton>}
          </div>
          {apercu && (
            <p className="muted">{picked.length} valeur(s) deviendront <b>{apercu.cible}</b> ; {apercu.materiels} matériel(s) concerné(s).</p>
          )}
        </div>
      )}
    </div>
  );
}

function PdfTemplate({ setErr, setMsg }) {
  const [form, setForm] = useState({ organisation: "", mentions: "", pied: "", inclure_acces: false });
  const [logo, setLogo] = useState(null);
  const [apercu, setApercu] = useState(null);
  const [version, setVersion] = useState(0);

  const load = async () => {
    const t = await api.get("/parametres/pdf");
    setForm({ organisation: t.organisation, mentions: t.mentions, pied: t.pied, inclure_acces: !!t.inclure_acces });
    setLogo(t.logo ? await fetchDataUrl("/parametres/pdf/logo") : null);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { fetchDataUrl("/parametres/pdf/apercu?format=png").then(setApercu).catch(() => setApercu(null)); }, [version]);

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try { await api.put("/parametres/pdf", form); setMsg("Modèle enregistré. Il s'applique aux prochains documents."); setVersion((v) => v + 1); } catch (ex) { setErr(errorText(ex)); }
  };

  const upload = (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    setErr(null); setMsg(null);
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await api.post("/parametres/pdf/logo", { image: reader.result });
        setMsg("Logo enregistré.");
        await load();
        setVersion((v) => v + 1);
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };

  const removeLogo = async () => {
    setErr(null); setMsg(null);
    try { await api.del("/parametres/pdf/logo"); setLogo(null); setMsg("Logo supprimé."); setVersion((v) => v + 1); } catch (ex) { setErr(errorText(ex)); }
  };

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return (
    <div>
      <div className="card">
        <p className="muted" style={{ marginTop: 0 }}>
          S'applique à l'accusé de remise, à l'accusé de restitution et au rapport PDF. Chaque document signé conserve le
          modèle en vigueur le jour de la signature (empreinte enregistrée) : modifier ce modèle ne change aucun document existant.
        </p>
        <form className="grid" onSubmit={save}>
          <label>Nom de l'organisation (en-tête)<input value={form.organisation} maxLength={120} onChange={set("organisation")} /></label>
          <label>Pied de page (une ligne)<input value={form.pied} maxLength={300} onChange={set("pied")} /></label>
          <label style={{ gridColumn: "1 / -1" }}>Mentions légales
            <textarea rows={4} value={form.mentions} maxLength={1500} onChange={set("mentions")} />
          </label>
          <label className="check" style={{ gridColumn: "1 / -1" }}>
            <input type="checkbox" checked={form.inclure_acces} onChange={(e) => setForm({ ...form, inclure_acces: e.target.checked })} />
            <span>Inclure les accès applicatifs du salarié dans l'accusé de remise (liste figée au moment de la signature)</span>
          </label>
          <div style={{ alignSelf: "end" }}><button type="submit">Enregistrer</button></div>
        </form>
      </div>

      <div className="card">
        <h2>Logo</h2>
        <p className="muted" style={{ marginTop: 0 }}>PNG ou JPEG, 300 Ko et 1000 x 400 pixels au maximum. L'image est contrôlée et re-encodée par le serveur.</p>
        {logo && <img src={logo} alt="Logo actuel" style={{ maxWidth: 260, maxHeight: 100, display: "block", marginBottom: 10, background: "#fff", border: "1px solid var(--line)" }} />}
        <div className="row">
          <input type="file" accept="image/png,image/jpeg" aria-label="Logo des documents PDF (PNG ou JPEG)" onChange={upload} />
          {logo && <ConfirmButton onConfirm={removeLogo}>Supprimer le logo</ConfirmButton>}
        </div>
      </div>

      <div className="card">
        <h2>Aperçu</h2>
        <p className="muted" style={{ marginTop: 0 }}>Exemplaire factice, non signé, avec le modèle enregistré.</p>
        {apercu && <img src={apercu} alt="Aperçu de l'accusé" className="policy-page" style={{ maxWidth: 520, margin: "0 0 10px" }} />}
        <button className="ghost" onClick={() => downloadFile("/parametres/pdf/apercu?format=pdf", "apercu.pdf")}>Télécharger l'aperçu en PDF</button>
      </div>
    </div>
  );
}

function Etat({ setErr }) {
  const [etat, setEtat] = useState(null);
  useEffect(() => { api.get("/parametres/etat").then(setEtat).catch((e) => setErr(errorText(e))); }, []);
  if (!etat) return <div className="card"><p className="muted">Chargement...</p></div>;
  const c = etat.certificat;
  const chaine = ligneChaine(etat.chaine);
  return (
    <div>
      <div className="card">
        <h2>Certificat de scellement</h2>
        <table>
          <tbody>
            <tr><td>Sujet</td><td>{c.sujet}</td></tr>
            <tr><td>Émetteur</td><td>{c.emetteur} {c.auto_signe && <span className="badge">auto-signé</span>}</td></tr>
            {chaine && (
              <tr><td>Chaîne de certification</td>
                <td>{chaine.alerte && <span className="badge bad">{chaine.etiquette}</span>} {chaine.texte}</td></tr>
            )}
            <tr><td>Validité</td><td>du {c.valide_du} au {c.valide_au} ({c.jours_restants} jours restants)</td></tr>
            <tr><td>Empreinte SHA-256</td><td><code style={{ wordBreak: "break-all" }}>{c.empreinte_sha256}</code></td></tr>
            <tr><td>Autorité de temps</td><td>{etat.autorite_de_temps || "non configurée"}</td></tr>
          </tbody>
        </table>
      </div>
      <div className="card">
        <h2>Réglages de déploiement</h2>
        <table>
          <tbody>
            <tr><td>Signature manuscrite obligatoire</td><td>{etat.signature_manuscrite_obligatoire ? "oui" : "non (simple confirmation acceptée)"}</td></tr>
            <tr><td>Stockage des documents</td><td>{etat.stockage} (voir la page Stockage)</td></tr>
            <tr><td>Import</td><td>{etat.limites.import_mo} Mo, {etat.limites.import_lignes} lignes</td></tr>
            <tr><td>Chartes</td><td>{etat.limites.charte_mo} Mo, {etat.limites.charte_pages} pages</td></tr>
          </tbody>
        </table>
        <p className="muted">
          Ces réglages ne se modifient pas depuis l'interface : ils touchent à la valeur probante des documents et se changent
          par le déploiement (fichier .env, voir SECURITY.md).
        </p>
      </div>
    </div>
  );
}


const SSO_MOTIFS = {
  role: "aucun rôle Kikan (Kikan.IT, Kikan.RH ou Kikan.Demandeur) dans le jeton",
  mfa: "la MFA n'apparaît pas dans le jeton (réglage : exiger la MFA)",
  jeton: "le jeton n'a pas pu être vérifié",
  session: "la connexion a expiré ou a été interrompue",
  idp: "Microsoft a refusé la connexion",
  echange: "l'échange avec Microsoft a échoué",
  reseau: "Microsoft est injoignable depuis le serveur",
  compte: "compte inconnu ou désactivé",
  config: "configuration incohérente",
};

// Connexion Microsoft 365 (SSO) : etat de la configuration, reglages, tests, activation.
function AuthSso({ setErr, setMsg }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);

  const load = async () => {
    const d = await api.get("/auth/sso/admin/etat");
    setData(d);
    setForm(d.reglages);
  };
  useEffect(() => {
    load().catch((e) => setErr(errorText(e)));
    const q = new URLSearchParams(window.location.search);
    if (q.get("sso_test") === "ok") setMsg("Test de connexion réussi : votre identité Microsoft 365 est reconnue avec le rôle informatique.");
    if (q.get("sso_test") === "refuse") setErr("Test de connexion refusé : " + (SSO_MOTIFS[q.get("motif")] || "motif inconnu") + ".");
    if (q.get("sso_test")) window.history.replaceState(null, "", "/parametres");
  }, []);

  const run = async (fn, okMsg) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(r) : okMsg); await load(); } catch (ex) { setErr(errorText(ex)); }
  };

  if (!data || !form) return <div className="card"><p className="muted">Chargement...</p></div>;
  const c = data.config;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const t = data.test;

  return (
    <div>
      <div className="card">
        <h2>État de la connexion Microsoft 365</h2>
        <p>
          <span className={data.actif ? "badge ok" : "badge"}>{data.actif ? "SSO activé" : "SSO désactivé"}</span>{" "}
          <span className={c.configure ? "badge ok" : "badge bad"}>{c.configure ? "environnement configuré" : "environnement incomplet"}</span>
        </p>
        {data.avertissement && <p className="warn">{data.avertissement}</p>}
        <table>
          <tbody>
            <tr><td>Tenant</td><td>{c.tenant || "non renseigné"}</td></tr>
            <tr><td>Identifiant client</td><td>{c.client_id || "non renseigné"}</td></tr>
            <tr><td>Secret du client</td><td>{c.secret_present ? "présent dans .env (jamais affiché)" : "absent"}</td></tr>
            <tr><td>Autorité</td><td>{c.autorite}</td></tr>
            <tr><td>Adresse publique</td><td>{c.public_url || "non renseignée"}</td></tr>
            <tr><td>Adresse de retour à déclarer dans Entra</td><td><code style={{ wordBreak: "break-all" }}>{c.redirect_uri || "-"}</code></td></tr>
          </tbody>
        </table>
        {c.manque.length > 0 && <p className="muted">Variables à renseigner dans <code>.env</code> : {c.manque.join(", ")} (voir docs/SSO.md).</p>}
      </div>

      <div className="card">
        <h2>Réglages</h2>
        <form className="grid" onSubmit={(e) => { e.preventDefault(); run(() => api.put("/auth/sso/admin/reglages", { ...form, ttl: Number(form.ttl) }), "Réglages enregistrés."); }}>
          <label>Connexion par mot de passe (SSO actif)
            <select value={form.mode_local} onChange={set("mode_local")}>
              <option value="secours">Comptes de secours uniquement</option>
              <option value="autorise">Autorisée pour tous les comptes locaux</option>
            </select>
          </label>
          <label>Durée de session (minutes, 30 à 720)
            <input type="number" min={30} max={720} value={form.ttl} onChange={set("ttl")} />
          </label>
          <label>Rôle d'application : informatique<input value={form.role_it} maxLength={100} onChange={set("role_it")} /></label>
          <label>Rôle d'application : RH<input value={form.role_rh} maxLength={100} onChange={set("role_rh")} /></label>
          <label>Rôle d'application : demandeur (portail salarié)<input value={form.role_demandeur || "Kikan.Demandeur"} maxLength={100} onChange={set("role_demandeur")} /></label>
          <label>Expiration du secret client (rappel)<input type="date" value={form.secret_expire} onChange={set("secret_expire")} /></label>
          <label className="check"><input type="checkbox" checked={form.creation_auto} onChange={set("creation_auto")} /><span>Créer automatiquement le compte à la première connexion</span></label>
          <label className="check"><input type="checkbox" checked={form.exiger_mfa} onChange={set("exiger_mfa")} /><span>Exiger que la MFA apparaisse dans le jeton Microsoft</span></label>
          <label className="check"><input type="checkbox" checked={Boolean(form.demandeur_membres_tenant)} onChange={set("demandeur_membres_tenant")} /><span>Autoriser tout membre du tenant (hors invités) dont l'e-mail correspond à un salarié actif</span></label>
          <div style={{ alignSelf: "end" }}><button type="submit">Enregistrer</button></div>
        </form>
        <p className="muted">La durée de session s'applique à toutes les nouvelles connexions (locales et Microsoft 365). Comptes de secours : {data.comptes_secours}.</p>
      </div>

      <div className="card">
        <h2>Tests et activation</h2>
        <div className="row" style={{ marginBottom: 12 }}>
          <button className="ghost" disabled={!c.configure} onClick={() => run(() => api.post("/auth/sso/admin/tester-config", {}), (r) => `Configuration valide : ${r.cles} clé(s) de signature trouvée(s).`)}>
            Tester la configuration
          </button>
          <button className="ghost" disabled={!c.configure} onClick={async () => {
            setErr(null); setMsg(null);
            try { const r = await api.post("/auth/sso/admin/test-start", {}); window.location.href = r.url; } catch (ex) { setErr(errorText(ex)); }
          }}>
            Tester ma connexion Microsoft 365
          </button>
        </div>
        {t && (
          <p className="muted">
            Dernier test : {t.upn} (rôle {t.role}{t.mfa ? ", MFA présente" : ", MFA absente"}), par {t.par}, le {formaterDateHeure(new Date(t.ts * 1000).toISOString())}.
          </p>
        )}
        {!data.actif && data.blocages.length > 0 && (
          <div className="warn" style={{ marginBottom: 12 }}>
            <b>Pour activer le SSO :</b>
            <ul style={{ margin: "6px 0 0 18px" }}>{data.blocages.map((b) => <li key={b}>{b}</li>)}</ul>
          </div>
        )}
        <div className="row">
          {!data.actif && (
            <button disabled={data.blocages.length > 0} onClick={() => run(() => api.post("/auth/sso/admin/activer", {}), "Connexion Microsoft 365 activée.")}>Activer le SSO</button>
          )}
          {data.actif && (
            <ConfirmButton confirmLabel="Confirmer la désactivation" onConfirm={() => run(() => api.post("/auth/sso/admin/desactiver", {}), "Connexion Microsoft 365 désactivée : la connexion par mot de passe est de nouveau ouverte.")}>
              Désactiver le SSO
            </ConfirmButton>
          )}
        </div>
        <p className="muted">
          Une activation demande un test de connexion réussi de votre part (moins de 30 minutes) et au moins un compte local de secours.
          Désactiver le SSO rend immédiatement la connexion par mot de passe à tous les comptes locaux.
        </p>
      </div>

      <AuthLdap setErr={setErr} setMsg={setMsg} />
    </div>
  );
}

// Annuaire Active Directory local (LDAP / LDAPS), reserve au role demandeur (lot G5).
function AuthLdap({ setErr, setMsg }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);

  const load = async () => {
    const d = await api.get("/admin/ldap");
    setData(d);
    setForm(d.reglages);
  };
  useEffect(() => { load().catch(() => {}); }, []);

  if (!data || !form) return null;
  const c = data.config;

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.put("/admin/ldap", form);
      setMsg("Réglages AD/LDAP enregistrés.");
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const testConn = async () => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/admin/ldap/test", {});
      setMsg(`Connexion LDAP réussie (${r.host}, ${r.tls}).`);
    } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <div className="card">
      <h2>Annuaire Active Directory local (LDAP / LDAPS)</h2>
      <p>
        <span className={data.actif ? "badge ok" : "badge"}>{data.actif ? "LDAP activé" : "LDAP désactivé"}</span>{" "}
        <span className={c.configure ? "badge ok" : "badge bad"}>{c.configure ? "environnement configuré" : "environnement incomplet"}</span>
      </p>
      <p className="muted">
        Réservé au rôle <strong>demandeur</strong> (portail salarié). Les serveurs, le mode TLS et le secret de bind se règlent uniquement dans <code>.env</code> (voir <code>docs/AD-LDAP.md</code>).
      </p>
      <table>
        <tbody>
          <tr><td>Serveurs</td><td>{c.hosts?.length ? c.hosts.join(", ") : "non renseignés"}</td></tr>
          <tr><td>Port / TLS</td><td>{c.port} / {c.tls}</td></tr>
          <tr><td>Base DN</td><td>{c.base_dn || "non renseigné"}</td></tr>
          <tr><td>Compte de service (bind DN)</td><td>{c.bind_dn || "non renseigné"} ({c.bind_password_present ? "secret présent dans .env" : "secret absent"})</td></tr>
        </tbody>
      </table>
      {c.manque?.length > 0 && <p className="muted">Variables manquantes dans <code>.env</code> : {c.manque.join(", ")}.</p>}
      <form className="grid" style={{ marginTop: 12 }} onSubmit={save}>
        <label>Attribut de correspondance
          <select value={form.attribut} onChange={(e) => setForm({ ...form, attribut: e.target.value })}>
            <option value="mail">mail</option>
            <option value="userPrincipalName">userPrincipalName</option>
            <option value="sAMAccountName">sAMAccountName</option>
          </select>
        </label>
        <label>Groupe AD autorisé (DN, facultatif)
          <input value={form.groupe_dn} maxLength={500} placeholder="CN=Kikan-Demandeurs,OU=Groupes,DC=exemple,DC=local"
                 onChange={(e) => setForm({ ...form, groupe_dn: e.target.value })} />
        </label>
        <label className="check">
          <input type="checkbox" checked={Boolean(form.actif)} disabled={!c.configure}
                 onChange={(e) => setForm({ ...form, actif: e.target.checked })} />
          <span>Activer l'authentification AD/LDAP pour le portail salarié</span>
        </label>
        <div className="row" style={{ alignSelf: "end" }}>
          <button type="button" className="ghost" disabled={!c.configure} onClick={testConn}>Tester la connexion LDAP</button>
          <button type="submit">Enregistrer</button>
        </div>
      </form>
    </div>
  );
}

const row = { display: "flex", flexDirection: "row", alignItems: "center", gap: 8, margin: "4px 0" };
const num = { width: 70 };

// E-mails : serveur SMTP externe, rappels automatiques et rapport mensuel.
function Courriel({ setErr, setMsg }) {
  const [data, setData] = useState(null);
  const [f, setF] = useState(null);
  const [apercu, setApercu] = useState(null);

  const load = async () => {
    const d = await api.get("/mail/config");
    setData(d);
    setF(d.config);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const run = async (fn, okMsg) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(r) : okMsg); return r; } catch (ex) { setErr(errorText(ex)); }
  };

  if (!data || !f) return <div className="card"><p className="muted">Chargement...</p></div>;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const setN = (k) => (e) => setF({ ...f, [k]: Number(e.target.value) });
  const save = () => run(async () => { const d = await api.put("/mail/config", f); setData(d); setF(d.config); return d; }, "Réglages enregistrés.");
  const summary = (r) => {
    const x = r.resultat || {};
    const parts = Object.entries(x).map(([k, v]) => `${k === "rapport" ? "rapport" : "rappels"} : ${v.envoyes} message(s)${v.erreurs.length ? `, ${v.erreurs.length} erreur(s)` : ""}`);
    return parts.length ? "Exécution terminée - " + parts.join(" ; ") : "Rien à envoyer pour le moment.";
  };

  return (
    <div>
      <div className="card">
        <h2>Serveur de messagerie (SMTP)</h2>
        <p className="muted">
          Kikan n'embarque aucun serveur de messagerie : indiquez celui de votre entreprise. Un serveur interne sans
          authentification ni chiffrement est possible (sécurité « aucune ») ; préférez STARTTLS ou SSL dès qu'il les propose.
        </p>
        <div className="grid">
          <label>Serveur<input value={f.hote} onChange={set("hote")} placeholder="smtp.entreprise.local" /></label>
          <label>Port<input type="number" min="1" max="65535" value={f.port} onChange={setN("port")} /></label>
          <label>Sécurité
            <select value={f.securite} onChange={set("securite")}>
              <option value="aucune">Aucune (réseau interne)</option>
              <option value="starttls">STARTTLS</option>
              <option value="ssl">SSL / TLS</option>
            </select>
          </label>
          <label>Identifiant (si le serveur en exige un)<input value={f.utilisateur} onChange={set("utilisateur")} autoComplete="off" /></label>
          <label>Adresse d'expédition<input value={f.expediteur} onChange={set("expediteur")} placeholder="kikan@entreprise.local" /></label>
          <label>Adresse de liste (en plus des comptes, reçoit tout)<input value={f.liste} onChange={set("liste")} placeholder="informatique@entreprise.local" /></label>
        </div>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.verifier_cert} onChange={set("verifier_cert")} />
          Vérifier le certificat du serveur (STARTTLS et SSL)</label>
        <p className="muted">
          Mot de passe SMTP : {data.mot_de_passe_defini ? <span className="badge ok">défini</span> : <span className="badge">non défini</span>}{" "}
          (variable <code>KIKAN_SMTP_PASSWORD</code> du fichier .env, jamais stocké en base ni affiché).
          {!data.lien_defini && " La variable KIKAN_PUBLIC_URL n'est pas définie : les e-mails n'auront pas de lien vers Kikan."}
        </p>
      </div>

      <div className="card">
        <h2>Rappels automatiques</h2>
        <p className="muted">
          Un récapitulatif par personne et par jour, à l'heure choisie. L'informatique et l'adresse de liste reçoivent tout ; une RH
          ne reçoit que les salariés de son périmètre. Un rappel déjà envoyé n'est renvoyé qu'à l'échéance de relance.
        </p>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.renouv} onChange={set("renouv")} />
          Renouvellements : matériel dont l'échéance tombe dans les <input type="number" min="1" max="730" style={num} value={f.renouv_jours} onChange={setN("renouv_jours")} /> jours
          (informatique, relance tous les 30 jours)</label>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.depart} onChange={set("depart")} />
          Départs à venir : sortie dans les <input type="number" min="1" max="90" style={num} value={f.depart_jours} onChange={setN("depart_jours")} /> jours avec du matériel
          encore détenu (relance chaque semaine)</label>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.nonrestit} onChange={set("nonrestit")} />
          Matériel non restitué après la date de sortie, relance toutes les <input type="number" min="1" max="12" style={num} value={f.nonrestit_sem} onChange={setN("nonrestit_sem")} /> semaine(s)</label>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.besoins} onChange={set("besoins")} />
          Besoins de matériel non traités pour des arrivées dans les <input type="number" min="1" max="90" style={num} value={f.besoins_jours} onChange={setN("besoins_jours")} /> jours
          (informatique, relance chaque semaine)</label>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.purge} onChange={set("purge")} />
          Purge RGPD en retard ou non terminée (informatique), relance toutes les <input type="number" min="1" max="12" style={num} value={f.purge_sem} onChange={setN("purge_sem")} /> semaine(s)</label>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.revue} onChange={set("revue")} />
          Revue des droits d'accès : revue périodique à lancer (7 jours avant l'échéance, puis en retard), échéance de la revue en cours, retraits à confirmer,
          allongement de la période (informatique, relance chaque semaine ; période réglée dans l'onglet Revue des accès)</label>
        <label style={row}>Heure d'envoi :
          <input type="number" min="0" max="23" style={num} value={f.heure} onChange={setN("heure")} /> h (heure du serveur)</label>
      </div>

      <div className="card">
        <h2>Rapport mensuel</h2>
        <p className="muted">
          Un récapitulatif du parc, des remises et restitutions du mois, du matériel non restitué et des renouvellements, envoyé à
          l'informatique et à l'adresse de liste, avec un lien vers les rapports de Kikan.
        </p>
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.rapport} onChange={set("rapport")} />
          Envoyer le rapport chaque mois, à partir du jour <input type="number" min="1" max="28" style={num} value={f.rapport_jour} onChange={setN("rapport_jour")} /></label>
        <label style={row}>Pièce jointe :
          <select style={{ width: "auto" }} value={f.rapport_pj} onChange={set("rapport_pj")}>
            <option value="aucune">Aucune (lien seulement, recommandé)</option>
            <option value="xlsx">Excel (détentions par salarié)</option>
            <option value="pdf">PDF (détentions par salarié)</option>
          </select></label>
      </div>

      <div className="card">
        <label style={row}><input type="checkbox" style={{ width: "auto" }} checked={f.actif} onChange={set("actif")} />
          <strong>Activer l'envoi d'e-mails</strong></label>
        <div className="row" style={{ marginTop: 8 }}>
          <button onClick={save}>Enregistrer</button>
          <button className="ghost" onClick={() => run(() => api.post("/mail/test", {}), (r) => `Message de test envoyé à ${r.destinataire}.`)}>
            Envoyer un e-mail de test</button>
          <button className="ghost" onClick={async () => { const r = await run(() => api.get("/mail/apercu")); if (r) setApercu(r); }}>
            Voir ce qui serait envoyé</button>
          <ConfirmButton confirmLabel="Confirmer l'envoi" onConfirm={async () => { await run(() => api.post("/mail/executer", { rappels: true, rapport: false }), summary); load(); }}>
            Envoyer les rappels maintenant</ConfirmButton>
          <ConfirmButton confirmLabel="Confirmer l'envoi" onConfirm={async () => { await run(() => api.post("/mail/executer", { rappels: false, rapport: true }), summary); load(); }}>
            Envoyer le rapport maintenant</ConfirmButton>
        </div>
        <p className="muted">
          Le test est envoyé à l'e-mail de votre compte (page Comptes), à défaut à l'adresse de liste. Enregistrez avant de tester.
          {" "}Dernière exécution : {data.derniere_execution ? data.derniere_execution.replace("T", " ") : "jamais"}
          {data.dernier_resultat ? ` (${data.dernier_resultat})` : ""}.
        </p>
        {data.derniere_erreur && <p className="err">Dernière erreur : {data.derniere_erreur}</p>}
      </div>

      {apercu && (
        <div className="card">
          <h2>Aperçu des envois</h2>
          {apercu.rappels.length === 0 ? <p className="muted">Aucun rappel à envoyer pour le moment.</p> : (
            <table>
              <thead><tr><th>Destinataire</th><th>Renouvellements</th><th>Départs</th><th>Non restitué</th><th>Besoins</th><th>Purge RGPD</th><th>Revue des accès</th></tr></thead>
              <tbody>{apercu.rappels.map((d) => (
                <tr key={d.destinataire}><td>{d.destinataire}</td><td>{d.elements.renouv || 0}</td><td>{d.elements.depart || 0}</td><td>{d.elements.nonrestit || 0}</td><td>{d.elements.besoins || 0}</td><td>{d.elements.purge || 0}</td><td>{d.elements.revue || 0}</td></tr>
              ))}</tbody>
            </table>
          )}
          <p className="muted">Rapport mensuel : {apercu.rapport.length ? apercu.rapport.join(", ") : "aucun destinataire (renseignez l'e-mail d'un compte informatique ou l'adresse de liste)"}.</p>
        </div>
      )}
    </div>
  );
}

const fmtDate = (d) => formaterDateHeure(d, "jamais");

// Jetons de l'API d'integration (/v1) : un outil externe pousse du materiel et des salaries vers Kikan.
function JetonsApi({ setErr, setMsg }) {
  const emptyForm = { nom: "", source: "api", droits: DROITS_PAR_DEFAUT, globale: false, strict: true, entites: [], jours: 90, usage: "outil", roles: [] };
  const assistant = (f) => f.usage === "assistant";
  const [tokens, setTokens] = useState([]);
  const [entites, setEntites] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [secret, setSecret] = useState(null);
  const [copied, setCopied] = useState(false);
  const confirm = useConfirm();

  const load = async () => {
    const [t, e] = await Promise.all([api.get("/integrations/tokens"), api.get("/entites")]);
    setTokens(t); setEntites(e);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const toggle = (key, value) => setForm((f) => ({ ...f, [key]: f[key].includes(value) ? f[key].filter((x) => x !== value) : [...f[key], value] }));

  const create = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/integrations/tokens", {
        nom: form.nom, source: form.source, droits: droitsUtilisables(form.droits, form.usage), portee_globale: form.globale, mode_strict: assistant(form) || form.strict,
        entites: form.globale ? [] : form.entites, jours: Number(form.jours) || 90,
        usage: form.usage, roles_delegants: assistant(form) ? form.roles : [],
      });
      setSecret({ nom: r.nom, jeton: r.jeton }); setCopied(false);
      setForm(emptyForm);
      setMsg(`Jeton « ${r.nom} » créé.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const revoke = async (t) => {
    setErr(null); setMsg(null);
    try { await api.post(`/integrations/tokens/${t.id}/revoquer`, {}); setMsg(`Jeton « ${t.nom} » révoqué.`); await load(); } catch (ex) { setErr(errorText(ex)); }
  };

  // Le serveur reste seul juge (role informatique) ; la confirmation evite un passage en souple par megarde.
  const changeMode = async (t) => {
    const versStrict = !t.mode_strict;
    if (!(await confirm(confirmationMode(t.nom, versStrict)))) return;
    setErr(null); setMsg(null);
    try {
      await api.put(`/integrations/tokens/${t.id}/mode`, { mode_strict: versStrict });
      setMsg(`Jeton « ${t.nom} » passe en mode ${cleMode(versStrict)}.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Sens unique outil -> assistant : la personne choisit les roles qui pourront deleguer ; le serveur impose le mode strict.
  const exigerValidation = async (t) => {
    const bilan = bilanConversion(t.droits);
    if (!bilan.possible) { setMsg(null); setErr(CONVERSION_SANS_DROIT); return; }
    const choix = { roles: ["rh"] };
    const opts = confirmationUsage(t.nom, !t.mode_strict, bilan.perdus);
    const ok = await confirm({
      ...opts,
      details: (
        <fieldset style={{ border: 0, padding: 0, margin: "8px 0 0" }}>
          <legend>Personnes qui pourront confier une conversation à cet assistant :</legend>
          {ROLES_DELEGANTS.map(([r, l]) => (
            <label key={r} style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}>
              <input type="checkbox" style={{ width: "auto" }} defaultChecked={choix.roles.includes(r)}
                     onChange={(e) => { choix.roles = e.target.checked ? [...choix.roles, r] : choix.roles.filter((x) => x !== r); }} /> {l}
            </label>
          ))}
        </fieldset>
      ),
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    if (!choix.roles.length) { setErr("Choisissez au moins un rôle autorisé à confier une conversation à cet assistant."); return; }
    try {
      await api.put(`/integrations/tokens/${t.id}/usage`, { usage: "assistant", roles_delegants: choix.roles });
      setMsg(`Jeton « ${t.nom} » : validation humaine exigée (assistant).`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(secret.jeton); setCopied(true); } catch { setErr("Copie impossible : sélectionnez le jeton à la main."); }
  };
  const scope = (t) => (t.portee_globale ? "Toute l'organisation" : t.entites.map((id) => entites.find((e) => e.id === id)?.nom || "?").join(", "));
  const etat = (t) => (!t.actif ? <span className="badge bad">révoqué</span> : t.expire ? <span className="badge bad">expiré</span> : <span className="badge ok">actif</span>);

  return (
    <div>
      {secret && (
        <div className="card" role="alert">
          <h2>Jeton « {secret.nom} »</h2>
          <p>Copiez-le maintenant : il ne sera <strong>plus jamais affiché</strong> (Kikan n'en garde que l'empreinte).</p>
          <p><code style={{ wordBreak: "break-all", fontSize: 15 }}>{secret.jeton}</code></p>
          <div className="row">
            <button onClick={copy}>{copied ? "Copié" : "Copier"}</button>
            <button className="ghost" onClick={() => setSecret(null)}>J'ai noté le jeton, fermer</button>
          </div>
        </div>
      )}

      <div className="card">
        <h2>Jetons d'accès à l'API</h2>
        <p className="muted">
          Un jeton permet à un outil externe (inventaire, script...) d'envoyer du matériel et des salariés vers Kikan par
          l'API <code>/api/v1</code>, sans compte humain. Droits et périmètre limités, expiration obligatoire, révocable à tout
          moment. L'API ne supprime jamais rien et ne crée pas de remises signées (voir docs/API.md).
        </p>
        <form onSubmit={create}>
          <div className="grid">
            <label>Nom du jeton<input value={form.nom} minLength={3} maxLength={60} required placeholder="ex. Inventaire GLPI"
                                      onChange={(e) => setForm({ ...form, nom: e.target.value })} /></label>
            <label>Système d'origine (identifiant court)<input value={form.source} pattern={MOTIF_SOURCE_JETON} required
                                      onChange={(e) => setForm({ ...form, source: e.target.value })} /></label>
            <label>Durée de validité (jours, 730 au plus)<input type="number" min="1" max="730" value={form.jours}
                                      onChange={(e) => setForm({ ...form, jours: e.target.value })} /></label>
          </div>
          <fieldset style={{ border: 0, padding: 0, margin: "10px 0" }} aria-describedby="aide-usage">
            <legend><strong>Usage du jeton</strong></legend>
            {["outil", "assistant"].map((u) => (
              <label key={u} style={{ display: "flex", flexDirection: "row", alignItems: "flex-start", gap: 6, margin: "2px 0" }}>
                <input type="radio" name="usage-jeton" style={{ width: "auto" }} checked={form.usage === u}
                       onChange={() => setForm(formulairePourUsage(form, u))} />
                <span><strong>{USAGES[u].titre}</strong> : {USAGES[u].aide}</span>
              </label>
            ))}
            {assistant(form) && (
              <div style={{ marginLeft: 22 }}>
                <p style={{ margin: "6px 0 2px" }}>Personnes qui peuvent confier une conversation à cet assistant :</p>
                {ROLES_DELEGANTS.map(([r, l]) => (
                  <label key={r} style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}>
                    <input type="checkbox" style={{ width: "auto" }} checked={form.roles.includes(r)} onChange={() => toggle("roles", r)} /> {l}
                  </label>
                ))}
              </div>
            )}
            <p id="aide-usage" className="muted" style={{ margin: "0 0 0 22px" }}>{assistant(form) ? AIDE_ASSISTANT : AIDE_SENS_UNIQUE}</p>
          </fieldset>
          <strong>Droits</strong>
          <div>
            {DROITS_API.map(([k, l]) => (
              <label key={k} style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}>
                <input type="checkbox" style={{ width: "auto" }} checked={form.droits.includes(k)} onChange={() => toggle("droits", k)}
                       disabled={droitImpossible(k, form.usage)} aria-describedby={k === "referentiels_lecture" ? "aide-referentiels" : undefined} /> {libelleDroit(k, l, form.usage)}
              </label>
            ))}
            <p id="aide-referentiels" className="muted" style={{ margin: "0 0 0 22px" }}>{AIDE_REFERENTIELS}</p>
          </div>
          <fieldset style={{ border: 0, padding: 0, margin: "10px 0" }} aria-describedby="aide-mode">
            <legend><strong>Valeurs hors référentiel</strong></legend>
            {["strict", "souple"].map((m) => (
              <label key={m} title={MODES[m].aide} style={{ display: "flex", flexDirection: "row", alignItems: "flex-start", gap: 6, margin: "2px 0" }}>
                <input type="radio" name="mode-jeton" style={{ width: "auto" }} checked={cleMode(assistant(form) || form.strict) === m}
                       disabled={assistant(form) && m === "souple"} onChange={() => setForm({ ...form, strict: m === "strict" })} />
                <span><strong>{MODES[m].titre}</strong> : {MODES[m].aide}{assistant(form) && m === "souple" ? ` (${SOUPLE_INTERDIT})` : ""}</span>
              </label>
            ))}
            <p id="aide-mode" className="muted" style={{ margin: "0 0 0 22px" }}>{AIDE_MODIFICATION}</p>
          </fieldset>
          <strong>Périmètre</strong>
          <label style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}>
            <input type="checkbox" style={{ width: "auto" }} checked={form.globale} onChange={(e) => setForm({ ...form, globale: e.target.checked })} />
            Toute l'organisation
          </label>
          {!form.globale && (
            <div style={{ columns: 2, marginLeft: 20 }}>
              {entites.map((e) => (
                <label key={e.id} style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: 6, margin: "2px 0" }}>
                  <input type="checkbox" style={{ width: "auto" }} checked={form.entites.includes(e.id)} onChange={() => toggle("entites", e.id)} /> {e.nom}
                </label>
              ))}
            </div>
          )}
          <div style={{ marginTop: 10 }}><button type="submit" disabled={!creationPossible(form)}>Créer le jeton</button></div>
        </form>
      </div>

      <div className="card">
        {tokens.length === 0 ? <p className="muted">Aucun jeton.</p> : (
          <table>
            <thead><tr><th>Nom</th><th>Début</th><th>Système</th><th>Droits</th><th>Mode</th><th>Usage</th><th>Périmètre</th><th>Expire le</th><th>Dernière utilisation</th><th>État</th><th></th></tr></thead>
            <tbody>
              {tokens.map((t) => (
                <tr key={t.id}>
                  <td>{t.nom}</td>
                  <td><code>{t.prefixe}...</code></td>
                  <td>{t.source}</td>
                  <td>{libelleDroits(t.droits)}</td>
                  <td>
                    <span className={`badge ${t.mode_strict ? "ok" : "warn"}`} title={MODES[cleMode(t.mode_strict)].aide}>{cleMode(t.mode_strict)}</span>
                    {t.actif && !(t.usage === "assistant" && t.mode_strict) && (
                      <div style={{ marginTop: 4 }}>
                        <button type="button" className="ghost" style={{ whiteSpace: "nowrap" }} onClick={() => changeMode(t)}>
                          {t.mode_strict ? "Passer en souple" : "Passer en strict"}
                        </button>
                      </div>
                    )}
                  </td>
                  <td>
                    {t.usage === "assistant" ? (
                      <>
                        <span className="badge info" title={USAGES.assistant.aide}>assistant</span>
                        <div className="muted" style={{ fontSize: 12 }}>délégué par : {libelleRoles(t.roles_delegants)}</div>
                      </>
                    ) : (
                      <>
                        <span className="badge" title={USAGES.outil.aide}>outil</span>
                        {t.actif && (
                          <div style={{ marginTop: 4 }}>
                            <button type="button" className="ghost" style={{ whiteSpace: "nowrap" }} onClick={() => exigerValidation(t)}>Exiger la validation humaine</button>
                          </div>
                        )}
                      </>
                    )}
                  </td>
                  <td>{scope(t)}</td>
                  <td>{formaterDate(t.expire_le)}</td>
                  <td>{fmtDate(t.derniere_utilisation)}{t.utilisations ? ` (${t.utilisations})` : ""}</td>
                  <td>{etat(t)}</td>
                  <td>{t.actif && <ConfirmButton confirmLabel="Confirmer la révocation" onConfirm={() => revoke(t)}>Révoquer</ConfirmButton>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="muted" style={{ fontSize: 12 }}>{AIDE_SENS_UNIQUE}</p>
      </div>
    </div>
  );
}

// Integrations : jetons d'API et connecteurs.
function Integrations({ setErr, setMsg }) {
  return (
    <div>
      <Glpi setErr={setErr} setMsg={setMsg} />
      <JetonsApi setErr={setErr} setMsg={setMsg} />
    </div>
  );
}

function TicketsSettings({ setErr, setMsg }) {
  const [cfg, setCfg] = useState({
    cloture_auto_jours: 7,
    delais_cibles_heures: { critique: 4, haute: 24, moyenne: 72, faible: 120 },
    pj_taille_max_mio: 5,
    pj_plafond_global_mio: 2048,
  });
  const [natures, setNatures] = useState([]);
  const [nouvelle, setNouvelle] = useState({ code: "", libelle: "", signale_securite: false, ordre: 90 });

  const load = async () => {
    const [p, n] = await Promise.all([api.get("/parametres/tickets"), api.get("/tickets/natures?inclure_inactives=true")]);
    setCfg(p);
    setNatures(n || []);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const saveCfg = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      const r = await api.put("/parametres/tickets", {
        cloture_auto_jours: Number(cfg.cloture_auto_jours),
        delais_cibles_heures: Object.fromEntries(
          Object.entries(cfg.delais_cibles_heures).map(([k, v]) => [k, Number(v)])
        ),
        pj_taille_max_mio: Number(cfg.pj_taille_max_mio ?? 5),
        pj_plafond_global_mio: Number(cfg.pj_plafond_global_mio ?? 2048),
      });
      setCfg(r);
      setMsg("Paramètres tickets enregistrés.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const toggleNature = async (n, patch) => {
    setErr(null); setMsg(null);
    try {
      await api.put(`/tickets/natures/${n.id}`, patch);
      await load();
      setMsg("Nature mise à jour.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const addNature = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.post("/tickets/natures", { ...nouvelle, ordre: Number(nouvelle.ordre) });
      setNouvelle({ code: "", libelle: "", signale_securite: false, ordre: 90 });
      await load();
      setMsg("Nature ajoutée.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card">
        <h2>Clôture automatique et délais cibles indicatifs</h2>
        <p className="muted">Les délais cibles sont en heures calendaires (indicatifs). La clôture automatique (0 = désactivée) ne s'applique jamais aux tickets de sécurité.</p>
        <form className="grid" onSubmit={saveCfg}>
          <label>Clôture automatique après résolution (jours, 0 = désactivée)
            <input type="number" min="0" max="90" value={cfg.cloture_auto_jours}
              onChange={(e) => setCfg({ ...cfg, cloture_auto_jours: e.target.value })} />
          </label>
          <label>Taille max par pièce jointe (1 à 10 Mio)
            <input type="number" min="1" max="10" value={cfg.pj_taille_max_mio ?? 5}
              onChange={(e) => setCfg({ ...cfg, pj_taille_max_mio: e.target.value })} />
          </label>
          <label>Plafond global pièces jointes (Mio sur /archive)
            <input type="number" min="10" max="51200" value={cfg.pj_plafond_global_mio ?? 2048}
              onChange={(e) => setCfg({ ...cfg, pj_plafond_global_mio: e.target.value })} />
          </label>
          <div />
          {["critique", "haute", "moyenne", "faible"].map((c) => (
            <label key={c}>Délai cible {c} (heures)
              <input type="number" min="1" max="720" value={cfg.delais_cibles_heures[c] ?? ""}
                onChange={(e) => setCfg({ ...cfg, delais_cibles_heures: { ...cfg.delais_cibles_heures, [c]: e.target.value } })} />
            </label>
          ))}
          <div className="row" style={{ gridColumn: "1 / -1" }}>
            <button type="submit">Enregistrer</button>
          </div>
        </form>
      </div>

      <div className="card">
        <h2>Catalogue des natures de tickets</h2>
        <table>
          <thead><tr><th>Code</th><th>Libellé</th><th>Auto-sécurité</th><th>Actif</th></tr></thead>
          <tbody>
            {natures.map((n) => (
              <tr key={n.id}>
                <td><code>{n.code}</code></td>
                <td>{n.libelle}</td>
                <td><input type="checkbox" aria-label={`Auto-sécurité : ${n.libelle}`} checked={n.signale_securite} onChange={(e) => toggleNature(n, { signale_securite: e.target.checked })} /></td>
                <td><input type="checkbox" aria-label={`Actif : ${n.libelle}`} checked={n.actif} onChange={(e) => toggleNature(n, { actif: e.target.checked })} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <form className="grid" onSubmit={addNature} style={{ marginTop: 14 }}>
          <label>Nouveau code (snake_case)
            <input value={nouvelle.code} onChange={(e) => setNouvelle({ ...nouvelle, code: e.target.value })} placeholder="ex: telephonie" required />
          </label>
          <label>Libellé
            <input value={nouvelle.libelle} onChange={(e) => setNouvelle({ ...nouvelle, libelle: e.target.value })} placeholder="Téléphonie" required />
          </label>
          <label className="check">
            <input type="checkbox" checked={nouvelle.signale_securite} onChange={(e) => setNouvelle({ ...nouvelle, signale_securite: e.target.checked })} />
            Coche le signalement de sécurité d'office
          </label>
          <div className="row"><button type="submit">Ajouter la nature</button></div>
        </form>
      </div>
    </div>
  );
}

export default function Parametres() {
  const [tab, setTab] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("sso_test")) return "auth";
    return TABS.some(([k]) => k === params.get("onglet")) ? params.get("onglet") : "types";
  });
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const go = (t) => { setTab(t); setErr(null); setMsg(null); };

  return (
    <div>
      <h1>Paramétrage</h1>
      <div className="row" style={{ marginBottom: 14 }}>
        {TABS.map(([k, label]) => <button key={k} className={tab === k ? "" : "ghost"} onClick={() => go(k)}>{label}</button>)}
      </div>
      <Feedback err={err} msg={msg} />
      {tab === "types" && (
        <ListEditor kind="types" label="Type" setErr={setErr} setMsg={setMsg}
          help="Types proposés dans le formulaire matériel. La liste s'enrichit aussi à la saisie et à l'import ; renommer un type met à jour tout le matériel concerné." />
      )}
      {tab === "categories-besoin" && (
        <>
        <ListEditor kind="categories-besoin" label="Catégorie" setErr={setErr} setMsg={setMsg}
          help="Cases à cocher du formulaire d'entrée (souhaits des RH) et menus de la page Besoins (informatique). Une catégorie décrit un usage (ex. PC portable avec pavé numérique, Smartphone Apple), jamais une marque ni un modèle : l'informatique choisit le matériel précis à la remise. Désactiver une catégorie la retire des choix sans toucher aux besoins existants." />
        <Gammes setErr={setErr} setMsg={setMsg} />
        </>
      )}
      {tab === "services" && (
        <ListEditor kind="services" label="Service" setErr={setErr} setMsg={setMsg}
          help="Services proposés dans la fiche salarié (liste commune à toutes les entités). Renommer un service met à jour toutes les fiches concernées." />
      )}
      {tab === "postes" && <ParametresPostes setErr={setErr} setMsg={setMsg} />}
      {tab === "apparence" && <Apparence setErr={setErr} setMsg={setMsg} />}
      {tab === "couts" && <Couts setErr={setErr} setMsg={setMsg} />}
      {tab === "marques" && <MergeTool setErr={setErr} setMsg={setMsg} />}
      {tab === "tickets" && <TicketsSettings setErr={setErr} setMsg={setMsg} />}
      {tab === "revue-acces" && <ParametresRevue setErr={setErr} setMsg={setMsg} />}
      {tab === "pdf" && <PdfTemplate setErr={setErr} setMsg={setMsg} />}
      {tab === "mail" && <Courriel setErr={setErr} setMsg={setMsg} />}
      {tab === "integrations" && <Integrations setErr={setErr} setMsg={setMsg} />}
      {tab === "auth" && <AuthSso setErr={setErr} setMsg={setMsg} />}
      {tab === "etat" && <Etat setErr={setErr} />}
    </div>
  );
}
