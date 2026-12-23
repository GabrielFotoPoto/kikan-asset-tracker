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
import { ETATS_IMPORT_U, FILTRES_U_VIDES, cocherSalaries, entitesSalaries, filtrerSalaries, sansAccent, toutDecocherSalaries } from "../glpiSelection.js";
import { localeActive, t, tn } from "../i18n.js";
import { ETATS_EXPORT_GLPI, ETATS_IMPORT_GLPI, etatGlpi, texteResume } from "../parametrage.js";

const RESULTATS_CLES = {
  cree: "tickets.glpi.resultat.cree",
  lie: "tickets.glpi.resultat.lie",
  inchange: "tickets.glpi.resultat.inchange",
  conflit: "tickets.glpi.resultat.conflit",
  refuse: "tickets.glpi.resultat.refuse",
  erreur: "tickets.glpi.resultat.erreur",
  ignore: "tickets.glpi.resultat.ignore",
};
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
    <GroupeReglages titre={t("tickets.glpi.resultat_titre")}>
      <p>{texteResume(outcome.resume) || t("tickets.glpi.rien_a_faire")}</p>
      {notable.length > 0 && (
        <ul className="k-liste-puces">{notable.map((r, i) => <li key={i}>{r.objet} {r.id_externe || r.id || ""} - {RESULTATS_CLES[r.resultat] ? t(RESULTATS_CLES[r.resultat]) : r.resultat} : {r.code ? t(`erreurs.code.${r.code}`) : r.message}</li>)}</ul>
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
        {types.map((typ) => (
          <li key={typ}><label className="k-case"><input type="checkbox" checked={choisis.includes(typ)} onChange={() => onBasculer(typ)} /> {typ}</label></li>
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
    const [d, ts, e, h] = await Promise.all([api.get("/glpi/config"), api.get("/assets/catalogue/types"), api.get("/entites"), api.get("/glpi/historique")]);
    setData(d); setF(d.config); setTypes(ts); setEntites(e); setHistory(h);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const run = async (fn, ok) => {
    setErr(null); setMsg(null); setBusy(true);
    try { const r = await fn(); if (ok) setMsg(typeof ok === "function" ? ok(r) : ok); return r; } catch (ex) { setErr(errorText(ex)); } finally { setBusy(false); }
  };

  if (!data || !f) return <Loading label={t("tickets.glpi.chargement")} />;

  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const toggleType = (key, typ) => {
    const other = key === "types_computer" ? "types_phone" : "types_computer";
    setF({ ...f, [key]: f[key].includes(typ) ? f[key].filter((x) => x !== typ) : [...f[key], typ], [other]: f[other].filter((x) => x !== typ) });
  };
  const save = () => run(async () => { const d = await api.put("/glpi/config", { ...f, entite_kikan: f.entite_kikan || null, entite_glpi: Number(f.entite_glpi) || 0 }); setData(d); setF(d.config); }, t("tickets.glpi.msg_reglages"));
  const test = async () => {
    const r = await run(() => api.post("/glpi/tester", {}), (x) =>
      t("tickets.glpi.msg_connexion", {
        ordinateurs: tn("tickets.glpi.compteur_ordinateurs", x.ordinateurs),
        telephones: tn("tickets.glpi.compteur_telephones", x.telephones),
        utilisateurs: tn("tickets.glpi.compteur_utilisateurs", x.utilisateurs),
      }) + (x.profil_trouve ? "" : t("tickets.glpi.msg_profil_absent")));
    if (r) setGlpiEntites(r.entites);
  };
  // Les tableaux de correspondance s'enregistrent des le changement : seule la correspondance part, les autres champs
  // du formulaire (modifies mais pas encore enregistres) ne sont ni envoyes ni ecrases.
  const enregistrerCorrespondance = (cle, valeur, ok) => run(async () => {
    const d = await api.put("/glpi/config", { ...data.config, [cle]: valeur, entite_kikan: data.config.entite_kikan || null, entite_glpi: Number(data.config.entite_glpi) || 0 });
    setData(d); setF((cur) => ({ ...cur, [cle]: d.config[cle] }));
  }, ok);
  const mapChamp = (champ, source) => enregistrerCorrespondance("champs", { ...f.champs, [champ]: source }, t("tickets.glpi.msg_champs"));
  const mapEntite = (gid, kid) => {
    const entites_map = { ...f.entites };
    if (kid) entites_map[String(gid)] = Number(kid); else delete entites_map[String(gid)];
    return enregistrerCorrespondance("entites", entites_map, t("tickets.glpi.msg_entites"));
  };
  const normalise = (c) => JSON.stringify({ ...c, entite_kikan: c.entite_kikan || null, entite_glpi: Number(c.entite_glpi) || 0 });
  const nonEnregistre = normalise(f) !== normalise(data.config);

  const preview = async () => {
    if (nonEnregistre) { setErr(t("tickets.glpi.erreur_non_enregistre")); return; }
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
    const materiels = tn("tickets.glpi.compteur_materiels", nA);
    const salariesTxt = tn("tickets.glpi.compteur_salaries", nU);
    const ok = await confirm({
      title: t("tickets.glpi.confirm_import_titre"),
      message: tn("tickets.glpi.confirm_import_message", nA + nU, { materiels, salaries: salariesTxt }),
      confirmLabel: t("tickets.glpi.confirm_import_bouton", { materiels, salaries: salariesTxt }),
    });
    if (!ok) return;
    const actifs = Object.keys(pickA).filter((k) => pickA[k]).map((externe_id) => ({ externe_id, entite_id: impEntite ? Number(impEntite) : null }));
    const salaries = Object.keys(pickU).filter((k) => pickU[k]).map((externe_id) => ({ externe_id, entite_id: impEntite ? Number(impEntite) : null, homonyme: homonyme[externe_id] || null }));
    const r = await run(() => api.post("/glpi/import/appliquer", { actifs, salaries }), t("tickets.glpi.msg_import_termine"));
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
    const salariesTxt = tn("tickets.glpi.compteur_salaries", nX);
    const ok = await confirm({
      title: t("tickets.glpi.confirm_export_titre"),
      message: tn("tickets.glpi.confirm_export_message", nX, { salaries: salariesTxt }),
      confirmLabel: t("tickets.glpi.confirm_export_bouton", { salaries: salariesTxt }),
    });
    if (!ok) return;
    const ids = Object.keys(pickX).filter((k) => pickX[k]).map(Number);
    const r = await run(() => api.post("/glpi/export/appliquer", { user_ids: ids }), t("tickets.glpi.msg_export_termine"));
    if (r) { setOutcome(r); setExp(null); load().catch(() => {}); }
  };

  const nA = Object.values(pickA).filter(Boolean).length;
  const fabricants = imp ? [...new Set(imp.actifs.map((a) => a.fabricant).filter(Boolean))].sort((x, y) => x.localeCompare(y, localeActive())) : [];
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
    { cle: "choix", titre: t("tickets.glpi.colonne.importer"), classe: "k-col-case", rendu: (a) => (
      <Coche libelle={t("tickets.glpi.aria_importer", { nom: a.nom || a.serial || a.externe_id })} desactivee={!a.importable} coche={!!pickA[a.externe_id]}
             onChange={(v) => setPickA({ ...pickA, [a.externe_id]: v })} />
    ) },
    { cle: "type", titre: t("tickets.glpi.colonne.type"), rendu: (a) => (
      <>{a.itemtype === "Computer" ? t("tickets.glpi.type_ordinateur") : t("tickets.glpi.type_telephone")}{!a.type_kikan && <span className="k-msg-erreur k-bloc">{t("tickets.glpi.type_non_configure")}</span>}</>
    ) },
    { cle: "nom", titre: t("tickets.glpi.colonne.nom") },
    { cle: "id_interne", titre: t("tickets.glpi.colonne.id_interne"), rendu: (a) => (a.id_interne_propose ? <span className="k-id">{a.id_interne_propose}</span> : "-") },
    { cle: "serial", titre: t("tickets.glpi.colonne.serie"), rendu: (a) => (a.serial ? <span className="k-id">{a.serial}</span> : "-") },
    { cle: "modele", titre: t("tickets.glpi.colonne.modele"), rendu: (a) => [a.fabricant, a.modele].filter(Boolean).join(" ") || "-" },
    { cle: "utilisateur", titre: t("tickets.glpi.colonne.utilisateur_glpi"), rendu: (a) => a.utilisateur || "-" },
    { cle: "etat", titre: t("tickets.glpi.colonne.etat"), rendu: (a) => <Etat table={ETATS_IMPORT_GLPI} code={a.etat_import} /> },
  ];
  const colonnesSalaries = [
    { cle: "choix", titre: t("tickets.glpi.colonne.importer"), classe: "k-col-case", rendu: (u) => (
      <Coche libelle={t("tickets.glpi.aria_importer", { nom: u.login })} desactivee={!u.importable} coche={!!pickU[u.externe_id]} onChange={(v) => setPickU({ ...pickU, [u.externe_id]: v })} />
    ) },
    { cle: "login", titre: t("tickets.glpi.colonne.login"), rendu: (u) => <span className="k-id">{u.login}</span> },
    { cle: "nom", titre: t("tickets.glpi.colonne.nom"), rendu: (u) => [u.prenom, u.nom].filter(Boolean).join(" ") || "-" },
    { cle: "email", titre: t("tickets.glpi.colonne.email"), rendu: (u) => u.email || "-" },
    { cle: "matricule", titre: t("tickets.glpi.colonne.matricule"), rendu: (u) => (u.matricule ? <span className="k-id">{u.matricule}</span> : "-") },
    { cle: "etat", titre: t("tickets.glpi.colonne.etat"), rendu: (u) => <Etat table={ETATS_IMPORT_GLPI} code={u.etat_import} /> },
    { cle: "decision", titre: t("tickets.glpi.colonne.decision"), rendu: (u) => (u.etat_import === "homonyme" ? (
      <select className="k-saisie" aria-label={t("tickets.glpi.aria_homonyme", { login: u.login })} value={homonyme[u.externe_id] || ""}
              onChange={(e) => { setHomonyme({ ...homonyme, [u.externe_id]: e.target.value }); setPickU({ ...pickU, [u.externe_id]: !!e.target.value }); }}>
        <option value="">{t("tickets.glpi.homonyme_ignorer")}</option>
        <option value="lier">{t("tickets.glpi.homonyme_lier")}</option>
        <option value="creer">{t("tickets.glpi.homonyme_creer")}</option>
      </select>
    ) : null) },
  ];
  const nomSalarie = (u) => [u.prenom, u.nom].filter(Boolean).join(" ");
  const colonnesExport = [
    { cle: "choix", titre: t("tickets.glpi.colonne.exporter"), classe: "k-col-case", rendu: (u) => (
      <Coche libelle={t("tickets.glpi.aria_exporter", { nom: nomSalarie(u) || u.matricule || u.id })} desactivee={!u.a_traiter || ["conflit", "lien_perdu"].includes(u.etat_export)}
             coche={!!pickX[u.id]} onChange={(v) => setPickX({ ...pickX, [u.id]: v })} />
    ) },
    { cle: "salarie", titre: t("tickets.glpi.colonne.salarie"), rendu: (u) => <div className="k-pile k-serre"><span>{u.prenom} {u.nom}</span><span className="k-aide">{u.email || t("tickets.glpi.sans_email")}</span></div> },
    { cle: "matricule", titre: t("tickets.glpi.colonne.matricule"), rendu: (u) => (u.matricule ? <span className="k-id">{u.matricule}</span> : "-") },
    { cle: "glpi", titre: t("tickets.glpi.colonne.dans_glpi"), rendu: (u) => <Etat table={ETATS_EXPORT_GLPI} code={u.etat_export} /> },
    { cle: "actifs", titre: t("tickets.glpi.colonne.materiel_affecte"), rendu: (u) => (u.actifs.length === 0 ? "-" : (
      <ul className="k-liste-nue">{u.actifs.map((a) => (
        <li key={a.id}>{a.type} {a.marque} {a.modele} - {a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : t("tickets.glpi.sans_serie")} <Etat table={ETATS_EXPORT_GLPI} code={a.etat_export} /></li>
      ))}</ul>
    )) },
  ];
  const colonnesHistorique = [
    { cle: "debut", titre: t("tickets.glpi.colonne.date"), rendu: (h) => String(h.debut).replace("T", " ").slice(0, 16) },
    { cle: "sens", titre: t("tickets.glpi.colonne.sens"), rendu: (h) => (h.sens === "import" ? t("tickets.glpi.sens_import") : t("tickets.glpi.sens_export")) },
    { cle: "lance_par", titre: t("tickets.glpi.colonne.par"), rendu: (h) => <span className="k-id">{h.lance_par}</span> },
    { cle: "resume", titre: t("tickets.glpi.colonne.resume"), rendu: (h) => texteResume(h.resume) || "-" },
  ];

  return (
    <>
      <GroupeReglages titre={t("tickets.glpi.groupe_titre")}
        aide={<>
          {t("tickets.glpi.aide_1")}<strong>{t("tickets.glpi.aide_ordinateurs")}</strong>{t("tickets.glpi.aide_et")}
          <strong>{t("tickets.glpi.aide_telephones")}</strong>{t("tickets.glpi.aide_2")}
        </>}>
        <div className="k-grille-form">
          <Champ libelle={t("tickets.glpi.champ_url")} value={f.url} onChange={set("url")} placeholder="https://glpi.entreprise.local" inputMode="url" spellCheck={false} />
          <Champ libelle={t("tickets.glpi.champ_entite_kikan")} element="select" value={f.entite_kikan || ""} onChange={set("entite_kikan")}>
            <option value="">{t("tickets.glpi.aucune_entite")}</option>
            {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </Champ>
          <Champ libelle={t("tickets.glpi.champ_entite_glpi")} type="number" min="0" value={f.entite_glpi} onChange={set("entite_glpi")} />
          <Champ libelle={t("tickets.glpi.champ_profil")} value={f.profil} onChange={set("profil")} placeholder="Self-Service" />
          {data.probleme_url && <p className="k-encadre danger k-pleine">{data.probleme_url}</p>}
          <label className="k-case k-pleine"><input type="checkbox" checked={f.verifier_cert} onChange={set("verifier_cert")} /> {t("tickets.glpi.case_cert")}</label>
          <TypesSuivis legende={t("tickets.glpi.types_ordinateur")} types={types} choisis={f.types_computer} onBasculer={(typ) => toggleType("types_computer", typ)} />
          <TypesSuivis legende={t("tickets.glpi.types_telephone")} types={types} choisis={f.types_phone} onBasculer={(typ) => toggleType("types_phone", typ)} />
        </div>
        <div className="k-secret">
          <span>{t("tickets.glpi.jeton_user")}</span>
          {data.jeton_defini ? <BadgeStatut ton="ok">{t("tickets.glpi.defini")}</BadgeStatut> : <BadgeStatut ton="danger">{t("tickets.glpi.non_defini")}</BadgeStatut>}
          <span className="muted">{t("tickets.glpi.variable_prefixe")}<code>KIKAN_GLPI_USER_TOKEN</code>)</span>
          <span>{t("tickets.glpi.jeton_app")}</span>
          {data.jeton_application_defini ? <BadgeStatut ton="ok">{t("tickets.glpi.defini")}</BadgeStatut> : <BadgeStatut>{t("tickets.glpi.non_defini")}</BadgeStatut>}
          <span className="muted">(<code>KIKAN_GLPI_APP_TOKEN</code>{t("tickets.glpi.jeton_app_aide")}</span>
        </div>
        <label className="k-case"><input type="checkbox" checked={f.actif} onChange={set("actif")} /> <strong>{t("tickets.glpi.activer")}</strong></label>
        <div className="k-rangee k-espace-haut">
          <Bouton variante="principal" onClick={save} disabled={busy}>{t("commun.enregistrer")}</Bouton>
          <Bouton onClick={test} disabled={busy}>{t("tickets.glpi.tester")}</Bouton>
        </div>
      </GroupeReglages>

      <GroupeReglages titre={t("tickets.glpi.corresp_champs_titre")}
        aide={t("tickets.glpi.corresp_champs_aide")}>
        <div className="k-form-ligne">
          <span className="k-libelle">{t("tickets.glpi.id_interne")}</span>
          <select className="k-saisie" value={f.champs?.identifiant_interne || "name"} aria-label={t("tickets.glpi.aria_champ_id_interne")}
                  onChange={(e) => mapChamp("identifiant_interne", e.target.value)}>
            <option value="name">{t("tickets.glpi.source_name")}</option>
            <option value="otherserial">{t("tickets.glpi.source_otherserial")}</option>
            <option value="serial">{t("tickets.glpi.source_serial")}</option>
          </select>
        </div>
      </GroupeReglages>

      {glpiEntites.length > 0 && (
        <GroupeReglages titre={t("tickets.glpi.corresp_entites_titre")}
          aide={t("tickets.glpi.corresp_entites_aide")}>
          <ul className="k-liste-nue k-lignes-reglage">
            {glpiEntites.map((g) => (
              <li key={g.id} className="k-form-ligne">
                <span className="k-libelle">{g.nom} <span className="muted">{t("tickets.glpi.numero_entite", { id: g.id })}</span></span>
                <select className="k-saisie" aria-label={t("tickets.glpi.aria_entite_kikan", { nom: g.nom })} value={f.entites[String(g.id)] || ""}
                        onChange={(e) => mapEntite(g.id, e.target.value)}>
                  <option value="">{t("tickets.glpi.entite_defaut")}</option>
                  {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
                </select>
              </li>
            ))}
          </ul>
        </GroupeReglages>
      )}

      {data.config.actif && (
        <GroupeReglages titre={t("tickets.glpi.importer_titre")}
          aide={t("tickets.glpi.importer_aide")}>
          <div className="k-rangee"><Bouton onClick={preview} disabled={busy}>{t("tickets.glpi.lire_glpi")}</Bouton></div>
          {imp && (
            <div className="k-pile k-espace-haut">
              <Champ className="k-champ-moyen" libelle={t("tickets.glpi.entite_import")} element="select" value={impEntite} onChange={(e) => setImpEntite(e.target.value)}>
                <option value="">{t("tickets.glpi.entite_selon_reglages")}</option>
                {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
              </Champ>
              <h4>{filtresActifs
                ? t("tickets.glpi.titre_materiel_filtre", { affiches: tn("tickets.glpi.affiche", actifsVisibles.length), total: imp.actifs.length, selectionnes: tn("tickets.glpi.selectionne", nA) })
                : t("tickets.glpi.titre_materiel", { total: imp.actifs.length, selectionnes: tn("tickets.glpi.selectionne", nA) })}</h4>
              {imp.actifs.length > 0 && (
                <>
                  <div className="k-filtres">
                    <Champ className="k-filtre-large" libelle={t("tickets.glpi.rechercher_materiel")} type="search" value={fa.q} onChange={(e) => setFa({ ...fa, q: e.target.value })}
                           placeholder={t("tickets.glpi.placeholder_materiel")} />
                    <Champ libelle={t("tickets.glpi.filtre_type_materiel")} element="select" value={fa.type} onChange={(e) => setFa({ ...fa, type: e.target.value })}>
                      <option value="">{t("tickets.glpi.tous_types")}</option><option value="Computer">{t("tickets.glpi.ordinateurs")}</option><option value="Phone">{t("tickets.glpi.telephones")}</option>
                    </Champ>
                    <Champ libelle={t("tickets.glpi.filtre_etat_materiel")} element="select" value={fa.etat} onChange={(e) => setFa({ ...fa, etat: e.target.value })}>
                      <option value="">{t("tickets.glpi.tous_etats")}</option>
                      {Object.entries(ETATS_IMPORT_GLPI).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
                    </Champ>
                    <Champ libelle={t("tickets.glpi.filtre_fabricant")} element="select" value={fa.fab} onChange={(e) => setFa({ ...fa, fab: e.target.value })}>
                      <option value="">{t("tickets.glpi.tous_fabricants")}</option>
                      {fabricants.map((x) => <option key={x} value={x}>{x}</option>)}
                    </Champ>
                    <label className="k-case k-filtre-case"><input type="checkbox" checked={fa.sauf} disabled={!fa.fab} onChange={(e) => setFa({ ...fa, sauf: e.target.checked })} /> {t("tickets.glpi.sauf_fabricant")}</label>
                  </div>
                  <div className="k-rangee">
                    <Bouton petit onClick={() => cocherVisibles(true)}>{t("tickets.glpi.cocher_affiches", { n: actifsVisibles.length })}</Bouton>
                    <Bouton petit onClick={() => cocherVisibles(false)}>{t("tickets.glpi.decocher_affiches")}</Bouton>
                    <Bouton petit onClick={() => setPickA({})}>{t("tickets.glpi.tout_decocher")}</Bouton>
                    {filtresActifs && <Bouton petit variante="discret" onClick={() => setFa(FILTRES_VIDES)}>{t("tickets.glpi.effacer_filtres")}</Bouton>}
                  </div>
                </>
              )}
              {imp.actifs.length === 0 ? <p className="muted">{t("tickets.glpi.aucun_materiel_glpi")}</p> : (
                <Tableau legende={t("tickets.glpi.legende_materiel")} legendeMasquee colonnes={colonnesActifs} lignes={actifsVisibles} cleLigne={(a) => a.externe_id}
                         empilable vide={t("tickets.glpi.vide_materiel_filtre")} />
              )}
              <h4>{filtresSalariesActifs
                ? t("tickets.glpi.titre_salaries_filtre", { affiches: tn("tickets.glpi.affiche", salariesVisibles.length), total: imp.salaries.length, selectionnes: tn("tickets.glpi.selectionne", nU) })
                : t("tickets.glpi.titre_salaries", { total: imp.salaries.length, selectionnes: tn("tickets.glpi.selectionne", nU) })}</h4>
              <p className="muted">{t("tickets.glpi.aide_fiche_existante")}</p>
              {imp.salaries.length > 0 && (
                <>
                  <div className="k-filtres">
                    <Champ className="k-filtre-large" libelle={t("tickets.glpi.rechercher_salaries")} type="search" value={fu.q} onChange={(e) => setFu({ ...fu, q: e.target.value })}
                           placeholder={t("tickets.glpi.placeholder_salaries")} />
                    <Champ libelle={t("tickets.glpi.filtre_etat_salaries")} element="select" value={fu.etat} onChange={(e) => setFu({ ...fu, etat: e.target.value })}>
                      <option value="">{t("tickets.glpi.tous_etats")}</option>
                      {ETATS_IMPORT_U.map((k) => <option key={k} value={k}>{ETATS_IMPORT_GLPI[k][0]}</option>)}
                    </Champ>
                    <Champ libelle={t("tickets.glpi.filtre_entite_glpi")} element="select" value={fu.entite} onChange={(e) => setFu({ ...fu, entite: e.target.value })}>
                      <option value="">{t("tickets.glpi.toutes_entites_glpi")}</option>
                      {entitesU.map((x) => <option key={x} value={x}>{x}</option>)}
                    </Champ>
                    <label className="k-case k-filtre-case"><input type="checkbox" checked={fu.sauf} disabled={!fu.entite} onChange={(e) => setFu({ ...fu, sauf: e.target.checked })} /> {t("tickets.glpi.sauf_entite")}</label>
                  </div>
                  <div className="k-rangee">
                    <Bouton petit onClick={() => cocherSalariesVisibles(true)}>{t("tickets.glpi.cocher_affiches", { n: salariesVisibles.length })}</Bouton>
                    <Bouton petit onClick={() => cocherSalariesVisibles(false)}>{t("tickets.glpi.decocher_affiches")}</Bouton>
                    <Bouton petit onClick={viderSalaries}>{t("tickets.glpi.tout_decocher")}</Bouton>
                    {filtresSalariesActifs && <Bouton petit variante="discret" onClick={() => setFu(FILTRES_U_VIDES)}>{t("tickets.glpi.effacer_filtres")}</Bouton>}
                  </div>
                </>
              )}
              {imp.salaries.length === 0 ? <p className="muted">{t("tickets.glpi.aucun_utilisateur_glpi")}</p> : (
                <Tableau legende={t("tickets.glpi.legende_salaries")} legendeMasquee colonnes={colonnesSalaries} lignes={salariesVisibles} cleLigne={(u) => u.externe_id}
                         empilable vide={t("tickets.glpi.vide_salaries_filtre")} />
              )}
              <div className="k-rangee">
                <Bouton variante="principal" onClick={applyImport}>{t("tickets.glpi.bouton_importer", { a: nA, u: nU })}</Bouton>
              </div>
            </div>
          )}
        </GroupeReglages>
      )}

      {data.config.actif && (
        <GroupeReglages titre={t("tickets.glpi.exporter_titre")}
          aide={t("tickets.glpi.exporter_aide")}>
          <div className="k-rangee"><Bouton onClick={previewExport} disabled={busy}>{t("tickets.glpi.preparer_export")}</Bouton></div>
          {exp && (
            <div className="k-pile k-espace-haut">
              {!exp.profil_trouve && <p className="k-encadre danger">{t("tickets.glpi.profil_introuvable", { profil: exp.profil })}</p>}
              <Tableau legende={t("tickets.glpi.legende_export")} legendeMasquee colonnes={colonnesExport} lignes={exp.salaries} empilable vide={t("tickets.glpi.vide_export")} />
              <div className="k-rangee">
                <Bouton variante="principal" onClick={applyExport}>{t("tickets.glpi.bouton_exporter", { n: nX })}</Bouton>
              </div>
            </div>
          )}
        </GroupeReglages>
      )}

      <Outcome outcome={outcome} />

      {history.length > 0 && (
        <GroupeReglages titre={t("tickets.glpi.historique_titre")}>
          <Tableau legende={t("tickets.glpi.legende_historique")} legendeMasquee colonnes={colonnesHistorique} lignes={history} empilable />
        </GroupeReglages>
      )}
    </>
  );
}
