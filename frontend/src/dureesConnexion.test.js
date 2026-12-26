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

import assert from "node:assert/strict";
import { test } from "node:test";
import { BORNES_DUREES_CONNEXION, diffDureesConnexion } from "./dureesConnexion.js";

test("diffDureesConnexion n'envoie que les champs modifies en entiers", () => {
  const ref = {
    reset_mdp_min: 30,
    portail_activation_heures: 72,
    premiere_liaison_autorisation_jours: 7,
    premiere_liaison_initiale_jours: 90,
    sso_secret_alerte_jours: 30,
  };
  assert.deepEqual(diffDureesConnexion(ref, { ...ref }), {});
  assert.deepEqual(
    diffDureesConnexion(ref, { ...ref, reset_mdp_min: "15", sso_secret_alerte_jours: "45" }),
    { reset_mdp_min: 15, sso_secret_alerte_jours: 45 },
  );
});

test("BORNES_DUREES_CONNEXION couvre les 5 durees avec bornes prudentes", () => {
  assert.deepEqual(Object.keys(BORNES_DUREES_CONNEXION).sort(), [
    "portail_activation_heures",
    "premiere_liaison_autorisation_jours",
    "premiere_liaison_initiale_jours",
    "reset_mdp_min",
    "sso_secret_alerte_jours",
  ]);
  for (const b of Object.values(BORNES_DUREES_CONNEXION)) {
    assert.ok(b.min < b.defaut && b.defaut < b.max);
  }
});
