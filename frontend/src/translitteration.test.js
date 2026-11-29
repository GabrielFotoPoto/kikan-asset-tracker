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

// Tests de la translitteration : node --test frontend/src/translitteration.test.js (aucune dependance).
import assert from "node:assert/strict";
import { test } from "node:test";
import { acronymePropose, translitterer } from "./translitteration.js";

test("accents retires, casse conservee", () => {
  assert.equal(translitterer("\u00c9l\u00e9onore \u00c7a"), "Eleonore Ca");
});

test("ligatures et lettres sans decomposition developpees (plus supprimees)", () => {
  assert.equal(translitterer("L\u00e6titia B\u0153uf"), "Laetitia Boeuf");
  assert.equal(translitterer("\u0152dipe Strau\u00df \u0141ukasz \u00d8stergaard"), "OEdipe Strauss Lukasz Ostergaard");
});

test("vide et absent", () => {
  assert.equal(translitterer(""), "");
  assert.equal(translitterer(null), "");
});

test("acronyme propose identique au serveur (docname.acronyme_defaut)", () => {
  assert.equal(acronymePropose("Camille", "Martin"), "CMA");
  assert.equal(acronymePropose("L\u00e6titia", "\u0152uvre"), "LOE");
  assert.equal(acronymePropose("\u00c9mile", "B"), "EBX");
  assert.equal(acronymePropose("", ""), "XXX");
});
