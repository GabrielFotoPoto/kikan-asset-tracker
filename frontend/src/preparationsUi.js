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

const DEVENIRS_CLES = {
  rendu: "materiel.remises.devenir_rendu",
  stock: "materiel.remises.devenir_stock",
  reforme: "materiel.remises.devenir_reforme",
};

export function cleDevenirPreparation(destination) {
  return DEVENIRS_CLES[destination] || "materiel.remises.devenir_rendu";
}

const TONS_DEVENIR = {
  stock: "info",
  reforme: "attention",
  rendu: "neutre",
};

export function tonDevenirPreparation(destination) {
  return TONS_DEVENIR[destination] || "neutre";
}

export function lignesEchangePrepare(remis = [], choisis = []) {
  return [
    ...remis.map((a, i) => ({
      ...a,
      mouvement: "remis",
      devenir: null,
      cleLigne: `remis-${a.id ?? i}`,
    })),
    ...choisis.map((a, i) => ({
      ...a,
      mouvement: "restitue",
      devenir: a.destination || "rendu",
      cleLigne: `restitue-${a.id ?? i}`,
    })),
  ];
}

export function filtrerBesoinsOuverts(actuels = [], besoins = []) {
  const ouverts = new Set(besoins.map((b) => b.id));
  return actuels.filter((id) => ouverts.has(id));
}

export function estErreurAccesModifies(ex) {
  if (!ex || typeof ex.message !== "string") return false;
  try {
    return JSON.parse(ex.message).code === "remise_acces_modifies";
  } catch {
    return false;
  }
}

export function messageSituationPreparation(erreurSituation, t, statut = null) {
  if (statut === "expiree") return t("erreurs.code.preparation_expiree");
  if (statut === "signee" || statut === "annulee") return t("erreurs.code.preparation_deja_traitee");
  if (typeof erreurSituation === "string" && erreurSituation.startsWith("preparation_situation_modifiee")) {
    return t("erreurs.code.preparation_situation_modifiee");
  }
  return t("materiel.renouveler.preparation_invalide");
}
