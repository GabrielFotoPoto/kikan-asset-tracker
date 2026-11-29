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

// Actions sur un besoin selon le role, alignees sur le serveur (backend/app/routers/besoins.py) : les RH corrigent ou annulent
// un besoin tant qu'il est en demande ; l'informatique aussi une fois qu'elle l'a pris en charge (en preparation).
const OUVERTS = ["demande", "en_preparation"];

export function peutCorriger(besoin, role) {
  if (role === "informatique") return OUVERTS.includes(besoin.statut);
  return role === "rh" && besoin.statut === "demande";
}

export const peutAnnuler = peutCorriger;
