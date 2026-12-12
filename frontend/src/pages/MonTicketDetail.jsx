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

import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, downloadFile, errorText, fetchDataUrl, postForm } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { CartePiecesJointes, EnteteTicket, ListeMessages } from "../components/FicheTicket.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { t } from "../i18n.js";
import { estFinal, transitionsTicket } from "../support.js";

// Portail salarie, fiche d'un de ses tickets : description, echanges publics (le serveur ne renvoie jamais les notes
// internes), pieces jointes ; annulation d'un ticket nouveau, confirmation de cloture ou reouverture d'un ticket resolu.
export default function MonTicketDetail() {
  const { id } = useParams();
  const confirmer = useConfirm();
  const [ticket, setTicket] = useState(null);
  const [vignettes, setVignettes] = useState({});
  const [contenu, setContenu] = useState("");
  const [envoi, setEnvoi] = useState(false);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const tk = await api.get(`/tickets/${id}`);
      setTicket(tk);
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
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const agir = async (appel, message) => {
    setErr(null); setMsg(null);
    try {
      await appel();
      setMsg(message);
      await load();
      return true;
    } catch (e) {
      setErr(errorText(e));
      return false;
    }
  };

  const transition = async (a) => {
    if (a.confirmer && !(await confirmer({
      title: t("tickets.detail.confirm_annuler_titre"), message: t("tickets.portail.confirm_annuler_message"), confirmLabel: t("tickets.detail.confirm_annuler_bouton"), danger: true,
    }))) return;
    await agir(() => api.post(`/tickets/${id}/statut`, { statut: a.statut }), t("tickets.detail.msg_mis_a_jour"));
  };

  const publier = async (e) => {
    e.preventDefault();
    if (!contenu.trim()) return;
    if (await agir(() => api.post(`/tickets/${id}/commentaires`, { contenu, interne: false }), t("tickets.portail.msg_reponse"))) setContenu("");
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

  if (loading && !ticket) return <Loading label={t("tickets.detail.chargement")} />;
  if (!ticket) {
    return (
      <div>
        <h1>{t("tickets.detail.introuvable")}</h1>
        <Feedback err={err} />
        <Link to="/mes-tickets">{t("tickets.portail.retour")}</Link>
      </div>
    );
  }

  const clos = estFinal(ticket.statut);
  const transitions = transitionsTicket(ticket.statut, { portail: true });

  return (
    <div>
      <EnteteTicket
        ticket={ticket}
        retour={{ vers: "/mes-tickets", texte: t("tickets.portail.retour") }}
        badges={<>
          <BadgeStatut domaine="ticket" code={ticket.statut} />
          {ticket.signalement_securite && <BadgeStatut ton="info">{t("tickets.portail.badge_signalement")}</BadgeStatut>}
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

      <div className="k-fiche-ticket">
        <div className="k-pile">
          <section className="card" aria-labelledby="titre-description">
            <h2 id="titre-description">{t("tickets.detail.description_titre")}</h2>
            <p className="k-message-texte">{ticket.description || <span className="muted">{t("tickets.detail.description_vide")}</span>}</p>
          </section>

          <section className="card" aria-labelledby="titre-echanges">
            <h2 id="titre-echanges">{t("tickets.portail.echanges_titre")}</h2>
            <ListeMessages commentaires={ticket.commentaires} vide={t("tickets.portail.echanges_vide")} />
            {!clos && (
              <form className="k-pile k-compositeur" onSubmit={publier}>
                <Champ element="textarea" rows={3} libelle={t("tickets.portail.champ_precision")} value={contenu}
                       onChange={(e) => setContenu(e.target.value)} maxLength={4000} required />
                <div className="k-rangee fin">
                  <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">{t("tickets.portail.envoyer")}</Bouton>
                </div>
              </form>
            )}
          </section>
        </div>

        <div className="k-pile">
          <CartePiecesJointes
            ticket={ticket} vignettes={vignettes} envoi={envoi} onDeposer={deposer}
            onTelecharger={(pj) => downloadFile(`/tickets/${id}/pieces-jointes/${pj.id}`, pj.display_name).catch((e) => setErr(errorText(e)))}
          />
        </div>
      </div>
    </div>
  );
}
