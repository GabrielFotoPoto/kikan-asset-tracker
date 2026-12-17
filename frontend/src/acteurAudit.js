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

import { t } from "./i18n.js";

/**
 * Libelle affiche dans l'interface pour l'acteur du journal d'audit : la valeur stockee
 * « anonyme » est rendue « non connecté » (ou « not signed in ») sans modifier le journal chaine.
 */
export function acteurAudit(acteur) {
  if (acteur === "anonyme") return t("exploitation.audit.acteur_anonyme");
  return acteur || "";
}

export function filtreActeurAudit(saisie) {
  const v = typeof saisie === "string" ? saisie.trim().replace(/\s+/g, " ") : "";
  if (!v) return "";
  const bas = v.toLowerCase();
  if (bas === "anonyme" || bas === "non connecté" || bas === "non connecte" || bas === "not signed in") {
    return "anonyme";
  }
  return v;
}
