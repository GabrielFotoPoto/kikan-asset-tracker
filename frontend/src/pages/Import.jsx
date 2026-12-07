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
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { BOM_UTF8 } from "../fichiers.js";
import { compter, pluriel } from "../format.js";
import { actionLigneImport, etatLotImport, formatFichierImport, horodatage, lignesNumerotees } from "../pilotage.js";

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

const COLONNES_SPEC = [
  { cle: "nom", titre: "Colonne", rendu: (c) => <code className="k-id">{c.nom}</code> },
  { cle: "obligatoire", titre: "Obligatoire", rendu: (c) => (c.obligatoire ? "Oui" : "Non") },
  { cle: "aide", titre: "Contenu attendu" },
];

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
      <div className="k-entete-page">
        <h1>Import CSV</h1>
      </div>
      <p className="k-intro">
        Reprise de l'existant. Le fichier est d'abord <strong>simulé</strong> : rien n'est écrit tant que vous ne confirmez pas.
        L'import ne fait que créer ; un élément déjà présent est ignoré. S'il reste une erreur, rien n'est importé.
      </p>
      <Feedback err={err} />

      <section className="card" aria-labelledby="titre-import-type">
        <h2 id="titre-import-type">1. Type de fichier</h2>
        <div className="k-filtres">
          <Champ libelle="Type de fichier" element="select" value={kind} onChange={(e) => reset(e.target.value)}
                 aide="Ordre conseillé : chaque étape dépend des précédentes." className="k-filtre-large">
            {specs.map((s) => <option key={s.kind} value={s.kind}>{s.ordre}. {s.titre}</option>)}
          </Champ>
        </div>
        {spec && (
          <div className="k-pile k-espace-haut">
            <p>{spec.description}</p>
            <Tableau legende={`Colonnes attendues : ${spec.titre}`} colonnes={COLONNES_SPEC} lignes={spec.colonnes} cleLigne={(c) => c.nom} empilable />
            <div className="k-rangee">
              <Bouton onClick={() => downloadFile(`/import/modeles/${kind}?format=xlsx`, `${kind}.xlsx`)}>Télécharger le modèle Excel</Bouton>
              <Bouton onClick={() => downloadFile(`/import/modeles/${kind}`, `${kind}.csv`)}>Télécharger le modèle CSV</Bouton>
            </div>
            <p className="k-aide">Excel (.xlsx, première feuille visible) ou CSV (UTF-8 ou Windows-1252, séparateur ; ou , détectés automatiquement).</p>
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="titre-import-fichier">
        <h2 id="titre-import-fichier">2. Fichier et simulation</h2>
        <div className="k-rangee">
          <label className={`k-btn k-btn-principal k-depot${busy ? " k-depot-occupe" : ""}`}>
            <input key={fileKey} type="file" className="visually-hidden" disabled={busy}
                   accept=".xlsx,.csv,.txt,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                   aria-label="Fichier à importer (XLSX ou CSV)"
                   onChange={(e) => simulate(e.target.files[0] || null)} />
            Choisir un fichier…
          </label>
          {file && <span className="k-coupe">{file.name}</span>}
        </div>
        {busy && !final && <p className="muted" role="status">Simulation en cours…</p>}
      </section>

      {r && (
        <section className="card" aria-labelledby="titre-import-resultat">
          <h2 id="titre-import-resultat">{final ? "3. Import terminé" : "3. Résultat de la simulation"}</h2>
          <div className="k-badges">
            <BadgeStatut ton="neutre">Lignes lues : {r.total}</BadgeStatut>
            <BadgeStatut ton="ok">{final ? "Créées" : "À créer"} : {r.imported}</BadgeStatut>
            <BadgeStatut ton="neutre">Ignorées : {r.skipped}</BadgeStatut>
            <BadgeStatut ton={r.errors_total ? "danger" : "neutre"}>Erreurs : {r.errors_total}</BadgeStatut>
          </div>
          <p className="k-aide k-espace-haut">{formatFichierImport(r)}</p>
          {r.mention_encodage && <p className="k-encadre attention">{r.mention_encodage}</p>}
          {r.colonnes_ignorees?.length > 0 && (
            <p className="k-encadre attention k-espace-haut">Colonnes non reconnues, ignorées : {r.colonnes_ignorees.join(", ")}.</p>
          )}

          {r.errors_total > 0 && (
            <>
              <h3>Erreurs à corriger dans le fichier</h3>
              <Tableau legende="Erreurs à corriger" legendeMasquee lignes={lignesNumerotees(r.errors)} cleLigne={(e) => e._rang} empilable colonnes={[
                { cle: "ligne", titre: "Ligne", classe: "k-nombre" },
                { cle: "message", titre: "Problème" },
              ]} />
              {r.errors_total > r.errors.length && (
                <p className="k-aide">Seules les {r.errors.length} premières erreurs sont affichées ({r.errors_total} au total).</p>
              )}
            </>
          )}

          {r.lignes.length > 0 && (
            <details className="k-details">
              <summary>Détail ligne par ligne ({r.lignes.length}{r.tronque ? "+" : ""})</summary>
              <Tableau legende="Détail ligne par ligne" lignes={lignesNumerotees(r.lignes)} cleLigne={(l) => l._rang} empilable colonnes={[
                { cle: "ligne", titre: "Ligne", classe: "k-nombre" },
                { cle: "action", titre: "Action", rendu: (l) => actionLigneImport(l.action, Boolean(final)) },
                { cle: "message", titre: "Détail" },
              ]} />
            </details>
          )}

          <div className="k-rangee k-espace-haut">
            {!final && (
              <Bouton variante="principal" onClick={importReal} disabled={busy || !clean}>
                {busy ? "Import en cours…" : `Importer pour de bon (${report.imported})`}
              </Bouton>
            )}
            {!final && r.errors_total > 0 && <Bouton onClick={exportErrors}>Télécharger les erreurs (CSV)</Bouton>}
            {final && next && <Bouton variante="principal" onClick={() => reset(next.kind)}>Étape suivante : {next.titre}</Bouton>}
            <Bouton onClick={() => reset()}>{final ? "Nouvel import" : "Recommencer"}</Bouton>
          </div>
          {!final && r.errors_total > 0 && (
            <p className="k-aide">Corrigez le fichier, puis déposez-le à nouveau : l'import reste bloqué tant qu'il y a des erreurs.</p>
          )}
          {!final && r.errors_total === 0 && r.imported === 0 && (
            <p className="k-aide">Rien à importer : tous les éléments existent déjà.</p>
          )}
        </section>
      )}
      <ImportsRecents refresh={final} />
    </div>
  );
}

// Imports deja realises : chacun s'annule tant que rien de ce qu'il a cree n'est utilise ailleurs.
function ImportsRecents({ refresh }) {
  const confirmer = useConfirm();
  const [lots, setLots] = useState([]);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const load = () => api.get("/import/lots?limit=15").then(setLots).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, [refresh]);

  const undo = async (lot) => {
    const ok = await confirmer({
      title: `Annuler l'import « ${lot.titre} » ?`,
      message: `Les ${compter(lot.nb_creees, "ligne")} ${pluriel(lot.nb_creees, "créée")} par cet import ${pluriel(lot.nb_creees, "sera supprimée", "seront supprimées")}. L'annulation est tout ou rien.`,
      confirmLabel: "Confirmer l'annulation",
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      const r = await api.post(`/import/lots/${lot.id}/annuler`, {});
      setMsg(`Import annulé : ${compter(r.supprimes, "ligne")} ${pluriel(r.supprimes, "supprimée")}.`);
    } catch (e) { setErr(errorText(e)); }
    load();
  };
  if (lots.length === 0) return null;
  const colonnes = [
    { cle: "cree_le", titre: "Date", rendu: (l) => <span className="chiffres">{horodatage(l.cree_le, "")}</span> },
    { cle: "titre", titre: "Type" },
    { cle: "nb_creees", titre: "Lignes créées", classe: "k-nombre" },
    { cle: "cree_par", titre: "Par", rendu: (l) => (l.cree_par ? <span className="k-id">{l.cree_par}</span> : "-") },
    { cle: "statut", titre: "État", rendu: (l) => { const e = etatLotImport(l); return <BadgeStatut ton={e.ton}>{e.libelle}</BadgeStatut>; } },
    {
      cle: "actions", titre: "Actions", classe: "k-actions", rendu: (l) => (l.statut === "actif"
        ? <Bouton petit onClick={() => undo(l)} aria-label={`Annuler cet import : ${l.titre} du ${horodatage(l.cree_le, "")}`}>Annuler cet import…</Bouton>
        : null),
    },
  ];
  return (
    <section className="card" aria-labelledby="titre-imports-realises">
      <h2 id="titre-imports-realises">Imports réalisés</h2>
      <p className="k-aide">Un import peut être annulé tant que rien de ce qu'il a créé n'est utilisé ailleurs (salarié avec du matériel, actif remis, entité utilisée...). L'annulation est tout ou rien.</p>
      <Feedback err={err} msg={msg} />
      <Tableau legende="Liste des imports réalisés" legendeMasquee colonnes={colonnes} lignes={lots} empilable />
    </section>
  );
}
