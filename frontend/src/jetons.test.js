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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  AIDE_MODIFICATION,
  DROITS_API,
  DROITS_PAR_DEFAUT,
  MODES,
  cleMode,
  confirmationMode,
  libelleDroits,
} from "./jetons.js";

const DROITS_SERVEUR = [
  "assets_lecture", "assets_ecriture", "users_lecture", "users_ecriture",
  "tickets_lecture", "tickets_ecriture", "tickets_interne", "referentiels_lecture", "postes_demande",
];

describe("jetons", () => {
  it("DROITS_API : propose exactement les droits du serveur (apitoken.DROITS), sans doublon", () => {
    const cles = DROITS_API.map(([k]) => k);
    assert.deepEqual([...cles].sort(), [...DROITS_SERVEUR].sort());
    assert.equal(new Set(cles).size, cles.length);
  });

  it("DROITS_PAR_DEFAUT : lecture des referentiels cochee, droits sensibles non coches", () => {
    assert.ok(DROITS_PAR_DEFAUT.includes("referentiels_lecture"));
    for (const sensible of ["tickets_lecture", "tickets_interne", "users_ecriture"]) assert.ok(!DROITS_PAR_DEFAUT.includes(sensible));
    for (const d of DROITS_PAR_DEFAUT) assert.ok(DROITS_SERVEUR.includes(d));
  });

  it("cleMode : vrai donne strict, faux donne souple", () => {
    assert.equal(cleMode(true), "strict");
    assert.equal(cleMode(false), "souple");
  });

  it("MODES : explique la difference en francais simple", () => {
    assert.match(MODES.strict.aide, /refusee/);
    assert.match(MODES.strict.aide, /ne change jamais/);
    assert.match(MODES.souple.aide, /ajoutee a la liste/);
    assert.match(AIDE_MODIFICATION, /modifiable/);
  });

  it("libelleDroits : libelles connus, code brut pour un droit inconnu", () => {
    assert.equal(libelleDroits(["assets_lecture", "referentiels_lecture"]).split(", ")[0], "Lire le materiel");
    assert.equal(libelleDroits(["referentiels_lecture"]), "Lire les referentiels");
    assert.match(libelleDroits(["tickets_lecture"]), /droit sensible/);
    assert.equal(libelleDroits(["droit_futur"]), "droit_futur");
    assert.equal(libelleDroits([]), "");
  });

  it("confirmationMode : passer en souple est signale comme risque, passer en strict ne l'est pas", () => {
    const souple = confirmationMode("Inventaire fictif", false);
    assert.equal(souple.danger, true);
    assert.equal(souple.confirmLabel, "Passer en souple");
    assert.match(souple.title, /Inventaire fictif/);
    assert.match(souple.message, /creer des services/);
    const strict = confirmationMode("Inventaire fictif", true);
    assert.equal(strict.danger, false);
    assert.equal(strict.confirmLabel, "Passer en strict");
    assert.match(strict.message, /refusees/);
  });

  it("aucun texte n'utilise de tiret cadratin ni demi-cadratin", () => {
    const textes = [AIDE_MODIFICATION, MODES.strict.aide, MODES.souple.aide, MODES.strict.titre, MODES.souple.titre,
      ...DROITS_API.map(([, l]) => l), ...Object.values(confirmationMode("x", true)), ...Object.values(confirmationMode("x", false))];
    for (const t of textes) assert.ok(!/[\u2013\u2014]/.test(String(t)), t);
  });
});
