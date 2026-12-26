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

// Bornes et diff des durees reglables de connexion (lot 2 : A7-A10, A28).
// Le client n'envoie que les champs reellement modifies (mise a jour partielle sur PUT /parametres/durees-connexion).

export const BORNES_DUREES_CONNEXION = {
  reset_mdp_min: { defaut: 30, min: 5, max: 60 },
  portail_activation_heures: { defaut: 72, min: 24, max: 168 },
  premiere_liaison_autorisation_jours: { defaut: 7, min: 1, max: 30 },
  premiere_liaison_initiale_jours: { defaut: 90, min: 7, max: 180 },
  sso_secret_alerte_jours: { defaut: 30, min: 7, max: 90 },
};

export const CLES_DUREES_CONNEXION = Object.keys(BORNES_DUREES_CONNEXION);

export function diffDureesConnexion(reference, brouillon) {
  if (!reference || !brouillon) return {};
  const diff = {};
  for (const cle of CLES_DUREES_CONNEXION) {
    const brut = brouillon[cle];
    const valeur = typeof brut === "number" ? brut : Number(brut);
    if (valeur !== reference[cle]) {
      diff[cle] = valeur;
    }
  }
  return diff;
}
