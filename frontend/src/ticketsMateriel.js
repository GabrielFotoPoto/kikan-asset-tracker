/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import { localeActive, t } from "./i18n.js";

/**
 * Regles de selection du materiel dans le formulaire de creation de ticket IT.
 * - Sans salarie choisi : recherche sur tout le parc (champ de recherche, groupe materiel).
 * - Avec salarie choisi : menu de ses seuls actifs affectes, sauf si horsAffectation est coche (recherche sur tout le parc).
 * - Au changement de salarie : le materiel selectionne est vide s'il n'appartient pas au nouveau salarie.
 */
export const menuMaterielAffecte = ({ userId, horsAffectation }) => Boolean(userId) && !horsAffectation;

export function conserverAssetPourSalarie(assetId, assetsSalarie) {
  if (!assetId) return "";
  const idNum = Number(assetId);
  const affectes = Array.isArray(assetsSalarie) ? assetsSalarie : [];
  return affectes.some((a) => a.id === idNum) ? String(assetId) : "";
}

// Regroupement d'une liste de choix de materiel par type d'actif (RGAA 11.8) : memes options, seulement rangees.
export function grouperParType(actifs) {
  const sansType = t("tickets.materiel.autre");
  const groupes = new Map();
  for (const a of Array.isArray(actifs) ? actifs : []) {
    const type = a.type || sansType;
    if (!groupes.has(type)) groupes.set(type, []);
    groupes.get(type).push(a);
  }
  return [...groupes]
    .sort(([x], [y]) => (x === sansType) - (y === sansType) || x.localeCompare(y, localeActive()))
    .map(([type, liste]) => ({ type, actifs: liste }));
}
