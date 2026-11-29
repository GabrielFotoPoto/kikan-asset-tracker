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
import { api, downloadFile, errorText, postForm } from "../api.js";
import ConfirmButton from "../components/ConfirmButton.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { BOM_UTF8 } from "../fichiers.js";

// Enregistre un texte (CSV) sur le poste, avec BOM pour une ouverture directe dans Excel.
function saveCsv(filename, text) {
  const blob = new Blob([BOM_UTF8, text], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const cell = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;

// Import CSV : simulation (rien n'est ecrit), puis import reel du meme fichier, tout ou rien.
export default function Import() {
  const [specs, setSpecs] = useState([]);
  const [kind, setKind] = useState("entites");
  const [file, setFile] = useState(null);
  const [fileKey, setFileKey] = useState(0);
  const [report, setReport] = useState(null);
  const [final, setFinal] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  useEffect(() => { api.get("/import/specs").then(setSpecs).catch((e) => setErr(errorText(e))); }, []);

  const spec = specs.find((s) => s.kind === kind);
  const next = specs.find((s) => s.ordre === (spec?.ordre || 0) + 1);

  const reset = (newKind) => {
    if (newKind) setKind(newKind);
    setFile(null); setReport(null); setFinal(null); setErr(null);
    setFileKey((k) => k + 1);
  };

  const simulate = async (f) => {
    setFile(f); setReport(null); setFinal(null); setErr(null);
    if (!f) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", f);
      setReport(await postForm(`/import/${kind}?dry_run=true`, form));
    } catch (ex) { setErr(errorText(ex)); } finally { setBusy(false); }
  };

  const importReal = async () => {
    setErr(null); setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      setFinal(await postForm(`/import/${kind}?strict=true&attendu=${report.sha256}`, form));
    } catch (ex) { setErr(errorText(ex)); } finally { setBusy(false); }
  };

  const exportErrors = () => {
    const lines = ["ligne;message", ...report.errors.map((e) => `${e.ligne};${cell(e.message)}`)];
    saveCsv(`erreurs_${kind}.csv`, lines.join("\r\n") + "\r\n");
  };

  const r = final || report;
  const clean = report && report.errors_total === 0 && report.imported > 0;

  return (
    <div>
      <h1>Import CSV</h1>
      <p className="muted">
        Reprise de l'existant. Le fichier est d'abord <b>simulé</b> : rien n'est écrit tant que vous ne confirmez pas.
        L'import ne fait que créer ; un élément déjà présent est ignoré. S'il reste une erreur, rien n'est importé.
      </p>
      <Feedback err={err} />

      <div className="card">
        <h2>1. Type de fichier</h2>
        <p className="muted" style={{ marginTop: 0 }}>Ordre conseillé (chaque étape dépend des précédentes) :</p>
        <div className="row" style={{ marginBottom: 8 }}>
          {specs.map((s) => (
            <button key={s.kind} className={s.kind === kind ? "" : "ghost"} onClick={() => reset(s.kind)}>
              {s.ordre}. {s.titre}
            </button>
          ))}
        </div>
        {spec && (
          <>
            <p>{spec.description}</p>
            <table>
              <thead><tr><th>Colonne</th><th>Obligatoire</th><th>Contenu attendu</th></tr></thead>
              <tbody>
                {spec.colonnes.map((c) => (
                  <tr key={c.nom}><td><code>{c.nom}</code></td><td>{c.obligatoire ? "oui" : "non"}</td><td>{c.aide}</td></tr>
                ))}
              </tbody>
            </table>
            <div className="row" style={{ marginTop: 12 }}>
              <button className="ghost" onClick={() => downloadFile(`/import/modeles/${kind}?format=xlsx`, `${kind}.xlsx`)}>
                Télécharger le modèle Excel
              </button>
              <button className="ghost" onClick={() => downloadFile(`/import/modeles/${kind}`, `${kind}.csv`)}>
                Télécharger le modèle CSV
              </button>
              <span className="muted">
                Excel (.xlsx, première feuille visible) ou CSV (UTF-8 ou Windows-1252, séparateur ; ou , détectés automatiquement).
              </span>
            </div>
          </>
        )}
      </div>

      <div className="card">
        <h2>2. Fichier et simulation</h2>
        <input key={fileKey} type="file" accept=".xlsx,.csv,.txt,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" disabled={busy}
               aria-label="Fichier à importer (XLSX ou CSV)"
               onChange={(e) => simulate(e.target.files[0] || null)} />
        {busy && !final && <p className="muted">Simulation en cours...</p>}
      </div>

      {r && (
        <div className="card">
          <h2>{final ? "3. Import terminé" : "3. Résultat de la simulation"}</h2>
          <div className="row" style={{ marginBottom: 10 }}>
            <span className="badge">Lignes lues : {r.total}</span>
            <span className="badge ok">{final ? "Créées" : "À créer"} : {r.imported}</span>
            <span className="badge">Ignorées : {r.skipped}</span>
            <span className={r.errors_total ? "badge bad" : "badge"}>Erreurs : {r.errors_total}</span>
          </div>
          <p className="muted" style={{ marginTop: 0 }}>
            {r.feuille
              ? `Classeur Excel, feuille \u00ab ${r.feuille} \u00bb${r.feuilles_ignorees ? ` (${r.feuilles_ignorees} autre(s) feuille(s) ignorée(s))` : ""}.`
              : `Encodage ${r.encodage}, séparateur ${r.separateur === ";" ? "point-virgule" : "virgule"}.`}
          </p>
          {r.mention_encodage && <p className="warn">{r.mention_encodage}</p>}
          {r.colonnes_ignorees?.length > 0 && (
            <p className="warn">Colonnes non reconnues, ignorées : {r.colonnes_ignorees.join(", ")}.</p>
          )}

          {r.errors_total > 0 && (
            <>
              <h3>Erreurs à corriger dans le fichier</h3>
              <table>
                <thead><tr><th>Ligne</th><th>Problème</th></tr></thead>
                <tbody>{r.errors.map((e, i) => <tr key={i}><td>{e.ligne}</td><td>{e.message}</td></tr>)}</tbody>
              </table>
              {r.errors_total > r.errors.length && (
                <p className="muted">Seules les {r.errors.length} premières erreurs sont affichées ({r.errors_total} au total).</p>
              )}
            </>
          )}

          {r.lignes.length > 0 && (
            <details style={{ marginTop: 10 }}>
              <summary>Détail ligne par ligne ({r.lignes.length}{r.tronque ? "+" : ""})</summary>
              <table>
                <thead><tr><th>Ligne</th><th>Action</th><th>Détail</th></tr></thead>
                <tbody>
                  {r.lignes.map((l, i) => (
                    <tr key={i}><td>{l.ligne}</td><td>{l.action === "creer" ? (final ? "créée" : "sera créée") : "ignorée"}</td><td>{l.message}</td></tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}

          <div className="row" style={{ marginTop: 14 }}>
            {!final && (
              <button onClick={importReal} disabled={busy || !clean}>
                {busy ? "Import en cours..." : `Importer pour de bon (${report.imported})`}
              </button>
            )}
            {!final && r.errors_total > 0 && <button className="ghost" onClick={exportErrors}>Télécharger les erreurs (CSV)</button>}
            {final && next && <button onClick={() => reset(next.kind)}>Étape suivante : {next.titre}</button>}
            <button className="ghost" onClick={() => reset()}>{final ? "Nouvel import" : "Recommencer"}</button>
          </div>
          {!final && r.errors_total > 0 && (
            <p className="muted">Corrigez le fichier, puis déposez-le à nouveau : l'import reste bloqué tant qu'il y a des erreurs.</p>
          )}
          {!final && r.errors_total === 0 && r.imported === 0 && (
            <p className="muted">Rien à importer : tous les éléments existent déjà.</p>
          )}
        </div>
      )}
      <ImportsRecents refresh={final} />
    </div>
  );
}

// Imports deja realises : chacun s'annule tant que rien de ce qu'il a cree n'est utilise ailleurs.
function ImportsRecents({ refresh }) {
  const [lots, setLots] = useState([]);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const load = () => api.get("/import/lots?limit=15").then(setLots).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, [refresh]);

  const undo = async (lot) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post(`/import/lots/${lot.id}/annuler`, {});
      setMsg(`Import annulé : ${r.supprimes} ligne(s) supprimée(s).`);
    } catch (e) { setErr(errorText(e)); }
    load();
  };
  if (lots.length === 0) return null;
  const fmt = (d) => String(d || "").replace("T", " ").slice(0, 16);
  return (
    <div className="card">
      <h2>Imports réalisés</h2>
      <p className="muted">Un import peut être annulé tant que rien de ce qu'il a créé n'est utilisé ailleurs (salarié avec du matériel, actif remis, entité utilisée...). L'annulation est tout ou rien.</p>
      <Feedback err={err} msg={msg} />
      <table>
        <thead><tr><th>Date</th><th>Type</th><th>Lignes créées</th><th>Par</th><th>État</th><th></th></tr></thead>
        <tbody>
          {lots.map((l) => (
            <tr key={l.id}>
              <td>{fmt(l.cree_le)}</td><td>{l.titre}</td><td>{l.nb_creees}</td><td>{l.cree_par || "-"}</td>
              <td>{l.statut === "annule" ? <span className="badge bad">annulé le {fmt(l.annule_le)}</span> : <span className="badge ok">actif</span>}</td>
              <td>{l.statut === "actif" && <ConfirmButton confirmLabel="Confirmer l'annulation" onConfirm={() => undo(l)}>Annuler cet import</ConfirmButton>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
