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

import assert from "node:assert/strict";
import { test } from "node:test";
import { champsImport, choixDeLApercu, decisionsDepuis, peutValider, texteChangement } from "./vmImport.js";

test("import VM : la source part par son identifiant, ou par son nom quand elle est nouvelle", () => {
  const base = { nom: "DEMO-vc", complet: true, confirmer: false, choix: {} };
  assert.deepEqual(champsImport({ ...base, source: "" }), { complet: true, confirmer_disparitions: false });
  assert.deepEqual(champsImport({ ...base, source: "7" }), { source_id: "7", complet: true, confirmer_disparitions: false });
  assert.deepEqual(champsImport({ ...base, source: "nouvelle", complet: false }),
    { source_nom: "DEMO-vc", complet: false, confirmer_disparitions: false });
  assert.equal(champsImport({ ...base, source: "7" }, "empreinte").attendu, "empreinte");
});

test("import VM : seuls les doublons tranchés partent", () => {
  assert.deepEqual(decisionsDepuis({ a: "meme:12", b: "nouvelle", c: "ignorer", d: "" }), [
    { cle: "a", choix: "meme", vm_id: 12 }, { cle: "b", choix: "nouvelle" }, { cle: "c", choix: "ignorer" },
  ]);
  assert.equal(champsImport({ source: "1", complet: true, confirmer: true, choix: { b: "nouvelle" } }).decisions,
    JSON.stringify([{ cle: "b", choix: "nouvelle" }]));
});

test("import VM : source affichée d'après l'aperçu", () => {
  assert.equal(choixDeLApercu({ source: { id: 3 } }), "3");
  assert.equal(choixDeLApercu({ source: { id: null } }), "nouvelle");
});

test("import VM : validation bloquée sans confirmation ni nom de source", () => {
  const apercu = { confirmation_requise: true };
  assert.equal(peutValider(null, { source: "1" }), false);
  assert.equal(peutValider(apercu, { source: "1", confirmer: false }), false);
  assert.equal(peutValider(apercu, { source: "1", confirmer: true }), true);
  assert.equal(peutValider({ confirmation_requise: false }, { source: "nouvelle", nom: "  " }), false);
  assert.equal(peutValider({ confirmation_requise: false }, { source: "nouvelle", nom: "DEMO" }), true);
});

test("import VM : changement lisible, mémoire en Go, valeur vide en tiret", () => {
  assert.equal(texteChangement({ champ: "ram_mo", avant: 4096, apres: 8192 }), "Mémoire : 4 Go → 8 Go");
  assert.equal(texteChangement({ champ: "grappe", avant: null, apres: "DEMO" }), "Grappe : - → DEMO");
});
