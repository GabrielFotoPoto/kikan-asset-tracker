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
import { api, downloadFile, errorText, postForm } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import ImportEdr from "../components/edr/ImportEdr.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Onglets from "../components/charte/Onglets.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { BOM_UTF8 } from "../fichiers.js";
import { t, tn } from "../i18n.js";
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

// Page Administration > Import : onglets Reprise de donnees (par defaut) et EDR (?source=edr).
export default function Import() {
  const [searchParams, setSearchParams] = useSearchParams();
  const source = searchParams.get("source") === "edr" ? "edr" : "reprise";
  const changerSource = (v) => {
    setSearchParams(v === "edr" ? { source: "edr" } : {});
  };

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("exploitation.import.titre")}</h1>
      </div>
      <Onglets
        libelle={t("exploitation.import.onglets_aria")}
        options={[
          ["reprise", t("exploitation.import.onglet_reprise")],
          ["edr", t("exploitation.import.onglet_edr")],
        ]}
        valeur={source}
        onChange={changerSource}
        idPrefix="import-source"
      />
      <div role="tabpanel" id="import-source-panneau" aria-labelledby={`import-source-tab-${source}`} className="k-panneau-corps">
        {source === "edr" ? <ImportEdr /> : <RepriseDonnees />}
      </div>
    </div>
  );
}

// Import CSV : simulation (rien n'est ecrit), puis import reel du meme fichier, tout ou rien.
function RepriseDonnees() {
  const [specs, setSpecs] = useState([]);
  const [kind, setKind] = useState("entites");
  const [file, setFile] = useState(null);
  const [fileKey, setFileKey] = useState(0);
  const [report, setReport] = useState(null);
  const [final, setFinal] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  useEffect(() => { api.get("/import/specs").then(setSpecs).catch((e) => setErr(errorText(e))); }, []);

  const colonnesSpec = [
    { cle: "nom", titre: t("exploitation.import.col_colonne"), rendu: (c) => <code className="k-id">{c.nom}</code> },
    { cle: "obligatoire", titre: t("exploitation.import.col_obligatoire"), rendu: (c) => (c.obligatoire ? t("commun.oui") : t("commun.non")) },
    { cle: "aide", titre: t("exploitation.import.col_contenu_attendu") },
  ];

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

  // Critere 19 : les en-tetes d'export CSV restent en francais dans tous les cas.
  const exportErrors = () => {
    const lines = ["ligne;message", ...report.errors.map((e) => `${e.ligne};${cell(e.message)}`)];
    saveCsv(`erreurs_${kind}.csv`, lines.join("\r\n") + "\r\n");
  };

  const r = final || report;
  const clean = report && report.errors_total === 0 && report.imported > 0;

  return (
    <>
      <p className="k-intro">
        {t("exploitation.import.intro_avant")}{" "}<strong>{t("exploitation.import.intro_simule")}</strong>{t("exploitation.import.intro_apres")}
      </p>
      <Feedback err={err} />

      <section className="card" aria-labelledby="titre-import-type">
        <h2 id="titre-import-type">{t("exploitation.import.etape1_titre")}</h2>
        <div className="k-filtres">
          <Champ libelle={t("exploitation.import.type_fichier")} element="select" value={kind} onChange={(e) => reset(e.target.value)}
                 aide={t("exploitation.import.type_aide")} className="k-filtre-large">
            {specs.map((s) => <option key={s.kind} value={s.kind}>{s.ordre}. {s.titre}</option>)}
          </Champ>
        </div>
        {spec && (
          <div className="k-pile k-espace-haut">
            <p>{spec.description}</p>
            <Tableau legende={t("exploitation.import.colonnes_attendues", { titre: spec.titre })} colonnes={colonnesSpec} lignes={spec.colonnes} cleLigne={(c) => c.nom} empilable />
            <div className="k-rangee">
              <Bouton onClick={() => downloadFile(`/import/modeles/${kind}?format=xlsx`, `${kind}.xlsx`)}>{t("exploitation.import.modele_excel")}</Bouton>
              <Bouton onClick={() => downloadFile(`/import/modeles/${kind}`, `${kind}.csv`)}>{t("exploitation.import.modele_csv")}</Bouton>
            </div>
            <p className="k-aide">{t("exploitation.import.formats_acceptes")}</p>
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="titre-import-fichier">
        <h2 id="titre-import-fichier">{t("exploitation.import.etape2_titre")}</h2>
        <div className="k-rangee">
          <label className={`k-btn k-btn-principal k-depot${busy ? " k-depot-occupe" : ""}`}>
            <input key={fileKey} type="file" className="visually-hidden" disabled={busy}
                   accept=".xlsx,.csv,.txt,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                   aria-label={t("exploitation.import.fichier_aria")}
                   onChange={(e) => simulate(e.target.files[0] || null)} />
            {t("exploitation.import.choisir_fichier")}
          </label>
          {file && <span className="k-coupe">{file.name}</span>}
        </div>
        {busy && !final && <p className="muted" role="status">{t("exploitation.import.simulation_en_cours")}</p>}
      </section>

      {r && (
        <section className="card" aria-labelledby="titre-import-resultat">
          <h2 id="titre-import-resultat">{final ? t("exploitation.import.etape3_termine") : t("exploitation.import.etape3_simulation")}</h2>
          <div className="k-badges">
            <BadgeStatut ton="neutre">{t("exploitation.import.lignes_lues", { n: r.total })}</BadgeStatut>
            <BadgeStatut ton="ok">{final ? t("exploitation.import.lignes_creees", { n: r.imported }) : t("exploitation.import.lignes_a_creer", { n: r.imported })}</BadgeStatut>
            <BadgeStatut ton="neutre">{t("exploitation.import.lignes_ignorees", { n: r.skipped })}</BadgeStatut>
            <BadgeStatut ton={r.errors_total ? "danger" : "neutre"}>{t("exploitation.import.lignes_erreurs", { n: r.errors_total })}</BadgeStatut>
          </div>
          <p className="k-aide k-espace-haut">{formatFichierImport(r)}</p>
          {r.mention_encodage && <p className="k-encadre attention">{r.mention_encodage}</p>}
          {r.colonnes_ignorees?.length > 0 && (
            <p className="k-encadre attention k-espace-haut">{t("exploitation.import.colonnes_ignorees", { colonnes: r.colonnes_ignorees.join(", ") })}</p>
          )}

          {r.errors_total > 0 && (
            <>
              <h3>{t("exploitation.import.erreurs_titre")}</h3>
              <Tableau legende={t("exploitation.import.erreurs_legende")} legendeMasquee lignes={lignesNumerotees(r.errors)} cleLigne={(e) => e._rang} empilable colonnes={[
                { cle: "ligne", titre: t("exploitation.import.col_ligne"), classe: "k-nombre" },
                { cle: "message", titre: t("exploitation.import.col_probleme") },
              ]} />
              {r.errors_total > r.errors.length && (
                <p className="k-aide">{t("exploitation.import.erreurs_tronquees", { affichees: r.errors.length, total: r.errors_total })}</p>
              )}
            </>
          )}

          {r.lignes.length > 0 && (
            <details className="k-details">
              <summary>{t("exploitation.import.detail_lignes_sommaire", { n: `${r.lignes.length}${r.tronque ? "+" : ""}` })}</summary>
              <Tableau legende={t("exploitation.import.detail_lignes_legende")} lignes={lignesNumerotees(r.lignes)} cleLigne={(l) => l._rang} empilable colonnes={[
                { cle: "ligne", titre: t("exploitation.import.col_ligne"), classe: "k-nombre" },
                { cle: "action", titre: t("exploitation.import.col_action"), rendu: (l) => actionLigneImport(l.action, Boolean(final)) },
                { cle: "message", titre: t("exploitation.import.col_detail") },
              ]} />
            </details>
          )}

          <div className="k-rangee k-espace-haut">
            {!final && (
              <Bouton variante="principal" onClick={importReal} disabled={busy || !clean}>
                {busy ? t("exploitation.import.import_en_cours") : t("exploitation.import.importer_pour_de_bon", { n: report.imported })}
              </Bouton>
            )}
            {!final && r.errors_total > 0 && <Bouton onClick={exportErrors}>{t("exploitation.import.telecharger_erreurs")}</Bouton>}
            {final && next && <Bouton variante="principal" onClick={() => reset(next.kind)}>{t("exploitation.import.etape_suivante", { titre: next.titre })}</Bouton>}
            <Bouton onClick={() => reset()}>{final ? t("exploitation.import.nouvel_import") : t("exploitation.import.recommencer")}</Bouton>
          </div>
          {!final && r.errors_total > 0 && (
            <p className="k-aide">{t("exploitation.import.aide_corriger")}</p>
          )}
          {!final && r.errors_total === 0 && r.imported === 0 && (
            <p className="k-aide">{t("exploitation.import.rien_a_importer")}</p>
          )}
        </section>
      )}
      <ImportsRecents refresh={final} />
    </>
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
      title: t("exploitation.import.annuler_titre", { titre: lot.titre }),
      message: tn("exploitation.import.annuler_message", lot.nb_creees),
      confirmLabel: t("exploitation.import.annuler_confirmer"),
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      const r = await api.post(`/import/lots/${lot.id}/annuler`, {});
      setMsg(tn("exploitation.import.msg_annule", r.supprimes));
    } catch (e) { setErr(errorText(e)); }
    load();
  };
  if (lots.length === 0) return null;
  const colonnes = [
    { cle: "cree_le", titre: t("exploitation.import.col_date"), rendu: (l) => <span className="chiffres">{horodatage(l.cree_le, "")}</span> },
    { cle: "titre", titre: t("exploitation.import.col_type") },
    { cle: "nb_creees", titre: t("exploitation.import.col_nb_creees"), classe: "k-nombre" },
    { cle: "cree_par", titre: t("exploitation.import.col_par"), rendu: (l) => (l.cree_par ? <span className="k-id">{l.cree_par}</span> : "-") },
    { cle: "statut", titre: t("exploitation.import.col_etat"), rendu: (l) => { const e = etatLotImport(l); return <BadgeStatut ton={e.ton}>{e.libelle}</BadgeStatut>; } },
    {
      cle: "actions", titre: t("exploitation.import.col_actions"), classe: "k-actions", rendu: (l) => (l.statut === "actif"
        ? <Bouton petit onClick={() => undo(l)} aria-label={t("exploitation.import.annuler_lot_aria", { titre: l.titre, date: horodatage(l.cree_le, "") })}>{t("exploitation.import.annuler_lot")}</Bouton>
        : null),
    },
  ];
  return (
    <section className="card" aria-labelledby="titre-imports-realises">
      <h2 id="titre-imports-realises">{t("exploitation.import.recents_titre")}</h2>
      <p className="k-aide">{t("exploitation.import.recents_aide")}</p>
      <Feedback err={err} msg={msg} />
      <Tableau legende={t("exploitation.import.recents_legende")} legendeMasquee colonnes={colonnes} lignes={lots} empilable />
    </section>
  );
}
