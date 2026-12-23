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

import { formaterDate } from "./format.js";
import { t } from "./i18n.js";

// Comptes a role encore actifs d'un salarie en depart ou sorti (GET /lifecycle/comptes-a-desactiver, informatique seule).

export function phraseCompteADesactiver({ prenom, nom, username, role, date_sortie, niveau }) {
  const depart = date_sortie
    ? t("parcours.sorties.compte.depart_date", { nom: `${prenom} ${nom}`, date: formaterDate(date_sortie) })
    : t("parcours.sorties.compte.depart", { nom: `${prenom} ${nom}` });
  return t(`parcours.sorties.compte.${niveau}`, { depart, compte: username, role: t(`parcours.sorties.compte.role.${role}`) });
}

export function tonDuBandeau(lignes) {
  return lignes.some((l) => l.niveau === "avertissement") ? "k-encadre attention" : "k-encadre";
}
