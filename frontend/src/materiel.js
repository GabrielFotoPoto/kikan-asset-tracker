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

// Minimum d'un materiel saisi a la main : meme regle que le serveur (backend/app/regles_materiel.py), qui reste seul
// juge. Regle validee (#166) : un type, et un numero de serie ou un identifiant interne (ou un identifiant externe
// pose par un import, pour qu'un materiel importe reste modifiable).
const rempli = (v) => typeof v === "string" && v.trim() !== "";

export function manquantsMateriel(saisie) {
  const manquants = [];
  if (!rempli(saisie.type)) manquants.push(t("materiel.validation.type"));
  if (![saisie.numero_serie, saisie.identifiant_interne, saisie.id_externe].some(rempli)) {
    manquants.push(t("materiel.validation.identifiant"));
  }
  return manquants;
}

export function messageMateriel(saisie) {
  const manquants = manquantsMateriel(saisie);
  return manquants.length ? t("materiel.validation.manquants", { champs: manquants.join(" ; ") }) : null;
}
