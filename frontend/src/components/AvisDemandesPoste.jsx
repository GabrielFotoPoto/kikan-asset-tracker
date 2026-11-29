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

import { useEffect } from "react";
import { api } from "../api.js";
import { useNotify } from "./Notifications.jsx";

// Previent le compte connecte (rh, informatique) que ses demandes de poste ont ete traitees : une notification par demande,
// au chargement d'une page, puis le serveur note qu'il a ete prevenu. Message minimal : libelle, decision, commentaire.
export default function AvisDemandesPoste({ page }) {
  const notify = useNotify();
  useEffect(() => {
    let actif = true;
    api.get("/postes/demandes/miennes").then((demandes) => {
      const a = demandes.filter((d) => d.a_signaler);
      if (!actif || a.length === 0) return;
      a.forEach((d) => notify.info(d.message));
      api.post("/postes/demandes/vues", {}).catch(() => {});
    }).catch(() => {});
    return () => { actif = false; };
  }, [page]);
  return null;
}
