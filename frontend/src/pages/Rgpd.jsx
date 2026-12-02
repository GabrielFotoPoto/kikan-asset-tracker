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
import { compter, formaterDate, pluriel } from "../format.js";
import { Feedback } from "../components/Notifications.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { aTraiterRgpd, corpsRetention, typeDocumentRgpd } from "../pilotage.js";

// Purge RGPD : duree de conservation et delai de grace (reglages), salaries a purger, quarantaine des PDF du partage, liste pour la GED.
export default function Rgpd() {
  const { user } = useAuth();
  const confirm = useConfirm();
  const writable = canWrite(user.role, "entites"); // informatique
  const [reg, setReg] = useState({
    mois: 12, delai_grace_jours: 30,
    retention_tickets_clos_mois: 24, retention_violations_mois: 60, retention_stats_tickets_mois: 60,
    retention_audit_mois: 0,
  });
  const [etat, setEtat] = useState(null);
  const [preview, setPreview] = useState(null);
  const [docs, setDocs] = useState([]);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = async () => {
    const [r, e, d] = await Promise.all([api.get("/rgpd/retention"), api.get("/rgpd/etat"), api.get("/rgpd/documents")]);
    setReg(r); setEtat(e); setDocs(d.documents);
  };
  useEffect(() => { if (writable) load().catch((e) => setErr(errorText(e))); }, [writable]);

  const run = async (fn, ok) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (ok) setMsg(ok(r)); await load(); } catch (e) { setErr(errorText(e)); }
  };

  const save = () => run(() => api.put("/rgpd/retention", corpsRetention(reg)), () => "Réglages enregistrés.");
  const doPurgeAudit = async () => {
    if (!preview || !preview.retention_audit_mois || !preview.audit_count) return;
    const ok = await confirm({
      title: `Purger ${compter(preview.audit_count, "entrée")} du journal d'audit ?`,
      message: (
        <>
          Les entrées antérieures au {formaterDate(preview.audit_date_limite)} seront supprimées définitivement (la date limite est recalculée au moment de la purge).{" "}
          <strong>Action irréversible.</strong> Les PDF scellés des remises ne sont pas concernés.
        </>
      ),
      confirmLabel: "Purger le journal d'audit", danger: true, requireText: "PURGER",
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-audit", {});
      setPreview(null);
      return r;
    }, (r) => `${compter(r.supprimees, "entrée")} du journal d'audit ${pluriel(r.supprimees, "supprimée")} (antérieures au ${formaterDate(r.date_limite)}).`);
  };
  const doPurgeTickets = async () => {
    if (!preview || !preview.tickets_clos_count) return;
    const ok = await confirm({
      title: `Anonymiser ${compter(preview.tickets_clos_count, "ticket")} clos ?`,
      message: <>Les textes libres et commentaires seront effacés et les liens salariés/actifs coupés. <strong>Action irréversible.</strong></>,
      confirmLabel: "Anonymiser les tickets", danger: true,
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-tickets", { ids: preview.tickets_clos.map((t) => t.id) });
      setPreview(null);
      return r;
    }, (r) => `${compter(r.anonymises, "ticket")} clos ${pluriel(r.anonymises, "anonymisé")}.`);
  };
  const doPurgeStatsTickets = async () => {
    if (!preview || !preview.tickets_stats_count) return;
    const ok = await confirm({
      title: `Supprimer ${compter(preview.tickets_stats_count, "ticket")} ${pluriel(preview.tickets_stats_count, "anonymisé")} ${pluriel(preview.tickets_stats_count, "échu", "échus")} ?`,
      message: <>Les lignes statistiques anonymes arrivées à échéance seront supprimées définitivement. <strong>Action irréversible.</strong></>,
      confirmLabel: "Supprimer définitivement", danger: true,
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-stats-tickets", { ids: preview.tickets_stats.map((t) => t.id) });
      setPreview(null);
      return r;
    }, (r) => `${compter(r.supprimes, "ticket")} ${pluriel(r.supprimes, "anonymisé")} ${pluriel(r.supprimes, "supprimé")}.`);
  };
  const doPreview = () => run(async () => { setPreview(await api.get("/rgpd/purge-preview")); });
  const doPurge = async () => {
    if (!preview || preview.count === 0) return;
    const ok = await confirm({
      title: `Purger ${compter(preview.count, "salarié")} ${pluriel(preview.count, "sorti")} ?`,
      message: (
        <>
          Leurs données seront supprimées de Kikan. <strong>Cette action est irréversible.</strong>{" "}
          Les PDF du partage passent en quarantaine {compter(reg.delai_grace_jours, "jour")} ; ceux de la GED sont à faire supprimer par l'équipe de la GED.
        </>
      ),
      details: (
        <ul className="confirm-list" tabIndex={0} aria-label="Salariés purgés">
          {preview.candidats.map((c) => (
            <li key={c.id}><strong>{c.prenom} {c.nom}</strong><span className="muted">Sorti le {c.date_sortie}</span></li>
          ))}
        </ul>
      ),
      confirmLabel: "Purger définitivement", danger: true, requireText: "PURGER",
    });
    if (!ok) return;
    run(async () => { const r = await api.post("/rgpd/purge", { ids: preview.candidats.map((c) => c.id) }); setPreview(null); return r; },
      (r) => `${compter(r.count, "salarié")} ${pluriel(r.count, "purgé")}, ${compter(r.documents, "document")} ${pluriel(r.documents, "suivi")}` + (r.en_attente ? `, ${r.en_attente} à réessayer (partage indisponible).` : "."));
  };
  const retry = () => run(() => api.post("/rgpd/purge", { ids: [] }), (r) => `${compter(r.deplaces, "document")} ${pluriel(r.deplaces, "rangé")} en quarantaine, ${r.en_attente} encore en attente.`);
  const suppr = async () => {
    const ok = await confirm({
      title: "Supprimer définitivement les PDF en quarantaine ?",
      message: <>Seuls les PDF dont le délai de grâce est écoulé sont supprimés. <strong>Cette action est irréversible.</strong></>,
      confirmLabel: "Supprimer définitivement", danger: true,
    });
    if (!ok) return;
    run(() => api.post("/rgpd/quarantaine/supprimer", {}), (r) => `${compter(r.supprimes, "document")} ${pluriel(r.supprimes, "supprimé")}` + (r.echecs ? `, ${compter(r.echecs, "échec")}` : "") + ".");
  };
  const restore = (d) => run(() => api.post("/rgpd/quarantaine/restaurer", { ids: [d.id] }), () => "Document remis à son emplacement d'origine.");
  const confirmGed = async () => {
    const ids = ged.map((d) => d.id);
    const ok = await confirm({
      title: `Confirmer la suppression de ${compter(ids.length, "document")} de la GED ?`,
      message: "Confirmez seulement si l'équipe de la GED a bien supprimé ces documents de son côté.",
      confirmLabel: "Oui, ils sont supprimés",
    });
    if (!ok) return;
    run(() => api.post("/rgpd/ged/confirmer", { ids }), (r) => `${compter(r.confirmes, "document")} ${pluriel(r.confirmes, "confirmé")}.`);
  };
  const copy = () => navigator.clipboard?.writeText(ged.map((d) => `${d.moteur}\t${d.reference}\t${d.echeance}`).join("\n")).then(() => setMsg("Liste copiée."));

  if (!writable) return <div><h1>Rétention RGPD</h1><p className="muted">Réservé au rôle informatique.</p></div>;

  const quarantaine = docs.filter((d) => d.statut === "quarantaine");
  const attente = docs.filter((d) => d.statut === "a_deplacer");
  const ged = docs.filter((d) => d.statut === "ged_a_supprimer");
  const echus = quarantaine.filter((d) => d.echu).length;
  const aTraiter = aTraiterRgpd(etat, echus);
  const champ = (cle, defaut) => ({ value: reg[cle] ?? defaut, onChange: (e) => setReg({ ...reg, [cle]: e.target.value }) });
  const echu = (d) => <span className="k-badges"><span className="chiffres">{d.echeance}</span>{d.echu && <BadgeStatut ton="danger">Échu</BadgeStatut>}</span>;

  return (
    <div>
      <div className="k-entete-page">
        <h1>Rétention RGPD</h1>
      </div>
      <p className="k-intro">
        Un salarié sorti est conservé jusqu'à sa date de sortie + la durée de conservation. La purge supprime ses données de Kikan ; ses PDF scellés
        vont dans le dossier A_PURGER du partage (quarantaine) puis sont supprimés après le délai de grâce. SharePoint et DocuWare : Kikan liste les
        documents, l'équipe de la GED les supprime.
      </p>
      <Feedback err={err} msg={msg} />

      {aTraiter.length > 0 && (
        <section className="k-encadre attention k-marge-bas" aria-labelledby="titre-rgpd-a-traiter">
          <div>
            <h2 id="titre-rgpd-a-traiter" className="k-titre-encadre">À traiter</h2>
            <ul className="k-liste-puces">{aTraiter.map((t) => <li key={t}>{t}</li>)}</ul>
          </div>
        </section>
      )}

      <section className="card" aria-labelledby="titre-rgpd-reglages">
        <h2 id="titre-rgpd-reglages">Réglages</h2>
        {/* noValidate : les bornes sont verifiees par le serveur, comme avant la charte (aucun blocage nouveau du navigateur). */}
        <form className="k-formulaire k-formulaire-large" noValidate onSubmit={(e) => { e.preventDefault(); save(); }}>
          <div className="k-grille-form">
            <Champ libelle="Conservation après sortie (mois)" type="number" min="0" max="240" {...champ("mois")} />
            <Champ libelle="Délai de grâce avant suppression des PDF (jours)" type="number" min="0" max="365" {...champ("delai_grace_jours")} />
            <Champ libelle="Conservation des tickets clos (mois)" type="number" min="0" max="120" {...champ("retention_tickets_clos_mois", 24)} />
            <Champ libelle="Dossiers violation de données, DPO (mois)" type="number" min="12" max="120" {...champ("retention_violations_mois", 60)} />
            <Champ libelle="Statistiques anonymes des tickets (mois)" type="number" min="12" max="120" {...champ("retention_stats_tickets_mois", 60)} />
            <Champ libelle="Conservation du journal d'audit (mois)" type="number" min="0" max="120" aide="0 = illimitée, sinon 6 à 120."
                   {...champ("retention_audit_mois", 0)} />
          </div>
          <p className="k-aide">Modifier la durée ne supprime rien : la purge se lance uniquement par le bouton. Le délai de grâce s'applique aux PDF purgés à partir de maintenant. Le rappel par e-mail se règle dans Paramétrage, E-mails.</p>
          <div className="k-rangee fin">
            <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">Enregistrer</Bouton>
          </div>
        </form>
      </section>

      <section className="card" aria-labelledby="titre-rgpd-purge">
        <h2 id="titre-rgpd-purge">1. Salariés à purger</h2>
        <div className="k-rangee k-marge-bas">
          <Bouton variante="principal" onClick={doPreview}>Prévisualiser</Bouton>
          {preview && preview.count > 0 && <Bouton variante="danger-discret" onClick={doPurge}>Purger ({preview.count})…</Bouton>}
          {preview && preview.tickets_clos_count > 0 && <Bouton variante="danger-discret" onClick={doPurgeTickets}>Anonymiser tickets clos ({preview.tickets_clos_count})…</Bouton>}
          {preview && preview.tickets_stats_count > 0 && <Bouton variante="danger-discret" onClick={doPurgeStatsTickets}>Supprimer stats tickets échues ({preview.tickets_stats_count})…</Bouton>}
          {preview && preview.retention_audit_mois > 0 && preview.audit_count > 0 && <Bouton variante="danger-discret" onClick={doPurgeAudit}>Purger le journal d'audit ({preview.audit_count})…</Bouton>}
          {attente.length > 0 && <Bouton onClick={retry}>Réessayer le rangement ({attente.length})</Bouton>}
        </div>
        {preview && (
          preview.count === 0 ? <p className="muted">Aucun salarié à purger pour l'instant.</p> : (
            <Tableau legende="Salariés à purger" legendeMasquee lignes={preview.candidats} empilable colonnes={[
              { cle: "matricule", titre: "Matricule", rendu: (c) => (c.matricule ? <span className="k-id">{c.matricule}</span> : "-") },
              { cle: "salarie", titre: "Salarié", rendu: (c) => `${c.prenom} ${c.nom}` },
              { cle: "date_sortie", titre: "Date de sortie" },
              { cle: "suppression_prevue", titre: "Échéance de conservation" },
            ]} />
          )
        )}
        {preview && preview.tickets_clos_count > 0 && (
          <div className="k-espace-haut">
            <h3>Tickets clos à anonymiser ({preview.tickets_clos_count})</h3>
            <Tableau legende="Tickets clos à anonymiser" legendeMasquee lignes={preview.tickets_clos} empilable colonnes={[
              { cle: "reference", titre: "Référence", rendu: (t) => <span className="k-id">{t.reference}</span> },
              { cle: "statut", titre: "Statut", rendu: (t) => <BadgeStatut domaine="ticket" code={t.statut} /> },
              { cle: "ferme_le", titre: "Clôture le", rendu: (t) => t.ferme_le || "-" },
              { cle: "suppression_prevue", titre: "Échéance", rendu: (t) => t.suppression_prevue || "-" },
            ]} />
          </div>
        )}
        {preview && preview.tickets_stats_count > 0 && (
          <div className="k-espace-haut">
            <h3>Statistiques tickets anonymes échues ({preview.tickets_stats_count})</h3>
            <Tableau legende="Statistiques tickets anonymes échues" legendeMasquee lignes={preview.tickets_stats} empilable colonnes={[
              { cle: "reference", titre: "Référence", rendu: (t) => <span className="k-id">{t.reference}</span> },
              { cle: "cree_le", titre: "Mois de création", rendu: (t) => t.cree_le || "-" },
              { cle: "suppression_prevue", titre: "Échéance", rendu: (t) => t.suppression_prevue || "-" },
            ]} />
          </div>
        )}
        {preview && (
          <div className="k-espace-haut">
            <h3>Journal d'audit</h3>
            {preview.retention_audit_mois === 0 ? (
              <p className="muted">Conservation illimitée (0) : aucune entrée à purger.</p>
            ) : preview.audit_count === 0 ? (
              <p className="muted">Aucune entrée antérieure au {formaterDate(preview.audit_date_limite)} (conservation : {preview.retention_audit_mois} mois).</p>
            ) : (
              <p className="muted">
                {compter(preview.audit_count, "entrée")} {pluriel(preview.audit_count, "antérieure")} au {formaterDate(preview.audit_date_limite)} (conservation : {preview.retention_audit_mois} mois).
              </p>
            )}
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="titre-rgpd-quarantaine">
        <h2 id="titre-rgpd-quarantaine">2. Quarantaine du partage (dossier A_PURGER)</h2>
        {quarantaine.length === 0 ? <p className="muted">Aucun document en quarantaine.</p> : (
          <>
            <div className="k-rangee k-marge-bas">
              <Bouton variante="danger-discret" disabled={echus === 0} onClick={suppr}>Supprimer définitivement les documents échus ({echus})…</Bouton>
            </div>
            <Tableau legende="Documents en quarantaine" legendeMasquee lignes={quarantaine} empilable colonnes={[
              { cle: "type_doc", titre: "Type", rendu: typeDocumentRgpd },
              { cle: "moteur", titre: "Emplacement" },
              { cle: "echeance", titre: "Suppression possible le", rendu: echu },
              {
                cle: "actions", titre: "Actions", classe: "k-actions", rendu: (d) => (d.type_doc === "piece_jointe"
                  ? <span className="muted">Non restaurable</span>
                  : <Bouton petit onClick={() => restore(d)}>Remettre à l'origine</Bouton>),
              },
            ]} />
          </>
        )}
      </section>

      <section className="card" aria-labelledby="titre-rgpd-ged">
        <h2 id="titre-rgpd-ged">3. Documents à faire supprimer par l'équipe de la GED</h2>
        {ged.length === 0 ? <p className="muted">Aucun document en attente.</p> : (
          <>
            <div className="k-rangee k-marge-bas">
              <Bouton onClick={copy}>Copier la liste</Bouton>
              <Bouton variante="principal" onClick={confirmGed}>La GED a supprimé ces documents ({ged.length})…</Bouton>
            </div>
            <Tableau legende="Documents à faire supprimer par la GED" legendeMasquee lignes={ged} empilable colonnes={[
              { cle: "moteur", titre: "GED" },
              { cle: "reference", titre: "Référence", rendu: (d) => <span className="k-id k-coupe">{d.reference}</span> },
              { cle: "echeance", titre: "À supprimer avant le", rendu: echu },
            ]} />
          </>
        )}
      </section>
    </div>
  );
}
