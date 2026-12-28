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

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, downloadFile, errorText, fetchDataUrl, postForm } from "../api.js";
import { useAuth } from "../auth.jsx";
import AvisImporte from "../components/AvisImporte.jsx";
import ActionsFuiteTicket from "../components/ActionsFuiteTicket.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import AppareilsCorrectif from "../components/AppareilsCorrectif.jsx";
import FicheCorrectif from "../components/FicheCorrectif.jsx";
import PropositionIa from "../components/PropositionIa.jsx";
import PropositionsEdr from "../components/PropositionsEdr.jsx";
import { CartePiecesJointes, EnteteTicket, ListeMessages } from "../components/FicheTicket.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import BadgeSuspicion, { IconeSuspicion } from "../components/charte/BadgeSuspicion.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import { useCompteurs } from "../compteurs.jsx";
import { CRITICITE_TICKET_LABELS, formaterDate, formaterDateHeure, libelleCanalTicket, libelleCriticiteTicket, libelleSecuriteTicket } from "../format.js";
import { t } from "../i18n.js";
import {
  actionsSecurite, delaiAppliqueCorrectif, descriptionSuspicion, estCampagne, expediteurInconnu, estFinal, etatSuspicion, formatDuree, messageNiveauSecurite,
  messageSuspicionEcartee, messageTransition, peutEcarterSuspicion, securiteActive, texteDelai72h, texteEcheanceCorrectif, tonEcheanceCorrectif, libelleMails, transitionsTicket, versSaisieLocale,
} from "../support.js";

const DOSSIER_VIDE = {
  sous_categorie: "", violation_donnees_potentielle: false, date_decouverte_violation: "", notification_dpo_le: "",
  notification_cnil_requise: "a_evaluer", confine_le: "", cause_racine: "", actions_correctives: "",
};

const versIso = (local) => (local ? new Date(local).toISOString() : null);

function dossierDepuis(sec) {
  return {
    sous_categorie: sec.sous_categorie || "",
    violation_donnees_potentielle: Boolean(sec.violation_donnees_potentielle),
    date_decouverte_violation: versSaisieLocale(sec.date_decouverte_violation),
    notification_dpo_le: versSaisieLocale(sec.notification_dpo_le),
    notification_cnil_requise: sec.notification_cnil_requise || "a_evaluer",
    confine_le: versSaisieLocale(sec.confine_le),
    cause_racine: sec.cause_racine || "",
    actions_correctives: sec.actions_correctives || "",
  };
}

// Fiche d'un ticket (informatique) : en-tete et actions de statut, puis deux colonnes (description et echanges ;
// informations, securite, pieces jointes). Les regles (transitions, niveaux de securite, cloture) restent au serveur.
export default function TicketDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const { recharger: rechargerCompteurs } = useCompteurs();
  const confirmer = useConfirm();
  const supprimer = useDialogueSuppression();
  const [ticket, setTicket] = useState(null);
  const [securite, setSecurite] = useState(null);
  const [secErr, setSecErr] = useState(null);
  const [dossier, setDossier] = useState(DOSSIER_VIDE);
  const [fiche, setFiche] = useState(null);
  const [actionsFuite, setActionsFuite] = useState([]);
  const [edrActif, setEdrActif] = useState(false);
  const [versionAppareils, setVersionAppareils] = useState(0);
  const [natures, setNatures] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [contenu, setContenu] = useState("");
  const [interne, setInterne] = useState(false);
  const [envoi, setEnvoi] = useState(false);
  const [vignettes, setVignettes] = useState({});
  const titreSuspicion = useRef(null);
  const titreSecurite = useRef(null);
  const [focusApresEcartement, setFocusApresEcartement] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      let erreurSec = null;
      const [tk, n, sec] = await Promise.all([
        api.get(`/tickets/${id}`),
        api.get("/tickets/natures?inclure_inactives=true"),
        api.get(`/tickets/${id}/securite`).catch((e) => { erreurSec = errorText(e); return null; }),
      ]);
      setTicket(tk);
      setSecErr(erreurSec);
      // Fiche illisible (nature changee entre-temps, panne passagere) : message, mais le ticket reste affiche.
      const f = tk.correctif ? await api.get(`/tickets/${id}/correctif`).catch((e) => { setErr(errorText(e)); return null; }) : null;
      setFiche(f);
      if (user?.role === "informatique") {
        const act = await api.get(`/fuites-fournisseurs/tickets/${id}/actions`).catch(() => null);
        setActionsFuite(Array.isArray(act?.actions) ? act.actions : []);
      } else {
        setActionsFuite([]);
      }
      if (f && user?.role === "informatique") {
        const regEdr = await api.get("/edr/reglages").catch(() => null);
        setEdrActif(Boolean(regEdr?.actif));
      } else {
        setEdrActif(false);
      }
      setNatures((n || []).filter((x) => x.actif || x.code === tk.nature_code));
      const avecDossier = Boolean(sec && sec.dossier !== null);
      setSecurite(avecDossier ? sec : null);
      if (avecDossier) setDossier(dossierDepuis(sec));
      const images = (tk.pieces_jointes || []).filter((p) => p.mime_type.startsWith("image/"));
      const map = {};
      await Promise.all(images.map(async (p) => {
        try { map[p.id] = await fetchDataUrl(`/tickets/${id}/pieces-jointes/${p.id}`); } catch { /* vignette facultative */ }
      }));
      setVignettes(map);
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setLoading(false);
    }
  }, [id, user?.role]);

  useEffect(() => { load(); }, [load]);

  // Le bouton disparait une fois la suspicion ecartee : le focus passe au titre de l'encadre plutot que de se perdre.
  useEffect(() => {
    if (focusApresEcartement && etatSuspicion(ticket)?.etat === "ecartee") {
      titreSuspicion.current?.focus();
      setFocusApresEcartement(false);
    }
  }, [focusApresEcartement, ticket]);

  // Un appel, son message de reussite puis le rechargement ; une erreur s'affiche en notification.
  const agir = async (appel, message, { compteurs = false } = {}) => {
    setErr(null); setMsg(null);
    try {
      await appel();
      setMsg(message);
      if (compteurs) rechargerCompteurs();
      await load();
      return true;
    } catch (e) {
      setErr(errorText(e));
      return false;
    }
  };

  const transition = async (a) => {
    if (a.confirmer && !(await confirmer({
      title: t("tickets.detail.confirm_annuler_titre"), message: t("tickets.detail.confirm_annuler_message"), confirmLabel: t("tickets.detail.confirm_annuler_bouton"), danger: true,
    }))) return;
    await agir(() => api.post(`/tickets/${id}/statut`, { statut: a.statut }), messageTransition(a.statut), { compteurs: true });
  };

  const qualifier = (patch) => agir(() => api.put(`/tickets/${id}`, patch), t("tickets.detail.msg_mis_a_jour"));

  const changerNiveau = (niveau) =>
    agir(() => api.post(`/tickets/${id}/securite/niveau`, { niveau_securite: niveau }), messageNiveauSecurite(niveau), { compteurs: true });

  const ecarterSuspicion = async () => {
    if (!(await confirmer({
      title: t("tickets.detail.confirm_ecarter_titre", { libelle: etatSuspicion(ticket).libelle }),
      message: <>{t("tickets.detail.confirm_ecarter_prefixe")} <span className="k-id">{ticket.reference}</span>{t("tickets.detail.confirm_ecarter_suite")}</>,
      details: (
        <ul className="k-liste-puces">
          <li>{t("tickets.detail.confirm_ecarter_detail_1")}</li>
          <li>{t("tickets.detail.confirm_ecarter_detail_2")}</li>
        </ul>
      ),
      confirmLabel: t("tickets.detail.ecarter_suspicion"),
    }))) return;
    const ok = await agir(() => api.del(`/tickets/${id}/securite/suspicion`), messageSuspicionEcartee(), { compteurs: true });
    if (ok) setFocusApresEcartement(true);
  };

  const publier = async (e) => {
    e.preventDefault();
    if (!contenu.trim()) return;
    const ok = await agir(() => api.post(`/tickets/${id}/commentaires`, { contenu, interne }),
      interne ? t("tickets.detail.msg_note_ajoutee") : t("tickets.detail.msg_reponse_publiee"));
    if (ok) setContenu("");
  };

  const deposer = async (e) => {
    const fichier = e.target.files?.[0];
    e.target.value = "";
    if (!fichier) return;
    setEnvoi(true);
    const fd = new FormData();
    fd.append("file", fichier);
    await agir(() => postForm(`/tickets/${id}/pieces-jointes`, fd), t("tickets.detail.msg_pj_ajoutee"));
    setEnvoi(false);
  };

  const supprimerPiece = async (pj) => {
    if (!(await supprimer({ quoi: t("tickets.detail.supprimer_pj_quoi"), elements: [{ cle: pj.id, libelle: pj.display_name }] }))) return;
    await agir(() => api.del(`/tickets/${id}/pieces-jointes/${pj.id}`), t("tickets.detail.msg_pj_supprimee"));
  };

  const sauverDossier = (e) => {
    e.preventDefault();
    agir(() => api.put(`/tickets/${id}/securite`, {
      sous_categorie: dossier.sous_categorie || null,
      violation_donnees_potentielle: dossier.violation_donnees_potentielle,
      date_decouverte_violation: versIso(dossier.date_decouverte_violation),
      notification_dpo_le: versIso(dossier.notification_dpo_le),
      notification_cnil_requise: dossier.violation_donnees_potentielle ? dossier.notification_cnil_requise : null,
      confine_le: versIso(dossier.confine_le),
      cause_racine: dossier.cause_racine || null,
      actions_correctives: dossier.actions_correctives || null,
    }), t("tickets.detail.msg_dossier_enregistre"));
  };

  if (loading && !ticket) return <Loading label={t("tickets.detail.chargement")} />;
  if (!ticket) {
    return (
      <div>
        <h1>{t("tickets.detail.introuvable")}</h1>
        <Feedback err={err} />
        <Link to="/tickets">{t("tickets.detail.retour")}</Link>
      </div>
    );
  }

  const clos = estFinal(ticket.statut);
  const transitions = transitionsTicket(ticket.statut);
  const suspicion = etatSuspicion(ticket);
  const txtCorrectif = texteEcheanceCorrectif(ticket.correctif, ticket.statut);
  const delaiCorrectif = delaiAppliqueCorrectif(ticket.correctif);
  const champ = (cle) => (e) => setDossier({ ...dossier, [cle]: e.target.value });
  const sousCategories = [
    ["phishing", t("tickets.detail.sc_phishing")],
    ["perte_vol_materiel", t("tickets.detail.sc_perte_vol")],
    ["malware", t("tickets.detail.sc_malware")],
    ["acces_non_autorise", t("tickets.detail.sc_acces_non_autorise")],
    ["fuite_donnees", t("tickets.detail.sc_fuite_donnees")],
    ["autre", t("tickets.detail.sc_autre")],
  ];

  return (
    <div>
      <EnteteTicket
        ticket={ticket}
        retour={{ vers: "/tickets", texte: t("tickets.detail.retour") }}
        badges={<>
          <BadgeStatut domaine="ticket" code={ticket.statut} />
          <BadgeStatut domaine="ticket_criticite" code={ticket.criticite}>{t("tickets.detail.badge_criticite", { valeur: libelleCriticiteTicket(ticket.criticite) })}</BadgeStatut>
          {txtCorrectif && <BadgeStatut ton={tonEcheanceCorrectif(ticket.correctif, ticket.statut)}>{txtCorrectif}</BadgeStatut>}
          {fiche?.exploitation && fiche.exploitation !== "aucune" && <BadgeStatut ton="attention">{t(`tickets.certfr.badge.${fiche.exploitation}`)}</BadgeStatut>}
          <BadgeSuspicion ticket={ticket} />
          {ticket.niveau_securite !== "aucun" && (
            <BadgeStatut domaine="ticket_securite" code={ticket.niveau_securite}>{t("tickets.detail.badge_securite", { valeur: libelleSecuriteTicket(ticket.niveau_securite) })}</BadgeStatut>
          )}
          <BadgeStatut>{t("tickets.detail.badge_canal", { valeur: libelleCanalTicket(ticket.canal) })}</BadgeStatut>
        </>}
        actions={transitions.length > 0 && (
          <div className="k-rangee">
            {transitions.map((a) => (
              <Bouton key={a.statut} variante={a.principal ? "principal" : "secondaire"} onClick={() => transition(a)}>{a.label}</Bouton>
            ))}
          </div>
        )}
      />
      <Feedback err={err} msg={msg} />

      <PropositionIa key={`proposition-${id}`} ticket={ticket}
                     onDecide={async () => { await load(); rechargerCompteurs(); }}
                     onVersSecurite={() => titreSecurite.current?.focus()} />

      {!ticket.demandeur_verifie && (
        <p className="k-encadre attention k-encadre-ticket">
          {expediteurInconnu(ticket)
            ? <span><strong>{t("tickets.detail.expediteur_inconnu_titre")}</strong> {t("tickets.detail.expediteur_inconnu_texte")}</span>
            : <span><strong>{t("tickets.detail.expediteur_non_verifie_titre")}</strong> {t("tickets.detail.expediteur_non_verifie_texte", { canal: libelleCanalTicket(ticket.canal) })}</span>}
          {!clos && !expediteurInconnu(ticket) && <Bouton petit onClick={() => qualifier({ demandeur_verifie: true })}>{t("tickets.detail.confirmer_demandeur")}</Bouton>}
        </p>
      )}

      {estCampagne(ticket) && (
        <section className="k-encadre k-encadre-ticket" aria-labelledby="titre-campagne">
          <div className="k-pile k-serre">
            <h2 id="titre-campagne" className="k-titre-encadre">{t("tickets.detail.campagne_titre", { mails: libelleMails(ticket.nb_mails) })}</h2>
            <dl className="k-liste-def">
              <dt>{t("tickets.detail.campagne_premier_mail")}</dt><dd>{formaterDateHeure(ticket.cree_le)}</dd>
              <dt>{t("tickets.detail.campagne_regroupement")}</dt><dd>{t("tickets.detail.campagne_regroupement_texte")}</dd>
              <dt>{t("tickets.detail.campagne_apres_resolution")}</dt><dd>{t("tickets.detail.campagne_apres_resolution_texte")}</dd>
              <dt>{t("tickets.detail.campagne_securite")}</dt><dd>{t("tickets.detail.campagne_securite_texte")}</dd>
            </dl>
            <p className="k-aide">{t("tickets.detail.campagne_aide")}</p>
          </div>
        </section>
      )}

      <div className="k-fiche-ticket">
        <div className="k-pile">
          <section className="card" aria-labelledby="titre-description">
            <h2 id="titre-description">{t("tickets.detail.description_titre")}</h2>
            <p className="k-message-texte">{ticket.description || <span className="muted">{t("tickets.detail.description_vide")}</span>}</p>
          </section>

          <section className="card" aria-labelledby="titre-echanges">
            <h2 id="titre-echanges">{t("tickets.detail.echanges_titre")}</h2>
            <ListeMessages commentaires={ticket.commentaires} vide={t("tickets.detail.echanges_vide")} avecMention />
            {!clos && (
              <form className="k-pile k-compositeur" onSubmit={publier}>
                <Segmente libelle={t("tickets.detail.type_message")} valeur={interne ? "interne" : "public"} onChange={(v) => setInterne(v === "interne")}
                          options={[["public", t("tickets.detail.reponse_publique")], ["interne", t("tickets.detail.note_interne_it")]]} />
                <Champ element="textarea" rows={4} libelle={interne ? t("tickets.detail.note_interne") : t("tickets.detail.reponse_publique")} value={contenu}
                       onChange={(e) => setContenu(e.target.value)} maxLength={4000} required
                       aide={interne ? t("tickets.detail.aide_interne") : t("tickets.detail.aide_public")} />
                <div className="k-rangee fin">
                  <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">
                    {interne ? t("tickets.detail.enregistrer_note") : t("tickets.detail.publier_reponse")}
                  </Bouton>
                </div>
              </form>
            )}
          </section>

          {fiche?.reference_certfr && (
            <AvisImporte key={`avis-${id}`} ticketId={id} fiche={fiche} clos={clos}
                         onApplique={async (texte) => { setMsg(texte); await load(); }} />
          )}

          {actionsFuite.length > 0 && (
            <ActionsFuiteTicket key={`fuites-act-${id}`} ticketId={id} actions={actionsFuite} clos={clos} onMaj={load} />
          )}

          {fiche && (
            <FicheCorrectif key={id} fiche={fiche} statut={ticket.statut} clos={clos}
                            onEnregistrer={(patch) => agir(() => api.put(`/tickets/${id}/correctif`, patch), t("tickets.correctif.msg_enregistree"))} />
          )}
          {fiche && user?.role === "informatique" && edrActif && (
            <PropositionsEdr
              key={`edr-prop-${id}`}
              ticketId={id}
              clos={clos}
              onAppareilsAjoutes={() => setVersionAppareils((v) => v + 1)}
            />
          )}
          {fiche && <AppareilsCorrectif key={`appareils-${id}`} ticketId={id} clos={clos} reloadKey={versionAppareils} />}
        </div>

        <div className="k-pile">
          {ticket.correctif && (
            <section className={ticket.statut !== "annule" && ticket.correctif.depasse ? "card k-pile k-carte-alerte" : "card k-pile"} aria-labelledby="titre-echeance-correctif">
              <div className="k-entete-liste">
                <h2 id="titre-echeance-correctif">{t("tickets.correctif.titre")}</h2>
                {txtCorrectif && <BadgeStatut ton={tonEcheanceCorrectif(ticket.correctif, ticket.statut)}>{txtCorrectif}</BadgeStatut>}
              </div>
              <p className="k-aide">
                {t("tickets.correctif.detail_ligne", {
                  echeance: formaterDate(ticket.correctif.echeance_le),
                  ouverture: formaterDate(ticket.cree_le),
                  delai: delaiCorrectif,
                })}
                {ticket.correctif.alerte_le ? t("tickets.correctif.detail_alerte", { alerte: formaterDate(ticket.correctif.alerte_le) }) : ""}
              </p>
            </section>
          )}

          <section className="card" aria-labelledby="titre-informations">
            <h2 id="titre-informations">{t("tickets.detail.informations_titre")}</h2>
            <dl className="k-liste-def">
              <dt>{t("tickets.detail.info_salarie")}</dt><dd>{ticket.user_nom || t(expediteurInconnu(ticket) ? "tickets.liste.expediteur_inconnu" : "tickets.liste.interne_it")}</dd>
              <dt>{t("tickets.detail.info_entite")}</dt><dd>{ticket.entite_nom || "-"}</dd>
              <dt>{t("tickets.detail.info_materiel")}</dt><dd>{ticket.materiel_modele ? `${ticket.materiel_marque || ""} ${ticket.materiel_modele}`.trim() : "-"}</dd>
              <dt>{t("tickets.detail.info_assigne")}</dt><dd>{ticket.assigne_a ? <span className="k-id">{ticket.assigne_a}</span> : "-"}</dd>
              <dt>{t("tickets.detail.info_mtta")}</dt><dd className="chiffres">{formatDuree(ticket.mtta_sec)}</dd>
              <dt>{t("tickets.detail.info_mttr")}</dt><dd className="chiffres">{formatDuree(ticket.mttr_sec)}</dd>
            </dl>
            {!clos && (
              <div className="k-pile k-qualification">
                <Champ libelle={t("tickets.liste.filtre_nature")} element="select" value={ticket.nature_code} onChange={(e) => qualifier({ nature_code: e.target.value })}>
                  {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
                </Champ>
                {!ticket.correctif && (
                  <Champ libelle={t("tickets.detail.champ_criticite_qualifiee")} element="select" value={ticket.criticite} onChange={(e) => qualifier({ criticite: e.target.value })}>
                    {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </Champ>
                )}
              </div>
            )}
          </section>

          <section className={securiteActive(ticket.niveau_securite) ? "card k-pile k-carte-alerte" : "card k-pile"} aria-labelledby="titre-securite">
            <div className="k-entete-liste">
              <h2 id="titre-securite" ref={titreSecurite} tabIndex={-1}>{t("tickets.detail.securite_titre")}</h2>
              <BadgeStatut domaine="ticket_securite" code={ticket.niveau_securite}>{t("tickets.detail.badge_niveau", { valeur: libelleSecuriteTicket(ticket.niveau_securite) })}</BadgeStatut>
            </div>
            <p className="k-aide">{t("tickets.detail.reserve_it")}</p>
            {suspicion && (
              <section className={suspicion.etat === "posee" ? "k-encadre attention" : "k-encadre neutre"} aria-labelledby="titre-suspicion">
                <div className="k-texte-encadre">
                  <h3 id="titre-suspicion" ref={titreSuspicion} tabIndex={-1} className="k-titre-encadre k-avec-icone">
                    <IconeSuspicion ecartee={suspicion.etat === "ecartee"} />
                    {suspicion.etat === "posee" ? t("tickets.detail.suspicion_titre", { libelle: suspicion.libelle }) : t("tickets.detail.suspicion_ecartee")}
                  </h3>
                  <p>{descriptionSuspicion(ticket)}</p>
                </div>
                {peutEcarterSuspicion(ticket) && (
                  <Bouton petit aria-describedby="titre-suspicion" onClick={ecarterSuspicion}>{t("tickets.detail.ecarter_suspicion")}</Bouton>
                )}
              </section>
            )}
            {!clos && (
              <div className="k-rangee">
                {actionsSecurite(ticket.niveau_securite).map((a) => (
                  <Bouton key={a.niveau} petit onClick={() => changerNiveau(a.niveau)}>{a.label}</Bouton>
                ))}
              </div>
            )}
            {secErr && <Feedback err={secErr} />}
            {securite && (
              <form className="k-pile" onSubmit={sauverDossier}>
                <Champ libelle={t("tickets.detail.sous_categorie")} element="select" value={dossier.sous_categorie} onChange={champ("sous_categorie")}>
                  <option value="">{t("tickets.detail.non_precisee")}</option>
                  {sousCategories.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Champ>
                <Champ libelle={t("tickets.detail.confinement")} type="datetime-local" value={dossier.confine_le} onChange={champ("confine_le")} />
                <label className="k-case">
                  <input type="checkbox" checked={dossier.violation_donnees_potentielle}
                         onChange={(e) => setDossier({ ...dossier, violation_donnees_potentielle: e.target.checked })} />
                  {t("tickets.detail.violation_case")}
                </label>
                {dossier.violation_donnees_potentielle && (
                  <>
                    {securite.date_decouverte_violation && (
                      <p className="k-encadre attention">
                        <span><strong>{t("tickets.detail.suivi_rgpd_prefixe")}</strong> {texteDelai72h(securite.date_decouverte_violation)}</span>
                      </p>
                    )}
                    <Champ libelle={t("tickets.detail.date_decouverte")} aide={t("tickets.detail.obligatoire")} type="datetime-local" required
                           value={dossier.date_decouverte_violation} onChange={champ("date_decouverte_violation")} />
                    <Champ libelle={t("tickets.detail.notification_dpo")} type="datetime-local" value={dossier.notification_dpo_le} onChange={champ("notification_dpo_le")} />
                    <Champ libelle={t("tickets.detail.notification_cnil")} element="select" value={dossier.notification_cnil_requise} onChange={champ("notification_cnil_requise")}>
                      <option value="a_evaluer">{t("tickets.detail.cnil_a_evaluer")}</option>
                      <option value="oui">{t("commun.oui")}</option>
                      <option value="non">{t("commun.non")}</option>
                    </Champ>
                  </>
                )}
                <Champ libelle={t("tickets.detail.cause_racine")} element="textarea" rows={2} aide={t("tickets.detail.aide_sans_nom")}
                       value={dossier.cause_racine} onChange={champ("cause_racine")} maxLength={3000} />
                <Champ libelle={t("tickets.detail.actions_correctives")} element="textarea" rows={2} aide={t("tickets.detail.aide_sans_nom")}
                       value={dossier.actions_correctives} onChange={champ("actions_correctives")} maxLength={3000} />
                <div className="k-rangee fin">
                  <Bouton variante="principal" type="submit">{t("tickets.detail.enregistrer_dossier")}</Bouton>
                </div>
              </form>
            )}
          </section>

          <CartePiecesJointes
            ticket={ticket} vignettes={vignettes} envoi={envoi} onDeposer={deposer}
            aide={t("tickets.detail.aide_pj")}
            onTelecharger={(pj) => downloadFile(`/tickets/${id}/pieces-jointes/${pj.id}`, pj.display_name).catch((e) => setErr(errorText(e)))}
            onSupprimer={clos ? undefined : supprimerPiece}
          />
        </div>
      </div>
    </div>
  );
}
