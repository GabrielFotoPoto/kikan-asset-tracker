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

import { Link } from "react-router-dom";
import { formaterDateHeure } from "../format.js";
import { t } from "../i18n.js";
import { FORMATS_PIECES_JOINTES, maxPiecesJointes, mentionMessage, peutAjouterPieceJointe, tailleFichier } from "../support.js";
import BadgeStatut from "./charte/BadgeStatut.jsx";
import Bouton from "./charte/Bouton.jsx";

// Briques communes aux deux fiches ticket (informatique : pages/TicketDetail.jsx ; portail : pages/MonTicketDetail.jsx).

// En-tete : lien de retour, reference en chasse fixe et titre (h1), badges, puis les actions de statut (une principale).
export function EnteteTicket({ ticket, retour, badges, actions }) {
  return (
    <header className="k-entete-ticket">
      <Link to={retour.vers} className="k-retour">{retour.texte}</Link>
      <h1><span className="k-id">{ticket.reference}</span> - {ticket.titre}</h1>
      <div className="k-badges">{badges}</div>
      {actions}
    </header>
  );
}

// Fil des echanges, du plus ancien au plus recent. Une note interne est distinguee par un fond ET une mention ecrite.
export function ListeMessages({ commentaires = [], vide, avecMention = false }) {
  if (!commentaires.length) return <p className="muted">{vide}</p>;
  return (
    <ol className="k-messages" aria-label={t("tickets.fiche.aria_echanges")}>
      {commentaires.map((c) => {
        const mention = mentionMessage(c);
        return (
          <li key={c.id} className={c.interne ? "k-message interne" : "k-message"}>
            <div className="k-message-tete">
              <strong>{c.auteur || t("tickets.fiche.auteur_it")}</strong>
              {avecMention && <BadgeStatut ton={mention.ton}>{mention.texte}</BadgeStatut>}
              <span className="muted chiffres">{formaterDateHeure(c.cree_le)}</span>
            </div>
            <p className="k-message-texte">{c.contenu}</p>
          </li>
        );
      })}
    </ol>
  );
}

// Pieces jointes : depot (maximum reglable, ticket non clos), vignette des images, telechargement et, si permis, suppression.
export function CartePiecesJointes({ ticket, vignettes, envoi, onDeposer, onTelecharger, onSupprimer, aide }) {
  const pieces = ticket.pieces_jointes || [];
  return (
    <section className="card" aria-labelledby="titre-pieces-jointes">
      <div className="k-entete-liste">
        <h2 id="titre-pieces-jointes">{t("tickets.fiche.pj_titre", { n: pieces.length, max: maxPiecesJointes(ticket) })}</h2>
        {peutAjouterPieceJointe(ticket) && (
          <label className="k-btn k-btn-secondaire k-btn-petit k-depot">
            <input type="file" className="visually-hidden" onChange={onDeposer} disabled={envoi} accept={FORMATS_PIECES_JOINTES} />
            {envoi ? t("tickets.fiche.pj_envoi") : t("tickets.fiche.pj_ajouter")}
          </label>
        )}
      </div>
      {aide && <p className="k-aide">{aide}</p>}
      {pieces.length === 0 ? <p className="muted">{t("tickets.fiche.pj_vide")}</p> : (
        <ul className="k-pieces">
          {pieces.map((pj) => (
            <li key={pj.id} className="k-piece">
              {vignettes[pj.id] && <img className="k-vignette" src={vignettes[pj.id]} alt={pj.display_name} />}
              <div className="k-piece-nom">
                <strong>{pj.display_name}</strong>
                <span className="muted">{pj.mime_type} - {tailleFichier(pj.size_bytes)}</span>
              </div>
              <div className="k-rangee">
                <Bouton petit onClick={() => onTelecharger(pj)} aria-label={t("tickets.fiche.pj_aria_telecharger", { nom: pj.display_name })}>{t("tickets.fiche.pj_telecharger")}</Bouton>
                {onSupprimer && (
                  <Bouton petit variante="danger-discret" onClick={() => onSupprimer(pj)} aria-label={t("tickets.fiche.pj_aria_supprimer", { nom: pj.display_name })}>{t("tickets.fiche.pj_supprimer")}</Bouton>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
