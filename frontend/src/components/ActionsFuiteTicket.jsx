/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

import { useState } from "react";
import { api, errorText } from "../api.js";
import { formaterDateHeure } from "../format.js";
import { libelleActionTicket } from "../fuitesFournisseurs.js";
import { t } from "../i18n.js";
import { Feedback } from "./Notifications.jsx";

// Cases a cocher de verification d'une fuite fournisseur sur la fiche ticket.
// Un code d'action inconnu reste affiche tel quel sans planter.
export default function ActionsFuiteTicket({ ticketId, actions, clos = false, onMaj }) {
  const [envoiId, setEnvoiId] = useState(null);
  const [err, setErr] = useState(null);

  if (!Array.isArray(actions) || actions.length === 0) return null;

  const basculer = async (action) => {
    if (clos || envoiId !== null) return;
    setEnvoiId(action.id);
    setErr(null);
    try {
      await api.put(`/fuites-fournisseurs/tickets/${ticketId}/actions/${action.id}`, { fait: !action.fait });
      await onMaj?.();
    } catch (e) {
      setErr(errorText(e));
    }
    setEnvoiId(null);
  };

  return (
    <section className="card k-pile" aria-labelledby="titre-actions-fuite">
      <div className="k-entete-liste">
        <h2 id="titre-actions-fuite">{t("fuites.ticket.titre")}</h2>
      </div>
      <p className="k-aide">{clos ? t("fuites.ticket.clos") : t("fuites.ticket.aide")}</p>
      <Feedback err={err} />
      <ul className="k-liste-avis" aria-label={t("fuites.ticket.titre")}>
        {actions.map((action) => (
          <li key={action.id} className="k-avis sans-case">
            <div className="k-avis-corps">
              <label className="k-case">
                <input
                  type="checkbox"
                  checked={Boolean(action.fait)}
                  disabled={clos || envoiId !== null}
                  onChange={() => basculer(action)}
                />
                <span>{libelleActionTicket(action.code)}</span>
              </label>
              {action.fait && action.fait_le && (
                <p className="muted">
                  {t("fuites.ticket.fait_par", {
                    auteur: action.fait_par || "-",
                    date: formaterDateHeure(action.fait_le),
                  })}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
