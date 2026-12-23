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
import { useSearchParams } from "react-router-dom";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { avisDisponible, vueTickets } from "../avisVeille.js";
import Segmente from "../components/charte/Segmente.jsx";
import { t } from "../i18n.js";
import { routeVisible } from "../nav.js";
import Tickets from "./Tickets.jsx";
import TicketsAvis from "./TicketsAvis.jsx";

// Vues de la destination : cle de l'adresse, cle i18n du libelle, chemin qui porte ses droits.
const VUES = [
  ["tickets", "tickets.vues.tickets", "/tickets"],
  ["avis", "tickets.vues.avis", "/tickets"],
];

// Null tant que le serveur n'a pas repondu (ou en cas d'echec : la vue demandee par l'adresse reste alors ouverte).
function useAvisDisponible() {
  const [disponible, setDisponible] = useState(null);
  useEffect(() => {
    const lire = (statut) => api.get(`/correctifs/avis?statut=${statut}&limit=1`);
    Promise.all([lire("a_valider"), lire("ecarte")])
      .then(([aValider, ecartes]) => setDisponible(
        avisDisponible({ active: aValider.veille.active, aValider: aValider.total, ecartes: ecartes.total })))
      .catch(() => {});
  }, []);
  return disponible;
}

// Tickets et avis CERT-FR a valider : deux vues d'une meme destination, la vue vit dans l'adresse (?vue=avis).
export default function TicketsVues() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const disponible = useAvisDisponible();
  const vue = vueTickets(searchParams.get("vue"), disponible);
  const permises = VUES.filter(([cle, , chemin]) => routeVisible(chemin, user.role) && (cle !== "avis" || disponible || vue === "avis"));

  const changerVue = (v) => setSearchParams(v === VUES[0][0] ? {} : { vue: v }, { replace: true });

  return (
    <div>
      {permises.length > 1 && (
        <Segmente libelle={t("tickets.vues.libelle")} options={permises.map(([cle, cleLibelle]) => [cle, t(cleLibelle)])}
                  valeur={vue} onChange={changerVue} className="k-vues" />
      )}
      {vue === "avis" ? <TicketsAvis /> : <Tickets />}
    </div>
  );
}
