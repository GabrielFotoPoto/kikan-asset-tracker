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

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, downloadFile, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter, formaterDate, formaterDateHeure, pluriel } from "../format.js";
import { t, tn } from "../i18n.js";
import { tonDeClasse } from "../personnes.js";
import {
  applicationsDues, badgeEtat, badgeEtatApplication, libellePeriode, messageEncadre, texteEcheance,
} from "../revuePeriode.js";

const LIGNES_MAX = 500;
const jour = (d) => formaterDate(String(d || "").slice(0, 10));
const TON_ENCADRE = { info: "info", warn: "attention", err: "danger" };

// Badge d'une pastille calculee par revuePeriode.js : texte d'origine, ton de la charte.
function BadgeEtat({ badge }) {
  return <BadgeStatut ton={tonDeClasse(badge.classe)}>{badge.texte}</BadgeStatut>;
}

// Revue periodique des droits d'acces (ISO 27001 A.5.18) : anomalies, rapport "qui a acces a quoi", campagnes de validation, retraits.
export default function Revues() {
  const { user } = useAuth();
  const it = user.role === "informatique";
  const [tab, setTab] = useState("anomalies");
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const go = (t) => { setTab(t); setErr(null); setMsg(null); };
  const tabs = [
    ["anomalies", t("chartes.revues.tab_anomalies")],
    ["acces", t("chartes.revues.tab_acces")],
    ["revues", t("chartes.revues.tab_revues")],
    ...(it ? [["retraits", t("chartes.revues.tab_retraits")]] : []),
  ];
  return (
    <div>
      <h1>{t("chartes.revues.titre_page")}</h1>
      <p className="k-intro">
        {t("chartes.revues.intro")}
      </p>
      <Segmente libelle={t("chartes.revues.libelle_vues")} options={tabs} valeur={tab} onChange={go} className="k-vues" />
      <Feedback err={err} msg={msg} />
      {tab === "anomalies" && <Anomalies setErr={setErr} setMsg={setMsg} />}
      {tab === "acces" && <AccesRapport setErr={setErr} />}
      {tab === "revues" && <Campagnes it={it} setErr={setErr} setMsg={setMsg} />}
      {tab === "retraits" && it && <Retraits setErr={setErr} setMsg={setMsg} />}
    </div>
  );
}

const colMatricule = () => ({ cle: "matricule", titre: t("chartes.revues.col_matricule"), rendu: (l) => (l.matricule ? <span className="k-id">{l.matricule}</span> : "-") });
const colSalarie = () => ({ cle: "salarie", titre: t("chartes.revues.col_salarie"), rendu: (l) => l.salarie || "-" });
const colAnomalie = () => ({ cle: "anomalie", titre: t("chartes.revues.col_anomalie"), rendu: (l) => (l.anomalie ? <BadgeStatut ton="danger">{l.anomalie}</BadgeStatut> : "-") });

function Anomalies({ setErr, setMsg }) {
  const { user } = useAuth();
  const it = user.role === "informatique";
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [picked, setPicked] = useState(() => new Set());
  const load = () => api.get("/revues/anomalies").then((r) => { setData(r); setPicked(new Set()); }).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  const basculer = (a) => setPicked((cur) => { const n = new Set(cur); if (n.has(a.acces_id)) n.delete(a.acces_id); else n.add(a.acces_id); return n; });
  const cocherTout = (valeur) => setPicked(valeur ? new Set((data?.anomalies || []).map((a) => a.acces_id)) : new Set());
  const retirer = async (ids) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/revues/anomalies/retirer", { ids });
      const phrases = [`${compter(r.retires.length, "accès")} ${pluriel(r.retires.length, "retiré")}.`];
      if (r.refuses.length) phrases.push(`${compter(r.refuses.length, "accès")} déjà ${pluriel(r.refuses.length, "retiré")}, ignoré${r.refuses.length > 1 ? "s" : ""}.`);
      setMsg(phrases.join(" "));
      load();
    } catch (e) { setErr(errorText(e)); }
  };
  const retirerUn = async (a) => {
    const ok = await confirm({
      title: "Retirer l'accès ?",
      message: `L'accès de ${a.salarie || a.matricule || "ce salarié"} à ${a.application} passera à « non ». L'historique est conservé et une tâche sera créée dans Retraits pour confirmer que le droit a bien été coupé dans l'application.`,
      confirmLabel: "Retirer l'accès",
      danger: true,
    });
    if (ok) retirer([a.acces_id]);
  };
  const retirerLot = async () => {
    const ids = [...picked];
    const ok = await confirm({
      title: `Retirer ${ids.length} accès ?`,
      message: "Ces accès passeront à « non ». L'historique est conservé et une tâche sera créée dans Retraits pour chacun.",
      confirmLabel: `Retirer les ${ids.length} accès`,
      danger: true,
    });
    if (ok) retirer(ids);
  };
  if (!data) return <Loading label={t("chartes.revues.chargement_anomalies")} />;
  const colSalarieLien = {
    cle: "salarie", titre: t("chartes.revues.col_salarie"),
    rendu: (a) => (a.salarie ? <Link to="/utilisateurs" state={{ q: a.matricule || a.salarie }}>{a.salarie}</Link> : "-"),
  };
  const colonnes = [
    colMatricule(), colSalarieLien,
    { cle: "entite", titre: t("chartes.commun.entite"), rendu: (a) => a.entite || "-" }, { cle: "application", titre: t("chartes.commun.application") }, colAnomalie(),
    ...(it ? [{
      cle: "action", titre: "Action",
      rendu: (a) => <Bouton petit variante="danger" onClick={() => retirerUn(a)}>Retirer l'accès…</Bouton>,
    }] : []),
  ];
  return (
    <section className="card k-pile" aria-labelledby="titre-anomalies">
      <h2 id="titre-anomalies">{t("chartes.revues.titre_anomalies", { count: data.count })}</h2>
      <p className="muted">{t("chartes.revues.desc_anomalies")}</p>
      {data.count === 0 ? <p className="muted">{t("chartes.revues.aucune_anomalie")}</p> : (
        <>
          {it && (
            <div className="k-rangee">
              <strong role="status">{picked.size} {pluriel(picked.size, "sélectionné")}</strong>
              <Bouton variante="danger" disabled={!picked.size} onClick={retirerLot}>Retirer les accès sélectionnés ({picked.size})</Bouton>
              <Bouton variante="discret" onClick={() => cocherTout(picked.size !== data.anomalies.length)}>
                {picked.size === data.anomalies.length ? "Tout décocher" : "Tout cocher"}
              </Bouton>
            </div>
          )}
          <Tableau legende={t("chartes.revues.legende_anomalies")} legendeMasquee colonnes={colonnes} lignes={data.anomalies} cleLigne={(a) => a.acces_id} empilable
                   selection={it ? { choisis: picked, basculer, cocherTout, libelle: (a) => `${a.salarie || a.matricule || a.acces_id} - ${a.application}` } : undefined} />
        </>
      )}
    </section>
  );
}

function AccesRapport({ setErr }) {
  const [rows, setRows] = useState(null);
  const [ents, setEnts] = useState([]);
  const [apps, setApps] = useState([]);
  const [entite, setEntite] = useState("");
  const [appli, setAppli] = useState("");
  const q = () => { const p = new URLSearchParams(); if (entite) p.set("entite_id", entite); if (appli) p.set("application_id", appli); return p; };
  useEffect(() => { Promise.all([api.get("/entites"), api.get("/applications")]).then(([e, a]) => { setEnts(e); setApps(a); }).catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => {
    api.get("/revues/acces?" + q()).then((r) => setRows(r.rows.map((x, i) => ({ ...x, rang: i })))).catch((e) => setErr(errorText(e)));
  }, [entite, appli]);
  const exp = (format) => { const p = q(); p.set("format", format); downloadFile("/revues/acces?" + p, `kikan-acces.${format}`).catch((e) => setErr(errorText(e))); };
  const colonnes = [
    colMatricule(), colSalarie(),
    { cle: "entite", titre: t("chartes.commun.entite"), rendu: (r) => r.entite || "-" },
    { cle: "statut_salarie", titre: t("chartes.revues.col_statut"), rendu: (r) => <BadgeStatut domaine="salarie" code={r.statut_salarie} /> },
    { cle: "application", titre: t("chartes.commun.application") },
    { cle: "acces", titre: t("chartes.acces.col_acces"), rendu: (r) => <BadgeStatut ton={r.acces === "oui" ? "ok" : "neutre"}>{r.acces === "oui" ? t("chartes.revues.oui") : t("chartes.revues.non")}</BadgeStatut> },
    { cle: "note", titre: t("chartes.revues.col_precision"), rendu: (r) => r.note || "-" },
    colAnomalie(),
  ];
  return (
    <section className="card k-pile" aria-labelledby="titre-qui-a-acces">
      <h2 id="titre-qui-a-acces">{t("chartes.revues.tab_acces")}</h2>
      <div className="k-filtres">
        <Champ libelle={t("chartes.commun.entite")} element="select" value={entite} onChange={(e) => setEntite(e.target.value)}>
          <option value="">{t("chartes.commun.toutes")}</option>{ents.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
        </Champ>
        <Champ libelle={t("chartes.commun.application")} element="select" value={appli} onChange={(e) => setAppli(e.target.value)}>
          <option value="">{t("chartes.commun.toutes")}</option>{apps.map((a) => <option key={a.id} value={a.id}>{a.nom}</option>)}
        </Champ>
      </div>
      <div className="k-rangee">
        <Bouton petit onClick={() => exp("xlsx")}>{t("chartes.revues.exporter_excel")}</Bouton>
        <Bouton petit onClick={() => exp("csv")}>{t("chartes.revues.exporter_csv")}</Bouton>
      </div>
      {!rows ? <Loading label={t("chartes.revues.chargement_acces")} /> : rows.length === 0 ? <p className="muted">{t("chartes.revues.aucun_acces")}</p> : (
        <Tableau legende={t("chartes.revues.legende_acces")} legendeMasquee colonnes={colonnes} lignes={rows.slice(0, LIGNES_MAX)} cleLigne={(r) => r.rang} empilable />
      )}
      {rows && rows.length > LIGNES_MAX && <p className="muted">{t("chartes.revues.limite_acces", { total: rows.length, max: LIGNES_MAX })}</p>}
    </section>
  );
}

function Campagnes({ it, setErr, setMsg }) {
  const [list, setList] = useState(null);
  const [sel, setSel] = useState(null);
  const [periodique, setPeriodique] = useState(null);
  const [preselection, setPreselection] = useState(null);
  const load = () => Promise.all([api.get("/revues"), api.get("/revues/periodique")])
    .then(([l, p]) => { setList(l); setPeriodique(p); }).catch((e) => { setErr(errorText(e)); setList((x) => x ?? []); });
  useEffect(() => { load(); }, []);
  if (sel) return <Detail id={sel} it={it} back={() => { setSel(null); load(); }} setErr={setErr} setMsg={setMsg} />;
  const enCours = periodique?.revue_en_cours;
  // Defile jusqu'au formulaire et y porte le focus (clavier, lecteur d'ecran).
  const allerAuLancement = () => {
    document.getElementById("lancer-revue")?.scrollIntoView({ behavior: "smooth" });
    document.getElementById("titre-lancer")?.focus({ preventScroll: true });
  };
  const colonnes = [
    {
      cle: "titre", titre: t("chartes.revues.col_revue"), rendu: (r) => (
        <span className="k-pile k-serre"><span>{r.titre}</span><span className="muted">{t("chartes.revues.lancee_le_par", { date: formaterDateHeure(r.cree_le), par: r.cree_par })}</span></span>
      ),
    },
    {
      cle: "statut", titre: t("chartes.acces.etat"), rendu: (r) => (r.statut === "cloturee"
        ? <BadgeStatut ton="ok">{t("chartes.revues.cloturee_le", { date: jour(r.cloture_le) })}</BadgeStatut>
        : <BadgeStatut domaine="revue" code={r.statut} />),
    },
    {
      cle: "perimetre", titre: t("chartes.revues.col_perimetre"), rendu: (r) => (r.complete ? <BadgeStatut ton="ok">{t("chartes.revues.perimetre_complete")}</BadgeStatut> : (
        <span className="k-pile k-serre"><BadgeStatut ton="attention">{t("chartes.revues.perimetre_partielle")}</BadgeStatut><span className="muted">{r.perimetre_libelle}</span></span>
      )),
    },
    { cle: "echeance", titre: t("chartes.revues.col_echeance"), classe: "chiffres", rendu: (r) => formaterDate(r.echeance) },
    { cle: "total", titre: t("chartes.acces.col_acces"), classe: "k-nombre" },
    { cle: "a_traiter", titre: t("chartes.revues.col_a_traiter"), classe: "k-nombre" },
    { cle: "maintenu", titre: t("chartes.revues.col_maintenus"), classe: "k-nombre" },
    { cle: "a_retirer", titre: t("chartes.revues.col_a_retirer"), classe: "k-nombre" },
    { cle: "ouvrir", titre: t("chartes.commun.action"), classe: "k-actions", rendu: (r) => <Bouton petit onClick={() => setSel(r.id)}>{t("chartes.revues.ouvrir")}</Bouton> },
  ];
  return (
    <div>
      {periodique && <RevuePeriodique situation={periodique} it={it} onAllerAuLancement={allerAuLancement} />}
      {periodique && periodique.applications.length > 0 && (
        <EcheancesApplications applications={periodique.applications} peutPreselectionner={it && !enCours} onPreselection={(ids) => {
          setPreselection({ ids });
          setTimeout(allerAuLancement, 0);
        }} />
      )}
      {it && periodique && !enCours && (
        <Lancer dateProposee={periodique.date_limite_proposee} preselection={preselection}
          onDone={(id) => { setMsg(t("chartes.revues.msg_lancee")); setPreselection(null); load(); setSel(id); }} setErr={setErr} />
      )}
      <section className="card k-pile" aria-labelledby="titre-revues">
        <h2 id="titre-revues">{t("chartes.revues.tab_revues")}</h2>
        {list === null ? <Loading label={t("chartes.revues.chargement_revues")} />
          : list.length === 0 ? <p className="muted">{t("chartes.revues.aucune_revue")}</p>
          : <Tableau legende={t("chartes.revues.legende_revues")} legendeMasquee colonnes={colonnes} lignes={list} empilable />}
      </section>
    </div>
  );
}

// Encadre "Revue periodique" (#238) : periode, derniere revue complete, prochaine echeance, etat. Des dates et des durees, tous les roles.
function RevuePeriodique({ situation: s, it, onAllerAuLancement }) {
  const message = messageEncadre(s);
  return (
    <section className="card k-pile" aria-labelledby="revue-periodique">
      <div className="k-entete-liste">
        <h2 id="revue-periodique">{t("chartes.revues.titre_periodique")}</h2>
        <BadgeEtat badge={badgeEtat(s.etat, s.jours_restants)} />
      </div>
      <dl className="k-liste-def">
        <dt>{t("chartes.revues.periode_smsi")}</dt>
        <dd><strong>{libellePeriode(s.periode_mois)}</strong>{it && <> <Link to="/parametres?onglet=revue-acces">{t("chartes.revues.modifier_parametrage")}</Link></>}</dd>
        <dt>{t("chartes.revues.derniere_complete")}</dt>
        <dd>{s.derniere_complete ? t("chartes.acces.derniere_revue", { titre: s.derniere_complete.titre, date: jour(s.derniere_complete.cloture_le) }) : t("chartes.commun.aucune")}</dd>
        <dt>{t("chartes.acces.prochaine_echeance")}</dt>
        <dd><strong>{texteEcheance(s.echeance)}</strong></dd>
      </dl>
      {message && (
        <div className={`k-encadre ${TON_ENCADRE[message.niveau] || "info"}`}>
          <span>{message.texte}</span>
          {it && message.lancer && <Bouton petit onClick={onAllerAuLancement}>{t("chartes.revues.aller_lancement")}</Bouton>}
        </div>
      )}
    </section>
  );
}

// Echeances par application (#238, etape 2) : applications actives a periode propre du perimetre. Des noms d'applications et des dates.
function EcheancesApplications({ applications, peutPreselectionner, onPreselection }) {
  const dues = applicationsDues(applications);
  const colonnes = [
    {
      cle: "nom", titre: t("chartes.commun.application"), rendu: (a) => (
        <span className="k-pile k-serre"><span>{a.nom}</span>{!a.acces_actifs && <span className="muted">{t("chartes.revues.aucun_acces_actif")}</span>}</span>
      ),
    },
    { cle: "periode", titre: t("chartes.acces.periode"), rendu: (a) => libellePeriode(a.periode_mois) },
    { cle: "derniere", titre: t("chartes.revues.derniere_revue_couvrant"), rendu: (a) => (a.derniere_revue ? `${a.derniere_revue.titre}, ${jour(a.derniere_revue.cloture_le)}` : t("chartes.commun.aucune")) },
    { cle: "echeance", titre: t("chartes.acces.prochaine_echeance"), classe: "chiffres", rendu: (a) => (a.echeance ? formaterDate(a.echeance) : t("chartes.acces.des_maintenant")) },
    { cle: "etat", titre: t("chartes.acces.etat"), rendu: (a) => <BadgeEtat badge={badgeEtatApplication(a.etat, a.jours_restants)} /> },
  ];
  return (
    <section className="card k-pile" aria-labelledby="echeances-applications">
      <h2 id="echeances-applications">{t("chartes.revues.titre_echeances_apps")}</h2>
      <p className="muted">
        {t("chartes.revues.desc_echeances_apps")}
      </p>
      <Tableau legende={t("chartes.revues.titre_echeances_apps")} legendeMasquee colonnes={colonnes} lignes={applications} cleLigne={(a) => a.application_id} empilable />
      {peutPreselectionner && dues.length > 0 && (
        <div className="k-rangee">
          <Bouton petit onClick={() => onPreselection(dues)}>{t("chartes.revues.preselectionner_dues", { count: dues.length })}</Bouton>
        </div>
      )}
    </section>
  );
}

function Lancer({ dateProposee, preselection, onDone, setErr }) {
  const [ents, setEnts] = useState([]);
  const [apps, setApps] = useState([]);
  const [titre, setTitre] = useState(() => t("chartes.revues.lancer_titre_defaut", { annee: new Date().getFullYear() }));
  const [echeance, setEcheance] = useState(dateProposee || "");
  const [entIds, setEntIds] = useState([]);
  const [appIds, setAppIds] = useState([]);
  useEffect(() => { Promise.all([api.get("/entites"), api.get("/applications")]).then(([e, a]) => { setEnts(e); setApps(a); }).catch(() => {}); }, []);
  // Preselection des applications dues : toutes les entites (sinon la revue ne couvrirait pas ces applications).
  useEffect(() => { if (preselection) { setAppIds(preselection.ids); setEntIds([]); } }, [preselection]);
  const toggle = (list, set, id) => set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const go = async (e) => {
    e.preventDefault(); setErr(null);
    try { const r = await api.post("/revues", { titre, echeance: echeance || null, entite_ids: entIds, application_ids: appIds }); onDone(r.id); }
    catch (ex) { setErr(errorText(ex)); }
  };
  return (
    <section className="card" id="lancer-revue" aria-labelledby="titre-lancer">
      <h2 id="titre-lancer" tabIndex={-1}>{t("chartes.revues.lancer_titre")}</h2>
      <form className="k-pile" onSubmit={go}>
        <div className="k-grille-form">
          <Champ libelle={t("chartes.revues.champ_titre")} value={titre} maxLength={120} onChange={(e) => setTitre(e.target.value)} />
          <Champ libelle={t("chartes.revues.champ_date_limite")} type="date" value={echeance} onChange={(e) => setEcheance(e.target.value)}
                 aide={t("chartes.revues.aide_date_limite")} />
        </div>
        <div className="k-deux-colonnes">
          <fieldset className="k-groupe-cases">
            <legend>{t("chartes.revues.entites_concernees")}</legend>
            <p className="k-aide">{t("chartes.revues.aide_entites")}</p>
            <ul className="k-liste-cases">{ents.map((x) => (
              <li key={x.id}><label className="k-case"><input type="checkbox" checked={entIds.includes(x.id)} onChange={() => toggle(entIds, setEntIds, x.id)} />{x.nom}</label></li>
            ))}</ul>
          </fieldset>
          <fieldset className="k-groupe-cases">
            <legend>{t("chartes.revues.apps_concernees")}</legend>
            <p className="k-aide">{t("chartes.revues.aide_apps")}</p>
            <ul className="k-liste-cases">{apps.map((a) => (
              <li key={a.id}><label className="k-case"><input type="checkbox" checked={appIds.includes(a.id)} onChange={() => toggle(appIds, setAppIds, a.id)} />{a.nom}</label></li>
            ))}</ul>
          </fieldset>
        </div>
        <p className="k-aide">
          {t("chartes.revues.aide_lancer_1")}<strong>{t("chartes.revues.aide_lancer_complete")}</strong>{t("chartes.revues.aide_lancer_2")}<strong>{t("chartes.revues.aide_lancer_toutes_entites")}</strong>{t("chartes.revues.aide_lancer_3")}
        </p>
        <div className="k-rangee">
          <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={!titre.trim()}>{t("chartes.revues.lancer_btn")}</Bouton>
        </div>
      </form>
    </section>
  );
}

function Detail({ id, it, back, setErr, setMsg }) {
  const { user } = useAuth();
  const confirm = useConfirm();
  const canDecide = canWrite(user.role, "revues");
  const [rev, setRev] = useState(null);
  const [data, setData] = useState({ total: 0, lignes: [] });
  const [filtre, setFiltre] = useState("a_traiter");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState(() => new Set());
  const [comment, setComment] = useState("");
  const titre = useRef(null);
  const load = async () => {
    // POST : le terme (nom, matricule) reste dans le corps, hors de l'adresse et des journaux d'acces.
    const corps = { limit: LIGNES_MAX, q: q.trim(), anomalies: filtre === "anomalies", decision: filtre && filtre !== "anomalies" ? filtre : null };
    const [r, l] = await Promise.all([api.get(`/revues/${id}`), api.post(`/revues/${id}/lignes/recherche`, corps)]);
    setRev(r); setData(l); setPicked(new Set());
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, [filtre, q]);
  // A l'ouverture d'une revue, le focus va sur son titre (le bouton Ouvrir a disparu avec la liste).
  const titrePose = useRef(false);
  useEffect(() => { if (rev && !titrePose.current) { titrePose.current = true; titre.current?.focus(); } }, [rev]);
  const run = async (fn, ok) => { setErr(null); setMsg(null); try { const r = await fn(); if (ok) setMsg(ok(r)); await load(); } catch (e) { setErr(errorText(e)); } };
  const decide = (decision) => run(() => api.post(`/revues/${id}/decisions`, { ids: [...picked], decision, commentaire: comment || null }), (r) => tn("chartes.revues.mises_a_jour", r.mises_a_jour));
  const cloturer = async () => {
    const ok = await confirm({
      title: t("chartes.revues.confirmer_cloturer_titre"),
      message: t("chartes.revues.confirmer_cloturer_msg"),
      confirmLabel: t("chartes.revues.confirmer_cloturer_btn"),
      danger: true,  // irreversible : Ctrl Entree ne confirme pas, le focus part sur Annuler
    });
    if (ok) run(() => api.post(`/revues/${id}/cloturer`, {}), (r) => tn("chartes.revues.cloturee_acces", r.acces_retires));
  };
  const basculer = (l) => setPicked((cur) => { const n = new Set(cur); if (n.has(l.id)) n.delete(l.id); else n.add(l.id); return n; });
  const cocherTout = (valeur) => setPicked(valeur ? new Set(data.lignes.map((l) => l.id)) : new Set());
  if (!rev) return <Loading label={t("chartes.revues.chargement_revue")} />;
  const open = rev.statut === "en_cours";
  const decidable = canDecide && open;
  const nb = picked.size;
  const colonnes = [
    colMatricule(), colSalarie(),
    { cle: "application", titre: t("chartes.commun.application") },
    { cle: "note", titre: t("chartes.revues.col_precision"), rendu: (l) => l.note || "-" },
    colAnomalie(),
    { cle: "decision", titre: t("chartes.revues.col_decision"), rendu: (l) => <BadgeStatut domaine="decision_revue" code={l.decision} /> },
    { cle: "decide_par", titre: t("chartes.revues.col_par"), rendu: (l) => l.decide_par || "-" },
    { cle: "commentaire", titre: t("chartes.revues.col_commentaire"), rendu: (l) => l.commentaire || "-" },
  ];
  return (
    <div>
      <p><Bouton variante="discret" onClick={back}><span aria-hidden="true">{"‹"}</span>{t("chartes.revues.retour_revues")}</Bouton></p>
      <section className="card k-pile" aria-labelledby="titre-revue">
        <div className="k-entete-liste">
          <h2 id="titre-revue" ref={titre} tabIndex={-1}>{rev.titre}</h2>
          <BadgeStatut domaine="revue" code={rev.statut} />
        </div>
        <p className="muted">
          {t("chartes.revues.detail_lancee", { date: formaterDateHeure(rev.cree_le), par: rev.cree_par })}
          {rev.echeance ? t("chartes.revues.detail_echeance", { date: formaterDate(rev.echeance) }) : ""}
          {rev.cloture_le ? t("chartes.revues.detail_cloturee", { date: formaterDateHeure(rev.cloture_le), par: rev.cloture_par }) : ""}.
        </p>
        <p>
          {t("chartes.revues.resume_acces_debut", { total: rev.total })}<strong>{rev.a_traiter}</strong>
          {t("chartes.revues.resume_a_traiter", {
            maintenu: tn("chartes.revues.maintenu", rev.maintenu),
            a_retirer: rev.a_retirer,
            anomalies: tn("chartes.revues.anomalie", rev.anomalies),
          })}
        </p>
        {it && (open || rev.rapport) && (
          <div className="k-rangee">
            {open && <Bouton onClick={cloturer}>{t("chartes.revues.cloturer_btn")}</Bouton>}
            {!open && rev.rapport && (
              <Bouton onClick={() => downloadFile(`/revues/${id}/rapport`, `revue-acces-${id}.pdf`).catch((e) => setErr(errorText(e)))}>{t("chartes.revues.telecharger_rapport")}</Bouton>
            )}
          </div>
        )}
        {it && open && <p className="k-aide">{t("chartes.revues.aide_cloture")}</p>}
        {rev.empreinte && <p className="muted">{t("chartes.revues.empreinte_rapport")}<span className="k-id">{rev.empreinte}</span></p>}
      </section>
      <section className="card k-pile" aria-label={t("chartes.revues.aria_acces_revue")}>
        <div className="k-filtres">
          <Champ libelle={t("chartes.revues.afficher")} element="select" value={filtre} onChange={(e) => setFiltre(e.target.value)}>
            <option value="a_traiter">{t("chartes.revues.filtre_a_traiter")}</option><option value="anomalies">{t("chartes.revues.tab_anomalies")}</option><option value="">{t("chartes.revues.filtre_tous")}</option>
            <option value="maintenu">{t("chartes.revues.filtre_maintenus")}</option><option value="a_retirer">{t("chartes.revues.filtre_a_retirer")}</option>
          </Champ>
          <Champ libelle={t("chartes.revues.rechercher_revue")} type="search" placeholder={t("chartes.revues.rechercher_placeholder")} value={q}
                 onChange={(e) => setQ(e.target.value)} className="k-filtre-large" />
        </div>
        {decidable && (
          <div className="k-pile">
            <Champ libelle={t("chartes.revues.commentaire_decision")} className="k-champ-moyen" maxLength={200} value={comment} onChange={(e) => setComment(e.target.value)} />
            <div className="k-rangee">
              <strong role="status">{tn("chartes.revues.selectionne", nb)}</strong>
              <Bouton variante="principal" disabled={!nb} onClick={() => decide("maintenu")}>{t("chartes.revues.btn_maintenir", { nb })}</Bouton>
              <Bouton variante="danger-discret" disabled={!nb} onClick={() => decide("a_retirer")}>{t("chartes.revues.btn_a_retirer", { nb })}</Bouton>
              <Bouton disabled={!nb} onClick={() => decide("a_traiter")}>{t("chartes.revues.btn_remettre")}</Bouton>
              {/* Sous 760 px, la case d'en-tete du tableau disparait avec les en-tetes : ce bouton la remplace. */}
              {data.lignes.length > 0 && (
                <Bouton variante="discret" onClick={() => cocherTout(nb !== data.lignes.length)}>
                  {nb === data.lignes.length ? t("chartes.revues.tout_decocher") : t("chartes.revues.tout_cocher")}
                </Bouton>
              )}
            </div>
          </div>
        )}
        {data.lignes.length === 0 ? <p className="muted">{t("chartes.revues.aucune_ligne")}</p> : (
          <Tableau legende={t("chartes.revues.legende_lignes")} legendeMasquee colonnes={colonnes} lignes={data.lignes} empilable
                   selection={decidable ? { choisis: picked, basculer, cocherTout, libelle: (l) => `${l.salarie || l.matricule || l.id} - ${l.application}` } : undefined} />
        )}
        {data.total > data.lignes.length && <p className="muted">{t("chartes.revues.limite_lignes", { total: data.total, affichees: data.lignes.length })}</p>}
      </section>
    </div>
  );
}

function Retraits({ setErr, setMsg }) {
  const [rows, setRows] = useState(null);
  const [picked, setPicked] = useState(() => new Set());
  const load = () => api.get("/revues/retraits").then((r) => { setRows(r); setPicked(new Set()); })
    .catch((e) => { setErr(errorText(e)); setRows((x) => x ?? []); });
  useEffect(() => { load(); }, []);
  const basculer = (r) => setPicked((cur) => { const n = new Set(cur); if (n.has(r.id)) n.delete(r.id); else n.add(r.id); return n; });
  const cocherTout = (valeur) => setPicked(valeur ? new Set((rows || []).map((r) => r.id)) : new Set());
  const confirmer = async () => {
    setErr(null); setMsg(null);
    try { const r = await api.post("/revues/retraits/confirmer", { ids: [...picked] }); setMsg(tn("chartes.revues.retrait_confirme", r.confirmes)); load(); } catch (e) { setErr(errorText(e)); }
  };
  const colonnes = [
    colMatricule(), colSalarie(),
    { cle: "application", titre: t("chartes.commun.application") },
    {
      cle: "revue", titre: t("chartes.revues.col_revue"), rendu: (r) => (
        <span className="k-pile k-serre"><span>{r.revue}</span><span className="muted">{t("chartes.revues.revue_cloturee_le", { date: formaterDateHeure(r.cloture_le) })}</span></span>
      ),
    },
    { cle: "commentaire", titre: t("chartes.revues.col_commentaire"), rendu: (r) => r.commentaire || "-" },
  ];
  if (!rows) return <Loading label={t("chartes.revues.chargement_retraits")} />;
  return (
    <section className="card k-pile" aria-labelledby="titre-retraits">
      <h2 id="titre-retraits">{t("chartes.revues.titre_retraits", { count: rows.length })}</h2>
      <p className="muted">{t("chartes.revues.desc_retraits")}</p>
      {rows.length === 0 ? <p className="muted">{t("chartes.revues.aucun_retrait")}</p> : (
        <>
          <div className="k-rangee">
            <strong role="status">{tn("chartes.revues.selectionne", picked.size)}</strong>
            <Bouton variante="principal" disabled={!picked.size} onClick={confirmer}>{t("chartes.revues.btn_retire_systeme", { nb: picked.size })}</Bouton>
            <Bouton variante="discret" onClick={() => cocherTout(picked.size !== rows.length)}>
              {picked.size === rows.length ? t("chartes.revues.tout_decocher") : t("chartes.revues.tout_cocher")}
            </Bouton>
          </div>
          <Tableau legende={t("chartes.revues.legende_retraits")} legendeMasquee colonnes={colonnes} lignes={rows} empilable
                   selection={{ choisis: picked, basculer, cocherTout, libelle: (r) => `${r.salarie || r.matricule || r.id} - ${r.application}` }} />
        </>
      )}
    </section>
  );
}
