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

// Tests des droits d'action sur un besoin : node --test frontend/src/besoins.test.js.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { peutAnnuler, peutCorriger } from "./besoins.js";

const besoin = (statut) => ({ id: 1, statut });

describe("actions sur un besoin selon le role", () => {
  it("les RH corrigent et annulent un besoin en demande", () => {
    assert.equal(peutCorriger(besoin("demande"), "rh"), true);
    assert.equal(peutAnnuler(besoin("demande"), "rh"), true);
  });
  it("les RH ne touchent plus a un besoin pris en charge ou clos", () => {
    for (const s of ["en_preparation", "satisfait", "annule"]) {
      assert.equal(peutCorriger(besoin(s), "rh"), false, s);
      assert.equal(peutAnnuler(besoin(s), "rh"), false, s);
    }
  });
  it("l'informatique corrige et annule un besoin ouvert, pas un besoin clos", () => {
    assert.equal(peutCorriger(besoin("demande"), "informatique"), true);
    assert.equal(peutCorriger(besoin("en_preparation"), "informatique"), true);
    assert.equal(peutAnnuler(besoin("en_preparation"), "informatique"), true);
    assert.equal(peutCorriger(besoin("satisfait"), "informatique"), false);
    assert.equal(peutAnnuler(besoin("annule"), "informatique"), false);
  });
  it("le role lecture et un role inconnu n'ont aucune action", () => {
    for (const role of ["lecture", "demandeur", undefined]) {
      assert.equal(peutCorriger(besoin("demande"), role), false, String(role));
      assert.equal(peutAnnuler(besoin("demande"), role), false, String(role));
    }
  });
});
