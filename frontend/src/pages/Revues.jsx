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
  const tabs = [["anomalies", "Anomalies"], ["acces", "Qui a accès à quoi"], ["revues", "Revues"], ...(it ? [["retraits", "Retraits à confirmer"]] : [])];
  return (
    <div>
      <h1>Revue des accès</h1>
      <p className="k-intro">
        Contrôle périodique des droits d'accès aux applications (ISO 27001, A.5.18) : repérer les accès qui ne devraient plus exister, faire valider
        chaque accès par les RH de l'entité, puis conserver un rapport scellé de la revue.
      </p>
      <Segmente libelle="Vue de la revue des accès" options={tabs} valeur={tab} onChange={go} className="k-vues" />
      <Feedback err={err} msg={msg} />
      {tab === "anomalies" && <Anomalies setErr={setErr} setMsg={setMsg} />}
      {tab === "acces" && <AccesRapport setErr={setErr} />}
      {tab === "revues" && <Campagnes it={it} setErr={setErr} setMsg={setMsg} />}
      {tab === "retraits" && it && <Retraits setErr={setErr} setMsg={setMsg} />}
    </div>
  );
}

const colMatricule = { cle: "matricule", titre: "Matricule", rendu: (l) => (l.matricule ? <span className="k-id">{l.matricule}</span> : "-") };
const colSalarie = { cle: "salarie", titre: "Salarié", rendu: (l) => l.salarie || "-" };
const colAnomalie = { cle: "anomalie", titre: "Anomalie", rendu: (l) => (l.anomalie ? <BadgeStatut ton="danger">{l.anomalie}</BadgeStatut> : "-") };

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
  if (!data) return <Loading label="Chargement des anomalies" />;
  const colSalarieLien = {
    cle: "salarie", titre: "Salarié",
    rendu: (a) => (a.salarie ? <Link to="/utilisateurs" state={{ q: a.matricule || a.salarie }}>{a.salarie}</Link> : "-"),
  };
  const colonnes = [
    colMatricule, it ? colSalarieLien : colSalarie,
    { cle: "entite", titre: "Entité", rendu: (a) => a.entite || "-" }, { cle: "application", titre: "Application" }, colAnomalie,
    ...(it ? [{
      cle: "action", titre: "Action",
      rendu: (a) => <Bouton petit variante="danger" onClick={() => retirerUn(a)}>Retirer l'accès…</Bouton>,
    }] : []),
  ];
  return (
    <section className="card k-pile" aria-labelledby="titre-anomalies">
      <h2 id="titre-anomalies">Accès à vérifier ({data.count})</h2>
      <p className="muted">Accès actifs d'un salarié sorti ou dont la date de sortie est dépassée, ou vers une application désactivée. Sur votre périmètre.</p>
      {data.count === 0 ? <p className="muted">Aucune anomalie.</p> : (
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
          <Tableau legende="Accès à vérifier" legendeMasquee colonnes={colonnes} lignes={data.anomalies} cleLigne={(a) => a.acces_id} empilable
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
    colMatricule, colSalarie,
    { cle: "entite", titre: "Entité", rendu: (r) => r.entite || "-" },
    { cle: "statut_salarie", titre: "Statut", rendu: (r) => <BadgeStatut domaine="salarie" code={r.statut_salarie} /> },
    { cle: "application", titre: "Application" },
    { cle: "acces", titre: "Accès", rendu: (r) => <BadgeStatut ton={r.acces === "oui" ? "ok" : "neutre"}>{r.acces === "oui" ? "Oui" : "Non"}</BadgeStatut> },
    { cle: "note", titre: "Précision", rendu: (r) => r.note || "-" },
    colAnomalie,
  ];
  return (
    <section className="card k-pile" aria-labelledby="titre-qui-a-acces">
      <h2 id="titre-qui-a-acces">Qui a accès à quoi</h2>
      <div className="k-filtres">
        <Champ libelle="Entité" element="select" value={entite} onChange={(e) => setEntite(e.target.value)}>
          <option value="">Toutes</option>{ents.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
        </Champ>
        <Champ libelle="Application" element="select" value={appli} onChange={(e) => setAppli(e.target.value)}>
          <option value="">Toutes</option>{apps.map((a) => <option key={a.id} value={a.id}>{a.nom}</option>)}
        </Champ>
      </div>
      <div className="k-rangee">
        <Bouton petit onClick={() => exp("xlsx")}>Exporter (Excel)</Bouton>
        <Bouton petit onClick={() => exp("csv")}>Exporter (CSV)</Bouton>
      </div>
      {!rows ? <Loading label="Chargement des accès" /> : rows.length === 0 ? <p className="muted">Aucun accès.</p> : (
        <Tableau legende="Accès aux applications" legendeMasquee colonnes={colonnes} lignes={rows.slice(0, LIGNES_MAX)} cleLigne={(r) => r.rang} empilable />
      )}
      {rows && rows.length > LIGNES_MAX && <p className="muted">{rows.length} accès : les {LIGNES_MAX} premiers sont affichés, l'export contient tout.</p>}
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
      cle: "titre", titre: "Revue", rendu: (r) => (
        <span className="k-pile k-serre"><span>{r.titre}</span><span className="muted">lancée le {formaterDateHeure(r.cree_le)} par {r.cree_par}</span></span>
      ),
    },
    {
      cle: "statut", titre: "État", rendu: (r) => (r.statut === "cloturee"
        ? <BadgeStatut ton="ok">{`Clôturée le ${jour(r.cloture_le)}`}</BadgeStatut>
        : <BadgeStatut domaine="revue" code={r.statut} />),
    },
    {
      cle: "perimetre", titre: "Périmètre", rendu: (r) => (r.complete ? <BadgeStatut ton="ok">Complète</BadgeStatut> : (
        <span className="k-pile k-serre"><BadgeStatut ton="attention">Partielle</BadgeStatut><span className="muted">{r.perimetre_libelle}</span></span>
      )),
    },
    { cle: "echeance", titre: "Échéance", classe: "chiffres", rendu: (r) => formaterDate(r.echeance) },
    { cle: "total", titre: "Accès", classe: "k-nombre" },
    { cle: "a_traiter", titre: "À traiter", classe: "k-nombre" },
    { cle: "maintenu", titre: "Maintenus", classe: "k-nombre" },
    { cle: "a_retirer", titre: "À retirer", classe: "k-nombre" },
    { cle: "ouvrir", titre: "Action", classe: "k-actions", rendu: (r) => <Bouton petit onClick={() => setSel(r.id)}>Ouvrir</Bouton> },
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
          onDone={(id) => { setMsg("Revue lancée."); setPreselection(null); load(); setSel(id); }} setErr={setErr} />
      )}
      <section className="card k-pile" aria-labelledby="titre-revues">
        <h2 id="titre-revues">Revues</h2>
        {list === null ? <Loading label="Chargement des revues" />
          : list.length === 0 ? <p className="muted">Aucune revue pour le moment.</p>
          : <Tableau legende="Revues des accès" legendeMasquee colonnes={colonnes} lignes={list} empilable />}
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
        <h2 id="revue-periodique">Revue périodique</h2>
        <BadgeEtat badge={badgeEtat(s.etat, s.jours_restants)} />
      </div>
      <dl className="k-liste-def">
        <dt>Période (selon le SMSI)</dt>
        <dd><strong>{libellePeriode(s.periode_mois)}</strong>{it && <> <Link to="/parametres?onglet=revue-acces">modifier dans Paramétrage</Link></>}</dd>
        <dt>Dernière revue complète</dt>
        <dd>{s.derniere_complete ? `${s.derniere_complete.titre}, clôturée le ${jour(s.derniere_complete.cloture_le)}` : "aucune"}</dd>
        <dt>Prochaine échéance</dt>
        <dd><strong>{texteEcheance(s.echeance)}</strong></dd>
      </dl>
      {message && (
        <div className={`k-encadre ${TON_ENCADRE[message.niveau] || "info"}`}>
          <span>{message.texte}</span>
          {it && message.lancer && <Bouton petit onClick={onAllerAuLancement}>Aller au lancement de la revue</Bouton>}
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
      cle: "nom", titre: "Application", rendu: (a) => (
        <span className="k-pile k-serre"><span>{a.nom}</span>{!a.acces_actifs && <span className="muted">aucun accès actif</span>}</span>
      ),
    },
    { cle: "periode", titre: "Période", rendu: (a) => libellePeriode(a.periode_mois) },
    { cle: "derniere", titre: "Dernière revue la couvrant", rendu: (a) => (a.derniere_revue ? `${a.derniere_revue.titre}, ${jour(a.derniere_revue.cloture_le)}` : "aucune") },
    { cle: "echeance", titre: "Prochaine échéance", classe: "chiffres", rendu: (a) => (a.echeance ? formaterDate(a.echeance) : "dès maintenant") },
    { cle: "etat", titre: "État", rendu: (a) => <BadgeEtat badge={badgeEtatApplication(a.etat, a.jours_restants)} /> },
  ];
  return (
    <section className="card k-pile" aria-labelledby="echeances-applications">
      <h2 id="echeances-applications">Échéances par application</h2>
      <p className="muted">
        Applications qui ont une période de revue propre (catalogue des applications, page Accès applicatifs). Une application est couverte par une revue
        clôturée qui l'incluait pour toutes les entités (aucune application cochée = toutes).
      </p>
      <Tableau legende="Échéances par application" legendeMasquee colonnes={colonnes} lignes={applications} cleLigne={(a) => a.application_id} empilable />
      {peutPreselectionner && dues.length > 0 && (
        <div className="k-rangee">
          <Bouton petit onClick={() => onPreselection(dues)}>Présélectionner les applications dues dans « Lancer une revue » ({dues.length})</Bouton>
        </div>
      )}
    </section>
  );
}

function Lancer({ dateProposee, preselection, onDone, setErr }) {
  const [ents, setEnts] = useState([]);
  const [apps, setApps] = useState([]);
  const [titre, setTitre] = useState(`Revue des accès ${new Date().getFullYear()}`);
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
      <h2 id="titre-lancer" tabIndex={-1}>Lancer une revue</h2>
      <form className="k-pile" onSubmit={go}>
        <div className="k-grille-form">
          <Champ libelle="Titre" value={titre} maxLength={120} onChange={(e) => setTitre(e.target.value)} />
          <Champ libelle="Date limite (facultatif)" type="date" value={echeance} onChange={(e) => setEcheance(e.target.value)}
                 aide="Proposée d'après l'échéance périodique." />
        </div>
        <div className="k-deux-colonnes">
          <fieldset className="k-groupe-cases">
            <legend>Entités concernées</legend>
            <p className="k-aide">Aucune cochée = toutes, sous-entités comprises.</p>
            <ul className="k-liste-cases">{ents.map((x) => (
              <li key={x.id}><label className="k-case"><input type="checkbox" checked={entIds.includes(x.id)} onChange={() => toggle(entIds, setEntIds, x.id)} />{x.nom}</label></li>
            ))}</ul>
          </fieldset>
          <fieldset className="k-groupe-cases">
            <legend>Applications concernées</legend>
            <p className="k-aide">Aucune cochée = toutes.</p>
            <ul className="k-liste-cases">{apps.map((a) => (
              <li key={a.id}><label className="k-case"><input type="checkbox" checked={appIds.includes(a.id)} onChange={() => toggle(appIds, setAppIds, a.id)} />{a.nom}</label></li>
            ))}</ul>
          </fieldset>
        </div>
        <p className="k-aide">
          Une revue <strong>complète</strong> (toutes les entités, et toutes les applications à période globale : aucune case cochée suffit) repousse l'échéance périodique.
          Une application à période propre est couverte par toute revue de <strong>toutes les entités</strong> qui l'inclut.
        </p>
        <div className="k-rangee">
          <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={!titre.trim()}>Lancer la revue</Bouton>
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
  const decide = (decision) => run(() => api.post(`/revues/${id}/decisions`, { ids: [...picked], decision, commentaire: comment || null }), (r) => `${compter(r.mises_a_jour, "ligne")} ${pluriel(r.mises_a_jour, "mise")} à jour.`);
  const cloturer = async () => {
    const ok = await confirm({
      title: "Clôturer la revue ?",
      message: "Les accès « à retirer » passent à « non » dans Kikan et un rapport PDF scellé est enregistré. La revue ne pourra plus être modifiée.",
      confirmLabel: "Clôturer la revue",
      danger: true,  // irreversible : Ctrl Entree ne confirme pas, le focus part sur Annuler
    });
    if (ok) run(() => api.post(`/revues/${id}/cloturer`, {}), (r) => `Revue clôturée : ${r.acces_retires} accès ${pluriel(r.acces_retires, "passé")} à non, rapport scellé enregistré.`);
  };
  const basculer = (l) => setPicked((cur) => { const n = new Set(cur); if (n.has(l.id)) n.delete(l.id); else n.add(l.id); return n; });
  const cocherTout = (valeur) => setPicked(valeur ? new Set(data.lignes.map((l) => l.id)) : new Set());
  if (!rev) return <Loading label="Chargement de la revue" />;
  const open = rev.statut === "en_cours";
  const decidable = canDecide && open;
  const nb = picked.size;
  const colonnes = [
    colMatricule, colSalarie,
    { cle: "application", titre: "Application" },
    { cle: "note", titre: "Précision", rendu: (l) => l.note || "-" },
    colAnomalie,
    { cle: "decision", titre: "Décision", rendu: (l) => <BadgeStatut domaine="decision_revue" code={l.decision} /> },
    { cle: "decide_par", titre: "Par", rendu: (l) => l.decide_par || "-" },
    { cle: "commentaire", titre: "Commentaire", rendu: (l) => l.commentaire || "-" },
  ];
  return (
    <div>
      <p><Bouton variante="discret" onClick={back}><span aria-hidden="true">{"‹"}</span> Retour aux revues</Bouton></p>
      <section className="card k-pile" aria-labelledby="titre-revue">
        <div className="k-entete-liste">
          <h2 id="titre-revue" ref={titre} tabIndex={-1}>{rev.titre}</h2>
          <BadgeStatut domaine="revue" code={rev.statut} />
        </div>
        <p className="muted">
          Lancée le {formaterDateHeure(rev.cree_le)} par {rev.cree_par}{rev.echeance ? `, à terminer avant le ${formaterDate(rev.echeance)}` : ""}
          {rev.cloture_le ? `. Clôturée le ${formaterDateHeure(rev.cloture_le)} par ${rev.cloture_par}` : ""}.
        </p>
        <p>{rev.total} accès dans votre périmètre : <strong>{rev.a_traiter}</strong> à traiter, {rev.maintenu} {pluriel(rev.maintenu, "maintenu")}, {rev.a_retirer} à retirer, {compter(rev.anomalies, "anomalie")}.</p>
        {it && (open || rev.rapport) && (
          <div className="k-rangee">
            {open && <Bouton onClick={cloturer}>Clôturer la revue…</Bouton>}
            {!open && rev.rapport && (
              <Bouton onClick={() => downloadFile(`/revues/${id}/rapport`, `revue-acces-${id}.pdf`).catch((e) => setErr(errorText(e)))}>Télécharger le rapport scellé (PDF)</Bouton>
            )}
          </div>
        )}
        {it && open && <p className="k-aide">La clôture n'est possible que lorsque tous les accès sont décidés ; les accès « à retirer » passent alors à « non » dans Kikan et un rapport PDF scellé est enregistré.</p>}
        {rev.empreinte && <p className="muted">Empreinte du rapport (SHA-256) : <span className="k-id">{rev.empreinte}</span></p>}
      </section>
      <section className="card k-pile" aria-label="Accès de la revue">
        <div className="k-filtres">
          <Champ libelle="Afficher" element="select" value={filtre} onChange={(e) => setFiltre(e.target.value)}>
            <option value="a_traiter">À traiter</option><option value="anomalies">Anomalies</option><option value="">Tous</option>
            <option value="maintenu">Maintenus</option><option value="a_retirer">À retirer</option>
          </Champ>
          <Champ libelle="Rechercher dans la revue" type="search" placeholder="Nom, matricule, application" value={q}
                 onChange={(e) => setQ(e.target.value)} className="k-filtre-large" />
        </div>
        {decidable && (
          <div className="k-pile">
            <Champ libelle="Commentaire de la décision (facultatif)" className="k-champ-moyen" maxLength={200} value={comment} onChange={(e) => setComment(e.target.value)} />
            <div className="k-rangee">
              <strong role="status">{nb} {pluriel(nb, "sélectionné")}</strong>
              <Bouton variante="principal" disabled={!nb} onClick={() => decide("maintenu")}>Maintenir ({nb})</Bouton>
              <Bouton variante="danger-discret" disabled={!nb} onClick={() => decide("a_retirer")}>À retirer ({nb})</Bouton>
              <Bouton disabled={!nb} onClick={() => decide("a_traiter")}>Remettre à traiter</Bouton>
              {/* Sous 760 px, la case d'en-tete du tableau disparait avec les en-tetes : ce bouton la remplace. */}
              {data.lignes.length > 0 && (
                <Bouton variante="discret" onClick={() => cocherTout(nb !== data.lignes.length)}>
                  {nb === data.lignes.length ? "Tout décocher" : "Tout cocher"}
                </Bouton>
              )}
            </div>
          </div>
        )}
        {data.lignes.length === 0 ? <p className="muted">Aucune ligne pour ce filtre.</p> : (
          <Tableau legende="Lignes d'accès de la revue" legendeMasquee colonnes={colonnes} lignes={data.lignes} empilable
                   selection={decidable ? { choisis: picked, basculer, cocherTout, libelle: (l) => `${l.salarie || l.matricule || l.id} - ${l.application}` } : undefined} />
        )}
        {data.total > data.lignes.length && <p className="muted">{data.total} lignes : les {data.lignes.length} premières sont affichées, affinez le filtre.</p>}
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
    try { const r = await api.post("/revues/retraits/confirmer", { ids: [...picked] }); setMsg(`${compter(r.confirmes, "retrait")} ${pluriel(r.confirmes, "confirmé")}.`); load(); } catch (e) { setErr(errorText(e)); }
  };
  const colonnes = [
    colMatricule, colSalarie,
    { cle: "application", titre: "Application" },
    {
      cle: "revue", titre: "Revue", rendu: (r) => (
        <span className="k-pile k-serre"><span>{r.revue}</span><span className="muted">clôturée le {formaterDateHeure(r.cloture_le)}</span></span>
      ),
    },
    { cle: "commentaire", titre: "Commentaire", rendu: (r) => r.commentaire || "-" },
  ];
  if (!rows) return <Loading label="Chargement des retraits" />;
  return (
    <section className="card k-pile" aria-labelledby="titre-retraits">
      <h2 id="titre-retraits">Retraits à effectuer dans les applications ({rows.length})</h2>
      <p className="muted">Kikan est un registre : ces accès sont passés à « non » ici, mais le droit doit encore être retiré dans l'application concernée. Confirmez une fois l'action faite.</p>
      {rows.length === 0 ? <p className="muted">Aucun retrait en attente.</p> : (
        <>
          <div className="k-rangee">
            <strong role="status">{picked.size} {pluriel(picked.size, "sélectionné")}</strong>
            <Bouton variante="principal" disabled={!picked.size} onClick={confirmer}>Retiré dans le système ({picked.size})</Bouton>
            <Bouton variante="discret" onClick={() => cocherTout(picked.size !== rows.length)}>
              {picked.size === rows.length ? "Tout décocher" : "Tout cocher"}
            </Bouton>
          </div>
          <Tableau legende="Retraits à confirmer" legendeMasquee colonnes={colonnes} lignes={rows} empilable
                   selection={{ choisis: picked, basculer, cocherTout, libelle: (r) => `${r.salarie || r.matricule || r.id} - ${r.application}` }} />
        </>
      )}
    </section>
  );
}
