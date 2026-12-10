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
import { useConfirm } from "../components/ConfirmDialog.jsx";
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
import { CRITICITE_TICKET_LABELS, formaterDateHeure, libelleCanalTicket, libelleCriticiteTicket, libelleSecuriteTicket } from "../format.js";
import {
  MESSAGE_SUSPICION_ECARTEE, actionsSecurite, descriptionSuspicion, estCampagne, estFinal, etatSuspicion, formatDuree, messageNiveauSecurite,
  messageTransition, peutEcarterSuspicion, securiteActive, texteDelai72h, libelleMails, transitionsTicket, versSaisieLocale,
} from "../support.js";

const SOUS_CATEGORIES = [
  ["phishing", "Phishing"], ["perte_vol_materiel", "Perte / vol de matériel"], ["malware", "Malware"],
  ["acces_non_autorise", "Accès non autorisé"], ["fuite_donnees", "Fuite de données"], ["autre", "Autre"],
];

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
  const { recharger: rechargerCompteurs } = useCompteurs();
  const confirmer = useConfirm();
  const supprimer = useDialogueSuppression();
  const [ticket, setTicket] = useState(null);
  const [securite, setSecurite] = useState(null);
  const [dossier, setDossier] = useState(DOSSIER_VIDE);
  const [natures, setNatures] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [contenu, setContenu] = useState("");
  const [interne, setInterne] = useState(false);
  const [envoi, setEnvoi] = useState(false);
  const [vignettes, setVignettes] = useState({});
  const titreSuspicion = useRef(null);
  const [focusApresEcartement, setFocusApresEcartement] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [t, n, sec] = await Promise.all([
        api.get(`/tickets/${id}`),
        api.get("/tickets/natures?inclure_inactives=true"),
        api.get(`/tickets/${id}/securite`),
      ]);
      setTicket(t);
      setNatures((n || []).filter((x) => x.actif || x.code === t.nature_code));
      const avecDossier = sec && sec.dossier !== null;
      setSecurite(avecDossier ? sec : null);
      if (avecDossier) setDossier(dossierDepuis(sec));
      const images = (t.pieces_jointes || []).filter((p) => p.mime_type.startsWith("image/"));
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
  }, [id]);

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
      title: "Annuler ce ticket ?", message: "Un ticket annulé ne peut plus être modifié.", confirmLabel: "Annuler le ticket", danger: true,
    }))) return;
    await agir(() => api.post(`/tickets/${id}/statut`, { statut: a.statut }), messageTransition(a.statut), { compteurs: true });
  };

  const qualifier = (patch) => agir(() => api.put(`/tickets/${id}`, patch), "Ticket mis à jour.");

  const changerNiveau = (niveau) =>
    agir(() => api.post(`/tickets/${id}/securite/niveau`, { niveau_securite: niveau }), messageNiveauSecurite(niveau), { compteurs: true });

  const ecarterSuspicion = async () => {
    if (!(await confirmer({
      title: `Écarter la suspicion « ${etatSuspicion(ticket).libelle} » ?`,
      message: <>Ticket <span className="k-id">{ticket.reference}</span>. La suspicion est retirée et le ticket quitte « Sécurité à qualifier ».</>,
      details: (
        <ul className="k-liste-puces">
          <li>L'analyse du mail ne la reposera pas, même pour les prochains mails de la même campagne.</li>
          <li>L'action est enregistrée au journal d'audit.</li>
        </ul>
      ),
      confirmLabel: "Écarter la suspicion",
    }))) return;
    const ok = await agir(() => api.del(`/tickets/${id}/securite/suspicion`), MESSAGE_SUSPICION_ECARTEE, { compteurs: true });
    if (ok) setFocusApresEcartement(true);
  };

  const publier = async (e) => {
    e.preventDefault();
    if (!contenu.trim()) return;
    const ok = await agir(() => api.post(`/tickets/${id}/commentaires`, { contenu, interne }),
      interne ? "Note interne ajoutée." : "Réponse publique publiée.");
    if (ok) setContenu("");
  };

  const deposer = async (e) => {
    const fichier = e.target.files?.[0];
    e.target.value = "";
    if (!fichier) return;
    setEnvoi(true);
    const fd = new FormData();
    fd.append("file", fichier);
    await agir(() => postForm(`/tickets/${id}/pieces-jointes`, fd), "Pièce jointe ajoutée.");
    setEnvoi(false);
  };

  const supprimerPiece = async (pj) => {
    if (!(await supprimer({ quoi: "cette pièce jointe", elements: [{ cle: pj.id, libelle: pj.display_name }] }))) return;
    await agir(() => api.del(`/tickets/${id}/pieces-jointes/${pj.id}`), "Pièce jointe supprimée.");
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
    }), "Dossier sécurité enregistré.");
  };

  if (loading && !ticket) return <Loading label="Chargement du ticket" />;
  if (!ticket) {
    return (
      <div>
        <h1>Ticket introuvable</h1>
        <Feedback err={err} />
        <Link to="/tickets">Retour aux tickets</Link>
      </div>
    );
  }

  const clos = estFinal(ticket.statut);
  const transitions = transitionsTicket(ticket.statut);
  const suspicion = etatSuspicion(ticket);
  const champ = (cle) => (e) => setDossier({ ...dossier, [cle]: e.target.value });

  return (
    <div>
      <EnteteTicket
        ticket={ticket}
        retour={{ vers: "/tickets", texte: "Retour aux tickets" }}
        badges={<>
          <BadgeStatut domaine="ticket" code={ticket.statut} />
          <BadgeStatut domaine="ticket_criticite" code={ticket.criticite}>Criticité : {libelleCriticiteTicket(ticket.criticite)}</BadgeStatut>
          <BadgeSuspicion ticket={ticket} />
          {ticket.niveau_securite !== "aucun" && (
            <BadgeStatut domaine="ticket_securite" code={ticket.niveau_securite}>Sécurité : {libelleSecuriteTicket(ticket.niveau_securite)}</BadgeStatut>
          )}
          <BadgeStatut>Canal : {libelleCanalTicket(ticket.canal)}</BadgeStatut>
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

      {!ticket.demandeur_verifie && (
        <p className="k-encadre attention k-encadre-ticket">
          <span><strong>Expéditeur non vérifié :</strong> ce ticket provient d'un canal externe ({libelleCanalTicket(ticket.canal)}).</span>
          {!clos && <Bouton petit onClick={() => qualifier({ demandeur_verifie: true })}>Confirmer le demandeur</Bouton>}
        </p>
      )}

      {estCampagne(ticket) && (
        <section className="k-encadre k-encadre-ticket" aria-labelledby="titre-campagne">
          <div className="k-pile k-serre">
            <h2 id="titre-campagne" className="k-titre-encadre">Campagne : {libelleMails(ticket.nb_mails)} regroupés dans ce ticket</h2>
            <dl className="k-liste-def">
              <dt>Premier mail</dt><dd>{formaterDateHeure(ticket.cree_le)}</dd>
              <dt>Regroupement</dt><dd>Fenêtre et seuil réglés dans Paramétrage, onglet Tickets. Les mails suivants n'ont pas de ticket propre : chacun laisse une note interne.</dd>
              <dt>Après la résolution</dt><dd>Un nouveau mail identique ouvre un nouveau ticket.</dd>
              <dt>Sécurité</dt><dd>Une campagne compte pour 1 dans « Sécurité à qualifier », quel que soit le nombre de mails.</dd>
            </dl>
            <p className="k-aide">Le regroupement ne change ni la nature, ni la criticité, ni le niveau de sécurité de ce ticket.</p>
          </div>
        </section>
      )}

      <div className="k-fiche-ticket">
        <div className="k-pile">
          <section className="card" aria-labelledby="titre-description">
            <h2 id="titre-description">Description</h2>
            <p className="k-message-texte">{ticket.description || <span className="muted">Aucune description.</span>}</p>
          </section>

          <section className="card" aria-labelledby="titre-echanges">
            <h2 id="titre-echanges">Échanges et notes internes</h2>
            <ListeMessages commentaires={ticket.commentaires} vide="Aucun commentaire pour le moment." avecMention />
            {!clos && (
              <form className="k-pile k-compositeur" onSubmit={publier}>
                <Segmente libelle="Type de message" valeur={interne ? "interne" : "public"} onChange={(v) => setInterne(v === "interne")}
                          options={[["public", "Réponse publique"], ["interne", "Note interne IT"]]} />
                <Champ element="textarea" rows={4} libelle={interne ? "Note interne" : "Réponse publique"} value={contenu}
                       onChange={(e) => setContenu(e.target.value)} maxLength={4000} required
                       aide={interne ? "Invisible du salarié, aucun e-mail envoyé." : "Texte brut, visible du salarié."} />
                <div className="k-rangee fin">
                  <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">
                    {interne ? "Enregistrer la note interne" : "Publier la réponse"}
                  </Bouton>
                </div>
              </form>
            )}
          </section>
        </div>

        <div className="k-pile">
          <section className="card" aria-labelledby="titre-informations">
            <h2 id="titre-informations">Informations et qualification</h2>
            <dl className="k-liste-def">
              <dt>Salarié</dt><dd>{ticket.user_nom || "Interne IT"}</dd>
              <dt>Entité</dt><dd>{ticket.entite_nom || "-"}</dd>
              <dt>Matériel</dt><dd>{ticket.materiel_modele ? `${ticket.materiel_marque || ""} ${ticket.materiel_modele}`.trim() : "-"}</dd>
              <dt>Assigné à</dt><dd>{ticket.assigne_a ? <span className="k-id">{ticket.assigne_a}</span> : "-"}</dd>
              <dt>MTTA</dt><dd className="chiffres">{formatDuree(ticket.mtta_sec)}</dd>
              <dt>MTTR net</dt><dd className="chiffres">{formatDuree(ticket.mttr_sec)}</dd>
            </dl>
            {!clos && (
              <div className="k-pile k-qualification">
                <Champ libelle="Nature" element="select" value={ticket.nature_code} onChange={(e) => qualifier({ nature_code: e.target.value })}>
                  {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
                </Champ>
                <Champ libelle="Criticité qualifiée" element="select" value={ticket.criticite} onChange={(e) => qualifier({ criticite: e.target.value })}>
                  {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Champ>
              </div>
            )}
          </section>

          <section className={securiteActive(ticket.niveau_securite) ? "card k-pile k-carte-alerte" : "card k-pile"} aria-labelledby="titre-securite">
            <div className="k-entete-liste">
              <h2 id="titre-securite">Sécurité et dossier d'investigation</h2>
              <BadgeStatut domaine="ticket_securite" code={ticket.niveau_securite}>Niveau : {libelleSecuriteTicket(ticket.niveau_securite)}</BadgeStatut>
            </div>
            <p className="k-aide">Réservé à l'informatique.</p>
            {suspicion && (
              <section className={suspicion.etat === "posee" ? "k-encadre attention" : "k-encadre neutre"} aria-labelledby="titre-suspicion">
                <div className="k-texte-encadre">
                  <h3 id="titre-suspicion" ref={titreSuspicion} tabIndex={-1} className="k-titre-encadre k-avec-icone">
                    <IconeSuspicion ecartee={suspicion.etat === "ecartee"} />
                    {suspicion.etat === "posee" ? `Suspicion : ${suspicion.libelle}` : "Suspicion écartée"}
                  </h3>
                  <p>{descriptionSuspicion(ticket)}</p>
                </div>
                {peutEcarterSuspicion(ticket) && (
                  <Bouton petit aria-describedby="titre-suspicion" onClick={ecarterSuspicion}>Écarter la suspicion</Bouton>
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
            {securite && (
              <form className="k-pile" onSubmit={sauverDossier}>
                <Champ libelle="Sous-catégorie" element="select" value={dossier.sous_categorie} onChange={champ("sous_categorie")}>
                  <option value="">Non précisée</option>
                  {SOUS_CATEGORIES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Champ>
                <Champ libelle="Confinement terminé le" type="datetime-local" value={dossier.confine_le} onChange={champ("confine_le")} />
                <label className="k-case">
                  <input type="checkbox" checked={dossier.violation_donnees_potentielle}
                         onChange={(e) => setDossier({ ...dossier, violation_donnees_potentielle: e.target.checked })} />
                  Violation potentielle de données personnelles (suivi du délai de 72 h, RGPD art. 33)
                </label>
                {dossier.violation_donnees_potentielle && (
                  <>
                    {securite.date_decouverte_violation && (
                      <p className="k-encadre attention">
                        <span><strong>Suivi RGPD art. 33 (72 h) :</strong> {texteDelai72h(securite.date_decouverte_violation)}</span>
                      </p>
                    )}
                    <Champ libelle="Date de découverte de la violation" aide="Obligatoire." type="datetime-local" required
                           value={dossier.date_decouverte_violation} onChange={champ("date_decouverte_violation")} />
                    <Champ libelle="Notification au DPO le" type="datetime-local" value={dossier.notification_dpo_le} onChange={champ("notification_dpo_le")} />
                    <Champ libelle="Notification CNIL requise" element="select" value={dossier.notification_cnil_requise} onChange={champ("notification_cnil_requise")}>
                      <option value="a_evaluer">À évaluer (bloque la clôture)</option>
                      <option value="oui">Oui</option>
                      <option value="non">Non</option>
                    </Champ>
                  </>
                )}
                <Champ libelle="Cause racine" element="textarea" rows={2} aide="Rédigez sans nommer aucune personne."
                       value={dossier.cause_racine} onChange={champ("cause_racine")} maxLength={3000} />
                <Champ libelle="Actions correctives" element="textarea" rows={2} aide="Rédigez sans nommer aucune personne."
                       value={dossier.actions_correctives} onChange={champ("actions_correctives")} maxLength={3000} />
                <div className="k-rangee fin">
                  <Bouton variante="principal" type="submit">Enregistrer le dossier sécurité</Bouton>
                </div>
              </form>
            )}
          </section>

          <CartePiecesJointes
            ticket={ticket} vignettes={vignettes} envoi={envoi} onDeposer={deposer}
            aide="Formats autorisés : PNG, JPEG, WEBP (réencodés sans métadonnées EXIF), PDF, TXT, LOG."
            onTelecharger={(pj) => downloadFile(`/tickets/${id}/pieces-jointes/${pj.id}`, pj.display_name).catch((e) => setErr(errorText(e)))}
            onSupprimer={clos ? undefined : supprimerPiece}
          />
        </div>
      </div>
    </div>
  );
}
