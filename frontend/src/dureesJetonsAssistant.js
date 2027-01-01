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

// Bornes, validation client et construction de payload pour les durees jetons & assistant (lot 1 : A1-A6).
import { t, tn } from "./i18n.js";

export const BORNES_DUREES_JETONS_ASSISTANT = {
  confirmation_validite_min: { defaut: 5, min: 1, max: 60 },
  delegation_duree_max_min: { defaut: 30, min: 5, max: 240 },
  delegation_fin_visible_min: { defaut: 10, min: 1, max: 60 },
  conservation_technique_heures: { defaut: 24, min: 1, max: 168 },
  jeton_duree_max_jours: { defaut: 365, min: 1, max: 365 },
  jeton_duree_defaut_jours: { defaut: 90, min: 1, max: 365 },
  preparation_signature_validite_heures: { defaut: 72, min: 1, max: 720 },
};

export const CLES_DUREES_JETONS_ASSISTANT = Object.keys(BORNES_DUREES_JETONS_ASSISTANT);

export const DEFAUTS_DUREES_JETONS_ASSISTANT = Object.fromEntries(
  CLES_DUREES_JETONS_ASSISTANT.map((k) => [k, BORNES_DUREES_JETONS_ASSISTANT[k].defaut]),
);

function parserEntierStrict(brut) {
  if (typeof brut === "number") {
    return Number.isInteger(brut) ? brut : null;
  }
  if (typeof brut !== "string") return null;
  const nettoye = brut.trim();
  if (!/^[0-9]+$/.test(nettoye)) return null;
  const n = Number(nettoye);
  return Number.isSafeInteger(n) ? n : null;
}

export function normaliserDureesJetonsAssistant(brut) {
  const res = { ...DEFAUTS_DUREES_JETONS_ASSISTANT };
  if (!brut || typeof brut !== "object") return res;
  for (const cle of CLES_DUREES_JETONS_ASSISTANT) {
    const b = BORNES_DUREES_JETONS_ASSISTANT[cle];
    const v = parserEntierStrict(brut[cle]);
    if (v !== null && v >= b.min && v <= b.max) {
      res[cle] = v;
    }
  }
  res.jeton_duree_defaut_jours = Math.min(res.jeton_duree_defaut_jours, res.jeton_duree_max_jours);
  return res;
}

export function validerDureesJetonsAssistant(brouillon) {
  const erreurs = {};
  const valeurs = {};
  if (!brouillon || typeof brouillon !== "object") {
    return { valide: false, erreurs: { global: t("jetons.durees.err_invalide") }, valeurs };
  }
  for (const cle of CLES_DUREES_JETONS_ASSISTANT) {
    const b = BORNES_DUREES_JETONS_ASSISTANT[cle];
    const brut = brouillon[cle];
    if (brut === "" || brut === null || brut === undefined) {
      erreurs[cle] = t("jetons.durees.err_vide", { min: b.min, max: b.max });
      continue;
    }
    const v = parserEntierStrict(brut);
    if (v === null) {
      erreurs[cle] = t("jetons.durees.err_entier");
      continue;
    }
    if (v < b.min || v > b.max) {
      erreurs[cle] = t("jetons.durees.err_bornes", { min: b.min, max: b.max });
      continue;
    }
    valeurs[cle] = v;
  }
  if (
    valeurs.jeton_duree_defaut_jours !== undefined
    && valeurs.jeton_duree_max_jours !== undefined
    && valeurs.jeton_duree_defaut_jours > valeurs.jeton_duree_max_jours
  ) {
    erreurs.jeton_duree_defaut_jours = tn("jetons.durees.err_coherence_jeton", valeurs.jeton_duree_max_jours);
  }
  return { valide: Object.keys(erreurs).length === 0, erreurs, valeurs };
}

export function estModifieDureesJetonsAssistant(reference, brouillon) {
  if (!reference || !brouillon) return false;
  for (const cle of CLES_DUREES_JETONS_ASSISTANT) {
    const v = parserEntierStrict(brouillon[cle]);
    if (v === null || v !== reference[cle]) return true;
  }
  return false;
}

export function construirePayloadDurees(brouillon, reference = null) {
  const { valide, valeurs } = validerDureesJetonsAssistant(brouillon);
  if (!valide) return null;
  if (!reference) return valeurs;
  const diff = {};
  for (const cle of CLES_DUREES_JETONS_ASSISTANT) {
    if (valeurs[cle] !== reference[cle]) {
      diff[cle] = valeurs[cle];
    }
  }
  return diff;
}
