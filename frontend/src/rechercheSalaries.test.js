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

// Tests de la recherche de salaries cote navigateur : node --test frontend/src/rechercheSalaries.test.js (aucune dependance).
import assert from "node:assert/strict";
import { test } from "node:test";
import { filtrerSalaries } from "./rechercheSalaries.js";

const salaries = [
  { id: 1, nom: "Fictif", prenom: "Alex", matricule: "ZZ-001" },
  { id: 2, nom: "Exemple", prenom: "Camille", matricule: null },
  { id: 3, nom: "Test", prenom: null, matricule: "zz-003" },
];
const ids = (l) => l.map((s) => s.id);

test("terme vide : toute la liste, sans copie", () => {
  assert.equal(filtrerSalaries(salaries, ""), salaries);
});

test("nom, prenom ou matricule, sans tenir compte de la casse", () => {
  assert.deepEqual(ids(filtrerSalaries(salaries, "fICT")), [1]);
  assert.deepEqual(ids(filtrerSalaries(salaries, "camille")), [2]);
  assert.deepEqual(ids(filtrerSalaries(salaries, "ZZ-00")), [1, 3]);
});

test("champs vides ignores, aucun resultat si rien ne correspond", () => {
  assert.deepEqual(ids(filtrerSalaries(salaries, "inconnu")), []);
  assert.deepEqual(ids(filtrerSalaries([{ id: 9, nom: null, prenom: null, matricule: null }], "a")), []);
});
