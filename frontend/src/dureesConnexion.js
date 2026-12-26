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

// Bornes, validation et diff des durees reglables de connexion (lot 2 : A7-A10, A28).
// Le client valide strictement avant envoi et n'envoie que les champs reellement modifies (PUT /parametres/durees-connexion).
import { t, tn } from "./i18n.js";

export const BORNES_DUREES_CONNEXION = {
  reset_mdp_min: { defaut: 30, min: 5, max: 60 },
  portail_activation_heures: { defaut: 72, min: 24, max: 168 },
  premiere_liaison_autorisation_jours: { defaut: 7, min: 1, max: 30 },
  premiere_liaison_initiale_jours: { defaut: 90, min: 7, max: 180 },
  sso_secret_alerte_jours: { defaut: 30, min: 7, max: 90 },
};

export const CLES_DUREES_CONNEXION = Object.keys(BORNES_DUREES_CONNEXION);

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

export function validerDureesConnexion(brouillon) {
  if (!brouillon) return null;
  for (const cle of CLES_DUREES_CONNEXION) {
    const b = BORNES_DUREES_CONNEXION[cle];
    const valeur = parserEntierStrict(brouillon[cle]);
    if (valeur === null || valeur < b.min || valeur > b.max) {
      const champ = t(`parametrage.durees_connexion.${cle}`, b);
      return t("parametrage.durees_connexion.erreur_valeur", { champ, min: b.min, max: b.max });
    }
  }
  return null;
}

export function estModifieDureesConnexion(reference, brouillon) {
  if (!reference || !brouillon) return false;
  for (const cle of CLES_DUREES_CONNEXION) {
    const valeur = parserEntierStrict(brouillon[cle]);
    if (valeur === null || valeur !== reference[cle]) return true;
  }
  return false;
}

export function diffDureesConnexion(reference, brouillon) {
  if (!reference || !brouillon) return {};
  const diff = {};
  for (const cle of CLES_DUREES_CONNEXION) {
    const b = BORNES_DUREES_CONNEXION[cle];
    const valeur = parserEntierStrict(brouillon[cle]);
    if (valeur !== null && valeur >= b.min && valeur <= b.max && valeur !== reference[cle]) {
      diff[cle] = valeur;
    }
  }
  return diff;
}

export async function preparerConfirmationPremiereConnexion({ getFn, nom = null, lot = false } = {}) {
  try {
    const d = await getFn("/parametres/durees-connexion");
    const jours = d?.premiere_liaison_autorisation_jours;
    const b = BORNES_DUREES_CONNEXION.premiere_liaison_autorisation_jours;
    if (Number.isInteger(jours) && jours >= b.min && jours <= b.max) {
      const message = lot
        ? tn("comptes.users.premiere_lot_msg", jours)
        : tn("comptes.users.premiere_msg", jours, { nom });
      return { ok: true, jours, message };
    }
  } catch {
    // Echec de lecture : ne jamais supposer un chiffre (comme 7) ni ouvrir la confirmation.
  }
  return { ok: false, erreur: t("comptes.users.premiere_duree_erreur") };
}
