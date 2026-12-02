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
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { GroupeReglages } from "../components/Reglages.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter, pluriel } from "../format.js";
import { ETATS_IMPORT_U, FILTRES_U_VIDES, cocherSalaries, entitesSalaries, filtrerSalaries, sansAccent, toutDecocherSalaries } from "../glpiSelection.js";
import { ETATS_EXPORT_GLPI, ETATS_IMPORT_GLPI, etatGlpi, texteResume } from "../parametrage.js";

const RESULTATS = { cree: "créé", lie: "lié à l'existant", inchange: "déjà à jour", conflit: "conflit (non modifié)", refuse: "refusé", erreur: "erreur", ignore: "ignoré" };
const FILTRES_VIDES = { q: "", fab: "", sauf: false, etat: "", type: "" };

function Etat({ table, code }) {
  const e = etatGlpi(table, code);
  return <BadgeStatut ton={e.ton}>{e.libelle}</BadgeStatut>;
}

// Case de selection d'une ligne d'apercu (import ou export) : nom accessible propre a la ligne, desactivee si non traitable.
function Coche({ libelle, coche, desactivee, onChange }) {
  return <input type="checkbox" className="k-coche" aria-label={libelle} disabled={desactivee} checked={coche} onChange={(e) => onChange(e.target.checked)} />;
}

function Outcome({ outcome }) {
  if (!outcome) return null;
  const notable = outcome.resultats.filter((r) => ["conflit", "refuse", "erreur", "lie", "ignore"].includes(r.resultat) && r.message);
  return (
    <GroupeReglages titre="Résultat">
      <p>{texteResume(outcome.resume) || "Rien à faire."}</p>
      {notable.length > 0 && (
        <ul className="k-liste-puces">{notable.map((r, i) => <li key={i}>{r.objet} {r.id_externe || r.id || ""} - {RESULTATS[r.resultat] || r.resultat} : {r.message}</li>)}</ul>
      )}
    </GroupeReglages>
  );
}

// Cases des types Kikan suivis comme ordinateur ou comme telephone (un type ne peut etre que l'un des deux).
function TypesSuivis({ legende, types, choisis, onBasculer }) {
  return (
    <fieldset className="k-groupe-cases k-pleine">
      <legend>{legende}</legend>
      <ul className="k-liste-cases k-colonnes-cases">
        {types.map((t) => (
          <li key={t}><label className="k-case"><input type="checkbox" checked={choisis.includes(t)} onChange={() => onBasculer(t)} /> {t}</label></li>
        ))}
      </ul>
    </fieldset>
  );
}

// Connecteur GLPI : reglages, import propose puis applique, export des utilisateurs et du materiel (numeros de serie compris).
export default function Glpi({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [f, setF] = useState(null);
  const [types, setTypes] = useState([]);
  const [entites, setEntites] = useState([]);
  const [glpiEntites, setGlpiEntites] = useState([]);
  const [imp, setImp] = useState(null);
  const [pickA, setPickA] = useState({});
  const [fa, setFa] = useState(FILTRES_VIDES);
  const [pickU, setPickU] = useState({});
  const [fu, setFu] = useState(FILTRES_U_VIDES);
  const [homonyme, setHomonyme] = useState({});
  const [impEntite, setImpEntite] = useState("");
  const [exp, setExp] = useState(null);
  const [pickX, setPickX] = useState({});
  const [outcome, setOutcome] = useState(null);
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    const [d, t, e, h] = await Promise.all([api.get("/glpi/config"), api.get("/assets/catalogue/types"), api.get("/entites"), api.get("/glpi/historique")]);
    setData(d); setF(d.config); setTypes(t); setEntites(e); setHistory(h);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const run = async (fn, ok) => {
    setErr(null); setMsg(null); setBusy(true);
    try { const r = await fn(); if (ok) setMsg(typeof ok === "function" ? ok(r) : ok); return r; } catch (ex) { setErr(errorText(ex)); } finally { setBusy(false); }
  };

  if (!data || !f) return <Loading label="Chargement du connecteur GLPI" />;

  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const toggleType = (key, t) => {
    const other = key === "types_computer" ? "types_phone" : "types_computer";
    setF({ ...f, [key]: f[key].includes(t) ? f[key].filter((x) => x !== t) : [...f[key], t], [other]: f[other].filter((x) => x !== t) });
  };
  const save = () => run(async () => { const d = await api.put("/glpi/config", { ...f, entite_kikan: f.entite_kikan || null, entite_glpi: Number(f.entite_glpi) || 0 }); setData(d); setF(d.config); }, "Réglages GLPI enregistrés.");
  const test = async () => {
    const r = await run(() => api.post("/glpi/tester", {}), (x) => `Connexion réussie : ${compter(x.ordinateurs, "ordinateur")}, ${compter(x.telephones, "téléphone")}, ${compter(x.utilisateurs, "utilisateur")}.${x.profil_trouve ? "" : " Attention : le profil indiqué n'existe pas dans GLPI."}`);
    if (r) setGlpiEntites(r.entites);
  };
  // Les tableaux de correspondance s'enregistrent des le changement : seule la correspondance part, les autres champs
  // du formulaire (modifies mais pas encore enregistres) ne sont ni envoyes ni ecrases.
  const enregistrerCorrespondance = (cle, valeur, ok) => run(async () => {
    const d = await api.put("/glpi/config", { ...data.config, [cle]: valeur, entite_kikan: data.config.entite_kikan || null, entite_glpi: Number(data.config.entite_glpi) || 0 });
    setData(d); setF((cur) => ({ ...cur, [cle]: d.config[cle] }));
  }, ok);
  const mapChamp = (champ, source) => enregistrerCorrespondance("champs", { ...f.champs, [champ]: source }, "Correspondance des champs enregistrée.");
  const mapEntite = (gid, kid) => {
    const entites_map = { ...f.entites };
    if (kid) entites_map[String(gid)] = Number(kid); else delete entites_map[String(gid)];
    return enregistrerCorrespondance("entites", entites_map, "Correspondance des entités enregistrée.");
  };
  const normalise = (c) => JSON.stringify({ ...c, entite_kikan: c.entite_kikan || null, entite_glpi: Number(c.entite_glpi) || 0 });
  const nonEnregistre = normalise(f) !== normalise(data.config);

  const preview = async () => {
    if (nonEnregistre) { setErr("Des réglages GLPI ont été modifiés sans être enregistrés : cliquez sur Enregistrer avant de lire GLPI."); return; }
    setOutcome(null);
    const r = await run(() => api.post("/glpi/import/apercu", {}));
    if (!r) return;
    setImp(r);
    setFa(FILTRES_VIDES);
    setFu(FILTRES_U_VIDES);
    setHomonyme({});
    setPickA(Object.fromEntries(r.actifs.filter((a) => a.importable && a.etat_import !== "sans_serie").map((a) => [a.externe_id, true])));
    setPickU(Object.fromEntries(r.salaries.filter((u) => u.importable && u.etat_import !== "homonyme").map((u) => [u.externe_id, true])));
  };
  const applyImport = async () => {
    const ok = await confirm({
      title: "Importer la sélection depuis GLPI ?",
      message: `${compter(nA, "matériel")} et ${compter(nU, "salarié")} ${pluriel(nA + nU, "sera créé ou lié", "seront créés ou liés")} dans Kikan. Rien n'est supprimé ; une fiche existante n'est jamais écrasée.`,
      confirmLabel: `Confirmer l'import (${compter(nA, "matériel")}, ${compter(nU, "salarié")})`,
    });
    if (!ok) return;
    const actifs = Object.keys(pickA).filter((k) => pickA[k]).map((externe_id) => ({ externe_id, entite_id: impEntite ? Number(impEntite) : null }));
    const salaries = Object.keys(pickU).filter((k) => pickU[k]).map((externe_id) => ({ externe_id, entite_id: impEntite ? Number(impEntite) : null, homonyme: homonyme[externe_id] || null }));
    const r = await run(() => api.post("/glpi/import/appliquer", { actifs, salaries }), "Import terminé.");
    if (r) { setOutcome(r); setImp(null); load().catch(() => {}); }
  };

  const previewExport = async () => {
    setOutcome(null);
    const r = await run(() => api.post("/glpi/export/apercu", {}));
    if (!r) return;
    setExp(r);
    setPickX(Object.fromEntries(r.salaries.filter((u) => u.a_traiter && !["conflit", "lien_perdu"].includes(u.etat_export)).map((u) => [u.id, true])));
  };
  const applyExport = async () => {
    const ok = await confirm({
      title: "Exporter la sélection vers GLPI ?",
      message: `${compter(nX, "salarié")} et ${pluriel(nX, "son matériel affecté sera créé ou lié", "leur matériel affecté seront créés ou liés")} dans GLPI. Un élément déjà présent est lié, jamais modifié ni dupliqué.`,
      confirmLabel: `Confirmer l'export (${compter(nX, "salarié")})`,
    });
    if (!ok) return;
    const ids = Object.keys(pickX).filter((k) => pickX[k]).map(Number);
    const r = await run(() => api.post("/glpi/export/appliquer", { user_ids: ids }), "Export terminé.");
    if (r) { setOutcome(r); setExp(null); load().catch(() => {}); }
  };

  const nA = Object.values(pickA).filter(Boolean).length;
  const fabricants = imp ? [...new Set(imp.actifs.map((a) => a.fabricant).filter(Boolean))].sort((x, y) => x.localeCompare(y)) : [];
  const actifsVisibles = imp ? imp.actifs.filter((a) => {
    if (fa.type && a.itemtype !== fa.type) return false;
    if (fa.etat && a.etat_import !== fa.etat) return false;
    if (fa.fab && ((a.fabricant || "") === fa.fab) === fa.sauf) return false;
    const q = sansAccent(fa.q).trim();
    return !q || sansAccent([a.nom, a.serial, a.inventaire, a.fabricant, a.modele, a.utilisateur].join(" ")).includes(q);
  }) : [];
  const cocherVisibles = (valeur) => setPickA((cur) => {
    const next = { ...cur };
    actifsVisibles.filter((a) => a.importable).forEach((a) => { next[a.externe_id] = valeur; });
    return next;
  });
  const filtresActifs = JSON.stringify(fa) !== JSON.stringify(FILTRES_VIDES);
  const nU = Object.values(pickU).filter(Boolean).length;
  const entitesU = imp ? entitesSalaries(imp.salaries) : [];
  const salariesVisibles = imp ? filtrerSalaries(imp.salaries, fu) : [];
  const cocherSalariesVisibles = (valeur) => {
    const next = cocherSalaries(pickU, homonyme, salariesVisibles, valeur);
    setPickU(next.pickU);
    setHomonyme(next.homonyme);
  };
  const viderSalaries = () => {
    const next = toutDecocherSalaries();
    setPickU(next.pickU);
    setHomonyme(next.homonyme);
  };
  const filtresSalariesActifs = JSON.stringify(fu) !== JSON.stringify(FILTRES_U_VIDES);
  const nX = Object.values(pickX).filter(Boolean).length;

  const colonnesActifs = [
    { cle: "choix", titre: "Importer", classe: "k-col-case", rendu: (a) => (
      <Coche libelle={`Importer ${a.nom || a.serial || a.externe_id}`} desactivee={!a.importable} coche={!!pickA[a.externe_id]}
             onChange={(v) => setPickA({ ...pickA, [a.externe_id]: v })} />
    ) },
    { cle: "type", titre: "Type", rendu: (a) => (
      <>{a.itemtype === "Computer" ? "Ordinateur" : "Téléphone"}{!a.type_kikan && <span className="k-msg-erreur k-bloc">type Kikan non configuré</span>}</>
    ) },
    { cle: "nom", titre: "Nom" },
    { cle: "id_interne", titre: "ID interne proposé", rendu: (a) => (a.id_interne_propose ? <span className="k-id">{a.id_interne_propose}</span> : "-") },
    { cle: "serial", titre: "Numéro de série", rendu: (a) => (a.serial ? <span className="k-id">{a.serial}</span> : "-") },
    { cle: "modele", titre: "Fabricant, modèle", rendu: (a) => [a.fabricant, a.modele].filter(Boolean).join(" ") || "-" },
    { cle: "utilisateur", titre: "Utilisateur GLPI", rendu: (a) => a.utilisateur || "-" },
    { cle: "etat", titre: "État", rendu: (a) => <Etat table={ETATS_IMPORT_GLPI} code={a.etat_import} /> },
  ];
  const colonnesSalaries = [
    { cle: "choix", titre: "Importer", classe: "k-col-case", rendu: (u) => (
      <Coche libelle={`Importer ${u.login}`} desactivee={!u.importable} coche={!!pickU[u.externe_id]} onChange={(v) => setPickU({ ...pickU, [u.externe_id]: v })} />
    ) },
    { cle: "login", titre: "Identifiant GLPI", rendu: (u) => <span className="k-id">{u.login}</span> },
    { cle: "nom", titre: "Nom", rendu: (u) => [u.prenom, u.nom].filter(Boolean).join(" ") || "-" },
    { cle: "email", titre: "E-mail", rendu: (u) => u.email || "-" },
    { cle: "matricule", titre: "Matricule", rendu: (u) => (u.matricule ? <span className="k-id">{u.matricule}</span> : "-") },
    { cle: "etat", titre: "État", rendu: (u) => <Etat table={ETATS_IMPORT_GLPI} code={u.etat_import} /> },
    { cle: "decision", titre: "Décision", rendu: (u) => (u.etat_import === "homonyme" ? (
      <select className="k-saisie" aria-label={`Homonyme ${u.login} : décision`} value={homonyme[u.externe_id] || ""}
              onChange={(e) => { setHomonyme({ ...homonyme, [u.externe_id]: e.target.value }); setPickU({ ...pickU, [u.externe_id]: !!e.target.value }); }}>
        <option value="">Ne pas importer</option>
        <option value="lier">C'est la même personne : lier</option>
        <option value="creer">Autre personne : créer une fiche</option>
      </select>
    ) : null) },
  ];
  const nomSalarie = (u) => [u.prenom, u.nom].filter(Boolean).join(" ");
  const colonnesExport = [
    { cle: "choix", titre: "Exporter", classe: "k-col-case", rendu: (u) => (
      <Coche libelle={`Exporter ${nomSalarie(u) || u.matricule || u.id}`} desactivee={!u.a_traiter || ["conflit", "lien_perdu"].includes(u.etat_export)}
             coche={!!pickX[u.id]} onChange={(v) => setPickX({ ...pickX, [u.id]: v })} />
    ) },
    { cle: "salarie", titre: "Salarié", rendu: (u) => <div className="k-pile k-serre"><span>{u.prenom} {u.nom}</span><span className="k-aide">{u.email || "sans e-mail"}</span></div> },
    { cle: "matricule", titre: "Matricule", rendu: (u) => (u.matricule ? <span className="k-id">{u.matricule}</span> : "-") },
    { cle: "glpi", titre: "Dans GLPI", rendu: (u) => <Etat table={ETATS_EXPORT_GLPI} code={u.etat_export} /> },
    { cle: "actifs", titre: "Matériel affecté", rendu: (u) => (u.actifs.length === 0 ? "-" : (
      <ul className="k-liste-nue">{u.actifs.map((a) => (
        <li key={a.id}>{a.type} {a.marque} {a.modele} - {a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "sans n° de série"} <Etat table={ETATS_EXPORT_GLPI} code={a.etat_export} /></li>
      ))}</ul>
    )) },
  ];
  const colonnesHistorique = [
    { cle: "debut", titre: "Date", rendu: (h) => String(h.debut).replace("T", " ").slice(0, 16) },
    { cle: "sens", titre: "Sens", rendu: (h) => (h.sens === "import" ? "Import" : "Export") },
    { cle: "lance_par", titre: "Par", rendu: (h) => <span className="k-id">{h.lance_par}</span> },
    { cle: "resume", titre: "Résumé", rendu: (h) => texteResume(h.resume) || "-" },
  ];

  return (
    <>
      <GroupeReglages titre="GLPI"
        aide={<>
          Kikan lit et alimente GLPI par son API REST : import de ce qui existe dans GLPI (après votre sélection) et export des salariés et de
          leur matériel (numéros de série compris), ce qui permettra ensuite de créer des tickets. Seuls les <strong>ordinateurs</strong> et les
          <strong> téléphones</strong> sont suivis. Rien n'est jamais supprimé ni écrasé ; la source de vérité des salariés reste Kikan.
        </>}>
        <div className="k-grille-form">
          <Champ libelle="Adresse du serveur GLPI" value={f.url} onChange={set("url")} placeholder="https://glpi.entreprise.local" inputMode="url" spellCheck={false} />
          <Champ libelle="Entité Kikan par défaut pour l'import" element="select" value={f.entite_kikan || ""} onChange={set("entite_kikan")}>
            <option value="">- (aucune)</option>
            {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </Champ>
          <Champ libelle="Entité GLPI par défaut pour l'export (numéro, 0 = racine)" type="number" min="0" value={f.entite_glpi} onChange={set("entite_glpi")} />
          <Champ libelle="Profil GLPI donné aux utilisateurs créés (vide = aucun)" value={f.profil} onChange={set("profil")} placeholder="Self-Service" />
          {data.probleme_url && <p className="k-encadre danger k-pleine">{data.probleme_url}</p>}
          <label className="k-case k-pleine"><input type="checkbox" checked={f.verifier_cert} onChange={set("verifier_cert")} /> Vérifier le certificat du serveur (HTTPS)</label>
          <TypesSuivis legende="Types Kikan correspondant à un ordinateur" types={types} choisis={f.types_computer} onBasculer={(t) => toggleType("types_computer", t)} />
          <TypesSuivis legende="Types Kikan correspondant à un téléphone" types={types} choisis={f.types_phone} onBasculer={(t) => toggleType("types_phone", t)} />
        </div>
        <div className="k-secret">
          <span>Jeton utilisateur GLPI :</span>
          {data.jeton_defini ? <BadgeStatut ton="ok">défini</BadgeStatut> : <BadgeStatut ton="danger">non défini</BadgeStatut>}
          <span className="muted">(variable <code>KIKAN_GLPI_USER_TOKEN</code>)</span>
          <span>Jeton d'application :</span>
          {data.jeton_application_defini ? <BadgeStatut ton="ok">défini</BadgeStatut> : <BadgeStatut>non défini</BadgeStatut>}
          <span className="muted">(<code>KIKAN_GLPI_APP_TOKEN</code>, si votre GLPI en exige un). Les jetons se placent uniquement dans le fichier .env et ne sont jamais affichés.</span>
        </div>
        <label className="k-case"><input type="checkbox" checked={f.actif} onChange={set("actif")} /> <strong>Activer le connecteur GLPI</strong></label>
        <div className="k-rangee k-espace-haut">
          <Bouton variante="principal" onClick={save} disabled={busy}>Enregistrer</Bouton>
          <Bouton onClick={test} disabled={busy}>Tester la connexion</Bouton>
        </div>
      </GroupeReglages>

      <GroupeReglages titre="Correspondance des champs"
        aide="Champ GLPI qui alimente chaque champ Kikan à l'import. Enregistré dès le changement. Un identifiant interne déjà utilisé par un autre matériel est refusé à l'import.">
        <div className="k-form-ligne">
          <span className="k-libelle">Identifiant interne</span>
          <select className="k-saisie" value={f.champs?.identifiant_interne || "name"} aria-label="Champ GLPI de l'identifiant interne"
                  onChange={(e) => mapChamp("identifiant_interne", e.target.value)}>
            <option value="name">Nom (nom du PC)</option>
            <option value="otherserial">Numéro d'inventaire</option>
            <option value="serial">Numéro de série</option>
          </select>
        </div>
      </GroupeReglages>

      {glpiEntites.length > 0 && (
        <GroupeReglages titre="Correspondance des entités"
          aide="Facultatif. Entité Kikan associée à chaque entité GLPI (import) ; l'inverse sert à l'export. Enregistré dès le changement.">
          <ul className="k-liste-nue k-lignes-reglage">
            {glpiEntites.map((g) => (
              <li key={g.id} className="k-form-ligne">
                <span className="k-libelle">{g.nom} <span className="muted">(n° {g.id})</span></span>
                <select className="k-saisie" aria-label={`Entité Kikan pour ${g.nom}`} value={f.entites[String(g.id)] || ""}
                        onChange={(e) => mapEntite(g.id, e.target.value)}>
                  <option value="">- (entité par défaut)</option>
                  {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
                </select>
              </li>
            ))}
          </ul>
        </GroupeReglages>
      )}

      {data.config.actif && (
        <GroupeReglages titre="Importer depuis GLPI"
          aide="Kikan lit GLPI et vous propose les ordinateurs, téléphones et utilisateurs. Rien n'est créé sans votre sélection ; le matériel importé arrive en stock.">
          <div className="k-rangee"><Bouton onClick={preview} disabled={busy}>Lire GLPI</Bouton></div>
          {imp && (
            <div className="k-pile k-espace-haut">
              <Champ className="k-champ-moyen" libelle="Entité Kikan des éléments importés" element="select" value={impEntite} onChange={(e) => setImpEntite(e.target.value)}>
                <option value="">Selon les réglages (correspondance ou entité par défaut)</option>
                {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
              </Champ>
              <h4>Matériel ({filtresActifs ? `${actifsVisibles.length} ${pluriel(actifsVisibles.length, "affiché")} sur ` : ""}{imp.actifs.length}, {nA} {pluriel(nA, "sélectionné")})</h4>
              {imp.actifs.length > 0 && (
                <>
                  <div className="k-filtres">
                    <Champ className="k-filtre-large" libelle="Rechercher dans le matériel GLPI" type="search" value={fa.q} onChange={(e) => setFa({ ...fa, q: e.target.value })}
                           placeholder="Nom, série, modèle, utilisateur…" />
                    <Champ libelle="Type de matériel GLPI" element="select" value={fa.type} onChange={(e) => setFa({ ...fa, type: e.target.value })}>
                      <option value="">Tous les types</option><option value="Computer">Ordinateurs</option><option value="Phone">Téléphones</option>
                    </Champ>
                    <Champ libelle="État d'import du matériel" element="select" value={fa.etat} onChange={(e) => setFa({ ...fa, etat: e.target.value })}>
                      <option value="">Tous les états d'import</option>
                      {Object.entries(ETATS_IMPORT_GLPI).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
                    </Champ>
                    <Champ libelle="Fabricant" element="select" value={fa.fab} onChange={(e) => setFa({ ...fa, fab: e.target.value })}>
                      <option value="">Tous les fabricants</option>
                      {fabricants.map((x) => <option key={x} value={x}>{x}</option>)}
                    </Champ>
                    <label className="k-case k-filtre-case"><input type="checkbox" checked={fa.sauf} disabled={!fa.fab} onChange={(e) => setFa({ ...fa, sauf: e.target.checked })} /> Tous sauf ce fabricant</label>
                  </div>
                  <div className="k-rangee">
                    <Bouton petit onClick={() => cocherVisibles(true)}>Cocher les {actifsVisibles.length} affichés</Bouton>
                    <Bouton petit onClick={() => cocherVisibles(false)}>Décocher les affichés</Bouton>
                    <Bouton petit onClick={() => setPickA({})}>Tout décocher</Bouton>
                    {filtresActifs && <Bouton petit variante="discret" onClick={() => setFa(FILTRES_VIDES)}>Effacer les filtres</Bouton>}
                  </div>
                </>
              )}
              {imp.actifs.length === 0 ? <p className="muted">Aucun ordinateur ni téléphone dans GLPI.</p> : (
                <Tableau legende="Matériel GLPI proposé à l'import" legendeMasquee colonnes={colonnesActifs} lignes={actifsVisibles} cleLigne={(a) => a.externe_id}
                         empilable vide="Aucun matériel ne correspond aux filtres." />
              )}
              <h4>Salariés ({filtresSalariesActifs ? `${salariesVisibles.length} ${pluriel(salariesVisibles.length, "affiché")} sur ` : ""}{imp.salaries.length}, {nU} {pluriel(nU, "sélectionné")})</h4>
              <p className="muted">Une fiche Kikan existante n'est jamais écrasée : seuls ses champs vides sont complétés.</p>
              {imp.salaries.length > 0 && (
                <>
                  <div className="k-filtres">
                    <Champ className="k-filtre-large" libelle="Rechercher dans les salariés GLPI" type="search" value={fu.q} onChange={(e) => setFu({ ...fu, q: e.target.value })}
                           placeholder="Identifiant, nom, e-mail, matricule…" />
                    <Champ libelle="État d'import des salariés" element="select" value={fu.etat} onChange={(e) => setFu({ ...fu, etat: e.target.value })}>
                      <option value="">Tous les états d'import</option>
                      {ETATS_IMPORT_U.map((k) => <option key={k} value={k}>{ETATS_IMPORT_GLPI[k][0]}</option>)}
                    </Champ>
                    <Champ libelle="Entité GLPI" element="select" value={fu.entite} onChange={(e) => setFu({ ...fu, entite: e.target.value })}>
                      <option value="">Toutes les entités GLPI</option>
                      {entitesU.map((x) => <option key={x} value={x}>{x}</option>)}
                    </Champ>
                    <label className="k-case k-filtre-case"><input type="checkbox" checked={fu.sauf} disabled={!fu.entite} onChange={(e) => setFu({ ...fu, sauf: e.target.checked })} /> Tous sauf cette entité</label>
                  </div>
                  <div className="k-rangee">
                    <Bouton petit onClick={() => cocherSalariesVisibles(true)}>Cocher les {salariesVisibles.length} affichés</Bouton>
                    <Bouton petit onClick={() => cocherSalariesVisibles(false)}>Décocher les affichés</Bouton>
                    <Bouton petit onClick={viderSalaries}>Tout décocher</Bouton>
                    {filtresSalariesActifs && <Bouton petit variante="discret" onClick={() => setFu(FILTRES_U_VIDES)}>Effacer les filtres</Bouton>}
                  </div>
                </>
              )}
              {imp.salaries.length === 0 ? <p className="muted">Aucun utilisateur actif dans GLPI.</p> : (
                <Tableau legende="Salariés GLPI proposés à l'import" legendeMasquee colonnes={colonnesSalaries} lignes={salariesVisibles} cleLigne={(u) => u.externe_id}
                         empilable vide="Aucun salarié ne correspond aux filtres." />
              )}
              <div className="k-rangee">
                <Bouton variante="principal" onClick={applyImport}>Importer la sélection ({nA} + {nU})…</Bouton>
              </div>
            </div>
          )}
        </GroupeReglages>
      )}

      {data.config.actif && (
        <GroupeReglages titre="Exporter vers GLPI"
          aide="Kikan crée dans GLPI les salariés choisis (avec leur matricule, leur e-mail et le profil indiqué) et leur matériel affecté, avec les numéros de série. Un utilisateur ou un matériel déjà présent dans GLPI est lié, jamais modifié ni dupliqué.">
          <div className="k-rangee"><Bouton onClick={previewExport} disabled={busy}>Préparer l'export</Bouton></div>
          {exp && (
            <div className="k-pile k-espace-haut">
              {!exp.profil_trouve && <p className="k-encadre danger">Le profil « {exp.profil} » n'existe pas dans GLPI : les utilisateurs seraient créés sans profil.</p>}
              <Tableau legende="Salariés proposés à l'export vers GLPI" legendeMasquee colonnes={colonnesExport} lignes={exp.salaries} empilable vide="Aucun salarié à exporter." />
              <div className="k-rangee">
                <Bouton variante="principal" onClick={applyExport}>Exporter la sélection ({nX})…</Bouton>
              </div>
            </div>
          )}
        </GroupeReglages>
      )}

      <Outcome outcome={outcome} />

      {history.length > 0 && (
        <GroupeReglages titre="Historique">
          <Tableau legende="Historique des échanges avec GLPI" legendeMasquee colonnes={colonnesHistorique} lignes={history} empilable />
        </GroupeReglages>
      )}
    </>
  );
}
