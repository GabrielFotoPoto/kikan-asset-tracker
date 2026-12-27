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
import { api, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { avecVerrouSynchrone } from "../baisseConservation.js";
import { formaterDate, formaterDateHeure } from "../format.js";
import { Feedback } from "../components/Notifications.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { t, tn } from "../i18n.js";
import {
  aTraiterRgpd, dureeTraceAppliquee, effacerChampsEnvoyes, enregistrerDemandesPoste, enregistrerRetentionRgpd,
  typeDocumentRgpd,
} from "../pilotage.js";

// Purge RGPD : duree de conservation et delai de grace (reglages), salaries a purger, quarantaine des PDF du partage, liste pour la GED.
export default function Rgpd() {
  const { user } = useAuth();
  const confirm = useConfirm();
  const writable = canWrite(user.role, "entites"); // informatique
  const [reg, setReg] = useState({
    mois: 12, delai_grace_jours: 30,
    retention_tickets_clos_mois: 24, retention_violations_mois: 60, retention_stats_tickets_mois: 60,
    retention_audit_mois: 0, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, purge_audit_heure: 3, retention_vm_disparues_mois: 12,
    retention_demandes_poste_mois: 12,
  });
  const regEnregistre = useRef(null);
  const demandesEnregistree = useRef(12);
  const verrouReglagesRef = useRef(false);
  const verrouDemandesRef = useRef(false);
  const [etat, setEtat] = useState(null);
  const [preview, setPreview] = useState(null);
  const [etatPurge, setEtatPurge] = useState(null);
  const [docs, setDocs] = useState([]);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  // Avant le premier chargement, le formulaire ne montre que des valeurs par defaut : rien n'est enregistrable, et ce qui
  // est deja saisi est reapplique par-dessus la reponse du serveur.
  const [charge, setCharge] = useState(false);
  const saisie = useRef({});
  const saisir = (cle, valeur) => {
    saisie.current[cle] = valeur;
    setReg((actuel) => ({ ...actuel, [cle]: valeur }));
  };

  const load = async () => {
    const [r, e, d, p] = await Promise.all([
      api.get("/rgpd/retention"), api.get("/rgpd/etat"), api.get("/rgpd/documents"), api.get("/rgpd/purge-audit/etat"),
    ]);
    setReg({ ...r, ...saisie.current }); setCharge(true);
    regEnregistre.current = r;
    demandesEnregistree.current = r.retention_demandes_poste_mois ?? 12;
    setEtat(e); setDocs(d.documents); setEtatPurge(p);
  };
  useEffect(() => { if (writable) load().catch((e) => setErr(errorText(e))); }, [writable]);

  const run = async (fn, ok) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (ok) setMsg(ok(r)); await load(); } catch (e) { setErr(errorText(e)); }
  };

  const save = async () => {
    if (!charge) return;
    await avecVerrouSynchrone(verrouReglagesRef, async () => {
      setErr(null); setMsg(null);
      try {
        const res = await enregistrerRetentionRgpd({
          enregistre: regEnregistre.current,
          reg,
          lireServeur: () => api.get("/rgpd/retention"),
          confirmerBaisse: ({ baisses, message }) => {
            const multiple = baisses.length > 1;
            const titreParCle = {
              retention_vm_disparues_mois: () => t("exploitation.rgpd.baisse_vm_titre"),
              retention_audit_mois: () => t("exploitation.rgpd.baisse_audit_titre"),
              retention_reprise_audit_mois: () => t("exploitation.rgpd.baisse_reprise_audit_titre"),
            };
            const title = multiple
              ? t("exploitation.rgpd.baisse_multiple_titre")
              : (titreParCle[baisses[0]?.cle] || titreParCle.retention_vm_disparues_mois)();
            return confirm({
              title,
              message: multiple ? t("exploitation.rgpd.baisse_multiple_intro") : message,
              details: multiple ? (
                <ul className="k-liste-puces confirm-detail">
                  {baisses.map((b) => <li key={b.cle}>{b.message}</li>)}
                </ul>
              ) : undefined,
              confirmLabel: t("exploitation.rgpd.baisse_vm_confirmer"),
              danger: true,
            });
          },
          envoyer: (corps) => api.put("/rgpd/retention", corps),
        });
        if (!res.enregistre) {
          if (res.annule && res.maj) {
            regEnregistre.current = res.maj;
            demandesEnregistree.current = res.maj.retention_demandes_poste_mois ?? demandesEnregistree.current;
            setReg({ ...res.maj, ...saisie.current });
          } else if (res.sansChangement) {
            setMsg(t("exploitation.rgpd.reglages_enregistres"));
          }
          return;
        }
        effacerChampsEnvoyes(saisie.current, res.corps);
        setMsg(t("exploitation.rgpd.reglages_enregistres"));
        await load();
      } catch (e) { setErr(errorText(e)); }
    });
  };
  const saveDemandesPoste = async () => {
    if (!charge) return;
    await avecVerrouSynchrone(verrouDemandesRef, async () => {
      const mois = Number(reg.retention_demandes_poste_mois);
      setErr(null); setMsg(null);
      try {
        const res = await enregistrerDemandesPoste({
          enregistre: demandesEnregistree.current,
          mois,
          lireApercu: () => api.get(`/rgpd/retention?apercu_demandes_poste_mois=${mois}`),
          confirmerBaisse: ({ message }) => confirm({
            title: t("exploitation.rgpd.baisse_demandes_poste_titre"),
            message,
            confirmLabel: t("exploitation.rgpd.baisse_demandes_poste_confirmer"),
            danger: true,
          }),
          envoyer: (corps) => api.put("/rgpd/retention", corps),
        });
        if (!res.enregistre) {
          if (res.annule && res.maj) {
            regEnregistre.current = res.maj;
            if (res.maj.retention_demandes_poste_mois != null) {
              demandesEnregistree.current = res.maj.retention_demandes_poste_mois;
            }
            setReg({ ...res.maj, ...saisie.current });
          } else if (res.sansChangement) {
            setMsg(t("exploitation.rgpd.reglages_enregistres"));
          }
          return;
        }
        delete saisie.current.retention_demandes_poste_mois;
        setMsg(t("exploitation.rgpd.reglages_enregistres"));
        await load();
      } catch (e) { setErr(errorText(e)); }
    });
  };
  const saveHeurePurge = async () => {
    if (!charge) return;
    run(async () => {
      await api.put("/rgpd/retention", { purge_audit_heure: Number(reg.purge_audit_heure) });
      delete saisie.current.purge_audit_heure;
    }, () => t("exploitation.rgpd.reglages_enregistres"));
  };
  const doPurgeAudit = async () => {
    if (!preview || !preview.retention_audit_mois || !preview.audit_count) return;
    const ok = await confirm({
      title: tn("exploitation.rgpd.purge_audit_titre", preview.audit_count),
      message: (
        <>
          {t("exploitation.rgpd.purge_audit_msg_avant", { date: formaterDate(preview.audit_date_limite) })}{" "}
          <strong>{t("exploitation.rgpd.action_irreversible")}</strong>{" "}{t("exploitation.rgpd.purge_audit_msg_apres")}
        </>
      ),
      confirmLabel: t("exploitation.rgpd.purge_audit_confirmer"), danger: true, requireText: t("exploitation.rgpd.mot_confirmation_purger"),
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-audit", {});
      setPreview(null);
      return r;
    }, (r) => tn("exploitation.rgpd.purge_audit_resultat", r.supprimees, { date: formaterDate(r.date_limite) }));
  };
  const doPurgeTickets = async () => {
    if (!preview || !preview.tickets_clos_count) return;
    const ok = await confirm({
      title: tn("exploitation.rgpd.purge_tickets_titre", preview.tickets_clos_count),
      message: <>{t("exploitation.rgpd.purge_tickets_msg")}{" "}<strong>{t("exploitation.rgpd.action_irreversible")}</strong></>,
      confirmLabel: t("exploitation.rgpd.purge_tickets_confirmer"), danger: true,
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-tickets", { ids: preview.tickets_clos.map((tk) => tk.id) });
      setPreview(null);
      return r;
    }, (r) => tn("exploitation.rgpd.purge_tickets_resultat", r.anonymises));
  };
  const doPurgeStatsTickets = async () => {
    if (!preview || !preview.tickets_stats_count) return;
    const ok = await confirm({
      title: tn("exploitation.rgpd.purge_stats_titre", preview.tickets_stats_count),
      message: <>{t("exploitation.rgpd.purge_stats_msg")}{" "}<strong>{t("exploitation.rgpd.action_irreversible")}</strong></>,
      confirmLabel: t("exploitation.rgpd.supprimer_definitivement"), danger: true,
    });
    if (!ok) return;
    run(async () => {
      const r = await api.post("/rgpd/purge-stats-tickets", { ids: preview.tickets_stats.map((tk) => tk.id) });
      setPreview(null);
      return r;
    }, (r) => tn("exploitation.rgpd.purge_stats_resultat", r.supprimes));
  };
  const doPreview = () => run(async () => { setPreview(await api.get("/rgpd/purge-preview")); });
  const doPurge = async () => {
    if (!preview || preview.count === 0) return;
    const ok = await confirm({
      title: tn("exploitation.rgpd.purge_salaries_titre", preview.count),
      message: (
        <>
          {t("exploitation.rgpd.purge_salaries_msg_avant")}{" "}<strong>{t("exploitation.rgpd.cette_action_irreversible")}</strong>{" "}
          {tn("exploitation.rgpd.purge_salaries_msg_apres", Number(reg.delai_grace_jours) || 0)}
        </>
      ),
      details: (
        <ul className="confirm-list" tabIndex={0} aria-label={t("exploitation.rgpd.salaries_purges_aria")}>
          {preview.candidats.map((c) => (
            <li key={c.id}><strong>{c.prenom} {c.nom}</strong><span className="muted">{t("exploitation.rgpd.sorti_le", { date: c.date_sortie })}</span></li>
          ))}
        </ul>
      ),
      confirmLabel: t("exploitation.rgpd.purger_definitivement"), danger: true, requireText: t("exploitation.rgpd.mot_confirmation_purger"),
    });
    if (!ok) return;
    run(
      async () => { const r = await api.post("/rgpd/purge", { ids: preview.candidats.map((c) => c.id) }); setPreview(null); return r; },
      (r) => {
        const salaries = tn("exploitation.rgpd.n_salaries_purges", r.count);
        const docsSuivis = tn("exploitation.rgpd.n_docs_suivis", r.documents);
        return r.en_attente
          ? t("exploitation.rgpd.purge_resultat_attente", { salaries, docs: docsSuivis, attente: r.en_attente })
          : t("exploitation.rgpd.purge_resultat", { salaries, docs: docsSuivis });
      },
    );
  };
  const retry = () => run(() => api.post("/rgpd/purge", { ids: [] }), (r) => tn("exploitation.rgpd.retry_resultat", r.deplaces, { attente: r.en_attente }));
  const suppr = async () => {
    const ok = await confirm({
      title: t("exploitation.rgpd.suppr_quarantaine_titre"),
      message: <>{t("exploitation.rgpd.suppr_quarantaine_msg")}{" "}<strong>{t("exploitation.rgpd.cette_action_irreversible")}</strong></>,
      confirmLabel: t("exploitation.rgpd.supprimer_definitivement"), danger: true,
    });
    if (!ok) return;
    run(() => api.post("/rgpd/quarantaine/supprimer", {}), (r) => {
      const docsSupprimes = tn("exploitation.rgpd.n_docs_supprimes", r.supprimes);
      return r.echecs
        ? t("exploitation.rgpd.suppr_resultat_echecs", { docs: docsSupprimes, echecs: tn("exploitation.stockage.n_echecs", r.echecs) })
        : t("exploitation.rgpd.suppr_resultat", { docs: docsSupprimes });
    });
  };
  const restore = (d) => run(() => api.post("/rgpd/quarantaine/restaurer", { ids: [d.id] }), () => t("exploitation.rgpd.doc_restaure"));
  const confirmGed = async () => {
    const ids = ged.map((d) => d.id);
    const ok = await confirm({
      title: tn("exploitation.rgpd.ged_confirm_titre", ids.length),
      message: t("exploitation.rgpd.ged_confirm_msg"),
      confirmLabel: t("exploitation.rgpd.ged_confirm_btn"),
    });
    if (!ok) return;
    run(() => api.post("/rgpd/ged/confirmer", { ids }), (r) => tn("exploitation.rgpd.ged_confirm_resultat", r.confirmes));
  };
  const copy = () => navigator.clipboard?.writeText(ged.map((d) => `${d.moteur}\t${d.reference}\t${d.echeance}`).join("\n")).then(() => setMsg(t("exploitation.rgpd.liste_copiee")));

  if (!writable) return <div><h1>{t("exploitation.rgpd.titre")}</h1><p className="muted">{t("exploitation.rgpd.reserve_it")}</p></div>;

  const quarantaine = docs.filter((d) => d.statut === "quarantaine");
  const attente = docs.filter((d) => d.statut === "a_deplacer");
  const ged = docs.filter((d) => d.statut === "ged_a_supprimer");
  const echus = quarantaine.filter((d) => d.echu).length;
  const aTraiter = aTraiterRgpd(etat, echus);
  const champ = (cle, defaut) => ({ value: reg[cle] ?? defaut, onChange: (e) => saisir(cle, e.target.value) });
  const echu = (d) => <span className="k-badges"><span className="chiffres">{d.echeance}</span>{d.echu && <BadgeStatut ton="danger">{t("exploitation.rgpd.badge_echu")}</BadgeStatut>}</span>;
  const libelleModePurge = (mode) => ({
    manuelle: t("exploitation.rgpd.purge_mode_manuelle"),
    planifiee: t("exploitation.rgpd.purge_mode_planifiee"),
  }[mode] || mode);
  const libelleIssuePurge = (issue) => ({
    ok: t("exploitation.rgpd.purge_issue_ok"),
    limitee: t("exploitation.rgpd.purge_issue_limitee"),
    suspendue: t("exploitation.rgpd.purge_issue_suspendue"),
    refusee: t("exploitation.rgpd.purge_issue_refusee"),
    illimitee: t("exploitation.rgpd.purge_issue_illimitee"),
  }[issue] || issue);
  const libelleMotifPurge = (motif) => ({
    garde_syslog: t("exploitation.rgpd.purge_motif_garde_syslog"),
    ligne_sans_rang: t("exploitation.rgpd.purge_motif_ligne_sans_rang"),
    origine_absente: t("exploitation.rgpd.purge_motif_origine_absente"),
    chaine_rompue: t("exploitation.rgpd.purge_motif_chaine_rompue"),
    retention_illimitee: t("exploitation.rgpd.purge_motif_retention_illimitee"),
    refusee: t("exploitation.rgpd.purge_motif_refusee"),
  }[motif] || t("exploitation.rgpd.purge_motif_refusee"));
  const heurePurgeTexte = `${String(Number(reg.purge_audit_heure ?? 3)).padStart(2, "0")}:00`;
  const texteProchainePurge = !etatPurge ? null : etatPurge.prochaine_execution
    ? t("exploitation.rgpd.purge_etat_prochaine", { date: formaterDateHeure(etatPurge.prochaine_execution) })
    : etatPurge.planification_active
      ? t("exploitation.rgpd.purge_etat_prochaine_illimitee")
      : t("exploitation.rgpd.purge_etat_prochaine_desactivee");

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("exploitation.rgpd.titre")}</h1>
      </div>
      <p className="k-intro">
        {t("exploitation.rgpd.intro")}
      </p>
      <Feedback err={err} msg={msg} />

      {aTraiter.length > 0 && (
        <section className="k-encadre attention k-marge-bas" aria-labelledby="titre-rgpd-a-traiter">
          <div>
            <h2 id="titre-rgpd-a-traiter" className="k-titre-encadre">{t("exploitation.rgpd.a_traiter")}</h2>
            <ul className="k-liste-puces">{aTraiter.map((item) => <li key={item}>{item}</li>)}</ul>
          </div>
        </section>
      )}

      <section className="card" aria-labelledby="titre-rgpd-reglages">
        <h2 id="titre-rgpd-reglages">{t("exploitation.rgpd.reglages_titre")}</h2>
        {/* noValidate : les bornes sont verifiees par le serveur, comme avant la charte (aucun blocage nouveau du navigateur). */}
        <form className="k-formulaire k-formulaire-large" noValidate onSubmit={(e) => { e.preventDefault(); save(); }}>
          <div className="k-grille-form">
            <Champ libelle={t("exploitation.rgpd.champ_mois")} type="number" min="0" max="240" {...champ("mois")} />
            <Champ libelle={t("exploitation.rgpd.champ_delai_grace")} type="number" min="0" max="365" {...champ("delai_grace_jours")} />
            <Champ libelle={t("exploitation.rgpd.champ_tickets_clos")} type="number" min="0" max="120" {...champ("retention_tickets_clos_mois", 24)} />
            <Champ libelle={t("exploitation.rgpd.champ_violations")} type="number" min="12" max="120" {...champ("retention_violations_mois", 60)} />
            <Champ libelle={t("exploitation.rgpd.champ_stats_tickets")} type="number" min="12" max="120" {...champ("retention_stats_tickets_mois", 60)} />
            <Champ libelle={t("exploitation.rgpd.champ_audit")} type="number" min="0" max="120" aide={t("exploitation.rgpd.champ_audit_aide")}
                   {...champ("retention_audit_mois", 0)} />
            <Champ libelle={t("exploitation.rgpd.champ_reprise_audit")} type="number" min="12" max="120"
                   aide={<>{Number(reg.retention_reprise_audit_mois ?? 60) < Number(reg.retention_audit_mois ?? 0)
                     ? t("exploitation.rgpd.champ_reprise_audit_plancher", { mois: Number(reg.retention_audit_mois) })
                     : t("exploitation.rgpd.champ_reprise_audit_aide")}{" "}{dureeTraceAppliquee(reg)}</>}
                   {...champ("retention_reprise_audit_mois", 60)} />
            <Champ libelle={t("exploitation.rgpd.champ_vm_disparues")} type="number" min="1" max="120" aide={t("exploitation.rgpd.champ_vm_disparues_aide")}
                   {...champ("retention_vm_disparues_mois", 12)} />
            <label className="k-case k-pleine">
              <input type="checkbox" checked={!!reg.purge_audit_planifiee}
                     onChange={(e) => saisir("purge_audit_planifiee", e.target.checked)} />
              <span>{t("exploitation.rgpd.champ_purge_planifiee", { heure: heurePurgeTexte })}</span>
            </label>
            <p className="k-aide k-pleine">{t("exploitation.rgpd.champ_purge_planifiee_aide")}</p>
          </div>
          <p className="k-aide">{t("exploitation.rgpd.reglages_aide", { heure: heurePurgeTexte })}</p>
          <div className="k-rangee fin">
            <Bouton variante="principal" type="submit" disabled={!charge} raccourci={t("exploitation.rgpd.raccourci_enregistrer")}>{t("commun.enregistrer")}</Bouton>
          </div>
        </form>
      </section>

      <section className="card" aria-labelledby="titre-rgpd-demandes-poste">
        <h2 id="titre-rgpd-demandes-poste">{t("exploitation.rgpd.demandes_poste_titre")}</h2>
        <form className="k-formulaire k-formulaire-large" noValidate onSubmit={(e) => { e.preventDefault(); saveDemandesPoste(); }}>
          <div className="k-grille-form">
            <Champ libelle={t("exploitation.rgpd.champ_demandes_poste")} type="number" min="1" max="60"
                   aide={t("exploitation.rgpd.champ_demandes_poste_aide")}
                   {...champ("retention_demandes_poste_mois", 12)} />
          </div>
          <div className="k-rangee fin">
            <Bouton variante="principal" type="submit" disabled={!charge}>{t("commun.enregistrer")}</Bouton>
          </div>
        </form>
      </section>

      <section className="card" aria-labelledby="titre-rgpd-purge-audit-etat">
        <h2 id="titre-rgpd-purge-audit-etat">{t("exploitation.rgpd.purge_etat_titre")}</h2>
        <form className="k-formulaire k-formulaire-large k-marge-bas" noValidate onSubmit={(e) => { e.preventDefault(); saveHeurePurge(); }}>
          <div className="k-grille-form">
            <Champ libelle={t("exploitation.rgpd.champ_purge_heure")} type="number" min="0" max="23"
                   aide={t("exploitation.rgpd.champ_purge_heure_aide")}
                   {...champ("purge_audit_heure", 3)} />
          </div>
          <div className="k-rangee fin">
            <Bouton variante="principal" type="submit" disabled={!charge}>{t("commun.enregistrer")}</Bouton>
          </div>
        </form>
        {etatPurge && (
          <>
            {etatPurge.derniere_execution ? (
              <p>
                {t("exploitation.rgpd.purge_etat_derniere", {
                  date: formaterDateHeure(etatPurge.derniere_execution.date),
                  mode: libelleModePurge(etatPurge.derniere_execution.mode),
                  lignes: tn("exploitation.rgpd.purge_lignes", etatPurge.derniere_execution.lignes_purgees),
                  issue: libelleIssuePurge(etatPurge.derniere_execution.issue),
                })}
              </p>
            ) : <p className="muted">{t("exploitation.rgpd.purge_etat_aucune")}</p>}
            {etatPurge.derniere_execution?.motif && (
              <p className="muted">
                {t("exploitation.rgpd.purge_etat_motif", {
                  motif: libelleMotifPurge(etatPurge.derniere_execution.motif),
                })}
              </p>
            )}
            <p className="muted">{texteProchainePurge}</p>
          </>
        )}
      </section>

      <section className="card" aria-labelledby="titre-rgpd-purge">
        <h2 id="titre-rgpd-purge">{t("exploitation.rgpd.section1_titre")}</h2>
        <div className="k-rangee k-marge-bas">
          <Bouton variante="principal" onClick={doPreview}>{t("exploitation.rgpd.previsualiser")}</Bouton>
          {preview && preview.count > 0 && <Bouton variante="danger-discret" onClick={doPurge}>{t("exploitation.rgpd.btn_purger", { n: preview.count })}</Bouton>}
          {preview && preview.tickets_clos_count > 0 && <Bouton variante="danger-discret" onClick={doPurgeTickets}>{t("exploitation.rgpd.btn_anonymiser_tickets", { n: preview.tickets_clos_count })}</Bouton>}
          {preview && preview.tickets_stats_count > 0 && <Bouton variante="danger-discret" onClick={doPurgeStatsTickets}>{t("exploitation.rgpd.btn_supprimer_stats", { n: preview.tickets_stats_count })}</Bouton>}
          {preview && preview.retention_audit_mois > 0 && preview.audit_count > 0 && <Bouton variante="danger-discret" onClick={doPurgeAudit}>{t("exploitation.rgpd.btn_purger_audit", { n: preview.audit_count })}</Bouton>}
          {attente.length > 0 && <Bouton onClick={retry}>{t("exploitation.rgpd.btn_reessayer_rangement", { n: attente.length })}</Bouton>}
        </div>
        {preview && (
          preview.count === 0 ? <p className="muted">{t("exploitation.rgpd.aucun_salarie")}</p> : (
            <Tableau legende={t("exploitation.rgpd.legende_salaries")} legendeMasquee lignes={preview.candidats} empilable colonnes={[
              { cle: "matricule", titre: t("exploitation.rgpd.col_matricule"), rendu: (c) => (c.matricule ? <span className="k-id">{c.matricule}</span> : "-") },
              { cle: "salarie", titre: t("exploitation.rgpd.col_salarie"), rendu: (c) => `${c.prenom} ${c.nom}` },
              { cle: "date_sortie", titre: t("exploitation.rgpd.col_date_sortie") },
              { cle: "suppression_prevue", titre: t("exploitation.rgpd.col_echeance_conservation") },
            ]} />
          )
        )}
        {preview && preview.tickets_clos_count > 0 && (
          <div className="k-espace-haut">
            <h3>{t("exploitation.rgpd.tickets_clos_titre", { n: preview.tickets_clos_count })}</h3>
            <Tableau legende={t("exploitation.rgpd.tickets_clos_legende")} legendeMasquee lignes={preview.tickets_clos} empilable colonnes={[
              { cle: "reference", titre: t("exploitation.rgpd.col_reference"), rendu: (tk) => <span className="k-id">{tk.reference}</span> },
              { cle: "statut", titre: t("exploitation.rgpd.col_statut"), rendu: (tk) => <BadgeStatut domaine="ticket" code={tk.statut} /> },
              { cle: "ferme_le", titre: t("exploitation.rgpd.col_cloture_le"), rendu: (tk) => tk.ferme_le || "-" },
              { cle: "suppression_prevue", titre: t("exploitation.rgpd.col_echeance"), rendu: (tk) => tk.suppression_prevue || "-" },
            ]} />
          </div>
        )}
        {preview && preview.tickets_stats_count > 0 && (
          <div className="k-espace-haut">
            <h3>{t("exploitation.rgpd.stats_tickets_titre", { n: preview.tickets_stats_count })}</h3>
            <Tableau legende={t("exploitation.rgpd.stats_tickets_legende")} legendeMasquee lignes={preview.tickets_stats} empilable colonnes={[
              { cle: "reference", titre: t("exploitation.rgpd.col_reference"), rendu: (tk) => <span className="k-id">{tk.reference}</span> },
              { cle: "cree_le", titre: t("exploitation.rgpd.col_mois_creation"), rendu: (tk) => tk.cree_le || "-" },
              { cle: "suppression_prevue", titre: t("exploitation.rgpd.col_echeance"), rendu: (tk) => tk.suppression_prevue || "-" },
            ]} />
          </div>
        )}
        {preview && (
          <div className="k-espace-haut">
            <h3>{t("exploitation.rgpd.audit_titre")}</h3>
            {preview.retention_audit_mois === 0 ? (
              <p className="muted">{t("exploitation.rgpd.audit_illimite")}</p>
            ) : preview.audit_count === 0 ? (
              <p className="muted">{t("exploitation.rgpd.audit_aucune_entree", { date: formaterDate(preview.audit_date_limite), mois: preview.retention_audit_mois })}</p>
            ) : (
              <p className="muted">
                {tn("exploitation.rgpd.audit_entrees_anterieures", preview.audit_count, { date: formaterDate(preview.audit_date_limite), mois: preview.retention_audit_mois })}
              </p>
            )}
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="titre-rgpd-quarantaine">
        <h2 id="titre-rgpd-quarantaine">{t("exploitation.rgpd.section2_titre")}</h2>
        {quarantaine.length === 0 ? <p className="muted">{t("exploitation.rgpd.aucun_quarantaine")}</p> : (
          <>
            <div className="k-rangee k-marge-bas">
              <Bouton variante="danger-discret" disabled={echus === 0} onClick={suppr}>{t("exploitation.rgpd.btn_suppr_echus", { n: echus })}</Bouton>
            </div>
            <Tableau legende={t("exploitation.rgpd.legende_quarantaine")} legendeMasquee lignes={quarantaine} empilable colonnes={[
              { cle: "type_doc", titre: t("exploitation.rgpd.col_type"), rendu: typeDocumentRgpd },
              { cle: "moteur", titre: t("exploitation.rgpd.col_emplacement") },
              { cle: "echeance", titre: t("exploitation.rgpd.col_suppression_le"), rendu: echu },
              {
                cle: "actions", titre: t("exploitation.rgpd.col_actions"), classe: "k-actions", rendu: (d) => (d.type_doc === "piece_jointe"
                  ? <span className="muted">{t("exploitation.rgpd.non_restaurable")}</span>
                  : <Bouton petit onClick={() => restore(d)}>{t("exploitation.rgpd.remettre_origine")}</Bouton>),
              },
            ]} />
          </>
        )}
      </section>

      <section className="card" aria-labelledby="titre-rgpd-ged">
        <h2 id="titre-rgpd-ged">{t("exploitation.rgpd.section3_titre")}</h2>
        {ged.length === 0 ? <p className="muted">{t("exploitation.rgpd.aucun_ged")}</p> : (
          <>
            <div className="k-rangee k-marge-bas">
              <Bouton onClick={copy}>{t("exploitation.rgpd.copier_liste")}</Bouton>
              <Bouton variante="principal" onClick={confirmGed}>{t("exploitation.rgpd.btn_ged_supprimes", { n: ged.length })}</Bouton>
            </div>
            <Tableau legende={t("exploitation.rgpd.legende_ged")} legendeMasquee lignes={ged} empilable colonnes={[
              { cle: "moteur", titre: t("exploitation.rgpd.col_ged") },
              { cle: "reference", titre: t("exploitation.rgpd.col_reference"), rendu: (d) => <span className="k-id k-coupe">{d.reference}</span> },
              { cle: "echeance", titre: t("exploitation.rgpd.col_supprimer_avant"), rendu: echu },
            ]} />
          </>
        )}
      </section>
    </div>
  );
}
